"""Round rgelext (demande du 15/12 : « invest debug improve en autonomy jusqu'à 18h, en ciblant les lags de certaines
fonctions qui donnent l'impression que vd ne répond pas et windows propose de kill or wait ») : un partage réseau dont
l'hôte est éteint (Windows attend 20 à 60 s chaque question) ou un programme externe lent ne fige plus le fil de
l'interface — démarrage, menus, fenêtre Ouvrir, onglets, BAT et carnet de clients, mails, F10, Ctrl+S. Une réponse
absente veut dire « je ne sais pas », jamais « non » : un partage vivant mais lent (1,2 s) est lu quand il répond, et
Ctrl+S ne l'écrase jamais sans avoir vérifié (ou demandé).

Le lecteur réseau Q: est SIMULÉ : `Reseau` (hôte éteint : chaque question attend DELAY s puis échoue) ou `Vivant`
(partage lent : chaque question attend puis reçoit la vraie réponse d'un dossier temporaire du poste ; \\\\srv\\part en
est l'autre nom). Aucun accès réel au réseau, aucun programme lancé, aucun registre touché."""
import builtins
import io
import ntpath
import os
import pathlib
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgelext.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')
os.environ.setdefault('VECTORDRIVE_NO_QUICK', '1')       # accès rapide de l'explorateur : jamais PowerShell

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : le fil de l’interface interrogeait le partage éteint (fenêtre grisée, « Fermer / Attendre »)'
DRIVE = 'Q:'                                             # lecteur réseau simulé (absent du poste)
UNC = r'\\srv\part'                                      # son nom UNC (WNetGetConnectionW simulé)
DELAY = 3.0                                              # s : une question au partage éteint (Windows : 20 à 60 s)
SLOW = 1.2                                               # s : une question au partage vivant mais lent
LAG = 2.3                                                # s : retard admis du minuteur de 50 ms, hors calcul (poste
#                                                          chargé : 1,2 vu) — sous DELAY et sous deux fois SLOW
TITLE_UNKNOWN = 'Fichier impossible à vérifier'
TITLE_CHANGED = 'Fichier modifié par un autre programme'


def _str(p):
    try:
        s = os.fspath(p.path if isinstance(p, os.DirEntry) else p)
    except TypeError:
        return None
    return s if isinstance(s, str) else None


def _net(p) -> bool:
    s = _str(p)
    return s is not None and (s[:2].upper() == DRIVE or s.replace('/', '\\').lower().startswith(UNC))


def _guards(ps):
    """Q: lecteur réseau (GetDriveTypeW simulé), sa lettre traduite en UNC ; attente courte du fil de l'interface."""
    from vectordrive.core import netguard
    from vectordrive.ui import pathmemory, symbols
    ps.append(mock.patch.dict(symbols._REMOTE, {DRIVE: True, DRIVE.lower(): True}))
    old = pathmemory._remote
    ps.append(mock.patch.object(pathmemory, '_remote', lambda p: _net(p) or old(p)))
    ps += [mock.patch.dict(netguard._DRIVES, {DRIVE: True}), mock.patch.dict(netguard._UNC, {DRIVE: UNC}),
           mock.patch.object(netguard, 'REMOTE_WAIT', 0.3)]
    netguard._DOWN.clear()


class _Share:
    def __init__(self, delay):
        self.delay, self.ui, self.other, self.where = delay, [], [], []

    def _hit(self, op, p):
        main = threading.current_thread() is threading.main_thread()
        (self.ui if main else self.other).append((op, str(p)))
        if main:                                         # d'où vient la question (diagnostic d'un échec)
            import traceback
            self.where.append([f'{pathlib.Path(f.filename).name}:{f.lineno}' for f in traceback.extract_stack()
                               if 'vectordrive' in f.filename][-4:])
        time.sleep(self.delay)

    def __enter__(self):
        import glob
        real = os.scandir
        ps = self._patches()
        for p in ps:                                     # os.scandir remplacé avant le reste : `Path.glob` le
            if p.getter() is os and p.attribute == 'scandir':     # tient de glob (lié à son import)
                p.start()
                for k in vars(glob).values():
                    if isinstance(k, type) and getattr(k.__dict__.get('scandir'), '__func__', None) is real:
                        ps.append(mock.patch.object(k, 'scandir', staticmethod(os.scandir)))
                p.stop()
        _guards(ps)
        self._ps = ps
        for p in ps:
            p.start()
        return self

    def __exit__(self, *a):
        from vectordrive.core import netguard
        for p in reversed(self._ps):
            p.stop()
        netguard._DOWN.clear()
        return False


