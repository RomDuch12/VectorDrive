"""Round dmaj2 (24/12 : « invest debug improve ») — l'arrêt brutal essayé à CHAQUE opération sur fichier (ouverture en
écriture, renommage, effacement, dossier), et le fichier en cours laissé vide ou à moitié : session, .vdz, onglets
fermés, « Mes outils ». Aucun dessin perdu, aucun parcours d'un autre dessin dit à jour, jamais une session illisible,
aucun dessin rouvert en double. Et : manifeste de mise à jour mal formé, version portable sans archive, dossier à
accents, bibliothèque d'outils vide."""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dmaj2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive import portable, update  # noqa: E402
from vectordrive.cam import model, toollib  # noqa: E402
from vectordrive.core import geom as G  # noqa: E402
from vectordrive.core.document import Document, Layer, Shape  # noqa: E402
from vectordrive.io import native, registry  # noqa: E402
from vectordrive.ui import closed_store, session as S  # noqa: E402


class Cut(BaseException):
    """Le programme s'arrête là : plus rien ne s'écrit, pas même le ménage des `finally`."""


class Cutter:
    """Compte les opérations qui changent un fichier sous `root` et s'arrête à la `n`-ième. `torn` None : juste avant
    elle ; sinon la `n`-ième, une ouverture qui vide le fichier, a lieu, et l'arrêt vient avant la suivante, le fichier
    laissé à cette part de sa taille (0 : vide). `unsynced` : fichiers mis à leur place sans avoir été poussés jusqu'au
    disque (une coupure de courant peut alors laisser un fichier vide sous le bon nom)."""
    now = None

    def __init__(self, root, n=0, torn=None):
        self.root, self.n, self.torn = os.path.normcase(os.path.abspath(root)), n, torn
        self.count, self.dead, self.open_one = 0, False, None
        self.kinds, self.synced, self.unsynced = [], set(), []

    def event(self, name, args):
        if name == 'open':
            path, mode, flags = args
            if isinstance(mode, str):
                if not set(mode) & set('wax+'):
                    return
                fresh = bool(set(mode) & set('wx'))
            else:
                if not flags & (os.O_WRONLY | os.O_RDWR):
                    return
                fresh = bool(flags & os.O_TRUNC)
        elif name in ('os.rename', 'os.remove', 'os.mkdir', 'os.rmdir'):
            path, fresh = args[0], False
        else:
            return
        if not isinstance(path, (str, os.PathLike)) or \
                not os.path.normcase(os.path.abspath(os.fspath(path))).startswith(self.root):
            return
        if self.dead:
            raise Cut()
        self.count += 1
        self.kinds.append(('écriture' if fresh else name, os.path.basename(os.fspath(path))))
        if self.count == self.n and self.torn is None or self.open_one is not None:
            self.dead = True
            raise Cut()
        if self.count == self.n and fresh:
            self.open_one = os.fspath(path)
        if name == 'os.rename' and os.path.isfile(path) and os.stat(path).st_size \
                and os.stat(path).st_ino not in self.synced and os.path.basename(path) not in self.unsynced:
            self.unsynced.append(os.path.basename(path))

    def run(self, fn):
        real = os.fsync

        def fsync(fd):
            self.synced.add(os.fstat(fd).st_ino)
            return real(fd)
        Cutter.now = self
        try:
            with mock.patch.object(os, 'fsync', fsync):
                fn()
        except Cut:
            pass
        finally:
            Cutter.now = None
        if self.open_one is not None and os.path.exists(self.open_one):
            os.truncate(self.open_one, int(os.path.getsize(self.open_one) * self.torn))
        return self


def _hook(name, args):
    c = Cutter.now
    if c is not None:
        c.event(name, args)


sys.addaudithook(_hook)


def every_cut(root, fn):
    """(n, part) de tous les arrêts possibles de `fn` : avant chaque opération, et pendant chaque écriture ; puis
    l'opération entière (0, None)."""
    c = Cutter(root).run(fn)
    out = [(n, None) for n in range(1, c.count + 1)]
    out += [(n, part) for n, (kind, _f) in enumerate(c.kinds, 1) if kind == 'écriture' for part in (0.0, 0.5)]
    return c, out + [(0, None)]


