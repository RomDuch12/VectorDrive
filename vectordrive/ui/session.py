"""Session silencieuse : à la fermeture (et toutes les quelques minutes),
tout l'état de travail est gardé — onglets de dessins, avec leurs
modifications non enregistrées, vue, parcours FAO, onglet courant, onglet
du ruban, place des panneaux et de la fenêtre — et rendu tel quel au
démarrage suivant, sans question. Les fichiers de l'utilisateur ne sont
jamais écrits : un dessin modifié est gardé à part (dans la session) et
revient « modifié », à enregistrer quand on le décide.

Dossier : `session/` des données de VectorDrive (`VECTORDRIVE_SESSION` :
autre dossier, pour les essais). Un verrou empêche deux fenêtres d'écrire
la même session.
"""
from __future__ import annotations

import datetime as dt
import array
import gzip
import itertools
import json
import os
import pathlib
import struct
import threading
import time
import zlib

from .. import __version__

VERSION = 1
INDEX = 'session.json'
#: seconde copie de l'index, écrite après lui : relue s'il est abîmé (coupure de courant)
COPY = INDEX + '.bak'
#: suffixe d'un dessin abîmé, mis de côté à la reprise : jamais effacé par une sauvegarde
DAMAGED = '.illisible'


def default_dir() -> pathlib.Path:
    if os.environ.get('VECTORDRIVE_SESSION'):
        return pathlib.Path(os.environ['VECTORDRIVE_SESSION'])
    from ..portable import data_dir
    return data_dir() / 'session'


# --- parcours ------------------------------------------------------------------------------
#: parcours : en-tête JSON puis colonnes binaires (natures en un octet, coordonnées
#: en float64), le tout gzip — 10 × plus petit en mémoire et 4 × plus vite écrit que
#: le JSON des mouvements (2 millions de mouvements : 133 Mo de texte, 5 s)
PATHS_MAGIC = b'VDP1'
KINDS = ('rapid', 'feed', 'plunge', 'arc_cw', 'arc_ccw')


def paths_key(tps) -> tuple:
    """Identité des parcours affichés : change à chaque recalcul (nouveaux
    objets), quand on coche, décoche ou inverse un parcours (gardés avec
    lui), pas quand on déplace un onglet."""
    return tuple((getattr(tp, 'uid', id(tp)), bool(getattr(tp, 'shown', True)), bool(getattr(tp, 'reversed', False)),
                  bool(getattr(tp, 'on', True))) for tp in tps)


def fin_spans(moves) -> list:
    """[[début, fin)] des suites de mouvements d'une passe de finition (`Move.fin`)."""
    out, start = [], None
    for i, m in enumerate(moves):
        if getattr(m, 'fin', False):
            if start is None:
                start = i
        elif start is not None:
            out.append([start, i])
            start = None
    if start is not None:
        out.append([start, len(moves)])
    return out


def rate_spans(moves) -> list:
    """[[début, fin), avance] des suites de mouvements à avance propre (`model.Rate`)."""
    from ..cam.model import Rate
    out: list = []
    for i, m in enumerate(moves):
        fin = getattr(m, 'fin', False)
        if isinstance(fin, Rate):
            if out and out[-1][1] == i and out[-1][2] == float(fin):
                out[-1][1] = i + 1
            else:
                out.append([i, i + 1, float(fin)])
    return out


def pass_marks(moves) -> list:
    """[[rang, k]] des débuts de passages laser (`cam.strategies.pass_marks`)."""
    from ..cam.strategies import pass_marks as marks
    return marks(moves)


def _entire(tp) -> tuple:
    """(mouvements, cycles, avertissements, vrai s'il était coupé ou abaissé) du parcours entier, d'avant sa reprise
    d'usinage et ses liaisons basses : relu, `apply_faced_all` les refait d'après l'opération. Garder le morceau d'une
    reprise en faisait le parcours entier à la réouverture : la pièce restait à moitié usinée."""
    from ..cam import restart
    from ..cam.strategies import LOW_NOTES
    while True:                                          # (lu d'un fil de fond : refait si le parcours change dessous)
        uncut, moves, unfaced = tp.uncut, tp.moves, tp.unfaced
        if tp.uncut is uncut and tp.moves is moves and tp.unfaced is unfaced:
            break
    cycles = tp.cycles
    if uncut is not None:
        moves, cycles, unfaced = uncut
    done = uncut is not None or unfaced is not None
    said = [w for w in tp.warnings if not (done and w.startswith((*LOW_NOTES, restart.NOTE)))]
    return (moves if unfaced is None else unfaced), cycles, said, done


def paths_bytes(tps) -> bytes:
    """Parcours → octets (voir PATHS_MAGIC). Peut tourner dans un fil de
    fond : un parcours affiché n'est plus modifié (un recalcul en fait un
    nouveau)."""
    heads, blobs = [], []
    for tp in tps:
        moves, cycles, said, cut = _entire(tp)
        kinds = [m.kind for m in moves]
        table = list(KINDS) + sorted(set(kinds) - set(KINDS))
        code = {k: i for i, k in enumerate(table)}
        heads.append({'op_id': tp.op_id, 'tool_id': tp.tool_id, 'name': tp.name, 'source': tp.source,
                      'warnings': said, 'cycles': list(cycles),
                      'shown': bool(getattr(tp, 'shown', True)), 'reversed': bool(getattr(tp, 'reversed', False)),
                      'on': bool(getattr(tp, 'on', True)),
                      'zones': list(getattr(tp, 'zones', None) or []),
                      'skipped_pockets': list(getattr(tp, 'skipped_pockets', None) or []),
                      'n': len(moves), 'kinds': table[len(KINDS):],
                      'fin': fin_spans(moves)})
        if cut:                                          # reprise, liaisons basses : à refaire à la lecture
            heads[-1]['entier'] = True
        if getattr(tp, 'finishes', None) is not None:    # un morceau garde l'avance de son parcours entier
            heads[-1]['finishes'] = bool(tp.finishes)
        rates = rate_spans(moves)                        # avances propres (boucles trochoïdales)
        if rates:
            heads[-1]['avances'] = rates
        marks = pass_marks(moves)                        # débuts des passages laser (`strategies.mark_pass`)
        if marks:
            heads[-1]['passes'] = marks
        cuts = [[i, *m.cut] for i, m in enumerate(moves) if getattr(m, 'cut', None) is not None]
        if cuts:                                         # mouvements réunis : leur découpe (`model.split_moves`)
            heads[-1]['cuts'] = cuts
        blobs.append(bytes(code[k] for k in kinds))
        for col in ([m.x for m in moves], [m.y for m in moves], [m.z for m in moves],
                    [m.cx for m in moves], [m.cy for m in moves]):
            blobs.append(array.array('d', col).tobytes())
    head = json.dumps(heads, ensure_ascii=False).encode('utf-8')
    return gzip.compress(PATHS_MAGIC + struct.pack('<I', len(head)) + head + b''.join(blobs), 3)


