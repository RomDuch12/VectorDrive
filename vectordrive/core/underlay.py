"""Images posées sous les contours, pour comparer un dessin à une photo ou à un scan (demande du 19/12) : logique sans
fenêtre. Les réglages d'affichage d'une image vont dans `extra['image_vue']` (gardés dans le .vdz et le compagnon d'un
VND) et ne touchent jamais ses pixels : `opacite` (0,05 à 1), `dessus` (elle reste à son rang dans le dessin, au lieu
de passer sous les contours), `lumiere` et `contraste` (−100 à 100), `seuil` (0 : aucun ; 1 à 99 % : noir et blanc) et
`inverser` (`ui.raster_ops.adjusted` les applique à l'affichage).
Dans l'export d'image, le PDF, l'AI et le BAT, une image descend aussi sous les contours, jusqu'au dernier plein qu'elle
couvre (`sink`), avec l'opacité de l'écran ; luminosité, contraste, seuil et négatif sont une aide à l'écran : ces
fichiers gardent l'image d'origine, et c'est dit (`file_note`).
Une valeur d'office n'est pas écrite : une image jamais réglée n'a rien de plus.

Le verrou est celui des objets gelés (`Item.locked`) : il porte sur l'objet de premier niveau."""
from __future__ import annotations

import math

from .document import Group, Image, new_id

KEY = 'image_vue'
DEFAULTS = {'opacite': 1.0, 'dessus': False, 'lumiere': 0, 'contraste': 0, 'seuil': 0, 'inverser': False}
#: réglages entiers : leurs bornes
RANGES = {'lumiere': (-100, 100), 'contraste': (-100, 100), 'seuil': (0, 99)}
MIN_OPACITY = 0.05                                       # jamais tout à fait invisible : l'œil sert à cela


def view_of(im) -> dict:
    """Les réglages d'affichage de l'image, complets et bornés (un fichier abîmé : ceux d'office)."""
    out = dict(DEFAULTS)
    got = im.extra.get(KEY) if isinstance(im.extra, dict) else None
    if isinstance(got, dict):
        try:
            v = float(got.get('opacite', 1.0))
        except (TypeError, ValueError):
            v = 1.0
        out['opacite'] = min(1.0, max(MIN_OPACITY, v)) if math.isfinite(v) else 1.0
        for k in ('dessus', 'inverser'):
            out[k] = bool(got.get(k, False))
        for k, (lo, hi) in RANGES.items():
            try:
                out[k] = min(hi, max(lo, int(got.get(k, 0))))
            except (TypeError, ValueError, OverflowError):
                pass
    return out


def set_view(im, **values) -> bool:
    """Change des réglages d'affichage (les autres gardés) ; rend vrai si quelque chose a changé."""
    before = view_of(im)
    raw = {**before, **{k: v for k, v in values.items() if k in DEFAULTS}}
    extra = {k: v for k, v in im.extra.items() if k != KEY}
    probe = Image(extra={KEY: raw})
    kept = {k: v for k, v in view_of(probe).items() if v != DEFAULTS[k]}
    if kept:
        extra[KEY] = kept
    im.extra = extra                                     # un dictionnaire neuf : celui d'un pas d'annulation reste
    return view_of(im) != before


def goes_under(im, under: bool = True) -> bool:
    """L'image se peint-elle sous tous les contours ? `under` : le réglage commun (F10 › Affichage)."""
    return bool(under) and not view_of(im)['dessus']


#: le réglage commun (F10 › Affichage), tel que les fichiers écrits le suivent : `io` ne lit pas les réglages
_rule = {'under': True}


def use_rule(under: bool) -> None:
    """Pose le réglage commun pour les fichiers écrits par ce processus (au lancement, et à F10 › OK)."""
    _rule['under'] = bool(under)


def rule() -> bool:
    return _rule['under']


def in_order(leaves, doc) -> list:
    """La sélection `leaves` (groupes dépliés) dans l'ordre du dessin si elle a une image (sinon, ou réglage éteint :
    comme elle est donnée, dans l'ordre des clics)."""
    leaves = list(leaves)
    if rule() and any(isinstance(x, Image) for x in leaves):
        at = {id(x): i for i, x in enumerate(doc.iter_leaves())}
        if all(id(x) in at for x in leaves):
            leaves.sort(key=lambda x: at[id(x)])
    return leaves


#: un plein qui n'est qu'à cela (mm) du bord d'une image la touche
TOUCH = 0.01


