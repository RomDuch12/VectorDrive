"""Enroulement des parcours sur un cylindre ou un cône, usinés sur une
machine 3 axes (TypeEdit : FAO ▸ Enroulement cylindrique / conique,
`ID_CMDFAO_CYL_MAPPING`, `ID_CMDFAO_CON_MAPPING`).

La pièce est couchée, son axe parallèle à Y (`*_y`) ou à X (`*_x`). Le
dessin, à plat, s'enroule autour d'elle : l'écart à la génératrice du
dessus (`origin`, mesuré en travers de l'axe) devient un arc de la
circonférence de rayon `radius` (comme TypeEdit : « la circonférence donnée
par le premier rayon correspond à l'axe 0X »), puis la profondeur est
reprise à la verticale du point de la surface (projection parallèle :
l'outil reste vertical). Cône : rayon `radius` à la cote 0 de l'axe,
`radius2` à la cote `length`, axe horizontal ; les lignes du dessin
parallèles à l'axe suivent ses génératrices.

Repère : Z = 0 sur le dessus de la pièce, à la génératrice `origin` et à
la cote 0 de l'axe. Les mouvements au dégagement gardent leur hauteur,
relevée du point le plus haut de la surface ; les autres suivent la
surface, découpés pour que la flèche des cordes reste sous la tolérance.
Tout cas douteux (rayon nul, dessin au-delà de la pointe du cône ou de
plus d'un quart de tour, arcs) est refusé : rien n'est écrit plutôt
qu'un parcours faux.
"""
from __future__ import annotations

import math
import os
import threading
from dataclasses import dataclass

from ..core import progress
from .model import Move

MODES = {
    'none': 'Aucun',
    'cylindre_y': 'Cylindre, axe selon Y',
    'cylindre_x': 'Cylindre, axe selon X',
    'cone_y': 'Cône, axe selon Y',
    'cone_x': 'Cône, axe selon X',
    'surface': 'Surface d\'une pièce STEP (projection parallèle)',
    'locale': 'Surface d\'une pièce, le long d\'une courbe guide (projection locale)',
}
#: angle depuis le dessus (°) au-delà duquel on prévient : l'outil vertical attaque en biais
WARN_ANGLE = 60.0
#: au-delà, refusé (l'outil frôlerait le flanc de la pièce)
MAX_ANGLE = 85.0


@dataclass
class Wrap:
    mode: str
    radius: float
    origin: float = 0.0
    radius2: float = 0.0
    length: float = 0.0

    @classmethod
    def of(cls, op) -> 'Wrap | None':
        """L'enroulement d'une opération (None : à plat)."""
        mode = getattr(op, 'wrap', 'none') or 'none'
        if mode == 'none':
            return None
        return cls(mode, float(getattr(op, 'wrap_radius', 0.0) or 0.0), float(getattr(op, 'wrap_origin', 0.0) or 0.0),
                   float(getattr(op, 'wrap_radius2', 0.0) or 0.0), float(getattr(op, 'wrap_length', 0.0) or 0.0))

    @property
    def cone(self) -> bool:
        return self.mode.startswith('cone')

    def problem(self) -> str:
        """Réglage impossible (texte), ou vide."""
        if self.mode not in MODES:
            return f'enroulement « {self.mode} » inconnu'
        if self.mode == 'surface':
            return ''
        if self.radius <= 0:
            return 'enroulement : rayon de la pièce à indiquer'
        if self.cone and (self.radius2 <= 0 or self.length <= 0):
            return 'enroulement conique : second rayon et longueur entre les deux rayons à indiquer'
        return ''

    def split(self, x: float, y: float) -> tuple[float, float]:
        """(en travers de l'axe, le long de l'axe)."""
        return (x, y) if self.mode.endswith('_y') else (y, x)

    def join(self, u: float, a: float) -> tuple[float, float]:
        return (u, a) if self.mode.endswith('_y') else (a, u)

    def radius_at(self, a: float) -> float:
        if not self.cone:
            return self.radius
        return self.radius + (self.radius2 - self.radius) * a / self.length

    def angle(self, u: float) -> float:
        """Angle (rad) depuis la génératrice du dessus."""
        return (u - self.origin) / self.radius

    def surface(self, x: float, y: float) -> tuple[float, float, float]:
        """Point de la surface sous le point (x, y) du dessin enroulé : (X, Y, Z)."""
        u, a = self.split(x, y)
        t, r = self.angle(u), self.radius_at(a)
        X, Y = self.join(self.origin + r * math.sin(t), a)
        return X, Y, r * math.cos(t) - self.radius


def _foot(tool) -> list:
    """Le pied de l'outil : [(dx, dy, hauteur de son profil)], son axe compris ; [] sans outil."""
    if tool is None or not tool.diameter > 0:
        return []
    import numpy as np
    from .advanced import tool_profile
    r = tool.diameter / 2
    rho = np.array([r / 3, 2 * r / 3, r])
    prof = tool_profile(tool, rho)
    return [(0.0, 0.0, 0.0)] + [(d * math.cos(k * math.pi / 12), d * math.sin(k * math.pi / 12), float(h))
                                for d, h in zip(rho, prof) if math.isfinite(h) for k in range(24)]


