"""Sonde des gels (demande du 15/12 : « les lags de certaines fonctions qui donnent l'impression que vd ne répond pas
et windows propose de kill or wait »).

Windows grise la fenêtre et propose « Fermer le programme / Attendre » quand le fil de l'interface ne traite plus ses
messages pendant 5 s. La sonde le voit avant : un minuteur du fil de l'interface (`BEAT_MS`) note l'heure de son
dernier passage ; un fil de garde léger (`vd-sonde-gels`, réveillé toutes les `POLL_S`) regarde cette heure. Passé
`THRESHOLD_S` sans battement, le fil de l'interface est gelé : la garde relève sa pile Python (`sys._current_frames`)
toutes les `SAMPLE_S`, avec la commande en cours (`note_command`, posé par le lancement des commandes de la fenêtre),
et l'écrit dans le **journal des gels** (`journal_path` : `journaux/gels.jsonl` du dossier des données, une ligne JSON
par gel, tournant et borné : `MAX_BYTES`, une copie d'avant `gels.1.jsonl` ; jamais dans les dossiers de
l'utilisateur). Le gel est écrit dès qu'il est vu, puis après `WRITE_EVERY_S`, puis à des intervalles doublés (5 s,
15 s, 35 s…), puis à sa fin : un programme fermé de force pendant le gel (« Fermer le programme ») laisse sa trace,
un long gel n'emplit pas le journal.

Coût : un battement de minuteur toutes les `BEAT_MS` et un réveil du fil de garde toutes les `POLL_S` ; rien d'autre
tant que tout va bien. Limite : un code natif qui garde le GIL arrête aussi le fil de garde ; le gel est alors vu à
sa fin (pile prise après, ou par le battement lui-même : écart entre deux battements, sans pile) ; `gil` : le temps
où la garde elle-même n'a pas pu tourner. Veille du poste ou processus suspendu (la garde arrêtée presque tout
l'écart, `STALL_SHARE`, sans calcul du processus pendant, `CPU_SHARE`) : pas un gel. La sonde s'arrête à la sortie
de la boucle d'événements (`aboutToQuit`) : la fermeture qui suit n'est pas un gel.

Réglage F10 › Performances : `perf/sonde_gels` (active d'office) ; bouton « Journal des gels… » (`journal_dialog` :
les gels, du plus récent, avec la fonction en cause ; Copier, pour un rapport). `outils/chasse_gels.py` s'en sert
pour classer les pires gels sur des données fabriquées. La variable d'environnement `VECTORDRIVE_SONDE_GELS=0` la
tient éteinte (essais), sauf démarrage explicite (`start`)."""
from __future__ import annotations

import collections
import datetime as dt
import json
import os
import pathlib
import sys
import threading
import time

from ..i18n import tr

#: le fil de l'interface est dit gelé après ce temps sans battement (s) ; Windows propose « Fermer » à 5 s
THRESHOLD_S = 2.0
#: battement du minuteur dans le fil de l'interface (ms)
BEAT_MS = 200
#: réveil du fil de garde (s)
POLL_S = 0.1
#: pendant un gel, une pile relevée tous les… (s)
SAMPLE_S = 0.5
#: piles gardées au plus par gel (les premières, puis une sur deux… : `_keep`)
MAX_SAMPLES = 40
#: piles écrites au journal par gel (réparties du début à la fin) ; la fonction en cause, le goulot et le profil sont
#: calculés sur toutes
JOURNAL_PILES = 6
#: profondeur de pile gardée (les appels les plus profonds)
MAX_DEPTH = 60
#: un gel en cours est réécrit au journal après… (s), puis à des intervalles doublés
WRITE_EVERY_S = 5.0
#: au-delà, le journal passe dans `gels.1.jsonl` (l'ancienne copie oubliée) : deux fois cela au plus sur le disque
MAX_BYTES = 512_000
#: un « gel » plus long que cela est une mise en veille du poste : oublié
SLEEP_S = 600.0
FOLDER = 'journaux'
NAME = 'gels.jsonl'
#: gels finis gardés en mémoire pour la séance (le dernier à la fin)
RECENT = 200
ENV = 'VECTORDRIVE_SONDE_GELS'

