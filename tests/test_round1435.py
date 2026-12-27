"""Round rprogw (demande du 22/12) : « Programme_écriture : Réunir les popups successives en une vue d'ensemble
interactive […] (info opés non actives, barres de chargement, demande chemin en champ, info post-traitement) » — une
seule fenêtre pour écrire un programme, le même moteur que les questions une par une : les mêmes octets."""
import contextlib
import os
import pathlib
import re
import tempfile
import time
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rprogw.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEvent, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

from tests import _posts  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : les questions une par une, chacune dans sa fenêtre'
PNG = b'\x89PNG\r\n\x1a\n' + bytes(range(64))


def window_module():
    try:
        from vectordrive.ui import write_window
    except ImportError:
        raise AssertionError(BEFORE) from None
    return write_window


def post_text(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None, origin=None, out_dir='',
              attach=False, preview=False):
    """Post d'essai : tout ce qu'il reçoit est dans le texte (nom, dossier, origine, brut), un sous-programme et une
    image à l'écriture ; accents et fins de ligne à encoder."""
    from vectordrive.cam.post import PostResult
    lines = ['%', f'(ESSAI {title} é {stem})', f'(origine {origin} brut {box_mm})']
    for tp in toolpaths:
        lines.append(f'(T {tp.name})')
        lines += [f'{"G0" if m.kind == "rapid" else "G1"} X{m.x:.4f} Y{m.y:.4f} Z{m.z:.4f}' for m in tp.moves]
    text = '\n'.join(lines + ['M30']) + '\n'
    res = PostResult(text, ['avis du post'], '.nc', 'cp1252',
                     [(stem + '.nc', text), (stem + '_sous.nc', f'(sous {stem})\nM99\n')])
    if attach:
        res.attachments = [(stem + '.png', PNG)]
    return res


class Base(unittest.TestCase):
    KEY = 'essai_rprogw'
    post = staticmethod(post_text)

    def setUp(self):
        self.WW = window_module()
        from vectordrive.cam import model
        from vectordrive.core import geom
        from vectordrive.core.document import Plate, Shape
        from vectordrive.ui.main_window import MainWindow
        cm = _posts.registered(self.KEY, self.post)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.w = w = MainWindow()
        self.addCleanup(self.close)
        w.settings.setValue('dossier/programmes', str(self.dir))
        self.p = p = w.cam_panel
        doc = w.canvas.doc
        doc.plate = Plate(width=120.0, height=80.0)
        shapes = [Shape(path=geom.Path([geom.rect(5 + 30 * i, 5, 20, 14)]), tool=0) for i in range(3)]
        for sh in shapes:
            doc.add(sh)
        s = p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.post = self.KEY
        s.operations = [model.Operation(name=f'Op {i + 1}', kind='gravure', tool_id=tool.id, items=[sh.id],
                                        depth=0.2 + 0.1 * i, enabled=i < 2) for i, sh in enumerate(shapes)]
        p._fill_posts()
        p.save(s)
        self.windows = []

    def close(self):
        from vectordrive.ui import progress
        for x in self.windows:
            if x in progress.HOSTS:
                progress.HOSTS.remove(x)
            x.deleteLater()
        for box in (getattr(self.p, 'done_box', None), getattr(self.p, 'zones_box', None)):
            with contextlib.suppress(RuntimeError, AttributeError):
                box.close()
        for k in ('dossier/programmes', 'fao/verifier', 'fao/journal'):
            self.w.settings.remove(k)
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def window(self, source=None, prepare=True):
        """La fenêtre d'écriture, sans sa boucle modale (hors écran elle ne rendrait pas la main)."""
        from vectordrive.ui import progress
        x = self.WW.WriteWindow(self.p, source or self.WW.Program(self.p))
        progress.HOSTS.append(x)
        self.windows.append(x)
        x.show()
        if prepare:
            x.prepare()
        return x

    def popups(self, path, answer=QMessageBox.StandardButton.Yes):
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')), \
                mock.patch.object(QMessageBox, 'question', return_value=answer), \
                mock.patch.object(self.p, 'preflight', return_value=True), \
                mock.patch('vectordrive.ui.reveal.done_message', return_value=None) as done:
            self.p.post_process(window=False)
        return done

    def answer(self, x, key):
        """Répond `key` à la prochaine question du bandeau ; rend la liste des questions vues."""
        seen = []

        def look():
            if x._loop is None:
                QTimer.singleShot(10, look)
                return
            seen.append(x.band_text.text())
            x.buttons[key].click()
        QTimer.singleShot(10, look)
        return seen

    def files(self, folder):
        return {f.name: f.read_bytes() for f in sorted(folder.iterdir())}


