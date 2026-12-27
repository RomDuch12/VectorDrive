"""Lier au parcours précédent (gamme TypeEdit) : l'opération ne reprend que la
matière que les parcours d'avant ont laissée — un outil conique nettoie ce
qu'il peut là où la fraise d'avant n'est pas passée.

La matière est simulée (carte des hauteurs, comme `cam.simulate`) avec les
parcours d'avant, puis les mouvements de coupe de l'opération sont rejoués
un à un, par morceaux d'au plus `PIECE` mm : un morceau qui n'enlève rien
(moins de `TOL_Z`) est retiré. Ceux qui se suivent sur un même segment rendent un seul
mouvement (19/12). Les morceaux gardés sont reliés au fond quand
la liaison ne touche aucune matière (contrôlée sur la carte) et n'enlève rien
que le parcours entier laisserait (carte « but », `LINK_TOL` : jamais la
matière que la gravure garde), sinon par une remontée au dégagement."""
from __future__ import annotations

import copy
import math

from . import stamp_native as _NS
from .model import _ARC_KINDS, Move, Rate, arc_points, keep_pass, split_moves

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
#: `_Tiles._keys` : fenêtres d'au plus KEY_SPAN × KEY_SPAN tuiles comptées d'un coup (numpy), les autres une à une
KEY_SPAN = 4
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
    def up(m):
        new = keep_pass(m, Move(m.kind, m.x, m.y, m.z + dz, m.cx, m.cy, fin=m.fin))
        if (cut := getattr(m, 'cut', None)) is not None:     # (`split_moves` : même découpe, plus haut)
            new.cut = (*cut[:4], cut[4] + dz)
        return new
    out = copy.copy(tp)
    out.moves = [up(m) for m in tp.moves]
    if hasattr(tp, 'posed'):                             # (`strategies.planned_before`)
        out.posed = _shifted(tp.posed, dz)
    return out


def readable(toolpaths) -> list:
    """Les parcours d'avant, ceux qui ne se remettent pas à plat (`blind`, `strategies.planned_before`) tels qu'ils sont
    posés : c'est là seulement que se lit le fond qu'ils ont fait (`advanced._linked_floor`, `_PrismRest`)."""
    return [tp.posed if getattr(tp, 'blind', False) else tp for tp in toolpaths]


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


#: morceaux coupés et lus d'un coup par `remaining_only` (tableaux et listes Python de ce paquet seulement) : comptés
#: en morceaux, jamais en segments — un segment de 3 m en fait 6 000
ROWS = 65536
#: morceaux au plus : 500 km de coupe, 35 jours d'usinage à 10 m/min. Au-delà, une coordonnée est fausse
MAX_PIECES = 1_000_000_000


class AberrantCoordinate(ValueError):
    """Une coordonnée impossible dans le parcours à lier (`MAX_PIECES`) ; dite par le panneau FAO."""


