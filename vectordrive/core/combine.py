"""Combiner, décombiner, englobants / englobés ; répartir.

* **Combiner** : plusieurs formes → une seule (ses contours gardés tels
  quels) ; une lettre « O » importée en deux contours séparés devient une
  forme à trou.
* **Décombiner** : une forme à plusieurs contours → une forme par contour.
* **Englobants / englobés** : chaque contour fermé extérieur reçoit les
  contours qu'il contient directement (trous) ; un îlot dans un trou
  repart comme extérieur. Sens normalisé pour la FAO : extérieurs dans le
  sens trigonométrique, trous dans le sens horaire (types TypeEdit 1 et 2).
* **Répartir** : espacements égaux (entre bords ou entre centres) le long
  de X ou de Y, le premier et le dernier objet restant en place.
"""
from __future__ import annotations

import functools
from typing import NamedTuple

import numpy as np

from . import progress
from .document import OWN_COLOR, Group, Item, Shape, Text, own_color, struct_copy
from .geom import Affine, Contour, Path


#: repères FAO posés à la main sur une forme (points du dessin) : chacun va au morceau qui porte son contour
MARKS = ('tabs_xy', 'start_xy', 'lead_xy', 'open_start')


def in_state(it: Item, visible: bool, locked: bool) -> Item:
    """`it` sorti d'un groupe : masqué ou verrouillé si le groupe l'était (une copie, même identifiant) ; lui-même s'il
    n'y a rien à changer."""
    visible, locked = it.visible and visible, it.locked or locked
    if (it.visible, it.locked) == (visible, locked):
        return it
    c = struct_copy(it)
    c.visible, c.locked = visible, locked
    return c


def freed(group: Group) -> list[Item]:
    """Le contenu d'un groupe qu'on dégroupe."""
    return [in_state(ch, group.visible, group.locked) for ch in group.children]


class Leaf(NamedTuple):
    """Un objet terminal et d'où il vient : `item`, masqué ou verrouillé avec ses groupes ; `source`, l'objet du
    dessin ; `ids`, les identifiants de ses groupes puis le sien ; `top`, l'objet de premier niveau qui le porte."""
    item: Item
    source: Item
    ids: tuple
    top: Item


def traced(items) -> list[Leaf]:
    """Les objets terminaux, groupes dépliés."""
    out = []

    def walk(it, visible, locked, ids, top):
        ids += (it.id,)
        if isinstance(it, Group):
            for ch in it.children:
                walk(ch, visible and it.visible, locked or it.locked, ids, top)
        else:
            out.append(Leaf(in_state(it, visible, locked), it, ids, top))
    for it in items:
        walk(it, True, False, (), it)
    return out


def _outline(it: Item) -> Path | None:
    return it.path if isinstance(it, Shape) else it.outline if isinstance(it, Text) else None


def _traced_paths(items) -> list:
    """[(objet terminal, son tracé)] de ceux qui en ont un."""
    return [(leaf, _outline(leaf.item)) for leaf in traced(items) if _outline(leaf.item)]


def _leaf_paths(items):
    for leaf, path in _traced_paths(items):
        yield leaf.item, path


def without_path(items) -> list[Item]:
    """Ce que Combiner et Englobants ne peuvent pas prendre (images, textes sans tracé), groupes dépliés : à garder."""
    return [leaf.item for leaf in traced(items) if not _outline(leaf.item)]


def _kept(items, made: dict) -> dict:
    """`made` et ce que `without_path` garde : chacun vient de lui-même."""
    for leaf in traced(items):
        if not _outline(leaf.item):
            made.setdefault(leaf.item.id, []).append(leaf)
    return made


def _filled(pairs) -> bool:
    """La forme combinée est pleine si toutes les formes combinées l'étaient (un texte compte plein) : un texte
    combiné avec un contour ne remplit plus ce contour (demande du 19/11 : « combiner remplit couleur et c'est
    persistant en décombinant »)."""
    return bool(pairs) and all(getattr(it, 'filled', False) or isinstance(it, Text) for it, _p in pairs)


