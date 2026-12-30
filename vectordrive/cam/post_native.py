"""Ce qui suit le calcul d'un parcours, par le moteur natif (`vdpathops`, Rust, module `post`) : lissage en arcs
(`arcfit.fit_moves`), temps estimé (`timing`), longueurs et encombrement (`model.Toolpath`), coupes de la simulation,
carte de hauteurs d'un maillage (`advanced`), avances d'une passe (`strategies`), lignes d'un programme G-code ou SimPL
(les post-processeurs des plugins). Mêmes résultats au bit près, mêmes programmes à l'octet près.

Chaque fonction rend None (ou False) quand le moteur ne prend pas le cas : le code Python de l'appelant fait alors le
travail. Il le fait toujours si le moteur manque ou est d'une version sans ces fonctions (`POST_API`), si ses calculs ne
donnent pas les bits de `math` (sonde à la première demande), ou si la variable d'environnement
VECTORDRIVE_POST_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import math
import os
import random

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions attendue du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_POST_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'POST_API', 0) == API and not FORCE_PYTHON else None
#: mouvements de coupe imprimés d'un coup par la simulation (entre deux : l'avancement, Annuler)
ROWS = 1000

_SAME_MATH = None


def _same_math() -> bool:
    """Les fonctions de calcul du moteur donnent-elles les bits de Python ? (une fois : 2 000 triplets)"""
    global _SAME_MATH
    if _SAME_MATH is None:
        r = random.Random(1467)
        rows = [tuple(r.uniform(-1, 1) * 10.0 ** r.randint(-9, 4) for _ in range(3)) for _ in range(2000)]
        rows += [(0.0, 0.0, 0.0), (1.0, -0.0, 0.0), (-1.0, -0.0, 2.0), (0.0, -1.0, -0.0), (3.0, 4.0, 12.0)]
        _SAME_MATH = all(
            NATIVE.post_math(x, y, z) == (x ** 2, x % (2 * math.pi), math.dist((x, y, z), (0.0, 0.0, 0.0))) and
            NATIVE.fao_math(x, y)[:4] == (math.hypot(x, y), math.atan2(y, x), math.cos(x), math.sin(x)) and
            (abs(x) > 1 or NATIVE.fao_math(x, y)[4] == math.acos(x)) for x, y, z in rows)
    return _SAME_MATH


def ready() -> bool:
    """Le moteur natif est-il employé ?"""
    return NATIVE is not None and _same_math()


def _on_moves(name: str, moves, *args):
    """`name(moves, Move, Rate, *args)` du moteur, ou None."""
    from .model import Move, Rate
    if type(moves) is not list or not ready():
        return None
    try:
        return getattr(NATIVE, name)(moves, Move, Rate, *args)
    except (TypeError, ValueError, AttributeError, OverflowError):
        return None


# --- parcours -----------------------------------------------------------------------------------------------------
def lengths(moves):
    """`Toolpath.lengths`."""
    return _on_moves('post_lengths', moves)


def box(moves, arcs: bool, cuts: bool = False):
    """(x0, y0, z0, x1, y1, z1) des bouts des mouvements ; `arcs` : avec le ventre des arcs ; `cuts` : bouts des rapides
    exceptés. () : aucun point ; None : au code Python."""
    got = _on_moves('post_box', moves, arcs, cuts)
    if not got:
        return got if got is None or not arcs else None
    return tuple(v if k < 0 else getattr(moves[k], 'xyz'[i % 3]) for i, (k, v) in enumerate(got))


def seconds(moves, ask, feeds, accel: float, rapid: float, cos_lim: float):
    """`timing.path_seconds` ; `ask(rang)` : la vitesse (mm/min) du mouvement de coupe de ce rang."""
    return _on_moves('post_seconds', moves, ask, feeds, accel, rapid, cos_lim)


def cumulative(moves, ask, feeds, rapid: float, t: float):
    """`timing.cumulative` d'un parcours commencé au temps `t`."""
    return _on_moves('post_cumul', moves, ask, feeds, rapid, t)


def fit_moves(moves, tol: float):
    """`arcfit.fit_moves`."""
    from . import arcfit as A
    from . import arcfit_native as AN
    if NATIVE is None or AN._native() is None or type(A.MIN_SEGMENTS) is not int or A.MIN_SEGMENTS < 1:
        return None
    return _on_moves('post_fit', moves, tol, A.MIN_SEGMENTS, A.MAX_RADIUS, A.MAX_SWEEP)


def cut_rows(moves, start: int, prev, top: float, tol: float):
    """Les coupes qui se suivent dès `moves[start]`, parties de `prev`, `ROWS` au plus : (rang d'après, segments sous
    `top` (n, 6)), ou None. Aucun mouvement ne doit avoir de découpe (`Move.cut`)."""
    import numpy as np
    got = _on_moves('post_cut_rows', moves, start, ROWS, prev, top, tol)
    return None if got is None else (got[0], np.frombuffer(got[1]).reshape(-1, 6))


