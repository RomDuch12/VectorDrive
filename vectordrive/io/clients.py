"""Carnet de clients du BAT : un nom et un logo par client, gardés dans un dossier.

Le dossier contient `clients.json` et un sous-dossier `logos` où chaque logo est **copié** (de tout format que
VectorDrive lit : image ou dessin) — le carnet ne dépend plus de l'endroit d'où le logo venait, et un dossier
partagé sert à tous les postes. Son emplacement : la variable `VECTORDRIVE_CLIENTS`, sinon le réglage `bat/clients`
(F10 › BAT), sinon `clients` dans les données de VectorDrive. Ce sont des données du poste : jamais dans le dessin.
Une reprise d'ancienne version, une mise à jour et l'import d'une configuration le fusionnent (`merge`, demande du
27/11 : « maj garder le carnet client ») : rien d'ici n'est jamais écrasé.

    {"version": 1, "clients": [{"nom": "…", "logo": "logos/….svg"}]}

Un client favori (15/12) porte `"favori": true`, et `"references"` garde les dernières références des BAT pour lesquels
il a été gardé : deux clés de plus dans son entrée, qu'une version d'avant laisse telles quelles.

Toute écriture passe par `change` : le carnet relu juste avant, la seule chose demandée changée, et rien d'écrit si un
client manquait. Une fenêtre y passe par la file `enqueue`. Le dernier carnet bon est aussi dans `clients.json.bak`
(`rescue`, `restore`).
"""
from __future__ import annotations

import filecmp
import json
import os
import pathlib
import re
import shutil
import threading
import time
import unicodedata
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from functools import lru_cache
from typing import NamedTuple

FILE = 'clients.json'
LOGOS = 'logos'
ENV = 'VECTORDRIVE_CLIENTS'
SETTING = 'bat/clients'
#: suffixe d'un fichier en cours de copie (`merge`) : il ne prend sa place qu'une fois complet
PART = '.vd_copie'
#: les références gardées par client, au plus (les dernières)
REFS_MAX = 8
#: attente (s) d'une écriture par une fenêtre avant de la dire « en cours », et du verrou du carnet par l'écriture
WAIT, LOCK_WAIT = 0.8, 3.0
#: reprises d'une écriture quand un autre poste a changé le carnet entre-temps, ou le lit à l'instant
TRIES = 20
#: une seule écriture à la fois : ce verrou entre les fils, le fichier `clients.json.verrou` entre fenêtres et postes
_WRITING = threading.RLock()
_QUEUE: ThreadPoolExecutor | None = None
#: la copie de secours du dernier carnet bon
COPY = FILE + '.bak'
#: carnet → le verrou tenu par ce poste (lu et écrit sous `_WRITING`) ; carnets dont les oubliés ont été balayés
_LOCKS: dict = {}
_SWEPT: set = set()
#: nos fichiers de passage, laissés par un poste coupé net
LEFT = re.compile(r'clients\.json\.(\d+-[0-9a-f]{8}\.tmp|verrou\.[0-9a-f]{8})$')


def folder(settings=None) -> pathlib.Path:
    """Dossier du carnet (pas créé ici)."""
    forced = os.environ.get(ENV)
    if forced:
        return pathlib.Path(forced)
    chosen = str(settings.value(SETTING, '') or '').strip().strip('"') if settings is not None else ''
    if chosen:
        return pathlib.Path(chosen)
    from ..portable import data_dir
    return data_dir() / 'clients'


def load(where) -> list[dict]:
    """Les clients du carnet, par nom ; un carnet absent ou illisible : aucun."""
    return _named(_raw(where) or [])


def _named(entries: list) -> list[dict]:
    return sorted((c for c in entries if isinstance(c, dict) and _key(c)), key=_key)


def load_quick(where) -> list[dict]:
    """`load` sans gel, pour MONTRER le carnet dans une liste (jamais avant de l'écrire : un carnet muet serait vu
    vide) : sur un partage réseau, lu dans un fil à part (`core.netguard`, 0,8 s au plus) ; sans réponse à temps :
    aucun client à choisir (15/12)."""
    from ..core import netguard
    return netguard.probe(load, where, [])


