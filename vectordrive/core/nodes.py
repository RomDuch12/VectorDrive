"""Édition point par point d'un contour (Mode Point de TypeEdit).

Un contour est une suite de segments ; le **nœud k** est l'extrémité du
segment k (pour un contour ouvert, le nœud −1 est le départ du segment 0).
Les fonctions renvoient un nouveau contour ; elles ne modifient rien.
"""
from __future__ import annotations

import math

from .geom import Conic, Contour, Cubic, Line, Point, RunCubic, Segment, dist, lerp


def node_count(c: Contour) -> int:
    return len(c.segments) if c.closed else len(c.segments) + 1


def node_point(c: Contour, k: int) -> Point:
    """Position du nœud k (0 ≤ k < node_count). Ouvert : nœud 0 = départ."""
    if c.closed:
        return c.segments[k].end
    return c.segments[0].start if k == 0 else c.segments[k - 1].end


def _seg_in_out(c: Contour, k: int) -> tuple[int | None, int | None]:
    """Indices du segment qui arrive au nœud k et de celui qui en part."""
    n = len(c.segments)
    if c.closed:
        return k, (k + 1) % n
    return (k - 1 if k > 0 else None), (k if k < n else None)


def off_points(s: Segment) -> tuple:
    """Les points hors courbe d'un segment, dans l'ordre du tracé."""
    if isinstance(s, RunCubic):
        return s.off
    return (s.p1, s.p2) if isinstance(s, Cubic) else (s.p1,) if isinstance(s, Conic) else ()


#: une `RunCubic` prend ses deux poignées sur ses points extrêmes (calcul simple) quand la cubique qu'elles font reste à
#: moins de REL_TOL × sa taille de la courbe que dessinent ses points ; sinon, la plus fidèle trouvée (`_tighten`).
#: Pour choisir une représentation, jamais pour refuser une suppression (décision du 17/12).
REL_TOL = 1e-3


def _bez_many(pts, t):
    """Les points de paramètres `t` (tableau numpy) de la courbe de Bézier de contrôles `pts` : base de Bernstein en
    logarithmes, en temps linéaire en le nombre de points (de Casteljau est quadratique)."""
    import numpy as np
    p = np.asarray(pts, float)
    n = len(p) - 1
    t = np.clip(np.asarray(t, float), 1e-15, 1.0 - 1e-15)[:, None]
    i = np.arange(n + 1)[None, :]
    lc = np.array([math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) for k in range(n + 1)])[None, :]
    return np.exp(lc + i * np.log(t) + (n - i) * np.log1p(-t)) @ p


def _size(pts) -> float:
    """La diagonale de la boîte des points `pts`."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return math.hypot(max(xs) - min(xs), max(ys) - min(ys))


def _bez(pts, t: float) -> Point:
    """Le point de paramètre t de la courbe de Bézier de contrôles `pts` (de Casteljau)."""
    p = list(pts)
    while len(p) > 1:
        p = [(x[0] + (y[0] - x[0]) * t, x[1] + (y[1] - x[1]) * t) for x, y in zip(p, p[1:])]
    return p[0]


def _fit_lengths(a, b, u, v, qs, us) -> tuple[float, float]:
    """(al, be) : poignées a + al·u et b + be·v de la cubique la plus proche (moindres carrés) des points `qs` aux
    paramètres `us` ; ni retournées ni rentrées dans leur point (au moins un dixième de u, de v)."""
    uu = uv = vv = ur = vr = 0.0
    for q, t in zip(qs, us):
        b0, b1, b2, b3 = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
        rx, ry = (q[c] - (b0 + b1) * a[c] - (b2 + b3) * b[c] for c in (0, 1))
        uu += b1 * b1 * (u[0] ** 2 + u[1] ** 2)
        uv += b1 * b2 * (u[0] * v[0] + u[1] * v[1])
        vv += b2 * b2 * (v[0] ** 2 + v[1] ** 2)
        ur += b1 * (u[0] * rx + u[1] * ry)
        vr += b2 * (v[0] * rx + v[1] * ry)
    low = 0.1
    det = uu * vv - uv * uv
    if det > 1e-9 * uu * vv and (ur * vv - vr * uv) / det >= low and (vr * uu - ur * uv) / det >= low:
        return (ur * vv - vr * uv) / det, (vr * uu - ur * uv) / det
    best = None                                          # l'une au plus court : l'autre au mieux
    for x in (True, False):
        p, q, r, t = (uu, vv, ur, vr) if x else (vv, uu, vr, ur)
        o = max(low, (t - low * uv) / q) if q > 1e-30 else low
        cost = p * low * low + q * o * o + 2 * uv * low * o - 2 * r * low - 2 * t * o
        if best is None or cost < best[0]:
            best = cost, (low, o) if x else (o, low)
    return best[1]


def _run_handles(a: Point, off: tuple, b: Point, turns: int = 8) -> tuple[Point, Point]:
    """Les deux poignées de la cubique la plus proche de la courbe de Bézier dont les contrôles sont tous les points
    `off`, aux mêmes tangentes : la première reste sur la droite de `a` au premier point, la seconde sur celle de `b` au
    dernier. Moindres carrés, puis chaque point de la courbe visée reprend son plus proche sur la cubique (pas de
    Newton), et ainsi de suite : la distance de courbe à courbe, pas de paramètre à paramètre."""
    u, v = (off[0][0] - a[0], off[0][1] - a[1]), (off[-1][0] - b[0], off[-1][1] - b[1])
    pts = (a, *off, b)
    us = [j / 32 for j in range(1, 32)]
    qs = [tuple(q) for q in _bez_many(pts, us).tolist()]
    size = _size(pts)                                    # une poignée ne part pas au loin (points mal placés)
    lim = lambda w: 2 * size / max(math.hypot(*w), 1e-12)
    for _turn in range(turns):
        al, be = _fit_lengths(a, b, u, v, qs, us)
        al, be = min(al, lim(u)), min(be, lim(v))
        c = ((a[0], a[1]), (a[0] + al * u[0], a[1] + al * u[1]), (b[0] + be * v[0], b[1] + be * v[1]), (b[0], b[1]))
        d1 = [(3 * (c[i + 1][0] - c[i][0]), 3 * (c[i + 1][1] - c[i][1])) for i in range(3)]
        d2 = [(2 * (d1[i + 1][0] - d1[i][0]), 2 * (d1[i + 1][1] - d1[i][1])) for i in range(2)]
        moved = []
        for q, t in zip(qs, us):
            p, p1, p2 = _bez(c, t), _bez(d1, t), _bez(d2, t)
            rx, ry = p[0] - q[0], p[1] - q[1]
            num = rx * p1[0] + ry * p1[1]
            den = p1[0] ** 2 + p1[1] ** 2 + rx * p2[0] + ry * p2[1]
            moved.append(min(1.0, max(0.0, t - num / den)) if abs(den) > 1e-12 else t)
        us = moved
    return c[1], c[2]


def _far(q, pl) -> float:
    """La plus grande distance d'un point de `q` à la polyligne `pl` (tableaux numpy)."""
    import numpy as np
    s, d = pl[:-1], pl[1:] - pl[:-1]
    w = q[:, None, :] - s[None]
    k = np.clip((w * d).sum(2) / np.maximum((d * d).sum(1), 1e-30), 0.0, 1.0)
    return float(np.sqrt(((w - k[..., None] * d) ** 2).sum(2)).min(1).max())


