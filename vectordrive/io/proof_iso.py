"""Vue isométrique du BAT (demande du 20/12 : « ajout possible vue iso (avec info user épaisseur totale, profondeur
gravure) ») : la pièce vue d'en haut et de devant, sa gravure en creux ou en relief, en tracés (aucune image).

Le dessus de la pièce est une région (la matière restée à la cote 0) ; ses bords dont la matière est derrière donnent
des parois verticales visibles, peintes du fond vers l'avant, puis le dessus les recouvre : les faces cachées ne
paraissent pas. L'ombrage dépend du seul sens de la paroi. Les hauteurs sont agrandies si elles ne se verraient pas :
la vue est dite « sans échelle », l'épaisseur et la profondeur saisies sont écrites dessous.

Demande du 22/12 (« vue iso evider autour de la gravure et prendre en compte les coins rayonnés du brut, voire le dessin
du brut (sélectionnable dans le dessin) ; vue iso par gravure ») : en relief d'office, la matière évidée jusqu'au bord du
brut ; le brut a ses coins rayonnés, ou est un contour du dessin (`outlines`, `chosen`), qui n'est alors plus gravé ;
plusieurs groupes : une vue pour chacun (`pieces`, `sheet`).

Demande du 22/12 au soir (« option miroir activée par défaut (stamping) ») : la gravure d'un outil de frappe est à l'envers
de l'empreinte ; la pièce entière (gravure et brut) est retournée de gauche à droite, la page n'en dit rien. La fenêtre
coche « Miroir (frappe) » pour une vue neuve ; des réglages gardés sans 'miroir' restent à l'endroit."""
from __future__ import annotations

import math

from ..core import brut as BR
from ..core import geom
from ..core.geom import Affine, Path
from ..i18n import tr

SENSES = ('relief', 'creux')
COS, SIN = math.cos(math.radians(30)), 0.5
#: laiton, comme le dos de la gravure ; le fond de la gravure, plus foncé ; le bord des contours
BRASS, FLOOR, EDGE = (0.84, 0.70, 0.36), 0.70, (0.36, 0.26, 0.06)
#: hauteurs dessinées, au moins (mm de la page) : épaisseur, profondeur
LEAST_EP, LEAST_PROF = 2.2, 0.7
#: teintes d'une paroi arrondie ; longueur d'un morceau de paroi (mm de la page)
TONES, PIECE = 24, 12.0
TEXT, LEAD = 2.4, 3.7
#: hauteur / largeur du dessus (la même pour toute pièce rectangulaire), l'épaisseur en plus
RATIO = SIN / COS + 0.04
#: plusieurs vues : au plus tant ; entre deux (mm) ; la ligne du nom sous chacune
MOST, GAP, NAME = 12, 5.0, 5.0
#: deux contours de même encombrement, à cela près (mm) : le même bord
SAME = 0.02


def read(info) -> dict:
    """Les réglages de la vue relus sans faute, même décochée : {'on', 'ep', 'prof' (mm), 'sens'}, et s'ils sont donnés
    'rayon' (coins du brut), 'contours' (les bruts choisis dans le dessin : [id, rang, x0, y0, x1, y1]), 'seule' (une
    seule vue pour tout) et 'miroir' (oui ou non ; absent : un BAT d'avant ce réglage) ; {} sans réglage."""
    v = getattr(info, 'iso', None)
    if not isinstance(v, dict):
        return {}

    def num(key):
        try:
            x = float(str(v.get(key) or 0).replace(',', '.'))
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, min(10000.0, x)) if x == x else 0.0
    out = {'on': v.get('on') in (True, 'true', 1), 'ep': num('ep'), 'prof': num('prof'),
           'sens': v.get('sens') if v.get('sens') in SENSES else 'relief'}
    if num('rayon') > 0:
        out['rayon'] = num('rayon')
    refs = []
    for r in v.get('contours') if isinstance(v.get('contours'), (list, tuple)) else ():
        try:
            refs.append([str(r[0]), int(r[1]), *(float(x) for x in r[2:6])])
        except (TypeError, ValueError, IndexError):
            continue
    refs = [r for r in refs if len(r) == 6 and all(math.isfinite(x) for x in r[2:])]
    if refs:
        out['contours'] = refs
    if v.get('seule') in (True, 'true', 1):
        out['seule'] = True
    if 'miroir' in v:
        out['miroir'] = v['miroir'] in (True, 'true', 1)
    return out


