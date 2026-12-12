"""Journal partagé des demandes traitées (12/12 : « fichier partagé de journalisation et indexage de toutes les
demandes traitees ») : une ligne JSON par demande importée depuis un mail (« BAT depuis un mail… », un message glissé,
le suivi des téléchargements, MailCraft), écrite à la suite dans un fichier que tous les postes partagent.

Où : F10 › BAT › « Journal des demandes traitées : dossier » (`SETTING`), sinon le dossier du carnet de clients
(`io.clients.folder` : partagé entre les postes quand le carnet l'est) ; le fichier y porte le nom `FILE`.

Écriture sûre à plusieurs postes, sans serveur :

* un verrou par fichier à côté du journal (`FILE` + `LOCK`), créé en exclusif (`O_EXCL`, qui vaut aussi sur un
  partage Windows) : un seul poste écrit à la fois ; attente courte (`WAIT`, dans le fil de l'interface), puis la
  ligne est mise en file sur le poste (`queue`, fichier `SPOOL` des données de VectorDrive) et réécrite plus tard
  (`retry`), sans rien bloquer ni rien perdre ; un verrou plus vieux que `STALE` (poste arrêté en pleine écriture)
  est repris ;
* la file : chaque ligne y garde son journal visé, l'heure de sa mise en file et une clé ; seule la file du journal
  courant est réessayée, et elle seule retient une demande neuve (`pending(journal=…)`) ; une ligne vers un journal
  qui n'est plus celui des réglages, ou plus vieille que `KEEP_DAYS`, est mise de côté (`DROPPED`, signalée par la
  fenêtre du journal) ; la file a son propre verrou (deux fenêtres du même poste) ; la clé de chaque ligne écrite est
  notée (`DONE`) avant la réécriture de la file : une réécriture refusée (antivirus) ne fait pas de doublon ;
* une ligne entière par écriture, à la suite (jamais de réécriture du fichier : rien de l'historique ne se perd),
  vidée sur le disque (`fsync`) avant de rendre le verrou ; une ligne coupée par une panne (pas de saut de ligne à la
  fin du fichier) est refermée avant la suivante ;
* à la lecture, une ligne illisible est sautée (`read`) : le reste du journal reste consultable.

Chaque ligne porte l'identifiant du message (`mail_request.identity` : son Message-ID, sinon l'empreinte de son
contenu) : une demande déjà traitée est reconnue (`find`), où qu'elle ait été importée. Le texte du message n'y est
jamais écrit : seulement ce que le technicien a validé dans le formulaire.
"""
from __future__ import annotations

import datetime
import getpass
import json
import os
import pathlib
import platform
import time
import uuid

from .mail_request import fold

FILE = 'demandes_mail.jsonl'
LOCK = '.verrou'
SETTING = 'bat/mail_journal'
WAIT = 0.5                                               # s : attente du verrou au plus (fil de l'interface)
SPOOL = 'demandes_mail_en_attente.jsonl'                 # lignes pas encore écrites (journal occupé), sur le poste
DROPPED = 'demandes_mail_abandonnees.jsonl'              # lignes mises de côté (journal changé, trop vieilles)
DONE = '.faites'                                         # clés des lignes de la file déjà écrites (suffixe de SPOOL)
KEEP_DAYS = 7                                            # jours : une ligne plus vieille en file est mise de côté
RETRY = '.passage'                                       # suffixe du verrou d'un passage de `retry` (un à la fois)
SPOOL_WAIT = 2.0                                        # s : attente du verrou de la file (locale, opérations brèves)
STALE = 30.0                                             # s : un verrou plus vieux est abandonné (poste arrêté)
MAX_READ = 64 * 1024 * 1024                              # octets lus au plus (la fin du journal : le plus récent)
VERSION = 1


def path_for(settings=None) -> str:
    """Le fichier du journal : le dossier de F10 (`SETTING`), sinon celui du carnet de clients."""
    chosen = str(settings.value(SETTING, '') or '').strip().strip('"') if settings is not None else ''
    if chosen:
        return str(pathlib.Path(chosen) / FILE)
    from .clients import folder
    return str(folder(settings) / FILE)


