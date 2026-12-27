"""Format natif VectorDrive (.vdz) : JSON versionné dans une archive zip.

Lisible par un humain (dézipper, ouvrir `document.json`), diffable, et
extensible : un champ inconnu d'une version future est ignoré, un champ
absent prend sa valeur par défaut.
"""
from __future__ import annotations

import json
import re
import zipfile

import base64

from ..core.document import Document, Group, Image, Layer, Plate, Shape, Text, Tool, new_id
from ..core.geom import Affine, Conic, Contour, Cubic, Line, Path, RunCubic
from . import fich_native

FORMAT_VERSION = 1
#: `doc.extra` : la version du fichier, plus récente que celle-ci — ce que cette version ne connaît pas n'a pas été lu
NEWER = 'vdz_plus_recent'
#: taille décompressée la plus grande lue d'un membre du .vdz (octets) : au-delà, le fichier est refusé avant d'être
#: décompressé (une archive piégée de quelques ko en donnait des Go en mémoire)
MEMBER_MAX = 1 << 30


def _seg_out(s) -> list:
    if isinstance(s, Line):
        return ['L', *s.p0, *s.p1]
    if isinstance(s, Cubic):
        more = [s.left, *(v for q in s.off for v in q)] if isinstance(s, RunCubic) else []
        return ['C', *s.p0, *s.p1, *s.p2, *s.p3, *more]  # (une version d'avant lit la cubique, sans la suite)
    if isinstance(s, Conic):
        return ['Q', *s.p0, *s.p1, *s.p2, s.w]
    raise TypeError(s)


def _seg_in(a: list):
    k = a[0]
    if k == 'L':
        return Line((a[1], a[2]), (a[3], a[4]))
    if k == 'C':
        pts = (a[1], a[2]), (a[3], a[4]), (a[5], a[6]), (a[7], a[8])
        off = tuple(zip(a[10::2], a[11::2]))             # plus de deux points hors courbe (Mode Point)
        return RunCubic(*pts, off, int(a[9])) if len(off) > 2 and 0 < a[9] < len(off) else Cubic(*pts)
    if k == 'Q':
        return Conic((a[1], a[2]), (a[3], a[4]), (a[5], a[6]), a[7])
    raise ValueError(f'segment inconnu {k!r}')


def _path_out(p: Path | None):
    if p is None:
        return None
    return [{'closed': c.closed, 'segs': [_seg_out(s) for s in c.segments]}
            for c in p.contours]


def _path_in(d, paths=None) -> Path | None:
    """`paths` : les tracés sortis du JSON (`fich_native.vdz_split`), `d` est alors le numéro du sien."""
    if d is None:
        return None
    if paths is not None and type(d) is int:
        return Path([Contour(segs, closed) for closed, segs in fich_native.path_at(paths, d)])
    return Path([Contour([_seg_in(s) for s in c['segs']], c.get('closed', False))
                 for c in d])


def _jsonable(v, depth: int = 0):
    """Données `extra` : on ne garde que ce qui passe en JSON. Ce qui n'y passe pas tel quel est converti quand c'est
    sans perte (nombre ou tableau numpy → nombre ou liste, tuple et ensemble → liste, clé qui n'est ni un texte ni un
    nombre → son texte) ; le reste (octets, objets) est retiré : la valeur seule, pas la liste ni le dictionnaire qui
    la porte (avant, une liste entière devenait `null` pour un seul élément, et une clé en tuple arrêtait
    l'enregistrement)."""
    try:
        json.dumps(v)
        return v
    except (TypeError, ValueError):
        pass
    if depth > 32 or isinstance(v, (bytes, bytearray)):  # (32 niveaux : une donnée qui se contient elle-même)
        return None
    if isinstance(v, dict):
        return {(k if k is None or isinstance(k, (str, int, float)) else str(k)): _jsonable(x, depth + 1)
                for k, x in v.items() if not isinstance(x, (bytes, bytearray))}
    if isinstance(v, (set, frozenset)):
        try:
            v = sorted(v)                                # même fichier d'un enregistrement à l'autre
        except TypeError:
            v = list(v)
    if isinstance(v, (list, tuple)):
        return [_jsonable(x, depth + 1) for x in v]
    if hasattr(v, 'tolist'):                             # nombre ou tableau numpy
        return _jsonable(v.tolist(), depth + 1)
    return None


