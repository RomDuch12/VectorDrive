"""Pièces maillées 3MF et OBJ, lues et écrites comme SolidCraft les écrit et les lit.

Lecture (pièce entière pour la vue 3D, vue de dessus pour le dessin, comme un STL) :

* **3MF** (3D Manufacturing Format, Core 1.3) : chaque élément de la construction (`<build><item>`) devient un corps,
  ses composants mis à plat avec leurs transformations, converti en millimètres ; les composants et éléments qui
  désignent un objet d'une autre partie du paquet (`p:path`, extension Production des trancheurs) sont suivis ;
  nom de l'objet gardé, couleur des matériaux de base (`basematerials`, aussi par triangle) ;
* **OBJ** (Wavefront) : un corps par objet (`o`, sinon groupe `g`), polygones en éventail, indices négatifs comptés
  depuis la fin, couleurs `Kd` du fichier .mtl voisin (`mtllib`, `usemtl`) ; lignes illisibles comptées, pas fatales.

Écriture (« Enregistrer sous », « Exporter » : le dessin en volume, comme STL et 3D XML) : un objet par corps (volumes,
reliefs, formes fermées tirées de l'épaisseur), nommé, en millimètres ; 3MF : sommets partagés, couleur du corps en
matériau de base ; OBJ : `o` par corps, sommets partagés.

Repris de SolidCraft (tangency-labs/solidcraft, © 2026 SolidCraft contributors) — MIT OR Apache-2.0, utilisé sous MIT
(texte : `licences/solidcraft-LICENSE-MIT.txt`) :
- `crates/io/src/threemf.rs` : `model_xml_parts` et `write_3mf_parts` (l. 262-394 : `[Content_Types].xml`,
  `_rels/.rels`, `3D/3dmodel.model` en millimètres, matériaux de base, un objet et un élément de construction par
  corps) → `write_3mf` ; `parse_xf`, `in_mm`, `apply`, `compose`, `det`, `unit_mm`, `color` (l. 466-574 : matrice
  3 × 4 en lignes, translation à l'unité du modèle, retournement des triangles d'une matrice miroir) → `_xf`,
  `_compose`, `UNITS`, `_color` ; `parse_model` et `flatten` (l. 582-869 : objets, composants, parties `p:path`,
  boucles et profondeur bornées, seuls les éléments de construction du modèle racine) → `read_3mf` ; bornes
  (`MAX_3MF_BYTES`, `MAX_ENTRIES`, `MAX_ELEMENTS`, `MAX_COMPONENT_DEPTH`) ;
- `crates/io/src/obj.rs` : `read_obj` (l. 15-117 : `v`, `f` sous toutes ses formes, indices négatifs, un corps par `o`,
  `g` seulement sans `o`, éventail, lignes illisibles comptées) → `read_obj`.
Modifications : réécrit en Python et numpy (triangles à plat par corps, pas d'indices gardés) ; couleurs `Kd` du .mtl
lues en plus ; noms des trancheurs (réglages Bambu Studio) non lus ; en écriture, sommets soudés à l'identique.
"""
from __future__ import annotations

import pathlib
import re
import urllib.parse
from array import array
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from io import BytesIO

import numpy as np

#: extensions lues et écrites ici
EXTENSIONS = ('.3mf', '.obj')
#: fichier 3MF le plus gros lu (octets) ; partie décompressée la plus grosse (une bombe zip s'arrête là)
MAX_3MF_BYTES = 512 << 20
MAX_PART = 1 << 30
MAX_ENTRIES = 10_000
#: SolidCraft : 20 millions de sommets ou de triangles et 1 Gio de parties modèle pour tout le paquet ; en Python,
#: plus bas (chaque élément XML coûte des microsecondes et de la mémoire) : sommets et triangles lus, toutes parties
#: comprises, puis triangles placés par la construction ; octets décompressés de toutes les parties modèle ensemble
MAX_ELEMENTS = 3_000_000
MAX_MODEL_BYTES = 192 << 20
MAX_COMPONENT_DEPTH = 16
#: OBJ le plus gros lu (texte : chaque ligne coûte en Python)
MAX_OBJ_BYTES = 256 << 20
#: 3MF ou OBJ plus gros : ni vignette ni fiche d'office dans la bibliothèque (ouvert, il est lu) ; pour un 3MF, aussi
#: ce que ses parties annoncent une fois décompressées (un petit zip peut contenir beaucoup)
THUMB_BYTES = 24 << 20
THUMB_UNPACKED = 32 << 20
CORE_NS = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
MODEL_REL = 'http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel'
#: « 3MF with face tags » de SolidCraft, version 1 (`docs/formats/3mf-face-tags.md`) : la face B-rep de chaque
#: triangle (`ft:face`) et le nombre de faces du corps (`ft:faces`) ; un autre espace de noms : sans faces
FACE_TAGS_NS = 'https://github.com/bherbruck/solidcraft/formats/3mf-face-tags/2026/10'
_FT_FACE = f'{{{FACE_TAGS_NS}}}face'
#: unité du modèle 3MF → millimètres
UNITS = {'micron': 1e-3, 'millimeter': 1.0, 'centimeter': 10.0, 'inch': 25.4, 'foot': 304.8, 'meter': 1000.0}
IDENTITY = np.array([[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0], [0, 0, 0]])     # 3MF : trois lignes de rotation, la translation


