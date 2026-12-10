"""Lier au parcours précédent (gamme TypeEdit) : l'opération ne reprend que la
matière que les parcours d'avant ont laissée — un outil conique nettoie ce
qu'il peut là où la fraise d'avant n'est pas passée.

La matière est simulée (carte des hauteurs, comme `cam.simulate`) avec les
parcours d'avant, puis les mouvements de coupe de l'opération sont rejoués
un à un, par morceaux d'au plus `PIECE` mm : un morceau qui n'enlève rien
(moins de `TOL_Z`) est retiré. Les morceaux gardés sont reliés au fond quand
la liaison ne touche aucune matière (contrôlée sur la carte) et n'enlève rien
que le parcours entier laisserait (carte « but », `LINK_TOL` : jamais la
matière que la gravure garde), sinon par une remontée au dégagement."""
from __future__ import annotations

import copy
import math

from .model import Move, arc_points

#: matière enlevée en dessous de laquelle un morceau ne sert à rien (mm)
TOL_Z = 0.01
#: longueur des morceaux jugés un par un (mm, au plus)
PIECE = 0.5
#: cellules de la carte au plus (au-delà, le pas grandit et le tri devient approché)
MAX_CELLS = 6_000_000
#: liaison au fond entre deux morceaux gardés : au plus cette longueur (mm), sinon remontée
LINK_MAX = 5.0
#: carte de `remaining_only` : tuiles de TILE × TILE cellules, créées seulement autour des morceaux de l'opération
TILE = 256
#: cellules de toutes les tuiles au plus (simple précision : 4 octets chacune) ; au-delà, le pas grandit
MAX_TILE_CELLS = 24_000_000
#: pas de la carte au-delà duquel le parcours est gardé en entier (mm ; au plus trois fois le pas d'avant,
#: pointe en 3)
COARSE_MAX = 0.1
#: liaison au fond : ce qu'elle peut enlever au plus sous ce que laisserait le parcours entier (mm ; l'arrondi du calcul
#: seulement) — jamais la matière que la gravure garde. Avant (09/12), seule la carte du moment comptait, à `TOL_Z`
#: près : une liaison à moins de 0,01 mm de profondeur (un morceau qui finit où l'axe du cône remonte vers un bout de
#: trait ou un angle) passait partout, à travers la matière gardée entre deux traits et hors des lettres
LINK_TOL = 1e-4
#: pas de la carte : la pointe en `RES_DIV` pas (au plus 0,05 mm, au moins `RES_MIN`). Sur le flanc d'un cône à 30°,
#: un demi-pas d'écart en XY vaut 3,7 fois plus en Z : au pas d'avant (pointe en 3), des morceaux qui enlevaient encore
#: un peu de matière étaient retirés (09/12 : restes non repris)
RES_DIV = 8
#: RES_MIN ≥ 0,003 : la marge des tuiles (2 pas) doit couvrir la fenêtre de l'outil (`reach` : + un pas + r/1024),
#: sinon des tuiles manquent et le tri numpy garde tout
RES_MIN = 0.005
#: un morceau qui semble ne rien enlever et monte ou descend de plus de `DZ_STEP` (mm) est rejugé par tronçons d'au
#: plus `DZ_STEP` de montée (`_steep_gain`) : l'impression d'un segment met la pointe à la cote du point le plus proche
#: de chaque nœud, sous-estimée sur un segment raide (la remontée de l'axe vers un angle, une plongée : jusqu'à
#: 0,034 mm enlevés jugés « rien », le morceau retiré). Imprimé en entier, la carte garde un peu plus de matière : dans
#: le doute, un morceau de plus est gardé
DZ_STEP = 0.005
#: avancement du tri sans le moteur natif (`stamp_native.NATIVE` absent : une douzaine de fois plus lent) : dit dans
#: la fenêtre d'avancement, pour qu'un poste sans moteur natif se reconnaisse
SLOW_TEXT = 'Lier au parcours précédent (calcul lent, sans moteur natif) : morceau {0} sur {1}'