class Reseau(_Share):
    """Q: : lecteur réseau dont l'hôte est éteint. Toute question Python à son sujet attend `delay` s puis échoue
    (OSError réseau comme Windows, ou False) ; `ui` : celles posées par le fil de l'interface."""

    def __init__(self, delay: float = DELAY):
        super().__init__(delay)

    def _raising(self, mod, name):
        orig = getattr(mod, name)

        def f(*a, **k):
            p = a[0] if a else k.get('path', k.get('file'))
            if p is not None and _net(p):
                self._hit(name, p)
                raise OSError(0, 'partage éteint (essai)', str(p), 53)     # errno 2, winerror 53 : comme Windows
            return orig(*a, **k)
        return mock.patch.object(mod, name, f)

    def _false(self, name):
        orig = getattr(ntpath, name)

        def f(p, *a, **k):
            if _net(p):
                self._hit(name, p)
                return False
            return orig(p, *a, **k)
        return mock.patch.object(ntpath, name, f)

    def _patches(self):
        ps = [self._raising(os, n) for n in ('stat', 'lstat', 'listdir', 'scandir', 'mkdir', 'open', 'remove',
                                              'replace', 'rename', 'utime', 'access')]
        ps += [self._false(n) for n in ('exists', 'isdir', 'isfile', 'lexists')]
        ps += [self._raising(ntpath, n) for n in ('getmtime', 'getsize')]
        rp = ntpath.realpath

        def realpath(p, *a, **k):
            if _net(p):
                self._hit('realpath', p)
                return ntpath.abspath(p)
            return rp(p, *a, **k)
        ps.append(mock.patch.object(ntpath, 'realpath', realpath))
        bo = builtins.open

        def op(file, *a, **k):
            if _net(file):
                self._hit('open', file)
                raise OSError(0, 'partage éteint (essai)', str(file), 53)
            return bo(file, *a, **k)
        return ps + [mock.patch.object(builtins, 'open', op), mock.patch.object(io, 'open', op)]


class Vivant(_Share):
    """Q: (et \\\\srv\\part) : partage VIVANT mais lent — chaque question attend `delay` s, puis reçoit la vraie
    réponse du dossier `root` du poste."""

    def __init__(self, root: str, delay: float = SLOW):
        super().__init__(delay)
        self.root = str(root)

    def _map(self, p):
        s = _str(p)
        if s is None or not _net(s):
            return None
        cut = 2 if s[:2].upper() == DRIVE else len(UNC)
        return self.root + s[cut:]

    def _wrap(self, mod, name, nargs=1):
        orig = getattr(mod, name)

        def f(*a, **k):
            a, hit = list(a), None
            for i in range(min(nargs, len(a))):
                m = self._map(a[i])
                if m is not None:
                    hit = hit or a[i]
                    a[i] = m
            if hit is not None:
                self._hit(name, hit)
            return orig(*a, **k)
        return mock.patch.object(mod, name, f)

    def _patches(self):
        ps = [self._wrap(os, n) for n in ('stat', 'lstat', 'listdir', 'scandir', 'mkdir', 'open', 'remove', 'unlink',
                                          'utime', 'access', 'rmdir')]
        ps += [self._wrap(os, n, 2) for n in ('replace', 'rename')]
        ps += [self._wrap(ntpath, n) for n in ('exists', 'isdir', 'isfile', 'lexists', 'getmtime', 'getsize')]
        rp = ntpath.realpath

        def realpath(p, *a, **k):
            if _net(p):
                self._hit('realpath', p)
                return ntpath.abspath(p)
            return rp(p, *a, **k)
        ps.append(mock.patch.object(ntpath, 'realpath', realpath))
        return ps + [self._wrap(builtins, 'open'), self._wrap(io, 'open')]


def idle() -> float:
    """Horloge arrêtée pendant que ce fil calcule (une fenêtre construite sur un poste chargé) : seule l'attente compte,
    celle d'une réponse du partage dure au moins DELAY."""
    return time.perf_counter() - time.thread_time()


def lag(fn):
    """(retard max du minuteur de 50 ms pendant fn, hors calcul, résultat) : fn lancée depuis la boucle d'événements."""
    gaps, last, done, res = [0.0], [idle()], [], []

    def tick():
        now = idle()
        gaps.append(now - last[0])
        last[0] = now
    t = QTimer()
    t.setInterval(50)
    t.timeout.connect(lambda: tick())

    def go():
        try:
            res.append(fn())
        except BaseException as ex:                      # noqa: BLE001 — rendue à l'essai
            res.append(ex)
        done.append(1)
    last[0] = idle()
    t.start()
    QTimer.singleShot(0, lambda: go())
    loop = QEventLoop()
    end = time.monotonic() + 60
    while not done and time.monotonic() < end:
        loop.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
    stop = time.perf_counter() + 0.15
    while time.perf_counter() < stop:
        loop.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    t.stop()
    if res and isinstance(res[0], BaseException):
        raise res[0]
    return max(gaps), (res[0] if res else None)


def wait_until(cond, secs=10.0):
    end = time.monotonic() + secs
    while not cond() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)
    return cond()


