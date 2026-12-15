"""Faces d'une pièce 3D → calques 2D (demande du 12/12 : « Fonction de
récupération 2D des faces sélectionnées facile et rapide pour obtenir des
calques 2d du fichier 3d en toute fluidité et transparence »).

Les faces choisies dans la vue 3D deviennent, en un clic, des calques du
dessin : un calque par plan (les faces coplanaires choisies ensemble, de même
normale à la même cote, n'en font qu'un ; `by_plane=False` : un par face), et
une face courbe a le sien, vue à plat le long de sa normale moyenne. Une face
tournée de tous côtés (un cylindre entier) est laissée ; STEP : les morceaux
d'un même cylindre décrit (même axe, même rayon : le lecteur coupe un trou en
deux demi-cylindres) sont réunis d'abord, un trou entier choisi est laissé.

Chaque calque porte le bord de ses faces à plat dans le repère de la face
(`faces3d.boundary_loops`, sommets tels que lus) : le contour extérieur et
les trous (une forme par morceau d'un seul tenant, contour extérieur dans le
sens trigonométrique, trous en sens inverse). Les arcs et les cercles
redeviennent de vrais arcs, par les sommets du maillage (ce sont eux qui sont
sur la vraie courbe, pas les cordes) :

- STEP (la description existe : elle décide) : seuls les côtés qui longent
  une face cylindrique décrite (deux bouts sur le cylindre, côté
  perpendiculaire à l'axe) font des arcs, au rayon exact du cylindre, deux
  côtés de moins de `MAX_STEP_CYL` degrés suffisant ; un côté le long d'un
  plan reste une droite (une poche à 16 ou 24 pans décrite en plans reste un
  polygone) ;
- STL (pas de description) : des sommets qui se suivent sur un même cercle,
  trois côtés au moins, chacun de moins de `MAX_STEP` degrés (marge sous les
  30° des polygones voulus : un polygone à 12 côtés reste 12 droites, quel
  que soit son départ ou sa rotation), de longueurs voisines (`SIDE_RATIO` :
  un pan, un long côté droit et un pan forment un trapèze toujours
  cocyclique, jamais un arc ; quatre côtés et plus, tous les sommets
  intérieurs d'accord sur le cercle : `ALT_RATIO`, des pas alternés) et de
  flèches voisines (écart du milieu de chaque côté au cercle) ; une boucle
  entière, un cercle ;
- les côtés alignés ne font qu'une droite ; le reste suit le maillage.

Une face STEP plafonnée par le lecteur (`_MAX_TRI_FACE` triangles de
`io.neostep.step3d` : elle est tronquée) et un bord incohérent (aire des
contours ≠ aire des triangles : contours ouverts) sont signalés (`extract`,
`info`).

Les objets sont libres (ni verrouillés ni rattachés à une prise) : c'est du
dessin, à graver, découper, coter… À la différence de « Surface 2D »
(`core.surface2d`), qui pose la face dans la prise d'usinage avec son contour
en guide verrouillé.

Repère de la face, vue de l'extérieur (la normale vers soi) :

- dessus (+Z, à `AXIS_DEG` près) : x = X, y = Y — les coordonnées du dessin,
  comme « Contours dans le dessin » ;
- dessous (−Z) : x = −X, y = Y (la pièce retournée de gauche à droite) ;
- autres faces : y vers le haut (Z projeté sur la face), x à droite ; côté +X :
  x = Y, y = Z ; côté −Y (avant) : x = X, y = Z.

Une face penchée de moins de `AXIS_DEG` garde le nom et l'orientation de
son axe, mais elle est mise à plat dans son plan réel (le repère de l'axe
tourné exactement sur elle, `_turn`) : les longueurs restent vraies.

L'origine reste celle de la pièce (projetée sur la face) : la cote d'un point
de la face se lit telle quelle sur la pièce. La normale vers l'extérieur se
lit sur l'orientation des triangles ; un maillage retourné (volume signé de
son corps négatif) est remis à l'endroit, comme `surface2d.outward_normal`.

Rapide : les triangles sont convertis une fois, triés par face une fois ;
normales, planéité, volumes des corps et boîtes des cylindres se calculent
d'un coup (numpy) ; une face n'est jamais recherchée dans tout le maillage.
"""
from __future__ import annotations

import math

import numpy as np

from . import faces3d

#: écart (mm) toléré entre le maillage et les droites et arcs rendus
TOL = 0.01
#: deux faces sont dans un même plan : normales à moins de PLANE_DEG degrés, cotes à moins de PLANE_MM mm
PLANE_DEG = 0.5
PLANE_MM = 0.01
#: une face est plane quand toutes ses facettes sont à moins de FLAT_DEG degrés de sa normale
FLAT_DEG = 1.0
#: normale d'un axe à moins de AXIS_DEG degrés : le repère et le nom en prennent l'axe exact (presque à plat :
#: repère du dessus)
AXIS_DEG = 1.0
#: un côté du maillage qui tourne de plus (degrés, vu du centre) n'est pas un morceau d'arc (sans description) —
#: marge sous 30° : les pans de 30° (polygone à 12 côtés, coins à 3 pans) restent des droites
MAX_STEP = 25.0
#: côté le long d'un cylindre décrit : au plus (degrés) — au-delà, une corde (méplat d'un trou en D)
MAX_STEP_CYL = 60.0
#: côtés d'un même arc de trois côtés : le plus long au plus SIDE_RATIO fois le plus court (flèches : au carré) —
#: un pan, un côté droit, un pan (trapèze cocyclique) au-delà ; des congés à pas irréguliers de ±20 % en deçà
SIDE_RATIO = 1.6
#: arc de quatre côtés et plus (trois sommets intérieurs au moins sur le même cercle) et cercle entier : ALT_RATIO
#: (pas alternés 5°/3°, ±25 %)
ALT_RATIO = 2.0
#: un cercle plus grand (mm) est une droite
R_MAX = 1e5
#: clé du calque : la pose de la face {'faces', 'n', 'u', 'v', 'd', 'plane', 'flat'}
KEY = 'face2d'

