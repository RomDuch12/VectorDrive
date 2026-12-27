"""Round « vfil » (27/12) : une fenêtre fermée n'est plus détruite d'un autre fil. Python ramasse dans le fil qui crée
le deux-millième objet (sauvegarde de fond, assistant) ; Shiboken remettait la destruction au fil de l'interface, une
entrée par widget que Python croit à lui, et les champs d'une ligne faite d'une disposition étaient détruits deux fois :
VectorDrive se fermait d'un coup (19/12 et 27/12, dans la suite d'essais)."""
import gc
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

import tests  # noqa: F401 — réglages, données et clés des essais, jamais ceux du poste

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests._source import window_source  # noqa: E402
from vectordrive.core import memory  # noqa: E402
from vectordrive.ui import resources  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
GUARD_S = 60                                             # garde-fou : jamais atteint quand tout va bien

#: des fenêtres fermées, chacune avec une ligne de formulaire faite d'une disposition ; trois fils créent des objets
WINDOWS = """
import gc, os, sys, threading, time, weakref
import tests
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QApplication, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QPushButton)
app = QApplication([])
from vectordrive.core import memory
from vectordrive.ui import resources
resources.collect_here()
home, elsewhere = threading.get_ident(), []
gc.callbacks.append(lambda phase, info: threading.get_ident() == home or elsewhere.append(info['generation']))
stop, refs = threading.Event(), []

def churn():
    while not stop.is_set():
        keep = [[k] for k in range(20000)]
        time.sleep(0.001)

def window():
    d = QDialog()
    form, row = QFormLayout(d), QHBoxLayout()
    d.edit, d.button, d.me = QLineEdit(), QPushButton('…'), d
    row.addWidget(d.edit)
    row.addWidget(d.button)
    form.addRow('Dossier', row)
    refs.append(weakref.ref(d))
    QTimer.singleShot(0, d.accept)
    d.exec()

for _ in range(3):
    threading.Thread(target=churn, daemon=True).start()
end = time.monotonic() + %d
while sum(r() is None for r in refs) < 60 and time.monotonic() < end:
    window()
stop.set()
print('ramassées', sum(r() is None for r in refs), 'ailleurs', len(elsewhere), flush=True)
os._exit(0)
""" % GUARD_S


def until(done, pump=True) -> bool:
    end = time.monotonic() + GUARD_S
    while not done():
        if time.monotonic() > end:
            return False
        if pump:
            app.processEvents()
        time.sleep(0.005)
    return True


def in_thread(fn) -> None:
    th = threading.Thread(target=fn, daemon=True)
    th.start()
    th.join(GUARD_S)


