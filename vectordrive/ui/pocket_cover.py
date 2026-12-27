"""Qui grave les poches sautées (`Toolpath.skipped_pockets`) ? Sans fenêtre : `skipped_pockets` le dit et le montre.

Une poche n'est dite reprise que si c'est mesuré : des points répartis également dans sa surface, îles déduites, et la
part de ceux que balaient les mouvements de coupe des autres parcours, sous la matière, larges comme l'outil à cette
profondeur. Presque tous (`ENOUGH_AREA`), et assez bas : reprise ; presque rien : non gravée ; entre les
deux : reprise en partie. Dans le doute (forme inconnue, parcours enroulé, autre prise, opération à recalculer) : non
gravée.
"""
from __future__ import annotations

import math
from operator import attrgetter

from ..core.numpy_tard import np

#: part de la surface d'une poche à balayer pour la dire reprise ; en dessous de `NOTHING`, elle n'est pas gravée
ENOUGH_AREA, NOTHING = 0.8, 0.25
#: … et assez bas : cette part de ce que la poche permet, à l'axe de l'outil, et en matière enlevée sous les points (son
#: flanc compris) sur celle qu'un passage parfait enlèverait
ENOUGH = 0.5
#: moins profond que cela (mm) : rien de gravé
SKIN = 0.02
#: points par poche (moins s'il y a beaucoup de mouvements autour)
SAMPLES, FEW_SAMPLES = 100, 40
#: deux poches sont la même si leur surface commune est cette part de l'une et de l'autre
SAME = 0.8
#: multicopie : au-delà, les poches des copies ne sont pas suivies une à une
MANY = 20000
#: couples mouvement-poche comparés d'un coup
BLOCK = 300_000


class Pocket:
    """Une poche sautée : `uid`, `op_id` de son parcours ; `pts` (n, 2) son contour et `holes` ses îles, en mm ; `by` :
    les parcours (uid) qui la gravent ; `part` : (uid, mm atteints, mm possibles, part de la surface — None : toute) de
    celui qui la reprend le mieux sans suffire ; `maybe` : ceux qui la graveraient, à recalculer ; `twin` : sautée aussi
    par une opération d'après, qui le dit ; `shift` : sa copie (multicopie) ; `sure` : forme et place connues."""
    __slots__ = ('uid', 'op_id', 'pts', 'holes', 'area', 'reason', 'left', 'by', 'part', 'maybe', 'twin', 'shift',
                 'sure')

    def __init__(self, tp, pts, holes, d):
        self.uid, self.op_id, self.pts, self.holes = tp.uid, tp.op_id, pts, holes
        self.area = float(d.get('area') or 0.0)
        self.reason = str(d.get('reason') or 'trop petite')
        self.left = d.get('left')
        self.by: tuple = ()
        self.maybe: tuple = ()
        self.part = None
        self.twin = False
        self.shift = (0.0, 0.0)
        self.sure = True

    def rings(self) -> list:
        return [self.pts, *self.holes]

    def box(self) -> tuple:
        (x0, y0), (x1, y1) = self.pts.min(axis=0), self.pts.max(axis=0)
        return float(x0), float(y0), float(x1), float(y1)

    def copy(self, dx: float, dy: float) -> 'Pocket':
        """Celle d'une copie, décalée d'autant."""
        p = Pocket.__new__(Pocket)
        for k in Pocket.__slots__:
            setattr(p, k, getattr(self, k))
        p.pts, p.holes, p.shift = self.pts + (dx, dy), [h + (dx, dy) for h in self.holes], (dx, dy)
        return p


def _ring(pts):
    pts = np.asarray(pts if pts is not None else (), dtype=float)
    return pts[:, :2] if pts.ndim == 2 and len(pts) >= 3 and np.isfinite(pts).all() else None


