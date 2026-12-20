"""Un calcul sur une donnée non fiable (pièce jointe d'un mail) dans un PROCESSUS à part (15/12) : le verrou de Python y
est le sien (l'interface reste vive), son temps et sa mémoire sont bornés, et il s'arrête pour de bon à la demande.

Lancé comme les autres processus de calcul de VectorDrive (`multiprocessing` « spawn », `freeze_support` en tête du
programme : dans l'exécutable, pas de seconde fenêtre). Le résultat revient en texte JSON et en octets, jamais en
objets Python : un processus détourné par la pièce ne fait rien exécuter ici. Sous Windows, un « job » borne sa mémoire
et lui interdit de lancer un programme.
"""
from __future__ import annotations

import atexit
import json
import os
import pathlib
import tempfile
import threading
import time
import weakref

PREFIX = 'vd_apercu_'                                    # dossiers temporaires d'un processus, dans celui du poste
OLD_S = 86400.0                                          # un dossier laissé par un arrêt brutal : effacé après ce temps
START_S = 60.0                                           # lancement du processus (il charge VectorDrive)
MEMORY = 2 * 1024 ** 3                                   # mémoire au plus (octets)
POLL_S = 0.05


class Stopped(Exception):
    """Arrêté à la demande (Annuler, autre pièce, fenêtre fermée)."""


class TooLong(Exception):
    """Délai dépassé : le processus a été arrêté."""


class Lost(Exception):
    """Le processus s'est arrêté seul : mémoire épuisée, lecteur planté."""


class NotStarted(Lost):
    """Le processus n'a pas pu être lancé : la donnée n'y est pour rien."""


