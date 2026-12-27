"""La Finition telle que relevée dans TE13 (cônes, bords et tirés d'angle).

À chaque passe, l'outil suit chaque contour du dessin à la distance où le cône touche la surface. Là où il n'y a pas la place, il passe sur
l'axe médian de la forme, à la profondeur que la largeur permet, puis revient. Dans chaque angle saillant de la forme, il monte au sommet
le long de la bissectrice et redescend. Le tout fait un seul trajet par contour : l'outil garde la paroi du même côté et prend la première
branche qu'il rencontre de ce côté, comme on suit un mur de la main. Le trajet du contour est le tour d'une face du graphe plan que font
les anneaux décalés, les axes et les tirés d'angle.
"""
from __future__ import annotations

import math

from . import strategies as S
from . import vite_native
from ..core import progress
from .model import Move

#: « Finition 3D uniquement » liée au parcours précédent (demande du 14/12) : un point de l'anneau compte comme passé
#: par les outils d'avant quand, à chacune des `BARE_HEIGHTS` hauteurs au-dessus de sa cote, ils ont creusé tout le
#: disque que le cône y couvre (le fond sous la pointe, puis les flancs) — à cette part de la pointe près (ou de la
#: tolérance, au plus la moitié de la pointe) : l'arrondi seulement, un cône d'avant au même flanc touche juste le
#: disque. Avant : le fond seul, et le contour manquait aussi au pied des branches d'une étoile (le cône d'avant y passe
#: au fond, pas sur les flancs)
BARE_MARGIN = 0.1
#: hauteurs contrôlées : 0, 1/n, … (n − 1)/n de la profondeur de la passe au-dessus de sa cote
BARE_HEIGHTS = 4
#: pas du contrôle le long de l'anneau (mm, au plus)
BARE_STEP = 0.02
#: points contrôlés à la fois : la mémoire ne suit plus la longueur des contours (150 000 points pour un bord de 3 m)
BARE_ROWS = 500_000


def _rdp3(pts: list, eps: float) -> list:
    """Polyligne 3D allégée (Douglas-Peucker), bouts conservés. Une boucle est d'abord coupée en son point le plus loin du départ."""
    if len(pts) < 3:
        return list(pts)
    if math.dist(pts[0], pts[-1]) < 1e-12:
        far = max(range(len(pts)), key=lambda i: math.dist(pts[i], pts[0]))
        return _rdp3(pts[:far + 1], eps)[:-1] + _rdp3(pts[far:], eps)
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        ax, ay, az = pts[a]
        ux, uy, uz = pts[b][0] - ax, pts[b][1] - ay, pts[b][2] - az
        uu = ux * ux + uy * uy + uz * uz
        best, at = -1.0, None
        for i in range(a + 1, b):
            vx, vy, vz = pts[i][0] - ax, pts[i][1] - ay, pts[i][2] - az
            t = (vx * ux + vy * uy + vz * uz) / uu if uu > 1e-18 else 0.0
            t = max(0.0, min(1.0, t))
            d = math.dist((vx, vy, vz), (t * ux, t * uy, t * uz))
            if d > best:
                best, at = d, i
        if best > eps:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [pts[i] for i in sorted(keep)]


class _Graph:
    """Graphe plan des chemins d'une passe. Chaque arête donne deux demi-arêtes : [départ, arrivée, chemin 3D, jumelle, sorte]. La sorte vaut
    'anneau' (le sens de l'anneau décalé : la paroi est du bon côté), 'dos' (l'autre sens : pas de paroi de ce côté), 'axe' ou 'tire'."""

    def __init__(self, wall_right: bool, snap: float):
        self.wall_right = wall_right
        self.cell = max(snap, 1e-3)
        self.pos: list = []
        self.cells: dict = {}
        self.he: list = []
        self.out: dict = {}
        self._moved = False                               # un nœud déplacé (`move`) reste dans la case de sa création
        self.base = None                                  # les formes rentrées de la distance de la passe (`_level_graph`)
        self.axis: list = []                              # l'axe médian entier, avant raccords et élagage des petits bouts
        self.fit: list = []                               # chaque forme rentrée d'une demi-pointe (`_axis_chains`)

    def near(self, p, radius: float):
        """Le nœud le plus près de `p`, à moins de `radius` (au plus la taille d'une case de la grille)."""
        cell = self.cell
        x, y = p[0], p[1]
        cx, cy = int(math.floor(x / cell)), int(math.floor(y / cell))
        i0, i1, j0, j1 = cx - 1, cx + 1, cy - 1, cy + 1
        if not self._moved and 0.0 <= radius < cell / 8:
            # rayon petit devant la case (0,1 µm pour une case de 60 µm et plus, `chain`) : seules les cases que touche
            # le disque, avec une marge bien plus large que les arrondis — un nœud d'une autre case n'est jamais à moins
            # du rayon ; même ordre de visite, même nœud rendu (avant : neuf cases à chaque point, 2 s de 62 sur 40
            # gravures). Pas après un `move` : le nœud déplacé est resté dans sa case.
            mx, my = 2 * radius + 1e-6 + 1e-12 * abs(x), 2 * radius + 1e-6 + 1e-12 * abs(y)
            i0, i1 = max(i0, int(math.floor((x - mx) / cell))), min(i1, int(math.floor((x + mx) / cell)))
            j0, j1 = max(j0, int(math.floor((y - my) / cell))), min(j1, int(math.floor((y + my) / cell)))
        best, bd = None, radius
        q = p[:2]
        pos, cells = self.pos, self.cells
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                for n in cells.get((i, j), ()):
                    d = math.dist(pos[n][:2], q)
                    if d <= bd:
                        best, bd = n, d
        return best

    def node(self, p, radius: float = 1e-4) -> int:
        n = self.near(p, radius)
        if n is None:
            n = len(self.pos)
            self.pos.append(tuple(p))
            self.cells.setdefault((int(math.floor(p[0] / self.cell)), int(math.floor(p[1] / self.cell))), []).append(n)
        return n

    def edge(self, path: list, kind: str, radius: float = 1e-4, radius_start=None) -> bool:
        u, v = self.node(path[0], radius if radius_start is None else radius_start), self.node(path[-1], radius)
        mid = path[1:-1]
        if u == v and not mid:
            return False
        fwd = [self.pos[u], *mid, self.pos[v]]
        k = len(self.he)
        back_kind = 'dos' if kind == 'anneau' else kind
        self.he.append([u, v, fwd, k + 1, kind])
        self.he.append([v, u, fwd[::-1], k, back_kind])
        self.out.setdefault(u, []).append(k)
        self.out.setdefault(v, []).append(k + 1)
        return True

    def chain(self, path: list, kind: str, radius: float = 1e-4) -> None:
        """Chaque segment de `path` en arête, comme `edge` sur chaque paire de points qui se suivent, mais chaque sommet n'est cherché
        qu'une fois (même graphe : entre deux recherches du même point, aucun nœud n'est créé)."""
        ids = [self.node(p, radius) for p in path]
        back_kind = 'dos' if kind == 'anneau' else kind
        for u, v in zip(ids, ids[1:]):
            if u == v:
                continue
            k = len(self.he)
            fwd = [self.pos[u], self.pos[v]]
            self.he.append([u, v, fwd, k + 1, kind])
            self.he.append([v, u, fwd[::-1], k, back_kind])
            self.out.setdefault(u, []).append(k)
            self.out.setdefault(v, []).append(k + 1)

    def move(self, n: int, p) -> None:
        """Le nœud n, un bout d'axe approché, va au point exact p."""
        self.pos[n] = tuple(p)
        self._moved = True
        for h in self.out.get(n, ()):
            e = self.he[h]
            e[2][0] = self.pos[n]
            self.he[e[3]][2][-1] = self.pos[n]

    @staticmethod
    def _heading(path: list) -> float:
        for p in path[1:]:
            dx, dy = p[0] - path[0][0], p[1] - path[0][1]
            if dx * dx + dy * dy > 1e-16:
                return math.atan2(dy, dx)
        return 0.0

    def faces(self) -> list:
        """Les tours de face (listes de demi-arêtes) qui longent une paroi."""
        rank: dict = {}
        turn: dict = {}
        for n, hs in self.out.items():
            turn[n] = sorted(hs, key=lambda h: self._heading(self.he[h][2]))
            for i, h in enumerate(turn[n]):
                rank[h] = i
        seen: set = set()
        out = []
        for h0, e in enumerate(self.he):
            if h0 in seen or e[4] == 'dos':
                continue
            cycle = []
            h = h0
            while h not in seen:
                seen.add(h)
                cycle.append(h)
                v, twin = self.he[h][1], self.he[h][3]
                ring = turn[v]
                h = ring[(rank[twin] + (1 if self.wall_right else -1)) % len(ring)]
            out.append(cycle)
        return out

    def flat(self, cycle: list) -> list:
        """Le chemin 3D d'un tour : le dernier point rejoint le premier."""
        path = [self.he[cycle[0]][2][0]]
        for h in cycle:
            path += self.he[h][2][1:]
        return path


def _walls_index(reg):
    """Index des segments de parois de la région (STRtree) : la distance à une paroi ne parcourt plus tout le dessin.
    `.fast` : les mêmes parois dans le moteur natif, ou None (`_wall_distances`)."""
    import numpy as np
    import shapely
    segs = []
    for poly in getattr(reg, 'geoms', [reg]):
        if poly.geom_type != 'Polygon' or poly.is_empty:
            continue
        for ring in [poly.exterior] + list(poly.interiors):
            c = np.asarray(ring.coords)[:, :2]
            segs.append(np.stack([c[:-1], c[1:]], axis=1))
    if not segs:
        return None
    tree = shapely.STRtree(shapely.linestrings(np.concatenate(segs)))
    tree.fast = vite_native.walls(reg)
    return tree