def read(tp) -> list:
    """Les poches sautées du parcours `tp` — le seul endroit qui lit la forme de `Toolpath.skipped_pockets` ('trous' :
    absent des parcours d'avant)."""
    out = []
    for d in getattr(tp, 'skipped_pockets', None) or ():
        pts = _ring(d.get('pts'))
        if pts is not None:
            out.append(Pocket(tp, pts, [h for h in map(_ring, d.get('trous') or ()) if h is not None], d))
    return out


def cuts(tp) -> np.ndarray:
    """Les mouvements de coupe (n, 6) du parcours : x, y, z du départ, puis de l'arrivée (rapides exceptés, arcs en
    petits segments)."""
    from ..cam.model import arc_points, split_moves
    moves = list(split_moves(tp.moves, steep=True))
    if not moves:
        return np.empty((0, 6))
    at = np.array(list(map(attrgetter('x', 'y', 'z'), moves)), dtype=float)
    kinds = list(map(attrgetter('kind'), moves))
    feed = np.array([k != 'rapid' for k in kinds])
    out = [np.hstack([np.vstack([at[:1], at[:-1]]), at])]
    arcs = [i for i, k in enumerate(kinds) if i and k in ('arc_cw', 'arc_ccw')]
    for i in arcs:
        pts = np.array([at[i - 1], *arc_points(at[i - 1].tolist(), moves[i], 0.002)])
        out.append(np.hstack([pts[:-1], pts[1:]]))
        feed[i] = False
    out[0] = out[0][feed]
    return np.vstack(out)


class Status:
    """Où en sont les poches sautées des parcours actifs : `pockets` (toutes), `open` (non gravées, puis reprises en
    partie ; chacune une fois), `of(op_id)` → (non gravées, reprises en partie, reprises) de cette opération."""

    def __init__(self, pockets=()):
        self.pockets = list(pockets)
        self.uids = {p.uid for p in self.pockets}
        self._of: dict = {}
        for p in self.pockets:
            if p.by or not p.twin:
                self._of.setdefault(p.op_id, ([], [], []))[2 if p.by else 1 if p.part else 0].append(p)
        self.open = [p for k in (0, 1) for of in self._of.values() for p in of[k]]

    def of(self, op_id) -> tuple:
        return self._of.get(op_id, ([], [], []))


def _hold(op) -> tuple:
    """La prise d'une opération : deux prises n'ont pas le même dessus."""
    return (getattr(op, 'setup_face', '') or '', getattr(op, 'body3d', -1))


def _wrapped(op) -> bool:
    return (getattr(op, 'wrap', 'none') or 'none') != 'none'


def _copies(pockets: list, ops: dict, doc) -> list:
    """Les poches aussi dans chaque copie des opérations en multicopie, décalées comme leurs mouvements ; enroulée, ou
    pas inconnu : `sure` faux."""
    from ..cam import strategies as S
    out, count = [], {}
    for p in pockets:
        count[p.op_id] = count.get(p.op_id, 0) + 1
    pitch: dict = {}
    for p in pockets:
        out.append(p)
        op = ops.get(p.op_id)
        if op is None:
            continue
        nx, ny = (max(1, int(getattr(op, k, 1) or 1)) for k in ('copies_x', 'copies_y'))
        if _wrapped(op) or (nx * ny > 1 and (doc is None or nx * ny * count[p.op_id] > MANY)):
            p.sure = False
        elif nx * ny > 1:
            if p.op_id not in pitch:
                pitch[p.op_id] = S.copies_pitch(doc, op)
            dx, dy = pitch[p.op_id]
            out += [p.copy(i * dx, j * dy) for j in range(ny) for i in range(nx) if i or j]
    return out