@dataclass
class Body:
    """Un corps lu : triangles à plat (n, 3, 3) en mm, couleur de chacun (n, 3) ou None, nom."""
    name: str
    triangles: np.ndarray
    colors: np.ndarray | None = None
    color: tuple | None = None                       # couleur du corps (0..1), sinon None
    faces: np.ndarray | None = None                  # face d'origine de chaque triangle (3MF « face tags »), sinon None


@dataclass
class Read:
    bodies: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


class MeshFileError(ValueError):
    """Fichier 3MF ou OBJ refusé : le message dit pourquoi."""


class _TooBig(MeshFileError):
    """Un plafond du paquet entier (octets, sommets et triangles) : tout le fichier est refusé, pas une seule pièce."""


# --- 3MF : lecture ------------------------------------------------------------------------------------------------
def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def _attr(el, name: str):
    """Attribut par son nom local (`path` de l'espace Production, `id`…)."""
    for k, v in el.attrib.items():
        if _local(k) == name:
            return v
    return None


def _color(text) -> tuple | None:
    """'#RRGGBB' ou '#RRGGBBAA' → (r, g, b) 0..1."""
    h = (text or '').strip().lstrip('#')
    if len(h) not in (6, 8) or not re.fullmatch(r'[0-9A-Fa-f]+', h):
        return None
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _xf(text, unit: float) -> np.ndarray:
    """Transformation 3MF (12 nombres, lignes) → (4, 3), translation en mm."""
    if text is None:
        return IDENTITY.copy()
    try:
        v = [float(t) for t in text.split()]
    except ValueError:
        raise MeshFileError(f'3MF : transformation illisible « {text[:60]} »') from None
    if len(v) != 12 or not all(np.isfinite(v)) or max(abs(x) for x in v) >= 1e12:
        raise MeshFileError(f'3MF : transformation de {len(v)} nombres')
    m = np.array(v, dtype=float).reshape(4, 3)
    m[3] *= unit
    return m