#: la garde arrêtée au moins cette part d'un écart, et le processus sans calcul pendant (`CPU_SHARE` du temps au
#: plus) : poste en veille ou processus suspendu, pas un gel
STALL_SHARE = 0.8
CPU_SHARE = 0.1

_probe = None                                            # la sonde de la séance (`start`)
_running: list = []                                      # commandes en cours (imbriquées) : (libellé, depuis)
_last_cmd = ['', 0.0]                                    # la dernière commande lancée : libellé, depuis (monotonic)
_lock = threading.Lock()                                 # écriture du journal


def journal_path() -> pathlib.Path:
    """Le journal des gels : `journaux/gels.jsonl` du dossier des données de VectorDrive."""
    from ..portable import data_dir
    return data_dir() / FOLDER / NAME


def note_command(label: str) -> None:
    """Commande lancée (libellé montré) : dite au journal si un gel survient pendant. Chaque `note_command` a son
    `command_done` (la fenêtre le pose après le slot de l'action, quelle qu'en soit l'issue)."""
    now = time.monotonic()
    _last_cmd[:] = [str(label or ''), now]
    _running.append((str(label or ''), now))
    del _running[:-16]                                   # borné (un slot sorti en erreur n'a pas eu sa fin)


def command_done() -> None:
    """La commande la plus récente est finie (son libellé reste : « dernière commande »)."""
    if _running:
        _running.pop()


def current_command() -> tuple:
    """(libellé, depuis, en cours) : la commande en cours la plus intérieure, sinon la dernière lancée."""
    if _running:
        label, since = _running[-1]
        return label, since, True
    return _last_cmd[0], _last_cmd[1], False


def short_file(filename: str) -> str:
    """Un fichier de pile sans le chemin du poste : `vectordrive/…`, `outils/…`, le reste après `site-packages`,
    sinon son seul nom."""
    parts = pathlib.PurePath(str(filename)).parts
    for mark in ('vectordrive', 'outils', 'tests'):
        if mark in parts:
            i = len(parts) - 1 - parts[::-1].index(mark)
            return '/'.join(parts[i:])
    if 'site-packages' in parts:
        return '/'.join(parts[parts.index('site-packages') + 1:])
    return parts[-1] if parts else str(filename)


def stack_of(thread_id: int) -> list:
    """La pile Python d'un fil, de l'appel le plus extérieur au plus profond : [[fichier, ligne, fonction]] (les
    `MAX_DEPTH` plus profonds) ; [] si le fil n'existe plus. Lue directement dans les cadres (`f_code`, `f_lineno`) :
    ni source relue ni `linecache` (aucun accès disque, pas même un `os.stat`)."""
    frame = sys._current_frames().get(thread_id)
    out = []
    try:
        f = frame
        while f is not None and len(out) < MAX_DEPTH:
            co = f.f_code
            out.append([short_file(co.co_filename), f.f_lineno or 0, co.co_name])
            f = f.f_back
    except Exception:                                    # noqa: BLE001 — une pile illisible n'arrête pas la garde
        return []
    finally:
        del frame
        f = None
    out.reverse()
    return out


def _ours(frame) -> bool:
    return frame[0].startswith('vectordrive/') and not frame[0].endswith('/freeze_probe.py')


def culprit(stack: list):
    """L'appel le plus profond de VectorDrive dans une pile ([fichier, ligne, fonction]), sinon le plus profond ;
    None pour une pile vide."""
    for f in reversed(stack):
        if _ours(f):
            return f
    return stack[-1] if stack else None


def entry(stack: list):
    """Le premier appel de VectorDrive de la pile (la commande, le geste, le minuteur qui l'a lancé)."""
    return next((f for f in stack if _ours(f)), None)


