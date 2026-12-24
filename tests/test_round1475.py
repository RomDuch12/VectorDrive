"""Round dmaj (24/12 : « invest debug improve ») — les données de l'utilisateur après une coupure à n'importe quel
moment : session, onglets rouverts, dessin de récupération, fichier d'une version plus récente, « Mes outils » à deux
fenêtres, plugin ajouté qui demande un VectorDrive plus récent."""
import json
import os
import pathlib
import socket
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dmaj.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive import plugins, portable  # noqa: E402
from vectordrive.cam import model, toollib  # noqa: E402
from vectordrive.core import geom as G  # noqa: E402
from vectordrive.core.document import Document, Layer, Shape  # noqa: E402
from vectordrive.io import native, registry  # noqa: E402
from vectordrive.ui import closed_store, session as S  # noqa: E402


def rect(x=0.0, a=20.0):
    p = [(x, 0.0), (x + a, 0.0), (x + a, 10.0), (x, 10.0)]
    return Shape(path=G.Path([G.Contour([G.Line(p[i], p[(i + 1) % 4]) for i in range(4)], True)]))


def drawing(name: str, *items) -> Document:
    return Document(layers=[Layer(name=name, items=list(items) or [rect()])])


def names(w) -> list:
    """Les dessins ouverts, par le nom de leur calque (l'onglet vide du départ n'en a pas)."""
    w._store_current()
    return sorted(t.doc.layers[0].name for t in w.docs if t.doc.layers and t.doc.layers[0].items)


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.folder = self.dir / 'session'
        env = mock.patch.dict(os.environ, {'VECTORDRIVE_CLOSED_TABS': str(self.dir / 'fermes')})
        env.start()
        self.addCleanup(env.stop)
        portable.settings().remove('fichiers/onglets_fermes')     # laissés par un autre essai

    def window(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(self.shut, w)
        return w

    @staticmethod
    def shut(w):
        w.modified = False
        for t in w.docs:
            t.modified = False
        w.close()
        w.deleteLater()
        app.processEvents()

    def session_of(self, *letters):
        """Une session écrite : un onglet modifié, jamais enregistré, par lettre."""
        w = self.window()
        for x in letters:
            w._open_in_tab(drawing(x), None, modified=True)
        S.save(w, self.folder)
        return w

    def drawing_file(self, letter: str) -> pathlib.Path:
        return next(f for f in self.folder.glob('dessin_*.vdz') if native.read(f).layers[0].name == letter)


class SessionCut(Case):
    """La session relue après un arrêt en pleine écriture, ou abîmée par la coupure."""

    def test_paths_of_another_drawing_are_not_current(self):
        """Arrêt entre le dessin et l'index : le dessin neuf, avec les parcours de l'ancien, passait pour à jour — le
        programme s'écrivait sans recalcul, à l'ancienne place."""
        w = self.window()
        w._open_in_tab(drawing('A'), None, modified=True)
        cp = w.cam_panel
        s = cp.setup()
        tool = model.CamTool(name='F1', kind='fraise', diameter=1.0)
        s.tools = [tool]
        s.operations = [model.Operation(name='G', kind='gravure', tool_id=tool.id, depth=0.2)]
        cp.save(s)
        self.assertTrue(cp.compute())
        S.save(w, self.folder)
        w2 = self.window()                               # sans coupure : à jour, rien à refaire
        S.restore(w2, self.folder)
        self.assertTrue(w2.cam_panel.toolpaths)
        self.assertTrue(w2.cam_panel.inputs_current())
        w.canvas.doc.layers[0].items[0] = rect(500.0)    # le dessin change, puis la sauvegarde est coupée
        w.modified = True
        real = pathlib.Path.replace

        def cut(p, target):
            if pathlib.Path(target).name == S.INDEX:
                raise OSError(28, 'disque plein')
            return real(p, target)
        with mock.patch.object(pathlib.Path, 'replace', cut), \
                mock.patch.object(os, 'replace', side_effect=self.cut_os(os.replace)), self.assertRaises(OSError):
            S.save(w, self.folder)
        w3 = self.window()
        S.restore(w3, self.folder)
        self.assertEqual(w3.canvas.doc.bbox()[0], 500.0)
        old = [m.x for tp in w3.cam_panel.toolpaths for m in tp.moves]
        self.assertTrue(old and max(old) < 100.0)        # les parcours sont bien ceux d'avant
        self.assertFalse(w3.cam_panel.inputs_current())
        self.assertEqual(w3.cam_panel.current_paths(dates=False), [])     # « Calculer » d'abord

    @staticmethod
    def cut_os(real):
        def cut(a, b, **k):
            if pathlib.Path(b).name == S.INDEX:
                raise OSError(28, 'disque plein')
            return real(a, b, **k)
        return cut

    def test_index_damaged(self):
        """Index vidé par une coupure de courant : les dessins étaient effacés par la sauvegarde suivante."""
        self.session_of('A', 'B')
        for blob in (b'', b'\0' * 300):
            (self.folder / S.INDEX).write_bytes(blob)
            w = self.window()
            self.assertEqual(S.restore(w, self.folder), 2)
            self.assertEqual(names(w), ['A', 'B'])
            S.save(w, self.folder)

    def test_index_and_copy_damaged(self):
        self.session_of('A', 'B')
        for f in self.folder.iterdir():
            if f.name.startswith(S.INDEX):
                f.write_bytes(b'')
        w = self.window()
        self.assertEqual(S.restore(w, self.folder), 2)
        self.assertEqual(names(w), ['A', 'B'])
        self.assertTrue(all(t.modified for t in w.docs if t.doc.layers and t.doc.layers[0].items))

    def test_drawing_held_for_now(self):
        """Un dessin tenu à l'instant de la reprise (antivirus) : dit introuvable, puis effacé par la sauvegarde."""
        self.session_of('A', 'B')
        held = self.drawing_file('A')
        real = registry.open_document

        def read(p):
            if pathlib.Path(p).name == held.name:
                raise PermissionError(13, 'fichier tenu', str(p))
            return real(p)
        w = self.window()
        with mock.patch.object(registry, 'open_document', read):
            self.assertEqual(S.restore(w, self.folder), 1)
        S.save(w, self.folder)
        S.save(w, self.folder)
        w2 = self.window()
        self.assertEqual(S.restore(w2, self.folder), 2)
        self.assertEqual(names(w2), ['A', 'B'])

    def test_drawing_damaged_is_kept_aside(self):
        self.session_of('A', 'B')
        bad = self.drawing_file('A')
        blob = bad.read_bytes()[:-40]
        bad.write_bytes(blob)
        w = self.window()
        self.assertEqual(S.restore(w, self.folder), 1)
        S.save(w, self.folder)
        S.save(w, self.folder)
        self.assertIn(blob, [f.read_bytes() for f in self.folder.iterdir() if f.is_file()])
        self.assertIn(str(self.folder), w.statusBar().currentMessage())

    def test_late_writer(self):
        """Une sauvegarde de fond lente finit après celle de la fermeture : elle remettait l'état d'avant."""
        w = self.window()
        w._open_in_tab(drawing('A'), None, modified=True)
        old = S.snapshot(w)
        w._open_in_tab(drawing('B'), None, modified=True)
        new = S.snapshot(w)
        started, go = threading.Event(), threading.Event()
        real = native.write_atomic

        def slow(doc, *a, **k):
            if threading.current_thread().name == 'lente':
                started.set()
                go.wait(20)
            return real(doc, *a, **k)
        errors = []

        def work():
            try:
                S.write(old, self.folder)
            except Exception as ex:                      # noqa: BLE001
                errors.append(ex)
        with mock.patch.object(native, 'write_atomic', slow):
            th = threading.Thread(target=work, name='lente', daemon=True)
            th.start()
            self.assertTrue(started.wait(20))
            S.write(new, self.folder)
            go.set()
            th.join(20)
        self.assertEqual(errors, [])
        w2 = self.window()
        S.restore(w2, self.folder)
        self.assertEqual(names(w2), ['A', 'B'])


class SessionLock(Case):
    def lock_file(self, host: str, pid: int = 4242):
        self.folder.mkdir(parents=True, exist_ok=True)
        f = self.folder / 'session.lock'
        f.write_bytes(f'{pid}\nVectorDrive\n{host}\n'.encode())
        return f

    def test_lock_left_by_another_computer(self):
        """Version portable sur un partage : verrou laissé par un autre poste arrêté net — plus jamais de session."""
        self.lock_file('AUTRE-POSTE')
        w = self.window()
        self.assertTrue(w.start_session(self.folder))

    def test_lock_held_stays(self):
        """Tenu par une fenêtre vivante (d'ici, ou fichier encore ouvert ailleurs) : jamais pris."""
        w, w2 = self.window(), self.window()
        self.assertTrue(w.start_session(self.folder))
        self.assertFalse(w2.start_session(self.folder))
        self.assertTrue(socket.gethostname())


class Reopened(Case):
    """Un dessin rendu à la fenêtre n'est effacé de son abri qu'une fois gardé par la session."""

    def test_closed_tab(self):
        w = self.window()
        self.assertTrue(w.start_session(self.folder))
        w._open_in_tab(drawing('A'), None, modified=True)
        self.assertTrue(w.close_tab())
        self.assertEqual(len(closed_store.entries()), 1)
        self.assertTrue(w.reopen_tab())
        self.assertTrue(self.somewhere('A'))             # arrêt brutal ici
        self.assertEqual(w.closed_tabs(), [])            # pas proposé deux fois
        self.settle(w)
        self.assertEqual(closed_store.entries(), [])
        self.assertTrue(self.somewhere('A'))

    def test_recovered(self):
        w = self.window()
        self.assertTrue(w.start_session(self.folder))
        d = self.dir / 'recuperation'
        d.mkdir()
        native.write_atomic(drawing('A'), d / '99999.vdz')
        with mock.patch.object(w, '_recovery_dir', return_value=d), \
                mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            w.check_recovery()
            self.assertEqual(names(w), ['A'])
            self.assertTrue(self.somewhere('A') or (d / '99999.vdz').exists())     # arrêt brutal ici
            self.settle(w)
            self.assertFalse((d / '99999.vdz').exists())
        self.assertTrue(self.somewhere('A'))

    def somewhere(self, letter: str) -> bool:
        kept = [k.where / k.file for k in closed_store.entries()]
        index = S.load_index(self.folder) or {'docs': []}
        kept += [self.folder / e['file'] for e in index['docs'] if e.get('file')]
        return letter in [native.read(f).layers[0].name for f in kept]

    @staticmethod
    def settle(w):
        import time
        end = time.monotonic() + 20
        while getattr(w, '_safe_drops', None) and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)


