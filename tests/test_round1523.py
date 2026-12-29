"""Round 1523 : outils/tests_paralleles.py — la suite prise morceau par morceau par un processus par cœur. Le lanceur
est joué sur un faux petit dépôt : ce qui doit être rouge l'est, rien ne continue de tourner après lui."""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'outils'))

import tests_paralleles as TP  # noqa: E402

GREEN = 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n'


#: le processus tombe dans la préparation de la classe
CLASS_FALLS = GREEN.replace('    def', '''    @classmethod
    def setUpClass(cls):
        import os
        os._exit(0)

    def''')


def body(*lines) -> str:
    """Un fichier d'un essai, dont voici les lignes."""
    return 'import os, subprocess, sys, time, unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n' + ''.join(
        f'        {ln}\n' for ln in lines)


def alive(pid: int) -> bool:
    if os.name != 'nt':
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    out = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True).stdout
    return str(pid).encode() in out


def stops(pid: int, wait: float = 30.0) -> bool:
    """Le processus s'arrête-t-il ? Windows finit ceux d'un job juste après l'avoir fermé, pas pendant."""
    end = time.monotonic() + wait
    while alive(pid):
        if time.monotonic() > end:
            return False
        time.sleep(0.1)
    return True


class Launcher(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        for name in ('outils', 'tests', 'vectordrive'):
            (self.root / name).mkdir()
        (self.root / 'tests' / '__init__.py').write_text('')
        self.tmp = self.root / 'temp'
        self.tmp.mkdir()
        self.env = dict(os.environ, TMP=str(self.tmp), TEMP=str(self.tmp), TMPDIR=str(self.tmp))
        self.env.pop('PYTHONIOENCODING', None)               # comme fin_de_round.sh : la console décide

    def start(self, files: dict, limit=None, at_once=4):
        text = pathlib.Path(TP.__file__).read_text(encoding='utf-8')
        if limit:
            text, n = re.subn(r'(?m)^LIMIT = \S+ \* \S+', f'LIMIT = {limit}', text)
            text, m = re.subn(r'(?m)^EXIT = \d+', 'EXIT = 3', text)
            self.assertEqual((n, m), (1, 1))
        (self.root / 'outils' / 'tests_paralleles.py').write_text(text, encoding='utf-8')
        for name, src in files.items():
            (self.root / 'tests' / f'test_{name}.py').write_text(src, encoding='utf-8')
        return subprocess.Popen([sys.executable, 'outils/tests_paralleles.py', '--processus', str(at_once)],
                                cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def play(self, files: dict, **kw):
        p = self.start(files, **kw)
        out = p.communicate(timeout=120)[0].decode(errors='replace')
        return p.returncode, out

    def left(self) -> list:
        return sorted('_'.join(p.name.split('_')[:2]) for p in self.tmp.iterdir())

    def test_green(self):
        code, out = self.play({f'v{i}': GREEN for i in range(6)})
        self.assertEqual(code, 0, out)
        self.assertIn('6 essais (0 saut', out)
        self.assertEqual(self.left(), [])                                       # ni Temp ni journaux laissés
        self.assertFalse(list(self.root.rglob('__pycache__')), 'rien de compilé dans le dépôt')

    def test_red_said_last(self):
        """Une erreur, une chute (dans un essai, dans la préparation d'une classe), un fichier qui ne s'importe pas :
        rouges, et dits dans les dernières lignes."""
        files = {f'v{i}': GREEN for i in range(40)}
        files |= {'a_rouge': body("self.assertEqual(1, 2, 'ÉCART')"), 'b_tombe': body('os._exit(0)'),
                  'c_import': 'import nulle_part\n', 'd_classe': CLASS_FALLS}
        code, out = self.play(files, at_once=8)
        self.assertEqual(code, 1, out)
        end = '\n'.join(out.splitlines()[-60:])
        for want in ('AssertionError: 1 != 2', 'fichier tests.test_b_tombe', 'fichier tests.test_d_classe',
                     "No module named 'nulle_part'"):
            self.assertIn(want, end)
        self.assertEqual(out.count('rejouer seul'), 4)
        self.assertEqual(self.left(), ['vd_journaux'])                          # gardés pour chercher

    def test_stuck_and_what_it_started(self):
        """Un essai bloqué : la pile de l'essai, puis l'arrêt, avec le processus qu'il avait lancé."""
        pid = self.root / 'pid.txt'
        code, out = self.play({'v': GREEN, 'bloque': body(
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])",
            f'open({str(pid)!r}, "w").write(str(p.pid))', 'time.sleep(300)')}, limit=10)
        self.assertEqual(code, 1, out)
        self.assertIn('Timeout (0:00:10)!', out)
        self.assertIn('in test_a', out)
        if os.name == 'nt':                                  # ailleurs, le morceau seul est arrêté
            self.assertTrue(stops(int(pid.read_text())), 'le processus lancé par l’essai tourne encore')

    def test_never_leaves(self):
        """Des essais verts, puis un fil qui retient la sortie : rouge, avec la raison."""
        code, out = self.play({'fil': 'import threading\n' + body(
            'threading.Thread(target=time.sleep, args=(300,)).start()')}, limit=60)
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r'morceau 1/1 : Ran 1 test in \S+ ; OK ; code 1')
        self.assertIn('Timeout (0:00:03)!', out)

    def test_files_changed_meanwhile(self):
        """Un fichier ajouté pendant la suite décale les morceaux suivants : jamais vert."""
        add = self.root / 'tests' / 'test_a0.py'
        code, out = self.play({f'm{i}': body(f'open({str(add)!r}, "w").write({GREEN!r})') if i == 0 else GREEN
                               for i in range(4)}, at_once=1)
        self.assertEqual(code, 1, out)
        self.assertIn('pendant la suite', out)

    def test_nothing_to_play(self):
        self.assertEqual(self.play({})[0], 1)

    @unittest.skipUnless(os.name == 'nt', 'job de Windows')
    def test_launcher_stopped(self):
        """Le lanceur arrêté d'un coup : ses morceaux s'arrêtent aussi."""
        pid = self.root / 'pid.txt'
        p = self.start({'long': body(f'open({str(pid)!r}, "w").write(str(os.getpid()))', 'time.sleep(300)')})
        self.addCleanup(p.stdout.close)
        end = time.monotonic() + 60
        while not (pid.exists() and pid.read_text()) and time.monotonic() < end:
            time.sleep(0.1)
        piece = int(pid.read_text())
        self.assertTrue(alive(piece))
        p.kill()
        p.wait(30)
        self.assertTrue(stops(piece))