def _wall_distances(walls, xy):
    """La distance de chaque point (n, 2) à la paroi la plus proche de `_walls_index`."""
    import numpy as np
    import shapely
    fast = getattr(walls, 'fast', None)
    got = fast.near(np.ascontiguousarray(xy, dtype=np.float64)) if fast is not None and len(xy) else None
    if got is not None:
        return np.frombuffer(got)
    return walls.query_nearest(shapely.points(xy), return_distance=True, all_matches=False)[1]


def _overlay(fn: str, a, b):
    """`a.difference(b)` ou `a.intersection(b)`, sans lever d'exception sur une géométrie douteuse : un décalage de contours réels peut rendre
    une géométrie que GEOS refuse (« side location conflict »). On la répare et on repasse sur une grille très fine (1/1000 de micron près,
    sans effet sur le parcours)."""
    import shapely
    try:
        return getattr(a, fn)(b)
    except shapely.errors.GEOSException:
        return getattr(shapely, fn)(shapely.make_valid(a), shapely.make_valid(b), grid_size=1e-6)


#: la pointe entre là où la demi-largeur la dépasse de plus que cela (mm)
AXIS_GAP = 1e-3


def _axis_chains(reg, d: float, rt: float, tan_h: float, depth: float, step: float, qs: int, pulls: list, walls=None, fit_out: list | None = None) -> list:
    """L'axe médian là où la forme est trop étroite pour l'anneau à la distance d : [(x, y, z)…], la pointe descend selon la demi-largeur
    locale. Il va jusqu'au point où l'anneau se referme, pour s'y raccorder. Les seuls recoins d'angle n'en demandent pas : les tirés d'angle
    (`pulls`) les font. `fit_out` : y met chaque forme rentrée d'une demi-pointe (`AXIS_GAP` de plus)."""
    import numpy as np
    import shapely
    from .advanced import _inside as inside, _islands, medial_axes, runs_of
    if d <= rt + 1e-6:
        return []
    from shapely.geometry import LineString, Point
    from shapely.ops import unary_union
    forms = shapely.get_parts(reg)                        # forme par forme : les formes d'une région valide sont disjointes
    forms = forms[(shapely.get_type_id(forms) == 3) & ~shapely.is_empty(forms)]
    if not len(forms):
        return []
    def retrait(some, x):                                 # les formes à nombreux trous : `S._erode_one`, comme avant
        heavy = (shapely.get_num_interior_rings(some) >= S.HOLES_SPLIT) & (x >= S.HOLES_SPLIT_D)
        out = np.empty(len(some), dtype=object)
        out[~heavy] = shapely.buffer(some[~heavy], -x, quad_segs=qs)
        for i in np.nonzero(heavy)[0].tolist():
            out[i] = S._erode_one(some[i], x, qs)
        return out

    def left(q) -> tuple:                                 # (formes rentrées d'une demi-pointe, ce que l'anneau laisse)
        some = forms[q[0]:q[1]]
        fit = retrait(some, rt + AXIS_GAP)
        opened = shapely.buffer(retrait(some, d), d, quad_segs=qs)
        try:
            rest = shapely.difference(fit, opened)
        except shapely.errors.GEOSException:
            rest = np.array([_overlay('difference', a, b) for a, b in zip(fit, opened)], dtype=object)
        return fit, shapely.buffer(shapely.buffer(rest, -1e-4), 1e-4)

    found = _shared(left, forms, 1000)
    if fit_out is not None:
        fit_out[:] = [g for fit, _rest in found for g in fit]
    parts = shapely.get_parts(np.concatenate([rest for _fit, rest in found]))
    parts = parts[(shapely.get_type_id(parts) == 3) & ~shapely.is_empty(parts)]
    if not len(parts) or float(shapely.area(parts).sum()) < 1e-8:
        return []
    full = [LineString([v, (v[0] + b[0] * reach / s, v[1] + b[1] * reach / s)]) for v, b, s, reach in pulls if reach >= d - 1e-4]
    feet = [Point(v[0] + b[0] * reach / s, v[1] + b[1] * reach / s) for v, b, s, reach in pulls if rt < reach < d - 1e-4]
    keep = np.ones(len(parts), dtype=bool)
    if full:
        tubes = shapely.buffer(np.array(full, dtype=object), d)
        # couverte par un seul tube, le cas courant ; par plusieurs (un recoin à cheval), par leur réunion
        q, t = shapely.STRtree(tubes).query(parts, predicate='intersects')
        groups: dict = {}
        for i, j in zip(q.tolist(), t.tolist()):
            groups.setdefault(i, []).append(j)
        for i, js in groups.items():
            if (tubes[js[0]] if len(js) == 1 else unary_union([tubes[j] for j in js])).covers(parts[i]):
                keep[i] = False
        if feet:
            near_foot, _t = shapely.STRtree(feet).query(parts, predicate='dwithin', distance=2 * d)
            keep[near_foot] = True
    kept = parts[keep]
    if not len(kept):
        return []
    # l'axe calculé près d'elles seulement
    wide = 3 * d + 3 * step
    grown = np.concatenate(_shared(lambda q: shapely.buffer(kept[q[0]:q[1]], wide, quad_segs=qs), kept, 500))
    q, t = shapely.STRtree(forms).query(grown, predicate='intersects')
    groups = {}
    for i, j in zip(q.tolist(), t.tolist()):
        groups.setdefault(j, []).append(i)
    ax_step = max(0.02, min(step, d / 2))
    where = list(groups.items())

    def axes(q) -> list:                                  # ceux de quelques formes : un fil par recoin attendait plus
        pieces = [_overlay('intersection', forms[j], unary_union([grown[i] for i in ids]))
                  for j, ids in where[q[0]:q[1]]]
        bits = shapely.get_parts(np.array(pieces, dtype=object))              # qu'il ne calculait (26/12)
        bits = bits[(shapely.get_type_id(bits) == 3) & ~shapely.is_empty(bits)]
        return [c for some in medial_axes(bits, ax_step, max(ax_step / 2, rt)) for c in some]
    chains = [c for some in _shared(axes, forms[[j for j, _ids in where]], 200) for c in some]
    if not chains:
        return []
    tree = walls if walls is not None else _walls_index(reg)
    from .advanced import prune_hairs
    chains = prune_hairs(chains, reg, 135.0, walls=tree)  # une courbe en petits segments donne une branche par sommet
    if not chains:
        return []
    # plus loin que cela : l'effet du bord artificiel de la zone ; par groupes de voisines, chacun à part
    isles = _islands(kept, 2 * (d + step) + 0.01)
    order = kept[[k for isle in isles for k in isle]]
    at = np.cumsum([0] + [len(isle) for isle in isles]).tolist()
    near = S._polys(np.array([g for some in _shared(
        lambda q: [unary_union(list(order[at[k]:at[k + 1]])).buffer(d + step) for k in range(*q)],
        [kept[isle] for isle in isles], 500) for g in some], dtype=object))
    shapely.prepare(near)
    allp, line = shapely.get_coordinates(shapely.segmentize(shapely.linestrings(     # toutes les lignes d'un coup
        [p for c in chains for p in c], indices=np.repeat(np.arange(len(chains)), [len(c) for c in chains])), ax_step),
        return_index=True)
    dist = _wall_distances(tree, allp)
    ok = (dist > rt + 1e-4) & (dist <= d + 1e-3) & inside(near, allp)
    z = -np.minimum(depth, (dist - rt) / tan_h)
    return runs_of(allp, z, line, ok)


def _shared(fn, geoms, most: int) -> list:
    """[fn((de, à))] pour des tranches de `geoms` (formes, ou groupes de formes) d'au moins `most` points, dans l'ordre,
    partagées entre les fils."""
    import shapely
    from ..core import workers
    sizes = [int(shapely.get_num_coordinates(g).sum()) for g in geoms]
    return workers.pmap(fn, S._slices(sizes, most))