def allowed(radius: float, op, tool, other) -> float | None:
    """Jusqu'où (mm) l'outil `other` pourrait graver une poche où entre un cercle de ce `radius` : la profondeur
    demandée par l'opération `op` (outil `tool`) qui l'a sautée, ou moins si les flancs d'un cône ou d'une boule de
    cette forme, pointe parfaite, se touchent avant. None : pas de profondeur à comparer (laser, profil)."""
    from ..cam import strategies as S
    if op is None or other is None or other.kind in ('laser', 'profil'):
        return None
    asked = S.loop_depth(op, tool)
    if asked <= 0:
        return None
    if other.kind == 'conique' and 0 < other.angle < 180:
        return min(asked, radius / math.tan(math.radians(other.angle) / 2))
    if other.kind == 'boule' and other.diameter > 0:
        big = other.diameter / 2
        r = min(radius, big)
        return min(asked, big - math.sqrt(big * big - r * r)) if r < big else asked
    return asked


def _best(tool, wants, walls):
    """La profondeur que la poche permet sous chaque point (à `walls` mm du bord), le flanc de l'outil contre le bord,
    sans dépasser `wants` (une par poche)."""
    most = np.maximum(wants, 0.0)[:, None]
    if tool.kind == 'conique' and 0 < tool.angle < 180:
        most = np.minimum(most, walls / math.tan(math.radians(tool.angle) / 2))
    elif tool.kind == 'boule':
        most = np.minimum(most, _flank(tool, np.minimum(walls, tool.diameter / 2)))
    return np.broadcast_to(most, walls.shape)


def _points(polys, n: int):
    """(k, n, 2) : `n` points répartis également dans la surface de chaque polygone (îles déduites), par ses triangles ;
    et les rangs de ceux qu'on n'a pas su découper."""
    import shapely
    out = np.full((len(polys), n, 2), np.nan)
    if not hasattr(shapely, 'constrained_delaunay_triangles'):
        return out, list(range(len(polys)))
    u = (np.arange(n) + 0.5) / n                         # le long des triangles, puis en travers (van der Corput)
    v = np.array([int(f'{i:b}'[::-1], 2) / 2 ** i.bit_length() if i else 0.0 for i in range(n)]) + 0.5 / n
    parts, of = shapely.get_coordinates(shapely.constrained_delaunay_triangles(polys), return_index=True)
    tri, of = parts.reshape(-1, 4, 2)[:, :3], of[::4]
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    size = np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])) / 2
    total = np.bincount(of, size, len(polys))
    ends = np.cumsum(size)
    before = np.concatenate([[0.0], np.cumsum(total)])[:-1]
    good = np.flatnonzero(total > 0)
    if len(good):
        want = before[good, None] + total[good, None] * u
        k = np.searchsorted(ends, want.ravel()).clip(0, len(size) - 1)
        s = np.sqrt(((want.ravel() - (ends[k] - size[k])) / np.maximum(size[k], 1e-300)).clip(0, 1))[:, None]
        t = np.tile(v, len(good))[:, None]
        out[good] = (a[k] * (1 - s) + b[k] * s * (1 - t) + c[k] * s * t).reshape(len(good), n, 2)
    return out, np.flatnonzero(total <= 0).tolist()


def _widths(tool, depth):
    """Le rayon de l'outil à ces profondeurs ; un cône, prolongé au-dessus de la matière : il reste juste entre les deux
    bouts d'une descente."""
    from ..cam import strategies as S
    if tool.kind == 'conique' and 0 < tool.angle < 180:
        r, body = tool.tip / 2 + depth * math.tan(math.radians(tool.angle) / 2), tool.body_diameter()
        return np.minimum(r, body / 2) if body > 0 else r
    return S._radii(tool, depth)


def _flank(tool, away):
    """La hauteur du flanc de l'outil au-dessus de sa pointe, à ces distances de l'axe (droit : 0)."""
    if tool.kind == 'conique' and 0 < tool.angle < 180:
        return np.maximum(away - tool.tip / 2, 0.0) / math.tan(math.radians(tool.angle) / 2)
    if tool.kind == 'boule':
        big = tool.diameter / 2
        return big - np.sqrt(np.maximum(big * big - away * away, 0.0))
    return np.zeros_like(away)


