"""Simulation d'enlèvement de matière (2,5D) : la pièce est une carte de
hauteurs (dessus à Z = 0) ; l'outil (plat, boule, cône) y est imprimé le
long des mouvements en avance. Sert à voir ce que les parcours — calculés
ou importés de TypeEdit — vont graver, avant d'aller à la machine. Contrôles :
porte-outil dans la matière, déplacement rapide dans la matière. Brut 3D
donné plus haut que la pièce (`core.stock3d`) : la matière part de son haut
dans son emprise."""
from __future__ import annotations

import math
import threading
from bisect import bisect_left
from dataclasses import dataclass, field

from . import post_native as _PN
from . import stamp_native as NS
from .advanced import tool_profile
from .model import CamTool, arc_points, split_moves
from ..core import progress


#: diamètre d'outil au-delà duquel l'en-tête est jugé faux (mm) ; les
#: séquences multi-outils de TypeEdit annoncent 1 m
MAX_TOOL = 100.0


@dataclass
class SimResult:
    H: object                       # numpy (ny, nx), mm ; 0 = surface
    x0: float
    y0: float
    res: float
    removed: float = 0.0            # volume enlevé (mm³)
    deepest: float = 0.0            # cote la plus basse (mm)
    warnings: list = field(default_factory=list)
    #: contacts du porte-outil avec la matière : {'tool', 'x', 'y', 'z', 'depth', 'points'}
    collisions: list = field(default_factory=list)
    #: déplacements rapides dans la matière : {'tool', 'x', 'y', 'z', 'depth'}
    rapid_hits: list = field(default_factory=list)
    #: brut (`core.stock3d.StockBox`) : matière jusqu'à son haut dans son emprise ; None : jusqu'à Z 0
    stock: object = None


def stock_top(stock) -> float:
    """Haut de la matière intacte : celui du brut s'il dépasse au-dessus
    de la pièce, sinon Z 0."""
    return max(0.0, float(getattr(stock, 'top', 0.0) or 0.0)) if stock is not None else 0.0


def initial_heights(stock, x0: float, y0: float, res: float, shape):
    """Matière intacte sur la grille : Z 0, et le haut du brut dans son
    emprise quand il dépasse au-dessus de la pièce."""
    import numpy as np
    H = np.zeros(shape)
    top = stock_top(stock)
    if top > 0:
        ny, nx = shape
        xs = x0 + np.arange(nx) * res
        ys = y0 + np.arange(ny) * res
        H[stock.inside(xs[None, :], ys[:, None])] = top
    return H


def stock_of(doc, setup, toolpaths=()):
    """Brut du réglage FAO placé autour de la pièce 3D du dessin, pour des
    parcours de la prise du dessin ; None sans brut, sans pièce 3D, ou si
    un parcours est d'une autre prise (pièce retournée, corps seul : autre
    repère). Sans pièce 3D (ou sans son brut), le brut du dessin 2D (`core.stock2d`, réponse 20 du 14/11) : plaque ou
    contour dessiné, marges, surépaisseur au-dessus de la plaque. La pièce 3D : celle d'où vient le dessin, et celles
    des fichiers choisis dans les opérations, chacune avec son brut (26/12 : celui de la première seulement)."""
    from ..core import stock2d, stock3d
    if doc is None:
        return None
    s3, s2 = stock3d.of_setup(setup).active(), stock2d.of_setup(setup).active()
    if not (s3 or s2):
        return None
    from ..core import workspace as WS
    ops = {op.id: op for op in getattr(setup, 'operations', [])}
    for tp in toolpaths:
        op = ops.get(tp.op_id)
        if op is not None and WS.op_setup(op, doc) != ('', -1):   # '+Z' écrit = la face du dessin
            return None
    if s3:
        from . import mill3d
        from .model import Operation
        used = [ops.get(tp.op_id) for tp in toolpaths] or [o for o in ops.values() if o.enabled]
        parts = {'': Operation(kind='surface3d')}        # la pièce d'où vient le dessin, puis les fichiers choisis
        for op in used:
            if op is not None and op.kind.endswith('3d') and op.model_path and WS.op_setup(op, doc) == ('', -1):
                parts.setdefault(op.model_path, op)
        box = stock3d.box_around(doc, setup, [mill3d.op_model(doc, op) for op in parts.values()])
        if box is not None:
            return box
    if s2 and any(getattr(tp, 'stock', None) for tp in toolpaths):   # programme relu avec son brut : le sien
        return None
    return stock2d.box_for(doc, setup) if s2 else None


#: tolérance de contact du porte-outil (mm)
HOLDER_TOL = 0.01
#: pénétration tolérée d'un déplacement rapide dans la matière (mm)
RAPID_TOL = 0.02


def _rapid_hit(H, a, b, tool: CamTool, r: float, x0: float, y0: float, res: float, top: float = 0.0):
    """Plus forte pénétration (mm) de l'outil (profil compris) dans la
    matière H le long du déplacement rapide a → b, et le point ; (0, None)
    si l'outil reste dans le vide (au-dessus de `top`, haut de la matière)."""
    import numpy as np
    ny, nx = H.shape
    n = max(2, int(math.ceil(math.dist(a, b) / res)) + 1)
    worst, at = 0.0, None
    for t in np.linspace(0.0, 1.0, n):
        x, y, z = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)
        if z >= top:
            continue                                     # au-dessus de la matière
        i0, i1 = max(0, int(math.floor((x - r - x0) / res))), min(nx - 1, int(math.ceil((x + r - x0) / res)))
        j0, j1 = max(0, int(math.floor((y - r - y0) / res))), min(ny - 1, int(math.ceil((y + r - y0) / res)))
        if i1 < i0 or j1 < j0:
            continue
        X, Y = np.meshgrid(x0 + np.arange(i0, i1 + 1) * res - x, y0 + np.arange(j0, j1 + 1) * res - y)
        d = np.hypot(X, Y)
        disk = d <= r + 1e-9
        if not disk.any():
            continue
        prof = tool_profile(tool, d[disk])
        prof = np.where(np.isfinite(prof), prof, 0.0)
        pen = float((H[j0:j1 + 1, i0:i1 + 1][disk] - (z + prof)).max())
        if pen > worst:
            worst, at = pen, (float(x), float(y), float(z))
    return worst, at