class ClosedStore(Case):
    def test_index_damaged(self):
        """Index des onglets fermés abîmé : plus rien ne se gardait, et les dessins gardés étaient hors d'atteinte."""
        w = self.window()
        w._open_in_tab(drawing('A'), None, modified=True)
        self.assertTrue(w.close_tab())
        (closed_store.folder() / closed_store.INDEX).write_bytes(b'')
        w._open_in_tab(drawing('B'), None, modified=True)
        self.assertIsNotNone(w._keep_closed(w.docs[w.doc_index]))
        got = sorted(native.read(k.where / k.file).layers[0].name for k in closed_store.entries())
        self.assertEqual(got, ['A', 'B'])

    def test_index_held_is_not_rebuilt(self):
        """Index seulement tenu à l'instant : jamais refait (la fermeture repose la question)."""
        w = self.window()
        w._open_in_tab(drawing('A'), None, modified=True)
        real = pathlib.Path.read_text

        def held(p, *a, **k):
            if p.name == closed_store.INDEX:
                raise PermissionError(13, 'tenu')
            return real(p, *a, **k)
        closed_store.folder().mkdir(parents=True, exist_ok=True)
        with mock.patch.object(pathlib.Path, 'read_text', held):
            self.assertIsNone(w._keep_closed(w.docs[w.doc_index]))