class _Sweep:
    """Ce que les mouvements d'un parcours balaient dans les poches : `hit` (poche, point) : touché ; `dug` : creusé
    d'autant, sous le flanc de l'outil ; `low` : la profondeur atteinte dans chacune. `wants`, `best` : celles qu'elle
    permet, à l'axe et sous chaque point."""

    def __init__(self, seg, tool, spots, boxes, tops, wants, best):
        import shapely
        n = len(spots)
        self.hit = np.zeros(spots.shape[:2], dtype=bool)
        self.dug = np.zeros(spots.shape[:2])
        self.low = np.zeros(n)
        self.laser = tool.kind == 'laser'
        self.tool, self.spots, self.tops, self.best, self.wants = tool, spots, tops, best, wants
        if self.laser:                                   # (il ne marque qu'à Z 0 : un Z de départ plus haut, rien)
            seg = seg[np.maximum(seg[:, 2], seg[:, 5]) <= 1e-6]
        else:                               # rien au-dessus de la matière ; une plongée : son fond
            seg = seg[np.minimum(seg[:, 2], seg[:, 5]) < tops.max() - SKIN]
            still = (seg[:, 0] == seg[:, 3]) & (seg[:, 1] == seg[:, 4])
            if still.any():
                seg = seg.copy()
                seg[still, 2] = seg[still, 5] = np.minimum(seg[still, 2], seg[still, 5])
        if not len(seg) or not n:
            return
        self.floor = tops - float(seg[:, [2, 5]].min())  # le plus bas du parcours, sous chaque poche
        reach = float(self._width(self.floor.max()[None]).max())
        if reach <= 0:
            return
        wide = boxes + (-reach, -reach, reach, reach)
        (x0, y0), (x1, y1) = wide[:, :2].min(axis=0), wide[:, 2:].max(axis=0)
        near = ((np.maximum(seg[:, 0], seg[:, 3]) >= x0) & (np.minimum(seg[:, 0], seg[:, 3]) <= x1)
                & (np.maximum(seg[:, 1], seg[:, 4]) >= y0) & (np.minimum(seg[:, 1], seg[:, 4]) <= y1))
        seg = seg[near]
        # (combien de couples attendre, d'après l'étendue : le parcours en tranches s'il y en a trop)
        crowd = float((np.prod(wide[:, 2:] - wide[:, :2], axis=1)).sum() / max((x1 - x0) * (y1 - y0), 1e-12))
        size = max(1000, int(BLOCK / max(crowd, 1e-9)))
        left = np.arange(n)
        tree = shapely.STRtree(shapely.box(*wide.T))
        for a in range(0, len(seg), size):
            if a:
                more = left[~self._done(left)]
                if not len(more):
                    break
                if len(more) < len(left):
                    left, tree = more, shapely.STRtree(shapely.box(*wide[more].T))
            some = seg[a:a + size]
            i, j = tree.query(shapely.linestrings(some[:, [0, 1, 3, 4]].reshape(-1, 2, 2)))
            self._pairs(some, i, left[j], boxes)

    def _done(self, k):
        """Ces poches sont-elles réglées : assez balayées, ou toutes et plus rien de plus bas à venir ?"""
        return _enough(self.hit[k], self.dug[k], self.low[k], self.wants[k], self.best[k]) | (
            self.hit[k].all(axis=1) & (np.minimum(self.low[k], self._least(k)) >= self.floor[k] - 1e-6))

    def _least(self, k):
        """Le moins creusé des points de ces poches qui peuvent l'être encore (infini : aucun)."""
        return np.where(self.dug[k] >= self.best[k] - 1e-6, np.inf, self.dug[k]).min(axis=1)

    def _pairs(self, seg, i, k, boxes) -> None:
        """Les couples (mouvement `i`, poche `k`), les plus près du milieu d'abord : une poche réglée n'est plus
        regardée."""
        mid, half = (boxes[:, :2] + boxes[:, 2:]) / 2, np.hypot(*(boxes[:, 2:] - boxes[:, :2]).T) / 2
        d2, r, _z = self._far(seg[i], k, mid[k][:, None])
        deepest = np.maximum(self.tops[k] - seg[i, 2], self.tops[k] - seg[i, 5])
        most = self._width(deepest) + half[k]            # (le point du milieu peut être celui d'une descente)
        ok = np.flatnonzero((d2[:, 0] <= most * most) & (most > half[k]))
        gap = np.sqrt(d2[ok, 0]) - r[ok, 0]
        ok = ok[np.lexsort((gap, k[ok]))]
        i, k, deepest = i[ok], k[ok], deepest[ok]
        if not len(k):
            return
        first = np.concatenate([[0], np.flatnonzero(np.diff(k)) + 1])
        rank = np.arange(len(k)) - np.repeat(first, np.diff(np.append(first, len(k))))
        last, a, step = int(rank.max()) + 1, 0, 4
        while a < last and len(k):
            now = np.flatnonzero(rank < a + step)
            for b in range(0, len(now), 4096):
                some = now[b:b + 4096]
                self._sweep(seg[i[some]], k[some])
            # (reste utile : une poche pas réglée, où ce mouvement peut toucher un point de plus, ou plus bas)
            mine, of = np.unique(k, return_inverse=True)
            rest = (rank >= a + step) & ~self._done(mine)[of] & (
                ~self.hit[mine].all(axis=1)[of] | (deepest > np.minimum(self.low[mine], self._least(mine))[of] + 1e-6))
            i, k, rank, deepest = i[rest], k[rest], rank[rest], deepest[rest]
            a, step = a + step, step * 4

    def _width(self, depth):
        return _widths(self.tool, np.zeros_like(depth) if self.laser else depth)

    def _far(self, seg, k, spots):
        """(distance au carré, rayon, profondeur) (couple, point) de chaque mouvement au droit des points."""
        vx, vy = seg[:, 3:4] - seg[:, :1], seg[:, 4:5] - seg[:, 1:2]
        x, y = spots[:, :, 0] - seg[:, :1], spots[:, :, 1] - seg[:, 1:2]
        t = (x * vx + y * vy) / np.maximum(vx * vx + vy * vy, 1e-24)
        np.clip(t, 0.0, 1.0, out=t)
        z0, z1 = self.tops[k] - seg[:, 2], self.tops[k] - seg[:, 5]
        r0, r1 = self._width(z0), self._width(z1)
        x -= t * vx
        y -= t * vy
        return x * x + y * y, r0[:, None] + t * (r1 - r0)[:, None], z0[:, None] + t * (z1 - z0)[:, None]

    def _sweep(self, seg, k) -> None:
        d2, r, z = self._far(seg, k, self.spots[k])
        hit = (d2 <= r * r) & (r > 0)
        if not self.laser:
            hit &= z > SKIN
        dug = np.where(hit, z - _flank(self.tool, np.sqrt(d2)), 0.0)
        at = np.concatenate([[0], np.flatnonzero(np.diff(k)) + 1])   # (les couples d'une même poche se suivent)
        who = k[at]
        self.hit[who] |= np.logical_or.reduceat(hit, at)
        self.dug[who] = np.maximum(self.dug[who], np.maximum.reduceat(dug, at))
        self.low[who] = np.maximum(self.low[who], np.maximum.reduceat(np.where(hit, z, 0.0).max(axis=1), at))


