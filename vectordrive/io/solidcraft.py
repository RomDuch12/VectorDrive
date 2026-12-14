"""Conceptions SolidCraft (.sc ; `.solidcraft` et `.solvecraft` des versions d'avant).

Une conception SolidCraft est un historique paramétrique (esquisses, extrusions, congés…) que seul SolidCraft sait
reconstruire. Quand SolidCraft est installé sur le poste, VectorDrive lui demande la pièce entière en STEP, sans
fenêtre (`solidcraft-cli run --in conception.sc --out piece.step --quiet`, comme le convertisseur CATIA ; réglage
F10 « SolidCraft (solidcraft-cli) », vide : cherché dans Program Files\\SolidCraft et le chemin du système), puis la
lit comme un STEP (vraies faces, vrais arcs). Le STEP est gardé le temps de la session tant que la conception ne
change pas. Sans SolidCraft, ou si la reconstruction échoue, VectorDrive montre ce qu'il lit lui-même :

* l'**aperçu enregistré** (`cache/preview.json` + `cache/preview.bin`, quand SolidCraft l'a écrit) : les maillages de
  la pièce entière, telle que SolidCraft l'a calculée — c'est alors ce qui est montré ;
* sinon, les **imports** que la conception garde en elle : pièces STEP (`import`, le texte STEP) et maillages
  (`mesh_import` : 3MF, STL, OBJ, glTF importés), à leur place ; les autres fonctions de l'historique sont comptées
  dans le compte rendu (« à exporter en STEP ou 3MF depuis SolidCraft »).

Formats : le conteneur (zip : `container.json` = `solidcraft-container/1`, `document.json`, `blobs/<sha256>.<step|mesh>`)
ou le JSON seul (`"format": "solidcraft/N"`, `solvecraft/N` avant). Les maillages des blobs : `SCMESH01`, puis deux
entiers u64 (nombre de coordonnées, nombre d'indices), les coordonnées f64, les indices u32, petit-boutiste. Le fichier
n'est jamais réécrit : VectorDrive l'ouvre en lecture seule. Un dessin SolidCraft (mise en plan, `drawing.json`) est
refusé avec un message.

Repris de SolidCraft (tangency-labs/solidcraft, © 2026 SolidCraft contributors) — MIT OR Apache-2.0, utilisé sous MIT
(texte : `licences/solidcraft-LICENSE-MIT.txt`) :
- `docs/design-container.md` et `crates/io/src/design.rs` : `decode_mesh` (l. 417-439 : en-tête `SCMESH01`, longueurs
  exactes, coordonnées finies et ≤ 1e9 mm, indices dans les sommets) → `decode_mesh` ; `limited_blob` (l. 580-604 :
  référence `blobs/<sha256 en minuscules>.<ext>`, empreinte vérifiée, budget des charges répétées) → `_blob` ;
  `read_preview` (l. 643-704 : `solidcraft-preview/1`, empreintes du document et de la charge, morceaux contigus,
  100 000 triangles au plus) → `_preview` ; `read_document` (l. 816-878 : STEP et maillages remis à leur place) →
  `read_design` ; bornes du conteneur (10 000 entrées, 256 Mio par partie, 512 Mio en tout) ;
- `crates/io/src/design/drawing.rs` (`container_kind` : `content` = `drawing`) → le dessin refusé par son nom ;
- `crates/io/src/lib.rs` (`DESIGN_EXTS` : `sc`, `solidcraft`, `solvecraft`) → `EXTENSIONS` ;
- `apps/solidcraft-cli/src/main.rs` (`cmd_run` : `--in`, `--out` par `file.export`, `--quiet` ; une fonction de
  l'historique en échec fait échouer la commande, rien n'est écrit) → `command`, `convert`.
Modifications : réécrit en Python ; l'aperçu est montré quelle que soit la version de SolidCraft qui l'a écrit (il
n'est ni modifié ni mesuré comme une pièce exacte : c'est un maillage) ; les fonctions paramétriques ne sont pas
reconstruites ; les déplacements des occurrences de composants ne sont pas appliqués.
"""
from __future__ import annotations

import atexit
import glob
import hashlib
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from io import BytesIO

import numpy as np

