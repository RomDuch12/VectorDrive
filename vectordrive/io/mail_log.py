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
STALE = 30.0                                             # s : un verrou resté le même est abandonné (`_stuck`)
MAX_READ = 64 * 1024 * 1024                              # octets lus au plus (la fin du journal : le plus récent)
VERSION = 1


def path_for(settings=None) -> str:
    """Le fichier du journal : le dossier de F10 (`SETTING`), sinon celui du carnet de clients."""
    chosen = str(settings.value(SETTING, '') or '').strip().strip('"') if settings is not None else ''
    if chosen:
        return str(pathlib.Path(chosen) / FILE)
    from .clients import folder
    return str(folder(settings) / FILE)


class Held(str):
    """Le chemin d'un verrou pris ; `token` : ce qu'on y a écrit, unique — lui seul permet de le rendre."""
    token = b''


#: les verrous vus chez un autre : chemin → [empreinte, contenu (None : pas encore lu), vus depuis (horloge du poste)]
_WATCH: dict = {}


def _content(lock: str) -> bytes | None:
    try:
        with open(lock, 'rb') as f:
            return f.read(512)
    except OSError:
        return None


def _stuck(lock: str, clock=time.monotonic) -> bool:
    """Le verrou d'un autre est-il abandonné ? Seulement s'il est resté LE MÊME (contenu, unique, et date) pendant
    `STALE` secondes comptées sur ce poste. La date d'un fichier est celle du serveur : elle n'est jamais comparée à
    l'heure du poste (16/12 : deux minutes d'avance, et tout verrou semblait abandonné). Ce qui a été vu se garde d'un
    appel à l'autre ; le contenu n'est lu que d'un verrou qui dure (le lire gêne celui qui l'efface)."""
    try:
        st = os.stat(lock)
    except OSError:
        _WATCH.pop(lock, None)
        return False
    now, mark, seen = clock(), (st.st_mtime_ns, st.st_size), _WATCH.get(lock)
    if seen is None or seen[0] != mark:
        _WATCH[lock] = [mark, None, now]
        return False
    if now - seen[2] < (STALE / 30 if seen[1] is None else STALE):
        return False
    got = _content(lock)
    if got is None or got != seen[1]:
        _WATCH[lock] = [mark, got, now]
        return False
    return True


def _take_over(lock: str) -> None:
    """Un verrou abandonné, retiré : renommé (un seul poste y parvient), relu, effacé. Si c'était déjà celui d'un autre,
    il est remis."""
    want = _WATCH.pop(lock)[1]
    aside = f'{lock}.{uuid.uuid4().hex[:8]}'
    try:
        os.rename(lock, aside)
        if _content(aside) == want:
            os.remove(aside)
        else:
            os.rename(aside, lock)
    except OSError:
        pass


def _lock(path: str, wait: float = WAIT, clock=time.monotonic, sleep=time.sleep) -> Held | None:
    """Le verrou du journal `path` pris (rend son chemin), ou None après `wait` secondes (dossier protégé : une au
    plus). Même fichier et même façon de le prendre qu'avant le 16/12 : les postes pas encore à jour le respectent."""
    lock = path + LOCK
    end, refused = clock() + wait, None
    token = f'{platform.node()} {os.getpid()} {uuid.uuid4().hex}\n'.encode('utf-8', 'replace')
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0))
        except (FileExistsError, PermissionError) as ex:  # pris (PermissionError : en cours d'effacement, Windows…
            if _stuck(lock, clock):
                _take_over(lock)                         # (poste arrêté en pleine écriture)
                continue
            now = clock()
            if isinstance(ex, PermissionError) and not os.path.exists(lock):
                refused = now if refused is None else refused
                if now - refused > 1.0:                  # … ou dossier protégé)
                    return None
            else:
                refused = None
            if now >= end:
                return None
            sleep(0.05)
            continue
        _WATCH.pop(lock, None)
        held = Held(lock)
        held.token = token
        try:
            try:
                os.write(fd, token)
            finally:
                os.close(fd)
        except OSError:                                  # disque plein : pas de verrou sans nom laissé là
            os.remove(lock)
            raise
        return held


def _mine(lock: Held) -> bool:
    """Le verrou est-il encore celui qu'on a pris ? (un poste endormi plus de `STALE` secondes le perd)"""
    for _ in range(5):
        got = _content(lock)
        if got is not None or not os.path.exists(lock):
            break
        time.sleep(0.01)
    return got == lock.token