def paths_from_bytes(data: bytes) -> list:
    """Octets (PATHS_MAGIC) ou ancien JSON gzip → parcours."""
    from ..cam.model import Move, Rate, Toolpath
    raw = gzip.decompress(data)
    if not raw.startswith(PATHS_MAGIC):
        return _paths_from_json(json.loads(raw))
    (hlen,) = struct.unpack_from('<I', raw, 4)
    heads = json.loads(raw[8:8 + hlen].decode('utf-8'))
    pos = 8 + hlen
    out = []
    for h in heads:
        n = int(h['n'])
        table = list(KINDS) + list(h.get('kinds', []))
        kinds = raw[pos:pos + n]
        pos += n
        cols = []
        for _ in range(5):
            a = array.array('d')
            a.frombytes(raw[pos:pos + 8 * n])
            cols.append(a)
            pos += 8 * n
        tp = Toolpath(op_id=h.get('op_id', ''), tool_id=h.get('tool_id', ''), name=h.get('name', ''),
                      source=h.get('source', 'vectordrive'), warnings=list(h.get('warnings', [])),
                      cycles=list(h.get('cycles', [])), zones=list(h.get('zones', [])),
                      skipped_pockets=list(h.get('skipped_pockets', [])),
                      finishes=bool(h['finishes']) if 'finishes' in h else None,
                      moves=[Move(table[k], x, y, z, cx, cy) for k, x, y, z, cx, cy in zip(kinds, *cols)])
        for a, b in h.get('fin', []):                    # les passes de finition (leur avance)
            for i in range(max(0, int(a)), min(int(b), len(tp.moves))):
                tp.moves[i].fin = True
        for a, b, rate in h.get('avances', []):          # les avances propres
            rate = Rate(rate)
            for i in range(max(0, int(a)), min(int(b), len(tp.moves))):
                tp.moves[i].fin = rate
        for i, k in h.get('passes', []):                 # les débuts des passages laser
            if 0 <= int(i) < len(tp.moves):
                tp.moves[int(i)].passe = int(k)
        for i, seg, parts, k0, k1, up in h.get('cuts', []):   # la découpe des mouvements réunis par l'étape liée
            if 0 <= int(i) < len(tp.moves) and len(seg) == 6 and 0 <= k0 < k1 <= parts:
                tp.moves[int(i)].cut = (tuple(seg), int(parts), int(k0), int(k1), float(up))
        tp.shown = bool(h.get('shown', True))
        # marche/arrêt (25/11) ; d'avant, l'œil retirait du programme : un parcours caché le reste hors du programme
        tp.on = bool(h['on']) if 'on' in h else tp.shown
        if h.get('reversed'):
            tp.reversed = True
        if h.get('entier'):
            tp.whole_kept = True                         # (`cam_panel.restore_memo` refait ce qui le coupait)
        out.append(tp)
    return out


def _paths_from_json(data) -> list:
    """Sessions d'avant (parcours_n.json.gz)."""
    from ..cam.model import Move, Toolpath
    out = []
    for d in data or []:
        tp = Toolpath(op_id=d.get('op_id', ''), tool_id=d.get('tool_id', ''), name=d.get('name', ''),
                      source=d.get('source', 'vectordrive'), warnings=list(d.get('warnings', [])),
                      cycles=list(d.get('cycles', [])),
                      moves=[Move(k, x, y, z, cx, cy) for k, x, y, z, cx, cy in d.get('moves', [])])
        tp.shown = bool(d.get('shown', True))
        tp.on = tp.shown                                 # caché, d'avant : hors du programme, comme alors
        out.append(tp)
    return out


# --- écriture ------------------------------------------------------------------------------
def _kept_on_disk(path) -> bool:
    """Le fichier d'un onglet non modifié est-il sur le disque (sinon son dessin est gardé dans la session) ? Un
    partage (15/12) : attendu 0,8 s au plus du fil de l'interface (la sauvegarde de fond), rien s'il est noté muet ;
    sans réponse, « je ne sais pas » : le dessin est gardé, jamais perdu."""
    from ..core import netguard
    if netguard.is_remote(path):
        return netguard.exists(path, default=netguard.UNKNOWN) is True
    return pathlib.Path(path).exists()


def snapshot(win) -> dict:
    """État de la fenêtre à garder (rapide, dans le fil principal) :
    {'docs': [(entrée, instantané du dessin ou None, parcours ou None)], 'written': {…}}.
    Les parcours sont donnés tels quels : `write` les sérialise (fil de fond)
    et ne réécrit pas ceux qui n'ont pas changé depuis la dernière fois."""
    from ..io import native
    win._store_current()
    docs = []
    for i, t in enumerate(win.docs):
        if t.pristine() and len(win.docs) > 1:
            continue                                     # onglet vide : rien à garder
        keep_doc = t.modified or not t.path or not _kept_on_disk(t.path)
        entry = {'path': t.path, 'modified': bool(t.modified), 'view': list(t.view) if t.view else None,
                 'source': getattr(t.doc, 'source_path', None) or None, 'file': None, 'paths': None,
                 'current': i == win.doc_index, 'uid': t.uid, 'title': t.title, 'pinned': bool(t.pinned)}
        if keep_doc and t.path:                            # le fichier tel qu'il a été lu ou écrit : changé par un
            seen = win._tab_stamp(t)
            entry['seen'] = list(seen) if seen else None   # autre poste avant la réouverture, Ctrl+S le dira
        cp = getattr(win, 'cam_panel', None)
        if cp is not None and t.toolpaths:                 # ce qu'on savait de leur calcul : gardé avec eux
            entry['cam'] = cp.memo_of(t.doc)
            if not keep_doc:                               # relu depuis son fichier : celui du calcul ?
                seen = win._tab_stamp(t)
                entry['stamp'] = list(seen) if seen else None   # tel qu'il a été lu (pas changé depuis par un
                #                                                 autre poste) ; inconnu : mémo pas repris
        snap = native.snapshot(t.doc) if keep_doc and not t.pristine() else None
        docs.append((entry, snap, list(t.toolpaths) if t.toolpaths else None))
    from . import layout_keep
    layout_keep.note_panels(win)
    r = win.ribbon
    return {'docs': docs, 'serial': next(_SERIAL), 'pris': time.time(),
            'written': dict(getattr(win, '_session_written', {}) or {}), 'win': win,
            'names': win.__dict__.setdefault('_session_names', {}),
            'abris': [mark for _n, _f, mark in getattr(win, '_safe_drops', ()) if mark],
            'pending': [dict(p['e'], rank=p['k']) for p in getattr(win, '_session_pending', ())],  # (15/12)
            'unread': list(getattr(win, '_session_unread', ())),
            'ribbon': r.tabText(r.currentIndex()) if r.currentIndex() >= 0 else '',
            'geometry': bytes(win.saveGeometry().toBase64()).decode('ascii'),
            'state': bytes(win.saveState().toBase64()).decode('ascii')}


