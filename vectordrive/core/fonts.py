"""Polices : trouver un fichier à partir d'un nom de famille, extraire les
contours exacts des glyphes.

Les contours restent exacts : quadratiques TrueType → `Conic` (w = 1),
cubiques OpenType/CFF → `Cubic`. Aucune approximation avant l'affichage.

Dossiers cherchés : polices Windows (système et utilisateur), et ceux
qu'ajoutent les plugins (`add_dirs`) ; plus les fichiers que le registre de
Windows déclare ailleurs (`registry_fonts`, lecture seule), sous le nom qu'il
leur donne (celui que montrent TypeEdit et les autres logiciels). Les formats
de polices propriétaires sont lus par les plugins (`fontformats`) : sur le
poste, jamais redistribués ; PostScript Type 1 et .fon à traits de Windows : par
le cœur, avec la même API (`fontformats.CORE`). Les fichiers des dossiers de
polices du système qui ne sont pas lus (.fon bitmap, formats inconnus, fichiers
abîmés) : `unread`, pour que le manque se voie.

Polices monotrait intégrées (`BUILTIN`) : « VD Trait » (`core.strokefont`) et
« VD Géo » (`core.strokegeo`, linéale géométrique) ; toujours là, repérées par
un chemin qui n'est pas un fichier.
"""
from __future__ import annotations

import functools
import logging
import os
import pathlib
import sys
import threading

from . import strokefont, strokegeo
from .geom import Conic, Contour, Cubic, Line, Path, dist

#: polices monotrait intégrées (traits ouverts, gravés en un passage), dans l'ordre des listes de polices
BUILTIN = (strokefont, strokegeo)


def builtin(path):
    """Le module de la police intégrée repérée par ce chemin, sinon None."""
    return next((m for m in BUILTIN if m.is_stroke(path)), None)


def builtin_named(name: str):
    """Le module de la police intégrée de ce nom (tolérant : casse, espaces), sinon None."""
    k = _key(name)
    return next((m for m in BUILTIN if _key(m.NAME) == k), None)

# polices système un peu abîmées (table 'name' mal décalée…) : fontTools s'en
# accommode mais le signale en erreur ; sans conséquence pour le tracé
logging.getLogger('fontTools').setLevel(logging.CRITICAL)

def _platform_dirs(platform: str, home: pathlib.Path, env) -> tuple[tuple, list]:
    """(dossiers de polices de Windows, tous les dossiers où chercher) pour le système `platform` (`sys.platform`).
    macOS et Linux : dans l'ordre du système, celles de l'utilisateur d'abord (la première trouvée d'une famille est
    prise) — macOS : ~/Library/Fonts, /Library/Fonts, /System/Library/Fonts (Arial, sous Supplemental) ; Linux :
    ~/.local/share/fonts, ~/.fonts, /usr/local/share/fonts, /usr/share/fonts. Windows : inchangé."""
    win: list[pathlib.Path] = []
    if platform == 'win32':
        win.append(pathlib.Path(env.get('WINDIR', 'C:/Windows')) / 'Fonts')
        local = env.get('LOCALAPPDATA')
        if local:
            win.append(pathlib.Path(local) / 'Microsoft' / 'Windows' / 'Fonts')
        dirs = win + [home / '.fonts', pathlib.Path('/usr/share/fonts'),
                      pathlib.Path('/Library/Fonts'), home / 'Library' / 'Fonts']
    elif platform == 'darwin':
        dirs = [home / 'Library' / 'Fonts', pathlib.Path('/Library/Fonts'), pathlib.Path('/System/Library/Fonts')]
    else:
        dirs = [home / '.local' / 'share' / 'fonts', home / '.fonts', pathlib.Path('/usr/local/share/fonts'),
                pathlib.Path('/usr/share/fonts')]
    return tuple(win), dirs


_WINDOWS_DIRS, FONT_DIRS = _platform_dirs(sys.platform, pathlib.Path.home(), os.environ)
#: dossiers des polices installées dans le système (sous Windows, les siens seulement), hors ceux des plugins et des
#: réglages : les autres logiciels (TypeEdit) y trouvent les mêmes polices
SYSTEM_FONT_DIRS: tuple = _WINDOWS_DIRS if sys.platform == 'win32' else tuple(FONT_DIRS)
#: familles (clés) qu'une police de SYSTEM_FONT_DIRS que Windows lit (TrueType, OpenType, format installable du cœur :
#: Type 1) fournit, quel que soit le fichier retenu par `families` (rempli avec lui, règles : `_claim`)
SYSTEM_KEYS: set = set()
#: nom de famille affiché des polices TrueType / OpenType trouvées, par clé (listes de polices : celles que Qt ne
#: connaît pas, installées après son lancement ou dans un dossier ajouté)
NAMES: dict = {}
#: signature des dossiers de polices et clés de l'inventaire au premier inventaire, puis à chaque `rescan`
_SIG: list | None = None
_KNOWN: set = set()
#: coup d'œil aux dossiers où l'on installe des polices (`_quick_signature`) au dernier `rescan`
_QUICK: list | None = None
#: clés apparues à chaque inventaire refait par `rescan` (sa longueur : la génération des listes de polices)
_HISTORY: list = []
#: un inventaire à la fois (les fils de calcul des aperçus en demandent aussi)
_LOCK = threading.RLock()
#: changements de polices (`families.cache_clear`, `font_changed`) : un inventaire commencé avant n'est ni gardé ni
#: écrit dans polices.json
_CHANGES = [0]
#: dernier inventaire fait (génération, inventaire) : les fils qui attendaient le verrou le prennent s'il est encore
#: de la génération courante, au lieu de refaire chacun l'inventaire
_LAST: list = [None]
#: polices.json périmé qu'on n'a pu ni effacer ni vider (tenu par un autre programme) : jamais relu, jusqu'à ce qu'un
#: inventaire le remplace
_DISTRUST: set = set()
#: temporaires de polices.json (`polices.json.<pid>-<fil>.tmp`) laissés par un processus arrêté en pleine écriture :
#: effacés à l'écriture suivante passé cet âge (secondes)
TEMP_AGE = 3600
#: remplacement de polices.json refusé un instant (antivirus, indexeur) : autant de nouvelles tentatives, espacées
REPLACE_RETRIES, REPLACE_WAIT = 3, 0.05
#: fichiers de polices lus par le cœur ; les plugins en ajoutent (`fontformats`)
FONT_EXT = ('.ttf', '.otf', '.ttc', '.svg')