def rect(x=0.0):
    p = [(x, 0.0), (x + 20.0, 0.0), (x + 20.0, 10.0), (x, 10.0)]
    return Shape(path=G.Path([G.Contour([G.Line(p[i], p[(i + 1) % 4]) for i in range(4)], True)]))


def drawing(name: str) -> Document:
    return Document(layers=[Layer(name=name, items=[rect()])])


def path_of(v: int):
    return [model.Toolpath('', '', [model.Move('feed', float(v), 0, 0)], name=f'p{v}')]


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.folder = self.dir / 'session'
        env = mock.patch.dict(os.environ, {'VECTORDRIVE_CLOSED_TABS': str(self.dir / 'fermes')})
        env.start()
        self.addCleanup(env.stop)
        portable.settings().remove('fichiers/onglets_fermes')               # laissés par un autre essai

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


# --- la session, coupée partout ----------------------------------------------------------------------------------
#: onglet : (version du dessin, version des parcours, version qu'en dit le mémo, 0 : à refaire) avant, puis après
TABS = {'A': ((1, 1, 1), (2, 2, 2)),                     # dessin et parcours refaits
        'B': ((1, 1, 1), (2, 1, 0)),                     # dessin changé, parcours pas encore refaits (mémo « ? »)
        'C': ((1, 1, 0), (1, 2, 1)),                     # parcours recalculés, le même dessin
        'D': ((1, 1, 1), (1, 1, 1)),                     # rien de changé
        'E': ((1, 0, 0), None),                          # fermé entre-temps
        'F': (None, (1, 1, 1))}                          # ouvert entre-temps


class Program:
    """Ce qu'une fenêtre garde d'une sauvegarde à l'autre, et ses onglets en instantané."""

    def __init__(self):
        self.win, self.names = types.SimpleNamespace(_session_written={}), {}
        self.paths = {k: {v: path_of(v) for v in (1, 2)} for k in TABS}

    def snap(self, tabs: dict) -> dict:
        docs = []
        for k, (d, p, m) in tabs.items():
            doc = drawing(f'{k}{d}')
            if k in 'AD':
                doc.extra['vnd_source'] = f'vnd de {k}'.encode() * 9
            e = {'path': None, 'modified': True, 'view': None, 'source': None, 'file': None, 'paths': None,
                 'current': k == 'A', 'uid': 'u' + k, 'title': k, 'pinned': False}
            if p:
                e['cam'] = {'essai': [d, p, m]}
            docs.append((e, native.snapshot(doc), self.paths[k][p] if p else None))
        return {'docs': docs, 'names': self.names, 'win': self.win,
                'written': dict(self.win._session_written)}


def tabs_at(i: int) -> dict:
    return {k: v[i] for k, v in TABS.items() if v[i] is not None}


def reopened(folder) -> list:
    """Ce que VectorDrive rouvrirait : [(onglet, version du dessin, version des parcours, mémo)]."""
    job = S.Reopen.of(None, folder)
    out = []
    for _k, e in job.todo if job is not None else ():
        kind, doc, tps = job.read(e)
        if kind != 'doc':
            out.append((str(e.get('title')), kind, None, None))
            continue
        name = doc.layers[0].name
        out.append((name[0], int(name[1:]), int(tps[0].name[1:]) if tps else 0,
                    (e.get('cam') or {}).get('essai') if tps else None))
    return out


