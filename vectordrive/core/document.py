"""Modèle de document VectorDrive, calqué sur celui de TypeEdit.

TypeEdit organise un *travail* (`CTravail`) en *calques* (`CCalque`, « Plan
1 »…), chaque calque contenant des *zones* (`CZone`), qui regroupent des
*courbes* (`CCourbe`) faites de *contours* (`CContour`). La couleur d'un
objet désigne l'**outil** qui le gravera.

VectorDrive garde la même hiérarchie, en plus simple :

    Document ─ Plate (la plaque)
             ─ Tool[]  (couleur = outil)
             ─ Layer[] ─ Item[] : Shape | Text | Group

Le document est indépendant de Qt : il se lit, s'écrit et se teste sans
interface.
"""
from __future__ import annotations

import copy
import copyreg
import math
import os
import time
from dataclasses import dataclass, field
from typing import Iterator

from .geom import IDENTITY, Affine, Path, bbox_union, fold, trace_origin


def new_id() -> str:
    b = bytearray(os.urandom(16))                        # `uuid.uuid4().hex`, sans l'objet : 24 000 copies collées
    b[6], b[8] = b[6] & 0x0f | 0x40, b[8] & 0x3f | 0x80
    return b.hex()


#: Palette par défaut des outils TypeEdit (couleurs 1 à 8).
DEFAULT_TOOL_COLORS = (
    '#000000', '#ff0000', '#00a000', '#0000ff',
    '#ff00ff', '#00c0c0', '#c08000', '#808080',
)


#: clé de `Item.extra` : la couleur propre d'un objet (« #rrggbb »), donnée par l'utilisateur
OWN_COLOR = 'couleur'


def own_color(it) -> str | None:
    """La couleur propre de l'objet (« #rrggbb »), ou None : il prend celle de son outil."""
    c = it.extra.get(OWN_COLOR) if isinstance(getattr(it, 'extra', None), dict) else None
    if isinstance(c, str) and len(c) == 7 and c.startswith('#'):
        try:
            int(c[1:], 16)
        except ValueError:
            return None
        return c.lower()
    return None


def set_own_color(items, color: str | None) -> int:
    """Donne la couleur `color` (« #rrggbb ») aux objets (groupes dépliés), ou la retire (None) : ils reprennent celle
    de leur outil. Rend le nombre d'objets changés."""
    n = 0
    for it in items:
        for leaf in _leaf_items(it):
            if not isinstance(leaf.extra, dict):
                leaf.extra = {}
            before = leaf.extra.get(OWN_COLOR)
            if color:
                leaf.extra[OWN_COLOR] = str(color).lower()
            else:
                leaf.extra.pop(OWN_COLOR, None)
            n += leaf.extra.get(OWN_COLOR) != before
    return n


@dataclass
class Tool:
    """Un outil du dessin = une couleur. Les paramètres de coupe vivent
    dans le réglage FAO du document (`vectordrive.cam`), où une opération
    désigne les couleurs qu'elle usine."""
    index: int
    color: str
    name: str = ''
    #: largeur gravée (mm) : diamètre de la fraise ou de la pointe, spot du
    #: laser ; 0 = inconnue. Sert à l'aperçu de gravure, pas à la FAO.
    width: float = 0.0


@dataclass
class Plate:
    """Plaque à graver. Origine (0, 0) au coin bas-gauche par défaut."""
    width: float = 100.0
    height: float = 50.0
    corner_radius: float = 0.0
    material: str = ''
    x: float = 0.0
    y: float = 0.0
    visible: bool = True
    thickness: float = 0.0           # épaisseur (support TypeEdit : z de −e à 0)
    #: marges (gauche, droite, bas, haut) en mm : zone gravable, vérifiée avant l'usinage
    margins: list = field(default_factory=lambda: [0.0, 0.0, 0.0, 0.0])

    def usable(self) -> tuple[float, float, float, float]:
        """Zone gravable (x0, y0, x1, y1) : la plaque moins ses marges."""
        m = list(self.margins or [0.0, 0.0, 0.0, 0.0]) + [0.0] * 4
        return (self.x + m[0], self.y + m[2], self.x + self.width - m[1], self.y + self.height - m[3])

    def has_margins(self) -> bool:
        return any(abs(float(v)) > 1e-9 for v in (self.margins or []))

    #: point zéro de la plaque (TypeEdit) : coins ou centre
    ZEROS = (('', 'Inchangé'), ('bg', 'Coin bas-gauche'), ('hg', 'Coin haut-gauche'), ('c', 'Centre'),
             ('hd', 'Coin haut-droit'), ('bd', 'Coin bas-droit'))

    def zero_point(self, key: str) -> tuple[float, float] | None:
        """Point de la plaque désigné par `key` (ZEROS), None si inchangé."""
        x0, y0, x1, y1 = self.x, self.y, self.x + self.width, self.y + self.height
        return {'bg': (x0, y0), 'hg': (x0, y1), 'c': ((x0 + x1) / 2, (y0 + y1) / 2), 'hd': (x1, y1),
                'bd': (x1, y0)}.get(key)