_AXES = (('+X', (1.0, 0.0, 0.0)), ('-X', (-1.0, 0.0, 0.0)), ('+Y', (0.0, 1.0, 0.0)), ('-Y', (0.0, -1.0, 0.0)),
         ('+Z', (0.0, 0.0, 1.0)), ('-Z', (0.0, 0.0, -1.0)))
#: nom de la face selon sa normale (texte passé à tr())
SIDES = {'+Z': 'dessus', '-Z': 'dessous', '+X': 'côté +X', '-X': 'côté −X', '+Y': 'arrière (+Y)',
         '-Y': 'avant (−Y)'}


def axis_key(vec) -> str | None:
    """'+X'… si le vecteur unitaire est celui d'un axe (à AXIS_DEG près), sinon None."""
    c = math.cos(math.radians(AXIS_DEG))
    for k, a in _AXES:
        if float(np.dot(vec, a)) >= c:
            return k
    return None


def _snap(vec) -> np.ndarray:
    k = axis_key(vec)
    return np.array(dict(_AXES)[k]) if k else np.asarray(vec, dtype=np.float64)


def frame(n) -> tuple:
    """(u, v, n) : repère direct de la face de normale `n` vue de
    l'extérieur — u vers la droite, v vers le haut (règles du module)."""
    n = _snap(np.asarray(n, dtype=np.float64) / float(np.linalg.norm(n)))
    if abs(float(n[2])) >= math.cos(math.radians(AXIS_DEG)):     # dessus, dessous
        u = np.array([1.0, 0.0, 0.0]) if n[2] > 0 else np.array([-1.0, 0.0, 0.0])
        return u, np.array([0.0, 1.0, 0.0]), n
    v = np.array([0.0, 0.0, 1.0]) - n * float(n[2])            # Z projeté : le haut
    v = _snap(v / float(np.linalg.norm(v)))
    u = _snap(np.cross(v, n))
    return u, v, n


def _turn(a, b) -> np.ndarray:
    """Rotation (3 × 3) la plus courte qui porte le vecteur unitaire a sur b (Rodrigues) ; a ≈ b : l'identité."""
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    w, c = np.cross(a, b), float(a @ b)
    if c <= -1.0 + 1e-12 or float(np.linalg.norm(w)) < 1e-12:
        return np.eye(3)
    K = np.array([[0.0, -w[2], w[1]], [w[2], 0.0, -w[0]], [-w[1], w[0], 0.0]])
    return np.eye(3) + K + K @ K / (1.0 + c)


def _per_face(face_of: np.ndarray, faces) -> dict:
    """{face : indices de ses triangles} des faces voulues, en un seul tri."""
    want = np.unique(np.asarray(list(faces), dtype=np.int64))
    sel = np.flatnonzero(np.isin(face_of, want))
    if not len(sel):
        return {}
    fo = face_of[sel]
    order = np.argsort(fo, kind='stable')
    sel, fo = sel[order], fo[order]
    keys, start = np.unique(fo, return_index=True)
    bounds = list(start[1:]) + [len(sel)]
    return {int(k): sel[a:b] for k, a, b in zip(keys, start, bounds)}


def _body_flip(model, tris: np.ndarray) -> np.ndarray:
    """Triangles des corps retournés (volume signé négatif : normales vers
    le dedans) ; corps inconnus : le volume de tout le maillage décide."""
    bid = getattr(model, 'body_ids', None)
    b = np.asarray(bid()) if callable(bid) else None
    w = np.einsum('ij,ij->i', tris[:, 0], np.cross(tris[:, 1], tris[:, 2]))
    if b is None or len(b) != len(tris) or not len(b):
        return np.full(len(tris), float(w.sum()) < 0)
    vol = np.bincount(b, weights=w)
    return vol[b] < 0


def described(model) -> bool:
    """La pièce a-t-elle une description de ses faces (STEP : `face_kinds`) ? Elle décide alors des arcs."""
    return any(k and k.get('genre') for k in (getattr(model, 'face_kinds', None) or []))


def face_cap() -> int:
    """Nombre de triangles au-delà duquel le lecteur STEP tronque une face (0 : inconnu)."""
    try:
        from ..io.neostep import step3d
    except ImportError:                                # lecteur absent : rien à signaler
        return 0
    return int(getattr(step3d, '_MAX_TRI_FACE', 0) or 0)