class _Bare:
    """« Finition 3D uniquement » liée au parcours précédent (demande du 14/12 : cône 30° 0,6 puis 0,2 lié,
    « attention aux petites poches qui ont besoin du contour en plus des tirés d'angle ») : `bare(chemin)` rend les
    morceaux (listes de points, dans l'ordre) d'un chemin de l'anneau à la cote `z` où le cône enlèverait ce que les
    parcours d'avant `prev` ont laissé : à une des `BARE_HEIGHTS` hauteurs h au-dessus de la cote, son disque (pointe +
    h × pente) sort de ce qu'ils ont creusé jusqu'à z + h (`linkprev.cleared`) — une petite poche où le cône d'avant
    n'est pas entré, la pointe d'un angle aigu, le pied d'une branche étroite où son anneau s'arrête plus loin.
    `prepare(chemins)` les contrôle tous d'un coup (un `contains_xy` par hauteur pour toute la cote : avant, un
    `linspace` et quatre `contains_xy` par segment, 4,4 s au lieu de 1 s pour 90 lettres). `length` : la longueur
    rendue (mm). `memo` : {cote : surface creusée}, commun aux passes (une cote contrôlée
    par deux passes : calculée une fois). `others` : `strategies.other_views`."""

    def __init__(self, prev, setup, z: float, rt: float, tan_h: float, tol: float, memo: dict | None = None,
                 **others):
        import shapely
        from . import linkprev
        self.covers = []                                 # ce qui est creusé à chaque hauteur, moins le disque du cône
        # (bornée : une tolérance proche de la demi-pointe ne réduit pas le disque contrôlé à un point)
        margin = min(max(tol, BARE_MARGIN * rt), rt / 2)
        memo = {} if memo is None else memo
        for k in range(BARE_HEIGHTS):
            h = -z * k / BARE_HEIGHTS
            at = z + h + 1e-6
            if at not in memo:
                memo[at] = linkprev.cleared(prev, setup, at, tol, **others)
            done = memo[at]
            core = None if done is None or done.is_empty else done.buffer(-(rt + h * tan_h - margin))
            if core is None or core.is_empty:
                self.covers = None                       # rien de creusé assez large à cette hauteur : tout l'anneau
                break
            shapely.prepare(core)
            self.covers.append(core)
        self.length = 0.0
        self._memo: dict = {}                            # id(chemin) → (chemin, points par segment, faits)

    def prepare(self, paths) -> None:
        """Les points de contrôle (au milieu de chaque pas d'au plus `BARE_STEP`) de tous les chemins, jugés par paquets de
        `BARE_ROWS`, un long segment à cheval sur plusieurs s'il le faut ; gardés pour les seuls chemins faits en partie."""
        import numpy as np
        import shapely
        from ..core import progress
        paths = [p for p in paths if len(p) >= 2]
        if self.covers is None or not paths:
            return
        A = np.array([a[:2] for p in paths for a in p[:-1]], dtype=float)
        B = np.array([b[:2] for p in paths for b in p[1:]], dtype=float)
        n = np.maximum(1, np.ceil(np.hypot(B[:, 0] - A[:, 0], B[:, 1] - A[:, 1]) / BARE_STEP)).astype(np.int64)
        ends = np.cumsum(n)
        first, total = ends - n, int(ends[-1])

        def judge(c0: int, c1: int):
            """Les points c0 à c1 − 1 : faits ou non."""
            s0, s1 = np.searchsorted(ends, (c0, c1 - 1), side='right').tolist()
            here = np.arange(s0, s1 + 1)                 # ses segments, et combien de leurs points
            seg = np.repeat(here, np.minimum(ends[here], c1) - np.maximum(first[here], c0))
            t = (np.arange(c0, c1) - first[seg] + 0.5) / n[seg]
            xs = A[seg, 0] + (B[seg, 0] - A[seg, 0]) * t
            ys = A[seg, 1] + (B[seg, 1] - A[seg, 1]) * t
            ok = np.ones(len(xs), dtype=bool)
            for core in self.covers:                     # (chaque hauteur sur les points encore jugés faits)
                idx = np.flatnonzero(ok)
                if not len(idx):
                    break
                ok[idx] = shapely.contains_xy(core, xs[idx], ys[idx])
            return ok
        # par chemin : ses points, combien sont faits (tous : rien à rendre ; aucun : tout le chemin, sans détail)
        last = np.cumsum([len(p) - 1 for p in paths])
        stop = ends[last - 1].tolist()
        i, parts = 0, []                                 # le chemin en cours, ses points déjà jugés
        for c0 in range(0, total, BARE_ROWS):
            if c0:
                progress.check()
            c1 = min(total, c0 + BARE_ROWS)
            ok, at = judge(c0, c1), c0
            while i < len(paths) and stop[i] <= c1:
                parts.append(ok[at - c0:stop[i] - c0])
                at, p = stop[i], paths[i]
                count = sum(int(np.count_nonzero(x)) for x in parts)
                what = 'fait' if count == sum(map(len, parts)) else 'nu' if not count else ''
                k = int(last[i])
                self._memo[id(p)] = (p, [], None, what) if what else \
                    (p, n[k - len(p) + 1:k].tolist(), np.concatenate(parts), '')
                i, parts = i + 1, []
            if at < c1:
                parts.append(ok[at - c0:].copy())

    def __call__(self, path: list) -> list:
        import numpy as np
        if len(path) < 2:
            return []
        memo = None if self.covers is None else self._memo.get(id(path))
        if self.covers is not None and (memo is None or memo[0] is not path):
            self.prepare([path])
            memo = self._memo[id(path)]
        if memo is not None and memo[3] == 'fait':
            return []
        if memo is None or memo[3] == 'nu':
            self.length += sum(math.dist(a[:2], b[:2]) for a, b in zip(path, path[1:]))
            return [list(path)]
        _p, ns, ok, _c = memo
        out, cur, j = [], None, 0
        for (a, b), n in zip(zip(path, path[1:]), ns):
            f = ok[j:j + n]
            j += n
            if f.all():
                cur = None
                continue
            if not f.any():                              # tout le segment à faire
                if cur is None:
                    cur = [a]
                    out.append(cur)
                cur.append(b)
                self.length += math.dist(a[:2], b[:2])
                continue
            d = np.diff(np.concatenate(([0], (~f).astype(np.int8), [0])))
            ends = np.flatnonzero(d == -1).tolist()
            for k, e in zip(np.flatnonzero(d == 1).tolist(), ends):
                p = a if k == 0 else tuple(a[c] + (b[c] - a[c]) * k / n for c in range(3))
                q = b if e == n else tuple(a[c] + (b[c] - a[c]) * e / n for c in range(3))
                if k == 0 and cur is not None:           # (suite du segment d'avant)
                    cur.append(q)
                else:
                    cur = [p, q]
                    out.append(cur)
                self.length += math.dist(p[:2], q[:2])
            if ends[-1] < n:
                cur = None
        return out


def _excursions(g: _Graph, cycle: list, m, bare=None) -> list:
    """« Finition 3D uniquement » (relevé dans TE13) : le tour sans l'anneau, chaque sortie de l'anneau à part (un tiré d'angle, une
    branche étroite), du pied à son retour au pied, en suivant l'anneau depuis le premier sommet du contour.
    `bare` (`_Bare`, liée au parcours précédent) : les morceaux de l'anneau que les outils d'avant n'ont pas creusés en
    sont aussi, raccordés aux sorties qui les touchent."""
    if bare is not None:
        return _excursions_bare(g, cycle, m, bare)
    rings = [i for i, h in enumerate(cycle) if g.he[h][4] == 'anneau']
    if not rings:
        return [g.flat(cycle)]
    i0 = rings[0]
    if m is not None:
        i0 = min(rings, key=lambda i: math.dist(g.he[cycle[i]][2][0][:2], m[:2]))
    turn = cycle[i0:] + cycle[:i0]
    # le premier sommet : sa sortie, juste avant l'anneau qui en part, doit venir en premier
    k = len(turn)
    while k > 0 and g.he[turn[k - 1]][4] != 'anneau':
        k -= 1
    turn = turn[k:] + turn[:k]
    out, run = [], []
    for h in turn:
        if g.he[h][4] == 'anneau':
            if run:
                out.append(g.flat(run))
                run = []
        else:
            run.append(h)
    if run:
        out.append(g.flat(run))
    return out


def _excursions_bare(g: _Graph, cycle: list, m, bare) -> list:
    """`_excursions` avec les morceaux de l'anneau que `bare` rend : même départ, mêmes sorties ; un chemin continu
    tant que l'outil reste sur ce qui est à faire (un contour entier : un seul tour)."""
    rings = [i for i, h in enumerate(cycle) if g.he[h][4] == 'anneau']
    if not rings:
        return [g.flat(cycle)]
    i0 = rings[0]
    if m is not None:
        i0 = min(rings, key=lambda i: math.dist(g.he[cycle[i]][2][0][:2], m[:2]))
    turn = cycle[i0:] + cycle[:i0]
    k = len(turn)
    while k > 0 and g.he[turn[k - 1]][4] != 'anneau':
        k -= 1
    turn = turn[k:] + turn[:k]
    out, run = [], []

    def close():
        if len(run) >= 2:
            out.append(list(run))
        run.clear()
    for h in turn:
        path = g.he[h][2]
        if g.he[h][4] != 'anneau':
            if run and math.dist(run[-1], path[0]) > 1e-9:
                close()
            run.extend(path[1:] if run else path)
            continue
        for pts in bare(path):
            if not run or math.dist(run[-1], pts[0]) > 1e-9:
                close()
                run.append(pts[0])
            run.extend(pts[1:])
        if run and math.dist(run[-1], path[-1]) > 1e-9:
            close()
    close()
    if len(out) > 1 and math.dist(out[-1][-1], out[0][0]) <= 1e-9:
        out[0] = out.pop() + out[0][1:]                  # le dernier morceau rejoint le premier : un seul chemin
    return out


def _pull_corners(reg, max_angle: float) -> list:
    """Angles saillants de la forme plus fermés que `max_angle` : [(bord de la forme, sommet, bissectrice, sinus du demi-angle)]. Ne dépend
    pas de la passe : calculé une fois par Finition (sur un gros dessin, 11 767 formes reprises à chaque passe)."""
    out = []
    if max_angle <= 0:
        return out
    for poly in getattr(reg, 'geoms', [reg]):
        if poly.geom_type != 'Polygon' or poly.is_empty:
            continue
        edge = None
        for v, b, ang in S.corner_pulls(poly, False, max_angle):
            s = math.sin(ang / 2)
            if s > 1e-6:
                edge = poly.boundary if edge is None else edge
                out.append((edge, v, b, s))
    return out


def _pull_reaches(corners: list, d: float) -> list:
    """Pour chaque angle : jusqu'où sa bissectrice reste à égale distance des deux côtés, jusqu'à la distance d du bord. Rend la distance au
    bord du point atteint : d si l'outil a la place, moins dans une partie étroite. Huit points le long de la bissectrice (une autre paroi
    peut barrer le chemin avant le bout), puis 14 dichotomies, pour tous les angles à la fois : les mêmes points et les mêmes distances
    qu'angle par angle, sans un objet Python par point (720 000 sur un gros dessin)."""
    import numpy as np
    import shapely
    n = len(corners)
    if not n:
        return []
    edges = np.empty(n, dtype=object)
    edges[:] = [c[0] for c in corners]
    vx = np.array([c[1][0] for c in corners], dtype=float)
    vy = np.array([c[1][1] for c in corners], dtype=float)
    bx = np.array([c[2][0] for c in corners], dtype=float)
    by = np.array([c[2][1] for c in corners], dtype=float)
    s = np.array([c[3] for c in corners], dtype=float)
    t1 = d / s

    def ok(idx, t, eps):
        return np.abs(shapely.distance(edges[idx], shapely.points(vx[idx] + bx[idx] * t, vy[idx] + by[idx] * t)) - t * s[idx]) <= eps
    first = np.full(n, 9)                                 # premier des huit points où l'égale distance cesse ; 9 : aucun
    for k in range(1, 9):
        live = np.nonzero(first == 9)[0]
        if not len(live):
            break
        bad = ~ok(live, t1[live] * k / 8, 1e-4)
        first[live[bad]] = k
    out = [d] * n
    sel = np.nonzero(first < 9)[0]
    if len(sel):
        kf = first[sel]
        lo = np.where(kf > 1, t1[sel] * (kf - 1) / 8, 0.0)
        hi = t1[sel] * kf / 8
        for _ in range(14):
            m = (lo + hi) / 2
            good = ok(sel, m, 1e-5)
            lo = np.where(good, m, lo)
            hi = np.where(good, hi, m)
        for i, r in zip(sel.tolist(), (lo * s[sel]).tolist()):
            out[i] = r
    return out