class SameBytes(Base):

    def compare(self, name='pièce 1.nc'):
        a, b = self.dir / 'x' / 'prog', self.dir / 'y' / 'prog'
        for d in (a, b):
            d.mkdir(parents=True, exist_ok=True)
            for f in d.iterdir():
                f.unlink()
        done = self.popups(a / name)
        said = done.call_args.args[2]
        x = self.window()
        x.edit.setText(str(b / name))
        x.write()
        self.assertTrue(x.reported, x.band_text.text())
        one, two = self.files(a), self.files(b)
        self.assertTrue(one)
        self.assertEqual(one, two)
        for line in said.replace(str(a), str(b)).splitlines():           # le même compte rendu, ligne à ligne
            self.assertIn(line.strip(), x.text.toPlainText())
        return one

    def test_one_file_its_sub_program_and_its_image(self):
        got = self.compare()
        self.assertEqual(sorted(got), ['pièce 1.nc', 'pièce 1.png', 'pièce 1_sous.nc'])
        self.assertIn(b'\r\n', got['pièce 1.nc'])
        self.assertIn('é'.encode('cp1252'), got['pièce 1.nc'])

    def test_one_file_per_path_oriented_with_its_origin(self):
        s = self.p.setup()
        s.program_group, s.output_orient, s.program_zero = 'parcours', 'r90h', 'plaque_hg'
        self.p.save(s)
        got = self.compare()
        self.assertGreater(len([n for n in got if n.endswith('.nc')]), 2)

    def test_retouched_by_hand(self):
        self.p.compute()
        self.w.show_program()
        app.processEvents()
        prog = self.w.program_panel
        self.addCleanup(prog.timer.stop)
        prog.refresh()
        prog.set_editing(True)
        prog.text.appendPlainText('(ajout)')
        got = self.compare()
        self.assertTrue(any(b'(ajout)' in data for data in got.values()))

    def test_panels(self):
        from vectordrive.cam import panels as PN
        tps = self.p.current_paths()
        rects = PN.plan((0, 0, 120, 80), 60, 80)
        values, bounds = {'overlap': 0.0, 'origin': 'bottom_left'}, (0, 0, 120, 80)
        a, b = self.dir / 'a' / 'p', self.dir / 'b' / 'p'
        a.mkdir(parents=True), b.mkdir(parents=True)
        with mock.patch('vectordrive.ui.reveal.done_message', return_value=None):
            self.assertTrue(self.p.write_panels(self.KEY, tps, rects, values, str(a / 'z.nc'), bounds))
        x = self.window(self.WW.Panels(self.p, self.KEY, tps, rects, values, bounds, 'z'))
        x.edit.setText(str(b / 'z.nc'))
        x.write()
        self.assertTrue(x.reported, x.band_text.text())
        one, two = self.files(a), self.files(b)
        one.pop('z_panneaux.txt'), two.pop('z_panneaux.txt')             # (son heure)
        self.assertGreaterEqual(len(one), 2)
        self.assertEqual(one, two)
        y = self.window(self.WW.Panels(self.p, self.KEY, tps, rects, values, bounds, 'z'))   # déjà là : dit
        (b / 'z_P01.nc').write_bytes(b'garde')
        y.edit.setText(str(b / 'z.nc'))
        seen = self.answer(y, '')
        y.write()
        self.assertIn('z_P01.nc', seen[0])
        self.assertEqual((b / 'z_P01.nc').read_bytes(), b'garde')