def _holder_hit(H, x: float, y: float, z_holder: float, radius: float, x0: float, y0: float, res: float) -> float:
    """Pénétration (mm, 0 si aucune) du disque du porte-outil, de rayon
    `radius` à la cote `z_holder`, dans la matière restante H."""
    import numpy as np
    ny, nx = H.shape
    i0 = max(0, int(math.floor((x - radius - x0) / res)))
    i1 = min(nx - 1, int(math.ceil((x + radius - x0) / res)))
    j0 = max(0, int(math.floor((y - radius - y0) / res)))
    j1 = min(ny - 1, int(math.ceil((y + radius - y0) / res)))
    if i1 < i0 or j1 < j0:
        return 0.0
    X, Y = np.meshgrid(x0 + np.arange(i0, i1 + 1) * res - x, y0 + np.arange(j0, j1 + 1) * res - y)
    disk = X * X + Y * Y <= radius * radius
    if not disk.any():
        return 0.0
    top = float(H[j0:j1 + 1, i0:i1 + 1][disk].max())
    return max(0.0, top - z_holder - HOLDER_TOL)


def _chunks(L: float, radius: float, res: float) -> list:
    """Le trait de longueur `L` en tronçons, pour que la fenêtre de chacun reste petite (trait en biais)."""
    n = max(1, int(math.ceil(L / max(4 * radius, 64 * res))))
    return [(L * k / n, L * (k + 1) / n) for k in range(n)]


def _capsule_max(H, a, b, radius: float, x0: float, y0: float, res: float, above: float) -> float:
    """La plus haute matière à `radius` au plus du trait a → b (XY) : exacte au-dessus de `above`, sinon `above`.
    Rangée par rangée : le balayage d'un disque est convexe, chaque rangée n'en a qu'un intervalle."""
    import numpy as np
    ny, nx = H.shape
    i0 = max(0, int(math.floor((min(a[0], b[0]) - radius - x0) / res)))
    i1 = min(nx - 1, int(math.ceil((max(a[0], b[0]) + radius - x0) / res)))
    j0 = max(0, int(math.floor((min(a[1], b[1]) - radius - y0) / res)))
    j1 = min(ny - 1, int(math.ceil((max(a[1], b[1]) + radius - y0) / res)))
    if i1 < i0 or j1 < j0:
        return above
    sub = H[j0:j1 + 1, i0:i1 + 1]
    if float(sub.max()) <= above:                        # rien d'assez haut dans toute la fenêtre (presque toujours)
        return above
    Y = y0 + np.arange(j0, j1 + 1) * res
    lo, hi = np.full(len(Y), np.inf), np.full(len(Y), -np.inf)
    for c in (a, b):                                     # les deux disques des bouts
        h2 = radius * radius - (Y - c[1]) ** 2
        h = np.sqrt(np.maximum(h2, 0.0))
        lo = np.where(h2 >= 0, np.minimum(lo, c[0] - h), lo)
        hi = np.where(h2 >= 0, np.maximum(hi, c[0] + h), hi)
    vx, vy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(vx, vy)
    if abs(vy) > 1e-12 * max(1.0, L):                    # les deux bords droits entre eux
        for side in (radius, -radius):
            px, py = a[0] - vy / L * side, a[1] + vx / L * side
            t = (Y - py) / vy
            x = px + vx * t
            on = (t >= 0) & (t <= 1)
            lo, hi = np.where(on, np.minimum(lo, x), lo), np.where(on, np.maximum(hi, x), hi)
    ok = lo <= hi
    k0 = np.maximum(np.ceil((lo[ok] - x0) / res - 1e-9), i0).astype(np.int64) - i0
    k1 = np.minimum(np.floor((hi[ok] - x0) / res + 1e-9), i1).astype(np.int64) - i0
    J = np.flatnonzero(ok)[k0 <= k1]
    k0, k1 = k0[k0 <= k1], k1[k0 <= k1]
    if not len(J):
        return above
    w = sub.shape[1]
    flat = np.full((sub.shape[0], w + 1), -np.inf)       # une colonne de garde : chaque intervalle a une fin
    flat[:, :w] = sub
    at = np.empty(2 * len(J), dtype=np.int64)
    at[0::2], at[1::2] = J * (w + 1) + k0, J * (w + 1) + k1 + 1
    return max(above, float(np.maximum.reduceat(flat.ravel(), at)[0::2].max()))


def _holder_cells(H, a, b, so: float, radius: float, cut: float, x0: float, y0: float, res: float) -> tuple:
    """(pénétration, point de l'outil) du porte-outil dans la matière H le long du trait a → b, cellule par cellule :
    chacune est sous le disque d'un point t1 à un point t2 du trait, et le Z y est le plus bas à l'un des deux. `cut` :
    rayon de l'outil qui coupe pendant ce trait (H d'avant lui) ; une cellule ne compte que jusqu'à ce qu'il
    l'atteigne. 0 : H telle quelle."""
    import numpy as np
    ny, nx = H.shape
    vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    L = math.hypot(vx, vy)
    worst, where = 0.0, None
    if L < 1e-9:                                         # vertical : au plus bas (rien d'autre que le bout à voir)
        low = a if a[2] < b[2] else b
        return _holder_hit(H, low[0], low[1], low[2] + so, radius, x0, y0, res), tuple(low)
    ux, uy = vx / L, vy / L
    for c0, c1 in _chunks(L, radius, res):
        px, qx = sorted((a[0] + ux * c0, a[0] + ux * c1))
        py, qy = sorted((a[1] + uy * c0, a[1] + uy * c1))
        i0 = max(0, int(math.floor((px - radius - x0) / res)))
        i1 = min(nx - 1, int(math.ceil((qx + radius - x0) / res)))
        j0 = max(0, int(math.floor((py - radius - y0) / res)))
        j1 = min(ny - 1, int(math.ceil((qy + radius - y0) / res)))
        if i1 < i0 or j1 < j0:
            continue
        sub = H[j0:j1 + 1, i0:i1 + 1]
        J, I = np.nonzero(sub > min(a[2], b[2]) + so + HOLDER_TOL)         # les seules qui puissent toucher
        if not len(J):
            continue
        h = sub[J, I]
        X, Y = x0 + (I + i0) * res - a[0], y0 + (J + j0) * res - a[1]
        u, d2 = X * ux + Y * uy, (X * uy - Y * ux) ** 2
        half = np.sqrt(np.maximum(radius * radius - d2, 0.0))
        t1, t2 = np.maximum(u - half, c0), np.minimum(u + half, c1)
        ok = (d2 <= radius * radius) & (t1 <= t2)
        if cut > 0:                                      # l'outil l'atteint en `u − demi-corde` : coupée ensuite
            under = d2 < cut * cut
            first = u - np.sqrt(np.maximum(cut * cut - d2, 0.0))
            t2 = np.where(under, np.minimum(t2, first), t2)
            ok &= ~under | ((first > 0) & (t1 <= t2))
        if not ok.any():
            continue
        t = (t2 if vz < 0 else t1)[ok]
        pen = h[ok] - (a[2] + vz * t / L + so) - HOLDER_TOL
        k = int(np.argmax(pen))
        if pen[k] > worst:
            t = float(t[pen >= pen[k] - 1e-12].min())    # le premier point aussi profond
            worst, where = float(pen[k]), (a[0] + ux * t, a[1] + uy * t, a[2] + vz * t / L)
    return worst, where