def _lock(path: str, wait: float = WAIT, clock=time.monotonic, sleep=time.sleep) -> str | None:
    """Le verrou du journal `path` pris (rend son chemin), ou None après `wait` secondes."""
    lock = path + LOCK
    end = clock() + wait
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):       # pris (PermissionError : en cours d'effacement, Windows)
            try:
                if time.time() - os.path.getmtime(lock) > STALE:
                    os.remove(lock)                      # poste arrêté en pleine écriture : repris
                    continue
            except OSError:
                pass
            if clock() >= end:
                return None
            sleep(0.05)
            continue
        try:
            os.write(fd, f'{platform.node()} {os.getpid()}\n'.encode('utf-8', 'replace'))
        finally:
            os.close(fd)
        return lock


def append(path, entry: dict, *, wait: float = WAIT) -> bool:
    """`entry` ajoutée en une ligne à la fin du journal `path` (dossier créé), sous verrou ; faux si le verrou n'est
    pas venu à temps ou si le disque refuse (journal hors d'atteinte) : rien n'est écrit à moitié."""
    p = pathlib.Path(path)
    line = (json.dumps(entry, ensure_ascii=False, sort_keys=True) + '\n').encode('utf-8')
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    lock = _lock(str(p), wait)
    if lock is None:
        return False
    try:
        with open(p, 'a+b') as f:
            if f.seek(0, os.SEEK_END) > 0:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b'\n':                   # une ligne coupée par une panne : refermée
                    line = b'\n' + line
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        return True
    except OSError:
        return False
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def read(path) -> list:
    """Les demandes du journal (dict), dans l'ordre d'écriture ; ligne illisible sautée ; journal absent : []."""
    p = pathlib.Path(path)
    try:
        with open(p, 'rb') as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - MAX_READ))
            raw = f.read()
    except OSError:
        return []
    if size > MAX_READ:
        lines = raw.split(b'\n')[1:]                     # la première ligne lue est coupée
    else:
        lines = raw.removeprefix(b'\xef\xbb\xbf').split(b'\n')   # un BOM (fichier passé par un éditeur) : ôté
    out = []
    for ln in lines:
        if not ln.strip():
            continue
        try:
            e = json.loads(ln.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def spool_path() -> str:
    from ..portable import data_dir
    return str(data_dir() / SPOOL)


def dropped_path(spool: str | None = None) -> str:
    """Le fichier des lignes mises de côté, à côté de la file."""
    return str(pathlib.Path(spool or spool_path()).with_name(DROPPED))


def same_journal(a, b) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def _key(e: dict) -> str:
    return str(e.get('cle') or json.dumps(e, ensure_ascii=False, sort_keys=True))


def _add_lines(path: str, items) -> bool:
    try:
        pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'ab') as f:
            f.write(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in items).encode('utf-8'))
        return True
    except OSError:
        return False


def _release(lock: str | None) -> None:
    if lock:
        try:
            os.remove(lock)
        except OSError:
            pass


def queue(path, entry: dict, spool: str | None = None) -> bool:
    """`entry`, pas écrite dans le journal `path` (occupé, hors d'atteinte), gardée sur le poste pour `retry`, avec
    l'heure et une clé ; sous le verrou de la file (une autre fenêtre du poste peut la réécrire au même moment)."""
    sp = spool or spool_path()
    rec = {'journal': str(path), 'entree': entry, 'quand': time.time(), 'cle': uuid.uuid4().hex}
    try:
        pathlib.Path(sp).parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    lock = _lock(sp, SPOOL_WAIT)
    if lock is None:
        return False
    try:
        return _add_lines(sp, [rec])
    finally:
        _release(lock)


def pending(spool: str | None = None, journal=None) -> list:
    """Les lignes en attente ({'journal', 'entree', 'quand', 'cle'}), celles du journal `journal` s'il est donné ;
    sans celles déjà écrites (`DONE`)."""
    sp = spool or spool_path()
    done = _done(sp)
    return [e for e in read(sp) if isinstance(e.get('entree'), dict) and e.get('journal')
            and _key(e) not in done and (journal is None or same_journal(e['journal'], journal))]


def dropped(spool: str | None = None) -> list:
    """Les lignes mises de côté (journal qui n'est plus celui des réglages, ou trop vieilles)."""
    return read(dropped_path(spool))