class _Pieces:
    """Les morceaux de `_pieces` en tableaux numpy, mêmes valeurs au bit près : `P` (N, 6) le départ a puis
    l'arrivée b, `K` (N,) la sorte (bit 1 : plongée, bit 2 : passe de finition) ; `more` (N,) : la suite du même
    segment que le morceau d'avant (None : aucun). La liste de tuples de `_pieces`
    pesait près de 350 octets par morceau (40 gravures liées : 1,56 million de morceaux, 520 Mo gardés tout le tri,
    la pointe du calcul entier) ; ici 49 octets."""
    PLUNGE, FIN = 1, 2
    #: rang (à partir de 1) d'une avance propre (`model.Rate`) dans `_Cuts.rates`, au-dessus de ces deux bits
    RATE, RATES = 2, 31

    def __init__(self, P, K, more=None):
        self.P, self.K, self.more = P, K, more
        self._radii = None

    def __len__(self) -> int:
        return len(self.P)

    def radii(self, reach):
        """Rayon de la fenêtre de chaque morceau à sa cote basse, `reach(-min(a[2], b[2]))`, d'un coup
        (`reach.many` : mêmes opérations) ; gardé pour le dernier `reach` demandé."""
        if self._radii is None or self._radii[0] is not reach:
            import numpy as np
            self._radii = (reach, reach.many(-np.minimum(self.P[:, 2], self.P[:, 5])))
        return self._radii[1]

    def steep(self):
        """Morceaux à rejuger par tronçons (`_steep_gain` : plus d'un tronçon de `DZ_STEP`), mêmes opérations."""
        import numpy as np
        return np.ceil(np.abs(self.P[:, 5] - self.P[:, 2]) / DZ_STEP - 1e-9) > 1

    def packets(self, size: int | None = None):
        """(rang du premier, morceaux) par paquets d'au plus `size` (`ROWS`)."""
        size = size or ROWS
        for c0 in range(0, len(self), size):
            yield c0, _Pieces(self.P[c0:c0 + size], self.K[c0:c0 + size])

    def box(self):
        """(N, 4) : x le plus petit, le plus grand, y le plus petit, le plus grand de chaque morceau."""
        import numpy as np
        P = self.P
        return np.column_stack((np.minimum(P[:, 0], P[:, 3]), np.maximum(P[:, 0], P[:, 3]),
                                np.minimum(P[:, 1], P[:, 4]), np.maximum(P[:, 1], P[:, 4])))

    def whole(self) -> list:
        """Les boîtes de tous les morceaux, en un paquet."""
        return [self.box()]

    def lowest(self) -> float:
        """La cote la plus basse."""
        return min(float(self.P[:, 2].min()), float(self.P[:, 5].min()))