def _in_rows(moves, reach) -> bool:
    """Les coupes de ces mouvements peuvent-elles être imprimées par paquets (`_cut_run`) ?"""
    return NS.NATIVE is not None and hasattr(reach, 'many') and _PN.ready() and type(moves) is list \
        and all(getattr(m, 'cut', None) is None for m in moves)


def _cut_run(H, moves, i: int, prev, tool: CamTool, reach, x0: float, y0: float, res: float, top: float) -> int:
    """Imprime les coupes qui se suivent dès `moves[i]`, parties de `prev`, comme une à une (le minimum ne dépend pas de
    l'ordre) ; rend le rang d'après, ou `i` : à faire une à une (suite courte, ou que le moteur ne prend pas)."""
    if i + 8 >= len(moves) or moves[i].kind == 'rapid' or moves[i + 8].kind == 'rapid':
        return i
    got = _PN.cut_rows(moves, i, prev, top, res / 2)
    if got is None:
        return i
    _stamp_rows(H, got[1], tool, reach, x0, y0, res, top)
    return got[0]


class _Holder:
    """Contrôle du porte-outil (dépassement `so`, rayon `rh`) d'un parcours : tout le long de chaque mouvement, rapides
    et arcs compris, sur la matière qui reste au moment où il passe. `flush` met la carte à jour : demandé seulement
    quand un contact est possible (la matière ne fait que baisser : une carte en retard est un majorant)."""

    def __init__(self, H, so: float, rh: float, r: float, x0: float, y0: float, res: float, top: float, flush):
        self.H, self.so, self.rh, self.r = H, so, rh, r
        self.grid, self.top, self.flush = (x0, y0, res), top, flush
        self.last = None                                 # (point, pénétration) du dernier contrôle, sans coupe depuis

    def _flat(self, pts) -> tuple:
        """Traits à plat : la plus haute matière sous le disque balayé. Le porte-outil, plus large que l'outil, passe le
        premier sur toute cellule : la matière d'avant le mouvement est la bonne, ce que l'outil coupe compris."""
        floor = pts[0][2] + self.so + HOLDER_TOL
        if floor >= self.top:
            return 0.0, None
        parts = []
        for a, b in zip(pts, pts[1:]):
            n = _chunks(math.hypot(b[0] - a[0], b[1] - a[1]), self.rh, self.grid[2])
            L = n[-1][1]
            if L < 1e-9:
                parts.append((a, b))
                continue
            parts += [tuple(tuple(a[c] + (b[c] - a[c]) * t / L for c in range(3)) for t in ab) for ab in n]
        late = [p for p in parts if _capsule_max(self.H, *p, self.rh, *self.grid, floor) > floor]
        if not late:
            return 0.0, None
        self.flush()
        worst, at = 0.0, None
        for p in late:
            pen = _capsule_max(self.H, *p, self.rh, *self.grid, floor) - floor
            if pen > worst + 1e-12:
                worst, at = pen, p
        if worst <= 0:
            return 0.0, None
        pen, where = _holder_cells(self.H, *at, self.so, self.rh, 0.0, *self.grid)
        return worst, where or at[1]

    def end(self, p) -> tuple:
        """Au point `p` seulement, la matière à jour (le contrôle d'avant le 20/12)."""
        z = p[2] + self.so
        if z >= self.top:
            return 0.0, None
        if self.last is None or self.last[0] != p:       # (le départ d'un mouvement : le bout de celui d'avant)
            self.flush()
            self.last = p, _holder_hit(self.H, p[0], p[1], z, self.rh, *self.grid)
        return self.last[1], p

    def _ceiling(self, pts) -> float:
        """Un majorant de la pénétration le long de `pts` : la plus haute matière des fenêtres autour des traits."""
        x0, y0, res = self.grid
        ny, nx = self.H.shape
        z, high = min(p[2] for p in pts) + self.so + HOLDER_TOL, -math.inf
        for a, b in zip(pts, pts[1:]):
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            for c0, c1 in _chunks(L, self.rh, res):
                xs, ys = ([a[k] + (b[k] - a[k]) * (c / L if L > 0 else 0.0) for c in (c0, c1)] for k in (0, 1))
                i0, i1 = int((min(xs) - self.rh - x0) / res) - 1, int((max(xs) + self.rh - x0) / res) + 2
                j0, j1 = int((min(ys) - self.rh - y0) / res) - 1, int((max(ys) + self.rh - y0) / res) + 2
                part = self.H[max(0, j0):max(0, min(ny, j1)), max(0, i0):max(0, min(nx, i1))]
                if part.size:
                    high = max(high, float(part.max()))
                    if high >= self.top:                 # du brut intact : rien de plus haut à chercher
                        return high - z
        return high - z

    def path(self, pts, cuts: bool, stamp, known: float = 0.0) -> tuple:
        """(pénétration, point de l'outil) le long des points `pts` d'un mouvement, imprimé par `stamp(a, b)` s'il
        coupe (`cuts`). À égalité, le bout du mouvement. `known` : la profondeur de l'avis en cours (0 : aucun) ; s'il
        touche encore au départ et ne peut aller plus bas de 0,01 mm, les deux bouts suffisent."""
        flat = all(abs(p[2] - pts[0][2]) <= 1e-9 for p in pts)
        most = min(p[2] for p in pts) + self.so + HOLDER_TOL < self.top and self._ceiling(pts) or 0.0
        if most <= 0 or (known > 0 and most <= known + HOLDER_TOL and not (flat and cuts and self.rh <= self.r)):
            hit = self.end(pts[0]) if most > 0 else (0.0, None)
            if most <= 0 or hit[0] > 0:
                if cuts:
                    self.last = None
                    for a, b in zip(pts, pts[1:]):
                        stamp(a, b)
                last = self.end(pts[-1]) if most > 0 else hit
                return last if last[0] >= hit[0] else hit
        if flat:
            if cuts and self.rh <= self.r:               # porte-outil caché par l'outil : tout y est déjà coupé
                best = (0.0, None)
            else:
                best = self._flat(pts)
            if cuts:
                self.last = None
                for a, b in zip(pts, pts[1:]):
                    stamp(a, b)
            if best[0] <= 0 and not (cuts and self.rh <= self.r):
                return best
        else:
            # en pente : chaque cellule jusqu'à ce que l'outil l'atteigne. Coupée, elle n'est vue qu'au bout : la carte
            # y est imprimée à la cote du point le plus proche du trait, trop haute sous un outil qui descend
            best = (0.0, None)
            for a, b in zip(pts, pts[1:]):
                if min(a[2], b[2]) + self.so < self.top and math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-9:
                    how = (a, b, self.so, self.rh, self.r if cuts else 0.0, *self.grid)
                    if _holder_cells(self.H, *how)[0] > 0:             # carte peut-être en retard : à refaire à jour
                        self.flush()
                        got = _holder_cells(self.H, *how)
                        best = got if got[0] > best[0] else best
                if cuts:
                    self.last = None
                    stamp(a, b)
        last = self.end(pts[-1])
        return last if last[0] >= best[0] - 1e-9 else best