def _shifted(tp, dz: float):
    """Copie du parcours `tp` décalée de `dz` en Z."""
    out = copy.copy(tp)
    out.moves = [Move(m.kind, m.x, m.y, m.z + dz, m.cx, m.cy, fin=m.fin) for m in tp.moves]
    return out


def cutting(toolpaths) -> list:
    """Parcours qui creusent (fraises : ni laser ni parcours vide)."""
    return [tp for tp in toolpaths if tp.moves and any(m.kind != 'rapid' and m.z < 0 for m in tp.moves)]


def _pieces(tp, tol: float) -> list:
    """Morceaux de coupe [(a, b, sorte)] : avances, plongées, arcs aplatis, recoupés à `PIECE` mm ; la sorte
    finit par « + » pour une passe de finition (`Move.fin`)."""
    out = []
    prev = None
    for m in tp.moves:
        here = (m.x, m.y, m.z)
        if prev is not None and m.kind != 'rapid' and min(prev[2], m.z) < 0:
            pts = [prev] + (list(arc_points(prev, m, tol)) if m.is_arc else [here])
            for a, b in zip(pts, pts[1:]):
                L = math.hypot(b[0] - a[0], b[1] - a[1])
                kind = ('plunge' if L < 1e-9 else 'feed') + ('+' if getattr(m, 'fin', False) else '')
                n = max(1, int(math.ceil(L / PIECE)))
                for k in range(n):
                    t0, t1 = k / n, (k + 1) / n
                    out.append((tuple(a[i] + (b[i] - a[i]) * t0 for i in range(3)),
                                tuple(a[i] + (b[i] - a[i]) * t1 for i in range(3)), kind))
        prev = here
    return out


def _surface(H, a, b, tool, r: float, x0: float, y0: float, res: float):
    """(fenêtre de la carte, cote de l'outil sur cette fenêtre) pour le segment
    a → b (pointe à la cote du point le plus proche) ; None : hors de la carte
    ou au-dessus de la pièce."""
    import numpy as np
    from .advanced import tool_profile
    if a[2] >= 0 and b[2] >= 0:
        return None
    ny, nx = H.shape
    i0 = max(0, int(math.floor((min(a[0], b[0]) - r - x0) / res)))
    i1 = min(nx - 1, int(math.ceil((max(a[0], b[0]) + r - x0) / res)))
    j0 = max(0, int(math.floor((min(a[1], b[1]) - r - y0) / res)))
    j1 = min(ny - 1, int(math.ceil((max(a[1], b[1]) + r - y0) / res)))
    if i1 < i0 or j1 < j0:
        return None
    X = x0 + np.arange(i0, i1 + 1) * res
    Y = (y0 + np.arange(j0, j1 + 1) * res)[:, None]
    vx, vy = b[0] - a[0], b[1] - a[1]
    L2 = vx * vx + vy * vy
    t = np.clip(((X - a[0]) * vx + (Y - a[1]) * vy) / L2, 0.0, 1.0) if L2 > 1e-18 else np.zeros((len(Y), len(X)))
    d = np.hypot(X - (a[0] + t * vx), Y - (a[1] + t * vy))
    return H[j0:j1 + 1, i0:i1 + 1], a[2] + t * (b[2] - a[2]) + tool_profile(tool, d)


def _gain(surf) -> float:
    """Plus grande épaisseur de matière que l'outil enlève (mm)."""
    return 0.0 if surf is None else max(0.0, float((surf[0] - surf[1]).max()))