def _part(it: Item, path: Path, filled: bool) -> Shape:
    """Un morceau de `it` : son nom, son outil, sa couleur propre, sa visibilité, son verrou."""
    sh = Shape(path=path, name=it.name, tool=it.tool, filled=filled, visible=it.visible, locked=it.locked)
    color = own_color(it)
    if color:
        sh.extra[OWN_COLOR] = color
    return sh


def _away(path: Path, x: float, y: float) -> float:
    """Distance (au carré) d'un point au tracé."""
    best = float('inf')
    for c in path.contours:
        if c.segments:
            p = np.asarray(c.flatten(0.01), dtype=float)[:, :2]
            if c.closed:
                p = np.vstack((p, p[:1]))
            a, d = p[:-1], np.diff(p, axis=0)
            n = np.maximum((d * d).sum(axis=1), 1e-18)
            t = np.clip(((np.array((x, y)) - a) * d).sum(axis=1) / n, 0.0, 1.0)
            q = a + d * t[:, None] - (x, y)
            best = min(best, float((q * q).sum(axis=1).min()))
    return best


def _share_marks(it: Item, parts: list) -> None:
    """Les pontets et points de départ posés à la main sur `it`, chacun au morceau dont le contour le porte."""
    for key in MARKS:
        for m in it.extra.get(key) or []:
            to = parts[0] if len(parts) == 1 else min(parts, key=lambda sh: _away(sh.path, float(m[0]), float(m[1])))
            to.extra.setdefault(key, []).append(list(m))


def combined(items: list[Item]) -> tuple[Shape | None, dict]:
    """(la forme de `combine`, {identifiant d'un objet rendu : les `Leaf` qui y sont fondus})"""
    pairs = _traced_paths(items)
    if not pairs:
        return None, {}
    first = [(leaf.item, path) for leaf, path in pairs]
    sh = _part(first[0][0], Path([c for _leaf, path in pairs for c in path.contours]), _filled(first))
    sh.visible, sh.locked = any(it.visible for it, _p in first), all(it.locked for it, _p in first)
    for it, _p in first:
        _share_marks(it, [sh])
    return sh, _kept(items, {sh.id: [leaf for leaf, _path in pairs]})


def combine(items: list[Item]) -> Shape | None:
    """Tous les contours dans une forme : outil, couleur et nom du premier objet."""
    return combined(items)[0]


def separate(item: Item) -> tuple[list[Item], dict]:
    """(`uncombine`, {identifiant d'un objet rendu : le `Leaf` d'où il vient})."""
    out, made = [], {}
    for leaf in traced([item]):
        it = leaf.item
        path = _outline(it)
        cs = [c for c in path.contours if c.segments] if path else []
        if not cs or (len(cs) == 1 and isinstance(it, Shape)):
            parts = [it]                                 # image, texte sans tracé, un seul contour : lui-même
        else:
            full = getattr(it, 'filled', False) or isinstance(it, Text)
            parts = [_part(it, Path([c]), full and c.closed) for c in cs]
            _share_marks(it, parts)
        out += parts
        for sh in parts:
            made.setdefault(sh.id, []).append(leaf)
    return out, made


def uncombine(item: Item) -> list[Item]:
    """Une forme par contour ; un contour ouvert n'est jamais plein. Ce qui n'a pas de contour (image, texte sans
    tracé) est rendu tel quel : séparer ne retire rien du dessin (19/12)."""
    return separate(item)[0]


def pieces(shape: Shape) -> list[Shape]:
    """Les pièces d'une forme : chaque contour extérieur avec ses trous, chaque contour ouvert ; [la forme elle-même]
    s'il n'y en a qu'une."""
    parts = combine_nested([shape])
    return parts if len(parts) > 1 else [shape]


# --- englobants / englobés ---------------------------------------------------------

def _polygon(c: Contour) -> np.ndarray:
    return np.asarray(c.flatten(0.01), dtype=float)


