"""Round « rouvrir » (demande du 15/12 : « les lags de certaines fonctions qui donnent l'impression que vd ne répond
pas ») : les fenêtres de fichiers de Qt n'ouvrent plus les fichiers du dossier montré, ni le desktop.ini de ses
dossiers ; l'aperçu d'un fichier d'un partage se lit dans un fil. Aucun partage réel : tout est fabriqué."""
import gc
import inspect
import os
import pathlib
import shutil
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rouvrir.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QFileInfo, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QFileIconProvider, QLabel, QTreeView, QWidget  # noqa: E402

from vectordrive.core import netguard  # noqa: E402
from vectordrive.ui import recent, shape_search, symbols  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : Qt ouvrait chaque fichier du dossier dans le fil de l’interface'
NO_NATIVE = QFileDialog.Option.DontUseNativeDialog
PLAIN_FOLDERS = QFileDialog.Option.DontUseCustomDirectoryIcons
PNG = b'\x89PNG\r\n\x1a\n' + bytes(40)
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><path d="M0 0L9 0L9 9Z"/></svg>'


def wait(cond, secs=10.0) -> bool:
    end = time.monotonic() + secs
    while not cond() and time.monotonic() < end:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.005)
    return cond()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(recent.set_previews, recent.previews_on())
        self.addCleanup(symbols._PREVIEWS.clear)
        recent.set_previews(True)

    def drop(self, w):
        """La fenêtre rendue à Qt tout de suite (elle seule)."""
        w.deleteLater()
        QCoreApplication.sendPostedEvents(w, QEvent.Type.DeferredDelete.value)

    def open_box(self, folder=None):
        dlg = recent.open_file_dialog(None, 'Ouvrir', str(folder or self.tmp), 'Tous (*)')
        self.addCleanup(self.drop, dlg)
        return dlg

    def folders_box(self, folder=None):
        host = QWidget()
        host.win = types.SimpleNamespace(_last_dir=lambda _k: str(folder or self.tmp))
        self.addCleanup(self.drop, host)
        return shape_search.ShapeSearchPanel.folders_dialog(host)

    @staticmethod
    def rows(dlg) -> dict:
        """Nom → type, lus dans la liste de la fenêtre."""
        v = dlg.findChild(QTreeView, 'treeView')
        m, r = v.model(), v.rootIndex()
        return {m.index(i, 0, r).data(): m.index(i, 2, r).data() for i in range(m.rowCount(r))}


class Types(Base):
    def test_files_are_never_opened(self):
        # un contenu d'image sous un nom sans extension connue : le lire se verrait à son type
        for n in ('sans', 'inconnu.vdz', 'essai.zzz'):
            (self.tmp / n).write_bytes(PNG)
        dlg = self.open_box()
        self.assertTrue(wait(lambda: len(self.rows(dlg)) == 3), 'liste vide ou incomplète')
        got = self.rows(dlg)
        self.assertEqual(got['sans'], 'Fichier', BEFORE)
        self.assertEqual(got['essai.zzz'], 'Fichier ZZZ', BEFORE)
        self.assertEqual(got['inconnu.vdz'], 'VectorDrive', BEFORE)

    def test_the_names_of_the_browser(self):
        (self.tmp / 'Plans.dxf').mkdir()
        for n in ('a.dxf', 'B.DXF', 'c.nc', 'point.', '.cache'):
            (self.tmp / n).write_bytes(b'x')
        dlg = self.open_box()
        self.assertTrue(wait(lambda: len(self.rows(dlg)) == 6), 'liste incomplète')
        got = self.rows(dlg)
        self.assertEqual((got['a.dxf'], got['B.DXF'], got['c.nc']), ('AutoCAD DXF', 'AutoCAD DXF', 'Programme NC'))
        folder = QFileIconProvider().type(QFileInfo(str(self.tmp)))
        self.assertEqual(got['Plans.dxf'], folder)                       # un dossier reste un dossier
        self.assertTrue(all(got.values()), got)                          # jamais vide : Qt écarterait toute la liste

    def test_icons_are_those_of_qt(self):
        from vectordrive.ui.filetypes import kinds
        (self.tmp / 'a.dxf').write_bytes(b'x')
        for p in (self.tmp, self.tmp / 'a.dxf'):
            info = QFileInfo(str(p))
            self.assertEqual(kinds().icon(info).pixmap(32, 32).toImage(),
                             QFileIconProvider().icon(info).pixmap(32, 32).toImage())

    def test_both_windows_have_it(self):
        for dlg in (self.open_box(), self.folders_box()):
            self.assertTrue(dlg.testOption(NO_NATIVE))
            self.assertTrue(dlg.testOption(PLAIN_FOLDERS), 'avant : le desktop.ini de chaque dossier était relu')
            # l'option vit dans le fournisseur : posée avant lui, elle serait perdue
            self.assertTrue(dlg.iconProvider().options() & QFileIconProvider.Option.DontUseCustomDirectoryIcons)
            self.assertEqual(type(dlg.iconProvider()).__name__, 'FileKinds', BEFORE)
        self.assertTrue(dlg.testOption(QFileDialog.Option.ShowDirsOnly))

    def test_no_other_qt_window_without_it(self):
        # une fenêtre de Qt ajoutée plus tard dans le cœur doit passer par set_light
        root = pathlib.Path(inspect.getfile(recent)).parent
        late = [p.name for p in root.rglob('*.py') if 'Option.DontUseNativeDialog' in (s := p.read_text('utf-8'))
                and 'set_light(' not in s]
        self.assertEqual(late, [], BEFORE)