class _Tiles:
    """Carte des hauteurs en tuiles, créées seulement là où passent les morceaux de l'opération (fenêtre de l'outil
    comprise) : sur une grande pièce, la matière reste suivie au pas fin autour de l'outil (une seule carte pour toute
    la pièce devenait grossière : des morceaux qui enlevaient encore un peu de matière auraient été retirés)."""

    def __init__(self, pieces, tool, res: float):
        import numpy as np
        deepest = -min(min(a[2], b[2]) for a, b, _k in pieces)
        box = np.array([(min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])) for a, b, _k in pieces])
        self.coarse = False
        while True:
            r = tool.radius_at(deepest) + 2 * res
            x0, y0 = float(box[:, 0].min()) - r, float(box[:, 2].min()) - r
            keys = self._keys(box, r, x0, y0, res)
            n = len(keys) * TILE * TILE
            if n <= MAX_TILE_CELLS or len(keys) <= 1:
                break
            res *= max(1.05, math.sqrt(n / MAX_TILE_CELLS))
            self.coarse = True
        self.x0, self.y0, self.res = x0, y0, res
        keys = sorted(keys)                              # un seul bloc, les tuiles en sont des vues (moteur natif)
        self.block = np.zeros((len(keys), TILE, TILE), dtype=np.float32)
        self.tiles = {k: self.block[n] for n, k in enumerate(keys)}
        self._native = None

    def native(self):
        """La carte pour le moteur natif (`stamp_native` : impression, tri des morceaux) ; None : numpy."""
        from . import stamp_native as NS
        if NS.NATIVE is None:
            return None
        if self._native is None:
            self._native = NS.NATIVE.TileMap(self.block, list(self.tiles), self.x0, self.y0, self.res, TILE * self.res)
        return self._native

    def copy(self) -> _Tiles:
        """Une copie de la carte (mêmes tuiles, même pas, même ordre) : la carte « but » de `remaining_only`."""
        out = copy.copy(self)
        out.block = self.block.copy()
        out.tiles = {k: out.block[n] for n, k in enumerate(self.tiles)}
        out._native = None
        return out

    @staticmethod
    def _keys(box, r: float, x0: float, y0: float, res: float) -> set:
        import numpy as np
        side = TILE * res
        i0 = np.floor((box[:, 0] - r - x0) / side).astype(int)
        i1 = np.floor((box[:, 1] + r - x0) / side).astype(int)
        j0 = np.floor((box[:, 2] - r - y0) / side).astype(int)
        j1 = np.floor((box[:, 3] + r - y0) / side).astype(int)
        one = (i0 == i1) & (j0 == j1)
        keys = set(zip(i0[one].tolist(), j0[one].tolist()))
        for a, b, c, d in zip(i0[~one].tolist(), i1[~one].tolist(), j0[~one].tolist(), j1[~one].tolist()):
            keys.update((i, j) for i in range(a, b + 1) for j in range(c, d + 1))
        return keys

    def parts(self, a, b, r: float) -> tuple:
        """([(tuile, x0, y0)] que recouvre la fenêtre du segment a → b au rayon r, une tuile manque-t-elle ?)"""
        side = TILE * self.res
        i0 = int(math.floor((min(a[0], b[0]) - r - self.x0) / side))
        i1 = int(math.floor((max(a[0], b[0]) + r - self.x0) / side))
        j0 = int(math.floor((min(a[1], b[1]) - r - self.y0) / side))
        j1 = int(math.floor((max(a[1], b[1]) + r - self.y0) / side))
        out, missing = [], False
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                t = self.tiles.get((i, j))
                if t is None:
                    missing = True
                else:
                    out.append((t, self.x0 + i * side, self.y0 + j * side))
        return out, missing

    def stamp(self, a, b, tool, r: float) -> None:
        from . import simulate as SIM
        for t, tx, ty in self.parts(a, b, r)[0]:
            SIM._stamp_segment(t, a, b, tool, r, tx, ty, self.res)

    def surfaces(self, a, b, tool, r: float) -> list:
        return [s for t, tx, ty in self.parts(a, b, r)[0] if (s := _surface(t, a, b, tool, r, tx, ty, self.res)) is not None]


def _gain_on(H, a, b, tool, r: float, x0: float, y0: float, res: float) -> float:
    """Plus grande épaisseur enlevée sur le segment a → b, sur la carte `H` (tableau ou `_Tiles` : une tuile absente
    compte comme de la matière)."""
    if isinstance(H, _Tiles):
        nat = H.native()
        if nat is not None:                              # moteur natif : le même calcul
            from . import stamp_native as NS
            return nat.gain(a[0], a[1], a[2], b[0], b[1], b[2], r, NS.tool_of(tool), True)[0]
        parts, missing = H.parts(a, b, r)
        if missing:
            return math.inf
        return max((_gain(_surface(t, a, b, tool, r, tx, ty, H.res)) for t, tx, ty in parts), default=0.0)
    return _gain(_surface(H, a, b, tool, r, x0, y0, res))