def _pulls(reg, d: float, max_angle: float, corners=None) -> list:
    """Angles saillants de la forme plus fermés que `max_angle` : [(sommet, bissectrice, sinus du demi-angle, distance atteinte)].
    `corners` : ceux de `_pull_corners(reg, max_angle)`, déjà calculés."""
    corners = _pull_corners(reg, max_angle) if corners is None else corners
    return [(v, b, s, r) for (_e, v, b, s), r in zip(corners, _pull_reaches(corners, d))]


#: écart (mm) entre les points contrôlés le long d'un tiré d'angle, et ce que le cône peut y entamer
PULL_STEP = 0.1
PULL_TOL = 0.01


def _limit_pulls(pulls: list, walls) -> list:
    """Les tirés d'angle, arrêtés avant la première paroi que le cône toucherait. `_pull_reach` essaie huit points : sur un tiré de 7,6 mm d'un dessin réel,
    une paroi passait entre deux, et le cône y entrait de 0,2 mm. Ici, tous les 0,1 mm, tous les tirés à la fois."""
    import numpy as np
    if not pulls or walls is None:
        return pulls
    v = np.array([p[0][:2] for p in pulls], dtype=float)
    b = np.array([p[1][:2] for p in pulls], dtype=float)
    s = np.array([p[2] for p in pulls], dtype=float)
    ts = np.array([p[3] for p in pulls], dtype=float) / s
    n = np.clip((ts / PULL_STEP).astype(int) + 1, 1, 400)
    who = np.repeat(np.arange(len(pulls)), n)
    ends = np.cumsum(n)
    k = np.arange(ends[-1]) - np.repeat(ends - n, n) + 1
    t = ts[who] * k / n[who]
    xy = v[who] + b[who] * t[:, None]
    bad = _wall_distances(walls, xy) < t * s[who] - PULL_TOL
    if not bad.any():
        return pulls
    out = list(pulls)
    for i in np.unique(who[bad]).tolist():
        first = float(t[bad & (who == i)].min())
        v0, b0, s0, _r = pulls[i]
        out[i] = (v0, b0, s0, max(0.0, first - float(ts[i] / n[i])) * s0)
    return out