def _there(path) -> bool:
    """Le fichier d'un onglet de la session est-il là ? Un partage (15/12) : noté muet → non, sans question (une
    erreur réseau sur un onglet : les suivants du même partage ne sont pas attendus un à un) ; du fil de l'interface
    → oui sans question (`open_path` attend sa réponse avec Annuler, dit « ne répond pas » et note le partage muet) ;
    d'un fil de lecture → demandé (`os.stat` : une erreur réseau note le partage muet, une réponse tardive le rend)."""
    from ..core import netguard
    if not path:
        return False
    if not netguard.is_remote(path):
        return pathlib.Path(path).exists()
    if netguard.is_down(path):
        return False
    import threading
    if threading.current_thread() is threading.main_thread():
        return True
    return netguard.probe(os.stat, path, None) is not None


def _away(path) -> bool:
    """Le fichier est sur un partage qui vient de ne pas répondre (pas : effacé, le partage répondant)."""
    from ..core import netguard
    return bool(path) and netguard.is_remote(path) and netguard.is_down(path)


def _stamp_seen(win, path):
    """L'empreinte du fichier rouvert : un partage (15/12), celle lue avec lui par `open_path` (fil de lecture) —
    jamais demandée du fil de l'interface ; sinon `_stamp`."""
    from ..core import netguard
    if path and netguard.is_remote(path):
        seen = getattr(win, '_file_stamps', {}).get(os.path.normcase(os.path.abspath(path)))
        return list(seen) if seen else None
    return _stamp(path)


def _stamp(path):
    """Empreinte d'un fichier (date fine, taille), ou None."""
    try:
        st = pathlib.Path(path).stat()
    except (OSError, TypeError, ValueError):
        return None
    return [st.st_mtime_ns, st.st_size]


#: VND d'origine déjà nommés : objet (gardé tant qu'un onglet l'a) → nom du fichier, pour ne pas le relire à chaque écriture
_SOURCE_NAMES: dict = {}


def _source_file(data: bytes, folder: pathlib.Path, names: dict) -> str:
    """Le VND d'origine d'un dessin, à côté des dessins de la session, nommé par son empreinte : écrit une fois, pas à
    chaque sauvegarde de la session."""
    import hashlib
    prev = _SOURCE_NAMES.get(id(data))
    name = prev[1] if prev and prev[0] is data else f'source_{hashlib.sha1(data).hexdigest()[:16]}.vnd'
    names[id(data)] = (data, name)
    p = folder / name
    if not p.exists() or p.stat().st_size != len(data):  # (abîmé par une coupure de courant : refait)
        from ..io import native
        tmp = folder / (name + '.tmp')
        native.write_through(tmp, data)
        tmp.replace(p)
    return name


def _attach_source(doc, folder: pathlib.Path, entry: dict) -> None:
    """Le dessin rouvert de la session retrouve le VND dont il vient."""
    name = entry.get('vnd_source')
    if not name or not isinstance(getattr(doc, 'extra', None), dict) or doc.extra.get('vnd_source'):
        return
    try:
        data = (folder / pathlib.Path(name).name).read_bytes()
    except OSError:
        return
    from ..io import native
    native.attach_source(doc, data)


def _drawing_name(names: dict, uid: str, n: int, folder: pathlib.Path, taken: set) -> str:
    """Le fichier du dessin de l'onglet `uid` : le sien d'une sauvegarde à l'autre, jamais celui d'un autre onglet.
    Nommé par le rang (avant le 22/12), un arrêt entre deux dessins et l'index rendait à un onglet le dessin et au
    chemin d'un autre (onglet fermé ou déplacé depuis la sauvegarde d'avant)."""
    key = (os.path.normcase(str(folder)), uid)
    name = names.get(key)
    if name is None or name in taken:
        while f'dessin_{n}.vdz' in taken or (folder / f'dessin_{n}.vdz').exists():
            n += 1
        name = names[key] = f'dessin_{n}.vdz'
    taken.add(name)
    return name


#: numéro d'ordre des instantanés ; dossier → le plus récent dont l'écriture a commencé (sous `_PUT`)
_SERIAL = itertools.count(1)
_NEWEST: dict = {}
_PUT = threading.Lock()


class _Overtaken(Exception):
    """Un instantané plus récent s'écrit, ou est déjà écrit, dans le même dossier : celui-ci n'y change plus rien."""


def _put(tmp, target, key: str, n: int) -> None:
    """`tmp`, complet, à la place de `target` — sauf si un instantané plus récent que `n` a commencé."""
    with _PUT:
        if _NEWEST.get(key, 0) <= n:
            pathlib.Path(tmp).replace(target)
            return
    pathlib.Path(tmp).unlink(missing_ok=True)
    raise _Overtaken()


def _sum(path) -> int | None:
    """La somme de contrôle d'un fichier de la session, ou None."""
    try:
        return zlib.crc32(pathlib.Path(path).read_bytes())
    except OSError:
        return None


def sums_of(folder: pathlib.Path, *names) -> list:
    return [_sum(folder / pathlib.Path(n).name) if n else None for n in names]


def mixed(folder: pathlib.Path, e: dict, when: int) -> bool:
    """Le dessin ou les parcours de l'entrée `e` ne sont plus ceux que l'index a vus : la sauvegarde suivante s'est
    arrêtée entre eux et lui. Ce qu'il dit de leur calcul (« à jour ») ne vaut plus. Index d'une version d'avant, sans
    sommes : un des deux est plus récent que lui (`when`, en ns)."""
    names = [e.get('file'), e.get('paths')]
    if isinstance(e.get('sums'), list):
        return sums_of(folder, *names) != e['sums']
    try:
        return any((folder / pathlib.Path(n).name).stat().st_mtime_ns > when for n in names if n)
    except OSError:
        return True


def _written_at(folder: pathlib.Path) -> int:
    """La date de l'index de la session (ns) ; 0 : inconnue."""
    try:
        return (folder / INDEX).stat().st_mtime_ns
    except OSError:
        return 0