#: fichiers des dossiers de polices qui ne sont pas des polices ; .pfm / .afm : métriques d'une police Type 1 (non
#: lus s'ils sont seuls)
NOT_FONTS = ('.ini', '.dat', '.xml', '.compositefont', '.inf', '.db', '.lnk', '.txt')
TYPE1_METRICS = ('.pfm', '.afm')
#: fichiers de polices non lus par le dernier inventaire : [chemin, raison, précision] — raison : 'bitmap' (.fon
#: d'écran), 'inconnu' (format non lu ; précision : l'extension), 'abime' (illisible ; précision : l'erreur),
#: 'metriques' (.pfm / .afm sans sa police), 'absent' (déclaré à Windows, fichier introuvable ; précision : le nom)
UNREAD: list = []
#: lecteur des polices déclarées à Windows : () → [(nom de la valeur, chaîne ou liste de chaînes, type de la valeur)]
#: (type 2, REG_EXPAND_SZ : %…% développés ; paires sans type acceptées) ; None : le registre (lecture seule), sauf
#: VECTORDRIVE_FONT_REGISTRY=0 (les essais : jamais le vrai registre) ; un essai pose le sien
REGISTRY_READER = None
_REG_KEYS = (('HKEY_LOCAL_MACHINE', r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'),
             ('HKEY_CURRENT_USER', r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'),
             ('HKEY_LOCAL_MACHINE', r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Type 1 Installer\Type 1 Fonts'))


def _read_registry() -> list:
    """Les valeurs des clés de polices du registre de Windows, en lecture seule (jamais d'écriture)."""
    import winreg
    out = []
    for hive, sub in _REG_KEYS:
        try:
            key = winreg.OpenKey(getattr(winreg, hive), sub, 0, winreg.KEY_READ)
        except OSError:
            continue
        with key:
            i = 0
            while True:
                try:
                    name, val, _typ = winreg.EnumValue(key, i)
                except OSError:
                    break
                i += 1
                out.append((name, val, _typ))
    return out


def registry_fonts() -> list:
    """Les polices déclarées à Windows : [(noms déclarés, chemins absolus)] — lecteur : (nom, valeur[, type]) ; les
    %…% développés pour une valeur REG_EXPAND_SZ seulement — nom sans « (TrueType) », « (Type 1) »…,
    une collection « A & B » : deux noms ; valeur relative : dans le dossier des polices de Windows ; une police Type 1
    (« Type 1 Installer ») : son .pfm et son .pfb. Lecteur en défaut ou hors Windows : rien."""
    import re
    rd = REGISTRY_READER
    if rd is None:
        if sys.platform != 'win32' or os.environ.get('VECTORDRIVE_FONT_REGISTRY') == '0':
            return []
        rd = _read_registry
    try:
        raw = list(rd())
    except Exception:                                  # noqa: BLE001 — registre illisible : les dossiers seuls
        return []
    base = pathlib.Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    out = []
    for item in raw:
        name, val = item[0], item[1]
        expand = len(item) > 2 and item[2] == 2                 # winreg.REG_EXPAND_SZ
        vals = val if isinstance(val, (list, tuple)) else [val]
        paths = []
        for v in vals:
            if not isinstance(v, str) or '.' not in pathlib.PurePath(v.strip()).name:
                continue                               # « T » en tête d'une valeur Type 1 : pas un fichier
            p = pathlib.Path(os.path.expandvars(v.strip()) if expand else v.strip())
            paths.append(str(p if p.is_absolute() else base / p))
        names = [n.strip() for n in re.sub(r'\s*\([^()]*\)\s*$', '', str(name)).split(' & ') if n.strip()]
        if names and paths:
            out.append((names, paths))
    return out


def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def unread() -> list:
    """Les fichiers des dossiers de polices du système (et de celui des polices ajoutées, et ceux que déclare
    Windows) que VectorDrive ne lit pas : [(chemin, raison, précision)] (raisons : `UNREAD`)."""
    families()
    return [tuple(e) for e in UNREAD]


def _font_ext() -> tuple:
    from . import fontformats
    return FONT_EXT + tuple(fontformats.FORMATS)


def _is_svg(path) -> bool:
    return str(path).lower().endswith('.svg')


def add_dirs(dirs) -> None:
    """Dossiers de polices en plus (plugins) ; la liste des familles est
    refaite au prochain usage."""
    added = False
    for d in dirs:
        d = pathlib.Path(d)
        if d not in FONT_DIRS:
            FONT_DIRS.append(d)
            added = True
    if added:
        families.cache_clear()

#: polices lues par les plugins (`fontformats`) trouvées : nom affiché → fichier (pour les listes de polices)
PLUGIN_FONTS: dict[str, str] = {}
#: polices SVG trouvées : nom affiché → fichier
SVG_FONTS: dict[str, str] = {}
FALLBACK = ('Arial', 'Liberation Sans', 'DejaVu Sans', 'Helvetica')


def add_font_dir(path) -> None:
    p = pathlib.Path(path)
    if p not in FONT_DIRS:
        FONT_DIRS.insert(0, p)
        families.cache_clear()


def _key(name: str) -> str:
    return ''.join(ch for ch in name.lower() if ch.isalnum())


def cache_file() -> pathlib.Path:
    """Inventaire des polices en cache (VECTORDRIVE_CACHE pour les tests)."""
    d = os.environ.get('VECTORDRIVE_CACHE')
    if d:
        return pathlib.Path(d) / 'VectorDrive' / 'polices.json'
    from .. import portable                         # mode portable : à côté de l'exe
    return portable.data_dir() / 'polices.json'


def user_font_dir() -> pathlib.Path:
    """Le dossier des polices ajoutées par l'utilisateur (VECTORDRIVE_CACHE pour les tests)."""
    d = os.environ.get('VECTORDRIVE_CACHE')
    if d:
        return pathlib.Path(d) / 'VectorDrive' / 'polices'
    from .. import portable
    return portable.data_dir() / 'polices'


def _dirs() -> list[pathlib.Path]:
    return [*FONT_DIRS, user_font_dir()]


#: dossiers de polices sur un partage réseau (15/12) : str(dossier) → dates de ses sous-dossiers (`_walk_stamps`), ou
#: `_ABSENT` ; lus par un fil à part (`_remote_stamps`), jamais attendus plus de `netguard.REMOTE_WAIT` s ; absent de
#: la table : pas encore de réponse — « je ne sais pas » : ses polices reprises de polices.json (pas réécrit)
_REMOTE_SEEN: dict = {}
_ABSENT = 'absent'
#: str(dossier) → le fil qui interroge son partage
_WATCH: dict = {}
#: posé quand un partage de polices répond après coup : `rescan` refait alors l'inventaire (ses polices arrivent)
_BACK = threading.Event()


def _walk_stamps(d) -> list:
    stamps = []
    for root, dirs, files in os.walk(d):
        try:
            stamps.append(round(os.stat(root).st_mtime, 3))
        except OSError:
            pass
        stamps.append(len(files))
    return stamps


def _remote_look(key: str) -> None:
    """Fil à part : le dossier de polices `key` d'un partage, regardé sans délai ; sa réponse notée
    (`_REMOTE_SEEN`) et dite à `rescan` (`_BACK`). Partage injoignable (erreur réseau) : rien de noté."""
    from stat import S_ISDIR
    from . import netguard
    try:
        try:
            st = os.stat(key)
        except OSError as ex:
            if netguard.is_net_error(ex):
                netguard.mark_down(key)
                return
            got = _ABSENT
        else:
            got = _walk_stamps(key) if S_ISDIR(st.st_mode) else _ABSENT
        netguard.mark_up(key)
        _REMOTE_SEEN[key] = got
        _BACK.set()
    finally:
        _WATCH.pop(key, None)


def _remote_stamps(d):
    """Dates d'un dossier de polices sur un partage : celles déjà lues, sinon demandées dans un fil à part attendu
    `netguard.REMOTE_WAIT` s au plus (une fois : un fil déjà en route n'est pas attendu de nouveau ; d'un fil de
    calcul aussi — l'inventaire tient le verrou que le fil de l'interface attendrait). None : pas de réponse."""
    from . import netguard
    key = str(d)
    if key in _REMOTE_SEEN:
        return _REMOTE_SEEN[key]
    th = _WATCH.get(key)
    if th is not None or netguard.is_down(key):
        return _REMOTE_SEEN.get(key)
    th = _WATCH[key] = threading.Thread(target=_remote_look, args=(key,), name='polices-partage', daemon=True)
    th.start()
    th.join(netguard.REMOTE_WAIT)
    if key not in _REMOTE_SEEN and th.is_alive():       # pas de réponse à temps : partage muet — ses fichiers de
        netguard.mark_down(key)                          # police ne sont pas ouverts (`_remote_guard`) ; sa réponse
    return _REMOTE_SEEN.get(key)                         # tardive le rend


def _fits(old, sig) -> bool:
    """La signature de polices.json vaut-elle `sig` ? Un dossier d'un partage qui n'a pas encore répondu
    ([dossier, None]) : ce que polices.json en sait est repris."""
    if old == sig:
        return True
    if not isinstance(old, list) or len(old) != len(sig):
        return False
    return all(o == n or (n[1] is None and isinstance(o, list) and len(o) == 2 and o[0] == n[0])
               for o, n in zip(old, sig))


def _signature() -> list:
    """Dossiers de polices et dates de leurs sous-dossiers : change dès
    qu'une police est ajoutée ou retirée. Un dossier d'un partage : [dossier, None] tant qu'il n'a pas répondu."""
    from . import netguard
    sig = []
    for d in _dirs():
        if netguard.is_remote(d):                        # jamais attendu plus de 0,8 s (15/12)
            got = _remote_stamps(d)
            if got != _ABSENT:
                sig.append([str(d), got])
            continue
        if not d.is_dir():
            continue
        sig.append([str(d), _walk_stamps(d)])
    from . import fontformats
    sig.append(['formats', sorted(f'{e} {f.reader}' for e, f in fontformats.FORMATS.items())])
    # un format en plus ou en moins, ou son lecteur changé (plugin mis à jour) : inventaire refait
    sig.append(['registre', sorted([n, p] for n, p in registry_fonts())])
    # une police déclarée à Windows ou retirée (hors des dossiers de polices aussi) : inventaire refait
    return sig


#: ce que l'inventaire a lu dans chaque fichier TrueType / OpenType ({chemin normalisé : [taille, date en ns, lu]},
#: `_tt_read`), gardé dans polices.json (« fichiers ») : un inventaire refait — un plugin mis à jour change la
#: signature, une police installée aussi — ne relit que les fichiers nouveaux ou changés (15/12 : plusieurs secondes de
#: fenêtre figée pour un millier de polices, au premier lancement après chaque mise à jour du plugin). `_TT_PREV` :
#: celui du polices.json périmé, le temps d'un inventaire ; `_TT_FILES` : celui de l'inventaire fait
_TT_PREV: dict = {}
_TT_FILES: dict = {}
# versions du cache : 6 : Type 1, .fon, registre, non lus (01/12) ; 7 : noms ; 8 : rang des styles, famille TrueType
# non droite faible ; 9 : poids d'avant l'échelle 100-900, « Bold » sans .pfm
CACHE_VERSION = 9


def _seen(sig: list, fam: dict) -> dict:
    """Le premier inventaire : sa signature et ses clés, d'où partent les comparaisons de `rescan` (un inventaire refait
    par un autre chemin — dossier ajouté, police enregistrée — ne les change pas)."""
    global _SIG, _KNOWN
    if _SIG is None:
        _SIG, _KNOWN = sig, set(fam)
    return fam


def families() -> dict[str, tuple[str, int]]:
    """Nom de famille (et nom complet) normalisé → (fichier, indice dans
    une collection .ttc). ~1 s sur un poste Windows la première fois, puis
    lu dans un cache disque tant que les dossiers de polices ne changent pas.
    Un inventaire à la fois : un fil d'aperçu attend celui en cours. Une police changée pendant l'inventaire
    (`font_changed`, `refresh`, d'un autre fil) : l'inventaire est refait, trois fois au plus. Au troisième tour
    encore changé, ce troisième inventaire est rendu tel quel — il peut ne pas voir le dernier changement — et le cache
    en mémoire est oublié : l'appel suivant refait l'inventaire. polices.json n'a été écrit que si le changement est
    venu après son remplacement : `_families` le retire alors lui-même (`_drop_cache` : effacé, vidé ou plus relu)
    quand le changement tombe entre le remplacement et sa vérification ; sinon `font_changed`, venu après, le retire
    de même ; une police ajoutée change la signature des dossiers."""
    fam: dict = {}
    for _ in range(3):
        gen, fam = _families_kept()
        if gen == _CHANGES[0]:                           # gardé ou non, un inventaire n'est valable que pour sa
            return fam                                   # génération : jamais celui d'avant un changement
        _families_kept.cache_clear()
    return fam                                           # trois fois changé : le dernier, non gardé


@functools.lru_cache(maxsize=1)
def _families_kept() -> tuple[int, dict]:
    """(génération lue sous le verrou au début de l'inventaire, inventaire)."""
    with _LOCK:
        last = _LAST[0]
        if last is not None and last[0] == _CHANGES[0]:  # un autre fil vient de le faire, rien n'a changé depuis
            return last
        gen = _CHANGES[0]
        got = _LAST[0] = gen, _families(gen)
        return got


def _forget_families() -> None:
    """`families.cache_clear` : l'inventaire gardé est oublié, celui en cours (un autre fil) ne sera pas gardé."""
    _CHANGES[0] += 1
    _families_kept.cache_clear()


families.cache_clear = _forget_families


def _sweep_temps(cf: pathlib.Path) -> None:
    """Les temporaires de polices.json de plus de `TEMP_AGE` (processus arrêté en pleine écriture) : effacés ; un
    temporaire récent est peut-être celui d'un autre processus en train d'écrire."""
    import time
    now = time.time()
    try:
        found = list(cf.parent.glob(f'{cf.name}.*.tmp'))
    except OSError:
        return
    for p in found:                                      # un par un : un temporaire disparu entre `glob` et `stat`
        try:                                             # (son processus l'a remplacé) ou tenu n'arrête pas le reste
            if now - p.stat().st_mtime > TEMP_AGE:
                p.unlink(missing_ok=True)
        except OSError:
            pass


def _replace_cache(tmp: pathlib.Path, cf: pathlib.Path, gen: int) -> None:
    """`os.replace(tmp, cf)`, retenté `REPLACE_RETRIES` fois à `REPLACE_WAIT` d'intervalle s'il est refusé un instant
    (fichier ouvert par un antivirus ou l'indexeur) — pas si une police a changé entre-temps (InterruptedError)."""
    import time
    for attempt in range(REPLACE_RETRIES + 1):
        try:
            os.replace(tmp, cf)
            return
        except PermissionError:
            if attempt == REPLACE_RETRIES:
                raise
        time.sleep(REPLACE_WAIT)
        if _CHANGES[0] != gen:
            raise InterruptedError


def _drop_cache(cf: pathlib.Path) -> None:
    """polices.json périmé : effacé ; tenu par un autre programme (antivirus, indexeur) : vidé (illisible, jamais
    relu comme valable) ; sinon tenu pour périmé jusqu'à ce qu'un inventaire le remplace (`_DISTRUST`)."""
    try:
        cf.unlink(missing_ok=True)
        return
    except OSError:
        pass
    try:
        cf.write_text('', encoding='utf-8')
        return
    except OSError:
        pass
    _DISTRUST.add(_norm(cf))


def _families(gen: int) -> dict[str, tuple[str, int]]:
    import json
    sig = _signature()
    cf = cache_file()
    data = None
    try:
        if _norm(cf) in _DISTRUST:                       # périmé, ni effacé ni vidé : pas relu
            raise OSError
        data = json.loads(cf.read_text(encoding='utf-8'))
        if data.get('version') == CACHE_VERSION and _fits(data.get('sig'), sig):
            PLUGIN_FONTS.clear()
            PLUGIN_FONTS.update(data.get('plugins', {}))
            SVG_FONTS.clear()
            SVG_FONTS.update(data.get('svg', {}))
            SYSTEM_KEYS.clear()
            SYSTEM_KEYS.update(data.get('systeme', []))
            NAMES.clear()
            NAMES.update(data.get('noms', {}))
            UNREAD[:] = [list(e) for e in data.get('non_lus', [])]
            return _seen(sig, {k: (v[0], int(v[1])) for k, v in data['familles'].items()})
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        pass
    _TT_PREV.clear()                                     # les fichiers lus par l'inventaire périmé : pas relus
    if isinstance(data, dict) and data.get('version') == CACHE_VERSION and isinstance(data.get('fichiers'), dict):
        _TT_PREV.update(data['fichiers'])
    try:
        out = _scan()
    finally:
        _TT_PREV.clear()
    text = json.dumps({'version': CACHE_VERSION, 'sig': sig, 'plugins': PLUGIN_FONTS, 'svg': SVG_FONTS,
                       'systeme': sorted(SYSTEM_KEYS), 'noms': NAMES, 'non_lus': UNREAD,
                       'familles': {k: list(v) for k, v in out.items()}, 'fichiers': _TT_FILES}, ensure_ascii=False)
    if _CHANGES[0] != gen:                               # une police changée pendant l'inventaire : `families` le
        return out                                       # refait ; rien d'écrit sous la signature du début
    if any(e[1] is None for e in sig):                   # un partage muet : inventaire incomplet, jamais écrit ;
        return _seen(sig, out)                           # refait quand il répond (`_BACK`, 15/12)
    tmp = cf.with_name(f'{cf.name}.{os.getpid()}-{threading.get_ident()}.tmp')
    try:                                                 # écrit à côté, puis remplacé d'un coup : jamais un
        cf.parent.mkdir(parents=True, exist_ok=True)     # polices.json à demi écrit ou d'une génération passée
        _sweep_temps(cf)
        tmp.write_text(text, encoding='utf-8')
        if _CHANGES[0] != gen:                           # changée pendant l'écriture : le temporaire seul, effacé
            raise InterruptedError
        _replace_cache(tmp, cf, gen)
    except OSError:                                      # (InterruptedError compris) ; polices.json inchangé
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return out if _CHANGES[0] != gen else _seen(sig, out)
    _DISTRUST.discard(_norm(cf))
    if _CHANGES[0] != gen:                               # entre le dernier test et le remplacement : effacé
        _drop_cache(cf)
        return out
    return _seen(sig, out)


def _scan_jobs() -> tuple[list, dict]:
    """([(fichier, police du système ?, au diagnostic ?)] à inventorier — les dossiers, puis les fichiers que Windows
    déclare hors d'eux —, {chemin normalisé : noms déclarés à Windows}). Un fichier déclaré introuvable : `UNREAD`."""
    reg = registry_fonts()
    declared: dict = {}
    for names, paths in reg:
        for p in paths:
            got = declared.setdefault(_norm(p), [])
            got.extend(n for n in names if n not in got)
    from . import netguard                               # un partage : seulement s'il a répondu (`_remote_stamps`)
    dirs = [d for d in _dirs()
            if (isinstance(_REMOTE_SEEN.get(str(d)), list) if netguard.is_remote(d) else d.is_dir())]
    mine = user_font_dir()
    jobs = []
    for d in dirs:
        system = d in SYSTEM_FONT_DIRS
        for f in d.rglob('*'):
            jobs.append((f, system, system or d == mine))
    roots = [_norm(d).rstrip('\\/') + os.sep for d in dirs]
    told: set = set()
    for names, paths in reg:
        for p in paths:
            if not os.path.isfile(p):                    # déclaré, introuvable (dans Windows\Fonts aussi), une fois
                if _norm(p) not in told:
                    told.add(_norm(p))
                    UNREAD.append([str(p), 'absent', names[0]])
            elif not any(_norm(p).startswith(r) for r in roots):
                jobs.append((pathlib.Path(p), True, True))
    return jobs, declared


def _metrics_alone(f: pathlib.Path, type1_seen: set) -> bool:
    """Un .pfm / .afm sans sa police Type 1, là où `type1.companion` le cherche : même nom, à côté ; rangé dans un
    dossier « pfm » / « afm », aussi dans le dossier parent (C:\\psfonts\\pfm) ou un dossier frère (C:\\psfonts\\pfb
    et C:\\psfonts\\pfm) — `type1_seen` : (dossier, nom) et ('^' + dossier parent, nom) des polices Type 1."""
    stem = f.stem.lower()
    if (_norm(f.parent), stem) in type1_seen:
        return False
    if f.parent.name.lower() != f.suffix.lower()[1:]:
        return True
    up = _norm(f.parent.parent)
    return not ((up, stem) in type1_seen or ('^' + up, stem) in type1_seen)


def _style_rank(name: str, weight: int | None = None, italic: bool | None = None) -> tuple:
    """Rang d'un style pour une clé commune aux styles d'une famille (plus petit : plus près du droit) : droit,
    italique, gras, gras italique — gras : poids d'au moins 700 (.pfm, table OS/2), sinon « Bold » dans le nom (poids
    700 supposé, sinon 400 : même écart qu'un poids lu) ; italique : pente, ou « Italic » / « Oblique » dans le nom ; à
    égalité, l'écart du poids à 400."""
    import re
    words = set(re.split(r'[\s\-_,]+', re.sub(r'(italic|oblique)', r' \1', (name or '').lower())))
    if weight is None:
        weight = 700 if words & {'bold', 'black', 'heavy', 'gras'} else 400
    slant = bool(italic) or bool(words & {'italic', 'oblique', 'italique'})
    return 2 * (weight >= 700) + slant, abs(weight - 400)


def _claim(out: dict, weak: dict, k: str, val: tuple, strong: bool, system: bool, rank: tuple = (0, 0)) -> None:
    """La clé `k` pour ce fichier (`val`). Un nom propre (`strong` : nom affiché, nom complet d'une TrueType,
    famille de son style droit, nom déclaré à Windows — même celui d'un style gras : les textes s'y réfèrent) prend
    une place libre ou celle d'un alias d'un autre fichier ; entre noms propres, le premier reste. Un alias, un nom de
    fichier ou la famille d'un style non droit (faible ; `weak` : clé → `rank`, `_style_rank`) prend une place libre
    ou celle d'un alias de rang moins bon : la famille commune aux styles va au plus proche du droit, quel que soit
    l'ordre du parcours. Clés du système (`system` : une police d'un dossier du système que les autres logiciels
    lisent) : celles de ses noms propres, et de ses alias tant qu'un alias tient la place (le sien, ou celui d'un
    autre dossier qui l'a battu : TypeEdit la trouve) — retirées si un nom propre d'un autre fichier la reprend."""
    if strong:
        if k not in out or k in weak:
            if k in weak:
                del weak[k]
                SYSTEM_KEYS.discard(k)
            out[k] = val
        if system:
            SYSTEM_KEYS.add(k)
        return
    if k not in out or (k in weak and rank < weak[k]):
        out[k] = val
        weak[k] = rank
    if system and k in weak:
        SYSTEM_KEYS.add(k)


def _scan_named(f: pathlib.Path, fmt, system: bool, diag: bool, given: list, out: dict, weak=None) -> None:
    """Une police d'un format (plugin, Type 1, .fon à traits) ou SVG : ses clés (nom affiché, alias, noms déclarés
    à Windows, nom du fichier) et son nom affiché — celui que Windows lui donne s'il la déclare. Son nom et ceux de
    Windows l'emportent sur les alias et le nom de fichier d'un autre fichier (`weak` : ces clés-là, et leur rang) :
    la famille commune aux quatre styles va au style le plus proche du droit (`_style_rank` : poids et pente du .pfm
    d'une Type 1, sinon son nom). Un fichier d'un format du cœur qui n'est pas une police (.fon bitmap) ou illisible :
    au diagnostic."""
    from . import svgfonts, type1
    aka: list = []
    try:
        name = fmt.font_name(f) if fmt is not None else svgfonts.font_name(f)
        if fmt is not None and fmt.aliases is not None and name:
            aka = list(fmt.aliases(f))
    except Exception as ex:                              # noqa: BLE001 — lecteur d'un plugin en défaut : le nom du
        if fmt is not None and fmt.named_only:           # fichier ; format du cœur : fichier abîmé, au diagnostic
            if diag:
                UNREAD.append([str(f), 'abime', str(ex)[:200]])
            return
        name = None
    if fmt is None and not name:                         # SVG : un dessin, pas une police
        return
    if fmt is not None and fmt.named_only and not name:  # .fon bitmap : pas une police à graver
        if diag:
            why = fmt.why(f) if fmt.why is not None else 'abime'
            UNREAD.append([str(f), why, f.suffix.lower() if why == 'inconnu' else ''])
        return
    shown = (given[0] if given else None) or name
    weak = {} if weak is None else weak
    strong = {k for k in (_key(n) for n in (shown or '', name or '', *given)) if k}
    keys = strong | {k for k in (_key(n) for n in (*aka, f.stem.strip())) if k}
    installed = system and fmt is not None and fmt.installable   # Windows la lit : installée pour les autres logiciels
    st = type1.style(f) if fmt is not None and f.suffix.lower() in type1.EXTENSIONS else None
    rank = _style_rank(name or '', *st) if st else _style_rank(name or '')
    for k in sorted(keys):
        _claim(out, weak, k, (str(f), 0), k in strong, installed, rank)
    if shown:
        (SVG_FONTS if fmt is None else PLUGIN_FONTS).setdefault(shown, str(f))


def _scan() -> dict[str, tuple[str, int]]:
    from . import type1
    type1.listings(True)                                 # dossiers des Type 1 listés une fois pour tout l'inventaire
    try:
        return _scan_all()
    finally:
        type1.listings(False)


def _tt_stamp(f: pathlib.Path) -> list | None:
    """[taille, date en ns] du fichier, None s'il est illisible."""
    try:
        st = os.stat(f)
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns]


def _tt_read(f: pathlib.Path, ext: str) -> dict:
    """Ce que l'inventaire lit d'une police TrueType / OpenType ou d'une collection .ttc : {'faces': [[famille, style,
    nom complet, rang du style (`_tt_rank`, s'il sert : famille d'un style non droit)] — None : table « name »
    illisible —, une par police de la collection]}, ou {'abime': message} (fichier illisible). Gardé par fichier dans
    polices.json : relu seulement si le fichier change."""
    from fontTools.ttLib import TTCollection, TTFont
    try:
        fonts = TTCollection(str(f)).fonts if ext == '.ttc' else [TTFont(str(f), lazy=True)]
    except Exception as ex:                              # noqa: BLE001
        return {'abime': str(ex)[:200]}
    faces: list = []
    for ft in fonts:
        try:
            names = ft['name']
        except Exception:
            ft.close()
            faces.append(None)
            continue
        fam = names.getDebugName(1) or ''
        sub = names.getDebugName(2) or ''
        full = names.getDebugName(4) or ''
        upright = sub.lower() in ('regular', 'normal', 'standard', 'roman', '')
        faces.append([fam, sub, full, list(_tt_rank(ft, sub)) if fam and not upright else None])
        ft.close()
    return {'faces': faces}


def _faces_ok(faces) -> bool:
    """Les faces d'un fichier lues dans polices.json ont la forme de `_tt_read` (sinon : relu) ; le rang : deux
    entiers (une entrée retouchée à la main, ["x", null], ferait échouer `_claim` à chaque inventaire)."""
    def rank_ok(r):
        return r is None or (isinstance(r, list) and len(r) == 2
                             and all(isinstance(x, int) and not isinstance(x, bool) for x in r))
    return isinstance(faces, list) and all(
        f is None or (isinstance(f, list) and len(f) == 4 and all(isinstance(x, str) for x in f[:3])
                      and rank_ok(f[3])) for f in faces)


def _tt_known(nf: str, f: pathlib.Path, ext: str) -> dict:
    """`_tt_read` du fichier, repris du dernier inventaire (`_TT_PREV`) s'il n'a changé ni de taille ni de date ;
    noté pour le prochain (`_TT_FILES`). Un fichier illisible n'est pas noté : relu à chaque inventaire, comme avant
    (tenu un instant par un autre programme)."""
    stamp = _tt_stamp(f)
    old = _TT_PREV.get(nf)
    if stamp is not None and isinstance(old, list) and len(old) == 3 and old[:2] == stamp \
            and isinstance(old[2], dict) and _faces_ok(old[2].get('faces')):
        got = old[2]
    else:
        got = _tt_read(f, ext)
    if stamp is not None and 'faces' in got:
        _TT_FILES[nf] = [*stamp, got]
    return got


def _scan_all() -> dict[str, tuple[str, int]]:
    from . import fontformats, type1
    out: dict[str, tuple[str, int]] = {}
    _TT_FILES.clear()
    PLUGIN_FONTS.clear()
    SVG_FONTS.clear()
    SYSTEM_KEYS.clear()
    NAMES.clear()
    UNREAD.clear()
    exts = _font_ext()
    jobs, declared = _scan_jobs()
    done: set = set()
    type1_seen: set = set()                              # (dossier, nom) des polices Type 1 : leurs .pfm / .afm
    weak: dict = {}                                      # alias, nom de fichier, famille TrueType non droite → rang
    later = []                                           # fichiers qui ne sont pas des polices lues
    for f, system, diag in jobs:
        nf = _norm(f)
        if nf in done:
            continue
        done.add(nf)
        ext = f.suffix.lower()
        if ext not in exts:
            if diag and ext not in NOT_FONTS and f.is_file():
                later.append((f, ext))
            continue
        given = declared.get(nf, [])                     # noms que Windows lui donne
        fmt = fontformats.of(f)
        if fmt is not None or _is_svg(f):
            if ext in type1.EXTENSIONS:
                type1_seen.add((_norm(f.parent), f.stem.lower()))
                type1_seen.add(('^' + _norm(f.parent.parent), f.stem.lower()))
            _scan_named(f, fmt, system, diag, given, out, weak)
            continue
        got = _tt_known(nf, f, ext)                      # lu à l'inventaire d'avant s'il n'a pas changé
        if 'abime' in got:
            if diag:
                UNREAD.append([str(f), 'abime', str(got['abime'])])
            continue
        own: dict = {}                                   # clé → indice dans la collection
        for idx, face in enumerate(got['faces']):
            if not face:                                 # table « name » illisible
                continue
            fam, sub, full, rank = face
            upright = sub.lower() in ('regular', 'normal', 'standard', 'roman', '')
            for n in {full, fam if upright else ''}:
                if n:                                    # noms propres : avant l'alias d'une Type 1 lue avant
                    _claim(out, weak, _key(n), (str(f), idx), True, system)
                    own.setdefault(_key(n), idx)
            if fam:
                if not upright:                          # famille d'un style gras / italique : faible (face d'un .pfm)
                    _claim(out, weak, _key(fam), (str(f), idx), False, system, tuple(rank))
                own.setdefault(_key(fam), idx)
                NAMES.setdefault(_key(fam), fam)
        for n in given:                                  # le nom que Windows lui donne : les textes s'y réfèrent aussi
            k = _key(n)
            if k:
                _claim(out, weak, k, (str(f), own.get(k, 0)), True, system)
    for f, ext in later:                                 # au diagnostic
        if ext not in TYPE1_METRICS:
            UNREAD.append([str(f), 'inconnu', ext or '?'])
        elif _metrics_alone(f, type1_seen):
            UNREAD.append([str(f), 'metriques', ext])
    return out


def _tt_rank(ft, sub: str) -> tuple:
    """`_style_rank` d'une TrueType / OpenType : poids et pente de sa table OS/2, sinon son nom de style. Poids de 1 à
    9 (échelle d'avant 100-900) : × 100 ; nul ou hors échelle : le bit « gras » (5) de fsSelection, sinon le nom."""
    try:
        os2 = ft['OS/2']
        weight, sel = int(os2.usWeightClass), int(os2.fsSelection)
    except Exception:                                    # noqa: BLE001 — table absente ou abîmée : le nom
        return _style_rank(sub)
    if 1 <= weight <= 9:
        weight *= 100
    elif weight < 100:
        weight = 700 if sel & 0x20 else None
    return _style_rank(sub, weight, bool(sel & 1))


def keys_of(name: str) -> set:
    """Les clés sous lesquelles l'inventaire peut connaître cette police (« Gras » → « Bold »…)."""
    k = _key(name)
    return {k, k.replace('gras', 'bold'), k.replace('italique', 'italic')}


def _quick_signature() -> list:
    """Coup d'œil aux dossiers où l'on installe des polices — ceux du système et celui des polices ajoutées — sans
    les parcourir (date et nombre d'entrées), et aux formats des plugins : pas les dossiers des réglages ni des plugins
    (un partage réseau injoignable ne fige pas la fenêtre à chaque retour)."""
    out = []
    for d in (*SYSTEM_FONT_DIRS, user_font_dir()):
        try:
            out.append([str(d), os.stat(d).st_mtime_ns, len(os.listdir(d))])
        except OSError:
            out.append([str(d), None, 0])
    from . import fontformats
    out.append(sorted(f'{e} {f.reader}' for e, f in fontformats.FORMATS.items()))
    out.append(sorted([n, p] for n, p in registry_fonts()))     # une police déclarée à Windows hors des dossiers
    return out


def rebase() -> None:
    """Les polices de maintenant comme point de départ de `rescan` : au lancement, une fois ajoutés les dossiers des
    réglages et des plugins (leurs polices ne sont pas des polices installées)."""
    global _SIG, _KNOWN, _QUICK
    fam = families()
    _SIG, _KNOWN, _QUICK = _signature(), set(fam), _quick_signature()


def rescan() -> dict | None:
    """Une police installée depuis le dernier `rescan` (ou le point de départ) : l'inventaire est refait. Rend {clé :
    nom affiché} des familles apparues (vide : des polices retirées seulement), None si rien n'a bougé. Coût sans
    changement : un coup d'œil aux dossiers où l'on installe des polices (`_quick_signature`) ; s'ils ont bougé, un
    parcours de tous les dossiers. Un dossier illisible : OSError."""
    global _SIG, _KNOWN, _QUICK
    if _SIG is None:
        families()
        _QUICK = _quick_signature()
        return None
    quick = _quick_signature()
    if quick == _QUICK and not _BACK.is_set():           # un partage de polices qui a répondu après coup : refait
        return None
    _BACK.clear()
    _QUICK = quick
    sig = _signature()
    if sig == _SIG:
        return None
    refresh()
    after = families()
    shown = {_key(n): n for n in (*PLUGIN_FONTS, *SVG_FONTS)}
    keys = {k for k in after if k not in _KNOWN}       # noms complets, noms de fichier compris : les textes s'y réfèrent
    new = {k: NAMES.get(k) or shown.get(k) for k in keys if NAMES.get(k) or shown.get(k)}
    _SIG, _KNOWN = sig, set(after)
    _HISTORY.append(keys)
    return new


def generation() -> int:
    """Nombre d'inventaires refaits par `rescan` : une liste de polices remplie avant une génération plus récente
    est à refaire."""
    return len(_HISTORY)


def added_since(gen: int) -> set:
    """Clés des familles apparues depuis la génération `gen`."""
    return set().union(*_HISTORY[max(0, gen):])


def unlisted_families(listed) -> list[str]:
    """Familles TrueType / OpenType de l'inventaire absentes de `listed` (les noms que Qt connaît) : celles des
    dossiers ajoutés, et celles installées dans le système depuis le lancement (Qt lit les polices du système à son
    lancement : les autres familles du système y sont, sous leur nom à lui)."""
    families()
    names, system = dict(NAMES), set(SYSTEM_KEYS)       # un inventaire d'un autre fil peut les refaire en même temps
    seen = {_key(n) for n in listed}
    late = added_since(0)
    return sorted((n for k, n in names.items() if k not in seen and (k not in system or k in late)), key=str.lower)


def is_available(name: str) -> bool:
    """La police existe sur le poste (sans police de remplacement)."""
    k = _key(name)
    if builtin_named(name) is not None:
        return True
    fam = families()
    return any(c in fam for c in (k, k.replace('gras', 'bold'), k.replace('italique', 'italic')))


def is_variable(name: str) -> bool:
    """Police à axes de variation (Bahnschrift…) : TypeEdit 13 ne la reconnaît pas, même installée."""
    found = find_font(name)
    if not found:
        return False
    try:
        return 'fvar' in load(*found)
    except Exception:
        return False


def installed(name: str) -> bool:
    """Police installée dans le système (un de ses dossiers de polices ; TrueType, OpenType, Type 1) : un autre
    logiciel, TypeEdit par exemple, la trouve aussi — même si VectorDrive en prend une copie d'un dossier ajouté. Non
    pour les polices intégrées de VectorDrive, les polices SVG et celles des seuls dossiers de VectorDrive (polices
    ajoutées, dossiers des réglages ou des plugins)."""
    if builtin_named(name) is not None:
        return False
    families()                                         # inventaire, et SYSTEM_KEYS, à jour
    k = _key(name)
    return any(c in SYSTEM_KEYS for c in (k, k.replace('gras', 'bold'), k.replace('italique', 'italic')))


def find_font(name: str) -> tuple[str, int] | None:
    """Fichier d'une police par son nom (tolérant : casse, espaces, « Gras »
    → « Bold »)."""
    k = _key(name)
    own = builtin_named(name)
    if own is not None:
        return own.PATH, 0
    fam = families()
    for cand in (k, k.replace('gras', 'bold'), k.replace('italique', 'italic')):
        if cand in fam:
            return fam[cand]
    for fb in FALLBACK:
        if _key(fb) in fam:
            return fam[_key(fb)]
    return None


#: fichiers de police d'un partage (15/12) : chemin → instant d'un échec (partage muet), pas réessayé avant
#: `netguard.DOWN_FOR` s (lru_cache ne garde pas les erreurs : sinon redemandé à chaque glyphe) ; `_REMOTE_OK` : lus
_REMOTE_FAILED: dict = {}
_REMOTE_OK: set = set()


def _remote_guard(path) -> None:
    """Avant d'ouvrir un fichier de police d'un partage : OSError tout de suite si son partage est noté muet ou si
    le fichier a échoué il y a moins de `DOWN_FOR` s ; sinon sa présence demandée sans gel (0,8 s au plus du fil de
    l'interface), une fois : lu, il n'est plus regardé. Un fichier du poste : rien."""
    key = str(path)
    if key in _REMOTE_OK:
        return
    from . import netguard
    if not netguard.is_remote(key):
        return
    import time
    since = _REMOTE_FAILED.get(key)
    if since is not None and time.monotonic() - since < netguard.DOWN_FOR:
        raise OSError(f'police d’un partage réseau muet : {key}')
    if netguard.is_down(key) or netguard.isfile(key, default=netguard.UNKNOWN) is not True:
        _REMOTE_FAILED[key] = time.monotonic()
        raise OSError(f'police d’un partage réseau muet : {key}')
    _REMOTE_FAILED.pop(key, None)
    _REMOTE_OK.add(key)


@functools.lru_cache(maxsize=32)
def load(path: str, index: int = 0):
    from fontTools.ttLib import TTFont
    _remote_guard(path)
    return TTFont(path, fontNumber=index)


class _Pen:
    """Stylo fontTools → segments exacts (unités de la police)."""

    def __init__(self):
        self.contours: list[Contour] = []
        self.cur: list = []
        self.start = None
        self.pos = None

    def moveTo(self, p):
        self._flush(False)
        self.start = self.pos = tuple(p)

    def lineTo(self, p):
        p = tuple(p)
        if dist(self.pos, p) > 1e-9:
            self.cur.append(Line(self.pos, p))
        self.pos = p

    def curveTo(self, *pts):
        # plusieurs contrôles cubiques successifs (rare) : découpage implicite
        pts = [tuple(p) for p in pts]
        while len(pts) > 3:
            c1, c2 = pts[0], pts[1]
            mid = ((c2[0] + pts[2][0]) / 2, (c2[1] + pts[2][1]) / 2)
            self.cur.append(Cubic(self.pos, c1, c2, mid))
            self.pos = mid
            pts = pts[2:]
        c1, c2, p = pts
        self.cur.append(Cubic(self.pos, c1, c2, p))
        self.pos = p

    def qCurveTo(self, *pts):
        pts = [tuple(p) if p is not None else None for p in pts]
        if pts[-1] is None:                 # contour sans point sur la courbe
            pts = pts[:-1]
            first = ((pts[-1][0] + pts[0][0]) / 2, (pts[-1][1] + pts[0][1]) / 2)
            self.moveTo(first)
            pts = pts + [first]
        *ctrls, end = pts
        for i, c in enumerate(ctrls):
            if i < len(ctrls) - 1:
                n = ctrls[i + 1]
                p = ((c[0] + n[0]) / 2, (c[1] + n[1]) / 2)
            else:
                p = end
            self.cur.append(Conic(self.pos, c, p, 1.0))
            self.pos = p

    def closePath(self):
        if self.cur and dist(self.pos, self.start) > 1e-9:
            self.cur.append(Line(self.pos, self.start))
        self._flush(True)

    def endPath(self):
        self._flush(False)

    def addComponent(self, glyphName, transformation):
        raise NotImplementedError       # résolu par DecomposingPen

    def _flush(self, closed):
        if self.cur:
            self.contours.append(Contour(self.cur, closed))
        self.cur = []


@functools.lru_cache(maxsize=32)
def characters(name: str) -> tuple:
    """Caractères dessinés par une police (sa table des caractères), dans
    l'ordre des codes, sans les caractères de contrôle."""
    ff = find_font(name) if is_available(name) else None   # find_font retomberait sur Arial
    if not ff:
        return ()
    own = builtin(ff[0])
    if own is not None:
        return own.characters()
    from . import fontformats, svgfonts
    try:
        fmt = fontformats.of(ff[0])
        if fmt is not None:
            codes = fmt.characters(ff[0]) if fmt.characters is not None else ()
        elif _is_svg(ff[0]):
            codes = svgfonts.load(ff[0]).index.keys()
        else:
            codes = (load(ff[0], ff[1]).getBestCmap() or {}).keys()
    except Exception:                                  # police illisible : rien à proposer
        return ()
    return tuple(chr(c) for c in sorted(codes) if c >= 0x20 and not 0x7F <= c < 0xA0 and c <= 0x10FFFF)


@functools.lru_cache(maxsize=8)
def char_set(name: str) -> frozenset:
    return frozenset(characters(name))


@functools.lru_cache(maxsize=16384)
def glyph(path: str, index: int, char: str) -> tuple[Path, float]:
    """(contour en unités de police, avance horizontale), gardé pour la séance
    (un BAT de milliers de cotes relisait chaque chiffre dans la police) ; le
    tracé rendu est partagé : on le transforme, on ne le modifie pas."""
    own = builtin(path)
    if own is not None:
        return own.glyph(char)
    _remote_guard(path)                                  # un partage muet : sans gel, sans réessai à chaque glyphe
    from . import fontformats, svgfonts
    fmt = fontformats.of(path)
    if fmt is not None:
        return fontformats.read_glyph(fmt, path, char)
    if _is_svg(path):
        return svgfonts.glyph(path, char)
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    f = load(path, index)
    cmap = f.getBestCmap() or {}
    gname = cmap.get(ord(char))
    gs = f.getGlyphSet()
    if gname is None or gname not in gs:
        return Path(), f['hmtx'].metrics.get('.notdef', (0, 0))[0] if 'hmtx' in f else 0.0
    rec = DecomposingRecordingPen(gs)
    gs[gname].draw(rec)
    pen = _Pen()
    for op, args in rec.value:
        getattr(pen, op)(*args)
    pen._flush(False)
    return Path(pen.contours), float(gs[gname].width)


@functools.lru_cache(maxsize=64)
def metrics(path: str, index: int = 0) -> dict:
    """Métriques utiles. La hauteur de capitales est **mesurée** sur le
    « H » (la valeur déclarée par la police peut différer d'une unité) ;
    à défaut, valeur déclarée, puis 70 % de l'ascendante. Polices
    lues par un plugin, polices SVG : leurs propres mesures."""
    own = builtin(path)
    if own is not None:
        return own.metrics()
    _remote_guard(path)                                  # un partage muet : sans gel (15/12)
    from . import fontformats, svgfonts
    fmt = fontformats.of(path)
    if fmt is not None:
        return fontformats.read_metrics(fmt, path)
    if _is_svg(path):
        return svgfonts.metrics(path)
    f = load(path, index)
    hh = f['hhea']
    os2 = f['OS/2'] if 'OS/2' in f else None
    cap = 0.0
    g, _adv = glyph(path, index, 'H')
    if g:
        bb = g.bbox()
        cap = bb[3]
    if cap <= 0:
        cap = float(getattr(os2, 'sCapHeight', 0) or hh.ascent * 0.7)
    return {'upem': float(f['head'].unitsPerEm), 'ascent': float(hh.ascent),
            'descent': float(-hh.descent), 'cap': cap}


# --- crénage --------------------------------------------------------------------

_KERN_CACHE: dict = {}


def _gpos_kern_subtables(f) -> list:
    """Sous-tables de paires (GPOS, type 2, extensions comprises) des
    recherches de la fonction « kern », prêtes à interroger."""
    if 'GPOS' not in f:
        return []
    g = f['GPOS'].table
    if not g.FeatureList or not g.LookupList:
        return []
    idx = sorted({i for fr in g.FeatureList.FeatureRecord if fr.FeatureTag == 'kern'
                  for i in fr.Feature.LookupListIndex})
    out = []
    for li in idx:
        lk = g.LookupList.Lookup[li]
        for st in lk.SubTable:
            typ = lk.LookupType
            if typ == 9:
                typ, st = st.ExtensionLookupType, st.ExtSubTable
            if typ != 2:
                continue
            cov = list(st.Coverage.glyphs) if st.Coverage else []
            if st.Format == 1:
                m = {}
                for first, ps in zip(cov, st.PairSet):
                    m[first] = {r.SecondGlyph: getattr(r.Value1, 'XAdvance', 0) or 0
                                for r in ps.PairValueRecord if r.Value1 is not None}
                out.append(('pair', m))
            elif st.Format == 2:
                cd1 = st.ClassDef1.classDefs if st.ClassDef1 else {}
                cd2 = st.ClassDef2.classDefs if st.ClassDef2 else {}
                mat = [[getattr(c2.Value1, 'XAdvance', 0) or 0 if c2.Value1 is not None else 0
                        for c2 in c1.Class2Record] for c1 in st.Class1Record]
                out.append(('class', (set(cov), cd1, cd2, mat)))
    return out


def svg_families() -> list[str]:
    """Noms des polices SVG trouvées, triés."""
    families()
    return sorted(SVG_FONTS, key=str.lower)


def refresh() -> None:
    """Une police vient d'être ajoutée : refaire l'inventaire."""
    families.cache_clear()
    characters.cache_clear()
    char_set.cache_clear()


def font_changed() -> None:
    """Une police vient d'être réécrite : oublier tout ce qu'on en a gardé, jusqu'à l'inventaire sur le disque :
    son nom a pu changer sans que la signature des dossiers bouge."""
    from . import fontformats, svgfonts
    _CHANGES[0] += 1                                     # avant d'effacer polices.json : un inventaire en cours
    _drop_cache(cache_file())                            # tenu par un autre programme : vidé ou non relu
    refresh()
    glyph.cache_clear()
    metrics.cache_clear()
    _KERN_CACHE.clear()
    for fmt in fontformats.registered():
        if fmt.clear is not None:
            fmt.clear()
    svgfonts.glyph.cache_clear()
    svgfonts.load.cache_clear()


def plugin_families() -> list[str]:
    """Noms des polices lues par les plugins (`fontformats`), triés."""
    families()
    return sorted(PLUGIN_FONTS, key=str.lower)


def group_of(name: str) -> str:
    """Le filtre de la liste des polices (« TypeEdit ») d'une famille TrueType / OpenType rangée dans un dossier d'un
    format de plugin qui a le sien (les TrueType livrées avec TypeEdit et LaserType), sinon ''. Une famille installée
    dans le système reste une police du système ; une police lue par un plugin a déjà son filtre."""
    from . import fontformats
    fam = families()
    k = _key(name)
    if k in SYSTEM_KEYS or k not in fam:
        return ''
    f = fam[k][0]
    if fontformats.of(f) is not None or _is_svg(f):
        return ''
    return fontformats.group_of_file(f)


def kerning(path: str, index: int = 0):
    """Fonction (glyphe gauche, glyphe droit) → crénage en unités de la
    police : GPOS (fonction « kern ») si la police en a, sinon la table
    « kern » classique — comme les moteurs de rendu."""
    key = (path, index)
    fn = _KERN_CACHE.get(key)
    if fn is not None:
        return fn
    f = load(path, index)
    fn = _native_kerning(f)
    if fn is not None:
        _KERN_CACHE[key] = fn
        return fn
    _KERN_CACHE[key] = fn = _python_kerning(f)
    return fn


def _native_kerning(f):
    """`kerning` d'une police qui a des paires dans sa table GPOS, lues dans les octets par le moteur natif : décoder
    toute la table en Python bloquait jusqu'à une seconde au premier texte de la police (30/12). None : au code Python."""
    try:
        from .. import vdpathops as native       # type: ignore[attr-defined]
    except ImportError:                          # pragma: no cover
        return None
    if getattr(native, 'POLICE_API', 0) != 1 or 'GPOS' not in f or f.isLoaded('GPOS'):
        return None
    try:
        table = f.getTableData('GPOS')
        subs = native.gpos_kern(table)
    except Exception:                                    # noqa: BLE001 — table inhabituelle ou abîmée
        return None
    if not subs:                                         # rien pour « kern » : la table « kern » classique
        return _python_kerning(f, gpos=False)
    cache: dict = {}
    slow: list = []

    def fn(a: str, b: str) -> float:
        k = (a, b)
        v = cache.get(k)
        if v is None:
            if not slow:
                try:
                    v = native.gpos_pair(table, subs, f.getGlyphID(a), f.getGlyphID(b))
                except Exception:                        # noqa: BLE001 — la suite au code Python
                    slow.append(_python_kerning(f))
            if v is None:
                v = slow[0](a, b)
            cache[k] = v
        return v
    return fn


def _python_kerning(f, gpos: bool = True):
    """`kerning`, la table GPOS décodée par fontTools, ou la table « kern »."""
    subs = _gpos_kern_subtables(f) if gpos else []
    cache: dict = {}
    if subs:
        def fn(a: str, b: str) -> float:
            k = (a, b)
            if k in cache:
                return cache[k]
            v = 0.0
            for kind, data in subs:
                if kind == 'pair':
                    d = data.get(a)
                    if d is not None and b in d:
                        v = float(d[b])
                        break
                else:
                    cov, cd1, cd2, mat = data
                    if a in cov:
                        c1, c2 = cd1.get(a, 0), cd2.get(b, 0)
                        if c1 < len(mat) and c2 < len(mat[c1]):
                            v = float(mat[c1][c2])
                        break
            cache[k] = v
            return v
    elif 'kern' in f:
        tables = [getattr(t, 'kernTable', {}) for t in f['kern'].kernTables]

        def fn(a: str, b: str) -> float:
            for t in tables:
                v = t.get((a, b))
                if v:
                    return float(v)
            return 0.0
    else:
        def fn(a: str, b: str) -> float:
            return 0.0
    return fn