class SessionCut(Case):
    def wrong(self, got: list, where: str) -> list:
        """Ce qui ne va pas dans les onglets rouverts."""
        bad = []
        seen = [g[0] for g in got]
        for k, (old, new) in TABS.items():
            good = [t for t in (old, new) if t is not None]
            if old is not None and new is not None and k not in seen:
                bad.append(f'{where} : {k} perdu')
            if seen.count(k) > 1:
                bad.append(f'{where} : {k} en double')
            for _k, d, p, memo in (g for g in got if g[0] == k):
                if d not in {t[0] for t in good}:
                    bad.append(f'{where} : {k} illisible ({d})')
                elif memo is not None and memo[2] and (tuple(memo) not in good or [d, p] != memo[:2]):
                    bad.append(f'{where} : {k} dessin {d}, parcours {p}, mémo {memo}')
        return bad

    def campaign(self, old_index: bool = False) -> tuple:
        first = self.dir / 'avant'
        S.write(Program().snap(tabs_at(0)), first)
        if old_index:                                    # session d'une version d'avant les sommes
            for f in (first / S.INDEX, first / S.COPY):
                data = json.loads(f.read_text(encoding='utf-8'))
                for e in data['docs']:
                    e.pop('sums', None)
                f.write_text(json.dumps(data), encoding='utf-8')
            time.sleep(0.05)

        def again(same: bool):
            """La sauvegarde suivante : de la même fenêtre, ou d'une fenêtre qui vient de rouvrir la session."""
            here = self.dir / 'ici'
            shutil.rmtree(here, True)
            if same:
                prog = Program()
                S.write(prog.snap(tabs_at(0)), here)
                if old_index:
                    shutil.rmtree(here)
                    shutil.copytree(first, here)
                    prog.names = {(os.path.normcase(str(here)), 'u' + e['title']): e['file']
                                  for e in S.load_index(here)['docs']}
            else:
                shutil.copytree(first, here)
                prog = Program()
            return here, lambda: S.write(prog.snap(tabs_at(1)), here)
        bad, total, unsynced = [], 0, []
        for same in (True, False):
            here, fn = again(same)
            c, cuts = every_cut(here, fn)
            unsynced += c.unsynced
            for n, part in cuts:
                here, fn = again(same)
                Cutter(here, n, part).run(fn)
                total += 1
                where = f'{"même fenêtre" if same else "rouverte"}, arrêt {n} {part} {c.kinds[n - 1] if n else ""}'
                got = reopened(here)
                bad += self.wrong(got, where)
                # rouverte puis gardée de nouveau par une fenêtre neuve : la même chose, rien d'effacé
                prog = Program()
                S.write(prog.snap({k: (d, p, (m or [0, 0, 0])[2]) for k, d, p, m in got if isinstance(d, int)}), here)
                bad += self.wrong(reopened(here), where + ', puis sauvegarde')
        return bad, total, unsynced

    def test_cut_at_every_step(self):
        bad, total, unsynced = self.campaign()
        self.assertGreater(total, 80)
        self.assertEqual(bad, [])
        self.assertEqual(unsynced, [])                   # tout est poussé jusqu'au disque avant de prendre sa place

    def test_cut_over_a_session_of_an_older_version(self):
        """L'index d'avant n'a pas de sommes : le premier arrêt après la mise à jour ne trompe pas non plus."""
        bad, _total, _u = self.campaign(old_index=True)
        self.assertEqual(bad, [])

    def test_first_save_cut_before_its_index(self):
        """La toute première sauvegarde coupée avant son index : les dessins déjà écrits étaient effacés ensuite."""
        here = self.dir / 'neuve'
        c = Cutter(here).run(lambda: S.write(Program().snap(tabs_at(0)), here))
        n = next(i for i, (_k, f) in enumerate(c.kinds, 1) if f.startswith(S.INDEX))
        shutil.rmtree(here)
        Cutter(here, n).run(lambda: S.write(Program().snap(tabs_at(0)), here))
        self.assertEqual(sorted(g[0] for g in reopened(here)), sorted(tabs_at(0)))

    def test_original_vnd_damaged_is_written_again(self):
        prog = Program()
        S.write(prog.snap(tabs_at(0)), self.folder)
        f = next(self.folder.glob('source_*.vnd'))
        blob = f.read_bytes()
        f.write_bytes(b'')
        S.write(prog.snap(tabs_at(0)), self.folder)
        self.assertEqual(f.read_bytes(), blob)