def look(where) -> tuple:
    """Le carnet à MONTRER, sans gel : (ses clients, ''), ou ([], ce qui empêche de le lire) — un carnet muet ou
    illisible n'est pas un carnet vide."""
    from ..core import netguard
    from ..i18n import tr
    got = netguard.probe(_raw, where, netguard.UNKNOWN)
    if got is netguard.UNKNOWN:
        return [], tr('il ne répond pas')
    return ([], tr('il est illisible ou hors d’atteinte')) if got is None else (_named(got), '')


# --- écriture ---------------------------------------------------------------------------------------------------------
def _key(client) -> str:
    """Le nom d'un client (ou d'une entrée du carnet) tel qu'il se compare."""
    return str((client.get('nom') if isinstance(client, dict) else client) or '').strip().lower()


def _read(where) -> tuple:
    """`clients.json` : (ses octets, None s'il n'y en a pas ; son contenu, {} s'il n'y en a pas, None : illisible ou
    hors d'atteinte — jamais réécrit alors)."""
    f = pathlib.Path(where) / FILE
    try:
        blob = f.read_bytes()
    except FileNotFoundError as ex:                      # absent… ou serveur, lecteur hors d'atteinte
        away = getattr(ex, 'winerror', None) not in (None, 2, 3) or (f.anchor and not os.path.exists(f.anchor))
        return None, None if away else {}
    except OSError:
        return None, None
    return blob, _parse(blob)


def _parse(blob: bytes) -> dict | None:
    """Le contenu d'un `clients.json` (un BOM, laissé par un éditeur, est ôté) ; None : illisible."""
    try:
        data = json.loads(blob.decode('utf-8-sig'))
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get('clients', []), list) else None


def _provisional(d: pathlib.Path, blob: bytes) -> pathlib.Path:
    """`blob` écrit, jusqu'au disque, dans un fichier de `d` au nom unique."""
    tmp = d / f'{FILE}.{os.getpid()}-{uuid.uuid4().hex[:8]}.tmp'
    try:
        with open(tmp, 'wb') as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:                                # disque plein
        _erase(tmp)
        raise
    return tmp


def _erase(*paths) -> None:
    for p in paths:
        try:
            if p is not None:
                p.unlink(missing_ok=True)
        except OSError:
            pass


def _save(where, data: dict, seen: bytes | None) -> bool:
    """`data` mis à la place de `clients.json` d'un coup, si ce fichier est encore celui qui a été lu (`seen`, None :
    il n'y en avait pas) ; faux : un autre poste l'a changé, ou le tient — à reprendre."""
    d = pathlib.Path(where)
    from .mail_log import _mine                          # (au premier emploi : le carnet se lit sans lui)
    d.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        blob = json.dumps(data, ensure_ascii=False, indent=1).encode('utf-8')
        tmp = _provisional(d, blob)
        lock = _LOCKS.get(str(d))
        if _read(d)[0] != seen or lock is not None and not _mine(lock):
            return False
        try:
            (os.rename if seen is None else os.replace)(tmp, d / FILE)       # (`rename` : jamais sur un carnet né ici)
        except (FileExistsError, PermissionError):
            return False
        _keep_copy(d, data, blob)
        return True
    finally:
        _erase(tmp)


def _keep_copy(d: pathlib.Path, data: dict, blob: bytes) -> None:
    """Le carnet écrit, gardé aussi dans `COPY` — jamais à la place d'une copie qui a plus d'un client de plus (un
    carnet vidé par un autre programme ne l'efface pas). Sans elle, le carnet, lui, est écrit."""
    tmp = None
    try:
        n = len(_named(data.get('clients', [])))
        if n and n >= _count(d / COPY) - 1:
            tmp = _provisional(d, blob)
            os.replace(tmp, d / COPY)
    except OSError:
        pass
    finally:
        _erase(tmp)