def _grid(pieces, tool, res: float):
    import numpy as np
    deepest = -min(min(a[2], b[2]) for a, b, _k in pieces)
    r = tool.radius_at(deepest) + 2 * res
    x0 = min(min(a[0], b[0]) for a, b, _k in pieces) - r
    y0 = min(min(a[1], b[1]) for a, b, _k in pieces) - r
    x1 = max(max(a[0], b[0]) for a, b, _k in pieces) + r
    y1 = max(max(a[1], b[1]) for a, b, _k in pieces) + r
    coarse = (x1 - x0) * (y1 - y0) / (res * res) > MAX_CELLS
    if coarse:
        res = math.sqrt((x1 - x0) * (y1 - y0) / MAX_CELLS)
    nx, ny = int(math.ceil((x1 - x0) / res)) + 1, int(math.ceil((y1 - y0) / res)) + 1
    return np.zeros((ny, nx)), x0, y0, res, coarse


def remaining_only(tp, previous, setup, op):
    """Le parcours `tp` réduit à ce qui enlève encore de la matière après les
    parcours `previous` (dans l'ordre d'usinage)."""
    from . import simulate as SIM
    z0 = float(getattr(op, 'z_start', 0.0) or 0.0)
    if z0:
        # Z de départ : le dessus de la matière est à z0 (`compute` y décale tout le parcours) ; trié dans le repère du
        # dessus (les parcours d'avant d'une gamme ont le même), dégagements compris, puis rendu à sa cote
        flat = copy.copy(op)
        flat.z_start = 0.0
        out = remaining_only(_shifted(tp, -z0), [_shifted(p, -z0) for p in previous], setup, flat)
        out.moves = _shifted(out, z0).moves
        return out
    from ..core import progress
    prev = cutting(previous)
    if not prev:
        tp.warnings.append('lier au parcours précédent : aucun parcours avant celui-ci — usiné en entier')
        return tp
    tool0 = setup.tool(tp.tool_id)
    if tool0 is None:
        return tp
    tol = max(1e-3, setup.tolerance / 2)
    pieces = _pieces(tp, tol)
    if not pieces:
        return tp
    r_tip = tool0.radius_at(0.0) if tool0.kind == 'conique' else tool0.diameter / 2
    res0 = min(0.05, max(0.01, r_tip / 3))               # pas d'avant : la borne du repli ci-dessous ne change pas
    res = min(res0, max(RES_MIN, r_tip / RES_DIV))
    H = _Tiles(pieces, tool0, res)
    if H.coarse and H.res > min(COARSE_MAX, 3 * res0):
        # trop grand pour suivre la matière assez finement : des morceaux qui enlèvent encore un peu seraient retirés
        tp.warnings.append(f'lier au parcours précédent : surface trop grande pour suivre la matière finement (pas de '
                           f'{H.res:.3f} mm) — parcours gardé en entier')
        return tp
    x0, y0, res = H.x0, H.y0, H.res
    coarse = H.coarse and res > res0 + 1e-12             # « tri approché » : plus grossier qu'avant seulement
    nat = H.native()
    # matière laissée par les parcours d'avant (même impression que la simulation)
    for tp_prev in prev:
        tool = SIM.sim_tool(setup, tp_prev, res)
        r = max(tool.body_diameter() / 2, res / 2)
        reach = SIM.cut_radius_of(tool, r, res)
        if nat is not None:
            _stamp_native(nat, tp_prev, tool, reach, res)
            continue
        p0 = None
        for i, m in enumerate(tp_prev.moves):
            if i % 500 == 0:                                 # (sans moteur natif : long, annulable)
                progress.step(i, len(tp_prev.moves), SLOW_TEXT)
            here = (m.x, m.y, m.z)
            if p0 is not None and m.kind != 'rapid' and min(p0[2], m.z) < 0:
                pts = [p0] + (list(arc_points(p0, m, res / 2)) if m.is_arc else [here])
                for a, b in zip(pts, pts[1:]):
                    if a[2] < 0 or b[2] < 0:
                        H.stamp(a, b, tool, reach(-min(a[2], b[2])))
            p0 = here
    tool = SIM.sim_tool(setup, tp, res)
    r = max(tool.body_diameter() / 2, res / 2)
    reach = SIM.cut_radius_of(tool, r, res)
    import numpy as np
    if nat is not None:
        from . import stamp_native as NS
        nt = NS.tool_of(tool)
    goal = _goal(H, pieces, tool, reach, nt if nat is not None else None)
    # morceaux rejoués dans l'ordre : chacun jugé (et sa liaison contrôlée) sur la matière de ce moment
    moves: list = []
    pos = None
    n = 0
    for k, (a, b, kind) in enumerate(pieces):
        if k % 500 == 0:
            progress.step(k, len(pieces), 'Lier au parcours précédent : morceau {0} sur {1}' if nat is not None
                          else SLOW_TEXT)
        rc = reach(-min(a[2], b[2]))
        if nat is not None:                                  # moteur natif : le même tri, au bit près
            if nat.gain(a[0], a[1], a[2], b[0], b[1], b[2], rc, nt)[0] <= TOL_Z and \
                    _steep_gain(a, b, reach, lambda p, q, rp: nat.gain(*p, *q, rp, nt)[0]) <= TOL_Z:
                continue
        else:
            surfs = H.surfaces(a, b, tool, rc)
            if max((_gain(s) for s in surfs), default=0.0) <= TOL_Z and \
                    _steep_gain(a, b, reach, lambda p, q, rp: _gain_on(H, p, q, tool, rp, x0, y0, res)) <= TOL_Z:
                continue
        down = False
        if pos is None or math.dist(pos, a) > 1e-6:
            # une plongée du parcours entier (elle enlève ce que l'outil enlève à son point bas : il ne s'élargit
            # qu'en montant) : rejointe par le fond s'il se peut, sans remonter à son départ au-dessus de la pièce
            down = kind.startswith('plunge') and b[2] < a[2] - 1e-9 and \
                _join(moves, pos, b, op, tool, H, x0, y0, res, reach, goal, retract=False)
            if not down:
                _join(moves, pos, a, op, tool, H, x0, y0, res, reach, goal)
        if nat is not None:
            nat.apply(a[0], a[1], a[2], b[0], b[1], b[2], rc, nt)
        else:
            for surf in surfs:                               # la carte suit l'outil
                np.minimum(surf[0], surf[1], out=surf[0])
        if not down:                                         # (rejointe par le fond : l'outil y est déjà)
            moves.append(Move('plunge' if kind.startswith('plunge') else 'feed', *b, fin=kind.endswith('+')))
        pos = b
        n += 1
    if pos is not None and pos[2] < op.safe_z:
        moves.append(Move('rapid', pos[0], pos[1], op.safe_z))
    out = copy.copy(tp)
    out.warnings = list(tp.warnings)
    out.moves = moves
    if not n:
        out.warnings.append('lier au parcours précédent : rien à reprendre, les parcours d\'avant ont tout enlevé')
    else:
        out.warnings.append(f'lier au parcours précédent : {100.0 * n / len(pieces):.0f} % du parcours gardé '
                            '(là où les parcours d\'avant ont laissé de la matière)')
    if coarse:
        out.warnings.append(f'lier au parcours précédent : grande surface, matière suivie au pas de {res:.3f} mm '
                            '(tri approché)')
    return out