class Overview(Base):

    def test_everything_in_one_window(self):
        with mock.patch.object(QFileDialog, 'getSaveFileName', side_effect=AssertionError('fenêtre à part')), \
                mock.patch.object(QMessageBox, 'exec', side_effect=AssertionError('fenêtre à part')):
            x = self.window()
            self.assertEqual((x.size().width(), x.size().height()), (self.w.width(), self.w.height()))
            rows = [[x.table.item(r, c).text() for c in range(3)] for r in range(x.table.rowCount())]
            self.assertEqual([r[0] for r in rows], ['Op 1', 'Op 2', 'Op 3'])
            self.assertIn('Inactive', rows[2][2])
            self.assertIn('Calculée', rows[0][2])
            self.assertIn('Zéro du programme', x.text.toPlainText())     # le contrôle, là
            self.assertEqual(pathlib.Path(x.edit.text()).parent, self.dir)
            self.assertTrue(x.go.isEnabled())
            self.assertEqual(list(self.dir.iterdir()), [])               # rien d'écrit encore
            x.write()
        self.assertTrue(x.reported)
        self.assertTrue(x.folder_btn.isVisibleTo(x))
        self.assertIn('Programme écrit', x.text.toPlainText())
        self.assertIn('avis du post', x.text.toPlainText())
        self.assertEqual({b.value() for b in x.bars.values()}, {1000})
        with mock.patch('vectordrive.ui.reveal.reveal', return_value=True) as shown:
            self.assertTrue(x.open_folder())
        self.assertEqual(shown.call_args.args[0].parent, self.dir)

    def test_inactive_operation_switched_on_there(self):
        x = self.window()
        x.table.item(2, 0).setCheckState(Qt.CheckState.Checked)
        self.assertTrue(self.p.setup().operations[2].enabled)
        self.assertFalse(x.go.isEnabled())                               # pas avant d'être recalculé et recontrôlé
        x.prepare()
        self.assertIn('Calculée', x.table.item(2, 2).text())
        x.write()
        out = next(f for f in self.dir.iterdir() if f.suffix == '.nc' and 'sous' not in f.name)
        self.assertIn('(T ', out.read_text('cp1252'))
        self.assertEqual(out.read_text('cp1252').count('(T '), 3)

    def test_overwriting_is_asked_once_with_every_file(self):
        x = self.window()
        out = self.dir / 'p.nc'
        for n in ('p.nc', 'p_sous.nc', 'p.png'):
            (self.dir / n).write_bytes(b'avant')
        x.edit.setText(str(out))
        x.show_files()
        self.assertIn('existe déjà', x.files.text())
        seen = self.answer(x, '')
        x.write()
        self.assertEqual(len(seen), 1)
        for n in ('p.nc', 'p_sous.nc', 'p.png'):
            self.assertIn(n, seen[0])
            self.assertEqual((self.dir / n).read_bytes(), b'avant')
        self.assertFalse(x.reported)
        self.answer(x, 'oui')
        x.write()
        self.assertTrue(x.reported)
        self.assertNotEqual(out.read_bytes(), b'avant')
        self.assertIn('Fichiers remplacés', x.text.toPlainText())

    def test_paths_that_cannot_be_written(self):
        x = self.window()
        for bad in ('', str(self.dir / 'pas là' / 'p.nc'), str(self.dir / 'a?b.nc'), str(self.dir)):
            x.edit.setText(bad)
            x.write()
            self.assertFalse(x.reported, bad)
            self.assertTrue(x.band_text.text(), bad)
        self.assertEqual(list(self.dir.iterdir()), [])
        x.edit.setText('piece 12.5')                                     # un nom seul : le dossier proposé, l'extension
        self.assertEqual(x.resolved(), (str(self.dir / 'piece 12.5.nc'), ''))
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(str(self.dir / 'q.nc'), '')) as ask:
            x.choose()
        self.assertEqual(ask.call_args.kwargs['options'], QFileDialog.Option.DontConfirmOverwrite)
        x.prepare()                                                      # gardé après un nouveau calcul
        self.assertEqual(x.edit.text(), str(self.dir / 'q.nc'))

    def test_an_error_while_writing_is_said(self):
        x = self.window()
        x.edit.setText(str(self.dir / 'p.nc'))
        with mock.patch('vectordrive.cam.post.write_text', side_effect=PermissionError('verrouillé')):
            x.write()
        self.assertFalse(x.reported)
        self.assertIn('verrouillé', x.band_text.text())
        self.assertTrue(x.go.isEnabled())