class NewerFile(Case):
    def test_newer_version_is_said(self):
        """Un .vdz écrit par une version plus récente : ce que celle-ci ne connaît pas disparaissait à Ctrl+S."""
        f = self.dir / 'futur.vdz'
        d = native.to_dict(drawing('A'))
        d['version'] = native.FORMAT_VERSION + 1
        d['layers'][0]['items'].append({'kind': 'hologramme', 'id': 'h1'})
        with zipfile.ZipFile(f, 'w') as z:
            z.writestr('document.json', json.dumps(d))
        doc = native.read(f)                             # avant : « objet inconnu », rien ne s'ouvrait
        self.assertEqual(len(doc.layers[0].items), 1)
        self.assertTrue(any('plus récente' in r for r in doc.report))
        blob = f.read_bytes()
        w = self.window()
        self.assertTrue(w.open_path(str(f)))
        said = []
        with mock.patch.object(QMessageBox, 'critical', lambda *a, **k: said.append(a[2])):
            w.modified = True
            w.save()
        self.assertEqual(f.read_bytes(), blob)
        self.assertTrue(said and 'plus récente' in said[0])
        other = self.dir / 'copie.vdz'
        self.assertTrue(w._write(str(other)))            # sous un autre nom : permis

    def test_unknown_object_of_this_version_is_an_error(self):
        d = native.to_dict(drawing('A'))
        d['layers'][0]['items'].append({'kind': 'hologramme', 'id': 'h1'})
        with self.assertRaises(ValueError):
            native.from_dict(d)