#: extensions d'une conception SolidCraft, la plus récente d'abord
EXTENSIONS = ('.sc', '.solidcraft', '.solvecraft')
CONTAINERS = ('solidcraft-container/1', 'solvecraft-container/1')
PREVIEW = 'solidcraft-preview/1'
MESH_MAGIC = b'SCMESH01'
MAX_ENTRIES = 10_000
MAX_DESIGN = 256 << 20                               # fichier et partie (Mio)
MAX_EXPANDED = 512 << 20                             # charges résolues en tout
MAX_PREVIEW_TRIANGLES = 100_000
_BLOB = re.compile(r'blobs/([0-9a-f]{64})\.([a-z0-9]+)')
#: réglage : chemin de solidcraft-cli (vide : cherché) ; variable d'environnement qui l'interdit (essais)
SETTING = 'import/solidcraft'
NO_CLI_ENV = 'VECTORDRIVE_NO_SOLIDCRAFT'
CLI_TIMEOUT = 600.0
#: le lancement du programme (remplaçable par les essais : jamais le vrai SolidCraft)
POPEN = subprocess.Popen
_cache: dict = {}                                    # (chemin, date, taille) → STEP converti
_cache_dir: list = []


class DesignError(ValueError):
    """Conception SolidCraft refusée : le message dit pourquoi."""


@dataclass
class Design:
    name: str = ''
    format: str = ''
    container: bool = False
    meshes: list = field(default_factory=list)       # [(nom, triangles (n, 3, 3), couleur 0..1 ou None)]
    steps: list = field(default_factory=list)        # [(nom de la fonction, texte STEP)]
    preview: list = field(default_factory=list)      # maillages de l'aperçu enregistré, même forme que `meshes`
    skipped: list = field(default_factory=list)      # [(nom, type)] des fonctions non reconstruites
    notes: list = field(default_factory=list)

    def shown(self) -> str:
        """Ce qui sera montré : 'apercu' ou 'imports'."""
        return 'apercu' if self.preview else 'imports'


def is_design(data: bytes) -> bool:
    """Conteneur (zip) ou JSON qui ressemble à une conception SolidCraft."""
    return data[:4] == b'PK\x03\x04' or data.lstrip()[:1] == b'{'


def decode_mesh(data: bytes) -> tuple:
    """Blob `SCMESH01` → (sommets (k, 3) f64, triangles (m, 3) int)."""
    if data[:8] != MESH_MAGIC:
        raise DesignError('SolidCraft : maillage d\'une version inconnue')
    if len(data) < 24:
        raise DesignError('SolidCraft : maillage tronqué')
    n_pos, n_idx = struct.unpack_from('<QQ', data, 8)
    middle = 24 + 8 * n_pos
    if middle + 4 * n_idx != len(data) or n_pos % 3 or n_idx % 3:
        raise DesignError('SolidCraft : longueurs du maillage incohérentes')
    P = np.frombuffer(data, '<f8', n_pos, 24).reshape(-1, 3)
    T = np.frombuffer(data, '<u4', n_idx, middle).reshape(-1, 3).astype(np.int64)
    _check(P, T)
    return P.astype(float), T


def _check(P, T) -> None:
    if not np.isfinite(P).all() or (len(P) and np.abs(P).max() > 1e9):
        raise DesignError('SolidCraft : coordonnées du maillage non finies ou hors bornes')
    if len(T) and (T.min() < 0 or T.max() >= len(P)):
        raise DesignError('SolidCraft : un triangle désigne un sommet absent')


def _rgb(c):
    try:
        v = tuple(float(x) for x in c)[:3]
    except (TypeError, ValueError):
        return None
    return v if len(v) == 3 and all(0.0 <= x <= 1.0 for x in v) else None