# --- dans le processus ---------------------------------------------------------------------------------------------
def limit_this_process(memory: int = MEMORY) -> bool:
    """Borne la mémoire de ce processus et lui interdit d'en lancer un autre ; faux si le poste ne le permet pas."""
    if os.name != 'nt':
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
            return True
        except (ImportError, ValueError, OSError):
            return False
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                    ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                    ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                    ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD),
                    ('SchedulingClass', wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [('Basic', Basic), ('IoInfo', ctypes.c_uint64 * 6), ('ProcessMemoryLimit', ctypes.c_size_t),
                    ('JobMemoryLimit', ctypes.c_size_t), ('PeakProcessMemoryUsed', ctypes.c_size_t),
                    ('PeakJobMemoryUsed', ctypes.c_size_t)]
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.SetErrorMode(0x0001 | 0x0002)                      # un plantage : pas de fenêtre de Windows
    job = k.CreateJobObjectW(None, None)                 # (gardé ouvert : il vit autant que le processus)
    if not job:
        return False
    info = Extended()
    info.Basic.LimitFlags = 0x0100 | 0x0008 | 0x0400     # mémoire du processus, processus actifs, fin sans fenêtre
    info.Basic.ActiveProcessLimit = 1
    info.ProcessMemoryLimit = memory
    return bool(k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                and k.AssignProcessToJobObject(job, k.GetCurrentProcess()))


def _serve(conn, target: str, plugins: bool, memory: int, lang: str) -> None:
    """Le processus : `target` (« module:fonction ») appelée pour chaque demande, fn(nom, données, page, dossier) →
    (dictionnaire pour JSON, octets)."""
    import importlib

    from .. import i18n
    from . import workers
    workers._start_process(plugins)
    i18n.set_language(lang)                              # les textes rendus sont montrés tels quels
    limit_this_process(memory)
    module, _, name = target.partition(':')
    fn = getattr(importlib.import_module(module), name)
    conn.send_bytes(b'{}')                               # prêt
    while True:
        try:
            ask = json.loads(conn.recv_bytes())
            data = conn.recv_bytes()
        except (EOFError, OSError):
            return
        try:
            head, body = fn(ask['name'], data, ask['page'], ask['folder'])
        except MemoryError:
            os._exit(3)
        except Exception as ex:                          # noqa: BLE001 — donnée abîmée : dite
            head, body = {'failed': str(ex)[:200] or type(ex).__name__}, b''
        conn.send_bytes(json.dumps(head).encode())
        conn.send_bytes(body)


# --- dans l'application --------------------------------------------------------------------------------------------
def clear_old_folders(folder=None, age: float = OLD_S) -> int:
    """Les dossiers `PREFIX…` laissés par un arrêt brutal, plus vieux de `age` secondes, effacés : seulement des
    fichiers puis le dossier vide, jamais un lien suivi. Rend leur nombre."""
    n, now = 0, time.time()
    try:
        dirs = [e for e in os.scandir(folder or tempfile.gettempdir())
                if e.name.startswith(PREFIX) and e.is_dir(follow_symlinks=False) and not os.path.isjunction(e.path)]
    except OSError:
        return 0
    for e in dirs:
        try:
            if now - e.stat(follow_symlinks=False).st_mtime < age:
                continue
            for f in list(os.scandir(e.path)):
                if f.is_file(follow_symlinks=False):
                    os.unlink(f.path)
            os.rmdir(e.path)
            n += 1
        except OSError:                                  # pris par un autre programme, ou pas à nous
            continue
    return n


_LIVE: list = []


def _end_all() -> None:
    """L'application se ferme : ni processus ni dossier laissés."""
    for ref in _LIVE:
        g = ref()
        if g is not None and g.process is not None:
            g._end()


class Guarded:
    """Un processus, gardé d'une demande à la suivante, relancé s'il a été arrêté. `call` attend le résultat dans un fil
    de travail (jamais celui de l'interface) ; `kill` l'arrête depuis n'importe quel fil, sans attendre."""

    _cleared = False

    def __init__(self, target: str, memory: int = MEMORY):
        self.target, self.memory = target, memory
        self.process = None
        self.conn = None
        self.folder = ''
        self.started = 0                                 # processus lancés (essais)
        self.closed = False
        self._lock = threading.Lock()
        if not _LIVE:
            atexit.register(_end_all)
        _LIVE.append(weakref.ref(self))

    def alive(self) -> bool:
        p = self.process
        return p is not None and p.is_alive()

    def _start(self) -> None:
        import multiprocessing

        from .. import i18n
        from .. import plugins as PL
        if not Guarded._cleared:
            Guarded._cleared = True
            clear_old_folders()
        self._end()
        ctx = multiprocessing.get_context('spawn')
        here, there = ctx.Pipe()
        try:
            self.folder = tempfile.mkdtemp(prefix=PREFIX)
            p = ctx.Process(target=_serve, daemon=True, name='vd-apercu',
                            args=(there, self.target, bool(PL.REGISTRY.plugins), self.memory, i18n.language()))
            p.start()
        except (OSError, ValueError, RuntimeError, ImportError, AssertionError) as ex:
            here.close()
            raise NotStarted(f'{type(ex).__name__} : {ex}') from ex
        finally:
            there.close()
        self.process, self.conn = p, here
        self.started += 1
        self._wait(START_S, lambda: self.closed)         # une autre pièce choisie pendant le lancement : il servira
        self.conn.recv_bytes()

    def _wait(self, limit: float, stopped) -> None:
        end = time.monotonic() + limit
        while not self.conn.poll(POLL_S):
            if stopped():
                raise Stopped
            if time.monotonic() > end:
                raise TooLong
            if not self.process.is_alive() and not self.conn.poll(0):
                raise Lost('processus arrêté')

    def call(self, name: str, data: bytes, page: int = 0, limit: float = 20.0, stopped=lambda: False) -> tuple:
        """(dictionnaire, octets) rendus par la fonction. `limit` : secondes au plus (hors lancement) ; `stopped()`
        vrai : arrêt. Lève `Stopped`, `TooLong` ou `Lost` ; le processus qui calculait est alors déjà arrêté, son
        dossier effacé."""
        with self._lock:
            if self.closed or stopped():                 # (une demande abandonnée avant son tour)
                raise Stopped
            try:
                if not self.alive():
                    self._start()
            except (OSError, EOFError, ValueError, Stopped, TooLong, Lost) as ex:
                self._end()
                if self.closed:
                    raise Stopped from ex
                raise NotStarted(f'{type(ex).__name__} : {ex}') from ex
            if stopped():
                raise Stopped
            try:
                self.conn.send_bytes(json.dumps({'name': str(name), 'page': int(page),
                                                 'folder': self.folder}).encode())
                self.conn.send_bytes(data)
                self._wait(limit, stopped)
                head = json.loads(self.conn.recv_bytes())
                return (head if isinstance(head, dict) else {}), self.conn.recv_bytes()
            except (Stopped, TooLong, Lost):
                self._end()
                raise
            except (OSError, EOFError, ValueError) as ex:
                self._end()
                if stopped():                            # (arrêté par `kill` en pleine attente)
                    raise Stopped from ex
                raise Lost('processus arrêté') from ex

    def kill(self) -> None:
        p = self.process
        if p is not None:
            try:
                p.kill()
            except (OSError, ValueError, AttributeError):
                pass

    def close(self) -> None:
        """Le processus arrêté et son dossier effacé, pour de bon (attend la fin de la demande en cours : à appeler d'un
        fil de travail)."""
        self.closed = True
        self.kill()
        with self._lock:
            self._end()

    def _end(self) -> None:
        self.kill()
        p, self.process = self.process, None
        if p is not None:
            p.join(5)
        conn, self.conn = self.conn, None
        if conn is not None:
            conn.close()
        folder, self.folder = self.folder, ''
        if folder:
            for f in pathlib.Path(folder).glob('*'):
                try:
                    f.unlink()
                except OSError:
                    pass
            try:
                os.rmdir(folder)
            except OSError:                              # effacé plus tard (`clear_old_folders`)
                pass
