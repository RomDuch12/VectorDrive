"""Round « vrelec » (27/12) : ce que les relectures à froid ont repris dans la nuit. Une fenêtre fermée par son propre
double clic, qui ouvre un message, n'est plus ramassée pendant ce clic : l'événement en cours lui parle encore."""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import tests  # noqa: F401 — réglages, données et clés des essais, jamais ceux du poste

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from vectordrive.core import memory  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: trois doubles clics ; chacun ferme sa fenêtre, que plus rien ne tient, puis attend dans une boucle (un message)
CLICKS = """
import gc, os, sys, time
import tests
from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QListWidget, QVBoxLayout
class App(QApplication):
    def notify(self, to, ev):                            # « pendant » : tant que Qt remet le double clic
        if ev.type() != QEvent.Type.MouseButtonDblClick:
            return super().notify(to, ev)
        clicking[0] += 1
        try:
            return super().notify(to, ev)
        finally:
            clicking[0] -= 1

app = App([])
from vectordrive.ui import resources
resources.collect_here()
during, clicking, held, laps = [], [0], {}, []

class Window(QDialog):
    def __init__(self):
        super().__init__()
        self.list, self.me = QListWidget(), self
        self.list.addItems(['a', 'b', 'c'])
        QVBoxLayout(self).addWidget(self.list)
        self.list.itemDoubleClicked.connect(lambda _i: chosen())
        self.destroyed.connect(lambda: clicking[0] and during.append(1))

def chosen():
    held.pop('w').close()
    laps.append(1)
    loop = QEventLoop()
    QTimer.singleShot(2500, loop.quit)                   # plus long que l'attente du ramassage au repos
    loop.exec()

def click():
    keep = [[k] for k in range(300)]
    held['w'] = w = Window()
    w.show()
    at = w.list.viewport().mapTo(w, w.list.visualItemRect(w.list.item(1)).center())
    handle = w.windowHandle()
    del w
    QTest.mouseDClick(handle, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    QTimer.singleShot(50, click if len(laps) < 3 else app.quit)

QTimer.singleShot(0, click)
app.exec()
print('clics', len(laps), 'détruites pendant', len(during), flush=True)
os._exit(0)
"""


class Relectures(unittest.TestCase):

    def test_window_is_kept_during_its_own_click(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, LOCALAPPDATA=tmp, PYTHONIOENCODING='utf-8', QT_QPA_PLATFORM='offscreen')
            r = subprocess.run([sys.executable, '-X', 'faulthandler', '-c', CLICKS], cwd=ROOT, env=env, timeout=240,
                               capture_output=True, encoding='utf-8', errors='replace')
        self.assertEqual((r.returncode, r.stdout.strip()), (0, 'clics 3 détruites pendant 0'), r.stderr[-1500:])

    def test_native_filters_are_recognised(self):
        """Le filtre des messages de Windows (plein écran) parle lui aussi à une fenêtre peut-être fermée."""
        def nativeEventFilter():                         # noqa: N802 — le nom que Qt appelle
            return memory._filtering()

        def other():
            return memory._filtering()
        self.assertEqual((nativeEventFilter(), other()), (True, False))


if __name__ == '__main__':
    unittest.main()