def _stamp_segment(H, a, b, tool: CamTool, r: float, x0: float, y0: float, res: float, top: float = 0.0) -> None:
    """Creuse dans H la trace de l'outil sur le segment a → b (pointe à la
    cote du point le plus proche de chaque nœud de la grille ; segment
    vertical, plongée : à sa cote la plus basse)."""
    if a[2] >= top and b[2] >= top:
        return
    if NS.NATIVE is not None and NS.stamp_segment(H, a, b, tool, r, x0, y0, res, top):
        return                                           # moteur natif : le même calcul, au bit près
    import numpy as np
    ny, nx = H.shape
    i0 = max(0, int(math.floor((min(a[0], b[0]) - r - x0) / res)))
    i1 = min(nx - 1, int(math.ceil((max(a[0], b[0]) + r - x0) / res)))
    j0 = max(0, int(math.floor((min(a[1], b[1]) - r - y0) / res)))
    j1 = min(ny - 1, int(math.ceil((max(a[1], b[1]) + r - y0) / res)))
    if i1 < i0 or j1 < j0:
        return
    X = x0 + np.arange(i0, i1 + 1) * res
    Y = (y0 + np.arange(j0, j1 + 1) * res)[:, None]
    vx, vy = b[0] - a[0], b[1] - a[1]
    L2 = vx * vx + vy * vy
    if L2 > 1e-18:
        t = np.clip(((X - a[0]) * vx + (Y - a[1]) * vy) / L2, 0.0, 1.0)
    else:                                                # plongée verticale : l'outil descend jusqu'au bas du segment
        t = np.full((len(Y), len(X)), 1.0 if b[2] < a[2] else 0.0)
    d = np.hypot(X - (a[0] + t * vx), Y - (a[1] + t * vy))
    z = a[2] + t * (b[2] - a[2])
    sub = H[j0:j1 + 1, i0:i1 + 1]
    np.minimum(sub, z + tool_profile(tool, d), out=sub)


#: segments traités d'un coup (fenêtres empilées) ; au-delà de cette largeur de
#: fenêtre (cellules), un segment est imprimé seul (long déplacement en avance)
BATCH = 2048
MAX_WINDOW = 24


def _stamp_batch(H, segs, tool: CamTool, r: float, x0: float, y0: float, res: float) -> None:
    """Même calcul que `_stamp_segment`, pour une pile de segments courts :
    les fenêtres (toutes de la taille de la plus grande) sont empilées en
    un tableau (K, w, w) traité d'un coup — mille fois moins d'appels numpy,
    résultat identique au bit près (mêmes opérations, cellule par cellule)."""
    if NS.NATIVE is not None and NS.stamp_many(H, segs, tool, r, x0, y0, res):
        return                                                  # moteur natif : le même calcul, au bit près
    import numpy as np
    S = np.asarray(segs, dtype=float)                           # (K, 6) : ax ay az bx by bz [r]
    if S.shape[1] == 7:                                         # rayon de coupe propre à chaque segment
        r = S[:, 6]
        S = S[:, :6]
    ny, nx = H.shape
    A, B = S[:, :3], S[:, 3:]
    i0 = np.maximum(0, np.floor((np.minimum(A[:, 0], B[:, 0]) - r - x0) / res).astype(int))
    i1 = np.minimum(nx - 1, np.ceil((np.maximum(A[:, 0], B[:, 0]) + r - x0) / res).astype(int))
    j0 = np.maximum(0, np.floor((np.minimum(A[:, 1], B[:, 1]) - r - y0) / res).astype(int))
    j1 = np.minimum(ny - 1, np.ceil((np.maximum(A[:, 1], B[:, 1]) + r - y0) / res).astype(int))
    keep = (i1 >= i0) & (j1 >= j0)
    if not keep.any():
        return
    A, B, i0, i1, j0, j1 = A[keep], B[keep], i0[keep], i1[keep], j0[keep], j1[keep]
    w = int(max((i1 - i0).max(), (j1 - j0).max())) + 1
    k = np.arange(w)
    I = np.minimum(i0[:, None] + k[None, :], nx - 1)                       # (K, w)
    J = np.minimum(j0[:, None] + k[None, :], ny - 1)
    X = (x0 + I * res)[:, None, :]                                          # (K, 1, w)
    Y = (y0 + J * res)[:, :, None]                                          # (K, w, 1)
    ax, ay, az = A[:, 0, None, None], A[:, 1, None, None], A[:, 2, None, None]
    vx, vy, vz = (B - A)[:, 0, None, None], (B - A)[:, 1, None, None], (B - A)[:, 2, None, None]
    L2 = vx * vx + vy * vy
    with np.errstate(divide='ignore', invalid='ignore'):           # plongée verticale : jusqu'au bas du segment
        t = np.where(L2 > 1e-18, np.clip(((X - ax) * vx + (Y - ay) * vy) / L2, 0.0, 1.0), np.where(vz < 0, 1.0, 0.0))
    d = np.hypot(X - (ax + t * vx), Y - (ay + t * vy))
    z = az + t * vz + tool_profile(tool, d)
    valid = (k[None, :, None] <= (j1 - j0)[:, None, None]) & (k[None, None, :] <= (i1 - i0)[:, None, None])
    z = np.where(valid, z, np.inf)
    JJ = np.broadcast_to(J[:, :, None], z.shape)
    II = np.broadcast_to(I[:, None, :], z.shape)
    m = np.isfinite(z)
    np.minimum.at(H, (JJ[m], II[m]), z[m])