def _over(z_at, foot, x: float, y: float) -> float:
    """La hauteur où la pointe de l'outil, à la verticale de (x, y), touche la surface `z_at` par un point de son
    pied : sur une pente, son bord touche avant son axe."""
    found = [z_at(x + dx, y + dy) - h for dx, dy, h in foot]
    return max((z for z in found if math.isfinite(z)), default=-math.inf)


_PART_LOCK = threading.Lock()
_PARTS: dict = {}                                        # {(mode, fichier, date, taille) : [triangles, carte]}, les derniers


def is_round(op) -> bool:
    """Opération enroulée sur un cylindre ou un cône (les autres sont à plat, ou projetées sur une pièce modelée)."""
    return (getattr(op, 'wrap', 'none') or 'none').startswith(('cylindre', 'cone'))


def _part_key(op):
    mode, path = getattr(op, 'wrap', 'none') or 'none', getattr(op, 'wrap_model', '') or ''
    if mode not in ('surface', 'locale') or not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    return mode, str(path), st.st_mtime_ns, st.st_size


def part_triangles(op):
    """Les triangles de la pièce d'une opération projetée ; gardés tant que le fichier ne change pas. Lève l'erreur du
    lecteur si le fichier est illisible."""
    key = _part_key(op)
    with _PART_LOCK:
        if key in _PARTS:
            return _PARTS[key][0]
    path = getattr(op, 'wrap_model', '')
    if op.wrap == 'surface':
        from ..io.neostep import step3d
        tris = step3d.lire_modele(path).triangles
    else:
        from ..io import model3d
        tris = model3d.load(path).triangles
    if key is not None:
        with _PART_LOCK:
            while len(_PARTS) >= 2:
                _PARTS.pop(next(iter(_PARTS)))
            _PARTS[key] = [tris, None]
    return tris


def part_map(op) -> 'PartMap | None':
    """La carte des hauteurs de la pièce d'une opération projetée ; None : à plat, pièce ronde, fichier absent ou
    illisible (elle n'est alors pas contrôlée)."""
    key = _part_key(op)
    if key is None:
        return None
    try:
        tris = part_triangles(op)
        with _PART_LOCK:
            entry = _PARTS.get(key)
        if entry is None or not len(tris):
            return None
        if entry[1] is None:
            entry[1] = PartMap(tris)
        return entry[1]
    except progress.Cancelled:
        raise
    except Exception:                                    # noqa: BLE001 — fichier tiers
        return None


def unread_parts(ops) -> list:
    """Les opérations projetées dont la pièce n'est pas encore lue (la lecture d'un gros STEP prend des secondes)."""
    keys = [(o, _part_key(o)) for o in ops]
    with _PART_LOCK:
        return [o for o, k in keys if k is not None and (k not in _PARTS or _PARTS[k][1] is None)]


def read_parts(ops) -> None:
    """Lit d'avance les pièces de ces opérations (dans un fil : avancement, Annuler)."""
    for i, op in enumerate(ops):
        progress.step(i, len(ops))
        part_map(op)


class PartMap:
    """Hauteur d'une pièce modelée vue de dessus, son dessus à Z = 0, pour CONTRÔLER les parcours projetés : en chaque
    point, la plus basse des mailles voisines. Près d'une paroi raide elle dit donc un peu moins de matière (une maille,
    au plus 1/2000 de la pièce ou 0,05 mm), jamais plus : pas de fausse alerte ; −inf hors de la pièce."""

    def __init__(self, tris):
        import numpy as np
        pts = np.asarray(tris, dtype=float).reshape(-1, 3)
        (x0, y0), (x1, y1) = pts[:, :2].min(0), pts[:, :2].max(0)
        smap = SurfaceMap(tris, (x0, y0, x1, y1), 0.05)
        self.x0, self.y0, self.res = smap.x0, smap.y0, smap.res
        H = np.pad(np.where(np.isfinite(smap.H), smap.H, -np.inf), 1, constant_values=-np.inf)
        for axis in (0, 1):                              # la plus basse des 3 × 3 mailles voisines
            H = np.minimum(np.minimum(H, np.roll(H, 1, axis)), np.roll(H, -1, axis))
        self.H = H[1:-1, 1:-1].astype(np.float32)

    def z(self, x: float, y: float) -> float:
        i, j = round((x - self.x0) / self.res), round((y - self.y0) / self.res)
        if 0 <= i < self.H.shape[1] and 0 <= j < self.H.shape[0]:
            return float(self.H[j, i])
        return -math.inf

    def heights(self, x, y):
        import numpy as np
        i = np.rint((x - self.x0) / self.res).astype(int)
        j = np.rint((y - self.y0) / self.res).astype(int)
        on = (i >= 0) & (i < self.H.shape[1]) & (j >= 0) & (j < self.H.shape[0])
        return np.where(on, self.H[np.where(on, j, 0), np.where(on, i, 0)], -np.inf)


