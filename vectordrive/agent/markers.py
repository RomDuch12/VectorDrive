"""Les marqueurs de l'assistant IA (demande du 17/12 : « possibilité d'ajouter marqueurs dessin pour faciliter la
rédaction d'instruction : on marque un point, une zone ronde ou rectangle, un contour, une sélection, une surface. On
peut alors les nommer pour y faire le focus ») — la logique, sans fenêtre.

- Six natures : un point, une zone ronde (centre, rayon), une zone rectangle (deux coins), un contour (l'objet et
  l'indice du contour), une sélection figée (les identifiants des objets), une surface (une région fermée cliquée :
  le contour qui l'entoure au plus près et les trous de la même forme qu'il contient).
- Chaque marqueur a un nom (M1, M2… proposé, modifiable), une couleur, et se montre ou se cache. Ils sont gardés
  dans le dessin (`doc.extra['ia_marqueurs']`, donc dans son .vdz, comme la conversation de l'onglet) ; ils ne font
  PAS partie du dessin : jamais usinés, exportés ni imprimés, et hors de l'historique (Ctrl+Z ne les touche pas).
- Un objet supprimé rend son marqueur « orphelin » : signalé (liste, contexte du modèle), jamais une erreur.
- Une demande cite un marqueur par `@nom` ; le modèle reçoit alors sa définition géométrique exacte (`context`).
Les textes donnés au modèle sont en anglais, comme les outils."""
from __future__ import annotations

import json
import math
import re

KEY = 'ia_marqueurs'
#: les natures : clé gardée, libellé (passé à tr() par l'interface), nom donné au modèle
KINDS = (('point', 'Point', 'point'), ('rond', 'Zone ronde', 'circle'), ('rectangle', 'Zone rectangle', 'rectangle'),
         ('contour', 'Contour', 'contour'), ('selection', 'Sélection', 'selection'),
         ('surface', 'Surface', 'surface'))
KIND_KEYS = tuple(k for k, _l, _e in KINDS)
ENGLISH = {k: e for k, _l, e in KINDS}
#: les couleurs proposées tour à tour (lisibles sur fond clair ou sombre)
COLORS = ('#e8590c', '#1c7ed6', '#2b8a3e', '#ae3ec9', '#f08c00', '#0b7285', '#c2255c')
#: au plus tant de marqueurs dans un dessin ; de caractères dans un nom ; de points d'un contour donné au modèle ;
#: d'objets décrits pour un marqueur
MAX_MARKERS = 200
MAX_NAME = 40
MAX_POINTS = 400
MAX_OBJECTS = 50
#: précision d'aplatissement des courbes (mm) : des points donnés au modèle et des tests « dedans » ; des aires (plus
#: fine : un cercle de 10 mm à 0,005 mm² près)
FLAT = 0.01
AREA_FLAT = 0.0001
#: marge (mm) autour d'un point ou d'une petite zone quand on y fait le focus
FOCUS_MARGIN = 5.0
#: un nom : pas de @, pas de retour à la ligne, pas d'espace au bout
_BAD = re.compile(r'[@\n\r\t\[\]]')


# --- la liste gardée dans le dessin --------------------------------------------------------------------------
def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _valid(m) -> bool:
    """Un marqueur lisible (un .vdz abîmé ou d'une autre version : l'entrée illisible est ignorée)."""
    if not isinstance(m, dict) or m.get('type') not in KIND_KEYS or not isinstance(m.get('nom'), str) \
            or not m['nom'].strip():
        return False
    k = m['type']
    need = {'point': ('x', 'y'), 'rond': ('cx', 'cy', 'r'), 'rectangle': ('x0', 'y0', 'x1', 'y1'),
            'contour': (), 'selection': (), 'surface': ('x', 'y')}[k]
    if not all(_num(m.get(f)) for f in need):
        return False
    if k in ('contour', 'surface') and not (isinstance(m.get('objet'), str) and isinstance(m.get('contour'), int)):
        return False
    if k == 'surface' and not (isinstance(m.get('trous'), list) and all(isinstance(i, int) for i in m['trous'])):
        return False
    if k == 'selection' and not (isinstance(m.get('objets'), list) and all(isinstance(i, str) for i in m['objets'])):
        return False
    return True