def _count(f: pathlib.Path) -> int:
    """Les clients du carnet écrit dans `f` ; 0 : absent ou illisible."""
    try:
        return len(_named((_parse(f.read_bytes()) or {}).get('clients', [])))
    except OSError:
        return 0


def rescue(where) -> int:
    """Le carnet est là mais illisible (abîmé, 0 octet) : combien de clients a sa copie de secours ; 0 : rien à
    reprendre, ou carnet seulement hors d'atteinte."""
    blob, data = _read(where)
    return _count(pathlib.Path(where) / COPY) if blob is not None and data is None else 0


def restore(where) -> int:
    """La copie de secours remise à la place d'un carnet illisible, qui est gardé à côté (`clients.json.abime_…`). Rend
    le nombre de clients repris, 0 : rien n'est changé."""
    d = pathlib.Path(where)
    with _locked(d):
        n = rescue(d)
        if not n:
            return 0
        tmp = _provisional(d, (d / COPY).read_bytes())
        try:
            if (d / FILE).stat().st_size:
                shutil.copyfile(d / FILE, d / f'{FILE}.abime_{time.strftime("%Y%m%d_%H%M%S")}_{uuid.uuid4().hex[:4]}')
            os.replace(tmp, d / FILE)
        finally:
            _erase(tmp)
    return n


def _refusal(d: pathlib.Path, ex: OSError | None = None) -> OSError:
    """Pourquoi le carnet ne s'écrit pas : protégé en écriture ; sinon `ex`, ou occupé."""
    from ..i18n import tr
    f, tmp = d / FILE, None
    try:
        tmp = _provisional(d, b'')
        protected = f.exists() and not os.access(f, os.W_OK)
    except PermissionError:
        protected = True
    except OSError as other:
        return other
    finally:
        _erase(tmp)
    if ex is not None and not protected:
        return ex
    return OSError(tr('carnet de clients en lecture seule : rien n’y est écrit (droits du dossier à vérifier)')
                   if protected else tr('carnet de clients occupé par un autre poste : rien n’y est écrit, réessayer'))


def _take(d: pathlib.Path) -> None:
    """Le verrou du carnet, pour ce poste. Hors du fil de l'interface, attendu assez pour reprendre celui d'un poste
    arrêté en pleine écriture."""
    from . import mail_log
    wait = LOCK_WAIT if threading.current_thread() is threading.main_thread() else mail_log.STALE * 1.1 + 2
    lock = mail_log._lock(str(d / FILE), wait)
    if lock is None:
        raise _refusal(d)
    _LOCKS[str(d)] = lock
    if str(d) not in _SWEPT:                             # nos fichiers de passage de plus d'un jour, à la date du
        _SWEPT.add(str(d))                               # serveur (celle du verrou neuf)
        try:
            day = os.stat(lock).st_mtime - 86400
            _erase(*[f for f in d.iterdir() if LEFT.match(f.name) and f.stat().st_mtime < day])
        except OSError:
            pass


@contextmanager
def _locked(d: pathlib.Path, must: bool = True):
    """Le carnet `d` à ce seul fil et à ce seul poste ; déjà pris par ce fil : gardé. `must` faux : sans le verrou s'il
    ne vient pas (l'écriture, elle, l'exigera)."""
    from .mail_log import _release
    if not _WRITING.acquire(timeout=LOCK_WAIT):
        raise _refusal(d)
    outer = str(d) in _LOCKS
    try:
        if not outer and d.is_dir():
            try:
                _take(d)
            except OSError:
                if must:
                    raise
        yield
    finally:
        if not outer:
            _release(_LOCKS.pop(str(d), None))
        _WRITING.release()


