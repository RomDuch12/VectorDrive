"""Fichiers de l'application et presse-papiers par le moteur natif (`vdpathops`, Rust, module `fich`) : les courbes d'un
VND et de la copie pour TypeEdit écrites et relues d'un bloc, les tracés d'un .vdz.

Un gros dessin est fait de milliers de zones d'une seule courbe. Leur arbre MFC (quatre objets et une centaine de champs
par contour) n'est fabriqué que si on le demande : `Node` tient la place d'une zone ou d'une courbe, s'écrit d'un bloc,
et devient l'objet MFC ordinaire, champs et enfants compris, dès qu'on lit `fields` ou `children`.

Repli : le code Python d'origine, resté en place, quand le moteur natif manque ou date d'avant ces fonctions
(`FICH_API`), quand il n'écrit pas les nombres comme ce Python, quand une courbe sort de l'ordinaire, ou si la variable
d'environnement VECTORDRIVE_FICH_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import os
import threading

from ..core.geom import Conic, Cubic, Line, Segment
from .mfc import MfcClass, MfcObject

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version attendue de ces fonctions du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_FICH_PYTHON', '').strip() not in ('', '0')


# Un segment est une classe figée : son `__init__` pose chaque champ par `object.__setattr__`. Créé dans une classe de
# même forme, non figée, puis rendu à la sienne, il est le même objet, deux fois plus vite.
class _Line(Segment):
    __slots__ = ('p0', 'p1')

    def __init__(self, p0, p1):
        self.p0 = p0
        self.p1 = p1
        self.__class__ = Line


class _Cubic(Segment):
    __slots__ = ('p0', 'p1', 'p2', 'p3')

    def __init__(self, p0, p1, p2, p3):
        self.p0 = p0
        self.p1 = p1
        self.p2 = p2
        self.p3 = p3
        self.__class__ = Cubic


class _Conic(Segment):
    __slots__ = ('p0', 'p1', 'p2', 'w')

    def __init__(self, p0, p1, p2, w):
        self.p0 = p0
        self.p1 = p1
        self.p2 = p2
        self.w = w
        self.__class__ = Conic


def _makers() -> list:
    """Les trois fonctions qui créent un segment (la classe elle-même si sa forme a changé)."""
    out = []
    for fast, cls, args in ((_Line, Line, 2), (_Cubic, Cubic, 4), (_Conic, Conic, 4)):
        a = [(float(k), 0.5) for k in range(args)]
        if cls is Conic:
            a[3] = 0.5
        try:
            s = fast(*a)
            out.append(fast if type(s) is cls and s == cls(*a) else cls)
        except (TypeError, AttributeError):
            out.append(cls)
    return out


def _same_numbers() -> bool:
    """Le moteur natif écrit-il les nombres comme `repr` ?"""
    v = [0.0, -0.0, 1.0, -2.5, 0.1, 1e-4, 9.999e-5, 1e16, 9999999999999998.0, 1.5e300, 5e-324, 1e22, 1e23,
         123456789.125]
    x = 0.1
    for k in range(200):
        x = (x * 3.7 + 0.31) % 1.0
        v.append(x * 10.0 ** (k % 44 - 22))
    return _mod.fich_repr(v) == [repr(a) for a in v]


def _kit():
    if _mod is None or getattr(_mod, 'FICH_API', 0) < API or FORCE_PYTHON:
        return None
    try:
        return _mod.FichKit(Line, Cubic, Conic, _makers()) if _same_numbers() else None
    except (TypeError, ValueError, AttributeError):
        return None


#: les fonctions natives, ou None : repli Python (les essais le remplacent par None pour comparer)
KIT = _kit()

#: classes d'une zone ordinaire : schéma que les écrivains et `v13_issues` attendent
SCHEMAS = {'CZone': 1, 'CCourbe': 1, 'CContour': 2, 'CPropertyExtend': 5}


_LOCK = threading.RLock()


class Node(MfcObject):
    """Une zone d'une seule courbe, ou une courbe, dont l'arbre n'est pas (encore) fait. `fields` ou `children` lus :
    elle devient un `MfcObject` ordinaire. Classes dérivées : `Read` (octets d'une archive), `New` (objet du dessin)."""
    #: nombre de contours ; version des en-têtes ; toutes les coordonnées sont finies
    contours = 0
    version = 9
    finite = True

    def __getattr__(self, name):                         # seulement si l'attribut manque
        if name not in ('fields', 'children'):
            raise AttributeError(name)
        return Node.open(self).__dict__[name]

    def open(self) -> MfcObject:
        """L'objet ordinaire, une fois pour toutes (le même objet : ceux qui le tiennent n'en voient rien)."""
        with _LOCK:
            if isinstance(self, Node):                   # (un autre fil a pu le faire entre-temps)
                fields, children = self.tree()
                d = self.__dict__
                d.setdefault('children', children)
                d.setdefault('fields', fields)
                self.__class__ = MfcObject
        return self

    def tree(self) -> tuple[dict, list]:
        raise NotImplementedError

    def names(self) -> list[str]:
        """Classes des objets, dans l'ordre d'écriture."""
        return (['CZone'] if self.cls.name == 'CZone' else []) + ['CCourbe'] + ['CContour',
                                                                             'CPropertyExtend'] * self.contours

    def write(self, w) -> bytes | None:
        """Ses octets après l'étiquette, dans l'archive `w` ; None : à écrire en Python."""
        raise NotImplementedError

    def __reduce_ex__(self, protocol):                   # copiée ou mise en pickle : l'objet ordinaire
        return Node.open(self).__reduce_ex__(protocol)

    def __eq__(self, other):
        return Node.open(self) == (Node.open(other) if isinstance(other, Node) else other)

    __hash__ = None


def size(node: Node) -> int:
    """Nombre d'objets de l'archive : l'objet et ceux qu'il contient."""
    return (2 if node.cls.name == 'CZone' else 1) + 2 * node.contours


# --- écriture ---------------------------------------------------------------------------------------------------------

def _tag(w, name: str) -> int | None:
    """Indice d'une classe déjà écrite ; None : pas encore, ou trop grand pour une étiquette courte."""
    k = w.classes.get(name)
    return k if k is not None and k < 0x7FFF else None


class NewCourbe(Node):
    """La courbe d'une forme du dessin (`vnd_write._courbe`). `make(guids)` : son arbre, fait en Python."""

    def __init__(self, shape, contours: list, trailer: bytes, exts: list, make):
        self.cls = MfcClass('CCourbe', SCHEMAS['CCourbe'])
        self.start = self.end = 0
        self.shape, self.drawn, self.trailer, self.exts, self.make = shape, contours, trailer, exts, make
        self.contours = len(contours)
        self.guids = os.urandom(16 * (1 + len(contours)))

    def tree(self):
        o = self.make(guid_hexes(self.guids))
        return o.fields, o.children

    def write(self, w):
        contour, ext = _tag(w, 'CContour'), _tag(w, 'CPropertyExtend')
        if contour is None or ext is None or KIT is None:
            return None
        name = self.shape.name
        try:
            return KIT.courbe(self.shape.bbox(), self.guids, name.encode('cp1252', 'replace') if name else None,
                              self.trailer, [(c.segments, bool(c.closed), c.bbox(), x)
                                             for c, x in zip(self.drawn, self.exts)], (0x8000 | contour, 0x8000 | ext))
        except (TypeError, ValueError, OverflowError):
            return None


class NewZone(Node):
    """La zone qui entoure une `NewCourbe`. `bbox` : en mètres, avec z ; `make(bbox, guid, enfant)` : ses champs."""

    def __init__(self, bbox: tuple, inner: NewCourbe, make):
        self.cls = MfcClass('CZone', SCHEMAS['CZone'])
        self.start = self.end = 0
        self.bbox, self.inner, self.make = bbox, inner, make
        self.contours = inner.contours
        self.guids = os.urandom(16)

    def tree(self):
        return self.make(self.bbox, guid_hexes(self.guids)[0]), [self.inner]

    def write(self, w):
        k = _tag(w, 'CCourbe')
        if k is None or type(self.inner) is not NewCourbe or KIT is None:
            return None
        body = self.inner.write(w)
        try:
            head = KIT.zone(self.bbox, self.guids) if body is not None else None
        except (TypeError, ValueError, OverflowError):
            return None
        return head + (0x8000 | k).to_bytes(2, 'little') + body if head is not None else None


def guid_hexes(raw: bytes) -> list[str]:
    """`vnd_write._guid` de chacun de ces 16 octets tirés au sort."""
    import uuid
    return [uuid.UUID(bytes=raw[k:k + 16], version=4).bytes_le.hex() for k in range(0, len(raw), 16)]


# --- relecture --------------------------------------------------------------------------------------------------------

class Inner:
    """Dans la table d'une archive, la place des objets d'un `Read` : l'un d'eux demandé (`Archive.read_object`),
    l'arbre est fait."""
    __slots__ = ('node', 'at')

    def __init__(self, node, at: int):
        self.node, self.at = node, at

    def get(self, index: int):
        """L'objet d'indice `index` dans l'archive."""
        def walk(o):
            yield o
            for ch in o.children:
                yield from walk(ch)
            if o.cls.name == 'CContour' and o.fields.get('ext_obj') is not None:
                yield o.fields['ext_obj']
        return next(o for k, o in enumerate(walk(self.node)) if k == index - self.at)


class Read(Node):
    """Une zone d'une seule courbe, ou une courbe, d'une archive relue : `start` et `end` comme pour tout objet, `body`
    juste après l'étiquette ; `label` : le nom de la zone, ou None ; `known` : {classe: (indice, `MfcClass`)}."""

    def __init__(self, ar, cls, start: int, body: int, found: tuple, known: dict):
        self.cls, self.start, self.body, self.known = cls, start, body, known
        self.data, self.readers = ar.data, ar.readers
        self.end, self.inner_at, self.contours, self.finite, self.version, self.label = found

    def _archive(self, pos: int):
        """Une archive placée en `pos`, où les classes ont leurs indices ; elle ne sert qu'à lire cet objet."""
        from .mfc import Archive
        ar = Archive(self.data, pos, self.readers)
        found = [self.known[name] for name in SCHEMAS if name in self.known]
        table = ar.table = [None] * (1 + max(k for k, _c in found))
        for k, c in found:
            table[k] = c
        return ar

    def tree(self):
        ar = self._archive(self.body)
        ar.known = self.known
        if self.cls.name == 'CZone':
            ar.plain = one                               # sa courbe reste à faire
        o = MfcObject(self.cls, start=self.start)
        ar.serialize(o)
        return o.fields, o.children

    def guid(self) -> str:
        return self.data[self.body + 76:self.body + 92].hex()

    def courbe(self) -> int:
        """Position de la courbe, après son étiquette."""
        return self.inner_at + 2 if self.cls.name == 'CZone' else self.body

    def indices(self) -> tuple:
        return self.known['CContour'][0], self.known['CPropertyExtend'][0]

    def write(self, w):
        """Réécrite telle quelle, si les classes ont les mêmes indices que dans son archive."""
        for name in ('CCourbe', 'CContour', 'CPropertyExtend') if self.cls.name == 'CZone' else ('CContour',
                                                                                                 'CPropertyExtend'):
            if w.classes.get(name) != self.known[name][0]:
                return None
        return self.data[self.body:self.end]


def one(ar, cls, start: int):
    """`Archive.plain` : l'objet de classe `cls` qui commence en `ar.pos` (son étiquette, en `start`, est lue), s'il est
    ordinaire ; None : à lire en Python, rien n'a bougé."""
    known = ar.known
    zone = cls.name == 'CZone'
    if (not zone and cls.name != 'CCourbe') or cls.schema != 1 or KIT is None:
        return None
    try:
        (contour, c), (ext, e) = known['CContour'], known['CPropertyExtend']
        if c.schema != SCHEMAS['CContour'] or e.schema != SCHEMAS['CPropertyExtend']:
            return None
        idx = contour, ext
        found = _mod.fich_scan(ar.data, ar.pos, known['CCourbe'][0] if zone else None, idx)
    except (KeyError, TypeError, OverflowError):         # classes pas encore vues, ou indices trop grands
        return None
    if found is None:
        return None
    node = Read(ar, cls, start, ar.pos, found, known)
    inner = Inner(node, len(ar.table))
    ar.table += [inner] * size(node)
    ar.table[inner.at] = node
    ar.pos = node.end
    return node


def install(ar) -> None:
    """L'archive `ar` lira d'un bloc les zones ordinaires."""
    if KIT is not None and type(ar.data) is bytes:
        ar.plain = one


def read_courbe(node: Read):
    """(guid, nom ou None, fin, [(fermé, segments, propriétés écrites)]) d'une courbe relue, ou None."""
    if KIT is None or not node.finite or not node.contours:
        return None
    return KIT.read_courbe(node.data, node.courbe(), node.indices())


def same(old, new) -> bool:
    """`vnd_write._patch` ne changerait rien à `old` (relu) en y reportant `new` (du dessin)."""
    if not isinstance(old, Read) or not isinstance(new, (NewZone, NewCourbe)) or KIT is None \
            or old.cls.name != new.cls.name or old.contours != new.contours:
        return False
    if isinstance(new, NewZone):
        new = new.inner
        if type(new) is not NewCourbe:
            return False
    try:
        return KIT.same(old.data, old.courbe(), old.indices(),
                        [(c.segments, bool(c.closed)) for c in new.drawn]) is True
    except (TypeError, ValueError, OverflowError):
        return False


# --- le reste ---------------------------------------------------------------------------------------------------------

def contours_ok(path) -> bool | None:
    """`vnd_write._contour_ok` de tous les contours, ou None."""
    if KIT is None:
        return None
    try:
        return KIT.ok([c.segments for c in path.contours])
    except (TypeError, ValueError):
        return None


def ink(lines: list, s: float, ox: float, oy: float, W: int, H: int) -> bytes | None:
    """Pixels noircis par ces lignes brisées (`vnd_write.ink_pixels`), un octet par pixel, ou None."""
    if KIT is None:
        return None
    try:
        return _mod.fich_ink(lines, s, ox, oy, W, H)
    except (TypeError, ValueError, OverflowError):
        return None


def path_json(path) -> str | None:
    """Le JSON du tracé (`native._path_out`), ou None."""
    if KIT is None:
        return None
    try:
        return KIT.json([(c.segments, c.closed) for c in path.contours])
    except (TypeError, ValueError):
        return None


def vdz_split(data: bytes):
    """(JSON sans les tracés, tracés) d'un `document.json`, ou None."""
    return _mod.fich_vdz_split(data) if KIT is not None else None


def path_at(paths, k: int) -> list:
    """Les contours [(fermé, segments)] du tracé `k` rendu par `vdz_split`."""
    got = KIT.path(paths, k) if k >= 0 else None
    if got is None:
        raise ValueError(f'tracé inconnu {k}')
    return got