class Netguard(unittest.TestCase):
    """Le module commun : une question à un partage, attendue 0,3 s au plus du fil de l'interface ; une réponse
    absente veut dire « je ne sais pas » ; toute réponse tardive (même « non ») rend le partage."""

    def setUp(self):
        from vectordrive.core import netguard
        netguard._DOWN.clear()
        self.addCleanup(netguard._DOWN.clear)
        p = mock.patch.dict(netguard._DRIVES, {DRIVE: True})
        p.start()
        self.addCleanup(p.stop)

    def test_attente_bornee_et_partage_muet(self):
        from vectordrive.core import netguard
        with Reseau() as net:
            t0 = time.perf_counter()
            self.assertIs(netguard.isdir(DRIVE + r'\Clients', default=netguard.UNKNOWN), netguard.UNKNOWN)
            self.assertLess(time.perf_counter() - t0, LAG, BEFORE)
            self.assertTrue(netguard.is_down(DRIVE + r'\autre\dossier'))      # tout le partage
            t0 = time.perf_counter()
            self.assertFalse(netguard.exists(DRIVE + r'\autre\fichier.vdz'))
            self.assertLess(time.perf_counter() - t0, 0.5)                     # muet : aucune attente
            self.assertEqual(net.ui, [])
            self.assertTrue(netguard.share_answers(os.path.join(tempfile.gettempdir(), 'x')))   # local : oui

    def _late(self, outcome):
        """Le partage répond après le délai : `outcome` (valeur ou exception) ; rend is_down après sa réponse."""
        from vectordrive.core import netguard
        gate = threading.Event()

        def slow(p):
            gate.wait(5)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome
        others = set(threading.enumerate())              # des fils d'essais d'avant peuvent encore attendre
        self.assertIs(netguard.probe(slow, DRIVE + r'\x', netguard.UNKNOWN, wait=0.1), netguard.UNKNOWN)
        self.assertTrue(netguard.is_down(DRIVE + r'\x'))
        asks = [t for t in threading.enumerate() if t.name == 'chemin-reseau' and t not in others]
        self.assertEqual(len(asks), 1)
        gate.set()
        asks[0].join(10)                                 # la réponse est rangée avant la fin du fil
        return netguard.is_down(DRIVE + r'\x')

    def test_reponse_tardive_quelconque_rend_le_partage(self):
        for outcome in (True, False, [], FileNotFoundError(2, 'absent'), PermissionError(13, 'refusé')):
            with self.subTest(outcome=outcome):
                self.assertFalse(self._late(outcome), 'une réponse, même « non », prouve que le partage est là')

    def test_erreur_reseau_tardive_le_garde_muet(self):
        self.assertTrue(self._late(OSError(0, 'hôte éteint', DRIVE + r'\x', 53)))

    def test_fil_de_calcul_attend_la_reponse(self):
        from vectordrive.core import netguard
        got = []

        def slow(p):
            time.sleep(0.6)
            return 'lu'
        th = threading.Thread(target=lambda: got.append(netguard.probe(slow, DRIVE + r'\x', None, wait=0.1)))
        th.start()
        th.join(5)
        self.assertEqual(got, ['lu'])

    def test_local_tout_de_suite(self):
        from vectordrive.core import netguard
        d = tempfile.mkdtemp()
        self.assertTrue(netguard.isdir(d))
        self.assertFalse(netguard.isfile(d))
        self.assertTrue(netguard.exists(d))
        self.assertFalse(netguard.is_remote(d))
        self.assertTrue(netguard.is_remote(r'\\serveur\partage\x'))

    def test_lecteur_relie_en_cours_de_seance(self):
        """Une lettre lue « locale » est relue après `RECHECK` s : un lecteur relié après le lancement (15/12)."""
        import ctypes
        from vectordrive.core import netguard
        k32 = ctypes.windll.kernel32
        with mock.patch.dict(netguard._DRIVES, {'R:': False}), mock.patch.dict(netguard._AT), \
                mock.patch.object(k32, 'GetDriveTypeW', return_value=4) as gd:
            netguard._AT[('lecteur', 'R:')] = time.monotonic()
            self.assertFalse(netguard.is_remote(r'R:\x'))                     # lue il y a peu : gardée
            gd.assert_not_called()
            netguard._AT[('lecteur', 'R:')] = time.monotonic() - netguard.RECHECK - 1
            self.assertTrue(netguard.is_remote(r'R:\x'))                      # relue (appel local, sans serveur)
            self.assertTrue(netguard.is_remote(r'R:\y'))
            self.assertEqual(gd.call_count, 1)                                # une lettre réseau : gardée

    def test_registre_commun_aux_dossiers_de_travail(self):
        from vectordrive.core import netguard
        from vectordrive.ui import workdirs
        self.assertIs(workdirs._DOWN, netguard._DOWN)