def _covers(path, m) -> bool:
    """Le plein de `path` (pair-impair) couvre-t-il une partie de l'image de matrice `m`, ou la touche-t-il ? Dans son
    cadre à elle (le carré unité), même tournée ; une image dans le trou d'un plein n'est pas couverte."""
    import numpy as np
    try:
        inv = m.inverse()
    except ZeroDivisionError:
        return True
    rows = []
    for c in path.contours:
        pts = np.array(c.flatten(), float).reshape(-1, 2)
        if len(pts) > 1:                                 # un plein se referme, même d'un contour ouvert
            rows.append(np.hstack([pts, np.roll(pts, -1, axis=0)]))
    if not rows:
        return False
    x0, y0, x1, y1 = np.concatenate(rows).T
    u0, v0 = inv.a * x0 + inv.c * y0 + inv.e, inv.b * x0 + inv.d * y0 + inv.f
    u1, v1 = inv.a * x1 + inv.c * y1 + inv.e, inv.b * x1 + inv.d * y1 + inv.f
    lo, hi = np.zeros(len(u0)), np.ones(len(u0))         # la part de chaque segment qui est dans l'image
    for p, q, side in ((u0, u1, math.hypot(m.a, m.b)), (v0, v1, math.hypot(m.c, m.d))):
        d = np.where(abs(q - p) < 1e-12, 1e-12, q - p)
        a, b = (-TOUCH / side - p) / d, (1 + TOUCH / side - p) / d
        lo, hi = np.maximum(lo, np.minimum(a, b)), np.minimum(hi, np.maximum(a, b))
    if (lo <= hi).any():                                 # son bord la traverse
        return True
    cross = (v0 > 0.5) != (v1 > 0.5)                     # sinon elle est tout entière dedans, ou dehors
    u0, v0, u1, v1 = u0[cross], v0[cross], u1[cross], v1[cross]
    return bool(np.count_nonzero((u1 - u0) * (0.5 - v0) / (v1 - v0) + u0 > 0.5) % 2)


def sink(items, look) -> list:
    """Les objets `items` (dans l'ordre du dessin), dans l'ordre où un fichier les peint : chaque image réglée « sous
    les contours » descend jusqu'au-dessus du dernier plein qu'elle couvre, ou de la dernière image qu'elle couvre ;
    sinon, sous tout. Les pleins sont opaques dans un fichier (à l'écran, translucides) : un logo posé sur un fond y
    reste. Les autres objets gardent leur ordre, et chacun n'y est qu'une fois.

    `look(objet)` : (image, sa matrice) d'une image, (None, son tracé) d'un plein, (None, None) d'un trait."""
    items = list(items)
    if not rule():
        return items
    seen = [look(x) for x in items]
    if not any(im is not None and goes_under(im) for im, _what in seen):
        return items
    import numpy as np
    from .geom import Path, polyline
    solid: dict = {}                                     # rang → le tracé de ce qui arrête une image
    for i, (im, what) in enumerate(seen):
        if im is not None:
            what = Path([polyline([what.apply(q) for q in ((0, 0), (1, 0), (1, 1), (0, 1))], closed=True)])
        if what is not None and what.bbox():
            solid[i] = what
    ranks = np.array(list(solid), int)
    box = np.array([p.bbox() for p in solid.values()], float).reshape(-1, 4)
    where = {i: n for n, i in enumerate(solid)}
    out: list = []
    for i, (im, m) in enumerate(seen):
        k = len(out)
        if im is not None and goes_under(im):
            x0, y0, x1, y1 = box[where[i]]
            near = set(ranks[(ranks < i) & (box[:, 0] <= x1 + TOUCH) & (box[:, 2] >= x0 - TOUCH)
                             & (box[:, 1] <= y1 + TOUCH) & (box[:, 3] >= y0 - TOUCH)].tolist())
            while k and near and not (out[k - 1] in near and _covers(solid[out[k - 1]], m)):
                k -= 1
            k = k if near else 0
        out.insert(k, i)
    return [items[i] for i in out]


def plain_note(leaves) -> str:
    """Ce qu'il faut dire d'un fichier écrit avec ces objets : une image retouchée à l'écran y est telle quelle ; ''
    s'il n'y en a pas."""
    if not any(isinstance(x, Image) and any(view_of(x)[k] for k in ('lumiere', 'contraste', 'seuil', 'inverser'))
               for x in leaves):
        return ''
    from ..i18n import tr
    return tr('Image écrite telle quelle : luminosité, contraste, seuil et négatif ne servent qu’à l’écran.')