class Checks(Base):

    def report(self, x, blocking=False, locked=()):
        from vectordrive.cam import preflight as PF
        rep = PF.Report()
        if blocking:
            rep.notes.append((PF.BLOQUANT, 'trop profond'))
        rep.locked = list(locked)
        return types.SimpleNamespace(kind='rapport', report=rep, texts=[], missing=False)

    def test_blocking_points_need_a_will(self):
        with mock.patch.object(self.p, 'preflight_data', side_effect=lambda *a: self.report(None, True)):
            x = self.window()
        self.assertIn('trop profond', x.text.toPlainText())
        self.assertIn('quand même', x.go.text())
        self.assertFalse(x.go.isDefault())                               # Entrée : renoncer, pas écrire
        self.assertTrue(x.cancel.isDefault())

    def test_a_locked_output_stays_locked(self):
        for data in (self.report(None, True, ['rapide']),
                     types.SimpleNamespace(kind='rapides', report=None, texts=['rapide'], missing=False),
                     types.SimpleNamespace(kind='annulee', report=None, texts=[], missing=False)):
            with mock.patch.object(self.p, 'preflight_data', return_value=data):
                x = self.window()
            self.assertFalse(x.go.isEnabled(), data.kind)
            x.write()                                                    # même appelée : rien
            self.assertFalse(x.reported)
            self.assertEqual(list(self.dir.iterdir()), [])

    def test_the_real_rapid_check_locks_the_window_and_the_popups(self):
        from vectordrive.cam import rapid_check as RC
        issue = [RC.Issue('erreur', detail='rapide dans la matière')]
        with mock.patch.object(RC, 'block_mode', return_value='tous'), \
                mock.patch.object(self.p, 'rapid_issues', return_value=issue):
            tps = self.p.current_paths()
            self.assertFalse(self.p.preflight(tps, exec_dialog=False))
            x = self.window()
            self.assertTrue(x.locked())
            self.w.settings.setValue('fao/verifier', False)              # vérification coupée : pareil
            self.assertFalse(self.p.preflight(tps, exec_dialog=False))
            self.assertTrue(self.window().locked())
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_check_off_for_next_time_only_when_written(self):
        x = self.window()
        x.skip.setChecked(True)
        self.assertTrue(self.p.preflight_enabled())
        x.reject()
        self.assertTrue(self.p.preflight_enabled())
        y = self.window()
        y.skip.setChecked(True)
        y.write()
        self.assertTrue(y.reported)
        self.assertFalse(self.p.preflight_enabled())


class Leaving(Base):

    def test_closing_writes_nothing(self):
        x = self.window()
        x.close()
        self.assertFalse(x.isVisible())
        self.assertFalse(x.reported)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_a_long_check_stays_alive_and_is_cancelled(self):
        from vectordrive.cam import preflight as PF
        from vectordrive.core import progress as P
        ticks, state = [], []

        def slow(*_a, **_k):
            for i in range(4000):
                P.step(i, 4000)
                time.sleep(0.01)
            raise AssertionError('pas annulé')
        beat = QTimer()
        beat.timeout.connect(lambda: ticks.append(1))
        beat.start(20)
        x = self.window(prepare=False)

        limit = time.monotonic() + 20

        def stop():
            if x.bars['controle'].value() <= 0 and time.monotonic() < limit:    # pas encore affiché : poste chargé
                QTimer.singleShot(20, stop)
                return
            state.append((x.bars['controle'].value() > 0, x.go.isEnabled(), x.cancel.isEnabled(),
                          x.lets(x.cancel, QEvent(QEvent.Type.MouseButtonPress)),
                          x.lets(x.go, QEvent(QEvent.Type.MouseButtonPress))))
            x.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        QTimer.singleShot(500, stop)
        with mock.patch.object(PF, 'inspect', slow):
            x.prepare()
        beat.stop()
        self.assertEqual(state, [(True, False, True, True, False)])
        self.assertGreater(len(ticks), 5)                                # l'interface vit pendant le contrôle
        self.assertTrue(x.isVisible())                                   # Échap arrête le calcul, pas la fenêtre
        self.assertFalse(x.go.isEnabled())
        self.assertIn('annulé', x.states['controle'].text())
        x.prepare()                                                      # « Recalculer »
        self.assertTrue(x.go.isEnabled())

    def test_writing_cannot_be_cut(self):
        x = self.window()
        x.edit.setText(str(self.dir / 'p.nc'))
        from vectordrive.cam import post
        import threading
        real, seen, begun, asked = post.write_text, [], threading.Event(), threading.Event()
        limit = time.monotonic() + 20

        def slow(path, *a, **k):                                         # l'écriture dure jusqu'à la demande d'arrêt
            begun.set()
            asked.wait(20)
            return real(path, *a, **k)

        def press():
            if not begun.is_set() and time.monotonic() < limit:          # le programme se calcule encore
                QTimer.singleShot(20, press)
                return
            seen.append(x.cancel.isEnabled())
            x.reject()
            asked.set()
        QTimer.singleShot(150, press)
        with mock.patch.object(post, 'write_text', slow):
            x.write()
        self.assertTrue(x.reported)
        self.assertEqual(len(list(self.dir.iterdir())), 3)
        self.assertEqual(seen, [False])