def _item_out(it, traced: bool = True) -> dict:
    """`traced` faux : sans le tracé (`path`, `outline`) ni ce qui le suit (`_item_text`)."""
    curve = it.extra.get('on_path')                      # courbe d'un texte : un tracé, pas une donnée JSON
    extra = it.extra if curve is None else {k: v for k, v in it.extra.items() if k != 'on_path'}
    base = {'id': it.id, 'name': it.name, 'tool': it.tool,
            'visible': it.visible, 'locked': it.locked,
            'extra': (_jsonable(extra) or {}) if extra else {}}
    if curve is not None:                                # (une version d'avant ignore ce champ)
        base['courbe'] = _path_out(Path([curve]))[0]
    if isinstance(it, Shape):
        base['kind'] = 'shape'
        if traced:
            base.update(path=_path_out(it.path), filled=it.filled)
    elif isinstance(it, Text):
        base.update(kind='text', text=it.text, font=it.font, size=it.size,
                    matrix=list(it.matrix.to_tuple()), align=it.align,
                    spacing=it.spacing, line_spacing=it.line_spacing,
                    width_ratio=it.width_ratio)
        if traced:
            base['outline'] = _path_out(it.outline)
    elif isinstance(it, Group):
        base.update(kind='group', children=[_item_out(c) for c in it.children])
    elif isinstance(it, Image):
        base.update(kind='image', fmt=it.fmt, matrix=list(it.matrix.to_tuple()),
                    data=base64.b64encode(it.data).decode('ascii'))
    return base


def _item_text(it) -> str:
    """`_dumps(_item_out(it))`, le tracé écrit par le moteur natif."""
    if isinstance(it, Shape):
        path = fich_native.path_json(it.path) if it.path is not None else None
        if path is not None:
            return f'{_dumps(_item_out(it, False))[:-1]},"path":{path},"filled":{_dumps(it.filled)}}}'
    elif isinstance(it, Text):
        path = fich_native.path_json(it.outline) if it.outline is not None else None
        if path is not None:
            return f'{_dumps(_item_out(it, False))[:-1]},"outline":{path}}}'
    return _dumps(_item_out(it))


def _item_in(d: dict, paths=None):
    common = dict(id=d.get('id') or new_id(), name=d.get('name', ''), tool=d.get('tool', 0),
                  visible=d.get('visible', True), locked=d.get('locked', False),
                  extra=d.get('extra') or {})
    if d.get('courbe'):                                  # texte sur courbe : modifiable le long de sa courbe
        common['extra'] = dict(common['extra'], on_path=_path_in([d['courbe']]).contours[0])
    k = d.get('kind')
    if k == 'shape':
        return Shape(path=_path_in(d.get('path'), paths) or Path(), filled=d.get('filled', False), **common)
    if k == 'text':
        return Text(text=d.get('text', ''), font=d.get('font', 'Arial'),
                    size=d.get('size', 10.0), matrix=Affine(*d.get('matrix', (1, 0, 0, 1, 0, 0))),
                    align=d.get('align', 'left'), spacing=d.get('spacing', 0.0),
                    line_spacing=d.get('line_spacing', 1.2),
                    width_ratio=d.get('width_ratio', 1.0),
                    outline=_path_in(d.get('outline'), paths), **common)
    if k == 'group':
        return Group(children=[_item_in(c, paths) for c in d.get('children') or []], **common)
    if k == 'image':
        return Image(data=base64.b64decode(d.get('data', '')), fmt=d.get('fmt', 'dib'),
                     matrix=Affine(*d.get('matrix', (1, 0, 0, 1, 0, 0))), **common)
    raise ValueError(f'objet inconnu {k!r}')