def change(where, edit, drop: str = '', done=None):
    """La seule façon d'écrire le carnet : `edit(clients)` reçoit les entrées telles qu'elles sont à l'instant dans le
    fichier, les modifie sur place et rend ce que `change` rendra — None : rien à écrire. Relu, modifié et remplacé
    sous verrou ; changé entre-temps par un autre poste : relu et repris (`edit` peut donc être rappelée). `OSError`,
    et rien d'écrit : carnet illisible, occupé, ou un client de moins que ceux du fichier (sauf `drop`, retiré).
    `done(écrit)` : appelée à la fin, encore sous le verrou (les logos)."""
    from ..i18n import tr
    from .mail_log import _mine
    d = pathlib.Path(where)
    with _locked(d):
        ok = False
        try:
            unread = 0
            for n in range(TRIES):
                if n:
                    time.sleep(0.05)
                if str(d) in _LOCKS and not _mine(_LOCKS[str(d)]):
                    _take(d)                             # poste endormi en pleine écriture : un autre l'a repris
                seen, data = _read(d)
                if data is None:
                    unread += 1
                    if unread < 5:                       # pris un instant par un autre programme
                        continue
                    raise OSError(tr('carnet de clients illisible : rien n’y est écrit'))
                clients = data.setdefault('clients', [])
                had = {_key(c) for c in clients if isinstance(c, dict)}
                got = edit(clients)
                if got is None:
                    return None
                if had - {_key(c) for c in clients if isinstance(c, dict)} - {_key(drop)}:
                    raise OSError(tr('carnet de clients : un client y manquerait, rien n’est écrit'))
                data.setdefault('version', 1)
                if _save(d, data, seen):
                    ok = True
                    return got
            raise _refusal(d)
        except PermissionError as ex:
            why = _refusal(d, ex)
            if why is ex:
                raise
            raise why from ex
        finally:
            if done is not None:
                done(ok)


def enqueue(fn, *args, **kw) -> Future:
    """Une écriture demandée par une fenêtre (`add`, `remove`, `set_favorite`…) : dans une seule file, dans l'ordre,
    hors du fil de l'interface ; elle finit même si la fenêtre se ferme."""
    global _QUEUE
    if _QUEUE is None:
        _QUEUE = ThreadPoolExecutor(max_workers=1, thread_name_prefix='carnet')
    return _QUEUE.submit(fn, *args, **kw)


def find(where, name: str) -> dict | None:
    key = str(name or '').strip().lower()
    return next((c for c in load(where) if str(c['nom']).strip().lower() == key), None)


# --- recherche et favoris (demande du 15/12) --------------------------------------------------------------------------
#: les lettres que la décomposition des accents laisse entières
PLAIN = str.maketrans({'œ': 'oe', 'æ': 'ae', 'ø': 'o', 'ł': 'l', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'ı': 'i'})


def fold(text) -> str:
    """Le texte sans accents ni majuscules (« Œ » → « oe », « ß » → « ss »), pour chercher et trier."""
    t = unicodedata.normalize('NFKD', str(text or '').casefold().translate(PLAIN))
    return ''.join(c for c in t if not unicodedata.combining(c)).translate(PLAIN)


@lru_cache(maxsize=100_000)
def _words(text: str) -> tuple:
    return tuple(re.findall(r'[^\W_]+', fold(text)))


def _texts(client: dict) -> list[str]:
    """Ce qui se cherche dans un client : son nom d'abord, puis ses autres textes (références, coordonnées…)."""
    out = [str(client.get('nom') or '')]
    for k, v in client.items():
        if k in ('nom', 'logo'):
            continue
        out += [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str)]
    return out


def _starts(w: str, words: tuple) -> bool:
    """`w` commence un des mots, ou plusieurs d'affilée (« jp » : « J.P. », « pl204 » : « PL-204 »)."""
    return any(x.startswith(w) or (w.startswith(x) and ''.join(words[i:]).startswith(w)) for i, x in enumerate(words))


def _meets(w: str, text: str) -> int:
    """Comment `text` répond au mot demandé `w` : 2, un mot commence ainsi ; 1, au milieu (trois lettres au moins), ou
    un signe (« & ») qu'il contient ; 0, non."""
    if not any(c.isalnum() for c in w):
        return int(w in fold(text))
    words = _words(text)
    return 2 if _starts(w, words) else int(len(w) >= 3 and w in ''.join(words))