class _Package:
    """Lecture bornée du conteneur : parties en mémoire, jamais extraites sur le disque."""

    def __init__(self, data: bytes):
        try:
            self.z = zipfile.ZipFile(BytesIO(data))
        except zipfile.BadZipFile as ex:
            raise DesignError(f'SolidCraft : conteneur illisible ({ex})') from None
        infos = self.z.infolist()
        if len(infos) > MAX_ENTRIES:
            raise DesignError('SolidCraft : trop d\'entrées dans le conteneur')
        self.names: dict = {}
        total = 0
        for i in infos:
            n = i.filename
            if n in self.names or n.startswith('/') or '\\' in n or '..' in n.split('/'):
                raise DesignError(f'SolidCraft : entrée refusée « {n[:80]} »')
            if i.file_size > MAX_DESIGN:
                raise DesignError(f'SolidCraft : partie trop grosse ({n[:80]})')
            total += i.file_size
            self.names[n] = i
        if total > MAX_EXPANDED + MAX_DESIGN:
            raise DesignError('SolidCraft : conteneur trop gros une fois décompressé')
        self.hydrated = 0
        self.cache: dict = {}

    def part(self, name: str, limit: int = MAX_DESIGN) -> bytes:
        info = self.names.get(name)
        if info is None:
            raise DesignError(f'SolidCraft : partie « {name} » absente')
        if info.file_size > limit:
            raise DesignError(f'SolidCraft : partie « {name} » trop grosse')
        return self.z.read(info)

    def has(self, name: str) -> bool:
        return name in self.names

    def blob(self, ref, ext: str) -> bytes:
        m = _BLOB.fullmatch(ref) if isinstance(ref, str) else None
        if m is None or m.group(2) != ext:
            raise DesignError('SolidCraft : référence de blob invalide')
        if ref not in self.cache:
            data = self.part(ref)
            if hashlib.sha256(data).hexdigest() != m.group(1):
                raise DesignError(f'SolidCraft : empreinte fausse pour {ref}')
            self.cache[ref] = data
        data = self.cache[ref]
        self.hydrated += len(data)                    # références répétées comprises
        if self.hydrated > MAX_EXPANDED:
            raise DesignError('SolidCraft : charges résolues trop grosses')
        return data


