"""Gomme (comme l'outil Gomme des logiciels de dessin vectoriel) : le
passage d'une gomme ronde de rayon r efface ce qu'il couvre — les formes
fermées perdent la surface balayée (elles peuvent se couper en morceaux),
les traits ouverts sont coupés et leurs morceaux sous la gomme retirés.
Gomme à la manière de VectorCraft (demande du 17/12, round rgomme) : le bout peut être une ellipse (angle, rondeur),
Alt+glisser gomme un rectangle, et les courbes restent des courbes — la zone gommée devient un tracé de courbes
(`cutter` : le passage lissé puis le contour de son trait) retiré des formes fermées par l'opération booléenne sur les
courbes (`pathops.boolean`, comme Différence) ; un trait ouvert garde ses segments hors de la gomme, seuls ses morceaux
entamés sont réajustés en courbes (`fitcurve`) à la précision réglée. Sans `cutter` (appel d'avant) : comme avant,
les courbes touchées sont aplaties.
"""
from __future__ import annotations

from .geom import Contour, Line, Path, polyline

FLAT = 0.005
#: écart (mm) d'office des courbes réajustées
PRECISION = 0.01


def tip(radius: float, angle: float = 0.0, roundness: float = 100.0):
    """Le bout de la gomme centré en (0, 0) (polygone shapely) : un rond de rayon `radius`, ou une ellipse de grand
    axe 2·radius tourné de `angle` degrés (sens trigonométrique) et de petit axe `roundness` % du grand."""
    from shapely import affinity
    from shapely.geometry import Point
    disc = Point(0.0, 0.0).buffer(float(radius), quad_segs=16)
    k = max(1.0, min(100.0, float(roundness))) / 100.0
    if k >= 1.0:
        return disc
    return affinity.rotate(affinity.scale(disc, 1.0, k, origin=(0, 0)), float(angle), origin=(0, 0))