def mirror_first(v: dict) -> bool:
    """« Miroir (frappe) » à l'ouverture de la fenêtre, pour les réglages `v` (`read`) : le choix gardé ; sans lui, cochée,
    sauf si le dessin a déjà une vue, peut-être validée par le client."""
    return v['miroir'] if 'miroir' in v else not v.get('on')


def _reversed(items) -> bool:
    """Le dessin est-il déjà en miroir ? Tous ses textes vivants sont à l'envers. Sans texte vivant, rien ne le dit."""
    from ..core.document import Text
    from .proof import _leaves
    ms = [it.matrix for it in _leaves(items) if isinstance(it, Text) and it.text.strip()]
    return bool(ms) and all(m.a * m.d - m.b * m.c < 0 for m in ms)


def _flipped(piece: dict) -> dict:
    """La pièce retournée de gauche à droite sur place, sa gravure et son brut ensemble."""
    x0, _y0, x1, _y1 = geom.bbox_union([p.bbox() for p in piece['stock']])
    m = Affine.mirror_y((x0 + x1) / 2)
    return dict(piece, stock=[p.transformed(m) for p in piece['stock']], paths=[p.transformed(m) for p in piece['paths']],
                miroir=True)


def spec(info) -> dict:
    """La vue à dessiner ({} : décochée, ou épaisseur et profondeur qui ne vont pas : `warnings`)."""
    v = read(info)
    return v if v.get('on') and 0 < v['prof'] < v['ep'] else {}


def warnings(info) -> list:
    """Ce que la fenêtre du BAT dit d'une vue cochée qui ne peut pas être dessinée."""
    v = read(info)
    if not v.get('on'):
        return []
    if v['ep'] <= 0 or v['prof'] <= 0:
        return [tr('Vue iso : renseigner l’épaisseur totale et la profondeur de gravure — rien n’est dessiné sans elles')]
    if v['prof'] >= v['ep']:
        return [tr('Vue iso : la profondeur de gravure doit être plus petite que l’épaisseur totale — rien n’est dessiné')]
    return []


def rounded(corners: list, r: float) -> Path:
    """Le brut aux quatre `corners` (bas-gauche, bas-droit, haut-droit, haut-gauche), ses coins au rayon `r`."""
    c = [(float(p[0]), float(p[1])) for p in corners]
    w, h = math.dist(c[0], c[1]), math.dist(c[0], c[3])
    if w <= 0 or h <= 0 or r <= 0:
        return Path([geom.polyline(c, True)])
    m = Affine((c[1][0] - c[0][0]) / w, (c[1][1] - c[0][1]) / w, (c[3][0] - c[0][0]) / h, (c[3][1] - c[0][1]) / h, *c[0])
    return Path([geom.rect(0, 0, w, h, min(r, w / 2, h / 2))]).transformed(m)


def _box(x0: float, y0: float, x1: float, y1: float, r: float) -> Path:
    return rounded([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], r)


def _holds(big: tuple, small: tuple, gap: float = SAME) -> bool:
    return big[0] <= small[0] + gap and big[1] <= small[1] + gap and big[2] >= small[2] - gap and big[3] >= small[3] - gap


def stocks(plate, bruts: list, back: dict, frame: tuple, r: float = 0.0) -> list:
    """Le contour de la pièce (chemins), quand aucun n'est choisi dans le dessin : les bruts des ensembles, sinon le brut
    du dos centré sur le dessin s'il le contient, sinon la plaque, sinon le dessin (`frame`) et une marge. `r` : le rayon
    des coins ; 0 : celui du dos ou de la plaque."""
    if bruts and (not plate or _holds(geom.bbox_union([BR.bbox(b) for _it, b in bruts]), frame)):
        return [rounded(b['corners'], r) for _it, b in bruts]
    x0, y0, x1, y1 = frame
    w, h = x1 - x0, y1 - y0
    if back and back['w'] >= w - SAME and back['h'] >= h - SAME:
        W, H, r = back['w'], back['h'], r or back.get('rayon', 0.0)
    elif plate:
        return [_box(plate.x, plate.y, plate.x + plate.width, plate.y + plate.height, r or plate.corner_radius)]
    else:
        W = H = 0.12 * max(w, h)
        W, H = w + W, h + H
    return [_box((x0 + x1 - W) / 2, (y0 + y1 - H) / 2, (x0 + x1 + W) / 2, (y0 + y1 + H) / 2, r)]


