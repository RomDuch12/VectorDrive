"""Round form3 (demande du 01/12) : « Recherche de formes : priorité basse à l'indexage, garder les perfs pour le reste
de l'appli. Possibilité de chercher que parmi une sélection de dossiers. Fenetre choix des dossiers à indexer : on doit
pouvoir faire une sélection multiple; »

- la mise à jour de l'index lit les fichiers dans un processus à part, de priorité basse (`ProcessReader`), jamais
  dans le fil de l'interface ; Annuler l'arrête aussitôt ; lu dans un fil (lecteur donné), une pause après chaque
  fichier ;
- « Chercher dans » : la recherche ne regarde que les dossiers indexés cochés (retenu, tous d'office) ;
- la fenêtre d'ajout choisit plusieurs dossiers d'un coup ; « Retirer » retire tous les dossiers sélectionnés.

Aucune fenêtre n'est ouverte (`exec`) : la fenêtre des dossiers est faite et rendue (`exec_dialog=False`), les menus
construits (`exec_menu=False`)."""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rform3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QItemSelectionModel, Qt  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QApplication, QFileDialog, QListView, QTreeView  # noqa: E402

from vectordrive.core import geom, progress  # noqa: E402
from vectordrive.core import shape_index as SI  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE_PROC = 'avant : les fichiers de l’index étaient lus dans un fil du programme, à la priorité de l’interface'
BEFORE_SCOPE = 'avant : la recherche regardait toujours tous les dossiers indexés'
BEFORE_MULTI = 'avant : un seul dossier ajouté ou retiré à la fois'
EXTENDED = QAbstractItemView.SelectionMode.ExtendedSelection


def pump(n=6):
    for _ in range(n):
        app.processEvents()


def tmp(case) -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, d, True)
    return d


def square(x0, y0, x1, y1):
    return Shape(path=geom.Path([geom.rect(x0, y0, x1, y1)]), tool=1)


def drawing(path, *items):
    from vectordrive.io import registry
    doc = Document()
    for it in items:
        doc.add(it)
    registry.save_document(doc, str(path))
    return path


def drawings(root):
    """Deux carrés et un rond (vdz)."""
    drawing(root / 'carre.vdz', square(0, 0, 20, 20))
    drawing(root / 'carre2.vdz', square(5, 5, 40, 40))
    drawing(root / 'rond.vdz', Shape(path=geom.Path([geom.circle((0, 0), 15)]), tool=1))
    return root