def surface_of(op, origin=None):
    """(x, y) du programme → Z de la pièce ronde, ou de la pièce modelée d'une projection, sous ce point (Z de départ
    compris ; −inf à côté d'elle) ; None pour une opération à plat, ou une pièce illisible. `origin` : le zéro du
    programme, en mm du dessin."""
    w = Wrap.of(op)
    if w is None or w.mode not in MODES or is_round(op) and w.problem():
        return None
    ox, oy = (float(origin[0]), float(origin[1])) if origin is not None else (0.0, 0.0)
    z0 = float(getattr(op, 'z_start', 0.0) or 0.0)
    if not is_round(op):
        part = part_map(op)
        return None if part is None else lambda x, y: part.z(x + ox, y + oy) + z0

    def height(x: float, y: float) -> float:
        u, a = w.split(x + ox, y + oy)
        r, d = w.radius_at(a), abs(u - w.origin)
        return math.sqrt(r * r - d * d) - w.radius + z0 if r > d else -math.inf
    return height


class RoundStock:
    """La pièce ronde comme brut de la vérification des rapides (`rapid_check`) : `inside`, `top`, `heights`."""

    def __init__(self, op, plate=None, origin=None):
        w = self.wrap = Wrap.of(op)
        self.z0 = float(getattr(op, 'z_start', 0.0) or 0.0)
        self.origin = (float(origin[0]), float(origin[1])) if origin is not None else (0.0, 0.0)
        lo, hi = (-w.length, 2 * w.length) if w.cone else (-math.inf, math.inf)
        if plate is not None and plate.width > 0 and plate.height > 0:       # sa longueur : celle de la plaque
            lo = w.split(plate.x, plate.y)[1]
            hi = w.split(plate.x + plate.width, plate.y + plate.height)[1]
        self.lo, self.hi = lo, hi
        self.top = self.z0 + (max(w.radius_at(lo), w.radius_at(hi)) - w.radius if w.cone else 0.0)

    def heights(self, x, y):
        import numpy as np
        x, y = np.broadcast_arrays(np.asarray(x, dtype=float) + self.origin[0],
                                   np.asarray(y, dtype=float) + self.origin[1])
        u, a = self.wrap.split(x, y)
        r, d = self.wrap.radius_at(a) + np.zeros(a.shape), np.abs(u - self.wrap.origin)
        on = (r > d) & (a >= self.lo - 1e-9) & (a <= self.hi + 1e-9)
        return np.where(on, np.sqrt(np.maximum(r * r - d * d, 0.0)) - self.wrap.radius + self.z0, -1e9)

    def inside(self, x, y):
        return self.heights(x, y) > -1e8


class PartStock:
    """La pièce modelée d'un parcours projeté comme brut de la vérification des rapides, comme `RoundStock`."""

    def __init__(self, op, origin=None):
        self.part = part_map(op)
        self.top = float(getattr(op, 'z_start', 0.0) or 0.0)
        self.origin = (float(origin[0]), float(origin[1])) if origin is not None else (0.0, 0.0)

    def heights(self, x, y):
        import numpy as np
        x, y = np.broadcast_arrays(np.asarray(x, dtype=float) + self.origin[0],
                                   np.asarray(y, dtype=float) + self.origin[1])
        return np.maximum(self.part.heights(x, y) + self.top, -1e9)

    def inside(self, x, y):
        return self.heights(x, y) > -1e8


def _round_key(op) -> tuple:
    """La pièce ronde d'une opération ; le second rayon et la longueur d'un cône ne comptent pas pour un cylindre (ils
    restent dans l'opération quand on change d'enroulement)."""
    w = Wrap.of(op)
    return (w.mode, w.radius, w.origin) + ((w.radius2, w.length) if w.cone else ())


def round_stock(ops, plate=None, origin=None):
    """Le brut d'opérations toutes enroulées sur la même pièce ronde, ou projetées sur la même pièce modelée ; None
    sinon."""
    ops = [o for o in ops if o is not None and getattr(o, 'kind', '') != 'instruction']
    if not ops or any(surface_of(o) is None for o in ops):
        return None
    if len({_round_key(o) if is_round(o) else _part_key(o) for o in ops}) > 1:
        return None
    op = max(ops, key=lambda o: float(getattr(o, 'z_start', 0.0) or 0.0))
    return RoundStock(op, plate, origin) if is_round(op) else PartStock(op, origin)


