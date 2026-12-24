"""Sélecteur multiple de la vue 3D (demande du 12/12 : « 3d click gauche sélecteur multiple (selon menu f3 points
aretes surfaces contour fermés 2d fermés 3d) »).

Module pur : numpy seul, ni Qt ni OpenGL. La vue 3D (`ui/view3d.py`) ne fait que l'appeler.

Ce qui se choisit, selon les cases du menu F3 de la vue 3D (`FILTERS`, combinables) :
- 'points' : les points de contrôle de la pièce (sommets, milieux des arêtes droites, centres des arêtes rondes) et,
  quand les contours 2D sont offerts, les nœuds et centres du dessin ;
- 'aretes' : une arête de la pièce (chaîne de segments jusqu'à un pli vif ou un sommet, `core.measure3d.chains`) ;
- 'surfaces' : une face de la pièce ;
- 'contours2d' : un contour FERMÉ du dessin (calques visibles), posé dans la scène au plan du dessin ;
- 'contours3d' : une boucle fermée d'arêtes de la pièce (le bord d'une face, ou une arête ronde fermée).

Ce qui est sous la souris vient de `core.measure3d.pick` (point avant ligne ou courbe, avant face ; ce qu'une face
cache n'est pas visé). Quand deux cases se recouvrent, le plus fin l'emporte : une arête plutôt que la boucle qui la
contient, une face plutôt que son bord ; la boucle se choisit donc case « Arêtes » (ou « Surfaces ») décochée.

Le glissé trace un rectangle : tout ce qui est ENTIÈREMENT dedans, et vu (pas caché par une face, sauf en filaire),
est choisi ; en mode « objets touchés » (touche E, 22/12), aussi ce qui y entre ou le traverse. `apply` combine un choix
à la sélection : remplacer, ajouter, ou ajouter/retirer (Ctrl, Maj).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import measure3d as M

#: les cases du menu F3 de la vue 3D, dans l'ordre du menu
FILTERS = ('points', 'aretes', 'surfaces', 'contours2d', 'contours3d')
#: cochées d'office (première fois) : ce que la mesure 3D et « faces → calques 2D » emploient le plus
DEFAULT = ('points', 'aretes', 'surfaces')
#: libellés (passés à tr() par l'interface) et bulles
LABELS = {'points': 'Points de contrôle', 'aretes': 'Arêtes', 'surfaces': 'Surfaces',
          'contours2d': 'Contours fermés 2D', 'contours3d': 'Contours fermés 3D'}
TIPS = {'points': 'Sommets, milieux des arêtes droites, centres des arêtes rondes (et nœuds du dessin)',
        'aretes': 'Une arête de la pièce, d’un pli vif à l’autre',
        'surfaces': 'Une face de la pièce (faces → calques 2D, usinage, mesure)',
        'contours2d': 'Un contour fermé du dessin, posé dans la scène au plan du dessin',
        'contours3d': 'Une boucle fermée d’arêtes de la pièce : le bord d’une face, une arête ronde fermée'}
#: l'élément s'accroche à moins de tant de pixels de la souris (comme la mesure 3D)
TOL_PX = 10.0
#: rectangle : au plus tant de faces dont on cherche les boucles (contours fermés 3D)
MAX_RECT_LOOPS = 400
#: rectangle « objets touchés » : points éprouvés au plus par élément pour savoir s'il est vu dans le rectangle
TOUCH_SAMPLES = 48
#: « vu ? » d'un bloc : au plus tant de couples (point, triangle) éprouvés à la fois (mémoire bornée)
PAIRS_CHUNK = 300_000
#: « vu ? » : au plus tant de couples (triangle, case de la grille de l'écran) ; au-delà, grille plus grossière
MAX_BINNED = 3_000_000


def parse(text) -> set:
    """Les cases retenues (texte « points aretes … » du réglage) ; rien de lisible : `DEFAULT`. Un texte vide
    retenu ('aucune') : aucune case."""
    if text is None:
        return set(DEFAULT)
    s = str(text).strip()
    if s == 'aucune':
        return set()
    got = {w for w in s.replace(',', ' ').split() if w in FILTERS}
    return got if got else set(DEFAULT)


def dump(filters) -> str:
    """Le texte retenu des cases (`parse` le relit)."""
    got = [f for f in FILTERS if f in set(filters or ())]
    return ' '.join(got) if got else 'aucune'


def _round_key(p, step: float = 1e-6) -> tuple:
    return tuple([round(v / step) for v in np.asarray(p, dtype=np.float64).reshape(-1)[:3].tolist()])


def loop_key(pts) -> tuple:
    """L'identité d'une boucle fermée (même boucle trouvée deux fois : même clé, quel que soit son point de départ)."""
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    if not len(p):
        return ('contour3d',)
    length = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0
    return ('contour3d',) + _round_key(p.mean(axis=0), 1e-4) + (int(round(length / 1e-4)),)


@dataclass(eq=False)
class Item:
    """Un élément choisi : `kind` (une case de `FILTERS` au singulier : 'point', 'arete', 'surface', 'contour2d',
    'contour3d'), `key` (son identité : un second clic le retire), `pts` (ses points (k, 3) ; une face : aucun),
    `face` (numéro de la face, -1 sinon), `element` (`core.measure3d.Element` pour la mesure, ou None), `owner`
    (contour 2D : l'objet du dessin, tenu — son identité est dans la clé), `body` (point ou arête de la pièce : son
    corps, None sinon) et `local` (ses points dans le repère du corps, avant déplacement : la clé en vient)."""
    kind: str
    key: tuple
    pts: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    face: int = -1
    element: object = None
    owner: object = None
    body: object = None
    local: object = None

    def measurable(self):
        """L'élément à mesurer (`core.measure3d.Element`), ou None (face sans ses triangles : la vue les donne)."""
        if self.element is not None:
            return self.element
        if self.kind == 'point' and len(self.pts):
            return M.point(self.pts[0], 'point')
        if self.kind in ('arete', 'contour2d', 'contour3d') and len(self.pts) > 1:
            return M.edge(self.pts, self.kind)
        return None