# --- le brut choisi dans le dessin (22/12) ----------------------------------------------------------------------------
def outlines(doc) -> list:
    """Les contours fermés visibles du dessin, du plus grand au plus petit : [([id, rang, x0, y0, x1, y1], contour)]. Un
    bord tracé deux fois n'y est qu'une fois."""
    from .proof import _leaves
    out, seen = [], set()
    for L in doc.layers:
        for it in _leaves(L.items) if L.visible else ():
            p = getattr(it, 'path', None)
            for n, c in enumerate(p.contours if p else ()):
                b = c.bbox() if c.closed else None
                key = tuple(round(v, 2) for v in b) if b else None
                if not b or b[2] - b[0] <= SAME or b[3] - b[1] <= SAME or key in seen:
                    continue
                seen.add(key)
                out.append(([it.id, n, *(round(v, 4) for v in b)], c))
    out.sort(key=lambda e: -(e[0][4] - e[0][2]) * (e[0][5] - e[0][3]))
    return out


def around(doc, most: int) -> list:
    """Les `most` plus grands contours du dessin qui en entourent un autre : ceux qui peuvent être un brut."""
    every, out = [ref for ref, _c in outlines(doc)], []
    for k, r in enumerate(every):
        if any(_holds(r[2:], q[2:], -SAME) for q in every[k + 1:]):
            out.append(r)
            if len(out) >= most:
                break
    return out


def same_box(a, b) -> bool:
    return all(abs(p - q) <= SAME for p, q in zip(a, b))


def chosen(doc, refs: list) -> tuple:
    """(les contours du dessin choisis comme bruts, combien n'y sont plus) : retrouvés par leur objet et leur rang, sinon
    par leur place (un format qui ne garde pas les identifiants)."""
    if not refs:
        return [], 0
    got, lost, every = [], 0, None
    for r in refs:
        it = doc.find(r[0])
        cs = getattr(getattr(it, 'path', None), 'contours', None) or []
        c = cs[r[1]] if 0 <= r[1] < len(cs) and cs[r[1]].closed and getattr(it, 'visible', True) else None
        b = c.bbox() if c is not None else None
        if not b or not (abs((b[2] - b[0]) - (r[4] - r[2])) <= SAME and abs((b[3] - b[1]) - (r[5] - r[3])) <= SAME):
            every = outlines(doc) if every is None else every
            c = next((e for ref, e in every if same_box(ref[2:], r[2:])), None)
        if c is None:
            lost += 1
        else:
            got.append(c)
    return got, lost