# --- le cœur : priorité basse --------------------------------------------------------------------------------------
class LowPriority(unittest.TestCase):
    def setUp(self):
        self.root = drawings(tmp(self))
        self.idx = SI.ShapeIndex(tmp(self) / 'formes_index.json')

    def job(self, **kw):
        try:
            return SI.IndexJob(self.idx, [self.root], SI.DEFAULT_EXTS, SI.Params(), **kw)
        except TypeError as ex:
            raise AssertionError(BEFORE_PROC) from ex

    def test_files_described_off_the_main_thread(self):
        seen = []

        def describer(path, params):                     # (injectée : là où le travail lourd se fait)
            seen.append(threading.current_thread())
            return SI.describe(SI.read_drawing(path), params)
        job = self.job(describer=describer).start()
        self.assertTrue(job.wait(60))
        self.assertIsNone(job.error)
        self.assertEqual(job.result['lus'], 3)
        self.assertEqual(len(seen), 3)
        self.assertTrue(all(t is not threading.main_thread() for t in seen), 'jamais dans le fil de l’interface')
        self.assertEqual({t.name for t in seen}, {'vd-index-formes'})
        self.assertEqual(len(self.idx.records(SI.Params())), 3)

    def test_default_update_uses_a_low_priority_process(self):
        self.assertTrue(SI.PROCESS if hasattr(SI, 'PROCESS') else False, BEFORE_PROC)
        self.assertIsInstance(self.job().describer, SI.ProcessReader, 'sans lecteur donné : le processus')
        self.assertIsNone(self.job(reader=SI.read_drawing).describer, 'un lecteur donné : dans le fil')
        (self.root / 'abime.vdz').write_bytes(b'pas un dessin')     # illisible : dit par le processus, qui reste
        reader = SI.ProcessReader()
        self.addCleanup(reader.kill)
        job = self.job(describer=reader).start()
        self.assertTrue(job.wait(180), 'le processus de lecture a répondu')
        self.assertIsNone(job.error)
        self.assertEqual((job.result['lus'], job.result['illisibles']), (4, 1))
        self.assertFalse(reader.fallback, 'lus par le processus, pas dans le fil')
        self.assertEqual(reader.ok, 4)
        bad = self.idx.files[SI.key_of(self.root / 'abime.vdz')]
        self.assertIn('error', bad)
        self.assertTrue(bad['error'].startswith('UnreadableFile : '), ('comme lu dans le fil', bad['error']))
        for rec in self.idx.records(SI.Params()):        # la même fiche que lue ici
            here = SI.describe(SI.read_drawing(rec['path']), SI.Params())
            self.assertEqual(rec['sig'], here['sig'])
            self.assertEqual(rec['sketch'], here['sketch'])
        info, mine = reader.probe(), SI.priority()
        self.assertNotEqual(info['pid'], os.getpid(), 'un autre processus')
        if sys.platform == 'win32':
            self.assertEqual(info['class'], SI.IDLE_PRIORITY_CLASS, 'priorité basse (classe « inactive »)')
            self.assertNotEqual(mine['class'], SI.IDLE_PRIORITY_CLASS, 'l’interface garde sa priorité')
            if info['io'] is not None:
                self.assertEqual(info['io'], 0, 'ses lectures du disque en arrière-plan (très basse)')
                self.assertGreater(mine['io'], 0, 'pas celles de l’interface')
        else:
            self.assertGreater(info['nice'], mine['nice'])
        reader.close()
        self.assertIsNone(reader._pool, 'rendu à la fin')

    def test_cancel_stops_the_reader_process_at_once(self):
        if not hasattr(SI, 'ProcessReader'):
            raise AssertionError(BEFORE_PROC)
        reader = SI.ProcessReader()
        self.addCleanup(reader.kill)
        reader.probe()                                   # (lancé)
        procs = list(reader._pool._processes.values())
        self.assertEqual(len(procs), 1, 'un seul processus de lecture')
        task, box = progress.Task('essai'), {}

        def work():
            token = progress.attach(task)
            try:
                reader.submit(time.sleep, 60)            # un fichier qui se lit très lentement
            except progress.Cancelled:
                box['cancelled'] = True
            finally:
                progress.detach(token)
        t = threading.Thread(target=work, daemon=True)
        t.start()
        time.sleep(0.5)
        t0 = time.monotonic()
        task.cancel()
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertTrue(box.get('cancelled'))
        self.assertLess(time.monotonic() - t0, 5, 'sans attendre la fin du fichier')
        procs[0].join(10)
        self.assertFalse(procs[0].is_alive(), 'le processus arrêté')
        with self.assertRaises(progress.Cancelled):      # plus rien n'est lu ensuite
            reader(str(self.root / 'carre.vdz'), SI.Params())

    def test_kill_racing_a_submit_is_a_cancel(self):
        if not hasattr(SI, 'ProcessReader'):
            raise AssertionError(BEFORE_PROC)
        reader = SI.ProcessReader()

        class ShutPool:                                  # Annuler arrive entre la création et l'envoi
            _broken = False

            def submit(self, *a):
                reader.killed = True
                raise RuntimeError('cannot schedule new futures after shutdown')
        reader._pool = ShutPool()
        with self.assertRaises(progress.Cancelled, msg='avant : ReaderLost, la fiche gardée « illisible »'):
            reader.submit(time.sleep, 1)
        other = SI.ProcessReader()                       # `kill` attend le verrou de l'envoi
        other._lock.acquire()
        t = threading.Thread(target=other.kill, daemon=True)
        t.start()
        time.sleep(0.3)
        self.assertTrue(t.is_alive(), 'kill attend la fin de l’envoi en cours')
        self.assertFalse(other.killed)
        other._lock.release()
        t.join(5)
        self.assertTrue(other.killed)

    def test_lost_reader_file_read_again_next_time(self):
        if not hasattr(SI, 'ReaderLost'):
            raise AssertionError(BEFORE_PROC)
        lost = str(self.root / 'carre.vdz')

        def describer(path, params):                     # processus tué (mémoire, antivirus) sur ce fichier
            if path == lost:
                raise SI.ReaderLost('processus de lecture arrêté (BrokenProcessPool)')
            return SI.describe(SI.read_drawing(path), params)
        st = self.idx.update([self.root], SI.DEFAULT_EXTS, SI.Params(), describer=describer)
        self.assertEqual((st['lus'], st['illisibles']), (2, 1))
        self.assertNotIn(SI.key_of(lost), self.idx.files, 'aucune fiche « illisible » gardée pour de bon')
        st = self.idx.update([self.root], SI.DEFAULT_EXTS, SI.Params(),
                             describer=lambda p, prm: SI.describe(SI.read_drawing(p), prm))
        self.assertEqual((st['lus'], st['gardes']), (1, 2), 'relu à la mise à jour suivante')
        self.assertTrue(self.idx.files[SI.key_of(lost)].get('sig'))

    def test_exit_without_close_does_not_wait_for_the_reader(self):
        if not hasattr(SI, 'ProcessReader'):
            raise AssertionError(BEFORE_PROC)
        root = pathlib.Path(__file__).resolve().parents[1]
        script = tmp(self) / 'sortie.py'
        script.write_text('\n'.join([
            'import sys, threading, time',
            f'sys.path.insert(0, {str(root)!r})',
            "if __name__ == '__main__':",
            '    import tests',
            '    from vectordrive.core import shape_index as SI',
            '    r = SI.ProcessReader()',
            "    print('pid', r.probe()['pid'], flush=True)",
            '    threading.Thread(target=lambda: r.submit(time.sleep, 120), daemon=True).start()',
            '    time.sleep(1)',
            "    print('fin', flush=True)",
            '']), encoding='utf-8')
        import subprocess
        proc = subprocess.Popen([sys.executable, str(script)], cwd=str(root), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding='utf-8', errors='replace')
        self.addCleanup(proc.stdout.close)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        lines = []
        for line in proc.stdout:                         # jusqu'à « fin » : la sortie commence là
            lines.append(line.strip())
            if line.strip() == 'fin':
                break
        t0 = time.monotonic()
        self.assertIn('fin', lines, lines)
        try:
            code = proc.wait(timeout=30)
        except subprocess.TimeoutExpired as ex:
            raise AssertionError('avant : la sortie attendait la fin du fichier en cours (120 s)') from ex
        self.assertLess(time.monotonic() - t0, 10, 'la sortie n’attend pas le fichier en cours')
        self.assertEqual(code, 0)

    def test_job_cancel_kills_its_reader(self):
        class Fake:
            killed = 0

            def __call__(self, path, params):
                return SI.describe(SI.read_drawing(path), params)

            def kill(self):
                self.killed += 1
        fake = Fake()
        job = self.job(describer=fake)
        job.cancel()
        self.assertEqual(fake.killed, 1, 'Annuler arrête aussitôt le processus de lecture')
        self.assertTrue(job.task.cancelled.is_set())

    def test_thread_mode_pauses_after_each_file(self):
        if not hasattr(SI, '_pause'):
            raise AssertionError(BEFORE_PROC)
        with mock.patch.object(SI, '_pause') as pause:
            st = self.idx.update([self.root], SI.DEFAULT_EXTS, SI.Params(), reader=SI.read_drawing)
        self.assertEqual(st['lus'], 3)
        self.assertEqual(pause.call_count, 3, 'lu dans le fil : l’interface reprend la main après chaque fichier')
        with mock.patch.object(SI, '_pause') as pause:   # avec un processus : pas de pause (rien à rendre)
            self.idx.update([self.root], SI.DEFAULT_EXTS, SI.Params(points=32),
                            describer=lambda p, prm: SI.describe(SI.read_drawing(p), prm))
        pause.assert_not_called()

    def test_reader_lost_and_fallback(self):
        if not hasattr(SI, 'ProcessReader'):
            raise AssertionError(BEFORE_PROC)
        path = str(self.root / 'carre.vdz')
        never = SI.ProcessReader()                       # le processus ne se lance pas sur ce poste
        never.submit = mock.Mock(side_effect=SI.ReaderLost('pas de processus'))
        with mock.patch.object(SI, '_pause') as pause:
            got = never(path, SI.Params())
        self.assertTrue(never.fallback, 'lu dans le fil')
        self.assertEqual(got['sig'], SI.describe(SI.read_drawing(path), SI.Params())['sig'])
        pause.assert_called_once()
        crashed = SI.ProcessReader()                     # il a déjà lu : ce fichier l'a arrêté
        crashed.ok = 2
        crashed.submit = mock.Mock(side_effect=SI.ReaderLost('arrêté'))
        with self.assertRaises(SI.ReaderLost):
            crashed(path, SI.Params())
        self.assertFalse(crashed.fallback, 'jamais dans le fil un fichier qui fait tomber le lecteur')

    def test_lower_priority_never_raises(self):
        if not hasattr(SI, 'lower_priority'):
            raise AssertionError(BEFORE_PROC)
        with mock.patch.object(SI, '_kernel32', side_effect=OSError('refusé')), \
                mock.patch.object(SI.os, 'nice', side_effect=OSError('refusé'), create=True):
            done = SI.lower_priority()
        self.assertFalse(any(done.values()))