def analyse(model, faces, tris=None) -> list:
    """Chaque face choisie : {'face', 'tris' (indices), 'n' (normale
    unitaire vers l'extérieur, None : tournée de tous côtés), 'plane'
    (vraie : plane), 'd' (cote le long de n), 's' (somme des normales de ses
    triangles, pondérées par leur aire), 'tot' (somme de leurs aires),
    'cut' (STEP : face tronquée par le lecteur)}."""
    if tris is None:
        tris = np.asarray(model.triangles, dtype=np.float64).reshape(-1, 3, 3)
    per = _per_face(np.asarray(model.face_ids()), faces)
    if not per:
        return []
    flip = _body_flip(model, tris)
    cap = face_cap() if described(model) else 0
    out = []
    for f, idx in per.items():
        t = tris[idx]
        cr = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        ln = np.linalg.norm(cr, axis=1)
        total, s = float(ln.sum()), cr.sum(axis=0)
        sn = float(np.linalg.norm(s))
        rec = {'face': f, 'tris': idx, 'n': None, 'plane': False, 'd': 0.0, 's': s, 'tot': total,
               'cut': bool(cap and len(idx) >= cap)}
        out.append(rec)
        if total <= 0 or sn < 0.5 * total:
            continue
        n = s / sn
        if flip[idx[0]]:
            n = -n
        big = ln > ln.max() * 1e-6
        unit = cr[big] / ln[big][:, None]
        rec.update(n=n, plane=bool(float(np.abs(unit @ n).min()) >= math.cos(math.radians(FLAT_DEG))),
                   d=float((t.reshape(-1, 3) @ n).mean()))
    return out


def whole_cylinders(model, found: list) -> tuple:
    """STEP : les morceaux choisis d'un même cylindre décrit (même axe, même
    rayon) réunis ; ceux qui, ensemble, tournent de tous côtés (un trou
    entier coupé en deux demi-cylindres par le lecteur) : (leurs faces,
    nombre de cylindres)."""
    kinds = getattr(model, 'face_kinds', None) or []
    by: dict = {}
    for f in found:
        k = kinds[f['face']] if f['face'] < len(kinds) else None
        if not k or k.get('genre') != 'cylindre' or not k.get('rayon') or k.get('axe') is None \
                or k.get('centre') is None:
            continue
        a = np.asarray(k['axe'], dtype=np.float64)
        a = a / float(np.linalg.norm(a))
        i = int(np.argmax(np.abs(a)))
        a = -a if a[i] < 0 else a                      # même axe, dans un sens ou dans l'autre
        c = np.asarray(k['centre'], dtype=np.float64)
        p = c - a * float(c @ a)                       # pied de l'axe : le même pour tous ses points
        key = (round(float(k['rayon']) / 1e-3), *np.round(a * 1e4).astype(int).tolist(),
               *np.round(p / 1e-3).astype(int).tolist())
        by.setdefault(key, []).append(f)
    faces, count = [], 0
    for fs in by.values():
        if len(fs) < 2:
            continue
        s = np.sum([f['s'] for f in fs], axis=0)
        if float(np.linalg.norm(s)) < 0.5 * sum(f['tot'] for f in fs):
            faces += [f['face'] for f in fs]
            count += 1
    return sorted(faces), count


def groups(found: list, by_plane: bool = True) -> list:
    """Les faces analysées (`analyse`) réunies par plan commun (faces planes
    de même normale à la même cote) ; une face courbe, ou `by_plane` faux :
    seule. Les faces tournées de tous côtés sont laissées."""
    out: list = []
    reps: list = []                                    # (n, d, numéro du groupe) des plans déjà vus
    cmin = math.cos(math.radians(PLANE_DEG))
    for f in found:
        if f['n'] is None:
            continue
        if by_plane and f['plane']:
            k = next((g for n, d, g in reps if float(n @ f['n']) >= cmin and abs(d - f['d']) <= PLANE_MM), None)
            if k is not None:
                out[k].append(f)
                continue
            reps.append((f['n'], f['d'], len(out)))
        out.append([f])
    return out


def _pip(pt, P: np.ndarray) -> bool:
    """Le point est-il dans le polygone P (k, 2) ? (règle pair-impair)"""
    x, y = pt
    a, b = P, _nx(P)
    cross = (a[:, 1] > y) != (b[:, 1] > y)
    with np.errstate(divide='ignore', invalid='ignore'):
        xs = a[:, 0] + (y - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1])
    return bool(np.count_nonzero(cross & (x < xs)) % 2)


def _area(P: np.ndarray) -> float:
    x, y = P[:, 0], P[:, 1]
    return 0.5 * float(np.dot(x, _nx(y)) - np.dot(y, _nx(x)))


def _nx(a: np.ndarray) -> np.ndarray:
    """Le suivant de chaque élément d'une boucle (np.roll(a, -1), en plus rapide)."""
    return np.concatenate([a[1:], a[:1]])


def _pv(a: np.ndarray) -> np.ndarray:
    """Le précédent de chaque élément d'une boucle (np.roll(a, 1))."""
    return np.concatenate([a[-1:], a[:-1]])