def _gap(a: Point, off, b: Point, h1: Point, h2: Point) -> float:
    """De combien la cubique (a, h1, h2, b) s'écarte, au plus, de la courbe de Bézier de contrôles (a, *off, b), dans
    un sens comme dans l'autre (polylignes de 161 points)."""
    import numpy as np
    t = np.linspace(0.0, 1.0, 161)
    want, got = _bez_many((a, *off, b), t), _bez_many((a, h1, h2, b), t)
    return max(_far(want[::4], got), _far(got[::4], want))


#: `_tighten` : longueurs de départ par poignée (de 0,05 fois la distance au premier ou au dernier point hors courbe
#: jusqu'à la limite, en progression géométrique), nombre de départs resserrés et nombre de resserrages
TIGHTEN_LEVELS = 10
TIGHTEN_STARTS = 3
TIGHTEN_ROUNDS = 8


def _tighten(a: Point, off: tuple, b: Point) -> tuple[Point, Point]:
    """Les deux poignées, sur les tangentes de `a` vers le premier point et de `b` vers le dernier, dont la cubique
    s'écarte le moins, au pire, de la courbe que dessinent les points (`_gap`, minimax sur les deux longueurs).
    D'abord le calcul simple (poignées sur le premier et le dernier point) : gardé s'il reste à `REL_TOL` × la taille
    des points. Sinon une grille (`TIGHTEN_LEVELS` × `TIGHTEN_LEVELS`, plus le simple et l'ajusté `_run_handles`),
    puis `TIGHTEN_ROUNDS` grilles de 5 × 5 resserrées autour de chacun des `TIGHTEN_STARTS` meilleurs. Chaque tour est
    évalué d'un bloc (numpy, polylignes de 41 points) : coût fixe, quelques ms, quel que soit le nombre de points.
    Poignées dans le sens de leurs tangentes (longueurs positives ou nulles), au plus à deux fois la taille des points.
    Jamais pire que la meilleure de départ."""
    import numpy as np
    t = np.linspace(0.0, 1.0, 41)
    want = _bez_many((a, *off, b), t)
    wx, wy = want[:, 0], want[:, 1]                      # la polyligne visée ne change pas : ses morceaux une fois
    wdx, wdy = np.diff(wx), np.diff(wy)
    winv = 1.0 / np.maximum(wdx * wdx + wdy * wdy, 1e-30)
    b1, b2 = 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t)
    pa, pb = np.asarray(a, float), np.asarray(b, float)
    base = np.outer((1 - t) ** 3 + b1, pa) + np.outer(b2 + t ** 3, pb)     # poignées rentrées dans leurs points
    u, v = np.asarray(off[0], float) - pa, np.asarray(off[-1], float) - pb
    nu, nv = max(float(u @ u), 1e-24), max(float(v @ v), 1e-24)
    top = 2 * _size((a, *off, b))                        # une poignée ne part pas au loin
    hi = np.array([top / math.sqrt(nu), top / math.sqrt(nv)])

    def far2(qx, qy, sx, sy, dx, dy, inv):               # carré de la plus grande distance des points q (… , Q) aux
        ex = qx[..., :, None] - sx[..., None, :]         # polylignes s, de morceaux d (… , S) : (G,)
        ey = qy[..., :, None] - sy[..., None, :]
        k = np.clip((ex * dx[..., None, :] + ey * dy[..., None, :]) * inv[..., None, :], 0.0, 1.0)
        ex -= k * dx[..., None, :]
        ey -= k * dy[..., None, :]
        return (ex * ex + ey * ey).min(-1).max(-1)

    def gaps(xs):                                        # les écarts (au carré) des longueurs xs (G, 2)
        al, be = xs[:, :1], xs[:, 1:]
        gx = base[:, 0] + al * (b1 * u[0]) + be * (b2 * v[0])
        gy = base[:, 1] + al * (b1 * u[1]) + be * (b2 * v[1])
        dx, dy = np.diff(gx, axis=1), np.diff(gy, axis=1)
        inv = 1.0 / np.maximum(dx * dx + dy * dy, 1e-30)
        return np.maximum(far2(wx[::4], wy[::4], gx[:, :-1], gy[:, :-1], dx, dy, inv),
                          far2(gx[:, ::4], gy[:, ::4], wx[:-1], wy[:-1], wdx, wdy, winv))
    simple = (off[0], off[-1])
    if float(gaps(np.array([(1.0, 1.0)]))[0]) <= (REL_TOL * top / 2) ** 2:
        return simple                                    # assez fidèle : sans recherche
    starts = (simple, _run_handles(a, off, b, 2))       # deux tours suffisent pour partir
    xs = np.array([((np.asarray(h1, float) - pa) @ u / nu, (np.asarray(h2, float) - pb) @ v / nv)
                   for h1, h2 in starts])
    grid = np.array([(p, q) for p in np.geomspace(0.05, max(hi[0], 0.1), TIGHTEN_LEVELS)
                     for q in np.geomspace(0.05, max(hi[1], 0.1), TIGHTEN_LEVELS)])
    every = np.vstack([xs, np.clip(grid, 0.0, hi)])
    g = gaps(every)
    order = [int(i) for i in np.argsort(g, kind='stable')[:TIGHTEN_STARTS]]
    x, best = every[order], g[order]                     # les meilleurs départs, resserrés ensemble
    step = 0.3 * np.maximum(x, 0.05)
    offs = np.array([(p, q) for p in (-2, -1, 0, 1, 2) for q in (-2, -1, 0, 1, 2) if p or q], float) / 2
    k = len(order)
    for _round in range(TIGHTEN_ROUNDS):
        cand = np.clip(x[:, None, :] + offs[None] * step[:, None, :], 0.0, hi)
        g = gaps(cand.reshape(-1, 2)).reshape(k, -1)
        j = g.argmin(1)
        won = g[np.arange(k), j] < best
        x = np.where(won[:, None], cand[np.arange(k), j], x)
        best = np.where(won, g[np.arange(k), j], best)
        step = step * np.where(won, 0.7, 0.4)[:, None]
    i = int(np.argmin(best))
    if order[i] < len(xs) and np.array_equal(x[i], xs[order[i]]):
        return tuple(starts[order[i]])                   # une poignée de départ, telle quelle
    return (a[0] + x[i, 0] * u[0], a[1] + x[i, 0] * u[1]), (b[0] + x[i, 1] * v[0], b[1] + x[i, 1] * v[1])


def run_gap(s: Segment) -> float:
    """De combien la courbe d'une `RunCubic` s'écarte, au plus, de la courbe de Bézier que dessinent ses points
    affichés (les deux bouts et `off`), dans un sens comme dans l'autre ; 0 pour un autre segment (ses points sont ses
    contrôles). Une mesure, jamais un motif de refus."""
    return _gap(s.p0, s.off, s.p3, s.p1, s.p2) if isinstance(s, RunCubic) else 0.0