def pieces(doc, info, items, plate, bruts: list, back: dict) -> tuple:
    """(les pièces à montrer, ce que la fenêtre doit dire) ; une pièce : {'nom', 'stock', 'paths'}, et 'miroir' si elle est
    retournée (une gravure déjà en miroir dans le dessin ne l'est pas une seconde fois). Une par groupe (ou
    objet à brut) de premier niveau quand il y en a plusieurs ; un objet seul va avec le groupe qui le contient, sinon le
    plus proche. Des groupes dans le même contour choisi : une même pièce."""
    from ..core.document import Group, Image
    from .proof import _leaves, engravings
    v = read(info)
    marks, lost = chosen(doc, v.get('contours') or [])
    edges = [c.bbox() for c in marks]
    notes = [tr('Vue iso : {0} contour(s) de brut choisi(s) ne sont plus dans le dessin').format(lost)] if lost else []

    def paths(it) -> list:
        out = []
        for leaf in _leaves([it]):
            p = None if isinstance(leaf, Image) else getattr(leaf, 'path', None) or getattr(leaf, 'outline', None)
            cs = [c for c in p.contours if not (c.closed and any(same_box(c.bbox(), b) for b in edges))] if p else []
            if cs:
                out.append(Path(cs))
        return out
    eng = [(it, ps) for it in engravings(doc, info, items) if (ps := paths(it))]
    size = {id(it): geom.bbox_union([p.bbox() for p in ps]) for it, ps in eng}
    heads = [it for it, _ps in eng if isinstance(it, Group) or BR.of(it) is not None]
    if v.get('seule') or len(heads) < 2:
        units = [{'n': [1], 'its': [it for it, _ps in eng], 'paths': [p for _it, ps in eng for p in ps]}]
    else:
        units = [{'n': [k + 1], 'its': [it], 'paths': []} for k, it in enumerate(heads)]
        of = {id(it): u for it, u in zip(heads, units)}
        out = 0
        for it, ps in eng:
            u = of.get(id(it))
            if u is None:                                # un objet seul : avec son groupe
                b = size[id(it)]
                if sum(_holds(b, size[id(h)]) for h in heads) > 1:       # un cadre autour de plusieurs gravures
                    out += 1
                    continue
                u = min(units, key=lambda u: _apart(size[id(u['its'][0])], b))
                u['its'].append(it)
            u['paths'] += ps
        if out:
            notes.append(tr('Vue iso : {0} contour(s) autour de plusieurs gravures, pas dessinés (à choisir comme brut ?)')
                         .format(out))
    units = [u for u in units if u['paths']]
    if len(units) == 1:
        u = units[0]
        u['stock'] = [Path([c]) for c in marks]
    else:
        inside: dict = {}
        for u in units:                                  # le plus petit contour choisi qui la contient
            b = geom.bbox_union([p.bbox() for p in u['paths']])
            c = min((c for c in marks if _holds(c.bbox(), b)), key=lambda c: _area(c.bbox()), default=None)
            u['stock'] = [Path([c])] if c is not None else []
            if c is not None and id(c) in inside:        # deux gravures dans le même brut : une seule pièce
                first = inside[id(c)]
                first['n'] += u['n']
                first['its'] += u['its']
                first['paths'] += u['paths']
                u['paths'] = []
            elif c is not None:
                inside[id(c)] = u
        units = [u for u in units if u['paths']]
        used = {id(c) for c in marks if id(c) in inside}
        if len(used) < len(marks):
            notes.append(tr('Vue iso : {0} contour(s) de brut choisi(s) n’entourent aucune gravure').format(
                len(marks) - len(used)))
    out, already = [], []
    for u in units:
        if not u['stock']:
            b = geom.bbox_union([p.bbox() for p in u['paths']])
            own = list(BR.walk(u['its'])) if len(units) > 1 else bruts
            u['stock'] = stocks(plate if len(units) == 1 else None, own, back, b, v.get('rayon', 0.0))
            edge = [p.bbox() for p in u['stock']]        # le bord du brut dessiné aussi : ce n'est pas la gravure
            left = [Path(cs) for p in u['paths'] if (cs := [
                c for c in p.contours if not (c.closed and any(same_box(c.bbox(), e) for e in edge))])]
            u['paths'] = left or u['paths']
        piece = {'nom': tr('Gravure {0}').format(' + '.join(str(n) for n in u['n'])), 'stock': u['stock'],
                 'paths': u['paths']}
        if v.get('miroir') and _reversed(u['its']):
            already.append(piece['nom'])
        elif v.get('miroir'):
            piece = _flipped(piece)
        out.append(piece)
    if already:
        notes.append(tr('Vue iso : déjà en miroir dans le dessin, pas retournée une seconde fois') + (
            f" ({', '.join(already)})" if len(units) > 1 else ''))
    if len(out) > MOST:
        notes.append(tr('Vue iso : {0} gravures, les {1} premières sont montrées').format(len(out), MOST))
    return out[:MOST], notes


def _area(b: tuple) -> float:
    return (b[2] - b[0]) * (b[3] - b[1])


def _apart(a: tuple, b: tuple) -> tuple:
    """L'écart de deux boîtes, puis celui de leurs centres."""
    dx, dy = max(a[0] - b[2], b[0] - a[2], 0.0), max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy), math.hypot(a[0] + a[2] - b[0] - b[2], a[1] + a[3] - b[1] - b[3])


def notes(doc, info, items=None) -> list:
    """Tout ce que la fenêtre du BAT dit de la vue : `warnings`, ou ce qui manque dans le dessin (`pieces`)."""
    if not spec(info):
        return warnings(info)
    from . import proof
    return proof._geometry(doc, info, items)['iso_notes']


def _rings(g) -> list:
    """Les anneaux de la région, sa matière toujours à gauche."""
    from shapely.geometry.polygon import orient
    out = []
    for p in getattr(g, 'geoms', [g]):
        if p.geom_type == 'Polygon' and not p.is_empty:
            q = orient(p, 1.0)
            out += [_clean(r.coords) for r in (q.exterior, *q.interiors)]
    return out


def _clean(pts) -> list:
    """Un anneau sans ses points confondus : un bord de longueur nulle n'a pas de direction (fausse arête)."""
    out = [pts[0]]
    for p in pts[1:]:
        if math.dist(p, out[-1]) > 1e-4:
            out.append(p)
    if len(out) > 3 and out[-1] != out[0] and math.dist(out[-1], out[0]) <= 1e-4:
        out[-1] = out[0]
    return out if len(out) > 3 and out[-1] == out[0] else list(pts)