def load(doc) -> list:
    """Les marqueurs du dessin (une liste neuve de dictionnaires ; les entrées illisibles écartées)."""
    extra = getattr(doc, 'extra', None)
    raw = extra.get(KEY) if isinstance(extra, dict) else None
    items = raw.get('items') if isinstance(raw, dict) else None
    out, seen = [], set()
    for m in items if isinstance(items, list) else ():
        if _valid(m) and m['nom'].strip().lower() not in seen:
            seen.add(m['nom'].strip().lower())
            out.append(dict(m))
    return out[:MAX_MARKERS]


def save(doc, markers: list) -> None:
    """Les marqueurs gardés dans le dessin (aucun : la clé retirée)."""
    extra = getattr(doc, 'extra', None)
    if not isinstance(extra, dict):
        return
    if markers:
        extra[KEY] = {'v': 1, 'items': [dict(m) for m in markers[:MAX_MARKERS]]}
    else:
        extra.pop(KEY, None)


def find(markers: list, name: str):
    """Le marqueur de ce nom (sans égard à la casse ; un @ devant est ignoré), sinon None."""
    n = str(name or '').strip().lstrip('@').strip().lower()
    return next((m for m in markers if m['nom'].lower() == n), None)


def next_name(markers: list) -> str:
    """Le premier nom libre : M1, M2…"""
    used = {m['nom'].lower() for m in markers}
    k = 1
    while f'm{k}' in used:
        k += 1
    return f'M{k}'


def clean_name(name, markers: list, current=None):
    """Le nom tel qu'il sera gardé, ou None s'il ne convient pas (vide, @ ou crochets, déjà pris par un autre)."""
    n = ' '.join(str(name or '').split())[:MAX_NAME]
    if not n or _BAD.search(n):
        return None
    other = find(markers, n)
    if other is not None and other is not current:
        return None
    return n


def add(doc, kind: str, geometry: dict, name: str = '', color: str = '') -> dict:
    """Un marqueur ajouté au dessin et rendu. ValueError : nature inconnue, géométrie illisible, trop de marqueurs,
    nom pris."""
    markers = load(doc)
    if len(markers) >= MAX_MARKERS:
        raise ValueError('too many markers')
    n = clean_name(name, markers) if name else next_name(markers)
    if n is None:
        raise ValueError('bad name')
    m = {'nom': n, 'type': kind, 'couleur': color or COLORS[len(markers) % len(COLORS)], 'visible': True}
    m.update(geometry)
    if not _valid(m):
        raise ValueError('bad marker')
    markers.append(m)
    save(doc, markers)
    return m


def change(doc, name: str, **values) -> dict | None:
    """Un marqueur changé (`nom`, `couleur`, `visible`) ; rend le marqueur, None s'il n'existe pas ou si le nouveau
    nom ne convient pas."""
    markers = load(doc)
    m = find(markers, name)
    if m is None:
        return None
    if 'nom' in values:
        n = clean_name(values['nom'], markers, current=m)
        if n is None:
            return None
        m['nom'] = n
    if 'couleur' in values:
        m['couleur'] = str(values['couleur'])
    if 'visible' in values:
        m['visible'] = bool(values['visible'])
    save(doc, markers)
    return m


def remove(doc, name: str) -> bool:
    markers = load(doc)
    m = find(markers, name)
    if m is None:
        return False
    save(doc, [x for x in markers if x is not m])
    return True


# --- les objets du dessin --------------------------------------------------------------------------------------
def index(doc) -> dict:
    """identifiant → (objet, objet de premier niveau qui le porte, calque), à tout niveau des groupes."""
    out = {}
    for L in getattr(doc, 'layers', ()):
        for top in L.items:
            stack = [top]
            while stack:
                it = stack.pop()
                out.setdefault(it.id, (it, top, L))
                stack.extend(getattr(it, 'children', ()) or ())
    return out