#: classes de largeur de fenêtre (cellules) : un lot n'empile que des fenêtres voisines
WINDOWS = (6, 10, 16, MAX_WINDOW)


def cut_radius_of(tool: CamTool, r: float, res: float):
    """Rayon où l'outil touche encore la matière à une profondeur donnée :
    fonction profondeur (≥ 0) → rayon (≤ r). Au-delà, la surface de l'outil
    est au-dessus de la pièce (cote ≥ 0) : une fraise conique de 6 mm qui
    grave à 0,2 mm ne creuse que dans 0,17 mm — la fenêtre de calcul suit
    ce rayon, pas celui de l'outil (même résultat, bien moins de cellules)."""
    import numpy as np
    from .advanced import tool_profile
    ds = np.linspace(0.0, r, 1025)
    prof = np.maximum.accumulate(tool_profile(tool, ds))
    step = ds[1] - ds[0] if len(ds) > 1 else r
    steps = prof.tolist()
    radii = np.minimum(r, ds + step + res).tolist()      # le rayon rendu à chaque cran, d'avance

    def at(depth: float) -> float:
        k = bisect_left(steps, depth) if depth == depth else len(steps)
        return r if k >= len(steps) else radii[k]

    def many(depths):
        """Le même rayon pour un tableau de profondeurs (mêmes opérations, d'un coup)."""
        k = np.searchsorted(prof, np.asarray(depths, dtype=float), side='left')
        out = np.full(k.shape, r, dtype=float)
        ok = k < len(ds)
        out[ok] = np.minimum(r, ds[k[ok]] + step + res)
        return out
    at.many = many
    at.table = steps, radii, r                           # (moteur natif : `stamp_native.reach_of`)
    return at


#: clé des longs segments en attente du moteur natif dans les lots (`_stamp_long`, `_flush`)
LONG = 0
#: longs segments imprimés d'un coup par le moteur natif (partagés entre les cœurs)
LONG_BATCH = 16384


def _stamp_long(H, batches: dict, a, b, tool: CamTool, r: float, x0: float, y0: float, res: float,
                top: float = 0.0) -> None:
    """Segment trop long pour un lot : imprimé tout de suite (`_stamp_segment`) ou, avec le moteur natif, mis en
    attente dans `batches` et imprimé à `_flush` avec les autres (le minimum ne dépend pas de l'ordre : même carte)."""
    if NS.NATIVE is None:
        _stamp_segment(H, a, b, tool, r, x0, y0, res, top)
        return
    if a[2] >= top and b[2] >= top:
        return
    batch = batches.setdefault(LONG, [])
    batch.append((a[0], a[1], a[2], b[0], b[1], b[2], r))
    if len(batch) >= LONG_BATCH:
        _stamp_longs(H, batch, tool, x0, y0, res)
        batch.clear()


def _stamp_longs(H, segs, tool: CamTool, x0: float, y0: float, res: float) -> None:
    """Les longs segments en attente (`_stamp_long`), chacun comme `_stamp_segment` (en numpy si le moteur natif
    manque ou ne sait pas lire la carte)."""
    if NS.NATIVE is None or not NS.stamp_many(H, segs, tool, 0.0, x0, y0, res, NS.SEGMENT):
        for s in segs:
            _stamp_segment(H, s[:3], s[3:6], tool, s[6], x0, y0, res, math.inf)


def _stamp_rows(H, rows, tool: CamTool, reach, x0: float, y0: float, res: float, top: float) -> None:
    """Des segments (n, 6) d'un coup, comme un à un par les lots et `_stamp_long` : chacun au rayon de sa profondeur sous
    `top` (`reach` : `cut_radius_of`). Moteur natif seulement."""
    import numpy as np
    if not len(rows):
        return
    rc = reach.many(top - np.minimum(rows[:, 2], rows[:, 5]))
    span = np.maximum(np.abs(rows[:, 3] - rows[:, 0]), np.abs(rows[:, 4] - rows[:, 1])) + 2 * rc
    rows = np.column_stack([rows, rc])
    far = span > MAX_WINDOW * res
    if not far.all():
        _stamp_batch(H, rows[~far], tool, 0.0, x0, y0, res)
    if far.any():
        _stamp_longs(H, rows[far], tool, x0, y0, res)


def _flush(H, batches: dict, tool: CamTool, r: float, x0: float, y0: float, res: float) -> None:
    for w, batch in batches.items():
        if batch:
            if w == LONG:
                _stamp_longs(H, batch, tool, x0, y0, res)
            else:
                _stamp_batch(H, batch, tool, r, x0, y0, res)
            batch.clear()


#: simulations gardées pour la séance, en octets de cartes au plus (les plus anciennes partent d'abord)
SIM_CACHE_BYTES = 512 * 1024 * 1024
_SIM_CACHE: dict = {}
_SIM_LOCK = threading.Lock()        # une simulation annulée finit en arrière-plan : même mémoire que la suivante


def trim_cache() -> None:
    """Les plus anciennes simulations gardées partent, jusqu'à `SIM_CACHE_BYTES`."""
    with _SIM_LOCK:
        while _SIM_CACHE and sum(x.H.nbytes for x in _SIM_CACHE.values()) > SIM_CACHE_BYTES:
            _SIM_CACHE.pop(next(iter(_SIM_CACHE)))


def clear_cache() -> None:
    with _SIM_LOCK:
        _SIM_CACHE.clear()


def cache_used() -> int:
    """Octets des cartes gardées."""
    with _SIM_LOCK:
        return sum(x.H.nbytes for x in _SIM_CACHE.values())