def flat(moves: list, op) -> list | None:
    """Les mouvements d'un parcours enroulé sur un cylindre ou un cône, remis à plat (points alignés réunis) ; None
    s'ils ne se déroulent pas."""
    w, z_at = Wrap.of(op), surface_of(op) if is_round(op) else None
    if z_at is None or any(m.is_arc for m in moves):
        return None
    out = []
    for m in moves:
        u, a = w.split(m.x, m.y)
        r = w.radius_at(a)
        if r <= 0 or abs(u - w.origin) > r:
            return None
        x, y = w.join(w.origin + w.radius * math.asin((u - w.origin) / r), a)
        n = Move(m.kind, x, y, m.z - z_at(m.x, m.y), fin=m.fin)
        if len(out) > 1 and out[-1].kind == out[-2].kind == n.kind == 'feed':
            p, q = out[-2], out[-1]
            s = (q.x - p.x, q.y - p.y, q.z - p.z)
            t = (n.x - q.x, n.y - q.y, n.z - q.z)
            ls, lt = math.hypot(*s), math.hypot(*t)
            if ls > 1e-9 and lt > 1e-9 and math.dist([v / ls for v in s], [v / lt for v in t]) < 1e-4:
                out.pop()
        out.append(n)
    return out


def _thread_runs(moves: list, safe_z: float) -> list | None:
    """Les filets d'un taraudage à plat : [(rang du premier mouvement sous le dégagement, rang après le dernier, axe
    x, y)] ; None : un filet dont l'axe ne se retrouve pas."""
    from .post import _helix_center
    out, i = [], 0
    while i < len(moves):
        j = i
        while j < len(moves) and moves[j].z < safe_z - 1e-9:
            j += 1
        if any(m.kind != 'rapid' for m in moves[i:j]):
            c = _helix_center(moves[i:j])
            if c is None:
                return None
            out.append((i, j, c))
        i = max(j, i + 1)
    return out


def rigid_threads(moves: list[Move], safe_z: float, lay) -> tuple[list[Move], list[str]]:
    """Un taraudage enroulé ou projeté : chaque filet posé d'un bloc, à la place et à la hauteur de l'axe de son trou.
    Point par point, sa cote suivait la pente de la pièce à chaque tour (jusqu'à 0,3 mm sur un pas de 0,7 : filet
    détruit, 25/12). `lay` : l'enroulement (mouvements → mouvements, avertissements), donné ici d'un perçage par
    filet et de son approche."""
    runs = _thread_runs(moves, safe_z)
    if not runs:
        return lay(moves)
    sketch = []
    for i, j, (cx, cy) in runs:
        a, low = moves[i], min(m.z for m in moves[i:j])
        near = a.z if a.kind == 'rapid' else safe_z
        for x, y, kind, z in ((cx, cy, 'rapid', near), (cx, cy, 'plunge', low), (a.x, a.y, 'rapid', near)):
            sketch += [Move('rapid', x, y, safe_z), Move(kind, x, y, z), Move('rapid', x, y, safe_z)]
    laid, warnings = lay(sketch)
    if not laid:
        return laid, warnings
    if len(laid) != len(sketch):                         # (jamais : rien à découper dans des montées droites)
        return lay(moves)
    out, k = [], 0
    for r, (i, j, (cx, cy)) in enumerate(runs):
        high, near, bottom, start = (laid[9 * r + n] for n in (0, 1, 4, 7))
        dx, dy, dz = bottom.x - cx, bottom.y - cy, bottom.z - min(m.z for m in moves[i:j])
        end = j                                          # la remontée au-dessus du trou est à lui aussi
        while end < len(moves) and abs(moves[end].x - moves[j - 1].x) + abs(moves[end].y - moves[j - 1].y) < 1e-9 and \
                moves[end].z >= safe_z - 1e-9:
            end += 1
        for n in range(k, end):
            m = moves[n]
            z = m.z + high.z - safe_z if m.z >= safe_z - 1e-9 else m.z + dz
            if n == i and m.kind == 'rapid':             # l'approche : au-dessus de la pièce, bord de l'outil compris
                z = max(near.z, start.z)
            out.append(Move(m.kind, m.x + dx, m.y + dy, z, fin=m.fin))
        k = end
    return out + [Move(m.kind, out[-1].x, out[-1].y, m.z + high.z - safe_z, fin=m.fin) for m in moves[k:]], warnings


def bent_thread(moves: list) -> bool:
    """Un filet de ces mouvements monte-t-il irrégulièrement (enroulé point par point, avant le 25/12) ?"""
    lo, hi, turn = 0.0, 0.0, 0
    for a, b in zip(moves, moves[1:]):
        dz, side = b.z - a.z, math.hypot(b.x - a.x, b.y - a.y)
        if b.kind != 'feed' or side < 1e-9 or abs(dz) < 1e-9:       # (l'entrée et la sortie sont à plat)
            turn = 0
            continue
        slope = dz / side
        lo, hi, turn = (min(lo, slope), max(hi, slope), turn + 1) if turn else (slope, slope, 1)
        if turn > 8 and hi - lo > 0.02:
            return True
    return False