def _contours(it) -> list:
    path = getattr(it, 'path', None)
    return list(getattr(path, 'contours', None) or ())


def contour_of(idx: dict, m: dict):
    """Le contour d'un marqueur Contour ou Surface (le contour extérieur), sinon None (objet disparu, contour en
    moins)."""
    got = idx.get(m.get('objet'))
    cs = _contours(got[0]) if got else []
    ci = m.get('contour', -1)
    return cs[ci] if 0 <= ci < len(cs) and cs[ci].segments else None


def holes_of(idx: dict, m: dict) -> list:
    got = idx.get(m.get('objet'))
    cs = _contours(got[0]) if got else []
    return [cs[i] for i in m.get('trous', ()) if 0 <= i < len(cs) and cs[i].segments]


def missing(idx: dict, m: dict) -> list:
    """Les identifiants des objets d'un marqueur qui ne sont plus dans le dessin (vide : rien ne manque) ; un contour
    disparu de son objet compte aussi (« objet#indice »)."""
    k = m['type']
    if k == 'selection':
        return [i for i in m['objets'] if i not in idx]
    if k in ('contour', 'surface'):
        if m['objet'] not in idx:
            return [m['objet']]
        cs = _contours(idx[m['objet']][0])
        gone = [i for i in [m['contour']] + list(m.get('trous', ())) if not (0 <= i < len(cs) and cs[i].segments)]
        return [f"{m['objet']}#{i}" for i in gone]
    return []


def _inside(pt, poly) -> bool:
    """Le point dans le polygone (pair-impair)."""
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-300) + xi:
            inside = not inside
        j = i
    return inside


def _area(c) -> float:
    return abs(c.signed_area(AREA_FLAT))


def _poly_area(pts) -> float:
    """L'aire d'un polygone déjà aplati (pour classer les contours, sans réaplatir finement)."""
    s = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        s += x0 * y1 - x1 * y0
    return abs(s) / 2


def surface_at(doc, x: float, y: float, shown=None):
    """La région fermée sous le point : (forme, indice du contour qui l'entoure au plus près, indices des trous de la
    même forme qu'il contient au premier rang), ou None. `shown(calque)` : les calques à regarder (d'office :
    visibles) ; les objets cachés sont laissés."""
    from ..core.document import Shape
    shown = shown or (lambda L: L.visible)
    best = None
    for L in getattr(doc, 'layers', ()):
        if not shown(L):
            continue
        stack = [it for it in L.items if it.visible]
        while stack:
            it = stack.pop()
            stack.extend(c for c in (getattr(it, 'children', ()) or ()) if c.visible)
            if not isinstance(it, Shape) or not it.path:
                continue
            for ci, c in enumerate(_contours(it)):
                if not c.segments or not c.closed:
                    continue
                b = c.bbox()
                if not (b[0] <= x <= b[2] and b[1] <= y <= b[3]):
                    continue
                pts = c.flatten(FLAT)
                if _inside((x, y), pts):
                    a = _poly_area(pts)
                    if best is None or a < best[2]:
                        best = (it, ci, a)
    if best is None:
        return None
    sh, oi, _a = best
    cs = _contours(sh)
    outer = cs[oi].flatten(FLAT)
    ob = cs[oi].bbox()
    cands = []
    for ci, c in enumerate(cs):
        if ci == oi or not c.segments or not c.closed:
            continue
        b = c.bbox()
        if b[0] < ob[0] - 1e-9 or b[1] < ob[1] - 1e-9 or b[2] > ob[2] + 1e-9 or b[3] > ob[3] + 1e-9:
            continue
        pts = c.flatten(FLAT)
        if pts and _inside(pts[0], outer) and not _inside((x, y), pts):
            cands.append((ci, pts, _poly_area(pts)))
    holes = [ci for ci, pts, a in cands                  # au premier rang : dans aucun autre trou plus grand
             if not any(o != ci and oa > a and _inside(pts[0], opts) for o, opts, oa in cands)]
    return sh, oi, sorted(holes)


