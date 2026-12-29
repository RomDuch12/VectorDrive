"""Mise en page des panneaux gardée d'une version à l'autre (demande du 16/12 : « Conserver mise en page panels lors de
la màj »).

La disposition des panneaux est dans deux endroits : les réglages (`panneaux_colonnes/` : la colonne de chacun, l'ordre
des onglets, les groupes…) et la session silencieuse (`session.json`, clés `state` et `geometry` : ce que Qt rend par
`saveState` — panneaux montrés, onglet devant, largeurs, hauteurs, panneaux détachés). Une mise à jour de l'édition
portable copie les réglages dans la nouvelle version, jamais la session : les panneaux montrés, les largeurs, l'onglet
devant et les panneaux détachés étaient perdus. L'ancienne version les écrit pourtant dans le passage de ses onglets
(`donnees/session_maj/…/session.json`) : ils y sont repris.

`at_start`, appelé par `VectorDrive.py` avant toute fenêtre, donc avant la première écriture de la nouvelle version :
- choisit la disposition à remettre : celle que l'utilisateur a demandé de reprendre, sinon celle passée par une mise à
  jour (plus récente que la session d'ici), sinon la session, sinon la copie faite par cette version (un arrêt brutal
  entre le premier lancement et la première session écrite) ;
- garde une copie de la disposition d'avant quand la version change (`donnees/mises_en_page`, les `KEEP` dernières).
  Les sessions disent la version qui les a écrites (`app`) ; une version d'avant ignore cette clé et lit tout le reste.

Le clic droit d'un panneau, « Tous les panneaux › Mise en page des panneaux › », reprend une de ces copies, celle d'une
version portable posée à côté, ou la disposition d'office — au prochain lancement : les colonnes, les groupes et le
ruban se bâtissent avec la fenêtre.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import pathlib
import re
import struct

from ..i18n import tr

FORMAT = 1
#: dans le dossier des données : repris d'office par une mise à jour (`app_update.carry_settings` copie `donnees`)
DIR = 'mises_en_page'
#: copies gardées de chaque nature : avant une version, avant une reprise, illisibles
KEEP = 3
#: la version qui a lancé ces réglages en dernier ; la copie à reprendre au prochain lancement ; le dernier passage de
#: mise à jour dont la disposition a été remise
VERSION_KEY, RESUME_KEY, PASSED_KEY = 'mise_en_page/version', 'mise_en_page/a_reprendre', 'mise_en_page/passage'
#: la dernière version qui a tourné avec ces réglages (écrite à chaque lancement, par toutes les versions)
PANELS_KEY = 'mise_en_page/panneaux'                    # les panneaux présents à la dernière session (`note_panels`)
RAN_KEY = 'nouveautes/vu'
#: à reprendre : la disposition d'office
OFFICE = 'office'
#: les réglages d'une mise en page : panneaux et colonnes, fenêtres des panneaux, ruban et favoris
PANELS = ('panneaux_colonnes/', 'panneaux/', 'fenetres/')
PREFIXES = PANELS + ('ruban/',)
KEYS = ('vue/panneau_fao', 'vue/ruban_reduit', 'vue/disposition', 'fao/partage_panneau2')
#: ce lancement : {'index': la disposition à remettre, 'say': ce qu'il faut dire}
START: dict = {}


def folder() -> pathlib.Path:
    from ..portable import data_dir
    return data_dir() / DIR


# --- les réglages d'une mise en page --------------------------------------------------------------------------------
def _pack(v):
    """Une valeur de réglage pour le JSON ; None : pas gardée."""
    from PySide6.QtCore import QByteArray
    if isinstance(v, (QByteArray, bytes, bytearray)):
        return {'octets': base64.b64encode(bytes(v)).decode('ascii')}
    if isinstance(v, (str, bool, int, float)):
        return v
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else None


def _unpack(v):
    from PySide6.QtCore import QByteArray
    return QByteArray(base64.b64decode(v['octets'])) if isinstance(v, dict) else v


def _mine(key: str, prefixes=PREFIXES, keys=KEYS) -> bool:
    return key.startswith(prefixes) or key in keys


def settings_of(settings) -> dict:
    """{clé : valeur} des réglages de mise en page de `settings`."""
    out = {k: _pack(settings.value(k)) for k in settings.allKeys() if _mine(k)}
    return {k: v for k, v in out.items() if v is not None}


def _put_settings(settings, values: dict, prefixes=PREFIXES, keys=KEYS) -> None:
    for k in settings.allKeys():
        if _mine(k, prefixes, keys) and k not in values:
            settings.remove(k)
    for k, v in values.items():
        if _mine(k, prefixes, keys):
            settings.setValue(k, _unpack(v))


# --- les copies ---------------------------------------------------------------------------------------------------
def _write(name: str, data) -> pathlib.Path:
    """Écrit d'un coup (fichier à part, puis renommé) : `data`, un dict en JSON, ou des octets tels quels."""
    d = folder()
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    part = d / (name + '.tmp')
    raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, indent=1).encode('utf-8')
    part.write_bytes(raw)
    os.replace(part, f)
    return f