class Preview(Base):
    def test_shared_file_is_read_in_a_thread(self):
        f = self.tmp / 'a.svg'
        f.write_bytes(SVG)
        dlg = self.open_box()
        who, real = [], symbols.preview_image

        def read(path, size=recent.PREVIEW):
            who.append(threading.current_thread() is threading.main_thread())
            return real(path, size)
        with mock.patch.object(symbols, 'is_remote', return_value=True), \
                mock.patch.object(symbols, 'preview_image', read):
            dlg.preview_show(str(f))
            self.assertTrue(wait(lambda: not dlg.preview_label.pixmap().isNull()), 'aperçu jamais montré')
        self.assertEqual(who, [False], 'avant : lu dans le fil de l’interface')

    def test_last_pointed_wins(self):
        a, b = self.tmp / 'a.svg', self.tmp / 'b.svg'
        for f in (a, b):
            f.write_bytes(SVG)
        dlg = self.open_box()
        gate, seen, real = threading.Event(), [], symbols.preview_image
        self.addCleanup(gate.set)

        def read(path, size=recent.PREVIEW):
            seen.append(pathlib.Path(path).name)
            if threading.current_thread() is not threading.main_thread():
                gate.wait(10)
            return real(path, size)
        with mock.patch.object(symbols, 'is_remote', return_value=True), \
                mock.patch.object(symbols, 'preview_image', read):
            dlg.preview_show(str(a))
            dlg.preview_show(str(b))                                     # a pas encore lu : un seul fil à la fois
            self.assertTrue(dlg.preview_label.pixmap().isNull(), 'avant : l’interface attendait la lecture')
            self.assertEqual(dlg.preview_label.text(), 'Aperçu…')
            gate.set()
            self.assertTrue(wait(lambda: not dlg.preview_label.pixmap().isNull()))
        self.assertEqual(seen, ['a.svg', 'b.svg'])

    def test_big_drawing_does_not_hold_the_next(self):
        f, small = self.tmp / 'gros.svg', self.tmp / 'petit.svg'
        for p in (f, small):
            p.write_bytes(SVG)
        dlg = self.open_box()
        gate, real = threading.Event(), symbols.preview_image
        self.addCleanup(gate.set)

        def read(path, size=recent.PREVIEW):
            if 'gros' in str(path) and threading.current_thread() is not threading.main_thread():
                gate.wait(20)
            return real(path, size)
        with mock.patch.object(symbols, 'is_remote', return_value=True), \
                mock.patch.object(symbols, 'preview_image', read):
            dlg.preview_show(str(f))
            self.assertTrue(dlg.preview_label.pixmap().isNull(), 'avant : l’interface attendait la lecture')
            dlg.preview_show(str(small))
            self.assertTrue(wait(lambda: not dlg.preview_label.pixmap().isNull(), 5), 'le gros retient le suivant')
            dlg.preview_show(str(f))                                     # revenu au gros : sa lecture court toujours
            self.assertEqual(dlg.preview_label.text(), 'Aperçu…')
            gate.set()
            self.assertTrue(wait(lambda: not dlg.preview_label.pixmap().isNull()))

    def test_folder_and_missing_file(self):
        dlg = self.open_box()
        for remote in (False, True):
            with mock.patch.object(symbols, 'is_remote', return_value=remote):
                for p in (self.tmp, self.tmp / 'absent.svg'):
                    dlg.preview_show(str(p))
                    self.assertTrue(wait(lambda: dlg.preview_label.text() == 'Pas d\'aperçu'), (remote, p))
                    self.assertFalse(recent.cached_preview(str(p))[0] and remote)  # une absence n'est pas retenue
                dlg.preview_show('')
                self.assertEqual(dlg.preview_label.text(), '')