def run_segment(a: Point, off, b: Point, left: int | None = None) -> Segment:
    """Le segment de `a` à `b` tiré par les points hors courbe `off`, tous gardés à leur place : aucun → droite ; un →
    conique ; deux → cubique ; plus → `RunCubic`. `left` : combien des premiers sont liés à `a` (les autres à `b`) ;
    sans lui, chacun au plus proche des deux (à égalité, `a`, le point d'avant), le premier toujours à `a` et le
    dernier à `b` : ils donnent les tangentes. Poignées de la cubique : `_tighten` (le calcul simple s'il est assez
    fidèle, sinon l'écart le plus petit au pire sur les deux longueurs de poignées). Les mêmes points donnent toujours
    la même courbe (relue, déplacée). Temps linéaire en le nombre de points, quelques ms."""
    off = tuple(off)
    n = len(off)
    if n < 2:
        flat = not n or min(dist(off[0], a), dist(off[0], b)) <= 1e-9     # confondu avec un bout : il ne tire rien
        return Line(a, b) if flat else Conic(a, off[0], b, 1.0)
    if n == 2:
        return Cubic(a, off[0], off[1], b)
    if left is None:                                     # l'ordre du tracé gardé : ceux de `a`, puis ceux de `b`
        da, db = [dist(q, a) for q in off], [dist(q, b) for q in off]
        sa, sb = [0.0], [0.0]                            # sommes cumulées : la meilleure coupure en un passage
        for x, y in zip(da, reversed(db)):
            sa.append(sa[-1] + x)
            sb.append(sb[-1] + y)
        left = min(range(n - 1, 0, -1), key=lambda m: round(sa[m] + sb[n - m], 9))
    return RunCubic(a, *_tighten(a, off, b), b, off, min(max(left, 1), n - 1))


def _with_off(s: Segment, i: int, q: Point) -> Segment:
    """Le segment dont le point hors courbe `i` (0 le premier, -1 le dernier) va en `q`."""
    off = list(off_points(s))
    off[i] = q
    return run_segment(s.start, off, s.end, s.left) if isinstance(s, RunCubic) else Cubic(s.p0, *off, s.p3)


def _with_start(s: Segment, p: Point, move_handle: bool) -> Segment:
    if isinstance(s, Line):
        return Line(p, s.p1)
    if isinstance(s, RunCubic):
        dx, dy = (p[0] - s.p0[0], p[1] - s.p0[1]) if move_handle else (0.0, 0.0)
        off = [(q[0] + dx, q[1] + dy) if i < s.left else q for i, q in enumerate(s.off)]
        return run_segment(p, off, s.p3, s.left)
    if isinstance(s, Cubic):
        h = s.p1
        if move_handle:
            h = (h[0] + p[0] - s.p0[0], h[1] + p[1] - s.p0[1])
        return Cubic(p, h, s.p2, s.p3)
    return Conic(p, s.p1, s.p2, s.w)


def _with_end(s: Segment, p: Point, move_handle: bool) -> Segment:
    if isinstance(s, Line):
        return Line(s.p0, p)
    if isinstance(s, RunCubic):
        dx, dy = (p[0] - s.p3[0], p[1] - s.p3[1]) if move_handle else (0.0, 0.0)
        off = [q if i < s.left else (q[0] + dx, q[1] + dy) for i, q in enumerate(s.off)]
        return run_segment(s.p0, off, p, s.left)
    if isinstance(s, Cubic):
        h = s.p2
        if move_handle:
            h = (h[0] + p[0] - s.p3[0], h[1] + p[1] - s.p3[1])
        return Cubic(s.p0, s.p1, h, p)
    return Conic(s.p0, s.p1, p, s.w)


def move_node(c: Contour, k: int, p: Point) -> Contour:
    """Déplace le nœud k ; les poignées attachées suivent."""
    segs = list(c.segments)
    i_in, i_out = _seg_in_out(c, k)
    if i_in is not None:
        segs[i_in] = _with_end(segs[i_in], p, True)
    if i_out is not None:
        segs[i_out] = _with_start(segs[i_out], p, True)
    return Contour(segs, c.closed)


def handles(c: Contour) -> list[tuple[int, int, Point]]:
    """Poignées éditables : (segment, numéro, position) — numéro à partir de 1, dans l'ordre du tracé (1 ou 2 ; plus
    sur une `RunCubic`)."""
    return [(i, w, q) for i, s in enumerate(c.segments) for w, q in enumerate(off_points(s), 1)]


def move_handle(c: Contour, seg: int, which: int, p: Point) -> Contour:
    segs = list(c.segments)
    s = segs[seg]
    if isinstance(s, Cubic):
        segs[seg] = _with_off(s, which - 1, p)
    elif isinstance(s, Conic):
        segs[seg] = Conic(s.p0, p, s.p2, s.w)
    return Contour(segs, c.closed)


# --- points hors courbe (poignées) -----------------------------------------------------------
def handle_node(c: Contour, seg: int, which: int) -> int | None:
    """Nœud auquel une poignée de cubique est attachée (celui qu'elle suit
    quand il bouge) ; None pour le contrôle d'une conique (au milieu)."""
    s = c.segments[seg]
    if not isinstance(s, Cubic):
        return None
    a, b = segment_nodes(c, seg)
    return a if which <= (s.left if isinstance(s, RunCubic) else 1) else b


def handle_point(c: Contour, seg: int, which: int) -> Point:
    return off_points(c.segments[seg])[which - 1]


def is_smooth(c: Contour, k: int, tol_deg: float = 2.0) -> bool:
    """Point continu (tangentes alignées) ; False aux bouts d'un contour ouvert."""
    i_in, i_out = _seg_in_out(c, k)
    if i_in is None or i_out is None:
        return False
    a, b = _end_dir(c.segments[i_in]), _start_dir(c.segments[i_out])
    na, nb = math.hypot(*a), math.hypot(*b)
    if na < 1e-12 or nb < 1e-12:
        return False
    cos = (a[0] * b[0] + a[1] * b[1]) / (na * nb)
    return cos >= math.cos(math.radians(tol_deg))


def node_to_off(c: Contour, k: int) -> Contour:
    """Point en courbe → hors courbe (TypeEdit : attribut « Hors courbe ») :
    les deux segments autour du nœud n'en font plus qu'un, qui ne passe plus
    par lui ; deux droites donnent une courbe dont il est le point de
    contrôle. Sans effet aux bouts d'un contour ouvert."""
    i_in, i_out = _seg_in_out(c, k)
    if i_in is None or i_out is None or len(c.segments) < 2:
        return c
    a, b = c.segments[i_in], c.segments[i_out]
    p = node_point(c, k)
    if isinstance(a, Line) and isinstance(b, Line):
        new = Conic(a.p0, p, b.p1, 1.0)
    elif isinstance(a, RunCubic) or isinstance(b, RunCubic):
        new = run_segment(a.start, (*off_points(a), p, *off_points(b)), b.end)
    else:
        ha = a.p1 if isinstance(a, (Cubic, Conic)) else p
        hb = b.p2 if isinstance(b, Cubic) else (b.p1 if isinstance(b, Conic) else p)
        new = Cubic(a.start, ha, hb, b.end)
    segs = list(c.segments)
    if i_out == i_in + 1:
        segs[i_in:i_out + 1] = [new]
        return Contour(segs, c.closed)
    return Contour(segs[1:len(segs) - 1] + [new], c.closed)          # à cheval sur le départ