@dataclass
class Item:
    id: str = field(default_factory=new_id)
    name: str = ''
    tool: int = 0
    visible: bool = True
    locked: bool = False
    #: Données propres au format d'origine (ex. GUID TypeEdit), conservées
    #: telles quelles pour une réécriture fidèle.
    extra: dict = field(default_factory=dict)

    def bbox(self):
        raise NotImplementedError

    def transformed(self, m: Affine) -> 'Item':
        raise NotImplementedError

    def clone(self) -> 'Item':
        """Copie avec de nouveaux identifiants (enfants compris). Une copie
        n'est plus l'objet TypeEdit d'origine (même GUID) : elle sera écrite
        comme un dessin. Les tracés sont partagés (jamais modifiés en place)."""
        c = struct_copy(self)
        if getattr(c, 'children', None) is None:         # un objet seul : 12 000 collés, autant de fonctions en moins
            c.id = new_id()
            drop_source_object(c)
            return c

        def renew(x):
            x.id = new_id()
            drop_source_object(x)
            for ch in getattr(x, 'children', ()):
                renew(ch)
        renew(c)
        return c

    def _after_transform(self, c: 'Item', m: Affine) -> None:
        if type(self.extra) is dict and _FOLLOWING.isdisjoint(self.extra):
            return                                       # une forme ordinaire (presque toutes) : rien à faire suivre
        # objet TypeEdit d'origine (texte, cote, trou) : une simple
        # translation est cumulée (l'objet sera translaté à l'écriture) ;
        # toute autre transformation le rend caduc
        if 'vnd_obj' in self.extra and not m.is_identity:
            c.extra = dict(self.extra)
            if m.a == 1 and m.b == 0 and m.c == 0 and m.d == 1 and not self.extra.get('vnd_moved'):
                dx, dy = self.extra.get('vnd_shift', (0.0, 0.0))
                c.extra['vnd_shift'] = (dx + m.e, dy + m.f)
            else:
                c.extra['vnd_moved'] = True
        # brut de l'ensemble (BAT) : il suit l'ensemble
        brut = self.extra.get('brut') if isinstance(self.extra, dict) else None
        if isinstance(brut, dict) and brut.get('corners') and not m.is_identity:
            if c.extra is self.extra:
                c.extra = dict(self.extra)
            c.extra['brut'] = dict(brut, corners=[list(m.apply((float(p[0]), float(p[1])))) for p in brut['corners']])
        # pontets et points de départ posés à la main (FAO) : ils suivent la forme
        for key in ('tabs_xy', 'start_xy', 'lead_xy'):
            tabs = self.extra.get(key) if isinstance(self.extra, dict) else None
            if tabs and not m.is_identity:
                if c.extra is self.extra:
                    c.extra = dict(self.extra)
                c.extra[key] = [list(m.apply((float(t[0]), float(t[1])))) + list(t[2:]) for t in tabs]
        # départs choisis des traits ouverts (r1085) : leurs deux bouts suivent la forme
        ends = self.extra.get('open_start') if isinstance(self.extra, dict) else None
        if ends and not m.is_identity:
            if c.extra is self.extra:
                c.extra = dict(self.extra)
            c.extra['open_start'] = [list(m.apply((float(t[0]), float(t[1])))) + list(m.apply((float(t[2]), float(t[3]))))
                                     for t in ends if len(t) >= 4]
        # contours d'un seul point gardés pour la réécriture du VND : ils
        # suivent la transformation
        vx = self.extra.get('vnd') if isinstance(self.extra, dict) else None
        if isinstance(vx, dict) and 'empty_contours' in vx and not m.is_identity:
            from ..io.vnd import transformed_contour
            if c.extra is self.extra:
                c.extra = dict(self.extra)
            c.extra['vnd'] = dict(vx, empty_contours=[(i, transformed_contour(o, m))
                                                      for i, o in vx['empty_contours']])
        # forme paramétrée (core.forms) : ses paramètres suivent une similitude ;
        # un étirement en fait une courbe
        cd = self.extra.get('cote') if isinstance(self.extra, dict) else None
        if isinstance(cd, dict) and not m.is_identity:
            from .dims import transformed as dim_transformed
            if c.extra is self.extra:
                c.extra = dict(self.extra)
            nd = dim_transformed(cd, m)
            if nd is None:
                c.extra.pop('cote', None)
            else:
                c.extra['cote'] = nd
        td = self.extra.get('tolerance') if isinstance(self.extra, dict) else None
        if isinstance(td, dict) and not m.is_identity:        # cadre de tolérancement (core.gdt)
            from .gdt import transformed as gdt_transformed
            if c.extra is self.extra:
                c.extra = dict(self.extra)
            nd = gdt_transformed(td, m)
            if nd is None:
                c.extra.pop('tolerance', None)
            else:
                c.extra['tolerance'] = nd
        sd = self.extra.get('solide') if isinstance(self.extra, dict) else None
        if isinstance(sd, dict) and not m.is_identity:        # volume 3D : son placement suit
            from .solids import transformed_extra
            if c.extra is self.extra:
                c.extra = dict(self.extra)
            c.extra['solide'] = transformed_extra(sd, m)
        cd = self.extra.get('corners') if isinstance(self.extra, dict) else None
        if isinstance(cd, dict) and not m.is_identity and getattr(c, 'path', None) is not None:
            from .corners import signature as corners_signature
            from .corners import transformed as corners_transformed    # coins réglables : ils suivent
            if c.extra is self.extra:
                c.extra = dict(self.extra)               # (retouchée autrement depuis : une courbe, elle le reste)
            nd = corners_transformed(cd, m, c.path) if cd.get('result') == corners_signature(self.path) else None
            if nd is None:
                c.extra.pop('corners', None)
            else:
                c.extra['corners'] = nd
        for key in ('dial', 'graduation'):                    # cadran, règle : leur centre, leur premier trait suivent
            gd = self.extra.get(key) if isinstance(self.extra, dict) else None
            if isinstance(gd, dict) and not m.is_identity:
                from . import dial, graduation
                if c.extra is self.extra:
                    c.extra = dict(self.extra)
                c.extra[key] = (dial if key == 'dial' else graduation).transformed(gd, m)
        if isinstance(self.extra, dict) and not m.is_identity and any(k in self.extra for k in POSED):
            turned(self.extra, c, m)
        fd = self.extra.get('forme') if isinstance(self.extra, dict) else None
        if isinstance(fd, dict) and not m.is_identity and getattr(c, 'path', None) is not None:
            from .forms import describes, transformed
            if c.extra is self.extra:
                c.extra = dict(self.extra)               # (retouchée depuis : une courbe, elle le reste)
            nd = transformed(fd, m, c.path) if describes(fd, self.path) else None
            if nd is None:
                c.extra.pop('forme', None)
            else:
                c.extra['forme'] = nd