def _prune(kind: str) -> None:
    """Les `KEEP` copies les plus récentes de la nature `kind` (leur nom commence par leur date)."""
    for f in sorted(folder().glob(f'*_{kind}.json'))[:-KEEP]:
        f.unlink(missing_ok=True)


def keep(settings, index: dict, kind: str = 'version', version: str = '', before: str = '', values=None) -> str:
    """Copie de la disposition (`index` : son `state` et sa `geometry` ; `values` : ses réglages, d'office ceux de
    `settings`) ; rend le nom du fichier (celui d'une copie identique déjà gardée), '' s'il n'y a rien à garder."""
    values = settings_of(settings) if values is None else values
    state = str(index.get('state') or '')
    if not state and not any(k.startswith('panneaux_colonnes/') for k in values):
        return ''                                        # poste neuf : rien de disposé
    data = {'format': FORMAT, 'nature': kind, 'version': version, 'avant': before,
            'date': dt.datetime.now().isoformat(timespec='seconds'), 'saved': str(index.get('saved') or ''),
            'state': state, 'geometry': str(index.get('geometry') or ''), 'reglages': values}
    for c in copies():                                   # déjà gardée telle quelle : pas de doublon
        if c['nature'] == kind and c['avant'] == before and c['state'] == state and c['reglages'] == values:
            return c['fichier']
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    name = _write(f'{stamp}_{kind}.json', data).name
    _prune(kind)
    return name


def read(name: str) -> dict | None:
    """La copie `name` du dossier des mises en page, ou None : absente, illisible, d'un format à venir."""
    f = folder() / pathlib.Path(str(name)).name
    try:
        data = json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get('format') != FORMAT or not isinstance(data.get('reglages'), dict) \
            or not isinstance(data.get('state'), str):
        return None
    out = {k: str(data.get(k) or '') for k in ('nature', 'version', 'avant', 'date', 'saved', 'state', 'geometry')}
    return {**out, 'reglages': data['reglages'], 'fichier': f.name}


def copies() -> list:
    """Les copies lisibles, la plus récente d'abord."""
    try:
        names = sorted((f.name for f in folder().glob('*.json')), reverse=True)
    except OSError:
        return []
    return [c for c in map(read, names) if c is not None]


def _version_of(app, index: dict) -> str:
    """La version d'une autre version portable : sa marque, sinon la session qu'elle a écrite, sinon son dossier."""
    from .. import app_update as AU
    info = AU.read_mark(pathlib.Path(app).parent) or AU.read_mark(app) or {}
    m = re.search(AU.VERSION_RE, AU.version_label(app))
    return str(info.get('version') or index.get('app') or (m.group(0) if m else ''))


def _edition_of(app) -> str:
    from .. import app_update as AU
    return (AU.current_edition(app) or '').lower()


