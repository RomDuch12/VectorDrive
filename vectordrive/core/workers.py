"""Fils de calcul partagés : les opérations de géométrie de shapely (GEOS)
libèrent le verrou de Python, plusieurs retraits d'une même région se
calculent donc vraiment en même temps sur les cœurs du poste.

Nombre de fils : réglage F10 › Performances (`perf/fils`, 0 = automatique :
cœurs − 1), appliqué par `set_count`. Chaque tâche voit l'avancement et
l'annulation du calcul qui l'a lancée (core.progress).
"""
from __future__ import annotations

import contextvars
import os
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from concurrent.futures import Future, ThreadPoolExecutor    # importé au premier calcul, pas au lancement

_COUNT = 0                      # 0 : automatique
_POOL: ThreadPoolExecutor | None = None
_POOL_SIZE = 0
_LOCK = threading.Lock()


class Reader:
    """Un fil de lecture pour une fenêtre (aperçu, vignettes, fiche), créé à la première demande : `submit` rend un
    `Future`, une demande à la fois, dans l'ordre. Même emploi qu'un `ThreadPoolExecutor(1)`, dont Python attend le
    fil à la sortie : une lecture bloquée sur un partage muet gardait VectorDrive en mémoire, la fenêtre fermée
    (27/12). Seulement pour ce qui peut être abandonné : une écriture reste dans un fil que la sortie attend."""

    def __init__(self, name: str):
        import queue
        import weakref
        self._name, self._jobs, self._started = name, queue.SimpleQueue(), False
        weakref.finalize(self, self._jobs.put, None).atexit = False      # la fenêtre partie, le fil finit

    def submit(self, fn, *args) -> Future:
        from concurrent.futures import Future
        fut = Future()
        self._jobs.put((fut, fn, args))
        if not self._started:
            self._started = True
            threading.Thread(target=_read, args=(self._jobs,), daemon=True, name=self._name).start()
        return fut


#: fils des `Reader` en service : [arrêt demandé, demande en cours ou None]
_READING: dict = {}


def _read(jobs) -> None:
    """(Fil d'un `Reader`) les demandes à la suite ; aucune n'est retenue une fois faite."""
    state = _READING[threading.get_ident()] = [False, None]
    try:
        while (job := jobs.get()) is not None:
            state[1], fn, args = job
            if state[0]:                                 # (la sortie : plus rien ne commence)
                state[1].cancel()
            if state[1].set_running_or_notify_cancel():
                try:
                    state[1].set_result(fn(*args))
                except BaseException as ex:              # noqa: BLE001 — rendue à qui lit le résultat
                    state[1].set_exception(ex)
            state[1] = None
            del job, fn, args
    finally:
        _READING.pop(threading.get_ident(), None)


def stop_reading(seconds: float) -> None:
    """La sortie : les `Reader` ne commencent plus rien, la lecture en cours a `seconds` pour finir (un partage muet
    ne retient pas plus). En partant, PySide détruit les objets de Qt de tous les fils : celui qu'une lecture tenait
    (`QBuffer` d'une photo) la faisait tomber, une fermeture sur douze pendant les premières photos (27/12)."""
    from concurrent.futures import wait
    states = list(_READING.values())
    for state in states:
        state[0] = True
    wait([fut for state in states if (fut := state[1]) is not None], timeout=seconds)


def auto_count() -> int:
    return max(1, (os.cpu_count() or 2) - 1)


def count() -> int:
    """Fils de calcul en service."""
    return _COUNT if _COUNT > 0 else auto_count()


def set_count(n: int) -> None:
    """Nombre de fils (0 : automatique) ; le réservoir est refait au prochain usage."""
    global _COUNT
    _COUNT = max(0, int(n or 0))


def _pool() -> ThreadPoolExecutor:
    global _POOL, _POOL_SIZE
    n = count()
    with _LOCK:
        if _POOL is None or _POOL_SIZE != n:
            if _POOL is not None:
                _POOL.shutdown(wait=False)
            from concurrent.futures import ThreadPoolExecutor
            _POOL = ThreadPoolExecutor(max_workers=n, thread_name_prefix='vd-geometrie')
            _POOL_SIZE = n
        return _POOL


def pmap(fn, items) -> list:
    """[fn(x) for x in items], en parallèle sur les fils de calcul (dans
    l'ordre). Un seul fil, un seul élément, ou appel depuis un fil de calcul
    (pas d'imbrication) : à la suite, sans réservoir."""
    items = list(items)
    if len(items) < 2 or count() < 2 or threading.current_thread().name.startswith('vd-geometrie'):
        return [fn(x) for x in items]
    pool = _pool()
    futures = [pool.submit(contextvars.copy_context().run, fn, x) for x in items]
    try:
        return [f.result() for f in futures]
    except BaseException:
        for f in futures:
            f.cancel()
        raise