# --- le panneau --------------------------------------------------------------------------------------------------
class PanelBase(unittest.TestCase):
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
        from vectordrive.ui import shape_search as SS
        self.SS = SS
        self.idx = SI.ShapeIndex(tmp(self) / 'formes_index.json')
        p = mock.patch.object(SS, 'index', lambda: self.idx)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.forget)

    def forget(self):
        w = self.w
        w.dock_shapes.hide()                             # (masqué : retenu ; avant que les réglages soient retirés)
        pump()
        job = getattr(w, '_shape_job', None)
        if job is not None:
            job.cancel()
            job.wait(10)
            w._shape_job = None
        for k in list(w.settings.allKeys()):
            if k.startswith('formes/'):
                w.settings.remove(k)
        p = getattr(w, '_shape_panel', None)
        if p is not None:
            p._dirty_keys.clear()
            p._load()
        pump()

    def panel(self, page='recherche'):
        p = self.w.shape_search_dialog(page, exec_dialog=False)
        p._load()                                        # (les réglages de l'essai relus)
        return p


class Scope(PanelBase):
    def test_search_only_in_checked_folders(self):
        w, SS = self.w, self.SS
        a, b = tmp(self), tmp(self)
        drawing(a / 'carre_a.vdz', square(0, 0, 20, 20))
        drawing(b / 'carre_b.vdz', square(5, 5, 40, 40))
        SS.set_folders(w.settings, [str(a), str(b)])
        self.idx.update([a, b], SI.DEFAULT_EXTS, SI.Params())
        p = self.panel()
        scope = getattr(p, 'scope', None)
        self.assertIsNotNone(scope, BEFORE_SCOPE)
        self.assertEqual([scope.item(i).text() for i in range(scope.count())], [str(a), str(b)])
        self.assertFalse(p.scope_box.isHidden(), 'montré dès deux dossiers')
        self.assertTrue(all(scope.item(i).checkState() == Qt.CheckState.Checked for i in range(2)), 'tous d’office')
        w.new_document()
        mine = square(100, 100, 130, 130)
        w.canvas.doc.add(mine)
        w.canvas.select([mine])
        p.source.setCurrentIndex(p.source.findData('selection'))

        def names():
            return sorted(pathlib.Path(r['path']).name for _s, r in p.search())
        self.assertEqual(names(), ['carre_a.vdz', 'carre_b.vdz'])
        scope.item(1).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(names(), ['carre_a.vdz'], 'seulement dans les dossiers cochés')
        self.assertIn('parmi 1 dessins', p.status.text())
        self.assertEqual(p.search_roots(), [str(a)])
        p.save()
        self.assertEqual(SS.excluded(w.settings), [str(b)], 'retenu')
        self.assertEqual(SS.search_folders(w.settings), [str(a)])
        self.assertEqual(SS.folders(w.settings), [str(a), str(b)], 'les dossiers indexés inchangés (l’assistant)')
        other = SS.ShapeSearchPanel(w)                   # une autre fenêtre : relu
        self.addCleanup(other.deleteLater)
        self.assertEqual(other.excluded_folders(), [str(b)])
        scope.item(0).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(p.search(), [])
        self.assertIn('Aucun dossier coché', p.status.text())
        p.check_scope(None)
        self.assertEqual(names(), ['carre_a.vdz', 'carre_b.vdz'])
        item = scope.item(1)
        m = p.scope_menu(scope.visualItemRect(item).center(), exec_menu=False)
        self.addCleanup(m.deleteLater)
        texts = [x.text() for x in m.actions()]
        self.assertIn('Chercher dans tous', texts)
        next(x for x in m.actions() if x.text() == 'Seulement dans la sélection').trigger()
        self.assertEqual(p.search_roots(), [str(b)])
        c = tmp(self)
        self.assertEqual(p.add_folders([str(c)]), 1)
        self.assertEqual(p.excluded_folders(), [str(a)], 'un dossier ajouté : coché ; les autres gardés')
        p.folder_list.clearSelection()
        for row in (0, 2):
            p.folder_list.item(row).setSelected(True)
        self.assertTrue(p.remove_folder())
        self.assertEqual(scope.count(), 1)
        self.assertTrue(p.scope_box.isHidden(), 'un seul dossier : rien à choisir')

    def test_one_folder_left_is_never_a_dead_end(self):
        w, SS = self.w, self.SS
        a, b = tmp(self), tmp(self)
        drawing(a / 'carre_a.vdz', square(0, 0, 20, 20))
        SS.set_folders(w.settings, [str(a), str(b)])
        self.idx.update([a, b], SI.DEFAULT_EXTS, SI.Params())
        p = self.panel()
        if not hasattr(p, 'scope'):
            raise AssertionError(BEFORE_SCOPE)
        p.scope.item(0).setCheckState(Qt.CheckState.Unchecked)       # A décoché…
        p.save()
        p.folder_list.clearSelection()
        p.folder_list.item(1).setSelected(True)
        self.assertTrue(p.remove_folder())                           # … puis B retiré : A seul, liste masquée
        self.assertTrue(p.scope_box.isHidden())
        self.assertEqual(p.search_roots(), [str(a)], 'un seul dossier : on y cherche')
        self.assertEqual(SS.search_folders(w.settings), [str(a)])
        w.new_document()
        mine = square(0, 0, 50, 50)
        w.canvas.doc.add(mine)
        w.canvas.select([mine])
        p.source.setCurrentIndex(p.source.findData('selection'))
        self.assertEqual([pathlib.Path(r['path']).name for _s, r in p.search()], ['carre_a.vdz'])
        self.assertNotIn('Aucun dossier coché', p.status.text())
        p.save()
        again = SS.ShapeSearchPanel(w)                               # au redémarrage aussi
        self.addCleanup(again.deleteLater)
        self.assertEqual(again.search_roots(), [str(a)])
        self.assertEqual(SS.excluded(w.settings), [], 'le seul restant (montré coché) : plus exclu')
        c = tmp(self)
        self.assertEqual(p.add_folders([str(c)]), 1)
        self.assertEqual(p.search_roots(), [str(a), str(c)])
        p._load()                                                    # relu : A ne redevient pas décoché
        self.assertEqual(p.excluded_folders(), [])
        self.assertEqual(p.search_roots(), [str(a), str(c)])

    def test_removed_then_added_again_comes_back_checked(self):
        w, SS = self.w, self.SS
        a, b = tmp(self), tmp(self)
        SS.set_folders(w.settings, [str(a), str(b)])
        p = self.panel()
        if not hasattr(p, 'scope'):
            raise AssertionError(BEFORE_SCOPE)
        p.scope.item(1).setCheckState(Qt.CheckState.Unchecked)
        p.save()
        self.assertEqual(SS.excluded(w.settings), [str(b)])
        p.folder_list.clearSelection()
        p.folder_list.item(1).setSelected(True)
        self.assertTrue(p.remove_folder())
        self.assertEqual(SS.excluded(w.settings), [], 'retiré : ôté du réglage')
        SS.set_folders(w.settings, [str(a)])
        w.settings.setValue(SS.KEY_SCOPE, json.dumps([str(b)]))     # (un réglage d'avant qui le cite encore)
        p._load()
        self.assertEqual(p.add_folders([str(b)]), 1)
        self.assertEqual(SS.excluded(w.settings), [], 'rajouté : ôté du réglage')
        p.save()
        again = SS.ShapeSearchPanel(w)                               # rechargé : coché
        self.addCleanup(again.deleteLater)
        self.assertEqual(again.excluded_folders(), [])
        self.assertEqual(again.search_roots(), [str(a), str(b)])

    def test_scope_written_only_when_changed(self):
        w, SS = self.w, self.SS
        a, b = tmp(self), tmp(self)
        SS.set_folders(w.settings, [str(a), str(b)])
        p = self.panel()
        if not hasattr(p, 'scope'):
            raise AssertionError(BEFORE_SCOPE)
        self.assertFalse(p.save(), 'rien changé : rien écrit')
        self.assertIsNone(w.settings.value(SS.KEY_SCOPE))
        self.assertEqual(p.add_folders([str(tmp(self))]), 1)
        self.assertFalse(p._dirty_keys, 'la liste refaite n’est pas un changement')
        p.scope.item(0).setCheckState(Qt.CheckState.Unchecked)
        self.assertIn(SS.KEY_SCOPE, p._dirty_keys)
        self.assertTrue(p.save())
        self.assertEqual(json.loads(w.settings.value(SS.KEY_SCOPE)), [str(a)])