def search(clients: list[dict], query: str = '', favorites: bool = False) -> list[dict]:
    """Les clients qui répondent à `query` : ceux dont le nom commence ainsi, puis ceux dont le nom le contient, puis
    ceux trouvés ailleurs (référence, adresse) ; à chaque fois les favoris en tête, puis par nom. `favorites` : les
    favoris seulement. Chaque mot demandé doit commencer un mot du client, accents, majuscules et ordre sans
    importance ; à partir de trois lettres, il peut aussi être au milieu ; « PL204 » trouve « PL-204 »."""
    asked = [w for part in fold(query).split() for w in (_words(part) or (part,))]
    out = []
    for c in clients:
        star = bool(c.get('favori'))
        if favorites and not star:
            continue
        texts = _texts(c)
        rank = 0
        if asked:
            own = [_meets(w, texts[0]) for w in asked]
            if not all(m or any(_meets(w, t) for t in texts[1:]) for w, m in zip(asked, own)):
                continue
            rank = 2 - min(own)
        out.append((rank, not star, fold(texts[0]), c))
    return [c for *_k, c in sorted(out, key=lambda t: t[:3])]


def set_favorite(where, name: str, on: bool) -> bool:
    """Le client `name` favori ou non, dans le carnet. Rend faux s'il n'y est pas."""
    found: list = []

    def edit(clients):
        found[:] = [c for c in clients if isinstance(c, dict) and name and _key(c) == _key(name)]
        if all(bool(c.get('favori')) == bool(on) for c in found):
            return None
        for c in found:
            c.pop('favori', None)
            if on:
                c['favori'] = True
        return True
    change(where, edit)
    return bool(found)


def logo_path(where, client: dict | None) -> str:
    """Chemin du logo du client dans le carnet ; '' s'il n'en a pas ou que le fichier manque."""
    rel = str((client or {}).get('logo') or '')
    p = pathlib.Path(where) / rel if rel else None
    return str(p) if p is not None and p.is_file() else ''


def _slug(name: str) -> str:
    s = re.sub(r'[^0-9A-Za-zÀ-ÿ]+', '_', str(name)).strip('_')
    return s[:60] or 'client'