def _sim_key(toolpaths, setup, res, margin, max_cells, stock=None):
    """Empreinte de ce que lit la simulation : mouvements (contenu, pas
    l'identité : une retouche garde l'identifiant du parcours), outils et
    machine du réglage, grille."""
    import hashlib
    import numpy as np
    from .strategies import _setup_signature
    sig = _setup_signature(setup)
    if sig is None:
        return None
    h = hashlib.blake2b(digest_size=20)
    h.update(sig.encode())
    h.update(repr((res, margin, max_cells, stock)).encode())
    for tp in toolpaths:
        if not tp.moves:
            continue
        h.update(str(tp.tool_id).encode())
        h.update(''.join(m.kind[0] + m.kind[-1] for m in tp.moves).encode())
        h.update(np.array([(m.x, m.y, m.z, m.cx, m.cy) for m in tp.moves], dtype=float).tobytes())
    return h.hexdigest()


def _sim_copy(sim: SimResult) -> SimResult:
    import copy
    out = copy.copy(sim)
    out.H = sim.H.copy()
    out.warnings = list(sim.warnings)
    out.collisions = [dict(e) for e in sim.collisions]
    out.rapid_hits = [dict(e) for e in sim.rapid_hits]
    return out


def simulate(toolpaths, setup, *, res: float | None = None, margin: float = 2.0,
             max_cells: int = 2_000_000, stock=None) -> SimResult:
    """Matière laissée par les parcours (carte des hauteurs) ; `stock` :
    brut placé (`stock_of`), la matière part de son haut. La même
    simulation demandée à nouveau (vue 3D rouverte, source rechoisie) est
    reprise de la mémoire."""
    key = _sim_key(toolpaths, setup, res, margin, max_cells, stock)
    with _SIM_LOCK:
        hit = _SIM_CACHE.pop(key, None) if key is not None else None
        if hit is not None:
            _SIM_CACHE[key] = hit                         # le plus récent en dernier
    if hit is not None:
        return _sim_copy(hit)
    sim = _simulate(toolpaths, setup, res=res, margin=margin, max_cells=max_cells, stock=stock)
    if key is not None and sim.H.nbytes <= SIM_CACHE_BYTES:
        kept = _sim_copy(sim)
        with _SIM_LOCK:
            _SIM_CACHE[key] = kept
        trim_cache()
    return sim


def _simulate(toolpaths, setup, *, res: float | None = None, margin: float = 2.0,
              max_cells: int = 2_000_000, stock=None) -> SimResult:
    import numpy as np
    feeds = [tp for tp in toolpaths if tp.moves]
    boxes = [tp.bbox(arcs=True) for tp in feeds]
    if not boxes:
        return SimResult(np.zeros((1, 1)), 0.0, 0.0, 1.0, warnings=['aucun parcours'])
    x0 = min(b[0] for b in boxes) - margin
    y0 = min(b[1] for b in boxes) - margin
    x1 = max(b[3] for b in boxes) + margin
    y1 = max(b[4] for b in boxes) + margin
    if res is None:
        res = max(math.sqrt((x1 - x0) * (y1 - y0) / max_cells), 0.01)
    nx, ny = int(math.ceil((x1 - x0) / res)) + 1, int(math.ceil((y1 - y0) / res)) + 1
    top = stock_top(stock)                                 # haut de la matière (brut au-dessus de la pièce)
    H = initial_heights(stock, x0, y0, res, (ny, nx))
    H0 = H.copy() if top > 0 else None
    out = SimResult(H, x0, y0, res, stock=stock)
    total = sum(len(tp.moves) for tp in feeds) or 1
    done = 0
    for tp in feeds:
        tool = setup.tool(tp.tool_id) or CamTool(diameter=0.2)
        if tool.kind == 'laser':
            tool = CamTool(diameter=max(tool.diameter, res))
        tool = drill_cone(tool)
        if tool.kind not in ('boule', 'conique'):
            tool = CamTool(kind='fraise', diameter=max(tool.diameter, res))
        if tool.diameter > MAX_TOOL:
            w = f'outil de {tool.diameter:g} mm invraisemblable (en-tête faux) : simulé avec 1 mm'
            if w not in out.warnings:
                out.warnings.append(w)
            tool = CamTool(kind='fraise', diameter=1.0)
        r = max(tool.body_diameter() / 2, res / 2)           # cône : jusqu'à sa queue
        real = setup.tool(tp.tool_id)
        from .model import holder_of
        so, hd = holder_of(real, setup)
        rh = hd / 2
        check = so > 0 and rh > 0
        event = None
        prev = None
        batches: dict = {w: [] for w in WINDOWS}       # segments courts en attente, par largeur de fenêtre
        reach = cut_radius_of(tool, r, res)             # rayon de coupe selon la profondeur

        def flush(batches=batches, tool=tool, r=r):
            _flush(H, batches, tool, r, x0, y0, res)

        def stamp(a, b, batches=batches, tool=tool, r=r, reach=reach):
            if a[2] >= top and b[2] >= top:
                return                                  # au-dessus de la matière : rien à creuser
            rc = reach(top - min(a[2], b[2]))
            span = max(abs(b[0] - a[0]), abs(b[1] - a[1])) + 2 * rc
            if span > MAX_WINDOW * res:
                _stamp_long(H, batches, a, b, tool, rc, x0, y0, res, top)
            else:
                batch = batches[next(w for w in WINDOWS if span <= w * res)]
                batch.append((a[0], a[1], a[2], b[0], b[1], b[2], rc))
                if len(batch) >= BATCH:
                    _stamp_batch(H, batch, tool, r, x0, y0, res)
                    batch.clear()
        holder = _Holder(H, so, rh, r, x0, y0, res, top, flush) if check else None
        rows, ahead = not check and _in_rows(tp.moves, reach), 0
        for i, m in enumerate(tp.moves if rows else split_moves(tp.moves, steep=not check)):
            if i < ahead:                               # (porte-outil : un avis par morceau, comme avant)
                continue
            if rows and prev is not None:
                ahead = _cut_run(H, tp.moves, i, prev, tool, reach, x0, y0, res, top)
                if ahead > i:
                    late, done = done // 200, done + ahead - i
                    if done // 200 > late:
                        progress.step(min(done, total - 1), total, 'Simulation : mouvement {0} sur {1}')
                    prev = (tp.moves[ahead - 1].x, tp.moves[ahead - 1].y, tp.moves[ahead - 1].z)
                    continue
            done += 1
            if done % 200 == 0:
                progress.step(min(done, total - 1), total, 'Simulation : mouvement {0} sur {1}')
            here = (m.x, m.y, m.z)
            hit, at = 0.0, None
            if prev is not None and m.kind != 'rapid' and min(prev[2], m.z) < top:
                pts = [prev] + (arc_points(prev, m, res / 2) if m.is_arc else [here])
                if check:                               # le porte-outil, tout le long, sur la matière de ce moment
                    hit, at = holder.path(pts, True, stamp, event['depth'] if event else 0.0)
                else:
                    for a, b in zip(pts, pts[1:]):
                        stamp(a, b)
            elif check and prev is not None and min(prev[2], m.z) + so < top:
                hit, at = holder.path([prev, here], False, None, event['depth'] if event else 0.0)
            elif check:
                hit, at = holder.end(here)
            if prev is not None and m.kind == 'rapid' and min(prev[2], m.z) < top \
                    and not (m.z >= prev[2] and math.hypot(m.x - prev[0], m.y - prev[1]) < 1e-9):
                _flush(H, batches, tool, r, x0, y0, res)  # remontée verticale : sûre ; le reste est contrôlé
                deep, spot = _rapid_hit(H, prev, here, tool, r, x0, y0, res, top)
                if deep > RAPID_TOL:
                    out.rapid_hits.append({'tool': real.name if real is not None else '', 'x': spot[0], 'y': spot[1],
                                           'z': spot[2], 'depth': deep})
            if check:
                if hit > 0:
                    if event is None:
                        event = {'tool': real.name, 'x': at[0], 'y': at[1], 'z': at[2], 'depth': hit, 'points': 0}
                        out.collisions.append(event)
                    event['points'] += 1
                    if hit > event['depth']:
                        event.update(x=at[0], y=at[1], z=at[2], depth=hit)
                else:
                    event = None
            prev = here
        _flush(H, batches, tool, r, x0, y0, res)
    for e in out.collisions[:5]:
        out.warnings.append(f'collision : porte-outil de « {e["tool"]} » dans la matière à X {e["x"]:.2f} '
                            f'Y {e["y"]:.2f} Z {e["z"]:.2f} ({e["depth"]:.2f} mm)')
    if len(out.collisions) > 5:
        out.warnings.append(f'… et {len(out.collisions) - 5} autre(s) collision(s) du porte-outil')
    for e in out.rapid_hits[:5]:
        out.warnings.append(f'collision : déplacement rapide de « {e["tool"]} » dans la matière à X {e["x"]:.2f} '
                            f'Y {e["y"]:.2f} Z {e["z"]:.2f} ({e["depth"]:.2f} mm)')
    if len(out.rapid_hits) > 5:
        out.warnings.append(f'… et {len(out.rapid_hits) - 5} autre(s) déplacement(s) rapide(s) dans la matière')
    out.removed = float(((H0 - H).sum() if H0 is not None else 0.0 - H.sum()) * res * res)   # sans carte temporaire
    out.deepest = float(H.min())
    return out