#: objets refaits depuis leurs réglages, qui ne disent pas leur orientation : elle est gardée à côté (`extra['pose']`)
POSED = ('barcode', 'codeplate', 'braille', 'halftone')
#: tout ce que `Item._after_transform` fait suivre (une clé de plus là-bas : ici aussi)
_FOLLOWING = frozenset(POSED + ('vnd_obj', 'brut', 'tabs_xy', 'start_xy', 'lead_xy', 'open_start', 'vnd', 'cote',
                                'tolerance', 'solide', 'corners', 'dial', 'graduation', 'forme'))
#: tailles d'un code-barres, qui suivent un agrandissement (la fenêtre montre celles du dessin)
CODE_SIZES = ('module', 'height', 'text_height')


def turned(extra: dict, c: Item, m: Affine) -> None:
    """`c`, l'objet aux réglages `extra` transformé par `m` : sa rotation et son miroir cumulés ; l'échelle d'un
    code-barres dans ses tailles. Un étirement ne se garde pas : l'objet modifié reprend ses proportions."""
    from .forms import _similarity
    sim = _similarity(m)
    if sim is None or (m.a, m.b, m.c, m.d) == (1.0, 0.0, 0.0, 1.0):
        return
    s = sim[0]
    new = dict(c.extra)
    a, b, cc, d = new.pop('pose', None) or (1.0, 0.0, 0.0, 1.0)
    pose = [(m.a * a + m.c * b) / s, (m.b * a + m.d * b) / s, (m.a * cc + m.c * d) / s, (m.b * cc + m.d * d) / s]
    pose = [float(round(v)) if abs(v - round(v)) < 1e-9 else v for v in pose]
    if pose != [1.0, 0.0, 0.0, 1.0]:
        new['pose'] = pose
    if abs(s - 1.0) > 1e-9 and isinstance(extra.get('barcode'), dict):
        new['barcode'] = {k: v * s if k in CODE_SIZES and isinstance(v, (int, float)) else v
                          for k, v in extra['barcode'].items()}
    c.extra = new