def handle_to_on(c: Contour, seg: int, which: int) -> Contour:
    """Point hors courbe → en courbe : le tracé passe par lui (le segment est
    coupé en deux à cet endroit)."""
    s = c.segments[seg]
    if isinstance(s, Conic):
        parts = [Line(s.p0, s.p1), Line(s.p1, s.p2)]
    elif isinstance(s, RunCubic):
        q = s.off[which - 1]
        parts = [run_segment(s.p0, s.off[:which - 1], q), run_segment(q, s.off[which:], s.p3)]
    elif isinstance(s, Cubic):
        parts = ([Line(s.p0, s.p1), Conic(s.p1, s.p2, s.p3, 1.0)] if which == 1 else
                 [Conic(s.p0, s.p1, s.p2, 1.0), Line(s.p2, s.p3)])
    else:
        return c
    segs = list(c.segments)
    segs[seg:seg + 1] = parts
    return Contour(segs, c.closed)


def remove_handles(c: Contour, hs) -> Contour:
    """Supprime des points hors courbe, eux seuls : les autres du segment restent à leur place (`run_segment` : une
    cubique qui perd une poignée devient une conique, les deux une droite ; une conique, une droite). Le point qui
    reste seul, confondu avec un bout (poignée rentrée), ne tire plus rien : droite."""
    by_seg: dict[int, set[int]] = {}
    for seg, which in hs:
        by_seg.setdefault(seg, set()).add(which)
    segs = list(c.segments)
    for i, ws in by_seg.items():
        s = segs[i]
        if isinstance(s, (Conic, Cubic)):
            left = sum(1 for w in range(1, s.left + 1) if w not in ws) if isinstance(s, RunCubic) else None
            segs[i] = run_segment(s.start, [q for w, q in enumerate(off_points(s), 1) if w not in ws], s.end, left)
    return Contour(segs, c.closed)


def split_segment(s: Segment, t: float) -> tuple[Segment, Segment]:
    """Coupe un segment au paramètre t (exact pour les trois sortes)."""
    if isinstance(s, Line):
        m = lerp(s.p0, s.p1, t)
        return Line(s.p0, m), Line(m, s.p1)
    if isinstance(s, Cubic):
        p01 = lerp(s.p0, s.p1, t)
        p12 = lerp(s.p1, s.p2, t)
        p23 = lerp(s.p2, s.p3, t)
        a = lerp(p01, p12, t)
        b = lerp(p12, p23, t)
        m = lerp(a, b, t)
        return Cubic(s.p0, p01, a, m), Cubic(m, b, p23, s.p3)
    # conique : de Casteljau en coordonnées homogènes
    w = s.w
    P0 = (s.p0[0], s.p0[1], 1.0)
    P1 = (s.p1[0] * w, s.p1[1] * w, w)
    P2 = (s.p2[0], s.p2[1], 1.0)
    L = lambda a, b: tuple(a[i] + (b[i] - a[i]) * t for i in range(3))
    A = L(P0, P1)
    B = L(P1, P2)
    M = L(A, B)
    cart = lambda q: (q[0] / q[2], q[1] / q[2])
    # renormalisation : poids extrêmes ramenés à 1
    wa = A[2] / math.sqrt(P0[2] * M[2])
    wb = B[2] / math.sqrt(M[2] * P2[2])
    m = cart(M)
    return Conic(s.p0, cart(A), m, wa), Conic(m, cart(B), s.p2, wb)


def insert_node(c: Contour, seg: int, t: float) -> Contour:
    segs = list(c.segments)
    a, b = split_segment(segs[seg], t)
    segs[seg:seg + 1] = [a, b]
    return Contour(segs, c.closed)


def _kept_handle(s: Segment, at_start: bool) -> Point | None:
    """La poignée que garde le segment `s` quand le nœud de son autre bout est supprimé : celle d'une cubique du côté
    de `at_start` (le départ, sinon l'arrivée), qui appartient au nœud qui reste ; None pour une droite, pour une
    conique (son contrôle touche le nœud supprimé : il part avec lui) et pour une poignée confondue avec son nœud."""
    if not isinstance(s, Cubic):
        return None
    h, p = (off_points(s)[0], s.p0) if at_start else (off_points(s)[-1], s.p3)
    return h if dist(h, p) > 1e-9 else None


def _bridge(a: Segment, b: Segment) -> Segment:
    """Le segment qui remplace les segments `a` … `b` dont les nœuds intérieurs sont supprimés, de `a.start` à
    `b.end` : il garde la poignée du nœud d'avant (côté départ de `a`) et celle du nœud d'après (côté arrivée de `b`)
    — aucune → droite ; une → conique (quadratique) ; deux → cubique."""
    ha, hb = _kept_handle(a, True), _kept_handle(b, False)
    if ha is None and hb is None:
        return Line(a.start, b.end)
    if ha is None or hb is None:
        return Conic(a.start, hb if ha is None else ha, b.end, 1.0)
    return Cubic(a.start, ha, hb, b.end)


def _bridge_all(segs: list[Segment]) -> Segment:
    """Comme `_bridge`, mais tous les points hors courbe de la série restent, à leur place et dans l'ordre du tracé,
    chacun lié au plus proche des deux nœuds qui restent (`run_segment`). Seuls manquent ceux qui étaient rentrés dans
    un nœud : ils ne se voyaient pas et ne tiraient rien."""
    a, b = segs[0].start, segs[-1].end
    return run_segment(a, [h for s in segs for h in off_points(s)
                           if min(dist(h, e) for e in (s.start, s.end, a, b)) > 1e-9], b)


def delete_nodes(c: Contour, ks, keep_off: bool = False) -> Contour:
    """Supprime plusieurs nœuds d'un coup, par séries de nœuds consécutifs (en boucle sur un contour fermé, départ
    compris) : chaque série et ses points hors courbe voisins font place à un seul segment, entre le nœud d'avant la
    série et celui d'après, qui garde leurs deux poignées (`_bridge`). Le résultat ne dépend pas de l'ordre. Bouts
    d'un contour ouvert : leurs segments partent en entier. Contour fermé : le segment qui couvre l'ancien premier
    reste en tête (même départ que `delete_node`). Moins de deux nœuds restants : le contour est rendu tel quel.
    `keep_off` : les points hors courbe voisins restent, liés aux nœuds les plus proches (`_bridge_all`) ; seul le bout
    d'un contour ouvert emporte ceux de son segment, qui n'a plus qu'un point. Tous les nœuds choisis partent toujours
    (décision du 17/12) ; temps linéaire en le nombre de points."""
    segs = list(c.segments)
    count = node_count(c)
    sel = {k for k in ks if 0 <= k < count}
    left = [k for k in range(count) if k not in sel]          # les nœuds qui restent
    if not sel or len(left) < 2:
        return c
    if c.closed:                                       # la marche part du segment qui part d'un nœud qui reste
        order = [(left[0] + 1 + i) % len(segs) for i in range(len(segs))]
    else:                                              # les segments entre le premier et le dernier nœud qui restent
        order = list(range(left[0], left[-1]))
    groups, cur = [], []
    for s in order:
        cur.append(s)
        if (s if c.closed else s + 1) not in sel:     # nœud d'arrivée du segment s : il reste, la série se ferme
            groups.append(cur)
            cur = []
    out = [(g, segs[g[0]] if len(g) == 1 else _bridge_all([segs[i] for i in g]) if keep_off
            else _bridge(segs[g[0]], segs[g[-1]])) for g in groups]
    if c.closed:
        i0 = next(i for i, (g, _s) in enumerate(out) if 0 in g)
        out = out[i0:] + out[:i0]
    return Contour([s for _g, s in out], c.closed)