def low_rapids_hit(moves: list, op, tool) -> bool:
    """Un rapide bas de ce parcours enroulé (approche, ou traversée) touche-t-il la pièce, bord de l'outil compris ?"""
    z_at, foot = surface_of(op), _foot(tool)
    if z_at is None or not foot:
        return False
    prev = None
    for m in moves:
        if m.kind == 'rapid':
            z = m.z - z_at(m.x, m.y)
            aside = prev is not None and math.hypot(m.x - prev.x, m.y - prev.y) > 1e-6
            if (aside and z <= 0.0 or 0.0 < z < op.safe_z) and m.z < _over(z_at, foot, m.x, m.y) - 0.01:
                return True
            if aside and min(prev.z, m.z) < op.safe_z + max(z_at(prev.x, prev.y), z_at(m.x, m.y)) - 1e-6 and any(
                    prev.z + f * (m.z - prev.z) < _over(z_at, foot, prev.x + f * (m.x - prev.x),
                                                        prev.y + f * (m.y - prev.y)) - 0.02 for f in (0.25, 0.5, 0.75)):
                return True                              # traversée droite sous le haut de la pièce
        prev = m
    return False


def apply(moves: list[Move], wrap: Wrap, safe_z: float, tol: float = 0.01, tool=None) -> tuple[list[Move], list[str]]:
    """Parcours enroulé et avertissements ; liste vide si refusé. `tool` : ses rapides bas (hauteur d'approche) passent
    au-dessus de la pièce sur toute la largeur de l'outil, pas seulement sous son axe."""
    p = wrap.problem()
    if p:
        return [], [p]
    if not moves:
        return [], []
    if any(m.is_arc for m in moves):
        return [], ['enroulement : parcours avec des arcs (importé) — non pris en charge']
    low = [m for m in moves if m.z < safe_z - 1e-9]
    axial = [wrap.split(m.x, m.y)[1] for m in moves]
    if min(wrap.radius_at(a) for a in axial) <= tol:
        return [], ['enroulement conique : le dessin dépasse la pointe du cône']
    worst = max((abs(wrap.angle(wrap.split(m.x, m.y)[0])) for m in low), default=0.0)
    if math.degrees(worst) > MAX_ANGLE:
        return [], [f'enroulement : le dessin couvre {math.degrees(worst):.0f}° depuis le dessus de la pièce '
                    f'(au plus {MAX_ANGLE:.0f}°) — rien d\'écrit']
    warnings = []
    if math.degrees(worst) > WARN_ANGLE:
        warnings.append(f'enroulement : jusqu\'à {math.degrees(worst):.0f}° depuis le dessus — l\'outil vertical '
                        'attaque la surface en biais, vérifier')
    r_max = max(wrap.radius_at(a) for a in axial)
    top = r_max - wrap.radius if wrap.cone else 0.0          # point le plus haut de la surface (θ = 0)
    step = 2 * math.acos(1 - tol / r_max) if tol < r_max else math.pi / 8
    step = min(step, math.radians(5))
    foot = _foot(tool)

    def z_at(X, Y):
        u, a = wrap.split(X, Y)
        r, d = wrap.radius_at(a), abs(u - wrap.origin)
        return math.sqrt(r * r - d * d) - wrap.radius if r > d else -math.inf

    def mapped(kind, x, y, z, high, fin=False):
        X, Y, zs = wrap.surface(x, y)
        if kind == 'rapid' and foot and not high and z > 0:
            zs = max(zs, _over(z_at, foot, X, Y))
        return Move(kind, X, Y, z + top if high else zs + z, fin=fin)

    if foot and low:                                     # au plus raide : ce que le bord de l'outil creuse de plus
        m = max(low, key=lambda m: abs(wrap.angle(wrap.split(m.x, m.y)[0])))
        X, Y, zs = wrap.surface(m.x, m.y)
        more = _over(z_at, foot, X, Y) - zs
        if more > 0.1:
            warnings.append(f'enroulement : l\'outil reste vertical, son bord creuse jusqu\'à {more:.2f} mm de plus '
                            'que la profondeur là où la pièce est la plus en pente (un outil plus fin en creuse moins)')

    out = []
    prev = None
    for m in moves:
        high = m.z >= safe_z - 1e-9
        if prev is not None and not (high and prev[3]):
            t0 = wrap.angle(wrap.split(prev[0], prev[1])[0])
            t1 = wrap.angle(wrap.split(m.x, m.y)[0])
            n = math.ceil(abs(t1 - t0) / step - 1e-9)
            for k in range(1, n):
                f = k / n
                x, y, z = (prev[0] + f * (m.x - prev[0]), prev[1] + f * (m.y - prev[1]),
                           prev[2] + f * (m.z - prev[2]))
                out.append(mapped(m.kind, x, y, z, z >= safe_z - 1e-9, m.fin))
        out.append(mapped(m.kind, m.x, m.y, m.z, high, m.fin))
        prev = (m.x, m.y, m.z, high)
    return out, warnings