class Tools(Case):
    def test_two_windows(self):
        """« Mes outils » ouvert dans deux fenêtres (ou deux postes) : la seconde effaçait l'outil de la première."""
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        path = self.dir / 'tools.json'
        toollib.save([model.CamTool(name=n, diameter=d) for n, d in (('un', 1.0), ('deux', 2.0), ('trois', 3.0))], path)
        a, b = ToolLibraryDialog(None, None, path), ToolLibraryDialog(None, None, path)
        self.addCleanup(a.deleteLater)
        self.addCleanup(b.deleteLater)
        a.mine.append(model.CamTool(name='de A', diameter=4.0))
        a.mine[0].feed = 777.0
        del a.mine[1]                                    # « deux » supprimé dans A
        a.persist()
        b.mine.append(model.CamTool(name='de B', diameter=5.0))
        b.mine[2].feed = 333.0
        b.persist()
        got = {t.name: t.feed for t in toollib.load(path)}
        self.assertEqual(sorted(got), ['de A', 'de B', 'trois', 'un'])
        self.assertEqual((got['un'], got['trois']), (777.0, 333.0))
        self.assertEqual(sorted(t.name for t in b.mine), ['de A', 'de B', 'trois', 'un'])

    def test_alone_nothing_changes(self):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        path = self.dir / 'tools.json'
        toollib.save([model.CamTool(name=n) for n in ('un', 'deux', 'trois')], path)
        a = ToolLibraryDialog(None, None, path)
        self.addCleanup(a.deleteLater)
        a.mine[:] = [a.mine[2], a.mine[0]]
        a.persist()
        self.assertEqual([t.name for t in toollib.load(path)], ['trois', 'un'])


class PluginTooRecent(Case):
    def archive(self, meta: str) -> pathlib.Path:
        f = self.dir / 'greffon.zip'
        with zipfile.ZipFile(f, 'w') as z:
            z.writestr('vd_essai_dmaj/__init__.py', f'PLUGIN = {meta}\n\n\ndef register(api):\n    pass\n')
        return f

    def test_working_plugin_not_replaced(self):
        """Une version du plugin qui demande un VectorDrive plus récent remplaçait, sans retour, celle qui marchait."""
        dest = self.dir / 'plugins'
        with mock.patch.object(plugins, 'enable'):
            plugins.install(self.archive("{'nom': 'E', 'version': '1.0', 'requiert': '>=1.0'}"), dest)
            before = (dest / 'vd_essai_dmaj' / '__init__.py').read_text(encoding='utf-8')
            for meta in ("{'nom': 'E', 'version': '2.0', 'requiert': '>=99.0'}", "{'nom': 'E', 'api': 99}"):
                with self.assertRaises(plugins.ArchiveError) as got:
                    plugins.install(self.archive(meta), dest)
                self.assertEqual(got.exception.kind, 'version')
                self.assertEqual((dest / 'vd_essai_dmaj' / '__init__.py').read_text(encoding='utf-8'), before)
            plugins.install(self.archive("dict(nom='E', version=str(3))"), dest)    # pas lisible d'avance : comme avant
            self.assertIn('str(3)', (dest / 'vd_essai_dmaj' / '__init__.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