#: segments des parcours d'avant passés d'un coup au moteur natif
NATIVE_CHUNK = 65536


def _steep_gain(a, b, reach, gain) -> float:
    """Un morceau qui monte ou descend de plus de `DZ_STEP`, jugé tronçon par tronçon (`gain(p, q, rayon)`) : le
    plus grand gain ; 0 pour un morceau à plat (déjà jugé en entier)."""
    n = int(math.ceil(abs(b[2] - a[2]) / DZ_STEP - 1e-9))
    if n <= 1:
        return 0.0
    z = min(a[2], b[2])                                  # le morceau à plat à sa cote basse enlève plus que lui
    low = gain((a[0], a[1], z), (b[0], b[1], z), reach(-z))
    if low <= TOL_Z:
        return low
    pts = [tuple(a[c] + (b[c] - a[c]) * i / n for c in range(3)) for i in range(n + 1)]
    radii = reach.many([-min(p[2], q[2]) for p, q in zip(pts, pts[1:])]).tolist()
    best = 0.0
    for p, q, rp in zip(pts, pts[1:], radii):
        best = max(best, gain(p, q, rp))
        if best > TOL_Z:
            break
    return best


def _goal(H, pieces, tool, reach, nt=None):
    """La carte « but » : la matière après les parcours d'avant (`H`, déjà imprimée) et le parcours entier, tous ses
    morceaux imprimés comme par la simulation (`_Tiles.stamp`, d'un coup par le moteur natif). Une liaison au fond
    n'enlève rien sous elle (`_join`). `nt` : l'outil du moteur natif (None : numpy). Une seconde carte : la mémoire
    du tri double (au plus 2 × `MAX_TILE_CELLS` cellules en float32)."""
    from ..core import progress
    goal = H.copy()
    if nt is not None:
        import numpy as np
        S = np.array([(a[0], a[1], a[2], b[0], b[1], b[2], 0.0) for a, b, _k in pieces], dtype=float)
        S[:, 6] = reach.many(-np.minimum(S[:, 2], S[:, 5]))
        goal.native().stamp(S, nt)
        return goal
    for k, (a, b, _kind) in enumerate(pieces):
        if k % 500 == 0:
            progress.step(k, len(pieces), 'Lier au parcours précédent : morceau {0} sur {1}')
        goal.stamp(a, b, tool, reach(-min(a[2], b[2])))
    return goal