class Entries(Base):

    def test_offscreen_and_asked(self):
        self.assertFalse(self.WW.wanted())                               # hors écran : pas de fenêtre modale
        self.assertTrue(self.WW.wanted(True))
        with mock.patch.object(self.WW, 'write_program') as opened:
            self.p.post_process(window=True)
        opened.assert_called_once()

    def test_every_entry_opens_it(self):
        from vectordrive.ui import u01_dialog
        with mock.patch.object(self.WW, 'wanted', lambda window=None: True), \
                mock.patch.object(self.WW, 'write_program') as opened:
            self.w.A['cam_post'].trigger()                               # ruban
            self.w.program_panel.save()                                  # fenêtre Programme
            u01_dialog.run_command(self.w, 'ecrire')                     # réglages U01
        self.assertEqual(opened.call_count, 3)

    def test_the_modal_loop_starts_by_itself_and_ends(self):
        def finish():
            x = next((w for w in app.topLevelWidgets() if isinstance(w, self.WW.WriteWindow) and w.isVisible()), None)
            if x is None or x.job is None or x._busy:
                QTimer.singleShot(20, finish)
                return
            x.edit.setText(str(self.dir / 'p.nc'))
            x.go.click()
            x.cancel.click()
        QTimer.singleShot(20, finish)
        self.p.post_process(window=True)
        self.assertTrue((self.dir / 'p.nc').is_file())
        from vectordrive.ui import progress
        self.assertEqual(progress.HOSTS, [])

    def test_a_machine_with_its_own_export(self):
        from vectordrive.plugins import REGISTRY
        from vectordrive.ui.reveal import done_message
        store = {'dossier': str(self.dir)}

        def export(cam, tps, setup):
            f = pathlib.Path(store['dossier']) / 'travail.job'
            f.write_text(str(len(tps)))
            done_message(cam, 'Travail', 'Travail écrit : travail.job', f)
            return True

        def folder(_cam, value=None):
            if value is not None:
                store['dossier'] = value
            return store['dossier']
        export.dossier_ecriture = folder
        with mock.patch.dict(REGISTRY.post_exports, {self.KEY: export}):
            x = self.window()
            self.assertEqual(x.edit.text(), str(self.dir))
            self.assertFalse((self.dir / 'travail.job').exists())
            other = self.dir / 'autre'
            other.mkdir()
            x.edit.setText(str(other))
            x.write()
        self.assertTrue(x.reported)
        self.assertTrue((other / 'travail.job').is_file())
        self.assertIn('Travail écrit', x.text.toPlainText())

    def test_nothing_to_write_is_said_there(self):
        s = self.p.setup()
        for o in s.operations:
            o.enabled = False
        self.p.save(s)
        self.p.toolpaths = []
        x = self.window()
        self.assertFalse(x.go.isEnabled())
        self.assertIn('Aucune opération active', x.band_text.text())
        x.activate_all()
        x.prepare()
        self.assertTrue(x.go.isEnabled())

    def test_the_tapping_programs(self):
        written = []

        class Dialog:
            info = types.SimpleNamespace(text=lambda: 'fait')

            def _last_folder(self):
                return ''

            def write_programs(inner, folder, key, confirm=None):
                if not confirm([os.path.join(folder, 'M4.nc')]):
                    return []
                written.append((folder, key))
                return [os.path.join(folder, 'M4.nc')]
        x = self.window(self.WW.Tapping(self.p, Dialog(), 'iso'))
        x.write()
        self.assertFalse(written)                                        # pas de dossier : rien
        x.edit.setText(str(self.dir))
        self.answer(x, 'oui')
        x.write()
        self.assertEqual(written, [(str(self.dir), 'iso')])