def pose_of(it: Item) -> Affine:
    """L'orientation gardée par `turned`, sans déplacement."""
    p = it.extra.get('pose') if isinstance(it.extra, dict) else None
    return Affine(*(float(v) for v in p), 0.0, 0.0) if isinstance(p, (list, tuple)) and len(p) == 4 else IDENTITY


def placed_like(new: Item, old: Item, top: bool = False) -> Item:
    """`new`, refait droit, mis dans l'orientation de `old`, le même coin (bas gauche, ou haut gauche si `top`, vu
    dans le sens de l'objet) à la même place."""
    pose = pose_of(old)
    straight = pose.inverse()
    ob, nb, k = old.transformed(straight).bbox(), new.bbox(), 3 if top else 1
    if ob is None or nb is None:
        return new
    return new.transformed(pose @ Affine.translation(ob[0] - nb[0], ob[k] - nb[k]))


@dataclass
class Shape(Item):
    path: Path = field(default_factory=Path)
    filled: bool = False

    def bbox(self):
        return self.path.bbox()

    def transformed(self, m: Affine) -> 'Shape':
        c = _shallow(self)
        c.path = self.path.transformed(m)
        self._after_transform(c, m)
        return c


@dataclass
class Text(Item):
    """Texte vivant : la chaîne et la police sont gardées, le contour est
    recalculé à la demande (voir `vectordrive.core.fonts`)."""
    text: str = ''
    font: str = 'Arial'
    size: float = 10.0               # hauteur des capitales, mm
    matrix: Affine = IDENTITY        # placement (origine = ligne de base)
    align: str = 'left'              # left | center | right
    spacing: float = 0.0             # interlettrage, mm
    line_spacing: float = 1.2
    #: Contour calculé ou relu dans le fichier source (repli si la police
    #: n'est pas disponible).
    outline: Path | None = None
    #: Étirement horizontal des glyphes (1 = police telle quelle).
    width_ratio: float = 1.0

    def bbox(self):
        if self.outline:
            return self.outline.bbox()
        x, y = self.matrix.apply((0.0, 0.0))
        return (x, y, x + self.size * 0.6 * max(1, len(self.text)), y + self.size)

    def transformed(self, m: Affine) -> 'Text':
        c = _shallow(self)
        c.matrix = m @ self.matrix
        if self.outline:
            c.outline = self.outline.transformed(m)
        if self.extra.get('on_path') is not None:
            c.extra = dict(self.extra)
            c.extra['on_path'] = self.extra['on_path'].transformed(m)
        if self.extra.get('on_path') is not None or self.extra.get('arc_warp'):
            self._curved(c, m)
        if 'box' in self.extra:
            # texte dans un rectangle : le cadre suit une translation ou une
            # échelle d'axes ; une rotation le supprime (texte figé)
            c.extra = dict(c.extra)
            if m.b == 0.0 and m.c == 0.0:
                b = self.extra['box']
                xa, ya = m.apply((b['x0'], b['y0']))
                xb, yb = m.apply((b['x1'], b['y1']))
                c.extra['box'] = dict(b, x0=min(xa, xb), y0=min(ya, yb), x1=max(xa, xb), y1=max(ya, yb))
            else:
                c.extra.pop('box')
        if 'arc' in self.extra:
            # texte en arc : le centre suit une translation ; une rotation ou
            # une échelle laissent seulement la courbe porteuse (on_path)
            c.extra = dict(c.extra)
            if (m.a, m.b, m.c, m.d) == (1.0, 0.0, 0.0, 1.0):
                a = dict(self.extra['arc'])
                a['center'] = list(m.apply(tuple(a['center'])))
                c.extra['arc'] = a
            else:
                c.extra.pop('arc')
        self._after_transform(c, m)
        return c


    def _curved(self, c: 'Text', m: Affine) -> None:
        """Texte sur courbe ou sur arc : sa hauteur ne vient pas de sa matrice ; elle, l'interlettrage, le décalage et
        l'arc suivent (sinon le texte reprend son ancienne taille ou son ancienne place dès qu'on le modifie)."""
        from .forms import _similarity
        c.extra = dict(c.extra)
        sim = _similarity(m)
        s = sim[0] if sim else 1.0
        if m.a * m.d - m.b * m.c < 0:                    # miroir : gardé quand le texte est refait (`outline_for`)
            if not c.extra.pop('path_mirror', False):
                c.extra['path_mirror'] = True
        if abs(s - 1.0) > 1e-9:
            c.size, c.spacing = self.size * s, self.spacing * s
            c.matrix = c.matrix @ Affine.scaling(1.0 / s, 1.0 / s)
            if self.extra.get('path_offset'):
                c.extra['path_offset'] = float(self.extra['path_offset']) * s
        warp = self.extra.get('arc_warp')
        if warp:
            a = math.radians(float(warp.get('angle', 90.0)))
            x, y = math.cos(a), math.sin(a)
            c.extra['arc_warp'] = dict(warp, center=list(m.apply(tuple(warp['center']))), radius=warp['radius'] * s)
            if sim and (abs(m.b) > 1e-12 or m.a < 0 or sim[2]):
                c.extra['arc_warp']['angle'] = round(
                    math.degrees(math.atan2(m.b * x + m.d * y, m.a * x + m.c * y)) % 360.0, 9)