def _same_file(a: pathlib.Path, b: pathlib.Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


class _Logo:
    """Le logo d'un client pendant une écriture du carnet : copié d'abord à côté, il ne prend la place d'un logo déjà là
    qu'une fois le carnet écrit ; écriture refusée : rien n'a changé."""

    def __init__(self, src, d: pathlib.Path, name: str):
        self.src, self.d, self.name = pathlib.Path(src) if src else None, d, name
        self.part = self.dst = self.born = None
        self.old, self.clients = '', []

    def put(self, cur: dict, clients: list) -> None:
        """Le logo posé dans l'entrée `cur` : sous le nom du client, jamais sur un fichier qui n'est pas le sien."""
        self._undo()
        self.old, self.clients = str(cur.get('logo') or ''), clients
        if self.src is None or not self.src.is_file():
            return
        others = {str(c.get('logo') or '').lower() for c in clients if isinstance(c, dict) and c is not cur}
        (self.d / LOGOS).mkdir(parents=True, exist_ok=True)
        stem, ext, i = _slug(self.name), self.src.suffix.lower(), 1
        while True:
            rel = f'{LOGOS}/{stem}{ext}'
            dst = self.d / rel
            same = dst.is_file() and (_same_file(self.src, dst) or filecmp.cmp(self.src, dst, shallow=False))
            if rel.lower() not in others and (same or rel.lower() == self.old.lower() or not dst.exists()):
                break
            i += 1
            stem = f'{_slug(self.name)}_{i}'
        if not same:
            part = dst.with_name(f'{dst.name}.{uuid.uuid4().hex[:8]}{PART}')
            self.part = part
            shutil.copyfile(self.src, part)
            if dst.exists():
                self.dst = dst                           # (le sien, remplacé par `end`)
            else:
                os.rename(part, dst)
                self.part, self.born = None, rel
        cur['logo'] = rel

    def _undo(self) -> None:
        _erase(self.part)
        if self.born:
            _drop_logos(self.d, [self.born], [])
        self.part = self.dst = self.born = None

    def end(self, ok: bool) -> None:
        """Sous le verrou, une fois le carnet écrit (`ok`) ou non."""
        if not ok:
            self._undo()
            return
        _drop_logos(self.d, [self.old], self.clients)    # l'ancien (autre format)
        if self.dst is None:
            return
        for _ in range(20):
            try:
                os.replace(self.part, self.dst)
                return
            except PermissionError:                      # lu à l'instant par un autre programme
                time.sleep(0.05)
        from ..i18n import tr
        _erase(self.part)
        raise OSError(tr('client gardé, mais son logo est ouvert dans un autre programme : l’ancien reste'))


def _drop_logos(d: pathlib.Path, gone: list, clients: list) -> None:
    """Les logos `gone`, retirés du carnet écrit, effacés si aucun des `clients` ne les emploie (sous le verrou : un
    autre poste a pu les remettre depuis)."""
    used = {str(c.get('logo') or '').lower() for c in clients if isinstance(c, dict)}
    for rel in gone:
        p = d / rel
        if rel and rel.lower() not in used and p.is_file() and _same_file(p.parent, d / LOGOS):
            try:
                p.unlink()
            except OSError:                              # pris ailleurs : un fichier de trop, rien de perdu
                pass


def add(where, name: str, logo: str = '', **more) -> dict:
    """Ajoute le client, ou le met à jour (même nom, sans tenir compte de la casse). `logo` : un fichier, copié dans
    le carnet sous le nom du client ; vide : le logo déjà gardé reste. `more` : autres données du client ; une fonction
    reçoit celle du carnet et rend la nouvelle ; `references` s'ajoute à celles déjà là."""
    name = str(name or '').strip()
    if not name:
        raise ValueError('client sans nom')
    d = pathlib.Path(where)
    pic = _Logo(logo, d, name)

    def edit(clients):
        cur = next((c for c in clients if isinstance(c, dict) and _key(c) == _key(name)), None)
        if cur is None:
            cur = {}
            clients.append(cur)
        cur['nom'] = name
        for k, v in more.items():
            v = v(cur.get(k)) if callable(v) else v
            if k == 'references':
                kept = cur.get(k) if isinstance(cur.get(k), list) else []
                v = [r for r in dict.fromkeys([*v, *kept]) if isinstance(r, str) and r.strip()][:REFS_MAX]
            if v not in (None, '', []):
                cur[k] = v
        pic.put(cur, clients)
        return cur
    return change(d, edit, done=pic.end)


def remove(where, name: str) -> bool:
    """Retire le client et son logo du carnet. Rend False s'il n'y était pas."""
    d = pathlib.Path(where)
    now: list = []
    logos: list = []

    def edit(clients):
        gone = [c for c in clients if isinstance(c, dict) and _key(c) and _key(c) == _key(name)]
        if not gone:
            return None
        clients[:] = [c for c in clients if not any(c is g for g in gone)]
        now[:], logos[:] = clients, [str(c.get('logo') or '') for c in gone]
        return True
    return bool(change(d, edit, drop=name, done=lambda ok: _drop_logos(d, logos if ok else [], now)))


# --- fusion de deux carnets (demande du 27/11 : « maj garder le carnet client ») ------------------------------------
class Merged(NamedTuple):
    """Une fusion (`merge`) : `added`, les noms des clients ajoutés ; `logos`, combien d'entre eux avec leur logo ;
    `kept`, les clients déjà là, gardés tels quels ; `replaced`, la copie de secours (« fichier → copie ») ;
    `failed`, « chemin : raison »."""
    added: list
    logos: int
    kept: int
    replaced: list
    failed: list


def _safe_rel(rel: str) -> bool:
    """Le chemin d'un logo écrit dans un carnet, lu comme texte seulement (aucun accès au disque ni au réseau) : relatif
    au carnet — ni absolu, ni lecteur, ni chemin réseau, ni « .. », ni barre inverse."""
    if not rel or '\\' in rel or ':' in rel or rel.startswith('/'):
        return False
    parts = pathlib.PurePosixPath(rel).parts
    return bool(parts) and '..' not in parts


def _inside(base: pathlib.Path, p: pathlib.Path) -> bool:
    """`p` reste dans `base`, chemins résolus (ni lien, ni jonction ne le font sortir)."""
    try:
        b = os.path.realpath(base)
        return os.path.commonpath([b, os.path.realpath(p)]) == b
    except ValueError:                                   # autre lecteur
        return False


def _raw(where) -> list | None:
    """Les clients tels qu'écrits dans `clients.json` (rien d'écarté ni de trié) : [] sans carnet ; None : illisible
    (jamais réécrit alors)."""
    data = _read(where)[1]
    return None if data is None else list(data.get('clients', []))


def _put(src: pathlib.Path, dst: pathlib.Path) -> None:
    """`src` copié en `dst` sous un nom provisoire, vérifié (taille, source inchangée pendant la copie), puis mis en
    place d'un coup."""
    from ..i18n import tr
    st = src.stat()
    part = dst.with_name(dst.name + PART)
    try:
        shutil.copy2(src, part)
        if part.stat().st_size != st.st_size:
            raise OSError(tr('copie incomplète'))
        after = src.stat()
        if (after.st_size, after.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
            raise OSError(tr('modifié pendant la copie'))
        os.replace(part, dst)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def _copy_logo(src: pathlib.Path, d: pathlib.Path, used: set) -> str:
    """Le logo `src` copié dans `d/logos` sous un nom libre (le sien, sinon « nom_2 », « nom_3 »…) — jamais un fichier
    déjà là écrasé. Un fichier identique qu'aucun client n'emploie (`used` : les logos employés, en minuscules ;
    laissé par une fusion coupée) est repris tel quel : ni doublon, ni orphelin. Rend son chemin dans le carnet."""
    folder = d / LOGOS
    folder.mkdir(parents=True, exist_ok=True)
    stem, ext = src.stem, src.suffix.lower()
    dst, i = folder / (stem + ext), 1
    while True:
        rel = f'{LOGOS}/{dst.name}'
        if not dst.exists() and not dst.with_name(dst.name + PART).exists():
            break
        if rel.lower() not in used and dst.is_file() and filecmp.cmp(src, dst, shallow=False):
            return rel                                   # laissé par une fusion coupée : repris
        i += 1
        dst = folder / f'{stem}_{i}{ext}'
    _put(src, dst)
    return rel


def _copy_as_is(s: pathlib.Path, d: pathlib.Path) -> None:
    """Un carnet illisible recopié tel quel dans `d`, qui n'en a pas : ses logos absents d'ici, puis son
    `clients.json` (jamais un fichier déjà là écrasé)."""
    logos = s / LOGOS
    if logos.is_dir() and not os.path.islink(logos):
        for f in sorted(logos.iterdir()):
            dst = d / LOGOS / f.name
            if f.is_file() and not os.path.islink(f) and not f.name.lower().endswith(PART) and not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                _put(f, dst)
    d.mkdir(parents=True, exist_ok=True)
    _put(s / FILE, d / FILE)


def merge(src, dst, backup=None) -> Merged:
    """Les clients du carnet `src` ajoutés au carnet `dst` : un client déjà là (même nom, sans tenir compte de la
    casse) est gardé tel quel ; un client absent est ajouté avec toutes ses données et son logo, copié dans
    `dst/logos` sous un nom libre — aucun fichier déjà là n'est écrasé. `dst` sans carnet : celui de `src` y est
    copié. Avant de réécrire un `clients.json` déjà là, `backup(chemin)` (s'il est donné) en fait la copie de secours
    et rend le texte « fichier → copie » ; si elle échoue, rien n'est écrit. Un carnet d'ici illisible n'est jamais
    réécrit ; un carnet `src` illisible est recopié tel quel s'il n'y en a pas ici, sinon laissé — dit dans les deux
    cas, comme ses clients sans nom. Le chemin d'un logo est contrôlé comme texte avant tout accès au disque
    (`_safe_rel`). Les logos sont copiés avant le `clients.json` : une fusion coupée puis refaite reprend ceux qu'elle
    avait déjà copiés (`_copy_logo`). Rend `Merged`."""
    s, d = pathlib.Path(src), pathlib.Path(dst)
    if _same_file(s, d):
        return Merged([], 0, 0, [], [])
    with _locked(d, must=False):                         # ses logos copiés et son carnet écrit d'un seul tenant
        return _merge(s, d, backup)


def _merge(s: pathlib.Path, d: pathlib.Path, backup) -> Merged:
    from ..i18n import tr
    raw = _raw(s)
    if raw is None:
        if (d / FILE).exists():
            return Merged([], 0, 0, [], [f'{s / FILE} : ' + tr('carnet de clients illisible : non fusionné, gardé '
                                                               'dans son dossier')])
        try:
            _copy_as_is(s, d)
        except OSError as ex:
            return Merged([], 0, 0, [], [f'{s / FILE} : {ex.strerror or ex}'])
        return Merged([], 0, 0, [], [f'{s / FILE} : ' + tr('carnet de clients illisible : recopié tel quel, à '
                                                           'vérifier')])
    failed = []
    theirs = load(s)
    nameless = len(raw) - len(theirs)
    if nameless:
        failed.append(f'{s / FILE} : ' + tr('{0} client(s) sans nom laissé(s)').format(nameless))
    mine = _raw(d)
    if mine is None:
        return Merged([], 0, 0, [], failed + [f'{d / FILE} : ' + tr('carnet de clients illisible : rien n’y est '
                                                                    'ajouté')])
    have = {str(c.get('nom') or '').strip().lower() for c in mine if isinstance(c, dict)}
    liked = {_key(c) for c in mine if isinstance(c, dict) and c.get('favori')}
    stars = {_key(c) for c in theirs if c.get('favori') and _key(c) in have} - liked         # favoris repris (15/12)
    new = []
    for c in theirs:
        key = str(c['nom']).strip().lower()
        if key not in have:
            have.add(key)
            new.append(c)
    kept = len(theirs) - len(new)
    if not new and not stars:
        return Merged([], 0, kept, [], failed)
    replaced = []
    if (d / FILE).is_file() and backup is not None:
        try:
            replaced.append(backup(d / FILE))
        except OSError as ex:
            return Merged([], 0, kept, [], failed + [f'{d / FILE} : {ex.strerror or ex}'])
    used = {str(c.get('logo') or '').lower() for c in mine if isinstance(c, dict) and c.get('logo')}
    added, logos = [], 0
    for c in new:
        c = dict(c)
        rel = str(c.pop('logo', '') or '')
        if rel and not _safe_rel(rel):                   # lu comme texte : jamais un accès réseau (UNC)
            failed.append(f'{c["nom"]} : ' + tr('logo refusé (chemin hors du carnet) : client repris sans lui'))
        elif rel:
            logo = s / rel
            if _inside(s, logo) and logo.is_file():
                try:
                    c['logo'] = _copy_logo(logo, d, used)
                    used.add(c['logo'].lower())
                    logos += 1
                except OSError as ex:
                    failed.append(f'{logo} : {ex.strerror or ex}')
            else:
                failed.append(f'{logo} : ' + tr('logo introuvable : client repris sans lui'))
        added.append(c)

    def put(now):                                        # (relu : un autre poste a pu en ajouter pendant la copie)
        there = {_key(c) for c in now if isinstance(c, dict)}
        added[:] = [c for c in added if _key(c) not in there]
        for c in now:
            if isinstance(c, dict) and _key(c) in stars:
                c['favori'] = True
        now += added
        return True
    try:
        change(d, put)
    except OSError as ex:
        return Merged([], 0, kept, replaced, failed + [f'{d / FILE} : {ex.strerror or ex}'])
    return Merged([str(c['nom']) for c in added], logos, kept, replaced, failed)