def rect_region(a, b):
    """La zone d'Alt+glisser : le rectangle de coins opposés `a` et `b` (shapely)."""
    import shapely
    return shapely.box(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def _fixed(radius) -> float | None:
    """Le rayon s'il est le même partout, sinon None (stylet)."""
    if isinstance(radius, (int, float)):
        return float(radius)
    rs = {float(r) for r in radius}
    return rs.pop() if len(rs) == 1 else None


def _tip_maps(angle: float, roundness: float):
    """Les applications linéaires (a, b, c, d : x' = a·x + c·y, y' = b·x + d·y) qui mènent du rond au bout elliptique
    (`tip`) et retour : le passage d'une ellipse est l'image du passage d'un rond par l'aller, sur les points de la
    souris ramenés par le retour — les courbes restent des courbes."""
    import math
    t = math.radians(float(angle))
    co, si = math.cos(t), math.sin(t)
    k = max(1.0, min(100.0, float(roundness))) / 100.0
    return (co, si, -si * k, co * k), (co, -si / k, si, co / k)


def _apply(m, p):
    return (m[0] * p[0] + m[2] * p[1], m[1] * p[0] + m[3] * p[1])


def _tip_region(pts, radius, angle, roundness):
    """Le passage d'un bout elliptique : d'une position à la suivante, l'enveloppe convexe des deux bouts (exacte pour
    un bout convexe qui glisse en ligne droite)."""
    import shapely
    from shapely import affinity
    rs = [float(radius)] * len(pts) if isinstance(radius, (int, float)) else \
        ([float(r) for r in radius] + [float(radius[-1])] * len(pts))[:len(pts)]
    tips = [affinity.translate(tip(r, angle, roundness), p[0], p[1]) for p, r in zip(pts, rs)]
    if len(tips) == 1:
        return tips[0]
    return shapely.union_all([a.union(b).convex_hull for a, b in zip(tips, tips[1:])])


def eraser_region(points, radius, angle: float = 0.0, roundness: float = 100.0):
    """La zone couverte par la gomme ronde le long de `points`. `radius` : un rayon, ou un par point (pression du
    stylet, round rtab) — chaque pas va alors d'un rond à l'autre (leur enveloppe convexe). `roundness` < 100 : bout
    elliptique (`tip`)."""
    from shapely.geometry import LineString, Point
    from .pathops import wide_line
    pts = [tuple(p[:2]) for p in points]
    if float(roundness) < 100.0:
        r = _fixed(radius)
        if r is None:                                    # stylet : un bout par point
            return _tip_region(pts, radius, angle, roundness)
        fwd, inv = _tip_maps(angle, roundness)           # l'ellipse est l'image d'un rond : le passage d'un rond, mappé
        from shapely import affinity
        q = [_apply(inv, p) for p in pts]
        g = Point(q[0]).buffer(r) if len(set(q)) == 1 else wide_line(LineString(q), r)
        return affinity.affine_transform(g, [fwd[0], fwd[2], fwd[1], fwd[3], 0.0, 0.0])
    if not isinstance(radius, (int, float)):
        rs = [float(r) for r in radius]
        rs = (rs + rs[-1:] * len(pts))[:len(pts)] if rs else [1.0] * len(pts)
        if len(set(rs)) > 1:
            import shapely
            discs = [Point(p).buffer(r) for p, r in zip(pts, rs)]
            if len(discs) == 1:
                return discs[0]
            return shapely.union_all([a.union(b).convex_hull for a, b in zip(discs, discs[1:])])
        radius = rs[0]
    if len(pts) == 1 or all(p == pts[0] for p in pts):
        return Point(pts[0]).buffer(radius)
    return wide_line(LineString(pts), radius)


def paint(paths: list[Path], region) -> Path:
    """Pinceau à aplat : la zone peinte réunie aux tracés fermés donnés (ceux
    qu'elle touche) — une seule surface."""
    import shapely
    from .pathops import _from_shapely, _to_shapely
    geoms = [region] + [_to_shapely(Path([c for c in p.contours if c.closed and c.segments])) for p in paths]
    return _from_shapely(shapely.union_all([g for g in geoms if not g.is_empty]))


def cutter(points, radius, angle: float = 0.0, roundness: float = 100.0, precision: float = PRECISION,
           smooth: float = 0.0, rect=None) -> Path:
    """La zone gommée en tracé de courbes fermé, pour `erase(..., cutter=)`. Rond de rayon fixe : le passage (points
    de la souris) réajusté en courbes à max(`precision`, `smooth`) près — `smooth` : un pixel à l'écran, qui
    efface le tremblement de la main — puis le contour de son trait à bouts ronds (de vrais arcs) ; bout elliptique
    ou rayon variable (stylet) : la zone de `eraser_region` réajustée en courbes. `rect` : (a, b), Alt+glisser."""
    from . import fitcurve, pathops
    from .geom import circle, rect as rect_contour
    if rect is not None:
        (x0, y0), (x1, y1) = rect
        return Path([rect_contour(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))])
    tol = max(float(precision), float(smooth), 1e-4)
    pts = fitcurve._clean([(float(p[0]), float(p[1])) for p in points])
    r = _fixed(radius)
    if r is not None and pts:
        from .geom import Affine
        fwd = inv = None
        if float(roundness) < 100.0:                     # bout elliptique : le passage d'un rond, mappé (`_tip_maps`)
            fwd, inv = _tip_maps(angle, roundness)
            pts = [_apply(inv, p) for p in pts]
            tol *= max(1.0, min(100.0, float(roundness))) / 100.0
        if len(pts) == 1:
            out = Path([circle(pts[0], r)])
        else:
            if len(pts) > 2:                             # le tremblement de la main sous `smooth` : effacé
                from shapely.geometry import LineString
                pts = [tuple(q) for q in LineString(pts).simplify(tol).coords]
            stroke = Path([Contour(fitcurve._fit_polyline(pts, tol, 35.0, False), False)])
            out = pathops.outline_stroke(stroke, 2 * r, 'round', 'round')
        if out.contours:
            return out if fwd is None else out.transformed(Affine(*fwd))
    zone = eraser_region(points, radius, angle, roundness).simplify(float(precision) / 2)   # moins de points à ajuster
    return fitcurve.approximate(pathops._from_shapely(zone), float(precision))


def simplify_stroke(points, radius, tol: float):
    """Le passage de la souris allégé à `tol` près (Douglas-Peucker : la précision, au moins un pixel), le même pour
    la zone qui décide ce qui est touché et pour celle qui coupe ; un rayon par point (stylet) : tel quel."""
    from . import fitcurve
    pts = fitcurve._clean([(float(p[0]), float(p[1])) for p in points]) if points else []
    if not isinstance(radius, (int, float)):
        rs = [float(r) for r in radius]
        if len(set(rs)) > 1:
            return list(points), radius
        radius = rs[0] if rs else 1.0
    if len(pts) > 2:
        from shapely.geometry import LineString
        pts = [tuple(q) for q in LineString(pts).simplify(float(tol)).coords]
    return pts, float(radius)