class _Cuts:
    """Les segments de coupe d'un parcours (`S` (M, 6), `K` la sorte, `end` le rang de fin de leurs morceaux), dont les
    morceaux de `_pieces` sont coupés à la demande (`part`), un segment à cheval sur deux paquets s'il le faut : la
    mémoire suit le nombre de segments, pas leur longueur. Avant (round 1402), tous les morceaux étaient gardés et
    les paquets comptés en segments : 2 000 passes de 3 m, 12 millions de morceaux, 1,9 Go."""

    def __init__(self, S, K, end):
        self.S, self.K, self.end = S, K, end
        self.rates: list = []                            # les avances propres (boucles trochoïdales)

    def __len__(self) -> int:
        return int(self.end[-1]) if len(self.end) else 0

    def part(self, c0: int, c1: int) -> _Pieces:
        """Les morceaux [c0, c1), au bit près ceux de `_pieces` (mêmes opérations)."""
        import numpy as np
        c1 = min(c1, len(self))
        if c1 <= c0:
            return _Pieces(np.empty((0, 6)), np.empty(0, dtype=np.int8))
        s0, s1 = (int(v) for v in np.searchsorted(self.end, (c0, c1 - 1), side='right'))
        stop = self.end[s0:s1 + 1]
        start = np.empty_like(stop)
        start[0] = self.end[s0 - 1] if s0 else 0
        start[1:] = stop[:-1]
        A, D, K = self.S[s0:s1 + 1, :3], self.S[s0:s1 + 1, 3:] - self.S[s0:s1 + 1, :3], self.K[s0:s1 + 1]
        P = np.empty((c1 - c0, 6))
        if len(stop) == c1 - c0 == int(stop[-1] - start[0]):      # un morceau par segment (presque toujours)
            P[:, :3] = A + D * 0.0
            P[:, 3:] = A + D * 1.0
            return _Pieces(P, K)
        count = np.minimum(stop, c1) - np.maximum(start, c0)      # morceaux de chaque segment dans ce paquet
        idx = np.repeat(np.arange(len(stop)), count)
        k, n = np.arange(c0, c1) - start[idx], (stop - start)[idx]
        A, D = A[idx], D[idx]
        P[:, :3] = A + D * (k / n)[:, None]              # a[i] + (b[i] - a[i]) * (k / n), comme `_pieces`
        P[:, 3:] = A + D * ((k + 1) / n)[:, None]
        return _Pieces(P, K[idx], k > 0)

    def source(self, k: int) -> tuple:
        """Le segment du morceau `k` : ((ax, ay, az, bx, by, bz), en combien de morceaux, rang du premier)."""
        import numpy as np
        s = int(np.searchsorted(self.end, k, side='right'))
        first = int(self.end[s - 1]) if s else 0
        return tuple(self.S[s].tolist()), int(self.end[s]) - first, first

    def packets(self, size: int | None = None):
        """(rang du premier, morceaux) par paquets d'au plus `size` (`ROWS`) ; annulable d'un paquet à l'autre."""
        from ..core import progress
        size = size or ROWS
        for c0 in range(0, len(self), size):
            if c0:
                progress.check()
            yield c0, self.part(c0, c0 + size)

    def whole(self) -> list:
        """Les boîtes (`_Pieces.box`) des segments entiers, par paquets de `ROWS`. D'un bout à l'autre d'un segment,
        les morceaux vont toujours dans le même sens (arrondis compris) : mêmes extrêmes que les leurs."""
        import numpy as np
        out = []
        for s0 in range(0, len(self.S), ROWS):
            A = self.S[s0:s0 + ROWS, :3]
            D = self.S[s0:s0 + ROWS, 3:] - A
            out.append(_Pieces(np.column_stack((A + D * 0.0, A + D * 1.0)), None).box())
        return out

    def lowest(self) -> float:
        """La cote la plus basse des morceaux (à un bout de leur segment)."""
        A, D = self.S[:, 2], self.S[:, 5] - self.S[:, 2]
        return min(float((A + D * 0.0).min()), float((A + D * 1.0).min()))

    def boxes(self, whole: list, r: float, x0: float, y0: float, side: float):
        """Des boîtes dont les fenêtres au rayon `r` couvrent les mêmes tuiles de `side` mm que celles des morceaux,
        par paquets. Un segment (`whole`) dont la fenêtre tient sur une seule rangée ou colonne de tuiles les touche
        toutes, l'une après l'autre : pris entier ; seuls ceux qui traversent en biais sont coupés."""
        import numpy as np
        for i, box in enumerate(whole):
            s0 = i * ROWS
            n = np.diff(self.end[s0:s0 + ROWS], prepend=self.end[s0 - 1] if s0 else 0)
            many = np.flatnonzero(n > 1)
            b = box[many]
            lo = np.floor((b[:, (0, 2)] - r - (x0, y0)) / side)
            hi = np.floor((b[:, (1, 3)] + r - (x0, y0)) / side)
            many = many[(hi > lo).all(axis=1)]
            if not len(many):
                yield box
                continue
            yield np.delete(box, many, axis=0)
            for _c0, part in _Cuts(self.S[s0 + many], self.K[s0 + many], np.cumsum(n[many])).packets():
                yield part.box()


def _piece_arrays(tp, tol: float) -> _Pieces:
    """Tous les morceaux de `_pieces` d'un coup, en tableaux (essais ; le tri les coupe par paquets : `_cuts`)."""
    cuts = _cuts(tp, tol)
    return cuts.part(0, len(cuts))