class _Lazy(list):
    """Les objets d'un calque, à écrire un à un par `_item_text` (`_chunks`)."""


def _layer_out(L, lazy: bool = False) -> dict:
    out = {'id': L.id, 'name': L.name, 'visible': L.visible, 'locked': L.locked,
           'tool': L.tool, 'items': _Lazy(L.items) if lazy else [_item_out(it) for it in L.items]}
    extra = _jsonable(L.extra)
    if extra:                                            # surface posée en 2D (core.surface2d)…
        out['extra'] = extra
    return out


def to_dict(doc: Document, lazy: bool = False) -> dict:
    """`lazy` : les objets des calques tels quels, pour `_chunks` seulement."""
    return {
        'format': 'VectorDrive',
        'version': FORMAT_VERSION,
        'plate': doc.plate.__dict__ if doc.plate else None,
        'tools': [t.__dict__ for t in doc.tools],
        'active': doc.active,
        'layers': [_layer_out(L, lazy) for L in doc.layers],
        'extra': _doc_extra(doc),
    }


def _doc_extra(doc) -> dict:
    """`doc.extra` à écrire. Copié d'un coup d'abord (`dict()` : sans rendre la main) : l'enregistrement tourne à
    part, et la fenêtre peut y poser une clé pendant ce temps (`canvas.guides` au premier dessin de l'écran) —
    « dictionary changed size during iteration », enregistrement impossible (contrôle du 17/12)."""
    extra = _jsonable({k: v for k, v in dict(doc.extra).items() if not isinstance(v, bytes)}) or {}
    import os
    from . import model3d
    src = model3d.source_of(doc)
    if src:                                              # pièce 3D du dessin : retrouvée à la réouverture
        extra = {**extra, model3d.SOURCE_KEY: os.path.abspath(src)}
    return extra


def _drop_unknown(d: dict, key: str = 'items') -> int:
    """Retire d'un calque (d'un groupe) les objets d'une nature inconnue ; rend leur nombre."""
    items = d.get(key) or []
    known = [i for i in items if i.get('kind') in ('shape', 'text', 'group', 'image')]
    d[key] = known
    return len(items) - len(known) + sum(_drop_unknown(i, 'children') for i in known if i['kind'] == 'group')


def _part_twins(doc: Document) -> None:
    """Un texte mis en colonnes avant le 26/12 donnait son identifiant à toutes ses colonnes : l'opération faite ensuite
    sur l'une d'elles gravait les autres. Chacune reçoit le sien, le même à chaque relecture ; la première garde
    l'ancien.
    Une opération déjà faite sur cet identifiant garde toutes les colonnes : elle ne grave ni plus ni moins qu'avant."""
    import hashlib
    seen: set = set()
    twins: dict = {}
    for t in doc.iter_leaves():
        if not isinstance(t, Text):
            continue
        old = t.id
        if old in seen:
            t.id = hashlib.md5(f'{old}/{len(twins.setdefault(old, []))}'.encode()).hexdigest()
            twins[old].append(t.id)
        seen.add(t.id)
    fao = doc.extra.get('fao') if twins else None
    for op in (fao.get('operations') if isinstance(fao, dict) else None) or ():
        items = op.get('items') if isinstance(op, dict) else None
        if isinstance(items, list) and any(i in twins for i in items if isinstance(i, str)):
            op['items'] = [k for i in items for k in [i, *(twins.get(i, ()) if isinstance(i, str) else ())]]