def _release(lock: Held | None) -> None:
    """Le verrou rendu : le sien seulement, jamais celui qu'un autre a pris depuis."""
    for _ in range(40 if lock else 0):
        try:
            with open(lock, 'rb') as f:
                if f.read(512) != lock.token:
                    return
            os.remove(lock)
            return
        except PermissionError:                          # un autre le lit à l'instant
            time.sleep(0.01)
        except OSError:
            return


def append(path, entry: dict, *, wait: float = WAIT) -> bool:
    """`entry` ajoutée en une ligne à la fin du journal `path` (dossier créé), sous verrou ; faux si le verrou n'est
    pas venu à temps ou si le disque refuse (journal hors d'atteinte) : rien n'est écrit à moitié."""
    p = pathlib.Path(path)
    line = (json.dumps(entry, ensure_ascii=False, sort_keys=True) + '\n').encode('utf-8')
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    try:
        lock = _lock(str(p), wait)
    except OSError:
        return False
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
        _release(lock)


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


def _mark(entry: dict) -> tuple:
    """Ce qui reconnaît une demande déjà inscrite : son message, l'heure de son traitement, son poste."""
    return (entry.get('id'), entry.get('traite'), entry.get('poste'))


def _raw_lines(path) -> tuple:
    """Le fichier `path` tel quel (octets) et ses lignes brutes non vides ; absent : (b'', [])."""
    try:
        raw = pathlib.Path(path).read_bytes()
    except OSError:
        return b'', []
    return raw, [ln for ln in raw.removeprefix(b'\xef\xbb\xbf').split(b'\n') if ln.strip()]


def _entry_of(line: bytes) -> dict | None:
    """La demande portée par une ligne du fichier des mises de côté, ou None (ligne coupée, illisible)."""
    try:
        e = json.loads(line.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    entry = e.get('entree') if isinstance(e, dict) else None
    return entry if isinstance(entry, dict) else None


def dropped_counts(spool: str | None = None) -> tuple:
    """Les lignes mises de côté : (demandes lisibles, lignes illisibles — coupées par une panne, sans demande)."""
    _raw, lines = _raw_lines(dropped_path(spool))
    ok = sum(1 for ln in lines if _entry_of(ln) is not None)
    return ok, len(lines) - ok


def replay_dropped(current, spool: str | None = None, wait: float = WAIT) -> tuple:
    """Les lignes mises de côté (`DROPPED`) réinscrites, dans leur ordre, à la suite du journal `current` (celui
    des réglages : le technicien le demande dans la fenêtre du journal) ; au premier refus (journal occupé, hors
    d'atteinte), les suivantes attendent avec elle. Une demande déjà dans le journal (`_mark`) n'y est pas écrite
    deux fois (passage coupé entre l'écriture et la réécriture du fichier des mises de côté). Ce fichier est
    réécrit avec ce qui reste, octet pour octet : une ligne illisible (coupée par une panne) y est gardée telle
    quelle, à reprendre à la main ; les lignes que `retry` y a ajoutées pendant le rejeu sont gardées aussi (relu
    juste avant ; fichier remplacé par un autre entre-temps : pas réécrit). Sous le verrou des passages de `retry` :
    un passage en cours, rien n'est fait. Rend (inscrites, en attente, illisibles)."""
    sp = spool or spool_path()
    dp = pathlib.Path(dropped_path(sp))
    turn = _lock(sp + RETRY, 0)
    if turn is None:
        return (0,) + dropped_counts(sp)
    try:
        raw, lines = _raw_lines(dp)
        if not lines:
            return 0, 0, 0
        seen = {_mark(e) for e in read(current)}
        written, waiting, bad, keep = 0, 0, 0, []
        for ln in lines:
            entry = _entry_of(ln)
            if entry is None:                            # illisible : gardée telle quelle
                bad += 1
                keep.append(ln)
            elif waiting:                                # après un refus : dans l'ordre, au passage suivant
                waiting += 1
                keep.append(ln)
            elif _mark(entry) in seen or append(current, entry, wait=wait):
                written += 1
                seen.add(_mark(entry))
            else:
                waiting += 1
                keep.append(ln)
        if written:                                      # rien d'inscrit : le fichier n'est pas touché
            try:
                now = dp.read_bytes()
                if now.startswith(raw):                  # ce que `retry` a ajouté depuis la lecture : gardé
                    rest = b''.join(ln + b'\n' for ln in keep) + now[len(raw):]
                    if rest.strip():
                        t = dp.with_suffix(dp.suffix + '.tmp')
                        t.write_bytes(rest)
                        t.replace(dp)
                    else:
                        dp.unlink(missing_ok=True)
            except OSError:                              # réécriture refusée : les inscrites sont reconnues (_mark)
                pass
        return written, waiting, bad
    finally:
        _release(turn)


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