@dataclass
class Image(Item):
    """Image bitmap posée dans le dessin.

    `matrix` envoie le carré unité de l'image (u, v) ∈ [0, 1]², v vers le
    bas comme dans un fichier image, sur le plan de travail en mm.
    `data` : contenu brut, au format `fmt` ('dib' = BITMAPINFOHEADER +
    pixels, comme TypeEdit ; 'png'…).
    """
    data: bytes = b''
    fmt: str = 'dib'
    matrix: Affine = IDENTITY

    def corners(self) -> list[tuple[float, float]]:
        return [self.matrix.apply(p) for p in ((0, 0), (1, 0), (1, 1), (0, 1))]

    def bbox(self):
        pts = self.corners()
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def transformed(self, m: Affine) -> 'Image':
        c = copy.copy(self)
        c.matrix = m @ self.matrix
        self._after_transform(c, m)
        return c


@dataclass
class Group(Item):
    children: list[Item] = field(default_factory=list)

    def bbox(self):
        return bbox_union(ch.bbox() for ch in self.children if ch.visible) or bbox_union(ch.bbox() for ch in self.children)

    def transformed(self, m: Affine) -> 'Group':
        c = _shallow(self)
        c.children = [ch.transformed(m) for ch in self.children]
        self._after_transform(c, m)
        return c


def _shallow(item: Item) -> Item:
    """`copy.copy(item)`, sans son détour (15/12) quand sa classe est ordinaire (`_plain`)."""
    cls = type(item)
    fast = _PLAIN_COPY.get(cls)
    if fast is None:
        fast = _PLAIN_COPY[cls] = _plain(cls)
    if not fast:
        return copy.copy(item)
    c = cls.__new__(cls)
    c.__dict__.update(item.__dict__)
    return c


def struct_copy(item: Item) -> Item:
    """Copie de la structure (objets, groupes, dictionnaires `extra`) qui
    partage les tracés : ceux-ci ne sont jamais modifiés en place (toute
    transformation crée un nouveau `Path`). Coût proportionnel au nombre
    d'objets, pas au nombre de segments."""
    c = _shallow(item)
    c.extra = dict(item.extra)
    if isinstance(item, Group):
        c.children = [struct_copy(ch) for ch in item.children]
    return c


#: classe d'objet → sa copie superficielle est-elle celle d'un objet ordinaire (`_plain`) ?
_PLAIN_COPY: dict = {}