def nest(loops: list) -> list:
    """Boucles 2D (k, 2) non fermées → [(extérieure, [trous])] (leurs
    numéros) : une boucle dans un nombre pair d'autres est un contour
    extérieur, sinon un trou de la plus petite qui la contient."""
    if len(loops) == 1:                                # une face sans trou : le cas courant
        return [(0, [])] if abs(_area(loops[0])) > 0 else []
    info = []
    for k, P in enumerate(loops):
        a = _area(P)
        if abs(a) > 0:
            info.append((abs(a), k, P.min(axis=0), P.max(axis=0)))
    info.sort(key=lambda r: -r[0])
    parent, depth = [-1] * len(info), [0] * len(info)
    LO = np.array([r[2] for r in info]).reshape(-1, 2) - 1e-9
    HI = np.array([r[3] for r in info]).reshape(-1, 2) + 1e-9
    for i, (_a, k, lo, hi) in enumerate(info):
        P = loops[k]
        pt = (P[0] + P[1]) * 0.5                       # milieu d'un côté : pas un sommet partagé
        box = np.flatnonzero((LO[:i] <= lo).all(axis=1) & (HI[:i] >= hi).all(axis=1))
        for j in box[::-1].tolist():                   # la plus petite d'abord
            if _pip(pt, loops[info[j][1]]):
                parent[i], depth[i] = j, depth[j] + 1
                break
    out, where = [], {}
    for i, (_a, k, _lo, _hi) in enumerate(info):
        if depth[i] % 2 == 0:
            where[i] = len(out)
            out.append((k, []))
        elif parent[i] in where:
            out[where[parent[i]]][1].append(k)
    return out


# --- côtés le long des cylindres décrits (STEP) ----------------------------------------

def cylinders(model, tris: np.ndarray) -> dict:
    """Les cylindres que la description STEP donne : {'a' axes (m, 3), 'c'
    points des axes, 'r' rayons, 'lo', 'hi' boîtes de leurs triangles,
    'strict' (la description existe : elle seule fait les arcs)}."""
    out = {'a': np.zeros((0, 3)), 'c': np.zeros((0, 3)), 'r': np.zeros(0), 'lo': np.zeros((0, 3)),
           'hi': np.zeros((0, 3)), 'strict': described(model)}
    kinds = getattr(model, 'face_kinds', None) or []
    ids = [i for i, k in enumerate(kinds) if k and k.get('genre') == 'cylindre' and k.get('rayon')
           and k.get('axe') is not None and k.get('centre') is not None]
    if not ids:
        return out
    per = _per_face(np.asarray(model.face_ids()), ids)
    ids = [i for i in ids if i in per]
    if not ids:
        return out
    a = np.array([kinds[i]['axe'] for i in ids], dtype=np.float64)
    out['a'] = a / np.linalg.norm(a, axis=1)[:, None]
    out['c'] = np.array([kinds[i]['centre'] for i in ids], dtype=np.float64)
    out['r'] = np.array([float(kinds[i]['rayon']) for i in ids])
    out['lo'] = np.array([tris[per[i]].reshape(-1, 3).min(axis=0) for i in ids])
    out['hi'] = np.array([tris[per[i]].reshape(-1, 3).max(axis=0) for i in ids])
    return out


def _cyl_radius(L3: np.ndarray, cyl: dict, tol: float = TOL) -> np.ndarray:
    """Rayon du cylindre décrit que longe chaque côté (sommet i → i+1) de la
    boucle 3D — ses deux bouts sur le cylindre, dans sa boîte, le côté
    perpendiculaire à l'axe —, 0 : aucun."""
    rad = np.zeros(len(L3))
    if not len(cyl['r']) or not len(L3):
        return rad
    B = _nx(L3)
    for s in range(0, len(L3), 256):                   # par paquets de côtés : jamais (k × m) entier en mémoire
        a, b = L3[s:s + 256], B[s:s + 256]
        lo = np.minimum(a.min(axis=0), b.min(axis=0)) - tol
        hi = np.maximum(a.max(axis=0), b.max(axis=0)) + tol
        cand = np.flatnonzero((cyl['lo'] <= hi).all(axis=1) & (cyl['hi'] >= lo).all(axis=1))
        if not len(cand):
            continue
        A, C, R = cyl['a'][cand], cyl['c'][cand], cyl['r'][cand]
        clo, chi = cyl['lo'][cand][None] - tol, cyl['hi'][cand][None] + tol

        def on(P):                                     # sommet sur le cylindre j (k, m)
            dist = np.linalg.norm(np.cross(P[:, None, :] - C[None], A[None]), axis=2)
            return (np.abs(dist - R[None]) <= tol) & ((P[:, None, :] >= clo) & (P[:, None, :] <= chi)).all(2)
        D = b - a
        ln = np.maximum(np.linalg.norm(D, axis=1), 1e-300)
        ok = on(a) & on(b) & (np.abs(D @ A.T) / ln[:, None] <= math.sin(math.radians(1.0)))
        hit = ok.any(axis=1)
        rad[s:s + 256][hit] = R[np.argmax(ok[hit], axis=1)]
    return rad


# --- arcs et cercles ------------------------------------------------------------------

def _fit(P: np.ndarray):
    """(cx, cy, r) du cercle des moindres carrés par les sommets P (k, 2), ou None."""
    o = P.mean(axis=0)
    Q = P - o
    A = np.column_stack([Q, np.ones(len(Q))])
    sol, *_ = np.linalg.lstsq(A, (Q * Q).sum(axis=1), rcond=None)
    cx, cy = sol[0] / 2, sol[1] / 2
    r2 = sol[2] + cx * cx + cy * cy
    return (float(cx + o[0]), float(cy + o[1]), math.sqrt(r2)) if r2 > 0 else None