class FileCut(Case):
    def test_vdz(self):
        """Enregistrer sur un .vdz : l'ancien ou le nouveau, entier, à chaque arrêt."""
        f = self.dir / 'pièce é.vdz'

        def before():
            registry.save_document(drawing('A1'), f)
            return lambda: registry.save_document(drawing('A2'), f)
        c, cuts = every_cut(self.dir, before())
        self.assertGreater(c.count, 3)
        got = []
        for n, part in cuts:
            fn = before()
            Cutter(self.dir, n, part).run(fn)
            got.append(native.read(f).layers[0].name)
        self.assertEqual(set(got), {'A1', 'A2'})
        self.assertEqual(c.unsynced, [])

    def test_my_tools(self):
        f = self.dir / 'outils' / 'tools.json'

        def before():
            toollib.save([model.CamTool(name='un')], f, ['Dossier'])
            return lambda: toollib.save([model.CamTool(name=n) for n in ('un', 'deux')], f, ['Dossier'])
        c, cuts = every_cut(self.dir, before())
        for n, part in cuts:
            fn = before()
            Cutter(self.dir, n, part).run(fn)
            self.assertIn([t.name for t in toollib.load(f)], (['un'], ['un', 'deux']), (n, part))
            self.assertEqual(toollib.load_folders(f), ['Dossier'])
        self.assertEqual(c.unsynced, [])


class ClosedCut(Case):
    """Les onglets fermés : garder, remplacer, oublier — coupés partout."""

    def keep(self, k: str, d: int, p: int, m: int):
        tab = types.SimpleNamespace(uid='u' + k, doc=drawing(f'{k}{d}'), path=None, title=k, pinned=False)
        closed_store.keep(tab, k, paths=S.paths_bytes(path_of(p)) if p else None, cam={'essai': [d, p, m]})

    def state(self) -> dict:
        out = {}
        for e in closed_store.entries():
            doc, tps = closed_store.load(e)
            name = doc.layers[0].name
            out[name[0]] = (int(name[1:]), int(tps[0].name[1:]) if tps else 0,
                            (e.cam or {}).get('essai') if tps else None)
        return out

    def campaign(self, fn, good: dict, stay: str) -> None:
        def before():
            shutil.rmtree(closed_store.folder(), True)
            self.keep('A', 1, 1, 1)
            self.keep('B', 1, 1, 1)
            return fn
        c, cuts = every_cut(self.dir, before())
        bad = []
        for n, part in cuts:
            before()
            Cutter(self.dir, n, part).run(fn)
            got = self.state()
            for k in stay:
                if k not in got:
                    bad.append(f'arrêt {n} {part} {c.kinds[n - 1]} : {k} perdu')
            for k, (d, p, memo) in got.items():
                if memo is not None and memo[2] and (tuple(memo) not in good[k] or [d, p] != memo[:2]):
                    bad.append(f'arrêt {n} {part} {c.kinds[n - 1]} : {k} dessin {d}, parcours {p}, mémo {memo}')
            self.keep('Z', 1, 0, 0)                      # l'onglet fermé ensuite se garde
            if set(self.state()) != set(got) | {'Z'}:
                bad.append(f'arrêt {n} {part} : ensuite {sorted(self.state())}')
        self.assertEqual(bad, [])
        self.assertEqual(c.unsynced, [])

    GOOD = {'A': [(1, 1, 1), (2, 2, 2)], 'B': [(1, 1, 1)], 'C': [(1, 1, 1)]}

    def test_new(self):
        self.campaign(lambda: self.keep('C', 1, 1, 1), self.GOOD, 'AB')

    def test_replaced(self):
        self.campaign(lambda: self.keep('A', 2, 2, 2), self.GOOD, 'AB')

    def test_forgotten(self):
        self.campaign(lambda: closed_store.forget('uA'), self.GOOD, 'B')

    def test_too_many(self):
        with mock.patch.object(closed_store, 'MAX', 2):
            self.campaign_max()

    def campaign_max(self):
        def before():
            shutil.rmtree(closed_store.folder(), True)
            self.keep('A', 1, 1, 1)
            self.keep('B', 1, 1, 1)
        before()
        _c, cuts = every_cut(self.dir, lambda: self.keep('C', 1, 1, 1))
        for n, part in cuts:
            before()
            Cutter(self.dir, n, part).run(lambda: self.keep('C', 1, 1, 1))
            self.assertIn(sorted(self.state()), (['A', 'B'], ['B', 'C']), (n, part))