def write(snap: dict, folder: pathlib.Path) -> pathlib.Path:
    """Écrit un instantané (peut tourner dans un fil de fond) ; rend l'index.
    Les parcours d'un onglet sont réécrits seulement s'ils ont changé depuis
    la dernière écriture (`snap['written']` : uid de l'onglet → (clé, fichier, somme)).
    Le VND d'origine d'un dessin est écrit à part, une seule fois. Une écriture lente rattrapée par celle d'un
    instantané plus récent (fermeture pendant la sauvegarde de fond) s'arrête là, sans rien remettre d'avant."""
    key, n = os.path.normcase(os.path.abspath(folder)), snap.setdefault('serial', next(_SERIAL))
    with _PUT:
        _NEWEST[key] = max(n, _NEWEST.get(key, 0))
    try:
        return _write(snap, folder, key, n)
    except _Overtaken:
        return pathlib.Path(folder) / INDEX


def _write(snap: dict, folder: pathlib.Path, where: str, serial: int) -> pathlib.Path:
    global _SOURCE_NAMES
    from ..io import native
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    entries, keep = [], {INDEX, COPY, 'session.lock'}
    written, done = snap.get('written') or {}, {}
    names: dict = {}
    pending = list(snap.get('pending') or [])            # (15/12) entrées de la session encore en lecture : gardées
    pending += [dict(u['e'], rank=u['k']) for u in snap.get('unread') or ()      # (de ce dossier-ci) et pas
                if u['dir'] == where and (not u['e'].get('file') or (folder / u['e']['file']).exists())]    # lisibles à
    here = {os.path.normcase(e['path']) for e, _s, _p in snap['docs'] if e.get('path')}      # la reprise ; rouvert
    pending = [p for p in pending if p.get('file') or not p.get('path')                      # depuis : plus en attente
               or os.path.normcase(p['path']) not in here]
    taken = {p['file'] for p in pending if p.get('file')}               # telles quelles, leurs fichiers aussi
    files = snap.get('names')
    files = {} if files is None else files               # {(dossier, uid de l'onglet) : nom de son dessin}
    for n, (entry, doc_snap, paths) in enumerate(snap['docs']):
        e = dict(entry)
        uid = e.pop('uid', None) or str(n)
        e['onglet'] = uid                                # fermé et gardé ensuite, avant un arrêt : reconnu (`_closed`)
        if doc_snap is not None:
            e['file'] = _drawing_name(files, uid, n, folder, taken)
            src = native.vnd_source(doc_snap)
            if src is not None:
                data = doc_snap.extra['vnd_source']
                e['vnd_source'] = _source_file(data if isinstance(data, bytes) else src, folder, names)
                keep.add(e['vnd_source'])
                doc_snap.extra = {k: v for k, v in doc_snap.extra.items() if k != 'vnd_source'}
            part = folder / f"{e['file']}.{serial}.tmp"
            native.write_atomic(doc_snap, part, level=1)
            _put(part, folder / e['file'], where, serial)
            keep.add(e['file'])
        if paths:
            key = paths_key(paths)
            prev = written.get(uid)
            if prev and prev[0] == key and (folder / prev[1]).exists():
                e['paths'] = prev[1]                     # inchangés : fichier gardé
                crc = prev[2] if len(prev) > 2 else _sum(folder / prev[1])
            else:
                e['paths'] = f'parcours_{uid}.vdp'
                tmp = folder / f"{e['paths']}.{serial}.tmp"
                data = paths_bytes(paths)
                native.write_through(tmp, data)
                _put(tmp, folder / e['paths'], where, serial)
                crc = zlib.crc32(data)
            keep.add(e['paths'])
            done[uid] = (key, e['paths'], crc)
            e['sums'] = [_sum(folder / e['file']) if e['file'] else None, crc]      # vérifiées à la reprise (`mixed`)
        entries.append(e)
    for p in sorted(pending, key=lambda p: p['rank']):
        e = dict(p)
        e['current'] = bool(e.get('current')) and not any(x.get('current') for x in entries)
        entries.insert(min(e.pop('rank'), len(entries)), e)
        keep.update(e[x] for x in ('file', 'paths', 'vnd_source') if e.get(x))
    _SOURCE_NAMES = names
    index = {'version': VERSION, 'app': __version__, 'saved': dt.datetime.now().isoformat(timespec='seconds'), 'docs': entries,
             'ribbon': snap.get('ribbon', ''), 'geometry': snap.get('geometry', ''), 'state': snap.get('state', '')}
    if snap.get('pris'):
        index['pris'] = snap['pris']                     # quand cet état a été relevé
    if snap.get('abris'):                                # dessins d'ici dont l'abri n'est pas encore effacé
        index['abris'] = snap['abris']                   # (`MainWindow._once_safe`)
    text = json.dumps(index, ensure_ascii=False, indent=1).encode('utf-8')
    for name in (INDEX, COPY):                           # la copie ensuite : jamais les deux en cours d'écriture
        tmp = folder / f'{name}.{serial}.tmp'
        native.write_through(tmp, text)
        _put(tmp, folder / name, where, serial)
    win = snap.get('win')
    if win is not None:
        win._session_written = done
    old = time.time() - 86400
    with _PUT:
        if _NEWEST.get(where, 0) > serial:               # une écriture plus récente a ses propres fichiers
            raise _Overtaken()
        for f in folder.iterdir():                       # dessins d'onglets fermés depuis, restes d'un arrêt
            if f.is_file() and f.name not in keep and DAMAGED not in f.name \
                    and (not f.name.endswith('.tmp') or f.stat().st_mtime < old):
                f.unlink(missing_ok=True)
    return folder / INDEX


def save(win, folder) -> pathlib.Path:
    return write(snapshot(win), pathlib.Path(folder))


# --- lecture -------------------------------------------------------------------------------
def load_index(folder) -> dict | None:
    """L'index de la session ; présent mais illisible (vidé par une coupure de courant, tenu) : sa seconde copie."""
    p = pathlib.Path(folder) / INDEX
    got = _index_at(p)
    return got if got is not None or not p.exists() else _index_at(p.with_name(COPY))


def _index_at(p: pathlib.Path) -> dict | None:
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get('version') == VERSION else None


def _salvaged(folder: pathlib.Path) -> dict | None:
    """L'index à rouvrir. Abîmé, ou pas encore là (toute première sauvegarde coupée) : sa copie, et chaque dessin du
    dossier qu'elle ne nomme pas, en onglet non enregistré — la sauvegarde suivante les effacerait tous. Un passage de
    mise à jour sans index a été rouvert : rien."""
    index = load_index(folder)
    if _index_at(folder / INDEX) is not None or (not (folder / INDEX).exists()
                                                 and folder.parent.name == 'session_maj'):
        return index
    index = {**(index or {'version': VERSION, 'docs': []}), 'abris': None}
    known = {e.get('file') for e in index.get('docs') or []}
    more = [{'path': None, 'modified': True, 'file': f.name} for f in sorted(folder.glob('dessin_*.vdz'))
            if f.name not in known]
    return {**index, 'docs': list(index.get('docs') or []) + more}