def _apps_next_to(here) -> list:
    """Les dossiers d'application des versions portables posées à côté de `here` (comme `portable._neighbors`), en
    Python seul : ce parcours tourne dans un fil de travail, où aucun objet Qt (QSettings…) n'est jamais créé."""
    from .. import app_update as AU
    here = pathlib.Path(here)
    box = here.parent

    def same(p) -> bool:
        try:
            return os.path.samefile(p, here) or os.path.samefile(p, box)
        except OSError:
            return False
    try:
        near = [d for d in box.parent.iterdir() if d.is_dir() and not same(d)]
    except OSError:
        return []
    found = []
    for d in near:
        for cand in (d / 'VectorDrive', d):
            try:
                ok = (cand / 'VectorDrive.exe').is_file() and AU.settings_state(cand / AU.INI) and not same(cand)
            except OSError:
                ok = False
            if ok:
                found.append(cand)
                break
    return found


def _scan(here, version: str, edition: str, session_version: int) -> list:
    """Les versions portables d'avant de la même édition, posées à côté de `here`, qui ont gardé une disposition : la
    plus récente d'abord. Lit des dossiers voisins (peut-être sur un partage) : jamais dans le fil de l'interface ;
    Python seul (fichiers, JSON). Leurs réglages sont lus au clic (`ask_neighbor`)."""
    from .. import app_update as AU
    from ..update import parse_version
    out = []
    for app in _apps_next_to(here):
        try:
            index = AU.read_handover(pathlib.Path(app) / AU.DATA / AU.SESSION_SUB, session_version) or {}
            if not index.get('state') or _edition_of(app) != edition:
                continue
            v = _version_of(app, index)
            if not v or parse_version(v) >= parse_version(version):
                continue                                 # inconnue, plus récente ou celle-ci : jamais proposée
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        out.append({'version': v, 'app': app, 'index': index})
    return sorted(out, key=lambda n: parse_version(n['version']), reverse=True)


#: les versions posées à côté : cherchées une fois par lancement, dans un fil de travail ({'fil', 'debut', 'liste'})
NEAR: dict = {}
#: secondes : au-delà, le menu cesse d'attendre (un partage qui ne répond pas)
NEAR_WAIT = 8.0


def _search() -> None:
    """Lance la recherche des versions posées à côté, une fois."""
    import threading
    import time
    from .. import __version__, portable
    if 'debut' in NEAR:
        return
    NEAR['debut'] = time.monotonic()
    here = portable.app_dir() if portable.is_portable() else None
    if here is None:
        NEAR['liste'] = []
        return
    from . import session                                # importé ici, dans le fil de l'interface
    edition, session_version = _edition_of(here), session.VERSION

    def work():
        try:
            got = _scan(here, __version__, edition, session_version)
        except Exception:                                # noqa: BLE001 (un dossier voisin qui ne se lit pas)
            got = []
        if NEAR.get('fil') is threading.current_thread():   # pas une recherche abandonnée (`forget`)
            NEAR['liste'] = got
    NEAR['fil'] = threading.Thread(target=work, name='mises_en_page_voisines', daemon=True)
    NEAR['fil'].start()


def neighbors(wait: float = 0.0) -> list | None:
    """Les versions d'avant posées à côté (`_scan`), None si la recherche n'a pas fini ; `wait` : secondes d'attente."""
    _search()
    if NEAR.get('liste') is None and wait > 0 and NEAR.get('fil') is not None:
        NEAR['fil'].join(wait)
    return NEAR.get('liste')


def forget() -> None:
    """Les versions posées à côté seront cherchées de nouveau (essais ; une recherche en cours est abandonnée)."""
    NEAR.clear()


def _late() -> bool:
    import time
    return NEAR.get('liste') is None and time.monotonic() - NEAR.get('debut', 0.0) > NEAR_WAIT


def _session_of(app) -> dict | None:
    """L'index de session d'une autre version portable, seulement lu."""
    from .. import app_update as AU
    from . import session
    return AU.read_handover(pathlib.Path(app) / AU.DATA / AU.SESSION_SUB, session.VERSION)