def _compose(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """`a` puis `b` (lignes : p' = p·R + t)."""
    out = np.empty((4, 3))
    out[:3] = a[:3] @ b[:3]
    out[3] = a[3] @ b[:3] + b[3]
    return out


def _part_key(name: str) -> str:
    """Nom d'une partie du paquet : échappements %XX décodés, sans « / » de tête, en minuscules."""
    return urllib.parse.unquote(name or '').lstrip('/').lower()


def _no_dtd(data: bytes, what: str) -> None:
    """Aucune déclaration de type ni d'entité, où qu'elle soit (expansion d'entités, entités externes)."""
    if b'<!DOCTYPE' in data or b'<!ENTITY' in data:
        raise MeshFileError(f'3MF : {what} avec une DTD (refusé)')


class _Model:
    def __init__(self):
        self.objects: dict = {}                      # id → {'name', 'V', 'T', 'mat', 'tmat', 'comps'}
        self.materials: dict = {}                    # id de groupe → [couleur ou None]
        self.build: list = []                        # [(partie ou None, id, xf)]


_LEAVES = ('vertex', 'triangle', 'base', 'component', 'item')


def _parse_model(data: bytes, root: bool, budget: list | None = None) -> _Model:
    """Une partie modèle. `budget` : [sommets et triangles encore permis] partagé par toutes les parties du paquet."""
    _no_dtd(data, 'modèle')
    if budget is None:
        budget = [MAX_ELEMENTS]
    # compte rapide (en C) avant d'analyser : au moins autant de mots que d'éléments ; au-delà, refus immédiat
    if data.count(b'vertex') + data.count(b'triangle') > budget[0] + 2 * data.count(b'triangles') + 64:
        budget[0] = -1
        raise MeshFileError(f'3MF : plus de {MAX_ELEMENTS} sommets et triangles (lecture arrêtée)')
    m = _Model()
    unit = 1.0
    cur = None
    cur_mat = None
    elements = 0
    seen = False
    stack: list = []
    verts = array('d')                                # à plat : 8 octets par nombre, pas un tuple par sommet
    tris = array('q')
    tmat: list = []
    tface = array('q')
    try:
        for ev, el in ET.iterparse(BytesIO(data), events=('start', 'end')):
            tag = _local(el.tag)
            if ev == 'end':
                stack.pop()
                if tag == 'object' and cur is not None:
                    oid, o = cur
                    V = np.frombuffer(verts, dtype=float).reshape(-1, 3) * unit
                    if not np.isfinite(V).all():
                        raise MeshFileError(f'3MF : objet {oid} : sommet non fini (inf, nan)')
                    o['V'] = V
                    o['T'] = np.frombuffer(tris, dtype=np.int64).reshape(-1, 3).copy()
                    o['tmat'] = tmat if any(t is not None for t in tmat) else None
                    o['F'] = None
                    nt = len(o['T'])
                    if nt and len(tface) == nt:          # tous marqués, sinon aucun ; renumérotés 0..k-1
                        u, inv = np.unique(np.frombuffer(tface, dtype=np.int64), return_inverse=True)
                        o['F'], o['nfaces'] = np.asarray(inv, np.int64).reshape(-1), len(u)
                    m.objects[oid] = o
                    cur, verts, tris, tmat, tface = None, array('d'), array('q'), [], array('q')
                elif tag == 'basematerials':
                    cur_mat = None
                if tag in _LEAVES and stack:             # l'élément lu sort de l'arbre : la mémoire reste bornée
                    del stack[-1][:]
                continue
            stack.append(el)
            if len(stack) > 256:
                raise MeshFileError('3MF : XML imbriqué sur plus de 256 niveaux')
            elements += 1
            if elements > 2 * MAX_ELEMENTS:
                raise MeshFileError('3MF : modèle trop grand')
            a = el.attrib
            if tag == 'model':
                seen = True
                u = a.get('unit')
                if u is not None:
                    if u not in UNITS:
                        raise MeshFileError(f'3MF : unité inconnue « {u} »')
                    unit = UNITS[u]
            elif tag == 'basematerials':
                gid = int(a['id'])
                m.materials[gid] = []
                cur_mat = gid
            elif tag == 'base' and cur_mat is not None:
                m.materials[cur_mat].append(_color(a.get('displaycolor')))
            elif tag == 'object':
                pid = a.get('pid')
                mat = (int(pid), int(a.get('pindex', '0') or 0)) if pid is not None else None
                # `ft:faces` non lu : les numéros de `ft:face` sont renumérotés 0..k-1 (un numéro démesuré ne coûte rien)
                cur =(int(a['id']), {'name': a.get('name', ''), 'mat': mat, 'comps': [], 'nfaces': 0})
            elif tag == 'vertex':
                if cur is None:
                    raise MeshFileError('3MF : sommet hors d\'un objet')
                verts.extend((float(a['x']), float(a['y']), float(a['z'])))
                budget[0] -= 1
                if budget[0] < 0:
                    raise MeshFileError(f'3MF : plus de {MAX_ELEMENTS} sommets et triangles (lecture arrêtée)')
            elif tag == 'triangle':
                if cur is None:
                    raise MeshFileError('3MF : triangle hors d\'un objet')
                tris.extend((int(a['v1']), int(a['v2']), int(a['v3'])))
                p1 = a.get('p1')
                tmat.append((int(a.get('pid', cur[1]['mat'][0] if cur[1]['mat'] else -1)), int(p1))
                            if p1 is not None else None)
                ft = a.get(_FT_FACE)
                if ft is not None and int(ft) >= 0:
                    tface.append(int(ft))
                budget[0] -= 1
                if budget[0] < 0:
                    raise MeshFileError(f'3MF : plus de {MAX_ELEMENTS} sommets et triangles (lecture arrêtée)')
            elif tag == 'component':
                if cur is None:
                    raise MeshFileError('3MF : composant hors d\'un objet')
                cur[1]['comps'].append((_attr(el, 'path'), int(a['objectid']), _xf(a.get('transform'), unit)))
            elif tag == 'item' and root:
                m.build.append((_attr(el, 'path'), int(a['objectid']), _xf(a.get('transform'), unit)))
    except ET.ParseError as ex:
        raise MeshFileError(f'3MF : XML du modèle illisible ({ex})') from None
    except (KeyError, ValueError, OverflowError, TypeError) as ex:
        if isinstance(ex, MeshFileError):
            raise
        raise MeshFileError(f'3MF : attribut manquant ou illisible ({type(ex).__name__} : {ex})') from None
    if not seen:
        raise MeshFileError('3MF : pas d\'élément <model>')
    return m


def _root_model(z: zipfile.ZipFile, names: dict) -> str:
    """La partie du modèle racine, d'après `_rels/.rels` (sinon `3D/3dmodel.model`)."""
    info = names.get('_rels/.rels')
    if info is not None and info.file_size <= 1 << 20:
        data = z.read(info)
        _no_dtd(data, 'relations')
        try:
            for el in ET.fromstring(data).iter():
                if _local(el.tag) == 'Relationship' and (el.get('Type') or '').endswith('/3dmodel'):
                    return _part_key(el.get('Target', ''))
        except ET.ParseError:
            pass
    return '3d/3dmodel.model'


def read_3mf(data: bytes) -> Read:
    """Corps d'un paquet 3MF (un par élément de construction du modèle racine), en mm."""
    try:
        return _read_3mf(data)
    except MeshFileError:
        raise
    except (ValueError, OverflowError, TypeError, IndexError, zipfile.BadZipFile, EOFError) as ex:
        raise MeshFileError(f'3MF illisible ({type(ex).__name__} : {ex})') from None


def _read_3mf(data: bytes) -> Read:
    if len(data) > MAX_3MF_BYTES:
        raise MeshFileError(f'3MF trop gros ({len(data) >> 20} Mo)')
    try:
        z = zipfile.ZipFile(BytesIO(data))
    except zipfile.BadZipFile as ex:
        raise MeshFileError(f'3MF : ce n\'est pas un paquet zip ({ex})') from None
    infos = z.infolist()
    if len(infos) > MAX_ENTRIES:
        raise MeshFileError('3MF : trop d\'entrées')
    names = {}
    for i in infos:
        if i.file_size > MAX_PART:
            raise MeshFileError(f'3MF : partie trop grosse ({i.filename})')
        names.setdefault(_part_key(i.filename), i)
    root = _root_model(z, names)
    out = Read()
    parts: dict = {}
    failed: dict = {}
    left = [MAX_MODEL_BYTES]                         # octets décompressés de toutes les parties modèle ensemble
    budget = [MAX_ELEMENTS]                          # sommets et triangles lus, toutes parties ensemble

    def part(key: str):
        if key in parts:
            return parts[key]
        if key in failed:
            raise MeshFileError(failed[key])
        info = names.get(key)
        if info is None:
            failed[key] = f'3MF : pas de partie « {key} »'
            raise MeshFileError(failed[key])
        # taille annoncée d'abord (refus sans rien décompresser) ; zipfile ne rend jamais plus que cette taille, et une
        # taille mentie s'arrête sur l'erreur de contrôle de la fin
        if info.file_size > left[0]:
            raise _TooBig(f'3MF : parties modèle de plus de {MAX_MODEL_BYTES >> 20} Mo une fois décompressées')
        left[0] -= info.file_size
        try:
            parts[key] = _parse_model(z.read(info), key == root, budget)
        except MeshFileError as ex:
            failed[key] = str(ex)
            if budget[0] < 0:                            # le plafond du paquet : tout le paquet est refusé
                raise _TooBig(str(ex)) from None
            raise
        except (ValueError, OverflowError, TypeError, zipfile.BadZipFile, EOFError) as ex:
            failed[key] = f'3MF : partie « {key} » illisible ({type(ex).__name__} : {ex})'
            raise MeshFileError(failed[key]) from None
        return parts[key]

    rm = part(root)
    total = [0]

    def flatten(key, oid, xf, acc, stack):
        if (key, oid) in stack:
            raise MeshFileError('3MF : des composants se placent l\'un l\'autre en boucle')
        if len(stack) > MAX_COMPONENT_DEPTH:
            raise MeshFileError(f'3MF : composants imbriqués sur plus de {MAX_COMPONENT_DEPTH} niveaux')
        m = part(key)
        o = m.objects.get(oid)
        if o is None:
            raise MeshFileError(f'3MF : objet {oid} absent')
        T = o['T']
        total[0] += max(1, len(T))
        if total[0] > MAX_ELEMENTS:
            raise _TooBig(f'3MF : plus de {MAX_ELEMENTS} triangles une fois les composants placés (lecture arrêtée)')
        if len(T):
            if T.min() < 0 or T.max() >= len(o['V']):
                raise MeshFileError(f'3MF : objet {oid} : un triangle désigne un sommet absent')
            with np.errstate(all='ignore'):
                P = o['V'] @ xf[:3] + xf[3]
            if not np.isfinite(P).all():
                raise MeshFileError(f'3MF : objet {oid} : sommet hors de portée une fois placé')
            tri = P[T]
            if np.linalg.det(xf[:3]) < 0:                # matrice miroir : triangles retournés (dehors gardé)
                tri = tri[:, ::-1]
            own = None
            if o['mat'] is not None:
                g = m.materials.get(o['mat'][0]) or []
                own = g[o['mat'][1]] if 0 <= o['mat'][1] < len(g) else None
            if acc['color'] is None:
                acc['color'] = own
            cols = np.tile(np.array(own if own is not None else (np.nan,) * 3, float), (len(T), 1))
            if o['tmat'] is not None:                    # couleurs par triangle (faces peintes)
                for i, tm in enumerate(o['tmat']):
                    if tm is not None:
                        g = m.materials.get(tm[0]) or []
                        if 0 <= tm[1] < len(g) and g[tm[1]] is not None:
                            cols[i] = g[tm[1]]
            acc['tris'].append(tri)
            acc['cols'].append(cols)
            F = o.get('F')
            if F is not None and acc['faces'] is not None:   # faces B-rep : numérotées à la suite des précédentes
                acc['faces'].append(F + acc['nface'])
                acc['nface'] += o['nfaces']
            else:
                acc['faces'] = None                      # un morceau sans faces : le corps n'en a pas
        stack.append((key, oid))
        for path, cid, cxf in o['comps']:
            flatten(_part_key(path) if path else key, cid, _compose(cxf, xf), acc, stack)
        stack.pop()

    broken: list = []                                    # raisons des éléments de construction illisibles
    for path, oid, xf in rm.build:
        key = _part_key(path) if path else root
        acc = {'tris': [], 'cols': [], 'color': None, 'faces': [], 'nface': 0}
        try:
            try:
                flatten(key, oid, xf, acc, [])
            except (ValueError, OverflowError, TypeError, IndexError) as ex:
                if isinstance(ex, MeshFileError):
                    raise
                raise MeshFileError(f'3MF : élément {oid} illisible ({type(ex).__name__} : {ex})') from None
        except _TooBig:
            raise
        except MeshFileError as ex:                      # comme SolidCraft : cet élément seul, le reste du fichier lu
            out.warnings.append(f'{ex} : élément {oid} laissé de côté')
            broken.append(str(ex))
            continue
        if not acc['tris']:
            continue
        o = (parts.get(key) or rm).objects.get(oid, {})
        T = np.concatenate(acc['tris'])
        C = np.concatenate(acc['cols'])
        if np.isnan(C).all():
            C = None
        faces = np.concatenate(acc['faces']) if acc['faces'] else None
        out.bodies.append(Body(o.get('name', '') or '', T, C, acc['color'], faces))
    if not out.bodies:
        if broken:                                       # tous cassés : le fichier entier refusé, avec la raison
            more = f' (et {len(broken) - 1} autre(s))' if len(broken) > 1 else ''
            raise MeshFileError(f'3MF : aucun élément lisible : {broken[0]}{more}')
        raise MeshFileError('3MF : aucun triangle à construire')
    return out


# --- OBJ : lecture ------------------------------------------------------------------------------------------------
def _mtl_colors(path, names) -> dict:
    """Couleurs `Kd` des fichiers .mtl nommés par `mtllib`, à côté du .obj ; {} si absents."""
    out: dict = {}
    if path is None:
        return out
    base = pathlib.Path(path).parent
    for n in names:
        n = pathlib.PureWindowsPath(n).name              # le nom seul, dans le dossier du .obj : jamais UNC, ni ..
        if n in ('', '.', '..') or not n.lower().endswith('.mtl'):
            continue
        p = base / n
        try:
            if not p.is_file() or p.stat().st_size > 16 << 20:
                continue
            text = p.read_bytes().decode('utf-8', errors='replace')
        except OSError:
            continue
        cur = None
        for line in text.splitlines():
            parts = line.split('#', 1)[0].split()
            if not parts:
                continue
            if parts[0] == 'newmtl' and len(parts) > 1:
                cur = ' '.join(parts[1:])
            elif parts[0] == 'Kd' and cur is not None and len(parts) >= 4:
                try:
                    out[cur] = tuple(min(1.0, max(0.0, float(v))) for v in parts[1:4])
                except ValueError:
                    pass
    return out


def read_obj(data: bytes, default_name: str = '', path=None) -> Read:
    """Corps d'un fichier OBJ : un par objet `o` (sinon groupe `g`), polygones en éventail (les rentrants par leurs
    pointes, `_cut_corners`)."""
    from . import file_check
    if len(data) > MAX_OBJ_BYTES:
        raise MeshFileError(f'OBJ trop gros ({len(data) >> 20} Mo)')
    try:
        return _read_obj(data, default_name, path)
    except (MeshFileError, file_check.UnfitFile):
        raise
    except (ValueError, OverflowError, TypeError, IndexError, MemoryError) as ex:
        raise MeshFileError(f'OBJ illisible ({type(ex).__name__} : {ex})') from None


def _cut_corners(idx: list, verts) -> list:
    """Triangles (indices à plat) d'un polygone : en éventail s'il est convexe, sinon une pointe à la fois ; un éventail
    couvrait le creux d'un polygone rentrant (24/12)."""
    n = len(idx)
    fan = [i for k in range(1, n - 1) for i in (idx[0], idx[k], idx[k + 1])]
    if n == 3:
        return fan
    P = [verts[3 * i:3 * i + 3] for i in idx]
    nx = ny = nz = 0.0                                   # normale de Newell
    for (ax, ay, az), (bx, by, bz) in zip(P, P[1:] + P[:1]):
        nx += (ay - by) * (az + bz)
        ny += (az - bz) * (ax + bx)
        nz += (ax - bx) * (ay + by)
    big = max(abs(nx), abs(ny), abs(nz))
    if not big > 0:
        return fan
    if abs(nz) == big:                                   # à plat dans le plan le plus proche, parcouru en direct
        Q = [(p[0], p[1]) for p in P] if nz > 0 else [(p[1], p[0]) for p in P]
    elif abs(nx) == big:
        Q = [(p[1], p[2]) for p in P] if nx > 0 else [(p[2], p[1]) for p in P]
    else:
        Q = [(p[2], p[0]) for p in P] if ny > 0 else [(p[0], p[2]) for p in P]

    def turn(a, b, c):
        a, b, c = Q[a], Q[b], Q[c]
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    flat = -1e-9 * big
    hollow = [k for k in range(n) if turn(k - 1, k, (k + 1) % n) < flat]
    if not hollow:
        return fan
    left, out, k, missed = list(range(n)), [], 0, 0
    while len(left) > 3 and missed < len(left):
        k %= len(left)
        a, b, c = left[k - 1], left[k], left[(k + 1) % len(left)]
        t = turn(a, b, c)
        corners = (Q[a], Q[b], Q[c])
        if t < flat or (t > -flat and any(
                Q[h] not in corners and turn(a, b, h) >= 0 and turn(b, c, h) >= 0 and turn(c, a, h) >= 0
                for h in hollow)):
            k, missed = k + 1, missed + 1
            continue
        out += (idx[a], idx[b], idx[c])
        del left[k]
        missed = 0
    if len(left) > 3:                                    # polygone croisé : comme avant
        return fan
    return out + [idx[k] for k in left]


#: « # Faces: 12 » en tête d'un OBJ (MeshLab, Open3D, et ceux que VectorDrive écrit)
_OBJ_COUNT = re.compile(r'^#[ \t]*(?:number of )?(?:faces|triangles)[ \t]*:[ \t]*(\d+)[ \t]*$', re.I | re.M)


def _announced(text: str) -> int:
    """Nombre de faces annoncé en tête d'un OBJ, avant tout sommet ; 0 : pas dit, ou dit deux fois."""
    head = re.split(r'^v[ \t]', text[:4096], maxsplit=1, flags=re.M)[0].replace('\r', '')
    got = _OBJ_COUNT.findall(head)
    return int(got[0]) if len(got) == 1 else 0


def _obj_cut(data: bytes, faces: list, count: int, used, broken: bool, after: bool) -> bool:
    """L'OBJ s'arrête-t-il au milieu ? Aucune marque de fin dans ce format. Coupé entre deux lignes, il se reconnaît à
    des sommets après la dernière face (`after`), ou à une peau ouverte dont les derniers sommets
    ne servent à rien. Sinon il faut que sa dernière ligne ne soit pas finie, et qu'il manque quelque chose — elle est
    illisible (`broken`), des sommets que rien n'emploie, ou une peau fermée sauf en un endroit. `faces` : triangles à
    plat de chaque corps ; `count` : sommets lus ; `used` : ceux d'une face, d'un trait, d'un point."""
    if after:
        return True
    whole = data[-1:] in (b'\n', b'\r') or not data.rstrip(b'\0 \t')
    if not whole and (broken or len(used) < count):
        return True
    tail = count - 1 - max(used, default=-1)             # sommets de la fin que rien n'emploie
    if whole and (tail < max(3, count // 100) or len(used) != count - tail):
        return False
    F = np.concatenate([np.frombuffer(t, dtype=np.int64) for t in faces if t]).reshape(-1, 3)
    E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    n = np.unique(E, axis=0, return_counts=True)[1]
    alone = int(np.count_nonzero(n == 1))
    return alone > 0 if whole else 0 < alone <= max(4, len(n) // 10) and 3 * alone < len(n)


def _read_obj(data: bytes, default_name: str, path) -> Read:
    text = data.decode('utf-8', errors='replace')
    if '\\' in text:                                     # ligne coupée par une barre : la suite est sur la suivante
        text = re.sub(r'\\[ \t]*\r?\n', ' ', text)
    verts = array('d')                                # à plat : x, y, z de chaque sommet (nan : ligne illisible)
    objects: list = [[default_name, array('q'), []]]  # [nom, triangles (indices à plat), matériau de chaque triangle]
    bad = before = 0                                     # lignes illisibles, en tout et avant la dernière
    count = lines = last = 0                             # triangles, lignes de face, sommets lus avant la dernière
    named_by_o = False
    mtllibs: list = []
    material = None
    used: set = set()                                    # sommets d'une face, d'un trait ou d'un point
    for raw in text.splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        before = bad
        head, _, rest = line.partition(' ')
        if '\t' in head:                                  # séparés par des tabulations
            head, rest = line.split(None, 1) if len(line.split(None, 1)) == 2 else (line, '')
        if head in ('f', 'l', 'p', 'curv', 'surf'):
            last = len(verts) // 3
            lines += head == 'f'
        if head == 'v':
            c = rest.split()[:3]
            try:
                x, y, z = (float(t) for t in c)
                ok = len(c) == 3 and all(np.isfinite((x, y, z)))
            except ValueError:
                ok = False
            verts.extend((x, y, z) if ok else (np.nan,) * 3)     # la numérotation gardée
            bad += not ok
            if len(verts) > 3 * MAX_ELEMENTS:
                raise MeshFileError(f'OBJ de plus de {MAX_ELEMENTS} sommets')
        elif head in ('o', 'g'):
            name = rest.strip()
            if not name or (head == 'g' and named_by_o):
                continue
            named_by_o |= head == 'o'
            if not objects[-1][1]:
                objects[-1][0] = name                    # un objet vide prend le nom
            else:
                objects.append([name, array('q'), []])
        elif head == 'usemtl':
            material = rest.strip() or None
        elif head == 'mtllib':
            mtllibs += rest.split()
        elif head == 'f':
            n = len(verts) // 3
            idx = []
            for tok in rest.split():
                try:
                    i = int(tok.split('/', 1)[0])
                except ValueError:
                    idx = None
                    break
                i = n + i if i < 0 else i - 1
                if not 0 <= i < n or verts[3 * i] != verts[3 * i]:      # nan : sommet illisible
                    idx = None
                    break
                idx.append(i)
            if idx is None or len(idx) < 3:
                bad += 1
                continue
            used.update(idx)
            tris, mats = objects[-1][1], objects[-1][2]
            tris.extend(_cut_corners(idx, verts))
            mats += [material] * (len(idx) - 2)
            count += len(idx) - 2
            if count > MAX_ELEMENTS:
                raise MeshFileError(f'OBJ de plus de {MAX_ELEMENTS} triangles')
        elif head in ('l', 'p'):                          # fil, point : pas une surface
            for tok in rest.split():
                ref = tok.split('/', 1)[0]
                if ref.lstrip('-').isdigit():
                    used.add(int(ref) - 1 if int(ref) > 0 else len(verts) // 3 + int(ref))
    out = Read()
    if bad:
        out.warnings.append(f'{bad} ligne(s) de sommet ou de face illisible(s), laissée(s) de côté')
    V = np.frombuffer(verts, dtype=float).reshape(-1, 3)
    colors = _mtl_colors(path, mtllibs) if mtllibs else {}
    for name, tris, mats in objects:
        if not tris:
            continue
        T = V[np.frombuffer(tris, dtype=np.int64).reshape(-1, 3)]
        C = None
        if colors and any(mt in colors for mt in mats):
            C = np.array([colors.get(mt, (np.nan,) * 3) for mt in mats], dtype=float)
        own = next((colors[mt] for mt in mats if mt in colors), None)
        out.bodies.append(Body(name, T, C, own))
    from . import file_check
    missing = max(count, lines) < _announced(text)
    if missing and not out.bodies:
        raise file_check.incomplete()
    if not out.bodies:
        if len(V) and data[-1:] not in (b'\n', b'\r') and b'\nf' not in data:    # rien que des sommets, puis plus rien
            raise file_check.incomplete()
        raise MeshFileError('OBJ sans face')
    if missing or _obj_cut(data, [t for _n, t, _m in objects], len(V), used, bad > before,
                           bool(np.isfinite(V[last:]).all(axis=1).any())):
        out.warnings.insert(0, file_check.cut_note())
    return out


def too_big_for_preview(path) -> bool:
    """Trop gros pour une vignette ou une fiche d'office : le fichier (`THUMB_BYTES`) ou, pour un 3MF, la somme des
    tailles décompressées que le répertoire du zip annonce (`THUMB_UNPACKED`, lu sans rien décompresser)."""
    p = pathlib.Path(path)
    try:
        if p.stat().st_size > THUMB_BYTES:
            return True
        if p.suffix.lower() != '.3mf':
            return False
        with zipfile.ZipFile(p) as z:
            infos = z.infolist()
            return len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > THUMB_UNPACKED
    except (OSError, zipfile.BadZipFile, ValueError):
        return False                                     # illisible : la lecture le dira


def read_file(path) -> Read:
    """3MF ou OBJ selon l'extension."""
    p = pathlib.Path(path)
    size = p.stat().st_size
    if size > (MAX_OBJ_BYTES if p.suffix.lower() == '.obj' else MAX_3MF_BYTES):
        raise MeshFileError(f'{p.name} : trop gros ({size >> 20} Mo)')
    data = p.read_bytes()
    if p.suffix.lower() == '.obj':
        return read_obj(data, p.stem, p)
    return read_3mf(data)


# --- modèle 3D et vue de dessus -----------------------------------------------------------------------------------
def model_of(bodies: list, name: str, notes=()):
    """Model3D (io.model3d) des corps : couleurs, un corps par objet, noms gardés, arêtes vives calculées."""
    from . import model3d
    tris, cols, owner, names, faces = [], [], [], [], []
    alu = np.array(model3d.ALU, float)
    tagged = any(b.faces is not None for b in bodies)
    face0 = 0
    for k, b in enumerate(bodies):
        T = np.asarray(b.triangles, float).reshape(-1, 3, 3)
        if not len(T):
            continue
        if tagged:                                       # faces de SolidCraft (3MF « face tags ») gardées telles quelles
            if b.faces is not None and len(b.faces) == len(T):
                f = np.asarray(b.faces, np.int64)
            else:
                from ..core import faces3d
                f = np.asarray(faces3d.segment(T), np.int64)
            faces.append(f + face0)
            face0 += int(f.max()) + 1
        C = np.tile(np.array(b.color if b.color is not None else alu, float), (len(T), 1))
        if b.colors is not None:
            got = np.asarray(b.colors, float).reshape(-1, 3)
            keep = ~np.isnan(got).any(axis=1)
            C[keep] = got[keep]
        tris.append(T)
        cols.append(C)
        owner.append(np.full(len(T), len(names), np.int64))
        names.append(b.name)
    if not tris:
        raise MeshFileError('aucun triangle')
    T = np.concatenate(tris).astype(np.float32)
    return model3d.Model3D(T, np.concatenate(cols).astype(np.float32), model3d.sharp_edges(T.astype(np.float64)),
                           name, list(notes), max(1, len(names)), face0, np.concatenate(faces) if tagged else None, [],
                           np.concatenate(owner), names)


def load_model(path):
    """Model3D d'un fichier 3MF, OBJ ou SolidCraft (.sc)."""
    p = pathlib.Path(path)
    from . import solidcraft
    if p.suffix.lower() in solidcraft.EXTENSIONS:
        return solidcraft.load_model(path)
    got = read_file(p)
    return model_of(got.bodies, p.name, got.warnings)


def read(path):
    """3MF ou OBJ → vue de dessus (comme un STL), pièce entière gardée pour la vue 3D."""
    from . import mesh3d
    p = pathlib.Path(path)
    got = read_file(p)
    T = np.concatenate([np.asarray(b.triangles, float).reshape(-1, 3, 3) for b in got.bodies])
    doc = mesh3d.top_view(T, p.name)
    # les avertissements d'abord : la barre d'état montre la tête du rapport
    doc.report = list(got.warnings) + list(doc.report) + [
        f'{len(got.bodies)} corps : ' + ', '.join(b.name or '—' for b in got.bodies[:8])
        + (' …' if len(got.bodies) > 8 else '')]
    doc.source_path, doc.source_format = str(p), p.suffix.lower().lstrip('.')
    return doc


# --- écriture -----------------------------------------------------------------------------------------------------
def _esc(s: str) -> str:
    return (str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')
            .replace('\n', ' ').replace('\r', ' '))


def _indexed(T) -> tuple:
    """Triangles (n, 3, 3) → sommets uniques (k, 3) et triangles (m, 3), sans triangle dégénéré."""
    T = np.asarray(T, float).reshape(-1, 3, 3)
    V, inv = np.unique(T.reshape(-1, 3), axis=0, return_inverse=True)
    F = np.asarray(inv).reshape(-1, 3)
    keep = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])
    return V, F[keep]


def _num(x: float) -> str:
    return repr(float(x))                             # le plus court qui se relit à l'identique


def _hex(c) -> str:
    r, g, b = (int(round(min(1.0, max(0.0, float(v))) * 255)) for v in tuple(c)[:3])
    return f'#{r:02X}{g:02X}{b:02X}'


def model_xml(bodies: list) -> str:
    """La partie modèle d'un 3MF : [(nom, triangles (n, 3, 3), couleur 0..1 ou None)], en millimètres."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<model unit="millimeter" xml:lang="fr-FR" xmlns="{CORE_NS}">',
           ' <metadata name="Application">VectorDrive</metadata>', ' <resources>']
    colored = any(c is not None for _n, _t, c in bodies)
    if colored:
        out.append('  <basematerials id="1">')
        for name, _t, c in bodies:
            out.append(f'   <base name="{_esc(name)}" displaycolor="{_hex(c if c is not None else (0.7, 0.7, 0.7))}"/>')
        out.append('  </basematerials>')
    for k, (name, T, _c) in enumerate(bodies):
        mat = f' pid="1" pindex="{k}"' if colored else ''
        V, F = _indexed(T)
        out.append(f'  <object id="{k + 2}" type="model" name="{_esc(name)}"{mat}>')
        out.append('   <mesh>\n    <vertices>')
        out += [f'     <vertex x="{_num(x)}" y="{_num(y)}" z="{_num(z)}"/>' for x, y, z in V.tolist()]
        out.append('    </vertices>\n    <triangles>')
        out += [f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in F.tolist()]
        out.append('    </triangles>\n   </mesh>\n  </object>')
    out.append(' </resources>\n <build>')
    out += [f'  <item objectid="{k + 2}"/>' for k in range(len(bodies))]
    out.append(' </build>\n</model>\n')
    return '\n'.join(out)


CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
                 ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
                 ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
                 '</Types>\n')
RELS = ('<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        f' <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="{MODEL_REL}"/>\n'
        '</Relationships>\n')


def _replace(path, write) -> None:
    """Écrit à côté puis met à sa place : un fichier entamé ne remplace jamais l'ancien."""
    tmp = str(path) + '.tmp'
    try:
        write(tmp)
        pathlib.Path(tmp).replace(path)
    finally:
        if pathlib.Path(tmp).exists():
            pathlib.Path(tmp).unlink()


def _solid(bodies: list) -> list:
    """Les corps qui ont au moins un triangle (un objet 3MF sans triangle est invalide), nommés."""
    out = []
    for k, (name, T, c) in enumerate(bodies):
        if len(_indexed(T)[1]):
            out.append((str(name or '').strip() or f'Corps {k + 1}', T, c))
    if not out:
        raise MeshFileError('rien à écrire : le dessin n’a aucun volume (volumes, reliefs ou formes fermées tirées '
                            'de leur épaisseur)')
    return out


def write_3mf(path, bodies: list) -> None:
    """[(nom, triangles, couleur)] → paquet 3MF (un objet et un élément de construction par corps)."""
    model = model_xml(_solid(bodies))

    def go(tmp):
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, text in (('[Content_Types].xml', CONTENT_TYPES), ('_rels/.rels', RELS),
                               ('3D/3dmodel.model', model)):
                z.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), text.encode('utf-8'),
                           compress_type=zipfile.ZIP_DEFLATED)
    _replace(path, go)


def obj_text(bodies: list) -> str:
    parts = [(name, *_indexed(T)) for name, T, _c in bodies]
    out = ['# VectorDrive : pièce en millimètres',
           f'# Faces: {sum(len(F) for _name, _V, F in parts)}']         # relu : un fichier coupé se reconnaît
    base = 1
    for name, V, F in parts:
        out.append('o ' + (' '.join(str(name).split()) or 'Corps'))
        out += [f'v {_num(x)} {_num(y)} {_num(z)}' for x, y, z in V.tolist()]
        out += [f'f {a + base} {b + base} {c + base}' for a, b, c in F.tolist()]
        base += len(V)
    return '\n'.join(out) + '\n'


def write_obj(path, bodies: list) -> None:
    text = obj_text(_solid(bodies))
    _replace(path, lambda tmp: pathlib.Path(tmp).write_text(text, encoding='utf-8', newline='\n'))


def write(doc, path) -> None:
    """Le dessin en volume (volumes, reliefs, formes fermées tirées) en 3MF ou en OBJ, selon l'extension."""
    from . import write3d
    parts = write3d.bodies(doc)
    bodies = [(name, T, color) for _kind, name, T, color in parts]
    (write_obj if str(path).lower().endswith('.obj') else write_3mf)(path, bodies)
    write3d._note_bodies(doc, parts)