def _steps(P: np.ndarray, c) -> np.ndarray:
    """Angle (degrés) de chaque côté de la boucle P vu du point c."""
    a = np.arctan2(P[:, 1] - c[1], P[:, 0] - c[0])
    return np.degrees(np.abs((_nx(a) - a + math.pi) % (2 * math.pi) - math.pi))


def _even(L: np.ndarray, ratio: float = SIDE_RATIO) -> bool:
    """Côtés de longueurs voisines (le plus long au plus `ratio` fois le plus court) ?"""
    return bool(len(L)) and float(L.max()) <= ratio * float(L.min())


def _as_circle(P: np.ndarray, tol: float, radius: float = 0.0):
    """La boucle P est-elle un cercle maillé (sommets sur le cercle à tol/10
    près, côtés de longueurs voisines, chacun de moins de MAX_STEP degrés —
    `radius` connu : du cylindre, à tol près, MAX_STEP_CYL —, centre dedans) ?
    (cx, cy, r), sinon None."""
    if len(P) < (3 if radius else 8) or not _even(np.linalg.norm(_nx(P) - P, axis=1), ALT_RATIO):
        return None
    f = _fit(P)
    if f is None:
        return None
    cx, cy, r = f
    if radius:
        if abs(r - radius) > tol:
            return None
        r = radius
    d = np.hypot(P[:, 0] - cx, P[:, 1] - cy)
    if float(np.abs(d - r).max()) > (tol if radius else tol / 10) or not _pip((cx, cy), P):
        return None
    if float(_steps(P, (cx, cy)).max()) > (MAX_STEP_CYL if radius else MAX_STEP):
        return None
    return cx, cy, r


def _circum(P: np.ndarray) -> tuple:
    """Cercle par chaque sommet et ses deux voisins : (centres (n, 2), rayons (n,), sens du virage (n,))."""
    A, C = _pv(P) - P, _nx(P) - P
    d = 2.0 * (A[:, 0] * C[:, 1] - A[:, 1] * C[:, 0])
    a2, c2 = (A * A).sum(axis=1), (C * C).sum(axis=1)
    ok = np.abs(d) > 1e-12 * np.maximum(a2 + c2, 1e-300)       # alignés (ou presque) : rayon infini
    dd = np.where(ok, d, 1.0)
    ux = (C[:, 1] * a2 - A[:, 1] * c2) / dd
    uy = (A[:, 0] * c2 - C[:, 0] * a2) / dd
    r = np.where(ok, np.hypot(ux, uy), np.inf)
    return P + np.column_stack([ux, uy]), r, -np.sign(d)