# --- au lancement --------------------------------------------------------------------------------------------------
def _passed(settings, app) -> tuple:
    """(disposition, nom du passage) de la dernière mise à jour passée à cette version, pas encore remise ; ou celle
    de l'ancienne version reprise à ce lancement sans onglet à rouvrir ; (None, '')."""
    from .. import app_update as AU
    from .. import portable
    from . import session
    if app is None or not any(not k.startswith('portable/') for k in settings.allKeys()):
        return None, ''                                  # non portable, ou « Reprendre ses réglages » décoché
    for f in reversed(AU.pending_handovers(AU.handover_root(app))):
        if f.name <= str(settings.value(PASSED_KEY, '') or ''):
            break
        index = AU.read_handover(f, session.VERSION)
        if index and index.get('state'):
            return index, f.name
    last = portable.LAST
    if last is not None:
        index = _session_of(last.folder)
        if index and index.get('state'):
            return index, ''
    return None, ''


def at_start(settings) -> dict:
    """Voir l'en-tête du module. Jamais un lancement empêché : une erreur est dite, la session sert comme avant."""
    START.clear()
    try:
        _at_start(settings)
    except OSError as ex:
        START['say'] = tr('Mise en page des panneaux : copie de secours impossible ({0})').format(ex)
    except Exception as ex:                              # noqa: BLE001
        START['say'] = tr('Mise en page des panneaux : relecture impossible ({0}) ; la session sert comme '
                          'avant.').format(ex)
    return START


def _at_start(settings) -> None:
    from .. import __version__, portable
    from . import session
    here = session.default_dir()
    own = session.load_index(here) or {}
    if not own and (here / session.INDEX).exists():
        _aside((here / session.INDEX).read_bytes())
    got, name = _passed(settings, portable.app_dir() if portable.is_portable() else None)
    if got and own.get('state') and str(own.get('saved') or '') > str(got.get('saved') or ''):
        got, name = None, ''                             # un vieux passage resté là : la session d'ici est plus récente
    index = got or own
    seen, wrote = str(settings.value(VERSION_KEY, '') or ''), str(index.get('app') or '')
    if seen != __version__ or (index.get('state') and wrote != __version__):
        # la version qui a écrit cette disposition : la session le dit (`app`) ; une version d'avant ne l'écrit pas,
        # mais chacune note la dernière qui a tourné (`nouveautes/vu`), une version revenue en arrière comprise
        ran = str(settings.value(RAN_KEY, '') or '')
        origin = next((v for v in (wrote, ran, seen) if v and v != __version__), '')
        keep(settings, index, version=origin, before=__version__)
    settings.setValue(VERSION_KEY, __version__)
    if name:
        settings.setValue(PASSED_KEY, name)
    if got:
        START['index'] = got
    elif not own.get('state'):                           # arrêt brutal avant la première session de cette version
        START['index'] = next((c for c in copies() if c['nature'] == 'version' and c['avant'] == __version__
                               and c['state']), None)
    want = str(settings.value(RESUME_KEY, '') or '')
    if want:
        settings.remove(RESUME_KEY)
        _resume(settings, want, START.get('index') or index)
    settings.sync()


def _resume(settings, want: str, now: dict) -> None:
    """La mise en page demandée au lancement d'avant, celle de maintenant gardée à part."""
    from .. import __version__
    copy = read(want) if want != OFFICE else {'state': '', 'geometry': '', 'reglages': {}}
    if copy is None:
        START['say'] = tr('La mise en page à reprendre est illisible : celle de maintenant est gardée.')
        return
    keep(settings, now, kind='reprise', version=__version__)
    if want == OFFICE:
        _put_settings(settings, {}, PANELS, ())
        START['say'] = tr('Disposition d’office des panneaux remise ; celle d’avant est gardée : clic droit sur un '
                          'panneau › Tous les panneaux › Mise en page des panneaux.')
    else:
        _put_settings(settings, copy['reglages'])
        START['say'] = tr('Mise en page reprise : {0}').format(label(copy))
    START['index'] = {'state': copy['state'], 'geometry': copy['geometry'] or str(now.get('geometry') or '')}