class Twice(Case):
    """Arrêt entre la session écrite et l'abri effacé : le dessin revenait en double."""

    @staticmethod
    def names(w) -> list:
        w._store_current()
        return sorted(t.doc.layers[0].name for t in w.docs if t.doc.layers and t.doc.layers[0].items)

    def cut_after_session(self, w):
        """La session est écrite avec le dessin ; l'arrêt vient avant que son abri soit effacé."""
        self.assertTrue(w._safe_drops)
        w._safe_timer.stop()
        S.save(w, self.folder)
        w._safe_drops = []
        w.session_dir = None                             # (cette fenêtre-là n'écrit plus rien)
        w._session_lock.unlock()

    def next_window(self):
        w = self.window()
        self.assertTrue(w.start_session(self.folder))
        w.restore_session()
        return w

    def test_closed_tab(self):
        w = self.window()
        self.assertTrue(w.start_session(self.folder))
        w._open_in_tab(drawing('A'), None, modified=True)
        self.assertTrue(w.close_tab())
        self.assertTrue(w.reopen_tab())
        self.cut_after_session(w)
        self.assertEqual(len(closed_store.entries()), 1)
        w2 = self.next_window()
        self.assertEqual(self.names(w2), ['A'])
        self.assertEqual(w2.closed_tabs(), [])
        self.assertEqual(closed_store.entries(), [])

    def test_recovered(self):
        w = self.window()
        self.assertTrue(w.start_session(self.folder))
        d = self.dir / 'recuperation'
        d.mkdir()
        native.write_atomic(drawing('A'), d / '99999.vdz')
        asked = []

        def ask(*a, **k):
            asked.append(1)
            return QMessageBox.StandardButton.Yes
        with mock.patch.object(type(w), '_recovery_dir', return_value=d), \
                mock.patch.object(QMessageBox, 'question', ask):
            w.check_recovery()
            self.cut_after_session(w)
            w2 = self.next_window()
            w2.check_recovery()
            self.assertEqual((self.names(w2), len(asked)), (['A'], 1))
            self.assertFalse((d / '99999.vdz').exists())
            native.write_atomic(drawing('B'), d / '99999.vdz')           # un autre arrêt, le même numéro : proposé
            w2.check_recovery()
            self.assertEqual((self.names(w2), len(asked)), (['A', 'B'], 2))

    def test_tabs_of_an_update(self):
        from vectordrive import app_update as AU
        old = self.window()
        old._open_in_tab(drawing('A'), None, modified=True)
        root = self.dir / 'session_maj'
        folder = root / '20261224-120000-abcdef'
        snap = S.snapshot(old)
        snap['docs'] = [d for d in snap['docs'] if d[1] is not None]
        S.write(snap, folder)
        w = self.window()
        self.assertTrue(w.start_session(self.folder))
        self.assertEqual(w.reopen_after_update(root), 1)
        self.cut_after_session(w)
        self.assertEqual(AU.pending_handovers(root), [folder])
        w2 = self.next_window()
        self.assertEqual(w2.reopen_after_update(root), 0)
        self.assertEqual(self.names(w2), ['A'])
        self.assertEqual(AU.pending_handovers(root), [])

    def test_in_doubt_the_shelter_stays(self):
        """Un dessin de la session n'a pas pu être rouvert : l'abri reste, un double vaut mieux qu'une perte."""
        w = self.window()
        self.assertTrue(w.start_session(self.folder))
        w._open_in_tab(drawing('A'), None, modified=True)
        self.assertTrue(w.close_tab())
        self.assertTrue(w.reopen_tab())
        self.cut_after_session(w)
        for f in self.folder.glob('dessin_*.vdz'):
            f.write_bytes(b'')
        w2 = self.next_window()
        self.assertEqual(len(w2.closed_tabs()), 1)
        self.assertTrue(w2.reopen_tab())
        self.assertEqual(self.names(w2), ['A'])


