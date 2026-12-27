"""Round « vchute » (27/12). La fenêtre fermée, VectorDrive finit : un calcul abandonné (Annuler) encore en cours
cédait le verrou de Python au bout de 15 ms à chaque objet que Qt détruit, et une lecture d'aperçu bloquée sur un
partage muet était attendue : le processus restait en mémoire, sans fenêtre. Une coordonnée démesurée (fichier abîmé)
ne le fait plus tomber : le moteur natif s'y appelait lui-même sans fin. « Annuler » arrête vraiment les calculs qui
continuaient en fond, et un objet perdu au loin ne remplit plus la mémoire du poste pendant un surfaçage."""
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import weakref
from unittest import mock

import shapely

import tests  # noqa: F401 — réglages, données et clés des essais, jamais ceux du poste

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from vectordrive.cam import advanced, model as M, strategies, trochoidal, wire_edm  # noqa: E402
from vectordrive.core import geom, pathops, progress as core_progress, workers  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.ui import progress  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
GUARD_S = 120                                            # garde-fou : jamais atteint quand tout va bien

#: la vraie application, hors écran : un calcul en Python que rien n'arrête, puis la fenêtre fermée
CALCULATION = """
import sys, threading
import tests
from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication
import VectorDrive
from vectordrive.ui.main_window import MainWindow

def endless():
    while True:
        sum(i * i % 7 for i in range(20000))

def go():
    w = next((x for x in QApplication.topLevelWidgets() if isinstance(x, MainWindow) and x.isVisible()), None)
    if w is None:
        QTimer.singleShot(50, go)
        return
    w.kept = [QObject() for _ in range(20000)]           # ce que tient une longue séance
    threading.Thread(target=endless, daemon=True).start()
    w.modified = False
    w.close()
real = QApplication.exec

def run(*_a):
    QTimer.singleShot(0, go)
    code = real()
    print('fenêtre fermée', flush=True)
    return code
QApplication.exec = run
sys.exit(VectorDrive.main([]))
"""