def _aside(raw: bytes) -> None:
    """Une disposition illisible : gardée de côté telle quelle, et dit."""
    f = _write(dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '_illisible.json', bytes(raw))
    _prune('illisible')
    START['say'] = tr('La mise en page des panneaux n’a pas pu être relue : disposition d’office. L’ancienne est '
                      'gardée dans {0}.').format(f)


def index_for(win, where) -> dict | None:
    """La disposition à remettre dans la fenêtre : celle choisie par `at_start` (une fois), sinon la session."""
    from . import session
    got = START.pop('index', None)
    return got if got is not None else session.load_index(where)


def note_panels(win) -> None:
    """Les panneaux présents quand la session est relevée (`restored`) : dans les réglages, la session garde sa forme,
    lue par les versions d'avant."""
    from PySide6.QtWidgets import QDockWidget
    text = '|'.join(sorted(d.objectName() for d in win.findChildren(QDockWidget)))
    if str(win.settings.value(PANELS_KEY, '') or '') != text:
        win.settings.setValue(PANELS_KEY, text)


def restored(win, index: dict, ok: bool) -> None:
    """Qt a remis la disposition (`ok`) ou l'a refusée : gardée de côté. Remise : les panneaux qu'elle ne connaît pas
    (un panneau neuf, un plugin de plus) sont notés ; les colonnes leur donnent leur onglet (`Columns._newcomers`). De
    même un panneau absent à l'enregistrement (son plugin retiré, puis remis) : Qt garde son nom, mais depuis PySide6
    6.11 le remet seul, hors de ses onglets."""
    from PySide6.QtWidgets import QDockWidget
    if not ok:
        try:
            _aside(json.dumps(index, ensure_ascii=False).encode('utf-8'))
        except OSError:
            pass
        return
    raw = base64.b64decode(index['state'])
    there = [n for n in str(win.settings.value(PANELS_KEY, '') or '').split('|') if n]   # (vide : jamais noté)
    win._panels_unknown = [n for n in (d.objectName() for d in win.findChildren(QDockWidget))
                           if not knows(raw, n) or there and n not in there]


def knows(state: bytes, name: str) -> bool:
    """Le panneau `name` est-il dans la disposition `state` de Qt (les noms y sont écrits comme par QDataStream : leur
    longueur en octets, puis UTF-16) ?"""
    text = name.encode('utf-16-be')
    return struct.pack('>I', len(text)) + text in state


def tell(win) -> None:
    """Dans la barre d'état, la session rouverte : ce que `at_start` ou la remise de la disposition a à dire."""
    text = START.pop('say', '')
    if text:
        win._after_reopening(lambda: win.statusBar().showMessage(text, 30000))


# --- « Mise en page des panneaux › » (clic droit d'un panneau) ---------------------------------------------------
def label(copy: dict) -> str:
    """Le nom d'une copie : « Version 1.235.0, avant la 1.236.0 (16/12/2026 19:30) »."""
    try:
        when = dt.datetime.fromisoformat(copy['saved'] or copy['date']).strftime('%d/%m/%Y %H:%M')
    except ValueError:
        when = '?'
    if copy['nature'] == 'reprise':
        return tr('Avant la dernière reprise ({0})').format(when)
    if copy['nature'] == 'ancienne':
        return f'{copy["version"]} ({when})'
    if copy['version']:
        return tr('Version {0}, avant la {1} ({2})').format(copy['version'], copy['avant'], when)
    return tr('Avant la version {0} ({1})').format(copy['avant'], when)