class Folders(PanelBase):
    def test_dialog_multi_selection(self):
        p = self.panel('index')
        try:
            dlg = p.add_folders(exec_dialog=False)
        except AttributeError as ex:
            raise AssertionError(BEFORE_MULTI) from ex
        self.addCleanup(dlg.deleteLater)
        self.assertIsInstance(dlg, QFileDialog)
        self.assertFalse(dlg.isVisible(), 'jamais ouverte dans un essai')
        self.assertTrue(dlg.testOption(QFileDialog.Option.DontUseNativeDialog), 'celle du système n’en choisit qu’un')
        self.assertEqual(dlg.fileMode(), QFileDialog.FileMode.Directory)
        views = [dlg.findChild(QListView, 'listView'), dlg.findChild(QTreeView, 'treeView')]
        self.assertTrue(all(v is not None for v in views))
        self.assertEqual([v.selectionMode() for v in views], [EXTENDED, EXTENDED], 'sélection multiple')
        root = tmp(self)
        for n in ('x', 'y', 'z'):
            (root / n).mkdir()
        dlg.setDirectory(str(root))
        view = views[0]
        t0 = time.monotonic()
        while time.monotonic() - t0 < 10:                # (le contenu du dossier se lit en arrière-plan)
            pump(2)
            idx = view.rootIndex()
            if view.model().rowCount(idx) >= 3:
                break
            time.sleep(0.05)
        model, idx = view.model(), view.rootIndex()
        rows = {model.index(r, 0, idx).data(): model.index(r, 0, idx) for r in range(model.rowCount(idx))}
        self.assertEqual(sorted(rows), ['x', 'y', 'z'])
        sel = view.selectionModel()
        sel.select(rows['x'], QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        sel.select(rows['z'], QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        chosen = sorted(os.path.normcase(os.path.abspath(f)) for f in dlg.selectedFiles())
        self.assertEqual(chosen, [os.path.normcase(str(root / n)) for n in ('x', 'z')], 'deux dossiers d’un coup')
        self.assertEqual(p.add_folders(dlg.selectedFiles()), 2)
        self.assertEqual(sorted(os.path.normcase(f) for f in self.SS.folders(self.w.settings)), chosen)
        self.assertEqual(p.add_folders([str(root / 'x'), str(root / 'y')]), 1, 'ceux déjà là ignorés')

    def test_remove_several_at_once(self):
        w, SS = self.w, self.SS
        a, b, c = tmp(self), tmp(self), tmp(self)
        SS.set_folders(w.settings, [str(a), str(b), str(c)])
        p = self.panel('index')
        self.assertEqual(p.folder_list.selectionMode(), EXTENDED, BEFORE_MULTI)
        p.folder_list.item(0).setSelected(True)
        p.folder_list.item(2).setSelected(True)
        item = p.folder_list.item(2)
        m = p.folders_menu(p.folder_list.visualItemRect(item).center(), exec_menu=False)   # sur un sélectionné
        self.addCleanup(m.deleteLater)
        self.assertIn('Ajouter des dossiers…', [x.text() for x in m.actions()])
        next(x for x in m.actions() if x.text() == 'Retirer').trigger()
        self.assertEqual(SS.folders(w.settings), [str(b)], 'les deux sélectionnés retirés d’un coup')
        self.assertEqual(p.current_folders(), [str(b)])
        p.folder_list.clearSelection()
        self.assertFalse(p.remove_folder(), 'rien de sélectionné')
        SS.set_folders(w.settings, [str(a), str(b), str(c)])
        p._load()
        p.folder_list.item(1).setSelected(True)
        m2 = p.folders_menu(p.folder_list.visualItemRect(p.folder_list.item(0)).center(), exec_menu=False)
        self.addCleanup(m2.deleteLater)                  # sur un autre : lui seul
        self.assertEqual([it.text() for it in p.folder_list.selectedItems()], [str(a)])

    def test_update_from_panel_uses_the_process_reader(self):
        w, SS = self.w, self.SS
        root = drawings(tmp(self))
        SS.set_folders(w.settings, [str(root)])
        p = self.panel('index')
        gate, entered, made = threading.Event(), threading.Event(), []

        class Fake:                                      # (le vrai processus : essai LowPriority)
            def __init__(self):
                self.killed = False
                made.append(self)

            def __call__(self, path, params):
                entered.set()
                gate.wait(20)
                return SI.describe(SI.read_drawing(path), params)

            def kill(self):
                self.killed = True

            def close(self):
                pass
        if not hasattr(SI, 'ProcessReader'):
            raise AssertionError(BEFORE_PROC)
        with mock.patch.object(SI, 'ProcessReader', Fake):
            self.assertTrue(p.start_update())
        self.addCleanup(gate.set)
        self.assertTrue(entered.wait(20))
        job = w._shape_job
        self.assertIs(job.describer, made[0], 'sans lecteur donné : le processus de lecture')
        p.cancel_update()
        self.assertTrue(made[0].killed, 'Annuler l’arrête aussitôt')
        self.assertEqual(p.index_status.text(), 'Annulation… (l’index gardé)')
        gate.set()
        self.assertTrue(job.wait(30))
        p._poll()
        self.assertTrue(job.result['annule'])
        from types import SimpleNamespace                # lu dans le fil (repli) : pas d'arrêt immédiat promis
        w._shape_job = SimpleNamespace(running=True, describer=SimpleNamespace(fallback=True), cancel=lambda: None)
        try:
            p.cancel_update()
            self.assertEqual(p.index_status.text(), 'Annulation… (le fichier en cours est fini, l’index gardé)')
        finally:
            w._shape_job = None


if __name__ == '__main__':
    unittest.main()