def from_dict(d: dict, paths=None) -> Document:
    """`paths` : les tracés, sortis du JSON (`fich_native.vdz_split`)."""
    if not isinstance(d, dict) or d.get('format') != 'VectorDrive':
        raise ValueError('ce n\'est pas un document VectorDrive')
    doc = Document(layers=[])
    v = d.get('version')
    newer = v if type(v) is int and v > FORMAT_VERSION else 0
    lost = [_drop_unknown(L) for L in d.get('layers') or []] if newer else []
    if d.get('plate'):
        from dataclasses import fields as _fields
        names = {f.name for f in _fields(Plate)}             # champs d'une autre version ignorés
        doc.plate = Plate(**{k: v for k, v in d['plate'].items() if k in names})
    if d.get('tools'):                                       # (outil sans rang ni couleur : fichier d'avant)
        doc.tools = [Tool(**{'index': n, 'color': '#000000', **t}) for n, t in enumerate(d['tools'])]
    for L in d.get('layers') or []:
        doc.layers.append(Layer(name=L.get('name', ''), visible=L.get('visible', True),
                                locked=L.get('locked', False), id=L.get('id') or Layer().id,
                                tool=L.get('tool', 0), extra=dict(L.get('extra') or {}),
                                items=[_item_in(i, paths) for i in L.get('items') or []]))
        if 'tool' not in L:
            doc.layers[-1].tool = next((it.tool for it in doc.layers[-1].items), 0)
    doc.active = d.get('active', '')
    doc.extra = d['extra'] if isinstance(d.get('extra'), dict) else {}
    _part_twins(doc)
    if newer:                                            # ouvert quand même, et dit ; jamais réécrit à sa place
        from ..i18n import tr
        doc.extra[NEWER] = newer
        doc.report.append(tr('fichier d’une version plus récente de VectorDrive : {0} objet(s) inconnu(s) ici, non '
                             'lu(s) ; à enregistrer sous un autre nom').format(sum(lost)))
    bare = [lf for lf in doc.iter_leaves() if 'on_path' in lf.extra and lf.extra['on_path'] is None]
    for lf in bare:
        del lf.extra['on_path']
    bare = [lf for lf in bare if not lf.extra.get('arc')]
    if bare:                                             # enregistrés avant le 22/12 : la courbe n'y était pas
        from ..i18n import tr
        doc.report.append(tr('{0} texte(s) sur courbe enregistré(s) sans leur courbe par une version d’avant : justes '
                             'tels quels ; modifiés, ils redeviendraient droits (à reposer sur la courbe)').format(
                                 len(bare)))
    return doc


def _dumps(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(',', ':'))


def _chunks(v, depth: int = 0):
    """Morceaux de `json.dumps(v, ensure_ascii=False, separators=(',', ':'))`
    — dictionnaires et listes ouverts jusqu'aux objets de premier niveau
    (document, calques, objets), le reste encodé d'un coup."""
    if depth < 4 and isinstance(v, dict) and all(type(k) is str for k in v):
        yield '{'
        for i, (k, x) in enumerate(v.items()):
            yield (',' if i else '') + json.dumps(k, ensure_ascii=False) + ':'
            yield from _chunks(x, depth + 1)
        yield '}'
    elif depth < 4 and isinstance(v, list):
        yield '['
        lazy = type(v) is _Lazy
        for i, x in enumerate(v):
            if i:
                yield ','
            if lazy:
                yield _item_text(x)
            else:
                yield from _chunks(x, depth + 1)
        yield ']'
    else:
        yield _dumps(v)


def dumps(d: dict) -> str:
    """JSON du document, identique à `json.dumps` mais encodé objet par
    objet : un fil de fond rend la main à l'interface entre deux objets."""
    return ''.join(_chunks(d))


#: le VND dont vient le dessin (`doc.extra['vnd_source']`), gardé tel quel dans le .vdz : relu, le dessin se réécrit en VND
#: comme avant l'enregistrement (textes et cotes TypeEdit modifiables, outils, machine et parcours de la source)
SOURCE_MEMBER = 'source.vnd'


