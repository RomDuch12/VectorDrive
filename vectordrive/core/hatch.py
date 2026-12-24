"""Hachures : traits parallèles qui remplissent des contours fermés (règle
pair-impair : les trous restent vides), pour graver un aplat au laser ou à
la fraise. Angle, pas, hachures croisées, retrait du bord ; les traits
alternent de sens (moins de trajets à vide).

Motifs de DAO (« pat:ANSI31 »…, `core.hatch_patterns`) : familles de
traits du motif, à l'échelle et à l'angle choisis ; ceux d'un fichier .pat
sont gardés dans les réglages (`pat`), le groupe reste modifiable sans lui.

Le résultat est un groupe re-modifiable : les contours d'origine y restent
(masqués si on ne les grave pas) et les réglages dans `extra['hatch']`.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np

from . import progress
from .document import Group, Shape, Text
from .geom import Contour, Line, Path


#: motifs (comme les motifs de hachure des logiciels de DAO) ; le pas en donne l'échelle
PATTERNS = (('lignes', 'Traits parallèles'), ('briques', 'Briques'), ('pointilles', 'Traits pointillés'),
            ('ondules', 'Traits ondulés'), ('nid', "Nid d'abeille"))


@dataclass
class HatchSpec:
    spacing: float = 0.5            # mm entre deux traits
    angle: float = 45.0             # degrés
    cross: bool = False             # seconde série à angle + 90°
    inset: float = 0.0              # retrait du bord (mm)
    outline: bool = True            # graver aussi le contour
    pattern: str = 'lignes'         # PATTERNS, ou « pat:NOM » (motif de DAO)
    scale: float = 1.0              # motif de DAO : échelle (mm du motif ISO × échelle)
    dot: float = 0.2                # motif de DAO : diamètre des points (mm, 0 = aucun)
    pat: list = field(default_factory=list)   # familles d'un motif .pat [[angle, x, y, dx, dy, tirets…]]

    @classmethod
    def from_dict(cls, d: dict) -> 'HatchSpec':
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_dict(self) -> dict:
        return asdict(self)


def closed_path(items) -> Path:
    """Contours fermés des objets (textes compris)."""
    out = []

    def walk(it):
        if isinstance(it, Group):
            for ch in it.children:
                walk(ch)
        elif isinstance(it, Shape):
            out.extend(c for c in it.path.contours if c.closed and c.segments)
        elif isinstance(it, Text):
            if it.outline is None:
                from .text import outline_for
                it.outline = outline_for(it)
            out.extend(c for c in it.outline.contours if c.closed and c.segments)
    for it in items:
        walk(it)
    return Path(out)


def _lines(polys: list[np.ndarray], spacing: float, angle: float) -> list[tuple]:
    """Segments des traits (repère du dessin) pour une série d'angle donné. Toutes les coupures arête × trait d'un
    coup (numpy) : chaque arête ne croise que les traits de sa hauteur — avant, chaque trait relisait toutes les
    arêtes (3 000 lettres au pas de 0,3 : 2 s). Mêmes traits, mêmes nombres, même ordre qu'avant."""
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)
    # repère tourné : les traits deviennent horizontaux
    polys = [P for P in polys if len(P) >= 3]
    if not polys:
        return []
    P = np.concatenate(polys)                 # tous les contours d'un coup ; le suivant du dernier point est le premier
    ends = np.cumsum([len(q) for q in polys])
    after = np.arange(1, len(P) + 1)
    after[ends - 1] = np.concatenate([[0], ends[:-1]])
    q = np.stack([P[:, 0] * ca + P[:, 1] * sa, -P[:, 0] * sa + P[:, 1] * ca], 1)
    E = np.concatenate([q, q[after]], 1)      # (n, 4) : x0 y0 x1 y1
    y0, y1 = E[:, 1], E[:, 3]
    lo, hi = float(min(y0.min(), y1.min())), float(max(y0.max(), y1.max()))
    k0, k1 = math.floor(lo / spacing) + 1, int(math.ceil(hi / spacing))      # traits k0 … k1 - 1
    if k1 <= k0:
        return []
    # traits que chaque arête peut croiser (un trait de marge de part et d'autre : l'arrondi), puis le test d'avant
    ka = np.clip(np.floor(np.minimum(y0, y1) / spacing) - 1, k0, k1).astype(np.int64)
    kb = np.clip(np.ceil(np.maximum(y0, y1) / spacing) + 1, k0 - 1, k1 - 1).astype(np.int64)
    cnt = np.maximum(kb - ka + 1, 0)
    total = int(cnt.sum())
    if not total:
        return []
    progress.check()
    ei = np.repeat(np.arange(len(E)), cnt)
    ks = np.repeat(ka, cnt) + (np.arange(total) - np.repeat(np.cumsum(cnt) - cnt, cnt))
    ys = ks * spacing                         # le même flottant que `k * spacing`
    e0, e1 = y0[ei], y1[ei]
    m = ((e0 <= ys) & (e1 > ys)) | ((e1 <= ys) & (e0 > ys))
    ei, ks, ys = ei[m], ks[m], ys[m]
    if not len(ks):
        return []
    e = E[ei]
    t = (ys - e[:, 1]) / (e[:, 3] - e[:, 1])
    xs = e[:, 0] + t * (e[:, 2] - e[:, 0])
    order = np.lexsort((xs, ks))              # par trait, puis de gauche à droite
    xs, ks = xs[order], ks[order]
    starts = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]])
    ends = np.r_[starts[1:], len(ks)]
    As, Bs, Ys = [], [], []
    flip = False
    for s0, s1 in zip(starts.tolist(), ends.tolist()):
        g = xs[s0:s1]
        A, B = g[0:len(g) - 1:2], g[1:len(g):2]
        keep = B - A > 1e-9
        A, B = A[keep], B[keep]
        if flip:
            A, B = B[::-1], A[::-1]
        flip = not flip
        As.append(A)
        Bs.append(B)
        Ys.append(np.full(len(A), int(ks[s0]) * spacing))
    A, B, Y = np.concatenate(As), np.concatenate(Bs), np.concatenate(Ys)
    ax, ay, bx, by = ((v * p + Y * q).tolist() for v, p, q in ((A, ca, -sa), (A, sa, ca), (B, ca, -sa), (B, sa, ca)))
    return list(zip(zip(ax, ay), zip(bx, by)))   # des nombres ordinaires : le moteur natif les lit, un np.float64 non