class SilentShares(Base):
    AWAY = r'\\serveur-absent\partage\plans'

    def setUp(self):
        super().setUp()
        from vectordrive.ui import filetypes, progress
        self.F, self.P = filetypes, progress
        self.home = self.tmp / 'maison'
        self.home.mkdir()
        # (vidé, pas remplacé : `workdirs` partage cet objet)
        for p in (mock.patch.dict(netguard._DOWN, clear=True), mock.patch.object(filetypes, '_GAVE_UP', set()),
                  mock.patch.object(filetypes, '_ASKED', {}),
                  mock.patch.object(os.path, 'expanduser', lambda p: str(self.home) if p == '~' else p)):
            p.start()
            self.addCleanup(p.stop)
        self.asked: list = []

    def share(self, delay=0.0, ex=None, gate=None):
        """Le partage simulé : ce qu'il répond, quand."""
        def stat(p):
            self.asked.append(str(p))
            time.sleep(delay)
            if gate is not None:
                gate.wait(20)
            if ex is not None:
                raise ex
        p = mock.patch.object(self.F, '_stat', stat)
        p.start()
        self.addCleanup(p.stop)

    def test_slow_share_is_waited_for(self):
        self.share(delay=1.2)                                            # un partage qui se réveille
        netguard.mark_down(self.AWAY)                                    # une question de 0,8 s vient de l'abandonner
        self.assertEqual(self.F.answering(self.AWAY), self.AWAY)
        self.assertFalse(netguard.is_down(self.AWAY))
        self.assertEqual(self.asked, [self.AWAY])                        # le dossier lui-même, pas la racine

    def test_refused_or_missing_is_an_answer(self):
        for ex in (PermissionError(13, 'refusé', None, 5), FileNotFoundError(2, 'absent', None, 2)):
            self.share(ex=ex)
            self.assertEqual(self.F.answering(self.AWAY), self.AWAY, ex)
            self.assertFalse(netguard.is_down(self.AWAY))

    def test_network_error_is_a_silence(self):
        self.share(ex=OSError(22, 'injoignable', None, 53))
        self.assertEqual(self.F.answering(self.AWAY), str(self.home))
        self.assertEqual(self.F.answering(self.AWAY), str(self.home))
        self.assertEqual(len(self.asked), 1)                             # pas attendu de nouveau tout de suite

    def test_cancel_then_late_answer(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.share(gate=gate)
        with mock.patch.object(self.P, 'AUTO_CANCEL_AFTER_MS', 120):     # l'utilisateur annule
            self.assertEqual(self.F.answering(self.AWAY), str(self.home))
            self.assertEqual(self.F.answering(self.AWAY), str(self.home))
        self.assertEqual(len(self.asked), 1)
        gate.set()                                                       # il répond enfin : de nouveau proposé
        self.assertTrue(wait(lambda: not netguard.is_down(self.AWAY)))
        self.assertEqual(self.F.answering(self.AWAY), self.AWAY)

    def test_both_windows_say_which_share(self):
        self.share(ex=OSError(22, 'injoignable', None, 53))
        for dlg in (self.open_box(self.AWAY), self.folders_box(self.AWAY)):
            self.assertEqual(pathlib.Path(dlg.directory().absolutePath()), self.home.resolve())
            note = dlg.findChild(QLabel, 'silentShare')
            self.assertIn(r'\\serveur-absent\partage', note.text())
        self.assertIsNone(self.open_box().findChild(QLabel, 'silentShare'))        # dossier local : rien à dire

    def test_last_folder_is_kept(self):
        from vectordrive.ui.mainwin.files import FilesMixin
        # les faux objets se tiennent en cercle : rendus ici, pas plus tard par la collecte d'un autre fil, qui
        # détruirait les réglages de Qt pendant qu'il s'en sert (plantage vu une fois)
        self.addCleanup(gc.collect)
        settings = QSettings(str(self.tmp / 'r.ini'), QSettings.Format.IniFormat)
        settings.setValue('ouvrir/navigateur', False)                    # la boîte de Qt, pas le navigateur
        for silent, kept in ((r'\\serveur-absent\partage', []), ('', [('ouvrir', 'C:/ailleurs/a.vdz')])):
            dlg = mock.Mock(silent_share=silent)
            dlg.selectedFiles.return_value = ['C:/ailleurs/a.vdz']
            dlg.saveGeometry.return_value = 'x'
            win = mock.Mock(settings=settings)
            with mock.patch.object(recent, 'open_file_dialog', return_value=dlg):
                FilesMixin.open_dialog(win)
            self.assertEqual([tuple(c.args) for c in win._remember_dir.call_args_list], kept)
            win.open_paths.assert_called_once_with(['C:/ailleurs/a.vdz'], ask=True)

    def test_recent_folders_asked_once(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def stat(p):
            self.asked.append(netguard.share_root(p))
            if 'vivant' not in str(p):
                gate.wait(20)
        names = [r'\\muet1\p\a', str(self.tmp), r'\\vivant\p\a', r'\\muet2\p\a', r'\\muet3\p\a', r'\\vivant\p\b']
        alive = [str(self.tmp), r'\\vivant\p\a', r'\\vivant\p\b']
        with mock.patch.object(self.F, '_stat', stat):
            t = time.monotonic()
            self.assertEqual(self.F.answering_folders(names), alive)
            self.assertLess(time.monotonic() - t, 1.6)                   # l'un après l'autre : 2,4 s
            self.assertEqual(len(self.asked), 4)                         # un partage : une seule question
            t = time.monotonic()
            for _ in range(3):
                self.assertEqual(self.F.answering_folders(names), alive)
            self.assertLess(time.monotonic() - t, 0.5)                   # les muets ne sont plus attendus
            netguard._DOWN.clear()                                       # 30 s passées, la question court encore
            self.assertEqual(self.F.answering_folders(names), alive)
            self.assertEqual(sum('muet' in a for a in self.asked), 3)    # pas de fil de plus
            gate.set()


if __name__ == '__main__':
    unittest.main()