# --- ce qu'on dit au modèle ------------------------------------------------------------------------------------
def _r(v: float) -> float:
    return round(float(v), 3)


def _box(bb):
    return [_r(v) for v in bb[:4]] if bb else None


def _thin(points: list, keep: int) -> list:
    if len(points) <= keep:
        return points
    step = (len(points) - 1) / (keep - 1)
    return [points[round(i * step)] for i in range(keep)]


def _kind_of(it) -> str:
    from ..core.document import Group, Image, Shape, Text
    return ('text' if isinstance(it, Text) else 'group' if isinstance(it, Group) else 'image'
            if isinstance(it, Image) else 'shape' if isinstance(it, Shape) else type(it).__name__.lower())


def _object(idx: dict, oid: str) -> dict:
    it, top, L = idx[oid]
    d = {'id': oid, 'type': _kind_of(it), 'layer': L.name, 'bbox': _box(it.bbox())}
    if top is not it:
        d['in_group'] = top.id
    if getattr(it, 'text', None) and _kind_of(it) == 'text':
        d['text'] = it.text
    return d


def _contour_info(c, max_points: int) -> dict:
    pts = c.flatten(FLAT)
    d = {'closed': bool(c.closed), 'segments': len(c.segments), 'length': _r(c.length()), 'bbox': _box(c.bbox()),
         'start': [_r(c.start[0]), _r(c.start[1])]}
    if c.closed:
        sa = c.signed_area(AREA_FLAT)
        d['area'] = _r(abs(sa))
        d['direction'] = 'counter-clockwise' if sa > 0 else 'clockwise'
    d['points'] = [[_r(x), _r(y)] for x, y in _thin(pts, max_points)]
    if len(pts) > max_points:
        d['points_note'] = f'{len(pts)} points thinned to {max_points} (curves flattened at {FLAT} mm)'
    return d


def _touching(doc, idx: dict, box, test=None) -> list:
    """Les objets de premier niveau dont la boîte touche `box` (et, s'il est donné, que `test(objet)` accepte)."""
    out = []
    for L in getattr(doc, 'layers', ()):
        for it in L.items:
            bb = it.bbox()
            if not bb or bb[2] < box[0] or bb[0] > box[2] or bb[3] < box[1] or bb[1] > box[3]:
                continue
            if test is not None and not test(it):
                continue
            d = _object(idx, it.id)
            d['inside'] = bb[0] >= box[0] and bb[1] >= box[1] and bb[2] <= box[2] and bb[3] <= box[3]
            out.append(d)
            if len(out) >= MAX_OBJECTS:
                return out
    return out


def _filled_at(it, x: float, y: float) -> bool:
    """Le point dans la matière d'un objet (pair-impair sur ses contours fermés, groupes compris)."""
    stack = [it]
    while stack:
        c = stack.pop()
        stack.extend(getattr(c, 'children', ()) or ())
        n = 0
        for k in _contours(c):
            if k.segments and k.closed:
                b = k.bbox()
                if b[0] <= x <= b[2] and b[1] <= y <= b[3] and _inside((x, y), k.flatten(FLAT)):
                    n += 1
        if n % 2:
            return True
    return False