#: les vrais panneaux, leur lecture sans réponse (partage muet), puis la sortie
READINGS = """
import pathlib, sys, threading, time
import tests
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
app = QApplication([])
from vectordrive.ui import file_browser, recent, symbols
started = set()

def silent(*_a, **_k):
    started.add(threading.current_thread().name.split('_0')[0])
    threading.Event().wait()
recent.preview_pixmap_image = symbols._timed_preview = symbols._details = file_browser.quick_access = silent
recent.SYNC_MAX = 0
file_browser._QUICK = None
recent.set_previews(True)
folder = pathlib.Path(sys.argv[1])
st = QSettings(str(folder / 'reglages.ini'), QSettings.Format.IniFormat)
r = recent.RecentPanel([str(folder / 'dessin.svg')])
b = file_browser.FileBrowserPanel(st)
b.set_view(next(v for v in file_browser.VIEWS if v != 'details'))
b.resize(900, 600)
b.show()
b.show_folder(folder)
end = time.monotonic() + %d
while len(started) < 4 and time.monotonic() < end:
    app.processEvents()
    for i in range(b.list.count()):
        if b.list.item(i).text().startswith('dessin'):
            b.list.setCurrentRow(i)
            b.update_preview()
    time.sleep(0.01)
print('lectures', *sorted(started), flush=True)
sys.exit(0)
""" % (GUARD_S // 2)

#: un dessin abîmé, ouvert comme les autres, et la surface d'une de ses formes
DAMAGED = """
import sys
import tests
if sys.platform == 'win32':
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x8003)          # la chute attendue avant : ni question ni image mémoire
from vectordrive.core import pathops
from vectordrive.io import registry
from vectordrive.ui.canvas import item_path
for it in registry.open_document(sys.argv[1]).iter_leaves():
    p = item_path(it)
    print('surface', pathops.area(p) >= 0, len(pathops.offset(p, 1).contours) > 0, flush=True)
"""

#: la première photo de la séance, lue par deux fils à la fois (vignettes et fiche), la bascule courte de la sortie
PHOTOS = """
import sys, threading
import tests
if sys.platform == 'win32':
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x8003)          # la chute attendue avant : ni question ni image mémoire
from PySide6.QtWidgets import QApplication
app = QApplication([])
from vectordrive.core import safe_image, workers
from vectordrive.ui import symbols
real, gate = safe_image.kind, threading.Barrier(2)

def kind(head):
    got = real(head)
    gate.wait()                                          # les deux fils arrivent ensemble à la suite
    return got
safe_image.kind = kind
sys.setswitchinterval(1e-5)
make = getattr(symbols, 'reader', workers.Reader)
jobs = [make(name).submit(symbols.preview_image, sys.argv[1], 60) for name in ('vignettes', 'fiche')]
print(*(j.result().width() for j in jobs), flush=True)
"""

SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="9mm" height="9mm" viewBox="0 0 9 9"><path d="M1 1H8V8H1Z"/></svg>'


def ends(code: str, *args) -> tuple:
    """(texte, code de sortie ; None : arrêté par nous) d'un processus à part, avec son propre canal."""
    env = dict(os.environ, PYTHONPATH=str(ROOT), QT_QPA_PLATFORM='offscreen', PYTHONIOENCODING='utf-8',
               VECTORDRIVE_INSTANCE=f'essai-vchute-{os.getpid()}')
    with tempfile.TemporaryFile() as out:                # (un tube serait tenu par un processus lancé par lui)
        p = subprocess.Popen([sys.executable, '-c', code, *args], env=env, cwd=str(ROOT), stdout=out, stderr=out)
        try:
            p.wait(GUARD_S)
        except subprocess.TimeoutExpired:
            pass
        ended = p.poll()
        if ended is None:
            p.kill()
            p.wait()
        out.seek(0)
        return out.read().decode('utf-8', 'replace'), ended


class Sortie(unittest.TestCase):
    def test_an_abandoned_calculation(self):
        out, code = ends(CALCULATION)
        self.assertIn('fenêtre fermée', out)
        self.assertEqual(code, 0, out[-1500:])

    def test_silent_readings(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / 'dessin.svg').write_text(SVG, encoding='utf-8')
            out, code = ends(READINGS, d)
        self.assertIn('lectures acces_rapide apercu_recent fiche vignettes', out)
        self.assertEqual(code, 0, out[-1500:])

    def test_the_short_interval_stays(self):
        """Un calcul en fond qui finit après la fermeture rend le sien, pas celui de la sortie."""
        was = sys.getswitchinterval()
        self.addCleanup(sys.setswitchinterval, was)
        self.addCleanup(progress._SWITCH.__setitem__, slice(None), list(progress._SWITCH))
        progress._fast_switch(True)
        progress.leaving()
        progress._fast_switch(False)
        self.assertLessEqual(sys.getswitchinterval(), progress.SWITCH_S * 1.01)


class Lecteur(unittest.TestCase):
    def thread(self, r):
        return r.submit(threading.current_thread).result(GUARD_S)

    def test_in_order_one_at_a_time(self):
        r, gate, seen = workers.Reader('essai'), threading.Event(), []
        first = r.submit(gate.wait)
        rest = [r.submit(lambda k: seen.append(k) or k * 2, k) for k in range(20)]
        self.assertFalse(first.done())
        self.assertEqual(seen, [])
        gate.set()
        self.assertEqual([f.result(GUARD_S) for f in rest], [k * 2 for k in range(20)])
        self.assertEqual(seen, list(range(20)))

    def test_errors_and_cancelled(self):
        r, gate = workers.Reader('essai'), threading.Event()
        r.submit(gate.wait)
        bad, never, last = r.submit(int, 'x'), r.submit(self.fail), r.submit(int, '7')
        self.assertTrue(never.cancel())
        gate.set()
        self.assertEqual(last.result(GUARD_S), 7)
        self.assertIsInstance(bad.exception(GUARD_S), ValueError)

    def test_the_thread_leaves_with_its_window(self):
        r = workers.Reader('essai')
        th = self.thread(r)
        self.assertTrue(th.daemon)
        self.assertEqual(th.name, 'essai')
        self.assertIs(self.thread(r), th, 'le même fil pour toutes')
        last = r.submit(str, 5)
        del r
        th.join(GUARD_S)
        self.assertFalse(th.is_alive())
        self.assertEqual(last.result(0), '5', 'ce qui était demandé est fait')

    def test_the_exit_lets_the_reading_finish(self):
        """La sortie attend la lecture en cours, un temps borné, et rien d'autre ne commence."""
        r, begun, gate = workers.Reader('essai'), threading.Event(), threading.Event()
        now = r.submit(lambda: (begun.set(), gate.wait(GUARD_S))[1])
        after = r.submit(self.fail)
        self.assertTrue(begun.wait(GUARD_S))
        workers.stop_reading(0.01)                       # sans réponse : rendu quand même
        self.assertFalse(now.done())
        threading.Timer(0.05, gate.set).start()
        workers.stop_reading(GUARD_S)
        self.assertTrue(now.result(0))
        end = time.monotonic() + GUARD_S
        while not after.done() and time.monotonic() < end:
            time.sleep(0.005)
        self.assertTrue(after.cancelled())
        self.assertEqual(workers.Reader('essai').submit(int, '7').result(GUARD_S), 7, 'un autre lecteur, lui, lit')

    def test_nothing_kept(self):
        """Une demande faite n'est plus tenue par le fil : il ne sera jamais le dernier à tenir une fenêtre."""
        class Big:
            pass
        r, big = workers.Reader('essai'), Big()
        ref = weakref.ref(big)
        r.submit(id, big).result(GUARD_S)
        del big
        end = time.monotonic() + GUARD_S
        while ref() is not None and time.monotonic() < end:
            time.sleep(0.005)
        self.assertIsNone(ref())


class Photos(unittest.TestCase):
    def test_the_first_photo_read_by_two_threads(self):
        from PySide6.QtGui import QImage
        img = QImage(16, 12, QImage.Format.Format_RGB32)
        img.fill(0)
        with tempfile.TemporaryDirectory() as d:
            f = str(pathlib.Path(d) / 'photo.png')
            self.assertTrue(img.save(f))
            for _ in range(3):
                out, code = ends(PHOTOS, f)
                self.assertEqual((out.strip(), code), ('60 60', 0), out[-1500:])


class Demesure(unittest.TestCase):
    def test_a_damaged_drawing(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / 'abîmé.svg'
            f.write_text(SVG.replace('M1 1H8V8H1Z', 'M1 0Q-3 0 -3 -1e308Z'), encoding='utf-8')
            out, code = ends(DAMAGED, str(f))
        self.assertEqual((out.strip(), code), ('surface True True', 0))

    def test_only_the_far_ones_are_held(self):
        inf, nan, far = float('inf'), float('nan'), pathops.FAR
        ops = [(0, [1.0, -2.0]), (3, [0.1, 0.2, 3e8, -3e8, 5.0, 6.0]), (4, [])]
        self.assertIs(pathops._held(ops), ops)
        self.assertEqual(pathops._held([(0, [1.0, inf]), (1, [-1e15, nan]), (4, [])]),
                         [(0, [1.0, far]), (1, [-far, 0.0]), (4, [])])

    def test_a_drawing_in_map_coordinates_is_unchanged(self):
        """Un plan en coordonnées de carte (Lambert 93, en mm : 842 et 6 520 km) : loin, mais petit ; tel quel."""
        x, y = 842e6, 6520e6
        a, b = (geom.Path([geom.polyline([(x + k, y), (x + k + 100, y), (x + k + 100, y + 60), (x + k, y + 60)],
                                         closed=True)]) for k in (0, 50))
        self.assertIs(pathops._held(ops := pathops.to_ops(a)), ops)
        for path, box in ((pathops.offset(a, 5, 'miter'), (x - 5, y - 5, x + 105, y + 65)),
                          (pathops.boolean(a, b, 'union'), (x, y, x + 150, y + 60))):
            for got, want in zip(path.bbox(), box):
                self.assertAlmostEqual(got, want, delta=0.01)

    def test_ordinary_drawings_are_unchanged(self):
        a, b = geom.Path([geom.circle((0, 0), 5)]), geom.Path([geom.circle((6, 0), 5)])
        got = pathops.boolean(a, b, 'union')
        with mock.patch.object(pathops, '_held', lambda ops: ops):
            self.assertEqual(got, pathops.boolean(a, b, 'union'))


class Calcul(unittest.TestCase):
    """Un calcul que rien n'arrêtait."""

    def setup(self, box, kind, tool):
        doc = Document()
        doc.add(Shape(path=geom.Path([geom.polyline([(0, 0), (box[0], 0), box, (0, box[1])], closed=True)])))
        op = M.Operation(kind=kind, tool_id=tool.id, depth=1.0)
        return doc, M.CamSetup(tools=[tool], operations=[op]), op

    def test_a_lost_object_is_told(self):
        """Un objet perdu à dix mille kilomètres : dit, plus de liste de passes jusqu'à la dernière page de mémoire."""
        tool = M.CamTool(name='f', diameter=10.0, step_down=0.5)
        with mock.patch.object(strategies, '_face_box', side_effect=AssertionError('passes calculées')):
            tp = strategies.compute(*self.setup((1e10, 50.0), 'surfacage', tool))
        self.assertEqual(len(tp.moves), 0)
        self.assertIn('perdu loin du dessin', ' '.join(tp.warnings))
        tp = strategies.compute(*self.setup((3000.0, 2000.0), 'surfacage', tool))
        self.assertGreater(len(tp.moves), 1000)
        self.assertNotIn('perdu', ' '.join(tp.warnings))

    def test_cancel_stops_the_trochoidal(self):
        """« Annuler » arrête la rainure à la boucle suivante ; avant, elle se calculait jusqu'au bout en fond."""
        doc, setup, op = self.setup((400.0, 300.0), 'trochoidal', M.CamTool(name='f', diameter=4.0, step_down=0.5))
        task, real, loops = core_progress.Task(''), trochoidal.Clearing.loop, []

        def loop(me, *args, **kw):
            loops.append(1)
            if len(loops) == 3:
                task.cancel()
            return real(me, *args, **kw)
        token = core_progress.attach(task)
        self.addCleanup(core_progress.detach, token)
        with mock.patch.object(trochoidal.Clearing, 'loop', loop), self.assertRaises(core_progress.Cancelled):
            strategies.compute(doc, setup, op)
        self.assertLess(len(loops), 6)

    def test_cancel_is_seen_by_every_operation(self):
        """« Annuler » est vu par ce que les opérations partagent ; 2 500 pièces à détourer : plus de 20 s."""
        from shapely.geometry import box
        tool = M.CamTool(name='f', diameter=1.0)
        em, parts = strategies.Emitter(M.Operation(tool_id=tool.id), tool), [box(k, 0, k + 0.5, 1) for k in range(4)]
        reg = shapely.multipolygons(parts)
        cone = M.CamTool(name='c', kind='conique', diameter=6.0, tip=0.1, angle=60.0)
        work = {'pièces au plus proche': lambda: strategies._nearest_first(parts),
                'décalage': lambda: strategies.buffer_checked(reg, 0.1),
                'contour suivant': lambda: em.travel(0.0, 0.0),
                'traits du laser': lambda: strategies.cut_strokes(em, [[((0, 0), (1, 0))]], -1.0),
                'hauteurs des lettres': lambda: advanced.prismatic_heights(reg, cone)}
        for run in work.values():
            run()
        task = core_progress.Task('')
        token = core_progress.attach(task)
        self.addCleanup(core_progress.detach, token)
        task.cancel()
        for name, run in work.items():
            with self.subTest(name), self.assertRaises(core_progress.Cancelled):
                run()

    def test_cancel_stops_the_wire(self):
        """Découpe au fil : vu à chaque contour."""
        doc = Document()
        for k in range(12):
            doc.add(Shape(path=geom.Path([geom.circle((k * 20.0, 0.0), 5.0)])))
        tool = M.CamTool(name='fil', diameter=0.25)
        op = M.Operation(kind='fil_edm', tool_id=tool.id, depth=5.0)
        task, real, seen = core_progress.Task(''), wire_edm.offset_path, []

        def offset(*args, **kw):
            seen.append(1)
            task.cancel()
            return real(*args, **kw)
        token = core_progress.attach(task)
        self.addCleanup(core_progress.detach, token)
        with mock.patch.object(wire_edm, 'offset_path', offset), self.assertRaises(core_progress.Cancelled):
            strategies.compute(doc, M.CamSetup(tools=[tool], operations=[op]), op)
        self.assertLess(len(seen), 12)


if __name__ == '__main__':
    unittest.main()