def vnd_source(doc: Document) -> bytes | None:
    data = doc.extra.get('vnd_source') if isinstance(doc.extra, dict) else None
    return bytes(data) if isinstance(data, (bytes, bytearray)) and data else None


def attach_source(doc: Document, data: bytes) -> bool:
    """Rend au dessin relu le VND dont il vient, et ce que le JSON n'avait pas gardé (`vnd.relink`). False : `data`
    illisible, rien de changé (le dessin s'écrira comme un dessin neuf)."""
    from . import vnd
    if not isinstance(doc.extra, dict) or vnd.relink(doc, data) is None:
        return False
    doc.extra['vnd_source'] = data
    return True


def write(doc: Document, path, *, level: int | None = None) -> None:
    """`level` : compression (1 rapide … 9 compacte ; défaut de zlib). Le
    JSON est compressé au fil de l'encodage, par paquets d'environ 1 Mo. Le
    VND d'origine, s'il y en a un, est joint (`SOURCE_MEMBER`)."""
    d = to_dict(doc, lazy=fich_native.KIT is not None)
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=level) as z:
        with z.open('document.json', 'w') as f:
            buf, n = [], 0
            for part in _chunks(d):
                buf.append(part)
                n += len(part)
                if n > 1 << 20:
                    f.write(''.join(buf).encode('utf-8'))
                    buf, n = [], 0
            f.write(''.join(buf).encode('utf-8'))
        z.writestr('mimetype', 'application/x-vectordrive')
        src = vnd_source(doc)
        if src is not None:
            z.writestr(SOURCE_MEMBER, src, compresslevel=1)
    release(d)


def release(d) -> None:
    """Le document en dictionnaire (`to_dict`, ou le JSON relu) libéré objet par objet : libéré d'un coup, ses
    millions de petites valeurs l'étaient en un seul appel C, GIL tenu (0,2 à 0,5 s figées pour 20 000 objets, même
    depuis un fil de calcul ; 15/12)."""
    for L in (d.get('layers') if isinstance(d, dict) else None) or ():
        items = L.get('items') if isinstance(L, dict) else None
        while isinstance(items, list) and items:
            items.pop()


def snapshot(doc: Document) -> Document:
    """Copie du document qu'un fil de fond peut enregistrer pendant que
    l'interface continue : structure copiée, tracés partagés (jamais
    modifiés en place), guides et notes copiés."""
    import copy
    from ..core.document import struct_copy_layers
    s = copy.copy(doc)
    s.layers = struct_copy_layers(doc.layers)
    s.plate = copy.deepcopy(doc.plate)
    s.tools = copy.deepcopy(doc.tools)
    s.extra = {k: (copy.deepcopy(v) if k in ('guides', 'guides_obliques', 'notes') else v)
               for k, v in doc.extra.items()}
    return s


def to_disk(path) -> None:
    """Le fichier écrit jusqu'au disque avant de prendre sa place : sinon une coupure de courant peut laisser, sous le
    bon nom, un fichier vide."""
    import os
    try:
        with open(path, 'r+b') as f:
            os.fsync(f.fileno())
    except OSError:                                      # un partage qui ne sait pas le faire
        pass


def write_through(path, data: bytes) -> None:
    """`data` écrit dans `path`, jusqu'au disque."""
    with open(path, 'wb') as f:
        f.write(data)
    to_disk(path)


