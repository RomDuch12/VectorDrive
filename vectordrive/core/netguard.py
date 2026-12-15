"""Chemins réseau sans gel de l'interface (demande du 15/12 : « les lags de certaines fonctions qui donnent
l'impression que vd ne répond pas »).

Un partage dont l'hôte est éteint (P:, T:, \\\\serveur\\partage) fait attendre Windows 20 à 60 s à chaque question
(`os.path.isdir`, `stat`, `listdir`, ouverture) : posée dans le fil de l'interface, elle grise la fenêtre (« Fermer le
programme / Attendre »). Ici, une question sur un chemin réseau posée par le fil de l'interface part dans un fil à
part et n'est attendue que `REMOTE_WAIT` secondes ; sans réponse à temps, le partage n'est plus interrogé pendant
`DOWN_FOR` secondes — sauf s'il finit par répondre, quoi qu'il réponde (« non », liste vide, fichier absent : le
partage est là). Seule une erreur réseau (hôte injoignable…) le laisse tenu pour muet.

Une réponse absente veut dire « je ne sais pas », jamais « non » : `probe` rend alors la valeur choisie par
l'appelant (`UNKNOWN` pour la distinguer). Ce module sert à ce qui se MONTRE (listes, menus, aperçus) ; une action
demandée par l'utilisateur (ouvrir, enregistrer) attend la réponse dans `ui.progress.run`, avec Annuler. Hors du fil
de l'interface (un fil de calcul), la question est posée directement, sans délai.

Un chemin local : la question est posée tout de suite, comme avant. Sans Qt ; `ui/workdirs.reachable` fait de même
pour les dossiers de travail (et partage ce registre des partages muets)."""
from __future__ import annotations

import os
import sys
import threading
import time

#: attente au plus (s) d'une réponse d'un partage réseau, dans le fil de l'interface
REMOTE_WAIT = 0.8
#: un partage qui n'a pas répondu à temps n'est plus interrogé pendant ce temps (s), sauf s'il répond entre-temps
DOWN_FOR = 30.0
#: racine du partage (`share_root`) → instant où il n'a pas répondu ; lu et écrit sous `_LOCK`
_DOWN: dict = {}
_LOCK = threading.Lock()
#: lettre de lecteur → lecteur réseau ? (une fois par séance : Windows le sait sans interroger le serveur)
_DRIVES: dict = {}
#: lettre d'un lecteur réseau → « \\\\serveur\\partage » (`WNetGetConnectionW`, une fois par lettre), None : inconnu
_UNC: dict = {}
#: (table, lettre) → instant où la lettre a été lue « locale » (`_DRIVES`) ou sans nom UNC (`_UNC`) : relue après
#: `RECHECK` s (un lecteur relié en cours de séance) ; une lettre réseau, elle, est gardée
_AT: dict = {}
RECHECK = 60.0
#: « je ne sais pas » : le partage n'a pas répondu à temps (valeur d'office possible de `probe`)
UNKNOWN = type('Inconnu', (), {'__repr__': lambda self: 'UNKNOWN', '__bool__': lambda self: False})()
#: erreurs Windows d'un partage injoignable (chemin réseau introuvable, nom réseau supprimé, délai dépassé, réseau ou
#: hôte inaccessible, connexion indisponible…) ; « accès refusé », « fichier absent » : le partage a répondu
NET_WINERRORS = frozenset({51, 53, 54, 55, 59, 64, 67, 121, 1201, 1203, 1222, 1225, 1231, 1232, 1236, 2250})


def is_remote(path) -> bool:
    """Partage UNC (\\\\serveur\\…, //serveur/…) ou lettre d'un lecteur réseau. Sans accès au serveur."""
    try:
        s = os.fspath(path) if path is not None else ''
    except TypeError:
        s = str(path)
    if isinstance(s, bytes):
        s = s.decode('utf-8', 'replace')
    if s.startswith(('\\\\', '//')):
        return True
    drive = os.path.splitdrive(s)[0]
    if len(drive) != 2 or drive[1] != ':' or sys.platform != 'win32':
        return False
    d = drive.upper()
    if d not in _DRIVES or (not _DRIVES[d] and _stale('lecteur', d)):
        try:
            import ctypes
            _DRIVES[d] = ctypes.windll.kernel32.GetDriveTypeW(d + '\\') == 4      # DRIVE_REMOTE
        except Exception:                                # noqa: BLE001 — sans l'API : disque local
            _DRIVES[d] = False
        if not _DRIVES[d]:
            _AT[('lecteur', d)] = time.monotonic()
    return _DRIVES[d]


def _stale(table: str, d: str) -> bool:
    """La lettre `d`, lue sans réponse utile il y a plus de `RECHECK` s, est à relire (appel local, sans serveur)."""
    at = _AT.get((table, d))
    return at is not None and time.monotonic() - at > RECHECK


def is_net_error(ex) -> bool:
    """L'erreur dit que le partage est injoignable (et non qu'il a répondu « absent » ou « refusé »)."""
    return isinstance(ex, TimeoutError) or (isinstance(ex, OSError) and getattr(ex, 'winerror', None) in NET_WINERRORS)