def _inside(pt, poly: np.ndarray) -> bool:
    """Point dans un polygone (règle pair-impair, demi-droite horizontale)."""
    x, y = pt
    xa, ya = poly[:-1, 0], poly[:-1, 1]
    xb, yb = poly[1:, 0], poly[1:, 1]
    cross = (ya > y) != (yb > y)
    with np.errstate(divide='ignore', invalid='ignore'):
        xi = xa + (y - ya) * (xb - xa) / (yb - ya)
    return bool(np.count_nonzero(cross & (x < xi)) % 2)


def _probe(c: Contour, poly: np.ndarray):
    """Point représentatif d'un contour : milieu de son premier segment
    (évite un sommet partagé avec le contour voisin)."""
    if c.segments:
        return c.segments[0].point(0.5)
    return tuple(poly[0])


def nest(contours: list[Contour]) -> list[tuple[Contour, list[Contour]]]:
    """[(extérieur, [trous])] pour des contours fermés ; un contour ouvert
    forme seul son groupe (sans trou)."""
    return [(outer, holes) for outer, holes, _ranks in _nest_ranks(contours)]


def _nest_ranks(contours: list[Contour]) -> list[tuple[Contour, list[Contour], list[int]]]:
    """`nest`, avec le rang dans `contours` de l'extérieur puis des trous."""
    at = [i for i, c in enumerate(contours) if c.closed and c.segments]
    closed = [contours[i] for i in at]
    opened = [(i, c) for i, c in enumerate(contours) if not c.closed and c.segments]
    polys = [_polygon(c) for c in closed]
    signed = [c.signed_area() for c in closed]       # (l'aire d'un contour courbe se paie : une seule fois)
    areas = [abs(a) for a in signed]
    boxes = [c.bbox() for c in closed]
    order = sorted(range(len(closed)), key=lambda i: -areas[i])
    depth = {}
    kids: dict = {}
    frames = np.array([boxes[i] for i in order], dtype=float).reshape(-1, 4)     # du plus grand au plus petit
    for rank, i in enumerate(order):
        progress.step(rank, len(order))
        pt = _probe(closed[i], polys[i])
        best = None
        b, bi = frames[:rank], boxes[i]              # (22/12 : 6 000 formes, 18 millions de cadres comparés un à un)
        around = (b[:, 0] <= bi[0] + 1e-9) & (b[:, 1] <= bi[1] + 1e-9) & (bi[2] <= b[:, 2] + 1e-9) & \
            (bi[3] <= b[:, 3] + 1e-9)
        for k in np.flatnonzero(around):             # plus grands d'abord
            j = order[k]
            if _inside(pt, polys[j]) and (best is None or areas[j] < areas[best]):
                best = j
        kids.setdefault(best, []).append(i)          # (dans l'ordre de `order`)
        depth[i] = 0 if best is None else depth[best] + 1
    groups = []
    for i in order:
        if depth[i] % 2 == 0:
            outer = closed[i]
            if signed[i] < 0:
                outer = outer.reversed()
            holes, ranks = [], [at[i]]
            for k in kids.get(i, ()):
                h = closed[k]
                holes.append(h.reversed() if signed[k] > 0 else h)
                ranks.append(at[k])
            groups.append((outer, holes, ranks))
    groups += [(c, [], [i]) for i, c in opened]
    return groups