def side_bite(moves: list, wrap: Wrap, safe_z: float, r: float, edges, least: float = 0.1) -> float:
    """Ce que la fraise de rayon `r`, restée verticale, coupe de côté au-delà du trait enroulé (mm, au pire ; 0 sous
    `least`). `moves` et le trait (`edges()` : ses côtés, N × 2 points) à plat. Vus de dessus, le trait et le centre de
    l'outil se rapprochent là où la pièce est en pente, l'outil ne rétrécit pas. Compté seulement où son bout touche la
    pièce : du côté qui descend, celui d'une poche peu profonde passe au-dessus. Un décalage voulu à plat n'est pas
    compté."""
    import numpy as np
    import shapely

    def laid(q):
        u, s = (q[:, 0], q[:, 1]) if wrap.mode.endswith('_y') else (q[:, 1], q[:, 0])
        R = wrap.radius_at(s)
        return wrap.origin + R * np.sin(wrap.angle(u)), s, R * np.cos(wrap.angle(u)) - wrap.radius
    M = np.array([(m.x, m.y, m.z, m.kind != 'rapid' and m.z < safe_z - 1e-9) for m in moves], dtype=float)
    on = M[1:, 3] > 0
    a, b = M[:-1, :3][on], M[1:, :3][on]
    P = np.concatenate([a + f * (b - a) for f in (0.02, 0.5, 0.98)])     # (dans un angle, deux côtés aussi près)
    u, s = (P[:, 0], P[:, 1]) if wrap.mode.endswith('_y') else (P[:, 1], P[:, 0])
    t = np.minimum(np.abs(wrap.angle(u)) + r / wrap.radius, math.pi / 2)
    lean = abs(wrap.radius2 - wrap.radius) / wrap.length if wrap.cone else 0.0
    most = r * (1 - wrap.radius_at(s) / wrap.radius * np.cos(t) + lean * np.sin(t))     # jamais plus, à cet endroit
    order = np.argsort(-most, kind='stable')
    order = order[most[order] > least]
    if not len(order) or not len(sides := edges()):
        return 0.0
    tree, worst = shapely.STRtree(shapely.linestrings(sides)), least
    for k in range(0, len(order), 4096):                 # du plus en pente au plus plat
        now = order[k:k + 4096]
        if most[now[0]] <= worst:
            break
        q = P[now]
        near = tree.nearest(shapely.points(q[:, :2]))
        a, v = sides[near, 0], sides[near, 1] - sides[near, 0]
        at = np.clip(((q[:, :2] - a) * v).sum(1) / np.maximum((v * v).sum(1), 1e-18), 0.0, 1.0)
        line = a + v * at[:, None]
        (u0, s0, z0), (u1, s1) = laid(q), laid(line)[:2]
        low = np.hypot(u1 - u0, s1 - s0)                 # de l'outil au trait, vus de dessus
        far = np.minimum(r, np.hypot(*(q[:, :2] - line).T))      # le bord de l'outil
        for f in np.linspace(1.0, 0.0, 16, endpoint=False):
            d = low + f * (far - low)
            e = d / np.maximum(low, 1e-9)
            R, x = wrap.radius_at(s0 + e * (s1 - s0)), u0 + e * (u1 - u0) - wrap.origin
            z = np.sqrt(np.maximum(R * R - x * x, 0.0)) - wrap.radius
            hit = (low > 1e-6) & (np.abs(x) < R) & (z > z0 + q[:, 2] + 0.01)
            worst = max(worst, float((d - low)[hit].max(initial=0.0)))
    return worst if worst > least else 0.0


class SurfaceMap:
    """Hauteur de la surface d'une pièce maillée vue de dessus, dessus de la
    pièce à Z = 0 (comme la finition 3D), lue par interpolation bilinéaire ;
    nan hors de la pièce."""

    def __init__(self, tris, bounds, res: float, margin: float = 0.0):
        import numpy as np
        from .advanced import heightmap_from_triangles
        tris = np.asarray(tris, dtype=float)
        self.top = float(tris.reshape(-1, 3)[:, 2].max())
        x0, y0, x1, y1 = bounds
        self.res = max(res, (x1 - x0) / 2000, (y1 - y0) / 2000, 1e-3)
        self.x0, self.y0 = x0 - self.res, y0 - self.res
        self.nx = int(math.ceil((x1 - x0) / self.res)) + 3
        self.ny = int(math.ceil((y1 - y0) / self.res)) + 3
        more = math.ceil(margin / self.res)              # le bord de l'outil dépasse le parcours : des mailles en plus,
        self.x0, self.y0 = self.x0 - more * self.res, self.y0 - more * self.res      # les autres aux mêmes points
        self.nx, self.ny = self.nx + 2 * more, self.ny + 2 * more
        self.H = heightmap_from_triangles(tris, self.x0, self.y0, self.nx, self.ny, self.res) - self.top

    def z(self, x: float, y: float) -> float:
        fi, fj = (x - self.x0) / self.res, (y - self.y0) / self.res
        i, j = int(math.floor(fi)), int(math.floor(fj))
        if not (0 <= i < self.nx - 1 and 0 <= j < self.ny - 1):
            return math.nan
        c = self.H[j:j + 2, i:i + 2]
        if not all(math.isfinite(v) for v in c.flat):
            return math.nan
        u, v = fi - i, fj - j
        return float((1 - u) * (1 - v) * c[0, 0] + u * (1 - v) * c[0, 1] + (1 - u) * v * c[1, 0] + u * v * c[1, 1])