def steps_box(steps):
    """(x0, y0, x1, y1) des pas d'une suite de `rapid_check`, ou None (un cycle parmi eux, suite vide)."""
    return NATIVE.post_steps_box(steps) if NATIVE is not None and type(steps) is list else None


def feed_along(em, pts, z: float, start: int = 1) -> None:
    """`em.feed(p[0], p[1], z)` pour chaque point de `pts[start:]`."""
    if type(pts) is list and len(pts) - start > 3 and ready():
        from .model import Move                          # (appelée par trait : un import coûte plus qu'un trait court)
        from .strategies import Emitter
        got = NATIVE.post_feeds(Move, em.moves, em.pos, pts, start, z, bool(em.fin)) if type(em) is Emitter else None
        if got is not None:
            em.pos = got
            return
    for p in pts[start:]:
        em.feed(p[0], p[1], z)


def cum(pts):
    """`strategies._cum`, ou None."""
    fn = getattr(NATIVE, 'post_cum', None) if type(pts) is list else None
    return fn(pts) if fn is not None and ready() else None


def ramp_lap(em, spts, sabs, z_from: float, z: float, run: float, turns: int, rest: float, clean: bool) -> bool:
    """`strategies._ramp_lap` à fond plat, l'outil déjà à `z_from` au départ : ses mouvements ajoutés ; faux : rien
    d'ajouté, au code Python."""
    fn = getattr(NATIVE, 'post_ramp', None) if type(spts) is list and type(sabs) is list else None
    if fn is None or not ready():
        return False
    from .model import Move
    from .strategies import Emitter
    if type(em) is not Emitter:
        return False
    got = fn(Move, em.moves, em.pos, spts, sabs, z_from, z, run, turns, rest, bool(clean), bool(em.fin))
    if got is None:
        return False
    em.pos = got
    return True


def ring_from(pts, m):
    """`strategies.begin_at`, ou None."""
    if type(pts) is not list or len(m) < 2 or not ready():
        return None
    return NATIVE.post_ring(pts, m[0], m[1])


def start_rank(pts, here):
    """Le rang du sommet d'un contour fermé le plus proche de `here` (`strategies._start_nearest`), ou None."""
    fn = getattr(NATIVE, 'post_start', None) if type(pts) is list and len(pts) > 8 else None
    return fn(pts, here[0], here[1]) if fn is not None and ready() else None


def heightmap(tris, x0: float, y0: float, nx: int, ny: int, res: float):
    """`advanced.heightmap_from_triangles`, ou None ; `tris` : tableau (n, 3, 3)."""
    import numpy as np
    from ..core import progress
    if NATIVE is None or nx < 1 or ny < 1:
        return None
    flat = np.ascontiguousarray(tris, dtype=np.float64).reshape(-1)
    H = np.full((ny, nx), -np.inf)
    k = 0
    while k < len(tris):
        progress.check()
        try:
            k = NATIVE.post_heightmap(H, flat, k, float(x0), float(y0), float(res))
        except (TypeError, ValueError, BufferError):
            return None
        if k is None:
            return None
    return H


# --- programmes (post-processeurs des plugins) --------------------------------------------------------------------
def number_format():
    """`format_nb(x, m, n)` des programmes SimPL (`post_nb` ; None pour un nombre à laisser au code Python), ou None."""
    return NATIVE.post_nb if NATIVE is not None else None


def iso_moves(moves, *args):
    """Les mouvements d'un parcours en lignes de G-code (`post_iso`, voir le moteur), ou None."""
    return _on_moves('post_iso', moves, *args)


def iso_check(moves, *args):
    """Bornes des mouvements, avances vérifiées (`post_iso_check`, voir le moteur), ou None."""
    return _on_moves('post_iso_check', moves, *args)


def simpl_lines(kind: str):
    """Les suites de droites et d'arcs d'un programme SimPL : `kind` '' (`post_simpl`) ou 'v7' (`post_simpl_v7`), ou
    None."""
    return getattr(NATIVE, 'post_simpl_v7' if kind == 'v7' else 'post_simpl') if ready() else None


def simpl_points(moves):
    """Les points (nature, x, y, z, cx, cy) en mètres d'une suite de mouvements, arcs gardés, ou None."""
    return _on_moves('post_points', moves)


def simpl_box(points):
    """(z mini, x mini, y mini, x maxi, y maxi) en mm de ces points, arcs suivis, ou None."""
    return NATIVE.post_points_box(points) if type(points) is list and ready() else None