def delete_node(c: Contour, k: int) -> Contour:
    """Supprime le nœud k et ses points hors courbe voisins (demande du 09/12, comme TypeEdit, où un contour est une
    suite de points en et hors courbe) : les poignées qui touchent le nœud — les deux d'une cubique de son côté, le
    contrôle d'une conique — partent avec lui. Les deux segments voisins n'en font plus qu'un, avec les poignées qui
    restent aux deux nœuds voisins (`_bridge`). Bout d'un contour ouvert : son segment part en entier. Moins de deux
    nœuds restants : le contour est rendu tel quel. Plusieurs nœuds : `delete_nodes` (par séries)."""
    segs = list(c.segments)
    n = len(segs)
    if c.closed:
        if n <= 2:
            return c
        i_in, i_out = k, (k + 1) % n
    else:
        if n <= 1:
            return c
        if k == 0:
            return Contour(segs[1:], False)
        if k == n:
            return Contour(segs[:-1], False)
        i_in, i_out = k - 1, k
    a, b = segs[i_in], segs[i_out]
    merged = _bridge(a, b)                             # les poignées des deux nœuds voisins
    if c.closed and i_out == 0:
        segs = [merged] + segs[1:-1]
    else:
        segs[i_in:i_in + 2] = [merged]
    return Contour(segs, c.closed)


def break_at(c: Contour, k: int) -> list[Contour]:
    """Coupe au nœud k : un contour fermé devient ouvert (départ en k),
    un contour ouvert devient deux contours."""
    segs = list(c.segments)
    if c.closed:
        start = (k + 1) % len(segs)
        return [Contour(segs[start:] + segs[:start], False)]
    if k <= 0 or k >= len(segs):
        return [c]
    return [Contour(segs[:k], False), Contour(segs[k:], False)]


def break_many(c: Contour, ks) -> list[Contour]:
    """Coupe à plusieurs nœuds : le contour s'ouvre à chacun."""
    ks = sorted(set(ks))
    if not ks:
        return [c]
    if c.closed:                                        # ouvert d'abord au premier nœud ; les autres se renumérotent
        c = break_at(c, ks[0])[0]
        ks = [k - ks[0] for k in ks[1:]]
    segs = list(c.segments)
    out, prev = [], 0
    for k in ks:
        if 0 < k < len(segs):
            out.append(Contour(segs[prev:k], False))
            prev = k
    out.append(Contour(segs[prev:], False))
    return out


def set_start(c: Contour, k: int) -> Contour:
    """Contour fermé dont le départ passe au nœud k (même forme, même
    sens). Un écart de fermeture est d'abord comblé par une droite."""
    if not c.closed or not c.segments:
        return c
    segs = list(c.segments)
    if dist(segs[-1].end, segs[0].start) > 1e-9:
        segs.append(Line(segs[-1].end, segs[0].start))
    start = (k + 1) % len(segs)
    return Contour(segs[start:] + segs[:start], True)


def join(a: Contour, b: Contour, tol: float = 1e-6) -> Contour | None:
    """Raccorde deux contours ouverts par leurs extrémités les plus proches
    (une droite est ajoutée si elles ne se touchent pas)."""
    if a.closed or b.closed or not a.segments or not b.segments:
        return None
    from .geom import Contour as C
    options = [
        (dist(a.end, b.start), a, b),
        (dist(a.end, b.end), a, b.reversed()),
        (dist(a.start, b.end), b, a),
        (dist(a.start, b.start), a.reversed(), b),
    ]
    d, x, y = min(options, key=lambda o: o[0])
    segs = list(x.segments)
    if d > tol:
        segs.append(Line(x.end, y.start))
    segs += list(y.segments)
    return C(segs, False)


def nearest_on_segment(s: Segment, p: Point, steps: int = 64) -> tuple[float, float]:
    """(t, distance) du point de `s` le plus proche de p (recherche puis
    raffinement)."""
    best_t, best_d = 0.0, float('inf')
    for i in range(steps + 1):
        t = i / steps
        d = dist(s.point(t), p)
        if d < best_d:
            best_t, best_d = t, d
    lo, hi = max(0.0, best_t - 1 / steps), min(1.0, best_t + 1 / steps)
    for _ in range(40):
        m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if dist(s.point(m1), p) < dist(s.point(m2), p):
            hi = m2
        else:
            lo = m1
    t = (lo + hi) / 2
    return t, dist(s.point(t), p)


# --- transformation des segments, nature des nœuds, alignements -------------------

def segment_nodes(c: Contour, i: int) -> tuple[int, int]:
    """Nœuds de départ et d'arrivée du segment i."""
    n = len(c.segments)
    return ((i - 1) % n, i) if c.closed else (i, i + 1)


def segments_between(c: Contour, ks: set[int]) -> list[int]:
    """Segments concernés par une sélection de nœuds : ceux dont les deux
    nœuds sont sélectionnés ; avec un seul nœud, le segment qui en part
    (ou, au bout d'un contour ouvert, celui qui y arrive)."""
    both = [i for i in range(len(c.segments)) if set(segment_nodes(c, i)) <= ks]
    if both or len(ks) != 1:
        return both
    k = next(iter(ks))
    i_in, i_out = _seg_in_out(c, k)
    return [i_out] if i_out is not None else ([i_in] if i_in is not None else [])


def _as_cubic(s: Segment) -> Cubic:
    if isinstance(s, Cubic):
        return s
    if isinstance(s, Line):
        a, b = s.p0, s.p1
        return Cubic(a, lerp(a, b, 1 / 3), lerp(a, b, 2 / 3), b)
    if abs(s.w - 1) < 1e-12:                      # quadratique : élévation de degré exacte
        return Cubic(s.p0, lerp(s.p0, s.p1, 2 / 3), lerp(s.p2, s.p1, 2 / 3), s.p2)
    return s._cubic_guess()                      # arc : poignées le long des tangentes


def to_lines(c: Contour, segs: list[int]) -> Contour:
    """Segments → droites (mêmes extrémités)."""
    out = list(c.segments)
    for i in segs:
        out[i] = Line(out[i].start, out[i].end)
    return Contour(out, c.closed)


def to_curves(c: Contour, segs: list[int]) -> Contour:
    """Segments → courbes de Bézier modifiables (droites : poignées au tiers ;
    arcs : cubique la plus proche)."""
    out = list(c.segments)
    for i in segs:
        out[i] = _as_cubic(out[i])
    return Contour(out, c.closed)