def _tone(k: float, grey: bool) -> tuple:
    c = tuple(max(0.0, min(1.0, v * k)) for v in BRASS)
    if grey:
        return (round(0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2], 4),) * 3
    return c


def _walls(rings: list, top: float, low: float, grey: bool) -> list:
    """[(profondeur, primitive)] : les parois visibles des anneaux (points de la page, à la cote 0), de `top` à `low`."""
    from .proof import Prim
    out = []
    for pts in rings:
        run, tone, length = [], None, 0.0

        def flush():
            nonlocal run, length
            if len(run) > 1:
                poly = [(u, v + top) for u, v in run] + [(u, v + low) for u, v in reversed(run)]
                mid = sum(v for _u, v in run) / len(run)
                out.append((mid, Prim(Path([geom.polyline(poly, True)]), _tone(tone / 100, grey), 0.04, True)))
            run, length = [], 0.0
        for a, b in zip(pts, pts[1:]):
            du, dv = b[0] - a[0], b[1] - a[1]
            if du <= 1e-9:                               # la matière est devant : paroi cachée
                flush()
                continue
            # la direction (du, dv) de la page rendue au plan ; normale sortante (à droite du bord)
            dx, dy = du / COS + dv / SIN, dv / SIN - du / COS
            n = math.hypot(dx, dy) or 1.0
            t = round(100 * (0.66 + 0.13 * round((dy / n + dx / n) / math.sqrt(2) * TONES) / TONES))
            if run and (t != tone or length > PIECE):
                flush()
            if not run:
                run, tone = [a], t
            run.append(b)
            length += math.hypot(du, dv)
        flush()
    return out