def _done(sp: str) -> set:
    try:
        return set(pathlib.Path(sp + DONE).read_text('utf-8').split())
    except (OSError, UnicodeDecodeError):
        return set()


def retry(spool: str | None = None, wait: float = WAIT, current=None) -> int:
    """Les lignes en attente réécrites dans leur journal, dans l'ordre ; au premier refus d'un journal, ses suivantes
    attendent (une seule attente par journal). `current` (le journal des réglages) : seules ses lignes sont
    réessayées, celles d'un autre journal sont mises de côté (`DROPPED`) ; une ligne de plus de `KEEP_DAYS` jours
    aussi. La clé de chaque ligne écrite est notée (`DONE`) aussitôt : si la réécriture de la file échoue, elle n'est
    pas réécrite deux fois. La file est relue sous son verrou avant d'être réécrite : une ligne mise en file entre-temps
    (autre fenêtre) est gardée. Deux passages ne se chevauchent pas (verrou `RETRY` : l'autre rend 0 aussitôt).
    Rend le nombre de lignes écrites."""
    sp = spool or spool_path()
    if not os.path.exists(sp):
        return 0
    turn = _lock(sp + RETRY, 0)                          # un passage à la fois sur le poste (deux fenêtres)
    if turn is None:
        return 0
    try:
        return _retry(sp, wait, current)
    finally:
        _release(turn)


def _retry(sp: str, wait: float, current) -> int:
    now, written, busy, aside = time.time(), 0, set(), []
    for e in pending(sp):
        try:
            old = now - float(e.get('quand', now)) > KEEP_DAYS * 86400
        except (TypeError, ValueError):
            old = False
        if old or (current is not None and not same_journal(e['journal'], current)):
            aside.append(e)
            continue
        j = os.path.normcase(os.path.abspath(str(e['journal'])))
        if j in busy:
            continue
        if append(e['journal'], e['entree'], wait=wait):
            written += 1
            _add_done(sp, _key(e))                       # noté aussitôt : jamais écrite deux fois
        else:
            busy.add(j)
    if aside and _add_lines(dropped_path(sp), aside):    # mises de côté (sinon gardées en file)
        for e in aside:
            _add_done(sp, _key(e))
    lock = _lock(sp, SPOOL_WAIT)
    if lock is None:                                     # file tenue : réécrite au passage suivant (clés notées)
        return written
    try:
        done = _done(sp)
        rest = [e for e in read(sp) if _key(e) not in done]    # relue sous verrou : les nouvelles sont gardées
        p = pathlib.Path(sp)
        if rest:
            t = p.with_suffix(p.suffix + '.tmp')
            t.write_bytes(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in rest).encode('utf-8'))
            t.replace(p)
        else:
            p.unlink(missing_ok=True)
        pathlib.Path(sp + DONE).unlink(missing_ok=True)  # la file réécrite : les clés notées ne servent plus
    except OSError:
        pass                                             # réécriture refusée : les clés notées évitent les doublons
    finally:
        _release(lock)
    return written


def _add_done(sp: str, key: str) -> None:
    try:
        with open(sp + DONE, 'a', encoding='utf-8') as f:
            f.write(key + '\n')
    except OSError:
        pass


def find(entries, ident: str) -> list:
    """Les demandes déjà inscrites pour le message `ident` (`mail_request.identity`)."""
    return [e for e in entries if ident and e.get('id') == ident]


def search(entries, text: str) -> list:
    """Les demandes dont un champ contient tous les mots de `text` (sans casse ni accents) ; `text` vide : toutes."""
    want = [fold(w) for w in str(text or '').split() if fold(w)]
    if not want:
        return list(entries)
    out = []
    for e in entries:
        blob = ' '.join(fold(v) for v in _values(e))
        if all(w in blob for w in want):
            out.append(e)
    return out


def _values(e):
    for v in e.values():
        if isinstance(v, (list, tuple)):
            yield from (str(x) for x in v)
        elif v is not None:
            yield str(v)


def now() -> str:
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def who() -> tuple:
    """(technicien, poste) : le compte Windows et le nom du poste."""
    try:
        user = getpass.getuser()
    except Exception:                                    # noqa: BLE001 — compte sans nom lisible
        user = ''
    return user, platform.node()