def describe(doc, m: dict, idx=None, max_points: int = MAX_POINTS) -> dict:
    """La définition géométrique exacte d'un marqueur, pour le modèle (mm, Y vers le haut)."""
    idx = index(doc) if idx is None else idx
    k = m['type']
    d = {'name': m['nom'], 'type': ENGLISH[k]}
    if not m.get('visible', True):
        d['hidden'] = True
    if k == 'point':
        x, y = m['x'], m['y']
        d.update(x=_r(x), y=_r(y))
        d['objects_under'] = _touching(doc, idx, (x, y, x, y), lambda it: _filled_at(it, x, y))
    elif k == 'rond':
        cx, cy, r = m['cx'], m['cy'], m['r']
        d.update(cx=_r(cx), cy=_r(cy), radius=_r(r), diameter=_r(2 * r), area=_r(math.pi * r * r),
                 bbox=_box((cx - r, cy - r, cx + r, cy + r)))
        d['objects_touching'] = _touching(doc, idx, (cx - r, cy - r, cx + r, cy + r))
    elif k == 'rectangle':
        x0, x1 = sorted((m['x0'], m['x1']))
        y0, y1 = sorted((m['y0'], m['y1']))
        d.update(x0=_r(x0), y0=_r(y0), x1=_r(x1), y1=_r(y1), width=_r(x1 - x0), height=_r(y1 - y0),
                 area=_r((x1 - x0) * (y1 - y0)))
        d['objects_touching'] = _touching(doc, idx, (x0, y0, x1, y1))
    elif k == 'selection':
        ids = [i for i in m['objets'] if i in idx]
        d['objects'] = [_object(idx, i) for i in ids[:MAX_OBJECTS]]
        boxes = [idx[i][0].bbox() for i in ids]
        boxes = [b for b in boxes if b]
        if boxes:
            d['bbox'] = _box((min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                              max(b[3] for b in boxes)))
    else:                                                # contour, surface
        c = contour_of(idx, m)
        if m['objet'] in idx:
            d['object'] = _object(idx, m['objet'])
        d['contour_index'] = m['contour']
        if k == 'surface':
            d['picked_at'] = [_r(m['x']), _r(m['y'])]
        if c is not None:
            info = _contour_info(c, max_points)
            if k == 'contour':
                d['contour'] = info
            else:
                holes = holes_of(idx, m)
                d['outer'] = info
                d['holes'] = [dict(_contour_info(h, max(10, max_points // 4)), index=i)
                              for i, h in zip(m.get('trous', ()), holes)]
                d['area'] = _r(max(0.0, _area(c) - sum(_area(h) for h in holes)))
                d['bbox'] = info['bbox']
    gone = missing(idx, m)
    if gone:
        d['orphan'] = True
        d['missing'] = gone
        d['note'] = 'the object(s) of this marker were deleted or changed: the marker is kept, its geometry is lost'
    return d


def summary(doc, m: dict, idx=None) -> dict:
    """Une ligne de la liste des marqueurs (outil de l'assistant) : nom, nature, boîte, aire, orphelin."""
    full = describe(doc, m, idx, max_points=2)
    out = {'name': full['name'], 'type': full['type']}
    for k in ('hidden', 'orphan'):
        if full.get(k):
            out[k] = True
    box = focus_box(doc, m, idx, margin=0.0)
    if box:
        out['bbox'] = _box(box)
    area = full.get('area', (full.get('contour') or {}).get('area'))
    if area is not None:
        out['area'] = area
    return out


# --- le focus ---------------------------------------------------------------------------------------------------
def focus_box(doc, m: dict, idx=None, margin: float = FOCUS_MARGIN):
    """La boîte (x0, y0, x1, y1) où regarder un marqueur (une marge autour d'un point ou d'une petite zone), ou None
    (orphelin)."""
    idx = index(doc) if idx is None else idx
    k = m['type']
    if k == 'point':
        b = (m['x'], m['y'], m['x'], m['y'])
    elif k == 'rond':
        b = (m['cx'] - m['r'], m['cy'] - m['r'], m['cx'] + m['r'], m['cy'] + m['r'])
    elif k == 'rectangle':
        b = (min(m['x0'], m['x1']), min(m['y0'], m['y1']), max(m['x0'], m['x1']), max(m['y0'], m['y1']))
    elif k == 'selection':
        boxes = [idx[i][0].bbox() for i in m['objets'] if i in idx]
        boxes = [x for x in boxes if x]
        if not boxes:
            return None
        b = (min(x[0] for x in boxes), min(x[1] for x in boxes), max(x[2] for x in boxes), max(x[3] for x in boxes))
    else:
        c = contour_of(idx, m)
        if c is None:
            return None
        b = c.bbox()
    if not margin:
        return tuple(b)
    pad = max(margin, 0.1 * max(b[2] - b[0], b[3] - b[1]))
    return (b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad)


def focus_items(doc, m: dict, idx=None) -> list:
    """Les objets de premier niveau à sélectionner pour un marqueur : ceux qu'il nomme (contour, surface : l'objet
    qui les porte ; sélection : ses objets), ceux sous le point, ceux entièrement dans une zone."""
    idx = index(doc) if idx is None else idx
    k = m['type']
    if k == 'selection':
        tops = [idx[i][1] for i in m['objets'] if i in idx]
    elif k in ('contour', 'surface'):
        tops = [idx[m['objet']][1]] if m['objet'] in idx else []
    else:
        d = describe(doc, m, idx, max_points=2)
        got = d.get('objects_under') or [o for o in d.get('objects_touching', ()) if o.get('inside')]
        tops = [idx[o['id']][1] for o in got if o['id'] in idx]
    out = []
    for it in tops:
        if not any(it is x for x in out):
            out.append(it)
    return out


def focus(canvas, m: dict) -> dict:
    """Le focus sur un marqueur : la vue cadrée dessus, ses objets sélectionnés. Rend ce qui a été fait."""
    doc = canvas.doc
    idx = index(doc)
    box = focus_box(doc, m, idx)
    items = focus_items(doc, m, idx)
    if box:
        canvas.fit(box)
    canvas.select(items)
    return {'name': m['nom'], 'bbox': _box(box), 'selected': len(canvas.selection),
            'orphan': bool(missing(idx, m))}


# --- les marqueurs cités dans une demande ----------------------------------------------------------------------
def cited(text: str, markers: list) -> list:
    """Les marqueurs cités par `@nom` dans le texte (le nom le plus long qui suit le @, sans égard à la casse ; un nom
    à espaces s'écrit tel quel), dans l'ordre de leur première citation."""
    text = str(text or '')
    low = text.lower()
    names = sorted(markers, key=lambda m: -len(m['nom']))
    out = []
    for at in [i for i, ch in enumerate(text) if ch == '@']:
        if at > 0 and (text[at - 1].isalnum() or text[at - 1] == '_'):
            continue                                     # une adresse de courriel, pas un marqueur
        for m in names:
            n = m['nom'].lower()
            end = at + 1 + len(n)
            if low.startswith(n, at + 1) and (end >= len(text) or not (text[end].isalnum() or text[end] == '_')):
                if not any(m is x for x in out):
                    out.append(m)
                break
    return out


def mention_prefix(text: str, pos: int):
    """La citation en cours de frappe juste avant le curseur : (position du @, ce qui suit le @), sinon None."""
    text = str(text or '')
    pos = max(0, min(int(pos), len(text)))
    at = text.rfind('@', 0, pos)
    if at < 0 or '\n' in text[at:pos] or len(text[at + 1:pos]) > MAX_NAME:
        return None
    if at > 0 and (text[at - 1].isalnum() or text[at - 1] == '_'):
        return None
    return at, text[at + 1:pos]


def completions(prefix: str, markers: list) -> list:
    """Les noms qui commencent par `prefix` (sans égard à la casse), dans l'ordre de la liste."""
    p = str(prefix or '').lower()
    return [m['nom'] for m in markers if m['nom'].lower().startswith(p)]


def context(doc, markers: list) -> str:
    """Le bloc joint à une demande pour les marqueurs qu'elle cite (vide : aucun)."""
    if not markers:
        return ''
    idx = index(doc)
    lines = ['<markers>',
             'Markers cited in the request with @name. The user placed them on the drawing to point at things; they '
             'are not part of the drawing (never machined, exported or printed). Millimetres, Y up. '
             'Use marker_focus to show one to the user, markers_list to list them all.']
    for m in markers:
        lines.append(json.dumps(describe(doc, m, idx), ensure_ascii=False, separators=(',', ':')))
    lines.append('</markers>')
    return '\n'.join(lines)