def project(moves: list[Move], smap: SurfaceMap, safe_z: float, step: float, tool=None) -> tuple[list[Move], list[str]]:
    """Parcours projeté verticalement sur la surface (projection parallèle) :
    au-dessous du dégagement, Z = surface + profondeur, segments découpés
    au pas `step` ; refus (liste vide) si un point tombe hors de la pièce."""
    if any(m.is_arc for m in moves):
        return [], ['projection : parcours avec des arcs (importé) — non pris en charge']
    out, prev, foot = [], None, _foot(tool)
    for m in moves:
        high = m.z >= safe_z - 1e-9
        pts = []
        if prev is not None and not (high and prev[3]):
            n = max(1, math.ceil(math.hypot(m.x - prev[0], m.y - prev[1]) / step - 1e-9))
            pts = [(prev[0] + (m.x - prev[0]) * k / n, prev[1] + (m.y - prev[1]) * k / n,
                    prev[2] + (m.z - prev[2]) * k / n) for k in range(1, n)]
        for x, y, z in pts + [(m.x, m.y, m.z)]:
            if z >= safe_z - 1e-9:
                out.append(Move(m.kind, x, y, z, fin=m.fin))
                continue
            zs = smap.z(x, y)
            if not math.isfinite(zs):
                return [], [f'projection : le parcours sort de la pièce (X {x:.2f}, Y {y:.2f}) — rien d\'écrit']
            if m.kind == 'rapid' and foot and z > 0:     # le bord de l'outil passe aussi au-dessus de la pièce
                zs = max(zs, _over(smap.z, foot, x, y))
            out.append(Move(m.kind, x, y, zs + z, fin=m.fin))
        prev = (m.x, m.y, m.z, high)
    return out, []


def _guide3d(smap: SurfaceMap, guide, step: float):
    """Courbe guide (points XY) posée sur la surface, redécoupée au pas
    `step` : (points 3D, abscisses curvilignes 3D) ; None si elle sort."""
    pts = [tuple(p[:2]) for p in guide]
    dense = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(math.ceil(math.dist(a, b) / step)))
        dense += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    G = []
    for x, y in dense:
        z = smap.z(x, y)
        if not math.isfinite(z):
            return None
        G.append((x, y, z))
    S = [0.0]
    for a, b in zip(G, G[1:]):
        S.append(S[-1] + math.dist(a, b))
    return G, S


def _normal(smap: SurfaceMap, x: float, y: float):
    h = smap.res
    zx = (smap.z(x + h, y) - smap.z(x - h, y)) / (2 * h)
    zy = (smap.z(x, y + h) - smap.z(x, y - h)) / (2 * h)
    if not (math.isfinite(zx) and math.isfinite(zy)):
        return (0.0, 0.0, 1.0)
    n = math.sqrt(zx * zx + zy * zy + 1)
    return (-zx / n, -zy / n, 1 / n)