def _arc_through(a, b, inner: np.ndarray, radius: float, tol: float, ratio: float = SIDE_RATIO):
    """(centre, rayon, départ, balayage) de l'arc de a à b par les sommets
    `inner` (au moins un) ; `radius` : rayon connu (cylindre), sinon pris
    aux sommets. Centre sur la médiatrice de ab. `ratio` : la flèche de
    chaque côté (écart de son milieu au cercle) au plus ratio² fois celle
    d'un autre (0 : pas vérifié). None : pas un arc."""
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    m, ch = 0.5 * (a + b), b - a
    lc = float(np.linalg.norm(ch))
    if lc <= 1e-12 or not len(inner):
        return None
    w = np.array([-ch[1], ch[0]]) / lc
    if radius:
        h2 = radius * radius - 0.25 * lc * lc
        if h2 < -tol * radius:
            return None
        h = math.sqrt(max(0.0, h2))
        cands = [m + h * w, m - h * w]
        c = min(cands, key=lambda c: float(np.abs(np.hypot(*(inner - c).T) - radius).max()))
        R = radius
    else:
        den = 2.0 * ((inner - m) @ w)
        ok = np.abs(den) > 1e-12
        if not ok.any():
            return None
        t = float(np.median((((inner - m) ** 2).sum(axis=1)[ok] - 0.25 * lc * lc) / den[ok]))
        c = m + t * w
        R = float(np.linalg.norm(a - c))
    if not R < R_MAX or float(np.abs(np.hypot(*(inner - c).T) - R).max()) > (tol if radius else tol / 10):
        return None
    pts = np.vstack([a[None], inner, b[None]])
    sag = R - np.hypot(*(0.5 * (pts[1:] + pts[:-1]) - c).T)        # flèche de chaque côté
    if ratio and float(sag.max()) > ratio ** 2 * max(float(sag.min()), 0.0) + 1e-9:
        return None
    s0 = math.degrees(math.atan2(a[1] - c[1], a[0] - c[0]))
    s1 = math.degrees(math.atan2(b[1] - c[1], b[0] - c[0]))
    sm = math.degrees(math.atan2(inner[len(inner) // 2][1] - c[1], inner[len(inner) // 2][0] - c[0]))
    ccw = (s1 - s0) % 360.0
    sweep = ccw if (sm - s0) % 360.0 < ccw else ccw - 360.0     # le sens qui passe par les sommets du milieu
    return (float(c[0]), float(c[1])), R, s0, sweep


def _arc_segs(a, b, arc) -> list:
    """Coniques de l'arc, ses bouts ramenés exactement sur a et b (le contour reste fermé)."""
    from . import geom
    (cx, cy), R, s0, sw = arc
    out = geom.arc_conics((cx, cy), R, R, s0, sw)
    a, b = (float(a[0]), float(a[1])), (float(b[0]), float(b[1]))
    out[0] = geom.Conic(a, out[0].p1, out[0].p2, out[0].w)
    out[-1] = geom.Conic(out[-1].p0, out[-1].p1, b, out[-1].w)
    return out


def _pieces(P: np.ndarray, rad: np.ndarray, tol: float, circ=None, strict: bool = False) -> list:
    """Morceaux de la boucle P : [(i, j, arc ou None)] — de P[i] à P[j]
    (j = n : jusqu'au départ). `circ` : `_circum(P)` déjà calculé ; `strict`
    (description STEP) : seuls les côtés le long d'un cylindre décrit
    (`rad` > 0) font des arcs."""
    n = len(P)
    C, Rv, turn = _circum(P) if circ is None else circ
    near = (rad > 0) | (_pv(rad) > 0)                  # sommet i : un de ses côtés longe un cylindre décrit
    lim = np.where(near, MAX_STEP_CYL, MAX_STEP)
    side = np.linalg.norm(_nx(P) - P, axis=1)          # côté i : de P[i] à P[i+1]
    half = 0.5 * side
    fin = np.isfinite(Rv) & (Rv > 0) & (Rv < R_MAX)
    R1 = np.where(fin, Rv, 1.0)
    after = np.degrees(2.0 * np.arcsin(np.clip(half / R1, 0.0, 1.0)))
    before = np.degrees(2.0 * np.arcsin(np.clip(_pv(half) / R1, 0.0, 1.0)))
    on = fin & (after <= lim) & (before <= lim)        # sommet i au milieu d'un arc possible
    if strict:
        on &= (rad > 0) & (_pv(rad) > 0)
    taken = np.zeros(n, dtype=bool)                    # côtés déjà dans un morceau
    out = []
    # 1. arcs : sommets qui se suivent sur un même cercle, côtés de longueurs voisines (trois côtés au moins,
    #    deux le long d'un cylindre décrit, qui donne alors son rayon exact)
    k = 1
    while k < n:
        if on[k] and not taken[k - 1] and _even(side[k - 1:k + 1], ALT_RATIO):
            lo_, hi_ = min(side[k - 1], side[k]), max(side[k - 1], side[k])
            j = k
            while j + 1 < n and on[j + 1] and turn[j + 1] == turn[k] \
                    and math.dist(C[j + 1], C[k]) <= tol and abs(Rv[j + 1] - Rv[k]) <= tol \
                    and max(hi_, side[j + 1]) <= ALT_RATIO * min(lo_, side[j + 1]):
                j += 1
                lo_, hi_ = min(lo_, side[j]), max(hi_, side[j])
            ratio = ALT_RATIO if j - k >= 2 else SIDE_RATIO     # 4 côtés et plus : 3 sommets d'accord sur le cercle
            lab = rad[k - 1:j + 1]
            lab = lab[lab > 0]
            R = float(np.median(lab)) if len(lab) else 0.0
            R = R if R and abs(R - Rv[k]) <= tol else 0.0
            if (j > k or R) and (R or not strict) and hi_ <= ratio * lo_:
                arc = _arc_through(P[k - 1], P[(j + 1) % n], P[k:j + 1], R, tol, ratio)
                if arc is not None:
                    prev = out[-1] if out else None
                    if prev is not None and prev[1] == k - 1 and math.dist(prev[2][0], arc[0]) <= tol \
                            and abs(prev[2][1] - arc[1]) <= tol and prev[2][3] * arc[3] > 0:
                        # suite du même cercle (un pas inégal entre deux) : un seul arc
                        both = _arc_through(P[prev[0]], P[(j + 1) % n], P[prev[0] + 1:j + 1], R, tol, 0.0)
                        if both is not None:
                            out[-1] = (prev[0], j + 1, both)
                            taken[k - 1:j + 1] = True
                            k = j + 1
                            continue
                    out.append((k - 1, j + 1, arc))
                    taken[k - 1:j + 1] = True
                    k = j + 1
                    continue
        k += 1
    # 2. le reste : des droites, les côtés alignés réunis
    k = 0
    while k < n:
        if taken[k]:
            k += 1
            continue
        j = k + 1
        while j < n and not taken[j] and _aligned(P[k], P[(j + 1) % n], P[k + 1:j + 1], tol):
            j += 1
        out.append((k, j, None))
        k = j
    out.sort(key=lambda r: r[0])
    return out


def _aligned(a, b, inner: np.ndarray, tol: float) -> bool:
    d = b - a
    ln = float(np.linalg.norm(d))
    if ln <= 1e-12:
        return False
    off = np.abs((inner[:, 0] - a[0]) * d[1] - (inner[:, 1] - a[1]) * d[0]) / ln
    t = ((inner - a) @ d) / (ln * ln)
    return bool((off <= tol / 10).all() and (t > 0).all() and (t < 1).all())


def _contour(P: np.ndarray, ccw: bool, tol: float, rad: np.ndarray | None = None, strict: bool = False):
    """Contour fermé de la boucle P (k, 2), dans le sens voulu : un cercle
    maillé devient un cercle exact, les arcs de vrais arcs, les côtés alignés
    une droite (règles du module). `rad` : rayon du cylindre décrit longé par
    chaque côté (0 : aucun) ; `strict` : la description décide (STEP)."""
    from . import geom
    if rad is None:
        rad = np.zeros(len(P))
    if (_area(P) > 0) != ccw:
        P = P[::-1]
        rad = np.roll(rad[::-1], -1)                   # côté i : de P[i] à P[i+1], retourné
    if tol <= 0:
        return geom.polyline([(float(x), float(y)) for x, y in P], closed=True)
    lab = rad[rad > 0]                                 # le cylindre longé : son rayon, s'il n'y en a qu'un
    known = float(np.median(lab)) if len(lab) == len(rad) and np.ptp(lab) <= tol else 0.0
    circ = _as_circle(P, tol, known) if known else None
    if circ is None and not strict:
        circ = _as_circle(P, tol)
    if circ is not None:
        c = geom.circle((circ[0], circ[1]), circ[2])
        return c if ccw else c.reversed()
    if len(P) < 5 and not len(lab):                    # quatre côtés au plus : des droites
        return geom.polyline([(float(x), float(y)) for x, y in P], closed=True)
    circ3 = _circum(P)
    k = int(np.argmax(circ3[1]))                       # départ au sommet le plus « droit » (sur une droite, ou au
    P, rad = np.roll(P, -k, axis=0), np.roll(rad, -k)  # bout d'un arc) : jamais au milieu d'un arc
    pieces = _pieces(P, rad, tol, tuple(np.roll(x, -k, axis=0) for x in circ3), strict)
    n = len(P)
    segs = []
    for i, j, arc in pieces:
        a, b = P[i % n], P[j % n]
        if arc is None:
            segs.append(geom.Line((float(a[0]), float(a[1])), (float(b[0]), float(b[1]))))
        else:
            segs += _arc_segs(a, b, arc)
    return geom.Contour(segs, True)


def flatten(model, group: list, tol: float = TOL, tris=None, cyl=None) -> dict:
    """Le groupe de faces (`groups`) à plat : {'faces', 'u', 'v', 'n', 'd',
    'z' (hauteur moyenne), 'plane', 'flat' (écart le long de n, mm), 'paths'
    [geom.Path : un par morceau, contour extérieur puis trous], 'arcs' (arcs
    et cercles rendus), 'cut' (faces tronquées par le lecteur), 'gap' (bord
    incohérent : l'aire des contours n'est pas celle des triangles)}.
    `tris` : les triangles du modèle en float64 (convertis une fois pour tous
    les groupes) ; `cyl` : ses cylindres décrits (`cylinders`)."""
    from . import geom
    if tris is None:
        tris = np.asarray(model.triangles, dtype=np.float64).reshape(-1, 3, 3)
    if cyl is None:
        cyl = cylinders(model, tris)
    idx = np.concatenate([f['tris'] for f in group])
    w = np.array([len(f['tris']) for f in group], dtype=np.float64)
    n0 = np.sum([f['n'] * k for f, k in zip(group, w)], axis=0)
    n0 = n0 / float(np.linalg.norm(n0))
    u, v, n = frame(n0)
    rot = _turn(n0, n)                                 # rotation exacte n0 → n (la face presque d'axe)
    ur, vr = rot.T @ u, rot.T @ v                      # le repère (u, v) dans le plan réel : longueurs vraies
    T = tris[idx]
    pts = T.reshape(-1, 3) @ n
    tilt = T.reshape(-1, 3) @ n0
    L3 = [L[:-1] for L in faces3d.boundary_loops(tris, idx, exact=True) if len(L) >= 4]
    L2 = [np.column_stack([L @ ur, L @ vr]) for L in L3]
    paths, arcs, area = [], 0, 0.0
    for outer, holes in nest(L2):
        cs = [_contour(L2[outer], True, tol, _cyl_radius(L3[outer], cyl, tol), cyl['strict'])] + \
            [_contour(L2[h], False, tol, _cyl_radius(L3[h], cyl, tol), cyl['strict']) for h in holes]
        arcs += sum(1 for c in cs for s in c.segments if isinstance(s, geom.Conic))
        paths.append(geom.Path(cs))
        area += abs(_area(L2[outer])) - sum(abs(_area(L2[h])) for h in holes)
    plane = all(f['plane'] for f in group)
    gap = False
    if plane:                                          # bord cohérent : l'aire des contours est celle des triangles
        Tu, Tv = T @ ur, T @ vr
        tri = 0.5 * float(np.abs((Tu[:, 1] - Tu[:, 0]) * (Tv[:, 2] - Tv[:, 0])
                                 - (Tu[:, 2] - Tu[:, 0]) * (Tv[:, 1] - Tv[:, 0])).sum())
        gap = abs(tri - area) > 1e-3 * tri + tol * tol
    return {'faces': sorted(f['face'] for f in group), 'u': u, 'v': v, 'n': n, 'd': float(pts.mean()),
            'z': float(T[:, :, 2].mean()), 'plane': plane, 'flat': float(tilt.max() - tilt.min()) if len(tilt) else 0.0,
            'paths': paths, 'arcs': arcs, 'cut': sorted(f['face'] for f in group if f.get('cut')), 'gap': gap}


def extract(model, faces, by_plane: bool = True, tol: float = TOL, info: dict | None = None) -> tuple:
    """(calques à plat [`flatten`], faces laissées : tournées de tous côtés,
    un cylindre entier, même en morceaux) des faces choisies du modèle.
    `info` (dict) : reçoit 'whole' (cylindres entiers laissés), 'cut' (faces
    tronquées par le lecteur STEP), 'gap' (calques au bord incohérent)."""
    tris = np.asarray(model.triangles, dtype=np.float64).reshape(-1, 3, 3)
    found = analyse(model, faces, tris)
    pieces, count = whole_cylinders(model, [f for f in found if f['n'] is None or not f['plane']])
    out = set(pieces)
    alone = [f['face'] for f in found if f['n'] is None and f['face'] not in out]
    left = sorted(alone + pieces)
    keep = [f for f in found if f['n'] is not None and f['face'] not in out]
    cyl = cylinders(model, tris)
    from . import progress
    todo = groups(keep, by_plane)
    flats = []
    for i, g in enumerate(todo):                        # dans un fil de travail (`ui.face2d_cmd`) : Annuler ici
        progress.step(i, len(todo))
        flats.append(flatten(model, g, tol, tris, cyl))
    if info is not None:
        info.update(whole=count + len(alone), cut=sorted(f['face'] for f in found if f['cut']),
                    gap=sum(1 for fl in flats if fl['gap']))
    return flats, left


def _num(x: float) -> str:
    s = f'{x:.3f}'.rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s.replace('-', '−').replace('.', ',')


def axis_text(vec) -> str:
    """'+Y', '−Z'… ou les composantes « (0,707 ; 0 ; 0,707) »."""
    k = axis_key(vec)
    if k:
        return k.replace('-', '−')
    return '(' + ' ; '.join(_num(float(c)) for c in vec) + ')'


def layer_name(flat: dict) -> str:
    """Nom clair du calque : sa face, sa cote (« Face dessus · Z 10 », « Faces côté +X ×2 · X 50 »),
    une face inclinée ou courbe son angle et sa hauteur (« Face inclinée 45° · n (…) · Z 5 »,
    « Face courbe à plat 90° · n (…) · Z 5 »)."""
    from ..i18n import tr
    n, many = flat['n'], len(flat['faces']) > 1
    k = axis_key(n)
    tilt = _num(math.degrees(math.acos(max(-1.0, min(1.0, float(n[2]))))))
    if not flat['plane']:
        base = tr('Face courbe à plat {0}°').format(tilt)
    elif k:
        base = (tr('Faces {0}') if many else tr('Face {0}')).format(tr(SIDES[k]))
    else:
        base = (tr('Faces inclinées {0}°') if many else tr('Face inclinée {0}°')).format(tilt)
    if many:
        base += f' ×{len(flat["faces"])}'
    if k and flat['plane']:
        d = flat['d'] if k[0] == '+' else -flat['d']
        return f'{base} · {k[1]} {_num(d)}'
    return f'{base} · n {axis_text(n)} · Z {_num(flat.get("z", 0.0))}'


def frame_text(flat: dict) -> str:
    """Le repère d'un calque, pour la barre d'état : « x → +Y, y → +Z, vue depuis +X »."""
    from ..i18n import tr
    return tr('x → {0}, y → {1}, vue depuis {2}').format(axis_text(flat['u']), axis_text(flat['v']),
                                                       axis_text(flat['n']))


def add_layers(doc, flats: list, tool: int | None = None) -> list:
    """Un calque par groupe à plat (`flatten`), à la suite des calques du
    dessin, ses formes libres (outil du calque actif) ; le dessus le plus
    haut choisi devient actif, sinon le premier. Rend les calques créés
    (aucun : groupe sans contour)."""
    from .document import Layer, Shape
    from ..i18n import tr
    tool = doc.active_layer.tool if tool is None else tool
    names = {L.name for L in doc.layers}
    made, tops = [], []
    for fl in flats:
        if not fl['paths']:
            continue
        base = layer_name(fl)
        nm = base if base not in names else next(f'{base} ({i})' for i in range(2, 100000)
                                                 if f'{base} ({i})' not in names)
        names.add(nm)
        keep = {'faces': fl['faces'], 'n': [round(float(x), 9) for x in fl['n']],
                'u': [round(float(x), 9) for x in fl['u']], 'v': [round(float(x), 9) for x in fl['v']],
                'd': round(fl['d'], 6), 'plane': fl['plane'], 'flat': round(fl['flat'], 6)}
        L = Layer(name=nm, tool=tool, extra={KEY: keep})
        for p in fl['paths']:
            sh = Shape(path=p, tool=tool)
            sh.name = tr('Face à plat')
            L.items.append(sh)
        doc.layers.append(L)
        made.append(L)
        if fl['plane'] and axis_key(fl['n']) == '+Z':
            tops.append((fl['d'], L))
    if made:
        doc.active = max(tops, key=lambda t: t[0])[1].id if tops else made[0].id
    return made