def drill_cone(tool: CamTool) -> CamTool:
    """Un foret avec son angle de pointe : simulé comme un outil conique pointu de son diamètre (le fond du trou en
    pointe) ; les autres outils tels quels."""
    if tool.kind == 'foret' and 0 < float(tool.angle or 0) < 180 and tool.diameter > 0:
        return CamTool(kind='conique', diameter=tool.diameter, angle=tool.angle, tip=0.0)
    return tool


def sim_tool(setup, tp, res: float) -> CamTool:
    """Outil tel que la simulation l'imprime (laser : fin trait ; foret : sa pointe ; plat par défaut)."""
    tool = setup.tool(tp.tool_id) or CamTool(diameter=0.2)
    if tool.kind == 'laser':
        tool = CamTool(diameter=max(tool.diameter, res))
    tool = drill_cone(tool)
    if tool.kind not in ('boule', 'conique'):
        tool = CamTool(kind='fraise', diameter=max(tool.diameter, res))
    if tool.diameter > MAX_TOOL:
        tool = CamTool(kind='fraise', diameter=1.0)
    return tool


def simulate_range(toolpaths, setup, sim: SimResult, start: int, end: int) -> SimResult:
    """La matière de `sim` (copiée) après les mouvements d'indice global
    [start, end) des parcours (comptés à la suite, rapides compris) — pour
    voir l'usinage avancer pas à pas : chaque étape repart de la précédente.
    Sans contrôle du porte-outil (la simulation complète s'en charge)."""
    import numpy as np
    H = np.array(sim.H, copy=True)
    x0, y0, res = sim.x0, sim.y0, sim.res
    top = stock_top(sim.stock)
    k = 0
    for tp in toolpaths:
        n = len(tp.moves)
        if k + n <= start:
            k += n
            continue
        if k >= end:
            break
        tool = sim_tool(setup, tp, res)
        r = max(tool.body_diameter() / 2, res / 2)
        prev = None
        if k < start:                                   # mouvement d'avant : point de départ
            m0 = tp.moves[start - k - 1]
            prev = (m0.x, m0.y, m0.z)
        reach = cut_radius_of(tool, r, res)             # fenêtres au rayon de coupe (même résultat)
        batches: dict = {w: [] for w in WINDOWS}
        part = tp.moves[max(0, start - k):min(n, end - k)]
        rows, ahead = _in_rows(part, reach), 0
        for i, m in enumerate(part if rows else split_moves(part, steep=True, prev=prev)):
            if i < ahead:
                continue
            if rows and prev is not None:
                ahead = _cut_run(H, part, i, prev, tool, reach, x0, y0, res, top)
                if ahead > i:
                    progress.check()
                    prev = (part[ahead - 1].x, part[ahead - 1].y, part[ahead - 1].z)
                    continue
            if not i % 256:
                progress.check()                        # Annuler (dans un calcul suivi) : sans attendre la fin du bloc
            here = (m.x, m.y, m.z)
            if prev is not None and m.kind != 'rapid' and min(prev[2], m.z) < top:
                pts = [prev] + (arc_points(prev, m, res / 2) if m.is_arc else [here])
                for a, b in zip(pts, pts[1:]):
                    if a[2] >= top and b[2] >= top:
                        continue
                    rc = reach(top - min(a[2], b[2]))
                    span = max(abs(b[0] - a[0]), abs(b[1] - a[1])) + 2 * rc
                    if span > MAX_WINDOW * res:
                        _stamp_long(H, batches, a, b, tool, rc, x0, y0, res, top)
                    else:
                        batch = batches[next(w for w in WINDOWS if span <= w * res)]
                        batch.append((a[0], a[1], a[2], b[0], b[1], b[2], rc))
                        if len(batch) >= BATCH:
                            _stamp_batch(H, batch, tool, r, x0, y0, res)
                            batch.clear()
            prev = here
        _flush(H, batches, tool, r, x0, y0, res)
        k += n
    out = SimResult(H, x0, y0, res, stock=sim.stock)
    H0 = initial_heights(sim.stock, x0, y0, res, H.shape) if top > 0 else 0.0
    out.removed = float(((H0 - H).sum() if top > 0 else 0.0 - H.sum()) * res * res)          # sans carte temporaire
    out.deepest = float(H.min())
    return out