def _level_graph(reg, z: float, rt: float, tan_h: float, op, step: float, qs: int, wall_right: bool, walls=None, corners=None,
                 snap: float | None = None) -> tuple:
    """Le graphe d'une passe à la cote z, et l'ensemble des sommets de tiré d'angle (avec ceux dont le pied n'est pas sur l'anneau).
    `corners` : les angles de `_pull_corners`, communs à toutes les passes. `snap` (une petite forme, `_small_forms`) : les bouts raccordés
    à cette distance, aucune petite branche enlevée ; None : trois pas, et les branches de moins de quatre pas enlevées."""
    import numpy as np
    import shapely
    from shapely.geometry import LineString
    depth = -z
    d = rt + depth * tan_h
    ax_step = max(0.02, min(step, d / 2)) if d > 0 else 0.02
    whole = snap is not None
    snap = snap if whole else 3 * ax_step
    g = _Graph(wall_right, snap)
    base = g.base = S.erode(reg, d, qs)
    if not base.is_empty:
        for ring in S.rings_of(base, not wall_right):
            g.chain([(p[0], p[1], z) for p in ring], 'anneau')
    max_angle = float(getattr(op, 'corner_pull_angle', 135.0) or 0.0)
    walls = walls if walls is not None else _walls_index(reg)
    pulls = _limit_pulls(_pulls(reg, d, max_angle, corners), walls)
    # les axes, sans ce que les tirés d'angle font déjà : leur géométrie exacte remplace celle du Voronoï
    tubes = [LineString([v, (v[0] + b[0] * reach / s, v[1] + b[1] * reach / s)]) for v, b, s, reach in pulls if reach > 1e-6]
    fit: list = []
    chains = g.axis = _axis_chains(reg, d, rt, tan_h, depth, step, qs, pulls, walls, fit)
    g.fit = fit
    if chains and tubes:
        mids, firsts, lasts = (shapely.points([c[k][:2] for c, k in zip(chains, at)]) for at in (
            [len(c) // 2 for c in chains], [0] * len(chains), [-1] * len(chains)))
        i, j = shapely.STRtree(tubes).query(mids, predicate='dwithin', distance=snap)
        tube = np.array(tubes, dtype=object)[j]
        both = (shapely.distance(tube, firsts[i]) <= snap) & (shapely.distance(tube, lasts[i]) <= snap)
        spurs: set = set()
        for k, t in zip(i[both].tolist(), tube[both]):
            if k not in spurs and t.buffer(snap).covers(LineString([p[:2] for p in chains[k]])):
                spurs.add(k)
        chains = [c for k, c in enumerate(chains) if k not in spurs]
    eps = max(1e-3, min(0.005, ax_step / 4))
    tight = SMALL_TOL if whole else 0.01
    fast = getattr(walls, 'fast', None)

    def clear(a, b) -> bool:
        """Le cône passe de a à b sans toucher de paroi (à 0,01 mm près, 0,004 dans une petite forme)."""
        n = max(2, min(12, int(math.dist(a[:2], b[:2]) / max(ax_step / 2, 0.01)) + 1))
        got = fast.clear((a[0], a[1], a[2]), (b[0], b[1], b[2]), n, rt, tan_h, tight) if fast is not None else None
        if got is not None:
            return got
        for i in range(n + 1):
            t = i / n
            x, y, zi = a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2])
            if zi < -1e-6 and walls.query_nearest(shapely.points(x, y), return_distance=True, all_matches=False)[1][0] < rt - zi * tan_h - tight:
                return False
        return True

    for c in chains:
        c = _rdp3(c, eps)
        for end, inner in ((0, 1), (-1, -2)):             # les bouts rejoignent le nœud voisin, si le cône y passe
            at = g.near(c[end], snap)
            if at is not None and clear(g.pos[at], c[inner]):
                c[end] = g.pos[at]
        g.edge(c, 'axe')
    if not whole:
        _drop_short_leaves(g, 4 * ax_step)
    apex_z = rt / tan_h if op.ramp else 0.0
    short = set()
    for v, b, s, reach in pulls:
        if reach <= rt + 1e-3:
            continue                                      # la pointe n'y entre pas
        t = reach / s
        foot = (v[0] + b[0] * t, v[1] + b[1] * t, -min(depth, (reach - rt) / tan_h))
        top = rt / s if not op.ramp else 0.0              # sans plongée : jusqu'à la surface ; avec : jusqu'au sommet de la forme
        apex = (v[0] + b[0] * top, v[1] + b[1] * top, apex_z)
        at = g.near(foot, snap)
        if at is not None:
            hs = g.out.get(at, ())
            if reach < d - 1e-4 and hs and all(g.he[h][4] == 'axe' for h in hs) and all(clear(foot, g.he[h][2][1]) for h in hs):
                g.move(at, foot)                          # le pied du tiré d'angle est exact, l'axe approché s'y raccorde
            elif clear(apex, g.pos[at]):
                foot = g.pos[at]
        if g.edge([apex, foot], 'tire', 1e-4) and reach < d - 1e-4:
            short.add((round(apex[0], 4), round(apex[1], 4)))
    return g, short


def _drop_short_leaves(g: _Graph, limit: float) -> None:
    """Enlève les petits bouts d'axe sans issue laissés par le Voronoï."""
    dead = set()
    he = g.he
    for k in range(0, len(he), 2):                       # une demi-arête par arête (les paires)
        e = he[k]
        if e[4] != 'axe' or k in dead:
            continue
        free = len(g.out[e[0]]) == 1 or len(g.out[e[1]]) == 1
        length = sum(math.dist(a[:2], b[:2]) for a, b in zip(e[2], e[2][1:]))
        if free and length < limit:
            dead |= {k, e[3]}
    if not dead:
        return
    # seuls les nœuds d'où part une demi-arête enlevée (avant : la liste des départs de tous les nœuds de la passe
    # refaite, 1,3 s sur 40 gravures)
    for n in sorted({he[k][0] for k in dead}):
        g.out[n] = [h for h in g.out[n] if h not in dead]
        if not g.out[n]:
            del g.out[n]
    for k in dead:
        g.he[k][4] = 'dos'                                # plus jamais un départ de tour


def _owners(g: _Graph, cycles: list, tree, wall_right: bool, rt: float, tan_h: float, stock: float) -> list:
    """Le contour du dessin que longe chaque tour : on vise la paroi, du côté où elle doit être, à la distance où le cône la touche, en
    quelques points du tour ; le contour le plus visé l'emporte. Toutes les visées de la passe en une seule requête."""
    import numpy as np
    import shapely
    aims, of = [], []
    for c, cycle in enumerate(cycles):
        every = max(1, len(cycle) // 24)
        for h in cycle[::every] + [x for x in cycle if g.he[x][4] == 'axe'][:8]:
            e = g.he[h]
            if e[4] == 'tire':
                continue
            path = e[2]
            for a, b in zip(path, path[1:]):
                dx, dy = b[0] - a[0], b[1] - a[1]
                n = math.hypot(dx, dy)
                if n < 1e-9:
                    continue
                nx, ny = (dy / n, -dx / n) if wall_right else (-dy / n, dx / n)
                zm = (a[2] + b[2]) / 2
                dist = rt + max(0.0, -zm) * tan_h + stock
                aims.append(((a[0] + b[0]) / 2 + nx * dist, (a[1] + b[1]) / 2 + ny * dist))
                of.append(c)
                break
    votes: list = [{} for _c in cycles]
    if aims:
        for c, i in zip(of, tree.nearest(shapely.points(np.array(aims, dtype=float))).tolist()):
            votes[c][i] = votes[c].get(i, 0) + 1
    lone = [c for c, v in enumerate(votes) if not v]       # rien que des tirés d'angle : le contour le plus près du sommet
    out = [max(v, key=v.get) if v else -1 for v in votes]
    if lone:
        tops = np.array([g.he[cycles[c][0]][2][0][:2] for c in lone], dtype=float)
        for c, i in zip(lone, tree.nearest(shapely.points(tops)).tolist()):
            out[c] = int(i)
    return out


def _rotate(path: list, q) -> list:
    """Le même tour fermé, qui part du point le plus près de q (ajouté s'il tombe au milieu d'un segment)."""
    ring = [p[:2] for p in path]
    _d, i, c = S._closest_on_ring(ring, q)
    a, b = path[i], path[i + 1]
    n = math.dist(a[:2], b[:2])
    t = math.dist(a[:2], c) / n if n > 1e-12 else 0.0
    start = (c[0], c[1], a[2] + t * (b[2] - a[2]))
    out = [start] + path[i + 1:] + path[1:i + 1] + [start]
    clean = [out[0]]
    for p in out[1:]:
        if math.dist(p, clean[-1]) > 1e-9:
            clean.append(p)
    return clean


def _start_path(path: list, m, offset: float, short: set, em_pos) -> list:
    """Où commence le tour du contour. Avec un sommet du dessin : s'il y a un tiré d'angle ici, on part de son sommet, sinon du point
    relevé dans TE13 (après l'arrondi). Sans : au plus près de l'outil."""
    if m is None:
        return _rotate(path, em_pos[:2]) if em_pos is not None else path
    best = min(range(len(path)), key=lambda i: math.dist(path[i][:2], m[:2]))
    p = path[best]
    # le sommet d'un tiré d'angle : les deux voisins sont le même pied, plus bas
    prev, nxt = path[best - 1], path[(best + 1) % (len(path) - 1)]
    if 0 < best < len(path) - 1 and math.dist(prev[:2], nxt[:2]) < 1e-9 and p[2] > prev[2]:
        out = path[best:] + path[1:best + 1]
        if (round(p[0], 4), round(p[1], 4)) in short:
            out = out[:-1]                                # pied dans une partie étroite : TE ne remonte pas à la fin
        return out
    if best in (0, len(path) - 1) and math.dist(path[1][:2], path[-2][:2]) < 1e-9 and p[2] > path[1][2]:
        if (round(p[0], 4), round(p[1], 4)) in short:
            return path[:-1]
        return path
    ring2d = [q[:2] for q in path]
    return _rotate(path, S._start_after_corner(ring2d, m, offset))


#: petites formes sans anneau (l'intérieur d'un P, d'un R, d'un A : demande du 19/12) : une pointe de moins (mm) au fond n'y compte pas
SMALL_Z = 0.02
#: … reprises à un pas plus fin quand il y reste plus que cela au-dessus de l'axe (mm ; au plus un quart de la passe). Pour moins, l'entrée en
#: pente coûte plus que la matière : 159 tours de 13 mm pour 0,04 mm de profondeur à la pointe de 0,6 d'un dessin réel, 9 minutes
SMALL_LEFT = 0.1
#: … le pas : cette part de leur demi-largeur (au plus celui de l'opération)
SMALL_STEP = 0.2
#: … et le raccord des bouts (mm), toutes les branches gardées : l'axe médian, déjà élagué, est juste ; c'est le raccord qui le perdait
SMALL_SNAP = 0.02
#: … et ce que le cône peut y entamer d'une paroi (mm) à ces raccords
SMALL_TOL = 0.004


#: points cherchés à la fois (`_left_over`) : au plus cela de couples point-segment en mémoire, portée entière comprise
LEFT_NEAR, LEFT_FAR = 20000, 2000


def _left_over(g: _Graph, pts, rt: float, tan_h: float, z: float, rough: bool):
    """Pour chaque point (x, y, z) de `pts` (tableau) : la matière (mm) que les chemins du graphe, à la passe `z`, laissent au-dessus
    de sa cote, la pointe et les flancs du cône compris. Un majorant, juste du bon côté de `_enough` et, à moins de `SMALL_LEFT` de
    la surface, de la moitié de la cote : les chemins à côté d'abord, puis, pour les seuls points encore hauts, jusqu'où un cône
    posé au fond les baisserait assez (une profondeur automatique de 11 mm portait à 3 mm autour de chaque point : 5 Go)."""
    import numpy as np
    import shapely
    out = -pts[:, 2]
    segs = [(*a, *b) for i, e in enumerate(g.he) if e[4] != 'dos' and (e[4] == 'anneau' or i % 2 == 0) for a, b in zip(e[2], e[2][1:])]
    if not segs or not len(pts):
        return out
    P = np.array(segs, dtype=float)
    tree = shapely.STRtree(shapely.linestrings(P[:, (0, 1, 3, 4)].reshape(-1, 2, 2)))
    at = shapely.points(pts[:, :2])
    enough = _enough(z, rough)
    half = np.where(pts[:, 2] >= -SMALL_LEFT, -pts[:, 2] / 2, enough)        # (celui des parties à peine plus larges que la pointe)

    def lower(idx, reach) -> None:
        i, j = tree.query(at[idx], predicate='dwithin', distance=reach)
        i = idx[i]
        a, ab, q = P[j, :3], P[j, 3:] - P[j, :3], pts[i]
        n2 = (ab[:, :2] ** 2).sum(axis=1)
        t = np.clip(((q[:, :2] - a[:, :2]) * ab[:, :2]).sum(axis=1) / np.where(n2 > 1e-18, n2, 1.0), 0.0, 1.0)
        c = a + ab * t[:, None]
        far = np.hypot(q[:, 0] - c[:, 0], q[:, 1] - c[:, 1])
        np.minimum.at(out, i, c[:, 2] + np.maximum(0.0, far - rt) / tan_h - q[:, 2])
    near = 2 * rt + 0.05
    for k in range(0, len(pts), LEFT_NEAR):
        idx = np.arange(k, min(k + LEFT_NEAR, len(pts)))
        lower(idx, near)
    reach = rt + np.maximum(0.0, np.maximum(enough, half) + pts[:, 2] - z) * tan_h + 1e-6
    high = np.flatnonzero((out > np.minimum(enough, half)) & (reach > near))
    for k in range(0, len(high), LEFT_FAR):
        lower(high[k:k + LEFT_FAR], reach[high[k:k + LEFT_FAR]])
    return out


def _enough(z: float, rough: bool) -> float:
    """Ce que la passe à la cote `z` peut laisser au-dessus de l'axe (mm). `rough` : une ébauche que sa passe de finition suit au même
    outil, et qui fera les petites poches ; un quart de la passe seulement."""
    return -z / 4 if rough else min(SMALL_LEFT, -z / 4)


def _starved(left, z: float, rough: bool):
    """Où la passe à la cote `z` laisse trop de matière au-dessus de l'axe (`_enough`)."""
    return left > _enough(z, rough)


class _Pockets:
    """Ce que la pointe peut atteindre, partie par partie : la région rentrée d'une demi-pointe (`fit` de `_axis_chains`, une par forme de
    `forms`). Une poche ouverte par un goulet plus étroit que la pointe (l'intérieur d'un e, d'un c presque fermé) y est à part de la forme
    qui l'entoure, et deux formes qui se touchent par un sommet aussi. Commun aux passes."""

    def __init__(self, forms, fit, gap: float, rt: float, rough: bool):
        import numpy as np
        import shapely
        parts, of = shapely.get_parts(np.asarray(fit, dtype=object), return_index=True)
        ok = (shapely.get_type_id(parts) == 3) & ~shapely.is_empty(parts)
        self.forms, self.parts, self.of, self.gap, self.rt = forms, parts[ok], of[ok], gap, rt
        self.rough = rough
        self.count = np.bincount(self.of, minlength=len(forms))
        self.tree = shapely.STRtree(self.parts)
        self.shallow: set = set()                         # à la dernière passe : à peine plus larges que la pointe (`_small_forms`)
        self.again: set = set()                           # reprises à une passe quelconque (`_small_graph`)
        self.discs: dict = {}
        self.shapes: dict = {}

    def disc(self, ids: list) -> None:
        """`discs` : {partie : (centre, rayon)} du plus grand cercle inscrit de la forme autour d'elle, pour les parties `ids`."""
        import shapely
        todo = [i for i in ids if i not in self.discs]
        if todo:
            parts = self.parts[todo]
            lines = _shared(lambda q: shapely.maximum_inscribed_circle(parts[q[0]:q[1]], tolerance=0.002), parts, 500)
            for i, line in zip(todo, [line for some in lines for line in some]):
                c = shapely.get_coordinates(line)
                self.discs[i] = ((float(c[0, 0]), float(c[0, 1])), float(math.dist(c[0], c[-1])) + self.gap)

    def core(self, i: int, z: float, tan_h: float) -> tuple:
        """Le centre de la partie `i` (`disc` fait), à la cote où le cône y descend à cette passe."""
        (x, y), r = self.discs[i]
        return x, y, max(z, -(r - self.rt) / tan_h)

    def shape(self, i: int):
        """La forme à graver pour la partie `i` : la sienne entière ; s'il y a d'autres parties dans cette forme, sans ce que la pointe
        ouvre depuis elles (coupée aux goulets)."""
        import shapely
        if self.count[self.of[i]] == 1:
            return self.forms[self.of[i]]
        if i not in self.shapes:
            me = self.parts[i]
            x0, y0, x1, y1 = me.bounds
            m = 10 * self.gap + 0.5                       # (les pointes des angles aigus comprises)
            near = shapely.box(x0 - m, y0 - m, x1 + m, y1 + m)
            near_me = [int(k) for k in self.tree.query(near, predicate='intersects') if k != i and self.of[k] == self.of[i]]
            local = _overlay('intersection', self.forms[self.of[i]], near)
            if near_me:
                others = shapely.union_all(shapely.buffer(self.parts[near_me], self.gap))
                local = _overlay('difference', local, _overlay('difference', others, me.buffer(self.gap)))
            bits = [q for q in shapely.get_parts(local) if q.geom_type == 'Polygon' and q.intersects(me)]
            self.shapes[i] = max(bits, key=lambda q: q.area) if bits else me.buffer(self.gap)
        return self.shapes[i]


    def behind_necks(self) -> list:
        """Les bouts de forme où la pointe n'entre pas, derrière un passage trop étroit : ce qu'elle ne touche pas en parcourant les parties,
        là où la place est la plus large loin de ce qu'elle touche (dans un angle, c'est contre)."""
        import numpy as np
        import shapely
        own = np.unique(self.of)
        if not len(own):
            return []
        near = shapely.buffer(self.parts, self.gap, quad_segs=16)
        reach = np.array([near[self.of == k][0] if self.count[k] == 1 else shapely.union_all(near[self.of == k]) for k in own.tolist()],
                         dtype=object)
        rest = shapely.buffer(_differences(self.forms[own], reach), -SPLINTER / 2)
        bits, of = shapely.get_parts(rest, return_index=True)
        ok = (shapely.get_type_id(bits) == 3) & ~shapely.is_empty(bits)
        bits, of = bits[ok], of[ok]
        if not len(bits):
            return []
        c = shapely.get_coordinates(shapely.maximum_inscribed_circle(bits, tolerance=0.002)).reshape(-1, 2, 2)
        wide = np.hypot(*(c[:, 0] - c[:, 1]).T) + SPLINTER / 2
        far = shapely.distance(shapely.points(c[:, 0]), reach[of]) > wide + SPLINTER / 2
        return list(shapely.buffer(bits[far], SPLINTER / 2))


def _differences(a, b):
    """a[i] − b[i] ; une paire que la bibliothèque refuse : à la précision de `_overlay`."""
    import numpy as np
    import shapely

    def some(q):
        i, j = q
        try:
            return shapely.difference(a[i:j], b[i:j])
        except shapely.errors.GEOSException:
            return np.array([_overlay('difference', x, y) for x, y in zip(a[i:j], b[i:j])], dtype=object)
    return np.concatenate(_shared(some, a, 1000)) if len(a) else np.array([], dtype=object)


def _inside(polys, points) -> tuple:
    """(rangs des polygones, rangs des points) : les points dans chaque polygone. Les points dans l'index et non les polygones : c'est
    l'objet cherché que shapely prépare (une pièce étroite de 4 m : 22 s de moins)."""
    import shapely
    i, j = shapely.STRtree(points).query(polys, predicate='intersects')
    return i, j


def _small_forms(g: _Graph, pockets: _Pockets, z: float, tan_h: float) -> tuple:
    """Les parties (`_Pockets`) trop étroites partout pour l'anneau où la passe n'est pas descendue aussi bas que la pointe le peut, et
    l'ensemble de celles sans anneau. Le pas de l'axe, le raccord de ses bouts et le seuil de ses petites branches viennent de l'opération
    (0,1 mm d'office : bouts raccordés à 0,3 mm, branches de moins de 0,4 mm enlevées) : dans une poche d'un demi-millimètre, plus rien
    n'en restait et l'outil ne la gravait pas. Contrôlé : tout l'axe ; sans axe (un rond), le centre du cercle inscrit."""
    import numpy as np
    import shapely
    none = np.ones(len(pockets.parts), dtype=bool)
    if g.base is not None and not g.base.is_empty:
        none[_inside(pockets.parts, shapely.point_on_surface(shapely.get_parts(g.base)))[0]] = False
    if not none.any():
        return [], set()
    pts, of = np.zeros((0, 3)), np.zeros(0, dtype=int)
    axis = np.array([p for c in g.axis for p in c if p[2] < -SMALL_Z], dtype=float)
    if len(axis):
        alone = np.flatnonzero(none)
        k, at = _inside(pockets.parts[alone], shapely.points(axis[:, :2]))
        pts, of = axis[at], alone[k]
    bare = none.copy()
    bare[of] = False
    lone = np.flatnonzero(bare).tolist()
    pockets.disc(lone)
    lone = [i for i in lone if pockets.discs[i][1] > pockets.rt + SMALL_Z * tan_h]
    if lone:
        pts = np.concatenate([pts, np.array([pockets.core(i, z, tan_h) for i in lone], dtype=float)])
        of = np.concatenate([of, np.array(lone, dtype=int)])
    if not len(pts):
        return [], set()
    left = _left_over(g, pts, pockets.rt, tan_h, z, pockets.rough)
    bad = np.unique(of[_starved(left, z, pockets.rough)]).tolist()
    low = np.zeros(len(pockets.parts))
    np.minimum.at(low, of, pts[:, 2])
    n = len(low)                                         # la plupart de ses points laissés plus qu'à moitié
    spare = 2 * np.bincount(of[2 * left > -pts[:, 2]], minlength=n) > np.bincount(of, minlength=n)
    pockets.shallow = set(np.flatnonzero(spare & (low >= -SMALL_LEFT)).tolist()) - set(bad)       # la pointe n'y ferait qu'effleurer
    return bad, set(np.flatnonzero(none).tolist()) if bad else set()


def _redone(g: _Graph, cycles: list, pockets: _Pockets, bad: list, alone: set) -> tuple:
    """(Les tours à garder, les parties à refaire). Deux formes qui se touchent par un sommet partagent un tour : un tour qui passe par une
    partie à refaire est retiré, et toutes les parties qu'il traverse sont refaites, de proche en proche. Un tour qui contient l'anneau, ou
    passe par une partie qui en a un, est gardé."""
    import shapely
    lows, of = [], []
    for c, cycle in enumerate(cycles):
        if any(g.he[h][4] == 'anneau' for h in cycle):
            continue
        for h in cycle:                                   # le point le plus bas d'un chemin est dans sa partie (le pied d'un tiré d'angle)
            lows.append(min(g.he[h][2], key=lambda p: p[2])[:2])
            of.append(c)
    through: dict = {}
    if lows:
        for c, i in zip(of, pockets.tree.nearest(shapely.points(lows)).tolist()):
            through.setdefault(c, set()).add(i)
    by_part: dict = {}
    for c, parts in through.items():
        if parts <= alone:
            for i in parts:
                by_part.setdefault(i, []).append(c)
    again, gone, todo = set(bad), set(), list(bad)
    while todo:
        for c in by_part.get(todo.pop(), ()):
            if c not in gone:
                gone.add(c)
                todo += through[c] - again
                again |= through[c]
    return [c for k, c in enumerate(cycles) if k not in gone], sorted(again)


def _small_graph(pockets: _Pockets, i: int, z: float, tan_h: float, op, step: float, qs: int, wall_right: bool, walls) -> tuple:
    """La partie `i` à un pas à sa taille : (son graphe, ses sommets de tiré d'angle, le point où descendre en plus s'il n'a pas d'axe — un
    rond : le cône y creuse tout en son centre —, ou None, la forme du dessin)."""
    import numpy as np
    rt = pockets.rt
    pockets.disc([i])
    form, core, r = pockets.shape(i), pockets.core(i, z, tan_h), pockets.discs[i][1]
    corners = _pull_corners(form, float(getattr(op, 'corner_pull_angle', 135.0) or 0.0))
    if corners and pockets.count[pockets.of[i]] > 1:      # les angles du dessin, pas ceux de la coupe au goulet
        real = _wall_distances(walls, np.array([c[1][:2] for c in corners], dtype=float)) < 1e-6
        corners = [c for c, ok in zip(corners, real.tolist()) if ok]
    g, short = _level_graph(form, z, rt, tan_h, op, min(step, r * SMALL_STEP), qs, wall_right, walls, corners, snap=SMALL_SNAP)
    c = np.array([core], dtype=float)
    dot = bool(_starved(_left_over(g, c, rt, tan_h, z, pockets.rough), z, pockets.rough)[0])
    return g, short, core if dot else None, pockets.forms[pockets.of[i]]


def _small_tours(g: _Graph, pockets: _Pockets, z: float, tan_h: float, args: tuple) -> tuple:
    """(les tours de la passe à garder, [`_small_graph`] des parties reprises à la place des autres). Une partie que la bibliothèque
    refuse garde ses tours, comme celles qui en partagent un avec elle."""
    import shapely
    cycles = g.faces()
    small, alone = _small_forms(g, pockets, z, tan_h)
    made: dict = {}
    while small:                                          # reprises plus finement : sans ce que la passe y a laissé
        kept, again = _redone(g, cycles, pockets, small, alone)
        try:
            for i in again:
                if i not in made:
                    made[i] = _small_graph(pockets, i, z, tan_h, *args)
        except shapely.errors.GEOSException:
            small, alone = [k for k in small if k != i], alone - {i}
            continue
        pockets.again |= set(again)
        return kept, [made[i] for i in again]
    return cycles, []


#: un contour est la paroi d'un tour là où il n'en est pas plus loin, à cela près (rapport, puis mm), que le bord de la forme
NEAR_WALL, CONTACT = 1.05, 0.01


class _Never:
    """Les contours jamais gravés (le cadre ignoré) : ce qu'une poche reprise leur donnait passe au plus proche des autres — refaite au
    plus près, elle peut se trouver du côté du cadre, et son tour se perdait. Une forme sans îlot n'a souvent que le cadre : rien ; mais un
    motif collé au cadre la borde aussi, et son tour unique les longe tous les deux : il va au contour qu'il longe le plus."""

    def __init__(self, never, closed: list, stock: float):
        self.never, self.closed, self.stock = set(never), closed, stock
        self.rest = [k for k in range(len(closed)) if k not in self.never]
        self.tree = None

    def owner(self, who: int, path: list, form) -> int:
        if who not in self.never or not self.rest:
            return who
        import numpy as np
        import shapely
        if self.tree is None:
            self.tree = shapely.STRtree([shapely.LineString([p[:2] for p in self.closed[k]]) for k in self.rest])
        if form.interiors:
            return self.rest[int(self.tree.nearest(shapely.Point(min(path, key=lambda p: p[2])[:2])))]
        pts = shapely.points(np.array([p[:2] for p in path], dtype=float))
        near = self.tree.nearest(pts)                    # (le bord de la forme est rentré de la surépaisseur, pas les contours)
        walls = NEAR_WALL * shapely.distance(form.exterior, pts) + self.stock + CONTACT
        along = near[shapely.distance(self.tree.geometries[near], pts) <= walls]
        return self.rest[int(np.bincount(along).argmax())] if len(along) else who


#: une poche moins large (mm) est un éclat du dessin, pas une poche oubliée (`_skipped`)
SPLINTER = 0.02


def _skipped(doc, setup, op, tp, exact, pockets: _Pockets, frames: list) -> None:
    """Les poches que la pointe laisse pleines, sautées sans un mot avant (demande du 19/12) : gardées dans `tp.skipped_pockets` et dites dans
    un avis. 'trop petite' : une forme de `exact` (la région, sans la surépaisseur) où la pointe n'entre nulle part, ou à peine (`shallow`) ; la
    forme d'un cadre laissé de côté (`frames`) n'en est pas une. 'goulet' : un bout de
    forme derrière un passage plus étroit que la pointe, où elle n'entre pas non plus (pas les angles, qu'elle arrondit). Si une opération
    d'après les reprend (liée, gamme…) : gardées sans avis, l'affichage sait qui les grave. La passe de finition dira les siennes."""
    import numpy as np
    import shapely
    if float(op.stock or 0.0) > 0 and getattr(op, 'vcarve_finish', False):
        return
    forms = shapely.get_parts(exact)
    forms = forms[(shapely.get_type_id(forms) == 3) & ~shapely.is_empty(forms)]
    out = np.ones(len(forms), dtype=bool)
    deep = [k for k in range(len(pockets.parts)) if k not in pockets.shallow or k in pockets.again]
    if deep:
        out[_inside(forms, shapely.point_on_surface(pockets.parts[deep]))[0]] = False
    out &= 2 * shapely.area(forms) > SPLINTER * shapely.length(forms)
    small = [q for q in forms[out] if not any(abs(shapely.Polygon(q.exterior).symmetric_difference(f).area) < 0.01 * f.area for f in frames)]
    necks = pockets.behind_necks()
    for q, why in [(q, 'trop petite') for q in small] + [(q, 'goulet') for q in necks]:
        rings = [[[round(x, 4), round(y, 4)] for x, y in r.coords] for r in (q.exterior, *q.interiors)]
        tp.skipped_pockets.append({'pts': rings[0], 'trous': rings[1:], 'area': round(float(q.area), 5),
                                   'reason': why, 'left': 1.0 if why == 'trop petite' else None})
    say_skipped(doc, setup, op, tp)


#: ce qui reconnaît l'avis de `say_skipped` parmi ceux d'un parcours
SKIPPED_MARK = 'poche(s) pas gravée(s)'


def say_skipped(doc, setup, op, tp) -> None:
    """L'avis des poches que la pointe laisse pleines (`tp.skipped_pockets`), un seul, et seulement si aucune opération d'après ne les
    reprend ; refait pour un parcours repris de la mémoire : la suite a pu changer depuis."""
    import shapely
    tp.warnings = [w for w in tp.warnings if SKIPPED_MARK not in w]
    if not tp.skipped_pockets or S.picked_up_later(doc, setup, op):
        return
    floor = S.LOOP_AREA_MIN if S.loop_controlled(op) else math.inf      # en relief, le contrôle des boucles dit déjà les autres
    small = [d for d in tp.skipped_pockets if d['reason'] == 'trop petite' and d['area'] <= floor]
    necks = [d for d in tp.skipped_pockets if d['reason'] == 'goulet']
    said = [f'{len(small)} trop petite(s) pour elle'] if small else []
    said += [f'{len(necks)} derrière un passage trop étroit'] if necks else []
    if said:
        at = [f'X {c.x:.2f} Y {c.y:.2f}' for c in (shapely.point_on_surface(shapely.Polygon(d['pts'], d['trous'])) for d in (small + necks)[:3])]
        tip = getattr(setup.tool(op.tool_id), 'tip', 0.0)
        tp.warnings.append(f'gravure 2,5D : {len(small) + len(necks)} {SKIPPED_MARK}, la pointe de {tip:g} mm n\'y entre pas '
                           f'({", ".join(said)} ; {" ; ".join(at)}{" ; …" if len(small) + len(necks) > 3 else ""}) — un outil plus fin')


#: un chemin plus court (mm) est un point : des centaines d'allers-retours sur quelques microns ne seraient pas une pente
FLAT_PATH = 0.02


def _v_entry(em, path: list, descent: float, angle: float) -> None:
    """Plongée angulaire (TE13) : on avance sur le chemin, moitié de la longueur que demande la descente à cet angle, et on revient au
    départ. La descente s'ajoute à la cote du chemin, tirés d'angle compris. Si le chemin est trop court : autant d'allers-retours qu'il faut."""
    tan_a = math.tan(math.radians(angle))
    total_len = sum(math.dist(a[:2], b[:2]) for a, b in zip(path, path[1:]))
    if tan_a <= 1e-6 or total_len < FLAT_PATH:
        return                                            # un point : pas de place pour une pente, l'outil y descend droit
    half = descent / tan_a / 2
    trips = max(1, math.ceil(half / total_len - 1e-9))
    for k in range(trips):
        d_i = descent / trips
        base = descent - (k + 1) * d_i
        length = d_i / tan_a
        h = length / 2
        out = [(path[0], 0.0)]
        s = 0.0
        for a, b in zip(path, path[1:]):
            n = math.dist(a[:2], b[:2])
            if n <= 1e-12:
                continue
            if s + n >= h - 1e-9:
                t = (h - s) / n
                out.append(((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2])), h))
                break
            s += n
            out.append((b, s))
        for p, si in out[1:]:
            em.feed(p[0], p[1], p[2] + base + d_i * (1 - si / length))
        for p, si in out[-2::-1]:
            em.feed(p[0], p[1], p[2] + base + d_i * si / length)