def _stamp_native(nat, tp, tool, reach, res: float) -> None:
    """Le parcours d'avant `tp` imprimé dans les tuiles par le moteur natif : mêmes segments, mêmes rayons de
    fenêtre et même ordre que la boucle numpy de `remaining_only`, par paquets de `NATIVE_CHUNK`."""
    import numpy as np
    from . import stamp_native as NS
    nt = NS.tool_of(tool)
    segs: list = []
    depths: list = []

    def flush():
        S = np.empty((len(segs), 7))
        S[:, :6] = segs
        S[:, 6] = reach.many(depths)
        nat.stamp(S, nt)
        segs.clear()
        depths.clear()
    p0 = None
    for m in tp.moves:
        here = (m.x, m.y, m.z)
        if p0 is not None and m.kind != 'rapid' and min(p0[2], m.z) < 0:
            pts = [p0] + (list(arc_points(p0, m, res / 2)) if m.is_arc else [here])
            for a, b in zip(pts, pts[1:]):
                if a[2] < 0 or b[2] < 0:
                    segs.append((a[0], a[1], a[2], b[0], b[1], b[2]))
                    depths.append(-min(a[2], b[2]))
                    if len(segs) >= NATIVE_CHUNK:
                        flush()
        p0 = here
    if segs:
        flush()


def _join(moves: list, pos, a, op, tool, H, x0, y0, res, reach, goal=None, retract: bool = True) -> bool:
    """Rejoindre le départ `a` d'un morceau gardé : au fond si la liaison ne
    touche aucune matière (carte de ce moment) et, avec la carte « but » `goal`
    (`_goal`), n'enlève rien que le parcours entier laisserait (`LINK_TOL`) ;
    sinon par le dégagement. Rend vrai pour une liaison au fond ; `retract`
    faux : la liaison au fond ou rien (aucun mouvement ajouté)."""
    if pos is not None and pos[2] < 0 and math.hypot(a[0] - pos[0], a[1] - pos[1]) <= LINK_MAX:
        zl = max(pos[2], a[2])
        p1, p2 = (pos[0], pos[1], zl), (a[0], a[1], zl)
        rc = reach(-zl)
        if _gain_on(H, p1, p2, tool, rc, x0, y0, res) <= TOL_Z and \
                (goal is None or _gain_on(goal, p1, p2, tool, rc, x0, y0, res) <= LINK_TOL):
            if zl > pos[2] + 1e-9:
                moves.append(Move('feed', *p1))              # remontée : sûre
            moves.append(Move('feed', *p2))
            if a[2] < zl - 1e-9:
                moves.append(Move('plunge', *a))
            return True
    if not retract:
        return False
    safe, clear = op.safe_z, op.clear_z
    if pos is not None and pos[2] < safe:
        moves.append(Move('rapid', pos[0], pos[1], safe))
    moves.append(Move('rapid', a[0], a[1], safe))
    moves.append(Move('rapid', a[0], a[1], clear))
    if a[2] < clear - 1e-9:
        moves.append(Move('plunge', *a))
    return False