def _motif(bounds, s: float, pattern: str) -> list[list[tuple[float, float]]]:
    """Polylignes du motif (non tourné) couvrant `bounds`, pas `s`."""
    x0, y0, x1, y1 = bounds
    out = []
    rows = int(math.ceil((y1 - y0) / s)) + 2
    if pattern == 'briques':                         # rangées de hauteur s, briques de 2s, joints décalés
        for k in range(rows):
            y = y0 - s + k * s
            out.append([(x0 - 2 * s, y), (x1 + 2 * s, y)])
            off = (k % 2) * s
            x = x0 - 2 * s + off
            while x <= x1 + 2 * s:
                out.append([(x, y), (x, y + s)])
                x += 2 * s
    elif pattern == 'pointilles':                    # tirets de 2s, espaces de s
        for k in range(rows):
            y = y0 - s + k * s
            x = x0 - 3 * s + (k % 2) * 1.5 * s
            while x <= x1 + 3 * s:
                out.append([(x, y), (x + 2 * s, y)])
                x += 3 * s
    elif pattern == 'ondules':                       # sinusoïde d'amplitude s/3, période 4s
        n = max(8, int((x1 - x0) / (s / 4)) + 16)
        for k in range(rows):
            y = y0 - s + k * s
            out.append([(x0 - 2 * s + (x1 - x0 + 4 * s) * j / n,
                         y + s / 3 * math.sin(2 * math.pi * ((x0 - 2 * s + (x1 - x0 + 4 * s) * j / n) / (4 * s))))
                        for j in range(n + 1)])
    elif pattern == 'nid':                           # hexagones de côté s
        h = math.sqrt(3) * s
        cols = int(math.ceil((x1 - x0) / (1.5 * s))) + 3
        rws = int(math.ceil((y1 - y0) / h)) + 3
        arm = [(s * math.cos(math.radians(60 * a)), s * math.sin(math.radians(60 * a))) for a in range(4)]
        for i in range(-1, cols):
            cx = x0 + i * 1.5 * s
            for j in range(-1, rws):
                cy = y0 + j * h + (i % 2) * h / 2
                out.append([(cx + dx, cy + dy) for dx, dy in arm])   # trois côtés : les voisins font les autres
    return out


def _pattern_path(region: Path, spec: HatchSpec) -> Path:
    """Motif découpé dans les contours fermés (pair-impair), tourné de `angle`."""
    import shapely
    from shapely.affinity import rotate
    from .geom import polyline
    from .pathops import _to_shapely
    reg = _to_shapely(region)
    if reg.is_empty:
        return Path()
    c = reg.centroid
    back = rotate(reg, -spec.angle, origin=c)
    lines = _motif(back.bounds, spec.spacing, spec.pattern)      # toutes de même longueur dans un motif
    if not lines:
        return Path()
    cut = shapely.intersection(shapely.union_all(shapely.linestrings(np.asarray(lines, float))), back)
    cut = rotate(cut, spec.angle, origin=c)
    parts = shapely.get_parts(shapely.line_merge(cut) if not cut.is_empty else cut)
    parts = parts[(shapely.get_type_id(parts) == 1) & (shapely.length(parts) > 1e-9)]
    pts = [(x, y) for x, y in shapely.get_coordinates(parts).tolist()]
    ends = np.cumsum(shapely.get_num_coordinates(parts)).tolist()
    return Path([polyline(pts[a:b]) for a, b in zip([0] + ends, ends)])