def write_atomic(doc: Document, path, *, level: int | None = None) -> None:
    """Écrit à côté puis remplace : jamais de fichier à moitié écrit."""
    import os
    tmp = f'{path}.tmp'
    try:
        write(doc, tmp, level=level)
        to_disk(tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _member(z, name: str) -> bytes:
    """Le membre de l'archive, s'il ne dépasse pas `MEMBER_MAX` une fois décompressé (taille annoncée par l'archive :
    `zipfile` ne lit pas au-delà)."""
    size = z.getinfo(name).file_size
    if size > MEMBER_MAX:
        from ..i18n import tr
        raise ValueError(tr('fichier refusé : {0} ferait {1} Mo une fois décompressé (limite : {2} Mo)').format(
            name, size >> 20, MEMBER_MAX >> 20))
    return z.read(name)


#: au-delà (caractères), `loads` décode objet par objet ; en deçà, d'un coup (quelques ms)
LOADS_CHUNKED = 1 << 18
_DECODER = json.JSONDecoder()
_SPACE = re.compile(r'[ \t\n\r]*')


def loads(text: str):
    """`json.loads(text)`, même résultat, mais le décodeur C (qui garde le GIL tout du long : 1 s pour 20 000 objets,
    l'interface figée même quand la lecture se fait dans un fil de calcul) n'est appelé que valeur par valeur : les
    dictionnaires et les listes des premiers niveaux (document, calques, objets, enfants des groupes) sont parcourus
    ici, et le GIL est rendu entre deux objets (15/12). Texte mal formé : `json.loads` dit l'erreur, comme avant."""
    if len(text) < LOADS_CHUNKED:
        return json.loads(text)
    try:
        v, i = _value(text, _SPACE.match(text, 0).end(), 0, False)
        if _SPACE.match(text, i).end() == len(text):
            return v
    except (ValueError, IndexError, RecursionError):
        pass
    return json.loads(text)                              # l'erreur exacte (ou un texte que ce parcours refuse)


def _value(s: str, i: int, depth: int, deep: bool):
    """(valeur, fin) de la valeur JSON qui commence en `i` : ouverte ici jusqu'au 4e niveau (objets d'un calque) et
    dans les enfants des groupes (`deep`), décodée d'un coup en dessous."""
    c = s[i]
    if c == '{' and (depth < 4 or deep):
        out: dict = {}
        i = _SPACE.match(s, i + 1).end()
        if s[i] == '}':
            return out, i + 1
        while True:
            if s[i] != '"':
                raise ValueError(i)
            k, i = _DECODER.raw_decode(s, i)
            i = _SPACE.match(s, i).end()
            if s[i] != ':':
                raise ValueError(i)
            out[k], i = _value(s, _SPACE.match(s, i + 1).end(), depth + 1, k == 'children')
            i = _SPACE.match(s, i).end()
            if s[i] == '}':
                return out, i + 1
            if s[i] != ',':
                raise ValueError(i)
            i = _SPACE.match(s, i + 1).end()
    if c == '[' and (depth < 4 or deep):
        items: list = []
        i = _SPACE.match(s, i + 1).end()
        if s[i] == ']':
            return items, i + 1
        while True:
            v, i = _value(s, i, depth + 1, deep)
            items.append(v)
            i = _SPACE.match(s, i).end()
            if s[i] == ']':
                return items, i + 1
            if s[i] != ',':
                raise ValueError(i)
            i = _SPACE.match(s, i + 1).end()
    return _DECODER.raw_decode(s, i)


def _document(text: bytes) -> Document:
    """Le dessin d'un `document.json` : ses tracés lus par le moteur natif, le reste par `loads`."""
    split = fich_native.vdz_split(text)
    if split is not None:
        try:
            d = loads(split[0].decode('utf-8'))
        except ValueError:                               # mal formé : l'erreur exacte, ci-dessous
            split = None
    if split is None:
        d = loads(text.decode('utf-8'))
    doc = from_dict(d, split[1] if split is not None else None)
    release(d)
    return doc


def read(path) -> Document:
    with zipfile.ZipFile(path) as z:
        text = _member(z, 'document.json')
        src = _member(z, SOURCE_MEMBER) if SOURCE_MEMBER in z.namelist() else None
    doc = _document(text)
    if src:
        attach_source(doc, src)
    doc.source_path = str(path)
    doc.source_format = 'vdz'
    return doc