#: descente droite dans la matière : au plus cela (mm) d'un coup, si l'opération n'a pas de « Passe en Z de la gravure »
PECK = 0.25
#: … d'une pointe de `FINE_TIP` (mm) ou moins, la plus fragile : au plus cela, même pour une « Passe en Z » plus grande (19/12)
PECK_FINE, FINE_TIP = 0.1, 0.1
#: … et de combien (mm) l'outil se dégage entre deux paliers
PECK_LIFT = 0.1
#: allers-retours d'une plongée angulaire, au plus : un chemin trop court pour eux (une poche presque ronde) prend les paliers droits
V_TRIPS = 8


def _round(path: list, descent: float, angle: float) -> bool:
    """Le chemin est trop court pour une plongée angulaire de `descent` : un point, ou plus de `V_TRIPS` allers-retours."""
    tan_a = math.tan(math.radians(angle))
    if tan_a <= 1e-6 or descent <= 0:
        return False
    n = sum(math.dist(a[:2], b[:2]) for a, b in zip(path, path[1:]))
    return n < FLAT_PATH or descent / tan_a / 2 > V_TRIPS * n + 1e-9


def _from_lowest(path: list) -> list:
    """Le même chemin, pris en son point le plus bas : fermé, il en fait le tour ; ouvert, il va au départ puis le suit tout entier."""
    k = min(range(len(path)), key=lambda i: path[i][2])
    if math.dist(path[0], path[-1]) < 1e-9:
        return path[k:] + path[1:k + 1]
    return path[k::-1] + path[1:]