def nested(items: list[Item]) -> tuple[list[tuple[Shape, Leaf]], dict]:
    """([(forme, objet d'où vient son contour extérieur)], {identifiant d'un objet rendu : les `Leaf` qui y sont
    fondus}) : chaque forme garde l'outil, la couleur propre, le nom, l'état de cet objet (19/12)."""
    pairs = _traced_paths(items)
    filled = _filled([(leaf.item, path) for leaf, path in pairs])
    owners = [leaf for leaf, path in pairs for _c in path.contours]
    out, parts, made = [], {}, {}
    for outer, holes, ranks in _nest_ranks([c for _leaf, path in pairs for c in path.contours]):
        src = owners[ranks[0]]
        sh = _part(src.item, Path([outer] + holes), filled and outer.closed)
        sh.visible = any(owners[r].item.visible for r in ranks)  # un trou montré ne disparaît pas dans un cadre masqué
        out.append((sh, src))
        made[sh.id] = list({id(owners[r]): owners[r] for r in ranks}.values())
        for leaf in made[sh.id]:
            parts.setdefault(id(leaf), []).append(sh)
    for leaf, _path in pairs:
        if id(leaf) in parts:
            _share_marks(leaf.item, parts[id(leaf)])
    return out, _kept(items, made)


def combine_nested(items: list[Item]) -> list[Shape]:
    return [sh for sh, _src in nested(items)[0]]


# --- répartir ------------------------------------------------------------------

def _sized(move):
    """Sans les objets vides (un texte fait d'espaces, un tracé sans segment) : ils n'ont pas de place, ils reviennent
    tels quels à leur rang (30/12 : Répartir et Même taille échouaient)."""
    @functools.wraps(move)
    def run(items, *args, **kw):
        full = [i for i, it in enumerate(items) if it.bbox() is not None]
        if len(full) == len(items):
            return move(items, *args, **kw)
        out = list(items)
        for i, it in zip(full, move([items[i] for i in full], *args, **kw) if full else ()):
            out[i] = it
        return out
    return run


@_sized
def distribute(items: list[Item], axis: str = 'x', mode: str = 'gaps') -> list[Item]:
    """Copies translatées de `items` (même ordre) : espaces égaux entre
    bords (`gaps`) ou entre centres (`centers`) le long de `axis`."""
    if len(items) < 3:
        return list(items)
    k = 0 if axis == 'x' else 1
    boxes = [it.bbox() for it in items]
    lo = lambda b: b[k]
    hi = lambda b: b[k + 2]
    order = sorted(range(len(items)), key=lambda i: (lo(boxes[i]) + hi(boxes[i])) / 2)
    first, last = order[0], order[-1]
    out = list(items)
    if mode == 'centers':
        c0 = (lo(boxes[first]) + hi(boxes[first])) / 2
        c1 = (lo(boxes[last]) + hi(boxes[last])) / 2
        step = (c1 - c0) / (len(items) - 1)
        for n, i in enumerate(order[1:-1], 1):
            c = (lo(boxes[i]) + hi(boxes[i])) / 2
            d = c0 + n * step - c
            out[i] = items[i].transformed(Affine.translation(d, 0) if k == 0 else Affine.translation(0, d))
        return out
    span = hi(boxes[last]) - lo(boxes[first])
    widths = sum(hi(boxes[i]) - lo(boxes[i]) for i in order)
    gap = (span - widths) / (len(items) - 1)
    pos = hi(boxes[first]) + gap
    for i in order[1:-1]:
        d = pos - lo(boxes[i])
        out[i] = items[i].transformed(Affine.translation(d, 0) if k == 0 else Affine.translation(0, d))
        pos += hi(boxes[i]) - lo(boxes[i]) + gap
    return out


@_sized
def space_fixed(items: list[Item], axis: str = 'x', gap: float = 1.0) -> list[Item]:
    """Copies translatées (même ordre) : les objets se suivent le long de
    `axis` avec un écart imposé entre bords ; le premier (le plus à gauche
    ou le plus bas) reste en place."""
    if len(items) < 2:
        return list(items)
    k = 0 if axis == 'x' else 1
    boxes = [it.bbox() for it in items]
    order = sorted(range(len(items)), key=lambda i: (boxes[i][k] + boxes[i][k + 2]) / 2)
    out = list(items)
    pos = boxes[order[0]][k + 2] + gap
    for i in order[1:]:
        d = pos - boxes[i][k]
        out[i] = items[i].transformed(Affine.translation(d, 0) if k == 0 else Affine.translation(0, d))
        pos += boxes[i][k + 2] - boxes[i][k] + gap
    return out