#: le fil de l'interface attend un calcul (`ui/progress.run`) mais ne bat plus : le fil de travail garde le GIL dans
#: un appel natif ; ses piles (fils nommés ainsi) sont relevées avec celle de l'interface
WAIT_FILE = 'vectordrive/ui/progress.py'
WORKER_PREFIX = 'vd-calcul'


def sample_culprit(s: dict):
    """(appel en cause, nom du fil) d'une pile relevée : celui du fil de l'interface ; s'il attend un calcul suivi,
    celui du fil de travail relevé avec lui."""
    c = culprit(s.get('pile') or [])
    if c is not None and c[0] == WAIT_FILE:
        for name, st in (s.get('fils') or {}).items():
            w = culprit(st)
            if w is not None:
                return w, name
    return c, ''


def worst(samples: list):
    """La fonction en cause d'un gel : celle (fichier, fonction) qui revient le plus souvent comme `sample_culprit`
    dans ses piles, avec la ligne la plus fréquente : (appel, piles où elle est en cause, fil — '' : celui de
    l'interface) ; (None, 0, '') sans pile."""
    count = collections.Counter()
    lines = collections.defaultdict(collections.Counter)
    threads = {}
    for s in samples:
        c, th = sample_culprit(s)
        if c is None:
            continue
        count[(c[0], c[2])] += 1
        lines[(c[0], c[2])][c[1]] += 1
        threads[(c[0], c[2])] = th
    if not count:
        return None, 0, ''
    (f, fn), n = count.most_common(1)[0]
    return [f, lines[(f, fn)].most_common(1)[0][0], fn], n, threads[(f, fn)]


def profile(samples: list, top: int = 10) -> list:
    """Les appels de VectorDrive les plus présents dans les piles d'un gel (temps inclusif) : [(part 0..1, [fichier,
    ligne, fonction])], du plus présent au moins présent ; les piles des fils de calcul comptent quand l'interface
    les attendait. Une fonction compte une fois par pile, quelle que soit la ligne où elle en était (la plus fréquente
    est dite) : comptée ligne par ligne, une boucle présente tout le temps était dite à 60 % et à 40 % (24/12)."""
    count = collections.Counter()
    lines = collections.defaultdict(collections.Counter)
    n = 0
    for s in samples:
        st = list(s.get('pile') or [])
        c = culprit(st)
        if c is not None and c[0] == WAIT_FILE:
            for other in (s.get('fils') or {}).values():
                st += other
        if not st:
            continue
        n += 1
        here = {tuple(f) for f in st if _ours(f)} or {tuple(culprit(st))}          # sinon : le plus profond
        count.update({(f[0], f[2]) for f in here})
        for f in sorted(here, key=str):                  # à égalité, toujours la même ligne
            lines[(f[0], f[2])][f[1]] += 1
    return [(k / n, [f, lines[(f, fn)].most_common(1)[0][0], fn]) for (f, fn), k in count.most_common(top)] \
        if n else []


def bottleneck(samples: list, share: float = 0.8):
    """Le goulot d'un gel : l'appel de VectorDrive le plus profond présent (fichier, fonction) dans au moins `share`
    des piles du fil de l'interface — la fonction à rendre plus rapide ou à passer dans un fil de travail, quand la
    fonction en cause varie d'une pile à l'autre (un filtre appelé mille fois, un tracé…) ; None sans pile."""
    piles = [s.get('pile') or [] for s in samples if s.get('pile')]
    if not piles:
        return None
    count = collections.Counter()
    for st in piles:
        count.update({(f[0], f[2]) for f in st if _ours(f)})
    need = share * len(piles)
    for f in reversed(piles[-1]):
        if _ours(f) and count[(f[0], f[2])] >= need:
            return f
    return None