#: points de la souris par morceau de passage (`Cutters`)
CHUNK = 32


class Cutters:
    """La zone gommée en morceaux de passage (CHUNK points ; le dernier point d'un morceau est le premier du suivant,
    leurs bouts ronds se recouvrent), chacun en tracé de courbes (`cutter`) bâti à la première demande : une forme ne
    passe que par les morceaux qui l'approchent — un long geste sur un gros dessin fait quelques petites opérations
    booléennes par forme au lieu d'une énorme. `rect` : un seul morceau, le rectangle."""

    def __init__(self, points, radius, angle: float = 0.0, roundness: float = 100.0, precision: float = PRECISION,
                 smooth: float = 0.0, rect=None, size: int = CHUNK):
        self.args = (angle, roundness, precision, smooth)
        self.rect = rect
        self.parts, self.boxes, self.built, self.lines, self.reach = [], [], {}, {}, []
        if rect is not None:
            (x0, y0), (x1, y1) = rect
            self.parts.append(([], 0.0))
            self.boxes.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
            self.reach.append(0.0)
            return
        pts = [(float(p[0]), float(p[1])) for p in points]
        per = not isinstance(radius, (int, float))
        step = max(2, int(size)) - 1
        for i in range(0, max(1, len(pts) - 1), step):
            sl = pts[i:i + step + 1]
            rr = [float(r) for r in radius[i:i + step + 1]] if per else float(radius)
            m = (max(rr) if rr else 0.0) if per else float(radius)
            xs, ys = [p[0] for p in sl], [p[1] for p in sl]
            self.parts.append((sl, rr if not per or len(set(rr)) > 1 else rr[0]))
            self.boxes.append((min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m))
            self.reach.append(m)

    def near(self, box) -> list:
        """Les morceaux (tracés fermés) qui approchent la boîte `box` : leur boîte la rencontre, et leur ligne passe à
        moins d'un rayon d'elle (un morceau de long geste a une grande boîte)."""
        import shapely
        out = []
        bx = None
        for i, b in enumerate(self.boxes):
            if not _meets(b, box):
                continue
            pts, r = self.parts[i]
            if len(pts) > 2:
                if i not in self.lines:
                    self.lines[i] = shapely.LineString(pts)
                    shapely.prepare(self.lines[i])
                bx = bx or shapely.box(*box)
                if not shapely.dwithin(self.lines[i], bx, self.reach[i] * (1 + 1e-9) + 1e-9):
                    continue
            if i not in self.built:
                pts, r = self.parts[i]
                self.built[i] = cutter(pts, r, *self.args, rect=self.rect)
            out.append(self.built[i])
        return out


def _coarse(c: Contour, tol: float) -> Contour:
    """Les arcs (coniques) du contour en cubiques à `tol` près, avant l'opération booléenne : le moteur les
    convertirait à 0,1 µm (un cercle : 128 cubiques, autant de points en Mode Point) ; à la précision de la gomme,
    une dizaine."""
    from .geom import Conic
    if not any(isinstance(s, Conic) and abs(s.w - 1) >= 1e-12 for s in c.segments):
        return c
    segs = []
    for s in c.segments:
        segs.extend(s.to_cubics(tol) if isinstance(s, Conic) and abs(s.w - 1) >= 1e-12 else [s])
    return Contour(segs, c.closed)