def sheet(view: dict, area: tuple, cols: int, parts: list, fmt, grey: bool = False) -> list:
    """Les vues des pièces `parts` (`pieces`) dans `area`, `cols` par rangée, le nom de chacune dessous, les cotes une fois
    pour toutes ; une seule pièce : sa vue, comme avant."""
    if len(parts) == 1:
        return prims(view, area, parts[0]['stock'], parts[0]['paths'], fmt, grey)
    from .proof import FONT, _label
    from .proof_cells import one_line
    ax0, ay0, ax1, ay1 = area
    rows = math.ceil(len(parts) / max(1, cols))
    w = (ax1 - ax0 - GAP * (cols - 1)) / max(1, cols)
    h = (ay1 - ay0) / max(1, rows)
    out, low = [], ay1
    for k, p in enumerate(parts):
        x, y = ax0 + (k % cols) * (w + GAP), ay1 - (k // cols + 1) * h + NAME
        more = len(parts) % cols if k // cols == rows - 1 else 0
        x += (cols - more) * (w + GAP) / 2 if more else 0.0      # la dernière rangée, au milieu
        got = prims(view, (x, y, x + w, y + h - NAME), p['stock'], p['paths'], fmt, grey, legend=False)
        if not got:
            continue
        out += got
        foot = min(q.path.bbox()[1] for q in got if q.path.contours) - 3.4
        s, size = one_line(p['nom'], TEXT, w, FONT)
        out.append(_label(s, size, x + w / 2, foot, 'center', color=(0.25, 0.25, 0.25)))
        low = min(low, foot)
    return out + _legend(view, (ax0 + ax1) / 2, low - LEAD - 1.0, ax1 - ax0, fmt)


def _legend(view: dict, x: float, y: float, width: float, fmt) -> list:
    """« Sans échelle », l'épaisseur totale et la profondeur, l'une sous l'autre, centrées en `x`."""
    from .proof import FONT, _label
    from .proof_cells import one_line
    grave = tr('Gravure en creux : {0} mm') if view['sens'] == 'creux' else tr('Gravure en relief : {0} mm')
    out = []
    for s in (tr('Vue isométrique, sans échelle'), tr('Épaisseur totale : {0} mm').format(fmt(view['ep'])),
              grave.format(fmt(view['prof']))):
        s, size = one_line(s, TEXT, width, FONT)
        out.append(_label(s, size, x, y, 'center', color=(0.25, 0.25, 0.25)))
        y -= LEAD
    return out


def prims(view: dict, area: tuple, stock: list, paths: list, fmt, grey: bool = False, legend: bool = True) -> list:
    """Les primitives de la vue dans `area` (mm de la page) et ses légendes dessous. `stock` : les contours de la pièce ;
    `paths` : les chemins du dessin ; contours ouverts : des traits sur le dessus."""
    from shapely.affinity import affine_transform
    from shapely.ops import unary_union
    from ..cam.strategies import region
    from .proof import Prim
    ax0, ay0, ax1, ay1 = area
    box = geom.bbox_union([p.bbox() for p in stock])
    span = (box[2] - box[0]) + (box[3] - box[1])
    if not span or ax1 <= ax0 or ay1 <= ay0:
        return []
    k = min((ax1 - ax0) / (span * COS), (ay1 - ay0 - LEAST_EP) / (span * SIN))
    if view['ep'] * k > LEAST_EP:                        # l'épaisseur vraie se voit : elle compte dans la hauteur
        k = min(k, (ay1 - ay0) / (span * SIN + view['ep']))
    if k <= 0:
        return []
    ep = max(view['ep'] * k, LEAST_EP)
    prof = min(max(view['prof'] * k, LEAST_PROF), ep * 0.8)
    tol = 0.02 / k
    whole = unary_union([region([p], tol) for p in stock])
    drawn = region([p for p in paths if any(c.closed for c in p.contours)], tol).intersection(whole)
    material = whole.difference(drawn) if view['sens'] == 'creux' else drawn
    u0 = (box[0] - box[3]) * COS * k                     # le coin de gauche, le bas de la pièce
    v0 = (box[0] + box[1]) * SIN * k - ep
    W, H = span * COS * k, span * SIN * k + ep
    ox, oy = (ax0 + ax1) / 2 - W / 2 - u0, (ay0 + ay1) / 2 - H / 2 - v0
    uv = (k * COS, -k * COS, k * SIN, k * SIN, ox, oy)   # le plan du dessin → la page
    out = []
    solids = [g for g in getattr(whole, 'geoms', [whole]) if g.geom_type == 'Polygon' and not g.is_empty]
    edge = tuple([0.25] * 3) if grey else EDGE
    for solid in sorted(solids, key=lambda g: -(g.centroid.x + g.centroid.y)):      # du fond vers l'avant
        base = _rings(affine_transform(solid, uv))
        mine = material.intersection(solid) if len(solids) > 1 else material
        tops = _rings(affine_transform(mine, uv)) if not mine.is_empty else []
        floor = Path([geom.polyline([(u, v - prof) for u, v in r[:-1]], True) for r in base])
        out.append(Prim(floor, _tone(FLOOR if view['sens'] == 'creux' else 0.9, grey), 0, True))
        out += [p for _v, p in sorted(_walls(tops, 0.0, -prof, grey), key=lambda e: -e[0])]
        if tops:
            face = Path([geom.polyline(r[:-1], True) for r in tops])
            out.append(Prim(face, _tone(1.0, grey), 0, True))
            out.append(Prim(face, edge, 0.06))
        out += [p for _v, p in sorted(_walls(base, -prof, -ep, grey), key=lambda e: -e[0])]
        for r in base:                                   # les arêtes du bas et des côtés
            low = [(u, v - ep) for u, v in r]
            seen = [geom.polyline([a, b]) for a, b in zip(low, low[1:]) if b[0] - a[0] > 1e-9]
            ends = [geom.polyline([(u, v - (0 if view['sens'] == 'creux' else prof)), (u, v - ep)])
                    for (u, v), p, n in zip(r[:-1], [r[-2], *r[:-2]], r[1:]) if _corner(p, (u, v), n)]
            if seen or ends:
                out.append(Prim(Path(seen + ends), edge, 0.12))
    lines = [c for p in paths for c in p.contours if not c.closed]
    if lines:
        m = Affine(uv[0], uv[2], uv[1], uv[3], ox, oy - (prof if view['sens'] == 'relief' else 0.0))
        out.append(Prim(Path([c.transformed(m) for c in lines]), edge, 0.15))
    return out + (_legend(view, (ax0 + ax1) / 2, (ay0 + ay1) / 2 - H / 2 - 5.0, ax1 - ax0 + 8.0, fmt) if legend else [])


def _corner(p, q, n) -> bool:
    """Une arête verticale visible en `q` : le bord y tourne franchement, et l'une au moins de ses deux faces se voit."""
    a, b = (q[0] - p[0], q[1] - p[1]), (n[0] - q[0], n[1] - q[1])
    if a[0] <= 1e-9 and b[0] <= 1e-9:
        return False
    la, lb = math.hypot(*a), math.hypot(*b)
    return la > 0 and lb > 0 and (a[0] * b[0] + a[1] * b[1]) / (la * lb) < 0.9