def _removed(dug, best):
    """La part enlevée (points en dernière dimension) de la matière qu'une poche permet d'enlever."""
    total = best.sum(axis=-1)
    return np.where(total > 1e-9, np.minimum(dug, best).sum(axis=-1) / np.maximum(total, 1e-9), 1.0)


def _enough(hit, dug, low, want, best):
    """Assez de points touchés, assez bas, et assez de matière enlevée ?"""
    return (hit.mean(axis=-1) >= ENOUGH_AREA) & (low >= ENOUGH * want - 1e-6) & (_removed(dug, best) >= ENOUGH - 1e-6)


def _swept(seg, tool, spots, boxes, tops, wants, best) -> tuple:
    """(`hit`, `dug`, `low`) de `_Sweep` ; une poche bien plus grande que l'outil (un fond autour de lettres) : point
    par point, chaque point ne regarde que les mouvements voisins."""
    n, m = spots.shape[:2]
    hit, dug, low = np.zeros((n, m), dtype=bool), np.zeros((n, m)), np.zeros(n)
    wide = float(_widths(tool, np.maximum(tops.max() - seg[:, [2, 5]].min(), 0.0)[None])[0]) if tool.kind != 'laser' \
        else tool.diameter / 2
    big = (boxes[:, 2:] - boxes[:, :2]).max(axis=1) > 6 * wide
    if (~big).any():
        s = _Sweep(seg, tool, spots[~big], boxes[~big], tops[~big], wants[~big], best[~big])
        hit[~big], dug[~big], low[~big] = s.hit, s.dug, s.low
    if big.any():
        p = spots[big].reshape(-1, 1, 2)
        s = _Sweep(seg, tool, p, np.hstack([p[:, 0], p[:, 0]]), np.repeat(tops[big], m),
                   np.full(len(p), np.inf), best[big].reshape(-1, 1))
        hit[big], dug[big] = s.hit.reshape(-1, m), s.dug.reshape(-1, m)
        low[big] = s.low.reshape(-1, m).max(axis=1)
    return hit, dug, low