# --- mise à jour, outils -----------------------------------------------------------------------------------------
class Manifest(Case):
    def put(self, data) -> str:
        (self.dir / update.manifest_name()).write_text(json.dumps(data), encoding='utf-8')
        return str(self.dir)

    def test_malformed(self):
        """Dit illisible ou incorrect ; les archives posées dans le même dossier sont quand même regardées."""
        good = {'version': '99.0.0', 'installer': 'a.exe', 'sha256': 'ab'}
        for data in ([1], 'texte', 12, None, {**good, 'sha256': 12}, {**good, 'version': 99},
                     {**good, 'installer': ['a.exe']}, {**good, 'portable': 3, 'portable_sha256': 'ab'}):
            got = update.look(self.put(data), edition='VectorDrive')
            self.assertIsNone(got.update, data)
            self.assertEqual(len(got.errors), 1, data)
            self.assertIn('manifeste', got.errors[0])
        got = update.look(self.put({**good, 'notes': 5, 'date': None}), edition='VectorDrive')
        self.assertEqual((got.update.version, got.update.notes, got.update.date), ('99.0.0', '', ''))

    def test_portable_without_archive(self):
        """Version portable : l'installateur n'est plus proposé (il était pris pour une archive et plantait)."""
        src = self.put({'version': '99.0.0', 'installer': 'setup.exe', 'sha256': 'ab'})
        with mock.patch.object(portable, 'is_portable', return_value=True):
            got = update.look(src, edition='VectorDrive')
            self.assertIsNone(got.update)
            self.assertIn('sans archive portable', got.errors[0])
            with self.assertRaises(update.UpdateError):
                update.check(src)
            old = self.put({'version': '0.0.1', 'installer': 'setup.exe', 'sha256': 'ab'})
            self.assertEqual(update.look(old, edition='VectorDrive').errors, [])
        with mock.patch.object(portable, 'is_portable', return_value=False):
            src = self.put({'version': '99.0.0', 'installer': 'setup.exe', 'sha256': 'ab'})
            self.assertTrue(update.look(src, edition='VectorDrive').update.installer.endswith('setup.exe'))

    @unittest.skipUnless(sys.platform == 'win32', 'script Windows')
    def test_portable_script_with_accents(self):
        """Le script lancé pour de vrai, dans un dossier à accents, sauf la ligne qui démarre VectorDrive."""
        arc = self.dir / 'p.zip'
        with zipfile.ZipFile(arc, 'w') as z:
            z.writestr('VectorDrive/VectorDrive.exe', 'neuf')
        for name in ('Été à Łódź', '100% sûr & net'):
            target = self.dir / name
            target.mkdir()
            script = portable.launch_portable_update(arc, pid=999999, target=target, start=False)
            self.addCleanup(shutil.rmtree, script.parent, True)
            lines = script.read_bytes().split(b'\r\n')
            started = [x for x in lines if x.startswith(b'start ')]
            self.assertEqual(len(started), 1)
            script.write_bytes(b'\r\n'.join(x for x in lines if x not in started))
            subprocess.run(['cmd', '/c', str(script)], timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertTrue((target / 'VectorDrive.exe').is_file(), name)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), sorted(['p.zip', 'Été à Łódź', '100% sûr & net']))


class DamagedTools(Case):
    def test_manager_opens(self):
        """« Mes outils » vidé par une coupure : le gestionnaire ne s'ouvrait plus."""
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        path = self.dir / 'tools.json'
        for blob in (b'', b'{"outils": ['):
            path.write_bytes(blob)
            dlg = ToolLibraryDialog(None, None, path)
            self.addCleanup(dlg.deleteLater)
            self.assertEqual(dlg.mine, [])
            aside = [p for p in self.dir.glob('tools.json.illisible*') if p.read_bytes() == blob]
            self.assertEqual(len(aside), 1, blob)        # gardé tel quel, et dit
            self.assertIn(aside[0].name, dlg.info.text())
            dlg.mine.append(model.CamTool(name='neuf'))
            dlg.persist()
            self.assertEqual([t.name for t in toollib.load(path)], ['neuf'])

    def test_held_is_not_emptied(self):
        """Seulement tenu à l'instant : jamais pris pour vide."""
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        path = self.dir / 'tools.json'
        toollib.save([model.CamTool(name='un')], path)
        blob = path.read_bytes()
        real = pathlib.Path.read_text

        def held(p, *a, **k):
            if p.name == 'tools.json':
                raise PermissionError(13, 'tenu')
            return real(p, *a, **k)
        with mock.patch.object(pathlib.Path, 'read_text', held), self.assertRaises(OSError):
            ToolLibraryDialog(None, None, path)
        self.assertEqual(([p.name for p in self.dir.iterdir()], path.read_bytes()), (['tools.json'], blob))


if __name__ == '__main__':
    unittest.main()