def ask_resume(win, want: str, params=None) -> bool:
    """`want` (une copie, ou `OFFICE`) à reprendre au prochain lancement, une fois confirmé (`params` : la réponse,
    essais) ; déjà demandé : la demande est retirée. Rend vrai si la reprise est demandée."""
    from PySide6.QtWidgets import QMessageBox
    st = win.settings
    if str(st.value(RESUME_KEY, '') or '') == want:
        st.remove(RESUME_KEY)
        win.statusBar().showMessage(tr('La mise en page ne changera pas au prochain lancement.'), 8000)
        return False
    if params is None:
        box = QMessageBox(QMessageBox.Icon.Question, tr('Mise en page des panneaux'),
                          tr('Remettre cette mise en page au prochain lancement de VectorDrive ?'), parent=win)
        box.setInformativeText(tr('Colonnes, onglets, groupes, panneaux détachés, ruban et favoris. La mise en page de '
                                  'maintenant est gardée.') if want != OFFICE else
                               tr('Colonnes, onglets, groupes et panneaux détachés. La mise en page de maintenant est '
                                  'gardée ; le ruban et les favoris ne changent pas.'))
        yes = box.addButton(tr('Au prochain lancement'), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        params = box.clickedButton() is yes
    if not params:
        return False
    st.setValue(RESUME_KEY, want)
    win.statusBar().showMessage(tr('Mise en page choisie : fermer puis rouvrir VectorDrive pour la voir.'), 15000)
    return True


def ask_neighbor(win, near: dict, params=None) -> bool:
    """La mise en page d'une version portable posée à côté (`neighbors` : sa session déjà lue par le fil de travail) :
    ses réglages lus ici, au clic (un seul fichier, des QSettings : le fil de l'interface), copiée, puis
    `ask_resume`."""
    from .. import app_update as AU
    values, _failed = AU.read_settings(pathlib.Path(near['app']) / AU.INI)
    packed = {k: _pack(x) for k, x in values.items() if _mine(k)}
    name = tr('Version {0}').format(near['version'])
    got = keep(win.settings, near['index'], kind='ancienne', version=name,
               values={k: x for k, x in packed.items() if x is not None})
    return bool(got) and ask_resume(win, got, params)


def _again(m, win) -> None:
    """Le menu ouvert pendant la recherche : rempli de nouveau dès qu'elle a fini (ou cessé d'attendre)."""
    from PySide6.QtCore import QTimer
    try:
        if not m.isVisible():
            return
    except RuntimeError:                                 # le menu n'est plus
        return
    if NEAR.get('liste') is not None or _late():
        fill_menu(m, win)
    else:
        QTimer.singleShot(200, lambda: _again(m, win))


def fill_menu(m, win) -> None:
    """Les entrées de « Mise en page des panneaux › » : d'office, les copies gardées, les versions posées à côté (lues
    une fois, hors du fil de l'interface : « Recherche des versions… » en attendant)."""
    from PySide6.QtCore import QTimer
    m.clear()
    asked = str(win.settings.value(RESUME_KEY, '') or '')

    def add(text: str, key: str, fn):
        a = m.addAction(text)
        a.setObjectName(key)
        a.setCheckable(True)
        a.setChecked(bool(asked) and key == asked)
        a.triggered.connect(lambda _=False: fn())
    add(tr('Disposition d’office'), OFFICE, lambda: ask_resume(win, OFFICE))
    kept = copies()
    if kept:
        m.addSection(tr('Mises en page gardées'))
    for c in kept:
        add(label(c), c['fichier'], lambda n=c['fichier']: ask_resume(win, n))
    near = neighbors()
    if near is None:
        m.addSection(tr('Versions posées à côté'))
        late = _late()
        a = m.addAction(tr('Pas de réponse du dossier des versions') if late else tr('Recherche des versions…'))
        a.setObjectName('recherche')
        a.setEnabled(False)
        if not late:
            QTimer.singleShot(200, lambda: _again(m, win))
        return
    if near:
        m.addSection(tr('Versions posées à côté'))
    for n in near:
        add(tr('Version {0}').format(n['version']), f'version:{n["version"]}', lambda x=n: ask_neighbor(win, x))


def add_menu(menu, win) -> None:
    """Le sous-menu « Mise en page des panneaux » ; rempli à l'ouverture (les autres versions lues alors)."""
    from PySide6.QtWidgets import QMenu
    sub = QMenu(tr('Mise en page des panneaux'), menu)
    sub.setObjectName('mise_en_page')
    sub.aboutToShow.connect(lambda: fill_menu(sub, win))
    sub.addAction(tr('Disposition d’office')).setObjectName(OFFICE)      # jamais vide : Windows ne l'ouvrirait pas
    menu.addMenu(sub)