def _peck(em, top: float, z: float, step: float) -> None:
    """Descente droite de `top` à `z`, à l'avance de plongée, par paliers d'au plus `step`, l'outil dégagé de `PECK_LIFT` entre deux."""
    x, y, _z = em.pos
    n = max(1, math.ceil((top - z) / step - 1e-6))
    for k in range(1, n + 1):
        em.plunge(top + (z - top) * k / n)
        if k < n:
            em.feed(x, y, em.pos[2] + PECK_LIFT)


def _emit(em, path: list, z_prev: float, z: float, ramp: bool, angle: float, step: float = PECK, pecked: dict | None = None) -> None:
    """`pecked` : {point : cote} des descentes par paliers déjà faites. Ailleurs, elles partent de la surface : la passe d'avant, un
    anneau autour, a pu laisser le milieu plein."""
    descent = max(0.0, z_prev - z) if ramp else 0.0
    dot = len(path) == 2 and path[0] == path[1]
    if dot or _round(path, descent, angle):              # pas la place d'une pente : droit, par paliers
        path, descent = _from_lowest(path), 0.0
        dot = path[0][2] < 0
    x, y, z0 = path[0]
    start = z0 + descent
    if em.pos is not None and em.pos[2] < em.safe:
        em.moves.append(Move('rapid', em.pos[0], em.pos[1], em.safe))
    em.moves.append(Move('rapid', x, y, em.safe))
    high = max(start, em.clear)
    em.moves.append(Move('rapid', x, y, high))
    em.pos = (x, y, high)
    if dot:
        key = (round(x, 4), round(y, 4))
        pecked = {} if pecked is None else pecked
        _peck(em, min(0.0, max(pecked.get(key, 0.0), z0)), z0, step)
        pecked[key] = z0
    em.plunge(start)
    if descent > 0:
        _v_entry(em, path, descent, angle)
    for p in path[1:]:
        em.feed(p[0], p[1], p[2])