def _preview(pkg: _Package, document: bytes) -> list:
    """Maillages de l'aperçu enregistré, ou [] (absent, périmé ou abîmé : on s'en passe)."""
    if not (pkg.has('cache/preview.json') and pkg.has('cache/preview.bin')):
        return []
    try:
        man = json.loads(pkg.part('cache/preview.json', 65_536))
        data = pkg.part('cache/preview.bin', 8 << 20)
        if man.get('format') != PREVIEW or man.get('document') != hashlib.sha256(document).hexdigest() \
                or man.get('payload') != hashlib.sha256(data).hexdigest():
            return []
        out, end, count = [], 0, 0
        entries = man.get('meshes')
        if not isinstance(entries, list) or not 0 < len(entries) <= 1024:
            return []
        for e in entries:
            off, ln = int(e['offset']), int(e['length'])
            if off != end:
                return []
            end = off + ln
            P, T = decode_mesh(data[off:end])
            count += len(T)
            if count > MAX_PREVIEW_TRIANGLES:
                return []
            out.append((str(e.get('name') or '')[:1024], P[T], _rgb(e.get('color')) if e.get('color') else None))
        return out if end == len(data) else []
    except (DesignError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return []


def _meshes_of(feature: dict, pkg) -> list:
    out = []
    for k, mesh in enumerate(feature.get('meshes') or []):
        if not isinstance(mesh, dict):
            raise DesignError('SolidCraft : maillage illisible')
        name = str(mesh.get('name') or feature.get('name') or f'Mesh{k + 1}')
        pos, tri = mesh.get('positions') or [], mesh.get('triangles') or []
        if mesh.get('mesh_blob') is not None:
            if pkg is None or pos or tri:
                raise DesignError('SolidCraft : maillage à la fois dans le document et dans un blob')
            P, T = decode_mesh(pkg.blob(mesh['mesh_blob'], 'mesh'))
        else:
            if len(pos) % 3 or len(tri) % 3:
                raise DesignError('SolidCraft : maillage aux longueurs incohérentes')
            P = np.asarray(pos, dtype=float).reshape(-1, 3)
            T = np.asarray(tri, dtype=np.int64).reshape(-1, 3)
            _check(P, T)
        if len(T):
            out.append((name, P[T], _rgb(mesh['color']) if mesh.get('color') else None))
    return out


def read_design(data: bytes, name: str = '') -> Design:
    """Ce que VectorDrive lit d'une conception SolidCraft (conteneur ou JSON)."""
    try:
        return _read_design(data, name)
    except DesignError:
        raise
    except (ValueError, OverflowError, TypeError, IndexError, KeyError, AttributeError, RecursionError,
            zipfile.BadZipFile, EOFError, struct.error) as ex:
        raise DesignError(f'SolidCraft : conception illisible ({type(ex).__name__} : {ex})') from None


def _read_design(data: bytes, name: str) -> Design:
    if len(data) > MAX_DESIGN:
        raise DesignError(f'SolidCraft : fichier trop gros ({len(data) >> 20} Mo)')
    d = Design(name=name)
    pkg = None
    if data[:4] == b'PK\x03\x04':
        pkg = _Package(data)
        try:
            box = json.loads(pkg.part('container.json', 4096))
        except json.JSONDecodeError:
            raise DesignError('SolidCraft : container.json illisible') from None
        if not isinstance(box, dict) or box.get('format') not in CONTAINERS:
            raise DesignError('SolidCraft : version de conteneur inconnue')
        if box.get('content') == 'drawing':
            raise DesignError('Ce fichier est un dessin SolidCraft (mise en plan), pas une pièce : l’exporter en DXF '
                              'depuis SolidCraft')
        if box.get('content') is not None:
            raise DesignError(f'SolidCraft : contenu inconnu « {box.get("content")} »')
        document = pkg.part('document.json')
        d.container = True
        d.preview = _preview(pkg, document)
    else:
        document = data
    try:
        doc = json.loads(document.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise DesignError('Ce fichier n’est pas une conception SolidCraft (JSON illisible)') from None
    if not isinstance(doc, dict) or not isinstance(doc.get('features', []), list):
        raise DesignError('Ce fichier n’est pas une conception SolidCraft')
    fmt = doc.get('format')
    if isinstance(fmt, str) and fmt.startswith('solidcraft-drawing/'):
        raise DesignError('Ce fichier est un dessin SolidCraft (mise en plan), pas une pièce : l’exporter en DXF '
                          'depuis SolidCraft')
    if fmt is not None and not (isinstance(fmt, str) and re.fullmatch(r'(solidcraft|solvecraft)/\d+', fmt)):
        raise DesignError(f'Ce fichier n’est pas une conception SolidCraft (format « {str(fmt)[:40]} »)')
    if 'features' not in doc:
        raise DesignError('Ce fichier n’est pas une conception SolidCraft (pas d’historique)')
    d.format = fmt or 'solidcraft/1'
    d.name = str(doc.get('name') or name)
    marker = doc.get('marker')
    features = doc['features'][:marker] if isinstance(marker, int) and marker >= 0 else doc['features']
    for f in features:
        if not isinstance(f, dict) or f.get('suppressed'):
            continue
        kind = f.get('type')
        if kind == 'import':
            step = f.get('step') or ''
            if f.get('step_blob') is not None:
                if pkg is None or step:
                    raise DesignError('SolidCraft : STEP à la fois dans le document et dans un blob')
                step = pkg.blob(f['step_blob'], 'step').decode('utf-8', errors='replace')
            if step.strip():
                d.steps.append((str(f.get('name') or f.get('file') or 'STEP'), step))
        elif kind == 'mesh_import':
            d.meshes += _meshes_of(f, pkg)
        else:
            d.skipped.append((str(f.get('name') or kind), str(kind)))
    if d.preview:
        d.notes.append(f'SolidCraft : aperçu enregistré montré ({len(d.preview)} corps, maillage)')
    elif d.skipped:
        kinds = sorted({k for _n, k in d.skipped})
        d.notes.append(f'SolidCraft : {len(d.skipped)} fonction(s) de l’historique non reconstruite(s) '
                       f'({", ".join(kinds[:6])}{" …" if len(kinds) > 6 else ""}) : pour voir la pièce entière, '
                       f'installer SolidCraft sur ce poste (VectorDrive la lui demande) ou l’exporter en STEP ou en '
                       f'3MF depuis SolidCraft')
    return d


def read_path(path) -> Design:
    p = pathlib.Path(path)
    data = p.read_bytes()
    if not is_design(data):
        raise DesignError(f'Ce fichier n’est pas une conception SolidCraft : {p.name}')
    return read_design(data, p.stem)


# --- SolidCraft installé : la pièce entière en STEP ---------------------------------------------------------------
def _settings(settings):
    if settings is not None:
        return settings
    try:
        from ..portable import settings as _s
        return _s()
    except Exception:                                    # pragma: no cover - réglages illisibles
        return None


def _usual_places() -> list:
    out = []
    for var in ('ProgramFiles', 'ProgramW6432', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
        root = os.environ.get(var)
        if root:
            out += glob.glob(os.path.join(root, 'SolidCraft', 'solidcraft-cli.exe'))
            out += glob.glob(os.path.join(root, 'Programs', 'SolidCraft', 'solidcraft-cli.exe'))
    out.append('/Applications/SolidCraft.app/Contents/MacOS/solidcraft-cli')        # macOS
    return out


def find(settings=None) -> str:
    """Chemin de solidcraft-cli : le réglage, puis le chemin du système, puis Program Files\\SolidCraft ; '' s'il
    n'y est pas (ou si `VECTORDRIVE_NO_SOLIDCRAFT` est posée : les essais ne lancent jamais le vrai programme)."""
    if os.environ.get(NO_CLI_ENV):
        return ''
    s = _settings(settings)
    chosen = str(s.value(SETTING, '') or '').strip().strip('"') if s is not None else ''
    if chosen and os.path.isfile(chosen) and _program(chosen):
        return chosen
    found = shutil.which('solidcraft-cli')
    if found and _program(found) and not (os.name == 'nt'
                                          and os.path.dirname(os.path.abspath(found)) == os.getcwd()):
        return found                                     # (sous Windows, jamais celui du dossier courant)
    return next((p for p in _usual_places() if os.path.isfile(p) and _program(p)), '')


def _program(path: str) -> bool:
    """Sous Windows, un .exe seulement (jamais un .bat ou un .cmd, que l'interpréteur de commandes lirait)."""
    return os.name != 'nt' or str(path).lower().endswith('.exe')


def command(exe: str, src: str, dst: str) -> list:
    """La conception reconstruite et écrite en STEP, sans fenêtre ni sortie (une fonction en échec : rien d'écrit)."""
    return [exe, 'run', '--in', str(src), '--out', str(dst), '--quiet']


def _store() -> pathlib.Path:
    if not _cache_dir or not pathlib.Path(_cache_dir[0]).is_dir():
        _cache_dir[:] = [tempfile.mkdtemp(prefix='vd_sc_')]
        atexit.register(shutil.rmtree, _cache_dir[0], True)
    return pathlib.Path(_cache_dir[0])


def convert(path, settings=None, *, timeout: float = CLI_TIMEOUT):
    """STEP de la pièce entière écrit par SolidCraft (gardé le temps de la session, tant que la conception ne change
    pas), ou None sans SolidCraft sur le poste. Échec de SolidCraft : DesignError (sa raison)."""
    exe = find(settings)
    if not exe:
        return None
    p = pathlib.Path(path).resolve()
    st = p.stat()
    key = (os.path.normcase(str(p)), st.st_mtime_ns, st.st_size)
    got = _cache.get(key)
    if isinstance(got, DesignError):                     # déjà en échec ou en délai, conception inchangée : pas relancé
        raise got
    if got is not None and pathlib.Path(got).is_file():
        return got
    dst = _store() / (hashlib.sha1(repr(key).encode('utf-8')).hexdigest()[:16] + '.step')
    try:
        _run(exe, p, dst, timeout)
    except DesignError as ex:
        _cache[key] = ex
        if dst.exists():
            dst.unlink()
        raise
    except BaseException:                                # Annuler (progress) : rien gardé, relancé la prochaine fois
        if dst.exists():
            dst.unlink()
        raise
    _cache[key] = str(dst)
    return str(dst)


def _text(data) -> str:
    if not data:
        return ''
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return data.decode('mbcs' if os.name == 'nt' else 'latin-1', errors='replace')


def _run(exe: str, src: pathlib.Path, dst: pathlib.Path, timeout: float) -> None:
    """solidcraft-cli, sans fenêtre ni entrée ; Annuler (progress) l'arrête ; un code de retour ≠ 0, un délai dépassé
    ou un STEP vide : DesignError, et le STEP éventuellement entamé n'est jamais lu."""
    import time
    from ..core import progress
    from . import dwg
    if dst.exists():
        dst.unlink()                                     # un STEP d'avant ne passe jamais pour celui-ci
    progress.check()
    try:
        proc = POPEN(command(exe, str(src), str(dst)), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                     startupinfo=dwg._hidden())
    except OSError as ex:
        raise DesignError(f'SolidCraft (solidcraft-cli) n’a pas pu démarrer ({ex})') from ex
    t0 = time.monotonic()
    try:
        while True:
            try:
                _o, err = proc.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                progress.check()                         # Annuler : SolidCraft est arrêté
                if time.monotonic() - t0 > timeout:
                    raise DesignError(f'SolidCraft (solidcraft-cli) ne répond pas après {int(timeout)} s') from None
    except BaseException:
        proc.kill()
        try:
            proc.communicate(timeout=10)
        except Exception:                                # noqa: BLE001 — arrêté quoi qu'il arrive
            pass
        raise
    why = ' '.join(_text(err).split())[-300:]
    if proc.returncode != 0:
        raise DesignError(f'SolidCraft n’a pas reconstruit la pièce (code {proc.returncode}) {why}'.strip())
    if not dst.is_file() or dst.stat().st_size == 0:
        raise DesignError(f'SolidCraft n’a pas écrit de STEP {why}'.strip())


def _whole(p, d: Design, settings=None):
    """(STEP de SolidCraft ou None, note) : demandé seulement si l'historique a des fonctions à reconstruire."""
    if not d.skipped:
        return None, ''
    try:
        step = convert(p, settings)
    except DesignError as ex:
        return None, f'{ex} : ce que la conception garde est montré à la place'
    if step is None:
        return None, ''
    return step, f'SolidCraft : pièce entière reconstruite par {pathlib.Path(find(settings)).name}, lue en STEP'


def load_model(path, settings=None):
    """Model3D (io.model3d) de la conception : la pièce entière par SolidCraft s'il est installé, sinon l'aperçu
    enregistré, sinon les imports STEP et maillés."""
    p = pathlib.Path(path)
    d = read_path(p)
    return _model(p, d, *_whole(p, d, settings))


def _model(p, d: Design, step, note: str):
    from . import mesh_exchange as MX
    from . import model3d
    if step is not None:
        m = model3d.from_step(step)
        m.name, m.notes = p.name, [note] + list(m.notes)
        return m
    if note:
        d.notes.insert(0, note)
    meshes = d.preview or d.meshes
    bodies = [MX.Body(n, T, None, c) for n, T, c in meshes]
    models = []
    if bodies:
        models.append(MX.model_of(bodies, p.name))
    if not d.preview and d.steps:
        tmp = tempfile.mkdtemp(prefix='vd_sc_')
        try:
            for k, (_name, text) in enumerate(d.steps):
                f = pathlib.Path(tmp) / f'import{k + 1}.step'
                f.write_text(text, encoding='utf-8')
                models.append(model3d.from_step(f))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if not models:
        raise DesignError('SolidCraft : rien à montrer sans SolidCraft (ni aperçu enregistré, ni import STEP ou '
                          'maillé) : installer SolidCraft sur ce poste, ou exporter la pièce en STEP ou en 3MF depuis '
                          'SolidCraft')
    m = models[0] if len(models) == 1 else _merged(models)
    m.name = p.name
    m.notes = list(d.notes) + list(m.notes)
    return m


def _merged(models: list):
    """Plusieurs Model3D en un : corps à la suite, faces des STEP renumérotées."""
    from . import model3d
    tris, cols, segs, owner, names, faces, kinds = [], [], [], [], [], [], []
    described = any(m.face_kinds for m in models)        # un STEP décrit ses faces ; des maillages seuls : non
    face0 = 0
    for m in models:
        b = m.body_ids()
        tris.append(m.triangles)
        cols.append(m.colors)
        segs.append(np.asarray(m.segments, np.float32).reshape(-1, 2, 3))
        owner.append(np.asarray(b, np.int64) + len(names))
        names += [m.body_name(k) for k in range(m.body_count())]
        f = m.face_ids()
        faces.append(np.asarray(f, np.int64) + face0)
        kinds += list(m.face_kinds) if len(m.face_kinds) == m.face_count() else [{} for _ in range(m.face_count())]
        face0 += m.face_count()
    return model3d.Model3D(np.concatenate(tris), np.concatenate(cols), np.concatenate(segs), '', [],
                           len(names), sum(m.faces for m in models), np.concatenate(faces), kinds if described else [],
                           np.concatenate(owner), names)


def read(path, settings=None):
    """Conception SolidCraft → vue de dessus : celle du STEP de SolidCraft s'il est installé (vrais arcs), sinon
    celle des maillages (comme un STL) ; la pièce entière reste pour la vue 3D."""
    from . import mesh3d
    p = pathlib.Path(path)
    d = read_path(p)
    step, note = _whole(p, d, settings)
    if step is not None:
        from . import step as stepio
        doc = stepio.read(step)
        doc.report = [note] + list(doc.report)
        doc.source_path, doc.source_format = str(p), 'solidcraft'
        return doc
    m = _model(p, d, step, note)
    doc = mesh3d.top_view(np.asarray(m.triangles, float), p.name)
    doc.report = list(doc.report) + list(m.notes)
    doc.source_path, doc.source_format = str(p), 'solidcraft'
    return doc