def smooth_node(c: Contour, k: int, symmetric: bool = False) -> Contour:
    """Nœud lisse (poignées alignées) ou symétrique (alignées et de même
    longueur) ; les segments voisins deviennent des courbes au besoin."""
    i_in, i_out = _seg_in_out(c, k)
    if i_in is None or i_out is None:
        return c
    segs = list(c.segments)
    a, b = _as_cubic(segs[i_in]), _as_cubic(segs[i_out])
    p = node_point(c, k)
    ha, hb = off_points(a)[-1], off_points(b)[0]
    u = (p[0] - ha[0], p[1] - ha[1])
    v = (hb[0] - p[0], hb[1] - p[1])
    lu, lv = math.hypot(*u), math.hypot(*v)
    if lu < 1e-12:
        lu = dist(a.p0, p) / 3
        u = (p[0] - a.p0[0], p[1] - a.p0[1])
    if lv < 1e-12:
        lv = dist(p, b.p3) / 3
        v = (b.p3[0] - p[0], b.p3[1] - p[1])
    nu, nv = math.hypot(*u) or 1.0, math.hypot(*v) or 1.0
    dx, dy = u[0] / nu + v[0] / nv, u[1] / nu + v[1] / nv
    nd = math.hypot(dx, dy)
    if nd < 1e-12:                                 # demi-tour : perpendiculaire
        dx, dy, nd = -u[1] / nu, u[0] / nu, 1.0
    dx, dy = dx / nd, dy / nd
    if symmetric:
        lu = lv = (lu + lv) / 2
    segs[i_in] = _with_off(a, -1, (p[0] - dx * lu, p[1] - dy * lu))
    segs[i_out] = _with_off(b, 0, (p[0] + dx * lv, p[1] + dy * lv))
    return Contour(segs, c.closed)


def align_nodes(contours: list[Contour], sel: set[tuple[int, int]], axis: str,
                first: tuple[int, int] | None = None) -> list[Contour]:
    """Aligne les nœuds sélectionnés (contour, nœud) : axis 'h' → même y
    (alignés horizontalement), 'v' → même x ; 'both' → tous au même point
    (moyenne, comme Average). La valeur est celle du nœud `first` s'il est de
    la sélection (TypeEdit : le premier sélectionné), sinon leur moyenne."""
    pts = [node_point(contours[ci], k) for ci, k in sel]
    if len(pts) < 2:
        return list(contours)
    if first is not None and first in sel and axis != 'both':
        mx, my = node_point(contours[first[0]], first[1])
    else:
        mx = sum(q[0] for q in pts) / len(pts)
        my = sum(q[1] for q in pts) / len(pts)
    out = list(contours)
    for ci, k in sorted(sel):
        q = node_point(out[ci], k)
        out[ci] = move_node(out[ci], k, (q[0], my) if axis == 'h' else (mx, q[1]) if axis == 'v' else (mx, my))
    return out


def _turned(p: Point, h: Point, o: Point) -> Point | None:
    """La poignée `o` du nœud `p`, tournée pour rester dans le prolongement de la poignée `h` (longueur gardée)."""
    n, r = dist(p, h), dist(p, o)
    return None if n < 1e-9 else (p[0] + (p[0] - h[0]) * r / n, p[1] + (p[1] - h[1]) * r / n)


def _facing(c: Contour, si: int, w: int) -> tuple[int, int, int] | None:
    """(nœud, segment, numéro) de la poignée d'en face : celle de l'autre côté du nœud lisse dont la poignée (si, w)
    donne la tangente ; None s'il n'y en a pas (angle, bout, droite ou conique d'en face, point du milieu)."""
    k, last = handle_node(c, si, w), len(off_points(c.segments[si]))
    if k is None or w not in (1, last) or not is_smooth(c, k):
        return None
    i_in, i_out = _seg_in_out(c, k)
    o = i_in if w == 1 else i_out
    return (k, o, len(off_points(c.segments[o])) if w == 1 else 1) if isinstance(c.segments[o], Cubic) else None


def align_points(contours: list[Contour], sel, hsel, axis: str, first=None) -> tuple[list[Contour], int]:
    """Aligne des points en courbe (`sel` : contour, nœud) et hors courbe (`hsel` : contour, segment, numéro) : axis 'h'
    → même y, 'v' → même x. La valeur est celle du point `first` (nœud ou poignée) s'il est choisi, sinon la moyenne.
    Des poignées d'un seul et même nœud, choisies sans lui : sur ce nœud (sa tangente devient horizontale ou
    verticale) ; le contrôle d'une conique choisi seul : sur le plus proche de ses deux bouts. Les nœuds d'abord
    (leurs poignées suivent), puis les poignées choisies. La poignée opposée d'un nœud lisse, si elle n'est pas
    choisie, tourne à longueur égale : la tangente reste alignée. Une poignée qui se confondrait avec un bout de son
    segment (elle ne tirerait plus rien) reste en place. Rend (contours, nombre de poignées laissées en place)."""
    out = list(contours)
    live = {ci: {(si, w) for si, w, _h in handles(c)} for ci, c in enumerate(contours)}
    hs = [h for h in sorted(hsel) if (h[1], h[2]) in live.get(h[0], ())]
    if not hs:
        return align_nodes(out, set(sel), axis, first), 0
    i = 1 if axis == 'h' else 0
    ns = sorted(sel)
    val = {k: node_point(contours[k[0]], k[1])[i] for k in ns}
    val.update({h: handle_point(contours[h[0]], h[1], h[2])[i] for h in hs})
    owner = {h: handle_node(contours[h[0]], h[1], h[2]) for h in hs}
    if not ns and len(hs) == 1 and owner[hs[0]] is None:
        ci, si, w = hs[0]
        q = handle_point(contours[ci], si, w)
        base = min((contours[ci].segments[si].start, contours[ci].segments[si].end), key=lambda p: dist(p, q))[i]
    elif not ns and owner[hs[0]] is not None and len({(h[0], owner[h]) for h in hs}) == 1:
        base = node_point(contours[hs[0][0]], owner[hs[0]])[i]
    else:
        base = val[first] if first in val else sum(val.values()) / len(val)
    facing = {h: f for h in hs if (f := _facing(contours[h[0]], h[1], h[2])) and (h[0], *f[1:]) not in hs}
    put = lambda q: (q[0], base) if i else (base, q[1])
    return _put_points(out, {k: put(node_point(contours[k[0]], k[1])) for k in ns},
                       {h: put(handle_point(contours[h[0]], h[1], h[2])) for h in hs}, facing)


def _put_points(contours: list[Contour], goals: dict, hgoals: dict, facing: dict) -> tuple[list[Contour], int]:
    """Pose des points à leur place : les nœuds d'abord (`goals` : {(contour, nœud) : position} ; leurs poignées
    suivent), puis les poignées choisies (`hgoals` : {(contour, segment, numéro) : position}). `facing` : les poignées
    d'en face à tourner avec elles (`_facing`). Rend (contours, nombre de poignées laissées en place : elles se
    confondraient avec un bout de leur segment)."""
    out = list(contours)
    for (ci, k), q in goals.items():
        if dist(q, node_point(out[ci], k)) > 1e-12:
            out[ci] = move_node(out[ci], k, q)
    stuck = 0
    for h, q in hgoals.items():
        ci, si, w = h
        s = out[ci].segments[si]
        if min(dist(q, s.start), dist(q, s.end)) < 1e-6:
            stuck += 1
            continue
        if dist(q, handle_point(out[ci], si, w)) <= 1e-12:
            continue                                     # déjà à sa place : celle d'en face ne tourne pas non plus
        out[ci] = move_handle(out[ci], si, w, q)
        if h in facing:
            k, so, wo = facing[h]
            t = _turned(node_point(out[ci], k), q, handle_point(out[ci], so, wo))
            if t is not None:
                out[ci] = move_handle(out[ci], so, wo, t)
    return out, stuck