def _refit(pts, tol):
    """Un morceau de trait sous la gomme (points) : réajusté en courbes à `tol` près ; `tol` None : la polyligne."""
    from . import fitcurve
    pts = fitcurve._clean([(float(x), float(y)) for x, y in pts])
    if len(pts) < 2:
        return []
    if tol is None or len(pts) == 2:
        return [Line(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    return fitcurve._fit_polyline(pts, float(tol), 35.0, False)


def _cut_open(c: Contour, region, tol) -> list | None:
    """Un contour ouvert moins la zone : les segments que la gomme ne touche pas restent tels quels, les segments
    entamés perdent leur partie couverte (le reste réajusté) ; rend les morceaux (contours ouverts), None s'il n'est
    pas touché."""
    import shapely
    from shapely.geometry import LineString, Point
    from .geom import dist
    out, cur, hit = [], [], False

    def flush():
        if cur:
            out.append(Contour(list(cur), False))
            cur.clear()
    for s in c.segments:
        pts = [s.start] + s.flatten(FLAT)
        if not shapely.box(*s.bbox()).buffer(1e-9).intersects(region) or \
                not (ls := LineString(pts)).intersects(region):
            cur.append(s)
            continue
        hit = True
        parts = [list(p.coords) for p in shapely.get_parts(ls.difference(region)) if len(p.coords) >= 2]
        parts.sort(key=lambda q: ls.project(Point(q[0])))
        if not parts:
            flush()
        for q in parts:
            if dist(q[0], pts[0]) > 1e-9:            # le morceau commence après un trou : nouveau contour
                flush()
            cur.extend(_refit(q, tol))
            if dist(q[-1], pts[-1]) > 1e-9:           # il finit avant un trou
                flush()
    flush()
    return [k for k in out if k.segments] if hit else None


#: aplatissement (mm) du test « la gomme croise-t-elle ce contour fermé ? »
ROUGH = 0.02


def _meets(a, b) -> bool:
    """Les boîtes `a` et `b` (x0, y0, x1, y1) se touchent-elles ?"""
    return bool(a) and bool(b) and a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _cut_closed(contours: list, region, cutter, tol: float) -> list | None:
    """Les contours fermés d'une forme (pair-impair) moins la zone ; None si rien n'est retiré. Seuls passent par
    l'opération booléenne les contours que la zone croise et ceux qui l'entourent sans la croiser (la gomme posée au
    milieu d'une forme y fait un trou) ; les autres restent les mêmes objets (sens, départ, arcs et rang gardés). Les
    contours qui l'entourent en nombre pair (la gomme dans un trou) : rien n'est retiré. Une aire retirée sous tol²
    (gomme tangente) : la forme reste intacte."""
    import shapely
    from shapely.geometry import LineString, Polygon
    from . import fitcurve, pathops
    rb = region.bounds
    hit, wrap = set(), set()
    q = None
    boxes = [c.bbox() for c in contours]
    near = [i for i, cb in enumerate(boxes) if _meets(cb, rb) and region.intersects(shapely.box(*cb))]
    if len(near) == 1:                                   # un seul contour approché : l'opération booléenne en juge
        hit.add(near[0])                                 # (rien de retiré : intact, plus bas), sans l'aplatir
        near = []
    for i in near:
        c, cb = contours[i], boxes[i]
        line = c.flatten(ROUGH)
        if len(line) >= 2 and region.intersects(LineString(line)):
            hit.add(i)
        elif len(line) >= 4 and cb[0] <= rb[0] and cb[1] <= rb[1] and cb[2] >= rb[2] and cb[3] >= rb[3]:
            q = q or region.representative_point()
            if shapely.contains_xy(Polygon(line), q.x, q.y):
                wrap.add(i)
    if not hit and len(wrap) % 2 == 0:
        return None
    take = sorted(hit | wrap)
    group = Path([_coarse(contours[i], tol / 4) for i in take])
    cut = group
    gb = [boxes[i] for i in take]                        # la boîte des contours d'origine (celle des cubiques : lente)
    gb = (min(b[0] for b in gb), min(b[1] for b in gb), max(b[2] for b in gb), max(b[3] for b in gb))
    cuts = cutter.near(gb) if isinstance(cutter, Cutters) else \
        (list(cutter) if isinstance(cutter, (list, tuple)) else [cutter])
    for k in cuts:                                       # les morceaux du passage l'un après l'autre
        if cut.contours:
            cut = pathops.boolean(cut, k, 'difference')
    if len(cut.contours) == len(group.contours) and pathops.area(group) - pathops.area(cut) < tol * tol:
        return None                                      # rien de retiré (gomme tangente) : forme intacte
    if pathops.available() == 'shapely':                 # repli sans moteur natif : des polylignes, relissées
        cut = Path([fitcurve.approximate_contour(k, tol) for k in cut.contours])
    keep = [c for i, c in enumerate(contours) if i not in hit and i not in wrap]
    first = take[0]                                      # les nouveaux contours au rang du premier entamé
    before = [c for i, c in enumerate(contours) if i < first and i not in hit and i not in wrap]
    new = _oriented([k for k in cut.contours if k.segments], contours, keep)
    return before + new + keep[len(before):]


def _ring(c):
    """(points aplatis, aire signée) d'un contour fermé, à ROUGH près : assez pour un sens et une inclusion."""
    pts = c.flatten(ROUGH)
    s = sum(pts[i][0] * pts[i + 1][1] - pts[i + 1][0] * pts[i][1] for i in range(len(pts) - 1))
    if pts and pts[0] != pts[-1]:
        s += pts[-1][0] * pts[0][1] - pts[0][0] * pts[-1][1]
    return pts, s / 2


def _depths(rings) -> list:
    """Profondeur d'inclusion de chaque contour (combien d'autres l'entourent), par son premier point."""
    import shapely
    from shapely.geometry import Polygon
    polys = [Polygon(p) if len(p) >= 4 else None for p, _s in rings]
    out = []
    for i, (p, _s) in enumerate(rings):
        x, y = p[0] if p else (0.0, 0.0)
        out.append(sum(1 for j, g in enumerate(polys) if j != i and g is not None and g.is_valid and
                       shapely.contains_xy(g, x, y)))
    return out


def _oriented(new: list, contours: list, keep: list) -> list:
    """Les contours sortis de l'opération booléenne (sens trigonométrique, trous inverses) remis dans le sens de la
    forme d'origine : extérieurs et trous comme ceux qu'elle avait (Ctrl+7, fil), les contours gardés intacts."""
    if not new:
        return new
    orig = [_ring(c) for c in contours]
    d0 = _depths(orig) if len(orig) > 1 else [0]
    outer = next((s for (_p, s), d in zip(orig, d0) if d % 2 == 0 and s), 0.0)
    hole = next((s for (_p, s), d in zip(orig, d0) if d % 2 == 1 and s), -outer)
    if not outer:
        return new
    rings = [_ring(k) for k in new]
    allr = rings + [_ring(c) for c in keep]
    depth = _depths(allr) if len(allr) > 1 else [0]
    out = []
    for k, (_p, s), d in zip(new, rings, depth):
        want = outer if d % 2 == 0 else hole
        out.append(k.reversed() if s * want < 0 else k)
    return out


def erase(path: Path, region, precision: float | None = None, cutter=None) -> Path | None:
    """Le tracé moins la zone gommée ; None s'il n'est pas touché (rendu tel
    quel par l'appelant), Path() s'il disparaît. `cutter` : la même zone en
    tracé de courbes (fonction `cutter`, une liste de tels tracés, ou
    `Cutters`) — les formes fermées la perdent par
    l'opération booléenne sur les courbes ; `precision` : les morceaux de traits
    ouverts sous la gomme réajustés en courbes à cet écart (mm)."""
    import shapely
    from shapely.geometry import LineString
    from .pathops import _from_shapely, _to_shapely
    b = path.bbox()
    if not b:
        return None
    e = 1e-9
    if not region.intersects(shapely.box(b[0] - e, b[1] - e, b[2] + e, b[3] + e)):
        return None
    closed = Path([c for c in path.contours if c.closed and c.segments])
    opened = [c for c in path.contours if not c.closed and c.segments]
    touched = False
    out = []
    if closed.contours and cutter is None:               # l'ancien calcul (aplati), gardé pour les appels d'avant
        g = _to_shapely(closed)
        if g.intersects(region):
            touched = True
            out += _from_shapely(g.difference(region)).contours
        else:
            out += closed.contours
    elif closed.contours:
        new = _cut_closed(closed.contours, region, cutter, float(precision or PRECISION))
        if new is None:
            out += closed.contours
        else:
            touched = True
            out += new
    if cutter is not None or precision is not None:
        for c in opened:
            pieces = _cut_open(c, region, precision)
            touched = touched or pieces is not None
            out += [c] if pieces is None else pieces
        return Path(out) if touched else None
    for c in opened:
        ls = LineString(c.flatten(FLAT))
        if not ls.intersects(region):
            out.append(c)
            continue
        touched = True
        rest = ls.difference(region)
        for part in shapely.get_parts(rest):
            coords = [tuple(xy) for xy in part.coords]
            if len(coords) >= 2:
                out.append(polyline(coords))
    return Path(out) if touched else None