#: les fichiers où une image du dessin est écrite, par leur extension (le .vdz et le VND gardent aussi ses réglages)
PICTURE_FILES = ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.gif', '.pdf', '.ai')


def file_note(doc, path) -> str:
    """`plain_note` du dessin écrit dans `path`, si ce format a ses images."""
    return plain_note(doc.iter_leaves(visible_only=True)) if str(path).lower().endswith(PICTURE_FILES) else ''


def images(doc) -> list:
    """[(objet de premier niveau, image)] du dessin, dans l'ordre ; les deux sont le même objet hors d'un groupe."""
    out = []

    def walk(top, it):
        if isinstance(it, Image):
            out.append((top, it))
        elif isinstance(it, Group):
            for ch in it.children:
                walk(top, ch)
    for L in doc.layers:
        for top in L.items:
            walk(top, top)
    return out


def rank(doc, im) -> int:
    """Le rang de l'image `im` parmi celles du même identifiant (0 d'ordinaire ; un fichier importé deux fois par une
    ancienne version en laisse plusieurs)."""
    same = [x for _top, x in images(doc) if x.id == im.id]
    return next((i for i, x in enumerate(same) if x is im), 0)


def find(doc, who, at: int = 0):
    """(objet de premier niveau, image) de l'image `who`, ou (None, None). Un objet Image est cherché lui-même ; s'il
    n'est plus là (annuler, refaire en posent une copie), celle du même identifiant, de rang `at` (`rank`, pris avant).
    Un identifiant seul : la première qui le porte."""
    found = images(doc)
    if isinstance(who, Image):
        got = next(((top, im) for top, im in found if im is who), None)
        if got is not None:
            return got
        who = who.id
    same = [(top, im) for top, im in found if im.id == who]
    return same[min(at, len(same) - 1)] if same else (None, None)


def renew_ids(doc, other) -> int:
    """Avant d'ajouter le dessin `other` à `doc` : un identifiant neuf à chacune de ses images qui en porte un déjà pris
    (le même fichier importé deux fois) ; celles de `doc` gardent le leur. Rend leur nombre."""
    taken, n = {im.id for _top, im in images(doc)}, 0
    for _top, im in images(other):
        if im.id in taken:
            im.id = new_id()
            n += 1
        taken.add(im.id)
    return n


def lock_of(doc, im):
    """Ce qui tient l'image en place : 'image' (elle, ou son groupe, est gelée), son calque s'il est verrouillé, sinon
    None."""
    top, _im = find(doc, im)
    if top is not None and (top.locked or _im.locked):
        return 'image'
    return next((L for L in doc.layers if L.locked and any(t is top for t in L.items)), None)


def replace(doc, old, new) -> bool:
    """Met l'image `new` à la place de `old` (même rang, même groupe)."""
    def put(items) -> bool:
        for i, it in enumerate(items):
            if it is old:
                items[i] = new
                return True
            if isinstance(it, Group) and put(it.children):
                return True
        return False
    return any(put(L.items) for L in doc.layers)


def fit(src1, dst1, src2=None, dst2=None, scale: bool = True):
    """(transformation, échelle, rotation en degrés) qui amène les points `src` de l'image sur les points `dst` du
    dessin : déplacement seul avec une paire ; rotation et, si `scale`, échelle uniforme avec deux. ValueError si les
    deux points d'un même côté sont confondus."""
    from .geom import Affine
    if src2 is None or dst2 is None:
        return Affine.translation(dst1[0] - src1[0], dst1[1] - src1[1]), 1.0, 0.0
    ls, ld = math.dist(src1, src2), math.dist(dst1, dst2)
    if ls < 1e-9 or ld < 1e-9:
        raise ValueError('points confondus')
    k = ld / ls if scale else 1.0
    turn = math.degrees(math.atan2(dst2[1] - dst1[1], dst2[0] - dst1[0])
                        - math.atan2(src2[1] - src1[1], src2[0] - src1[0]))
    turn = (turn + 180.0) % 360.0 - 180.0
    m = (Affine.translation(*dst1) @ Affine.rotation(turn) @ Affine.scaling(k)
         @ Affine.translation(-src1[0], -src1[1]))
    return m, k, turn