def cleared(previous, setup, z: float, tol: float, quad_segs: int = 8):
    """Surface (XY) que les parcours d'avant ont creusée jusqu'à la cote `z`
    ou plus bas (fraises : rayon de l'outil ; cônes : rayon à cette hauteur
    au-dessus de la pointe) ; None : rien. `quad_segs` : segments par quart de cercle des empreintes."""
    from shapely import union_all
    from shapely.geometry import LineString, MultiPoint
    parts = []
    for tp in cutting(previous):
        tool = setup.tool(tp.tool_id)
        if tool is None or tool.kind == 'laser':
            continue
        lines: dict = {}
        dots: dict = {}
        prev = None
        for m in tp.moves:
            here = (m.x, m.y, m.z)
            if prev is not None and m.kind != 'rapid':
                pts = [prev] + (list(arc_points(prev, m, tol)) if m.is_arc else [here])
                for a, b in zip(pts, pts[1:]):
                    zm = max(a[2], b[2])
                    if zm > z + 1e-6:
                        continue
                    r = round(tool.radius_at(z - zm), 3)
                    if r <= 0:
                        continue
                    if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-9:
                        dots.setdefault(r, []).append(a[:2])
                        continue
                    runs = lines.setdefault(r, [])
                    if runs and runs[-1][-1] == a[:2]:
                        runs[-1].append(b[:2])
                    else:
                        runs.append([a[:2], b[:2]])
            prev = here
        for r, runs in lines.items():
            parts += [LineString(run).buffer(r, quad_segs=quad_segs) for run in runs]
        for r, pts in dots.items():
            parts.append(MultiPoint(pts).buffer(r, quad_segs=quad_segs))
    return union_all(parts) if parts else None


def uncleared(reg, previous, setup, z: float, tol: float):
    """La région `reg` sans ce que les parcours d'avant ont creusé jusqu'à `z` ; None : pas de parcours avant."""
    if not cutting(previous or []):
        return None
    done = cleared(previous, setup, z, tol)
    if done is None or done.is_empty:
        return reg
    return reg.difference(done.buffer(-1e-4)).buffer(-1e-3).buffer(1e-3)


def later_bigger(setup, op) -> str:
    """Nom d'une opération active placée APRÈS `op`, sur les mêmes objets, avec
    une fraise plus grosse (la gamme va du plus gros au plus fin) ; '' : aucune."""
    ops = [o for o in setup.operations if o.enabled]
    if op not in ops:
        return ''
    tool = setup.tool(op.tool_id)
    if tool is None:
        return ''
    mine = tool.radius_at(abs(op.depth) or 1.0)
    for o in ops[ops.index(op) + 1:]:
        t = setup.tool(o.tool_id)
        if t is None or t.kind == 'laser' or o.kind in ('instruction', 'texte_machine', 'percage', 'surfacage'):
            continue
        if t.kind != 'conique' and t.diameter / 2 > mine + 1e-9 and _same_place(op, o):
            return o.name or o.kind
    return ''


def _same_place(a, b) -> bool:
    """Les deux opérations usinent-elles (peut-être) les mêmes objets ?"""
    if a.items and b.items:
        return bool(set(a.items) & set(b.items))
    if a.items or b.items:
        return True                                      # objets d'un côté, couleurs de l'autre : prudence
    return not a.sources or not b.sources or bool(set(a.sources) & set(b.sources))