# --- mémoire : un gros calcul de géométrie prend des dizaines ou des centaines de Mo, autant de fois qu'il y a de
# fils ; les calculs simultanés suivent la mémoire disponible, relue au départ de chacun ----------------------------

#: part de la mémoire disponible laissée aux calculs simultanés (d'autres logiciels en prennent aussi)
MEMORY_SHARE = 0.5
#: … et jamais plus (octets), même sur un poste qui en a beaucoup : au-delà, plus de fils ne va guère plus vite
MEMORY_MAX = 3 * 2 ** 30


_MEMORY_READER: list = []                               # (fonction de Windows, structure) : faites une fois
_MEMORY_LOCK = threading.Lock()                         # une seule structure : une lecture à la fois


def _windows_memory() -> int | None:
    import ctypes
    with _MEMORY_LOCK:
        if not _MEMORY_READER:
            class Status(ctypes.Structure):
                _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
                    (k, ctypes.c_ulonglong) for k in ('total_phys', 'avail_phys', 'total_page', 'avail_page',
                                                      'total_virtual', 'avail_virtual', 'avail_extended')]
            st = Status()
            st.length = ctypes.sizeof(st)
            _MEMORY_READER[:] = [ctypes.windll.kernel32.GlobalMemoryStatusEx, ctypes.byref(st), st]
        read, ref, st = _MEMORY_READER
        if not read(ref):
            return None
        return int(min(st.avail_phys, st.avail_page))


def available_memory() -> int | None:
    """Mémoire vive disponible du poste (octets), bornée par ce que Windows peut encore promettre (fichier d'échange
    compris) ; ailleurs `MemAvailable` de /proc/meminfo (le cache rendu compris) ; None : inconnue."""
    if os.name == 'nt':
        try:
            return _windows_memory()
        except (AttributeError, OSError):
            return None
    try:
        with open('/proc/meminfo', encoding='ascii') as f:
            for line in f:
                if line.startswith('MemAvailable:'):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    try:
        return int(os.sysconf('SC_AVPHYS_PAGES')) * int(os.sysconf('SC_PAGE_SIZE'))
    except (AttributeError, OSError, ValueError):
        return None


def budget() -> float:
    """Octets que les calculs simultanés peuvent prendre à cet instant : la part `MEMORY_SHARE` de la mémoire
    disponible, au plus `MEMORY_MAX`."""
    free = available_memory()
    return MEMORY_MAX if free is None else min(MEMORY_MAX, free * MEMORY_SHARE)


#: pointes réunies de tous les fils (octets) en deçà desquelles rien n'est lu : un petit calcul part comme avant
SMALL_COST = 2 ** 24


def pmap_room(fn, items, cost) -> list:
    """`pmap(fn, items)`, chaque élément ne partant que si la mémoire le permet : `cost(x)`, sa pointe estimée
    (octets). Départs dans l'ordre de la liste : tant que d'autres tournent, le suivant attend que leurs pointes et la
    sienne tiennent dans `budget()`, relu à chaque départ (d'autres logiciels prennent aussi de la mémoire), et aucun
    plus petit ne passe devant lui. Toujours au moins un en cours, jamais plus que les fils ; Annuler vu avant chaque
    départ ; après une erreur, plus aucun départ (l'erreur remonte sans attendre les autres)."""
    from . import progress
    items = list(items)
    costs = [max(0.0, float(cost(x))) for x in items]
    if count() < 2 or len(items) < 2 or max(costs, default=0.0) * count() <= SMALL_COST:
        def plain(k):
            progress.check()
            return fn(items[k])
        return pmap(plain, range(len(items)))
    gate = threading.Condition()
    st = {'next': 0, 'held': 0.0, 'running': 0, 'stop': False}

    def halt():
        with gate:
            st['stop'] = True
            gate.notify_all()

    def run(k):
        try:
            with gate:
                while not st['stop'] and (k != st['next'] or st['running'] and st['held'] + costs[k] > budget()):
                    progress.check()
                    gate.wait(0.2)
                if st['stop']:
                    return None                          # un calcul a échoué : pmap remonte son erreur
                progress.check()
                st['next'] += 1
                st['held'] += costs[k]
                st['running'] += 1
                gate.notify_all()
        except BaseException:
            halt()
            raise
        try:
            return fn(items[k])
        except BaseException:
            halt()
            raise
        finally:
            with gate:
                st['held'] -= costs[k]
                st['running'] -= 1
                gate.notify_all()
    return pmap(run, range(len(items)))


# --- processus : calculs en Python (le verrou de Python n'en laisse passer qu'un par processus) ---------