def pattern_lines(spec: HatchSpec) -> list:
    """Familles de traits du motif de DAO des réglages : celles gardées
    (fichier .pat), sinon celles du motif standard de ce nom."""
    from . import hatch_patterns as HP
    if spec.pat:
        out = []
        for v in spec.pat:
            try:
                out.append(HP.PatternLine.from_list(v))
            except (TypeError, ValueError):
                continue
        return out
    p = HP.standard().get(str(spec.pattern)[4:].upper())
    return list(p.lines) if p is not None else []


def skipped_lines(source: Path, spec: HatchSpec) -> int:
    """Familles de traits d'un motif de DAO trop serrées pour être tracées dans `source` (`hatch_patterns.skipped`)."""
    if not str(getattr(spec, 'pattern', '')).startswith('pat:'):
        return 0
    from . import hatch_patterns as HP
    polys = [c.flatten(0.1) for c in source.contours if c.closed]
    return HP.skipped(polys, pattern_lines(spec), spec.scale, spec.angle)


def _cad_pattern_path(region: Path, spec: HatchSpec) -> Path:
    from . import hatch_patterns as HP
    from .geom import circle
    lines = pattern_lines(spec)
    gaps = [abs(ln.delta[1]) * spec.scale for ln in lines if abs(ln.delta[1]) > 1e-9]
    tol = min(0.01, min(gaps) / 20) if gaps else 0.01
    polys = [np.asarray(c.flatten(tol), float) for c in region.contours if c.closed]
    segs, dots = HP.segments(polys, lines, spec.scale, spec.angle)
    out = [Contour([Line(a, b)], False) for a, b in segs]
    if spec.dot > 0:
        out.extend(circle(p, spec.dot / 2) for p in dots)
    return Path(out)


def hatch_path(source: Path, spec: HatchSpec) -> Path:
    """Traits de hachure d'un ensemble de contours fermés."""
    region = source
    if spec.inset > 0:
        from .parallel import offset_checked
        region = offset_checked(source, -spec.inset)[0]          # exact, contrôlé
    if str(getattr(spec, 'pattern', '')).startswith('pat:'):
        return _cad_pattern_path(region, spec) if region else Path()
    if spec.spacing <= 0 or not region:
        return Path()
    if getattr(spec, 'pattern', 'lignes') not in ('lignes', ''):
        return _pattern_path(region, spec)
    tol = min(0.01, spec.spacing / 20)
    shut = [c for c in region.contours if c.closed]
    polys = []
    for i, c in enumerate(shut):
        progress.step(i, len(shut))                  # dans un fil de travail : Annuler entre deux contours
        polys.append(np.asarray(c.flatten(tol), float))
    segs = _lines(polys, spec.spacing, spec.angle)
    if spec.cross:
        segs += _lines(polys, spec.spacing, spec.angle + 90)
    return Path([Contour([Line(a, b)], False) for a, b in segs])


def build(items, spec: HatchSpec, tool: int = 0) -> Group | None:
    return build_from(closed_path(items), spec, tool)


def build_from(source: Path, spec: HatchSpec, tool: int = 0) -> Group | None:
    """`build` depuis les contours fermés déjà relevés (`closed_path`) : calculable dans un fil de travail, le dessin
    n'est pas touché ; l'encombrement du résultat y est déjà calculé (gardé avec le tracé)."""
    if not source.contours:
        return None
    src = Shape(path=source, tool=tool, name='Contour')
    src.visible = spec.outline
    src.extra['hatch_source'] = True
    from .memory import bulk
    with bulk():                                     # des dizaines de milliers de traits : le ramasse-miettes attend
        lines = Shape(path=hatch_path(source, spec), tool=tool, name='Hachures')
        lines.path.bbox()                            # encombrement et longueurs (barre d'état, Cotes) : calculés ici
        for p in (source, lines.path):               # (fil de travail), gardés avec les tracés neufs — rien n'est
            p.length()                               # écrit dans les contours du dessin
            p.lengths()
    g = Group(children=[src, lines], tool=tool, name='Hachures')
    g.extra['hatch'] = spec.to_dict()
    return g


def rebuild(g: Group, spec: HatchSpec) -> Group:
    """Mêmes contours (déplacés, tournés… avec le groupe), nouveaux réglages."""
    src = next(c for c in g.children if c.extra.get('hatch_source'))
    return build([Shape(path=src.path, tool=src.tool)], spec, g.tool)