def drive(test, start, *acts):
    """`start()` ouvre la fenêtre et sa boucle ; chaque `acts(fenêtre)` à son tour, dès qu'elle est prête ; puis fermée.
    Une fenêtre du système ou une question à part fait échouer l'essai."""
    WW, got, todo = window_module(), [], list(acts)

    def look():
        x = next((t for t in app.topLevelWidgets() if isinstance(t, WW.WriteWindow) and t.isVisible()), None)
        ready = x is not None and (x._loop is not None or not x._busy and (x.job is not None or x.reported))
        if not ready:
            QTimer.singleShot(20, look)
            return
        if len(todo) > 1:                                # (la réponse à une question relance la suite)
            QTimer.singleShot(20, look)
        try:
            got.append(todo.pop(0)(x))
        finally:
            if not todo:
                x.done_with()
    QTimer.singleShot(20, look)
    bad = AssertionError('fenêtre à part')
    with mock.patch.object(WW, 'wanted', lambda window=None: True), \
            mock.patch.object(QFileDialog, 'getSaveFileName', side_effect=bad), \
            mock.patch.object(QMessageBox, 'question', side_effect=bad), \
            mock.patch.object(QMessageBox, 'exec', side_effect=bad):
        start()
    test.assertEqual(todo, [])
    return got


class TheLayer(unittest.TestCase):
    """Le programme U01 retouché dans son calque : la question est dans la fenêtre, le texte écrit tel quel."""

    def test_retouched_layer(self):
        from tests import test_round1301 as T
        window_module()
        T.Window.setUpClass()
        self.addCleanup(T.Window.tearDownClass)
        case = T.Window('test_post_process_of_a_retouched_layer_asks_too')
        self.addCleanup(case.doCleanups)
        case.setUp()
        mock.patch.stopall()                             # (son avancement remplacé : ici, le vrai)
        _R, U = T.robocut_machine(self)
        F, w = T.fu(), case.w
        doc, _op = case.wire_doc(U.KEY)
        cp = w.cam_panel
        cp.refresh()
        cp.compute()
        layer = F.main_layers(doc)[-1]
        text = F.record(layer)['texte'].replace('S1', 'S4')
        F.set_text(doc, layer, text)
        target = pathlib.Path(tempfile.mkdtemp()) / 'O66.U01'

        def write(x):
            x.edit.setText(str(target))
            x.write()
            return x.reported
        asked, done = drive(self, cp.post_process, lambda x: x.buttons['calque'].click(), write)
        self.assertTrue(done)
        self.assertEqual(target.read_bytes(), text.replace('\n', '\r\n').encode('ascii'))
        self.assertEqual(F.record(layer)['chemin'], str(target))


class TheProduction(unittest.TestCase):
    """La gamme : la vérification et l'écriture dans la fenêtre, les mêmes fichiers."""

    def test_same_files_and_nothing_replaced_unsaid(self):
        from tests import test_round1281 as T
        window_module()
        T.Window.setUpClass()
        self.addCleanup(T.Window.tearDownClass)
        case = T.Window('test_build_and_write_from_the_window')
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        case.setUp()
        d = case.p.production_dialog(exec_dialog=False)
        out = pathlib.Path(tempfile.mkdtemp())           # le même dossier : le principal cite celui des autres
        case.build(d, str(out))
        paths = mock.patch.object(case.p, 'current_paths', return_value=T.paths_for(case.a, case.b))
        with paths, mock.patch.object(case.p, 'preflight', return_value=True):
            d.run(write=True, window=False)
        before = {f.name: f.read_bytes() for f in out.iterdir()}
        for f in list(out.iterdir()):
            f.unlink()
        clean = types.SimpleNamespace(kind='', report=None, texts=[], missing=False)
        with paths, mock.patch.object(case.p, 'preflight_data', return_value=clean) as check:
            shown, = drive(self, lambda: d.run(write=True), lambda x: (x.write(), x.reported, x.edit.isReadOnly()))
            self.assertEqual(shown[1:], (True, True))
            self.assertEqual(sorted(n for n, _t in check.call_args.args[2]), ['Main.prg', 'evidement.prg', 'logo.prg'])
            after = {f.name: f.read_bytes() for f in out.iterdir()}
            stamp = re.compile(rb'\A[^\r\n]*\d\d:\d\d(:\d\d)?')          # la ligne d'en-tête, datée : elle seule
            self.assertEqual({n: stamp.sub(b'date', t) for n, t in before.items()},
                             {n: stamp.sub(b'date', t) for n, t in after.items()})
            (out / 'logo.prg').write_bytes(b'autre')     # écrit par quelqu'un d'autre : demandé, gardé si refusé

            def refuse(x):
                QTimer.singleShot(200, lambda: x.buttons[''].click())
                x.write()
                return x.reported
            self.assertEqual(drive(self, lambda: d.run(write=True), refuse), [False])
        self.assertEqual((out / 'logo.prg').read_bytes(), b'autre')
        self.assertIn('abandonnée', d.report.toPlainText())


if __name__ == '__main__':
    unittest.main()