#: éléments restants au moins pour passer sur plusieurs processus
PARALLEL_MIN = 4
#: durée estimée du reste (s) au-delà de laquelle il passe sur plusieurs processus (chaque processus
#: charge VectorDrive : 1 à 2 s ; un petit travail reste à la suite, sans surcoût)
SWITCH_S = 5.0
#: processus au plus (environ 150 Mo chacun) ; réglage F10 › Performances (perf/processus, 0 : automatique)
PROCESS_MAX = 8
_PROCESSES = 0


def set_processes(n: int) -> None:
    """Processus au plus pour les longs travaux (0 : automatique, jusqu'à PROCESS_MAX)."""
    global _PROCESSES
    _PROCESSES = max(0, int(n or 0))


def process_limit() -> int:
    return _PROCESSES if _PROCESSES > 0 else min(count(), PROCESS_MAX)


def processes(n_items: int, min_items: int | None = None) -> int:
    """Processus pour `n_items` éléments restants : 1 (à la suite) en dessous
    de `min_items`, sinon la limite réglée (ou automatique), bornée."""
    if n_items < (PARALLEL_MIN if min_items is None else min_items):
        return 1
    return max(1, min(process_limit(), n_items // 2))


def exit_with_parent() -> None:
    """Dans un processus de calcul : s'arrêter dès que le processus parent
    disparaît (application fermée brutalement, serveur de vignettes arrêté) —
    sinon il resterait en mémoire, orphelin."""
    import multiprocessing
    from multiprocessing.connection import wait
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def watch():
        wait([parent.sentinel])
        os._exit(0)
    threading.Thread(target=watch, daemon=True, name='vd-parent').start()


def terminate_pool(pool) -> None:
    """Processus d'un réservoir arrêtés tout de suite (sortie du programme)."""
    if pool is None:
        return
    for p in list(getattr(pool, '_processes', {}).values()):
        try:
            p.terminate()
        except Exception:                                # noqa: BLE001 — déjà parti
            pass
    pool.shutdown(wait=False, cancel_futures=True)


def _start_process(plugins: bool) -> None:
    """Processus de calcul : formats et lecteurs des plugins comme dans l'application."""
    from .. import winpaths  # noqa: F401 — lecteur verrouillé : « absent » comme dans l'application
    exit_with_parent()
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    if plugins:
        from .. import plugins as PL
        PL.load()


def _apply_chunk(fn, jobs: list) -> list:
    return [fn(*job) for job in jobs]


def adaptive_map(fn, jobs: list, *, text: str = 'Objet {0} sur {1}', switch_s: float | None = None,
                 min_items: int | None = None) -> list:
    """[fn(*job) for job in jobs], dans l'ordre : à la suite tant que le reste
    s'annonce court ; au-delà de `switch_s` estimées, le reste sur des
    processus (avancement suivi, Annuler entre deux paquets). `fn` et les
    `jobs` doivent pouvoir passer d'un processus à l'autre (fonction du
    module, données simples ou objets du dessin)."""
    import time
    from . import progress
    switch_s = SWITCH_S if switch_s is None else switch_s
    out = []
    t0 = time.perf_counter()
    for i, job in enumerate(jobs):
        left = len(jobs) - i
        if i and (time.perf_counter() - t0) / i * left > switch_s and processes(left, min_items) > 1:
            return out + run_pool(fn, jobs[i:], offset=i, total=len(jobs), text=text, min_items=min_items)
        progress.step(i, len(jobs), text)
        out.append(fn(*job))
    return out


def run_pool(fn, jobs: list, *, offset: int = 0, total: int | None = None, text: str = 'Objet {0} sur {1}',
             min_items: int | None = None, limit: int | None = None) -> list:
    """[fn(*job) for job in jobs] sur des processus, dans l'ordre (paquets de
    plusieurs éléments : peu d'échanges pour de petits calculs). `limit` : processus au plus (calculs gourmands en
    mémoire). Annuler, ou une erreur : les processus sont arrêtés, leur calcul ne finit pas pour rien."""
    import multiprocessing
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
    from . import progress
    from .. import plugins as PL
    total = total or len(jobs)
    n = max(1, min(processes(len(jobs), min_items), limit or PROCESS_MAX))
    size = max(1, len(jobs) // (n * 8))
    chunks = [jobs[k:k + size] for k in range(0, len(jobs), size)]
    out: list = [None] * len(chunks)
    ctx = multiprocessing.get_context('spawn')
    with ProcessPoolExecutor(n, mp_context=ctx, initializer=_start_process,
                             initargs=(bool(PL.REGISTRY.plugins),)) as ex:
        futures = {ex.submit(_apply_chunk, fn, c): k for k, c in enumerate(chunks)}
        pending = set(futures)
        try:
            while pending:
                finished = sum(len(chunks[futures[f]]) for f in futures if f not in pending)
                progress.step(offset + finished, total, text)
                ready, pending = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                for f in ready:
                    out[futures[f]] = f.result()
        except BaseException:
            terminate_pool(ex)
            raise
    return [r for part in out for r in part]