class SansFenetre(unittest.TestCase):
    """Fonctions sans fenêtre : polices, plugins, onglets, carnet, journal, explorateur."""

    def _fonts_reset(self):
        from vectordrive.core import fonts
        saved = (fonts._SIG, fonts._KNOWN, fonts._QUICK, list(fonts._HISTORY))

        def back():
            fonts._REMOTE_SEEN.clear()
            fonts._WATCH.clear()
            fonts._BACK.clear()
            fonts._SIG, fonts._KNOWN, fonts._QUICK = saved[:3]
            fonts._HISTORY[:] = saved[3]
            fonts.families.cache_clear()
        self.addCleanup(back)
        fonts._REMOTE_SEEN.clear()
        fonts._BACK.clear()

    def test_polices_dossier_reseau_muet(self):
        from vectordrive.core import fonts
        self._fonts_reset()
        with Reseau() as net, mock.patch.object(fonts, 'FONT_DIRS', [pathlib.Path(DRIVE + r'\Polices')]):
            d, sig = lag(fonts._signature)
        self.assertEqual(net.ui, [], BEFORE)
        self.assertLess(d, LAG)
        self.assertIn([DRIVE + r'\Polices', None], sig)                     # « je ne sais pas », pas « absent »

    def test_police_d_un_partage_muet_jamais_ouverte(self):
        """polices.json garde une police du partage : son texte affiché ne gèle pas, à chaque glyphe (15/12)."""
        from vectordrive.core import fonts, netguard
        self._fonts_reset()
        self.addCleanup(fonts._REMOTE_FAILED.clear)
        self.addCleanup(fonts._REMOTE_OK.clear)
        self.addCleanup(fonts.load.cache_clear)
        ttf = DRIVE + r'\Polices\Essai.ttf'
        with Reseau() as net, mock.patch.object(fonts, 'FONT_DIRS', [pathlib.Path(DRIVE + r'\Polices')]):
            d, _sig = lag(fonts._signature)
            self.assertTrue(netguard.is_down(ttf), 'attente expirée : partage noté muet sans attendre sa réponse')

            def draw():
                out = []
                for ch in 'PLAQUE':
                    for fn in (lambda: fonts.glyph(ttf, 0, ch), lambda: fonts.metrics(ttf, 0),
                               lambda: fonts.load(ttf, 0)):
                        try:
                            fn()
                        except OSError:
                            out.append(1)
                return len(out)
            d2, failed = lag(draw)
            self.assertEqual(failed, 18)
            netguard._DOWN.clear()                        # partage plus noté muet : l'échec du fichier, lui, est gardé
            d3, failed = lag(draw)
            self.assertEqual(failed, 18)
        self.assertEqual(net.ui, [], f'{BEFORE} — {net.where}')
        self.assertLess(max(d, d2, d3), LAG)

    def test_polices_d_un_partage_lent_lues_quand_il_repond(self):
        from vectordrive.core import fonts
        self._fonts_reset()
        root, cache = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(root, 'Polices'))
        with open(os.path.join(root, 'Polices', 'Essai Partage.ttf'), 'wb') as f:
            f.write(b'pas une vraie police')                # l'inventaire est simulé : jamais lue

        def scan():                                      # l'inventaire : les fichiers des dossiers retenus
            return {f.stem.lower(): (str(f), 0) for f, _s, _d in fonts._scan_jobs()[0] if f.suffix == '.ttf'}
        with Vivant(root) as net, mock.patch.object(fonts, 'FONT_DIRS', [pathlib.Path(DRIVE + r'\Polices')]), \
                mock.patch.object(fonts, 'SYSTEM_FONT_DIRS', ()), mock.patch.object(fonts, 'REGISTRY_READER', list), \
                mock.patch.object(fonts, '_scan', scan), mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': cache}):
            fonts.families.cache_clear()
            d, fam = lag(fonts.families)                 # le démarrage : le partage pas encore là
            self.assertLess(d, LAG, BEFORE)
            self.assertEqual(net.ui, [], BEFORE)
            self.assertNotIn('essai partage', fam)
            self.assertFalse(fonts.cache_file().exists(), 'inventaire incomplet : polices.json pas écrit')
            fonts.rebase()
            self.assertTrue(wait_until(fonts._BACK.is_set), 'le partage a répondu')
            fonts.rescan()                               # retour dans VectorDrive (`fonts_rescan`)
            self.assertIn('essai partage', fonts.families(), 'lu quand il a répondu')
            self.assertTrue(fonts.cache_file().exists())

    def test_plugins_dossier_reseau_muet(self):
        from vectordrive import plugins
        self.addCleanup(plugins.UNANSWERED.clear)
        with Reseau() as net, mock.patch.object(plugins, 'PLUGIN_WAIT', 0.3):
            d, got = lag(lambda: (plugins._add_libs(pathlib.Path(DRIVE + r'\Plugins')),
                                  plugins._candidates(pathlib.Path(DRIVE + r'\Plugins')))[1])
        self.assertEqual(got, [])
        self.assertEqual(plugins.UNANSWERED, [DRIVE + r'\Plugins'])      # dit par la fenêtre, pas pris pour vide
        self.assertEqual(net.ui, [], BEFORE)
        self.assertLess(d, LAG)

    def test_plugins_d_un_partage_lent_charges(self):
        from vectordrive import plugins
        self.addCleanup(plugins.UNANSWERED.clear)
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, 'Plugins', 'plug_essai'))
        open(os.path.join(root, 'Plugins', 'plug_essai', '__init__.py'), 'w').close()
        with Vivant(root):                               # 1,2 s : sous l'attente du lancement (`PLUGIN_WAIT`)
            got = plugins._candidates(pathlib.Path(DRIVE + r'\Plugins'))
        self.assertEqual([n for _r, n in got], ['plug_essai'])
        self.assertEqual(plugins.UNANSWERED, [])

    def test_meme_fichier_lecteur_et_unc_sans_le_serveur(self):
        from vectordrive.ui.doctabs import same_file
        local = os.path.join(tempfile.gettempdir(), 'a.vdz')
        with Reseau() as net:
            d, got = lag(lambda: (same_file(DRIVE + r'\Clients\a.vdz', DRIVE.lower() + r'\clients\A.VDZ'),
                                  same_file(DRIVE + r'\Clients\a.vdz', UNC + r'\Clients\a.vdz'),
                                  same_file(UNC.upper() + r'\CLIENTS\A.vdz', DRIVE + r'\Clients\a.vdz'),
                                  same_file(DRIVE + r'\Clients\a.vdz', '//srv/part/Clients/a.vdz'),
                                  same_file(DRIVE + r'\Clients\a.vdz', r'\\srv\autre\Clients\a.vdz'),
                                  same_file(DRIVE + r'\Clients\a.vdz', local)))
        self.assertEqual(got, (True, True, True, True, False, False))
        self.assertEqual(net.ui, [], BEFORE)
        self.assertLess(d, LAG)

    def test_bibliotheque_une_fois_lancee_du_partage(self):
        from vectordrive.ui import symbols
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, 'Bibli'))
        st = types.SimpleNamespace(value=lambda k, d=None: None)
        me = types.SimpleNamespace(ROOTS_KEY=symbols.SymbolPanel.ROOTS_KEY)
        with Vivant(root, 0.01), mock.patch.object(symbols, 'library_root', lambda: pathlib.Path(DRIVE + r'\Bibli')), \
                mock.patch.object(symbols, 'default_roots', lambda: [pathlib.Path(UNC + r'\Bibli')]):
            out = symbols.SymbolPanel._initial_roots(me, st)
        self.assertEqual(len(out), 1, out)

    def test_carnet_et_logo_sur_le_partage(self):
        from vectordrive.io import clients as CL
        from vectordrive.io import proof
        with Reseau() as net:
            d, got = lag(lambda: (CL.load_quick(DRIVE + r'\Carnet'), proof.logo_image(DRIVE + r'\logo.png'),
                                  proof.logo_vector(DRIVE + r'\logo.svg')))
        self.assertEqual(got, ([], None, None))
        self.assertEqual(net.ui, [], BEFORE)
        self.assertLess(d, LAG)

    def test_carnet_local_inchange(self):
        from vectordrive.io import clients as CL
        d = tempfile.mkdtemp()
        CL.add(d, 'Client essai')
        self.assertEqual([c['nom'] for c in CL.load_quick(d)], [c['nom'] for c in CL.load(d)])

    def test_explorateur_partage(self):
        from PySide6.QtGui import QDesktopServices
        from vectordrive.ui import reveal as R
        with Reseau() as net, mock.patch('subprocess.Popen') as po, \
                mock.patch.object(QDesktopServices, 'openUrl', return_value=True) as ou:
            d, got = lag(lambda: R.reveal(DRIVE + r'\Prog\essai.nc'))
        self.assertTrue(got)                             # sans réponse : l'explorateur (jamais lancé ici) attend
        po.assert_called_once()                          # lui-même le serveur
        self.assertIn('explorer /select', po.call_args[0][0])
        ou.assert_not_called()
        self.assertEqual(net.ui, [], BEFORE)
        self.assertLess(d, LAG)