def _picked_points(contours: list[Contour], sel, hsel) -> dict:
    """{point choisi : position} : nœuds (contour, nœud) et poignées (contour, segment, numéro) qui existent."""
    at = {(ci, k): node_point(contours[ci], k) for ci, k in sel
          if ci < len(contours) and k < node_count(contours[ci])}
    for ci in {h[0] for h in hsel if h[0] < len(contours)}:
        at.update({(ci, si, w): q for si, w, q in handles(contours[ci]) if (ci, si, w) in hsel})
    return at


def _put_at(contours: list[Contour], at: dict, goals: dict) -> tuple[list[Contour], int]:
    """Les points choisis `at` posés à `goals` (une place à moins de 1e-9 mm : le point ne bouge pas)."""
    goals = {k: at[k] if dist(q, at[k]) < 1e-9 else q for k, q in sorted(goals.items())}
    hs = {k: q for k, q in goals.items() if len(k) == 3}
    facing = {h: f for h in hs if (f := _facing(contours[h[0]], h[1], h[2])) and (h[0], *f[1:]) not in hs}
    return _put_points(contours, {k: q for k, q in goals.items() if len(k) == 2}, hs, facing)


def distribute_points(contours: list[Contour], sel, hsel, axis: str,
                      gap: float | None = None) -> tuple[list[Contour], int]:
    """Répartit des points en courbe (`sel`) et hors courbe (`hsel`) le long de X (axis 'h') ou de Y ('v') : à pas
    égaux entre le premier et le dernier, qui restent en place (`gap` None, au moins trois points), ou `gap` mm de l'un
    au suivant, le premier restant en place (au moins deux). Le premier : le plus à gauche, ou le plus bas. L'autre
    coordonnée ne change pas. Rend (contours, nombre de poignées laissées en place), comme `align_points`."""
    at = _picked_points(contours, sel, hsel)
    i = 0 if axis == 'h' else 1
    order = sorted(at, key=lambda k: (at[k][i], at[k][1 - i], k))
    if len(order) < (3 if gap is None else 2):
        return list(contours), 0
    start, end = at[order[0]][i], at[order[-1]][i]
    step = (end - start) / (len(order) - 1) if gap is None else gap
    goals = {}
    for n, k in enumerate(order):
        v = end if gap is None and n == len(order) - 1 else start + n * step
        goals[k] = (v, at[k][1]) if i == 0 else (at[k][0], v)
    return _put_at(contours, at, goals)


def project_on_line(contours: list[Contour], sel, hsel, a, b) -> tuple[list[Contour], int] | None:
    """Aligne les points choisis sur la droite des points `a` et `b` (des clés de `sel` ou de `hsel`), qui ne bougent
    pas : chaque autre y va à angle droit (projection orthogonale, sans s'arrêter entre les deux). None : `a` et `b`
    sont confondus, ils ne donnent pas de direction. Rend sinon (contours, nombre de poignées laissées en place)."""
    at = _picked_points(contours, sel, hsel)
    p, q = at[a], at[b]
    n = dist(p, q)
    if n < 1e-9:
        return None
    ux, uy = (q[0] - p[0]) / n, (q[1] - p[1]) / n
    goals = {}
    for k, m in at.items():
        t = (m[0] - p[0]) * ux + (m[1] - p[1]) * uy
        goals[k] = m if k in (a, b) else (p[0] + t * ux, p[1] + t * uy)
    return _put_at(contours, at, goals)


# --- commandes du Mode Point de TypeEdit 13 -------------------------------------------
def refine(c: Contour) -> Contour:
    """« Affiner la courbe » : un nouveau point au milieu de chaque segment
    (coupe exacte : le tracé ne change pas)."""
    out: list[Segment] = []
    for s in c.segments:
        out.extend(split_segment(s, 0.5))
    return Contour(out, c.closed)


def portion(c: Contour, a: int, b: int, other: bool = False) -> list[int]:
    """Segments entre les nœuds a et b, dans l'ordre du contour. Ouvert :
    ceux qui les séparent. Fermé : la portion la plus courte (`other` :
    l'autre, comme la touche Tab de TypeEdit)."""
    n = len(c.segments)
    if a == b or not n:
        return []
    if not c.closed:
        a, b = min(a, b), max(a, b)
        return list(range(a, b))
    fwd = [(a + 1 + i) % n for i in range((b - a) % n)]          # de a vers b
    back = [(b + 1 + i) % n for i in range((a - b) % n)]         # de b vers a
    la = sum(c.segments[i].length() for i in fwd)
    lb = sum(c.segments[i].length() for i in back)
    short, long_ = (fwd, back) if la <= lb else (back, fwd)
    return long_ if other else short


def _replace(c: Contour, idx: list[int], new: list[Segment]) -> Contour:
    """Remplace la suite de segments `idx` (consécutifs, éventuellement à
    cheval sur le départ d'un contour fermé) par `new`."""
    segs = list(c.segments)
    if idx == list(range(idx[0], idx[0] + len(idx))):
        segs[idx[0]:idx[0] + len(idx)] = new
        return Contour(segs, c.closed)
    # à cheval sur le départ : le contour repart de la fin de la portion
    keep = [segs[i] for i in range(idx[-1] + 1, idx[0])]
    return Contour(keep + new, c.closed)


def _start_dir(s: Segment) -> tuple[float, float]:
    for q in s.controls()[1:]:
        d = (q[0] - s.start[0], q[1] - s.start[1])
        if math.hypot(*d) > 1e-12:
            return d
    return (0.0, 0.0)


def _end_dir(s: Segment) -> tuple[float, float]:
    for q in reversed(s.controls()[:-1]):
        d = (s.end[0] - q[0], s.end[1] - q[1])
        if math.hypot(*d) > 1e-12:
            return d
    return (0.0, 0.0)


def to_segment(c: Contour, a: int, b: int, other: bool = False) -> Contour:
    """« Transformer en segment » : la portion entre les nœuds a et b
    devient une seule droite."""
    idx = portion(c, a, b, other)
    if not idx:
        return c
    p, q = c.segments[idx[0]].start, c.segments[idx[-1]].end
    return _replace(c, idx, [Line(p, q)])