def _cuts(tp, tol: float) -> _Cuts:
    """Les segments de coupe de `_pieces` (mêmes segments, même ordre, même nombre de morceaux de `PIECE` mm)."""
    import numpy as np
    from array import array
    seg = array('d')                                     # ax ay az bx by bz de chaque segment
    fins = array('b')                                    # passe de finition (`Move.fin`)
    add, mark = seg.extend, fins.append
    rates: list = []
    prev = None
    for m in tp.moves:
        x, y, z = m.x, m.y, m.z
        if prev is not None and m.kind != 'rapid' and min(prev[2], z) < 0:
            own = getattr(m, 'fin', False)
            fin = _Pieces.FIN if own else 0
            if isinstance(own, Rate):
                if own not in rates and len(rates) < _Pieces.RATES:
                    rates.append(own)
                fin = rates.index(own) + 1 << _Pieces.RATE if own in rates else 0
            if (m.kind in _ARC_KINDS) if type(m) is Move else m.is_arc:
                pts = [prev] + list(arc_points(prev, m, tol))
                for a, b in zip(pts, pts[1:]):
                    add((a[0], a[1], a[2], b[0], b[1], b[2]))
                    mark(fin)
            else:                                        # un seul segment (presque tous)
                add((prev[0], prev[1], prev[2], x, y, z))
                mark(fin)
        prev = (x, y, z)
    S = np.frombuffer(seg, dtype=float).reshape(-1, 6) if len(seg) else np.empty((0, 6))
    # longueur de chaque segment : `math.hypot` lui-même (numpy ne le refait pas forcément au bit près), sur les
    # écarts soustraits par numpy (mêmes soustractions) ; par paquets
    L = np.empty(len(S))
    for s0 in range(0, len(S), ROWS):
        part = S[s0:s0 + ROWS]
        L[s0:s0 + ROWS] = list(map(math.hypot, (part[:, 3] - part[:, 0]).tolist(), (part[:, 4] - part[:, 1]).tolist()))
    if not np.isfinite(L).all():                         # (`_pieces` : int(math.ceil(nan)) échoue de même)
        raise ValueError('lier au parcours précédent : coordonnée non finie')
    with np.errstate(over='ignore'):
        n = np.maximum(1, np.ceil(L / PIECE))            # max(1, int(math.ceil(L / PIECE)))
        total = float(n.sum())
    if total > MAX_PIECES:                               # (1e20 débordait de int64 : des traits perdus en silence)
        raise AberrantCoordinate('lier au parcours précédent : coordonnée aberrante')
    n = n.astype(np.int64)
    code = np.where(L < 1e-9, _Pieces.PLUNGE, 0).astype(np.int8) | \
        (np.frombuffer(fins, dtype=np.int8) if len(fins) else np.empty(0, dtype=np.int8))
    cuts = _Cuts(S, code, np.cumsum(n))
    cuts.rates = rates
    return cuts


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
        if isinstance(pieces, (_Pieces, _Cuts)):         # tableaux : les mêmes bornes
            deepest, whole = -pieces.lowest(), pieces.whole()
        else:
            deepest = -min(min(a[2], b[2]) for a, b, _k in pieces)
            whole = [np.array([(min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]))
                               for a, b, _k in pieces])]
        left, low = (min(float(box[:, c].min()) for box in whole) for c in (0, 2))
        self.coarse = False
        while True:
            r = tool.radius_at(deepest) + 2 * res
            x0, y0 = left - r, low - r
            keys = set()
            for box in pieces.boxes(whole, r, x0, y0, TILE * res) if isinstance(pieces, _Cuts) else whole:
                keys |= self._keys(box, r, x0, y0, res)
            n = len(keys) * TILE * TILE
            if n <= MAX_TILE_CELLS or len(keys) <= 1:
                break
            res *= max(1.05, math.sqrt(n / MAX_TILE_CELLS))
            self.coarse = True
        del whole
        self.x0, self.y0, self.res = x0, y0, res
        keys = sorted(keys)                              # un seul bloc, les tuiles en sont des vues (moteur natif)
        self.block = np.zeros((len(keys), TILE, TILE), dtype=np.float32)
        self.tiles = {k: self.block[n] for n, k in enumerate(keys)}
        self._native = None
        self._nt = None

    def native(self):
        """La carte pour le moteur natif (`stamp_native` : impression, tri des morceaux) ; None : numpy."""
        if _NS.NATIVE is None:
            return None
        if self._native is None:
            self._native = _NS.NATIVE.TileMap(self.block, list(self.tiles), self.x0, self.y0, self.res,
                                              TILE * self.res)
        return self._native

    def native_tool(self, tool):
        """`stamp_native.tool_of(tool)`, gardé pour le dernier outil demandé (`_gain_on` : une liaison au fond est
        contrôlée des centaines de milliers de fois avec le même)."""
        if self._nt is None or self._nt[0] is not tool:
            self._nt = (tool, _NS.tool_of(tool))
        return self._nt[1]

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
        if not len(i0):
            return set()
        # les fenêtres d'au plus `KEY_SPAN` tuiles de côté (presque toutes) : leurs tuiles d'un coup, numérotées
        # (i, j) → nombre puis rendues une fois chacune ; les autres une à une, comme avant — le même ensemble
        i0, i1, j0, j1 = (v.astype(np.int64) for v in (i0, i1, j0, j1))
        di, dj = i1 - i0, j1 - j0
        imin, jmin = int(i0.min()), int(j0.min())
        width = int(j1.max()) - jmin + 1
        span = KEY_SPAN * KEY_SPAN
        small = (di < KEY_SPAN) & (dj < KEY_SPAN) & ((int(i1.max()) - imin + 1) * width * span < 2 ** 62)
        # chaque fenêtre en un nombre (tuile de départ, étendue), une fois chacune ; puis ses tuiles
        c = np.unique(((i0[small] - imin) * width + (j0[small] - jmin)) * span + di[small] * KEY_SPAN + dj[small])
        start, wi, wj = c // span, (c % span) // KEY_SPAN, c % KEY_SPAN
        found = [start[ok] + p * width + q for p in range(KEY_SPAN) for q in range(KEY_SPAN)
                 if (ok := (wi >= p) & (wj >= q)).any()]
        u = np.unique(np.concatenate(found)) if found else np.empty(0, dtype=np.int64)
        keys = set(zip((u // width + imin).tolist(), (u % width + jmin).tolist()))
        for a, b, c, d in zip(i0[~small].tolist(), i1[~small].tolist(), j0[~small].tolist(), j1[~small].tolist()):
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
            return nat.gain(a[0], a[1], a[2], b[0], b[1], b[2], r, H.native_tool(tool), True)[0]
        parts, missing = H.parts(a, b, r)
        if missing:
            return math.inf
        return max((_gain(_surface(t, a, b, tool, r, tx, ty, H.res)) for t, tx, ty in parts), default=0.0)
    return _gain(_surface(H, a, b, tool, r, x0, y0, res))


def _over(H, a, b, tool, r: float, x0: float, y0: float, res: float, lim: float) -> bool:
    """`_gain_on(…) > lim` : le moteur natif s'arrête à la première cellule qui dépasse, sans mesurer."""
    if isinstance(H, _Tiles):
        nat = H.native()
        if nat is not None and hasattr(nat, 'over'):
            return nat.over(a[0], a[1], a[2], b[0], b[1], b[2], r, H.native_tool(tool), lim)
    return _gain_on(H, a, b, tool, r, x0, y0, res) > lim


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
    pieces = _cuts(tp, tol)                              # (les morceaux de `_pieces`, coupés par paquets)
    if not len(pieces):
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
        for i, m in enumerate(split_moves(tp_prev.moves)):
            if i % 500 == 0:                                 # (sans moteur natif : long, annulable)
                progress.step(min(i, len(tp_prev.moves) - 1), len(tp_prev.moves), SLOW_TEXT)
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
    nt = _NS.tool_of(tool) if nat is not None else None
    goal = _goal(H, pieces, tool, reach, nt)
    # morceaux rejoués dans l'ordre : chacun jugé (et sa liaison contrôlée) sur la matière de ce moment ; lus par
    # paquets de `ROWS` (rayons de fenêtre et morceaux raides comptés d'un coup, mêmes valeurs)
    moves: list = []
    pos = None
    last, joined = -2, None                                  # le dernier morceau gardé ; le mouvement qui en réunit
    n = 0
    total = len(pieces)
    nr = _NS.reach_of(reach) if nat is not None else None    # (None : moteur d'avant `keeps`)
    if nat is not None:                                      # moteur natif : le même tri, au bit près
        gain, apply = nat.gain, nat.apply
        keeps = nat.keeps if nr is not None else None

        def by_steps(p, q, rp):
            return gain(*p, *q, rp, nt)[0]
    else:
        def by_steps(p, q, rp):
            return _gain_on(H, p, q, tool, rp, x0, y0, res)
    for c0, part in pieces.packets():
        rows, rcs = part.P.tolist(), part.radii(reach).tolist()
        kinds, steeps = part.K.tolist(), part.steep().tolist()
        more = [False] * len(rows) if part.more is None else part.more.tolist()
        for j, row in enumerate(rows):
            k = c0 + j
            if k % 500 == 0:
                progress.step(k, total, 'Lier au parcours précédent : morceau {0} sur {1}' if nat is not None
                              else SLOW_TEXT)
            a, b, rc = (row[0], row[1], row[2]), (row[3], row[4], row[5]), rcs[j]
            if nr is not None:                               # (les deux questions ci-dessous, d'un coup)
                if not keeps(*row, rc, steeps[j], DZ_STEP, nr, nt, TOL_Z):
                    continue
            elif nat is not None:
                if gain(*row, rc, nt)[0] <= TOL_Z and \
                        (not steeps[j] or _steep_gain(a, b, reach, by_steps) <= TOL_Z):
                    continue
            else:
                surfs = H.surfaces(a, b, tool, rc)
                if max((_gain(s) for s in surfs), default=0.0) <= TOL_Z and \
                        (not steeps[j] or _steep_gain(a, b, reach, by_steps) <= TOL_Z):
                    continue
            plunge = kinds[j] & _Pieces.PLUNGE
            down = False
            if pos is None or math.dist(pos, a) > 1e-6:
                # une plongée du parcours entier (elle enlève ce que l'outil enlève à son point bas : il ne s'élargit
                # qu'en montant) : rejointe par le fond s'il se peut, sans remonter à son départ au-dessus de la pièce
                down = plunge and b[2] < a[2] - 1e-9 and \
                    _join(moves, pos, b, op, tool, H, x0, y0, res, reach, goal, retract=False)
                if not down:
                    _join(moves, pos, a, op, tool, H, x0, y0, res, reach, goal)
            if nat is not None:
                apply(*row, rc, nt)
            else:
                for surf in surfs:                           # la carte suit l'outil
                    np.minimum(surf[0], surf[1], out=surf[0])
            if more[j] and last == k - 1:                    # la suite du mouvement d'avant, sur le même segment
                if joined is not moves[-1]:
                    joined = moves[-1]
                    seg, parts, first = pieces.source(k)
                    begin = last - first
                joined.x, joined.y, joined.z = b
                joined.cut = (seg, parts, begin, k - first + 1, 0.0)       # (relu en morceaux : `split_moves`)
            elif not down:                                   # (rejointe par le fond : l'outil y est déjà)
                own = kinds[j] >> _Pieces.RATE           # (0 : pas d'avance propre)
                moves.append(Move('plunge' if plunge else 'feed', *b, fin=pieces.rates[own - 1] if own else
                                  bool(kinds[j] & _Pieces.FIN)))
            pos, last = b, k
            n += 1
        del rows, rcs, kinds, steeps, more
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
    if isinstance(pieces, (_Pieces, _Cuts)):             # tableaux : les mêmes segments, rayons et ordre
        if nt is not None:                               # par paquets : la carte ne dépend pas de l'ordre (minimum)
            import numpy as np
            nat = goal.native()
            for _c0, part in pieces.packets(NATIVE_CHUNK):
                nat.stamp(np.column_stack((part.P, part.radii(reach))), nt)
            return goal
        for c0, part in pieces.packets():
            for j, (row, rc) in enumerate(zip(part.P.tolist(), part.radii(reach).tolist())):
                if (c0 + j) % 500 == 0:
                    progress.step(c0 + j, len(pieces), 'Lier au parcours précédent : morceau {0} sur {1}')
                goal.stamp((row[0], row[1], row[2]), (row[3], row[4], row[5]), tool, rc)
        return goal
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
    for m in split_moves(tp.moves):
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
        if not _over(H, p1, p2, tool, rc, x0, y0, res, TOL_Z) and \
                (goal is None or not _over(goal, p1, p2, tool, rc, x0, y0, res, LINK_TOL)):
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


def _swath(run: list, r: float, quad_segs: int) -> list:
    """L'empreinte (rayon `r`) d'un trait. D'un trait qui se recoupe, GEOS rend parfois une surface qui se croise
    elle-même : fausse, et la réunion la refuse (tout le calcul s'arrêtait, 25/12) ; segment par segment."""
    from shapely.geometry import LineString
    whole = LineString(run).buffer(r, quad_segs=quad_segs)
    if whole.is_valid:
        return [whole]
    return [LineString(ab).buffer(r, quad_segs=quad_segs) for ab in zip(run, run[1:])]


def cleared(previous, setup, z: float, tol: float, quad_segs: int = 8, shifts=(), posed=()):
    """Surface (XY) que les parcours d'avant ont creusée jusqu'à la cote `z`
    ou plus bas (fraises : rayon de l'outil ; cônes : rayon à cette hauteur
    au-dessus de la pointe) ; None : rien. `quad_segs` : segments par quart de cercle des empreintes. `shifts`, `posed`
    (`strategies.other_views`) : seulement ce qui est creusé aussi sous chacune des autres copies, et par les parcours
    `posed`."""
    from shapely import union_all
    from shapely.affinity import translate
    from shapely.geometry import MultiPoint
    parts = []
    for tp in cutting(previous):
        tool = setup.tool(tp.tool_id)
        if tool is None or tool.kind == 'laser':
            continue
        lines: dict = {}
        dots: dict = {}
        prev = None
        for m in split_moves(tp.moves):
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
            parts += [g for run in runs for g in _swath(run, r, quad_segs)]
        for r, pts in dots.items():
            parts.append(MultiPoint(pts).buffer(r, quad_segs=quad_segs))
    if not parts:
        return None
    out = whole = union_all(parts)
    for dx, dy in shifts:
        out = out.intersection(translate(whole, -dx, -dy))
    if posed:
        seen = cleared(posed, setup, z, tol, quad_segs, shifts)
        return None if seen is None else out.intersection(seen)
    return out


def uncleared(reg, previous, setup, z: float, tol: float, shifts=(), posed=()):
    """La région `reg` sans ce que les parcours d'avant ont creusé jusqu'à `z` ; None : pas de parcours avant. `shifts`,
    `posed` : voir `cleared`."""
    if not cutting(previous or []):
        return None
    done = cleared(previous, setup, z, tol, shifts=shifts, posed=posed)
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


#: début et suite de l'avertissement de `say_later`
_LATER = ('lier au parcours précédent : « ', '», avec un outil plus gros, est usiné après')


def say_later(setup, op, tp) -> None:
    """L'avertissement « usiné après » de `tp`, parcours lié de `op`, d'après les opérations actives d'aujourd'hui : un
    parcours repris de la mémoire, ou déjà dans la liste, gardait celui d'une opération éteinte depuis (24/12)."""
    later = later_bigger(setup, op)
    said = [f'{_LATER[0]}{later} {_LATER[1]} — placer les gros outils avant (gamme du plus gros au plus fin)'] \
        if later else []
    old = [w for w in tp.warnings if isinstance(w, str) and w.startswith(_LATER[0]) and _LATER[1] in w]
    if old != said:
        tp.warnings = [w for w in tp.warnings if w not in old] + said


def _same_place(a, b) -> bool:
    """Les deux opérations usinent-elles (peut-être) les mêmes objets ?"""
    if a.items and b.items:
        return bool(set(a.items) & set(b.items))
    if a.items or b.items:
        return True                                      # objets d'un côté, couleurs de l'autre : prudence
    return not a.sources or not b.sources or bool(set(a.sources) & set(b.sources))