def unc_of(path) -> str:
    """Le chemin d'un lecteur réseau écrit en UNC (« P:\\a.vdz » → « \\\\serveur\\partage\\a.vdz ») : la lettre
    traduite par `WNetGetConnectionW` — le nom que Windows garde du lecteur, sans question au serveur, une fois par
    lettre. Autre chemin, ou lettre inconnue : tel quel."""
    s = str(path)
    drive = os.path.splitdrive(s)[0]
    if len(drive) != 2 or drive[1] != ':' or not is_remote(s):
        return s
    d = drive.upper()
    if d not in _UNC or (_UNC[d] is None and _stale('unc', d)):
        _UNC[d] = None
        _AT[('unc', d)] = time.monotonic()
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(len(buf))
            rc = ctypes.windll.mpr.WNetGetConnectionW(d, buf, ctypes.byref(size))
            if rc in (0, 1201) and buf.value.startswith('\\\\'):     # 1201 : connexion gardée, hôte absent
                _UNC[d] = buf.value.rstrip('\\')
        except Exception:                                # noqa: BLE001 — sans l'API : la lettre telle quelle
            pass
    return _UNC[d] + s[2:] if _UNC[d] else s


def path_key(path) -> str:
    """Clé de comparaison d'un chemin réseau, sans question au serveur : UNC, absolu, casse et séparateurs
    normalisés (P:\\x et \\\\serveur\\partage\\x : la même clé)."""
    return os.path.normcase(os.path.abspath(unc_of(os.path.abspath(str(path)))))


def share_root(path) -> str:
    """La racine d'un chemin réseau, en minuscules : « \\\\serveur\\partage » ou la lettre du lecteur (« p: »)."""
    drive = os.path.splitdrive(str(path))[0]
    return os.path.normcase(drive or str(path)).rstrip('\\/')


def is_down(path) -> bool:
    """Le partage de ce chemin n'a pas répondu il y a moins de `DOWN_FOR` secondes (et n'a rien répondu depuis)."""
    k = share_root(path)
    with _LOCK:
        since = _DOWN.get(k)
        return since is not None and time.monotonic() - since < DOWN_FOR


def mark_down(path) -> None:
    with _LOCK:
        _DOWN[share_root(path)] = time.monotonic()


def mark_up(path) -> None:
    with _LOCK:
        _DOWN.pop(share_root(path), None)


def _ask(fn, path):
    """(réponse, exception) de fn(path) ; le registre des partages muets mis à jour : toute réponse — même « non »,
    vide, ou une erreur autre que réseau — dit que le partage est là ; une erreur réseau, qu'il est muet."""
    try:
        got, err = fn(path), None
    except Exception as ex:                              # noqa: BLE001 — rendue à l'appelant
        got, err = None, ex
    if err is not None and is_net_error(err):
        mark_down(path)
    else:
        mark_up(path)
    return got, err


def probe(fn, path, default=False, wait: float | None = None):
    """fn(path) sans gel : chemin local, tout de suite ; chemin réseau demandé par le fil de l'interface, dans un fil
    à part attendu `wait` (sinon `REMOTE_WAIT`) secondes au plus — sans réponse à temps, ou partage tenu pour muet :
    `default` (« je ne sais pas » : `UNKNOWN` pour le distinguer de « non »). Hors du fil de l'interface : demandé
    directement, sans délai. Une exception de fn (OSError…) : `default` aussi."""
    if not is_remote(path):
        try:
            return fn(path)
        except (OSError, ValueError):
            return default
    if threading.current_thread() is not threading.main_thread():
        got, err = _ask(fn, path)                        # un fil de calcul : il peut attendre
        if err is not None:
            if isinstance(err, (OSError, ValueError)):
                return default
            raise err
        return got
    if is_down(path):
        return default
    box: list = []

    def ask():
        got, err = _ask(fn, path)
        with _LOCK:
            box.append(default if err is not None else got)
    t = threading.Thread(target=ask, name='chemin-reseau', daemon=True)
    t.start()
    t.join(REMOTE_WAIT if wait is None else wait)
    with _LOCK:
        if box:
            return box[0]
        _DOWN[share_root(path)] = time.monotonic()       # pas de réponse à temps : muet pour l'instant (le fil
    return default                                       # l'efface s'il finit par répondre)


def share_answers(path, wait: float | None = None) -> bool:
    """Le partage de ce chemin répond-il (vite) ? Sa racine regardée sans gel (le dossier lui-même peut ne pas
    exister encore : il sera créé) ; un chemin local : oui, sans rien regarder. Faux veut dire « pas maintenant »."""
    if not is_remote(path):
        return True
    return probe(os.path.exists, os.path.splitdrive(str(path))[0] + os.sep, UNKNOWN, wait) is True


def isdir(path, wait: float | None = None, default=False):
    return probe(os.path.isdir, str(path), default, wait)


def isfile(path, wait: float | None = None, default=False):
    return probe(os.path.isfile, str(path), default, wait)


def exists(path, wait: float | None = None, default=False):
    return probe(os.path.exists, str(path), default, wait)


def why(path, ex) -> str:
    """Le motif d'un échec de lecture de `path`, pour l'utilisateur : partage muet, ou fichier introuvable."""
    from ..i18n import tr
    if is_net_error(ex):
        return tr('{0}\n\nLe partage réseau ne répond pas : réessayez quand il sera joignable.').format(path)
    if isinstance(ex, FileNotFoundError):
        return tr('{0}\n\nFichier introuvable.').format(path)
    return f'{path}\n\n{ex}'