def same_size(items: list[Item], which: str = 'both', ref: int = -1, keep_ratio: bool = False) -> list[Item]:
    """Copies mises à la largeur (`w`), à la hauteur (`h`) ou aux deux
    (`both`) de l'objet de référence `ref`, chacune autour de son centre ;
    `keep_ratio` : proportions gardées (seule la dimension demandée compte)."""
    rb = items[ref].bbox() or next((b for b in (it.bbox() for it in items) if b), None)     # (référence vide : la suivante)
    if rb is None:
        return list(items)
    rw, rh = rb[2] - rb[0], rb[3] - rb[1]
    out = []
    for it in items:
        b = it.bbox()
        if b is None:                                    # un texte fait d'espaces : rien à étirer
            out.append(it)
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        sx = rw / w if which in ('w', 'both') and w > 1e-12 else 1.0
        sy = rh / h if which in ('h', 'both') and h > 1e-12 else 1.0
        if keep_ratio and which != 'both':
            sx = sy = sx if which == 'w' else sy
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        m = Affine.translation(cx, cy) @ Affine.scaling(sx, sy) @ Affine.translation(-cx, -cy)
        out.append(it if (abs(sx - 1) < 1e-12 and abs(sy - 1) < 1e-12) else it.transformed(m))
    return out


# --- décomposer, supprimer des contours -------------------------------------------

def contour_depths(contours: list[Contour]) -> list[int]:
    """Profondeur d'emboîtement de chaque contour : 0 = extérieur, 1 = trou,
    2 = île dans un trou… ; −1 pour un contour ouvert ou vide."""
    idx = [i for i, c in enumerate(contours) if c.closed and c.segments]
    polys = {i: _polygon(contours[i]) for i in idx}
    areas = {i: abs(contours[i].signed_area()) for i in idx}
    boxes = {i: contours[i].bbox() for i in idx}
    order = sorted(idx, key=lambda i: -areas[i])
    depth = {}
    for rank, i in enumerate(order):
        pt = _probe(contours[i], polys[i])
        best = None
        bi = boxes[i]
        for j in order[:rank]:
            b = boxes[j]
            if not (b[0] <= bi[0] + 1e-9 and b[1] <= bi[1] + 1e-9 and bi[2] <= b[2] + 1e-9 and bi[3] <= b[3] + 1e-9):
                continue
            if _inside(pt, polys[j]) and (best is None or areas[j] < areas[best]):
                best = j
        depth[i] = 0 if best is None else depth[best] + 1
    return [depth.get(i, -1) for i in range(len(contours))]


def remove_contours(path: Path, mode: str = 'holes', min_size: float = 0.0) -> Path:
    """'holes' : retire les trous (profondeur impaire) ; 'outer' : retire les
    contours extérieurs (garde les trous, devenus pleins) ; 'small' : retire
    les contours dont la plus grande dimension est inférieure à min_size."""
    cs = path.contours
    if mode == 'small':
        keep = []
        for c in cs:
            b = c.bbox()
            if b and max(b[2] - b[0], b[3] - b[1]) >= min_size:
                keep.append(c)
        return Path(keep)
    depth = contour_depths(cs)
    if mode == 'holes':
        return Path([c for c, d in zip(cs, depth) if d % 2 == 0 or d < 0])
    return Path([c for c, d in zip(cs, depth) if d % 2 == 1 or d < 0])


def same_shape(a, b) -> bool:
    """Le même tracé, rempli pareil : la commande n'a rien changé à cette forme."""
    return isinstance(a, Shape) and isinstance(b, Shape) and a.path == b.path and bool(a.filled) == bool(b.filled)


def explode(path: Path) -> list[Path]:
    """Un tracé par segment (traits ouverts d'un seul segment)."""
    out = []
    for c in path.contours:
        for s in (c.close() if c.closed else c).segments:     # fermeture implicite comprise
            out.append(Path([Contour([s], False)]))
    return out