def finish_order(contours: list, polys: list, drawing_order: bool = False) -> tuple:
    """L'ordre relevé dans TE13 sur quatre dessins. En poche par poche et tri manuel : les formes extérieures de gauche à droite, puis les
    contours intérieurs, des plus englobés aux moins englobés, de gauche à droite. Sinon : la première forme extérieure, puis le reste de
    cette liste à l'envers. Rend aussi l'ensemble des contours extérieurs (ceux que personne n'englobe)."""
    import shapely
    depth = []
    tree = shapely.STRtree(polys)
    for i, pts in enumerate(contours):
        hits = tree.query(shapely.points(pts[0][0], pts[0][1]), predicate='intersects')
        depth.append(sum(1 for j in hits if int(j) != i and polys[int(j)].covers(polys[i])))

    def key(i):
        return (polys[i].bounds[0], polys[i].bounds[1])
    tops = sorted([i for i in range(len(contours)) if depth[i] == 0], key=key)
    inner = sorted([i for i in range(len(contours)) if depth[i] > 0], key=lambda i: (-depth[i], *key(i)))
    listed = tops + inner
    if drawing_order:
        return listed, set(tops)
    return listed[:1] + listed[1:][::-1], set(tops)


def finish_te(doc, setup, op, tool, tp, em, here, by_shape=None, lines=None, reg=None) -> None:
    """La Finition relevée dans TE13 : voir l'en-tête du module. `by_shape` (la Gamme) : `by_shape(closed, polys)` rend [(contours de la forme, fond)] :
    forme par forme et à chaque passe, `fond(rang de la passe)`, puis les contours de la forme à cette passe. `lines`, `reg` : les contours
    aplatis des formes de l'opération et leur région, quand l'appelant les a déjà."""
    import shapely
    from shapely.geometry import LineString
    from .advanced import _body
    tol = setup.tolerance
    if lines is None:
        lines = S.polylines([g for it in S.source_items(doc, op) if (g := S.item_geometry(it))], tol)
    reg = S.region_from_lines(lines, tol) if reg is None else reg
    if reg.is_empty:
        tp.warnings.append('gravure 2,5D : aucun contour fermé')
        return
    tan_h = math.tan(math.radians(tool.angle) / 2)
    rt = tool.tip / 2
    r_max = _body(tool) / 2
    depth = abs(op.depth) if op.depth > 0 else (r_max - rt) / tan_h
    d_flat = rt + depth * tan_h
    qs = S._quad_segs(max(d_flat, tol), tol)
    stock = max(0.0, float(op.stock or 0.0))
    exact = reg
    if stock > 0.0:                                       # comme TE : les arrondis restent centrés sur les sommets du dessin
        reg = S.erode(reg, stock, qs)
        if reg.is_empty:
            tp.warnings.append(f'gravure 2,5D : surépaisseur de {stock:g} mm trop grande pour ces formes')
            return
    if d_flat > r_max + 1e-9:
        tp.warnings.append(f'finition : à {depth:g} mm, le cône de l\'outil ne va pas jusqu\'en surface ({2 * r_max:g} mm de corps) ; '
                           f'le bord reste en retrait de {d_flat - r_max:.3f} mm')
    closed = [pts for pts, c in lines if c and len(pts) >= 4]
    if not closed:
        tp.warnings.append('gravure 2,5D : aucun contour fermé')
        return
    polys = [S.ring_polygon([p[:2] for p in pts], tol) for pts in closed]     # comme la région (pair-impair)
    dup = S.doubles(polys, tol)                           # un contour tracé deux fois : un seul tour (comme la région)
    if dup:
        closed = [pts for k, pts in enumerate(closed) if k not in dup]
        polys = [g for k, g in enumerate(polys) if k not in dup]
    by_pass = getattr(op, 'pass_order', 'poche') == 'global'
    order, tops = finish_order(closed, polys, not by_pass and getattr(op, 'order_mode', 'auto') == 'dessin')
    tree = shapely.STRtree([LineString([p[:2] for p in pts]) for pts in closed])
    skip = bool(getattr(op, 'finish_skip_frame', False))
    wall_right = bool(op.climb)
    vstep = max(0.0, float(getattr(op, 'vcarve_step', 0.0) or 0.0))
    cotes = S.levels(depth, vstep) if vstep > 0 else [-depth]
    step = max(0.01, op.resolution or 0.05)
    # manuel, puis premier sommet : comme les autres parcours
    marks = S.start_marks(doc, op, tol)
    by_policy = getattr(op, 'start_policy', 'proche') == 'dessin'
    first = {i: (pts[0][0], pts[0][1], tuple(pts[-2][:2]), tuple(pts[1][:2])) for i, pts in enumerate(closed)} if by_policy else {}
    only_3d = bool(getattr(op, 'finish_3d_only', False))
    # 3D uniquement, liée (des parcours d'avant, même vides) : le contour aussi où les outils d'avant ne sont pas passés
    linked = only_3d and bool(getattr(op, 'link_previous', False)) and bool(S.previous_toolpaths())
    prev = []
    if linked:
        from . import linkprev
        prev = linkprev.cutting(S.previous_toolpaths())
    others = S.other_views(doc, setup, op) if linked else {}
    bares = []
    dug: dict = {}                                       # ce que les parcours d'avant ont creusé, par cote (`_Bare`)
    by_level = []
    walls = _walls_index(reg)
    corners = _pull_corners(reg, float(getattr(op, 'corner_pull_angle', 135.0) or 0.0))
    forms = shapely.get_parts(reg)
    forms = forms[(shapely.get_type_id(forms) == 3) & ~shapely.is_empty(forms)]
    pockets = None                                       # ce que la pointe peut atteindre (`_Pockets`)
    shapes = by_shape(closed, polys) if by_shape is not None else None
    pecked: dict = {}                                    # descentes par paliers déjà faites (`_emit`)
    never = _Never(tops if skip else () if shapes is None else
                   set(range(len(closed))) - {c for contours, _floor in shapes for c in contours}, closed, stock)
    peck = vstep or PECK                                 # les paliers d'une descente droite
    if 2 * rt <= FINE_TIP + 1e-9:
        peck = min(peck, PECK_FINE)
    for level, z in enumerate(cotes):
        progress.step(level, len(cotes))
        g, short = _level_graph(reg, z, rt, tan_h, op, step, qs, wall_right, walls, corners)
        bare = _Bare(prev, setup, z, rt, tan_h, tol, dug, **others) if linked else None
        if bare is not None:
            bare.prepare([e[2] for e in g.he if e[4] == 'anneau'])
            bares.append(bare)
        tours: dict = {}
        if pockets is None and g.fit:
            pockets = _Pockets(forms, g.fit, rt + AXIS_GAP, rt, stock > 0 and bool(getattr(op, 'vcarve_finish', False)))
        cycles, fine = _small_tours(g, pockets, z, tan_h, (op, step, qs, wall_right, walls)) if pockets is not None else (g.faces(), [])
        for cycle, who in zip(cycles, _owners(g, cycles, tree, wall_right, rt, tan_h, stock)):
            if only_3d:
                tours.setdefault(who, []).extend(_excursions(g, cycle, first.get(who), bare))
            else:
                tours.setdefault(who, []).append(g.flat(cycle))
        for g1, short1, dot, form in fine:
            short |= short1
            found = g1.faces()
            whos = _owners(g1, found, tree, wall_right, rt, tan_h, stock) if found else []
            for cycle, who in zip(found, whos):
                path = g1.flat(cycle)
                tours.setdefault(never.owner(who, path, form), []).append(path)
            if dot is not None:                          # un rond : droit en son centre, par paliers (`_peck`)
                who = int(tree.nearest(shapely.Point(dot[:2])))
                tours.setdefault(never.owner(who, [dot], form), []).append([dot, dot])
        by_level.append((tours, short))
    if pockets is not None:
        _skipped(doc, setup, op, tp, exact, pockets, [polys[i] for i in tops] if skip else [])
    added = sum(b.length for b in bares)
    if added > 1e-3:
        tp.warnings.append(f'finition 3D uniquement, liée au parcours précédent : contour fait aussi là où les outils '
                           f'd\'avant ne l\'ont pas creusé ({added:.1f} mm : petites poches, pointes des angles aigus)')
    hand = [m for m in marks if len(m) < 4 or not by_policy]
    ramp = bool(op.ramp)
    angle = S.ramp_angle_of(op) if ramp else 0.0

    def cut(c: int, k: int) -> None:
        tours, short = by_level[k]
        prev = cotes[k - 1] if k else 0.0
        z = cotes[k]
        for path in tours.get(c, ()):
            if min(p[2] for p in path) >= prev - 1e-6:
                continue                                  # rien de plus bas qu'à la passe d'avant : relevé dans TE13
            if len(path) == 2 and path[0] == path[1]:     # un point (`_small_forms`)
                _emit(em, path, prev, z, False, 0.0, peck, pecked)
                continue
            if only_3d:
                _emit(em, path, prev, z, ramp, angle, peck, pecked)
                continue
            m = first.get(c)
            near = d_flat + stock + 1.0
            for h in hand:
                if S._closest_on_ring([p[:2] for p in path], h)[0] <= near:
                    m = h
                    break
            offset = rt - z * tan_h + stock
            _emit(em, _start_path(path, m, offset, short, em.pos), prev, z, ramp, angle, peck, pecked)

    if by_shape is not None:
        # MODE_MULTIPASSE de TE : Global, chaque passe sur tout le dessin ; sinon, chaque forme jusqu'au fond
        visits = [(s, k) for k in range(len(cotes)) for s in shapes] if getattr(op, 'pass_order', 'poche') == 'global' else             [(s, k) for s in shapes for k in range(len(cotes))]
        for (contours, floor), k in visits:
            floor(k)
            for c in contours:
                cut(c, k)
        return
    if by_pass:
        for k in range(len(cotes)):
            for c in order:
                if not (skip and c in tops):
                    cut(c, k)
    else:
        for c in order:
            if not (skip and c in tops):
                for k in range(len(cotes)):
                    cut(c, k)
    if not em.moves and skip:
        tp.warnings.append('finition : cadre englobant ignoré, il ne reste aucun contour à usiner (comme TypeEdit, tous les contours '
                           'extérieurs sont ignorés)')