def local_project(moves: list[Move], smap: SurfaceMap, guide, safe_z: float, step: float,
                  ref=None, tool=None) -> tuple[list[Move], list[str]]:
    """Projection locale (TypeEdit) : le dessin à plat est posé le long de la
    courbe guide sur la surface — son point de référence (coin bas-gauche
    des parcours, ou `ref`) au départ de la guide ; l'abscisse devient la
    longueur parcourue SUR la surface le long de la guide, l'ordonnée un
    écart sur la surface, perpendiculaire à la guide (repère : tangente,
    normale de la surface) ; la profondeur est reprise à la verticale (outil
    vertical, machine 3 axes). Refus si le dessin dépasse la guide ou la pièce."""
    if any(m.is_arc for m in moves):
        return [], ['projection locale : parcours avec des arcs (importé) — non pris en charge']
    if not guide or len(guide) < 2:
        return [], ['projection locale : pas de courbe guide (sélectionner la courbe, puis « Projection locale »)']
    g = _guide3d(smap, guide, step)
    if g is None:
        return [], ['projection locale : la courbe guide sort de la pièce — rien d\'écrit']
    G, S = g
    low = [m for m in moves if m.z < safe_z - 1e-9]
    if ref is None:
        ref = (min(m.x for m in low), min(m.y for m in low)) if low else (0.0, 0.0)
    total = S[-1]

    def frame(u):
        import bisect
        i = min(max(0, bisect.bisect_right(S, u) - 1), len(S) - 2)
        t = 0.0 if S[i + 1] <= S[i] else (u - S[i]) / (S[i + 1] - S[i])
        a, b = G[i], G[i + 1]
        P = tuple(a[k] + (b[k] - a[k]) * t for k in range(3))
        T = tuple(b[k] - a[k] for k in range(3))
        tn = math.sqrt(sum(c * c for c in T)) or 1.0
        T = tuple(c / tn for c in T)
        N = _normal(smap, P[0], P[1])
        B = (N[1] * T[2] - N[2] * T[1], N[2] * T[0] - N[0] * T[2], N[0] * T[1] - N[1] * T[0])
        bn = math.sqrt(sum(c * c for c in B)) or 1.0
        return P, tuple(c / bn for c in B)
    out, prev, foot = [], None, _foot(tool)
    for m in moves:
        high = m.z >= safe_z - 1e-9
        pts = []
        if prev is not None and not (high and prev[3]):
            n = max(1, math.ceil(math.hypot(m.x - prev[0], m.y - prev[1]) / step - 1e-9))
            pts = [(prev[0] + (m.x - prev[0]) * k / n, prev[1] + (m.y - prev[1]) * k / n,
                    prev[2] + (m.z - prev[2]) * k / n) for k in range(1, n)]
        for x, y, z in pts + [(m.x, m.y, m.z)]:
            u, v = x - ref[0], y - ref[1]
            if u < -1e-6 or u > total + 1e-6:
                return [], [f'projection locale : le dessin dépasse la courbe guide ({u:.2f} mm sur {total:.2f}) '
                            '— rien d\'écrit']
            P, B = frame(min(max(u, 0.0), total))
            qx, qy = P[0] + v * B[0], P[1] + v * B[1]
            if z >= safe_z - 1e-9:
                out.append(Move(m.kind, qx, qy, z, fin=m.fin))
                continue
            zs = smap.z(qx, qy)
            if not math.isfinite(zs):
                return [], [f'projection locale : le parcours sort de la pièce (X {qx:.2f}, Y {qy:.2f}) — rien d\'écrit']
            if m.kind == 'rapid' and foot and z > 0:
                zs = max(zs, _over(smap.z, foot, qx, qy))
            out.append(Move(m.kind, qx, qy, zs + z, fin=m.fin))
        prev = (m.x, m.y, m.z, high)
    return out, [f'projection locale : {total:.2f} mm de courbe guide sur la surface']


def wrap_path(path, wrap: Wrap, tol: float = 0.01):
    """Dessin enroulé vu de dessus (TypeEdit : enroulement cylindrique ou
    conique de l'onglet CAO) : chaque contour aplati, découpé pour suivre la
    courbure, ses points posés par `surface` ; None si le dessin dépasse le
    quart de tour (ou la pointe du cône)."""
    from ..core.geom import Contour, Line, Path
    if wrap.problem():
        return None
    r_max = max(wrap.radius, wrap.radius2 if wrap.cone else 0.0)
    step = min(2 * math.acos(1 - tol / r_max) if tol < r_max else math.pi / 8, math.radians(5))
    out = []
    for c in path.contours:
        pts = c.flatten(tol)
        if len(pts) < 2:
            continue
        dense = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            ta = wrap.angle(wrap.split(*a)[0])
            tb = wrap.angle(wrap.split(*b)[0])
            n = max(1, math.ceil(abs(tb - ta) / step - 1e-9))
            dense += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
        mapped = []
        for x, y in dense:
            u, a = wrap.split(x, y)
            if abs(math.degrees(wrap.angle(u))) > 90.0 or wrap.radius_at(a) <= 0:
                return None
            X, Y, _z = wrap.surface(x, y)
            mapped.append((X, Y))
        segs = [Line(p, q) for p, q in zip(mapped, mapped[1:]) if math.dist(p, q) > 1e-12]
        if segs:
            out.append(Contour(segs, c.closed))
    return Path(out)


def describe(wrap: Wrap) -> str:
    """Rappel pour le programme et la liste des parcours."""
    what = MODES.get(wrap.mode, wrap.mode)
    if wrap.mode == 'surface':
        return 'projeté sur la pièce STEP, dessus de la pièce à Z = 0 — à simuler'
    if wrap.cone:
        dims = f'R {wrap.radius:g} à {wrap.radius2:g} mm sur {wrap.length:g} mm'
    else:
        dims = f'R {wrap.radius:g} mm'
    return (f'enroulé : {what.lower()}, {dims}, dessus de la pièce en {"X" if wrap.mode.endswith("_y") else "Y"} = '
            f'{wrap.origin:g} (Z = 0) — à simuler')