def _twins(pockets, polys, holds) -> None:
    """Deux outils trop gros pour la même poche : dite une fois, par la dernière opération (une gamme liée : le plus
    fin). La même : presque toute leur surface en commun, pour l'une comme pour l'autre."""
    import shapely
    uid, hold = (np.unique([str(v) for v in x], return_inverse=True)[1] for x in ([p.uid for p in pockets], holds))
    if uid.max() == 0:
        return
    size = shapely.area(polys)
    i, j = shapely.STRtree(polys).query(polys, predicate='intersects')
    ok = (i < j) & (uid[i] != uid[j]) & (hold[i] == hold[j])
    ok &= (size[i] >= SAME * size[j]) & (size[j] >= SAME * size[i])
    i, j = i[ok], j[ok]
    ok = shapely.area(shapely.intersection(polys[i], polys[j])) >= SAME * np.maximum(size[i], size[j])
    for a, b in zip(i[ok].tolist(), j[ok].tolist()):
        if not pockets[a].by and not pockets[b].by:
            pockets[a].twin = True


def status(tps, points=cuts, setup=None, stale=(), doc=None) -> Status:
    """Les poches sautées des parcours `tps` (ceux du programme, dans leur ordre) et qui les grave. `points(tp)` : ses
    mouvements de coupe (l'appelant peut les garder) ; `setup` : les opérations et les outils, sans eux rien n'est dit
    repris ; `stale` : les opérations à recalculer, qui ne comptent pas ; `doc` : le pas des multicopies."""
    import shapely
    ops = {o.id: o for o in setup.operations} if setup is not None else {}
    pockets = _copies([p for tp in tps for p in read(tp)], ops, doc)
    if not pockets:
        return Status()
    polys = np.array([shapely.Polygon(p.pts, p.holes) for p in pockets], dtype=object)
    bad = ~shapely.is_valid(polys)
    polys[bad] = shapely.buffer(polys[bad], 0)
    size, boxes = shapely.area(polys), np.array([p.box() for p in pockets])
    for p, s in zip(pockets, size.tolist()):             # îles pas données (parcours d'avant) : sa forme est inconnue
        p.sure = p.sure and s > 0 and not (0 < p.area < 0.9 * s)
    holds = [(_hold(ops.get(p.op_id)), _wrapped(ops.get(p.op_id))) for p in pockets]
    todo = []                                            # (parcours, son outil, ses mouvements, les poches en face)
    for tp in tps:
        op, tool = ops.get(tp.op_id), setup.tool(tp.tool_id) if setup is not None and tp.tool_id else None
        if tool is None or _wrapped(op) or getattr(op, 'kind', '') == 'surfacage':
            continue                                     # (un surfaçage passe partout : il ne grave rien)
        mine = [k for k, p in enumerate(pockets) if p.sure and p.uid != tp.uid and holds[k][0] == _hold(op)]
        seg = points(tp) if mine else ()
        if len(seg):
            todo.append((tp, tool, seg, np.array(mine)))
    if todo:
        _measure(pockets, polys, boxes, ops, setup, stale, todo)
    _twins(pockets, polys, holds)
    return Status(pockets)