def to_arc(c: Contour, a: int, b: int, other: bool = False) -> Contour:
    """« Transformer en arc » : la portion entre les nœuds a et b devient
    l'arc de cercle qui passe par ses deux bouts et par son milieu (à mi-
    longueur) ; portion droite (milieu sur la corde) : une droite."""
    from .geom import arc_3points
    idx = portion(c, a, b, other)
    if not idx:
        return c
    pts = []
    for i in idx:
        f = c.segments[i].flatten(0.001) if hasattr(c.segments[i], 'flatten') else [c.segments[i].start,
                                                                                  c.segments[i].end]
        pts.extend(f if not pts else f[1:])
    p, q = c.segments[idx[0]].start, c.segments[idx[-1]].end
    L = sum(math.dist(pts[k], pts[k + 1]) for k in range(len(pts) - 1))
    mid, run = pts[0], 0.0
    for k in range(len(pts) - 1):
        d = math.dist(pts[k], pts[k + 1])
        if run + d >= L / 2 and d > 0:
            t = (L / 2 - run) / d
            mid = (pts[k][0] + (pts[k + 1][0] - pts[k][0]) * t, pts[k][1] + (pts[k + 1][1] - pts[k][1]) * t)
            break
        run += d
    arc = arc_3points(p, mid, q)
    if arc is None or not arc.segments:
        return _replace(c, idx, [Line(p, q)])
    return _replace(c, idx, list(arc.segments))


def to_angle(c: Contour, a: int, b: int, other: bool = False) -> Contour:
    """« Transformer en angle » : la portion entre les nœuds a et b devient
    deux droites qui se rejoignent à l'intersection des tangentes aux deux
    extrémités ; à défaut (tangentes parallèles, divergentes ou sommet trop
    loin), au point de la portion le plus éloigné de la corde. Le sommet
    reste un point modifiable."""
    idx = portion(c, a, b, other)
    if not idx:
        return c
    first, last = c.segments[idx[0]], c.segments[idx[-1]]
    p, q = first.start, last.end
    chord = dist(p, q)
    if chord < 1e-9:
        return c
    (ux, uy), (vx, vy) = _start_dir(first), _end_dir(last)
    apex = None
    det = ux * vy - uy * vx
    if abs(det) > 1e-12 * (math.hypot(ux, uy) * math.hypot(vx, vy) or 1.0):
        # p + s·u = q − t·v  ⇔  s·u + t·v = q − p (Cramer)
        rx, ry = q[0] - p[0], q[1] - p[1]
        s_ = (rx * vy - ry * vx) / det
        t_ = (ux * ry - uy * rx) / det
        nu, nv = math.hypot(ux, uy), math.hypot(vx, vy)
        if s_ > 0 and t_ > 0 and s_ * nu < 4 * chord and t_ * nv < 4 * chord:
            apex = (p[0] + s_ * ux, p[1] + s_ * uy)
    if apex is None:
        best = 0.0
        ex, ey = (q[0] - p[0]) / chord, (q[1] - p[1]) / chord
        for i in idx:
            sg = c.segments[i]
            for k in range(1, 16):
                m = sg.point(k / 16)
                d = abs((m[0] - p[0]) * ey - (m[1] - p[1]) * ex)
                if d > best:
                    best, apex = d, m
            if i != idx[-1]:
                m = sg.end
                d = abs((m[0] - p[0]) * ey - (m[1] - p[1]) * ex)
                if d > best:
                    best, apex = d, m
        if apex is None or best < 1e-9:
            return c                                   # portion droite : déjà un angle plat
    return _replace(c, idx, [Line(p, apex), Line(apex, q)])


# --- projections de points (Mode Point de TypeEdit) -----------------------------------
def _all_segments(c: Contour) -> list[Segment]:
    """Segments du contour, fermeture implicite comprise."""
    segs = list(c.segments)
    if c.closed and segs and dist(segs[-1].end, segs[0].start) > 1e-12:
        segs.append(Line(segs[-1].end, segs[0].start))
    return segs


def _axis_hits(s: Segment, axis: int, target: float, steps: int = 64) -> list[float]:
    """Paramètres t où la coordonnée `axis` du segment vaut `target`
    (droites : exact ; courbes : changements de signe puis dichotomie)."""
    if isinstance(s, Line):
        a, b = s.p0[axis], s.p1[axis]
        if a == b:
            return [] if a != target else [0.0, 1.0]       # segment sur la droite : ses bouts
        t = (target - a) / (b - a)
        return [t] if -1e-12 <= t <= 1 + 1e-12 else []
    f = lambda t: s.point(t)[axis] - target
    out = []
    t0, f0 = 0.0, f(0.0)
    if f0 == 0:
        out.append(0.0)
    for i in range(1, steps + 1):
        t1 = i / steps
        f1 = f(t1)
        if f1 == 0:
            out.append(t1)
        elif f0 * f1 < 0:
            lo, hi, flo = t0, t1, f0
            for _ in range(60):
                m = (lo + hi) / 2
                fm = f(m)
                if (fm < 0) == (flo < 0):
                    lo, flo = m, fm
                else:
                    hi = m
            out.append((lo + hi) / 2)
        t0, f0 = t1, f1
    return out


def project_point(ref: Contour, p: Point, kind: str) -> Point | None:
    """Projection du point p sur le contour `ref` : 'v' verticale (même x),
    'h' horizontale (même y), 'perp' orthogonale (point le plus proche). Pour
    'v' / 'h', l'intersection la plus proche de p ; None s'il n'y en a pas."""
    segs = _all_segments(ref)
    if not segs:
        return None
    if kind == 'perp':
        best = None
        for s in segs:
            t, d = nearest_on_segment(s, p)
            if best is None or d < best[0]:
                best = (d, s.point(t))
        return best[1]
    axis = 0 if kind == 'v' else 1
    other = 1 - axis
    best = None
    for s in segs:
        if isinstance(s, Line) and s.p0[axis] == s.p1[axis] == p[axis]:
            lo, hi = sorted((s.p0[other], s.p1[other]))
            v = min(max(p[other], lo), hi)                 # segment sur la droite : point le plus proche
            q = [0.0, 0.0]
            q[axis], q[other] = p[axis], v
            cands = [tuple(q)]
        else:
            cands = []
            for t in _axis_hits(s, axis, p[axis]):
                q = list(s.point(min(max(t, 0.0), 1.0)))
                q[axis] = p[axis]                          # exactement sur la droite de projection
                cands.append(tuple(q))
        for q in cands:
            d = abs(q[other] - p[other])
            if best is None or d < best[0]:
                best = (d, q)
    return best[1] if best else None


def project_on_guide(axis: str, value: float, p: Point, kind: str) -> Point | None:
    """Projection sur un guide ('h' : y = value ; 'v' : x = value). Une
    projection parallèle au guide n'existe pas (None)."""
    if axis == 'h':
        return None if kind == 'h' else (p[0], value)
    return None if kind == 'v' else (value, p[1])


def project_nodes(contours: list[Contour], sel, fn) -> tuple[list[Contour], int]:
    """Nœuds sélectionnés (contour, nœud) déplacés sur fn(point) (None :
    laissé en place). Rend (contours, nombre de nœuds projetés)."""
    cs = list(contours)
    n = 0
    for ci, k in sorted(sel):
        if ci >= len(cs) or k >= node_count(cs[ci]):
            continue
        p = node_point(cs[ci], k)
        q = fn(p)
        if q is None:
            continue
        if dist(p, q) > 0:
            cs[ci] = move_node(cs[ci], k, q)
        n += 1
    return cs, n