KIND_OF = {'points': 'point', 'aretes': 'arete', 'surfaces': 'surface', 'contours2d': 'contour2d',
           'contours3d': 'contour3d'}


def point_item(p, element=None) -> Item:
    p = np.asarray(p, dtype=np.float64).reshape(-1, 3)[:1].copy()
    return Item('point', ('point',) + _round_key(p[0]), p, element=element)


def face_item(f: int, element=None) -> Item:
    return Item('surface', ('surface', int(f)), face=int(f), element=element)


def loop_item(pts) -> Item:
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 3).copy()
    return Item('contour3d', loop_key(p), p)


def edge_key(pts) -> tuple:
    """L'identité d'une arête de la pièce, par sa géométrie (pas par son rang, qui change d'une scène à l'autre) :
    ses deux bouts (dans l'ordre, quel que soit son sens) et son point du milieu, arrondis au 1/10 000 mm."""
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    if not len(p):
        return ('arete',)
    a, b = sorted((_round_key(p[0], 1e-4), _round_key(p[-1], 1e-4)))
    return ('arete',) + a + b + _round_key(p[len(p) // 2], 1e-4)


def edge_item(el) -> Item:
    p = np.asarray(el.pts, dtype=np.float64).copy()
    return Item('arete', edge_key(p), p, element=el)


def point_keys(P) -> list:
    """Les clés de `point_item` pour les points (n, 3), d'un bloc."""
    q = np.round(np.asarray(P, dtype=np.float64).reshape(-1, 3) / 1e-6).astype(np.int64)
    return [('point',) + tuple(r) for r in q.tolist()]


def rekey(it: Item) -> tuple:
    """La clé d'un point ou d'une arête de la pièce tirée de ses points `local` (repère de son corps, avant
    déplacement) : la même quel que soit le déplacement du corps."""
    if it.local is None or not len(it.local):
        return it.key
    if it.kind == 'point':
        return point_keys(np.asarray(it.local)[:1])[0]
    if it.kind == 'arete':
        return edge_key(it.local)
    return it.key


def apply(selection, items, mode: str = 'set') -> list:
    """La sélection `selection` (liste d'`Item`) combinée aux éléments `items` : 'set' les met à sa place, 'add'
    ajoute ceux qui n'y sont pas, 'toggle' ajoute ou retire chacun (Ctrl, Maj). Rend une liste neuve, sans doublon,
    dans l'ordre du choix."""
    out = [] if mode == 'set' else list(selection or ())
    keys = {it.key for it in out}
    for it in items or ():
        if it is None:
            continue
        if it.key in keys:
            if mode == 'toggle':
                out = [x for x in out if x.key != it.key]
                keys.discard(it.key)
            continue
        out.append(it)
        keys.add(it.key)
    return out


def counts(items) -> dict:
    """{nature: nombre} des éléments choisis."""
    out: dict = {}
    for it in items or ():
        out[it.kind] = out.get(it.kind, 0) + 1
    return out


# --- la scène réduite aux cases cochées ------------------------------------------------------------------------------
def _drawing_n(el):
    ref = el.ref if isinstance(el.ref, tuple) else ()
    return ref[1] if len(ref) > 1 and ref[0] == 'dessin' else None


def subscene(scene: M.Scene, filters, closed2d=()) -> M.Scene:
    """La scène de la mesure (`core.measure3d.Scene`) réduite à ce que les cases offrent : les points ('points'), les
    arêtes de la pièce ('aretes', 'contours3d'), les courbes des contours FERMÉS du dessin (`closed2d` : leurs rangs,
    'contours2d') ; le maillage reste entier (il cache ce qui est derrière lui)."""
    f = set(filters or ())
    sub = M.Scene()
    sub.tris, sub.face_of, sub._faces = scene.tris, scene.face_of, scene._faces
    sub.kinds, sub.split, sub._patches = scene.kinds, scene.split, scene._patches   # formes des faces (`face_at`)
    if len(scene.tris) > 4096:
        sub._spheres = scene.spheres()                   # gardées par la scène entière : pas refaites à chaque clic
    closed = set(closed2d or ())
    if 'points' in f:
        sub.point_els = [e for e in scene.point_els if _drawing_n(e) is None or 'contours2d' in f]
    keep_edges = bool(f & {'aretes', 'contours3d'})
    for e in scene.curve_els:
        n = _drawing_n(e)
        if (n is None and e.what == 'arete' and keep_edges) or (n is not None and 'contours2d' in f and n in closed):
            sub.curve_els.append(e)
    return sub


def contours2d(scene: M.Scene, closed) -> dict:
    """{rang: polyligne fermée (k, 3)} des contours fermés `closed` du dessin, d'un seul passage sur la scène."""
    want = set(closed or ())
    groups: dict = {}
    for e in scene.curve_els:
        n = _drawing_n(e)
        if n is not None and n in want:
            groups.setdefault(n, []).append(e.pts)
    return {n: _joined(parts) for n, parts in groups.items()}


def contour2d_pts(scene: M.Scene, n) -> np.ndarray:
    """Le contour n du dessin en une polyligne fermée (k, 3), faite de ses parties dans la scène (dans l'ordre)."""
    return _joined([e.pts for e in scene.curve_els if _drawing_n(e) == n])


def _joined(parts) -> np.ndarray:
    if not parts:
        return np.zeros((0, 3))
    out = [parts[0]]
    for p in parts[1:]:
        out.append(p[1:] if len(p) and np.allclose(p[0], out[-1][-1], rtol=0.0, atol=1e-9) else p)
    pts = np.concatenate(out)
    if len(pts) > 2 and not np.allclose(pts[0], pts[-1], rtol=0.0, atol=1e-9):
        pts = np.concatenate([pts, pts[:1]])             # fermé : le dernier point rejoint le premier
    return pts


def contour2d_item(scene: M.Scene, n, loops=None) -> Item | None:
    """Le contour fermé n du dessin en élément ; `loops` ({rang: polyligne}, `contours2d`) : sa polyligne toute
    faite (sinon refaite de la scène). Clé ('contour2d', n) : la vue la change pour l'objet du dessin."""
    pts = loops[n] if isinstance(loops, dict) and n in loops else contour2d_pts(scene, n)
    if len(pts) < 3:
        return None
    return Item('contour2d', ('contour2d', n), pts, element=M.curve(pts, 'dessin', ('dessin', n)))


def _dist_poly(p, pts) -> float:
    """Distance du point p à la polyligne pts (k, 3)."""
    q = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    if len(q) < 2:
        return float(np.linalg.norm(q[0] - p)) if len(q) else math.inf
    a, b = q[:-1], q[1:]
    ab = b - a
    t = np.clip(((p - a) * ab).sum(axis=1) / np.maximum((ab * ab).sum(axis=1), 1e-300), 0.0, 1.0)
    return float(np.linalg.norm(p - (a + ab * t[:, None]), axis=1).min())


def face_loops(scene: M.Scene, f: int) -> list:
    from . import faces3d
    idx = np.flatnonzero(np.asarray(scene.face_of) == int(f))
    return faces3d.boundary_loops(scene.tris, idx) if len(idx) else []


def face_loop(scene: M.Scene, f: int, point):
    """La boucle du bord de la face `f` la plus proche du point visé (un trou plutôt que le tour, s'il est plus près),
    ou None."""
    loops = face_loops(scene, f)
    if not loops:
        return None
    p = np.asarray(point, dtype=np.float64).reshape(3)
    return min(loops, key=lambda L: _dist_poly(p, L))


def edge_loop(scene: M.Scene, el, point, ray_d=None):
    """La boucle fermée qui contient l'arête `el` visée au point `point` : l'arête elle-même si elle est fermée (un
    cercle), sinon le bord d'une face qui la longe — celle qui regarde le plus l'œil (`ray_d`) ; None : aucune."""
    p = np.asarray(el.pts, dtype=np.float64).reshape(-1, 3)
    if len(p) > 3 and np.allclose(p[0], p[-1], rtol=0.0, atol=1e-9):
        return p
    tris = np.asarray(scene.tris, dtype=np.float64).reshape(-1, 3, 3)
    if not len(tris):
        return None
    q = np.asarray(point, dtype=np.float64).reshape(3)
    span = float(np.ptp(tris.reshape(-1, 3), axis=0).max()) if len(tris) else 1.0
    tol = max(span * 1e-5, 1e-6)
    near = np.zeros(len(tris), dtype=bool)
    for i, j in ((0, 1), (1, 2), (2, 0)):                 # triangles dont un côté passe par le point visé
        a, b = tris[:, i], tris[:, j]
        ab = b - a
        t = np.clip(((q - a) * ab).sum(axis=1) / np.maximum((ab * ab).sum(axis=1), 1e-300), 0.0, 1.0)
        near |= np.linalg.norm(q - (a + ab * t[:, None]), axis=1) <= tol
    faces = np.unique(np.asarray(scene.face_of)[near]).tolist()
    best = None
    d = None if ray_d is None else np.asarray(ray_d, dtype=np.float64).reshape(3)
    for f in faces:
        for L in face_loops(scene, f):
            if _dist_poly(q, L) > tol:
                continue
            score = 0.0
            if d is not None:                             # la face tournée vers l'œil d'abord
                ft = tris[np.asarray(scene.face_of) == f]
                n = np.cross(ft[:, 1] - ft[:, 0], ft[:, 2] - ft[:, 0]).sum(axis=0)
                nn = float(np.linalg.norm(n))
                score = abs(float(n @ d)) / nn if nn > 0 else 0.0
            if best is None or score > best[0] + 1e-9:
                best = (score, L)
    return None if best is None else best[1]


# --- le clic ---------------------------------------------------------------------------------------------------------
def kinds_for(filters) -> tuple:
    """Les natures de `core.measure3d` qui s'accrochent pour ces cases."""
    f = set(filters or ())
    out = []
    if 'points' in f:
        out.append(M.POINT)
    if f & {'aretes', 'contours3d', 'contours2d'}:
        out += [M.LINE, M.CURVE]
    if f & {'surfaces', 'contours3d'}:
        out.append(M.FACE)
    return tuple(out)


def item_of(hit, scene: M.Scene, filters, ray_d=None, loops=None) -> Item | None:
    """L'élément choisi pour ce qui est désigné (`core.measure3d.Hit`), selon les cases ; None : rien."""
    if hit is None:
        return None
    f = set(filters or ())
    el = hit.element
    if el.kind == M.POINT:
        return point_item(el.pts[0], el) if 'points' in f else None
    if el.kind in (M.LINE, M.CURVE):
        n = _drawing_n(el)
        if n is not None:
            return contour2d_item(scene, n, loops) if 'contours2d' in f else None
        if 'aretes' in f:
            return edge_item(el)
        if 'contours3d' in f:
            L = edge_loop(scene, el, hit.point, ray_d)
            return loop_item(L) if L is not None else None
        return None
    ref = el.ref if isinstance(el.ref, tuple) else ()
    face = int(ref[1]) if len(ref) > 1 else -1
    if 'surfaces' in f:
        return face_item(face, el)
    if 'contours3d' in f and face >= 0:
        L = face_loop(scene, face, hit.point)
        return loop_item(L) if L is not None else None
    return None


def pick_item(ray_o, ray_d, scene: M.Scene, filters, tol_px: float = TOL_PX, scale=(0.0, 1e-3),
              through: bool = False, closed2d=()) -> Item | None:
    """L'élément sous le rayon de la souris, selon les cases `filters` ; None : rien (ou aucune case)."""
    f = set(filters or ()) & set(FILTERS)
    if not f:
        return None
    sub = subscene(scene, f, closed2d)
    hit = M.pick(ray_o, ray_d, sub, tol_px=tol_px, scale=scale, kinds=kinds_for(f), through=through)
    return item_of(hit, sub, f, ray_d, closed2d)


# --- le rectangle ----------------------------------------------------------------------------------------------------
def project(mvp, width: int, height: int, pts):
    """Points (n, 3) → (positions à l'écran (n, 2), devant l'œil (n,)) par la caméra `mvp` (16 nombres colonne par
    colonne, comme `QMatrix4x4.data()`)."""
    m = np.asarray(mvp, dtype=np.float64).reshape(4, 4)
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    h = np.c_[p, np.ones(len(p))] @ m
    ok = h[:, 3] > 1e-9
    w = np.where(ok, h[:, 3], 1.0)
    return np.c_[(h[:, 0] / w + 1.0) * 0.5 * width, (1.0 - h[:, 1] / w) * 0.5 * height], ok


def screen_rays(mvp, width: int, height: int, xy):
    """Les rayons de la caméra sous les points `xy` (n, 2) de l'écran : (origines (n, 3), directions unitaires)."""
    m = np.asarray(mvp, dtype=np.float64).reshape(4, 4)
    inv = np.linalg.inv(m)
    xy = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
    x = 2.0 * xy[:, 0] / max(1, width) - 1.0
    y = 1.0 - 2.0 * xy[:, 1] / max(1, height)
    one = np.ones(len(xy))
    a = np.c_[x, y, -one, one] @ inv
    b = np.c_[x, y, one, one] @ inv
    a, b = a[:, :3] / a[:, 3:4], b[:, :3] / b[:, 3:4]
    d = b - a
    return a, d / np.maximum(np.linalg.norm(d, axis=1), 1e-300)[:, None]


def _ranges(lo, n):
    """Les indices lo[i] … lo[i] + n[i] - 1 mis bout à bout, et le rang i de chacun."""
    n = np.asarray(n, dtype=np.int64)
    owner = np.repeat(np.arange(len(n)), n)
    start = np.repeat(np.cumsum(n) - n, n)
    return np.repeat(np.asarray(lo, dtype=np.int64), n) + (np.arange(int(n.sum())) - start), owner


def _occludes(tri, o, d, tmax) -> np.ndarray:
    """Couple par couple : le triangle tri[k] (k, 3, 3) coupe-t-il le rayon o[k] + t·d[k] avant tmax[k] (t > 0) ?
    Möller-Trumbore, d'un bloc (comme `core.measure3d.ray_tris`)."""
    with np.errstate(all='ignore'):
        v0 = tri[:, 0]
        e1, e2 = tri[:, 1] - v0, tri[:, 2] - v0
        pv = np.cross(d, e2)
        det = (e1 * pv).sum(axis=1)
        ok = np.abs(det) > 1e-14 * np.sqrt((e1 * e1).sum(axis=1) * (e2 * e2).sum(axis=1))
        inv = 1.0 / np.where(ok, det, 1.0)
        s = o - v0
        u = (s * pv).sum(axis=1) * inv
        q = np.cross(s, e1)
        v = (d * q).sum(axis=1) * inv
        t = (e2 * q).sum(axis=1) * inv
        eps = 1e-9
        return ok & (u >= -eps) & (v >= -eps) & (u + v <= 1 + eps) & (t > 0) & (t < tmax)


def visible(scene: M.Scene, mvp, width: int, height: int, pts, through: bool = False,
            margin: float = 1e-3) -> np.ndarray:
    """Chacun des points (n, 3) est-il vu (aucune face de la scène devant lui sur son rayon, à une marge près :
    `margin`, part de la taille de la scène) ?
    D'un bloc, jamais tous les triangles par point : les triangles sont rangés dans une grille de l'écran (par leur
    boîte, sur l'étendue des points), chaque point n'est éprouvé (rayon, Möller-Trumbore vectorisé) que contre les
    triangles de sa case dont la boîte le contient, par paquets de `PAIRS_CHUNK` couples."""
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    out = np.ones(len(p), dtype=bool)
    tris = np.asarray(scene.tris, dtype=np.float64).reshape(-1, 3, 3)
    if through or not len(tris) or not len(p):
        return out
    xy, ok = project(mvp, width, height, p)
    sid = np.flatnonzero(ok & np.isfinite(xy).all(axis=1) & np.isfinite(p).all(axis=1))
    fin = np.isfinite(tris).all(axis=(1, 2))
    if not len(sid) or not fin.any():
        return out
    sxy = xy[sid]
    o, d = screen_rays(mvp, width, height, sxy)
    slack = max(float(np.ptp(tris[fin].reshape(-1, 3), axis=0).max()) * margin, 1e-6)
    tmax = ((p[sid] - o) * d).sum(axis=1) - slack
    org = sxy.min(axis=0) - 1.0
    top = sxy.max(axis=0) + 1.0
    txy, tok = project(mvp, width, height, tris.reshape(-1, 3))
    txy, tok = txy.reshape(-1, 3, 2), tok.reshape(-1, 3)
    whole = tok.all(axis=1)                               # un sommet derrière l'œil : la boîte de tout l'écran
    lo = np.where(whole[:, None], txy.min(axis=1), -np.inf)
    hi = np.where(whole[:, None], txy.max(axis=1), np.inf)
    keep = fin & tok.any(axis=1) & (hi >= org).all(axis=1) & (lo <= top).all(axis=1)
    tid = np.flatnonzero(keep)
    if not len(tid):
        return out
    clo, chi = np.clip(lo[tid], org, top), np.clip(hi[tid], org, top)
    g = int(np.clip(math.sqrt(len(tid) / 2.0), 1, 512))
    while True:                                          # la grille : plus grossière si trop de couples
        cell = np.maximum((top - org) / g, 1e-9)
        c0 = np.clip(np.floor((clo - org) / cell).astype(np.int64), 0, g - 1)
        c1 = np.clip(np.floor((chi - org) / cell).astype(np.int64), 0, g - 1)
        nx = c1[:, 0] - c0[:, 0] + 1
        cnt = nx * (c1[:, 1] - c0[:, 1] + 1)
        if int(cnt.sum()) <= MAX_BINNED or g == 1:
            break
        g = max(1, g // 2)
    k, own = _ranges(np.zeros(len(tid)), cnt)
    cells = (c0[own, 1] + k // nx[own]) * g + c0[own, 0] + k % nx[own]
    order = np.argsort(cells, kind='stable')
    cells, ctri = cells[order], tid[own[order]]
    sc = np.clip(np.floor((sxy - org) / cell).astype(np.int64), 0, g - 1)
    scell = sc[:, 1] * g + sc[:, 0]
    a = np.searchsorted(cells, scell, 'left')
    n = np.searchsorted(cells, scell, 'right') - a
    hidden = np.zeros(len(sid), dtype=bool)
    csum = np.cumsum(n)
    i = 0
    while i < len(sid):
        j = max(i + 1, int(np.searchsorted(csum, (csum[i - 1] if i else 0) + PAIRS_CHUNK, 'right')))
        idx, s = _ranges(a[i:j], n[i:j])
        s += i
        t = ctri[idx]
        q = sxy[s]
        box = (q >= lo[t]).all(axis=1) & (q <= hi[t]).all(axis=1)    # la boîte du triangle contient le point
        s, t = s[box], t[box]
        if len(s):
            hidden[s[_occludes(tris[t], o[s], d[s], tmax[s])]] = True
        i = j
    out[sid] = ~hidden
    return out


def _clip(a, b, box):
    """La part de chaque segment a[i] → b[i] (n, 2) qui est dans `box` (x0, y0, x1, y1) : (début, fin entre 0 et 1, y
    en a-t-il une)."""
    d = b - a
    t0, t1, ok = np.zeros(len(a)), np.ones(len(a)), np.ones(len(a), dtype=bool)
    with np.errstate(all='ignore'):
        for p, q in ((-d[:, 0], a[:, 0] - box[0]), (d[:, 0], box[2] - a[:, 0]),
                     (-d[:, 1], a[:, 1] - box[1]), (d[:, 1], box[3] - a[:, 1])):
            r = np.where(p != 0, q / np.where(p != 0, p, 1.0), 0.0)
            t0 = np.where(p < 0, np.maximum(t0, r), t0)
            t1 = np.where(p > 0, np.minimum(t1, r), t1)
            ok &= (p != 0) | (q >= 0)
    return t0, t1, ok & (t0 <= t1)


def _depth(mvp, P) -> np.ndarray:
    """Le diviseur de la perspective de chaque point (n, 3)."""
    m = np.asarray(mvp, dtype=np.float64).reshape(4, 4)
    return np.c_[P, np.ones(len(P))] @ m[:, 3]


def _some(owner, count: int) -> np.ndarray:
    """Au plus `count` rangs par valeur de `owner`, répartis."""
    order = np.argsort(owner, kind='stable')
    o = owner[order]
    if not len(o):
        return order
    first = np.flatnonzero(np.r_[True, o[1:] != o[:-1]])
    n = np.diff(np.r_[first, len(o)])
    size, rank = np.repeat(n, n), np.arange(len(o)) - np.repeat(first, n)
    return order[(size <= count) | (rank * count // size != (rank - 1) * count // size)]


def _touched_lines(polys, mvp, width: int, height: int, box):
    """Les polylignes dont un segment entre dans le rectangle : (leur rang, un point (3,) de la part qui y est), un par
    segment ; un segment qui passe derrière l'œil ne compte pas."""
    polys = [np.asarray(q, dtype=np.float64).reshape(-1, 3) for q in polys]
    n = np.array([len(q) for q in polys], dtype=np.int64)
    if not n.sum():
        return np.zeros(0, dtype=np.int64), np.zeros((0, 3))
    P, own = np.concatenate(polys), np.repeat(np.arange(len(n)), n)
    ia = np.flatnonzero(own[1:] == own[:-1])
    xy, ok = project(mvp, width, height, P)
    ia = ia[ok[ia] & ok[ia + 1]]
    t0, t1, hit = _clip(xy[ia], xy[ia + 1], box)
    ia, s = ia[hit], ((t0 + t1) / 2)[hit]
    w = _depth(mvp, P)
    wa, wb = w[ia], w[ia + 1]
    t = (s * wa / (wb + s * (wa - wb)))[:, None]         # le milieu à l'écran, remis dans l'espace
    return own[ia], P[ia] * (1 - t) + P[ia + 1] * t


def _overlaps(T, box):
    """Les triangles T (n, 3, 2) et le rectangle : (les 13 sommets possibles de leur partie commune (n, 13, 2), lesquels
    en sont)."""
    x0, y0, x1, y1 = box
    n = len(T)
    corners = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], dtype=np.float64)
    side = []
    ends, cut = [], []
    for i in range(3):
        a, b = T[:, i], T[:, (i + 1) % 3]
        d = b - a
        side.append(d[:, None, 0] * (corners[None, :, 1] - a[:, None, 1])
                    - d[:, None, 1] * (corners[None, :, 0] - a[:, None, 0]))
        t0, t1, hit = _clip(a, b, box)
        ends += [a + d * t0[:, None], a + d * t1[:, None]]
        cut += [hit, hit]
    side = np.stack(side)
    flat = np.abs(side).max(axis=(0, 2)) <= 1e-9         # vu par la tranche : ses arêtes suffisent
    within = ((side >= 0).all(axis=0) | (side <= 0).all(axis=0)) & ~flat[:, None]
    inside = (T[:, :, 0] >= x0) & (T[:, :, 0] <= x1) & (T[:, :, 1] >= y0) & (T[:, :, 1] <= y1)
    C = np.concatenate([T, np.broadcast_to(corners, (n, 4, 2)), np.stack(ends, axis=1)], axis=1)
    return C, np.concatenate([inside, within, np.stack(cut, axis=1)], axis=1)


def _touched_faces(scene, mvp, width: int, height: int, box, through: bool) -> np.ndarray:
    """Les faces dont une part est dans le rectangle, et vue là (sauf `through`)."""
    tris = np.asarray(scene.tris, dtype=np.float64).reshape(-1, 3, 3)
    fo = np.asarray(scene.face_of)
    xy, ok = project(mvp, width, height, tris.reshape(-1, 3))
    xy, ok = xy.reshape(-1, 3, 2), ok.reshape(-1, 3).all(axis=1)
    lo, hi = np.array(box[:2]), np.array(box[2:])
    idx = np.flatnonzero(ok & (xy.max(axis=1) >= lo).all(axis=1) & (xy.min(axis=1) <= hi).all(axis=1))
    got = [idx[i:i + 100_000][_overlaps(xy[idx[i:i + 100_000]], box)[1].any(axis=1)]
           for i in range(0, len(idx), 100_000)]
    idx = np.concatenate(got) if got else idx
    if through or not len(idx):
        return np.unique(fo[idx])
    idx = idx[_some(fo[idx], TOUCH_SAMPLES)]             # quelques triangles par face, et des points de leur part vue
    C, on = _overlaps(xy[idx], box)
    mid = (C * on[:, :, None]).sum(axis=1) / on.sum(axis=1)[:, None]
    S = np.concatenate([mid[:, None], 0.1 * mid[:, None] + 0.9 * C], axis=1)
    k, j = np.nonzero(np.c_[np.ones(len(idx), dtype=bool), on])
    q, T = S[k, j], xy[idx][k]

    def area(a, b, c):
        return (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    full = area(T[:, 0], T[:, 1], T[:, 2])
    fine = np.abs(full) > 1e-9
    k, q, T, full = k[fine], q[fine], T[fine], full[fine]
    u = np.stack([area(q, T[:, 1], T[:, 2]), area(T[:, 0], q, T[:, 2]), area(T[:, 0], T[:, 1], q)], axis=1)
    u = u / full[:, None] / _depth(mvp, tris[idx].reshape(-1, 3)).reshape(-1, 3)[k]     # la perspective défaite
    P = (tris[idx][k] * (u / u.sum(axis=1)[:, None])[:, :, None]).sum(axis=1)
    own = fo[idx][k]
    keep = _some(own, TOUCH_SAMPLES)
    # (marge fine : ces points sont sur leur face ; près d'une arête, la face de derrière n'est pas vue pour autant)
    return np.unique(own[keep][visible(scene, mvp, width, height, P[keep], margin=1e-5)])


def _touched_items(sub, f, mvp, width: int, height: int, box, through: bool, closed2d) -> list:
    """Ce que le rectangle touche : arêtes et contours dont un trait y entre, faces dont une part y est."""
    def lines(polys, always: bool = False) -> list:
        own, P = _touched_lines(polys, mvp, width, height, box)
        if not (through or always):
            keep = _some(own, TOUCH_SAMPLES)
            own = own[keep][visible(sub, mvp, width, height, P[keep])]
        return np.unique(own).tolist()
    out: list = []
    if 'contours2d' in f:
        loops2d = closed2d if isinstance(closed2d, dict) else contours2d(sub, closed2d)
        ns = sorted(n for n, q in loops2d.items() if len(q) >= 3)
        out += [contour2d_item(sub, ns[i], loops2d) for i in lines([loops2d[n] for n in ns], always=True)]
    edges = [e for e in sub.curve_els if _drawing_n(e) is None and len(e.pts)]
    loops = []
    for i in lines([e.pts for e in edges]):
        e = edges[i]
        if 'aretes' in f:
            out.append(edge_item(e))
        if 'contours3d' in f and len(e.pts) > 3 and np.allclose(e.pts[0], e.pts[-1], rtol=0.0, atol=1e-9):
            loops.append(e.pts)
    if f & {'surfaces', 'contours3d'} and len(sub.tris):
        faces = _touched_faces(sub, mvp, width, height, box, through).tolist()
        if 'surfaces' in f:
            out += [face_item(k) for k in faces]
        if 'contours3d' in f:
            around = [L for k in faces[:MAX_RECT_LOOPS] for L in face_loops(sub, k)]
            loops += [around[i] for i in lines(around)]
    return out + [loop_item(L) for L in loops]


def rect_items(scene: M.Scene, filters, mvp, width: int, height: int, rect, through: bool = False,
               closed2d=(), touch: bool = False) -> list:
    """Les éléments ENTIÈREMENT dans le rectangle `rect` (x0, y0, x1, y1, pixels de l'écran), selon les cases, et vus
    (sauf `through`) : points, arêtes, faces (tous leurs sommets dedans), contours fermés du dessin, boucles fermées
    (arêtes rondes fermées, bords des faces dedans). `touch` : aussi ceux que le rectangle touche, comme en 2D."""
    f = set(filters or ()) & set(FILTERS)
    x0, y0, x1, y1 = rect
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    sub = subscene(scene, f, closed2d)

    def inside(pts):
        xy, ok = project(mvp, width, height, pts)
        return ok & (xy[:, 0] >= x0) & (xy[:, 0] <= x1) & (xy[:, 1] >= y0) & (xy[:, 1] <= y1)

    def all_inside(polys):                               # par polyligne : tous ses points dedans ? (d'un bloc)
        n = np.array([len(q) for q in polys], dtype=np.int64)
        if not len(n):
            return np.zeros(0, dtype=bool)
        got = inside(np.concatenate(polys)).astype(np.int8)
        return np.minimum.reduceat(got, np.r_[0, np.cumsum(n)[:-1]]).astype(bool)

    out: list = []
    if 'points' in f and sub.point_els:
        P = np.concatenate([e.pts[:1] for e in sub.point_els])
        cand = np.flatnonzero(inside(P))
        cand = cand[visible(sub, mvp, width, height, P[cand], through)]
        out += [Item('point', k, P[i:i + 1].copy(), element=sub.point_els[i])
                for i, k in zip(cand.tolist(), point_keys(P[cand]))]
    if 'contours2d' in f:                                 # le dessin est posé dessus : pas caché
        loops2d = closed2d if isinstance(closed2d, dict) else contours2d(sub, closed2d)
        ns = sorted(n for n, q in loops2d.items() if len(q) >= 3)
        got = all_inside([loops2d[n] for n in ns])
        out += [contour2d_item(sub, n, loops2d) for n, y in zip(ns, got.tolist()) if y]
    loops: list = []
    edges = [e for e in sub.curve_els if _drawing_n(e) is None and len(e.pts)]
    edges = [e for e, y in zip(edges, all_inside([e.pts for e in edges]).tolist()) if y]
    if edges:
        mids = np.array([e.pts[len(e.pts) // 2] if len(e.pts) > 2 else e.pts.mean(axis=0) for e in edges])
        for e, v in zip(edges, visible(sub, mvp, width, height, mids, through).tolist()):
            if not v:
                continue
            if 'aretes' in f:
                out.append(edge_item(e))
            if 'contours3d' in f and len(e.pts) > 3 and np.allclose(e.pts[0], e.pts[-1], rtol=0.0, atol=1e-9):
                loops.append(e.pts)
    if f & {'surfaces', 'contours3d'} and len(sub.tris):
        fo = np.asarray(sub.face_of)
        tin = inside(sub.tris.reshape(-1, 3)).reshape(-1, 3).all(axis=1)
        faces = np.setdiff1d(np.unique(fo), np.unique(fo[~tin]))
        if len(faces):
            area = np.linalg.norm(np.cross(sub.tris[:, 1] - sub.tris[:, 0], sub.tris[:, 2] - sub.tris[:, 0]), axis=1)
            order = np.lexsort((-area, fo))               # par face, le plus grand triangle d'abord
            first = order[np.r_[0, np.flatnonzero(np.diff(fo[order])) + 1]]
            best = dict(zip(fo[first].tolist(), sub.tris[first].mean(axis=1)))
            samples = np.array([best[int(k)] for k in faces])
            vis = visible(sub, mvp, width, height, samples, through)
            faces = faces[vis]
        if 'surfaces' in f:                                # la face à mesurer : faite par la vue, au besoin
            out += [face_item(k) for k in faces.tolist()]
        if 'contours3d' in f:
            for k in faces.tolist()[:MAX_RECT_LOOPS]:
                loops += face_loops(sub, k)
    seen3d: set = set()
    for L in loops:
        it = loop_item(L)
        if it.key not in seen3d:
            seen3d.add(it.key)
            out.append(it)
    if touch:
        have = {it.key for it in out}
        for it in _touched_items(sub, f, mvp, width, height, (x0, y0, x1, y1), through, closed2d):
            if it is not None and it.key not in have:
                have.add(it.key)
                out.append(it)
    return out


# --- le tracé, d'un bloc ---------------------------------------------------------------------------------------------
def pack(polys):
    """Des polylignes (k, 3) mises bout à bout pour `segments` : (points (n, 3), rang du 1er point de chaque
    segment)."""
    polys = [np.asarray(q, dtype=np.float64).reshape(-1, 3) for q in polys or ()]
    polys = [q for q in polys if len(q)]
    if not polys:
        return np.zeros((0, 3)), np.zeros(0, dtype=np.int64)
    P = np.concatenate(polys)
    first = np.ones(len(P), dtype=bool)
    first[np.cumsum([len(q) for q in polys]) - 1] = False  # le dernier point d'une polyligne ne commence rien
    return P, np.flatnonzero(first)


def segments(mvp, width: int, height: int, packed) -> np.ndarray:
    """Les segments des polylignes `packed` (`pack`) à l'écran, deux points chacun (2s, 2), d'une projection ; ceux
    qui passent derrière l'œil sont ôtés. Pour `QPainter.drawLines`."""
    P, ia = packed
    if not len(ia):
        return np.zeros((0, 2))
    xy, ok = project(mvp, width, height, P)
    ia = ia[ok[ia] & ok[ia + 1]]
    return np.stack([xy[ia], xy[ia + 1]], axis=1).reshape(-1, 2)