def _measure(pockets, polys, boxes, ops, setup, stale, todo) -> None:
    """`by`, `part` et `maybe` des poches, d'après ce que balaient les parcours de `todo`."""
    import shapely
    spots, lost = _points(polys, SAMPLES if sum(len(t[2]) for t in todo) < 50000 and len(pockets) < 1000
                          else FEW_SAMPLES)
    size, radius = shapely.area(polys), np.zeros(len(polys))
    real = size > 0
    tol = np.maximum(0.002, 0.05 * size[real] ** 0.5)
    radius[real] = shapely.length(shapely.maximum_inscribed_circle(polys[real], tol))
    tops = np.array([float(getattr(ops.get(p.op_id), 'z_start', 0.0) or 0.0) for p in pockets])
    edges = shapely.boundary(polys)
    shapely.prepare(edges)
    walls = shapely.distance(edges[:, None], shapely.points(np.nan_to_num(spots)))
    asked_with = {k: setup.tool(o.tool_id) for k, o in ops.items()}
    # (parcours, suffit, part touchée, points touchés, creusés de, mm atteints, mm possibles, idem sous chaque point)
    found: list = [[] for _p in pockets]
    for tp, tool, seg, mine in todo:
        mine = np.setdiff1d(mine, lost)
        if not len(mine):
            continue
        wants = [allowed(float(radius[k]), ops.get(pockets[k].op_id), asked_with.get(pockets[k].op_id), tool)
                 for k in mine.tolist()]
        most = np.array([-np.inf if w is None else w for w in wants])
        best = _best(tool, most, walls[mine])
        hit, dug, low = _swept(seg, tool, spots[mine], boxes[mine], tops[mine],
                                most, best)
        alone, share, low = _enough(hit, dug, low, most, best).tolist(), hit.mean(axis=1).tolist(), low.tolist()
        for n, k in enumerate(mine.tolist()):
            if tp.op_id in stale:
                pockets[k].maybe += (tp.uid,) if share[n] >= NOTHING else ()
            elif share[n] > 0:
                found[k].append((tp.uid, alone[n], share[n], hit[n], dug[n], low[n], wants[n], best[n]))
    for p, got in zip(pockets, found):
        got.sort(key=lambda g: -g[2])
        p.by = tuple(g[0] for g in got if g[1])
        if p.by or not got:
            continue
        hit, dug, best = (np.max([g[n] for g in got], axis=0) for n in (3, 4, 7))
        if _enough(hit, dug, max(g[5] for g in got), max(g[6] or 0.0 for g in got), best):           # à plusieurs
            p.by = tuple(g[0] for g in got if g[2] >= 0.1)
        if p.by or hit.mean() < NOTHING:
            continue
        uid, _a, _s, _h, _d, low, want, _b = max(got, key=lambda g: (g[2] >= NOTHING, g[5]))
        share = float(hit.mean()) if hit.mean() < ENOUGH_AREA else None
        if share is None and want is not None:           # (assez bas à l'axe, mais presque nulle part : en moyenne)
            low = min(low, float(_removed(dug, best)) * want)
        p.part = (uid, low, want, share)