def spread(samples: list, k: int) -> list:
    """Au plus `k` éléments répartis régulièrement, le premier et le dernier compris."""
    n = len(samples)
    if n <= k:
        return list(samples)
    if k <= 1:
        return list(samples[:k])
    return [samples[round(i * (n - 1) / (k - 1))] for i in range(k)]


def _boost() -> None:
    """Le fil de garde en priorité haute (Windows) : il dort presque toujours, mais doit être servi dès son réveil,
    même quand le poste est chargé et que le fil de l'interface calcule (sinon le gel passe sans pile)."""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        k = ctypes.WinDLL('kernel32')
        k.GetCurrentThread.restype = ctypes.c_void_p
        k.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        k.SetThreadPriority(k.GetCurrentThread(), 2)     # THREAD_PRIORITY_HIGHEST
    except (AttributeError, OSError):
        pass


def _keep(samples: list, s: dict, most: int) -> None:
    """Ajoute une pile ; au-delà de `most`, une sur deux des plus anciennes (après la première) est oubliée : le
    début et la fin d'un long gel restent."""
    samples.append(s)
    if len(samples) > most:
        del samples[1:len(samples) // 2:2]


class Probe:
    """Fil de garde et battement ; `threshold`, `sample_s`, `beat_ms` : réglables (chasse) ; `write` : au journal
    (`path`, d'office `journal_path()`) ; `on_freeze(rec)` : appelé par le fil de garde à la fin de chaque gel."""

    def __init__(self, threshold: float = THRESHOLD_S, *, sample_s: float = SAMPLE_S, beat_ms: int = BEAT_MS,
                 poll_s: float = POLL_S, path=None, write: bool = True, max_samples: int = MAX_SAMPLES,
                 on_freeze=None):
        self.threshold = float(threshold)
        self.sample_s = float(sample_s)
        self.beat_ms = int(beat_ms)
        self.poll_s = float(poll_s)
        self.path = pathlib.Path(path) if path is not None else None
        self.write = write
        self.max_samples = int(max_samples)
        self.on_freeze = on_freeze
        self.freezes = collections.deque(maxlen=RECENT)  # gels finis (dict), le dernier à la fin
        self.current = None                              # gel en cours (dict), lu par la garde seulement
        self._last = time.monotonic()                    # dernier battement (fil de l'interface)
        self._cpu_beat = time.process_time()             # temps de calcul du processus au dernier battement
        self._prev_cpu = self._cpu_beat                  # … au dernier passage de la garde
        self._beats = 0
        self._checks = 0                                 # passages de la garde
        self._missed = collections.deque()               # (début, fin, calcul) des gels vus par le seul battement
        self._seen = collections.deque(maxlen=64)        # débuts des gels vus par la garde
        self._stalls = collections.deque(maxlen=64)      # (début, fin) des arrêts de la garde elle-même
        self.suspensions = 0                             # veilles et suspensions du processus écartées
        self._stop = threading.Event()
        self._thread = None
        self._timer = None
        self._quit = None
        self._main = threading.main_thread().ident
        self._n = 0

    # --- fil de l'interface ---------------------------------------------------------------------------------------
    def start(self) -> 'Probe':
        """Le battement (dans le fil qui appelle : celui de l'interface) et le fil de garde ; arrêtée à la sortie de
        la boucle d'événements (`aboutToQuit` : la fermeture qui suit, hors boucle, n'est pas un gel)."""
        from PySide6.QtCore import QCoreApplication, QTimer
        self._main = threading.get_ident()
        self._last = time.monotonic()
        self._cpu_beat = self._prev_cpu = time.process_time()
        self._timer = QTimer()
        self._timer.setInterval(self.beat_ms)
        self._timer.timeout.connect(self._beat)
        self._timer.start()
        app = QCoreApplication.instance()
        if app is not None:
            self._quit = lambda: self.stop()
            app.aboutToQuit.connect(self._quit)
        self._stop.clear()
        self._thread = threading.Thread(target=self._watch, name='vd-sonde-gels', daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        """Arrête la garde (un gel en cours est écrit tel quel) et le battement."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)
        self._thread = None
        if self._timer is not None:
            try:
                self._timer.stop()
            except RuntimeError:                         # minuteur déjà détruit (fin de l'application)
                pass
        self._timer = None
        if self._quit is not None:
            from PySide6.QtCore import QCoreApplication
            app = QCoreApplication.instance()
            try:
                if app is not None:
                    app.aboutToQuit.disconnect(self._quit)
            except (RuntimeError, TypeError):            # déjà défait
                pass
            self._quit = None

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _beat(self) -> None:
        now = time.monotonic()
        cpu = time.process_time()
        gap, used = now - self._last, cpu - self._cpu_beat
        self._last, self._cpu_beat = now, cpu
        self._beats += 1
        if gap >= self.threshold and self.current is None:   # gel que la garde n'a pas vu (arrêtée aussi, ou fini
            self._missed.append((now - gap, now, used))      # entre deux passages) : écrit par elle, sans pile

    def settle(self, timeout: float = 5.0) -> bool:
        """Essais et chasse : laisse tourner la boucle d'événements jusqu'à ce que la garde ait clos le gel en cours ;
        rend True s'il n'y en a plus."""
        from PySide6.QtCore import QCoreApplication, QEventLoop
        end = time.monotonic() + timeout
        start = self._beats
        checks = None
        while time.monotonic() < end:
            QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            if self._beats >= start + 2 and checks is None:
                checks = self._checks                    # la garde passe encore deux fois après les battements
            if checks is not None and self._checks >= checks + 2 and self.current is None and not self._missed:
                return True
            time.sleep(0.01)
        return self.current is None

    # --- fil de garde ---------------------------------------------------------------------------------------------
    def _watch(self) -> None:
        _boost()
        prev = time.monotonic()
        while not self._stop.wait(self.poll_s):
            try:
                prev = self._check(prev)
            except Exception:                            # noqa: BLE001 — la garde ne doit jamais tomber
                prev = time.monotonic()
            self._checks += 1
        cur = self.current
        if cur is not None:                              # arrêtée pendant un gel : fini si le battement est revenu
            back = self._last > cur['_t0']
            self._close(cur, self._last if back else time.monotonic(), finished=back)

    def _new(self, t0: float, now: float) -> dict:
        """Un gel commencé à `t0` (horloge monotone), vu à `now`."""
        self._n += 1
        self._seen.append(t0)
        label, since, running = current_command()
        return {'_t0': t0, '_next': now, '_written': now, '_wait': WRITE_EVERY_S, 'gil': 0.0, 'samples': [],
                'id': f'{os.getpid()}-{int(time.time() * 1000)}-{self._n}',
                'quand': (dt.datetime.now() - dt.timedelta(seconds=now - t0)).isoformat(timespec='seconds'),
                'commande': label, 'commande_en_cours': running,
                'commande_depuis': round(max(0.0, t0 - since), 2) if since else None}

    def _stalled_within(self, t0: float, t1: float) -> float:
        """Temps où la garde elle-même était arrêtée entre `t0` et `t1`."""
        return sum(max(0.0, min(b, t1) - max(a, t0)) for a, b in list(self._stalls))

    def _asleep(self, span: float, stalled: float, used: float) -> bool:
        """Veille du poste ou processus suspendu : la garde arrêtée presque tout l'écart et presque aucun calcul du
        processus pendant (un code natif qui garde le GIL, lui, calcule)."""
        return span > 0 and stalled >= STALL_SHARE * span and used < CPU_SHARE * span

    def _check(self, prev: float) -> float:
        now = time.monotonic()
        cpu = time.process_time()
        stalled = now - prev - self.poll_s               # la garde elle-même retenue (GIL gardé, veille, suspension)
        used, self._prev_cpu = cpu - self._prev_cpu, cpu
        if stalled > 0.2:
            self._stalls.append((now - stalled, now))
            if stalled >= self.threshold and self._asleep(stalled, stalled, used):
                self.suspensions += 1                    # veille ou suspension : rien n'est un gel, tout repart
                cur = self.current
                if cur is not None:                      # un gel commencé avant : clos là où la garde s'est arrêtée
                    self._close(cur, now - stalled)
                self._last = now
                return now
        while self._missed:                              # gels vus par le seul battement : sans pile
            t0, end, spent = self._missed.popleft()
            span = end - t0
            blind_stall = self._stalled_within(t0, end)
            if t0 in self._seen or span > SLEEP_S or self._asleep(span, blind_stall, spent):
                continue
            blind = self._new(t0, now)
            blind['gil'] = blind_stall                   # « natif » seulement si la garde était arrêtée elle aussi
            self._close(blind, end)
        last = self._last
        cur = self.current
        if cur is not None and last > cur['_t0']:        # le battement est revenu : fin du gel
            if stalled > 0.2:
                cur['gil'] += stalled
            self._close(cur, last)
            return now
        late = now - last
        if late > SLEEP_S:                               # horloge reprise de très loin : pas un gel
            self.current = None
            self._last = now
            return now
        if late < self.threshold:
            return now
        if cur is None:
            cur = self.current = self._new(last, now)
            if stalled > 0.2:
                cur['gil'] += min(stalled, late)
            self._sample(cur, now)
            self._emit(cur, now, finished=False)
            return now
        if stalled > 0.2:
            cur['gil'] += stalled
        if now >= cur['_next']:
            self._sample(cur, now)
        if now - cur['_written'] >= cur['_wait']:        # réécrit à 5 s, 15 s, 35 s… : un long gel n'emplit pas
            cur['_written'] = now                        # le journal
            cur['_wait'] *= 2
            self._emit(cur, now, finished=False)
        return now

    def _sample(self, cur: dict, now: float) -> None:
        cur['_next'] = now + self.sample_s
        st = stack_of(self._main)
        if not st:
            return
        s = {'t': round(now - cur['_t0'], 2), 'pile': st}
        c = culprit(st)
        if c is not None and c[0] == WAIT_FILE:          # l'interface attend un calcul : la pile du calcul aussi
            fils = {th.name: stack_of(th.ident) for th in threading.enumerate()
                    if th.name.startswith(WORKER_PREFIX) and th.ident is not None}
            fils = {k: v for k, v in fils.items() if v}
            if fils:
                s['fils'] = fils
        _keep(cur['samples'], s, self.max_samples)

    def _close(self, cur: dict, end: float, finished: bool = True) -> None:
        if self.current is cur:
            self.current = None
        rec = self._emit(cur, end, finished=finished)
        self.freezes.append(rec)
        if self.on_freeze is not None:
            try:
                self.on_freeze(rec)
            except Exception:                            # noqa: BLE001
                pass

    def _emit(self, cur: dict, end: float, finished: bool) -> dict:
        """Le gel en dict de journal (et écrit, si `write`)."""
        w, n, th = worst(cur['samples'])
        rec = {k: v for k, v in cur.items() if not k.startswith('_') and k != 'samples'}
        rec.update({'duree': round(end - cur['_t0'], 2), 'fini': bool(finished), 'seuil': self.threshold,
                    'gil': round(cur['gil'], 2), 'en_cause': w, 'piles_en_cause': n, 'fil_en_cause': th,
                    'goulot': bottleneck(cur['samples']),
                    'entree': entry(cur['samples'][0]['pile']) if cur['samples'] else None,
                    'profil': profile(cur['samples']), 'nb_piles': len(cur['samples']),
                    'piles': list(cur['samples'])})
        try:
            from .. import __version__
            rec['version'] = __version__
        except Exception:                                # noqa: BLE001
            pass
        if self.write:                                   # au journal : quelques piles réparties (taille bornée)
            append(dict(rec, piles=spread(rec['piles'], JOURNAL_PILES)), self.path)
        return rec


# --- journal --------------------------------------------------------------------------------------------------------
def append(rec: dict, path=None) -> bool:
    """Une ligne au journal ; au-delà de `MAX_BYTES`, le journal devient `gels.1.jsonl` (l'ancien oublié). Ne lève
    jamais ; rend True si c'est écrit."""
    p = pathlib.Path(path) if path is not None else journal_path()
    try:
        line = json.dumps(rec, ensure_ascii=False, separators=(',', ':')) + '\n'
        with _lock:
            p.parent.mkdir(parents=True, exist_ok=True)
            if p.exists() and p.stat().st_size > MAX_BYTES:
                os.replace(p, p.with_name(p.stem + '.1' + p.suffix))
            with open(p, 'a', encoding='utf-8') as fh:
                fh.write(line)
        return True
    except Exception:                                    # noqa: BLE001 — le journal ne doit jamais casser l'application
        return False


def read_journal(path=None) -> list:
    """Les gels du journal (et de sa copie d'avant), du plus ancien au plus récent ; un gel écrit plusieurs fois (en
    cours, puis fini) : sa dernière ligne. Lignes illisibles ignorées."""
    p = pathlib.Path(path) if path is not None else journal_path()
    out: dict = {}
    for f in (p.with_name(p.stem + '.1' + p.suffix), p):
        try:
            text = f.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for line in text.splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get('id'):
                out.pop(rec['id'], None)                 # gardé à sa place la plus récente
                out[rec['id']] = rec
    return list(out.values())


def clear_journal(path=None) -> None:
    """Efface le journal et sa copie d'avant."""
    p = pathlib.Path(path) if path is not None else journal_path()
    with _lock:
        for f in (p, p.with_name(p.stem + '.1' + p.suffix)):
            try:
                f.unlink()
            except OSError:
                pass


def _seconds(v) -> str:
    return f'{float(v or 0):.1f}'.replace('.', ',')


def describe(rec: dict, details: bool = True) -> str:
    """Un gel en texte : date, durée, commande, fonction en cause ; `details` : sa première pile (appels de
    VectorDrive)."""
    when = str(rec.get('quand', '')).replace('T', ' ')
    head = tr('{0} — {1} s sans réponse').format(when, _seconds(rec.get('duree')))
    if not rec.get('fini', True):
        head += ' ' + tr('(fin non vue : programme fermé ou arrêté pendant le gel)')
    lines = [head]
    if rec.get('commande'):
        lines.append('  ' + (tr('Commande en cours : {0}') if rec.get('commande_en_cours')
                             else tr('Dernière commande : {0}')).format(rec['commande']))
    w = rec.get('en_cause')
    if w:
        lines.append('  ' + tr('En cause : {0}, ligne {1} — {2}()').format(w[0], w[1], w[2]))
        if rec.get('fil_en_cause'):
            lines.append('  ' + tr('(dans le fil de calcul « {0} », qui ne laisse pas la main à la fenêtre)').format(
                rec['fil_en_cause']))
    g = rec.get('goulot')
    if g and g != w and not rec.get('fil_en_cause'):
        lines.append('  ' + tr('Goulot : {0}, ligne {1} — {2}()').format(g[0], g[1], g[2]))
    e = rec.get('entree')
    if e and e != w:
        lines.append('  ' + tr('Lancé par : {0}, ligne {1} — {2}()').format(e[0], e[1], e[2]))
    if float(rec.get('gil') or 0) >= 0.5:
        lines.append('  ' + tr('Calcul natif qui n’a pas rendu la main pendant {0} s (pile prise après)').format(
            _seconds(rec.get('gil'))))
    if not rec.get('piles'):
        lines.append('  ' + tr('Aucune pile relevée'))
    elif details and rec.get('profil'):                  # les appels présents dans le plus de piles
        lines.append('  ' + tr('Appels les plus présents ({0} piles) :').format(rec.get('nb_piles') or
                                                                                len(rec['piles'])))
        for share, f in rec['profil'][:8]:
            lines.append(f'    {share * 100:3.0f} %  {f[0]}:{f[1]} {f[2]}()')
    elif details:
        for f in rec['piles'][0]['pile']:
            if f[0].startswith('vectordrive/'):
                lines.append(f'    {f[0]}:{f[1]} {f[2]}()')
    return '\n'.join(lines)


def journal_text(records: list | None = None, details: bool = True) -> str:
    """Tout le journal en texte, du gel le plus récent au plus ancien (pour la fenêtre et un rapport)."""
    recs = read_journal() if records is None else records
    if not recs:
        return tr('Aucun gel noté : le fil de l’interface n’a jamais été bloqué plus de {0} s.').format(
            _seconds(THRESHOLD_S))
    from .. import __version__
    head = tr('Journal des gels de VectorDrive {0} — {1} gel(s)').format(__version__, len(recs))
    return '\n\n'.join([head] + [describe(r, details) for r in reversed(recs)])


# --- la sonde de la séance ------------------------------------------------------------------------------------------
def start(**kw) -> Probe:
    """La sonde de la séance, démarrée (une seule ; une autre d'avant est arrêtée). Dans le fil de l'interface."""
    global _probe
    stop()
    _probe = Probe(**kw).start()
    return _probe


def stop() -> None:
    global _probe
    if _probe is not None:
        _probe.stop()
    _probe = None


def active() -> Probe | None:
    return _probe if _probe is not None and _probe.running() else None


def apply(on: bool) -> bool:
    """Réglage F10 › Performances : démarre ou arrête la sonde de la séance (sans rien refaire si elle est déjà
    comme demandé) ; `VECTORDRIVE_SONDE_GELS=0` : éteinte. Rend True si elle tourne."""
    if os.environ.get(ENV, '') == '0':
        on = False
    if on and active() is None:
        start()
    elif not on and _probe is not None:
        stop()
    return active() is not None


# --- la fenêtre « Journal des gels » --------------------------------------------------------------------------------
def journal_dialog(parent=None):
    """La fenêtre du journal (non exécutée) : le texte, Copier (pour un rapport), Ouvrir le dossier, Effacer, Fermer."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices, QGuiApplication
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout
    dlg = QDialog(parent)
    dlg.setWindowTitle(tr('Journal des gels'))
    lay = QVBoxLayout(dlg)
    note = QLabel(tr('Chaque fois que la fenêtre n’a pas répondu pendant plus de {0} s : quand, combien de temps, la '
                     'commande en cours et la fonction de VectorDrive en cause. « Copier » le met dans le '
                     'presse-papiers, à joindre à un rapport.').format(_seconds(THRESHOLD_S)))
    note.setWordWrap(True)
    lay.addWidget(note)
    view = dlg.text = QPlainTextEdit()
    view.setReadOnly(True)
    view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    view.setPlainText(journal_text())
    view.setMinimumSize(720, 420)
    lay.addWidget(view)
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    copy = dlg.copy_button = QPushButton(tr('Copier'))
    copy.clicked.connect(lambda _=False: QGuiApplication.clipboard().setText(view.toPlainText()))
    folder = dlg.folder_button = QPushButton(tr('Ouvrir le dossier'))
    folder.clicked.connect(lambda _=False: QDesktopServices.openUrl(QUrl.fromLocalFile(str(journal_path().parent))))
    wipe = dlg.clear_button = QPushButton(tr('Effacer'))

    def _wipe():
        clear_journal()
        view.setPlainText(journal_text())
    wipe.clicked.connect(lambda _=False: _wipe())
    for b in (copy, folder, wipe):
        box.addButton(b, QDialogButtonBox.ButtonRole.ActionRole)
    box.rejected.connect(dlg.reject)
    lay.addWidget(box)
    return dlg