def restore(win, folder) -> int:
    """Rouvre la session (sans question) ; rend le nombre d'onglets rendus.
    Un dessin introuvable ou illisible est signalé dans la barre d'état et
    laissé de côté. D'un tenant, dans l'ordre des onglets ; fenêtre montrée (lanceur) : `Reopen.run_steps`."""
    job = Reopen.of(win, folder)
    if job is None:
        return 0
    while job.todo:
        k, e = job.todo.pop(0)
        job.place(k, e, job.read(e))
    return job.finish()


def _closed(folder: pathlib.Path, index: dict) -> set:
    """Les onglets de la session fermés après son dernier enregistrement, juste avant un arrêt brutal : gardés entiers
    dans « Rouvrir un onglet fermé », ils ne reviennent pas en plus (24/12). Au moindre doute (heure inconnue, copie
    abîmée) : rouvert, comme avant."""
    from . import closed_store
    taken = index.get('pris')
    ids = {e.get('onglet') for e in index['docs'] if e.get('onglet')}
    if not isinstance(taken, (int, float)) or not ids or folder.parent.name == 'session_maj':
        return set()
    try:
        return {k.uid for k in closed_store.entries() if k.uid in ids and k.when > taken and not closed_store.broken(k)}
    except OSError:
        return set()


class Reopen:
    """La session rouverte. D'un tenant (`steps` faux : comme avant, chaque onglet affiché à son tour) ou pas à pas
    (`steps`, `run_steps` : fenêtre montrée au lancement — 15/12, 8 onglets de 20 000 objets = 6,8 s d'un seul
    tenant, « ne répond pas ») : l'onglet actif d'abord, affiché ; chaque dessin lu dans un fil de travail (`read`,
    sans Qt), l'onglet fait dans le fil de l'interface, rangé à sa place sans être affiché ; la boucle d'événements
    tourne entre deux. Ordre des onglets, onglet actif, épinglés, noms, chemins, vues, parcours et ce qu'on savait
    de leur calcul, dessins introuvables : comme d'un tenant."""

    POLL_MS = 10                                         # coup d'œil au fil de lecture (pas à pas)
    WAIT_TYPING_S = 5.0                                  # un texte en cours de frappe : attendu au plus (`_busy`)
    GUARD_S = 120.0                                      # un fil de lecture muet plus longtemps : mis en attente
    CLOSE_WAIT_S = 5.0                                   # fenêtre fermée ou session enregistrée : attendu au plus

    def __init__(self, win, folder, index: dict, steps: bool = False):
        self.win, self.folder, self.index, self.steps = win, pathlib.Path(folder), index, steps
        gone = _closed(self.folder, index)
        docs = [(k, e) for k, e in enumerate(index['docs']) if e.get('onglet') not in gone]
        cur = next((k for k, e in docs if e.get('current')), None) if steps else None
        front = [x for x in docs if x[0] == cur]
        self.todo = front + [x for x in docs if x[0] != cur]                                  # [(rang, entrée)]
        self.restored, self.missing, self.current = 0, [], None
        self.aside: list = []                            # dessins abîmés, mis de côté (`_spare`)
        self.unread = 0                                  # pas lisibles à l'instant : au prochain lancement
        self.shown = None                                # (pas à pas) l'onglet affiché, celui que l'on garde devant
        self.mine: list = []                             # [(rang dans la session, onglet)] rouverts
        self.ribbon_done = False
        self.close_after = False                         # fenêtre fermée pendant la reprise : fermée après
        self.poll = self.loop = None
        self.level = 0                                   # niveau de notre boucle d'événements (`run_steps`)
        self.later: list = []                            # remis à la fin de la reprise (`_after_reopening`)
        self.box: dict = {}
        self.waited = 0.0
        self.pending: list = []                          # [{'k', 'e', 'box'}] lectures qui traînent (`_wait_for`)
        self.late = None                                 # minuteur qui les pose quand leur fil répond (`_late`)

    @classmethod
    def of(cls, win, folder, steps: bool = False):
        """La reprise de la session de `folder`, None si elle n'a pas d'onglet."""
        index = _salvaged(pathlib.Path(folder))
        if not index or not index.get('docs'):
            return None
        return cls(win, folder, index, steps)

    def read(self, e: dict) -> tuple:
        """L'entrée `e` lue, sans Qt (fil de travail permis) : ('doc', dessin, parcours) — dessin gardé dans la
        session ; ('path', fichier, parcours) — rouvert de son fichier par `open_path` (fil de l'interface) ;
        ('missing', nom, None). Parcours : None s'il n'y en a pas ou s'ils sont illisibles."""
        from ..io import companion, registry
        path = e.get('path')
        try:
            if e.get('file') and (self.folder / e['file']).exists():
                doc = registry.open_document(str(self.folder / e['file']))
                _attach_source(doc, self.folder, e)
                doc.source_path = e.get('source') or path or ''
                if companion.replaced(path):               # AI, PDF, DXF renvoyé depuis sous le même nom (20/12) : il
                    e['path'] = None                       # n'est plus celui de ce dessin, Ctrl+S ne le vise plus
                got = ('doc', doc)
            elif _there(path):
                got = ('path', path)
            else:
                return ('missing', path or e.get('source') or '?', None)
        except Exception:                                  # un dessin abîmé n'empêche pas les autres
            return ('missing', path or e.get('file') or '?', None)
        tps = None
        if e.get('paths') and (self.folder / e['paths']).exists():
            try:
                tps = paths_from_bytes((self.folder / e['paths']).read_bytes())
            except Exception:                              # noqa: BLE001 — fichier abîmé (zlib, index…) : l'onglet
                tps = None                                 # revient sans ses parcours (avant : session illisible)
        if tps is not None and e.get('cam') is not None and mixed(self.folder, e, _written_at(self.folder)):
            e['cam'] = None                               # d'une autre sauvegarde que son dessin : « Calculer » d'abord
        return (*got, tps)

    def _spare(self, k: int, e: dict) -> None:
        """Le dessin de l'entrée `e`, dans la session, n'a pas pu être rouvert : jamais effacé par la sauvegarde
        suivante. Abîmé pour de bon : mis de côté (`DAMAGED`). Sinon (tenu par un antivirus, mémoire…) : son entrée
        reste dans la session telle quelle, reprise au prochain lancement. Les onglets passés par une mise à jour ont
        leur propre garde (`MainWindow.reopen_after_update`)."""
        from . import closed_store
        name = e.get('file')
        if not name and self.folder.parent.name != 'session_maj' and _away(e.get('path')):
            self._later(k, e)                              # rien n'est perdu : son partage ne répond pas (24/12)
            return
        if not name or not (self.folder / name).exists() or self.folder.parent.name == 'session_maj':
            return
        if closed_store.broken(closed_store.Kept({'file': name}, self.folder)):
            f, n = self.folder / name, 1
            to = f.with_name(name + DAMAGED)
            while to.exists():
                n += 1
                to = f.with_name(f'{name}{DAMAGED}{n}')
            try:
                f.replace(to)
                self.aside.append(str(to))
                return
            except OSError:                                # tenu : gardé comme les autres
                pass
        self._later(k, e)

    def _later(self, k: int, e: dict) -> None:
        """L'entrée `e` gardée telle quelle dans la session : reprise au prochain lancement."""
        self.win.__dict__.setdefault('_session_unread', []).append(
            {'k': k, 'e': dict(e, current=False), 'dir': os.path.normcase(os.path.abspath(self.folder))})
        self.unread += 1

    def _memo(self, e: dict):
        memo = e.get('cam')
        if memo is not None and 'stamp' in e and _stamp_seen(self.win, e.get('path')) != e['stamp']:
            memo = None                                    # fichier changé depuis : calcul d'alors inconnu
        return memo                                        # sinon : « Calculer » avant la première écriture

    def place(self, k: int, e: dict, got: tuple, late: bool = False) -> None:
        """L'entrée `e` (rang `k`), lue par `read`, en onglet (fil de l'interface) ; `late` : une lecture qui a traîné
        (`_late`), rangée derrière l'onglet de devant quel qu'il soit."""
        kind, val, tps = got
        if kind == 'missing':
            self.missing.append(val)
            self._spare(k, e)
            return
        win, path = self.win, e.get('path')
        aside = (self.steps and any(t is self.shown for t in win.docs)) or (late and bool(win.docs))   # rangé derrière
        try:
            if kind == 'doc' and aside:
                t = self._aside_doc(val, path, bool(e.get('modified')))
            elif kind == 'doc':
                win._open_in_tab(val, path, modified=bool(e.get('modified')))
            elif aside:
                t = self._aside_path(path)
            elif not win.open_path(path):
                raise OSError(path)
        except Exception:                                  # un dessin abîmé n'empêche pas les autres
            self.missing.append(path or e.get('file') or '?')
            self._spare(k, e)
            return
        if not aside:
            t = win.docs[win.doc_index]
        if kind == 'doc' and path and e.get('seen'):       # le dessin vient de la session, pas du fichier : sa date
            win._stamp_file(path, tuple(e['seen']), t)     # d'alors, jamais celle d'aujourd'hui
        if self.steps:
            self._put(k, t)
        t.title, t.pinned = str(e.get('title') or ''), bool(e.get('pinned'))     # son nom donné, son épingle
        if aside:
            self._dress_aside(t, e, tps)
        else:
            if e.get('view') and len(e['view']) == 3:
                win.canvas.scale, win.canvas.ox, win.canvas.oy = e['view']
                win.canvas.viewChanged.emit()
                win.canvas.update()
            if tps is not None:
                try:
                    win.cam_panel.display(tps)
                    win.cam_panel.restore_memo(self._memo(e))
                except (OSError, ValueError, TypeError, KeyError, struct.error):
                    pass
            t.view = (win.canvas.scale, win.canvas.ox, win.canvas.oy)
            if self.steps:
                self.shown = t
        if e.get('current'):
            self.current = t
        self.restored += 1
        self.mine.append((k, t))
        if self.steps:
            win._sync_tabs()
            if not self.ribbon_done:                       # le ruban de la session avec l'onglet actif, pas après
                self._ribbon()

    def _aside_doc(self, doc, path, modified: bool):
        """Un dessin gardé dans la session, en onglet sans être affiché (pas à pas)."""
        from .doctabs import DocTab
        t = DocTab(doc, path, modified)
        self.win.docs.append(t)                            # rangé à sa place par `_put`
        self.win._stamp_file(path, tab=t)                  # état du fichier tel qu'il vient d'être lu
        return t

    def _aside_path(self, path):
        """Un dessin rouvert de son fichier (`open_path` : affiché), l'onglet de devant remis aussitôt, avec sa
        sélection (pas de dessin de la fenêtre entre les deux)."""
        win = self.win
        back = win.docs[win.doc_index]
        sel = list(win.canvas.selection)
        if not win.open_path(path):
            raise OSError(path)
        t = win.docs[win.doc_index]
        if t is not back:
            k = next((i for i, x in enumerate(win.docs) if x is back), -1)
            if k >= 0:
                win.switch_tab(k)
                alive = {id(it) for it in win.canvas.doc.iter_items()}
                win.canvas.select([it for it in sel if id(it) in alive])
        return t

    def _dress_aside(self, t, e: dict, tps) -> None:
        """La vue et les parcours d'un onglet rangé derrière ; les parcours (et ce qu'on savait de leur calcul) remis le
        temps d'un passage discret dans l'onglet (`agent_visit` : l'onglet de devant revient tel quel)."""
        win = self.win
        c = win.canvas
        t.view = tuple(e['view']) if e.get('view') and len(e['view']) == 3 else (c.scale, c.ox, c.oy)
        if tps is None:
            return
        had, keep = '_agent_sel' in win.__dict__, win.__dict__.get('_agent_sel')  # celle de l'assistant : gardée
        try:
            with win.agent_visit(t):
                win.cam_panel.display(tps)
                win.cam_panel.restore_memo(self._memo(e))
        except (OSError, ValueError, TypeError, KeyError, struct.error, LookupError):
            pass
        finally:
            if had:
                win._agent_sel = keep
            else:
                win.__dict__.pop('_agent_sel', None)

    def _put(self, k: int, t) -> None:
        """L'onglet `t` (rang `k` dans la session) à sa place parmi ceux déjà rouverts — avant le premier de rang plus
        grand, sinon après le dernier ; un onglet ouvert entre-temps par l'utilisateur reste après eux. L'onglet
        affiché ne change pas."""
        win = self.win
        docs = win.docs
        i = next((n for n, x in enumerate(docs) if x is t), -1)
        if i < 0 or any(x is t for _k, x in self.mine):
            return
        cur = docs[win.doc_index] if 0 <= win.doc_index < len(docs) else None
        del docs[i]
        ranks = [(n, kk) for n, x in enumerate(docs) for kk, y in self.mine if y is x]
        later = [n for n, kk in ranks if kk > k]
        at = min(later) if later else (max(n for n, _kk in ranks) + 1 if ranks else len(docs))
        docs.insert(at, t)
        if cur is not None:
            win.doc_index = next(n for n, x in enumerate(docs) if x is cur)

    def _ribbon(self) -> None:
        self.ribbon_done = True
        if self.index.get('ribbon'):
            from ..i18n import tr
            win = self.win
            r = win.ribbon
            title = self.index['ribbon']
            if title in (tr('FAO 2D'), tr('FAO 3D')):        # l'onglet FAO suit le mode du dessin rouvert
                title = tr('FAO 3D') if win.view_mode() == '3d' else tr('FAO 2D')
            i = next((k for k in range(r.count()) if r.tabText(k) == title and r.isTabVisible(k)), -1)
            if i >= 0:
                r.setCurrentIndex(i)

    def finish(self) -> int:
        """Après le dernier : épinglés à gauche, onglet actif affiché (pas à pas : celui que l'utilisateur a pris
        entre-temps reste devant), ruban, dessins introuvables dits ; rend le nombre d'onglets rendus."""
        win = self.win
        if self.restored:
            target = self.current
            now = win.docs[win.doc_index] if 0 <= win.doc_index < len(win.docs) else None
            if self.steps and now is not None and now is not self.shown:
                target = now
            win._rank_pinned()                               # les épinglés à gauche (un dessin introuvable entre eux)
            win.switch_tab(next((k for k, x in enumerate(win.docs) if x is target), 0))
            win._title()                                     # le nom donné : dans le titre de la fenêtre aussi
        if not self.ribbon_done:
            self._ribbon()
        self._say()
        self._shelters()
        return self.restored

    def _shelters(self) -> None:
        """Arrêt entre la session écrite et l'abri effacé (`MainWindow._once_safe`) : les dessins que la session dit
        avoir repris d'un abri n'y sont plus proposés, ils reviendraient en double. Seulement si tous les dessins de la
        session sont revenus ; au moindre doute l'abri reste."""
        win, marks = self.win, self.index.get('abris')
        here = getattr(win, 'session_dir', None)
        if not isinstance(marks, list) or self.missing or self.unread or self.pending or here is None \
                or os.path.abspath(here) != os.path.abspath(self.folder):
            return
        from . import closed_store
        win._shelters_done = {str(m) for m in marks}
        for m in win._shelters_done:
            if m.startswith('ferme:'):
                closed_store.forget(m[6:])

    def _say(self) -> None:
        """Dessins introuvables et lectures qui traînent, dans la barre d'état (l'attente y reste jusqu'à la fin)."""
        from ..i18n import tr
        said = []
        if self.missing:
            said.append(tr('Session : {0} dessin(s) introuvable(s) — {1}').format(
                len(self.missing), ', '.join(pathlib.Path(m).name for m in self.missing[:3])))
        if self.aside:
            said.append(tr('abîmé(s), gardé(s) à part : {0}').format(', '.join(self.aside[:3])))
        if self.unread:
            said.append(tr('{0} illisible(s) pour l’instant, repris au prochain lancement').format(self.unread))
        if self.pending:
            said.append(tr('Session : {0} encore en lecture — son onglet viendra dès qu’il sera lu').format(
                ', '.join(str(p['e'].get('title') or pathlib.Path(p['e'].get('path') or p['e'].get('file') or '?').name)
                          for p in self.pending[:3])))
        if said:
            self.win.statusBar().showMessage(' ; '.join(said), 0 if self.pending else 10000)

    def _busy(self, kind: str) -> bool:
        """Souris enfoncée, menu ouvert, fenêtre modale, calcul suivi en cours (`progress.run`), ou toute boucle
        d'événements ouverte dans la nôtre (question, menu, glisser : `loopLevel`, comme `agent/server.busy`) — le code
        qui l'a ouverte peut tenir un indice de `win.docs` (`close_tab` le garde pendant sa question) : les onglets ne
        bougent pas sous lui ; pour un dessin rouvert de son fichier (il passe devant un instant), texte en cours de
        frappe aussi (au plus WAIT_TYPING_S) : l'onglet suivant attend."""
        from PySide6.QtCore import QThread, Qt
        from PySide6.QtWidgets import QApplication
        from . import progress
        if (QApplication.mouseButtons() != Qt.MouseButton.NoButton or progress.busy()
                or QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None
                or QThread.currentThread().loopLevel() > self.level):
            return True
        if kind != 'path' or self.waited >= self.WAIT_TYPING_S or self.win.typing_tool() is None:
            return False
        self.waited += self.POLL_MS / 1000
        return True

    def run_steps(self) -> int:
        """Pas à pas (fil de l'interface) : une boucle d'événements locale tourne jusqu'au dernier onglet ; chaque
        dessin est lu dans un fil de travail, puis mis en onglet entre deux tours de boucle. La session n'est pas écrite
        pendant ce temps (`_reopening` : sauvegarde de fond sautée, `save_session` finit d'abord la reprise, la
        fenêtre fermée l'est juste après). Ramasse-miettes arrêté le temps de la reprise : ses collectes complètes,
        faites dans le fil de lecture (0,3 à 0,8 s chacune, de plus en plus longues à mesure que les dessins
        s'ajoutent), tenaient le verrou de l'interpréteur et figeaient la fenêtre d'autant (la lecture ne laisse pas
        de cycles : une collecte après chaque onglet n'en trouvait qu'une centaine d'objets) ; à la fin, une grosse
        session collectée puis gelée comme après l'ouverture d'un gros dessin (`memory.settle` : une collecte
        complète, 0,4 s pour 8 onglets de 20 000 objets, et aucun déchet gelé). Ce que le démarrage de la fenêtre a
        remis à la fin de la reprise (nouveautés, recherche de mise à jour : `later`) part ensuite. Rend le nombre
        d'onglets rendus."""
        import threading
        import time
        from PySide6.QtCore import QEventLoop, QThread, QTimer
        from ..core import memory
        from .progress import responsive                 # (rgelio) le GIL rendu vite au fil de l'interface
        win = self.win
        loop = self.loop = QEventLoop()
        self.poll = QTimer()
        self.poll.setInterval(self.POLL_MS)
        self.level = QThread.currentThread().loopLevel() + 1       # celui de notre boucle, quand elle tourne
        segments = [0]

        def start():
            if not self.todo:
                loop.quit()
                return
            k, e = self.todo[0]
            box = self.box = {'since': time.monotonic(), 'k': k}

            def work():
                try:
                    with responsive():                     # le fil de l'interface reprend vite le GIL
                        got = self.read(e)
                        if got[0] == 'doc':
                            segments[0] += got[1].stats()['segments']
                except BaseException:                    # noqa: BLE001 — jamais un fil mort sans réponse : le dessin
                    got = ('missing', e.get('path') or e.get('file') or '?', None)     # est dit introuvable
                box['got'] = got
            box['thread'] = threading.Thread(target=work, name='session', daemon=True)
            box['thread'].start()
            self.poll.start()

        def tick():
            if not self.todo:
                return
            k, e = self.todo[0]
            if self.box.get('k') != k:                     # sa lecture pas encore lancée
                return
            if 'got' not in self.box:
                if self._overdue():                        # muet trop longtemps : gardé en attente, rien de perdu
                    self.poll.stop()
                    self._wait_for(*self.todo.pop(0))
                    QTimer.singleShot(0, start)
                return
            if self._busy(self.box['got'][0]):
                return
            self.poll.stop()
            self.todo.pop(0)
            got = self.box.pop('got')
            self.waited = 0.0
            try:
                self.place(k, e, got)
            except Exception:                              # noqa: BLE001 — les autres onglets reviennent quand même
                self.missing.append(e.get('path') or e.get('file') or '?')
            finally:
                QTimer.singleShot(0, start)
        self.poll.timeout.connect(tick)
        win._reopening = self
        collecting = memory.hold()
        try:
            QTimer.singleShot(0, start)
            loop.exec()
            self.finish_now()                              # boucle quittée avant la fin (application arrêtée)
        finally:
            self.poll.stop()
            win._reopening = None
            self.level = QThread.currentThread().loopLevel()   # lectures en attente (`_late`) : celui d'ici
            if segments[0] >= memory.LARGE:
                memory.settle(segments[0])                 # collecte complète puis gel : aucun déchet gelé
            memory.resume(collecting)
        n = self.finish()
        for fn in self.later:                              # remis à la fin de la reprise
            QTimer.singleShot(0, fn)
        if self.close_after:
            QTimer.singleShot(0, win.close)
        return n

    def _overdue(self) -> bool:
        """Le fil de lecture fini sans réponse, ou muet plus de GUARD_S (CLOSE_WAIT_S si la fenêtre a été fermée)."""
        import time
        th = self.box.get('thread')
        if th is not None and not th.is_alive() and 'got' not in self.box:
            return True
        limit = self.CLOSE_WAIT_S if self.close_after else self.GUARD_S
        return time.monotonic() - self.box.get('since', time.monotonic()) > limit

    def _wait_for(self, k: int, e: dict) -> None:
        """L'entrée `e` (rang `k`) dont la lecture traîne : jamais perdue. Gardée telle quelle dans la session tant
        qu'elle attend (`win._session_pending` → `session.write` : son entrée et ses fichiers intacts, son nom de
        fichier jamais repris par un autre dessin) ; son onglet posé quand le fil répond (`_late`) ; l'attente dite
        dans la barre d'état. La reprise continue avec les autres."""
        from PySide6.QtCore import QTimer
        win = self.win
        self.pending.append({'k': k, 'e': e, 'box': self.box})
        self.box = {}
        win._session_pending = self.pending
        if self.late is None:
            self.late = QTimer(win)
            self.late.setInterval(100)
            self.late.timeout.connect(lambda: self._late())
            self.late.start()
        self._say()

    def _late(self) -> None:
        """Une lecture qui a traîné et dont le fil a répondu : son onglet posé derrière celui de devant (pas pendant
        une question, un menu, un calcul : `_busy`), puis retirée des entrées en attente."""
        ready = next((p for p in self.pending if 'got' in p['box']), None)
        if ready is None or self._busy(ready['box']['got'][0]):
            return
        win = self.win
        k, e = ready['k'], ready['e']
        try:
            self.place(k, dict(e, current=False), ready['box']['got'], late=True)
        except Exception:                                  # noqa: BLE001
            self.missing.append(e.get('path') or e.get('file') or '?')
        self.pending.remove(ready)                         # posé (ou illisible, dit) : n'attend plus
        if getattr(win, '_reopening', None) is None:       # reprise finie : épinglés à gauche, onglets redessinés
            win._rank_pinned()
            win._sync_tabs()
            if self.pending or self.missing:
                self._say()
            else:
                win.statusBar().clearMessage()             # l'attente dite n'a plus lieu d'être
        if not self.pending:
            self.late.stop()
            self.late.deleteLater()
            self.late = None

    def finish_now(self) -> None:
        """Le reste d'un tenant, dans l'ordre (session à écrire pendant la reprise, boucle quittée avant la fin) :
        jamais une session écrite avec des onglets pas encore rouverts (leurs dessins seraient effacés) ; une lecture
        en cours attendue au plus CLOSE_WAIT_S, puis gardée en attente (`_wait_for` : son entrée reste dans la
        session telle qu'elle était)."""
        import time
        if self.poll is not None:
            self.poll.stop()
        th = self.box.get('thread')
        mine = bool(self.todo) and self.box.get('k') == self.todo[0][0]  # la boîte est celle de l'entrée suivante
        if mine and th is not None and 'got' not in self.box:
            th.join(max(0.0, self.CLOSE_WAIT_S - (time.monotonic() - self.box['since'])))
            if 'got' not in self.box:                      # toujours muet : en attente, l'entrée gardée
                self._wait_for(*self.todo.pop(0))
                mine = False
        if mine and 'got' in self.box:
            k, e = self.todo.pop(0)
            self.place(k, e, self.box.pop('got'))
        while self.todo:
            k, e = self.todo.pop(0)
            self.place(k, e, self.read(e))
        if self.loop is not None:                          # plus rien à lire : la boucle locale s'arrête (le fil de
            self.loop.quit()                               # lecture n'est plus suivi par `poll`)


def restore_window(win, folder, geometry: bool = True) -> bool:
    """Place et taille de la fenêtre, panneaux (à faire avant d'afficher) ; `geometry` faux : les panneaux seuls (la
    fenêtre s'ouvre en plein écran). Rend vrai si la place (les panneaux, sans `geometry`) est remise."""
    from PySide6.QtCore import QByteArray
    from . import layout_keep
    index = layout_keep.index_for(win, folder)           # celle de la session, ou celle qu'une mise à jour a passée
    if not index:
        return False
    ok = False
    if geometry and index.get('geometry'):
        ok = win.restoreGeometry(QByteArray.fromBase64(index['geometry'].encode('ascii')))
    if index.get('state'):
        state = win.restoreState(QByteArray.fromBase64(index['state'].encode('ascii')))
        ok = ok if geometry else bool(state)
        layout_keep.restored(win, index, bool(state))
    return ok