def _plain(cls) -> bool:
    """`copy.copy` d'un objet de `cls` = nouvel objet + même `__dict__` : pas de `__copy__`, de `__reduce__`, de
    `__getstate__`/`__setstate__`, `__getnewargs__` ni de `__slots__` à elle (une classe d'un plugin peut en avoir :
    `copy.copy` alors). Quatre fois plus rapide pour les instantanés d'annulation d'un grand dessin."""
    return (getattr(cls, '__copy__', None) is None and getattr(cls, '__setstate__', None) is None
            and getattr(cls, '__getnewargs__', None) is None and getattr(cls, '__getnewargs_ex__', None) is None
            and cls.__reduce_ex__ is object.__reduce_ex__ and cls.__reduce__ is object.__reduce__
            and getattr(cls, '__getstate__', object.__getstate__) is object.__getstate__
            and not any('__slots__' in vars(k) for k in cls.__mro__[:-1])
            and cls not in getattr(copy, '_copy_dispatch', {}) and cls not in copyreg.dispatch_table)


def struct_copies(items: list) -> list:
    """`struct_copy` de chaque objet, par le moteur natif s'il est là."""
    from . import scene_native as SN
    for cls in (Shape, Text, Image, Group):
        if cls not in _PLAIN_COPY:
            _PLAIN_COPY[cls] = _plain(cls)
    got = SN._ask('copies', items, object.__new__, _PLAIN_COPY, struct_copy)
    return [struct_copy(it) for it in items] if got is None else got


def struct_copy_layers(layers: list['Layer']) -> list['Layer']:
    out = []
    for L in layers:
        c = copy.copy(L)
        c.items = struct_copies(L.items)
        c.extra = dict(L.extra)
        out.append(c)
    return out


def _own_paths(layers):
    """Les tracés des objets terminaux de ces calques (formes, contours des textes)."""
    for L in layers:
        for it in L.items:
            for leaf in _leaf_items(it) if getattr(it, 'children', None) is not None else (it,):
                d = leaf.__dict__
                p = d.get('path')
                if p is None:
                    p = d.get('outline')
                if p is not None:
                    yield p


def _origins(layers, checked: bool) -> list:
    """Les tracés entiers de ces calques qui disent d'où ils viennent (`_from`), déjà vérifiés ou pas encore."""
    from . import scene_native as SN
    got = SN._ask('origins', [L.items for L in layers], checked)
    if got is None:
        got = [p for p in _own_paths(layers) if type(p) is Path and (how := p.__dict__.get('_from')) is not None
               and bool(how[2]) is checked]
    return got


def _unused(layers, paths: list) -> list:
    """Ceux de `paths` qu'aucun objet de ces calques n'emploie."""
    from . import scene_native as SN
    got = SN._ask('unused', [L.items for L in layers], paths)
    if got is None:
        used = {id(p) for p in _own_paths(layers)}
        got = [p for p in paths if id(p) not in used]
    return got


def fold_steps(stack: list, layers: list) -> int:
    """Pas de Défaire (ou de Refaire) `stack` [(calques, …)] : les deux derniers restent entiers (Ctrl+Z répond aussitôt),
    celui d'avant ne garde plus en double les tracés simplement transformés (`geom.fold`) ; ceux du dernier sont vérifiés,
    pour la suite. `layers` : les calques du dessin, dont les tracés ne sont jamais repliés. Rend le nombre de tracés
    repliés."""
    if not stack:
        return 0
    for p in _origins(stack[-1][0], False):
        trace_origin(p)
    if len(stack) < 3:
        return 0
    old = _origins(stack[-3][0], True)
    for kept in (layers, stack[-1][0], stack[-2][0]):
        if not old:
            return 0
        old = _unused(kept, old)
    return sum(fold(p) for p in old)


def unfold_step(step) -> None:
    """Les tracés d'un pas qui va revenir dans le dessin, refaits d'un coup (`geom.fold`)."""
    from . import memory
    with memory.bulk():
        for p in _own_paths(step[0]):
            p.contours                                   # noqa: B018 — lire ses contours le refait


def prepare_steps(steps, seconds: float = 0.012):
    """Refait les tracés repliés de ces pas, du dernier au premier ; s'arrête (`yield`) toutes les `seconds` pour que
    l'application réponde entre deux morceaux."""
    from . import memory
    todo = (p for step in reversed(steps) for p in _own_paths(step[0]) if type(p) is not Path)
    more = True
    while more:
        end = time.perf_counter() + seconds
        with memory.bulk(2000):
            for p in todo:
                p.contours                               # noqa: B018 — lire ses contours le refait
                if time.perf_counter() > end:
                    break
            else:
                more = False
        yield