class Fenetre(unittest.TestCase):
    """Les commandes de la fenêtre, le partage Q: éteint ou lent."""

    @classmethod
    def setUpClass(cls):
        from vectordrive import gpu
        from vectordrive.ui.main_window import MainWindow
        cls.old_gpu = gpu._ADAPTERS
        gpu._ADAPTERS = ['Carte essai']                  # F10 : jamais PowerShell
        cls.w = MainWindow()
        if not cls.w.docs:
            cls.w.new_document()

    @classmethod
    def tearDownClass(cls):
        from vectordrive import gpu
        for t in cls.w.docs:
            t.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()
        gpu._ADAPTERS = cls.old_gpu

    def setting(self, key, value):
        self.w.settings.setValue(key, value)
        self.addCleanup(self.w.settings.remove, key)

    def check(self, net, d):
        self.assertEqual(net.ui, [], f'{BEFORE} — {net.where}')
        self.assertLess(d, LAG, BEFORE)

    def test_menus_et_recents(self):
        self.setting('fichiers/recents', [DRIVE + r'\Clients\A\a.vdz', DRIVE + r'\Clients\B\b.dxf'])
        from shiboken6 import isValid

        def show_all():
            for m in self.w.findChildren(QMenu):
                if isValid(m):                           # (un menu refait par un autre s'efface en chemin)
                    m.aboutToShow.emit()
        with Reseau() as net:
            d, _n = lag(show_all)
        self.check(net, d)

    def test_fichier_recent_partage_muet(self):
        self.setting('fichiers/recents', [DRIVE + r'\Clients\A\a.vdz'])
        with Reseau() as net, mock.patch.object(QMessageBox, 'critical') as box:
            d, _got = lag(lambda: self.w.open_recent(1))
        self.assertEqual(box.call_count, 1)
        self.assertIn('ne répond pas', box.call_args[0][2])              # pas « introuvable »
        self.assertEqual(self.w._recent(), [DRIVE + r'\Clients\A\a.vdz'])     # gardé
        self.check(net, d)

    def test_ouvrir_un_fichier_du_partage_muet(self):
        with Reseau() as net, mock.patch.object(QMessageBox, 'critical') as box:
            d, got = lag(lambda: self.w.open_path(DRIVE + r'\Clients\A\a.vdz'))
            from vectordrive.core import netguard        # session, paramètres : les onglets suivants du partage
            self.assertTrue(netguard.is_down(DRIVE + r'\Clients\B\b.vdz'))   # ne sont pas attendus un à un
        self.assertFalse(got)
        self.assertEqual(box.call_count, 1)
        self.assertIn('ne répond pas', box.call_args[0][2])
        self.check(net, d)

    def _vdz_on_share(self, root, rel=r'Clients\A\a.vdz'):
        from vectordrive.core.document import Document
        from vectordrive.io import registry
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        registry.save_document(Document(), p)
        return DRIVE + '\\' + rel

    def _close_tab(self, path):
        from vectordrive.ui.doctabs import same_file
        for i in reversed(range(len(self.w.docs))):
            if same_file(self.w.docs[i].path, path):
                self.w.docs[i].modified = False
                self.w.docs[i].path = None
        if same_file(self.w.path, path):
            self.w.path = None

    def test_ouvrir_un_fichier_du_partage_lent(self):
        root = tempfile.mkdtemp()
        q = self._vdz_on_share(root)
        self.addCleanup(self._close_tab, q)
        with Vivant(root) as net, mock.patch.object(QMessageBox, 'critical') as box:
            d, got = lag(lambda: self.w.open_path(q))
            self.assertTrue(got, 'attendu dans le fil de calcul, jamais pris pour « introuvable »')
            box.assert_not_called()
            i = self.w.tab_of(q)
            self.assertGreaterEqual(i, 0)
            self.assertEqual(self.w.tab_of(UNC + r'\Clients\A\a.vdz'), i)     # pas deux onglets pour un fichier
            self.assertEqual(self.w.tab_of(DRIVE + r'\Clients\A\autre.vdz'), -1)
            st = os.stat(os.path.join(root, r'Clients\A\a.vdz'))
            self.assertEqual(self.w._file_stamps.get(os.path.normcase(q)), (st.st_mtime_ns, st.st_size),
                             'sa date lue avec le fichier, dans le fil de lecture — retenue dès l’ouverture')
        self.check(net, d)
        self.assertNotIn('date-du-fichier', [t.name for t in threading.enumerate()])

    def test_ctrl_s_partage_sans_date_retenue_demande(self):
        root = tempfile.mkdtemp()
        q = self._vdz_on_share(root, r'Clients\A\plaque.vdz')
        with Vivant(root, 0.05) as net:                  # le partage répond, mais la date lue n'a pas été retenue
            d, titles, wrote = self._ctrl_s(net, q, None)
        self.assertEqual(titles, [TITLE_UNKNOWN], 'sans date retenue : « impossible à vérifier », jamais écrit')
        self.assertEqual(wrote, 0)
        self.check(net, d)

    def _ctrl_s(self, share, path, stamp):
        """Ctrl+S de l'onglet du fichier `path` lu tel que `stamp` : (retard, titres des avertissements, écrit ?)."""
        from vectordrive.io import registry
        w = self.w
        w.new_document()
        w.docs[w.doc_index].path = w.path = path
        w._file_stamps = {} if stamp is None else {os.path.normcase(os.path.abspath(path)): stamp}
        self.addCleanup(self._close_tab, path)
        titles = []

        def fake_exec(box):                              # aucun bouton cliqué : comme Échap
            titles.append(box.windowTitle())
            return 0
        with mock.patch.object(QMessageBox, 'exec', fake_exec), mock.patch.object(registry, 'save_document') as sd, \
                mock.patch.object(QMessageBox, 'critical'):
            d, _ = lag(w.save)
        return d, titles, sd.call_count

    def test_ctrl_s_partage_muet_demande(self):
        with Reseau() as net:
            d, titles, wrote = self._ctrl_s(net, DRIVE + r'\Clients\A\plaque.vdz', (1, 1))
        self.assertEqual(titles, [TITLE_UNKNOWN], 'sans réponse : « je ne sais pas », jamais « pas modifié »')
        self.assertEqual(wrote, 0)
        self.check(net, d)

    def test_ctrl_s_partage_lent_fichier_change_ailleurs(self):
        root = tempfile.mkdtemp()
        q = self._vdz_on_share(root, r'Clients\A\plaque.vdz')
        with Vivant(root) as net:
            d, titles, wrote = self._ctrl_s(net, q, (1, 1))     # lu autrement : un autre poste l'a réécrit
        self.assertEqual(titles, [TITLE_CHANGED])
        self.assertEqual(wrote, 0)
        self.check(net, d)

    def test_ctrl_s_partage_rapide_inchange_ecrit(self):
        root = tempfile.mkdtemp()
        q = self._vdz_on_share(root, r'Clients\A\plaque.vdz')
        st = os.stat(os.path.join(root, r'Clients\A\plaque.vdz'))
        with Vivant(root, 0.05) as net:
            d, titles, wrote = self._ctrl_s(net, q, (st.st_mtime_ns, st.st_size))
        self.assertEqual(titles, [])
        self.assertEqual(wrote, 1)
        self.check(net, d)

    def test_changed_on_disk_sans_fenetre_partage_lent(self):
        from vectordrive.ui.mainwin.export import ExportMixin
        root = tempfile.mkdtemp()
        q = self._vdz_on_share(root, r'Clients\A\plaque.vdz')
        me = types.SimpleNamespace(_file_stamps={os.path.normcase(os.path.abspath(q)): (1, 1)})
        with Vivant(root):
            self.assertTrue(ExportMixin.changed_on_disk(me, q))

    def test_onglets_partage_muet(self):
        w = self.w
        w.new_document()
        p = DRIVE + r'\Clients\A\plaque.vdz'
        w.docs[w.doc_index].path = w.path = p
        self.addCleanup(self._close_tab, p)
        w.new_document()                                 # l'onglet du partage n'est plus celui affiché
        old = DRIVE + r'\Clients\B\vieux.vdz'
        self.setting('fichiers/onglets_fermes', [old])
        local = os.path.join(tempfile.gettempdir(), 'pas_ouvert.vdz')
        with Reseau() as net, mock.patch.object(QMessageBox, 'critical') as box:
            d, got = lag(lambda: (w.tab_of(local), w.tab_of(p) >= 0, w.tab_of(UNC + r'\Clients\A\plaque.vdz') >= 0,
                                  w.reopen_tab(old)))
        self.assertEqual(got, (-1, True, True, False))
        self.assertIn('ne répond pas', box.call_args[0][2])
        self.assertIn(old, w._closed_files())            # gardé : à rouvrir quand le partage répondra
        self.check(net, d)

    def test_session_partage_muet_un_seul_attendu(self):
        """Reprise de la session (1374), deux onglets d'un partage éteint : le premier attendu avec Annuler et dit
        « ne répond pas », le suivant du même partage plus attendu ; un onglet du poste rouvert."""
        import json
        from vectordrive.core.document import Document
        from vectordrive.io import registry
        from vectordrive.ui import session as S
        folder = pathlib.Path(tempfile.mkdtemp())
        local = os.path.join(tempfile.mkdtemp(), 'poste.vdz')
        registry.save_document(Document(), local)
        self.addCleanup(self._close_tab, local)
        docs = [{'path': DRIVE + r'\Clients\A\a.vdz', 'file': None, 'current': True},
                {'path': DRIVE + r'\Clients\B\b.vdz', 'file': None},
                {'path': local, 'file': None}]
        (folder / S.INDEX).write_text(json.dumps({'version': S.VERSION, 'docs': docs}), encoding='utf-8')
        with Reseau() as net, mock.patch.object(QMessageBox, 'critical') as box:
            d, got = lag(lambda: S.restore(self.w, folder))
        self.assertEqual(got, 1)
        self.assertEqual(box.call_count, 1, 'le 2e onglet du partage muet n’est plus attendu')
        self.assertIn('ne répond pas', box.call_args[0][2])
        self.assertEqual(len(net.other), 1, net.other)                       # une seule question au partage
        self.check(net, d)

    def test_session_fil_de_lecture_et_sauvegarde_de_fond(self):
        from vectordrive.ui import session as S
        w = self.w
        w.new_document()
        p = DRIVE + r'\Clients\A\plaque.vdz'
        w.docs[w.doc_index].path = w.path = p
        self.addCleanup(self._close_tab, p)
        got = []
        with Reseau() as net:
            th = threading.Thread(target=lambda: got.append(S._there(DRIVE + r'\Clients\A\x.vdz')))
            th.start()                                   # fil de lecture de la reprise pas à pas : demandé
            th.join(10)
            from vectordrive.core import netguard
            self.assertTrue(netguard.is_down(p))         # erreur réseau : partage noté muet
            self.assertFalse(S._there(DRIVE + r'\Clients\B\y.vdz'))          # les suivants : sans question
            d, snap = lag(lambda: S.snapshot(w))         # sauvegarde de fond : sans gel
        self.assertEqual(got, [False])
        self.assertTrue(any(e['path'] == p for e, _s, _t in snap['docs']))
        self.check(net, d)

    def test_fenetre_ouvrir_sur_le_partage(self):
        with Reseau() as net:
            d, dlg = lag(lambda: self.w.file_browser(exec_dialog=False, folder=DRIVE + r'\Clients'))
        self.addCleanup(dlg.deleteLater)
        self.check(net, d)

    def test_bat_carnet_et_logo_du_partage(self):
        from vectordrive.io import proof
        from vectordrive.ui.batdialog import BatDialog
        with Reseau() as net, mock.patch.dict(os.environ, {'VECTORDRIVE_CLIENTS': DRIVE + r'\Carnet'}):
            d, dlg = lag(lambda: BatDialog(self.w, self.w.canvas.doc, proof.ProofInfo(logo=DRIVE + r'\logo.png')))
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.client_book.count(), 1)     # « — choisir un client — » seul
        self.check(net, d)

    def test_journal_des_demandes_sur_le_partage(self):
        from vectordrive.io import mail_log as MLG
        from vectordrive.io import mail_request as MR
        from vectordrive.ui import mail_import as MI
        self.setting('bat/mail_journal', DRIVE + r'\Journal')
        sp = MLG.spool_path()
        self.addCleanup(lambda: [os.remove(f) for f in (sp, sp + '.lock') if os.path.exists(f)])
        self.addCleanup(lambda: setattr(self.w, '_mail_log_mem', []))
        req = MR.read_data('demande.eml', b'From: Client <c@exemple.fr>\r\nSubject: Plaque\r\n\r\nBonjour')
        out = {}
        with Reseau() as net:
            d, got = lag(lambda: MI.log_request(self.w, req, {}, out))
        self.assertEqual(got, '')
        self.assertTrue(out.get('journal_attente'))      # gardée sur le poste, réécrite plus tard
        self.check(net, d)

    def test_bat_depuis_un_mail_du_partage_muet(self):
        from vectordrive.ui import mail_bat_dialog as MB
        with Reseau() as net:
            d, got = lag(lambda: MB.bat_from_mail(self.w, DRIVE + r'\Mails\demande.eml', exec_dialog=False))
        self.assertIsNone(got)
        self.assertIn('ne répond pas', self.w.statusBar().currentMessage())
        self.check(net, d)

    def test_suivi_des_mails_sur_le_partage_lent(self):
        from vectordrive.ui import mail_watch as MW
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, 'Mails'))
        open(os.path.join(root, 'Mails', 'ancien.eml'), 'wb').close()
        self.setting(MW.OPT_ON, True)
        self.setting(MW.OPT_DIR, DRIVE + r'\Mails')
        with Vivant(root) as net:
            d, got = lag(lambda: MW.sync(self.w))
            self.addCleanup(lambda: (got.stop(), setattr(self.w, '_mail_watch', None)))
            self.assertIsNotNone(got)
            self.assertIsNone(got.known)                 # pas encore lu : rien d'oublié ni de proposé
            self.assertTrue(wait_until(lambda: got._reader is not None and not got._reader.is_alive()))
            d2, new = lag(got.check)
        self.assertEqual(new, [])
        self.assertEqual(got.known, {'ancien.eml'})      # sa première réponse : déjà là, jamais proposé
        self.check(net, max(d, d2))

    def test_mise_a_jour_source_sur_le_partage(self):
        with Reseau() as net:
            d, got = lag(lambda: self.w.app_update(params={'source': DRIVE + r'\Partage\LOGICIEL'},
                                                   exec_dialog=False))
        self.assertEqual(got.get('etat'), 'erreur')
        self.check(net, d)

    def test_detecter_la_carte_de_l_assistant(self):
        from vectordrive.agent import local_models as L
        dlg = self.w.options_dialog(exec_dialog=False, page='Assistant')
        self.addCleanup(dlg.deleteLater)
        self.addCleanup(self.w.settings.remove, 'assistant/gpu_local')

        def slow():                                      # nvidia-smi lent (jamais lancé)
            time.sleep(DELAY)
            return 8.0
        with mock.patch.object(L, 'gpu_memory_gb', slow):
            d, got = lag(dlg.local_actions['detect'])
        self.assertEqual(got, 8.0)
        self.assertLess(d, LAG, 'avant : nvidia-smi attendu dans le fil de l’interface')

    def test_vignettes_de_l_explorateur(self):
        from vectordrive import thumbshell as TS
        from vectordrive.core import progress as CP
        self.addCleanup(self.w.settings.remove, 'explorateur/vignettes')

        def slow():                                      # le compilateur C# (jamais lancé)
            time.sleep(DELAY)
            return pathlib.Path('essai.dll')
        with mock.patch.object(TS, 'build', slow), mock.patch.object(TS, 'available', return_value=True), \
                mock.patch.object(TS, 'install', return_value=([], [])) as inst, mock.patch.object(TS, 'uninstall'):
            d, got = lag(lambda: self.w.toggle_shell_thumbs(True, confirm=False))
            self.assertTrue(got)
            self.assertEqual(inst.call_args.kwargs.get('dll'), pathlib.Path('essai.dll'))
            self.assertLess(d, LAG, 'avant : le compilateur attendu dans le fil de l’interface')
            inst.reset_mock()                            # Annuler : rien d'inscrit
            from vectordrive.ui import progress
            with mock.patch.object(progress, 'AUTO_CANCEL_AFTER_MS', 200):
                got = self.w.toggle_shell_thumbs(True, confirm=False)
            self.assertFalse(got)
            inst.assert_not_called()
        self.assertTrue(issubclass(CP.Cancelled, Exception))