class Veilleur(unittest.TestCase):
    def setUp(self):
        self.had = memory._WATCH is not None
        memory.only_here()
        self.addCleanup(lambda: None if self.had else memory.anywhere())
        self.addCleanup(gc.unfreeze)
        self.where = []

        def note(phase, info):
            if phase == 'stop':
                self.where.append((threading.current_thread() is threading.main_thread(), info['generation']))
        gc.callbacks.append(note)
        self.addCleanup(gc.callbacks.remove, note)

    def quiet(self) -> None:
        """Le vrai veilleur n'a plus rien en route et attend : l'essai joue ses règles sur un autre, jamais lancé."""
        was = memory.hold()
        self.addCleanup(memory.resume, was)
        self.assertTrue(until(lambda: memory._WATCH.gen < 0 and not memory._WATCH.asked and memory._WATCH.rung is None))
        self.where.clear()

    def test_closed_windows_survive_busy_threads(self):
        """La fermeture elle-même, dans un processus à part : avant, il tombait à la première collecte d'un fil."""
        env = dict(os.environ, PYTHONPATH=str(ROOT), QT_QPA_PLATFORM='offscreen', PYTHONIOENCODING='utf-8')
        r = subprocess.run([sys.executable, '-c', WINDOWS], capture_output=True, env=env, cwd=str(ROOT),
                           timeout=GUARD_S * 3)
        out = r.stdout.decode('utf-8', 'replace')
        self.assertRegex(out, r'ramassées \d+ ailleurs 0', r.stderr.decode('utf-8', 'replace')[-1500:])
        self.assertGreaterEqual(int(re.search(r'ramassées (\d+)', out).group(1)), 60)

    def test_never_in_a_thread(self):
        keep = []

        def work():
            for _ in range(40):
                keep.append([[k] for k in range(5000)])
            memory.collect()                             # demandée d'un fil : faite ici
            with memory.bulk(grown=0):
                keep.append([[k] for k in range(3000)])
        frozen = gc.get_freeze_count()
        in_thread(work)
        self.assertTrue(until(lambda: gc.get_freeze_count() > frozen), 'le gel demandé par le fil')
        self.assertTrue(self.where)
        self.assertEqual({here for here, _gen in self.where}, {True}, self.where)
        self.assertIn(2, [gen for _here, gen in self.where])

    def test_collected_without_event_loop(self):
        """Un long calcul dans le fil de l'interface, sans boucle d'événements : ramassé quand même."""
        class Knot:
            alive = 0

            def __init__(self):
                Knot.alive += 1
                self.me = self

            def __del__(self):
                Knot.alive -= 1
        made = 0
        end = time.monotonic() + GUARD_S
        while made - Knot.alive < 5000 and time.monotonic() < end:
            Knot()
            made += 1
        self.assertGreaterEqual(made - Knot.alive, 5000)

    def test_idle_interface_is_woken(self):
        """L'interface au repos n'exécute aucun Python : le veilleur la réveille."""
        resources.collect_here()
        if memory.WAKE is None:
            self.skipTest('application déjà refermée par un essai')
        self.where.clear()
        loop, keep = QEventLoop(), []
        guard = QTimer()
        guard.setSingleShot(True)
        guard.timeout.connect(loop.quit)
        guard.start(GUARD_S * 1000)

        def note(phase, info):
            if phase == 'stop':
                loop.quit()
        gc.callbacks.append(note)
        try:
            th = threading.Thread(target=lambda: keep.append([[k] for k in range(50000)]), daemon=True)
            QTimer.singleShot(0, th.start)
            loop.exec()
        finally:
            gc.callbacks.remove(note)
        self.assertTrue(guard.isActive(), 'jamais réveillée')
        self.assertTrue(self.where)

    def test_held_and_resumed(self):
        self.assertTrue(memory.collecting())
        self.assertFalse(gc.isenabled(), 'Python ne ramasse plus tout seul')
        with memory.bulk():
            self.assertFalse(memory.collecting())
            self.where.clear()
            keep = [[k] for k in range(30000)]
            time.sleep(memory._Watch.PERIOD_S * 3)
            app.processEvents()
            self.assertEqual(self.where, [], 'le veilleur attend la fin')
        self.assertTrue(memory.collecting())
        self.assertTrue(until(lambda: self.where))
        was = memory.hold()
        with memory.bulk():
            pass
        self.assertFalse(memory.collecting(), 'arrêté avant : arrêté après')
        memory.resume(was)
        self.assertTrue(memory.collecting())
        self.assertEqual(len(keep), 30000)

    def test_never_falls_silent(self):
        """L'interface passait pendant que le veilleur notait l'avoir prévenue : il ne la prévenait plus jamais, et
        rien n'était plus ramassé jusqu'à la fermeture (bascule de 0,5 ms, celle d'un calcul suivi)."""
        stop, keep = threading.Event(), []

        def churn():
            while not stop.is_set():
                keep.append([[k] for k in range(3000)])
                del keep[:-30]
        self.addCleanup(sys.setswitchinterval, sys.getswitchinterval())
        sys.setswitchinterval(0.0005)
        th = threading.Thread(target=churn, daemon=True)
        th.start()
        try:
            for n in (4, 8, 12):                         # muet au bout de 2 à 4 collectes, avant
                self.assertTrue(until(lambda n=n: len(self.where) >= n), (len(self.where), memory._WATCH.asked))
        finally:
            stop.set()
            th.join(GUARD_S)
        self.where.clear()
        in_thread(memory.collect)
        self.assertTrue(until(lambda: (True, 2) in self.where), 'demandée par un fil')

    def test_back_at_the_event_loop(self):
        """L'interface prévenue ramasse à son retour à la boucle, pas au milieu de ce qu'elle fait."""
        resources.collect_here()
        if memory.WAKE is None:
            self.skipTest('application déjà refermée par un essai')
        with mock.patch.object(memory._Watch, 'LATE_S', 1e9):
            self.assertTrue(until(lambda: memory._WATCH.rung is None and not memory._WATCH.asked))
            self.where.clear()
            keep = [[k] for k in range(30000)]
            self.assertTrue(until(lambda: memory._WATCH.rung is not None, pump=False))
            keep += [[k] for k in range(30000)]
            self.assertEqual(self.where, [])
            self.assertTrue(until(lambda: self.where))
        self.assertEqual(len(keep), 60000)

    def test_not_while_an_event_is_filtered(self):
        """Python fait passer l'interface dans un filtre d'événements : la fenêtre fermée à qui Qt remet cet événement
        était détruite sous ses pieds."""
        self.quiet()
        w = memory._Watch()                              # pas lancé : rien que ses règles

        def eventFilter():                               # noqa: N802 — le nom que Qt appelle
            w.passed()
        w.ask(2)
        eventFilter()
        self.assertEqual((w.gen, self.where), (2, []), 'attend')
        w.passed()
        self.assertEqual((w.gen, self.where), (-1, [(True, 2)]))

    def test_a_running_loop_is_asked_again(self):
        """Un filtre d'événements à chaque tour : l'interface tourne, elle est prévenue par un nouvel événement."""
        w = memory._Watch()
        w.rung = time.monotonic() - 5

        def eventFilter():                               # noqa: N802 — le nom que Qt appelle
            w.passed()
        eventFilter()
        self.assertIsNone(w.rung)

    def test_spared_in_a_nested_loop(self):
        """Un message ouvert pendant un clic : la fenêtre qui a reçu ce clic n'est pas ramassée avant la fin."""
        self.quiet()
        w = memory._Watch()
        gc.collect()
        self.where.clear()
        few = [[k] for k in range(300)]
        with mock.patch.object(memory, '_WATCH', w), mock.patch.object(w, 'due', return_value=True):
            memory.served(nested=True)
            self.assertEqual(self.where, [])
            many = [[k] for k in range(30_000)]
            memory.served(nested=True)
        self.assertTrue(self.where, 'un long calcul suivi, lui, est ramassé')
        self.assertEqual((len(few), len(many)), (300, 30_000))

    def test_put_back_by_the_next_window(self):
        """Rendu à Python ou boucle quittée : la fenêtre suivante remet le veilleur et sa sonnette."""
        resources.collect_here()
        memory.anywhere()
        wake, memory.WAKE = memory.WAKE, None
        self.addCleanup(setattr, memory, 'WAKE', wake)
        resources.collect_here()
        self.assertIsNotNone(memory._WATCH)
        self.assertIsNotNone(memory.WAKE)

    def test_frozen_drawing_is_not_counted(self):
        """Le compte qui suit une collecte complète ne parcourt plus un gros dessin gelé (0,2 s à chaque ouverture)."""
        keep = [[k] for k in range(300_000)]
        self.assertTrue(memory.settle(memory.LARGE))
        self.assertLess(memory._WATCH.old, 100_000)
        self.assertEqual(len(keep), 300_000)

    def test_tuples_of_other_threads(self):
        """Compter les objets tenait une seconde référence sur ceux d'un autre fil : `tuple(… for …)` y échouait."""
        gc.freeze()                                      # rien que ses objets à lui (dégelés à la fin)
        heap, stop, errors = [[k] for k in range(100_000)], threading.Event(), []

        def work():
            while not stop.is_set():
                try:
                    tuple((i * 0.5, [i]) for i in range(3000))
                except SystemError as e:
                    errors.append(e)
        threads = [threading.Thread(target=work, daemon=True) for _ in range(2)]
        for th in threads:
            th.start()
        for _ in range(60):
            memory.collect()
            time.sleep(0.001)
        stop.set()
        for th in threads:
            th.join(GUARD_S)
        self.assertEqual((errors, len(heap)), ([], 100_000))

    def test_given_back_to_python(self):
        self.assertTrue(memory.anywhere())
        self.assertTrue(gc.isenabled())
        self.assertFalse(memory.anywhere())
        memory.only_here()
        self.assertTrue(memory.collecting())
        self.assertFalse(gc.isenabled())

    def test_a_lost_watcher_gives_back(self):
        """Le veilleur arrêté par une erreur : Python ramasse de nouveau, plutôt que plus personne."""
        with mock.patch.object(memory._Watch, 'due', side_effect=MemoryError):
            self.assertTrue(until(lambda: memory._WATCH is None))
        self.assertTrue(gc.isenabled())
        memory.only_here()
        self.assertFalse(gc.isenabled())

    def test_turned_on_by_someone_else(self):
        """Un plugin qui coupe puis remet le ramasse-miettes (`gc.enable`) : repris au tour suivant du veilleur."""
        gc.enable()
        self.assertTrue(until(lambda: not gc.isenabled()))
        self.assertTrue(memory.collecting())


class Fenetre(unittest.TestCase):
    def test_main_window_sets_it(self):
        source = window_source()
        self.assertEqual(source.count('resources.collect_here()'), 1)

    def test_nobody_collects_by_hand(self):
        """`memory.collect`, `hold` et `resume` ailleurs que dans core/memory.py : un `gc.collect()` dans un fil
        ramènerait la fermeture."""
        found = []
        for p in sorted((ROOT / 'vectordrive').rglob('*.py')):
            if p.name != 'memory.py' and re.search(r'\bgc\.(collect|enable|disable|freeze|unfreeze)\(',
                                                   p.read_text('utf-8')):
                found.append(p.relative_to(ROOT).as_posix())
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