#: mouvements simulés d'un bloc entre deux points d'avancement (`advance`)
CHUNK = 5000


def op_spans(toolpaths) -> list:
    """Les opérations dans l'ordre d'usinage : [(op_id, i, j, début, fin)] — les parcours toolpaths[i:j], les mouvements
    [début, fin) comptés à la suite comme dans `simulate_range`. Des parcours qui se suivent d'une même opération n'en font
    qu'une ; un parcours sans opération (TypeEdit, programme relu) est seul (op_id None) ; un parcours vide n'en est pas."""
    out, k = [], 0
    for i, tp in enumerate(toolpaths):
        n = len(tp.moves)
        if not n:
            continue
        op = getattr(tp, 'op_id', None) or None
        if out and op is not None and out[-1][0] == op:
            out[-1] = (op, out[-1][1], i + 1, out[-1][3], k + n)
        else:
            out.append((op, i, i + 1, k, k + n))
        k += n
    return out


def blank(sim: SimResult) -> SimResult:
    """La matière intacte (le brut, sinon Z 0) sur la grille de `sim`."""
    import numpy as np
    H = initial_heights(sim.stock, sim.x0, sim.y0, sim.res, np.shape(sim.H))
    return SimResult(H, sim.x0, sim.y0, sim.res, deepest=float(H.min()), stock=sim.stock)


def advance(toolpaths, setup, state: SimResult, start: int, end: int) -> SimResult:
    """La matière `state` (celle d'avant le mouvement `start`) après les mouvements [start, end), par blocs de `CHUNK`
    mouvements avec avancement et Annuler (`simulate_range`) ; `state` n'est pas modifiée (rendue telle quelle s'il n'y a
    rien à faire). Sans contrôle du porte-outil (la simulation complète s'en charge)."""
    cur, i = state, start
    while i < end:
        j = min(end, i + CHUNK)
        cur = simulate_range(toolpaths, setup, cur, i, j)
        i = j
        progress.step(i - 1, end, 'Simulation : mouvement {0} sur {1}')
    return cur


def remaining(toolpaths, setup, sim: SimResult, start: int, end: int):
    """La matière avant et après les mouvements [start, end) — une opération (`op_spans`) —, en partant du brut, sur la
    grille de `sim` (la simulation complète) : (avant, après). Après la dernière opération : la matière de la simulation
    complète ; `après.removed - avant.removed` : ce que l'opération enlève, sans ce que celles d'avant ont déjà enlevé."""
    before = advance(toolpaths, setup, blank(sim), 0, start)
    return before, advance(toolpaths, setup, before, start, end)


def to_relief(sim: SimResult, tool: int = 0, name: str = 'Simulation'):
    """La matière simulée en objet relief (`core.galbe`) : à sa place sur le dessin, la surface en blanc, le fond en noir. Les
    valeurs de `sim.H` sont aux nœuds de la grille, une image a les siennes au centre de ses pixels. None s'il n'y a rien de creusé."""
    import numpy as np
    from ..core import galbe as GB
    H = np.asarray(sim.H, dtype=float)
    if H.size == 0 or float(H.min()) >= -1e-9:
        return None
    ny = H.shape[0]
    spec = GB.GalbeSpec(z_max=float(H.max()), z_min=float(H.min()), resolution=sim.res, margin=0.0)
    return GB.encode(H[::-1], sim.x0 - sim.res / 2, sim.y0 + (ny - 0.5) * sim.res, sim.res, spec, tool, name)


def render(sim: SimResult, width: int = 900, *, level: float | None = None, bottom: bool = False, mark=None):
    """Image ombrée (QImage) : relief éclairé, couleur selon la profondeur
    (surface claire, fond bleu foncé), Y vers le haut.
    `level` (cote négative) : la vue à cette altitude, ce qui est enlevé à cette cote en bleu, le reste clair (TE : Profondeur
    de la vue). `bottom` : le fond de gravure ressort en orange (TE : En fond). `mark` (booléens de la forme de `sim.H`) : ces
    points en vert — ce qu'une opération enlève."""
    import numpy as np
    from PySide6.QtGui import QImage
    H = sim.H
    gy, gx = np.gradient(H, sim.res)
    nz = 1.0 / np.sqrt(gx * gx + gy * gy + 1.0)
    light = np.clip((-gx * 0.5 + gy * 0.5 + 1.0) * nz, 0, 1.4) / 1.4
    depth = -H / max(1e-9, -sim.deepest) if sim.deepest < 0 else np.zeros_like(H)
    base = np.stack([0.93 - 0.75 * depth, 0.90 - 0.55 * depth, 0.82 - 0.15 * depth], axis=-1)
    if level is not None and level < 0:
        base = np.where((H <= level + 1e-9)[..., None], np.array([0.18, 0.35, 0.67]), np.array([0.93, 0.90, 0.82]))
    if bottom and sim.deepest < 0:
        base = np.where((H <= sim.deepest + max(1e-3, 0.02 * -sim.deepest))[..., None], np.array([0.95, 0.55, 0.10]), base)
    if mark is not None and np.shape(mark) == np.shape(H):
        base = np.where(np.asarray(mark, dtype=bool)[..., None], np.array([0.30, 0.72, 0.36]), base)
    rgb = np.clip(base * (0.55 + 0.45 * light)[..., None], 0, 1)
    img = (rgb[::-1] * 255).astype(np.uint8)
    h, w = img.shape[:2]
    data = np.ascontiguousarray(img)
    q = QImage(data.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
    if w > width:
        from PySide6.QtCore import Qt
        q = q.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
    return q