class Demarrage(unittest.TestCase):
    """Le démarrage avec des dossiers de réglages sur le partage éteint : aucune question du fil de l'interface."""

    def test_demarrage_sans_attente_reseau(self):
        from vectordrive import gpu
        from vectordrive.ui.main_window import MainWindow
        from PySide6.QtCore import QSettings
        from vectordrive.core import fonts
        st = QSettings(os.environ['VECTORDRIVE_SETTINGS'], QSettings.Format.IniFormat)
        keys = {'symboles/dossiers_extra': DRIVE + r'\Bibli', 'polices/dossiers': DRIVE + r'\Polices',
                'fichiers/recents': [DRIVE + r'\Clients\A\a.vdz']}
        for k, v in keys.items():
            st.setValue(k, v)
        st.sync()
        old = gpu._ADAPTERS
        gpu._ADAPTERS = ['Carte essai']
        w = None
        try:
            with Reseau() as net:
                w = MainWindow()
                lib = w.library_window()
            self.assertEqual(net.ui, [], BEFORE)
            self.assertIsNotNone(lib)
            self.assertIn(pathlib.Path(DRIVE + r'\Polices'), fonts.FONT_DIRS)   # gardé : lu quand il répondra
            self.assertNotIn(DRIVE + r'\Polices', fonts._REMOTE_SEEN)          # (essai à part : partage lent)
        finally:
            for k in keys:
                st.remove(k)
            st.sync()
            gpu._ADAPTERS = old
            p = pathlib.Path(DRIVE + r'\Polices')
            while p in fonts.FONT_DIRS:
                fonts.FONT_DIRS.remove(p)
            fonts._REMOTE_SEEN.clear()
            fonts._BACK.clear()
            fonts.families.cache_clear()
            if w is not None:
                for t in w.docs:
                    t.modified = False
                w.close()
                w.deleteLater()
                app.processEvents()


if __name__ == '__main__':
    unittest.main()
