"""Calcul des parcours 2D et 2,5D : gravure sur le trait, détourage,
poche, perçage, marquage laser.

Les régions (contours fermés) passent par shapely : décalages au rayon de
l'outil, intérieur / extérieur, liaisons des poches. Les courbes sont
aplaties à la tolérance du réglage FAO.
"""
from __future__ import annotations

import math

from ..core.document import Document, Group, Shape, Text
from ..core.geom import Path
from .model import CamSetup, CamTool, Move, Operation, Toolpath
from .post_native import feed_along, ring_from
from . import post_native as _PN
from . import vite_native
from ..core import progress
from ..core import memory as _memory
from ..core import surface2d as _S2

#: angle de la rampe d'entrée (°)
RAMP_ANGLE = 5.0
#: angle de la plongée angulaire au plus (°) : 89 (demande du 16/11, 23 h 25 ; il était ramené à 45 sans le dire)
RAMP_ANGLE_MAX = 89.0


# --- géométrie source ------------------------------------------------------------

def _leaves(items):
    for it in items:
        if not it.visible:
            continue
        if isinstance(it, Group):
            yield from _leaves(it.children)
        else:
            yield it


#: objets retenus pour le calcul en cours (mode sélection, `compute_all(only=…)`) ; None : tous.
#: Variable de contexte : un calcul dans un fil de fond ne restreint pas l'interface.
import functools as _functools  # noqa: E402
import operator as _operator  # noqa: E402
import contextvars as _cv
_ONLY = _cv.ContextVar('vectordrive_cam_only', default=None)
#: calques déjà lus par le calcul de toutes les opérations (`_Leaves`, le dessin n'y change pas) ; None : lus à chaque fois
_LEAVES = _cv.ContextVar('vectordrive_cam_leaves', default=None)
#: régions déjà rentrées et élargies pour les entrées tangentes de l'opération en cours (`_lead_sides`)
_SIDES = _cv.ContextVar('vectordrive_cam_lead_sides', default=None)
#: tri des contours manuel (TypeEdit) : les chaînes gardent l'ordre du dessin
_DRAWING_ORDER = _cv.ContextVar('vectordrive_cam_drawing_order', default=False)
_RAMP_LIMIT = _cv.ContextVar('vectordrive_cam_ramp_limit', default=0.0)    # distance maxi de la rampe (TE, page 653)
#: parcours des opérations d'avant, pour une opération « liée au parcours précédent » (sinon None)
_PREVIOUS = _cv.ContextVar('vectordrive_cam_previous', default=None)
#: gravure en relief, dans une gamme : parcours déjà calculés des opérations d'avant, lus seulement par
#: `gamme.chain_toolpaths` (ce que la gamme a coupé ; sinon None : recalculés) — à part de `_PREVIOUS` (relief8)
_CHAIN = _cv.ContextVar('vectordrive_cam_chain', default=None)
#: gravure en relief limitée au passage de l'outil (demande du 29/11) : les avertissements
BAND_NOTE = 'cadre englobant ignoré — seulement le passage de l’outil le long des formes, rien jusqu’au cadre'
LIMIT_OFF = 'nombre de passes limité sans effet (pas d’usinage entre le passage de la dernière fraise et le cadre)'
#: avertissement des contours en double comptés une fois (voir `drop_doubles`)
DOUBLES_NOTE = '{0} contour(s) en double compté(s) une fois (règle pair-impair) — « Superposés » (à) pour les retirer'
#: poche au nombre de passes limité : sa région d'origine, d'où ses cadres sont tirés (`keep_exteriors`) — pas de la bande
_FRAME_SRC = _cv.ContextVar('vectordrive_cam_frame_src', default=None)
#: … et ses vraies parois, à la largeur de sa bande : (bords, largeur) — la finition ne suit qu'elles (`band_walls`)
_BAND = _cv.ContextVar('vectordrive_cam_band', default=None)


def previous_toolpaths() -> list:
    """Parcours déjà calculés des opérations d'avant (opération liée au
    parcours précédent, pendant `compute_all`) ; [] sinon."""
    return _PREVIOUS.get() or []


DRAWN_PATH = 'parcours_dessin'             # trait de « Parcours en dessin » : usiné seulement choisi
#: clé de `Layer.extra` : calque que le calcul ne lit pas (le programme U01 écrit, montré : `cam.fanuc_u01`),
#: hors des objets usinés et de l'empreinte du dessin (le poser, le retoucher ne fait rien recalculer)
NOT_COMPUTED = 'hors_calcul'


def is_drawn_path(it) -> bool:
    """Trait posé par « Parcours en dessin » (trajectoire reprise) ?"""
    return isinstance(getattr(it, 'extra', None), dict) and bool(it.extra.get(DRAWN_PATH))


class _Leaves:
    """Les objets d'un calque, groupes ouverts, sans les cachés ni les contours de surface posée, dans l'ordre du dessin,
    et où trouver chacun par son identifiant ou celui d'un de ses groupes : ce que `source_items` relisait en entier pour
    chaque opération."""

    def __init__(self, items):
        self.source, self.size = items, len(items)
        self.items, self.ranks = [], {}
        for it in items:
            self._walk(it, ())

    def _walk(self, it, above: tuple) -> None:
        if not it.visible or _S2.is_outline(it):
            return
        above = above + (it.id,)
        if isinstance(it, Group):
            for ch in it.children:
                self._walk(ch, above)
            return
        for i in above:
            self.ranks.setdefault(i, []).append(len(self.items))
        self.items.append(it)

    def named(self, ids) -> set:
        return {k for i in ids for k in self.ranks.get(i, ())}

    def pick(self, ids: set, wanted: set, only) -> list:
        kept = None if only is None else self.named(only)
        if ids:
            found = self.named(ids)
            return [self.items[k] for k in sorted(found if kept is None else found & kept)]
        among = self.items if kept is None else [self.items[k] for k in sorted(kept)]
        return [it for it in among if (not wanted or it.tool in wanted) and (kept is not None or not is_drawn_path(it))]


def _leaves_of(memo: dict, layer) -> _Leaves:
    got = memo.get(id(layer))
    if got is None or got.source is not layer.items or got.size != len(layer.items):
        got = memo[id(layer)] = _Leaves(layer.items)
    return got


def source_items(doc: Document, op: Operation, only=None) -> list:
    """Objets du dessin usinés par l'opération, calques visibles seulement :
    les objets choisis (`op.items`, un groupe vaut pour son contenu) s'il y
    en a, sinon ceux des outils (couleurs) choisis. Mode sélection (`only`,
    ou le calcul en cours) : seulement parmi ces objets (un groupe
    sélectionné vaut pour son contenu), chaque opération gardant ses
    couleurs."""
    ids = set(op.items or [])
    wanted = set(op.sources or [])
    only = set(only) if only is not None else _ONLY.get()
    memo = _LEAVES.get()                                # calcul de toutes les opérations : chaque calque lu une fois
    out = []

    def walk(it, in_items: bool, in_only: bool) -> None:
        if not it.visible or _S2.is_outline(it):         # contour d'une surface posée : un guide
            return
        in_items = in_items or it.id in ids
        in_only = in_only or (only is not None and it.id in only)
        if isinstance(it, Group):
            for ch in it.children:
                walk(ch, in_items, in_only)
            return
        if only is not None and not in_only:
            return
        if ids:
            if in_items:
                out.append(it)
        elif (not wanted or it.tool in wanted) and (only is not None or not is_drawn_path(it)):
            out.append(it)                               # trajectoire reprise : choisie seulement

    keep = _S2.layer_filter(doc, op)                    # surfaces posées : chacune dans sa prise
    for L in doc.layers:
        if not L.visible or (keep is not None and not keep(L)) or (L.extra or {}).get('plaque_reprise'):
            continue                                     # plaque de reprise posée (`cam.fixture`) : un repère
        if (L.extra or {}).get(NOT_COMPUTED):            # programme écrit, montré (`cam.fanuc_u01`) : jamais usiné
            continue
        if memo is not None:
            out += _leaves_of(memo, L).pick(ids, wanted, only)
            continue
        for it in L.items:
            walk(it, False, False)
    return out


def item_geometry(it) -> Path | None:
    if isinstance(it, Shape):
        return it.path
    if isinstance(it, Text):
        return it.outline
    return None


def polylines(paths: list[Path], tol: float) -> list[tuple[list, bool]]:
    """(points, fermé) de chaque contour."""
    out = []
    for p in paths:
        for c in p.contours:
            pts = c.flatten(tol)
            if len(pts) >= 2:
                closed = c.closed and math.dist(pts[0], pts[-1]) < 1e-9
                out.append((pts, closed))
    return out


def _quad_segs(r: float, tol: float) -> int:
    """Segments par quart de cercle pour une erreur de corde < tol."""
    if r <= tol:
        return 2
    return max(2, math.ceil((math.pi / 2) / math.acos(1 - tol / r)))


#: au-delà de ce nombre de parties, retraits et simplifications partie par partie
MANY_PARTS = 32


def _polys(geoms):
    """Polygones non vides d'un tableau de géométries shapely, en une
    région (Polygon, MultiPolygon, ou polygone vide)."""
    import shapely
    from shapely.geometry import Polygon
    parts = shapely.get_parts(geoms)
    parts = parts[(shapely.get_type_id(parts) == 3) & ~shapely.is_empty(parts)]
    if len(parts) == 0:
        return Polygon()
    return parts[0] if len(parts) == 1 else shapely.multipolygons(parts)


def _wall_tree(source, size: int = 32):
    """Arbre des parois de `source`, par tronçons de `size` côtés : presque rien à construire, et une distance n'y parcourt que quelques tronçons
    (avec un anneau d'un seul tenant, tous ses côtés à chaque point : plusieurs secondes par retrait sur un grand dessin). None : pas de paroi."""
    import numpy as np
    import shapely
    walls = shapely.get_parts(source)
    walls = walls[(shapely.get_type_id(walls) == 3) & ~shapely.is_empty(walls)]
    if not len(walls):
        return None
    coords, idx = shapely.get_coordinates(shapely.get_rings(walls), return_index=True)
    n = len(coords)
    same = idx[1:] == idx[:-1]                            # k et k + 1 sont sur le même anneau
    first = np.r_[True, ~same]
    at = np.arange(n)
    pos = at - np.maximum.accumulate(np.where(first, at, 0))
    cut = (pos % size == 0) & ~first & np.r_[same, False]  # ce sommet finit un tronçon et commence le suivant : il compte deux fois
    rep = 1 + cut.astype(int)
    ids = np.repeat(np.cumsum(first | cut) - 1, rep)
    ids[(np.cumsum(rep) - rep)[cut]] -= 1
    return shapely.STRtree(shapely.linestrings(np.repeat(coords, rep, axis=0), indices=ids))


def drop_splinters(res, source, dist: float, quad_segs: int = 8):
    """`res` : le décalage `source.buffer(dist)` (dist < 0 : vers l'intérieur). Retire ce que GEOS y a laissé à tort : une partie d'un retrait, ou un trou d'un
    agrandissement, trop près de la paroi. C'est l'anneau d'une forme qui aurait dû disparaître, retourné : GEOS ne le reconnaît qu'à moins de 10 sommets.
    Relevé sur 39 dessins réels, jusqu'à 26 mm de tour, et jusqu'à 4,9 mm plus près de la paroi que demandé : un parcours y descendait à pleine profondeur,
    dans la paroi. Tout point d'un vrai décalage est à la distance demandée, à la flèche des arcs et à la simplification de GEOS (1 %) près : un sommet
    suffit pour soupçonner, et l'anneau n'est retiré que si tous ses sommets sont trop près."""
    import numpy as np
    import shapely
    from shapely.geometry import Polygon
    d = abs(dist)
    if d <= 1e-6 or res.is_empty:
        return res
    parts = shapely.get_parts(res)
    parts = parts[shapely.get_type_id(parts) == 3]
    if not len(parts):
        return res
    if dist < 0:
        rings = shapely.get_exterior_ring(parts)
        owner = np.arange(len(parts))
    else:
        rings, owner = shapely.get_rings(parts, return_index=True)
        hole = np.r_[False, owner[1:] == owner[:-1]]      # l'extérieur d'abord, puis les trous de la même partie
        rings, owner = rings[hole], owner[hole]
    if not len(rings):
        return res
    tree = _wall_tree(source)
    if tree is None:
        return res
    limit = d - (1.5 * d * (1.0 - math.cos(math.pi / (4 * max(1, quad_segs)))) + 0.015 * d + 1e-3)
    near = np.full(len(rings), np.inf)
    at, dd = tree.query_nearest(shapely.get_point(rings, 0), return_distance=True, all_matches=False)
    near[at[0]] = dd
    bad = np.nonzero(near < limit)[0]
    if not len(bad):
        return res
    coords, idx = shapely.get_coordinates(rings[bad], return_index=True)
    at, dd = tree.query_nearest(shapely.points(coords), return_distance=True, all_matches=False)
    best = np.zeros(len(bad))
    np.maximum.at(best, idx[at[0]], dd)
    bad = bad[best < limit]
    if not len(bad):
        return res
    if dist < 0:
        keep = np.ones(len(parts), dtype=bool)
        keep[owner[bad]] = False
        return _polys(parts[keep])
    gone = {int(i) for i in bad}
    out = list(parts)
    for k in {int(owner[i]) for i in bad}:
        out[k] = Polygon(parts[k].exterior, [rings[int(j)] for j in np.nonzero(owner == k)[0] if int(j) not in gone])
    return _polys(np.array(out, dtype=object))


def buffer_checked(geom, d: float, quad_segs: int = 8, **kw):
    """`geom.buffer(d)` (d < 0 : vers l'intérieur) sans les anneaux faux que GEOS y laisse (`drop_splinters`) : pour tout décalage dont les
    anneaux deviennent un parcours. Relevé : la finition d'un détourage, le chanfrein d'arête et la découpe 3D gardaient l'anneau retourné
    d'une forme trop petite pour l'outil, et l'usinaient à 0,4 mm dans la paroi."""
    progress.check()
    return drop_splinters(geom.buffer(d, quad_segs=quad_segs, **kw), geom, d, quad_segs)


def erode(geom, d: float, quad_segs: int = 8):
    """Retrait de `d` (≥ 0) d'une région : `geom.buffer(-d)`. Sur une région
    de nombreuses parties, calculé partie par partie (shapely vectorisé) :
    les parties d'une région valide sont disjointes et un disque ne peut
    tenir à cheval sur deux, le retrait de l'ensemble est donc la réunion
    des retraits — même région, sans un seul gros calcul sur tout le dessin."""
    if d < 0:
        return drop_splinters(geom.buffer(-d, quad_segs=quad_segs), geom, -d, quad_segs)
    import shapely
    parts = shapely.get_parts(geom)
    parts = parts[(shapely.get_type_id(parts) == 3) & ~shapely.is_empty(parts)]
    heavy = d >= HOLES_SPLIT_D and bool((shapely.get_num_interior_rings(parts) >= HOLES_SPLIT).any())
    if not len(parts) or (len(parts) <= MANY_PARTS and not heavy):
        return drop_splinters(geom.buffer(-d, quad_segs=quad_segs), geom, -d, quad_segs)             # petite région : le retrait direct, tel quel
    return drop_splinters(_erode_parts(parts, d, quad_segs), geom, -d, quad_segs)


def opening(geom, d: float, quad_segs: int = 16):
    """Ouverture : `geom.buffer(-d).buffer(d)` (ôte ce qui est plus mince que 2·d). Sur de nombreuses parties, partie
    par partie (shapely vectorisé) : le buffer d'une multi-surface réunit tout à chaque pas (reste de matière de 1 500
    formes, 27 000 parties : 19 s → 0,6 s). Les parties d'une surface valide ne se touchent qu'en des points : le
    retrait de l'ensemble est la réunion des retraits, et l'ouverture d'une partie reste dans la partie — les morceaux
    sont mis ensemble sans réunion (réunis si l'ensemble n'est pas valide : le bruit d'un arc dans un coin rentrant)."""
    import shapely
    if d <= 0 or geom.is_empty:
        return geom
    parts = shapely.get_parts(geom)
    if len(parts) <= MANY_PARTS or geom.geom_type not in ('Polygon', 'MultiPolygon') or not geom.is_valid:
        return geom.buffer(-d, quad_segs=quad_segs).buffer(d, quad_segs=quad_segs)   # (des parties qui se chevauchent :
    #                                                     une zone épaisse seulement une fois réunies)
    thin = shapely.buffer(parts, -d, quad_segs=quad_segs)        # (16 : le défaut de `.buffer`, la fonction en a 8)
    thin = thin[~shapely.is_empty(thin)]
    back = shapely.buffer(thin, d, quad_segs=quad_segs)
    polys = shapely.get_parts(back)
    polys = polys[(shapely.get_type_id(polys) == 3) & ~shapely.is_empty(polys)]
    if not len(polys):
        return shapely.Polygon()
    out = shapely.multipolygons(polys)
    return out if out.is_valid else shapely.union_all(back)


def _slices(sizes, most: int) -> list:
    """[(de, à)] : des tranches d'éléments voisins, d'au moins `most` points chacune, au plus une par fil et demi."""
    import numpy as np
    from ..core import workers
    if not len(sizes):
        return []
    total = np.cumsum(sizes)
    n = int(max(1, min(workers.count() * 3 // 2, total[-1] // most, len(sizes))))
    cuts = np.searchsorted(total, total[-1] * np.arange(1, n) / n, side='left') + 1
    at = np.unique(np.r_[0, np.minimum(cuts, len(sizes)), len(sizes)]).tolist()
    return list(zip(at, at[1:]))


def without_slivers(geom, d: float = 0.005, quad_segs: int = 16):
    """`geom.buffer(-d).buffer(d)` d'une surface valide, au bit près : le retrait partie par partie (`opening` dit
    pourquoi c'est le même), partagé entre les fils, l'agrandissement d'un seul coup. Des dizaines de milliers de
    lamelles (la différence de deux bords presque confondus) retirées ensemble prenaient 5 s (24/12)."""
    import numpy as np
    import shapely
    from ..core import workers
    parts = shapely.get_parts(geom)
    if len(parts) <= MANY_PARTS or geom.geom_type != 'MultiPolygon':
        return geom.buffer(-d, quad_segs=quad_segs).buffer(d, quad_segs=quad_segs)
    cuts = _slices(shapely.get_num_coordinates(parts), 5000)
    thin = workers.pmap(lambda c: shapely.buffer(parts[c[0]:c[1]], -d, quad_segs=quad_segs), cuts)
    return _polys(np.concatenate(thin)).buffer(d, quad_segs=quad_segs)


def area_outside(geom, cover) -> float:
    """L'aire de `geom.difference(cover)` (au dernier chiffre près : la somme n'est pas dans le même ordre), chaque partie
    contre ses seules voisines, partagées entre les fils."""
    import numpy as np
    import shapely
    from ..core import workers
    parts, near = shapely.get_parts(geom), shapely.get_parts(cover)
    if len(parts) <= MANY_PARTS or geom.geom_type != 'MultiPolygon':
        return geom.difference(cover).area
    i, j = shapely.STRtree(near).query(parts)
    order = np.argsort(i, kind='stable')
    i, j = i[order], j[order]
    first = np.searchsorted(i, np.arange(len(parts) + 1))
    left = float(shapely.area(parts[first[1:] == first[:-1]]).sum())     # rien autour : la partie entière

    def slice_area(cut) -> float:
        a, b = cut
        rows = slice(first[a], first[b])
        if first[a] == first[b]:
            return 0.0
        who, ranks = np.unique(i[rows], return_inverse=True)
        around = shapely.multipolygons(near[j[rows]], indices=ranks)
        return float(shapely.area(shapely.difference(parts[who], around)).sum())
    return left + sum(workers.pmap(slice_area, _slices(shapely.get_num_coordinates(parts), 5000)))


#: une pièce d'au moins autant de trous est retirée par décomposition au-delà de HOLES_SPLIT_D mm
HOLES_SPLIT = 16
HOLES_SPLIT_D = 1.0


def _erode_one(poly, d: float, qs: int):
    """Retrait d'une pièce. Avec de nombreux trous (fond d'une plaque autour de
    centaines de lettres) et un grand retrait : contour extérieur rétréci,
    moins les trous élargis réunis — même pièce (un disque tient dans la pièce
    s'il tient dans le contour sans toucher un trou), mais le retrait direct
    coûte de plus en plus avec la distance (40 mm : 13 s au lieu de 0,1 s)."""
    import shapely
    from shapely.geometry import Polygon
    holes = list(poly.interiors)
    if len(holes) < HOLES_SPLIT or d < HOLES_SPLIT_D:
        return poly.buffer(-d, quad_segs=qs)
    shell = Polygon(poly.exterior).buffer(-d, quad_segs=qs)
    if shell.is_empty:
        return shell
    grown = shapely.union_all(shapely.buffer(shapely.polygons(holes), d, quad_segs=qs))
    return shell.difference(grown)


#: retraits forme par forme : annulation possible tous les … points × mm de retrait (moins d'une demi-seconde)
ERODE_CHECK = 20_000


def _erode_parts(parts, d: float, qs: int):
    """Retrait de pièces disjointes : les pièces à nombreux trous une par une
    (_erode_one), les autres d'un coup (shapely vectorisé)."""
    import numpy as np
    import shapely
    if len(parts) == 1:
        return _erode_one(parts[0], d, qs)
    heavy = shapely.get_num_interior_rings(parts) >= HOLES_SPLIT if d >= HOLES_SPLIT_D else         np.zeros(len(parts), dtype=bool)
    out: list = []
    light = parts[~heavy]
    if len(light):                                       # par groupes : Annuler n'attend pas toute la région
        size = np.cumsum(shapely.get_num_coordinates(light)) * max(OFFSET_MIN, abs(d))
        for some in np.split(light, np.flatnonzero(np.diff(size // ERODE_CHECK)) + 1):
            progress.check()
            out += list(shapely.buffer(some, -d, quad_segs=qs))
    for p in parts[heavy]:
        progress.check()
        out.append(_erode_one(p, d, qs))
    return _polys(np.array(out, dtype=object)) if out else _polys(parts[:0])


def simplify_parts(geom, tol: float):
    """`geom.simplify(tol)` (topologie gardée), partie par partie sur une
    région de nombreuses parties : chacune reste valide et à moins de `tol`
    du tracé, mais deux parties voisines peuvent se frôler — rendues alors
    en GeometryCollection, pour leurs seuls anneaux (parcours), pas pour
    des opérations de régions."""
    parts = getattr(geom, 'geoms', None)
    if parts is None or len(parts) <= MANY_PARTS:
        return geom.simplify(tol)
    import shapely
    parts = shapely.simplify(shapely.get_parts(geom), tol)
    return shapely.geometrycollections(parts[~shapely.is_empty(parts)])


def within_test(geom):
    """Test répété « ce trajet reste dans la région » (`geom.contains`) :
    géométrie préparée ; sur une région de nombreuses parties, seules les
    parties proches du trajet sont essayées (arbre STRtree) — un trajet
    d'un seul tenant ne tient que dans une partie."""
    import shapely
    parts = getattr(geom, 'geoms', None)
    if parts is None or len(parts) <= MANY_PARTS:
        shapely.prepare(geom)
        return geom.contains
    tree = shapely.STRtree(shapely.get_parts(geom))
    return lambda g: len(tree.query(g, predicate='within')) > 0


def region(paths: list[Path], tol: float):
    """Région shapely (règle pair-impair « binaire ») des contours fermés : un point est dans la région s'il est
    entouré par un nombre impair de contours distincts — un contour tracé deux fois compte une fois (`drop_doubles`)."""
    return region_from_lines(polylines(paths, tol), tol)


#: deux contours fermés sont le même bord tracé deux fois quand chacun passe partout à moins de la tolérance
#: d'aplatissement de l'autre (au plus DOUBLE_MAX, plus DOUBLE_GAP) — mm
DOUBLE_MAX = 0.05
DOUBLE_GAP = 1e-3


def _same_ring(a, b, gap: float) -> bool:
    """Les bords de `a` et `b` (polygones) à moins de `gap` l'un de l'autre, dans les deux sens."""
    ea, eb = a.boundary, b.boundary
    return eb.buffer(gap, quad_segs=2).covers(ea) and ea.buffer(gap, quad_segs=2).covers(eb)


def doubles(polys: list, tol: float = 0.01) -> set:
    """Rangs des contours fermés (polygones) qui en répètent un d'avant : même bord, à la tolérance d'aplatissement
    près, quels que soient son point de départ, son sens ou ses courbes (un cercle en 4 courbes et le même en 128).
    Seuls les contours de même encombrement sont comparés : un index des coins bas-gauche (minx, miny), interrogé à
    ± l'écart — quasi linéaire, même pour des milliers d'anneaux concentriques (guilloché), dont les encombrements
    s'emboîtent tous."""
    import numpy as np
    import shapely
    if len(polys) < 2:
        return set()
    arr = np.empty(len(polys), dtype=object)
    arr[:] = polys
    idx = np.flatnonzero(~shapely.is_empty(arr))              # une forme vide : rien à comparer
    if len(idx) < 2:
        return set()
    gap = min(max(tol, 0.0), DOUBLE_MAX) + DOUBLE_GAP
    b = shapely.bounds(arr[idx])
    tree = shapely.STRtree(shapely.points(b[:, :2]))
    qi, ti = tree.query(shapely.box(b[:, 0] - gap, b[:, 1] - gap, b[:, 0] + gap, b[:, 1] + gap))
    near = (qi < ti) & (np.abs(b[qi] - b[ti]).max(axis=1) <= gap)
    pairs = sorted(zip(qi[near].tolist(), ti[near].tolist()))
    out: set = set()
    for i, j in pairs:
        i, j = int(idx[i]), int(idx[j])
        if j in out or i in out:
            continue
        if _same_ring(polys[i], polys[j], gap):
            out.add(j)                                          # le premier tracé est gardé
    return out


#: contours en double écartés pendant le calcul d'un parcours (`compute`) : [le plus grand nombre vu] ; None : hors
#: calcul
_DOUBLES = _cv.ContextVar('vectordrive_cam_doubles', default=None)


def drop_doubles(polys: list, tol: float = 0.01) -> list:
    """Les contours fermés sans ceux tracés deux fois (`doubles`) : règle pair-impair « binaire », comme TypeEdit — un
    bord est là ou pas ; deux exemplaires ne s'annulent pas (avant, leur XOR effaçait le contour et tout ce qu'il
    entoure changeait de parité : un motif en relief dans un fond creusé était creusé). Pendant un calcul de parcours,
    le nombre écarté est retenu (le plus grand d'une même opération, dont la région peut être refaite) pour son
    avertissement."""
    dup = doubles(polys, tol)
    if not dup:
        return polys
    seen = _DOUBLES.get()
    if seen is not None:
        seen[0] = max(seen[0], len(dup))
    return [p for k, p in enumerate(polys) if k not in dup]


def even_odd_faces(poly, tol: float = 0.01):
    """Contour qui se croise lui-même (nœud papillon, étoile d'un seul trait) : ses faces pair-impair, comme
    l'affichage du dessin rempli (`make_valid`, par les traits) — `buffer(0)` perdait une boucle du nœud papillon et
    remplissait le cœur de l'étoile. Les faces de moins de tol² (micro-boucles d'une police) sont écartées. Vide si
    rien n'a d'aire."""
    import shapely
    from shapely.geometry import MultiPolygon, Polygon
    least = max(tol, 0.0) ** 2
    parts = [g for g in shapely.get_parts(shapely.get_parts(shapely.make_valid(poly))).tolist()
             if g.geom_type == 'Polygon' and not g.is_empty and g.area >= least]
    if not parts:
        return Polygon()
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def ring_polygon(pts: list, tol: float = 0.01):
    """Le polygone d'un contour fermé aplati : tel quel s'il est valide, sinon ses faces pair-impair
    (`even_odd_faces`)."""
    from shapely.geometry import Polygon
    poly = Polygon(pts)
    return poly if poly.is_valid else even_odd_faces(poly, tol)


def widened(lines, r: float, quad_segs: int = 16):
    """`shapely.buffer(lignes, r)`, ligne par ligne (tableau de polygones). GEOS perd une partie de la surface d'une
    ligne FERMÉE qui se croise, quand elle est petite devant `r` : celles-là sont d'abord coupées à leurs croisements
    (`unary_union`). Les autres : le même appel, au bit près."""
    import numpy as np
    import shapely
    arr = np.empty(len(lines), dtype=object)
    arr[:] = lines
    for k in np.nonzero(shapely.is_closed(arr))[0].tolist():
        if not shapely.is_simple(arr[k]):
            arr[k] = shapely.unary_union(arr[k])
    return shapely.buffer(arr, r, quad_segs=quad_segs)


def crossed_faces(pts: list) -> list:
    """Les boucles d'un contour fermé qui se croise : [(face, sens)], sens > 0 là où le tracé tourne en trigonométrique,
    < 0 dans l'autre sens (les deux côtés d'un huit) ; [] s'il ne se croise pas. `Polygon(pts).buffer(0)` ne garde que
    les faces d'un des deux sens."""
    import shapely
    from shapely.geometry import LineString, Polygon
    ring = [tuple(p[:2]) for p in pts]
    if len(ring) < 3:
        return []
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    if len(ring) < 4 or Polygon(ring).is_valid:
        return []
    out = []
    for f in shapely.get_parts(shapely.polygonize([shapely.unary_union(LineString(ring))])).tolist():
        q = f.representative_point()
        x, y, turns = q.x, q.y, 0
        for (ax, ay), (bx, by) in zip(ring, ring[1:]):   # combien de tours autour de ce point, et dans quel sens
            if (ay > y) != (by > y) and ax + (y - ay) / (by - ay) * (bx - ax) > x:
                turns += 1 if by > ay else -1
        if turns:
            out.append((f, turns))
    return out


def crossed_trouble(pts: list, least: float, thin: float, outside: bool = True) -> list:
    """Les boucles d'un contour fermé qui se croise où un outil tenu d'un côté du tracé passe du mauvais côté, la plus
    grande d'abord : celles qui tournent dans l'autre sens que l'ensemble et, coupé dehors (`outside`), celles que le
    tracé refait à l'intérieur de lui-même (le cœur d'une étoile, la boucle d'un limaçon) : leur dehors est encore dans
    la pièce. Pas celles de moins de `least` mm² (le carré de la largeur de coupe) ou de moins de 2 × `thin` de large,
    ni un contour repassé à moins d'une demi-largeur de coupe de lui-même : l'écart y est aussi petit."""
    faces = [(f, t) for f, t in crossed_faces(pts) if f.area > least and not f.buffer(-thin).is_empty]
    if not faces:
        return []
    ring = [p[:2] for p in pts]
    ccw = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1])) > 0
    bad = [f for f, t in faces if (t > 0) != ccw]
    if outside:
        wide = [(g, u) for g, u in faces if (u > 0) == ccw and not g.buffer(-max(thin, least ** 0.5 / 4)).is_empty]
        bad += [f for f, t in faces if (t > 0) == ccw and abs(t) > 1 and any(
            abs(u) < abs(t) and f.boundary.intersection(g.boundary).length > thin for g, u in wide)]
    return sorted(bad, key=lambda f: -f.area)


def region_from_lines(lines: list, tol: float = 0.01):
    """`region` à partir des contours déjà aplatis (`polylines`, à la tolérance `tol`) : pour qui s'en sert aussi,
    sans aplatir deux fois (2 s sur un gros dessin)."""
    from shapely.ops import unary_union
    rings = []
    for pts, closed in lines:
        if closed and len(pts) >= 4:
            progress.check()                             # des milliers de formes : Annuler arrête ce calcul
            poly = ring_polygon(pts, tol)
            if not poly.is_empty:
                rings.append(poly)
    rings = drop_doubles(rings, tol)                     # pair-impair binaire : un bord tracé deux fois compte une fois
    if len(rings) > 64:
        return _region_grouped(rings)
    geom = None
    for r in sorted(rings, key=lambda g: -g.area):   # pair-impair : XOR successifs
        geom = r if geom is None else geom.symmetric_difference(r)
    return geom if geom is not None else unary_union([])


def _region_grouped(rings: list):
    """Pair-impair de nombreux contours : le XOR n'agit qu'entre contours
    qui se touchent ; on le fait donc par groupe (composantes d'un arbre
    STRtree), puis les groupes, disjoints, sont réunis sans calcul. Même
    région que les XOR successifs, sans leur coût quadratique."""
    from shapely import STRtree
    from shapely.geometry import MultiPolygon
    parent = list(range(len(rings)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    left, right = STRtree(rings).query(rings, predicate='intersects')
    for i, j in zip(left.tolist(), right.tolist()):
        if i != j:
            a, b = find(i), find(j)
            if a != b:
                parent[a] = b
    groups: dict = {}
    for i in range(len(rings)):
        groups.setdefault(find(i), []).append(rings[i])
    polys = []
    for members in groups.values():
        progress.check()
        if len(members) > XOR_MAX:                       # grand groupe : sans XOR successifs (coût quadratique)
            polys += _even_odd(members)
            continue
        geom = None
        for r in sorted(members, key=lambda g: -g.area):
            geom = r if geom is None else geom.symmetric_difference(r)
        if geom is None or geom.is_empty:
            continue
        polys += [g for g in getattr(geom, 'geoms', [geom]) if g.geom_type == 'Polygon' and not g.is_empty]
    polys = _valid_parts(polys)
    if len(polys) == 1:
        return polys[0]
    return MultiPolygon(polys)


def _valid_parts(polys: list) -> list:
    """Les mêmes polygones, ceux que GEOS trouve non valides réparés sur place, et sans les contours d'aire nulle (un trait repassé sur lui-même,
    moins d'un dixième de micron de large) : les uns et les autres font échouer les calculs suivants, et aucun outil n'y entre. Les autres ne sont pas touchés."""
    import numpy as np
    import shapely
    if not polys:
        return polys
    arr = np.empty(len(polys), dtype=object)
    arr[:] = polys
    bad = ~shapely.is_valid(arr)
    if bad.any():
        out = []
        for g, b in zip(polys, bad.tolist()):
            if b:
                fixed = shapely.make_valid(g)
                out += [q for q in shapely.get_parts(fixed).tolist() if q.geom_type == 'Polygon' and not q.is_empty] if fixed.geom_type != 'Polygon' else [fixed]
            else:
                out.append(g)
        polys = out
        arr = np.empty(len(polys), dtype=object)
        arr[:] = polys
    fine = 2 * shapely.area(arr) >= 1e-4 * shapely.length(arr)
    return polys if fine.all() else [g for g, f in zip(polys, fine.tolist()) if f]


#: au-delà, un groupe de contours qui se touchent est traité par `_even_odd`
XOR_MAX = 16


def _even_odd(members: list) -> list:
    """Pair-impair d'un grand groupe, sans XOR successifs (un cadre autour
    de milliers de lettres : 45 s → 0,3 s). Contours imbriqués sans
    croisement (cas courant) : profondeur = nombre de contours englobants,
    une forme par contour de profondeur paire, ses enfants directs pour
    trous. Sinon : faces du réseau des bords (polygonize), gardées si un
    nombre impair de contours les contient. Même région que les XOR."""
    import shapely
    from shapely.geometry import Polygon
    # une partie (contour réparé en plusieurs morceaux) ou un trou compte comme un contour de plus :
    # même pair-impair (parties disjointes ; forme à trous = extérieur XOR trous)
    arr = []
    for m in members:
        for p in getattr(m, 'geoms', [m]):
            if p.geom_type == 'Polygon' and not p.is_empty:
                arr.append(Polygon(p.exterior))
                arr += [Polygon(h) for h in p.interiors]
    n = len(arr)
    tree = shapely.STRtree(arr)
    li, lj = tree.query(arr, predicate='intersects')
    ci, cj = tree.query(arr, predicate='contains_properly')     # arr[ci] contient arr[cj]
    cont = set(zip(ci.tolist(), cj.tolist()))
    progress.check()
    if all(i == j or (i, j) in cont or (j, i) in cont for i, j in zip(li.tolist(), lj.tolist())):
        depth = [0] * n
        for _i, j in cont:
            depth[j] += 1
        parent = [-1] * n
        for i, j in cont:                                     # parent direct : l'englobant le plus profond
            if depth[i] == depth[j] - 1:
                parent[j] = i
        holes: dict = {}
        for j in range(n):
            if depth[j] % 2 == 1 and parent[j] >= 0:
                holes.setdefault(parent[j], []).append(arr[j].exterior)
        return [Polygon(arr[i].exterior, holes.get(i, [])) for i in range(n) if depth[i] % 2 == 0]
    edges = shapely.union_all(shapely.boundary(arr))            # bords noués aux croisements
    progress.check()
    faces = shapely.get_parts(shapely.polygonize(shapely.get_parts(edges)))
    if len(faces) == 0:
        return []
    fi, _rj = tree.query(shapely.point_on_surface(faces), predicate='within')
    counts = [0] * len(faces)
    for k in fi.tolist():
        counts[k] += 1
    keep = [faces[k] for k in range(len(faces)) if counts[k] % 2 == 1]
    if not keep:
        return []
    try:
        u = shapely.coverage_union_all(keep)
    except shapely.errors.GEOSException:                        # des faces qui se chevauchent de quelques microns : la réunion ordinaire, plus lente
        try:
            u = shapely.union_all(keep)
        except shapely.errors.GEOSException:
            u = shapely.union_all(shapely.make_valid(keep), grid_size=1e-6)
    return [g for g in shapely.get_parts(u) if g.geom_type == 'Polygon' and not g.is_empty]


def frames_of(reg):
    """Cadres de la région : les formes qui en englobent d'autres (avec
    des trous) sans être elles-mêmes englobées — le contour fermé qui
    entoure tout, ou chacun s'il y en a plusieurs. None : aucun."""
    import shapely
    from shapely.geometry import Polygon
    polys = [p for p in getattr(reg, 'geoms', [reg]) if p.geom_type == 'Polygon' and not p.is_empty]
    holed = [i for i, p in enumerate(polys) if p.interiors]
    out = []
    if holed:                                            # un point de chaque forme à trous, cherché dans les contours de toutes à la fois
        shells = [Polygon(p.exterior) for p in polys]
        pts = [polys[i].representative_point() for i in holed]
        q, t = shapely.STRtree(shells).query(pts, predicate='within')
        inside = {holed[a] for a, b in zip(q.tolist(), t.tolist()) if holed[a] != b}
        out = [polys[i] for i in holed if i not in inside]
    if not out:
        return None
    from shapely.ops import unary_union
    return unary_union(out)


def keep_exteriors(op, reg):
    """Valeur `exteriors` de rings_of : True (tous les contours), ou les
    cadres à ne pas repasser (« pas de passe sur le cadre », gravure en relief)."""
    if not getattr(op, 'finish_skip_frame', False):
        return True
    src = _FRAME_SRC.get()                               # poche limitée : les cadres de sa région d'origine
    frames = frames_of(reg if src is None else src)
    return True if frames is None else frames


def relief_band(op) -> bool:
    """« Pas d'usinage entre le passage de la dernière fraise et le cadre extérieur » (gravure en relief, demande du
    29/11) : la case cochée avec « pas de passe sur le cadre ». Sans cadre trouvé, elle ne change rien."""
    return bool(getattr(op, 'finish_skip_frame', False) and getattr(op, 'relief_band', False))


def frame_shells(frames):
    """Les cadres `frames` pleins (leurs contours extérieurs, sans trous) : ce qu'ils entourent, l'intérieur d'un O
    ou un îlot dans ce trou compris."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    return unary_union([Polygon(p.exterior) for p in getattr(frames, 'geoms', [frames])
                        if p.geom_type == 'Polygon' and not p.is_empty])


def relief_parts(op, reg):
    """Gravure en relief limitée au passage de l'outil (`relief_band`) : (formes dans un cadre, lues en pair-impair
    — la région du cadre autour des logos, mais aussi l'intérieur d'un O, un îlot dans ce trou : toutes usinées
    seulement le long des formes, jamais entre deux passages que ne sépare aucune partie du logo, demande du
    01/12 —, les autres — hors de tout cadre, usinées comme avant —, bords des formes d'où se mesure le passage :
    `band_edges`, sans le contour du cadre). None : la case pas cochée, ou pas de cadre (rien ne change)."""
    if not relief_band(op) or reg.is_empty:
        return None
    frames = frames_of(reg)
    edges = band_edges(op, reg) if frames is not None else None
    if edges is None:
        return None
    from shapely.geometry import MultiPolygon, Polygon
    polys = [p for p in getattr(reg, 'geoms', [reg]) if p.geom_type == 'Polygon' and not p.is_empty]
    shells = frame_shells(frames)
    inside = [shells.covers(p.representative_point()) for p in polys]

    def whole(ps):
        return Polygon() if not ps else ps[0] if len(ps) == 1 else MultiPolygon(ps)
    return (whole([p for p, k in zip(polys, inside) if k]), whole([p for p, k in zip(polys, inside) if not k]),
            edges)


def outside_frames(geom, frames):
    """Les formes de `geom` hors de `frames` (des cadres pleins, `frame_shells` : seules les formes hors de tout cadre
    restent, usinées comme avant) ; les autres sont retirées. None si rien ne reste."""
    from shapely.geometry import MultiPolygon
    polys = [p for p in getattr(geom, 'geoms', [geom]) if p.geom_type == 'Polygon' and not p.is_empty
             and not frames.covers(p.representative_point())]
    if not polys:
        return None
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


def along_shapes(geom, edges, d: float, region_right: bool, tol: float, holes: bool = True) -> list:
    """Les passes à la distance `d` des formes, dans une région du cadre (gravure en relief limitée au passage de
    l'outil) : ses trous (autour des formes) en entier (`holes`), et de son contour extérieur seulement ce qui longe
    les formes (`edges`) — pas ce qui longe le cadre. Une forme à moins de 2 d du cadre a rejoint ce contour
    extérieur : elle garde ainsi son passage. [(points, fermé)]."""
    import shapely
    from shapely.geometry import Polygon
    out = []
    thr = d + max(tol, 2e-3)                             # (les points recoupés : sur le contour décalé, à d au plus)
    seg = max(4 * tol, 0.02)                             # le contour recoupé : un trait droit entre deux formes
    shapely.prepare(edges)                               # près du même côté du cadre n'est pas gardé en entier

    def close_to(geoms) -> list:
        if hasattr(shapely, 'dwithin'):                  # (Shapely 2.1)
            return shapely.dwithin(edges, geoms, thr).tolist()
        return (shapely.distance(geoms, edges) <= thr).tolist()
    for poly in getattr(geom, 'geoms', [geom]):
        if poly.is_empty or poly.geom_type != 'Polygon':
            continue
        if holes:
            out += [(pts, True) for pts in rings_of(poly, region_right, exteriors=False)]
        ext = rings_of(Polygon(poly.exterior), region_right)[0]
        xy = [tuple(p[:2]) for p in ext]
        segs = shapely.linestrings([[a, b] for a, b in zip(xy, xy[1:])])
        dense, near, test = [xy[0]], [False], []         # un segment loin des formes : loin d'un coup (bouts compris),
        for s, hit in zip(segs, close_to(segs)):         # seuls les autres sont recoupés et testés point par point
            pts = [tuple(c) for c in shapely.segmentize(s, seg).coords[1:]] if hit else [tuple(s.coords[1])]
            test += list(range(len(dense), len(dense) + len(pts))) if hit else []
            dense += pts
            near += [False] * len(pts)
        for i, f in zip(test, close_to(shapely.points([dense[i] for i in test])) if test else []):
            near[i] = f
        near[0] = near[-1]                               # (anneau fermé : le premier point est le dernier)
        corners = set(xy)
        if all(near):
            out.append((ext, True))
            continue
        k = near.index(False)                            # depuis un point qui longe le cadre (anneau fermé)
        run = []
        for p, f in zip(dense[k:-1] + dense[:k + 1], near[k:-1] + near[:k + 1]):
            if f:
                run.append(p)
                continue
            if len(run) >= 2:                            # (sans les points du recoupage, sauf aux bouts)
                out.append(([q for i, q in enumerate(run) if i in (0, len(run) - 1) or q in corners], False))
            run = []
    return out


def relief_notes(op, tp, what: str) -> None:
    """Les avertissements de la gravure en relief limitée au passage de l'outil (et le nombre limité sans effet)."""
    tp.warnings.append(f'{what} : {BAND_NOTE}')
    if int(getattr(op, 'vcarve_max_steps', 0) or 0) > 0:
        tp.warnings.append(f'{what} : {LIMIT_OFF}')


def relief_pocket(op, tool, tp, em, here, reg, r: float, qs: int, tol: float, what: str = 'poche'):
    """Poche, gravure en relief limitée au passage de l'outil (demandes du 29/11 et du 01/12) : dans chaque région
    d'un cadre lue en pair-impair (autour des logos, l'intérieur d'un O…), un seul tour le long des formes, à r +
    surépaisseur (le passage de la fraise) ; rien au-delà — jamais entre deux passages que ne sépare aucune partie du
    logo, ni jusqu'au cadre. Dans une gamme c'est la première fraise : les suivantes ne passent qu'entre son passage
    et les formes (`relief_rest`). Les formes hors de tout cadre sont rendues pour la suite du calcul. Rend (région
    restante ou None, position) ; sans cadre, (reg, here)."""
    parts = relief_parts(op, reg)
    if parts is None:
        return reg, here
    framed, rest, edges = parts
    stock = max(0.0, float(op.stock or 0.0))
    relief_notes(op, tp, what)
    if not framed.is_empty:
        c0 = r + stock
        right = not op.climb
        chains = along_shapes(erode(framed, c0, qs), edges, c0, right, tol)
        rough = len(chains)
        if op.finish and stock > 0:                      # la surépaisseur, à la fin
            chains += along_shapes(erode(framed, r, qs), edges, r, right, tol)
        allowed = erode(framed, c0 - 1e-6, qs).intersection(edges.buffer(c0 + 1e-6, quad_segs=qs))
        if chains:
            mill_chains(em, chains, op_levels(op, tool), within_test(allowed),
                        ramp_angle_of(op) if op.ramp else None, float(getattr(op, 'ramp_helix', 0.0) or 0.0),
                        fin_from=rough)
        else:
            tp.warnings.append(f'{what} : outil trop gros pour passer le long des formes du cadre')
    if em.pos is not None:
        here = em.pos[:2]
    return (None if rest.is_empty else rest), here


def relief_rest(rest, parts, reach: float, stock: float, tol: float, qs: int, band=None):
    """Reprise des restes, gravure en relief limitée au passage de l'outil (demande du 01/12) : de ce que l'outil
    d'avant a laissé (`rest`), dans les régions d'un cadre (pair-impair), seulement ce qui est entre son passage (son
    centre, à `reach` des formes) et les formes, et qui les touche (angles, passages étroits) — rien entre deux
    passages que ne sépare aucune partie du logo, rien le long du cadre. Hors de tout cadre : tout le reste, comme
    avant. `parts` : `relief_parts` ; `band` : les formes élargies de `reach`, si déjà calculées."""
    framed, other, edges = parts
    if band is None:
        band = edges.buffer(reach, quad_segs=qs)
    near = rest.intersection(framed).intersection(band)
    keep = relief_touching(near, parts, stock, tol)
    if not other.is_empty:
        keep += [p for p in getattr(rest.intersection(other), 'geoms', [rest.intersection(other)])
                 if p.geom_type == 'Polygon' and not p.is_empty]
    return _polys(keep) if keep else rest.intersection(other)


def relief_touching(geom, parts, dist: float, tol: float) -> list:
    """Gravure en relief limitée au passage de l'outil : les morceaux de `geom` (à usiner) qui touchent les formes —
    à `dist` d'elles au plus (la reprise : la surépaisseur ; le fond d'un cône : son contour, à `off + rt`), plus un
    peu de jeu (`geom` est lissé de 5 µm) ; dans les régions d'un cadre, un morceau qui ne les touche pas est entre deux
    passages que ne sépare aucune partie du logo, ou le long du cadre : écarté. Hors de tout cadre : tels quels.
    `parts` : `relief_parts`. Rend la liste des polygones gardés."""
    import shapely
    framed, _other, edges = parts
    shapely.prepare(edges)
    shapely.prepare(framed)
    touch = dist + max(2 * tol, 0.01) + 0.005
    return [p for p in getattr(geom, 'geoms', [geom]) if p.geom_type == 'Polygon' and not p.is_empty
            and (not framed.covers(p.representative_point()) or (p.area > 1e-6 and p.distance(edges) <= touch))]


def relief_room(band, swept=None):
    """Gravure en relief limitée au passage de l'outil : où le disque d'un outil peut aller dans les régions d'un
    cadre — la bande de l'outil d'avant (`band` : les formes élargies de la ligne de son centre) et ce que cet outil a
    vidé en passant le long des formes (`swept` : dans un angle, l'outil peut déborder dans le vide). Calculé une fois
    par opération (`relief_inside` à chaque cote)."""
    return band if swept is None or swept.is_empty else band.union(swept)


def relief_inside(centers, parts, room, rho: float, qs: int):
    """Gravure en relief limitée au passage de l'outil, la règle du disque : les centres `centers` d'un outil
    d'emprise `rho` (fraise : son rayon ; cône : son rayon en surface à sa cote) gardés hors de tout cadre, et dans les
    régions d'un cadre seulement là où son disque tient dans `room` (`relief_room`). Entre deux formes proches, les
    bandes se rejoignent : l'outil y entre ; là où l'outil d'avant n'est pas passé (près du cadre), pas plus loin que
    la ligne de son centre moins `rho`. `parts` : `relief_parts`."""
    return centers.difference(parts[0]).union(centers.intersection(erode(room, rho, qs)))


#: contrôle des boucles intérieures (gravure en relief, demande du 05/12) : l'avertissement, l'écart de profondeur
#: toléré (mm) et la matière laissée au milieu d'une boucle en dessous de laquelle rien n'est dit (mm²)
LOOPS_NOTE = ('{0} boucle(s) intérieure(s) à usiner (pair-impair) pas entièrement usinée(s) : {1} — un outil plus '
              'fin, ou un évidement qui y entre')
#: boucles laissées à un évidement désactivé (programme à part) : à ne pas oublier
LOOPS_LEFT_NOTE = '{0} boucle(s) intérieure(s) laissée(s) à « {1} », désactivée : à usiner aussi'
LOOP_DEPTH_TOL = 0.05
LOOP_AREA_MIN = 0.01
#: évidement sans parcours calculé : son modèle (`cleared_by`), rogné d'autant (mm) — il déborde de quelques µm
LOOP_TRIM = 0.02
#: grille du contrôle (« milieu resté plein ») : pas le plus fin (mm), nombre de cases au plus, cases du disque d'une
#: ouverture au plus de rayon (en pas), points marqués à la fois (× cases de leur disque)
LOOP_GRID_STEP = 0.02
LOOP_GRID_MAX = 2_000_000
LOOP_GRID_OPEN = 8
LOOP_GRID_CHUNK = 2_000_000
#: opérations dont les boucles intérieures sont contrôlées
LOOP_KINDS = ('vcarve', 'poche', 'reste')


def inner_loops(op, reg) -> list:
    """Gravure en relief (cadre englobant ignoré, `keep_exteriors`) : les boucles intérieures de la région lue en
    pair-impair — chaque partie à usiner entourée par le logo dans un cadre : la boucle d'un R, le fond entre l'anneau
    d'un ® et son R, l'intérieur d'un O, le trou d'un îlot posé dans un O ; pas les cadres eux-mêmes (autour des
    logos). Le sens des contours n'y compte pas (dessin miroité compris). [] hors relief, ou sans cadre."""
    if reg is None or reg.is_empty:
        return []
    frames = keep_exteriors(op, reg)
    if frames is True:
        return []
    import shapely
    shells = frame_shells(frames)
    shapely.prepare(shells)
    shapely.prepare(frames)
    return [p for p in _solid_parts(reg) if shells.covers(p.representative_point())
            and not frames.covers(p.representative_point())]


def _shares_items(doc, a, b) -> bool:
    return bool({it.id for it in source_items(doc, a)} & {it.id for it in source_items(doc, b)})


def loop_pockets(doc, setup, op, depth: float, tol: float, paths=None) -> list:
    """Les évidements de la même FAO qui vident les boucles de `op` : (ce qu'ils vident au fond ; l'opération) des
    poches et reprises qui partagent un objet avec elle, au moins aussi profondes (à `LOOP_DEPTH_TOL` près), sans
    « pas d'usinage jusqu'au cadre ». Ce qu'ils vident : leur vrai parcours s'il est là (`paths`, {opération :
    parcours ramené au dessus de la matière en Z 0}), sinon le modèle (`cleared_by`) rogné de `LOOP_TRIM` (il
    déborde de quelques µm). Une désactivée compte (l'évidement est souvent un programme à part) : `loop_emptied`
    le dit."""
    from . import linkprev
    out = []
    for o in setup.operations:
        if o.id == op.id or o.kind not in ('poche', 'reste') or relief_band(o):
            continue
        if abs(float(o.depth or 0.0)) < depth - LOOP_DEPTH_TOL:
            continue                                     # moins profonde : la boucle n'est pas vidée jusqu'au fond
        t = setup.tool(o.tool_id)
        if t is None or t.kind == 'laser' or not _shares_items(doc, op, o):
            continue
        real = (paths or {}).get(o.id) if o.enabled else None
        if real is not None:
            g = linkprev.cleared([real], setup, -depth + LOOP_DEPTH_TOL, tol)
        else:
            g = cleared_by(doc, o, t, tol, setup)
            g = g.buffer(-max(tol, LOOP_TRIM)) if g is not None else None
        if g is not None and not g.is_empty:
            out.append((g, o))
    return out


def loop_emptied(loops: list, pockets: list, tp=None):
    """Ce que les évidements `pockets` (`loop_pockets`) vident des boucles `loops` (None : rien) ; dit dans `tp`
    les boucles qu'un évidement désactivé vide en partie (plus de `LOOP_AREA_MIN`) : `LOOPS_LEFT_NOTE`, une fois."""
    from shapely import union_all
    if not pockets or not loops:
        return None
    if tp is not None:
        for g, o in pockets:
            if o.enabled:
                continue
            n = sum(1 for p in loops if g.intersection(p).area > LOOP_AREA_MIN)
            note = LOOPS_LEFT_NOTE.format(n, o.name)
            if n and note not in tp.warnings:
                tp.warnings.append(note)
    return union_all([g for g, _o in pockets])


def picked_up_later(doc, setup, op) -> bool:
    """Une opération active placée après `op`, sur un même objet, reprend ce qu'elle laisse (liée au parcours
    précédent, reste de la poche d'avant, reste matière), ou `op` n'est pas la dernière de sa gamme
    (`gamme.chain_of` : poche puis cône de gamme…) : le contrôle des boucles attend la dernière."""
    from . import gamme as G
    ops = list(setup.operations)
    k = next((i for i, o in enumerate(ops) if o.id == op.id), None)
    if k is None:
        return False
    chain = G.chain_of(setup, op)
    if any(o.enabled for o in chain[next((i for i, c in enumerate(chain) if c.id == op.id), len(chain)) + 1:]):
        return True
    return any(o.enabled and (getattr(o, 'link_previous', False) or getattr(o, 'rest_previous', False)
                              or o.kind == 'reste') and _shares_items(doc, op, o) for o in ops[k + 1:])


def _z_start(setup, tp) -> float:
    """Le Z de départ de l'opération du parcours `tp` (0 si elle n'est plus là) : son repère."""
    op = next((o for o in setup.operations if o.id == tp.op_id), None)
    return float(getattr(op, 'z_start', 0.0) or 0.0) if op is not None else 0.0


def _paths_before(setup, op) -> list | None:
    """Les parcours d'avant que lit le contrôle des boucles, dans leur repère final : ceux auxquels `op` est liée
    (`previous_toolpaths`) et, dans une gamme (`gamme.earlier_ops`), ceux des opérations actives passées avant elle,
    tels que `compute_all` ou le panneau les donnent (`_CHAIN`) — un cône de gamme n'est pas lié, mais ne refait pas
    ce que l'outil d'avant a vidé. Jamais recalculés ici : None s'il en manque (calcul seul : pas de contrôle)."""
    from . import gamme as G
    out = list(previous_toolpaths() or [])
    earlier = [o for o in G.earlier_ops(setup, op) if o.enabled]
    if earlier:
        have = {t.op_id: t for t in out}
        for t in _CHAIN.get() or []:
            have.setdefault(t.op_id, t)
        if not all(o.id in have for o in earlier):
            return None
        seen = {t.op_id for t in out}
        out += [have[o.id] for o in earlier if o.id not in seen]
    return out


def _moves_near(tps, box, tops=None) -> list:
    """Copies des parcours `tps` réduites aux mouvements dans la boîte `box` (x0, y0, x1, y1), ramenées au dessus
    de la matière en Z 0 (`tops` : sa cote pour chacun, Z de départ de son opération) : les morceaux séparés par un
    rapide (rien de tracé entre eux)."""
    import copy
    from .model import split_moves
    x0, y0, x1, y1 = box
    out = []
    for t, top in zip(tps, tops or [0.0] * len(tps)):
        mv, cut = [], False
        for m in split_moves(t.moves):                   # (un long trait réuni traverse la boîte sans y finir)
            if x0 <= m.x <= x1 and y0 <= m.y <= y1:
                if cut:                                  # (le rapide jusqu'ici : pas de trait depuis le dehors)
                    mv.append(Move('rapid', m.x, m.y, max(m.z - top, 0.0) + 1.0))
                    cut = False
                if top:
                    m = copy.copy(m)
                    m.z -= top
                mv.append(m)
            elif mv and not cut:
                mv.append(Move('rapid', mv[-1].x, mv[-1].y, max(mv[-1].z, 0.0) + 1.0))
                cut = True
        if mv:
            c = copy.copy(t)
            c.moves = mv
            out.append(c)
    return out


def _radii(tool, h):
    """`CamTool.radius_at` pour un tableau de hauteurs `h` (≥ 0) au-dessus de la pointe."""
    import numpy as np
    h = np.maximum(h, 0.0)
    if tool.kind == 'conique' and 0 < tool.angle < 180:
        r = tool.tip / 2 + h * math.tan(math.radians(tool.angle) / 2)
        body = tool.body_diameter()
        return np.minimum(r, body / 2) if body > 0 else r
    if tool.kind == 'boule':
        big = tool.diameter / 2
        return np.sqrt(np.maximum(0.0, big * big - (big - np.minimum(h, big)) ** 2))
    if tool.kind == 'profil' and tool.profile:
        return np.array([tool.radius_at(float(v)) for v in h])
    return np.full(h.shape, tool.diameter / 2)


def _grid_morph(m, square: bool, grow: bool):
    """Un pas d'érosion (`grow` faux : hors de la grille, rien) ou de dilatation de la grille booléenne `m`, par la
    croix ou par le carré 3 × 3 (alternés : un octogone)."""
    import numpy as np
    p = np.pad(m, 1, constant_values=False)
    ny, nx = m.shape
    out = m.copy()
    for a, b in [(0, 1), (2, 1), (1, 0), (1, 2)] + ([(0, 0), (0, 2), (2, 0), (2, 2)] if square else []):
        if grow:
            out |= p[a:a + ny, b:b + nx]
        else:
            out &= p[a:a + ny, b:b + nx]
    return out


#: `_Prints` : au-delà de ce nombre de points, un segment de coupe reste un segment ; ses points sont pris à la demande,
#: dans la boîte regardée seulement (au pas de 0,01 mm, un seul segment de 3 m fait 300 000 points, 10 Mo)
PRINT_LONG = 64
#: … et par paquets d'au plus ce nombre de points
PRINT_CHUNK = 500_000


class _Prints:
    """Empreintes des parcours autour des boucles : des points de coupe tous les `step` mm le long des passes
    (x, y, z, outil) — une passe qui traverse une boucle, ou le flanc d'un cône qui y entre, la touche ; ce qui est
    creusé jusqu'à une cote : chaque point, du rayon de son outil à cette hauteur au-dessus de sa pointe (plus fidèle
    aux passes en pente que `linkprev.cleared`, et bien plus rapide boucle par boucle)."""

    def __init__(self, setup, tps, step: float, reach: float):
        import numpy as np
        self.reach = reach                               # le plus grand rayon d'une empreinte (mm)
        self.tools, rows, long = [], [], []
        for t in tps:
            tool = setup.tool(t.tool_id)
            if tool is None or tool.kind == 'laser':
                continue
            self.tools.append(tool)
            ti = len(self.tools) - 1
            prev = None
            for m in t.moves:
                if prev is not None and m.kind != 'rapid' and min(prev.z, m.z) < 0:
                    n = max(1, int(math.hypot(m.x - prev.x, m.y - prev.y) / step))
                    if n > PRINT_LONG:
                        long.append((prev.x, prev.y, prev.z, m.x, m.y, m.z, n, ti))
                        prev = m
                        continue
                    k = np.arange(1, n + 1) / n
                    rows.append(np.column_stack((prev.x + (m.x - prev.x) * k, prev.y + (m.y - prev.y) * k,
                                                 prev.z + (m.z - prev.z) * k, np.full(n, ti))))
                prev = m
        self.P = np.vstack(rows) if rows else np.zeros((0, 4))
        self.long = np.array(long, dtype=float).reshape(-1, 8)

    def points(self, box, z: float = math.inf):
        """Les points de coupe (x, y, z, outil) dans la boîte `box`, à la cote `z` ou plus bas, par paquets ; ceux des
        longs segments (`PRINT_LONG`) sont calculés ici — les mêmes points, dans la boîte seulement."""
        import numpy as np
        x0, y0, x1, y1 = box

        def inside(P):
            return P[(P[:, 2] <= z) & (P[:, 0] >= x0) & (P[:, 0] <= x1) & (P[:, 1] >= y0) & (P[:, 1] <= y1)]
        if len(P := inside(self.P)):
            yield P
        if not len(self.long):
            return
        A, D, n = self.long[:, :3], self.long[:, 3:6] - self.long[:, :3], self.long[:, 6]
        t0, t1 = np.zeros(len(n)), np.ones(len(n))       # la part de chaque segment dans la boîte
        with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
            for c, lo, hi in ((0, x0, x1), (1, y0, y1)):
                u, v, flat = (lo - A[:, c]) / D[:, c], (hi - A[:, c]) / D[:, c], D[:, c] == 0
                t0 = np.maximum(t0, np.where(flat, 0.0, np.minimum(u, v)))
                t1 = np.minimum(t1, np.where(flat, 1.0, np.maximum(u, v)))
                t1[flat & ((A[:, c] < lo) | (A[:, c] > hi))] = -1.0
        # du rang `first` au rang `last`, un point de plus de chaque côté (arrondi) : `inside` fait le tri exact
        first, last = np.clip(np.floor(t0 * n) - 1, 1, n), np.clip(np.ceil(t1 * n) + 1, 1, n)
        end = np.cumsum(np.where(t1 < t0 - 2 / n, 0, last - first + 1).astype(np.int64))
        for c0 in range(0, int(end[-1]), PRINT_CHUNK):
            progress.check()
            at = np.arange(c0, min(c0 + PRINT_CHUNK, int(end[-1])))
            idx = np.searchsorted(end, at, side='right')
            k = first[idx] + (at - np.concatenate(([0], end))[idx])
            P = np.column_stack((A[idx] + D[idx] * (k / n[idx])[:, None], self.long[idx, 7]))
            if len(P := inside(P)):
                yield P

    def at(self, z: float, box):
        """(x, y, rayon) des points creusés jusqu'à `z` dans la boîte `box` (élargie du rayon), par paquets."""
        import numpy as np
        for P in self.points(box, z + 1e-6):
            r = np.zeros(len(P))
            for ti, tool in enumerate(self.tools):
                m = P[:, 3] == ti
                if m.any():
                    r[m] = _radii(tool, z - P[m, 2])
            yield P[:, 0], P[:, 1], r

    def touches(self, p, z: float, reach_xy: float, depth: float = 0.02) -> bool:
        """Un point creusé jusqu'à `z` entre d'au moins `depth` dans `p`."""
        import shapely
        x0, y0, x1, y1 = p.bounds
        for xs, ys, r in self.at(z, (x0 - reach_xy, y0 - reach_xy, x1 + reach_xy, y1 + reach_xy)):
            inside = shapely.contains_xy(p, xs, ys)
            if (inside & (r > 0)).any():
                return True
            d = shapely.distance(p.boundary, shapely.points(xs, ys))
            if ((r - d) > depth).any():
                return True
        return False

    def covers(self, x: float, y: float, z: float) -> bool:
        import numpy as np
        return any((np.hypot(xs - x, ys - y) <= r).any() for xs, ys, r in
                   self.at(z, (x - self.reach, y - self.reach, x + self.reach, y + self.reach)))

    def left_full(self, z: float, area, r_open: float, step: float = LOOP_GRID_STEP) -> float:
        """La matière de `area` que rien n'a creusée jusqu'à `z`, plus large que 2 `r_open` (mm²) : sur une grille
        (au pas `step`, plus large s'il le faut : au plus `LOOP_GRID_MAX` cases, une ouverture d'au plus
        `LOOP_GRID_OPEN` pas), chaque point de coupe marque son disque (par paquets bornés) ; ce qui reste, ouvert de
        `r_open` (érosions puis dilatations d'un pas : un octogone). Annulable (`progress.check`)."""
        import numpy as np
        import shapely
        x0, y0, x1, y1 = area.bounds
        step = max(step, r_open / LOOP_GRID_OPEN, math.sqrt(max(x1 - x0, step) * max(y1 - y0, step) / LOOP_GRID_MAX))
        nx, ny = int((x1 - x0) / step) + 2, int((y1 - y0) / step) + 2
        X, Y = np.meshgrid(x0 + np.arange(nx) * step, y0 + np.arange(ny) * step)
        free = shapely.contains_xy(area, X, Y)
        del X, Y
        if not free.any():
            return 0.0
        big = self.reach
        for xs, ys, r in self.at(z, (x0 - big, y0 - big, x1 + big, y1 + big)):
            k = np.floor(r / step).astype(int)           # (rayons arrondis en dessous, en pas de grille ; 0 : sa case)
            for v in np.unique(k):
                progress.check()
                dy, dx = np.nonzero(np.hypot(*np.meshgrid(np.arange(-v, v + 1), np.arange(-v, v + 1))) <= v)
                idx = np.nonzero(k == v)[0]
                per = max(1, LOOP_GRID_CHUNK // len(dy))     # (points × cases du disque bornés)
                for a in range(0, len(idx), per):
                    sel = idx[a:a + per]
                    i0 = np.rint((ys[sel] - y0) / step).astype(int)
                    j0 = np.rint((xs[sel] - x0) / step).astype(int)
                    ii, jj = (i0[:, None] + dy[None, :] - v).ravel(), (j0[:, None] + dx[None, :] - v).ravel()
                    ok = (ii >= 0) & (ii < ny) & (jj >= 0) & (jj < nx)
                    free[ii[ok], jj[ok]] = False
                    if a:
                        progress.check()
        n = int(round(r_open / step))
        if n > 0 and free.any():                         # ouverture : n érosions, puis n dilatations
            m = free
            for i in range(n):
                progress.check()
                m = _grid_morph(m, i % 2 == 1, False)
            if not m.any():
                return 0.0
            for i in range(n):
                progress.check()
                m = _grid_morph(m, i % 2 == 1, True)
            free = m & free
        return float(free.sum()) * step * step

    def deepest_in(self, p) -> float:
        """La cote la plus basse d'un point de coupe dans `p` (0 : aucun)."""
        import shapely
        low = [float(Q[:, 2].min()) for P in self.points(p.bounds)
               if len(Q := P[shapely.contains_xy(p, P[:, 0], P[:, 1])])]
        return min(low, default=0.0)


def loop_controlled(op) -> bool:
    """Opération dont les boucles intérieures sont contrôlées (gravure en relief, cadre ignoré) : dans une gamme,
    elle lit les parcours des opérations d'avant (`_paths_before`) — `compute_all` et le panneau les lui donnent
    (`_CHAIN`)."""
    return op.kind in LOOP_KINDS and bool(getattr(op, 'finish_skip_frame', False))


def loop_depth(op, tool, rise: float = 0.0) -> float:
    """La profondeur sous le dessus que contrôle `loop_check` : celle de l'opération (moins le relevé du brut 2D
    `rise`) ; gravure à profondeur auto (0), un cône jusqu'à son corps, comme `advanced._linked_floor`."""
    depth = abs(float(op.depth or 0.0)) - rise
    if depth <= LOOP_DEPTH_TOL and op.kind == 'vcarve' and tool is not None and tool.kind == 'conique' \
            and 0 < tool.angle < 180:
        depth = max(0.0, (tool.body_diameter() / 2 - tool.tip / 2) / math.tan(math.radians(tool.angle) / 2))
    return depth


def loop_reach(p, tool, depth: float, tol: float, stock: float = 0.0) -> float:
    """La profondeur où l'outil descend dans la boucle `p` (mm, au plus `depth`), par son cercle inscrit (moins la
    surépaisseur `stock` : la gravure travaille sur la région rognée d'autant) : un cône jusqu'à ce que son rayon
    l'atteigne, une boule jusqu'à ce que sa calotte la touche, un outil droit s'il y passe tout entier ; 0 : il n'y
    entre pas."""
    from shapely import maximum_inscribed_circle
    r = maximum_inscribed_circle(p, max(tol, 0.005)).length - max(0.0, stock)
    if r <= 0:
        return 0.0
    if tool.kind == 'conique' and 0 < tool.angle < 180:
        rt = max(0.0, float(tool.tip or 0.0)) / 2
        return min(depth, max(0.0, (r - rt) / math.tan(math.radians(tool.angle) / 2)))
    big = float(tool.diameter or 0.0) / 2
    if tool.kind == 'boule' and r < big:
        return min(depth, big - math.sqrt(max(0.0, big * big - r * r)))
    return depth if r >= big - tol else 0.0


def loop_check(doc, setup, op, tool, tp, tol: float, top: float = 0.0, depth: float | None = None) -> None:
    """Contrôle des boucles intérieures (demande du 05/12, « la boucle intérieure restée pleine ») : en gravure en
    relief, chaque boucle (`inner_loops`) doit être touchée, creusée aussi bas que l'outil y descend (`loop_reach` :
    la profondeur, moins pour un cône dans une boucle étroite — un fond en V n'est pas un oubli) et vidée en son
    milieu — par l'opération, avec les parcours d'avant auxquels elle est liée ou les évidements de la FAO
    (`loop_pockets`, ôtés de la boucle : le reste est contrôlé). Sinon un avertissement (`LOOPS_NOTE`). Parcours dans
    leur repère final (`top` : la cote du dessus, Z de départ ; `depth` : la profondeur sous lui). Léger : seulement
    les boucles, seulement la dernière opération d'une gamme (`picked_up_later`) ; jamais d'échec du calcul."""
    try:
        _loop_check(doc, setup, op, tool, tp, tol, top, depth)
    except progress.Cancelled:
        raise
    except Exception as e:                               # un contrôle : le parcours reste bon
        tp.warnings.append(f'contrôle des boucles intérieures non fait ({type(e).__name__})')


def _loop_check(doc, setup, op, tool, tp, tol, top, depth) -> None:
    if tool is None or tool.kind == 'laser' or not loop_controlled(op) or picked_up_later(doc, setup, op):
        return
    depth = loop_depth(op, tool) if depth is None else depth
    if depth <= LOOP_DEPTH_TOL:
        return
    before = _paths_before(setup, op)
    if before is None:                                   # gamme sans les parcours d'avant : rien à juger
        return
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    if not geoms:
        return
    loops = [p for p in inner_loops(op, region(geoms, tol)) if p.area > LOOP_AREA_MIN]
    if not loops:
        return
    import numpy as np
    import shapely
    from . import linkprev
    before = [t for t in before if t.moves]
    tps = before + [tp]                                  # chacun dans son repère (Z de départ de son opération)
    tops = [_z_start(setup, t) for t in before] + [top]
    tools = [t for tp_ in tps if (t := setup.tool(tp_.tool_id)) is not None and t.kind != 'laser']
    reach_xy = min(5.0, max([t.radius_at(depth) for t in tools] or [0.0]))   # portée d'une empreinte autour d'elle
    b = np.array([p.bounds for p in loops])
    box = (b[:, 0].min() - reach_xy, b[:, 1].min() - reach_xy, b[:, 2].max() + reach_xy, b[:, 3].max() + reach_xy)
    near = linkprev.cutting(_moves_near(tps, box, tops))
    emptied = loop_emptied(loops, loop_pockets(doc, setup, op, depth, tol, {t.op_id: t for t in near}), tp)
    if emptied is not None:                              # ce que l'évidement laisse : contrôlé, sans les angles et
        r_cut = max(0.02, tool.radius_at(0.0))           # liserés plus étroits que l'outil (sa surépaisseur, ses
        loops = [q for p in loops for q in _solid_parts(p.difference(emptied).buffer(-r_cut).buffer(r_cut))
                 if q.area > LOOP_AREA_MIN]              # festons)
        if not loops:
            return
    step = max(0.01, min([0.05] + [t.radius_at(0.0) for t in tools if t.radius_at(0.0) > 0]))
    prints = _Prints(setup, near, step, reach_xy)
    stock = max(0.0, float(op.stock or 0.0))
    narrow, never, shallow, full, left_area = 0, 0, [], 0, 0.0
    for p in loops:
        progress.check()
        reach = loop_reach(p, tool, depth, tol, stock)
        if not prints.touches(p, -linkprev.TOL_Z, reach_xy):   # (le flanc d'un cône qui y entre compte)
            if reach <= LOOP_DEPTH_TOL:
                narrow += 1                              # limite de l'outil, mais la boucle reste pleine : dit
            else:
                never += 1
            continue
        if reach > LOOP_DEPTH_TOL:                       # au centre du cercle inscrit, aussi bas que l'outil y va
            cx, cy = shapely.maximum_inscribed_circle(p, max(tol, 0.005)).coords[0]
            if not prints.covers(cx, cy, -(reach - LOOP_DEPTH_TOL)):
                got = -prints.deepest_in(p)
                if got < reach - LOOP_DEPTH_TOL:         # nulle part aussi bas que l'outil le peut
                    shallow.append((reach - got, max(0.0, got), reach))
                    continue
        half = min(depth, reach) / 2                     # (au fond ailleurs : son milieu, ci-dessous)
        if half <= LOOP_DEPTH_TOL:
            continue
        # le flanc à mi-profondeur, plus la surépaisseur : ni les liserés, ni les angles qu'un outil arrondit (fraise
        # droite : son rayon)
        flank = tool.radius_at(half) + stock + 2 * tol
        core = erode(p, flank, 8)
        if core.is_empty:
            continue
        area = prints.left_full(-half, core, flank)
        if area > LOOP_AREA_MIN:
            full += 1
            left_area += area
    parts = []
    if narrow:
        parts.append(f'{narrow} plus étroite(s) que l’outil, restée(s) pleine(s)')
    if never:
        parts.append(f'{never} jamais touchée(s)')
    if shallow:
        _gap, got, reach = max(shallow)                  # la plus en retard
        parts.append(f'{len(shallow)} creusée(s) moins bas que l’outil ne le peut (au plus à {got:.2f} mm sur '
                     f'{reach:.2f})')
    if full:
        parts.append(f'{full} au milieu resté plein ({left_area:.2f} mm²)')
    if parts:
        tp.warnings.append(LOOPS_NOTE.format(narrow + never + len(shallow) + full, ' ; '.join(parts)))


def left_loops(doc, setup, op, reg, previous, depth: float, tol: float, tp=None, r_open: float = 0.02) -> list:
    """Les boucles intérieures (`inner_loops`) que les parcours d'avant `previous` n'ont pas creusées jusqu'à
    `depth` (à `LOOP_DEPTH_TOL` près : le bord d'un cône en touche le milieu sans le vider) et qu'aucun évidement de
    la FAO ne vide (`loop_pockets` ; un désactivé, dit dans `tp`) : ce qu'il en reste, sans les liserés plus étroits
    que 2 `r_open`. [] : aucune."""
    loops = inner_loops(op, reg)
    if not loops:
        return []
    from shapely import union_all
    from . import linkprev
    done = linkprev.cleared(previous, setup, -depth + LOOP_DEPTH_TOL, tol)
    emptied = loop_emptied(loops, loop_pockets(doc, setup, op, depth, tol, {t.op_id: t for t in previous}), tp)
    gone = union_all([g for g in (done, emptied) if g is not None and not g.is_empty])
    out = []
    for p in loops:
        left = p.difference(gone) if not gone.is_empty else p
        left = left.buffer(-r_open).buffer(r_open)
        out += [q for q in _solid_parts(left) if q.area > LOOP_AREA_MIN]
    return out


def limit_band(op, reg, r: float, step: float, qs: int, tp=None, what: str = 'poche', record: bool = False,
               out: dict | None = None):
    """« Nombre de passes limité » (`vcarve_max_steps`, TypeEdit : Nombre limité de passes) d'un évidement : la région
    réduite à la bande de ses n premières passes depuis le bord — depuis les formes du cadre seulement (les logos) si le
    cadre n'est pas repassé (« pas de passe sur le cadre », gravure en relief), comme la gravure 2,5D (demande du 23/11).
    Les passes décalées depuis le bord de la bande tombent sur celles des formes : n tours pour n pair, n + 1 pour n
    impair (un pas de plus : jamais de crête au milieu), au pas `step` (`r` : rayon de coupe). `record` (la poche
    elle-même, sous `_pocket` seulement) : la région d'origine retenue pour les cadres de la finition (`_FRAME_SRC`,
    remis par `_pocket`). Rend la région, telle quelle si rien n'est limité."""
    n = int(getattr(op, 'vcarve_max_steps', 0) or 0)
    if n <= 0 or reg.is_empty:
        return reg
    from shapely.geometry import MultiPolygon
    edges = band_edges(op, reg)
    if edges is None:
        return reg
    laps = n + (n % 2)                                   # tours depuis les deux bords de la bande : un nombre pair
    stock = max(0.0, float(getattr(op, 'stock', 0.0) or 0.0))
    width = 2 * (r + stock) + (laps - 1) * step + 1e-4
    band = reg.intersection(edges.buffer(width, quad_segs=qs)).buffer(0)
    polys = [p for p in getattr(band, 'geoms', [band]) if p.geom_type == 'Polygon' and p.area > 1e-4]   # sans éclats
    if not polys or sum(p.area for p in polys) >= reg.area * (1 - 1e-9) - 1e-9:
        return reg                                       # rien de retiré : la région telle quelle
    if record:
        _FRAME_SRC.set(reg)
        _BAND.set((edges, width))
    if out is not None:                                  # `cleared_by` : la bande, pour la surépaisseur laissée
        out.update(edges=edges, width=width)
    if tp is not None:
        tp.warnings.append(f'{what} : {n} passe(s) depuis le bord (nombre de passes limité)')
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


def band_edges(op, reg):
    """Les bords d'où se comptent les passes d'une poche limitée (`limit_band`) : les contours de la région, sans
    le contour extérieur du cadre s'il n'est pas repassé (« pas de passe sur le cadre »). None : aucun."""
    from shapely.geometry import MultiLineString
    frames = frames_of(reg) if getattr(op, 'finish_skip_frame', False) else None
    rings = []
    for poly in getattr(reg, 'geoms', [reg]):
        if poly.is_empty or poly.geom_type != 'Polygon':
            continue
        if frames is None or not frames.covers(poly.representative_point()):
            rings.append(poly.exterior)                  # le cadre lui-même n'est pas un bord : sauté
        rings.extend(poly.interiors)
    return MultiLineString([list(x.coords) for x in rings]) if rings else None


def band_walls(r: float):
    """Poche au nombre de passes limité, en cours de calcul : la zone où passe la finition le long de ses vraies
    parois (le tour au rayon `r` des bords des formes) — pas le long du bord de la bande, qui n'est pas une paroi (son
    tour, à « largeur − r » des formes, en tomberait hors) ; la limite à mi-chemin des deux. None : poche entière."""
    band = _BAND.get()
    if band is None:
        return None
    import shapely
    edges, width = band
    keep = edges.buffer(max(width / 2, r + 1e-3), quad_segs=16)
    shapely.prepare(keep)
    return keep


def ring_points(ring) -> list:
    """`list(ring.coords)`, lu d'un trait : les mêmes nombres, les mêmes tuples."""
    import shapely
    return list(map(tuple, shapely.get_coordinates(ring, include_z=ring.has_z).tolist()))


def rings_of(geom, region_on_right: bool, *, exteriors=True) -> list[list]:
    """Anneaux d'une région shapely, orientés pour avoir la région à
    droite (sens horaire autour d'un extérieur) ou à gauche ; `exteriors`
    faux : les trous seulement ; une géométrie (keep_exteriors) : sans le
    contour extérieur des formes qui sont dans ce cadre (gravure en relief)."""
    from shapely.geometry import LinearRing
    out = []
    polys = getattr(geom, 'geoms', [geom])
    for poly in polys:
        if poly.is_empty or poly.geom_type != 'Polygon':
            continue
        outer = exteriors if isinstance(exteriors, bool) else not exteriors.covers(poly.representative_point())
        rings = ([(poly.exterior, True)] if outer else []) + [(h, False) for h in poly.interiors]
        for ring, outer in rings:
            ccw = ring.is_ccw if isinstance(ring, LinearRing) else LinearRing(ring.coords).is_ccw
            pts = ring_points(ring)
            # extérieur : région à gauche si anti-horaire ; trou : l'inverse
            left = ccw if outer else not ccw
            if left == region_on_right:
                pts.reverse()
            out.append(pts)
    return out


# --- émission des mouvements ---------------------------------------------------------

class Emitter:
    def __init__(self, op: Operation, tool: CamTool):
        self.moves: list[Move] = []
        self.safe = op.safe_z
        self.clear = op.clear_z
        self.pos = None
        self.fin = False                                 # vrai pendant une passe de finition : avances marquées

    def travel(self, x: float, y: float) -> None:
        """Rejoindre (x, y) au-dessus de la pièce : montée au dégagement,
        déplacement rapide, descente rapide à la hauteur d'approche."""
        progress.check()                                 # Annuler : vu à chaque contour, quelle que soit l'opération
        if self.pos is not None and self.pos[2] < self.safe:
            self.moves.append(Move('rapid', self.pos[0], self.pos[1], self.safe))
        self.moves.append(Move('rapid', x, y, self.safe))
        self.moves.append(Move('rapid', x, y, self.clear))
        self.pos = (x, y, self.clear)

    def plunge(self, z: float) -> None:
        x, y, z0 = self.pos
        if abs(z - z0) < 1e-12:
            return
        self.moves.append(Move('plunge', x, y, z))
        self.pos = (x, y, z)

    def line_down(self, x: float, y: float, z: float) -> None:
        """Descente au point voisin (x, y), à l'avance de plongée."""
        self.moves.append(Move('plunge', x, y, z))
        self.pos = (x, y, z)

    def feed(self, x: float, y: float, z: float) -> None:
        if self.pos is not None and math.dist(self.pos, (x, y, z)) < 1e-9:
            return
        self.moves.append(Move('feed', x, y, z, fin=True) if self.fin else Move('feed', x, y, z))
        self.pos = (x, y, z)

    def retract(self) -> None:
        if self.pos is not None and self.pos[2] < self.safe:
            self.moves.append(Move('rapid', self.pos[0], self.pos[1], self.safe))
            self.pos = (self.pos[0], self.pos[1], self.safe)


def rapid_retracts(moves: list, safe: float, clear: float | None = None) -> int:
    """Toute remontée verticale jusqu'au dégagement (ou jusqu'à la hauteur d'approche `clear`, si elle est plus
    basse : demande du 02/12, « Toute remontée verticale peut se faire en rapide ») se fait en rapide : l'outil sort
    par où il est entré. Une remontée en plusieurs mouvements (jusqu'à l'approche, puis au dégagement) passe en rapide
    tout entière ; une remontée qui s'arrête plus bas, dans la matière (liaison au fond…), reste comme elle est. Rend
    le nombre de mouvements changés."""
    if clear is not None:
        safe = min(safe, clear)
    n, i, count = 0, 0, len(moves)
    prev = None
    while i < count:
        m = moves[i]
        if prev is None or m.z <= prev.z + 1e-9 or m.is_arc or abs(m.x - prev.x) > 1e-9 or abs(m.y - prev.y) > 1e-9:
            prev = m
            i += 1
            continue
        j, z = i, prev.z
        while j < count and not moves[j].is_arc and moves[j].z > z + 1e-9 and \
                abs(moves[j].x - prev.x) <= 1e-9 and abs(moves[j].y - prev.y) <= 1e-9:
            z = moves[j].z
            j += 1
        if z >= safe - 1e-9:
            for k in range(i, j):
                if moves[k].kind != 'rapid':
                    moves[k].kind = 'rapid'
                    n += 1
        prev = moves[j - 1]
        i = j
    return n


def _floor_runs(tool, moves) -> tuple | None:
    """(cote du fond, rayon de l'outil, [points de chaque tronçon au fond]) d'un parcours ; None : rien de surfacé."""
    from .model import split_moves
    moves = list(split_moves(moves))
    floor = min((m.z for m in moves if m.kind != 'rapid'), default=None)
    if tool is None or tool.diameter <= 0 or floor is None:
        return None
    runs, run, prev = [], [], None
    for m in moves:
        here = (m.x, m.y)
        if prev is not None and m.kind != 'rapid' and not m.is_arc and abs(m.z - floor) < 1e-6 \
                and abs(prev[2] - floor) < 1e-6:
            if not run:
                run = [prev[:2]]
            if here != run[-1]:
                run.append(here)
        elif run:
            runs.append(run)
            run = []
        prev = (m.x, m.y, m.z)
    if run:
        runs.append(run)
    return (floor, tool.diameter / 2, runs) if runs else None


def faced_zone(tp, setup, tol: float = 0.01, moves=None, runs=None):
    """Zone couverte par un parcours de surfaçage : (surface XY, cote du fond) ; None : rien de surfacé.
    `moves` : ses mouvements, s'ils ne sont pas ceux du parcours (`faced_warm`) ; `runs` : `_floor_runs` déjà fait."""
    from shapely import union_all
    from shapely.geometry import LineString, Point
    if runs is None:
        runs = _floor_runs(setup.tool(tp.tool_id), tp.moves if moves is None else moves)
    if runs is None:
        return None
    floor, r, parts = runs
    parts = [LineString(run) if len(run) > 1 else Point(run[0]) for run in parts]
    return union_all([g.buffer(r, quad_segs=8) for g in parts]), floor


class _LowZone:
    """La zone vidée d'un parcours (`faced_zone`), faite à la première demande : 300 opérations, 100 poches dont pas une
    n'est survolée, c'était 1 s de surfaces pour rien (24/12). Tout ce qu'il faut pour la faire est pris d'emblée
    (`_floor_runs`) : ni le parcours ni la fiche de l'outil n'y sont relus. `floor` : sa cote ; `box` : son encombrement,
    au moins."""
    __slots__ = ('floor', 'box', 'geom', '_runs')

    def __init__(self, runs: tuple):
        self.floor, r, parts = runs
        r += 1e-6
        xs, ys = zip(*(p for run in parts for p in run))
        self.box = (min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r)
        self.geom, self._runs = None, runs

    def solid(self):
        """La surface, gardée (deux fils qui la font ensemble : la première)."""
        runs = self._runs
        if self.geom is None and runs is not None:
            geom = faced_zone(None, None, runs=runs)[0]
            with _FACED_LOCK:
                if self.geom is None:
                    self.geom = geom
            self._runs = None
        return self.geom


def _solid(zone):
    """La surface d'une zone, faite ou à faire."""
    return zone.solid() if isinstance(zone, _LowZone) else zone


class _Facts:
    """Ce que les liaisons basses demandent aux mouvements d'un parcours : tout en une lecture par le moteur natif
    (`cam/vite_native.py`), sinon chaque réponse par sa boucle (1,6 million de mouvements relus trois fois à chaque
    recalcul : une seconde, 26/12). Pour le temps d'un appel : les mouvements ne doivent pas changer."""

    def __init__(self, moves):
        self.moves, self.got = moves, vite_native.facts(moves)

    def mark(self) -> tuple:
        """Leur nombre et la somme de leurs cotes."""
        total = self.got[0] if self.got is not None else sum(m.x + 2.0 * m.y + 3.0 * m.z for m in self.moves)
        return len(self.moves), round(total, 6)

    def cuts_above(self, z: float) -> bool:
        if self.got is not None:
            return self.got[1] > z
        return any(m.kind != 'rapid' and m.z > z for m in self.moves)

    def links(self, safe: float):
        """`_links_up` en tableau (liaison, départ / arrivée, x / y)."""
        import numpy as np
        if self.got is None:
            return np.array(_links_up(self.moves, safe), dtype=float).reshape(-1, 2, 2)
        rows = self.got[2]
        return rows[rows[:, 4] >= safe - 1e-9, :4].reshape(-1, 2, 2)


def _links_up(moves, safe: float) -> list:
    """Les liaisons qu'`apply_faced` peut baisser : [((x, y) du départ, (x, y) de l'arrivée)] des suites de rapides, ni la
    première ni la dernière, qui avancent et montent au dégagement `safe`."""
    out, i, count = [], 0, len(moves)
    while i < count:
        if moves[i].kind != 'rapid' or i == 0:
            i += 1
            continue
        j = i
        while j < count and moves[j].kind == 'rapid':
            j += 1
        start, end = moves[i - 1], moves[j - 1]
        if j < count and (abs(end.x - start.x) > 1e-9 or abs(end.y - start.y) > 1e-9) and \
                max(m.z for m in moves[i:j]) >= safe - 1e-9:
            out.append(((start.x, start.y), (end.x, end.y)))
        i = j
    return out


def _zones_under(got: list, facts: _Facts, op, r: float, make: bool = True) -> list | None:
    """Parmi les zones vidées d'une prise (`got`), celles dont dépendent les liaisons du parcours : aucune si pas une
    liaison n'a ses deux bouts sur une zone (elle ne serait pas couverte), sinon celles que touche l'encombrement de ces
    liaisons élargi du rayon de l'outil. 300 opérations dont 100 poches (22/12) : l'union des 100 zones refaite pour
    chaque parcours dépassait la mémoire gardée (`FACED_COORDS`), 4 s de fenêtre sans réponse à chaque recalcul d'une
    ligne. Seules les zones près d'une liaison sont faites (`_LowZone`) ; `make` faux : None s'il en manque une."""
    import numpy as np
    import shapely
    ends = facts.links(op.safe_z + float(getattr(op, 'z_start', 0.0) or 0.0))
    if not len(ends):
        return []
    box = np.array([z[0].box if isinstance(z[0], _LowZone) else z[0].bounds for z in got], dtype=float).reshape(-1, 4)
    pts, pad = shapely.points(ends.reshape(-1, 2)), 0.01  # (0,01 mm : au-delà de l'arrondi des zones)

    def touched(x0, y0, x1, y1):
        return (box[:, 0] <= x1) & (box[:, 2] >= x0) & (box[:, 1] <= y1) & (box[:, 3] >= y0)

    def exact(ranks) -> bool:                            # ces zones faites, leur encombrement au juste
        for k in ranks:
            z = got[k][0]
            if isinstance(z, _LowZone):
                if z.geom is None and not make:
                    return False
                box[k] = z.solid().bounds
        return True
    lo, hi = ends.min(axis=(0, 1)) - pad, ends.max(axis=(0, 1)) + pad
    x, y = ends[..., 0].ravel(), ends[..., 1].ravel()
    ranks = [k for k in np.flatnonzero(touched(*lo, *hi)).tolist() if (
        (x >= box[k, 0] - pad) & (x <= box[k, 2] + pad) & (y >= box[k, 1] - pad) & (y <= box[k, 3] + pad)).any()]
    if not exact(ranks):
        return None
    on = np.zeros(len(pts), dtype=bool)
    for z in [_solid(got[k][0]) for k in ranks]:
        with _ZONE_LOCK:                                 # zone gardée d'un calcul à l'autre : un seul fil à la fois
            shapely.prepare(z)
            on |= shapely.dwithin(z, pts, pad)
        if on.all():
            break
    kept = ends[on.reshape(-1, 2).all(axis=1)]
    if not len(kept):
        return []
    lo, hi = kept.min(axis=(0, 1)) - r - pad, kept.max(axis=(0, 1)) + r + pad
    if not exact(np.flatnonzero(touched(*lo, *hi)).tolist()):
        return None
    return [got[k] for k in np.flatnonzero(touched(*lo, *hi))]


def apply_faced(tp, op, setup, zone, floor: float, facts: _Facts | None = None) -> int:
    """Liaisons de `tp` au-dessus de la zone surfacée : au dégagement bas de l'opération au lieu de son dégagement
    (`op.safe_z`, gardé pour tout ce qui traverse une partie non surfacée). Un outil entier doit rester dans la
    zone, de son départ à son arrivée ; le premier et le dernier mouvement du parcours ne changent pas. Rend le
    nombre de liaisons baissées. À refaire depuis `tp.unfaced` : le surfaçage a pu changer. `zone` : la surface, ou
    une fonction qui la rend (faite seulement si elle sert) ; la zone rentrée du rayon de l'outil est gardée
    (`_faced_inner` : une fois par zone et par diamètre, pas une fois par parcours ; 15/12). Le parcours abaissé est
    gardé avec lui (`_lowered`) tant que ses mouvements (`facts`), la zone et les cotes sont les mêmes (26/12)."""
    from shapely.prepared import prep
    from shapely.geometry import LineString
    moves = tp.unfaced if tp.unfaced is not None else tp.moves
    tp.moves, tp.unfaced = moves, None
    low = max(0.0, floor) + float(getattr(op, 'safe_z_faced', 0.0) or 0.0)
    # le dégagement tel qu'il est dans le parcours : un Z de départ le déplace avec tout le reste (une opération qui
    # part du fond d'une poche a ses liaisons plus bas d'autant)
    safe = op.safe_z + float(getattr(op, 'z_start', 0.0) or 0.0)
    tool = setup.tool(tp.tool_id)
    if tool is None or tool.kind == 'laser' or not getattr(op, 'safe_z_faced', 0.0) or low >= safe - 1e-9 \
            or (getattr(op, 'wrap', 'none') or 'none') != 'none' or tp.cycles or tp.source != 'vectordrive':
        return 0
    facts = facts or _Facts(moves)
    if facts.cuts_above(low - 1e-9):
        return 0                                         # une coupe au-dessus du dégagement bas : rien à gagner, tout à perdre
    if callable(zone):                                   # l'union des zones : faite ici, seulement si elle sert
        zone = zone()
    inner = _faced_inner(zone, tool.diameter)
    if inner.is_empty:
        return 0
    mark, kept = (low, safe, facts.mark()), getattr(tp, '_lowered', None)
    if kept is not None and kept[0] is moves and kept[1] is inner and kept[2] == mark:
        if kept[4]:
            tp.unfaced, tp.moves = moves, kept[3]
        return kept[4]
    with _ZONE_LOCK:                                     # zone gardée d'un calcul à l'autre : un seul fil à la fois
        test = prep(inner)

    def covered(a, b) -> bool:
        line = LineString([(a.x, a.y), (b.x, b.y)])
        with _ZONE_LOCK:
            return test.covers(line)
    out, n, i, count = [], 0, 0, len(moves)
    while i < count:
        if moves[i].kind != 'rapid' or i == 0:
            out.append(moves[i])
            i += 1
            continue
        j = i
        while j < count and moves[j].kind == 'rapid':
            j += 1
        run = moves[i:j]
        start, end = moves[i - 1], run[-1]
        moved = abs(end.x - start.x) > 1e-9 or abs(end.y - start.y) > 1e-9
        if j < count and moved and max(m.z for m in run) >= safe - 1e-9 and covered(start, end):
            if start.z < low - 1e-9:
                out.append(Move('rapid', start.x, start.y, low))
            out.append(Move('rapid', end.x, end.y, low))
            if end.z < low - 1e-9:
                out.append(Move('rapid', end.x, end.y, end.z))
            n += 1
        else:
            out.extend(run)
        i = j
    if n:
        tp.unfaced, tp.moves = moves, out
    tp._lowered = (moves, inner, mark, out if n else moves, n)
    return n


#: natures dont le fond plat, une fois fait, laisse les opérations suivantes passer plus bas au-dessus de lui : le
#: surfaçage, et la poche (demande du 15/11 : le dégagement « où tout a été usiné sous le parcours rapide »)
LOW_ZONE_KINDS = ('surfacage', 'poche')
LOW_NOTES = ('dégagement bas sur la zone surfacée', 'dégagement bas sur la zone déjà usinée')


def flat_floor(op, tool) -> bool:
    """Le parcours de `op` laisse-t-il un fond plat, vidé partout où son outil est passé ? Un surfaçage : oui, sans
    crêtes ; une
    poche : à la fraise seulement (un cône ou une boule laissent un fond plus étroit que leur diamètre), et si elle
    vide tout (`clears_all` : ni texture, ni balayage sans tour du contour)."""
    if op.kind == 'surfacage':
        from .travel import crest
        return tool is None or tool.kind == 'laser' or crest(tool) <= 0      # (25/12 : liaison basse dans ses crêtes)
    return op.kind == 'poche' and tool is not None and tool.kind == 'fraise' and clears_all(op, tool)


def low_zone_of(tp, setup, moves=None, facts: _Facts | None = None):
    """`faced_zone(tp)` (`_LowZone` : la surface à la demande ; None : rien de vidé), gardée avec le parcours tant que
    ses mouvements sont les mêmes : la même liste, autant de
    mouvements, la même somme de leurs cotes (un parcours déplacé ou retaillé sur place est refait). `moves` : ceux
    d'où `apply_faced_all` repartira, s'ils ne sont pas encore remis dans le parcours (`faced_warm`) ; `facts` : déjà
    lus."""
    moves = tp.moves if moves is None else moves
    mark = (facts or _Facts(moves)).mark()
    memo = getattr(tp, '_low_zone', None)
    if memo is None or memo[0] is not moves or memo[1] != mark:
        runs = _floor_runs(setup.tool(tp.tool_id), moves)
        memo = (moves, mark, None if runs is None else _LowZone(runs))
        tp._low_zone = memo
    return memo[2]


def _useful_zones(setup, toolpaths) -> set:
    """Rangs des parcours dont la zone vidée peut abaisser une liaison : un parcours d'après, de la même prise et avant
    toute instruction machine, dont les liaisons s'abaissent (`apply_faced`). La zone des autres (une poche seule, la
    dernière du programme) n'est pas calculée : c'était la moitié du temps d'une poche."""
    ops = {o.id: o for o in setup.operations}
    waiting, out = set(), set()                          # prises où un parcours d'après attend une zone
    for k in range(len(toolpaths) - 1, -1, -1):
        tp = toolpaths[k]
        op = ops.get(tp.op_id)
        if op is None or not op.enabled or not getattr(tp, 'on', True):
            continue
        if op.kind == 'instruction':
            waiting.clear()
            continue
        moves, cycles = _restored_moves(tp)
        if not moves:
            continue
        hold = (getattr(op, 'setup_face', '') or '', getattr(op, 'body3d', -1))
        if hold in waiting:
            out.add(k)
        tool = setup.tool(tp.tool_id)
        if tool is not None and tool.kind != 'laser' and getattr(op, 'safe_z_faced', 0.0) and not cycles \
                and (getattr(op, 'wrap', 'none') or 'none') == 'none' and tp.source == 'vectordrive':
            waiting.add(hold)
    return out


def apply_faced_all(setup, toolpaths) -> None:
    """Liaisons basses de chaque parcours sur ce que les surfaçages et les poches d'avant ont vidé ; puis les
    reprises d'usinage, qui coupent le parcours complet.

    Tout est d'abord remis au dégagement haut : une liaison basse ne survit jamais à ce qui l'a permise (poche
    retirée, décochée, déplacée après, refaite au cône). Ne comptent, pour être abaissés comme pour abaisser, que
    les parcours qui vont au programme (opération active, parcours coché), dans l'ordre de la liste, par prise
    (face de la pièce, corps) ; une instruction machine (palpage, repère, retournement, table à vide…) remet à
    zéro : ce qui était usiné avant elle ne l'est plus à coup sûr au même endroit."""
    from . import restart
    for tp in toolpaths:
        restart.restore(tp)
    ops = {o.id: o for o in setup.operations}
    for tp in toolpaths:
        if tp.unfaced is not None:
            tp.moves, tp.unfaced = tp.unfaced, None
        tp.warnings[:] = [w for w in tp.warnings if not w.startswith(LOW_NOTES)]
    zones: dict = {}                                     # prise → [(zone, cote du fond, d'une poche ?)]
    useful = _useful_zones(setup, toolpaths)
    for rank, tp in enumerate(toolpaths):
        op = ops.get(tp.op_id)
        if op is None or not op.enabled or not getattr(tp, 'on', True):     # à l'arrêt : pas au programme
            continue
        if op.kind == 'instruction':                     # (un parcours sans mouvement : vu avant le test suivant)
            zones.clear()
            continue
        if not tp.moves:
            continue
        hold =(getattr(op, 'setup_face', '') or '', getattr(op, 'body3d', -1))
        low = rank in useful and op.kind in LOW_ZONE_KINDS and flat_floor(op, setup.tool(op.tool_id))
        got = zones.get(hold)
        facts = _Facts(tp.moves) if low or got else None
        mine = low_zone_of(tp, setup, facts=facts) if low else None      # (d'origine : avant de les abaisser)
        if got:
            floor = max(f for _z, f, _p in got)          # (la cote : celle de toutes les zones)
            tool = setup.tool(tp.tool_id)
            near = _zones_under(got, facts, op, tool.diameter / 2) if tool is not None else []
            n = apply_faced(tp, op, setup, lambda near=near: _faced_union([_solid(z) for z, _f, _p in near]), floor,
                            facts) if near else 0
            if n:
                low = max(0.0, floor) + float(op.safe_z_faced or 0.0)
                safe = op.safe_z + float(getattr(op, 'z_start', 0.0) or 0.0)
                note = LOW_NOTES[1] if any(p for _z, _f, p in got) else LOW_NOTES[0]
                tp.warnings.append(f'{note} : {n} liaison(s) à {low:g} mm, {safe:g} mm ailleurs')
        if mine is not None:
            zones.setdefault(hold, []).append((mine, mine.floor, op.kind != 'surfacage'))
    for tp in toolpaths:
        op = ops.get(tp.op_id)
        if op is not None:
            restart.apply(op, tp)


def levels(depth: float, step: float) -> list[float]:
    """Cotes Z des passes jusqu'à −depth."""
    depth = abs(depth)
    if depth <= 0:
        return [0.0]
    if step <= 0 or step >= depth:
        return [-depth]
    n = math.ceil(depth / step - 5e-3)                    # 2 mm par 0,3333 : 6 passes, pas 7 (un pas arrondi à l'affichage)
    return [-min(depth, (k + 1) * depth / n) for k in range(n)]


def parse_depths(text: str) -> list[float]:
    """« 0,6 0,5 ; 0.4 », « 0,6, 0,5 », « 0,6 mm 0,5 mm » → les valeurs positives (`unread_depths` : les autres)."""
    from ..core.calc import numbers
    return [v for v in numbers(text)[0] if v > 0]


def unread_depths(op: Operation) -> list[str]:
    """Ce que « Profondeurs des passes » de l'opération contient et qu'aucune passe ne suit : « 0,3,0,2 », un signe
    moins, 0. L'opération se fait alors sans, voire en passes égales."""
    from ..core.calc import numbers
    from .model import UNREAD_FIELDS
    if 'pass_depths' in UNREAD_FIELDS.get(op.kind, ()):
        return []
    vals, bad = numbers(getattr(op, 'pass_depths', ''))
    return bad + [f'{v:g}'.replace('.', ',') for v in vals if v <= 0]


def op_levels(op: Operation, tool: CamTool) -> list[float]:
    """Cotes des passes de l'opération : profondeurs successives données
    (`pass_depths`, la dernière répétée jusqu'au fond), sinon passes égales."""
    steps = parse_depths(getattr(op, 'pass_depths', ''))
    depth = abs(op.depth)
    if not steps or depth <= 0:
        return levels(op.depth, op.step_down or tool.step_down)
    out, z, k = [], 0.0, 0
    while z < depth - 1e-9 and len(out) < 10000:
        z = min(depth, round(z + steps[min(k, len(steps) - 1)], 9))
        out.append(-z)
        k += 1
    return out


def _start_nearest(pts: list, closed: bool, here) -> list:
    """Contour fermé : départ au point le plus proche ; ouvert : sens qui
    commence au plus près."""
    if here is None:
        return pts
    if closed:
        ring = pts[:-1]
        i = min(range(len(ring)), key=lambda k: math.dist(ring[k][:2], here[:2]))
        ring = ring[i:] + ring[:i]
        return ring + [ring[0]]
    if math.dist(pts[-1][:2], here[:2]) < math.dist(pts[0][:2], here[:2]):
        return pts[::-1]
    return pts


def start_marks(doc, op, tol: float) -> list:
    """Où les contours fermés doivent commencer (TE, page 693) : les points choisis à la main (Mode Point, Point de départ) puis,
    en « Point de départ du dessin », le début de chaque contour fermé."""
    items = source_items(doc, op)
    marks = [tuple(p[:2]) for it in items for p in (getattr(it, 'extra', {}) or {}).get('start_xy', [])]
    marks += [(m[0], m[1]) for m in lead_marks(doc, op)]
    if getattr(op, 'start_policy', 'proche') == 'dessin':
        geoms = [g for it in items if (g := item_geometry(it))]
        marks += [(pts[0][0], pts[0][1], tuple(pts[-2][:2]), tuple(pts[1][:2]))     # le sommet et ses deux voisins
                  for pts, closed in polylines(geoms, tol) if closed and len(pts) >= 4]
    return marks


def open_marks(doc, op) -> list:
    """Les traits ouverts dont le départ a été choisi (Point de départ, touche O ; demande du 18/11 soir) : [(bout, bout)].
    Le sens est celui du dessin (le choix l'a retourné s'il le fallait) : Inverser le sens en change encore."""
    return [((float(p[0]), float(p[1])), (float(p[2]), float(p[3]))) for it in source_items(doc, op)
            for p in (getattr(it, 'extra', {}) or {}).get('open_start', []) if len(p) >= 4]


def keep_drawn_direction(chains: list, drawn: list, chosen=None, near: float = 0.0) -> list:
    """Les contours ouverts remis dans le sens du dessin (« Point de départ du dessin » ; demande du 18/11 soir : une
    spirale usinée depuis le bout où elle est dessinée) : l'ordre de passage reste celui du plus proche voisin.
    `chosen` : seulement les traits dont les deux bouts sont ceux d'une de ces paires, à `near` près."""
    def same(a, b):
        return math.dist(a[:2], b[:2]) <= near

    ends = {(tuple(p[0][:2]), tuple(p[-1][:2])) for p, closed in drawn if not closed and len(p) >= 2}
    out = []
    for pts, closed in chains:
        if not closed and len(pts) >= 2:
            a, b = tuple(pts[0][:2]), tuple(pts[-1][:2])
            if chosen is None or any(same(a, x) and same(b, y) or same(a, y) and same(b, x) for x, y in chosen):
                if (a, b) not in ends and (b, a) in ends:
                    pts = pts[::-1]
        out.append((pts, closed))
    return out


def _drawn_open(doc, op, chains: list, raw: list, near: float) -> list:
    if getattr(op, 'start_policy', 'proche') == 'dessin':
        return keep_drawn_direction(chains, raw)
    marks = open_marks(doc, op)
    return keep_drawn_direction(chains, raw, marks, near) if marks else chains


def _start_after_corner(ring: list, m, offset: float):
    """Où commence un contour décalé de `offset`, pour un sommet du dessin (x, y, voisin, voisin) : relevé dans TE13, au début du
    côté par lequel l'outil quitte le sommet, donc après l'arrondi de l'angle, et l'entrée y est tangente. Là où le décalage n'a
    pas de tel point (angle rentrant, pas de décalage) : le point du contour le plus près du sommet."""
    if len(m) < 4 or offset <= 0:
        return m
    for other in m[2:4]:
        ex, ey = other[0] - m[0], other[1] - m[1]
        n = math.hypot(ex, ey)
        if n < 1e-9:
            continue
        ex, ey = ex / n, ey / n
        for side in (1.0, -1.0):
            p = (m[0] - side * ey * offset, m[1] + side * ex * offset)
            d, i, q = _closest_on_ring(ring, p)
            if d > 1e-3:
                continue
            # le point peut être la fin de l'arrondi : c'est alors le segment suivant qui part le long du côté
            at_end = math.dist(q[:2], ring[i + 1][:2]) < 1e-3
            for j in (i, (i + 1) % (len(ring) - 1)) if at_end else (i,):
                tx, ty = ring[j + 1][0] - ring[j][0], ring[j + 1][1] - ring[j][1]
                nt = math.hypot(tx, ty)
                if nt > 1e-12 and (tx * ex + ty * ey) / nt > 0.999:
                    return q
    return m


def lead_marks(doc, op) -> list:
    """Entrées et sorties réglées contour par contour, posées sur les formes (TE : Ponts et E/S tangentielles manuels) :
    [(x, y, entrée, sortie)]. Le point est aussi le départ du contour."""
    return [tuple(float(v) for v in p[:4]) for it in source_items(doc, op)
            for p in (getattr(it, 'extra', {}) or {}).get('lead_xy', []) if len(p) >= 4]


def marked_leads(rings: list, marks: list, near: float) -> dict:
    """Chaque marque revient à l'anneau le plus proche, à moins de `near` : {indice de l'anneau : (entrée, sortie)}."""
    won: dict = {}
    for m in marks:
        best, bd = None, near
        for k, pts in enumerate(rings):
            if len(pts) >= 2:
                d = _closest_on_ring(pts, m)[0]
                if d <= bd:
                    best, bd = k, d
        if best is not None:
            won.setdefault(best, (m[2], m[3]))
    return won


def _closest_on_ring(pts: list, m) -> tuple:
    """(distance, indice du côté, point de ce côté) le plus près de `m`, sur un anneau fermé."""
    best = None
    for i in range(len(pts) - 1):
        ax, ay = pts[i][:2]
        bx, by = pts[i + 1][:2]
        ux, uy = bx - ax, by - ay
        uu = ux * ux + uy * uy
        t = 0.0 if uu < 1e-18 else max(0.0, min(1.0, ((m[0] - ax) * ux + (m[1] - ay) * uy) / uu))
        q = (ax + t * ux, ay + t * uy)
        d = math.dist(q, m[:2])
        if best is None or d < best[0] - 1e-12:
            best = (d, i, q)
    return best


def begin_at(pts: list, m) -> list:
    """Le même anneau fermé, qui part du point le plus près de `m` (ajouté s'il tombe au milieu d'un côté)."""
    got = ring_from(pts, m)
    if got is not None:                                  # moteur natif : le même anneau
        return got
    _d, i, q = _closest_on_ring(pts, m)
    ring = [tuple(p[:2]) for p in pts[:-1]]
    seq = [q] + ring[i + 1:] + ring[:i + 1]
    out = [q]
    for p in seq[1:]:
        if math.dist(p, out[-1]) > 1e-9:
            out.append(p)
    if len(out) > 1 and math.dist(out[-1], q) <= 1e-9:
        out.pop()
    return out + [q]


def apply_starts(chains: list, marks: list, near: float, offset: float = 0.0) -> tuple:
    """Chaque point de départ revient au contour fermé le plus proche, à moins de `near` (le contour usiné est décalé de celui du
    dessin, de `offset`). Rend les chaînes, dans le même ordre, et l'ensemble de leurs nouveaux débuts."""
    fixed: set = set()
    if not marks:
        return chains, fixed
    boxes = {}
    for k, (pts, closed) in enumerate(chains):
        if closed and len(pts) >= 4:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            boxes[k] = (min(xs) - near, min(ys) - near, max(xs) + near, max(ys) + near)
    won: dict = {}
    for m in marks:
        best, bd = None, near
        for k, (x0, y0, x1, y1) in boxes.items():
            if x0 <= m[0] <= x1 and y0 <= m[1] <= y1:
                d = _closest_on_ring(chains[k][0], m)[0]
                if d <= bd:
                    best, bd = k, d
        if best is not None:
            won.setdefault(best, m)                      # le premier : celui choisi à la main
    out = list(chains)
    for k, m in won.items():
        pts = begin_at(chains[k][0], _start_after_corner(chains[k][0], m, offset))
        out[k] = (pts, True)
        fixed.add(pts[0])
    return out, fixed


def order_chains(chains: list[tuple[list, bool]], here=(0.0, 0.0)) -> list[tuple[list, bool]]:
    """Ordre du plus proche voisin (réduit les rapides) : à chaque pas, la
    chaîne la plus proche (fermée : par n'importe lequel de ses points ;
    ouverte : par un bout ; à égalité, la première). Au-delà de quelques
    dizaines de chaînes, recherche dans une grille (TauDrive) : mêmes
    résultats, sans le coût quadratique. Tri manuel (opération en « ordre
    du dessin ») : les chaînes restent dans l'ordre et le sens du dessin."""
    if _DRAWING_ORDER.get():
        return list(chains)
    if here is None:                                     # (rien d'émis encore : depuis l'origine)
        here = (0.0, 0.0)
    if len(chains) > 48:
        return _order_grid(chains, here)
    rest = list(chains)
    out = []
    while rest:
        def d(c):
            pts, closed = c
            if closed:
                return min(math.dist(p[:2], here[:2]) for p in pts)
            return min(math.dist(pts[0][:2], here[:2]), math.dist(pts[-1][:2], here[:2]))
        best = min(rest, key=d)
        rest.remove(best)
        pts = _start_nearest(best[0], best[1], here)
        out.append((pts, best[1]))
        here = pts[-1]
    return out


def _order_grid(chains: list, here) -> list:
    """`order_chains` par grille régulière : points candidats (tous ceux
    d'une chaîne fermée, les bouts d'une ouverte) rangés par case ; recherche
    par anneaux autour du point courant, arrêtée quand l'anneau suivant ne
    peut plus faire mieux."""
    pts_all = []
    for i, (pts, closed) in enumerate(chains):
        cand = pts if closed else ([pts[0], pts[-1]] if pts else [])
        pts_all += [(p[0], p[1], i) for p in cand]
    if not pts_all:
        return list(chains)
    xs = [p[0] for p in pts_all]
    ys = [p[1] for p in pts_all]
    x0, y0 = min(xs), min(ys)
    span = max(max(xs) - x0, max(ys) - y0, 1e-9)
    h = max(span / max(1.0, math.sqrt(len(pts_all))), 1e-9)
    nx, ny = int((max(xs) - x0) / h) + 1, int((max(ys) - y0) / h) + 1
    grid: dict = {}
    for x, y, i in pts_all:
        grid.setdefault((int((x - x0) / h), int((y - y0) / h)), []).append((x, y, i))
    used = [False] * len(chains)
    out = []
    for _ in range(len(chains)):
        qx, qy = here[0], here[1]
        cx = min(max(int((qx - x0) / h), -1), nx)
        cy = min(max(int((qy - y0) / h), -1), ny)
        best = (math.inf, -1)
        # distance du point courant à la grille : les anneaux commencent là
        r = 0
        rmax = max(nx, ny) + abs(cx) + abs(cy) + 2
        while r <= rmax:
            for gx in range(cx - r, cx + r + 1):
                for gy in (range(cy - r, cy + r + 1) if gx in (cx - r, cx + r) else (cy - r, cy + r)):
                    for x, y, i in grid.get((gx, gy), ()):
                        if used[i]:
                            continue
                        d = math.dist((x, y), (qx, qy))
                        if d < best[0] or (d == best[0] and i < best[1]):
                            best = (d, i)
            if best[1] >= 0 and best[0] <= r * h:
                break
            r += 1
        i = best[1]
        if i < 0:
            break
        used[i] = True
        pts = _start_nearest(chains[i][0], chains[i][1], here)
        out.append((pts, chains[i][1]))
        here = pts[-1]
    return out


def _cum(pts) -> list[float]:
    got = _PN.cum(pts) if len(pts) > 6 else None         # moteur natif : les mêmes abscisses, au bit près
    if got is not None:
        return got
    s = [0.0]
    for a, b in zip(pts, pts[1:]):
        s.append(s[-1] + math.dist(a[:2], b[:2]))
    return s


def _point_at(pts, cum, s):
    """Point à l'abscisse curviligne s."""
    for k in range(1, len(pts)):
        if cum[k] >= s - 1e-12:
            a, b = pts[k - 1], pts[k]
            L = cum[k] - cum[k - 1]
            t = 0.0 if L <= 0 else (s - cum[k - 1]) / L
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    return pts[-1][:2]


def _split_at(pts, cuts: list[float]) -> tuple[list, list]:
    """Polyligne avec des sommets ajoutés aux abscisses `cuts` ; rend
    (points, abscisses)."""
    cum = _cum(pts)
    extra = sorted(c for c in cuts if 0 < c < cum[-1])
    out, outs = [pts[0][:2]], [0.0]
    j = 0
    for k in range(1, len(pts)):
        while j < len(extra) and extra[j] < cum[k] - 1e-9:
            if extra[j] > outs[-1] + 1e-9:
                out.append(_point_at(pts, cum, extra[j]))
                outs.append(extra[j])
            j += 1
        out.append(pts[k][:2])
        outs.append(cum[k])
    return out, outs


def ramp_angle_of(op) -> float:
    """Angle de rampe de l'opération (°), 5° par défaut, borné à [0,5 ; 89] (`RAMP_ANGLE_MAX`)."""
    a = float(getattr(op, 'ramp_angle', 0.0) or 0.0)
    return min(RAMP_ANGLE_MAX, max(0.5, a)) if a > 0 else RAMP_ANGLE


def _first_stretch(spts: list, limit: float) -> tuple:
    """Le début d'une polyligne, sur `limit` mm : (points, abscisses)."""
    pts, cum = _split_at(spts, [limit])
    n = next(i for i, s in enumerate(cum) if s >= limit - 1e-9)
    return pts[:n + 1], cum[:n + 1]


#: chemin plus court que cela (mm) : descendre en rampe dessus n'a pas de sens, l'outil plonge puis fait le chemin (un
#: trou de Ø 2,01 pour un outil de Ø 2 : plus de 100 000 mouvements en tournant sur place, 25/12)
RAMP_LEAST = 0.05


def _ramp_open(em: Emitter, spts: list, sabs: list[float], z_from: float, z: float, angle: float, *,
               walk: bool = True, limit: float | None = None) -> None:
    """Descente en rampe le long d'un trait ouvert, en zigzag s'il est plus
    court que la rampe, puis retour au départ à la cote et le trait entier
    (`walk` faux : il s'arrête au départ). La distance maxi (`limit`, sinon celle de
    l'opération) borne la longueur du zigzag."""
    whole = spts
    limit = _RAMP_LIMIT.get() if limit is None else limit
    if 0 < limit < sabs[-1] - 1e-9:
        spts, sabs = _first_stretch(spts, limit)
    L = sabs[-1]
    if L < RAMP_LEAST:
        em.plunge(z)
        if L > 1e-9 and walk:
            for p in whole[1:]:
                em.feed(p[0], p[1], z)
        return
    run = (z_from - z) / math.tan(math.radians(angle))
    em.plunge(z_from)
    done = 0.0
    forward = True
    idx = 0                                        # sommet courant
    while True:
        nxt = idx + 1 if forward else idx - 1
        if not 0 <= nxt < len(spts):
            forward = not forward
            continue
        seg = abs(sabs[nxt] - sabs[idx])
        if seg <= 1e-12:
            idx = nxt
            continue
        if done + seg >= run - 1e-12:
            t = max(0.0, run - done) / seg
            a, b = spts[idx], spts[nxt]
            em.feed(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, z)
            # retour au départ à la cote : vers le début du trait
            back = range(idx, -1, -1) if forward else range(nxt, -1, -1)
            for k in back:
                em.feed(spts[k][0], spts[k][1], z)
            break
        done += seg
        em.feed(spts[nxt][0], spts[nxt][1], z_from + (z - z_from) * done / run)
        idx = nxt
    if walk:
        for p in whole[1:]:
            em.feed(p[0], p[1], z)


def _ramp_lap(em: Emitter, spts: list, sabs: list, zf, z_from: float, z: float, angle: float, edges: list | None = None,
              clean: bool = True) -> None:
    """Un tour d'anneau fermé qui descend de `z_from` à `z` à l'angle exact (relevé dans TE13) : la pente, en autant de tours qu'il
    faut, puis le reste du tour à la cote. `clean` : on repasse à la cote sur la partie en pente, et l'outil s'arrête au bout de
    celle-ci ; sinon il s'arrête au départ, et la passe suivante, plus basse, enlève ce que la pente a laissé."""
    L = sabs[-1]
    em.plunge(z_from)
    if L <= 1e-9 or z >= z_from:
        em.plunge(z)
        return
    if L < RAMP_LEAST and not edges:
        em.plunge(z)
        _walk(em, spts, sabs, zf, z, edges)
        return
    run = (z_from - z) / math.tan(math.radians(angle))
    turns = int((run + 1e-9) // L)
    rest = run - turns * L
    if edges is None and getattr(zf, 'flat', False) and _PN.ramp_lap(em, spts, sabs, z_from, z, run, turns, rest, clean):
        return                                           # moteur natif : les mêmes mouvements, au bit près
    ends = [b for _a, b in edges or ()]

    def down(p, s, gone):
        at = z_from + (z - z_from) * min(1.0, gone / run)
        em.feed(p[0], p[1], max(at, zf(s)))
        if at < zf(s) - 1e-9 and any(abs(s - b) <= 1e-9 for b in ends):     # derrière un pontet : plongée sur place,
            em.plunge(at)                                # comme `_walk` (avant : jusqu'au sommet suivant, parfois à
    for turn in range(turns):                            # pic, à l'avance de coupe)
        for p, s in zip(spts[1:], sabs[1:]):
            down(p, s, turn * L + s)
    sp, sa = spts, sabs
    k = 0
    if rest > 1e-9:
        sp, sa = _split_at(spts, [rest])
        k = next(i for i, s in enumerate(sa) if s >= rest - 1e-9)
        for p, s in zip(sp[1:k + 1], sa[1:k + 1]):
            down(p, s, turns * L + s)
        _walk(em, sp[k:], sa[k:], zf, z, edges)
    if clean:
        if turns:
            _walk(em, spts, sabs, zf, z, edges)
        elif k:
            _walk(em, sp[:k + 1], sa[:k + 1], zf, z, edges)


def _ramp_closed(em: Emitter, pts: list, z_from: float, z: float, angle: float) -> None:
    """Descente en rampe le long d'un anneau fermé (en hélice s'il est
    court), puis l'anneau à la cote."""
    spts = [p[:2] for p in pts]
    sabs = _cum(spts)
    L = sabs[-1]
    if 0 < _RAMP_LIMIT.get() < L - 1e-9:                 # distance maxi : en allers-retours sur le début de l'anneau
        _ramp_open(em, spts, sabs, z_from, z, angle)
        return

    def level(_s):
        return z
    level.flat = True
    _ramp_lap(em, spts, sabs, level, z_from, z, angle)


def cut_chain(em: Emitter, pts: list, closed: bool, zs: list[float], *, ramp: bool = False,
              tabs: list | None = None, tab_z: float | None = None, ramp_angle: float = RAMP_ANGLE,
              trace: str = 'simple', tab_shape: str = 'droit', z_start: float = 0.0, lift: str = '') -> None:
    """Usine une polyligne à chaque cote de `zs`. Fermée : on reste en bas
    et on plonge au départ ; ouverte : un sens par passe (pas de remontée) —
    `trace` (`Operation.trace_mode`, relevé dans TE13) : 'ar' (fermée ou ouverte : à chaque
    cote, le trait puis son retour, sans descendre entre les deux), 'dernier' (ce retour à la
    dernière cote seulement ; ouverte : même sens, l'outil remonte et revient au départ),
    'meme_sens' (ouverte : toujours dans le même sens, sans retour).
    `tabs` : intervalles d'abscisse où l'outil remonte à `tab_z` (pontets) ;
    `tab_shape` 'incurve' : montée et descente en quart de sinus sur le
    premier et le dernier tiers du pontet (pontet incurvé).
    `ramp` : descente en rampe (`ramp_angle`) — fermée : le long du contour ;
    ouverte : en zigzag le long du trait. `z_start` : cote d'où l'on descend
    vers la première de `zs` (passes faites une à une, ordre global).
    `lift` (fermée, en rampe) : passes non connectées, relevé dans TE13 : à chaque passe l'outil remonte, revient au départ et
    redescend en rampe, depuis `z_start` ('surface' : la découpe) ou depuis la passe d'avant ('passe' : le tracé). Sinon il reste
    dans la matière et descend de la passe d'avant à la suivante."""
    if not pts:
        return
    if not closed and trace in ('meme_sens', 'dernier'):
        for z in zs:
            if tabs:
                cut_chain(em, pts, False, [z], tabs=tabs, tab_z=tab_z, tab_shape=tab_shape)
                continue
            em.travel(*pts[0][:2])
            em.plunge(z)
            feed_along(em, pts, z)
        if trace == 'dernier' and zs:
            if tabs:
                whole = _cum(pts)[-1]
                cut_chain(em, pts[::-1], False, [zs[-1]], tab_z=tab_z, tab_shape=tab_shape,
                          tabs=sorted((whole - b, whole - a) for a, b in tabs))
                return
            for p in pts[-2::-1]:
                em.feed(p[0], p[1], zs[-1])
        return
    em.travel(*pts[0][:2])
    z_prev = z_start
    seq = pts
    for level, z in enumerate(zs):
        last = level == len(zs) - 1
        go_back = trace == 'ar' or (closed and trace == 'dernier' and last)
        if lift and ramp and closed and level > 0:
            em.travel(*seq[0][:2])
            if lift == 'surface':
                z_prev = z_start
        if not closed and trace != 'ar' and level > 0:
            seq = seq[::-1]
        if tabs and tab_z is not None and z < tab_z:
            curved = tab_shape == 'incurve'
            cuts = [a + (b - a) * i / 24 for a, b in tabs for i in range(25)] if curved else \
                [b for iv in tabs for b in iv]
            spts, sabs = _split_at(seq, cuts)
            edges = None if curved else tabs

            def zf(s, z=z):
                for a, b in tabs:
                    if a - 1e-9 <= s <= b + 1e-9:
                        if not curved or b - a <= 1e-9:
                            return tab_z
                        t = (s - a) / (b - a)
                        phi = max(0.0, min(1.0, t * 3, (1 - t) * 3))
                        return z + (tab_z - z) * (1 - math.cos(math.pi * phi)) / 2
                return z
        else:
            spts, sabs = [p[:2] for p in seq], _cum(seq)
            edges = None

            def zf(s, z=z):
                return z
            zf.flat = True
        if ramp and not closed and z < z_prev and not tabs:
            _ramp_open(em, spts, sabs, z_prev, z, ramp_angle)
        elif ramp and closed and z < z_prev:
            # descente en rampe le long du contour, en autant de tours qu'il faut pour ne pas
            # dépasser l'angle (TypeEdit : « en feuille morte »), puis un tour complet à la cote
            # pour reprendre la partie en pente
            limit = _RAMP_LIMIT.get()
            if limit > 0 and tabs:                       # les allers-retours ne passent pas sur un pontet
                limit = min([limit] + [a for a, _b in tabs])
            if 1e-3 < limit < sabs[-1] - 1e-9:           # distance maxi : en allers-retours sur le début du contour
                _ramp_open(em, spts, sabs, z_prev, z, ramp_angle, walk=False, limit=limit)
                _walk(em, spts, sabs, zf, z, edges)
                if go_back:
                    _walk_back(em, spts, sabs, zf, z, edges)
                z_prev = z
                continue
            _ramp_lap(em, spts, sabs, zf, z_prev, z, ramp_angle, edges, clean=(bool(lift) or last) and not go_back)
        else:
            em.plunge(zf(0.0))
            _walk(em, spts, sabs, zf, z, edges)
        if go_back:
            _walk_back(em, spts, sabs, zf, z, edges)
        z_prev = z


def cut_strokes(em: Emitter, rows: list, z: float) -> int:
    """`cut_chain(em, trait, False, [z])` de chaque trait [(x, y), (x, y)] des rangées `rows` (`_hatch_rows`) : les
    mêmes mouvements, écrits d'une traite (une gravure laser en a des centaines de milliers). Rend leur nombre."""
    n = 0
    if type(em) is not Emitter:
        for segs in rows:
            for c in segs:
                cut_chain(em, c, False, [z])
                n += 1
        return n
    add, safe, clear, pos = em.moves.append, em.safe, em.clear, em.pos
    down = not abs(z - clear) < 1e-12                    # (`plunge`)
    own = {'fin': True} if em.fin else {}
    for segs in rows:
        progress.check()
        n += len(segs)
        for (ax, ay), (bx, by) in segs:
            if pos is not None and pos[2] < safe:
                add(Move('rapid', pos[0], pos[1], safe))
            add(Move('rapid', ax, ay, safe))
            add(Move('rapid', ax, ay, clear))
            if down:
                add(Move('plunge', ax, ay, z))
            pos = (ax, ay, z if down else clear)
            if not math.dist(pos, (bx, by, z)) < 1e-9:   # (`feed`)
                add(Move('feed', bx, by, z, **own))
                pos = (bx, by, z)
    em.pos = pos
    return n


def _walk_back(em: 'Emitter', spts: list, sabs: list, zf, z: float, edges: list | None) -> None:
    """Le retour sur le trait, à la même cote : le même chemin à l'envers, pontets compris."""
    whole = sabs[-1]
    back = [whole - s for s in reversed(sabs)]
    turned = None if edges is None else sorted((whole - b, whole - a) for a, b in edges)
    _walk(em, spts[::-1], back, lambda s: zf(whole - s), z, turned)


def _walk(em: 'Emitter', spts: list, sabs: list, zf, z: float, edges: list | None) -> None:
    """L'outil suit la polyligne à la hauteur `zf`. Pontets droits (`edges`) : il coupe à la cote `z` jusqu'au bord du pontet,
    y monte sur place, et redescend sur place à l'autre bord. Sinon il monterait en pente depuis le sommet d'avant : sur un long
    côté, toute la longueur resterait à moitié coupée."""
    if edges is None and getattr(zf, 'flat', False):     # sans pontet : tout à la même cote
        feed_along(em, spts, zf(0.0))
        return
    for p, s in zip(spts[1:], sabs[1:]):
        h = zf(s)
        if edges and any(abs(s - a) <= 1e-9 for a, _b in edges):
            em.feed(p[0], p[1], z)
            em.feed(p[0], p[1], h)
        elif edges and any(abs(s - b) <= 1e-9 for _a, b in edges):
            em.feed(p[0], p[1], h)
            em.plunge(z)
        else:
            em.feed(p[0], p[1], h)


def has_tabs(op) -> bool:
    """Pontets demandés : un nombre, ou un écart (TypeEdit : distance entre pontets)."""
    return op.tabs > 0 or float(getattr(op, 'tab_spacing', 0.0) or 0.0) > 0 or float(getattr(op, 'tab_gap', 0.0) or 0.0) > 0


def tab_count(op, pts: list, width: float = 0.0) -> int:
    """Pontets d'un contour : le nombre demandé, au moins un tous les
    `tab_spacing` mm de contour. `tab_gap` : la distance entre ponts de TE13 ; relevé dans ses parcours, leur nombre est la longueur
    du contour sur (distance + `width`, la longueur du pont avec l'outil), arrondi, et au moins un."""
    n = max(0, int(op.tabs))
    spacing = float(getattr(op, 'tab_spacing', 0.0) or 0.0)
    if spacing > 0 and len(pts) > 1:
        n = max(n, int(_cum(pts)[-1] // spacing), 1)
    gap = float(getattr(op, 'tab_gap', 0.0) or 0.0)
    if gap > 0 and len(pts) > 1:
        n = max(n, int(_cum(pts)[-1] / (gap + width) + 0.5), 1)
    most = int(getattr(op, 'tab_max', 0) or 0)
    return min(n, most) if most > 0 else n


def dashes(pts: list, tabs: list, closed: bool = True, on_tabs: bool = False) -> list:
    """Les morceaux d'une polyligne hors de ses pontets (TypeEdit : Pointillés, des ponts sans hauteur) ; `on_tabs` : les
    morceaux sur les pontets (Nettoyer les ponts). Fermée : le dernier et le premier morceau n'en font qu'un."""
    spts, sabs = _split_at(pts, [b for iv in tabs for b in iv])
    out, cur = [], []
    for k in range(len(spts) - 1):
        mid = (sabs[k] + sabs[k + 1]) / 2
        if any(a <= mid <= b for a, b in tabs) == on_tabs:
            cur = cur or [spts[k]]
            cur.append(spts[k + 1])
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    if closed and len(out) > 1 and math.dist(out[-1][-1], out[0][0]) < 1e-9:
        out[0] = out.pop() + out[0][1:]
    return out


def cut_dashes(em: 'Emitter', pts: list, closed: bool, zs: list, tabs: list, mode: str) -> None:
    """'pointille' : à chaque passe, tout sauf les pontets, l'outil relevé entre deux morceaux (le laser éteint) ; 'nettoyer' :
    à la dernière passe, seulement les pontets laissés par un usinage précédent."""
    if mode == 'nettoyer':
        for piece in dashes(pts, tabs, closed, on_tabs=True):
            cut_chain(em, piece, False, zs[-1:])
        return
    pieces = dashes(pts, tabs, closed)
    for z in zs:
        for piece in pieces:
            cut_chain(em, piece, False, [z])


def tab_points(pts: list, tabs: list | None) -> list:
    """Le milieu (x, y) de chaque pontet, pour les retrouver sur un autre parcours du même contour."""
    if not tabs:
        return []
    from shapely.geometry import LineString
    line = LineString([p[:2] for p in pts])
    return [tuple(line.interpolate((a + b) / 2).coords[0])[:2] for a, b in tabs]


def tab_intervals(pts: list, n: int, width: float) -> list[tuple[float, float]]:
    """`n` pontets répartis sur la longueur d'un contour fermé."""
    if n <= 0:
        return []
    L = _cum(pts)[-1]
    if L <= n * width:
        return []
    return [((k + 0.5) * L / n - width / 2, (k + 0.5) * L / n + width / 2) for k in range(n)]


# --- stratégies ------------------------------------------------------------------------

def _feeds(op: Operation, tool: CamTool):
    from .model import op_feed                       # l'avance du cadre actif (ébauche ou finition)
    return (op_feed(op, tool), op.plunge or tool.plunge, op.spindle or tool.spindle)


def _gravure(doc, setup, op, tool, tp: Toolpath, em: Emitter, here) -> None:
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    raw = polylines(geoms, setup.tolerance)
    chains = _drawn_open(doc, op, order_chains(raw, here), raw, max(10 * setup.tolerance, 0.01))
    chains = apply_starts(chains, start_marks(doc, op, setup.tolerance), max(10 * setup.tolerance, 0.01))[0]
    zs = op_levels(op, tool)
    tabbed = has_tabs(op)
    mode = getattr(op, 'tab_mode', 'pont')
    tab_z = -(abs(op.depth) - op.tab_height) if tabbed else None
    for pts, closed in chains:
        tabs = tab_intervals(pts, tab_count(op, pts, op.tab_width + tool.diameter), op.tab_width + tool.diameter) if tabbed else None
        if tabbed and mode != 'pont' and tabs:
            cut_dashes(em, pts, closed, zs, tabs, mode)
        elif not (tabbed and mode == 'nettoyer'):
            connected = bool(getattr(op, 'link_passes', False))
            cut_chain(em, pts, closed, zs, ramp=op.ramp or connected, ramp_angle=ramp_angle_of(op),
                      trace=getattr(op, 'trace_mode', 'simple'), tabs=tabs if mode == 'pont' else None,
                      tab_z=tab_z, tab_shape=getattr(op, 'tab_shape', 'droit'), lift='passe' if op.ramp and not connected else '')
    if not chains:
        tp.warnings.append('aucun trait à graver pour cette opération')


def knife_corners(pts: list, closed: bool, min_angle: float) -> list[int]:
    """Indices des sommets où la direction tourne de plus de `min_angle`°."""
    n = len(pts)
    out = []
    rng = range(n - 1) if closed else range(1, n - 1)
    for i in rng:
        a = pts[i - 1] if i > 0 else pts[-2]
        b, c = pts[i], pts[i + 1]
        d1 = (b[0] - a[0], b[1] - a[1])
        d2 = (c[0] - b[0], c[1] - b[1])
        n1, n2 = math.hypot(*d1), math.hypot(*d2)
        if n1 < 1e-9 or n2 < 1e-9:
            continue
        cosv = max(-1.0, min(1.0, (d1[0] * d2[0] + d1[1] * d2[1]) / (n1 * n2)))
        if math.degrees(math.acos(cosv)) > min_angle:
            out.append(i)
    return out


def _loop_line(loop: list):
    """Le trajet d'une boucle d'angle (`corner_loops`) avec ses deux prolongements, à un centième près du sommet, qui
    est sur le tracé : contrôlée sans eux, la boucle passait à travers une pièce mince et tournait derrière (25/12)."""
    from shapely.geometry import LineString

    def off(a, b):
        L = math.dist(a, b)
        k = min(0.01, L / 2) / L if L > 0 else 0.0
        return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k
    return LineString([off(loop[0], loop[1]), *loop[1:-1], off(loop[-1], loop[-2])])


def corner_loops(pts: list, closed: bool, min_angle: float, max_angle: float = 165.0, length: float = 5.5,
                 radius: float = 2.5, min_side: float = 0.1, accept=None, steps: int = 16,
                 turn_sign: int = 0) -> tuple[list, int]:
    """Boucles aux angles vifs (couteau flottant TypeEdit) : à chaque angle
    tournant de `min_angle` à `max_angle`°, entre deux côtés d'au moins
    `min_side`, l'outil dépasse le sommet de `length`, fait une boucle
    tangente du côté extérieur du virage et revient sur le côté suivant,
    prolongé en arrière de `length` — la lame a pivoté hors de la matière.
    `accept(boucle)` peut refuser une boucle (matière, dessin touché) : elle
    est alors réduite de moitié, deux fois, puis omise. `turn_sign` : virages
    à gauche (1) ou à droite (-1) seulement — angles orientés (découpe : les
    angles extérieurs de la pièce). Rend la polyligne et le nombre de boucles."""
    pts = [tuple(p[:2]) for p in pts]
    if closed and len(pts) > 1 and math.dist(pts[0], pts[-1]) > 1e-9:
        pts = pts + [pts[0]]
    clean = [pts[0]] if pts else []
    for p in pts[1:]:
        if math.dist(p, clean[-1]) > 1e-9:
            clean.append(p)
    pts = clean
    if len(pts) < 3:
        return pts, 0

    def unit(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy) or 1.0
        return dx / L, dy / L
    n = len(pts)
    idx = range(1, n - 1) if not closed else range(1, n)        # fermé : le sommet de départ (= dernier) aussi
    loops = {}
    for i in idx:
        a, b = pts[i - 1], pts[i]
        c = pts[i + 1] if i + 1 < n else pts[1]
        if math.dist(a, b) < min_side or math.dist(b, c) < min_side:
            continue
        u, v = unit(a, b), unit(b, c)
        cross = u[0] * v[1] - u[1] * v[0]
        turn = abs(math.degrees(math.atan2(cross, u[0] * v[0] + u[1] * v[1])))
        if not min_angle < turn < max_angle or (turn_sign and cross * turn_sign <= 0):
            continue
        for f in (1.0, 0.5, 0.25):
            e, k = length * f, 1.5 * radius * f
            A = (b[0] + u[0] * e, b[1] + u[1] * e)
            B = (b[0] - v[0] * e, b[1] - v[1] * e)
            c1 = (A[0] + u[0] * k, A[1] + u[1] * k)
            c2 = (B[0] - v[0] * k, B[1] - v[1] * k)
            loop = [b, A]
            for j in range(1, steps):
                t = j / steps
                s = 1 - t
                loop.append((s ** 3 * A[0] + 3 * s * s * t * c1[0] + 3 * s * t * t * c2[0] + t ** 3 * B[0],
                             s ** 3 * A[1] + 3 * s * s * t * c1[1] + 3 * s * t * t * c2[1] + t ** 3 * B[1]))
            loop += [B, b]
            if accept is None or accept(loop):
                loops[i] = loop
                break
    out = []
    for i, p in enumerate(pts):
        out.append(p)
        if i in loops:
            out += loops[i][1:]
    return out, len(loops)


def drag_knife_path(pts: list, closed: bool, offset: float, min_angle: float, steps_deg: float = 10.0) -> list:
    """Couteau flottant : la lame traîne à `offset` derrière l'axe. L'axe
    passe donc à `offset` en avant de la lame sur chaque segment ; à chaque
    angle vif il pivote autour du sommet (arc de rayon `offset`) pour que la
    lame s'oriente sans couper de travers."""
    if offset <= 0 or len(pts) < 2:
        return list(pts)
    pts = [tuple(p[:2]) for p in pts]
    if closed and math.dist(pts[0], pts[-1]) > 1e-9:
        pts = pts + [pts[0]]
    out = []

    def unit(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy) or 1.0
        return dx / L, dy / L
    segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1) if math.dist(pts[i], pts[i + 1]) > 1e-9]
    for k, (a, b) in enumerate(segs):
        u = unit(a, b)
        start = (a[0] + u[0] * offset, a[1] + u[1] * offset)
        end = (b[0] + u[0] * offset, b[1] + u[1] * offset)
        if not out:
            out.append(a)                                   # la lame entre au départ, l'axe la suit
        if math.dist(out[-1], start) > 1e-9:
            out.append(start)
        out.append(end)
        nxt = segs[k + 1] if k + 1 < len(segs) else (segs[0] if closed else None)
        if nxt is None:
            continue
        v = unit(*nxt)
        turn = math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]))
        if abs(turn) > min_angle:
            a0 = math.atan2(u[1], u[0])
            n = max(1, int(abs(turn) / steps_deg))
            for j in range(1, n + 1):
                t = a0 + math.radians(turn) * j / n
                out.append((b[0] + offset * math.cos(t), b[1] + offset * math.sin(t)))
    return out


def _edge_chamfer(doc, setup, op, tool, tp, em, here) -> None:
    """Chanfrein des bords (TypeEdit : gamme chanfrein) : la pointe de l'outil
    conique longe le bord (décalée de sa demi-troncature, du côté choisi),
    assez bas pour que le cône entame le dessus de la largeur voulue :
    profondeur = largeur / tan(demi-angle). Trous compris (côté intérieur)."""
    if tool.kind != 'conique' or not 0 < tool.angle < 180:
        tp.warnings.append('chanfrein : choisir un outil conique')
        return
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    tol = setup.tolerance
    reg = region(geoms, tol)
    if reg.is_empty:
        tp.warnings.append('chanfrein : aucun contour fermé')
        return
    width = max(0.0, getattr(op, 'chamfer_width', 0.3) or 0.3)
    tan_h = math.tan(math.radians(tool.angle) / 2)
    depth = width / tan_h
    if tool.tip / 2 + depth * tan_h > tool.body_diameter() / 2 + 1e-9:
        tp.warnings.append(f'chanfrein : largeur {width:g} mm trop grande pour l\'outil')
        return
    rt = tool.tip / 2
    side = op.side if op.side in ('exterieur', 'interieur') else 'exterieur'
    g = buffer_checked(reg, rt if side == 'exterieur' else -rt, _quad_segs(max(rt, tol), tol)) if rt > 0 else reg
    if g.is_empty:
        tp.warnings.append("chanfrein : forme trop petite pour la pointe de l'outil")
        return
    if rt > 0:
        tell_narrow(tp, reg, g, rt if side == 'exterieur' else -rt, _quad_segs(max(rt, tol), tol), 'chanfrein',
                    "où la pointe de l'outil n'entre pas")
    region_right = op.climb if side == 'exterieur' else not op.climb
    order = holes_first(g, region_right, here)
    for pts, closed in order:
        cut_chain(em, pts, closed, [-depth], ramp=op.ramp, ramp_angle=ramp_angle_of(op))
    tp.warnings.append(f'chanfrein : {width:g} mm à 45° de la face — pointe à {depth:.3f} mm'
                       if abs(tool.angle - 90) < 1e-6 else f'chanfrein : {width:g} mm — pointe à {depth:.3f} mm')


def _vinyl(doc, setup, op, tool, tp, em, here) -> None:
    """Découpe au couteau (TypeEdit : Vinyle) : tracé (le couteau suit le
    contour), asservi (il remonte et se réoriente aux angles vifs), flottant
    (l'axe compense le déport de la lame et pivote aux angles)."""
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    raw = polylines(geoms, setup.tolerance)
    chains = _drawn_open(doc, op, order_chains(raw, here), raw, max(10 * setup.tolerance, 0.01))
    chains = apply_starts(chains, start_marks(doc, op, setup.tolerance), max(10 * setup.tolerance, 0.01))[0]
    if not chains:
        tp.warnings.append('couteau : aucun trait à découper')
        return
    if tool.kind != 'couteau':
        tp.warnings.append('couteau : choisir un outil de type Couteau (déport de la lame = pointe)')
    zs = [op_levels(op, tool)[-1]]                          # une seule passe, à la profondeur
    mode = getattr(op, 'knife_mode', 'flottant')
    amin = float(getattr(op, 'knife_angle', 30.0) or 30.0)
    amax = float(getattr(op, 'knife_angle_max', 165.0) or 180.0)
    accept = None
    if mode == 'boucles' and getattr(op, 'loop_check', True):
        import shapely
        from shapely.geometry import LineString
        reg = region(geoms, setup.tolerance)
        lines = shapely.STRtree([LineString(p) for p, _c in chains if len(p) > 1])
        matter = reg.buffer(-1e-6)
        shapely.prepare(matter)

        def accept(loop):                                   # ni dans la matière, ni sur le dessin
            body = _loop_line(loop)
            return not matter.intersects(body) and not len(lines.query(body, predicate='intersects'))
    nloops = 0
    for pts, closed in chains:
        if mode == 'boucles':
            path, k = corner_loops(pts, closed, amin, amax, float(getattr(op, 'loop_length', 5.5) or 0.0),
                                   float(getattr(op, 'loop_radius', 2.5) or 0.0),
                                   float(getattr(op, 'loop_min_side', 0.1) or 0.0), accept)
            nloops += k
            cut_chain(em, drag_knife_path(path, False, tool.tip, amin), False, zs, trace='meme_sens')
        elif mode == 'flottant':
            cut_chain(em, drag_knife_path(pts, closed, tool.tip, amin), False, zs, trace='meme_sens')
        elif mode == 'asservi':
            ring = list(pts) + ([pts[0]] if closed and math.dist(pts[0], pts[-1]) > 1e-9 else [])
            cuts = [i for i in knife_corners(ring, closed, amin) if i not in knife_corners(ring, closed, amax)]
            bounds = [0] + [i for i in cuts if i > 0] + [len(ring) - 1]
            for i0, i1 in zip(bounds, bounds[1:]):
                if i1 > i0:
                    em.retract()
                    cut_chain(em, ring[i0:i1 + 1], False, zs, trace='meme_sens')
        else:
            cut_chain(em, pts, closed, zs)
    if mode == 'boucles':
        tp.warnings.append(f'couteau : {nloops} boucle(s) aux angles')


def _passes(op) -> int:
    try:
        return max(1, min(100, int(getattr(op, 'laser_passes', 1) or 1)))
    except (TypeError, ValueError):
        return 1


def pass_step(op) -> float:
    """Descente à chaque passage laser (mm, `laser_step`) ; 0 : tous les passages au même Z, comme avant."""
    try:
        v = float(getattr(op, 'laser_step', 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) and v > 0 else 0.0


def pass_z(op, k: int) -> float:
    """Z du passage `k` (0 : le premier) : −k × la descente, comme TauDrive (`Recipe.depth_of`) ; 0 sans
    descente."""
    step = pass_step(op)
    return -step * k if step and k else 0.0


def marks_passes(op) -> bool:
    """Les passages sont-ils marqués dans le parcours (`mark_pass`) ? Oui s'il y en a plusieurs et que l'opération
    demande un programme par passage (`pass_files`) ou descend à chacun (`laser_step`)."""
    return _passes(op) > 1 and (bool(getattr(op, 'pass_files', False)) or pass_step(op) > 0)


def mark_pass(em, start: int, k: int) -> None:
    """Le premier mouvement du passage `k` (rang `start` de `em.moves`, un rapide) porte `passe = k` : le post laser
    en fait un programme par passage, au Z de ses avances. Attribut de ce seul mouvement, pas un champ de `Move` (la
    mémoire des grands parcours) ; gardé par l'oscillation (rapides inchangés), la multicopie et la session."""
    if start < len(em.moves):
        em.moves[start].passe = k


def pass_marks(moves) -> list:
    """[[rang, k]] des mouvements qui commencent un passage laser (`mark_pass`)."""
    return [[i, int(m.passe)] for i, m in enumerate(moves) if getattr(m, 'passe', None) is not None]


def thicken(chains: list, width: float, step: float) -> list:
    """Trait élargi par passages parallèles (TauDrive) : chaque tracé est
    doublé de part et d'autre, à `step` puis 2 × `step`… jusqu'à la demi-
    épaisseur ; ce qui passe à moins d'un pas d'un passage déjà gardé est
    retiré (deux tracés voisins ne reçoivent pas deux fois l'énergie, ce
    qui brûlerait la matière). Rend [(points, fermé)]."""
    from shapely.geometry import LineString, MultiLineString, Polygon
    from shapely.ops import linemerge, unary_union
    count = int(width / step / 2 + 1e-9) if width > 0 and step > 0 else 0
    if count <= 0:
        return list(chains)
    out = list(chains)
    kept = [LineString(pts) for pts, _c in chains if len(pts) >= 2]
    zone = unary_union(kept).buffer(step * 0.9, quad_segs=4) if kept else None
    crossed = {i: linemerge(unary_union(LineString(pts))) for i, (pts, closed) in enumerate(chains)
               if closed and len(pts) >= 4 and not Polygon(pts).is_valid}
    for k in range(1, count + 1):
        added = []
        for i, (pts, closed) in enumerate(chains):
            if len(pts) < 2:
                continue
            offsets = []
            if i in crossed:                             # il se croise : ses deux côtés d'un coup, par le bord du trait
                g = crossed[i].buffer(k * step, join_style='mitre', mitre_limit=4.0)     # élargi (un
                for poly in getattr(g, 'geoms', [g]):    # polygone croisé perdrait une boucle)
                    offsets += [LineString(r.coords) for r in [poly.exterior, *poly.interiors]]
            for sign in () if i in crossed else (1, -1):
                try:
                    if closed and len(pts) >= 4:             # contour fermé : anneaux décalés, fermés
                        g = Polygon(pts).buffer(sign * k * step, join_style='mitre', mitre_limit=4.0)
                        for poly in getattr(g, 'geoms', [g]):
                            if not poly.is_empty:
                                offsets += [LineString(r.coords) for r in [poly.exterior, *poly.interiors]]
                    else:
                        offsets.append(LineString(pts).offset_curve(sign * k * step, join_style='mitre',
                                                                    mitre_limit=4.0))
                except Exception:                        # tracé dégénéré
                    continue
            for off in offsets:
                piece = off if zone is None or not off.intersects(zone) else off.difference(zone)
                for g in getattr(piece, 'geoms', [piece]):
                    if g.geom_type == 'LineString' and not g.is_empty and g.length > step:
                        added.append(g)
        for g in added:
            c = list(g.coords)
            out.append((c, math.dist(c[0], c[-1]) < 1e-9))
        if added:
            zone = unary_union([zone, MultiLineString(added).buffer(step * 0.9, quad_segs=4)]) if zone is not None \
                else MultiLineString(added).buffer(step * 0.9, quad_segs=4)
    return out


def _laser(doc, setup, op, tool, tp, em, here) -> None:
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    raw = polylines(geoms, setup.tolerance)
    width = getattr(op, 'line_width', 0.0) or 0.0
    if width > 0:
        step = getattr(op, 'line_step', 0.0) or 0.8 * (tool.diameter or 0.05)
        raw = thicken(raw, width, step)
    chains = _drawn_open(doc, op, order_chains(raw, here), raw, max(10 * setup.tolerance, 0.01))
    chains = apply_starts(chains, start_marks(doc, op, setup.tolerance), max(10 * setup.tolerance, 0.01))[0]
    marks = marks_passes(op)
    for k in range(_passes(op)):                         # chaque passage repart du début du trait, à son Z
        start, z = len(em.moves), pass_z(op, k)
        for pts, closed in chains:
            cut_chain(em, pts, closed, [z])
        if marks:
            mark_pass(em, start, k)


def cut_radius(op: Operation, tool: CamTool) -> float:
    """Rayon de l'outil pour décaler un détourage ou une poche : outil conique
    (ou boule) — rayon du cône au niveau de la matière quand la pointe est au
    fond (contour respecté en surface, par défaut), ou rayon de la pointe
    (contour respecté au fond) ; fraise droite : son rayon."""
    if getattr(op, 'contour_ref', 'surface') == 'fond' and tool.kind in ('conique', 'boule'):
        return tool.radius_at(1e-9) if tool.kind == 'conique' else 0.0
    return tool.radius_at(abs(op.depth)) if op.depth else tool.diameter / 2


def _contour(doc, setup, op, tool, tp, em, here, zs=None) -> None:
    if op.side == 'sur':
        _gravure(doc, setup, op, tool, tp, em, here)
        return
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    tol = setup.tolerance
    reg = region(geoms, tol)
    if reg.is_empty:
        tp.warnings.append('détourage : aucun contour fermé')
        return
    open_n = sum(1 for _p, closed in polylines(geoms, tol) if not closed)
    if open_n:
        tp.warnings.append(f'détourage : {open_n} contour(s) ouvert(s) ignoré(s)')
    r = cut_radius(op, tool) + op.stock + float(getattr(op, 'offset_add', 0.0) or 0.0)
    d = r if op.side == 'exterieur' else -r
    ext = op.side == 'exterieur'
    qs = _quad_segs(max(abs(r), tol), tol)
    ra = max(0.0, float(getattr(op, 'corner_round', 0.0) or 0.0))
    loops = bool(getattr(op, 'corner_loops', False)) and op.kind in ('contour', 'laser_decoupe') \
        and not getattr(op, 'common_line', False)
    if ra > 0:                                           # angles de la pièce arrondis en plus de l'outil
        base = round_corners(tp, reg, ra, ext, qs, tol)
        path_geom = drop_splinters(base.buffer(d, quad_segs=qs), base, d, qs)
    elif loops:                                          # angles vifs : décalage à onglet, boucles ensuite
        path_geom = drop_splinters(reg.buffer(d, join_style=2, mitre_limit=5.0), reg, d, qs)
    else:
        path_geom = drop_splinters(reg.buffer(d, quad_segs=qs), reg, d, qs)
    if path_geom.is_empty:
        tp.warnings.append('détourage intérieur : outil trop gros pour la forme')
        return
    # avalant (broche horaire) : matière à droite de l'avance
    region_right = op.climb if op.side == 'exterieur' else not op.climb
    rings = [(pts, True) for pts in rings_of(path_geom, region_right)]
    piece = base if ra > 0 else reg                      # ce que la finition longe : la pièce aux angles arrondis, au
    r_fin = cut_radius(op, tool) + float(getattr(op, 'offset_add', 0.0) or 0.0)      # décalage demandé (25/12)
    if not getattr(op, 'common_line', False):
        told = check_contours(op, reg, path_geom, tp)
        if told != 'nombre' and not getattr(op, 'trochoidal', False) and r_fin > 0:
            d_fin = r_fin if ext else -r_fin             # là où pas même la finition n'entre
            tell_narrow(tp, piece, path_geom if d_fin == d and not loops else buffer_checked(piece, d_fin, qs), d_fin,
                        qs, 'détourage', told=told)
    order = holes_first(path_geom, region_right, here, getattr(op, 'small_first', False),
                        getattr(op, 'small_first_by', 'aire'), rank=drawing_rank(geoms, tol, abs(r)),
                        all_holes=getattr(op, 'holes_order', 'element') == 'tous')
    starts = start_marks(doc, op, tol)
    near = 3.0 * (abs(r) + ra) + 10 * tol                # le dessin est à un rayon de là, plus dans un angle rentrant
    order, fixed = apply_starts(order, starts, near, abs(r))
    if loops:
        order = _with_corner_loops(op, order, reg, abs(r), ext, region_right, tp)
    if zs is None:
        zs = op_levels(op, tool)
    lead = (getattr(op, 'lead_in', 0.0) or 0.0, getattr(op, 'lead_out', 0.0) or 0.0)
    own_leads = lead_marks(doc, op)                      # réglées contour par contour
    mine = marked_leads([p for p, _c in order], own_leads, near) if own_leads else {}
    leads_of = [mine.get(k, lead) for k in range(len(order))]
    pierce = max(0.0, float(getattr(op, 'lead_pierce', 0.0) or 0.0))
    lead_how = {'mode': getattr(op, 'lead_mode', 'arc'), 'angle_in': getattr(op, 'lead_angle', 45.0),
                'angle_out': getattr(op, 'lead_out_angle', 45.0), 'pierce': pierce,
                'transition': max(0.0, float(getattr(op, 'lead_transition', 0.0) or 0.0))}
    uncut = max(0.0, float(getattr(op, 'leave_uncut', 0.0) or 0.0))
    if getattr(op, 'common_line', False) and (not ext or uncut > 0 or any(a > 0 or b > 0 for a, b in leads_of)):
        check_contours(op, reg, path_geom, tp)           # ligne commune pas suivie : contours manquants dits
        if ext:
            tp.warnings.append('découpe sur ligne commune : sans effet avec une entrée ou une sortie tangente, ou de '
                               'la matière restante')
    if uncut > 0:
        if any(a > 0 or b > 0 for a, b in leads_of):
            tp.warnings.append('matière restante : sortie tangente ignorée')
        if has_tabs(op):
            tp.warnings.append('matière restante : pontets ignorés')
        n_short = 0
        for (pts, _closed), (entry, _out) in zip(order, leads_of):
            if entry > 0:
                chain = with_leads(pts, path_geom, op.side == 'exterieur', entry, 0.0, keep_start=pts[0] in fixed, **lead_how)
                pierce_check([chain], reg, (entry, 0.0), pierce, tp)
                short = cut_short(chain, uncut)
            else:
                short = cut_short(pts, uncut)
            if len(short) < 2:
                n_short += 1
                continue
            cut_chain(em, short, False, zs, trace='meme_sens')
        if n_short:
            tp.warnings.append(f'matière restante : {n_short} contour(s) trop court(s), non usiné(s)')
        return
    # pontets posés à la main sur les formes (extra['tabs_xy']) : à leur place, des deux côtés
    manual = [tuple(p[:2]) for it in source_items(doc, op) for p in (getattr(it, 'extra', {}) or {}).get('tabs_xy', [])]
    tab_z = -(abs(op.depth) - op.tab_height) if has_tabs(op) or manual else None
    wtab = op.tab_width + tool.diameter
    tab_shape = getattr(op, 'tab_shape', 'droit')

    # le laser n'a pas de hauteur à laisser : ses pontets sont des micro-attaches
    tab_mode = 'pointille' if op.kind == 'laser_decoupe' else getattr(op, 'tab_mode', 'pont')
    gaps = tab_z is not None and tab_mode != 'pont'

    def cut_gaps(pts, closed, levels, tabs, **kw):
        """Un contour dont les pontets ne sont pas des hauteurs laissées."""
        if tabs:
            cut_dashes(em, pts, closed, levels, tabs, tab_mode)
        elif tab_mode == 'pointille':                    # trop court pour porter un pontet
            cut_chain(em, pts, closed, levels, **kw)

    def ring_tabs(pts):
        if tab_z is None:
            return None
        return manual_tab_intervals(pts, manual, wtab, abs(r) + wtab) if manual else tab_intervals(pts, tab_count(op, pts, wtab), wtab)

    # la finition passe ailleurs et part d'un autre point : ses pontets se calent sur ceux de l'ébauche, sinon rien ne
    # tient plus la pièce (le mur laissé par l'ébauche est détaché là où la finition le coupe)
    finish_near = 2 * (abs(op.stock) + abs(float(getattr(op, 'offset_add', 0.0) or 0.0))) + wtab
    if op.kind in ('laser_decoupe', 'contour') and any(a > 0 or b > 0 for a, b in leads_of):
        # entrée et sortie tangentes dans la chute : dehors pour un détourage
        # extérieur, dedans pour un intérieur (fraisage : sans rampe)
        marks = []
        if manual:                                       # pontet posé à la main sur le départ : le départ s'écarte
            order = [(lead_seam(pts, path_geom, op.side == 'exterieur', lead_how, manual, wtab, abs(r) + wtab, fixed,
                                any(ld)), closed) for (pts, closed), ld in zip(order, leads_of)]
        chains = [with_leads(pts, path_geom, op.side == 'exterieur', *ld, keep_start=pts[0] in fixed or not any(ld), **lead_how)
                  for (pts, _closed), ld in zip(order, leads_of)]
        pierce_check(chains, reg, leads_of, pierce, tp)
        for ((pts, _closed), chain), ld in zip(zip(order, chains), leads_of):
            if tab_z is not None and not manual and any(ld) and pts[0] not in fixed:
                # l'entrée a déplacé le départ (milieu du plus long côté) : pontets répartis depuis lui,
                # aucun à cheval sur lui (09/12 : celui qui y tombait était enlevé à la fin du tour)
                pts = with_leads(pts, path_geom, op.side == 'exterieur', 0.0, 0.0, **lead_how)
            mine = tab_points(pts, ring_tabs(pts))
            marks += mine
            tabs = manual_tab_intervals(chain, mine, wtab, 1e-3) if mine else None
            if gaps:
                cut_gaps(chain, False, zs or [0.0], tabs)
                continue
            for z in (zs or [0.0]):                      # chaque passage repart de l'entrée
                cut_chain(em, chain, False, [z], tabs=tabs, tab_z=tab_z, tab_shape=tab_shape)
        if op.kind == 'laser_decoupe' or not (op.finish and op.stock > 0):
            return
        em.fin = True                                    # la passe de finition : à l'avance de finition
        fin = buffer_checked(piece, r_fin if op.side == 'exterieur' else -r_fin, _quad_segs(max(r_fin, tol), tol))
        rings, fixed = apply_starts([(p, True) for p in rings_of(fin, region_right, exteriors=keep_exteriors(op, reg))], starts, near,
                                    abs(r_fin))
        if len(zs) > 1 and not gaps:
            tell_shut(tp, op, tool, em.moves, [p for p, _c in rings])
        mine = marked_leads([p for p, _c in rings], own_leads, near) if own_leads else {}
        for k, (pts, _closed) in enumerate(rings):
            ld = mine.get(k, lead)                       # (jamais un départ dans un pontet de l'ébauche)
            pts = lead_seam(pts, fin, op.side == 'exterieur', lead_how, marks, wtab, finish_near, fixed, any(ld))
            chain = with_leads(pts, fin, op.side == 'exterieur', *ld, keep_start=pts[0] in fixed or not any(ld), **lead_how)
            tabs = manual_tab_intervals(chain, marks, wtab, finish_near) if marks else None
            if gaps:
                cut_gaps(chain, False, [zs[-1]], tabs)
            else:
                cut_chain(em, chain, False, [zs[-1]], tabs=tabs, tab_z=tab_z, tab_shape=tab_shape)
        em.fin = False
        return
    if cycle_faithful(op, tool, 'contour'):
        tp.cycles = shape_cycles(doc, op, 'contour', abs(op.depth), op.step_down or tool.step_down, 0,
                                 tool.diameter)
    if getattr(op, 'common_line', False) and op.side == 'exterieur':
        lost: list = []
        chains, shared = common_line_chains(piece, d, region_right, tol, here, cut_radius(op, tool), lost)
        if shared > 0:
            tp.warnings.append(f'découpe sur ligne commune : {shared:.1f} mm de bords partagés coupés une fois')
        if lost:
            tp.warnings.append(f'découpe sur ligne commune : pièces plus proches que le diamètre de l\'outil — '
                               f'{sum(lost):.1f} mm de bords non coupés entre elles')
        if op.finish and op.stock > 0 and op.kind == 'contour':
            tp.warnings.append(f'découpe sur ligne commune : pas de passe de finition — la surépaisseur de '
                               f'{op.stock:g} mm reste sur les pièces')
        for pts, closed in chains:
            tabs = ring_tabs(pts)                        # un morceau ouvert aussi : la pièce y tient encore
            if gaps:                                     # micro-attaches du laser, pointillés, ponts à nettoyer
                cut_gaps(pts, closed, zs, tabs, ramp=op.ramp, ramp_angle=ramp_angle_of(op))
                continue
            cut_chain(em, pts, closed, zs, ramp=op.ramp, tabs=tabs, tab_z=tab_z, ramp_angle=ramp_angle_of(op),
                      tab_shape=getattr(op, 'tab_shape', 'droit'))
        return
    marks = []
    if getattr(op, 'trochoidal', False):
        _trochoidal_contour(op, tool, tp, em, piece, r, region_right, here, zs, tol, tab_z)
    elif getattr(op, 'chain_cut', False) and op.side == 'exterieur' and tab_z is None:
        _chain_cut(em, order, reg, abs(r), zs, tp)
    else:
        if manual:                                       # pontet posé à la main sur le départ : le départ s'écarte
            order = [(pts if pts[0] in fixed else seam_off_tabs(pts, manual, wtab, abs(r) + wtab), closed)
                     for pts, closed in order]
        plan = [(pts, ring_tabs(pts)) for pts, closed in order]
        marks = [m for pts, tabs in plan for m in tab_points(pts, tabs)]
        connected = bool(getattr(op, 'link_passes', False))
        ramp = op.ramp or connected                      # passes connectées : descente en rampe
        lift = 'surface' if ramp and not connected else ''
        if gaps:
            for pts, tabs in plan:
                cut_gaps(pts, True, zs, tabs, ramp=ramp, ramp_angle=ramp_angle_of(op))
        elif getattr(op, 'pass_order', 'poche') == 'global' and len(zs) > 1 and len(plan) > 1:
            for zi, z in enumerate(zs):                  # chaque profondeur sur tous les contours
                for pts, tabs in plan:
                    cut_chain(em, pts, True, [z], ramp=ramp, tabs=tabs, tab_z=tab_z, ramp_angle=ramp_angle_of(op),
                              tab_shape=getattr(op, 'tab_shape', 'droit'), z_start=zs[zi - 1] if zi and not lift else 0.0)
        else:
            for pts, tabs in plan:
                cut_chain(em, pts, True, zs, ramp=ramp, tabs=tabs, tab_z=tab_z, ramp_angle=ramp_angle_of(op),
                          tab_shape=getattr(op, 'tab_shape', 'droit'), lift=lift)
    if op.finish and op.stock > 0:
        em.fin = True                                    # la passe de finition : à l'avance de finition
        fin = buffer_checked(piece, r_fin if op.side == 'exterieur' else -r_fin, _quad_segs(max(r_fin, tol), tol))
        rings = rings_of(fin, region_right, exteriors=keep_exteriors(op, reg))
        if len(zs) > 1 and not gaps:
            tell_shut(tp, op, tool, em.moves, rings)
        for pts, closed in apply_starts(order_chains([(p, True) for p in rings], em.pos), starts, near, abs(r))[0]:
            pts = seam_off_tabs(pts, marks, wtab, finish_near)       # jamais un départ dans un pontet de l'ébauche
            tabs = manual_tab_intervals(pts, marks, wtab, finish_near) if marks else None
            if gaps:
                cut_gaps(pts, True, [zs[-1]], tabs, ramp=op.ramp, ramp_angle=ramp_angle_of(op))
            else:
                cut_chain(em, pts, True, [zs[-1]], ramp=op.ramp, ramp_angle=ramp_angle_of(op), tab_z=tab_z, tab_shape=tab_shape,
                          tabs=tabs)
        em.fin = False


def trochoid(pts: list, radius: float, step: float, ccw: bool = True, tol: float = 0.01) -> list:
    """Parcours trochoïdal le long de la polyligne fermée `pts` : le centre
    suit le trait en avançant de `step` par boucle de rayon `radius`
    (anti-horaire si `ccw`). Le pas est ajusté pour un nombre entier de
    boucles : le parcours revient à son départ."""
    L = sum(math.dist(pts[i][:2], pts[i + 1][:2]) for i in range(len(pts) - 1))
    if L <= 1e-9 or radius <= 1e-9 or step <= 1e-9:
        return [tuple(p[:2]) for p in pts]
    loops = max(1, math.ceil(L / step))
    step = L / loops
    per = max(12, math.ceil(2 * math.pi / (2 * math.acos(max(-1.0, 1 - tol / radius)))))
    n = loops * per
    cum = [0.0]
    for i in range(len(pts) - 1):
        cum.append(cum[-1] + math.dist(pts[i][:2], pts[i + 1][:2]))
    sg = 1.0 if ccw else -1.0
    out, j = [], 0
    for k in range(n + 1):
        s = L * k / n
        while j < len(cum) - 2 and cum[j + 1] < s:
            j += 1
        seg = cum[j + 1] - cum[j]
        t = (s - cum[j]) / seg if seg > 1e-12 else 0.0
        a, b = pts[j], pts[j + 1]
        cx, cy = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        th = sg * 2 * math.pi * k / per
        out.append((cx + radius * math.cos(th), cy + radius * math.sin(th)))
    return out


def _trochoidal_contour(op, tool, tp, em, reg, r, region_right, here, zs, tol, tab_z) -> None:
    """Détourage trochoïdal : le centre des boucles suit le décalage à
    r + rayon de boucle, l'outil frôle le contour à chaque boucle — la
    rainure fait `troch_width` de large."""
    D = tool.diameter
    width = op.troch_width if op.troch_width > 0 else 1.5 * D
    rl = (width - D) / 2
    if rl <= tol:
        tp.warnings.append('détourage trochoïdal : rainure pas plus large que l\'outil — détourage simple')
        rl = 0.0
    step = op.troch_step if op.troch_step > 0 else 0.1 * D
    if tab_z is not None:
        tp.warnings.append('détourage trochoïdal : pontets ignorés')
    dd = abs(r) + rl
    qs_c = _quad_segs(max(dd, tol), tol)
    geom_c = drop_splinters(reg.buffer(dd if op.side == 'exterieur' else -dd, quad_segs=qs_c), reg, dd if op.side == 'exterieur' else -dd, qs_c)
    if geom_c.is_empty:
        tp.warnings.append('détourage trochoïdal : rainure trop large pour la forme')
        return
    tell_narrow(tp, reg, geom_c, dd if op.side == 'exterieur' else -dd, qs_c, 'détourage trochoïdal',
                f'où la rainure de {width:g} mm n\'entre pas')
    rings = [(p, True) for p in rings_of(geom_c, region_right)]
    for pts, _closed in order_chains(rings, here):
        # boucles dans le sens de l'avalant : anti-horaire en avalant (broche horaire)
        cut_chain(em, trochoid(pts, rl, step, ccw=op.climb, tol=tol) if rl > 0 else pts, True, zs)


def _marks_around(ring, marks: list, near: float) -> list:
    """Les repères qui peuvent être à moins de `near` de la ligne `ring`, d'après son encombrement, dans l'ordre."""
    if len(marks) < 16:
        return marks
    import numpy as np
    xy = np.array([m[:2] for m in marks], dtype=float)
    x0, y0, x1, y1 = ring.bounds
    pad = near + 1e-6
    far = (xy[:, 0] < x0 - pad) | (xy[:, 0] > x1 + pad) | (xy[:, 1] < y0 - pad) | (xy[:, 1] > y1 + pad)
    return [marks[k] for k in np.flatnonzero(~far).tolist()]


def manual_tab_intervals(pts: list, marks: list, width: float, near: float) -> list | None:
    """Pontets posés à la main : pour chaque repère (x, y) à moins de `near`
    du contour fermé `pts`, l'intervalle d'abscisse de largeur `width`
    centré sur son point le plus proche. None : aucun repère pour ce contour."""
    from shapely.geometry import LineString, Point
    ring = LineString([p[:2] for p in pts])
    L = ring.length
    out = []
    for m in _marks_around(ring, marks, near):
        P = Point(m)
        if ring.distance(P) > near:
            continue
        s = ring.project(P)
        a, b = max(0.0, s - width / 2), min(L, s + width / 2)
        if b - a > 1e-9:
            out.append((a, b))
    return sorted(out) or None


def seam_off_tabs(pts: list, marks: list, width: float, near: float) -> list:
    """Anneau fermé dont le départ tombe dans un pontet repéré (`marks`, comme `manual_tab_intervals`) : le même
    anneau, parti du milieu du plus grand écart entre deux pontets ; sinon l'anneau tel quel. Un pontet à cheval sur
    le départ est coupé : son intervalle s'arrête au bout de l'anneau, et l'outil, qui finit son tour à la cote de
    coupe, l'enlève (09/12 : finition partie d'où l'ébauche en rampe s'était arrêtée, pontet posé à la main
    près du départ — un pont de moins, la pièce tenue par ceux qui restent)."""
    from shapely.geometry import LineString, Point
    if not marks or len(pts) < 4 or math.dist(pts[0][:2], pts[-1][:2]) > 1e-9:
        return pts
    ring = LineString([p[:2] for p in pts])
    L = ring.length
    at = sorted(ring.project(Point(m)) for m in _marks_around(ring, marks, near) if ring.distance(Point(m)) <= near)
    if not at or (at[0] >= width / 2 and at[-1] <= L - width / 2):
        return pts
    _gap, s = max((b - a, (a + b) / 2) for a, b in zip(at, at[1:] + [at[0] + L]))
    return begin_at(pts, tuple(ring.interpolate(s % L).coords[0]))


def lead_seam(pts: list, region, scrap_outside: bool, how: dict, marks: list, width: float, near: float,
              fixed: set, leads: bool = True) -> list:
    """Anneau fermé à entrée ou sortie tangente (`leads`) : son départ — le milieu du plus long côté, où
    `with_leads` le met — écarté des pontets `marks` comme par `seam_off_tabs`. Un départ choisi (`fixed`) reste là ;
    un départ écarté y est ajouté, pour que `with_leads` le garde."""
    if not marks or pts[0] in fixed:
        return pts
    turned = with_leads(pts, region, scrap_outside, 0.0, 0.0, **how) if leads else pts
    moved = seam_off_tabs(turned, marks, width, near)
    if moved is turned:
        return pts
    fixed.add(moved[0])
    return moved


def cut_short(pts: list, length: float) -> list:
    """Polyligne arrêtée `length` mm avant sa fin (matière restante) ; vide
    si elle n'est pas plus longue."""
    cum = _cum(pts)
    stop = cum[-1] - length
    if stop <= 1e-9:
        return []
    out = [pts[0]]
    for i in range(1, len(pts)):
        if cum[i] < stop - 1e-12:
            out.append(pts[i])
            continue
        a, b = pts[i - 1], pts[i]
        seg = cum[i] - cum[i - 1]
        t = (stop - cum[i - 1]) / seg if seg > 1e-12 else 1.0
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        break
    return out


def _ring_split(pts: list, p) -> tuple[list, list]:
    """Anneau fermé coupé au point `p` (sur l'anneau) : chemin du départ à
    `p`, et anneau repartant de `p`."""
    best, k = None, 0
    for i in range(len(pts) - 1):
        a, b = pts[i][:2], pts[i + 1][:2]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 < 1e-18 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
        d = math.dist((a[0] + t * dx, a[1] + t * dy), p)
        if best is None or d < best:
            best, k = d, i
    p = tuple(p[:2])
    return [q[:2] for q in pts[:k + 1]] + [p], [p] + [q[:2] for q in pts[k + 1:]] + [q[:2] for q in pts[1:k + 1]] + [p]


def _chain_cut(em, order, reg, r: float, zs: list, tp) -> None:
    """Découpe en chaîne (TypeEdit) : à chaque passe, l'outil va d'une pièce
    à la suivante en restant dans la matière — après le tour d'une pièce, il
    la longe jusqu'au point le plus proche de la suivante, puis la rejoint
    par un brin de la largeur de l'outil coupé dans la chute. Il ne remonte
    que si ce brin toucherait une pièce (trou vers son pourtour…)."""
    from shapely.geometry import LineString
    from shapely.ops import nearest_points
    keep = buffer_checked(reg, max(0.0, r - 1e-3))
    links = 0
    for z in zs:
        prev = None
        for pts, _closed in order:
            ring = [tuple(q[:2]) for q in pts]
            if len(ring) < 2:
                continue
            if math.dist(ring[0], ring[-1]) > 1e-9:
                ring.append(ring[0])
            linked = False
            if prev is not None and em.pos is not None and abs(em.pos[2] - z) < 1e-9:
                pa, pb = (g.coords[0] for g in nearest_points(LineString(prev), LineString(ring)))
                if math.dist(pa, pb) < 1e-9 or not LineString([pa, pb]).intersects(keep):
                    for q in _ring_split(prev, pa)[0][1:]:    # longe la pièce faite jusqu'au plus près
                        em.feed(q[0], q[1], z)
                    em.feed(pb[0], pb[1], z)                   # brin de liaison, sans remonter
                    ring = _ring_split(ring, pb)[1]
                    links += 1
                    linked = True
            if not linked:
                em.travel(*ring[0])
                em.plunge(z)
            for q in ring[1:]:
                em.feed(q[0], q[1], z)
            prev = ring
    tp.warnings.append(f'découpe en chaîne : {links} liaison(s) coupée(s) sans relever l\'outil')


def _with_corner_loops(op, order, reg, r: float, ext: bool, region_right: bool, tp) -> list:
    """Boucles aux angles extérieurs de la pièce (TypeEdit : Découpe, onglet
    Boucles) : l'outil prolonge l'arête, tourne hors de la pièce et revient
    sur l'arête suivante — l'angle reste vif et la vitesse tenue. Avec
    « Gérer les collisions », chaque boucle qui toucherait une pièce est
    réduite, ou omise."""
    import shapely
    keep = buffer_checked(reg, r - 1e-3) if ext else buffer_checked(reg, -(r - 1e-3))
    shapely.prepare(keep)

    def accept(loop):
        body = _loop_line(loop)
        return not keep.intersects(body) if ext else keep.contains(body)
    out, n = [], 0
    for pts, closed in order:
        path, k = corner_loops(pts, closed, float(op.loop_angle_min), float(op.loop_angle_max or 180.0),
                               float(op.loop_length or 0.0), float(op.loop_radius or 0.0),
                               float(op.loop_min_side or 0.0), accept if op.loop_check else None,
                               turn_sign=-1 if region_right == ext else 1)   # matière gardée à droite : virages à droite
        out.append((path, closed))
        n += k
    tp.warnings.append(f'découpe : {n} boucle(s) aux angles extérieurs')
    return out


def piece_size(p, by: str = 'aire') -> float:
    """Taille d'une pièce pour le tri des petites pièces (TypeEdit) : aire,
    périmètre extérieur, ou rayon du plus grand cercle inscrit (pièces
    étroites d'abord, même longues)."""
    if by == 'perimetre':
        return p.exterior.length
    if by == 'cercle':
        import shapely
        return shapely.maximum_inscribed_circle(p, max(1e-3, p.length / 2000)).length
    return p.area


def _solid_parts(geom) -> list:
    return [p for p in getattr(geom, 'geoms', [geom]) if p.geom_type == 'Polygon' and not p.is_empty]


def lost_parts(reg, paths) -> int:
    """Surfaces du dessin où le parcours n'a rien trouvé : l'outil n'y entre pas."""
    parts = _solid_parts(reg)
    if paths.is_empty:
        return len(parts)
    import shapely
    shapely.prepare(paths)
    return sum(1 for p in parts if not paths.intersects(p))


def keep_small_islands(tp, reg, base, ra: float, qs: int = 8):
    """Détourage intérieur aux angles arrondis : l'arrondi (fermeture de la région de `ra`) bouche les îles plus petites
    que lui, et l'outil passerait dessus. Elles sont gardées telles quelles (décision de l'utilisateur, round 902) :
    l'outil en fait le tour sans les arrondir. Le parcours `tp` les signale (avertissement et zones à montrer sur le
    dessin). Rend la région à usiner."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    kept = []
    for poly in getattr(reg, 'geoms', [reg]):
        if poly.geom_type != 'Polygon':
            continue
        for ring in poly.interiors:
            hole = Polygon(ring)
            if not hole.is_valid:
                hole = hole.buffer(0)
            if hole.is_empty or not hole.buffer(-ra, quad_segs=qs).is_empty:
                continue                                 # plus grande que l'arrondi : arrondie, pas bouchée
            island = hole.difference(reg)                # la matière de l'île (sans une pièce posée dedans)
            if island.is_empty or base.intersection(island).area < 0.5 * island.area:
                continue
            kept.append(island)
    if not kept:
        return base
    tp.warnings.append(f'détourage intérieur : {len(kept)} île(s) plus petite(s) que l\'arrondi des angles ({ra:g} mm), '
                       'gardée(s) telle(s) quelle(s) — l\'outil en fait le tour sans les arrondir')
    for k in kept:
        for g in getattr(k, 'geoms', [k]):
            if g.geom_type == 'Polygon' and not g.is_empty:
                tp.zones.append({'kind': 'ile', 'pts': [[round(x, 4), round(y, 4)] for x, y in g.exterior.coords]})
    return base.difference(unary_union(kept))


#: début de l'avis d'un détourage aux angles arrondis : un parcours gardé sans lui vient d'avant (`old_paths`)
ROUNDED_NOTE = 'détourage : angles de la pièce arrondis'


def _rounded_away(piece, near, outside: bool, tol: float) -> tuple:
    """(garder ?, longueur perdue) pour `piece`, la matière que l'arrondi ôte. `near` : les côtés (STRtree) de ce qui
    reste de la pièce (détourage extérieur, `outside`), ou de la région vidée d'origine (intérieur). Un angle — un seul
    bout du contour, qui tourne de moins d'un demi-tour — s'arrondit ; le reste est une matière plus mince que deux
    fois l'arrondi : une languette (son contour fait demi-tour), une cloison (deux bouts ou plus, ou deux arrondis qui
    se croisent dessous), une pièce entière."""
    import numpy as np
    import shapely
    if len(piece.interiors):
        return True, 0.0
    P = np.asarray(piece.exterior.coords)[:, :2]
    P = P[np.r_[True, np.hypot(*np.diff(P, axis=0).T) > 1e-9]]
    seg = np.diff(P, axis=0)
    size = np.hypot(*seg.T)
    own = np.full(len(seg), outside)                     # les côtés du dessin, pas le bord de l'arrondi
    own[near.query(shapely.points((P[:-1] + P[1:]) / 2), predicate='dwithin', distance=1e-6)[0]] = not outside
    if own.all() or not own.any():
        return bool(own.all()), 0.0
    arcs = np.stack([P[:-1][~own], P[1:][~own]], 1)      # le bord de l'arrondi
    k = int(np.argmin(own))                              # lu depuis lui
    own, seg, size = (np.concatenate([a[k:], a[:k]]) for a in (own, seg, size))
    runs, cur = [], []
    for i in range(len(own) + 1):
        if i < len(own) and own[i]:
            cur.append(i)
        elif cur:
            runs += [cur] if size[cur].sum() > 2 * tol else []
            cur = []
    if len(runs) != 1:
        return len(runs) > 1, 0.0
    a = np.arctan2(seg[:, 1], seg[:, 0])
    turn = (np.diff(a) + math.pi) % (2 * math.pi) - math.pi          # au sommet entre le côté i et le suivant
    convex = turn if piece.exterior.is_ccw else -turn
    if (convex[~own[:-1] & ~own[1:]] > math.radians(20)).any():      # un étranglement : arrondi des deux côtés
        return True, 0.0
    turn = abs(float(turn[runs[0][0]:runs[0][-1]].sum()))
    arc = shapely.multilinestrings(shapely.linestrings(arcs))
    return turn > math.radians(165), float(shapely.distance(shapely.points(P), arc).max())


def round_corners(tp, reg, ra: float, outside: bool, qs: int, tol: float):
    """La pièce `reg` aux angles arrondis de `ra` (détourage extérieur : ouverture ; intérieur : fermeture de la
    région vidée). Une matière plus mince que deux fois l'arrondi y disparaissait, l'outil passait à travers :
    languette, cloison entre deux formes ou deux bras, pièce étroite (25/12). Elle est gardée telle quelle, comme les
    petites îles (`keep_small_islands`), et dite ; un angle très aigu raccourci de plus que l'arrondi est dit aussi."""
    import numpy as np
    import shapely
    base = reg.buffer(-ra if outside else ra, quad_segs=qs).buffer(ra if outside else -ra, quad_segs=qs)
    if not outside:
        base = keep_small_islands(tp, reg, base, ra, qs)
    tp.warnings.append(f'{ROUNDED_NOTE} à {ra:g} mm')
    parts = shapely.get_parts(reg.difference(base) if outside else base.difference(reg))
    parts = parts[shapely.get_type_id(parts) == 3]
    parts = parts[~shapely.is_empty(shapely.buffer(parts, -tol))]        # (les écarts des arcs aplatis)
    lines = [shapely.get_coordinates(r) for r in shapely.get_parts((base if outside else reg).boundary).tolist()]
    near = shapely.STRtree(shapely.linestrings(np.concatenate(
        [np.stack([c[:-1], c[1:]], 1) for c in lines] or [np.zeros((0, 2, 2))])))
    kept, short = [], []
    for p in parts.tolist():
        thin, gone = _rounded_away(p, near, outside, tol)
        if thin:
            kept.append(p)
        elif gone > ra:
            short.append((gone, p))
    if short:
        gone, p = max(short, key=lambda g: g[0])
        q = p.representative_point()
        tp.warnings.append(f'détourage : {len(short)} angle(s) très aigu(s) raccourci(s) par l\'arrondi, jusqu\'à '
                           f'{gone:.2f} mm (vers X {q.x:.2f} Y {q.y:.2f})')
    if not kept:
        return base
    q = max(kept, key=lambda p: p.area).representative_point()
    tp.warnings.append(f'détourage : {len(kept)} partie(s) de la pièce plus mince(s) que deux fois l\'arrondi, '
                       f'gardée(s) telle(s) quelle(s), sans arrondi (vers X {q.x:.2f} Y {q.y:.2f})')
    return shapely.union_all([base, *kept]) if outside else base.difference(shapely.union_all(kept))


def _area(v: float) -> str:
    """Une surface dans un avis : trois chiffres, jamais « 1.34e+04 »."""
    return f'{v:.3g}' if v < 1000 else f'{v:.0f}'


def tell_narrow(tp, reg, paths, d: float, qs: int, what: str, why: str = 'où l\'outil n\'entre pas',
                told: str = '') -> None:
    """Dit les endroits que laisse un outil tenu à `d` du bord de `reg` (d < 0 : dedans), dont le centre suit le bord
    de `paths` : une fente, un bras, un angle très aigu où il n'entre pas ; le nombre de contours est le même, rien ne
    le disait. Comme en trochoïdal (`trochoidal._narrow`) : les angles de plus de 60° environ ne comptent pas. `told` :
    ce que `check_contours` a déjà dit, laissé — 'voisines', entre deux pièces ; 'perdus', un contour entier."""
    import shapely
    if abs(d) < 1e-6 or paths.is_empty:
        return
    full = paths.buffer(-1.02 * d, quad_segs=qs)         # (2 % : la flèche des arcs aplatis)
    left = shapely.get_parts(reg.difference(full) if d < 0 else full.difference(reg))
    left = left[(shapely.get_type_id(left) == 3) & (shapely.area(left) > max(0.65 * d * d, 0.01))]
    if told and len(left):
        import numpy as np
        solids = shapely.get_parts(reg)
        if told == 'perdus':                             # (là où l'outil n'entre pas du tout)
            solids = solids[shapely.intersects(solids, paths)]
        near = shapely.STRtree(solids).query(left, predicate='dwithin', distance=1e-6)[0]
        touched = np.bincount(near, minlength=len(left))
        left = left[touched == 1 if told == 'voisines' else touched > 0]
    if len(left):
        q = left[int(shapely.area(left).argmax())].representative_point()
        tp.warnings.append(f'{what} : {len(left)} endroit(s) {why} (passages ou angles trop étroits), pas usiné(s) '
                           f'(environ {_area(float(shapely.area(left).sum()))} mm², surtout vers X {q.x:.2f} Y '
                           f'{q.y:.2f})')


def tell_shut(tp, op, tool, moves, rings: list) -> None:
    """Dit où la finition d'un détourage, d'un coup à pleine profondeur, entre dans de la matière que l'ébauche n'a
    pas ouverte : un passage plus étroit que l'outil et deux surépaisseurs (au moins un diamètre de long)."""
    import numpy as np
    import shapely
    r, stock = cut_radius(op, tool), op.stock
    segs = [((a.x, a.y), (b.x, b.y)) for a, b in zip(moves, moves[1:]) if b.kind != 'rapid' and b.z < 0]
    if not segs or r <= 0 or tool.kind in ('conique', 'boule'):      # (cône : son flanc ouvre à chaque passe)
        return
    segs = np.unique(np.array(segs, float), axis=0)      # (les mêmes à chaque passe)
    tree = shapely.STRtree(shapely.linestrings(segs))
    for pts in rings:
        P = np.asarray(shapely.segmentize(shapely.LineString([p[:2] for p in pts]), r / 2).coords)[:, :2]
        far = np.ones(len(P), bool)
        far[tree.query(shapely.points(P), predicate='dwithin', distance=r / 2 + 1.5 * stock)[0]] = False
        if not far.any():
            continue
        run = 0.0
        for a, b, bad in zip(P, P[1:], far[1:]):
            run = run + math.dist(a, b) if bad else 0.0
            if run >= 2 * r:
                tp.warnings.append(f'détourage : la finition entre dans un passage où l\'ébauche n\'est pas allée, à '
                                   f'{abs(op.depth):g} mm de profondeur d\'un coup (vers X {b[0]:.2f} Y {b[1]:.2f}) — '
                                   'réduire la surépaisseur, ou un outil plus petit')
                return


def check_contours(op, reg, paths, tp) -> str:
    """TypeEdit avertit dès que le nombre de trajectoires d'une passe diffère du nombre de contours : un contour ou une
    portion n'a pas pu être découpé, parce que l'outil est trop gros par exemple. Sans cela, il manque au programme un
    morceau du dessin et personne ne le sait. Rend ce qui est dit : 'voisines', 'perdus', 'nombre', ou ''."""
    parts, done = _solid_parts(reg), _solid_parts(paths)
    if op.side == 'exterieur':
        if len(done) < len(parts):
            tp.warnings.append(f'détourage : {len(parts) - len(done)} pièce(s) trop proche(s) de leur voisine — '
                               'détourées ensemble, sans couper entre elles (voir « Découpe sur ligne commune »)')
            return 'voisines'
    else:
        lost = lost_parts(reg, paths)
        if lost:
            tp.warnings.append(f'détourage intérieur : {lost} contour(s) plus étroit(s) que l\'outil, non usiné(s)')
            return 'perdus'
    theory, real = (sum(1 + len(p.interiors) for p in g) for g in (parts, done))
    if theory != real:
        tp.warnings.append(f'détourage : {real} trajectoire(s) par passe pour {theory} contour(s) — '
                           'l\'outil ne passe pas partout')
        return 'nombre'
    return ''


def drawing_rank(geoms: list, tol: float, reach: float = 0.0):
    """Tri manuel (TypeEdit : selon l'ordre de sélection ou de création) : la fonction qui donne à un anneau calculé le
    rang, dans le dessin, du contour dont il vient, celui qui le suit de plus près. None en tri automatique."""
    if not _DRAWING_ORDER.get():
        return None
    import shapely
    from shapely.geometry import LineString
    lines = [LineString([p[:2] for p in pts]) for pts, _closed in polylines(geoms, tol)]
    if not lines:
        return None
    tree = shapely.STRtree(lines)

    def rank(ring) -> int:
        line = LineString([p[:2] for p in ring])
        near = tree.query(line, predicate='dwithin', distance=reach + 10 * tol)
        near = sorted(int(i) for i in near) if len(near) else [int(tree.nearest(line))]
        return min(near, key=lambda i: round(line.hausdorff_distance(lines[i]), 6))
    return rank


def holes_first(geom, region_right: bool, here=(0.0, 0.0), small_first: bool = False, by: str = 'aire',
                *, rank=None, all_holes: bool = False) -> list:
    """Anneaux d'un détourage dans un ordre sûr : pièce par pièce (au plus
    proche, ou les plus petites d'abord), les trous de chaque pièce avant
    son tour — la pièce reste tenue tant que ses trous ne sont pas coupés.
    `rank` (tri manuel, `drawing_rank`) : pièces et trous dans l'ordre du dessin.
    `all_holes` (TypeEdit : tous les contours intérieurs puis les extérieurs) :
    les trous de toutes les pièces, puis les tours de toutes les pièces."""
    parts = _solid_parts(geom)
    if rank is not None:
        parts.sort(key=lambda p: rank(p.exterior.coords))
    elif not small_first:
        parts = _nearest_first(parts, here)
    if small_first:
        parts.sort(key=lambda p: piece_size(p, by))     # tri stable : à taille égale, l'ordre du dessin
    out, pos = [], here
    every_hole, every_outer = [], []
    for p in parts:
        holes = [(pts, True) for pts in rings_of(p, region_right, exteriors=False)]
        outer = [(pts, True) for pts in rings_of(p, region_right) if pts not in [h for h, _c in holes]]
        if rank is not None:
            holes.sort(key=lambda c: rank(c[0]))
        if all_holes:
            every_hole += holes
            every_outer += outer[:1]
            continue
        for pts, c in order_chains(holes, pos) + order_chains(outer[:1], pos):
            out.append((pts, c))
            pos = pts[-1][:2]
    if all_holes:
        if rank is not None:
            every_hole.sort(key=lambda c: rank(c[0]))
        for pts, c in order_chains(every_hole, pos):
            out.append((pts, c))
            pos = pts[-1][:2]
        for pts, c in every_outer if small_first else order_chains(every_outer, pos):
            out.append((pts, c))
            pos = pts[-1][:2]
    return out


def _nearest_first(polys, here=(0.0, 0.0)) -> list:
    """Polygones au plus proche : de `here`, le bord extérieur le plus
    proche, puis du centre de celui-ci, et ainsi de suite. Distances
    calculées d'un coup par shapely (un dessin de 400 pièces : 80 000 points
    créés un à un auparavant), et seulement pour les pièces dont l'encombrement
    est assez près : le même choix, à égalité la première (30/12 : 1 200 pièces, 0,6 s → 0,1 s)."""
    import numpy as np
    import shapely
    rest, out, pos = list(polys), [], tuple(here[:2])
    rings = [p.exterior for p in rest]
    boxes = shapely.bounds(np.asarray(rings, dtype=object)) if len(rings) > 48 else None
    if boxes is not None and np.isfinite(boxes).all():
        rings, (x0, y0, x1, y1) = np.asarray(rings, dtype=object), boxes.T
        gone = np.zeros(len(rest), dtype=bool)
        for _ in rest:
            progress.check()
            at = _shp_point(pos)
            low = np.hypot(np.maximum(np.maximum(x0 - pos[0], pos[0] - x1), 0.0),
                           np.maximum(np.maximum(y0 - pos[1], pos[1] - y1), 0.0))
            low[gone] = np.inf                           # au plus près possible, d'après l'encombrement
            most = float(shapely.distance(rings[int(np.argmin(low))], at))
            near = np.flatnonzero(low <= most * (1 + 1e-9) + 1e-9)
            k = int(near[np.argmin(shapely.distance(rings[near], at))])
            gone[k] = True
            out.append(rest[k])
            c = rest[k].centroid
            pos = (c.x, c.y)
        return out
    while rest:
        progress.check()
        k = int(np.argmin(shapely.distance(np.asarray(rings, dtype=object), _shp_point(pos))))
        rings.pop(k)
        out.append(rest.pop(k))
        c = out[-1].centroid
        pos = (c.x, c.y)
    return out


def _shp_point(p):
    from shapely.geometry import Point
    return Point(p[0], p[1])


#: découpe sur ligne commune : ce que l'outil peut prendre à la pièce voisine sans que la coupe soit abandonnée (mm)
COMMON_SLACK = 0.05


def common_line_chains(reg, d: float, region_right: bool, tol: float, here=(0.0, 0.0), radius: float = 0.0,
                       lost: list | None = None):
    """Découpe sur ligne commune : chaque pièce de la région décalée de `d`
    à part (deux pièces écartées d'un diamètre d'outil gardent leur bord
    commun), pièces prises au plus proche ; un tronçon déjà coupé par une
    pièce voisine n'est pas recoupé — la pièce suivante n'en garde que le
    reste, en morceaux ouverts. `radius` (rayon de l'outil) : ce qui entamerait une pièce voisine, plus proche que
    son diamètre, n'est pas coupé (longueurs mises dans `lost`). Rend ([(points, fermé)], longueur partagée)."""
    from shapely.geometry import LineString
    parts = [p for p in getattr(reg, 'geoms', [reg]) if p.geom_type == 'Polygon' and not p.is_empty]
    rings = []
    for p in parts:
        g = buffer_checked(p, d, _quad_segs(max(abs(d), tol), tol))
        rings += [(pts, True) for pts in rings_of(g, region_right)]
    eps = max(2 * tol, 0.01)
    done = None
    out, shared = [], 0.0
    hold = min(radius, d) - eps                          # où le centre de l'outil entame une pièce
    parts_in = None
    if len(parts) > 1 and hold > 0:
        import shapely
        # pièces à quelques centièmes de l'écart voulu (posées à la souris, cotes arrondies) : séparées comme avant —
        # ne rien couper entre elles serait pire
        slack = max(eps, min(COMMON_SLACK, radius / 2))
        near = shapely.STRtree(parts).query_nearest(parts, exclusive=True, return_distance=True, all_matches=False)
        gap = dict(zip(near[0][0].tolist(), near[1].tolist()))
        close = [min(radius, d) + d - gap.get(k, math.inf) for k in range(len(parts))]
        parts_in = union_buffer(parts, [hold if c <= eps / 2 or c > slack else hold + eps - slack for c in close])
    for pts, _closed in order_chains(rings, here):
        ring = list(pts) + ([pts[0]] if pts[0] != pts[-1] else [])
        line = LineString(ring)
        free = line if parts_in is None else line.difference(parts_in)
        if lost is not None and free.length < line.length - eps:
            lost.append(line.length - free.length)
        rest = free if done is None else free.difference(done)
        if rest.is_empty:
            shared += free.length
        elif rest.length >= line.length - eps:
            out.append((pts, True))
        else:
            shared += free.length - rest.length
            pieces = [list(g.coords) for g in getattr(rest, 'geoms', [rest]) if g.length > eps]
            # un morceau coupé au départ de l'anneau : recollé à celui de la fin
            if len(pieces) > 1 and math.dist(pieces[0][0], ring[0]) < 1e-9 and math.dist(pieces[-1][-1], ring[-1]) < 1e-9:
                pieces[0] = pieces[-1] + pieces[0][1:]
                pieces.pop()
            out += [(pc, False) for pc in pieces]
        bl = free.buffer(eps)
        done = bl if done is None else done.union(bl)
    return out, shared


def union_buffer(parts, d):
    """Les pièces grossies de `d` (le même, ou un par pièce), réunies."""
    import shapely
    return shapely.union_all(shapely.buffer(parts, d, quad_segs=32))


def helix_entry(em: Emitter, p0, z_from: float, z: float, radius: float, angle: float, inside,
                ccw: bool = True) -> bool:
    """Descente en hélice de rayon `radius` jusqu'à `z`, sur un cercle qui
    passe par `p0` (départ de l'anneau) et reste dans la zone permise
    (`inside`), puis retour à `p0` au fond. False (rien d'émis) si aucun
    cercle ne tient : rampe ou plongée à la place."""
    from shapely.geometry import LineString
    if radius <= 1e-9:
        return False
    for k in range(8):                                   # 8 centres essayés autour du départ
        a = math.pi / 4 * k
        c = (p0[0] + radius * math.cos(a), p0[1] + radius * math.sin(a))
        circle = [(c[0] + radius * math.cos(a + math.pi + t * math.pi / 18),
                   c[1] + radius * math.sin(a + math.pi + t * math.pi / 18)) for t in range(37)]
        if not inside(LineString(circle)):
            continue
        em.travel(p0[0], p0[1])
        em.plunge(z_from)
        pitch = 2 * math.pi * radius * math.tan(math.radians(angle))
        end = _helix(em, c[0], c[1], radius, z_from, z, pitch, ccw, a0=a + math.pi)
        _helix(em, c[0], c[1], radius, z, z, 1.0, ccw, a0=end)       # un tour à plat au fond (pas de cône)
        em.feed(p0[0], p0[1], z)
        return True
    return False


def mill_rings(em: Emitter, order: list, zs: list[float], allowed, ramp_angle: float | None = None,
               inside=None, helix: float = 0.0, only=None, link_angle: float | None = None) -> None:
    """Anneaux de centres d'outil usinés à chaque cote de `zs` ; d'un anneau
    au suivant, liaison au fond si le trajet reste dans `allowed` (le
    centre de l'outil n'y entame pas les bords), sinon par le dégagement —
    puis plongée, ou rampe le long de l'anneau si `ramp_angle`. `inside` :
    test déjà préparé (`within_test(allowed)`), pour des appels répétés.
    `only` : rangs des cotes à faire (ordre global : une cote à la fois) ;
    `link_angle` : passes connectées — d'une cote à la suivante, l'outil
    reste dans la matière et descend en rampe à cet angle."""
    from shapely.geometry import LineString
    inside = inside or within_test(allowed)
    for zi, z in enumerate(zs):
        if only is not None and zi not in only:
            continue
        here_pt = em.pos
        for ri, pts in enumerate(order):
            if ri % 16 == 0:
                progress.step(zi * len(order) + ri, len(zs) * len(order))
            pts = _start_nearest(pts, True, here_pt)
            if em.pos is not None and em.pos[2] <= z + 1e-9 and \
                    inside(LineString([em.pos[:2], pts[0][:2]])):
                em.feed(pts[0][0], pts[0][1], z)               # liaison dans la poche, sans remonter
            elif link_angle and em.pos is not None and em.pos[2] > z + 1e-9 and em.pos[2] < 0.0 and \
                    inside(LineString([em.pos[:2], pts[0][:2]])):
                z_here = em.pos[2]                            # passe connectée : on reste dans la matière
                em.feed(pts[0][0], pts[0][1], z_here)
                _ramp_closed(em, pts, z_here, z, link_angle)
                here_pt = em.pos
                continue
            else:
                if ramp_angle and helix > 0 and helix_entry(em, pts[0], zs[zi - 1] if zi else 0.0, z, helix,
                                                            ramp_angle, inside):
                    for p in pts[1:]:
                        em.feed(p[0], p[1], z)
                    here_pt = em.pos
                    continue
                em.travel(*pts[0][:2])
                if ramp_angle:
                    _ramp_closed(em, pts, zs[zi - 1] if zi else 0.0, z, ramp_angle)
                    here_pt = em.pos
                    continue
                em.plunge(z)
            for p in pts[1:]:
                em.feed(p[0], p[1], z)
            here_pt = em.pos


def corner_spurs(pts: list, step: float, max_angle: float, inside, min_len: float = 0.0) -> tuple[list, int]:
    """Optimisation des angles (TypeEdit) : à chaque coin saillant d'un
    anneau plus fermé que `max_angle`, un aller-retour sur la bissectrice
    vers l'angle de la forme, de longueur pas × (1/sin(θ/2) − 1) — la
    matière qu'un pas large laisse entre deux anneaux dans un angle aigu ;
    raccourci (moitié, quart) tant qu'il sort de la zone permise (`inside`).
    `min_len` : pas de reprise plus courte (les sommets d'un arc aplati)."""
    from shapely.geometry import LineString
    ring = [tuple(p[:2]) for p in pts]
    closed = len(ring) > 3 and math.dist(ring[0], ring[-1]) < 1e-9
    core = ring[:-1] if closed else ring
    n = len(core)
    if n < 3:
        return pts, 0
    area2 = sum(core[i - 1][0] * core[i][1] - core[i][0] * core[i - 1][1] for i in range(n))
    out, k = [], 0
    for i in range(n):
        p = core[i]
        out.append(p)
        a, b = core[i - 1], core[(i + 1) % n]
        u = (p[0] - a[0], p[1] - a[1])
        v = (b[0] - p[0], b[1] - p[1])
        lu, lv = math.hypot(*u), math.hypot(*v)
        if lu < 1e-9 or lv < 1e-9:
            continue
        cross = u[0] * v[1] - u[1] * v[0]
        if cross * area2 <= 0:                               # coin rentrant de l'anneau : rien à chercher
            continue
        theta = math.pi - math.acos(max(-1.0, min(1.0, (u[0] * v[0] + u[1] * v[1]) / (lu * lv))))
        if math.degrees(theta) >= max_angle or theta < 1e-3:
            continue
        back, fwd = (-u[0] / lu, -u[1] / lu), (v[0] / lv, v[1] / lv)
        bx, by = back[0] + fwd[0], back[1] + fwd[1]
        bn = math.hypot(bx, by)
        if bn < 1e-9:
            continue
        out_dir = (-bx / bn, -by / bn)                       # vers la pointe de l'angle
        L = step * (1 / math.sin(theta / 2) - 1)
        if L < min_len:
            continue
        for f in (1.0, 0.5, 0.25):
            q = (p[0] + out_dir[0] * L * f, p[1] + out_dir[1] * L * f)
            if inside(LineString([p, q])):
                out += [q, p]
                k += 1
                break
    if closed:
        out.append(out[0])
    return out, k


def spiral_path(rings: list, maxlen: float) -> list:
    """Anneaux emboîtés successifs (fermés, même sens) changés en une spirale :
    sur chaque tour, le point glisse peu à peu vers l'anneau suivant (au plus
    proche), sans plongée entre deux tours ; le premier et le dernier anneaux
    faits en entier (parti aussitôt vers le suivant, le premier tour laissait
    de la matière : au centre, ou le long du bord en partant du bord)."""
    import shapely
    from shapely.geometry import LineString
    out = []
    for i, ring in enumerate(rings):
        ring = _start_nearest(list(ring), True, out[-1] if out else None)
        if i == len(rings) - 1:
            out += [tuple(p[:2]) for p in ring]
            break
        if i == 0:
            out += [tuple(p[:2]) for p in ring]
        dense = [tuple(ring[0][:2])]
        for p in ring[1:]:
            a = dense[-1]
            n = max(1, int(math.ceil(math.dist(a, p[:2]) / maxlen)))
            dense += [(a[0] + (p[0] - a[0]) * k / n, a[1] + (p[1] - a[1]) * k / n) for k in range(1, n + 1)]
        L = [0.0]
        for a, b in zip(dense, dense[1:]):
            L.append(L[-1] + math.dist(a, b))
        total = L[-1] or 1.0
        nxt = LineString(rings[i + 1])
        near = shapely.line_interpolate_point(nxt, shapely.line_locate_point(nxt, shapely.points(dense[:-1])))
        for p, s, (qx, qy) in zip(dense[:-1], L[:-1], shapely.get_coordinates(near).tolist()):
            f = s / total
            out.append((p[0] * (1 - f) + qx * f, p[1] * (1 - f) + qy * f))
    return out


def _shell_cuts(shells: list):
    """La fonction (rang, forme) → `shells[rang].intersection(forme)`, sans relire tout le dessin à chaque forme et à
    chaque passe : seulement les morceaux dont l'encombrement touche celui de la forme. Une collection (polygones et
    restes de lignes) est coupée comme GEOS le fait — réunion de ses polygones, intersection, réunion — pour que chaque
    anneau parte du même point ; ses lignes, dont `spiral_groups` ne se sert pas, ne sont pas rendues."""
    import numpy as np
    import shapely
    kept: dict = {}

    def cut(k: int, part):
        s = shells[k]
        mixed = s.geom_type == 'GeometryCollection'
        if not mixed and s.geom_type != 'MultiPolygon':
            return s.intersection(part)
        if k not in kept:
            pieces = shapely.get_parts(s)
            if mixed:
                if any(g.geom_type == 'GeometryCollection' for g in pieces):
                    return s.intersection(part)
                pieces = shapely.get_parts(shapely.union_all([g for g in pieces if g.geom_type.endswith('Polygon')]))
            kept[k] = pieces, shapely.STRtree(pieces)
        pieces, tree = kept[k]
        some = shapely.multipolygons(pieces[np.sort(tree.query(part))])
        if not mixed:
            return some.intersection(part)
        return shapely.union_all([some.intersection(shapely.union_all([part]))])
    return cut


def spiral_groups(reg, shells: list, region_right: bool, outside_in: bool, step: float, inside) -> list[list]:
    """Par forme de la région : ses passes concentriques, les suites de
    retraits d'un seul contour sans trou changées en spirales (contrôlées
    dans la zone permise `inside`, sinon gardées en anneaux) ; [(points, fermé)]."""
    from shapely.geometry import LineString
    parts = [p for p in getattr(reg, 'geoms', [reg]) if p.geom_type == 'Polygon' and not p.is_empty]
    out = []
    cut = _shell_cuts(shells)
    for part in parts:
        seq = []
        for k in range(len(shells)):
            g = cut(k, part)
            polys = [p for p in getattr(g, 'geoms', [g]) if p.geom_type == 'Polygon' and not p.is_empty]
            if polys:
                seq.append(polys)
        if not outside_in:
            seq = seq[::-1]
        chains, run = [], []

        def flush():
            if len(run) >= 2:
                sp = spiral_path(run, max(0.05, step / 2))
                if inside(LineString(sp)):
                    chains.append((sp, False))
                    run.clear()
                    return
            chains.extend((r, True) for r in run)
            run.clear()
        for polys in seq:
            if len(polys) == 1 and not polys[0].interiors:
                run.append(rings_of(polys[0], region_right)[0])
            else:
                flush()
                for p in polys:
                    chains.extend((r, True) for r in rings_of(p, region_right))
        flush()
        if chains:
            out.append(chains)
    return out


def _order_chain_groups(groups: list[list], here) -> list[list]:
    if len(groups) <= 1:
        return groups
    marks = [([(g[0][0][0][0], g[0][0][0][1], i)], False) for i, g in enumerate(groups)]
    return [groups[c[0][0][2]] for c in order_chains(marks, here)]


def stay_down_length(op, tool, clear: float, z: float, ramp_angle: float | None = None) -> float:
    """Longueur de liaison jusqu'à laquelle rester au fond va plus vite que remonter : la liaison se fait à l'avance
    de coupe, la remontée coûte une plongée depuis la hauteur d'approche `clear` jusqu'à `z` (les rapides ne sont pas
    comptés) — ou la descente en hélice (`ramp_angle`), plus longue. Jamais moins que le diamètre de l'outil.
    `z` : la cote de la première passe (une limite qui grandirait avec la profondeur laisserait passer plus bas une
    liaison refusée en haut, à travers ce que les passes du dessus n'ont pas ouvert)."""
    from .model import frame_feed                    # celle du cadre actif, même avec une passe de finition : un
    feed, plunge = frame_feed(op, tool), op.plunge or tool.plunge        # réglage d'avance ne change pas les mouvements
    hop = (clear - z) * feed / plunge if feed > 0 and plunge > 0 else 0.0
    if ramp_angle and 0.0 < ramp_angle < 90.0:
        hop = max(hop, abs(z) / math.tan(math.radians(ramp_angle)))
    return max(float(tool.diameter or 0.0), hop)


def _ramp_chain(em: Emitter, pts: list, closed: bool, z_from: float, z: float, angle: float) -> bool:
    """Entrée en rampe le long de la chaîne même (sans hélice, ou sans la place d'une), puis la chaîne à la cote : une
    spirale plongeait droit dans la matière pleine (25/12). False (rien d'émis) : un morceau ouvert si court que la
    rampe ferait plus de 16 allers-retours, comme `ramp_floor`."""
    spts = [p[:2] for p in pts]
    sabs = _cum(spts)
    if not closed and sabs[-1] * 32 < (z_from - z) / math.tan(math.radians(angle)):
        return False
    em.travel(*spts[0])
    if closed:
        _ramp_closed(em, spts, z_from, z, angle)
    else:
        _ramp_open(em, spts, sabs, z_from, z, angle)
    return True


def mill_chains(em: Emitter, chains: list, zs: list[float], inside, ramp_angle: float | None = None,
                helix: float = 0.0, only=None, max_link=None, fin_from: int | None = None) -> None:
    """Anneaux (fermés) et spirales (ouvertes) usinés à chaque cote, liés au
    fond quand le trajet reste dans la zone permise ; descente en hélice
    (`helix` : rayon, `ramp_angle`) quand il faut redescendre. `only` :
    rangs des cotes à faire (ordre global). `max_link(z)` : longueur de liaison au-delà de laquelle l'outil remonte
    au lieu de rester au fond ; il n'y reste alors que s'il est déjà à la cote de la passe (pas plus bas). Venant
    de la passe du dessus, à moins de cette longueur et sans rampe réglée : il rejoint le départ à sa cote, puis
    descend d'une passe, sans remonter au dégagement. `fin_from` : rang du premier contour de la passe de finition
    (`Emitter.fin`)."""
    from shapely.geometry import LineString
    was = em.fin
    for zi, z in enumerate(zs):
        if only is not None and zi not in only:
            continue
        for i, (pts, closed) in enumerate(chains):
            em.fin = was or (fin_from is not None and i >= fin_from)
            if closed:
                pts = _start_nearest(pts, True, em.pos)
            near = max_link is None or (em.pos is not None and em.pos[2] >= z - 1e-9 and
                                        math.dist(em.pos[:2], pts[0][:2]) <= max_link(z))
            if near and em.pos is not None and em.pos[2] <= z + 1e-9 and \
                    inside(LineString([em.pos[:2], pts[0][:2]])):
                em.feed(pts[0][0], pts[0][1], z)
            elif near and not ramp_angle and max_link is not None and z + 1e-9 < em.pos[2] < -1e-9 and \
                    (math.dist(em.pos[:2], pts[0][:2]) < 1e-9 or inside(LineString([em.pos[:2], pts[0][:2]]))):
                em.feed(pts[0][0], pts[0][1], em.pos[2])       # la passe du dessus, tout près : sans remonter
                em.plunge(z)
            elif ramp_angle and helix > 0 and helix_entry(em, pts[0], zs[zi - 1] if zi else 0.0, z, helix,
                                                          ramp_angle, inside):
                pass
            elif ramp_angle and _ramp_chain(em, pts, closed, zs[zi - 1] if zi else 0.0, z, ramp_angle):
                continue
            else:
                em.travel(*pts[0][:2])
                em.plunge(z)
            for p in pts[1:]:
                em.feed(p[0], p[1], z)
    em.fin = was


def _pass_plan(op, zs: list, groups: list) -> list:
    """Ordre des passes multiples : [(rangs des cotes, rang du groupe,
    groupe)] — poche par poche (chaque poche jusqu'au fond, par défaut) ou
    global (chaque profondeur sur toutes les poches)."""
    if getattr(op, 'pass_order', 'poche') == 'global' and len(zs) > 1 and len(groups) > 1:
        return [([zi], gi, g) for zi in range(len(zs)) for gi, g in enumerate(groups)]
    return [(None, gi, g) for gi, g in enumerate(groups)]


def shape_groups(reg, shells: list, region_right: bool) -> list[list]:
    """Anneaux de retraits successifs (`shells`, du bord vers le centre)
    rangés par forme de la région : pour chaque partie, ses anneaux du
    centre vers le bord. Chaque polygone d'un retrait est rattaché à la
    partie qui contient son premier point (un retrait reste dans sa forme).
    Une seule forme : l'ordre d'avant, à l'identique."""
    parts = [p for p in getattr(reg, 'geoms', [reg]) if p.geom_type == 'Polygon' and not p.is_empty]
    if len(parts) <= 1:
        return [[pts for s in reversed(shells) for pts in rings_of(s, region_right)]]
    import shapely
    tree = shapely.STRtree(parts)
    groups: list[list] = [[] for _ in parts]
    for s in reversed(shells):
        polys = [p for p in getattr(s, 'geoms', [s]) if p.geom_type == 'Polygon' and not p.is_empty]
        if not polys:
            continue
        src, dst = tree.query(shapely.points([p.exterior.coords[0] for p in polys]), predicate='intersects')
        owner: dict = {}
        for i, j in zip(src.tolist(), dst.tolist()):
            owner.setdefault(i, j)
        for i, p in enumerate(polys):
            groups[owner.get(i, 0)].extend(rings_of(p, region_right))
    return [g for g in groups if g]


def part_rings(reg, geoms: list, region_right: bool, exteriors=True) -> list[list]:
    """Anneaux de géométries successives (passes) rangés par forme de la
    région : pour chaque partie, [(indice de la géométrie, anneaux)] dans
    l'ordre des géométries ; chaque polygone rattaché à la partie qui
    contient son premier point. Une seule forme : tout dans un groupe.
    `exteriors` : celui de rings_of, ou une liste (un par géométrie)."""
    parts = [p for p in getattr(reg, 'geoms', [reg]) if p.geom_type == 'Polygon' and not p.is_empty]
    each = exteriors if isinstance(exteriors, list) else [exteriors] * len(geoms)
    if len(parts) <= 1:
        return [[(k, rings_of(g, region_right, exteriors=each[k])) for k, g in enumerate(geoms)]]
    import shapely
    tree = shapely.STRtree(parts)
    groups: list[list] = [[] for _ in parts]
    for k, g in enumerate(geoms):
        polys = [p for p in getattr(g, 'geoms', [g]) if p.geom_type == 'Polygon' and not p.is_empty]
        if not polys:
            continue
        src, dst = tree.query(shapely.points([p.exterior.coords[0] for p in polys]), predicate='intersects')
        owner: dict = {}
        for i, j in zip(src.tolist(), dst.tolist()):
            owner.setdefault(i, j)
        mine: dict = {}
        for i, p in enumerate(polys):
            mine.setdefault(owner.get(i, 0), []).extend(rings_of(p, region_right, exteriors=each[k]))
        for j, rings in mine.items():
            groups[j].append((k, rings))
    return [g for g in groups if g]


class _RingTable:
    """Les anneaux de tous les polygones d'une région, leurs points lus d'un seul coup : ce que `rings_of` rend polygone
    par polygone (points de deux nombres : les régions du calcul n'ont pas de Z)."""

    def __init__(self, geom):
        import numpy as np
        import shapely
        polys = shapely.get_parts(geom)
        self.polys = polys = polys[(shapely.get_type_id(polys) == 3) & ~shapely.is_empty(polys)]
        self.rings, owner = shapely.get_rings(polys, return_index=True)
        self.xy = shapely.get_coordinates(self.rings)
        self.at = np.r_[0, np.cumsum(shapely.get_num_coordinates(self.rings))].tolist()
        self.outer = np.searchsorted(owner, np.arange(len(polys) + 1)).tolist()    # polygone → son premier anneau
        self.ccw = shapely.is_ccw(self.rings).tolist()

    def starts(self):
        """Le premier point du contour extérieur de chaque polygone."""
        import shapely
        return shapely.get_point(self.rings[self.outer[:-1]], 0)

    def ring(self, r: int):
        """Les points de l'anneau `r`."""
        return self.xy[self.at[r]:self.at[r + 1]]

    def turned(self, i: int, region_on_right: bool, exteriors) -> list:
        """`rings_of` du polygone `i`, un tableau par anneau."""
        outer = exteriors if isinstance(exteriors, bool) else \
            not exteriors.covers(self.polys[i].representative_point())
        first = self.outer[i]
        return [self.ring(r)[::-1] if (self.ccw[r] == (r == first)) == region_on_right else self.ring(r)
                for r in range(first if outer else first + 1, self.outer[i + 1])]


def nested_rings(reg, geoms: list, region_right: bool, exteriors=True, here=None) -> list[list]:
    """Comme part_rings, pour des retraits successifs usinés du centre vers le bord, dans l'ordre relevé dans TE13 : chaque polygone après ceux
    qu'il contient, une branche finie avant la suivante. Quatre coins qui restent au-delà de l'axe d'une bande ne sont plus parcourus tour à tour
    à chaque retrait. Rend, pour chaque partie de la région, [(indice de la géométrie, anneaux)] dans l'ordre d'usinage."""
    import numpy as np
    import shapely
    each = exteriors if isinstance(exteriors, list) else [exteriors] * len(geoms)
    levels = [_RingTable(g) for g in geoms]
    kids: dict = {}
    roots: list = []
    prev_k, prev_tree = None, None
    for k, table in enumerate(levels):
        polys = table.polys
        if not len(polys):
            continue
        if prev_tree is None:
            roots += [(k, i) for i in range(len(polys))]
        else:
            src, dst = prev_tree.query(table.starts(), predicate='intersects')
            parent: dict = {}
            for a, b in zip(src.tolist(), dst.tolist()):
                parent.setdefault(a, b)
            for i in range(len(polys)):
                if i in parent:
                    kids.setdefault((prev_k, parent[i]), []).append((k, i))
                else:
                    roots.append((k, i))
        prev_k, prev_tree = k, shapely.STRtree(polys)
    parts = [p for p in getattr(reg, 'geoms', [reg]) if p.geom_type == 'Polygon' and not p.is_empty]
    by_part: dict = {}
    if len(parts) <= 1:
        by_part[0] = roots
    elif roots:
        first = {k: levels[k].starts() for k in {k for k, _i in roots}}
        src, dst = shapely.STRtree(parts).query(np.array([first[k][i] for k, i in roots], dtype=object),
                                                predicate='intersects')
        owner: dict = {}
        for a, b in zip(src.tolist(), dst.tolist()):
            owner.setdefault(a, b)
        for n, node in enumerate(roots):
            by_part.setdefault(owner.get(n, 0), []).append(node)

    def nearest(c, pos):
        d = np.sum((c - pos) ** 2, axis=1)
        i = int(np.argmin(d))
        return float(d[i]), c[i]

    groups = []
    for j in sorted(by_part):
        if not by_part[j]:
            continue
        out = []
        k, i = by_part[j][0]
        pos = np.array(here[:2], dtype=float) if here is not None else levels[k].ring(levels[k].outer[i])[0]
        stack = [[(None, None), list(by_part[j])]]
        while stack:
            node, rest = stack[-1]
            if rest:
                pick = 0
                if len(rest) > 1:
                    pick = min(range(len(rest)), key=lambda t: nearest(
                        levels[rest[t][0]].ring(levels[rest[t][0]].outer[rest[t][1]]), pos)[0])
                child = rest.pop(pick)
                stack.append([child, list(kids.get(child, ()))])
                continue
            stack.pop()
            if node[0] is None:
                continue
            table = levels[node[0]]
            rings = table.turned(node[1], region_right, each[node[0]])
            placed = []
            while rings:                                  # dans le polygone : l'anneau le plus près d'abord
                found = [nearest(c, pos) for c in rings]
                pick = min(range(len(rings)), key=lambda t: found[t][0])
                pos = found[pick][1]
                placed.append(list(zip(*(v.tolist() for v in rings.pop(pick).T))))
            if placed:
                out.append((node[0], placed))
        groups.append(out)
    return groups


def order_groups(groups: list[list], here) -> list[list]:
    """Groupes d'anneaux pris au plus proche voisin (départ de leur premier
    anneau), depuis `here`."""
    if len(groups) <= 1:
        return groups
    marks = [([(g[0][0][0], g[0][0][1], i)], False) for i, g in enumerate(groups)]
    return [groups[c[0][0][2]] for c in order_chains(marks, here)]


def concentric(geom, step: float, tol: float, limit: int = 10000) -> list:
    """Région de centres d'outil et ses retraits successifs de `step` (chacun
    pris sur la région d'origine), du bord vers le centre."""
    if geom.is_empty:
        return []
    qs = _quad_segs(max(step, tol), tol)
    return erosions(geom, [k * step for k in range(limit)], qs, lambda g: simplify_parts(g, tol / 2))


#: pointe de mémoire d'un retrait GEOS d'une forme, mesurée un retrait à la fois (17/12 ; formes de 5 000 à 49 000
#: points, retraits de 0,25 à 20 mm) : elle croît avec les points et la distance (0,6 à 1,1 Ko par point à 1 mm), puis
#: plafonne quand le retrait a mangé la forme (au plus 4,7 Ko par point sur un bord dense, 130 Mo sur un bord
#: lâche). Estimée à `OFFSET_BYTES` par point et par mm, au plus `OFFSET_POINT` par point (au moins `OFFSET_FLOOR`)
OFFSET_BYTES = 2560
OFFSET_POINT = 5120
OFFSET_FLOOR = 160 * 2 ** 20
#: au moins … mm : les tampons du calcul lui-même
OFFSET_MIN = 0.25


def offset_peak(points: int, d: float) -> float:
    """Pointe estimée (octets) du retrait de `d` d'une forme de `points` points."""
    return min(OFFSET_BYTES * points * max(OFFSET_MIN, abs(d)), max(OFFSET_POINT * points, OFFSET_FLOOR))


def erode_each(geom, dists, qs: int) -> list:
    """[erode(geom, d, qs) pour d dans dists] — la même région, ses parties peut-être dans un autre ordre : pour
    savoir si un trajet y tient (`within_test`), pas pour en tirer des anneaux. Plusieurs formes : chaque forme (ou
    groupe de petites formes, au plus `ERODE_CHECK` points × mm) à chaque distance est un calcul à part, les plus
    longs d'abord, autant à la fois que la mémoire disponible en permet (`workers.pmap_room`). `erode` fait d'un seul
    calcul toute une région d'au plus `MANY_PARTS` formes, une distance par fil : 28 gravures prenaient plus de 10 Go
    (16/12). Une seule forme : comme avant, une distance par fil, sans compter (sa pointe réelle est bien en deçà de
    l'estimation, et la compter la ralentissait 2 à 3 fois, 17/12)."""
    import numpy as np
    import shapely
    from ..core import workers
    parts = shapely.get_parts(geom)
    parts = parts[(shapely.get_type_id(parts) == 3) & ~shapely.is_empty(parts)]
    dists = list(dists)
    out: list = [None] * len(dists)
    whole = [i for i, d in enumerate(dists) if d < 0 or len(parts) < 2]
    for i, g in zip(whole, workers.pmap(lambda i: erode(geom, dists[i], qs), whole)):
        out[i] = g
    split = sorted(set(range(len(dists))) - set(whole))
    size = shapely.get_num_coordinates(parts)
    many = shapely.get_num_interior_rings(parts) >= HOLES_SPLIT
    jobs = []                                            # (distance, formes voisines, temps estimé, pointe estimée)
    for i in split:
        w = max(OFFSET_MIN, dists[i])
        group: list = []
        total = 0
        for j in range(len(parts)):
            if group and (total + int(size[j])) * w > ERODE_CHECK:
                jobs.append((i, group))
                group, total = [], 0
            group.append(j)
            total += int(size[j])
        jobs.append((i, group))
    jobs = [(i, js, max(OFFSET_MIN, dists[i]) * int(size[js].sum()), offset_peak(int(size[js].max()), dists[i]))
            for i, js in jobs]
    jobs.sort(key=lambda job: job[2], reverse=True)      # les plus longs d'abord : les fils finissent ensemble

    def piece(job):
        i, js = job[:2]
        d = dists[i]
        heavy = [j for j in js if many[j] and d >= HOLES_SPLIT_D]
        light = [j for j in js if not (many[j] and d >= HOLES_SPLIT_D)]
        got = dict(zip(light, shapely.buffer(parts[light], -d, quad_segs=qs))) if light else {}
        got.update((j, _erode_one(parts[j], d, qs)) for j in heavy)
        return got
    pieces: dict = {}
    for job, got in zip(jobs, workers.pmap_room(piece, jobs, lambda job: job[3])):
        pieces.update(((job[0], j), g) for j, g in got.items())

    def join(i):                                         # dans l'ordre de `_erode_parts` : sans, puis avec beaucoup
        heavy = many if dists[i] >= HOLES_SPLIT_D else np.zeros(len(parts), dtype=bool)        # de trous
        got = [pieces.pop((i, j)) for j in [*np.flatnonzero(~heavy), *np.flatnonzero(heavy)]]
        return drop_splinters(_polys(np.array(got, dtype=object)), geom, -dists[i], qs)
    for i, g in zip(split, workers.pmap(join, split)):
        out[i] = g
    return out


def inscribed_radii(geom, tol: float = 0.01):
    """(parties polygonales de la région, rayon du plus grand disque qui
    tient dans chacune, majoré de 2 × `tol`) : un retrait plus grand que le
    rayon d'une partie la fait disparaître. Rayons None si incalculables."""
    import numpy as np
    import shapely
    from ..core import workers
    parts = shapely.get_parts(geom)
    parts = parts[(shapely.get_type_id(parts) == 3) & ~shapely.is_empty(parts)]
    try:
        cuts = _slices(shapely.get_num_coordinates(parts), 2000)
        got = workers.pmap(lambda c: shapely.length(shapely.maximum_inscribed_circle(parts[c[0]:c[1]], tol)), cuts)
        radii = np.concatenate(got) + 2 * tol if len(parts) else []
    except Exception:                                    # shapely sans cercle inscrit, géométrie exotique
        radii = None
    return parts, radii


def inscribed_radius(geom, tol: float = 0.01) -> float:
    """Rayon du plus grand disque qui tient dans la région (majoré) : tout
    retrait plus grand est vide. Infini si incalculable."""
    _parts, radii = inscribed_radii(geom, tol)
    if radii is None:
        return math.inf
    return float(max(radii)) if len(radii) else 0.0


#: région d'au plus … points : ses retraits se font sur place (24/12 : 100 poches d'une lettre, un quart du calcul
#: passait à attendre les fils)
FEW_POINTS = 1000


def _few_points(geom) -> bool:
    import shapely
    return int(shapely.get_num_coordinates(geom)) <= FEW_POINTS


def erosions(geom, dists, qs: int, then=None) -> list:
    """Retraits successifs de `geom` aux distances croissantes `dists`
    (0 : la région elle-même), jusqu'au premier vide exclu ; calculés par
    paquets sur les fils de calcul (core.workers), tous pris sur `geom`
    (forme par forme : la pointe d'un fil est celle d'une forme). `then(g)` :
    rendu à la place de chaque retrait, libéré aussitôt (sa simplification).
    Seules les parties assez larges pour un retrait sont retirées (les
    lettres fines d'un grand dessin disparaissent dès les premiers ; un
    retrait au-delà du vide, lent, n'est jamais demandé)."""
    import shapely
    from ..core import workers
    parts, radii = inscribed_radii(geom)
    if radii is None:
        def at(d):
            return erode(geom, d, qs)
        reach = math.inf
    else:
        reach = float(max(radii)) if len(radii) else 0.0

        def at(d):                                       # parties disjointes : retrait de la réunion = réunion des retraits
            alive = parts[radii > d]
            if len(alive) == 0:
                return _polys(alive)
            return _erode_parts(alive, d, qs)
    out = []
    dists = [d for d in dists if d < reach]
    batch = 1 if _few_points(geom) else max(1, workers.count())      # (un par un : arrêt au premier vide)

    def one(d):
        g = geom if d <= 0 else at(d)
        return None if g.is_empty else g if then is None else then(g)
    for i in range(0, len(dists), batch):
        progress.check()
        for g in workers.pmap(one, dists[i:i + batch]):
            if g is None:
                return out
            out.append(g)
    return out


def ramp_floor(em: Emitter, rings: list, allowed, z_from: float, z: float, angle: float) -> None:
    """Entrée dans un fond, relevée dans TE13 : en rampe le long de ses anneaux, aller et retour, pour revenir au départ à la cote z. Chemin trop court
    pour que la rampe ait un sens (plus de 16 allers-retours) : rien, l'outil plongera."""
    from shapely.geometry import LineString
    inside = within_test(allowed)
    spts = [tuple(p[:2]) for p in _start_nearest(rings[0], True, em.pos)]
    for pts in rings[1:]:
        pts = _start_nearest(pts, True, spts[-1])
        if not inside(LineString([spts[-1], pts[0][:2]])):
            break
        spts.extend(tuple(p[:2]) for p in pts)
    sabs = _cum(spts)
    if sabs[-1] * 32 < (z_from - z) / math.tan(math.radians(angle)):
        return
    if em.pos is not None and em.pos[2] <= z_from + 1e-9 and inside(LineString([em.pos[:2], spts[0]])):
        em.feed(spts[0][0], spts[0][1], em.pos[2])
    else:
        em.travel(*spts[0])
    _ramp_open(em, spts, sabs, z_from, z, angle, walk=False)


def rings_by_piece(centers, shells: list, region_right: bool) -> list:
    """[(morceau de `centers`, ses anneaux)], les anneaux de `shells` (`concentric`) du bord vers le centre."""
    import shapely
    pieces = [p for p in getattr(centers, 'geoms', [centers]) if p.geom_type == 'Polygon' and not p.is_empty]
    if not pieces:
        return []
    groups: list = [[] for _p in pieces]
    near = shapely.STRtree(pieces)
    for shell in shells:
        polys = [p for p in getattr(shell, 'geoms', [shell]) if p.geom_type == 'Polygon' and not p.is_empty]
        if polys:
            owners = near.nearest(shapely.points([list(p.representative_point().coords)[0] for p in polys]))
            for p, k in zip(polys, owners.tolist()):
                groups[k].extend(rings_of(p, region_right))
    return [(p, g) for p, g in zip(pieces, groups) if g]


def _rest(doc, setup, op, tool, tp, em, here) -> None:
    """Reste matière : ce que l'outil passé avant (`ref_tool_id`, plus gros)
    n'a pas pu enlever — coins, parties étroites — repris avec cet outil."""
    ref = setup.tool(op.ref_tool_id)
    if ref is None or ref.radius_at(abs(op.depth)) <= tool.radius_at(abs(op.depth)):
        tp.warnings.append('reste matière : choisir l\'outil passé avant, plus gros que celui-ci')
        return
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    tol = setup.tolerance
    reg = region(geoms, tol)
    if reg.is_empty:
        tp.warnings.append('reste matière : aucun contour fermé')
        return
    depth = abs(op.depth)
    R, r = ref.radius_at(depth), tool.radius_at(depth)
    qs = _quad_segs(max(r, tol), tol)
    frames0 = frames_of(reg) if getattr(op, 'finish_skip_frame', False) else None   # (avant d'ôter le cadre)
    relief = relief_parts(op, reg)                       # relief : seulement entre le passage de l'outil d'avant et
    if relief is not None:                               # les formes (demande du 01/12)
        relief_notes(op, tp, 'reste matière')
    from . import gamme as G
    tps = G.chain_toolpaths(doc, setup, op) if relief is not None else []   # relief, dans une gamme : ce que les
    if tps:                                              # outils d'avant ont vraiment coupé (leurs parcours), pas
        core, done = None, G.cut_of(tps, setup, -depth, tol)   # leurs poches entières (relief7)
    else:
        core = erode(reg, R + op.stock, qs)              # les centres de l'outil d'avant
        done = core.buffer(R, quad_segs=qs)              # vidé par l'outil d'avant
    rest = without_slivers(reg.buffer(-op.stock, quad_segs=qs).difference(done))
    band = None
    if relief is not None:                               # la plus large des bandes des outils d'avant (relief7)
        reach = max([R + op.stock] + G.earlier_lines(setup, op, 0.0, op.stock)) + 1e-6
        band = relief[2].buffer(reach, quad_segs=qs)     # (une fois : la reprise et la règle du disque)
        rest = relief_rest(rest, relief, reach, reach if tps else op.stock, tol, qs, band)   # (derrière ce qu'un
    allowed = erode(reg, r + op.stock, qs)               # outil a coupé, le reste touche sa coupe, plus les formes)
    if relief is not None:                               # relief : le disque de l'outil tient dans la bande des outils
        if tps:                                          # d'avant, ou dans ce qu'ils ont coupé
            swept = done
        else:                                            # (hors gamme : le passage de l'outil d'avant le long des
            along = core.intersection(relief[2].buffer(R + op.stock + tol, quad_segs=qs))   # formes)
            swept = along.buffer(R, quad_segs=qs)
        allowed = relief_inside(allowed, relief, relief_room(band, swept), r, qs)
    centers = allowed.intersection(rest.buffer(r, quad_segs=qs))
    if rest.is_empty or centers.is_empty:
        tp.warnings.append('reste matière : rien à reprendre (ou outil trop gros pour les restes)')
        return
    # la distance entre passes de l'opération (ligne de gamme : Stepover_i de TE), sinon celle de l'outil ; au plus 90 % du
    # diamètre (au-delà, des crêtes resteraient entre les passes)
    step = float(getattr(op, 'stepover_mm', 0.0) or 0.0)
    step = step if step > 0 else (tool.stepover or 0.4) * tool.diameter
    step = max(0.02, min(step, 0.9 * tool.diameter))
    shells = concentric(centers, step, tol)
    region_right = not op.climb
    if getattr(op, 'gamme_rule', 0) >= 885:               # relevé dans TE13 : chaque coin à la suite, l'outil remonte de l'un à l'autre
        groups = rings_by_piece(centers, shells, region_right)
        frames = frames0                                  # ceux de la région d'origine (un îlot à trous n'en est pas)
        if frames is not None and relief is None:         # relevé dans TE13 : les angles du cadre ignoré ne sont
            # pas repris (relief : rien le long du cadre de toute façon, `relief_rest`)
            import shapely
            rim = shapely.union_all([p.exterior for p in getattr(frames, 'geoms', [frames])]).buffer(R + r + op.stock)
            groups = [g for g in groups if not (frames.covers(g[0]) and rim.covers(g[0]))]
        marks = [([(g[1][0][0][0], g[1][0][0][1], i)], False) for i, g in enumerate(groups)]
        picked = [groups[c[0][0][2]] for c in order_chains(marks, here)]
        zs = op_levels(op, tool)                          # « Profondeurs des passes » comprises (25/12)
        angle = ramp_angle_of(op) if op.ramp else None
        # MODE_MULTIPASSE de TE : Global, chaque passe sur tous les coins ; sinon, chaque coin jusqu'au fond
        visits = [(g, k) for k in range(len(zs)) for g in picked] if getattr(op, 'pass_order', 'poche') == 'global' else             [(g, k) for g in picked for k in range(len(zs))]
        for (piece, order), k in visits:
            allowed_here = piece.buffer(1e-6)
            if angle:
                ramp_floor(em, order[::-1], allowed_here, zs[k - 1] if k else 0.0, zs[k], angle)
            mill_rings(em, order[::-1], zs, allowed_here, only={k})
    else:
        order = [pts for s in reversed(shells) for pts in rings_of(s, region_right)]
        mill_rings(em, order, op_levels(op, tool), allowed.buffer(1e-6), ramp_angle_of(op) if op.ramp else None)
    left = area_outside(rest, centers.buffer(r))
    if left > 0.01:
        tp.warnings.append(f'reste matière : {left:.2f} mm² hors de portée de cet outil (coins à son rayon)')


class _Crowd:
    """Découpe 3D extérieure de plusieurs pièces. Le décalage d'une pièce seule ignore ses voisines : à moins de
    deux rayons du cône (à la cote de la passe), l'outil qui tournait autour de l'une entamait l'autre (deux carrés
    à 0,6 mm, cône de 60° à 1 mm de profondeur — 0,18 mm au fond et 0,75 mm en surface dans la voisine). Là, le
    décalage est celui de toute la région : les pièces trop proches sont contournées ensemble, comme au détourage,
    une seule fois. Aux cotes où le cône passe entre elles, et pour une pièce isolée, rien ne change.
    Ordre : un contour commun n'est usiné qu'après toutes les passes plus hautes de chacune des pièces qu'il
    entoure (celles de la voisine comprises, qui n'a pas encore été prise) — sinon il serait fait à pleine matière
    autour d'elle, d'un coup à sa cote (outil fin cassé)."""

    def __init__(self, reg, comps: list, levels: list, tol: float):
        import shapely
        self.reg, self.comps, self.tol = reg, comps, tol
        self.levels = levels                             # [(cote, rayon du cône à cette cote)], de haut en bas
        self.rank = {id(c): i for i, c in enumerate(comps)}
        self.index = {z: k for k, (z, _r) in enumerate(levels)}
        self.tree = shapely.STRtree(comps)
        self.gaps: dict = {}                             # rang de la pièce → distance à sa plus proche voisine
        self.blobs: dict = {}                            # rang de cote → (parties du décalage de la région,
        #                                                  pièces de chaque partie, parties de chaque pièce)
        self.done: set = set()                           # (rang de cote, rang de la partie) déjà contournées
        self.reached = [0] * len(comps)                  # par pièce : nombre de cotes faites, depuis le haut
        self.merged: set = set()                         # pièces contournées avec une voisine à une cote au moins

    def gap(self, ci: int) -> float:
        """Distance de la pièce `ci` à sa plus proche voisine."""
        if ci not in self.gaps:
            _i, dist = self.tree.query_nearest(self.comps[ci], exclusive=True, return_distance=True,
                                               all_matches=False)
            self.gaps[ci] = float(dist[0]) if len(dist) else math.inf
        return self.gaps[ci]

    def take(self, comp, z: float):
        """La passe de `comp` à la cote `z`. None : aucune voisine dans le passage du cône, pas encore faite — le
        calcul d'une pièce seule, à l'identique. Sinon les contours [(forme décalée, cote)] à usiner, dans cet
        ordre : les passes plus hautes des voisines, puis le contour commun (liste vide : déjà fait)."""
        ci, k = self.rank[id(comp)], self.index[z]
        if self.reached[ci] > k:
            return []
        out: list = []
        if self.gap(ci) >= 2 * self.levels[k][1]:
            out = None
        else:
            self._join(ci, k, out)
        self.reached[ci] = k + 1
        return out

    def _upto(self, ci: int, k: int, out: list) -> None:
        """Ajoute à `out` les passes que la pièce `ci` attend encore au-dessus de la cote de rang `k`."""
        while self.reached[ci] < k:
            j = self.reached[ci]
            z, r = self.levels[j]
            if self.gap(ci) >= 2 * r:
                out.append((buffer_checked(self.comps[ci], r, _quad_segs(max(r, self.tol), self.tol)), z))
            else:
                self._join(ci, j, out)
            self.reached[ci] = j + 1

    def _join(self, ci: int, k: int, out: list) -> None:
        """Ajoute à `out` le contour commun de la pièce `ci` et de ses voisines à la cote de rang `k`, précédé de
        ce que ses voisines attendent encore au-dessus ; rien s'il est déjà fait."""
        z, r = self.levels[k]
        if k not in self.blobs:
            whole = buffer_checked(self.reg, r, _quad_segs(max(r, self.tol), self.tol))
            parts = [p for p in getattr(whole, 'geoms', [whole]) if not p.is_empty]
            # les pièces de chaque partie, relevées une fois (avant : chaque pièce cherchait sa partie, et un
            # contour commun géant était parcouru en entier à chaque pièce et à chaque cote)
            inside = [[int(m) for m in self.tree.query(p, predicate='intersects')] for p in parts]
            owner: list = [[] for _c in self.comps]
            for i, ms in enumerate(inside):
                for m in ms:
                    owner[m].append(i)
            self.blobs[k] = (parts, inside, owner)
        parts, inside, owner = self.blobs[k]
        for i in owner[ci]:
            if (k, i) in self.done:
                continue
            self.done.add((k, i))
            for m in inside[i]:
                self.merged.add(m)
                if m != ci:
                    self._upto(m, k, out)
            out.append((parts[i], z))


class _PullGuard:
    """Découpe 3D : un tiré d'angle reste-t-il dans la chute ? La pointe d'un angle aigu est loin de son sommet
    (rayon / sin(θ / 2)) : au-delà d'une autre paroi ou d'une pièce voisine, le tiré l'entamait à la cote la plus
    basse (09/12 : le contre-poinçon d'un A en découpe intérieure, tiré au pied à 2,5 mm de son sommet, 0,5 mm hors
    de la lettre). Contrôle continu : entre deux jalons de la course (centre, rayon du cône en surface), tout ce que
    le cône balaie — l'enveloppe convexe des deux disques, le rayon variant en ligne droite de l'un à l'autre.
    Dehors : rien de balayé ne touche une pièce ; dedans : tout reste dans la forme vidée. Un tiré juste est tangent
    aux deux parois de son angle : `margin` de jeu."""

    def __init__(self, comps: list, exterior: bool, tol: float):
        import shapely
        self.tree = shapely.STRtree(comps) if exterior else None
        self.margin = 2.0 * tol
        self.skipped = 0
        self.short = 0                                   # … dont ceux d'un cône plus court que la profondeur

    def free(self, comp, discs) -> bool:
        """`discs` : les jalons [(x, y, rayon)] de la course, dans l'ordre (deux au moins)."""
        import shapely
        xs, ys, rs = zip(*discs)                         # (un rayon sous le jeu : un point, pas un disque vide)
        rs = [max(r - self.margin, 1e-6) for r in rs]
        n = len(rs) - 1
        if n > 1 and all(abs(v[i] - (v[0] + (v[n] - v[0]) * i / n)) <= 1e-9
                         for v in (xs, ys, rs) for i in range(1, n)):
            # centres et rayons en ligne droite (cône entier) : l'enveloppe des deux disques des bouts est
            # exactement ce que balaient tous les jalons — deux suffisent
            xs, ys, rs = (xs[0], xs[n]), (ys[0], ys[n]), [rs[0], rs[n]]
        if self.tree is not None and not len(self.tree.query(shapely.LineString(list(zip(xs, ys))),
                                                             predicate='dwithin', distance=max(rs))):
            return True                                  # aucune pièce à portée de la course : rien à construire
        ds = shapely.buffer(shapely.points(xs, ys), rs, quad_segs=32)
        if len(ds) == 2:                                 # une seule enveloppe : celle des sommets des deux disques
            swept = shapely.convex_hull(shapely.geometrycollections(ds))
            hit = len(self.tree.query(swept, predicate='intersects')) > 0 if self.tree is not None else \
                not comp.covers(swept)
            self.skipped += hit
            return not hit
        swept = shapely.union_all(shapely.convex_hull(shapely.union(ds[:-1], ds[1:])))
        if self.tree is not None:
            hit = len(self.tree.query(swept, predicate='intersects')) > 0
        else:
            hit = not comp.covers(swept)
        self.skipped += hit
        return not hit


def _decoupe3d(doc, setup, op, tool, tp, em, here) -> None:
    """Découpe 3D : à chaque passe, décalage du rayon du cône à cette
    profondeur — le bord du dessus suit le contour, le flanc prend l'angle
    de l'outil (chanfrein)."""
    if op.side == 'sur':
        _gravure(doc, setup, op, tool, tp, em, here)
        return
    if tool.kind != 'conique':
        tp.warnings.append('découpe 3D : outil conique attendu (sinon détourage ordinaire)')
    if has_tabs(op):
        tp.warnings.append('découpe 3D : pontets non gérés')
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    tol = setup.tolerance
    reg = region(geoms, tol)
    if reg.is_empty:
        tp.warnings.append('découpe 3D : aucun contour fermé')
        return
    region_right = op.climb if op.side == 'exterieur' else not op.climb
    zs = op_levels(op, tool)
    comps = [g for g in getattr(reg, 'geoms', [reg]) if not g.is_empty]
    pos = here
    picker = NearestPicker(comps)
    crowd = _Crowd(reg, comps, [(z, tool.radius_at(-z) + op.stock) for z in zs], tol) \
        if op.side == 'exterieur' and len(comps) > 1 else None                          # pièces voisines (09/12)
    guard = _PullGuard(comps, op.side == 'exterieur', tol) \
        if getattr(op, 'corner_pull', False) or getattr(op, 'foot_pull', False) else None
    for ci in range(len(comps)):
        if ci % 16 == 0:
            progress.step(ci, len(comps))
        comp = picker.pop(pos)
        prev_r = None
        for z in zs:
            r = tool.radius_at(-z) + op.stock
            ahead = crowd.take(comp, z) if crowd is not None else None
            if ahead is not None:                        # une voisine dans le passage du cône à cette cote : le
                for gj, zj in ahead:                     # décalage de toute la région, une fois, après les passes
                    for pts in [p for p, _c in order_chains(     # plus hautes des voisines ; ou cote déjà faite
                            [(p, True) for p in rings_of(gj.simplify(tol / 2), region_right)], em.pos or pos)]:
                        cut_chain(em, pts, True, [zj], ramp=op.ramp, ramp_angle=ramp_angle_of(op))
                prev_r = None
                continue
            g = buffer_checked(comp, r if op.side == 'exterieur' else -r, _quad_segs(max(r, tol), tol))
            if g.is_empty:
                tp.warnings.append(f'découpe 3D : forme trop petite à {-z:.2f} mm de profondeur')
                break
            for pts in [p for p, _c in order_chains([(p, True) for p in rings_of(g.simplify(tol / 2), region_right)],
                                                    em.pos or pos)]:
                near = em.pos is not None and em.pos[2] < 0 and prev_r is not None and \
                    math.dist(em.pos[:2], pts[0][:2]) <= 3 * abs(r - prev_r) + 0.05
                if near:
                    em.feed(pts[0][0], pts[0][1], em.pos[2])    # petit pas latéral côté chute
                    cut_chain_here(em, pts, z)
                else:
                    cut_chain(em, pts, True, [z], ramp=op.ramp, ramp_angle=ramp_angle_of(op))
            prev_r = r
        if getattr(op, 'corner_pull', False) and tool.kind == 'conique' and 0 < tool.angle < 180 and zs:
            # tirés d'angle : de la cote la plus basse, le long de la bissectrice, jusqu'à ce que le
            # cône touche le sommet de l'angle à la surface
            t = math.tan(math.radians(tool.angle) / 2)
            z_low = zs[-1]
            n_pull = 0
            for v, b, ang in corner_pulls(comp, op.side == 'exterieur', float(op.corner_pull_angle or 135.0)):
                s2 = math.sin(ang / 2)
                r_low = tool.radius_at(-z_low) + op.stock
                d0, d1 = r_low / s2, (tool.tip / 2 + op.stock) / s2
                if d0 - d1 < 1e-3:
                    continue
                if not guard.free(comp, [(v[0] + b[0] * d, v[1] + b[1] * d,     # (rayon réel du cône en surface,
                                          tool.radius_at(-z_low * (d - d1) / (d0 - d1)) + op.stock)   # à la cote de
                                         for d in (d0 + (d1 - d0) * k / 16 for k in range(17))]):   # ce point du tiré)
                    # (à mi-course, un cône plus court que la profondeur est plus large que la pente du tiré)
                    guard.short += tool.radius_at(-z_low / 2) + op.stock > (d0 + d1) / 2 * s2 + 1e-6
                    continue
                em.travel(v[0] + b[0] * d0, v[1] + b[1] * d0)
                em.plunge(z_low)
                steps = max(2, int(math.ceil((d0 - d1) / 0.2)))
                for kk in range(1, steps + 1):
                    d = d0 + (d1 - d0) * kk / steps
                    em.feed(v[0] + b[0] * d, v[1] + b[1] * d, z_low * (d - d1) / (d0 - d1))
                above = min(max(0.0, float(getattr(op, 'corner_pull_z', 0.0) or 0.0)), em.safe)
                if above > 0 and z_low < 0:              # toujours dans la pente, hors de la matière : les copeaux s'évacuent
                    d = d1 + above * (d0 - d1) / z_low
                    em.feed(v[0] + b[0] * d, v[1] + b[1] * d, above)
                em.retract()
                n_pull += 1
            if n_pull:
                tp.warnings.append(f'découpe 3D : {n_pull} tiré(s) d\'angle')
        if getattr(op, 'foot_pull', False) and tool.kind == 'conique' and 0 < tool.angle < 180 and zs:
            # tiré d'angle au pied : à la cote la plus basse, de l'arc du coin jusqu'au sommet du
            # décalage à onglet — le pied du flanc devient vif (poinçons)
            z_low = zs[-1]
            r_low = tool.radius_at(-z_low) + op.stock
            n_foot = 0
            for v, b, ang in corner_pulls(comp, op.side == 'exterieur', float(op.foot_pull_max or 135.0),
                                          min_angle=float(op.foot_pull_min or 0.0), part=True):
                s2 = math.sin(ang / 2)
                d0, d1 = r_low, r_low / s2
                if d1 - d0 < 1e-3:
                    continue
                if not guard.free(comp, [(v[0] + b[0] * d, v[1] + b[1] * d, r_low) for d in (d0, d1)]):
                    continue
                em.travel(v[0] + b[0] * d0, v[1] + b[1] * d0)
                em.plunge(z_low)
                em.feed(v[0] + b[0] * d1, v[1] + b[1] * d1, z_low)
                em.feed(v[0] + b[0] * d0, v[1] + b[1] * d0, z_low)
                em.retract()
                n_foot += 1
            if n_foot:
                tp.warnings.append(f'découpe 3D : {n_foot} tiré(s) d\'angle au pied')
        if em.pos is not None:
            pos = em.pos
    if crowd is not None and crowd.merged:
        tp.warnings.append(f'découpe 3D : {len(crowd.merged)} pièce(s) trop proche(s) de leur voisine — contournées '
                           'ensemble là où le cône ne passe pas entre elles')
    if guard is not None and guard.skipped > guard.short:
        tp.warnings.append(f'découpe 3D : {guard.skipped - guard.short} tiré(s) d\'angle non usiné(s) : le cône y '
                           'sortirait de la chute (autre paroi ou pièce voisine trop proche)')
    if guard is not None and guard.short:
        tp.warnings.append(f'découpe 3D : {guard.short} tiré(s) d\'angle non usiné(s) : le cône est plus court que '
                           'la profondeur, son corps mordrait les parois de l\'angle')


def corner_pulls(comp, exterior: bool, max_angle: float, min_seg: float = 0.05, min_angle: float = 0.0,
                 part: bool = False) -> list:
    """Angles où la découpe 3D doit « tirer » (TypeEdit : tiré d'angle au
    sommet) : sommets du contour où le côté chute fait un angle θ plus
    fermé que `max_angle` — angles rentrants de la pièce (découpe
    extérieure) ou saillants de la forme vidée (découpe intérieure). `part`
    : les angles saillants de la pièce (tiré d'angle au pied), d'au moins
    `min_angle`. Rend [(sommet, bissectrice unitaire vers la chute, θ en
    radians)]."""
    out = []
    rings = [comp.exterior] + list(comp.interiors)
    for k, ring in enumerate(rings):
        pts = list(ring.coords)[:-1]
        n = len(pts)
        if n < 3:
            continue
        area2 = sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(n))
        region_left = (area2 > 0) == (k == 0)              # la pièce (région) à gauche du sens du ring
        for i in range(n):
            a, v, b = pts[i - 1], pts[i], pts[(i + 1) % n]
            e1, e2 = (a[0] - v[0], a[1] - v[1]), (b[0] - v[0], b[1] - v[1])
            l1, l2 = math.hypot(*e1), math.hypot(*e2)
            if l1 < min_seg or l2 < min_seg:
                continue
            u1, u2 = (e1[0] / l1, e1[1] / l1), (e2[0] / l2, e2[1] / l2)
            ang = math.acos(max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1])))   # angle entre les arêtes
            d = (v[0] - a[0], v[1] - a[1])
            cross = d[0] * e2[1] - d[1] * e2[0]                 # virage : > 0 à gauche
            convex_region = (cross > 0) == region_left          # coin saillant de la région
            scrap_convex = (not convex_region) if exterior else convex_region
            wanted = (not scrap_convex) if part else scrap_convex
            if not wanted or not min_angle <= math.degrees(ang) < max_angle:
                continue
            bx, by = u1[0] + u2[0], u1[1] + u2[1]
            bn = math.hypot(bx, by)
            if bn < 1e-9:
                continue
            sg = -1.0 if part else 1.0                          # pièce saillante : la chute est à l'opposé
            out.append((v, (sg * bx / bn, sg * by / bn), ang))
    return out


def _pt(p):
    from shapely.geometry import Point
    return Point(p[0], p[1])


class NearestPicker:
    """Formes prises une à une au plus près d'un point (distance shapely ;
    à égalité, la première de la liste) — le même choix qu'un balayage de
    toutes les formes restantes, sans son coût quadratique : arbre STRtree
    interrogé dans un rayon qui double tant qu'il ne contient pas, avec
    une marge, la plus proche des formes restantes."""

    def __init__(self, geoms: list):
        import shapely
        self.geoms = list(geoms)
        self.used = [False] * len(self.geoms)
        self.left = len(self.geoms)
        self.tree = shapely.STRtree(self.geoms) if self.geoms else None
        if self.geoms:
            b = shapely.total_bounds(self.geoms)
            span = max(float(b[2] - b[0]), float(b[3] - b[1]), 1e-6)
            self.r0 = span / max(1.0, math.sqrt(len(self.geoms)))

    def pop(self, here):
        """La forme restante la plus proche de `here` (retirée)."""
        import shapely
        pt = shapely.Point(here[0], here[1])
        r = self.r0
        while True:
            cand = [i for i in self.tree.query(pt, predicate='dwithin', distance=r).tolist() if not self.used[i]]
            if cand:
                dist = shapely.distance(self.tree.geometries.take(cand), pt).tolist()
                d, i = min(zip(dist, cand))
                if d < r * (1 - 1e-9) - 1e-12 or len(cand) == self.left:     # sûre, ou toutes en lice
                    self.used[i] = True
                    self.left -= 1
                    return self.geoms[i]
            elif self.left == 0:
                raise IndexError('plus de formes')
            r *= 2


def cut_chain_here(em: Emitter, pts: list, z: float) -> None:
    """Contour fermé depuis la position courante (déjà à son départ)."""
    em.plunge(z)
    feed_along(em, pts, z)


def pierce_check(chains: list, reg, lead: tuple, pierce: float, tp) -> None:
    """Contrôle de perçage (TE, page 661) : un contour du dessin à moins de `pierce` du point d'entrée ou de sortie est signalé.
    `lead` : (entrée, sortie), ou une liste de ces couples, une par chaîne."""
    if pierce <= 0:
        return
    from shapely.geometry import Point
    edge = reg.boundary
    n = 0
    for k, chain in enumerate(chains):
        ld = lead[k] if isinstance(lead, list) else lead
        n += sum(1 for on, p in ((ld[0] > 0, chain[0]), (ld[1] > 0, chain[-1]))
                 if on and Point(p[:2]).distance(edge) < pierce - 1e-6)
    if n:
        tp.warnings.append(f"contrôle de perçage : {n} point(s) à moins de {pierce:g} mm d'un contour")


def _lead_sides(region) -> tuple:
    """(région, la même rentrée de 1 µm, élargie de 1 µm), préparées : une fois par opération, pas une fois par contour
    (300 lettres à entrée tangente : plus de dix minutes)."""
    import shapely
    memo = _SIDES.get()
    got = memo.get(id(region)) if memo is not None else None
    if got is None:
        got = region, region.buffer(-1e-3), region.buffer(1e-3)
        for g in got:
            shapely.prepare(g)
        if memo is not None:
            memo[id(region)] = got                       # (la région gardée avec : son id n'est pas repris)
    return got


def with_leads(ring: list, region, scrap_outside: bool, lead_in: float, lead_out: float, steps: int = 12, *,
               keep_start: bool = False, mode: str = 'arc', angle_in: float = 45.0, angle_out: float = 45.0,
               pierce: float = 0.0, transition: float = 0.0) -> list:
    """Anneau fermé précédé d'une entrée et suivi d'une sortie tangentes (quarts
    de cercle) du côté de la chute : hors de `region` si `scrap_outside`,
    dedans sinon. L'entrée part du point de perçage et rejoint le départ de
    l'anneau dans son sens ; la sortie le quitte dans le même sens.
    `keep_start` : le départ a été choisi, il reste là.
    `mode` (TE, page 661) : 'arc' (lead_in et lead_out : rayons), 'ligne' (longueurs ; `angle_in`, `angle_out` : avec le contour),
    'percage' (distances du perçage au contour ; goutte tangente à un cercle de rayon `pierce`, ou cercle de cette distance pour
    diamètre si elle est plus petite que le diamètre de perçage, ou si `pierce` est nul).
    `transition` (mode 'percage', relevé dans TE13 : son rayon de transition R) : la goutte est tangente à un cercle de ce rayon ;
    une distance de moins de 2 x R donne un arc de ce cercle, de cette corde (une demi-volte), sans droite."""
    import shapely
    from shapely.geometry import Point
    if len(ring) < 3:
        return list(ring)
    shapely.prepare(region)
    # départ au milieu du plus long côté : l'arc tient dans la chute (pas d'un coin)
    pts = [tuple(p[:2]) for p in ring]
    closed_ring = math.dist(pts[0], pts[-1]) < 1e-9
    if closed_ring and not keep_start:
        i = max(range(len(pts) - 1), key=lambda j: math.dist(pts[j], pts[j + 1]))
        if math.dist(pts[i], pts[i + 1]) > 1e-9:
            m = ((pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2)
            ring = [m] + pts[i + 1:-1] + pts[:i + 1] + [m]
    sx, sy = ring[0][:2]
    k = 1
    while k < len(ring) and math.dist(ring[k][:2], (sx, sy)) < 1e-9:
        k += 1
    if k >= len(ring):
        return list(ring)
    tx, ty = ring[k][0] - sx, ring[k][1] - sy
    d = math.hypot(tx, ty)
    tx, ty = tx / d, ty / d
    nx, ny = -ty, tx                                     # normale à gauche du sens de parcours
    eps = 1e-3
    left_inside = region.contains(Point(sx + nx * eps, sy + ny * eps))
    if left_inside == scrap_outside:                     # la chute est à droite
        nx, ny = -nx, -ny

    def quarter(r: float, entering: bool) -> list:
        cx, cy = sx + nx * r, sy + ny * r
        a_s = math.atan2(-ny, -nx)                       # le départ de l'anneau, vu du centre
        a_t = math.atan2(-ty if entering else ty, -tx if entering else tx)
        sweep = (a_s - a_t if entering else a_t - a_s)
        sweep = (sweep + math.pi) % (2 * math.pi) - math.pi
        a0 = a_t if entering else a_s
        return [(cx + r * math.cos(a0 + sweep * i / steps), cy + r * math.sin(a0 + sweep * i / steps))
                for i in range(steps + 1)]

    def straight(r: float, entering: bool) -> list:
        a = math.radians(max(1.0, min(90.0, float(angle_in if entering else angle_out))))
        along, side = r * math.cos(a), r * math.sin(a)
        if entering:
            return [(sx - tx * along + nx * side, sy - ty * along + ny * side), (sx, sy)]
        return [(sx, sy), (sx + tx * along + nx * side, sy + ty * along + ny * side)]

    def drop(r: float, entering: bool) -> list:
        # le cercle est tangent au contour au point de contact ; le perçage est à r de ce point, sur la normale : la droite
        # qui en part est tangente au cercle. r = 2 x rayon : le perçage est sur le cercle, et il n'y a plus de droite.
        rho = transition if transition > 0 else min(pierce, r / 2) if pierce > 0 else r / 2
        sigma = 1.0 if tx * ny - ty * nx > 0 else -1.0
        ox, oy = sx + nx * rho, sy + ny * rho
        an = math.atan2(ny, nx)
        if r < 2 * rho - 1e-9:                           # une demi-volte : un arc de corde r
            span = 2 * math.asin(r / (2 * rho))
            beta = math.pi - span
            hole = None                                  # le bout de l'arc, chacun le sien
        else:
            beta = math.acos(min(1.0, rho / (r - rho)))
            span = math.pi - beta
            hole = (sx + nx * r, sy + ny * r)
        n = 2 * steps
        if entering:
            arc = [(ox + rho * math.cos(an + sigma * (beta + span * i / n)), oy + rho * math.sin(an + sigma * (beta + span * i / n)))
                   for i in range(n)] + [(sx, sy)]
            if hole is None:
                return arc
            return [hole] + (arc if math.dist(hole, arc[0]) > 1e-9 else arc[1:])
        arc = [(sx, sy)] + [(ox + rho * math.cos(an + math.pi + sigma * span * i / n), oy + rho * math.sin(an + math.pi + sigma * span * i / n))
                            for i in range(1, n + 1)]
        return arc + ([hole] if hole is not None and math.dist(hole, arc[-1]) > 1e-9 else [])
    shape = {'ligne': straight, 'percage': drop}.get(mode, quarter)
    from shapely.geometry import LineString
    def fitting(r: float, entering: bool) -> list:
        """L'arc le plus grand (jusqu'à `r`) qui reste dans la chute : un
        jour étroit (entre deux lettres) ne doit pas faire mordre la pièce."""
        _region, inner, outer = _lead_sides(region)
        while r >= 0.05:
            arc = shape(r, entering)
            ls = LineString(arc)
            if (not inner.intersects(ls)) if scrap_outside else outer.contains(ls):
                return arc
            r *= 0.5
        return []
    out = [tuple(p[:2]) for p in ring]
    if lead_in > 0:
        out = fitting(lead_in, True)[:-1] + out
    if lead_out > 0:
        out = out + fitting(lead_out, False)[1:]
    return out


def _laser_cut(doc, setup, op, tool, tp, em, here) -> None:
    """Découpe laser : contour décalé du demi-faisceau (diamètre de l'outil), une passe."""
    if op.side == 'sur':
        _laser(doc, setup, op, tool, tp, em, here)
        return
    _contour(doc, setup, op, tool, tp, em, here, zs=[0.0] * _passes(op))   # contours fermés : tours répétés


def _laser_fill(doc, setup, op, tool, tp, em, here) -> None:
    """Gravure laser : remplissage par lignes parallèles (pas `resolution`,
    angle `hatch_angle`), en aller-retour ; contour en finition. Comme
    TauDrive : `laser_passes` passages, les lignes tournées de `hatch_step`
    à chacun (sinon les creux du premier guident le second et le fond sort
    strié), seconde nappe à +90° (`hatch_cross`), remplissage rentré de
    `hatch_inset` (le bord gravé tombe sur le contour malgré le demi-spot).
    Réglages de TauDrive, d'office comme avant : contour en tête de chaque
    passage, tel que dessiné — sens et départ, les mêmes à chaque passage
    (`contour_first`) —, première ligne sur le bord (`hatch_edge`),
    passage k descendu à −k × `laser_step` et marqué (`marks_passes`)."""
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    tol = setup.tolerance
    reg = region(geoms, tol)
    if reg.is_empty:
        tp.warnings.append('gravure laser : aucun contour fermé')
        return
    pitch = max(0.005, op.resolution or 0.1)
    zone = reg
    inset = abs(getattr(op, 'hatch_inset', 0.0) or 0.0)
    if inset > 0:
        rentre = erode(reg, inset, _quad_segs(inset, tol))
        zone = rentre if not rentre.is_empty else reg    # forme trop fine : déborder plutôt que rien
    step = getattr(op, 'hatch_step', 0.0) or 0.0
    parts = fill_parts(zone, getattr(op, 'fill_order', 'global'), getattr(op, 'fill_dx', 10.0),
                       getattr(op, 'fill_dy', 10.0), here)
    layers = []
    for k in range(_passes(op)):
        angle = op.hatch_angle + k * step
        layers.append([angle] + ([angle + 90.0] if getattr(op, 'hatch_cross', False) else []))
    auto = bool(getattr(op, 'hatch_auto', False))
    first, edge, marks = bool(getattr(op, 'contour_first', False)), bool(getattr(op, 'hatch_edge', False)), \
        marks_passes(op)
    drawn = None
    if first and op.finish:                              # TauDrive : les contours tels que dessinés (sens, départ),
        raw = [(p, c) for p, c in polylines(geoms, tol) if c]          # les mêmes à chaque passage
        drawn = apply_starts(order_chains(raw, here), start_marks(doc, op, tol), max(10 * tol, 0.01))[0]

    def outline(z):
        chains = drawn if drawn is not None else \
            order_chains([(p, True) for p in rings_of(reg, op.climb)], em.pos or here)
        for pts, _c in chains:
            cut_chain(em, pts, True, [z])
    lines = 0
    for k, angles in enumerate(layers):
        start, z = len(em.moves), pass_z(op, k)
        if op.finish and first:                          # TauDrive : le contour en tête du passage
            outline(z)
        for angle in angles:
            from shapely import affinity
            y_ref = affinity.rotate(zone, -angle, origin=(0, 0)).bounds[1]   # lignes alignées d'une zone à l'autre
            for part in parts:
                if auto:                                 # chaque morceau dans le sens de sa longueur
                    a = angle + long_axis_angle(part)
                    rows = _hatch_rows(part, a, pitch, edge=edge)
                else:
                    rows = _hatch_rows(part, angle, pitch, y_ref, edge=edge)
                if rows is None:
                    tp.warnings.append('gravure laser : pas trop fin pour cette surface')
                    return
                lines += cut_strokes(em, rows, z)
        if op.finish and not first:
            outline(z)
        if marks:
            mark_pass(em, start, k)
    if not lines:                                        # forme plus petite que le pas : rien de rempli
        tp.warnings.append('gravure laser : surface plus petite que le pas des lignes, rien de rempli'
                           + (' (contour seul)' if op.finish else ''))


def long_axis_angle(g) -> float:
    """Angle (°) du grand côté du plus petit rectangle qui enferme `g` : des
    lignes dans ce sens sont moins nombreuses et plus longues."""
    r = g.minimum_rotated_rectangle
    if r.geom_type != 'Polygon':
        return 0.0
    c = list(r.exterior.coords)
    (ax, ay), (bx, by), (qx, qy) = c[0], c[1], c[2]
    if math.hypot(bx - ax, by - ay) >= math.hypot(qx - bx, qy - by):
        return math.degrees(math.atan2(by - ay, bx - ax)) % 180.0
    return math.degrees(math.atan2(qy - by, qx - bx)) % 180.0


def fill_parts(zone, order: str, dx: float, dy: float, here=(0.0, 0.0)) -> list:
    """Morceaux d'un remplissage, dans l'ordre (TypeEdit : Optimisation de
    zone) : 'global' — tout d'un coup ; 'forme' — chaque forme entière, au
    plus proche ; 'zones' — carreaux de dx × dy, en serpentin, rangée par
    rangée (le laser reste dans un petit champ : moins de chauffe, de
    sauts)."""
    import shapely
    polys = [p for p in getattr(zone, 'geoms', [zone]) if not p.is_empty]
    if order == 'forme' and len(polys) > 1:
        return _nearest_first(polys, here)
    if order == 'zones' and dx > 0 and dy > 0:
        x0, y0, x1, y1 = zone.bounds
        nx, ny = max(1, math.ceil((x1 - x0) / dx)), max(1, math.ceil((y1 - y0) / dy))
        if nx * ny > 10000:
            return [zone]
        out = []
        for j in range(ny):
            cols = range(nx) if j % 2 == 0 else range(nx - 1, -1, -1)
            for i in cols:
                cell = shapely.box(x0 + i * dx, y0 + j * dy, x0 + (i + 1) * dx, y0 + (j + 1) * dy)
                g = zone.intersection(cell)
                if not g.is_empty and g.area > 1e-12:
                    out.append(g)
        return out
    return [zone]


def _hatch_rows(reg, angle: float, pitch: float, y_ref: float | None = None, edge: bool = False):
    """Lignes d'un remplissage à l'angle donné, en aller-retour (rangées de
    segments) ; None si le pas est trop fin pour la surface. Balayage
    pair-impair de toutes les arêtes à la fois (numpy) : une arête coupe
    les rangées comprises entre ses deux bouts (demi-ouvert, un sommet ne
    compte qu'une fois) ; les points de chaque rangée, triés, se prennent
    deux par deux. Mêmes segments que l'intersection ligne par ligne, sans
    son coût sur les gros dessins. Rangées au milieu de leur pas ; `edge` :
    la première sur le bord bas, puis un pas plus haut chacune jusqu'au bord
    haut compris (TauDrive, `geometry.hatch` : y = bas + k × pas, mêmes
    comparaisons)."""
    import numpy as np
    import shapely
    from shapely import affinity
    rot = affinity.rotate(reg, -angle, origin=(0, 0))
    if rot.is_empty:
        return []
    x0, y0, x1, y1 = rot.bounds
    if y_ref is not None:                                # rangées calées sur celles d'un ensemble plus grand
        y0 = y_ref + math.floor((y0 - y_ref) / pitch + 1e-9) * pitch
    n = int((y1 - y0) / pitch)
    if n > 200000:
        return None
    progress.check()
    ys = []
    if edge:                                             # sur le bord, puis tous les pas, bord haut compris
        for k in range(n + 2):
            y = y0 + k * pitch
            if y > y1:
                break
            ys.append(y)
    else:
        for k in range(n + 1):
            y = y0 + (k + 0.5) * pitch
            if y >= y1:
                break
            ys.append(y)
    rows = [[] for _ in ys]
    polys, todo = [], [rot]
    while todo:
        g = todo.pop()
        if g.geom_type == 'Polygon':
            polys.append(g)
        elif hasattr(g, 'geoms'):
            todo += list(g.geoms)
    if polys and ys:
        xy, ring = shapely.get_coordinates(shapely.get_rings(polys), return_index=True)
        same = ring[:-1] == ring[1:]                     # arêtes : points voisins d'un même contour
        ax, ay = xy[:-1, 0][same], xy[:-1, 1][same]
        bx, by = xy[1:, 0][same], xy[1:, 1][same]
        if edge:                                         # rangées y telles que bas ≤ y < haut de l'arête
            ya = np.asarray(ys)
            klo = np.searchsorted(ya, np.minimum(ay, by), 'left')
            khi = np.searchsorted(ya, np.maximum(ay, by), 'left')
        else:
            klo = np.ceil((np.minimum(ay, by) - y0) / pitch - 0.5)
            khi = np.ceil((np.maximum(ay, by) - y0) / pitch - 0.5)
        cnt = (khi - klo).astype(np.int64)
        e = np.repeat(np.arange(len(cnt)), cnt)
        k = (klo[e] + (np.arange(len(e)) - (np.cumsum(cnt) - cnt)[e])).astype(np.int64)
        yk = ya[k] if edge else y0 + (k + 0.5) * pitch
        x = ax[e] + (yk - ay[e]) * (bx[e] - ax[e]) / (by[e] - ay[e])
        order = np.lexsort((x, k))
        k, x = k[order], x[order]
        for kk, a, b in zip(k[0::2].tolist(), x[0::2].tolist(), x[1::2].tolist()):
            if b - a <= 1e-12 or kk >= len(ys):
                continue
            row = rows[kk]
            if row and a - row[-1][1][0] <= 1e-12:           # segments qui se touchent : un seul
                row[-1] = [row[-1][0], (b, ys[kk])]
            else:
                row.append([(a, ys[kk]), (b, ys[kk])])
    for kk in range(1, len(rows), 2):
        rows[kk] = [c[::-1] for c in reversed(rows[kk])]
    ca, sa = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [[[(x * ca - y * sa, x * sa + y * ca) for x, y in c] for c in segs] for segs in rows]


def pocket_bottom(op) -> float:
    """Cote du fond d'une poche : son Z de départ moins sa profondeur (celle d'origine si `compute` l'a augmentée de
    la surépaisseur du brut du dessin 2D)."""
    depth = abs(float(op.depth or 0.0))
    left = 0.0 if getattr(op, '_floor_left', False) else min(left_on_floor(op), depth)   # ce qu'elle laisse au fond
    return float(getattr(op, 'z_start', 0.0) or 0.0) - depth + float(getattr(op, '_stock_rise', 0.0) or 0.0) + left


def clears_all(op, tool) -> bool:
    """La poche `op` vide-t-elle tout ce que son outil atteint ? Non : balayage sans tour du contour (festons le long
    des parois) ou texturé (des traits), pas plus large que l'outil (crêtes), outil conique au pas imposé plus large
    que sa pointe (crêtes au fond), outil boule au pas plus large que la moitié de sa largeur (crêtes hautes). Fraise
    au pas plus grand que son rayon : oui — elle reprend elle-même ce qui resterait entre ses passes (reprises
    d'angle, tour de ce qui reste : `spiral_leftover`)."""
    if getattr(op, 'pocket_mode', 'concentrique') == 'balayage' and \
            (getattr(op, 'sweep_contour', 'apres') == 'sans' or getattr(op, 'sweep_texture', False)):
        return False
    step = float(getattr(op, 'stepover_mm', 0.0) or 0.0)
    if tool.kind == 'conique':                           # sans pas imposé : resserré (crêtes d'au plus 0,02 mm)
        return not step or step <= 2 * floor_radius(op, tool) + 0.05
    r = cut_radius(op, tool)
    if tool.kind == 'boule' and r > 0:
        return (step or (tool.stepover or 0.4) * 2 * r) <= r + 1e-6
    return (step or (tool.stepover or 0.4) * tool.diameter) <= tool.diameter + 1e-6


def previous_pockets(setup, op) -> list:
    """Poche, seulement le reste : les opérations Poche actives placées avant `op`, au fond au moins aussi bas (Z de
    départ compris), avec un outil d'usinage — ce qu'elles ont vidé n'est pas repassé."""
    ops = list(getattr(setup, 'operations', None) or [])
    at = next((i for i, o in enumerate(ops) if o is op), None)
    if at is None:
        at = next((i for i, o in enumerate(ops) if o.id == op.id), None)
    if at is None:
        return []
    out = []
    for o in ops[:at]:
        t = setup.tool(o.tool_id)
        if o.enabled and o.kind == 'poche' and t is not None and t.kind != 'laser' and \
                pocket_bottom(o) <= pocket_bottom(op) + 1e-6:
            out.append(o)
    return out


def floor_left_before(setup, op) -> list:
    """Les poches actives placées avant `op` qui seraient descendues assez bas, mais ont laissé une surépaisseur Z
    au fond : leur fond reste à faire partout (`previous_pockets` ne les compte pas)."""
    ops = list(getattr(setup, 'operations', None) or [])
    at = next((i for i, o in enumerate(ops) if o is op or o.id == op.id), None)
    out = []
    for o in ops[:at] if at is not None else []:
        t = setup.tool(o.tool_id)
        left = left_on_floor(o)
        if o.enabled and o.kind == 'poche' and t is not None and t.kind != 'laser' and left > 0 and \
                pocket_bottom(o) > pocket_bottom(op) + 1e-6 >= pocket_bottom(o) - left:
            out.append(o)
    return out


def floor_radius(op, tool) -> float:
    """Rayon de ce que l'outil vide au fond : la pointe d'un outil conique, sinon son rayon de décalage."""
    if tool.kind == 'conique':
        return max(0.0, tool.radius_at(1e-9))
    return cut_radius(op, tool)


def spiral_leftover(groups: list, centers, R: float, region_right: bool, qs: int, tol: float) -> list:
    """Ce que des spirales, ou des anneaux plus écartés que le rayon, laissent, par groupe : les tours (fermés) le
    long du bord de chaque reste. Spirales : là où un anneau intérieur ne longe pas tout l'anneau suivant (le bras
    d'une forme où il a disparu), le tour qui glisse de l'un à l'autre n'y passe pas. Anneaux écartés de plus que
    `R` (et d'au plus 2R) : un îlot au centre ou là où la forme se resserre, une lamelle qu'une reprise d'angle n'a
    pas atteinte. Le reste, entre deux tours écartés d'au plus 2R, est plus étroit que 2R : un tour le long de son
    bord l'enlève. Mesuré sur le parcours même (`groups` : [(points, fermé)], reprises d'angle comprises) : les
    centres permis (`centers`) élargis de `R`, moins ce que les tours balaient."""
    import numpy as np
    import shapely
    out: list = [[] for _g in groups]
    lines = [shapely.LineString([p[:2] for p in pts]) for g in groups for pts, _closed in g if len(pts) >= 2]
    if not lines:
        return out
    thin = max(0.01, 2 * tol)
    # chaque tour élargi puis réunis (élargir d'un coup la réunion des lignes est cent fois plus long quand les tours
    # se touchent, au pas de 2R) ; élargi de `thin` en plus, et le reste regonflé d'autant : sans les lamelles
    swept = shapely.union_all(shapely.buffer(lines, R + thin, quad_segs=qs))
    left = centers.buffer(R, quad_segs=qs).difference(swept)
    left = left.buffer(thin, quad_segs=qs).intersection(centers)
    loops = [pts for pts in rings_of(simplify_parts(left, tol / 2), region_right) if len(pts) >= 3]
    if not loops:
        return out
    owner = [shapely.union_all([shapely.LineString([p[:2] for p in pts]) for pts, _c in g if len(pts) >= 2])
             for g in groups]
    starts = shapely.points([pts[0][:2] for pts in loops])
    if any(o.is_empty for o in owner):                   # (un groupe sans tour : sa distance n'est pas un nombre)
        near = [min(range(len(groups)), key=lambda i: owner[i].distance(at)) for at in starts]
    else:                                                # le premier des plus proches ; tous mesurés, 138 000 fois :
        k, j = shapely.STRtree(owner).query_nearest(starts)              # 1,5 s pour 400 formes (26/12)
        near = np.full(len(loops), len(groups))
        np.minimum.at(near, k, j)
    for pts, i in zip(loops, near):
        out[i].append(pts)
    for i, (g, more) in enumerate(zip(groups, out)):     # au plus proche, depuis la fin du dernier tour du groupe
        if len(more) > 1 and g:
            last = g[-1][0]
            out[i] = [p for p, _closed in order_chains([(p, True) for p in more], last[-1] if last else (0.0, 0.0))]
    return out


def cleared_by(doc, op, tool, tol: float, setup=None):
    """Ce qu'une poche vide au fond (shapely) : ses centres d'outil, décalés de son rayon et de sa surépaisseur XY,
    élargis du rayon qui vide au fond (une passe de finition enlève la surépaisseur ; outil boule : le pied des parois,
    arrondi, reste). None : rien."""
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    reg = region(geoms, tol) if geoms else None
    if reg is None or reg.is_empty:
        return None
    R = cut_radius(op, tool)
    qs = _quad_segs(max(R, tol), tol)
    relief = relief_parts(op, reg)                       # relief : son passage le long des formes (pair-impair),
    swept = None                                         # et les formes hors des cadres
    if relief is not None:                               # `setup` : sa gamme — ce que l'outil atteint dans le passage
        framed, reg, edges = relief                      # de la première fraise (les suivantes : entre lui et les
        from . import gamme                              # formes, demande du 01/12)
        left = 0.0 if (op.finish and op.stock > 0) else max(0.0, float(op.stock or 0.0))
        width = gamme.band_reach(setup, op) if setup is not None else None
        width = 2 * R + max(0.0, float(op.stock or 0.0)) if width is None else width
        swept = erode(framed, R + left, qs).buffer(R, quad_segs=qs).intersection(
            framed.intersection(edges.buffer(width, quad_segs=qs)))
    band: dict = {}
    if getattr(op, 'kind', 'poche') == 'poche' and relief is None:   # nombre de passes limité : la bande seulement
        reg = limit_band(op, reg, R, pocket_step(op, tool, R), qs, out=band)
    stock = 0.0 if (op.finish and op.stock > 0) else max(0.0, float(op.stock or 0.0))
    centers = erode(reg, R + stock, qs)
    if band and op.finish and op.stock > 0:             # poche limitée : sa finition suit les formes, pas le bord de
        rough = erode(reg, R + float(op.stock), qs)      # la bande, où la surépaisseur reste (demande du 24/11)
        centers = rough.union(centers.intersection(band['edges'].buffer(band['width'] / 2, quad_segs=qs)))
    fr = 0.0 if tool.kind == 'boule' else floor_radius(op, tool)
    out = None if centers.is_empty else centers.buffer(max(fr, 1e-3), quad_segs=qs)
    if swept is not None and not swept.is_empty:
        out = swept if out is None else out.union(swept)
    return out


def thick_radius(r: float, stock: float) -> float:
    """Rayon du disque qui dit « épais » de la matière qu'une passe de finition rencontre : un peu plus que celui
    du disque inscrit dans ce que les passes à r + surépaisseur laissent dans un coin droit (toute poche finit ce
    coin au fond d'un coup) ; jamais plus de 0,94 r (une rainure de la largeur de l'outil est toujours épaisse)."""
    corner = ((math.sqrt(2.0) - 1.0) * r + math.sqrt(2.0) * max(0.0, stock)) / (1.0 + math.sqrt(2.0))
    return min(corner + 0.02, 0.94 * r)


def clip_chains(pts: list, keep, seg: float) -> list:
    """Morceaux de l'anneau fermé `pts` dont les points sont dans `keep` (shapely), dans son sens : [(points, fermé)].
    L'anneau est recoupé tous les `seg` mm ; chaque morceau garde un point de plus de part et d'autre (le bord de `keep`
    n'est pas manqué). Tout dedans : l'anneau lui-même, fermé."""
    import numpy as np
    import shapely
    ring = [tuple(p[:2]) for p in pts]
    if len(ring) < 3:
        return []
    if math.dist(ring[0], ring[-1]) > 1e-9:
        ring.append(ring[0])
    dense = [tuple(c) for c in shapely.segmentize(shapely.linestrings(ring), seg).coords][:-1]
    n = len(dense)
    if n < 2:
        return []
    xy = np.array(dense)
    inside = np.asarray(shapely.intersects_xy(keep, xy[:, 0], xy[:, 1]), dtype=bool)
    if not inside.any():
        return []
    grow = inside | np.roll(inside, 1) | np.roll(inside, -1)
    if grow.all():
        return [(ring, True)]
    start = int(np.argmin(grow))                         # un point dehors : les morceaux commencent après lui
    out, cur = [], []
    for k in range(1, n + 1):
        i = (start + k) % n
        if grow[i]:
            cur.append(dense[i])
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    chains = []
    for c in out:
        if len(c) >= 2:
            c = [tuple(q) for q in shapely.linestrings(c).simplify(1e-4).coords]
            chains.append((c, False))
    return chains


def split_shut(fin: list, shut, reg, reach: float, stock: float, seg: float, qs: int) -> tuple[list, list]:
    """Partage les morceaux de finition `fin` ([(points, fermé)]) : ceux qui longent de la matière jamais ouverte
    (`shut`, shapely : ce qu'aucune passe n'a ouvert) — à faire à toutes les cotes, comme un contour, le tronçon
    seulement pour un tour fermé — et les autres, au fond seulement. Jamais ouverte : ce qui, dans `shut`, est plus
    épais que ce qu'un coin droit garde (`thick_radius`) et que la finition balaie (`reach` : son rayon) ; une
    surépaisseur seule ne l'est pas tant qu'elle reste sous 1,3 fois le rayon. Rend (à toutes les cotes, au fond)."""
    import shapely
    if not fin or shut is None or shut.is_empty:
        return [], list(fin)
    lines = [shapely.LineString([p[:2] for p in pts]) for pts, _closed in fin]
    thick = thick_radius(reach, stock)                   # ce que la finition rencontre d'épais : ce disque y tient
    core = shut.buffer(-thick, quad_segs=qs)
    if core.is_empty:                                    # rien d'épais nulle part (le cas courant) : rien à chercher
        return [], list(fin)
    shut = shut.intersection(core.buffer(thick, quad_segs=qs))   # seul ce qui est épais peut l'être dans le balayage
    shut = shut.intersection(shapely.union_all(shapely.buffer(lines, reach, quad_segs=qs)))
    shut = shut.buffer(-thick, quad_segs=qs).buffer(thick, quad_segs=qs)
    if shut.is_empty:
        return [], list(fin)
    near = shut.buffer(reach + 2 * seg, quad_segs=qs)    # là, l'outil touche cette matière
    away = reg.buffer(reach, quad_segs=qs).difference(near)
    shapely.prepare(near)
    shapely.prepare(away)
    deep, flat = [], []
    for (pts, closed), line in zip(fin, lines):
        if not line.intersects(near):
            flat.append((pts, closed))
        elif not closed:
            deep.append((pts, False))
        else:                                            # un tour fermé : le tronçon qui la longe seulement
            parts = clip_chains(pts, near, seg)
            if len(parts) == 1 and parts[0][1]:
                deep.append((pts, True))
            else:
                deep += parts
                flat += clip_chains(pts, away, seg)
    return deep, flat


def cut_deep(em, deep: list, levels: list, here, **kw) -> None:
    """Les morceaux de finition `deep` ([(points, fermé)]) à toutes les cotes `levels`, au plus proche voisin. Un
    morceau ouvert est parcouru en aller-retour : il est remis dans le sens de sa source (`order_chains` le retourne
    pour partir du bout le plus proche), puis retourné si le nombre de cotes est pair — la dernière cote, celle qui se
    voit, dans le sens demandé (avalant ou en opposition). `kw` : pour `cut_chain`."""
    src = {(tuple(p[0][:2]), tuple(p[-1][:2])) for p, closed in deep if not closed}
    for pts, closed in order_chains(deep, here):
        if not closed:
            ends = (tuple(pts[0][:2]), tuple(pts[-1][:2]))
            if ends not in src and ends[::-1] in src:
                pts = pts[::-1]                          # retourné par order_chains : remis dans son sens
            if len(levels) % 2 == 0:
                pts = pts[::-1]
        cut_chain(em, pts, closed, levels, **kw)


def opened_by(moves: list, z: float, r: float, qs: int):
    """Ce que les avances à la cote `z` ont ouvert (shapely) : leurs segments élargis du rayon `r` ; None : rien.
    D'après les mouvements mêmes : un balayage sans tour du contour, une spirale, une reprise d'angle comptent pour
    ce qu'ils enlèvent vraiment."""
    import shapely
    swept = _swept_by(moves, z, r, qs)
    return shapely.union_all(swept) if len(swept) else None


def _swept_by(moves: list, z: float, r: float, qs: int):
    """`opened_by`, pas encore réuni : une surface par suite d'avances à la cote `z`, en tableau."""
    import numpy as np
    import shapely
    runs, cur, prev = [], [], None
    for m in moves:
        if prev is not None and m.kind != 'rapid' and prev.kind != 'rapid' and abs(m.z - z) < 1e-6 \
                and abs(prev.z - z) < 1e-6:                  # un segment au fond (après la plongée, entre avances)
            if not cur:
                cur = [(prev.x, prev.y)]
            if math.dist(cur[-1], (m.x, m.y)) > 1e-9:
                cur.append((m.x, m.y))
        else:
            if len(cur) >= 2:
                runs.append(cur)
            cur = []
        prev = m
    if len(cur) >= 2:
        runs.append(cur)
    if not runs:
        return np.array([], dtype=object)
    return shapely.buffer(np.array([shapely.LineString(c) for c in runs], dtype=object), r, quad_segs=qs)


def finish_pass(em, op, tool, tp, reg, region_right: bool, zs: list, qs: int, ramp: bool = False) -> None:
    """Passe de finition d'une poche entière (concentrique ou balayage) : le tour au rayon de l'outil, au fond. Avec
    `op.finish_shut_levels` (réponse 7 du 14/11, en option), la règle de « seulement le reste » : les tronçons qui
    longent de la matière que l'ébauche n'a pas ouverte — une zone plus étroite que l'outil et deux surépaisseurs, où
    seule la finition entre, la pointe d'un coin aigu, les dents qu'un balayage sans tour du contour laisse le long
    d'un bord — sont faits à toutes les cotes ; le reste au fond. Ce qui est ouvert : les avances de l'ébauche au fond,
    élargies du rayon (`opened_by`). Outil conique ou boule : au fond seulement (le flanc ouvre la matière à chaque
    passe). `ramp` : l'entrée en rampe de l'opération (poche concentrique)."""
    r = cut_radius(op, tool)
    fin = [(p, True) for p in rings_of(erode(reg, r, qs), region_right, exteriors=keep_exteriors(op, reg))]
    walls = band_walls(r)
    if walls is not None:                                # poche limitée : le long des formes seulement (demande du 24/11)
        seg = max(0.02, min(0.2, max(r, 1e-3) / 2))
        fin = [ch for pts, _closed in fin for ch in clip_chains(pts, walls, seg)]
    deep, flat = [], fin
    if getattr(op, 'finish_shut_levels', False) and len(zs) > 1 and fin and tool.kind not in ('conique', 'boule'):
        opened = opened_by(em.moves, zs[-1], r, qs)
        shut = reg.difference(opened) if opened is not None else reg
        seg = max(0.02, min(0.2, max(r, 1e-3) / 2))
        deep, flat = split_shut(fin, shut, reg, r, op.stock, seg, qs)
    kw = {'ramp': op.ramp, 'ramp_angle': ramp_angle_of(op)} if ramp else {}
    was, em.fin = em.fin, True                           # la passe de finition : à l'avance de finition
    try:
        cut_deep(em, deep, zs, em.pos if em.pos is not None else (0.0, 0.0), **kw)
        for pts, closed in order_chains(flat, em.pos if em.pos is not None else (0.0, 0.0)):
            cut_chain(em, pts, closed, [zs[-1]], **kw)
    finally:
        em.fin = was
    if deep:
        tp.warnings.append(f'poche : passe de finition à toutes les cotes sur {len(deep)} morceau(x), le long de '
                           'matière que l\'ébauche n\'a pas ouverte')


def _pocket_rest(doc, setup, op, tool, tp, em, here, reg, r, step, qs, tol) -> bool:
    """Poche, seulement le reste (ébauche puis finition, la gravure en deux outils) : les passes de la poche entière,
    gardées là seulement où leur outil enlève ce que les poches d'avant ont laissé — coins plus fins que leur outil,
    surépaisseur XY qu'elles ont laissée le long des bords. Ce qu'un outil au moins aussi gros (surépaisseur XY
    comprise) a déjà vidé n'est pas repassé : une passe n'est gardée que là où la pointe de l'outil (le flanc, pour la
    passe du bord) touche ce reste. Faux : aucune poche avant celle-ci, la poche entière est faite."""
    import shapely
    if tool.kind in ('conique', 'boule') and getattr(op, 'contour_ref', 'surface') == 'fond':
        tp.warnings.append('poche, seulement le reste : contour respecté au fond, le flanc de l\'outil taille hors du '
                           'contour ; poche entière')
        return False
    prevs = previous_pockets(setup, op)
    if not prevs:
        shy = floor_left_before(setup, op)
        if shy:                                          # vidée, mais du fond laissé : il est à faire partout
            tp.warnings.append(f'poche, seulement le reste : « {shy[-1].name or shy[-1].kind} » a laissé '
                               f'{left_on_floor(shy[-1]):g} mm au fond (surépaisseur Z), le fond est à faire '
                               'partout — poche entière')
        else:
            tp.warnings.append('poche, seulement le reste : aucune poche active avant celle-ci, poche entière')
        return False
    loose = [o for o in prevs if not clears_all(o, setup.tool(o.tool_id))]
    for o in loose:
        tp.warnings.append(f'poche, seulement le reste : « {o.name or o.kind} » non comptée (balayage sans tour du '
                           'contour ou texturé, ou passes plus écartées que l\'outil)')
    apart = [o for o in prevs if all(o is not x for x in loose) and not (same_copies(doc, o, op) and same_wrap(o, op))]
    for o in apart:                                      # (une copie qu'elle n'a pas vidée restait pleine, sans un mot)
        tp.warnings.append(f'poche, seulement le reste : « {o.name or o.kind} » non comptée (pas les mêmes copies, ou '
                           'pas le même enroulement)')
    prevs = [o for o in prevs if all(o is not x for x in loose + apart)]
    if not prevs:
        tp.warnings.append('poche, seulement le reste : aucune poche avant celle-ci qui vide tout, poche entière')
        return False
    done = [g for o in prevs if (g := cleared_by(doc, o, setup.tool(o.tool_id), tol, setup)) is not None]
    done = shapely.union_all(done) if done else None
    stock = max(0.0, float(op.stock or 0.0))
    target = reg.buffer(-stock, quad_segs=qs) if stock > 0 else reg
    rest = target.difference(done) if done is not None else target
    rest = without_slivers(rest, quad_segs=qs)
    rf = max(floor_radius(op, tool), 1e-3)
    seg = max(0.02, min(0.2, rf / 2))
    m = max(1e-4, min(2 * tol, 0.05))                    # l'outil qui frôle le reste (arcs aplatis compris) : inutile

    def finish_walls(cut=None) -> int:
        """Passe de finition là où les poches d'avant n'ont pas fait la paroi, dans toutes les formes (même celles
        où rien d'autre ne reste). `cut` : ce que les passes de cette poche viennent d'ouvrir. Ce qui longe de la
        matière que personne n'a ouverte (une rainure où l'outil n'entre qu'à la finition, la pointe d'un coin
        aigu) est fait à toutes les cotes, comme un contour — le tronçon seulement, pour un tour fermé ; le reste,
        au fond seulement. Jamais ouverte : ce qui reste, hors de `cut`, dans ce que la finition balaie, là où
        c'est plus épais que ce qu'un coin droit garde (`thick_radius`) ; une surépaisseur seule ne l'est pas tant
        qu'elle reste sous 1,3 fois le rayon de l'outil (au-delà, les coins puis le tour entier le deviennent).
        Outil conique ou boule : au fond seulement (le flanc ouvre la matière à chaque passe). Rend le nombre de
        morceaux usinés."""
        if not (op.finish and op.stock > 0):
            return 0
        left = reg.difference(done) if done is not None else reg
        left = without_slivers(left, quad_segs=qs)       # sans les lamelles des arcs
        if left.is_empty:
            return 0
        keep = left.buffer(max(max(r, rf) - m, rf / 2), quad_segs=qs)
        walls = band_walls(r)
        if walls is not None:                            # poche limitée : le long des formes seulement, pas de la bande
            keep = keep.intersection(walls)
            if keep.is_empty:
                return 0
        shapely.prepare(keep)
        fin = [ch for pts in rings_of(erode(reg, r, qs), not op.climb, exteriors=keep_exteriors(op, reg))
               for ch in clip_chains(pts, keep, seg)]
        levels = op_levels(op, tool)
        reach = max(r, rf)
        deep, flat = [], list(fin)
        if len(levels) > 1 and fin and tool.kind not in ('conique', 'boule'):
            deep, flat = split_shut(fin, left if cut is None else left.difference(cut), reg, reach, op.stock, seg, qs)
        was, em.fin = em.fin, True                       # la passe de finition : à l'avance de finition
        try:
            cut_deep(em, deep, levels, em.pos if em.pos is not None else here, ramp=op.ramp,
                     ramp_angle=ramp_angle_of(op))
            for pts, closed in order_chains(flat, em.pos if em.pos is not None else here):
                cut_chain(em, pts, closed, [levels[-1]], ramp=op.ramp, ramp_angle=ramp_angle_of(op))
        finally:
            em.fin = was
        if deep:
            tp.warnings.append(f'poche, seulement le reste : passe de finition à toutes les cotes sur {len(deep)} '
                               'morceau(x), le long de matière jamais ouverte')
        return len(fin)
    if rest.is_empty:
        tp.warnings.append('poche, seulement le reste : rien à nettoyer au fond, passe de finition seule'
                           if finish_walls() else
                           'poche, seulement le reste : rien à nettoyer, les poches d\'avant ont tout vidé')
        return True
    tp.warnings.append(f'poche, seulement le reste : {rest.area:.2f} mm² laissés par les poches d\'avant')
    parts = [p for p in shapely.get_parts(reg) if p.geom_type == 'Polygon' and p.intersects(rest)]
    work = shapely.union_all(parts) if parts else reg     # seules les formes où il reste de la matière
    from ..core import workers
    wall, floor = max(max(r, rf) - m, rf / 2), max(rf - m, rf / 2)
    grown = dict(zip(dict.fromkeys((wall, floor, max(r, rf) + step)), workers.pmap(
        lambda d: rest.buffer(d, quad_segs=qs), dict.fromkeys((wall, floor, max(r, rf) + step)))))
    near_wall = grown[wall]                              # passe du bord : son flanc touche le reste
    near_floor = grown[floor]                            # les autres : leur pointe (le fond) le touche
    shapely.prepare(near_wall)
    shapely.prepare(near_floor)
    region_right = not op.climb
    d0 = r + stock
    chains, first, last_d, emptied = [], None, None, False
    for k in range(10000):
        progress.check()
        d = d0 + k * step
        shell = erode(work, d, qs)
        if shell.is_empty:
            emptied = True
            break
        if k == 0:
            first = shell
        keep = near_wall if k == 0 else near_floor
        if not shell.intersects(keep):                   # les retraits suivants, plus petits, non plus
            break
        for pts in rings_of(simplify_parts(shell, tol / 2), region_right):
            chains += [(k, c, closed) for c, closed in clip_chains(pts, keep, seg)]
        last_d = d
    if emptied and last_d is not None and tool.kind == 'conique':
        # comme la poche : seule la pointe creuse le fond, passes intermédiaires jusqu'au milieu
        for j in (1, 2, 3):
            g = erode(work, last_d + j * step / 4, qs)
            if g.is_empty:
                break
            for pts in rings_of(simplify_parts(g, tol / 2), region_right):
                chains += [(k + j / 4, c, closed) for c, closed in clip_chains(pts, near_floor, seg)]
    if first is None or not chains:
        tp.warnings.append('poche, seulement le reste : rien que cet outil atteigne')
        finish_walls()
        return True
    zone = grown[max(r, rf) + step]
    pieces = [p for p in shapely.get_parts(zone) if not p.is_empty]
    owners = shapely.STRtree(pieces).nearest(shapely.points([c[1][0][:2] for c in chains])).tolist()
    groups: list = [[] for _p in pieces]
    for ch, w in zip(chains, owners):
        groups[w].append(ch)
    outside_in = bool(getattr(op, 'pocket_outside_in', False))
    groups = [[(c, closed) for _k, c, closed in sorted(g, key=lambda x: x[0] if outside_in else -x[0])]
              for g in groups if g]                      # du centre vers le bord, comme la poche (sauf réglage)
    groups = _order_chain_groups(groups, here)
    zs = op_levels(op, tool)
    inside = within_test(erode(work, d0 - 1e-6, qs))
    angle = ramp_angle_of(op) if op.ramp else None
    helix = float(getattr(op, 'ramp_helix', 0.0) or 0.0)
    link_max = stay_down_length(op, tool, em.clear, zs[0], angle if helix > 0 else None)

    def max_link(_z):                                    # d'un reste au suivant : au fond seulement si c'est plus court ;
        return link_max                                  # la même limite à toutes les cotes
    for zi, gi, g in _pass_plan(op, zs, groups):
        with progress.span(gi / len(groups), (gi + 1) / len(groups)):
            mill_chains(em, g, zs, inside, angle, helix, only=zi, max_link=max_link)
    tell_ridges(tp, op, tool, em.moves, first.buffer(r, quad_segs=qs).intersection(rest), step, zs[-1], r, qs)
    left = area_outside(rest, first.buffer(max(r, rf), quad_segs=qs))
    if left > 0.01:
        tp.warnings.append(f'poche, seulement le reste : {left:.2f} mm² hors de portée de cet outil '
                           '(coins plus fins que son rayon)')
    swept = [shapely.LineString([p[:2] for p in c]) for _k, c, _closed in chains if len(c) >= 2]
    finish_walls(shapely.union_all(swept).buffer(rf, quad_segs=qs) if swept else None)
    return True


def tell_ridges(tp, op, tool, moves, zone, step: float, z: float, r: float, qs: int, what: str = 'poche',
                cure: str = 'réduire la distance entre passes') -> None:
    """Dit les bandes que laissent des passes plus écartées que la largeur de l'outil (un pas réglé, puis un outil plus
    fin), mesurées sur les mouvements : `zone`, ce que la poche (ou le surfaçage) devait vider, moins ce qu'ils ont
    ouvert."""
    R = max(r, tool.radius_at(abs(op.depth)))
    if step <= 2 * R + 1e-6 or zone.is_empty:
        return
    import numpy as np
    import shapely
    from ..core import workers
    swept, parts = _swept_by(moves, z, R + 0.002, qs), np.array(_solid_parts(zone), dtype=object)
    if len(swept) and len(parts):                        # zone par zone, entre les fils : tout réuni d'un bloc prenait
        k, j = shapely.STRtree(swept).query(parts, predicate='intersects')               # la moitié du calcul (26/12)
        order = np.argsort(k, kind='stable')
        near, at = swept[j[order]], np.searchsorted(k[order], np.arange(len(parts) + 1)).tolist()
        parts = [p for some in workers.pmap(
            lambda q: [parts[i].difference(shapely.union_all(near[at[i]:at[i + 1]])) for i in range(*q)],
            _slices((shapely.get_num_coordinates(parts) + np.diff(at)).tolist(), 500)) for g in some
            for p in _solid_parts(g)]
    left = [p for p in parts if p.area > 0.01]
    if left:                                             # la plus grande ; à égalité, la plus basse, puis à gauche
        q = max(left, key=lambda p: (round(p.area, 6), -p.bounds[1], -p.bounds[0])).representative_point()
        tp.warnings.append(f'{what} : passes écartées de {step:g} mm, plus que la largeur de l\'outil ({2 * R:g} mm) — '
                           f'{_area(sum(p.area for p in left))} mm² restent pleins entre elles (vers X {q.x:.2f} Y '
                           f'{q.y:.2f}) : {cure}')


def pocket_step(op, tool, r: float) -> float:
    """Distance entre les passes d'une poche (`r` : rayon de coupe)."""
    width = 2 * r if tool.kind in ('conique', 'boule') and r > 0 else tool.diameter   # largeur qui coupe vraiment
    step = max(0.05, (getattr(op, 'stepover_mm', 0.0) or 0.0) or (tool.stepover or 0.4) * width)
    if tool.kind == 'conique' and 0 < tool.angle < 180 and not getattr(op, 'stepover_mm', 0.0):
        # seule la pointe touche le fond : pas assez serré pour des crêtes d'au plus 0,02 mm
        step = min(step, max(0.01, 2 * (tool.tip / 2 + 0.02 * math.tan(math.radians(tool.angle) / 2))))
    return step


def _pocket(doc, setup, op, tool, tp, em, here) -> None:
    token = _FRAME_SRC.set(None)                         # la région d'origine d'une poche limitée, le temps du calcul
    band = _BAND.set(None)
    try:
        _pocket_body(doc, setup, op, tool, tp, em, here)
    finally:
        _BAND.reset(band)
        _FRAME_SRC.reset(token)


def _pocket_body(doc, setup, op, tool, tp, em, here) -> None:
    geoms = [g for it in source_items(doc, op) if (g := item_geometry(it))]
    tol = setup.tolerance
    reg = region(geoms, tol)
    if reg.is_empty:
        tp.warnings.append('poche : aucun contour fermé')
        return
    r = cut_radius(op, tool)
    step = pocket_step(op, tool, r)
    qs = _quad_segs(max(r, tol), tol)
    banded = relief_parts(op, reg) is not None           # relief : le passage de l'outil le long des formes (29/11)
    if banded:
        _FRAME_SRC.set(reg)                              # les cadres : ceux de la région d'origine (finition, reprise)
        reg, here = relief_pocket(op, tool, tp, em, here, reg, r, qs, tol)
        if reg is None:                                  # pas d'îlot : rien d'autre
            tp.cycles = []
            return
    full = reg
    if not banded:                                       # nombre de passes limité : autour des logos (demande du 23/11)
        reg = limit_band(op, reg, r, step, qs, tp, record=True)
    limited = banded or reg is not full
    if getattr(op, 'rest_previous', False) and _pocket_rest(doc, setup, op, tool, tp, em, here, reg, r, step, qs, tol):
        return
    from ..core import workers
    # premier anneau et zone permise au centre de l'outil : en même temps (fils de calcul). La surépaisseur en est exclue : une liaison au fond ne l'entame pas
    dists = [r + op.stock, r + op.stock - 1e-6]
    first, allowed = [erode(reg, d, qs) for d in dists] if _few_points(reg) else \
        workers.pmap(lambda d: erode(reg, d, qs), dists)
    if first.is_empty:
        tp.warnings.append('poche : outil trop gros pour la forme')
        return
    lost = lost_parts(reg, first)
    if lost:
        tp.warnings.append(f'poche : {lost} zone(s) plus étroite(s) que l\'outil, non usinée(s)')
    rank = drawing_rank(geoms, tol, r + op.stock)
    if getattr(op, 'pocket_mode', 'concentrique') == 'balayage':
        if getattr(op, 'sweep_rule', 0) >= 876 and not getattr(op, 'sweep_texture', False):
            _sweep_te(doc, setup, op, tool, tp, em, here, reg, first, step, tol, qs)
        else:
            _sweep_pocket(op, tool, tp, em, here, reg, first, allowed, step, tol, qs)
        if not getattr(op, 'sweep_texture', False):
            tell_ridges(tp, op, tool, em.moves, first.buffer(r, quad_segs=qs), step, op_levels(op, tool)[-1], r, qs)
        return
    # anneaux concentriques, du bord vers le centre ; chacun décalé depuis
    # la région d'origine (décaler un décalage accumule les sommets)
    shells = [simplify_parts(first, tol / 2)] + erosions(
        reg, [r + op.stock + k * step for k in range(1, 10000)], qs, lambda g: simplify_parts(g, tol / 2))
    if tool.kind == 'conique' and shells:
        # outil conique : seule la pointe creuse le fond ; le milieu, entre la
        # dernière passe et le décalage suivant (vide), garde une crête — passes
        # intermédiaires jusqu'au milieu
        last = r + op.stock + (len(shells) - 1) * step
        for k in (1, 2, 3):
            g = erode(reg, last + k * step / 4, qs)
            if g.is_empty:
                break
            shells.append(simplify_parts(g, tol / 2))
    region_right = not op.climb                           # matière à garder autour : à gauche si avalant
    zs = op_levels(op, tool)
    # forme par forme (toutes ses passes, du centre vers le bord), au plus proche
    outside_in = bool(getattr(op, 'pocket_outside_in', False))
    inside = within_test(allowed)
    spiral = bool(getattr(op, 'pocket_spiral', False))
    spur_angle = float(op.corner_opt_angle or 135.0) if getattr(op, 'corner_opt', False) else 0.0
    wide, auto_spurs = False, False
    if tool.kind not in ('conique', 'boule') and r + 1e-6 < step <= 2 * r + 1e-6:
        # passes plus écartées que le rayon : entre elles resterait une lamelle dans les coins vifs (reprise d'angle)
        # et un îlot au centre ou là où la forme se resserre (un tour le long de son bord, mesuré sur le parcours)
        wide = True
        if spiral:                                       # une spirale en laisserait davantage, entre ses tours
            spiral = False
            tp.warnings.append('poche : pas plus large que le rayon de l\'outil, passes en anneaux plutôt qu\'en '
                               'spirale (elle laisserait de la matière entre ses tours)')
        if not spur_angle:                               # d'office, aux seuls coins qui laisseraient une lamelle :
            auto_spurs = True                            # pas > R (1 + sin(angle / 2))
            spur_angle = math.degrees(2 * math.asin(min(1.0, step / r - 1.0)))
    if spiral:
        groups = spiral_groups(reg, shells, region_right, outside_in, step, inside)
        missed = spiral_leftover(groups, first, r, region_right, qs, tol)
        if any(missed):                                  # un tour le long de chaque reste, après les spirales
            groups = [g + [(pts, True) for pts in more] for g, more in zip(groups, missed)]
            tp.warnings.append(f'poche : {sum(len(m) for m in missed)} reste(s) entre les tours des spirales, '
                               'repris')
        groups = sorted(groups, key=lambda g: rank(g[0][0])) if rank is not None else _order_chain_groups(groups, here)
        nsp = sum(1 for g in groups for _c, closed in g if not closed)
        tp.warnings.append(f'poche : {nsp} spirale(s)')
        for zi, gi, chains in _pass_plan(op, zs, groups):
            with progress.span(gi / len(groups), (gi + 1) / len(groups)):
                mill_chains(em, chains, zs, inside, ramp_angle_of(op) if op.ramp else None,
                            float(getattr(op, 'ramp_helix', 0.0) or 0.0), only=zi)
    else:
        groups = shape_groups(reg, shells, region_right)
        groups = sorted(groups, key=lambda g: rank(g[0])) if rank is not None else order_groups(groups, here)
        if outside_in:
            groups = [g[::-1] for g in groups]
        if spur_angle > 0:
            nspur = 0
            new_groups = []
            for g in groups:
                rings = []
                for pts in g:                            # d'office : pas de reprise de quelques microns (arcs)
                    q, k = corner_spurs(pts, step, spur_angle, inside, 0.05 if auto_spurs else 0.0)
                    rings.append(q)
                    nspur += k
                new_groups.append(rings)
            groups = new_groups
            if not auto_spurs:
                tp.warnings.append(f'poche : {nspur} reprise(s) d\'angle')
            elif nspur:
                tp.warnings.append(f'poche : {nspur} reprise(s) d\'angle, entre des passes plus écartées que le rayon '
                                   'de l\'outil')
        if wide:                                         # ce qui reste encore, mesuré sur ces anneaux et ces reprises :
            missed = spiral_leftover([[(pts, True) for pts in g] for g in groups], first, r, region_right, qs, tol)
            if any(missed):                              # un tour le long de son bord, à la fin de chaque cote
                groups = [g + more for g, more in zip(groups, missed)]
                tp.warnings.append(f'poche : {sum(len(m) for m in missed)} îlot(s) repris entre des passes plus '
                                   'écartées que le rayon de l\'outil')
        link = ramp_angle_of(op) if getattr(op, 'link_passes', False) else None
        for zi, gi, order in _pass_plan(op, zs, groups):
            with progress.span(gi / len(groups), (gi + 1) / len(groups)):
                mill_rings(em, order, zs, allowed, ramp_angle_of(op) if op.ramp else None, inside=inside,
                           helix=float(getattr(op, 'ramp_helix', 0.0) or 0.0), only=zi, link_angle=link)
    tell_ridges(tp, op, tool, em.moves, first.buffer(r, quad_segs=qs), step, zs[-1], r, qs)
    tp.cycles = [] if limited or not cycle_faithful(op, tool, 'poche') else shape_cycles(
        doc, op, 'poche', abs(op.depth), op.step_down or tool.step_down, int(round((tool.stepover or 0.4) * 100)),
        tool.diameter)
    if op.finish and op.stock > 0:
        finish_pass(em, op, tool, tp, reg, region_right, zs, qs, ramp=True)


def sweep_best_angle(zone) -> float:
    """Angle « Optimisé », relevé dans TE13 : le long des côtés de la forme qui font ensemble le plus de longueur (un U : le long de ses
    bras, même s'il est plus large que haut). Entre ]-90 ; 90] ; à égalité, comme TE : l'angle le plus grand, en négatif."""
    totals: dict = {}
    for ring in [zone.exterior, *zone.interiors]:
        c = list(ring.coords)
        for a, b in zip(c, c[1:]):
            n = math.dist(a[:2], b[:2])
            if n > 1e-9:
                d = round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180.0, 1)
                totals[d] = totals.get(d, 0.0) + n
    if not totals:
        return 0.0
    top = max(totals.values())
    best = [a - 180.0 if a > 90.0 else a for a, v in totals.items() if v >= top - 1e-3]
    return best[0] if len(best) == 1 else -max(abs(a) for a in best)


def sweep_rows(zone, angle: float, step: float):
    """Rangées d'une zone, relevées dans TE13 : à l'angle donné, tous les `step` depuis le bas de la zone, la rangée sur le bas lui-même exclue (celle
    du haut comprise si elle tombe sur le bord). Du haut vers le bas ; chaque segment [début, fin] va vers les x croissants du repère de l'angle. None
    si le pas est trop fin. Calculées un rien sous leur cote : une rangée posée sur un bord de la forme la traverse entièrement, comme dans TE."""
    from shapely import affinity
    rot = affinity.rotate(zone, -angle, origin=(0, 0))
    if rot.is_empty:
        return []
    rows = _hatch_rows(zone, angle, step, rot.bounds[1] - step / 2 - 1e-7)
    if rows is None:
        return None
    out = []
    for k, row in enumerate(rows):
        if k % 2:                                        # _hatch_rows les rend en aller-retour
            row = [c[::-1] for c in reversed(row)]
        if row:
            out.append(row)
    return out[::-1]


class _ZoneEdges:
    """Bords d'une zone et bouts des rangées posés dessus : qui est voisin de qui en suivant le bord, et le chemin de l'un à l'autre."""

    def __init__(self, zone, rows):
        import numpy as np
        import shapely
        self.rings = [list(r.coords) for r in [zone.exterior, *zone.interiors]]
        self.cums = [_cum(c) for c in self.rings]
        keys = [(k, j, e) for k, row in enumerate(rows) for j in range(len(row)) for e in (0, 1)]
        self.at: dict = {}
        self.turns: list = [[] for _ in self.rings]
        if not keys:
            return
        points = shapely.points([rows[k][j][e][:2] for k, j, e in keys])
        lines = [shapely.linestrings(c) for c in self.rings]
        dist = np.array([shapely.distance(points, r) for r in lines])
        which = dist.argmin(axis=0)
        for ri, line in enumerate(lines):
            idx = np.nonzero(which == ri)[0]
            if not len(idx):
                continue
            pos = shapely.line_locate_point(line, points[idx])
            for i in np.argsort(pos, kind='stable').tolist():
                key = keys[int(idx[i])]
                self.at[key] = (ri, len(self.turns[ri]), float(pos[i]))
                self.turns[ri].append(key)

    def neighbours(self, key) -> list:
        """Les bouts voisins sur le bord : [(bout, sens)], sens +1 dans le sens du bord, -1 à l'inverse."""
        if key not in self.at:
            return []
        ri, i, _s = self.at[key]
        turn = self.turns[ri]
        return [] if len(turn) < 2 else [(turn[(i + 1) % len(turn)], 1), (turn[(i - 1) % len(turn)], -1)]

    def path(self, a, b, sense: int) -> list:
        """Points du bord entre les bouts a et b, les deux exclus."""
        from bisect import bisect_left, bisect_right
        ri, _i, sa = self.at[a]
        ring, cum = self.rings[ri], self.cums[ri]
        n, L = len(ring) - 1, cum[-1]                     # le dernier point répète le premier
        span = self.length(a, b, sense)
        i = bisect_right(cum, sa + 1e-7) if sense > 0 else bisect_left(cum, sa - 1e-7) - 1
        out = []
        for _k in range(n):
            i %= n
            d = (cum[i] - sa) % L if sense > 0 else (sa - cum[i]) % L
            if d >= span - 1e-7:
                break
            out.append(ring[i])
            i += sense
        return out

    def length(self, a, b, sense: int) -> float:
        L = self.cums[self.at[a][0]][-1]
        sa, sb = self.at[a][2], self.at[b][2]
        return (sb - sa) % L if sense > 0 else (sa - sb) % L


def sweep_chains(zone, rows, direction: str = 'aller_retour') -> list:
    """Passes d'une zone, comme TE13 : chaque chaîne commence par une rangée parcourue vers les x décroissants du repère (« en avalant » : croissants), puis passe à la
    rangée du dessous si son bout est le voisin immédiat sur le bord (aucun autre bout de rangée entre les deux), sinon s'arrête. Dans le même sens (opposition, avalant),
    la rangée suivante repart du même côté. Rend [chaîne], chaîne : liste de morceaux [(segment, liaison)] ; `liaison` : points du bord avant le segment, [] pour le premier."""
    edges = _ZoneEdges(zone, rows)
    used: set = set()
    chains = []
    start_end = 1 if direction == 'avalant' else 0        # le bout atteint à la fin de la première rangée : 0, le x le plus bas
    for k0, row in enumerate(rows):
        for j0 in range(len(row)):
            if (k0, j0) in used:
                continue
            used.add((k0, j0))
            chain = [(row[j0] if start_end else row[j0][::-1], [])]
            k, j, end = k0, j0, start_end
            while k + 1 < len(rows):
                best = None
                for other, sense in edges.neighbours((k, j, end)):
                    if other[0] == k + 1 and (other[0], other[1]) not in used and (direction == 'aller_retour' or other[2] == end):
                        n = edges.length((k, j, end), other, sense)
                        if best is None or n < best[0]:
                            best = (n, other, sense)
                if best is None:
                    break
                _n, other, sense = best
                link = edges.path((k, j, end), other, sense)
                k, j = other[0], other[1]
                used.add((k, j))
                if direction == 'aller_retour':
                    seg = rows[k][j] if other[2] == 0 else rows[k][j][::-1]
                    end = 1 - other[2]
                else:
                    seg = rows[k][j] if start_end else rows[k][j][::-1]
                chain.append((seg, link))
            chains.append(chain)
    return chains


def _order_sweep_chains(chains: list) -> list:
    """TE13 : la première, puis au plus proche du départ de chacune."""
    if not chains:
        return []
    rest, out = list(chains[1:]), [chains[0]]
    while rest:
        pos = out[-1][-1][0][-1]
        i = min(range(len(rest)), key=lambda n: math.dist(rest[n][0][0][0][:2], pos[:2]))
        out.append(rest.pop(i))
    return out


def _sweep_entry(em, pts: list, z_from: float, z: float, angle) -> None:
    """Entrée d'une passe de balayage. En plongée angulaire, relevé dans TE13 : l'outil part de la passe d'avant le long de son trajet, puis revient au point de
    départ en continuant de descendre. Trajet trop court : autant d'allers et retours qu'il faut pour tenir l'angle ;
    moins de `RAMP_LEAST` : il plonge (25/12 : une rangée de 0,7 µm en donnait 4 000 sur place, à chaque passe)."""
    em.travel(*pts[0][:2])
    if angle is None or z >= z_from:
        em.plunge(z)
        return
    cum = _cum(pts)
    if cum[-1] < RAMP_LEAST:
        em.plunge(z)
        return
    em.plunge(z_from)
    half = (z_from - z) / math.tan(math.radians(angle)) / 2
    turns = max(1, int(math.ceil(half / cum[-1] - 1e-9))) if cum[-1] > 1e-9 else 0
    if not turns:
        em.plunge(z)
        return
    half = min(half, cum[-1])
    dz = (z_from - z) / (2 * turns)
    tip = _point_at(pts, cum, half)
    between = [(p, s) for p, s in zip(pts, cum) if 1e-9 < s < half - 1e-9]
    zz = z_from
    for _k in range(turns):
        for p, s in between:
            em.feed(p[0], p[1], zz - dz * s / half)
        zz -= dz
        em.feed(tip[0], tip[1], zz)
        for p, s in between[::-1]:
            em.feed(p[0], p[1], zz - dz * (1.0 - s / half))
        zz -= dz
        em.feed(pts[0][0], pts[0][1], zz)


def _sweep_zone_level(op, em, zone, angle, step, tp, z, z_from, ramp, contour, memo: dict) -> None:
    """Une passe sur une zone : cassé d'angle avant ou après, rangées en chaînes, comme TE13."""
    when = getattr(op, 'sweep_contour', 'apres')
    direction = getattr(op, 'sweep_direction', 'aller_retour')

    def ring_pass():
        for pts, _c in contour:
            _sweep_entry(em, pts, z_from, z, ramp)
            for p in pts[1:]:
                em.feed(p[0], p[1], z)

    key = (id(zone), round(angle, 6))
    if key not in memo:                                   # les mêmes rangées à chaque passe
        rows = sweep_rows(zone, angle, step)
        if rows is None:
            tp.warnings.append('balayage : pas trop fin pour cette surface')
            rows = []
        by_zone = getattr(op, 'sweep_by_zone', True)
        memo[key] = (rows, _order_sweep_chains(sweep_chains(zone, rows, direction)) if by_zone else [])
    rows, chains = memo[key]
    if when == 'avant':
        ring_pass()
    if getattr(op, 'sweep_by_zone', True):
        for chain in chains:
            if direction == 'aller_retour':
                first = chain[0][0]
                _sweep_entry(em, first, z_from, z, ramp)
                for seg, link in chain:
                    for p in link:
                        em.feed(p[0], p[1], z)
                    for p in seg:
                        em.feed(p[0], p[1], z)
            else:
                # chaque rangée dans le même sens : l'outil remonte entre deux
                for seg, _link in chain:
                    _sweep_entry(em, list(seg), z_from, z, ramp)
                    em.feed(seg[-1][0], seg[-1][1], z)
    else:
        # avec sauts d'îlots, relevé dans TE13 : rangée après rangée, en sautant ce qui n'est pas à usiner ; la rangée du bas va vers les x croissants
        count = len(rows)
        for k, row in enumerate(rows):
            segs = row if (count - 1 - k) % 2 == 0 else [c[::-1] for c in reversed(row)]
            for seg in segs:
                if direction != 'aller_retour':
                    down = direction == 'opposition'
                    seg = sorted(seg, key=lambda p: _along(p, angle), reverse=down)
                _sweep_entry(em, list(seg), z_from, z, ramp)
                for p in seg[1:]:
                    em.feed(p[0], p[1], z)
    if when == 'apres':
        ring_pass()


def _ring_area(pts: list) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:])) / 2


def _along(p, angle: float) -> float:
    a = math.radians(angle)
    return p[0] * math.cos(a) + p[1] * math.sin(a)


def _sweep_te(doc, setup, op, tool, tp, em, here, reg, first, step, tol, qs) -> None:
    """Balayage relevé dans TE13 : forme par forme (passe par passe sur tout le dessin en ordre global, sinon chaque forme jusqu'au fond)."""
    import shapely
    from shapely.geometry import LineString
    zones = _nearest_first(_solid_parts(first), em.pos[:2] if em.pos is not None else here)
    zs = op_levels(op, tool)
    region_right = not op.climb
    ramp = ramp_angle_of(op) if op.ramp else None
    cs = float(getattr(op, 'sweep_contour_stock', -1.0))
    ring = first
    if 0 <= cs < op.stock:                                # cassé d'angle plus près du bord que les hachures
        ring = erode(reg, cut_radius(op, tool) + cs, qs)
        tp.warnings.append(f'balayage : surépaisseur {op.stock:g} mm sur les hachures, {cs:g} mm au cassé d\'angle')
    starts = start_marks(doc, op, tol)
    near = 3.0 * (cut_radius(op, tool) + op.stock) + 10 * tol
    plan = {}
    edges = rings_of(ring, region_right)                 # une fois, pas une fois par zone
    tree = shapely.STRtree([LineString([p[:2] for p in pts]) for pts in edges])
    mode = getattr(op, 'sweep_angle_mode', 'fixe')
    start = float(getattr(op, 'sweep_angle', 0.0) or 0.0)
    incr = float(getattr(op, 'sweep_angle_incr', 90.0) or 0.0)
    for zi, zone in enumerate(zones):
        near_zone = zone.buffer(abs(op.stock - max(cs, 0.0)) + op.stock + 1e-3)
        rings = [edges[k] for k in sorted(tree.query(near_zone, predicate='intersects').tolist())]
        if len(rings) > 1:                                # relevé dans TE13 : les trous d'abord, le bord extérieur ensuite
            rings.sort(key=lambda pts: abs(_ring_area(pts)))
        chains = apply_starts([(p, True) for p in rings], starts, near, cut_radius(op, tool) + op.stock)[0] if starts else [(p, True) for p in rings]
        plan[zi] = (zone, sweep_best_angle(zone) if mode == 'optimise' else start, chains)
    if getattr(op, 'sweep_contour', 'apres') == 'sans':
        plan = {zi: (z, a, []) for zi, (z, a, _c) in plan.items()}

    memo: dict = {}

    def level(zi, li):
        zone, base, contour = plan[zi]
        angle = base + li * incr if mode == 'croise' else base
        _sweep_zone_level(op, em, zone, angle, step, tp, zs[li], zs[li - 1] if li else 0.0, ramp, contour, memo)

    if getattr(op, 'pass_order', 'poche') == 'global':
        for li in range(len(zs)):
            for zi in plan:
                level(zi, li)
    else:
        for zi in plan:
            for li in range(len(zs)):
                level(zi, li)
    if op.finish and op.stock > 0:
        finish_pass(em, op, tool, tp, reg, region_right, zs, qs)


def sweep_angles(op, zone) -> list[float]:
    """Angles des passes d'un balayage : fixe ; optimisé (le long du grand côté
    du plus petit rectangle qui contient la zone : moins de remontées) ;
    croisé (X et Y : l'angle puis +90°)."""
    mode = getattr(op, 'sweep_angle_mode', 'fixe')
    a = float(getattr(op, 'sweep_angle', 0.0) or 0.0)
    if mode == 'optimise' and not zone.is_empty:
        rect = zone.minimum_rotated_rectangle
        c = list(rect.exterior.coords) if rect.geom_type == 'Polygon' else []
        if len(c) >= 3:
            e = max(((c[0], c[1]), (c[1], c[2])), key=lambda s: math.dist(*s))
            a = math.degrees(math.atan2(e[1][1] - e[0][1], e[1][0] - e[0][0]))
    return [a, a + 90.0] if mode == 'croise' else [a]


def _sweep_pocket(op, tool, tp, em, here, reg, first, allowed, step, tol, qs, finish: bool = True) -> None:
    """Balayage (TypeEdit) : évidage par passes parallèles à l'angle choisi,
    en aller-retour sans remonter tant que la liaison reste dans la poche,
    ou toutes dans le même sens (en opposition / en avalant) ; tour du
    contour (cassé d'angle) avant ou après."""
    from shapely.geometry import LineString
    by_zone = bool(getattr(op, 'sweep_by_zone', False))
    zones = _solid_parts(first) if by_zone else []
    if len(zones) > 1:                                   # TypeEdit : une zone entière, avant de commencer la suivante
        for zone in _nearest_first(zones, em.pos[:2] if em.pos is not None else here):
            _sweep_pocket(op, tool, tp, em, here, reg, zone, allowed, step, tol, qs, finish=False)
        if finish and op.finish and op.stock > 0:        # la finition une fois, après toutes les zones
            finish_pass(em, op, tool, tp, reg, not op.climb, op_levels(op, tool), qs)
        return
    inside = within_test(allowed)
    region_right = not op.climb
    cs = float(getattr(op, 'sweep_contour_stock', -1.0))
    ring = first
    if 0 <= cs < op.stock:                               # cassé d'angle plus près du bord que les hachures
        ring = erode(reg, cut_radius(op, tool) + cs, qs)
        note = f'balayage : surépaisseur {op.stock:g} mm sur les hachures, {cs:g} mm au cassé d\'angle'
        if note not in tp.warnings:
            tp.warnings.append(note)
    contour = [pts for pts in rings_of(ring, region_right)]
    if by_zone:                                          # le cassé d'angle de cette zone seulement
        near = first.buffer(op.stock + 1e-3)
        contour = [pts for pts in contour if near.intersects(LineString([p[:2] for p in pts]))]
    direction = getattr(op, 'sweep_direction', 'aller_retour')
    when = getattr(op, 'sweep_contour', 'apres')
    nets = []
    for a in sweep_angles(op, first):
        rows = _hatch_rows(first, a, step)
        if rows is None:
            tp.warnings.append('balayage : pas trop fin pour cette surface')
            return
        segs = [c for row in rows for c in row]
        if direction != 'aller_retour':
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            want = 1.0 if direction == 'avalant' else -1.0
            segs = [c if ((c[-1][0] - c[0][0]) * ca + (c[-1][1] - c[0][1]) * sa) * want >= 0 else c[::-1]
                    for c in segs]
        nets.append(segs)
    zs = op_levels(op, tool)
    if getattr(op, 'sweep_texture', False):
        _texture_strokes(op, em, nets)
        return

    def contour_pass(z):
        for pts, _c in order_chains([(p, True) for p in contour], em.pos or here):
            cut_chain(em, pts, True, [z])
    for z in zs:
        if when == 'avant':
            contour_pass(z)
        for segs in nets:
            for c in segs:
                if em.pos is not None and em.pos[2] <= z + 1e-9 and \
                        inside(LineString([em.pos[:2], c[0][:2]])):
                    em.feed(c[0][0], c[0][1], z)             # liaison dans la poche, sans remonter
                else:
                    em.travel(*c[0][:2])
                    em.plunge(z)
                for p in c[1:]:
                    em.feed(p[0], p[1], z)
        if when == 'apres':
            contour_pass(z)
    if finish and op.finish and op.stock > 0:
        finish_pass(em, op, tool, tp, reg, region_right, zs, qs)


def texture_strokes(segs: list, op, rnd) -> list[list[tuple[float, float, float]]]:
    """Coups de gouge le long des passes : longueur au hasard entre
    tex_len_min et tex_len_max, profondeur entre tex_depth_min et
    tex_depth_max (creux au milieu du coup, à fleur aux bouts), chaque coup
    reprenant le précédent de `tex_overlap` %."""
    lo_l, hi_l = sorted((max(0.05, op.tex_len_min), max(0.05, op.tex_len_max)))
    lo_d, hi_d = sorted((abs(op.tex_depth_min), abs(op.tex_depth_max)))
    ov = min(0.9, max(0.0, op.tex_overlap / 100.0))
    out = []
    for c in segs:
        cum = _cum(c)
        L = cum[-1]
        s = 0.0
        while s < L - 1e-6:
            ln = rnd.uniform(lo_l, hi_l)
            e = min(L, s + ln)
            depth = rnd.uniform(lo_d, hi_d)
            n = max(4, int((e - s) / 0.2))
            n += n % 2                                     # nombre pair : le creux du coup est atteint
            pts = []
            for k in range(n + 1):
                t = s + (e - s) * k / n
                x, y = _point_at(c, cum, t)[:2]
                pts.append((x, y, -depth * math.sin(math.pi * k / n)))
            out.append(pts)
            if e >= L - 1e-6:
                break
            s = e - (e - s) * ov
    return out


def _texture_strokes(op, em, nets) -> None:
    """Balayage texturé : chaque coup est une descente en arc jusqu'à sa
    profondeur puis une remontée, l'outil restant à l'approche entre deux."""
    import random
    rnd = random.Random(int(getattr(op, 'tex_seed', 1)))
    for segs in nets:
        for pts in texture_strokes(segs, op, rnd):
            em.travel(pts[0][0], pts[0][1])
            em.plunge(pts[0][2])
            for x, y, z in pts[1:]:
                em.feed(x, y, z)


#: perçage : points percés parmi les objets choisis (TypeEdit : filtre de sélection)
DRILL_POINTS = {'cercles': 'Centres des cercles et marqueurs', 'marqueurs': 'Marqueurs seulement',
                'depart': 'Point de départ des traits ouverts', 'arrivee': "Point d'arrivée des traits ouverts",
                'depart_arrivee': 'Départ et arrivée (contours fermés : départ)',
                'centres': 'Centre des contours fermés (braille)'}
DRILL_MODES = {'debourrage': 'En passes, remontée au dégagement', 'brise_copeau': 'En passes, petit recul (brise-copeau)',
               'simple': 'Une seule passe'}
#: recul du brise-copeau (mm)
CHIP_BREAK = 0.3


def hole_centers(doc, op) -> list[tuple[float, float, float]]:
    """(x, y, rayon) des trous à percer, selon `op.drill_points` (rayon 0 : un point)."""
    from ..core import forms as F
    from ..core.holes import circle_of
    mode = getattr(op, 'drill_points', 'cercles') or 'cercles'
    out = []
    for it in source_items(doc, op):
        sp = F.spec_of(it) if isinstance(it, Shape) else None
        if sp is not None and getattr(sp, 'kind', '') == 'marker':
            if mode in ('cercles', 'marqueurs'):
                out.append((float(sp.cx), float(sp.cy), 0.0))
            continue
        if mode == 'cercles':
            c = circle_of(it)
            if c is not None:
                out.append(c)
        elif mode in ('depart', 'arrivee', 'depart_arrivee', 'centres') and isinstance(it, Shape):
            for c in it.path.contours:
                if not c.segments:
                    continue
                if mode == 'centres':
                    if c.closed:
                        from ..core.cadtools import mass_properties
                        g = mass_properties(Path([c]))
                        if g and g.get('area', 0) > 1e-12:
                            out.append((*g['centroid'], 0.0))
                    continue
                if mode in ('depart', 'depart_arrivee') and (not c.closed or mode == 'depart_arrivee'):
                    out.append((*c.start, 0.0))
                if not c.closed and mode in ('arrivee', 'depart_arrivee'):
                    out.append((*c.segments[-1].end, 0.0))
    return out


def _drill(doc, setup, op, tool, tp, em, here) -> None:
    holes = hole_centers(doc, op)
    if not holes:
        tp.warnings.append('perçage : aucun cercle parmi les objets choisis'
                           if getattr(op, 'drill_points', 'cercles') == 'cercles' else
                           'perçage : aucun point à percer parmi les objets choisis (voir « Points percés »)')
        return
    mode = getattr(op, 'drill_mode', 'debourrage')
    slow = bool(getattr(op, 'drill_feed_retract', False))

    def up(x, y, z):                                     # remontée : rapide, ou en vitesse de travail
        em.moves.append(Move('feed' if slow else 'rapid', x, y, z))
        em.pos = (x, y, z)
    big = [h for h in holes if h[2] > tool.diameter / 2 + 0.01]
    if big:
        tp.warnings.append(f'perçage : {len(big)} cercle(s) plus grand(s) que le foret '
                           '(percés au centre ; utiliser une poche pour les agrandir)')
    depth = abs(op.depth)
    for h in _near_order(holes, here):
        em.travel(h[0], h[1])
        if op.peck > 0 and op.peck < depth and mode != 'simple':
            z = 0.0
            while z > -depth + 1e-9:
                z = max(-depth, z - op.peck)
                em.plunge(z)
                if z > -depth + 1e-9:
                    if mode == 'brise_copeau':               # petit recul, sans sortir du trou
                        up(h[0], h[1], z + CHIP_BREAK)
                    else:
                        up(h[0], h[1], op.clear_z)
                        em.moves.append(Move('rapid', h[0], h[1], z + 0.1))
                        em.pos = (h[0], h[1], z + 0.1)
        else:
            em.plunge(-depth)
        up(h[0], h[1], op.clear_z)


# --- trous : taraudage, perçage à la fraise, ébavurage (opérations de NeoDrive) ---------------
def _helix(em: Emitter, cx: float, cy: float, r: float, z_from: float, z_to: float, pitch: float,
           ccw: bool, step_deg: float = 10.0, a0: float = 0.0) -> float:
    """Hélice de rayon r autour de (cx, cy), de z_from à z_to, `pitch` par
    tour, depuis l'angle `a0` (radians ; 0 : le point (cx + r, cy)) ;
    aplatie tous les `step_deg`. Rend l'angle d'arrivée."""
    a, steps, apart = _helix_steps(r, z_from, z_to, pitch, ccw, step_deg, a0)
    _around(em, cx, cy, steps, apart)
    return a


def _shortest(steps: list) -> float:
    return min((math.dist(p, q) for p, q in zip(steps, steps[1:])), default=math.inf)


@_functools.lru_cache(maxsize=32, typed=True)
def _helix_steps(r: float, z_from: float, z_to: float, pitch: float, ccw: bool, step_deg: float, a0: float) -> tuple:
    """(angle d'arrivée, points de `_helix` depuis son axe, le plus court pas) : les mêmes pour tous les trous de même
    rayon (4 000 trous : 6 millions de sinus et de cosinus)."""
    turns = abs(z_to - z_from) / max(pitch, 1e-6)
    n = max(1, int(math.ceil(turns * 360.0 / step_deg)))
    sign = 1.0 if ccw else -1.0
    a, steps = a0, []
    for k in range(1, n + 1):
        t = k / n
        a = a0 + sign * math.radians(turns * 360.0 * t)
        steps.append((r * math.cos(a), r * math.sin(a), z_from + (z_to - z_from) * t))
    return a, steps, _shortest(steps)


@_functools.lru_cache(maxsize=32, typed=True)
def _circle_steps(r: float, z: float, a0: float, ccw: bool, step_deg: float) -> tuple:
    """(points de `_circle_at` depuis le centre, le plus court pas)"""
    n = int(math.ceil(360.0 / step_deg))
    sign = 1.0 if ccw else -1.0
    steps = []
    for k in range(1, n + 1):
        a = a0 + sign * 2 * math.pi * k / n
        steps.append((r * math.cos(a), r * math.sin(a), z))
    return steps, _shortest(steps)


def _around(em: Emitter, cx: float, cy: float, steps: list, apart: float) -> None:
    """`em.feed` de chaque point de `steps`, autour de (cx, cy). `apart`, leur plus court pas : loin au-dessus de ce que
    `feed` saute, les mouvements sont posés d'un trait."""
    if not steps:
        return
    if not apart > 1e-6 or not max(abs(cx), abs(cy)) < 1e6:
        for x, y, z in steps:
            em.feed(cx + x, cy + y, z)
        return
    x, y, z = steps[0]
    em.feed(cx + x, cy + y, z)                           # (le premier : peut-être déjà là)
    if em.fin:
        em.moves += [Move('feed', cx + x, cy + y, z, fin=True) for x, y, z in steps[1:]]
    else:
        em.moves += [Move('feed', cx + x, cy + y, z) for x, y, z in steps[1:]]
    x, y, z = steps[-1]
    em.pos = (cx + x, cy + y, z)


def tangent_arc(p, tangent, center, sweep_deg: float, arrive: bool, step_deg: float = 10.0) -> list:
    """Arc de cercle de centre `center` passant par `p` avec la tangente
    `tangent` en p : `arrive` — l'arc de `sweep_deg` qui finit en p ; sinon
    celui qui en part. Points (sans p à l'arrivée, sans p au départ)."""
    R = math.dist(p, center)
    th = math.atan2(p[1] - center[1], p[0] - center[0])
    sgn = 1.0 if (-math.sin(th) * tangent[0] + math.cos(th) * tangent[1]) >= 0 else -1.0
    sw = math.radians(sweep_deg)
    n = max(2, int(math.ceil(sweep_deg / step_deg)))
    if arrive:
        angs = [th - sgn * sw * (1 - k / n) for k in range(n)]
    else:
        angs = [th + sgn * sw * k / n for k in range(1, n + 1)]
    return [(center[0] + R * math.cos(a), center[1] + R * math.sin(a)) for a in angs]


def _circle_at(em: Emitter, cx: float, cy: float, r: float, z: float, ccw: bool, step_deg: float = 10.0) -> None:
    """Un tour complet à la cote z, depuis la position courante sur le cercle."""
    a0 = math.atan2(em.pos[1] - cy, em.pos[0] - cx)
    _around(em, cx, cy, *_circle_steps(r, z, a0, ccw, step_deg))


def _near_order(holes, here):
    """Les trous du plus proche au plus proche (à égalité, le premier). Beaucoup de trous : numpy écarte d'abord ceux
    qui ne peuvent pas être le plus proche, `math.dist` départage les autres — le même ordre."""
    if len(holes) > 64:
        import numpy as np
        xy = np.array([h[:2] for h in holes], dtype=float)
        if np.isfinite(xy).all() and np.abs(xy).max() < 1e9:
            pos = here
            for _ in range(len(holes)):
                d = (xy[:, 0] - pos[0]) ** 2 + (xy[:, 1] - pos[1]) ** 2
                close = np.flatnonzero(d <= d.min() * (1 + 1e-9) + 1e-18).tolist()
                k = min(close, key=lambda i: math.dist(holes[i][:2], pos[:2]))
                xy[k] = np.inf                           # fait
                yield holes[k]
                pos = holes[k]
            return
    rest, pos = list(holes), here
    while rest:
        h = min(rest, key=lambda c: math.dist(c[:2], pos[:2]))
        rest.remove(h)
        yield h
        pos = h


def _thread(doc, setup, op, tool, tp, em, here) -> None:
    """Taraudage à la fraise à fileter : au centre de chaque cercle, hélice
    du filetage (Ø nominal, pas ISO ou choisi) — avalant : du fond vers le
    haut ; en opposition : du haut vers le fond."""
    from .model import THREADS
    holes = hole_centers(doc, op)
    if not holes:
        tp.warnings.append('taraudage : aucun cercle parmi les objets choisis')
        return
    name = op.thread if op.thread in THREADS else 'M4'
    nominal, iso_pitch, pre = THREADS[name]
    pitch = op.pitch or iso_pitch
    ext = bool(getattr(op, 'thread_external', False))
    r = nominal / 2 + tool.diameter / 2 if ext else nominal / 2 - tool.diameter / 2
    if r <= 0.02:
        tp.warnings.append(f'taraudage : fraise trop grosse pour {name} (Ø {tool.diameter:g} mm)')
        return
    depth = abs(op.depth)
    # filet à droite, dedans comme dehors : sens trigonométrique en remontant, horaire en descendant ; l'avalant
    # remonte dans un trou et descend autour d'un téton (il y tourne dans l'autre sens)
    up = op.climb != ext
    ccw = (not op.thread_left) if up else op.thread_left
    a0 = math.radians(float(getattr(op, 'thread_start_angle', 0.0) or 0.0))
    arc = getattr(op, 'thread_lead', 'droit') == 'arc'
    d = max(0.05, float(getattr(op, 'thread_lead_dist', 1.0) or 1.0))
    for cx, cy, rc in _near_order(holes, here):
        if not ext and abs(2 * rc - pre) > 0.3 and abs(2 * rc - nominal) > 0.3:
            tp.warnings.append(f'taraudage {name} : cercle de Ø {2 * rc:.2f} mm (avant-trou attendu Ø {pre:g})')
        bore = pre if abs(2 * rc - nominal) <= 0.3 else 2 * rc        # (cercle au Ø nominal : l'avant-trou attendu)
        note = f'taraudage {name} : fraise de Ø {tool.diameter:g} mm plus grosse que l\'avant-trou (Ø {bore:.3g}) — ' \
               'elle descendrait dans la matière'
        if not ext and tool.diameter > bore + 1e-6 and note not in tp.warnings:
            tp.warnings.append(note)
        z_from, z_to = (-depth, 0.0) if up else (0.0, -depth)
        u = (math.cos(a0), math.sin(a0))
        S = (cx + r * u[0], cy + r * u[1])
        t = (-u[1], u[0]) if ccw else (u[1], -u[0])
        if ext:                                          # dehors : de la distance d'entrée vers le filet
            start = (S[0] + d * u[0], S[1] + d * u[1])
            lead = tangent_arc(S, t, start, 90.0, True) if arc else []
            em.travel(*(lead[0] if lead else start))
        else:                                            # dedans : du centre du trou
            lead = tangent_arc(S, t, (cx + r / 2 * u[0], cy + r / 2 * u[1]), 180.0, True) if arc else []
            em.travel(cx, cy)
        em.plunge(z_from)
        for q in lead[1:] if ext else lead:
            em.feed(q[0], q[1], z_from)
        em.feed(S[0], S[1], z_from)                      # sur le filet
        ae = _helix(em, cx, cy, r, z_from, z_to, pitch, ccw, a0=a0)
        ue = (math.cos(ae), math.sin(ae))
        E = (cx + r * ue[0], cy + r * ue[1])
        te = (-ue[1], ue[0]) if ccw else (ue[1], -ue[0])
        if arc:                                          # sortie tangente
            c_out = (E[0] + d * ue[0], E[1] + d * ue[1]) if ext else (cx + r / 2 * ue[0], cy + r / 2 * ue[1])
            for q in tangent_arc(E, te, c_out, 90.0 if ext else 180.0, False):
                em.feed(q[0], q[1], em.pos[2])
        elif ext:
            em.feed(E[0] + d * ue[0], E[1] + d * ue[1], em.pos[2])
        else:
            em.feed(cx, cy, em.pos[2])                   # dégagement au centre
        em.retract()
        if not ext and abs(pitch - iso_pitch) < 1e-9:    # le cycle des machines file dedans, au pas ISO : sinon, il
            tp.cycles.append({'kind': 'taraudage', 'x': cx, 'y': cy, 'depth': depth, 'thread': name,    # plongerait
                              'pitch': pitch, 'left': op.thread_left, 'climb': op.climb})     # au milieu du téton


def _helix_bore(doc, setup, op, tool, tp, em, here) -> None:
    """Perçage à la fraise : hélice descendante au Ø du trou (passe en Z
    par tour), un tour au fond, retour au centre. Un trou de plus de deux
    Ø de fraise est vidé : des hélices du centre vers le bord, chacune à
    toute la profondeur (demande du 23/12). `keep_core` : celle du bord
    seule, et un avertissement dit le noyau. Le cycle de la machine reste
    dans les deux cas (il fraise le trou à sa façon)."""
    holes = hole_centers(doc, op)
    if not holes:
        tp.warnings.append('perçage à la fraise : aucun cercle parmi les objets choisis')
        return
    depth = abs(op.depth)
    step = op.step_down or tool.step_down or 0.2
    rt = tool.diameter / 2
    ccw = op.climb                                       # trou : matière dehors, avalant = sens trigo
    for cx, cy, rc in _near_order(holes, here):
        rh = op.hole_diameter / 2 if op.hole_diameter > 0 else rc
        r = rh - rt
        if r < -1e-6:
            tp.warnings.append(f'perçage à la fraise : trou Ø {2 * rh:.2f} plus petit que la fraise')
            continue
        if bore_core(r, rt):
            keep = getattr(op, 'keep_core', False)
            for rr in [r] if keep else bore_rings(r, tool):
                fine = 10.0 if rr < r else min(10.0, 2 * math.degrees(math.acos(1 - BORE_TOL / r)))
                em.travel(cx + rr, cy)
                em.plunge(0.0)
                _helix(em, cx, cy, rr, 0.0, -depth, step, ccw, fine)
                _circle_at(em, cx, cy, rr, -depth, ccw, fine)
                k = 1 - min(0.1, rt / 10) / rr           # à peine décollé, là où l'hélice s'arrête, puis remontée
                em.feed(cx + (em.pos[0] - cx) * k, cy + (em.pos[1] - cy) * k, -depth)     # dans la saignée
                em.retract()
            if keep:
                note = (f'perçage à la fraise : trou Ø {2 * rh:.2f}, un noyau de Ø {2 * (r - rt):.2f} reste au milieu '
                        '(« Garder le noyau » est coché) ; dans un trou traversant, il se détache au fond')
                tp.warnings += [note] if note not in tp.warnings else []
        else:
            em.travel(cx + max(r, 0.0), cy)
            if r < 0.005:                                # fraise au Ø du trou : plongée
                em.plunge(-depth)
            else:
                em.plunge(0.0)
                _helix(em, cx, cy, r, 0.0, -depth, step, ccw)
                _circle_at(em, cx, cy, r, -depth, ccw)
                em.feed(cx, cy, -depth)
            em.retract()
        if cycle_faithful(op, tool, 'percage_fraise'):
            tp.cycles.append({'kind': 'percage_fraise', 'x': cx, 'y': cy, 'depth': depth, 'diameter': 2 * rh,
                              'infeed': step})


def _chamfer(doc, setup, op, tool, tp, em, here) -> None:
    """Ébavurage des trous : l'outil conique plonge au centre jusqu'à ce que
    son cône dépasse le bord du trou de la largeur voulue (surépaisseur,
    0,2 mm par défaut)."""
    holes = hole_centers(doc, op)
    if not holes:
        tp.warnings.append('ébavurage : aucun cercle parmi les objets choisis')
        return
    if tool.kind != 'conique' or not tool.angle:
        tp.warnings.append('ébavurage : outil conique attendu')
        return
    half = math.radians(tool.angle / 2)
    width = op.stock if op.stock > 0 else 0.2
    for cx, cy, rc in _near_order(holes, here):
        target = rc + width
        if target > tool.diameter / 2 + 1e-9:
            tp.warnings.append(f'ébavurage : trou Ø {2 * rc:.2f} trop grand pour l\'outil (Ø {tool.diameter:g})')
            continue
        depth = max(0.0, (target - tool.tip / 2) / math.tan(half))
        em.travel(cx, cy)
        em.plunge(-depth)
        em.retract()
        tp.cycles.append({'kind': 'chanfrein', 'x': cx, 'y': cy, 'depth': depth})


def bore_core(r: float, rt: float) -> bool:
    """Un perçage à la fraise de rayon `rt`, son centre sur un cercle de rayon `r`, laisse-t-il un noyau ? (Un reste
    plus fin que le dixième de la fraise est emporté par le retour au centre.)"""
    return r - rt > 0.2 * rt


#: écart d'un segment au cercle, sur le bord d'un grand trou fraisé (mm)
BORE_TOL = 0.005


def bore_rings(r: float, tool) -> list:
    """Les rayons des hélices qui vident un grand trou, du centre au bord `r` : la première ne laisse rien au milieu,
    les autres se recouvrent du recouvrement de l'outil (0,4 Ø d'office, 0,9 au plus)."""
    first = 0.45 * tool.diameter
    step = min(max(tool.stepover or 0.4, 0.02), 0.9) * tool.diameter
    n = max(1, math.ceil((r - first) / step - 1e-9))
    return [first + (r - first) * k / n for k in range(n)] + [r]


# --- formes simples : cycles des machines (cercles, rectangles) --------------------------------
def cycle_faithful(op, tool, kind: str) -> bool:
    """Le cycle de la machine (`shape_cycles`) usine-t-il ce que montre le parcours ? Il ne connaît que la forme, la
    profondeur, une passe égale et le diamètre de l'outil : tout réglage qu'il ne porte pas (surépaisseur laissée,
    décalage, boucles, trochoïdal, rampe, passes choisies, opposition, cône) demande les mouvements. Il usine
    toujours à la cote finie : une surépaisseur ne lui convient qu'avec la passe de finition qui l'enlève. Le perçage à
    la fraise n'y choisit que son sens, un surfaçage rien de cela : passes égales, fraise droite."""
    if kind == 'percage_fraise':
        return bool(op.climb)
    if kind == 'surfacage':
        return abs(cut_radius(op, tool) - tool.diameter / 2) <= 1e-6 and not str(op.pass_depths or '').strip()
    if abs(cut_radius(op, tool) - tool.diameter / 2) > 1e-6 or not op.climb or str(op.pass_depths or '').strip():
        return False
    if op.stock and not op.finish:
        return False
    return kind == 'poche' or not (op.ramp or op.offset_add or op.corner_round or op.corner_loops or op.trochoidal
                                   or op.common_line and op.side == 'exterieur')


def shape_cycles(doc, op, kind: str, depth: float, infeed: float, stepover: float, diameter: float = 0.0) -> list:
    """Cycles équivalents d'une poche (`kind` 'poche') ou d'un détourage
    ('contour') si chaque forme est un cercle ou un rectangle droit, toutes
    disjointes ; sinon [] (la machine reçoit les mouvements). [] aussi quand une forme est plus petite que l'outil
    (`diameter`), que deux formes détourées dehors sont plus proches que lui, ou qu'un pontet est posé à la main : le
    cycle, qui ne connaît qu'une forme, entamerait la pièce."""
    from ..core.holes import circle_of, rect_of
    items = [it for it in source_items(doc, op) if item_geometry(it)]
    if not items or (kind == 'contour' and (has_tabs(op) or any(
            (getattr(it, 'extra', None) or {}).get('tabs_xy') for it in items))):
        return []
    out = []
    side = {'interieur': 'Inside', 'exterieur': 'Outside', 'sur': 'Over'}.get(op.side, 'Outside')
    for it in items:
        c = circle_of(it)
        if c is not None:
            if kind == 'poche':
                out.append({'kind': 'poche_cercle', 'x': c[0], 'y': c[1], 'diameter': 2 * c[2], 'depth': depth,
                            'infeed': infeed, 'stock': op.stock, 'stepover': stepover})
            else:
                out.append({'kind': 'decoupe_cercle', 'x': c[0], 'y': c[1], 'diameter': 2 * c[2], 'depth': depth,
                            'infeed': infeed, 'side': side})
            continue
        r = rect_of(it)
        if r is None:
            return []
        base = {'x': r[0], 'y': r[1], 'width': r[2], 'height': r[3], 'corner': r[4], 'depth': depth,
                'infeed': infeed}
        if kind == 'poche':
            out.append({'kind': 'poche_rectangle', **base, 'stock': op.stock, 'stepover': stepover})
        else:
            out.append({'kind': 'decoupe_rectangle', **base, 'side': side})
    # formes disjointes seulement (une lettre dans un cadre n'est pas une poche simple)
    boxes = [it.bbox() for it in items]
    inside = kind == 'poche' or op.side == 'interieur'
    if inside and any(min(b[2] - b[0], b[3] - b[1]) <= diameter + 1e-6 for b in boxes):
        return []
    apart = diameter - 1e-6 if kind == 'contour' and op.side == 'exterieur' else 0.0
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                return []
            if math.hypot(max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3])) < apart:
                return []
    return out


#: passes d'un surfaçage au plus ; au-delà (des mois d'usinage), un objet est perdu au loin
FACE_MAX = 1_000_000


def _facing(doc, setup, op, tool, tp, em, here) -> None:
    """Surfaçage : passes parallèles sur l'encombrement des objets choisis
    (sinon la plaque ; plusieurs cercles ou rectangles disjoints : chacun le
    sien, `facing_shapes`), débordement compris, à chaque passe en Z ; angle des
    passes réglable. Sens des passes (`face_direction`) : aller-retour, ou
    toutes en avalant (la matière pas encore surfacée à droite de l'outil,
    broche en sens horaire), ou toutes en opposition (à gauche) ; alors chaque
    passe part du même côté, après une remontée hors de la pièce."""
    from ..core.geom import bbox_union
    from ..core.holes import circle_of
    items = [it for it in source_items(doc, op) if item_geometry(it)]
    bb = bbox_union(it.bbox() for it in items) if items else None
    if op.items and bb is None:                          # choisis, mais plus là : jamais la plaque à leur place (19/12)
        tp.warnings.append('surfaçage : aucun objet choisi à surfacer (absent, masqué ou sans contour)')
        return
    whole = False
    if not op.items and not op.sources and _ONLY.get() is None:   # ni objet ni couleur choisis, brut du dessin 2D
        from ..core import stock2d                        # (réponse 20 du 14/11) : toute son emprise
        box = stock2d.box_for(doc, setup)
        if box is not None:
            bb, whole = (box.x0, box.y0, box.x1, box.y1), True
    if bb is None and doc.plate is not None:
        pl = doc.plate
        bb = (pl.x, pl.y, pl.x + pl.width, pl.y + pl.height)
    if bb is None:
        tp.warnings.append('surfaçage : ni objet ni plaque')
        return
    # plusieurs cercles ou rectangles droits disjoints choisis un à un (objets de l'opération) : chacun le sien, comme
    # NeoDrive (« un surfaçage par plaque », demande du 14/12) — sinon (rien de choisi, une couleur, la plaque), comme
    # avant, une seule zone : l'encombrement
    shapes = facing_shapes(items) if op.items and not whole else []
    boxes = [s[0] for s in shapes] or [bb]
    far = max(math.hypot(b[2] - b[0], b[3] - b[1]) for b in boxes)
    if not far / face_step(tool) * len(op_levels(op, tool)) < FACE_MAX:    # toute la mémoire du poste y passait
        tp.warnings.append(f'surfaçage : zone de {min(far / 1000, 1e9):.0f} m, trop grande pour cet outil — '
                           'un objet est-il perdu loin du dessin ?')
        return
    for box in boxes:
        _face_box(box, op, tool, em)
    from .travel import crest
    if tool.kind != 'laser' and crest(tool) == math.inf:     # des bandes de brut entre les passes (26/12)
        import shapely
        tell_ridges(tp, op, tool, em.moves, shapely.union_all(shapely.box(*zip(*boxes))), face_step(tool),
                    op_levels(op, tool)[-1], tool.body_diameter() / 2, 16, 'surfaçage',
                    'réduire le recouvrement de l\'outil')
    if not cycle_faithful(op, tool, 'surfacage'):        # passes choisies, outil conique : les mouvements
        return
    if getattr(op, 'face_direction', 'aller_retour') in ('avalant', 'opposition'):
        return                                           # les cycles des machines (RectangleFace … BothWays,
    depth = abs(op.depth)                                # CircleFace) vont et viennent : les mouvements, eux,
    infeed = op.step_down or tool.step_down              # gardent le sens
    pct = int(round((tool.stepover or 0.4) * 100))
    one = items[0] if len(items) == 1 and not whole else None
    for bb, c in shapes or [(bb, circle_of(one) if one is not None else None)]:
        if c is not None:
            tp.cycles.append({'kind': 'surfacage_cercle', 'x': c[0], 'y': c[1], 'diameter': 2 * c[2],
                              'extension': 2 * op.extension, 'depth': depth, 'infeed': infeed, 'stepover': pct})
        else:
            tp.cycles.append({'kind': 'surfacage_rectangle', 'x': (bb[0] + bb[2]) / 2, 'y': (bb[1] + bb[3]) / 2,
                              'width': bb[2] - bb[0], 'height': bb[3] - bb[1], 'extension': op.extension,
                              'depth': depth, 'infeed': infeed, 'stepover': pct, 'angle': op.face_angle})


def facing_shapes(items) -> list:
    """Les zones d'un surfaçage à faire une à une, comme NeoDrive les fait (« Charger la sélection » : un
    surfaçage par rectangle choisi) : [(boîte, cercle (x, y, rayon) ou None)] quand plusieurs objets sont choisis,
    chacun un cercle ou un rectangle aux côtés droits, sans chevauchement ; [] sinon (une seule zone : leur
    encombrement)."""
    from ..core.holes import circle_of, rect_of
    if len(items) < 2:
        return []
    out = []
    for it in items:
        c = circle_of(it)
        if c is None and rect_of(it) is None:
            return []
        out.append((tuple(it.bbox()), c))
    for i, (a, _c) in enumerate(out):
        for b, _d in out[i + 1:]:
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                return []
    return out


def face_step(tool) -> float:
    """L'écart demandé entre les passes d'un surfaçage (le vrai, passes entières, est au plus celui-ci)."""
    return max(0.05, (tool.stepover or 0.4) * tool.diameter)


def _face_box(bb, op, tool, em) -> None:
    """Les passes d'un surfaçage sur la boîte `bb` (débordement et rayon de l'outil compris), à chaque passe en Z."""
    r = tool.diameter / 2
    ext = op.extension + r
    x0, y0, x1, y1 = bb[0] - ext, bb[1] - ext, bb[2] + ext, bb[3] + ext
    step = face_step(tool)
    a = math.radians(op.face_angle)
    ca, sa = math.cos(a), math.sin(a)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    # passes dans le repère tourné : boîte englobante de la zone tournée
    corners = [((x - cx) * ca + (y - cy) * sa, -(x - cx) * sa + (y - cy) * ca) for x, y in
               ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    u0, u1 = min(p[0] for p in corners), max(p[0] for p in corners)
    v0, v1 = min(p[1] for p in corners), max(p[1] for p in corners)
    n = max(1, int(math.ceil((v1 - v0) / step)))
    rows = [v0 + (v1 - v0) * k / n for k in range(n + 1)]

    def world(u, v):
        return cx + u * ca - v * sa, cy + u * sa + v * ca
    # les passes avancent vers +v : la matière restante est à gauche d'une passe vers +u, à droite d'une passe vers -u
    direction = getattr(op, 'face_direction', 'aller_retour')
    one_way = direction in ('avalant', 'opposition')
    for z in op_levels(op, tool):
        for k, v in enumerate(rows):
            if direction == 'avalant':
                pa, pb = world(u1, v), world(u0, v)
            elif direction == 'opposition':
                pa, pb = world(u0, v), world(u1, v)
            else:
                pa, pb = (world(u0, v), world(u1, v)) if k % 2 == 0 else (world(u1, v), world(u0, v))
            if k == 0 or one_way:                        # sens unique : remonter, revenir au départ, replonger
                em.travel(*pa)
                em.plunge(z)
            else:
                em.feed(pa[0], pa[1], z)
            em.feed(pb[0], pb[1], z)
        em.retract()


def _machine_text(doc, setup, op, tool, tp, em, here) -> None:
    """Texte machine : gravé par la commande numérique avec sa police, au
    moment de l'usinage — noté en cycle pour les post-processeurs qui le
    connaissent ; le parcours se limite à rejoindre le centre du texte."""
    from .instructions import params_of
    p = params_of('texte_machine', op.params)
    if not (p['text'].strip() or p['variable'].strip() or p['date']):
        tp.warnings.append('texte machine : rien à graver')
        return
    em.travel(p['x'], p['y'])
    tp.cycles = [{'kind': 'texte_machine', 'x': p['x'], 'y': p['y'], 'text': p['text'], 'variable': p['variable'],
                  'date': p['date'], 'height': p['height'], 'rotation': p['rotation'], 'depth': abs(op.depth),
                  'double': p['double'], 'depth1': min(abs(p['depth1']), abs(op.depth))}]
    tp.warnings.append('texte machine : gravé par la commande (police de la machine) ; seuls les '
                       'post-processeurs qui le connaissent l\'écrivent (Datron)')


def _trochoidal_op(doc, setup, op, tool, tp, em, here) -> None:
    """Usinage trochoïdal : `cam.trochoidal`."""
    from . import trochoidal
    trochoidal.compute(doc, setup, op, tool, tp, em, here)


STRATEGIES = {
    'trochoidal': _trochoidal_op,
    'vinyle': _vinyl,
    'chanfrein_bord': _edge_chamfer,
    'texte_machine': _machine_text,
    'surfacage': _facing,
    'gravure': _gravure,
    'taraudage': _thread,
    'percage_fraise': _helix_bore,
    'chanfrein': _chamfer,
    'contour': _contour,
    'poche': _pocket,
    'percage': _drill,
    'laser': _laser,
    'decoupe3d': _decoupe3d,
    'reste': _rest,
    'laser_decoupe': _laser_cut,
    'laser_gravure': _laser_fill,
}


#: natures dont la première passe part du haut du brut du dessin 2D (réponse 20 du 14/11) ; les autres (gravure 2,5D,
#: chanfreins, taraudage…) gardent Z 0 — leur profondeur se lit sur le dessus de la plaque — dégagements relevés
RISE_KINDS = ('surfacage', 'gravure', 'contour', 'poche', 'percage', 'percage_fraise', 'reste', 'trochoidal')
#: natures qui peuvent laisser une surépaisseur Z au fond (`Operation.stock_z`, réponse du 15/11 à la question 28),
#: distincte de celle des flancs : le fond reste à une finition
STOCK_Z_KINDS = ('contour', 'poche', 'reste')


def left_on_floor(op) -> float:
    """Ce que l'opération laisse au fond (mm) : sa surépaisseur Z, pour les natures qui en ont une ; 0 sinon."""
    if getattr(op, 'kind', '') not in STOCK_Z_KINDS:
        return 0.0
    try:
        return max(0.0, float(getattr(op, 'stock_z', 0.0) or 0.0))
    except (TypeError, ValueError):
        return 0.0


def stock_top(doc, setup, op) -> float:
    """Surépaisseur du brut du dessin 2D (`core.stock2d`) au-dessus de Z 0 au début de l'opération. 0 : pas de brut
    (ou sans surépaisseur), un surfaçage de toute l'emprise du brut placé avant elle et qui va jusqu'à Z 0 (plus haut :
    ce qu'il laisse, `travel.faced_top`), une autre prise (pièce retournée, face, corps 3D) ou un brut 3D, un Z de
    départ, une opération enroulée ou projetée, le laser."""
    if doc is None or op.kind.startswith('laser'):
        return 0.0
    if float(getattr(op, 'z_start', 0.0) or 0.0) or (getattr(op, 'wrap', 'none') or 'none') != 'none':
        return 0.0
    tool = setup.tool(op.tool_id)
    if tool is not None and tool.kind == 'laser':
        return 0.0
    from ..core import stock2d, stock3d
    st = stock2d.of_setup(setup)
    if not st.active() or st.top <= 0 or stock3d.of_setup(setup).active():
        return 0.0
    from ..core import workspace as WS
    if WS.op_setup(op, doc) != ('', -1):
        return 0.0
    from .travel import faced_top
    top = faced_top(setup, op, float(st.top), doc)
    return top if top > 0 and stock2d.box_for(doc, setup) is not None else 0.0


_FIN = _operator.attrgetter('fin')


def stock_rise(doc, setup, op) -> float:
    """La surépaisseur `stock_top` si l'opération la traverse (`RISE_KINDS`) : sa première passe part du haut du
    brut ; sinon 0."""
    return stock_top(doc, setup, op) if op.kind in RISE_KINDS else 0.0


@_memory.computing()                                     # collectes complètes espacées le temps du calcul (rgc)
def compute(doc: Document, setup: CamSetup, op: Operation, here=(0.0, 0.0)) -> Toolpath:
    """Parcours d'une opération ; le haut du brut connu à ce calcul gardé avec lui (`travel.stamp` : l'écran ne
    trace en déplacement que ce qui est prouvé au-dessus)."""
    tp = _compute(doc, setup, op, here)
    tp.finishes = any(map(_FIN, reversed(tp.moves)))     # le parcours entier : ses morceaux iront à son avance
    from . import travel
    travel.stamp(tp, op, setup, doc)
    return tp


def _compute(doc: Document, setup: CamSetup, op: Operation, here=(0.0, 0.0)) -> Toolpath:
    """Parcours d'une opération (`compute`)."""
    tool = setup.tool(op.tool_id)
    tp = Toolpath(op_id=op.id, tool_id=op.tool_id, name=op.name)
    if op.kind == 'fil_edm':                            # électroérosion à fil (round 1178) : sans outil, le fil et
        from . import wire_edm                          # ses réglages sont dans l'opération
        return wire_edm.compute(doc, setup, op, tp, here)
    if op.kind == 'instruction':                        # sans outil ni parcours
        from .external import EXTERNAL, cycle_of
        if op.instruction == EXTERNAL:                   # opération d'un plugin : écrite par son post-processeur
            cy = cycle_of(op, setup.post)
            if cy is None:
                tp.warnings.append('opération d\'un plugin absent, ou d\'une autre machine : pas écrite')
            else:
                tp.cycles = [cy]
            return tp
        from .instructions import INSTRUCTIONS, params_of
        if op.instruction not in INSTRUCTIONS:
            tp.warnings.append(f'instruction « {op.instruction} » inconnue')
            return tp
        tp.cycles = [{'kind': 'instruction', 'name': op.instruction,
                      'params': params_of(op.instruction, op.params)}]
        if op.instruction == 'appel_programme' and not tp.cycles[0]['params']['path'].strip():
            tp.warnings.append('appel de programme : fichier non indiqué')
        if op.instruction == 'saisie_operateur':
            from .instructions import input_fields
            fields, problems = input_fields(tp.cycles[0]['params']['champs'])
            tp.warnings += [f'saisie de l\'opérateur : {p}' for p in problems]
            if not fields:
                tp.warnings.append('saisie de l\'opérateur : aucun champ')
        return tp
    if tool is None:
        tp.warnings.append('aucun outil choisi')
        return tp
    if op.kind == 'gamme':
        # opération « gamme » d'un modèle importé avant la v0.268 : calculée en
        # finition 2,5D ; l'ébauche est une opération à part (réimporter le modèle)
        tp.warnings.append('gamme : seule la finition est calculée — réimporter le modèle TypeEdit pour avoir '
                           'aussi l\'ébauche')
        import copy
        op = copy.copy(op)
        op.kind = 'vcarve'
    if op.kind not in STRATEGIES:
        from ..plugins import REGISTRY
        from . import advanced
        fn = advanced.STRATEGIES.get(op.kind) or (REGISTRY.strategies.get(op.kind) or (None, None))[1]
        if fn is None:
            tp.warnings.append(f'stratégie « {op.kind} » inconnue')
            return tp
    else:
        fn = STRATEGIES[op.kind]
    if tool.kind == 'laser' and not op.kind.startswith('laser'):
        tp.warnings.append('outil laser : utiliser une opération laser (marquage, découpe, gravure)')
    if op.kind.startswith('laser') and tool.kind != 'laser':
        tp.warnings.append('opération laser avec un outil d\'usinage : vérifier le choix de l\'outil')
    if op.kind in ('poche', 'reste', 'vcarve'):          # gamme : la case de relief pareille partout (29/11)
        from .gamme import mixed_relief
        mixed_relief(setup, op, tp)
    leave = left_on_floor(op)
    if leave > 0:                                        # surépaisseur Z : le fond reste à une finition
        if leave >= abs(op.depth) - 1e-9:
            tp.warnings.append(f'surépaisseur Z {leave:g} mm : pas moins que la profondeur ({abs(op.depth):g} mm), '
                               'rien n’est usiné')
            return tp
        import copy
        op = copy.copy(op)
        op.depth = abs(op.depth) - leave                 # passes, pattes, cycles : tout s’arrête au-dessus du fond
        op._floor_left = True
    top = stock_top(doc, setup, op)
    rise = top if op.kind in RISE_KINDS else 0.0
    if top > 0:                                          # brut du dessin 2D plus haut que la plaque
        import copy
        op = copy.copy(op)
        if rise:                                         # passes depuis son haut, fond inchangé
            op.depth = op.depth + rise
            op._stock_rise = rise
        else:                                            # profondeur lue depuis Z 0, dégagements au-dessus du brut
            op.safe_z = op.safe_z + top
            op.clear_z = op.clear_z + top
            tp.warnings.append(f'brut du dessin {top:g} mm au-dessus de la plaque : profondeur lue depuis Z 0, '
                               'dégagements relevés')
    if op.depth > tool.cut_length > 0 and tool.kind != 'laser':
        tp.warnings.append(f'profondeur {op.depth:g} mm > longueur utile de l\'outil ({tool.cut_length:g} mm)')
    em = Emitter(op, tool)
    token = _DRAWING_ORDER.set(getattr(op, 'order_mode', 'auto') == 'dessin')
    ramp_token = _RAMP_LIMIT.set(max(0.0, float(getattr(op, 'ramp_max', 0.0) or 0.0)))
    sides_token = _SIDES.set({})
    doubles_token = _DOUBLES.set([0])                    # contours en double écartés de sa région (`drop_doubles`)
    before_token = _PREVIOUS.set(planned_before(setup, op, _PREVIOUS.get()))
    try:
        fn(doc, setup, op, tool, tp, em, here)
    finally:
        _PREVIOUS.reset(before_token)
        n_doubles = _DOUBLES.get()[0]
        _DOUBLES.reset(doubles_token)
        _SIDES.reset(sides_token)
        _RAMP_LIMIT.reset(ramp_token)
        _DRAWING_ORDER.reset(token)
    if n_doubles:                                        # l'écran rempli les montre encore annulés : dit
        tp.warnings.append(DOUBLES_NOTE.format(n_doubles))
    em.retract()
    tp.moves = em.moves
    if op.kind.startswith('laser') and tool.kind == 'laser':
        _wobble(op, tool, tp)
    if (getattr(op, 'wrap', 'none') or 'none') != 'none':
        _wrapped_copies(doc, op, setup, tool, tp, em.safe)
    else:
        _multicopy(doc, op, tp, em.safe)
    if not getattr(op, 'drill_feed_retract', False):     # sauf remontée demandée en vitesse de travail (alésage)
        rapid_retracts(tp.moves, op.safe_z, op.clear_z)
    z0 = float(getattr(op, 'z_start', 0.0) or 0.0)
    if z0:                                               # Z de départ : tout le parcours suit le dessus de la matière
        for m in tp.moves:
            m.z += z0
        _cycles_off(tp, f'Z de départ {z0:g} mm')        # les cycles machine partiraient de Z 0
    if rise > 0:                                         # relevé de la surépaisseur : le fond revient à −profondeur
        for m in tp.moves:
            m.z += rise
    if top > 0:                                          # un cycle descend en rapide jusqu'à Z 0 : dans le brut (25/12,
        _cycles_off(tp, f'brut du dessin {top:g} mm au-dessus de la plaque')       # taraudage, ébavurage, texte)
    if op.kind in LOOP_KINDS and tp.moves and (getattr(op, 'wrap', 'none') or 'none') == 'none':
        # boucles intérieures pas entièrement usinées (05/12), dans le repère final, celui des parcours d'avant
        loop_check(doc, setup, op, tool, tp, setup.tolerance, z0, loop_depth(op, tool, rise))
    return tp


def _cycles_off(tp, why: str) -> None:
    """Les cycles machine retirés, parce que la matière n'a pas son dessus à Z 0 (`why`) : les mouvements font foi. Un
    texte machine n'en a pas : il ne sera pas gravé, dit."""
    if not tp.cycles:
        return
    if any(isinstance(c, dict) and c.get('kind') == 'texte_machine' for c in tp.cycles):
        tp.warnings.append(f'BLOQUANT : {why} : texte machine pas écrit (la commande le grave depuis Z 0) — le graver '
                           'une fois la surface à Z 0')
    else:
        tp.warnings.append(f'{why} : cycles machine remplacés par les mouvements')
    tp.cycles = []


def copies_pitch(doc, op) -> tuple[float, float]:
    """Pas de la multicopie : donné, sinon taille des objets usinés + écart."""
    dx, dy = float(getattr(op, 'copies_dx', 0.0) or 0.0), float(getattr(op, 'copies_dy', 0.0) or 0.0)
    if dx and dy:
        return dx, dy
    boxes = [it.bbox() for it in source_items(doc, op)]
    boxes = [b for b in boxes if b]
    gap = float(getattr(op, 'copies_gap', 5.0) or 0.0)
    w = (max(b[2] for b in boxes) - min(b[0] for b in boxes)) if boxes else 0.0
    h = (max(b[3] for b in boxes) - min(b[1] for b in boxes)) if boxes else 0.0
    return (dx or w + gap), (dy or h + gap)


def copies_of(op) -> tuple[int, int]:
    """Multicopie : (colonnes, rangées)."""
    return max(1, int(getattr(op, 'copies_x', 1) or 1)), max(1, int(getattr(op, 'copies_y', 1) or 1))


def copy_places(doc, op) -> set:
    """Multicopie : les décalages (x, y) de ses copies, la première à (0, 0)."""
    (nx, ny), (dx, dy) = copies_of(op), copies_pitch(doc, op)
    return {(round(i * dx, 3), round(j * dy, 3)) for i in range(nx) for j in range(ny)}


def same_copies(doc, before, op) -> bool:
    """Ce que `before` a usiné l'est-il aussi à chaque copie de `op` (multicopie) ? `op` sans copie : oui."""
    return copies_of(op) == (1, 1) or copy_places(doc, op) <= copy_places(doc, before)


def other_views(doc, setup, op) -> dict:
    """Opération liée, tracée à plat et une seule fois : les autres façons de lire ce que les parcours d'avant
    (`previous_toolpaths`) ont creusé, pour `linkprev.cleared` et `linkprev.uncleared` ({} : aucune). `shifts` : les
    décalages des autres copies (multicopie) si un parcours d'avant n'a pas les mêmes — réduit à ce qui restait sous la
    première, le tracé laissait les autres pleines, sans un mot. `posed` : les parcours d'avant là où ils sont vraiment,
    si `planned_before` les a remis à plat."""
    before = previous_toolpaths()
    ops = {o.id: o for o in setup.operations}
    out = {}
    if copies_of(op) != (1, 1) and not all(same_copies(doc, ops[tp.op_id], op) for tp in before
                                           if getattr(tp, 'op_id', None) in ops):
        out['shifts'] = sorted(copy_places(doc, op) - {(0.0, 0.0)})
    if posed := [tp.posed for tp in before if hasattr(tp, 'posed')]:
        out['posed'] = posed
    return out


def same_wrap(before, op) -> bool:
    """Les deux opérations sont-elles posées pareil : à plat toutes les deux, ou enroulées sur la même pièce ?"""
    from . import wrap as WR
    return WR.Wrap.of(before) == WR.Wrap.of(op) and \
        (getattr(before, 'wrap_model', '') or '') == (getattr(op, 'wrap_model', '') or '')


def planned_before(setup, op, previous):
    """Les parcours d'avant tels que la stratégie de `op`, qui trace à plat, les lit : pour une opération enroulée,
    ceux de la même pièce ronde remis à plat — lus enroulés, plus bas de côté que dessus, ils semblaient avoir creusé
    jusqu'au fond, et la matière restait sans un mot —, au Z réel (Z de départ compris, comme les autres). Un autre
    (`blind` : projeté sur une pièce modelée, copié sur d'autres pièces rondes, posé autrement) ne dit rien du tracé à
    plat : lu comme s'il n'avait rien creusé. `posed` : le parcours tel qu'il est, enroulé."""
    from . import wrap as WR
    if not previous or WR.Wrap.of(op) is None:
        return previous
    import copy
    ops, out = {o.id: o for o in setup.operations}, []
    top = float(getattr(op, 'z_start', 0.0) or 0.0)
    for tp in previous:
        o = ops.get(getattr(tp, 'op_id', None))
        moves = WR.flat(tp.moves, o) if o is not None and WR.is_round(op) and same_wrap(o, op) else None
        flat = copy.copy(tp)
        flat.blind = moves is None
        if moves is None and tp.moves:
            at = tp.moves[0]
            moves = [Move('rapid', at.x, at.y, top + 1.0), Move('plunge', at.x, at.y, top - 1e-9)]
        elif moves:                                      # (`wrap.flat` : la cote sous la surface de la pièce)
            for m in moves:
                m.z += float(getattr(o, 'z_start', 0.0) or 0.0)
        flat.moves, flat.posed = moves or [], tp
        out.append(flat)
    return out


def copies_on_part(op, dx: float, dy: float) -> tuple[bool, bool]:
    """Les copies en X, en Y d'un parcours enroulé sont-elles sur la même pièce ronde ? En travers de l'axe, un pas de
    moins d'un diamètre (deux pièces côte à côte se toucheraient) ; le long d'un cône, un pas plus court que lui."""
    from . import wrap as WR
    w = WR.Wrap.of(op)
    across, along = w.split(dx, dy)
    return w.split(abs(across) < 2 * max(w.radius, w.radius2 if w.cone else 0.0), not w.cone or abs(along) < w.length)


def _wrapped_copies(doc, op, setup, tool, tp, safe: float) -> None:
    """Enroulement (ou projection) et multicopie : les copies sur la même pièce sont enroulées avec elle — décalées
    après, elles gardaient la hauteur de la première, dans le vide ou trop profond — ; celles d'autres pièces, posées
    à côté, sont décalées telles quelles."""
    nx, ny = copies_of(op)
    if nx * ny > 1 and tp.moves:
        import copy as _copy
        dx, dy = copies_pitch(doc, op)
        if not op.wrap.startswith(('cylindre', 'cone')):     # pièce modelée : ses copies si elles y tiennent
            whole = _copy.copy(tp)
            whole.warnings = list(tp.warnings)
            _multicopy(doc, op, whole, safe)
            _wrap(op, setup, tool, whole)
            if whole.moves:
                tp.moves, tp.cycles, tp.warnings = whole.moves, whole.cycles, whole.warnings
                return
            on = (False, False)
        else:
            on = copies_on_part(op, dx, dy)
        same, other = (nx if on[0] else 1, ny if on[1] else 1), (1 if on[0] else nx, 1 if on[1] else ny)
        _multicopy(doc, op, tp, safe, same)
        flat = tp.moves
        _wrap(op, setup, tool, tp)
        _tell_side_bite(doc, op, setup, tool, tp, flat, same)
        if tp.moves and other != (1, 1):
            _multicopy(doc, op, tp, max([safe] + [m.z for m in tp.moves if m.kind == 'rapid']), other)
            tp.warnings.append('multicopie : copies sur d\'autres pièces pareilles, posées à la même hauteur')
        return
    flat = tp.moves
    _wrap(op, setup, tool, tp)
    _tell_side_bite(doc, op, setup, tool, tp, flat)


def _tell_side_bite(doc, op, setup, tool, tp, flat: list, copies=(1, 1)) -> None:
    """Dit ce que la fraise d'un détourage ou d'une poche enroulés, restée verticale, coupe au-delà du trait (26/12 :
    une pièce détourée trop étroite, sans un mot). `flat` : ses mouvements à plat ; `copies` : celles qui sont sur la
    même pièce."""
    from . import wrap as WR
    if not tp.moves or not WR.is_round(op) or not (op.kind == 'poche' or op.kind == 'contour' and op.side != 'sur'):
        return

    def edges():
        import numpy as np
        import shapely
        reg = region([g for it in source_items(doc, op) if (g := item_geometry(it))], setup.tolerance)
        rings = [shapely.get_coordinates(r) for r in shapely.get_rings(shapely.get_parts(reg)).tolist()]
        out = np.concatenate([np.stack([c[:-1], c[1:]], 1) for c in rings] or [np.zeros((0, 2, 2))])
        dx, dy = copies_pitch(doc, op) if copies != (1, 1) else (0.0, 0.0)
        return np.concatenate([out + (i * dx, j * dy) for i in range(copies[0]) for j in range(copies[1])])
    bite = WR.side_bite(flat, WR.Wrap.of(op), op.safe_z, tool.radius_at(abs(op.depth)), edges)
    if bite:
        tp.warnings.append(f'enroulement : l\'outil reste vertical et coupe jusqu\'à {bite:.2f} mm au-delà du trait, '
                           'de côté, là où la pièce est la plus en pente (un outil plus fin, ou une surépaisseur)')


def _multicopy(doc, op, tp, safe: float, counts=None) -> None:
    """Multicopie du parcours (TypeEdit) : colonnes × rangées, en serpentin,
    l'outil remontant au dégagement entre deux copies ; cycles décalés aussi. `counts` : ces nombres-là."""
    import copy as _copy
    nx, ny = counts or copies_of(op)
    if nx * ny <= 1 or not tp.moves:
        return
    dx, dy = copies_pitch(doc, op)
    base, cycles = list(tp.moves), list(tp.cycles)
    out, cyc = list(base), list(cycles)
    order = [(i if j % 2 == 0 else nx - 1 - i, j) for j in range(ny) for i in range(nx)][1:]
    for i, j in order:
        ox, oy = i * dx, j * dy
        last = out[-1]
        out.append(Move('rapid', last.x, last.y, safe))
        first = base[0]
        out.append(Move('rapid', first.x + ox, first.y + oy, safe))
        for m in base:
            if type(m) is Move and len(vars(m)) == 7:    # rien d'ajouté (`copy.copy` : sept fois plus long)
                arc = m.is_arc
                out.append(Move(m.kind, m.x + ox, m.y + oy, m.z, m.cx + ox if arc else m.cx,
                                m.cy + oy if arc else m.cy, m.fin))
                continue
            c = _copy.copy(m)
            c.x += ox
            c.y += oy
            if m.is_arc:
                c.cx += ox
                c.cy += oy
            out.append(c)
        for cy_ in cycles:
            d = dict(cy_)
            if 'x' in d and 'y' in d:
                d['x'] += ox
                d['y'] += oy
            cyc.append(d)
    tp.moves, tp.cycles = out, cyc
    tp.warnings.append(f'multicopie : {nx} × {ny} copies, pas {dx:g} × {dy:g} mm')


def _wrap(op, setup, tool, tp) -> None:
    """Parcours enroulé sur la pièce cylindrique ou conique (cam.wrap) ; les
    cycles machine, qui décriraient la forme à plat, sont écartés. Refusé
    (rien d'écrit) au laser ou sans mouvements à enrouler."""
    from . import wrap as WR
    w = WR.Wrap.of(op)
    if w is None:
        return
    if tool.kind == 'laser':
        tp.moves, tp.cycles = [], []
        tp.warnings.append('enroulement : non pris en charge au laser — rien d\'écrit')
        return
    if tp.cycles and not tp.moves:
        tp.cycles = []
        tp.warnings.append('enroulement : cycles machine seuls (texte machine…), impossibles à enrouler — '
                           'rien d\'écrit')
        return

    def lay(moves):
        if w.mode == 'surface':
            return _project(op, setup, tp, moves)
        if w.mode == 'locale':
            return _project_local(op, setup, tp, moves)
        return WR.apply(moves, w, op.safe_z, setup.tolerance, tool)
    if op.kind == 'taraudage':                           # un filet reste une hélice : posé d'un bloc
        moves, warnings = WR.rigid_threads(tp.moves, op.safe_z, lay)
    else:
        moves, warnings = lay(tp.moves)
    tp.warnings += warnings
    if tp.cycles and moves:
        tp.warnings.append('enroulement : cycles machine remplacés par les mouvements enroulés')
    tp.cycles = []
    tp.moves = moves
    if moves:
        tp.warnings.append(WR.describe(w))


def _project(op, setup, tp, moves=None) -> tuple[list, list]:
    """Projection parallèle sur la pièce STEP de l'opération (cam.wrap) ; `moves` : ces mouvements-là, sur l'étendue
    du parcours."""
    from . import wrap as WR
    path = getattr(op, 'wrap_model', '') or ''
    if not path:
        return [], ['projection : choisir le fichier STEP de la pièce (« Pièce STEP » de l\'enroulement)']
    try:
        tris = WR.part_triangles(op)
    except Exception as ex:                               # noqa: BLE001 — fichier tiers
        return [], [f'projection : STEP illisible ({ex})']
    if not len(tris):
        return [], ['projection : aucune face maillée dans le STEP']
    xs = [m.x for m in tp.moves]
    ys = [m.y for m in tp.moves]
    tool = setup.tool(tp.tool_id)
    smap = WR.SurfaceMap(tris, (min(xs), min(ys), max(xs), max(ys)), max(0.02, setup.tolerance * 5),
                         tool.diameter / 2 if tool is not None else 0.0)
    return WR.project(tp.moves if moves is None else moves, smap, op.safe_z, smap.res, tool)


def _project_local(op, setup, tp, moves=None) -> tuple[list, list]:
    """Projection locale le long de la courbe guide de l'opération (cam.wrap) ; `moves` : ces mouvements-là, dans le
    repère du parcours."""
    from . import wrap as WR
    path = getattr(op, 'wrap_model', '') or ''
    if not path:
        return [], ['projection locale : choisir la pièce (STEP, STL)']
    try:
        tris = WR.part_triangles(op)
    except Exception as ex:                               # noqa: BLE001 — fichier tiers
        return [], [f'projection locale : pièce illisible ({ex})']
    if not len(tris):
        return [], ['projection locale : aucune face maillée']
    guide = getattr(op, 'wrap_guide', None) or []
    low = [m for m in tp.moves if m.z < op.safe_z - 1e-9]
    if not guide:
        return WR.local_project(tp.moves, None, guide, op.safe_z, 0.1)          # message : pas de guide
    if not low:
        return tp.moves, []
    span = max(max(m.y for m in low) - min(m.y for m in low), 1.0) + 2.0
    gx = [p[0] for p in guide]
    gy = [p[1] for p in guide]
    tool = setup.tool(tp.tool_id)
    smap = WR.SurfaceMap(tris, (min(gx) - span, min(gy) - span, max(gx) + span, max(gy) + span),
                         max(0.02, setup.tolerance * 5), tool.diameter / 2 if tool is not None else 0.0)
    return WR.local_project(tp.moves if moves is None else moves, smap, guide, op.safe_z, smap.res,
                            ref=(min(m.x for m in low), min(m.y for m in low)), tool=tool)


def _wobble(op, tool, tp) -> None:
    """Oscillation du faisceau superposée au parcours laser, cadence du
    scanner vérifiée (cam.wobble)."""
    from . import wobble as W
    shape = getattr(op, 'wobble', 'none') or 'none'
    a, p = getattr(op, 'wobble_amplitude', 0.0) or 0.0, getattr(op, 'wobble_pitch', 0.0) or 0.0
    if not W.active(shape, a, p):
        return
    from .model import op_feed
    for level, text in W.check(op_feed(op, tool), p, a, shape):
        tp.warnings.append(('BLOQUANT : ' if level == 'bloquant' else '') + text)
    tp.moves = W.apply_moves(tp.moves, a, p, shape)


@_memory.computing()                                     # (rgc) l'étape liée aussi
def compute_linked(doc: Document, setup: CamSetup, op: Operation, previous, here=(0.0, 0.0)) -> Toolpath:
    """Parcours de `op` lié au parcours précédent (gamme) : seulement la
    matière laissée par les parcours d'avant `previous`."""
    token_prev = _PREVIOUS.set(list(previous))
    token_chain = _CHAIN.set(list(previous))             # (relief, gamme : ce que les opérations d'avant ont coupé)
    try:
        tp = compute(doc, setup, op, here)
    finally:
        _CHAIN.reset(token_chain)
        _PREVIOUS.reset(token_prev)
    if tp.moves:
        from . import linkprev
        rise = stock_rise(doc, setup, op)
        if (getattr(op, 'wrap', 'none') or 'none').startswith('cone'):       # un cône monte au-dessus de Z 0 : ses
            from . import restart                        # dégagements, comptés depuis son plus haut, aussi
            rise = restart.raised(op, tp.moves)
        if rise > 0:                                     # brut du dessin 2D : trié dans le repère de son haut, comme
            import copy                                  # un Z de départ (dégagements compris)
            lifted = copy.copy(op)
            lifted.z_start = rise
            tp = linkprev.remaining_only(tp, list(previous), setup, lifted)
        else:
            top = stock_top(doc, setup, op)              # profondeur lue depuis Z 0 : dégagements au-dessus du brut,
            if top > 0:                                  # comme au calcul (`_compute`)
                import copy
                op = copy.copy(op)
                op.safe_z, op.clear_z = op.safe_z + top, op.clear_z + top
            tp = linkprev.remaining_only(tp, list(previous), setup, op)
        tp.cycles = without_shape_cycles(tp.cycles)
        linkprev.say_later(setup, op, tp)
    return tp


#: cycles qui usinent une forme entière, et ce que `cycle_faithful` en juge
SHAPE_CYCLES = {'poche_cercle': 'poche', 'poche_rectangle': 'poche', 'decoupe_cercle': 'contour',
                'decoupe_rectangle': 'contour', 'surfacage_cercle': 'surfacage', 'surfacage_rectangle': 'surfacage'}


def without_shape_cycles(cycles) -> list:
    """Les cycles d'une opération liée à celle d'avant : ceux d'une forme ou d'un trou fraisé n'en sont plus, ils les
    referaient en entier au lieu de ce qui reste."""
    return [c for c in cycles or []
            if not (isinstance(c, dict) and (c.get('kind') in SHAPE_CYCLES or c.get('kind') == 'percage_fraise'))]


# --- parcours gardés (session, onglet fermé) calculés avant une correction (22/12) ----------------------------------
OLD_CYCLE = 'calculé avant une correction : cycles machine remplacés par les mouvements'
OLD_PATH = 'calculé avant une correction : à recalculer (refait avant l\'écriture du programme)'


def _kept_cycle(c, op, tool) -> bool:
    kind = c.get('kind') if isinstance(c, dict) else None
    if kind in SHAPE_CYCLES:
        return not op.link_previous and cycle_faithful(op, tool, SHAPE_CYCLES[kind])
    if kind == 'percage_fraise':
        return not op.link_previous and cycle_faithful(op, tool, kind)
    if kind == 'taraudage':
        from .model import THREADS
        name = c.get('thread')
        return not op.thread_external and name in THREADS and \
            abs(float(c.get('pitch') or 0.0) - THREADS[name][1]) < 1e-9
    return True


def _cycles_fit(cycles, moves, op, tool) -> bool:
    """Les cycles gardés d'une session tiennent-ils entre eux, sans le dessin (voir `shape_cycles`) ? Deux formes
    détourées dehors plus proches que l'outil, une forme plus petite que lui, un pontet que les
    mouvements montent : non."""
    boxes = []
    for c in cycles or []:
        what = SHAPE_CYCLES.get(c.get('kind')) if isinstance(c, dict) else None
        if what not in ('poche', 'contour'):
            continue
        w, h = (c['diameter'],) * 2 if 'diameter' in c else (c.get('width', 0.0), c.get('height', 0.0))
        if (what == 'poche' or c.get('side') == 'Inside') and min(w, h) <= tool.diameter + 1e-6:
            return False
        if c.get('side') == 'Outside':
            boxes.append((c['x'] - w / 2, c['y'] - h / 2, c['x'] + w / 2, c['y'] + h / 2))
    if any(c.get('kind', '').startswith('decoupe_') for c in cycles or [] if isinstance(c, dict)) and any(
            b.kind not in ('rapid', 'plunge') and a.z < b.z - 1e-6 and b.z < 0 for a, b in zip(moves, moves[1:])):
        return False
    return not any(math.hypot(max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3])) <
                   tool.diameter - 1e-6 for i, a in enumerate(boxes) for b in boxes[i + 1:])


def _old_moves(op, tool, moves) -> bool:
    """Ces mouvements ont-ils un défaut corrigé depuis ? Lu sur eux-mêmes : un filet extérieur qui tourne à l'envers ;
    un trou dont la fraise traverse le noyau à toute la profondeur."""
    if op.kind == 'taraudage' and op.thread_external:
        hand = 0.0                                       # > 0 : filet à droite (sens trigonométrique en remontant)
        for a, b, c in zip(moves, moves[1:], moves[2:]):
            if b.kind == c.kind == 'feed' and abs(b.z - a.z) > 1e-9 and abs(c.z - b.z) > 1e-9:
                hand += ((b.x - a.x) * (c.y - b.y) - (b.y - a.y) * (c.x - b.x)) * (c.z - b.z)
        return abs(hand) > 1e-12 and (hand > 0) == bool(op.thread_left)
    if op.kind == 'percage_fraise':
        return any(b.kind == 'feed' and c.kind == 'rapid' and abs(b.z - a.z) < 1e-9 and
                   math.hypot(b.x - a.x, b.y - a.y) > 1.2 * tool.diameter / 2 + 1e-6
                   for a, b, c in zip(moves, moves[1:], moves[2:]))
    return False


def _old_wrapped(op, tool, moves) -> bool:
    """Parcours enroulé sur un cylindre ou un cône : les défauts de `_old_moves`, lus à plat ; un rapide d'approche qui
    touche la pièce par le bord de l'outil ; des copies restées à la hauteur de la première. Projeté sur une pièce
    modelée : ses rapides seulement."""
    from . import wrap as WR
    if op.kind == 'taraudage' and WR.bent_thread(moves):
        return True
    if WR.low_rapids_hit(moves, op, tool):
        return True
    if not WR.is_round(op):
        return False
    flat = WR.flat(moves, op) if op.kind in ('taraudage', 'percage_fraise') else None
    if flat is not None and _old_moves(op, tool, flat):
        return True
    n = math.prod(copies_of(op))
    size, rest = divmod(len(moves) - 2 * (n - 1), n)
    if n < 2 or rest or size < 1:
        return False
    z_at = WR.surface_of(op)
    parts = [moves[k * (size + 2):k * (size + 2) + size] for k in range(n)]
    shift = [(p[0].x - moves[0].x, p[0].y - moves[0].y) for p in parts]
    if any(abs(b.x - a.x - dx) + abs(b.y - a.y - dy) + abs(b.z - a.z) > 1e-6
           for p, (dx, dy) in zip(parts, shift) for a, b in zip(parts[0], p)):
        return False                                     # pas de simples copies décalées
    pitch = [min((abs(q[i]) for q in shift if abs(q[i]) > 1e-9), default=0.0) for i in (0, 1)]
    on = copies_on_part(op, *pitch)
    tap = op.kind == 'taraudage'                         # un filet est posé d'un bloc : sa hauteur se lit sur son axe
    if tap and op.thread_external:
        return False
    floors = [[m.z - z_at(m.x, m.y) for m in p if m.kind == 'plunge' or not tap and m.kind != 'rapid']
              for p, q in zip(parts, shift)
              if all(on[i] or abs(q[i]) < 1e-9 for i in (0, 1))]     # (celles d'une autre pièce : c'est voulu)
    return any(abs(a - b) > 0.02 for p in floors[1:] for a, b in zip(floors[0], p))


def _kept_paths(setup, toolpaths, wrapped: bool = False):
    ops = {o.id: o for o in setup.operations}
    for tp in toolpaths:
        op = ops.get(tp.op_id)
        tool = setup.tool(tp.tool_id) if op is not None else None
        if tool is None or tp.source != 'vectordrive':
            continue
        how = getattr(op, 'wrap', 'none') or 'none'
        if (how != 'none') == wrapped:
            yield tp, op, tool


def _low_cycles(tp) -> bool:
    """Un parcours gardé d'avant le 25/12, dégagements relevés au-dessus du brut du dessin mais pas ses cycles machine
    (taraudage, ébavurage, texte) : ils descendraient en rapide dans la matière."""
    return bool(tp.cycles if tp.uncut is None else tp.uncut[1]) and any(
        str(w).startswith('brut du dessin') and 'dégagements relevés' in str(w) for w in tp.warnings)


def _under_left(doc, setup, op, tp) -> bool:
    """Un parcours gardé d'avant le 25/12, calculé comme si le surfaçage d'avant avait mis le dessus à Z 0 alors qu'il
    laisse de la matière (`travel.faced_top`) : un cycle machine, ou un rapide sous ce reste là où rien n'est coupé."""
    from . import restart
    top = 0.0 if not any(
        o.kind == 'surfacage' and o.enabled for o in setup.operations) else stock_top(doc, setup, op)
    if top <= 0:
        return False
    if any(c.get('kind') != 'instruction' for c in (tp.cycles if tp.uncut is None else tp.uncut[1]) or ()):
        return True
    cut = set()
    raw = tp.unfaced if tp.uncut is None else tp.uncut[2]        # (reprise : 25/12, sinon recalculé sans fin)
    for m in raw or restart.full_moves(tp):              # sans les liaisons baissées sur une zone surfacée
        at = (round(m.x, 3), round(m.y, 3))
        if m.kind != 'rapid':
            cut.add(at)
        elif m.z < top - 1e-6 and at not in cut:
            return True
    return False


def old_paths(setup, toolpaths, doc=None) -> set:
    """Les opérations dont un parcours gardé (calculé par une version d'avant) a un défaut corrigé depuis : à
    recalculer, elles seules. `doc` : leur dessin (l'emprise de son brut)."""
    from . import restart
    from .wire_edm import crossed_kept, narrow_kept, refused_passes      # fil : refus d'avant le 23/12, un arrêt
    tol = float(getattr(setup, 'tolerance', 0.01) or 0.01)
    known = {o.id for o in setup.operations}
    sharp = {o.id for o in setup.operations if o.kind in ('contour', 'laser_decoupe') and o.side != 'sur' and
             float(getattr(o, 'corner_round', 0.0) or 0.0) > 0}      # angles arrondis d'avant le 25/12 : à revoir
    # un parcours vide pour une autre raison (aucun contour fermé, aucun outil…) l'est encore : le dire à recalculer
    # faisait tout recalculer à chaque écriture, sans fin
    sharp -= {tp.op_id for tp in toolpaths
              if not tp.moves and not any('outil trop gros' in str(w) for w in tp.warnings)}
    cut = {o.id for o in setup.operations if getattr(o, 'restart_sig', '')}      # morceau d'une reprise, gardé sans le
    from .edit import rapid_into_cut                     # inversé avant le 24/12 : descente rapide dans la matière
    return {tp.op_id for tp in toolpaths if tp.op_id in known and (
        refused_passes(tp) or crossed_kept(tp, tol) or narrow_kept(tp) or _low_cycles(tp) or
        tp.op_id in sharp and not any(
            str(w).startswith(ROUNDED_NOTE) for w in tp.warnings) or
        getattr(tp, 'reversed', False) and rapid_into_cut(tp.moves) or
        tp.uncut is None and (OLD_PATH in tp.warnings or tp.op_id in cut and any(
            w.startswith(restart.NOTE + ' :') for w in tp.warnings)))} | \
        {op.id for tp, op, tool in _kept_paths(setup, toolpaths) if _old_moves(op, tool, restart.full_moves(tp)) or
         restart.mid_thread(op, tp) or
         doc is not None and _under_left(doc, setup, op, tp)} | \
        {op.id for tp, op, tool in _kept_paths(setup, toolpaths, wrapped=True)
         if tool.kind != 'laser' and tp.moves and _old_wrapped(op, tool, restart.full_moves(tp))}


def mend_kept(setup, toolpaths, doc=None) -> bool:
    """Parcours repris d'une session : les cycles machine qu'on n'écrirait plus aujourd'hui (`cycle_faithful`) retirés —
    leurs mouvements, eux, sont justes : rien à recalculer — et ceux qui sont à recalculer (`old_paths`) signalés.
    Rend vrai si un parcours a changé."""
    from . import restart
    changed, old = False, old_paths(setup, toolpaths, doc)
    for tp, op, tool in _kept_paths(setup, toolpaths):
        uncut = tp.uncut
        cycles = tp.cycles if uncut is None else uncut[1]
        kept = cycles if all(_kept_cycle(c, op, tool) for c in cycles or []) and \
            _cycles_fit(cycles, restart.full_moves(tp), op, tool) else []
        said = [n for n, on in ((OLD_CYCLE, kept is not cycles and op.id not in old), (OLD_PATH, op.id in old))
                if on and n not in tp.warnings]
        if kept is not cycles:
            if uncut is None:
                tp.cycles = kept
            else:
                tp.uncut = (uncut[0], kept, uncut[2])
        tp.warnings += said
        changed = changed or bool(said) or kept is not cycles
    for tp, op, _tool in _kept_paths(setup, toolpaths, wrapped=True):     # enroulés : jamais de cycle, signalés pareil
        if op.id in old and OLD_PATH not in tp.warnings:
            tp.warnings.append(OLD_PATH)
            changed = True
    return changed


@_memory.computing()                                     # (rgc) toutes les opérations, liaisons basses comprises
def compute_all(doc: Document, setup: CamSetup, only=None) -> list[Toolpath]:
    """Parcours des opérations actives ; `only` : identifiants d'objets
    (mode sélection) — seuls eux sont usinés."""
    from ..core.text import ensure_outlines
    ensure_outlines(doc)                             # textes jamais affichés : contours à usiner
    token = _ONLY.set(set(only) if only is not None else None)
    token_leaves = _LEAVES.set({})
    try:
        out = []
        here = (0.0, 0.0)
        ops = [op for op in setup.operations if op.enabled]
        doc_key = _doc_signature(doc)                    # None : pas de mémoire des parcours
        LAST_RUN.update(reused=0, computed=0)
        setup_key = _setup_signature(setup) if doc_key else None
        prev_keys = []
        keys_of: dict = {}                               # {opération : sa clé}, pour celles d'une gamme
        from . import gamme as G
        for i, op in enumerate(ops):
            progress.step(i, len(ops), 'Parcours {0} sur {1}')
            key = _op_key(doc_key, setup_key, op, here, only) if setup_key else None
            if key is not None:                          # brut du dessin 2D : traversé ou non (surfaçage avant elle)
                key = key + (('brut2d', stock_top(doc, setup, op)),)
            linked = bool(getattr(op, 'link_previous', False))
            rest_prism = op.kind == 'prismatique' and bool(getattr(op, 'prism_rest', False))
            # gravure en relief, dans une gamme (reprise, cône ; liée ou non) : ce que les opérations d'avant de la
            # gamme ont vraiment coupé, leurs parcours (relief7, relief8)
            # … et gravure en relief contrôlée (boucles intérieures, 05/12 : un cône de gamme non lié lit aussi les
            # parcours des outils d'avant, `_paths_before`) : leurs clés dans la sienne
            loop_ctl = loop_controlled(op)
            chain = G.earlier_ops(setup, op) if relief_band(op) or loop_ctl else []
            # poche, seulement le reste ; prismatique, reste jusqu'à l'outil d'avant : aussi
            after = linked or bool(getattr(op, 'rest_previous', False)) or rest_prism
            if after and key is not None:                # le résultat dépend aussi des parcours d'avant
                key = key + (tuple(prev_keys),) if all(k is not None for k in prev_keys) else None
            if chain and key is not None:                # … de ceux de sa gamme seulement ; une désactivée n'a rien
                own = tuple((o.id, keys_of.get(o.id) if o.enabled else 'inactive') for o in chain)   # coupé, mais
                key = key + (('gamme',) + own,) if all(k is not None for _o, k in own) else None     # compte ici
            if key is not None and op.kind == 'vcarve':
                past = G.before_state(setup.operations, _rank(setup, op))    # cône de gamme : l'outil d'avant (26/12)
                key = key + (('avant', tuple(past)),) if past is not None else key
            if key is not None and loop_ctl:
                others = _loop_deps(doc, setup, op)      # boucles intérieures : les autres opérations comptent
                key = key + (('boucles', others),) if others is not None else None
            hit = _tp_kept(key) if key else None
            if hit is not None:                          # rien n'a changé pour elle : le parcours d'avant
                tp = _copy_tp(hit)
                if tp.skipped_pockets:                   # poches sautées : dites si rien d'après ne les reprend (19/12)
                    from . import finish
                    finish.say_skipped(doc, setup, op, tp)
                if linked and tp.moves:
                    from . import linkprev
                    linkprev.say_later(setup, op, tp)
                LAST_RUN['reused'] += 1
            else:
                with progress.span(i / len(ops), (i + 1) / len(ops)):
                    if linked:                           # gamme : seulement la matière laissée par les parcours d'avant
                        tp = compute_linked(doc, setup, op, out, here)
                    else:
                        # prismatique, reste jusqu'à l'outil d'avant : les parcours d'avant, sans en être liée
                        token_prev = _PREVIOUS.set(list(out) if rest_prism else None)
                        token_chain = _CHAIN.set(list(out) if chain else None)
                        try:
                            tp = compute(doc, setup, op, here)
                        finally:
                            _CHAIN.reset(token_chain)
                            _PREVIOUS.reset(token_prev)
                LAST_RUN['computed'] += 1
                if key and len(tp.moves) <= TP_CACHE_MOVES:
                    # (au moins toutes celles du dessin : sinon, au-delà de TP_CACHE_MAX, aucune n'est jamais reprise)
                    _keep_tp(key, _copy_tp(tp), max(TP_CACHE_MAX, len(ops) + TP_CACHE_MAX // 4))
            out.append(tp)
            prev_keys.append(key if key is not None or tp.moves else 'vide')
            keys_of[op.id] = prev_keys[-1]
            if tp.moves:
                here = (tp.moves[-1].x, tp.moves[-1].y)
        apply_faced_all(setup, out)
        for tp in out:                                   # les zones vidées, gardées avec les parcours repris ensuite
            kept = _TP_CACHE.get(keys_of.get(tp.op_id))
            for name in ('_low_zone', '_lowered'):       # (et ses liaisons abaissées)
                memo = getattr(tp, name, None)
                if memo is not None and kept is not None and memo[0] is kept.moves:
                    setattr(kept, name, memo)
        return out
    finally:
        _LEAVES.reset(token_leaves)
        _ONLY.reset(token)


# --- mémoire des parcours : une opération dont rien n'a changé n'est pas recalculée -----------------
from collections import OrderedDict as _OrderedDict

#: (dessin, réglage, opération, départ, sélection) → parcours ; les plus anciens partent d'abord
_TP_CACHE: _OrderedDict = _OrderedDict()
TP_CACHE_MAX = 32
#: mouvements gardés au plus, tous parcours confondus (≈ 100 octets chacun : 4 millions ≈ 400 Mo)
TP_CACHE_MOVES = 4_000_000
#: dernier calcul : parcours repris de la mémoire et parcours calculés (compte rendu du panneau FAO)
LAST_RUN = {'reused': 0, 'computed': 0}


def _tp_kept(key):
    """Le parcours gardé sous `key` (il redevient le plus récent), sinon None. Un calcul annulé finit en arrière-plan
    pendant que le suivant se sert de la même mémoire (24/12) : lue et rangée par un seul fil à la fois."""
    with _TP_LOCK:
        hit = _TP_CACHE.get(key)
        if hit is not None:
            _TP_CACHE.move_to_end(key)
        return hit


def _keep_tp(key, tp, most: int) -> None:
    """`tp` gardé sous `key` ; les plus anciens partent au-delà de `most` parcours ou de `TP_CACHE_MOVES` mouvements."""
    with _TP_LOCK:
        _TP_CACHE[key] = tp
        while len(_TP_CACHE) > most or sum(len(t.moves) for t in _TP_CACHE.values()) > TP_CACHE_MOVES:
            _TP_CACHE.popitem(last=False)


# --- liaisons basses : unions et zones rentrées gardées (15/12) -------------------------------------------------------
# 50 opérations dont 10 poches de 100 formes : l'union des zones vidées d'une prise et la zone rentrée du rayon de
# l'outil étaient refaites pour chaque parcours qui suit, à chaque `apply_faced_all` — 6 s dans le fil de l'interface
# à chaque recalcul d'une opération, écriture, simulation. Elles sont gardées ici d'un appel à l'autre, la clé étant
# les zones elles-mêmes (leurs id, gardées vivantes avec le résultat : un id n'est jamais repris) : le même calcul
# GEOS sur les mêmes zones, donc les mêmes liaisons. `faced_warm` les fait d'avance dans un fil de calcul.
import threading as _threading  # noqa: E402

_FACED: _OrderedDict = _OrderedDict()                    # clé → (zones gardées, géométrie, coordonnées)
_FACED_LOCK = _threading.Lock()
_TP_LOCK = _threading.Lock()                             # la mémoire des parcours (`_TP_CACHE`)
#: les zones vidées et rentrées sont gardées : un calcul annulé, qui finit en arrière-plan, et le suivant ont les
#: mêmes. Préparée (`shapely.prepare`), une géométrie ne supporte pas deux fils à la fois, même pour la lire :
#: violation d'accès, l'application se ferme (reproduit le 24/12). Tenu le temps d'une question, jamais d'un parcours.
_ZONE_LOCK = _threading.Lock()
#: borne du cache : coordonnées de toutes les géométries gardées (les plus anciennes partent d'abord)
FACED_COORDS = 2_000_000
#: essais : unions et zones rentrées faites (et non retrouvées)
FACED_MADE = {'union': 0, 'inner': 0}


def _faced_cached(kind: str, key, keep, build, make: bool = True):
    """La géométrie gardée sous `key`, sinon faite par `build()` (hors du verrou : GEOS laisse l'autre fil avancer)
    et gardée ; deux fils qui la font en même temps rendent la même (la première gardée). `make` faux : None si
    elle n'est pas gardée."""
    with _FACED_LOCK:
        got = _FACED.get(key)
        if got is not None:
            _FACED.move_to_end(key)
            return got[1]
    if not make:
        return None
    geom = build()
    FACED_MADE[kind] += 1
    try:
        import shapely
        size = int(shapely.get_num_coordinates(geom))
    except Exception:                                    # noqa: BLE001 — taille inconnue : comptée nulle
        size = 0
    with _FACED_LOCK:
        if key not in _FACED:
            _FACED[key] = (keep, geom, size)
            total = sum(v[2] for v in _FACED.values())
            while len(_FACED) > 1 and total > FACED_COORDS:
                total -= _FACED.popitem(last=False)[1][2]
        got = _FACED.get(key)
        return got[1] if got is not None else geom


def faced_clear() -> None:
    """Le cache des liaisons basses vidé (essais, mémoire)."""
    with _FACED_LOCK:
        _FACED.clear()


def _faced_union(zones: list, make: bool = True):
    """L'union des zones vidées d'une prise (une seule : elle-même), gardée."""
    if len(zones) == 1:
        return zones[0]
    from shapely import union_all
    return _faced_cached('union', ('u',) + tuple(id(z) for z in zones), tuple(zones), lambda: union_all(zones),
                         make)


def _faced_inner(zone, diameter: float, make: bool = True):
    """`zone` rentrée du rayon de l'outil, gardée."""
    return _faced_cached('inner', ('i', id(zone), float(diameter)), zone, lambda: zone.buffer(-diameter / 2), make)


def _restored_moves(tp) -> tuple:
    """(mouvements, cycles) d'où `apply_faced_all` repart : la reprise d'usinage défaite, puis les liaisons basses."""
    moves, cycles, unfaced = tp.moves, tp.cycles, tp.unfaced
    if tp.uncut is not None:
        moves, cycles, unfaced = tp.uncut
    return (unfaced if unfaced is not None else moves), cycles


def faced_due(setup, toolpaths) -> bool:
    """Un parcours qui va au programme suit-il une poche ou un surfaçage de la même prise (des liaisons basses à
    chercher) ? Sans aucune géométrie : pour ne lancer `faced_warm` que s'il a de quoi faire."""
    ops = {o.id: o for o in setup.operations}
    seen = set()
    for tp in toolpaths:
        op = ops.get(tp.op_id)
        if op is None or not op.enabled or not getattr(tp, 'on', True):
            continue
        if op.kind == 'instruction':
            seen.clear()
            continue
        hold = (getattr(op, 'setup_face', '') or '', getattr(op, 'body3d', -1))
        if hold in seen and getattr(op, 'safe_z_faced', 0.0):
            return True
        if op.kind in LOW_ZONE_KINDS and flat_floor(op, setup.tool(op.tool_id)):
            seen.add(hold)
    return False


def _low_zone_kept(tp, moves, facts: _Facts):
    """La zone vidée de `low_zone_of(tp, setup, moves)` si elle est déjà gardée avec le parcours, sinon False."""
    memo = getattr(tp, '_low_zone', None)
    if memo is None or memo[0] is not moves:
        return False
    return memo[2] if memo[1] == facts.mark() else False


def faced_warm(setup, toolpaths, dry: bool = False) -> int:
    """Pour un fil de calcul : les zones vidées, leurs unions et leurs zones rentrées dont `apply_faced_all` aura
    besoin pour ces parcours, faites d'avance et gardées — sans changer aucun parcours (seule la zone vidée de chaque
    poche est retenue avec elle, comme `low_zone_of`). Rend le nombre de zones rentrées prêtes. `dry` : rien n'est
    fait, rend 1 dès qu'il en manque une (0 : tout est déjà gardé, pas de fil de calcul à lancer)."""
    ops = {o.id: o for o in setup.operations}
    zones: dict = {}
    n = 0
    useful = _useful_zones(setup, toolpaths)
    for rank, tp in enumerate(toolpaths):
        if not dry:
            progress.check()
        op = ops.get(tp.op_id)
        if op is None or not op.enabled or not getattr(tp, 'on', True):
            continue
        if op.kind == 'instruction':
            zones.clear()
            continue
        moves, cycles = _restored_moves(tp)
        if not moves:
            continue
        hold = (getattr(op, 'setup_face', '') or '', getattr(op, 'body3d', -1))
        got, facts = zones.get(hold), None               # (les mouvements : lus une fois, s'il le faut)
        tool = setup.tool(tp.tool_id)
        if got and tool is not None and tool.kind != 'laser' and getattr(op, 'safe_z_faced', 0.0) and not cycles \
                and (getattr(op, 'wrap', 'none') or 'none') == 'none' and tp.source == 'vectordrive':
            low = max(0.0, max(f for _z, f in got)) + float(op.safe_z_faced or 0.0)
            safe = op.safe_z + float(getattr(op, 'z_start', 0.0) or 0.0)
            facts = _Facts(moves) if low < safe - 1e-9 else None
            if facts is not None and not facts.cuts_above(low - 1e-9):
                near = _zones_under(got, facts, op, tool.diameter / 2, not dry)   # (les mêmes que `apply_faced_all`)
                if near is None:
                    return 1
                if near:
                    union = _faced_union([_solid(z) for z, _f in near], make=not dry)
                    if union is None or _faced_inner(union, tool.diameter, make=not dry) is None:
                        return 1                         # (à sec : il en manque une)
                    n += 1
        if rank in useful and op.kind in LOW_ZONE_KINDS and flat_floor(op, setup.tool(op.tool_id)):
            facts = facts or _Facts(moves)
            mine = _low_zone_kept(tp, moves, facts) if dry else low_zone_of(tp, setup, moves, facts)
            if mine is False:
                return 1
            if mine is not None:
                zones.setdefault(hold, []).append((mine, mine.floor))
    return 0 if dry else n
#: opérations jamais gardées : dépendent de l'heure, d'un compteur, d'un fichier sur le disque (modèle
#: STEP de la surface 3D) — les stratégies des plugins non plus
NO_CACHE_KINDS = ('texte_machine', 'instruction', 'surface3d', 'ebauche3d', 'reprise3d', 'niveaux3d')
#: données du dessin hors clé : la description FAO elle-même (une opération changée ne doit pas
#: invalider les autres) et son journal
_EXTRA_SKIP = ('fao', 'fao_journal', 'work_time', 'guides', 'guides_obliques', 'notes', 'prises3d')   # le calcul ne les lit pas


def _digest(obj) -> str | None:
    import hashlib
    import io
    import pickle
    try:
        buf = io.BytesIO()
        _Pickler(buf, protocol=pickle.HIGHEST_PROTOCOL).dump(obj)
        return hashlib.blake2b(buf.getvalue(), digest_size=20).hexdigest()
    except Exception:                                    # objet non sérialisable : pas de mémoire
        return None


def _path_ref(digest: bytes):
    """Tracé dans une empreinte (`_Pickler`) : jamais relu."""
    raise TypeError('empreinte seulement')


import pickle as _pickle


class _Pickler(_pickle.Pickler):
    """Pickle d'empreinte : un tracé y entre par celles de ses contours
    (gardées avec eux), pas segment par segment."""
    def reducer_override(self, obj):
        if type(obj) is Path:
            return _path_ref, (obj.digest(),)
        return NotImplemented


def _doc_signature(doc: Document) -> str | None:
    """Empreinte de tout ce que lit le calcul : calques (visibilité, objets ; pas le nom : renommer ne périme rien),
    plaque, table des outils, données du dessin (hors FAO)."""
    extra = {k: v for k, v in (doc.extra or {}).items() if k not in _EXTRA_SKIP} if isinstance(doc.extra, dict) else None
    from ..core import surface2d                         # surface posée : rattachements, contenu à suivre
    return _digest(([(L.id, L.visible, surface2d.of_layer(L), L.items) for L in doc.layers
                     if not (L.extra or {}).get(NOT_COMPUTED)],  # programme montré (`cam.fanuc_u01`) : pas lu
                    doc.plate, doc.tools, extra))


def _setup_signature(setup: CamSetup) -> str | None:
    """Empreinte du réglage FAO sans ses opérations (outils, machine, tolérance…)."""
    import copy
    bare = copy.copy(setup)
    bare.operations = []
    return _digest(bare)


def _op_key(doc_key, setup_key, op: Operation, here, only):
    from ..plugins import REGISTRY
    if op.kind in NO_CACHE_KINDS or op.kind in REGISTRY.strategies:
        return None
    import dataclasses
    d = _digest(dataclasses.replace(op, restart_from=0, restart_to=0, restart_sig=''))   # le calcul ne les lit pas
    if d is None:
        return None
    return (doc_key, setup_key, d, (round(here[0], 9), round(here[1], 9)),
            frozenset(only) if only is not None else None, bool(_DRAWING_ORDER.get()))


def _rank(setup: CamSetup, op: Operation) -> int:
    """Le rang de `op` dans les opérations du réglage."""
    return next(i for i, o in enumerate(setup.operations) if o.id == op.id)


def _loop_deps(doc: Document, setup: CamSetup, op: Operation) -> str | None:
    """Ce que lisent des autres opérations la finition liée et le contrôle des boucles intérieures d'une gravure en
    relief : reprise ou non par une d'après (`picked_up_later`), et les poches et reprises sur ses objets, actives
    ou non (`loop_pockets`). Reprise ensuite et pas de fond lié : rien (le contrôle attend la dernière)."""
    import dataclasses
    later = picked_up_later(doc, setup, op)
    if later and not getattr(op, 'link_previous', False):
        return 'reprise'
    pockets = [dataclasses.replace(o, restart_from=0, restart_to=0, restart_sig='') for o in setup.operations
               if o.id != op.id and o.kind in ('poche', 'reste') and _shares_items(doc, op, o)]
    tools = [setup.tool(o.tool_id) for o in pockets]
    sig = _digest((pockets, tools))
    return f'{later}:{sig}' if sig is not None else None


def _copy_tp(tp: Toolpath) -> Toolpath:
    """Copie légère : mouvements partagés (jamais modifiés en place), listes
    de messages et de cycles propres à chaque copie."""
    import copy
    c = copy.copy(tp)
    c.warnings = list(tp.warnings)
    c.cycles = [dict(x) if isinstance(x, dict) else x for x in tp.cycles]
    return c


def clear_toolpath_cache() -> None:
    with _TP_LOCK:
        _TP_CACHE.clear()
    from . import gamme
    gamme.clear_levels()                                 # et les empreintes par cote des gammes (relief9)


def rest_zones(reg, tool, depth: float = 0.0, stock: float = 0.0, tol: float = 0.01):
    """Aperçu du reste de matière (TypeEdit) : ce que l'outil ne peut pas
    vider dans la région `reg` (shapely) — angles rentrants, passages trop
    étroits : la région moins son ouverture par le disque de l'outil (rayon
    au niveau de `depth` pour un outil conique), surépaisseur `stock`
    comprise. Rend (reste, rayon)."""
    op = Operation(depth=depth)
    r = cut_radius(op, tool) + max(0.0, stock)
    if r <= 0 or reg.is_empty:
        return reg.buffer(0).difference(reg), r
    qs = _quad_segs(max(r, tol), tol)
    reach = erode(reg, r, qs).buffer(r, quad_segs=qs)
    rest = reg.difference(reach)
    return opening(rest, tol / 4), r                                # liserés numériques ôtés