def _walk_children(item):
    """Descendants d'un objet (enfants des groupes, en profondeur)."""
    for ch in getattr(item, 'children', ()) or ():
        yield ch
        yield from _walk_children(ch)


def _leaf_items(item):
    """Objets terminaux d'un objet (lui-même, ou les feuilles de ses groupes)."""
    kids = getattr(item, 'children', None)
    if kids is None:
        yield item
        return
    for ch in kids:
        yield from _leaf_items(ch)


def drop_source_object(item: Item) -> None:
    """Oublie l'objet TypeEdit d'origine (texte ou cote édité, copié…)."""
    if 'vnd_obj' in item.extra:
        item.extra = {k: v for k, v in item.extra.items() if k not in ('vnd_obj', 'vnd_moved', 'vnd_shift')}


@dataclass
class Layer:
    name: str = 'Plan 1'
    items: list[Item] = field(default_factory=list)
    visible: bool = True
    locked: bool = False
    id: str = field(default_factory=new_id)
    extra: dict = field(default_factory=dict)
    #: Outil (= couleur) du calque, comme dans TypeEdit : les objets créés
    #: dans le calque prennent cet outil.
    tool: int = 0


@dataclass
class Document:
    layers: list[Layer] = field(default_factory=lambda: [Layer()])
    plate: Plate | None = None
    tools: list[Tool] = field(default_factory=lambda: [
        Tool(i, c, f'Outil {i + 1}') for i, c in enumerate(DEFAULT_TOOL_COLORS)])
    #: Fichier d'origine, format et remarques de lecture.
    source_path: str = ''
    source_format: str = ''
    report: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    #: Identifiant du calque actif (vide : le premier).
    active: str = ''

    # --- parcours ---------------------------------------------------------
    def iter_items(self, *, visible_only: bool = False) -> Iterator[Item]:
        """Tous les objets de premier niveau, calque par calque."""
        for layer in self.layers:
            if visible_only and not layer.visible:
                continue
            for it in layer.items:
                if not visible_only or it.visible:
                    yield it

    def iter_leaves(self, *, visible_only: bool = False) -> Iterator[Item]:
        """Objets feuilles (groupes dépliés)."""
        def walk(it):
            if isinstance(it, Group):
                for ch in it.children:
                    if not visible_only or ch.visible:
                        yield from walk(ch)
            else:
                yield it
        for it in self.iter_items(visible_only=visible_only):
            yield from walk(it)

    def bbox(self, *, include_plate: bool = False, visible_only: bool = False):
        from . import scene_native
        box = scene_native.union(list(self.iter_items(visible_only=visible_only)))
        if include_plate and self.plate:
            p = self.plate
            box = bbox_union([box, (p.x, p.y, p.x + p.width, p.y + p.height)])
        return box

    def page_box(self, *, include_plate: bool = True):
        """Le cadre de la page d'un fichier écrit : ce qui se voit (calques, objets et membres de groupes masqués ne
        comptent pas, ils ne sont pas écrits) et la plaque ; rien ne se voit : le dessin entier."""
        def shown(items):
            for it in items:
                if not it.visible:
                    continue
                if isinstance(it, Group):
                    yield from shown(it.children)
                else:
                    yield it.bbox()
        box = bbox_union(b for L in self.layers if L.visible for b in shown(L.items))
        if include_plate and self.plate:
            p = self.plate
            return bbox_union([box, (p.x, p.y, p.x + p.width, p.y + p.height)])
        return box or self.bbox()

    def tool_width(self, index: int) -> float:
        for t in self.tools:
            if t.index == index:
                return float(getattr(t, 'width', 0.0) or 0.0)
        return 0.0

    def tool_color(self, index: int) -> str:
        for t in self.tools:
            if t.index == index:
                return t.color
        return DEFAULT_TOOL_COLORS[index % len(DEFAULT_TOOL_COLORS)]

    def item_color(self, it) -> str:
        """Couleur d'un objet : celle de son outil, ou la couleur propre d'une courbe lue dans TypeEdit, tant qu'elle reste sur
        cet outil. Sans couleur propre, TypeEdit écrit du noir ; une courbe blanche, qu'il ne montre plus, reste visible ici."""
        user = own_color(it)                             # la couleur donnée à l'objet : quel que soit son outil
        if user:
            return user
        own = it.extra.get('te_color') if isinstance(it.extra, dict) else None
        if own and len(own) == 2 and own[1] == int(it.tool) and str(own[0]).lower() not in ('#000000', '#ffffff'):
            return own[0]
        return self.tool_color(it.tool)

    def tool_colors(self, items) -> dict:
        """{outil: couleur} des objets `items` (groupes dépliés) : leurs couleurs, à emporter
        avec eux dans un autre dessin (symbole, import)."""
        out = {}
        for it in items:
            for leaf in _leaf_items(it):
                out.setdefault(int(leaf.tool), self.tool_color(int(leaf.tool)))
        return out

    def adopt_tool_colors(self, items, colors: dict) -> dict:
        """Objets venus d'un autre dessin (`colors` : {outil: couleur} là-bas) : ils gardent leurs
        couleurs ici. Un outil de même couleur est repris ; sinon l'outil de même numéro prend la
        couleur s'il ne sert à rien d'autre, ou un outil neuf est ajouté. Rend {ancien: nouveau}."""
        used = {int(lf.tool) for L in self.layers for it in L.items for lf in _leaf_items(it)}
        remap = {}
        for idx, col in sorted((int(k), str(v)) for k, v in (colors or {}).items()):
            want = col.lower()
            if self.tool_color(idx).lower() == want:
                continue
            same = next((t.index for t in self.tools if t.color.lower() == want), None)
            if same is not None:
                remap[idx] = same
                continue
            if idx not in used and idx not in remap.values():
                self.tools = [t for t in self.tools if t.index != idx] + [Tool(idx, col, f'Outil {idx + 1}')]
                self.tools.sort(key=lambda t: t.index)
                continue
            new = max([t.index for t in self.tools] + list(used) + list(remap.values()) + [idx]) + 1
            self.tools.append(Tool(new, col, f'Outil {new + 1}'))
            remap[idx] = new
        if remap:
            for it in items:
                for leaf in [it] + list(_walk_children(it)):
                    leaf.tool = remap.get(int(leaf.tool), leaf.tool)
        return remap

    def find(self, item_id: str) -> Item | None:
        for it in self.iter_leaves():
            if it.id == item_id:
                return it
        return None

    @property
    def active_layer(self) -> Layer:
        if not self.layers:
            self.layers.append(Layer())
        for L in self.layers:
            if L.id == self.active:
                return L
        return self.layers[0]

    def layer_of(self, item: Item) -> Layer | None:
        """Calque contenant l'objet de premier niveau `item`."""
        for L in self.layers:
            if any(it is item for it in L.items):
                return L
        return None

    def layers_of(self, items) -> list:
        """`layer_of` de chaque objet, le dessin parcouru une seule fois."""
        home: dict = {}
        for L in self.layers:
            for it in L.items:
                home.setdefault(id(it), L)
        return [home.get(id(it)) for it in items]

    def home_for(self, items) -> Layer:
        """Le calque où poser l'objet qui remplace `items` (encore dans le dessin) : le calque actif ; s'il est masqué
        ou verrouillé, celui du plus haut d'entre eux qui se voie et se modifie — ils disparaîtraient avec lui, sans
        être usinés."""
        act = self.active_layer
        if act.visible and not act.locked:
            return act
        ids = {id(it) for it in items}
        for L in reversed(self.layers):
            if L.visible and not L.locked and any(
                    id(it) in ids or any(id(x) in ids for x in _walk_children(it)) for it in L.items):
                return L
        return act

    def infer_layer_tools(self) -> None:
        """Outil de chaque calque = outil le plus fréquent de ses objets
        (fichiers importés sans notion d'outil par calque)."""
        from collections import Counter
        for L in self.layers:
            c = Counter(getattr(it, 'tool', 0) for it in L.items)
            if c:
                L.tool = c.most_common(1)[0][0]

    def add(self, item: Item, layer: Layer | None = None) -> Item:
        (layer or self.active_layer).items.append(item)
        return item

    def stats(self) -> dict:
        n_items = n_contours = n_segments = 0
        for it in self.iter_leaves():
            n_items += 1
            p = it.path if isinstance(it, Shape) else getattr(it, 'outline', None)
            if p:
                n_contours += len(p.contours)
                n_segments += p.segment_count()
        return {'objets': n_items, 'contours': n_contours, 'segments': n_segments}