class Order(unittest.TestCase):
    def test_a_new_round_moves_nothing(self):
        """Un round de plus va à la fin : les morceaux d'avant gardent les mêmes voisins."""
        names = TP.modules()
        self.assertEqual(len(names), len(list((ROOT / 'tests').glob('test_*.py'))))
        self.assertLess(names.index('tests.test_round99'), names.index('tests.test_round100'))
        self.assertEqual(sorted([*names, 'tests.test_round99999'], key=TP._order)[:-1], names)

    def test_one_process_per_core(self):
        with mock.patch.object(TP.os, 'cpu_count', return_value=16):
            self.assertEqual(TP.processes([], {}), 8)
        for few in (None, 2, 8):
            with mock.patch.object(TP.os, 'cpu_count', return_value=few):
                self.assertEqual(TP.processes([], {}), 4)


class Released(unittest.TestCase):
    def test_mouse_button_and_keys(self):
        """Un double clic simulé laisse le bouton enfoncé pour Qt, une touche avec Ctrl laisse Ctrl : relâchés après
        chaque essai (tests/__init__.py), sinon l'assistant croit à un glisser dans les essais suivants. Rien d'autre
        n'est servi : un événement en attente reste en attente."""
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QWidget
        app, seen = QApplication.instance() or QApplication([]), []

        class Late(QWidget):
            def event(self, ev):
                if ev.type() == QEvent.Type.User:
                    seen.append(ev)
                return super().event(ev)
        late, w = Late(), QWidget()
        w.show()
        buttons = Qt.MouseButton

        def play(act):
            class One(unittest.TestCase):
                def runTest(self):
                    act()
                    app.postEvent(late, QEvent(QEvent.Type.User))
            One().run(unittest.TestResult())
            self.assertEqual(app.mouseButtons(), buttons.NoButton)
            self.assertEqual(app.keyboardModifiers(), Qt.KeyboardModifier.NoModifier)
            self.assertEqual(seen, [])
            app.processEvents()
            seen.clear()
        play(lambda: QTest.mouseDClick(w, buttons.LeftButton))
        play(lambda: [QTest.mousePress(w, b, Qt.KeyboardModifier.ShiftModifier)
                      for b in (buttons.LeftButton, buttons.RightButton, buttons.MiddleButton)])
        play(lambda: QTest.keyClick(w, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier))


if __name__ == '__main__':
    unittest.main()
