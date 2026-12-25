"""SVG : lecture et écriture, courbes conservées.

Trois pièges classiques (déjà rencontrés dans TauDrive) :

* l'axe Y du SVG descend, celui du dessin monte : on retourne ;
* l'unité vient du couple `width`/`height` + `viewBox` ; sans unité
  physique, l'unité utilisateur est le pixel CSS (1/96 de pouce) ;
* l'arc elliptique `A` est donné par ses extrémités : on retrouve le centre
  et on le rend en coniques exactes.
"""
from __future__ import annotations

import math
import pathlib
import re
import xml.etree.ElementTree as ET

from ..core import memory
from ..core.document import Document, Group, Layer, Shape, Text
from ..core.geom import (Affine, Conic, Contour, Cubic, Line, Path, PathBuilder,
                         arc_conics, dist)
from . import flux_native

SVG_NS = '{http://www.w3.org/2000/svg}'
XLINK = '{http://www.w3.org/1999/xlink}href'
UNIT_MM = {'mm': 1.0, 'cm': 10.0, 'in': 25.4, 'pt': 25.4 / 72, 'pc': 25.4 / 6,
           'px': 25.4 / 96, '': 25.4 / 96, 'm': 1000.0, 'q': 0.25}

_NUM = re.compile(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')


#: caractères interdits dans un XML : un seul, dans un nom de calque, et le fichier ne s'ouvre plus nulle part
_NOT_XML = re.compile('[^\\t\\n\\r\\x20-\\ud7ff\\ue000-\\ufffd\\U00010000-\\U0010ffff]')


class SvgError(ValueError):
    pass


def _length_mm(text: str | None, default: float | None = None) -> float | None:
    if not text:
        return default
    m = re.fullmatch(r'\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)\s*', text)
    if not m:
        return default
    unit = m.group(2).lower()
    if unit == '%':
        return default
    return float(m.group(1)) * UNIT_MM.get(unit, 25.4 / 96)


def _user(text: str | None, whole: float | None = None) -> float | None:
    """Une longueur en unités utilisateur : « 10 », « 10px », « 5mm » (l'unité utilisateur est le pixel CSS, comptée
    ainsi même sous un `viewBox`), « 20% » de `whole` ; None : absente ou illisible."""
    if not text:
        return None
    try:
        return float(text) if text[-1:].isdigit() else _measure(text, whole)     # (le cas courant)
    except ValueError:
        return _measure(text, whole)


def _measure(text: str, whole: float | None) -> float | None:
    m = _NUM.search(text)
    if m is None:
        return None
    unit = re.match(r'\s*([a-zA-Z]+|%)?', text[m.end():]).group(1) or ''
    if unit == '%' and whole is not None:
        return float(m.group()) * whole / 100.0
    k = UNIT_MM.get(unit.lower())
    return float(m.group()) if not unit or k is None else float(m.group()) * (k / UNIT_MM['px'])


def _fit_box(vb: list, w: float, h: float, keep: str | None) -> Affine:
    """Le `viewBox` `vb` posé dans un cadre w × h : même échelle dans les deux sens, centré, sauf autre
    `preserveAspectRatio` (`keep`)."""
    sx, sy = w / vb[2], h / vb[3]
    keep = (keep or '').replace('defer', ' ').split() or ['xMidYMid']
    dx = dy = 0.0
    if keep[0] != 'none' and abs(sx - sy) > 1e-4 * max(sx, sy):   # (cadre arrondi : telles quelles)
        s = max(sx, sy) if 'slice' in keep else min(sx, sy)
        at = {'Min': 0.0, 'Max': 1.0}
        dx = (w - vb[2] * s) * at.get(keep[0][1:4], 0.5)
        dy = (h - vb[3] * s) * at.get(keep[0][5:8], 0.5)
        sx = sy = s
    t = Affine.scaling(sx, sy) @ Affine.translation(-vb[0], -vb[1])
    return Affine.translation(dx, dy) @ t if dx or dy else t


def _view_box(el) -> list | None:
    vb = [float(x) for x in _NUM.findall(el.get('viewBox') or '')]
    return vb if len(vb) == 4 and vb[2] > 0 and vb[3] > 0 else None


_CSS_ONE = re.compile(r'(\*|[A-Za-z][\w-]*)?((?:[.#][\w-]+)*)')


def _apply_css(root) -> bool:
    """Les règles des feuilles `<style>` (Illustrator : `.cls-1{fill:#f00}`, un calque masqué par `display:none`)
    portées dans l'attribut `style` des éléments qu'elles visent, avant ce qu'il dit déjà. Sélecteurs simples :
    balise, classes, identifiant ; les autres (descendants, états) sont laissés : vrai s'il y en a."""
    rules, passed = [], False
    for sheet in root.iter(SVG_NS + 'style'):
        text = re.sub(r'/\*.*?\*/|<!--|-->', ' ', ''.join(sheet.itertext()), flags=re.S)
        for names, body in re.findall(r'([^{}@;]+)\{([^{}]*)\}', re.sub(r'@[^{};]+;', ' ', text)):
            for one in names.split(','):
                m = _CSS_ONE.fullmatch(one.strip())
                if m is None or not one.strip():
                    passed |= m is None
                    continue
                parts = re.findall(r'[.#][\w-]+', m.group(2))
                cls, own = {p[1:] for p in parts if p[0] == '.'}, [p[1:] for p in parts if p[0] == '#']
                tag = m.group(1) if m.group(1) != '*' else None
                rules.append(((len(own), len(cls), bool(tag)), tag, cls, own, body.replace('!important', '')))
    if not rules:
        return passed
    rules.sort(key=lambda r: r[0])                       # la plus précise l'emporte ; à égalité, la dernière
    by: dict = {}                                        # rangées par ce qui les désigne : des centaines de classes
    for k, (_w, t, cls, own, _b) in enumerate(rules):
        by.setdefault('#' + own[0] if own else '.' + min(cls) if cls else t or '*', []).append(k)
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag, cls = el.tag.replace(SVG_NS, ''), set((el.get('class') or '').split())
        keys = {'*', tag, '#' + (el.get('id') or ''), *('.' + c for c in cls)}
        got = []
        for k in sorted(k for key in keys if key in by for k in by[key]):
            _w, t, c, own, body = rules[k]
            if (t is None or t == tag) and c <= cls and all(i == el.get('id') for i in own):
                got.append(body)
        if got:
            el.set('style', ';'.join(got + [el.get('style') or '']))
    return passed


def parse_transform(text: str | None) -> Affine:
    m = Affine()
    if not text:
        return m
    for name, args in re.findall(r'(\w+)\s*\(([^)]*)\)', text):
        v = [float(x) for x in _NUM.findall(args)]
        if not v:
            continue
        if name == 'matrix' and len(v) == 6:
            t = Affine(*v)
        elif name in ('translateX', 'translateY'):       # (style CSS)
            t = Affine.translation(*((v[0], 0.0) if name[-1] == 'X' else (0.0, v[0])))
        elif name in ('scaleX', 'scaleY'):
            t = Affine.scaling(*((v[0], 1.0) if name[-1] == 'X' else (1.0, v[0])))
        elif name == 'translate':
            t = Affine.translation(v[0], v[1] if len(v) > 1 else 0.0)
        elif name == 'scale':
            t = Affine.scaling(v[0], v[1] if len(v) > 1 else v[0])
        elif name == 'rotate':
            t = Affine.rotation(v[0], (v[1], v[2]) if len(v) > 2 else (0.0, 0.0))
        elif name == 'skewX':
            t = Affine(1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == 'skewY':
            t = Affine(1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            continue
        m = m @ t
    return m


def _tokens(d: str):
    i, n = 0, len(d)
    while i < n:
        c = d[i]
        if c.isalpha() and c not in 'eE':
            yield c
            i += 1
        elif c in ' ,\t\r\n':
            i += 1
        else:
            m = _NUM.match(d, i)
            if not m:
                raise SvgError(f'chemin illisible près de « {d[i:i + 20]} »')
            yield float(m.group())
            i = m.end()


def _arc_flags(d: str):
    """Les drapeaux d'arc peuvent être collés (« a5 5 0 011 1 »). On
    re-découpe le texte des commandes A/a pour isoler chaque drapeau."""
    def fix(m):
        cmd, body = m.group(1), m.group(2)
        nums = []
        i = 0
        k = 0
        while i < len(body):
            if body[i] in ' ,\t\r\n':
                i += 1
                continue
            if k % 7 in (3, 4) and body[i] in '01':
                nums.append(body[i])
                i += 1
            else:
                mm = _NUM.match(body, i)
                if not mm:
                    break
                nums.append(mm.group())
                i = mm.end()
            k += 1
        return cmd + ' ' + ' '.join(nums) + ' '
    return re.sub(r'([Aa])([^A-Za-df-z]*)', fix, d)


#: nombres que prend chaque commande de chemin
_ARITY = {'M': 2, 'L': 2, 'H': 1, 'V': 1, 'C': 6, 'S': 4, 'Q': 4, 'T': 2, 'A': 7, 'Z': 0}


def _sound_part(d: str) -> str:
    """Le début d'un chemin abîmé, jusqu'à sa première erreur : ce qu'en dessinent les navigateurs (norme SVG)."""
    out = []
    for cmd, body in re.findall(r'([A-DF-Za-df-z])([^A-DF-Za-df-z]*)', _arc_flags(d)):
        n = _ARITY.get(cmd.upper())
        if n is None or not out and cmd not in 'Mm':
            break
        nums, at = [], 0
        while at < len(body):
            if body[at] in ' ,\t\r\n':
                at += 1
                continue
            got = _NUM.match(body, at)
            if got is None:
                break
            nums.append(got.group())
            at = got.end()
        whole = len(nums) // n * n if n else 0
        if n and not whole:
            break
        out.append(cmd + ' '.join(nums[:whole]))
        if at < len(body) or whole != len(nums):
            break
    return ' '.join(out)


def parse_path(d: str, m: Affine) -> Path:
    got = flux_native.svg_path(d, m)
    if got is not None:
        return got
    b = PathBuilder(m)
    toks = list(_tokens(_arc_flags(d)))
    i = 0
    cmd = None
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    last_c2 = None          # dernier contrôle cubique (S)
    last_q = None           # dernier contrôle quadratique (T)

    def nums(k):
        nonlocal i
        v = toks[i:i + k]
        if len(v) < k or any(isinstance(x, str) for x in v):
            raise SvgError('arguments manquants dans un chemin')
        i += k
        return v

    while i < len(toks):
        if isinstance(toks[i], str):
            cmd = toks[i]
            i += 1
            if cmd in 'Zz':
                b.close()
                cur = start
                last_c2 = last_q = None
                continue
        if cmd is None:
            raise SvgError('chemin sans commande initiale')
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = cur if rel else (0.0, 0.0)
        if c == 'M':
            x, y = nums(2)
            cur = start = (ox + x, oy + y)
            b.move_to(cur)
            cmd = 'l' if rel else 'L'       # suite implicite = lineto
            last_c2 = last_q = None
        elif c == 'L':
            x, y = nums(2)
            cur = (ox + x, oy + y)
            b.line_to(cur)
            last_c2 = last_q = None
        elif c == 'H':
            (x,) = nums(1)
            cur = ((cur[0] if rel else 0.0) + x, cur[1])
            b.line_to(cur)
            last_c2 = last_q = None
        elif c == 'V':
            (y,) = nums(1)
            cur = (cur[0], (cur[1] if rel else 0.0) + y)
            b.line_to(cur)
            last_c2 = last_q = None
        elif c == 'C':
            x1, y1, x2, y2, x, y = nums(6)
            c1, c2, p = (ox + x1, oy + y1), (ox + x2, oy + y2), (ox + x, oy + y)
            b.cubic_to(c1, c2, p)
            cur, last_c2, last_q = p, c2, None
        elif c == 'S':
            x2, y2, x, y = nums(4)
            c1 = (2 * cur[0] - last_c2[0], 2 * cur[1] - last_c2[1]) if last_c2 else cur
            c2, p = (ox + x2, oy + y2), (ox + x, oy + y)
            b.cubic_to(c1, c2, p)
            cur, last_c2, last_q = p, c2, None
        elif c == 'Q':
            x1, y1, x, y = nums(4)
            q, p = (ox + x1, oy + y1), (ox + x, oy + y)
            b.quad_to(q, p)
            cur, last_q, last_c2 = p, q, None
        elif c == 'T':
            x, y = nums(2)
            q = (2 * cur[0] - last_q[0], 2 * cur[1] - last_q[1]) if last_q else cur
            p = (ox + x, oy + y)
            b.quad_to(q, p)
            cur, last_q, last_c2 = p, q, None
        elif c == 'A':
            rx, ry, phi, large, sweep, x, y = nums(7)
            p = (ox + x, oy + y)
            for seg in _svg_arc(cur, p, abs(rx), abs(ry), phi, bool(large), bool(sweep)):
                b.add_segment(seg.transformed(m))
            b._pos = p                       # le builder suit la position
            cur, last_c2, last_q = p, None, None
        else:
            raise SvgError(f'commande de chemin inconnue {cmd!r}')
    return b.path()


def _svg_arc(p0, p1, rx, ry, phi_deg, large, sweep):
    """Arc SVG (paramétrage par extrémités, repère Y vers le bas) →
    coniques, dans le repère utilisateur SVG."""
    if dist(p0, p1) < 1e-12:
        return []
    if rx < 1e-12 or ry < 1e-12:
        return [Line(p0, p1)]
    phi = math.radians(phi_deg)
    co, si = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1 = co * dx + si * dy
    y1 = -si * dx + co * dy
    lam = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cx1 = coef * rx * y1 / ry
    cy1 = -coef * ry * x1 / rx
    cx = co * cx1 - si * cy1 + (p0[0] + p1[0]) / 2
    cy = si * cx1 + co * cy1 + (p0[1] + p1[1]) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a
    t1 = ang(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dt = ang((x1 - cx1) / rx, (y1 - cy1) / ry, (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    segs = arc_conics((cx, cy), rx, ry, math.degrees(t1), math.degrees(dt), phi_deg)
    if segs:
        f, l = segs[0], segs[-1]
        segs[0] = Conic(p0, f.p1, f.p2, f.w)
        l = segs[-1]
        segs[-1] = Conic(l.p0, l.p1, p1, l.w)
    return segs


def _points(text: str) -> list[tuple[float, float]]:
    v = [float(x) for x in _NUM.findall(text or '')]
    return list(zip(v[0::2], v[1::2]))


def _style(el) -> dict:
    st = {}
    for part in (el.get('style') or '').split(';'):
        if ':' in part:
            k, v = part.split(':', 1)
            st[k.strip()] = v.strip()
    for k in ('display', 'visibility', 'stroke', 'fill'):
        if el.get(k) is not None:
            st.setdefault(k, el.get(k))
    return st


def _whole(port, k: str) -> float | None:
    """Ce dont un pourcentage de l'attribut `k` est la part, dans le cadre `port` (largeur, hauteur) ou None."""
    if port is None:
        return None
    if k == 'r':
        return math.hypot(*port) / math.sqrt(2.0)
    return port[0] if k in ('x', 'cx', 'rx', 'x1', 'x2', 'width') else port[1]


def _shape_path(tag: str, el, m: Affine, port=None) -> Path | None:
    def f(k, d=0.0):
        text = el.get(k)
        v = _user(text, _whole(port, k) if text and '%' in text else None)
        return d if v is None else v
    if tag == 'path':
        d = el.get('d')
        return parse_path(d, m) if d else None
    if tag == 'rect':
        x, y, w, h = f('x'), f('y'), f('width'), f('height')
        if w <= 0 or h <= 0:
            return None
        rx = el.get('rx')
        ry = el.get('ry')
        rxv = f('rx') if rx is not None else (f('ry') if ry is not None else 0.0)
        ryv = f('ry') if ry is not None else rxv
        rxv, ryv = min(rxv, w / 2), min(ryv, h / 2)
        if rxv <= 0 or ryv <= 0:
            d = f'M{x},{y} H{x + w} V{y + h} H{x} Z'
        else:
            d = (f'M{x + rxv},{y} H{x + w - rxv} A{rxv},{ryv} 0 0 1 {x + w},{y + ryv} '
                 f'V{y + h - ryv} A{rxv},{ryv} 0 0 1 {x + w - rxv},{y + h} H{x + rxv} '
                 f'A{rxv},{ryv} 0 0 1 {x},{y + h - ryv} V{y + ryv} A{rxv},{ryv} 0 0 1 {x + rxv},{y} Z')
        return parse_path(d, m)
    if tag in ('circle', 'ellipse'):
        cx, cy = f('cx'), f('cy')
        if tag == 'circle':
            rx = ry = f('r')
        else:
            rx, ry = f('rx', None), f('ry', None)
            rx, ry = (ry if rx is None else rx) or 0.0, (rx if ry is None else ry) or 0.0        # (l'un seul : cercle)
        if rx <= 0 or ry <= 0:
            return None
        segs = [s.transformed(m) for s in arc_conics((cx, cy), rx, ry, 0, 360)]
        return Path([Contour(segs, True)])
    if tag == 'line':
        b = PathBuilder(m)
        b.move_to((f('x1'), f('y1')))
        b.line_to((f('x2'), f('y2')))
        return b.path()
    if tag in ('polyline', 'polygon'):
        pts = _points(el.get('points'))
        if len(pts) < 2:
            return None
        b = PathBuilder(m)
        b.move_to(pts[0])
        for p in pts[1:]:
            b.line_to(p)
        if tag == 'polygon':
            b.close()
        return b.path()
    return None


def read(path) -> Document:
    return read_data(pathlib.Path(path).read_bytes(), str(path))


_PREDEFINED = {'amp', 'lt', 'gt', 'quot', 'apos'}
_TAG = re.compile(r'<([A-Za-z_][\w:.-]*+)((?:[^<>"\']|"[^"]*"|\'[^\']*\')*?)(/?)>')
_ATTR = re.compile(r'(?<![\w:.-])((?:(?![A-Za-z_])[\w:.-])*+)'
                   r'([A-Za-z_][\w:.-]*+)\s*=\s*("[^"]*"|\'[^\']*\')')


def repair(raw: bytes) -> tuple[bytes, list[str]]:
    """Défauts courants des SVG d'Illustrator et d'autres outils, réparés
    seulement si la lecture stricte échoue : entités sans leur DOCTYPE
    (`&ns_extend;`), attributs en double, guillemets orphelins dans une
    balise. Rend (texte réparé, remarques)."""
    text = raw.decode('utf-8', 'replace')
    notes: list[str] = []
    declared = set(re.findall(r'<!ENTITY\s+([A-Za-z_][\w.-]*)', text))

    def entity(m):
        name = m.group(1)
        if name in _PREDEFINED or name in declared:
            return m.group(0)
        notes.append(f'entité « {name} » non définie')
        return f'urn:entite:{name}'
    text = re.sub(r'&([A-Za-z_][\w.-]*);', entity, text)
    # guillemet orphelin avant la fin d'une balise : height="42px" ">
    text, n1 = re.subn(r'(=\s*"[^"<>]*")\s+"(\s*/?>)', r'\1\2', text)
    # valeur sans guillemet fermant en fin de balise : height="42px>
    text, n2 = re.subn(r'(=\s*"[^"<>\n]*)(/?>)(\s*\n)', r'\1"\2\3', text)
    if n1 or n2:
        notes.append('guillemets mal fermés')

    def tag(m):
        name, body, slash = m.group(1), m.group(2) or '', m.group(3)
        attrs, seen = [], set()
        for _before, a, v in _ATTR.findall(body):
            if a in seen:
                notes.append(f'attribut « {a} » en double')
                continue
            seen.add(a)
            attrs.append(f'{a}={v}')
        rest = _ATTR.sub(r'\1', body).strip()
        if rest:
            notes.append(f'texte parasite dans <{name}> : {rest[:20]}')
        return '<' + name + ''.join(' ' + a for a in attrs) + slash + '>'
    text = _TAG.sub(tag, text)
    return text.encode('utf-8'), list(dict.fromkeys(notes))


#: copies `<use>` imbriquées (un `<use>` dans ce qu'un autre cite) suivies au plus à la lecture d'un fichier ; les
#: copies à plat dans le dessin ne comptent pas. Des `<use>` qui se citent l'un l'autre plusieurs fois
#: en demandent un nombre exponentiel : la lecture ne finissait pas et la mémoire montait (2 Go en une minute). Au-delà,
#: les copies restantes ne sont pas lues, et c'est dit ; un `<use>` qui se cite lui-même n'est pas suivi.
USE_MAX = 500_000


def _branch(el) -> list:
    """Ce qu'un `<switch>` montre : sa première branche qui convient. Du HTML (`foreignObject`), que VectorDrive ne lit
    pas, laisse sa place à la suivante."""
    kids = [ch for ch in el if isinstance(ch.tag, str) and not (ch.get('requiredExtensions') or '').strip()]
    kids = [ch for ch in kids if ch.tag != SVG_NS + 'foreignObject'] or kids

    def speaks(ch, code: str) -> bool:
        langs = ch.get('systemLanguage')
        return langs is None if not code else any(x.strip().lower().split('-')[0] == code
                                                  for x in (langs or '').split(','))
    for ch in kids:
        if speaks(ch, '') or speaks(ch, 'fr'):
            return [ch]
    return [ch for ch in kids if speaks(ch, 'en')][:1] or kids[:1]


def _nothing(paint) -> bool:
    return paint is None or paint.strip().lower() in ('none', 'transparent')


def _reference(text) -> str:
    """« url(#fleche) » → « fleche » ; '' : rien."""
    m = re.match(r'\s*url\(\s*["\']?#([^"\')]+)["\']?\s*\)', text or '')
    return m.group(1).strip() if m else ''


def _half_planes(clip: Path):
    """[(a, b, c)] : dedans où a·x + b·y ≤ c, pour un détourage convexe d'un seul contour ; None sinon."""
    if len(clip.contours) != 1:
        return None
    pts = [p for p in clip.contours[0].flatten(0.001)]
    pts = [p for p, q in zip(pts, pts[1:] + pts[:1]) if dist(p, q) > 1e-6]
    if len(pts) < 3:
        return None
    turn = [(q[0] - p[0]) * (r[1] - q[1]) - (q[1] - p[1]) * (r[0] - q[0])
            for p, q, r in zip(pts, pts[1:] + pts[:1], pts[2:] + pts[:2])]
    sign = 1.0 if sum(turn) > 0 else -1.0
    if any(t * sign < -1e-9 for t in turn):
        return None
    out = []
    for p, q in zip(pts, pts[1:] + pts[:1]):
        n = dist(p, q) * sign
        a, b = (q[1] - p[1]) / n, (p[0] - q[0]) / n
        out.append((a, b, a * p[0] + b * p[1]))
    return out


def _holds(planes, path: Path) -> bool:
    """Le détourage convexe contient-il tout le tracé ? (ses points de contrôle, dont la courbe ne sort jamais)"""
    if planes is None:
        return False
    import numpy as np
    pts = [q for c in path.contours for s in c.segments
           for q in ((s.p0, s.p1) if isinstance(s, Line) else (s.p0, s.p1, s.p2)
                     if isinstance(s, Conic) else (s.p0, s.p1, s.p2, s.p3))]
    P, H = np.asarray(pts, float), np.asarray(planes, float)
    if not len(P):
        return True
    return all(bool((P @ h[:2] <= h[2] + 1e-3).all()) for h in H)


#: flèches et marques posées au plus par fichier
MARKS_MAX = 20_000


def _tips(path: Path) -> list:
    """Où se posent les marques d'une ligne : [(sorte, point, direction en degrés)], sorte 'start', 'mid' ou 'end',
    dans le repère de la ligne. Entre deux morceaux d'un même arc, rien : ce n'est pas un sommet du fichier."""
    def way(a, b):
        return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))

    def ends(s) -> tuple:                                # direction au départ et à l'arrivée
        pts = [s.p0, s.p1] + [getattr(s, k) for k in ('p2', 'p3') if hasattr(s, k)]
        one = next((q for q in pts[1:] if dist(q, pts[0]) > 1e-9), pts[-1])
        last = next((q for q in pts[-2::-1] if dist(q, pts[-1]) > 1e-9), pts[0])
        return way(pts[0], one), way(last, pts[-1]), pts[-1]

    def between(a, b):
        return a + ((b - a + 180.0) % 360.0 - 180.0) / 2.0
    out = []
    for c in path.contours:
        if not c.segments:
            continue
        rows = [ends(s) for s in c.segments]
        turn = between(rows[-1][1], rows[0][0]) if c.closed else None
        out.append(('mid', c.start, rows[0][0] if turn is None else turn))
        for s, t, a, b in zip(c.segments, c.segments[1:], rows, rows[1:]):
            if not (isinstance(s, Conic) and isinstance(t, Conic) and abs(s.w - 1) > 1e-12 and abs(t.w - 1) > 1e-12):
                out.append(('mid', a[2], between(a[1], b[0])))
        out.append(('mid', rows[-1][2], rows[-1][1] if turn is None else turn))
    if out:
        out[0], out[-1] = ('start', *out[0][1:]), ('end', *out[-1][1:])
    return out


@memory.bulk()                                           # des centaines de milliers de segments neufs (23/12)
def read_data(raw: bytes, source: str = '') -> Document:
    """SVG en mémoire (presse-papiers, glisser-déposer…)."""
    notes: list[str] = []
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        fixed, notes = repair(raw)
        try:
            root = ET.fromstring(fixed)
        except ET.ParseError:
            raise SvgError(f'XML invalide : {e}') from e
    doc = Document(layers=[], source_path=source, source_format='svg')
    if notes:
        doc.report.append('SVG réparé : ' + ', '.join(notes[:4]) + (' …' if len(notes) > 4 else ''))
    # échelle du document : unités utilisateur → mm
    w_mm = _length_mm(root.get('width'))
    h_mm = _length_mm(root.get('height'))
    vb = _view_box(root)
    if vb is not None:
        sx = (w_mm / vb[2]) if w_mm else 25.4 / 96
        sy = (h_mm / vb[3]) if h_mm else sx
        if not w_mm and h_mm:
            sx = sy
        height = vb[3] * sy
        base = _fit_box(vb, vb[2] * sx, height, root.get('preserveAspectRatio')) if w_mm and h_mm else \
            Affine.scaling(sx, sy) @ Affine.translation(-vb[0], -vb[1])
        port = (vb[2], vb[3])
    else:
        base = Affine.scaling(25.4 / 96)
        height = h_mm or 0.0
        port = (w_mm / UNIT_MM['px'], h_mm / UNIT_MM['px']) if w_mm and h_mm else None
    flip = Affine(1, 0, 0, -1, 0, height)          # Y vers le haut
    top = flip @ base
    from . import plate_note
    origin = plate_note.svg_page(root.get(plate_note.SVG_ORIGIN), vb or [])    # écrit par VectorDrive, page inchangée :
    if origin is not None:                                               # sa plaque, et le dessin à sa place
        doc.plate = plate_note.from_text(root.get(plate_note.SVG_PLATE))
        top = Affine.translation(origin[0], origin[1]) @ top
    unsure = _apply_css(root)
    ids = {el.get('id'): el for el in root.iter() if el.get('id')}
    layers: dict[str, Layer] = {}
    from .colors import ToolColors, parse_css
    colors = ToolColors(doc)                             # une couleur = un outil (F10 › Fichiers)

    def layer_for(name: str) -> Layer:
        if name not in layers:
            layers[name] = Layer(name=name)
            doc.layers.append(layers[name])
        return layers[name]

    def spot(el, port) -> tuple:
        return tuple((_user(el.get(k), _whole(port, k)) or 0.0) if el.get(k) else 0.0 for k in ('x', 'y'))

    def framed(el, mm: Affine, port, size=(None, None)) -> tuple:
        """(placement, cadre) du contenu d'un `<symbol>` ou d'un `<svg>` posé dans `mm`, à la taille `size` du `<use>`
        qui le cite, sinon à la sienne, sinon au cadre entier."""
        w, h = (_user(one or el.get(k), port and port[i]) if one or el.get(k) else port and port[i]
                for i, (k, one) in enumerate(zip(('width', 'height'), size)))
        vb = _view_box(el)
        if vb is None:
            return mm, (w, h) if w and h else port
        if not (w and h and w > 0 and h > 0):
            return mm @ Affine.translation(-vb[0], -vb[1]), (vb[2], vb[3])
        return mm @ _fit_box(vb, w, h, el.get('preserveAspectRatio')), (vb[2], vb[3])

    def hue(paint: dict, key: str):
        """La couleur du trait ou du fond : `currentColor`, et pour une flèche celle de sa ligne, suivies."""
        text = (paint[key] or '').strip()
        low = text.lower()
        if low in ('context-stroke', 'context-fill'):
            return paint[low]
        return parse_css(paint['color']) if low == 'currentcolor' else parse_css(text)

    def clip_shape(ref, m: Affine) -> Path | None:
        """Le contour d'un `<clipPath>` posé dans `m` ; None : on ne sait pas le suivre."""
        if (ref.get('clipPathUnits') or 'userSpaceOnUse') != 'userSpaceOnUse' or _style(ref).get('clip-path') \
                or ref.get('clip-path'):
            return None
        key = (id(ref), m.a, m.b, m.c, m.d, m.e, m.f)
        if key in clips:
            return clips[key]
        from ..core import pathops
        from .pdf import _axis_rect, _closed_surface
        base = m @ parse_transform(_style(ref).get('transform') or ref.get('transform'))
        paths, clips[key] = [], None
        for ch in ref:
            if not isinstance(ch.tag, str) or ch.tag in (SVG_NS + 'title', SVG_NS + 'desc'):
                continue
            st, at = _style(ch), base @ parse_transform(_style(ch).get('transform') or ch.get('transform'))
            if st.get('display') == 'none':
                continue
            if ch.tag == SVG_NS + 'use':
                at = at @ Affine.translation(*spot(ch, port))
                ch = ids.get((ch.get(XLINK) or ch.get('href') or '').lstrip('#'))
                if ch is None:
                    continue
                at = at @ parse_transform(_style(ch).get('transform') or ch.get('transform'))
            kind = ch.tag.replace(SVG_NS, '')
            if kind not in ('path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon') or \
                    st.get('clip-path') or ch.get('clip-path'):
                return None                              # un texte, un détourage dans le détourage…
            try:
                p = _shape_path(kind, ch, at, port)
                if p and p.contours:
                    p = _closed_surface(p)
                    rule = st.get('clip-rule') or ch.get('clip-rule') or ref.get('clip-rule')
                    paths.append(p if _axis_rect(p) else pathops.normalize(p, evenodd=rule == 'evenodd'))
            except Exception:                            # noqa: BLE001 — détourage abîmé : pas suivi, et dit
                return None
        if paths:
            clips[key] = paths[0] if len(paths) == 1 else pathops.union_all(paths)
        return clips[key]

    def clipped_by(el, st: dict, m: Affine, clip):
        """Le détourage qui vaut dans `el` (posé par `m`) : celui d'avant, coupé par le sien."""
        if (el.get('mask') or st.get('mask') or 'none') != 'none':
            left['clip'] += 1
        own = st.get('clip-path') or el.get('clip-path') or 'none'
        if own == 'none':
            return clip
        ref = ids.get(_reference(own))
        got = clip_shape(ref, m) if ref is not None and ref.tag == SVG_NS + 'clipPath' else None
        if got is None:
            left['clip'] += 1
            return clip
        if clip is None:
            return got
        from ..core import pathops
        try:
            return pathops.boolean(clip, got, 'intersect')
        except Exception:                                # noqa: BLE001 — moteur en défaut : le premier seul
            left['clip'] += 1
            return clip

    def cut_out(shape: Shape, clip: Path, filled: bool) -> Shape | None:
        """La forme telle que le détourage la montre ; None : toute dehors. Une surface est coupée ; un trait seul qui
        déborde reste entier (le couper changerait son tracé), et c'est dit."""
        from ..core import pathops
        from .pdf import _clipped, _closed_surface
        if not clip.contours:
            return None
        sb, cb = shape.path.bbox(), clip.bbox()
        if sb[2] < cb[0] or sb[0] > cb[2] or sb[3] < cb[1] or sb[1] > cb[3]:
            return None
        if id(clip) not in hulls:                        # (les détourages restent dans `clips` ou dans `kept`)
            kept.append(clip)
            hulls[id(clip)] = _half_planes(clip)
        if _holds(hulls[id(clip)], shape.path):          # le cas courant : toute dedans
            return shape
        surface = _closed_surface(shape.path)
        closed = surface is shape.path
        if not closed and filled:                        # un trait droit n'a pas de fond, même s'il est noir d'office
            filled = pathops.area(surface) > 1e-6
        if closed or filled:
            got = _clipped(Shape(path=surface), clip, budget)
            if got is None:
                return None
            if got.path is surface and not budget[1]:    # rien à couper
                return shape
            if filled and got.path is not surface:
                shape.path = got.path
                return shape
        left['over'] += 1
        return shape

    def place_marks(el, tag: str, mm: Affine, layer_name: str, out: list, depth: int, paint: dict, port) -> None:
        """Les flèches et marques (`marker-start`, `-mid`, `-end`) que porte une ligne, posées comme à l'écran."""
        refs = {k: ids.get(_reference(paint['marker-' + k])) for k in ('start', 'mid', 'end')}
        refs = {k: r for k, r in refs.items() if r is not None and r.tag == SVG_NS + 'marker' and id(r) not in using}
        if not refs:
            return
        width = _user(paint['stroke-width'], port and _whole(port, 'r'))
        width = 1.0 if width is None else width
        look = {'context-stroke': hue(paint, 'stroke'), 'context-fill': hue(paint, 'fill')}
        for kind, spot_, angle in _tips(_shape_path(tag, el, Affine(), port)):
            ref = refs.get(kind)
            if ref is None:
                continue
            if marks[0] >= MARKS_MAX:
                left['mark'] += 1
                return
            marks[0] += 1
            turn = (ref.get('orient') or '0').strip()
            if turn == 'auto-start-reverse':
                angle += 180.0 if kind == 'start' else 0.0
            elif turn != 'auto':
                angle = _user(turn) or 0.0
            w, h = (3.0 if v is None else v for v in (_user(ref.get('markerWidth')), _user(ref.get('markerHeight'))))
            vb = _view_box(ref)
            if w <= 0 or h <= 0:
                continue
            box = _fit_box(vb, w, h, ref.get('preserveAspectRatio')) if vb is not None else Affine()
            rx, ry = box.apply((_user(ref.get('refX')) or 0.0, _user(ref.get('refY')) or 0.0))
            size = 1.0 if ref.get('markerUnits') == 'userSpaceOnUse' else width
            at = mm @ Affine.translation(*spot_) @ Affine.rotation(angle) @ Affine.scaling(size, size) \
                @ Affine.translation(-rx, -ry) @ box
            own = {**_inherit(ref, _style(ref), FIRST), **look}
            using.add(id(ref))
            try:
                for ch in ref:
                    walk(ch, at, layer_name, out, depth + 1, own, (vb[2], vb[3]) if vb else (w, h))
            finally:
                using.discard(id(ref))

    def walk(el, m: Affine, layer_name: str, out: list, depth=0, paint=FIRST, port=port, clip=None):
        tag = el.tag.replace(SVG_NS, '') if isinstance(el.tag, str) else ''
        st = _style(el)
        paint = _inherit(el, st, paint)                  # trait et fond, visibilité, police : hérités
        color = hue(paint, 'stroke') or hue(paint, 'fill')
        if st.get('display') == 'none' or tag in ('defs', 'symbol', 'clipPath', 'mask',
                                                   'pattern', 'marker', 'metadata', 'title', 'desc',
                                                   'linearGradient', 'radialGradient', 'style'):
            return
        mm = m @ parse_transform(st.get('transform') or el.get('transform'))
        clip = clipped_by(el, st, mm, clip)
        if tag == 'svg' and depth:                       # un dessin posé dans le dessin : à sa place, à son échelle
            mm, port = framed(el, mm @ Affine.translation(*spot(el, port)), port)
        if tag in ('svg', 'g', 'a', 'switch') or depth == 0:
            label = el.get('{http://www.inkscape.org/namespaces/inkscape}label')
            is_layer = el.get('{http://www.inkscape.org/namespaces/inkscape}groupmode') == 'layer'
            name = (label or el.get('id') or layer_name) if is_layer else layer_name
            items: list = []
            for ch in _branch(el) if tag == 'switch' else el:
                walk(ch, mm, name, items, depth + 1, paint, port, clip)
            if is_layer or depth == 0:
                layer_for(name).items.extend(items)
            elif items:
                out.append(Group(children=items, name=el.get('id') or ''))
            return
        if tag == 'use':
            ref = ids.get((el.get(XLINK) or el.get('href') or '').lstrip('#'))
            if ref is not None and (id(ref) in using or (using and uses[0] >= USE_MAX)):
                uses[1] += 1                             # se cite lui-même, ou trop de copies imbriquées : pas suivi
            elif ref is None:
                left['use'] += 1
            else:
                uses[0] += bool(using)                   # (une copie à plat dans le dessin ne compte pas)
                using.add(id(ref))
                at = mm @ Affine.translation(*spot(el, port))
                inner: list = []
                kind, rst = ref.tag.replace(SVG_NS, ''), _style(ref)
                try:
                    if kind not in ('symbol', 'svg', 'g'):
                        walk(ref, at, layer_name, inner, depth + 1, paint, port, clip)
                    elif rst.get('display') != 'none':   # son contenu, sous sa transformation, son trait et son fond
                        at = at @ parse_transform(rst.get('transform') or ref.get('transform'))
                        clip = clipped_by(ref, rst, at, clip)
                        if kind == 'svg':
                            at = at @ Affine.translation(*spot(ref, port))
                        if kind != 'g':
                            at, port = framed(ref, at, port, (el.get('width'), el.get('height')))
                        paint = _inherit(ref, rst, paint)
                        for ch in ref:
                            walk(ch, at, layer_name, inner, depth + 1, paint, port, clip)
                finally:
                    using.discard(id(ref))
                out.extend(inner)
            return
        if paint['visibility'] in ('hidden', 'collapse'):
            return
        if tag == 'image':
            left['image'] += 1
            return
        if tag == 'foreignObject':
            left['text'] += 1
            return
        if tag == 'text':
            if any(ch.tag == SVG_NS + 'textPath' for ch in el.iter()):
                left['text'] += 1
                return
            left['spread'] += _spread(el)
            try:
                t = _svg_text(el, mm, font_notes, paint, port)
            except Exception as ex:                      # texte abîmé : signalé, le reste continue
                doc.report.append(f'texte SVG non repris : {ex}')
                return
            if t is not None:
                t.tool = colors.tool(color)
                if clip is not None:                     # (sa place seule est connue ici, pas son contour)
                    sb, cb = t.bbox(), clip.bbox()
                    if not cb or sb[2] < cb[0] or sb[0] > cb[2] or sb[3] < cb[1] or sb[1] > cb[3]:
                        return
                    left['over'] += sb[0] < cb[0] or sb[1] < cb[1] or sb[2] > cb[2] or sb[3] > cb[3]
                out.append(t)
                texts[0] += 1
            return
        try:
            p = _shape_path(tag, el, mm, port)
        except SvgError:                                 # un seul tracé abîmé : ce qui le précède, le reste du dessin
            left['path'] += 1
            el.set('d', _sound_part(el.get('d') or ''))
            p = _shape_path(tag, el, mm, port)
        if p:
            bare = _nothing(paint['stroke']) and _nothing(paint['fill'])
            shape = Shape(path=p, name=el.get('id') or '', tool=0 if bare else colors.tool(color))
            if clip is not None:
                shape = cut_out(shape, clip, not _nothing(paint['fill']))
            if shape is not None:
                if bare:
                    shape.extra[UNSEEN] = True
                    left['bare'] += 1
                out.append(shape)
            if tag in ('path', 'line', 'polyline', 'polygon') and (
                    paint['marker-start'] or paint['marker-mid'] or paint['marker-end']):
                place_marks(el, tag, mm, layer_name, out, depth, paint, port)

    texts, font_notes = [0], set()
    left = dict.fromkeys(('image', 'text', 'use', 'clip', 'over', 'spread', 'path', 'mark', 'bare'), 0)
    clips, hulls, kept, marks = {}, {}, [], [0]          # détourages lus, leurs demi-plans ; marques posées
    from .pdf import CLIP_MAX
    budget = [CLIP_MAX, False]
    uses, using = [0, 0], set()                          # copies suivies et laissées ; `<use>` en cours de lecture
    walk(root, top, 'Calque 1', [])
    from ..i18n import tr
    if uses[1]:
        doc.report.insert(0, tr('SVG : {0} copie(s) <use> non lue(s) (copies qui se citent elles-mêmes, ou plus de '
                                '{1} copies imbriquées) — dessin partiel').format(uses[1], USE_MAX))
    for key, words in (('image', tr('{0} image(s) du SVG ignorée(s)')),
                       ('text', tr('{0} texte(s) du SVG non lu(s) (sur une courbe, ou en HTML) : à vectoriser dans le '
                                   'logiciel d’origine')),
                       ('use', tr('{0} copie(s) d’un objet absent du SVG')),
                       ('path', tr('{0} tracé(s) abîmé(s) du SVG : lu(s) jusqu’à l’erreur seulement')),
                       ('mark', tr('{0} ligne(s) du SVG sans toutes leurs flèches (trop nombreuses)')),
                       ('clip', tr('{0} détourage(s) du SVG non appliqué(s) : les formes sont entières')),
                       ('over', tr('{0} trait(s) ou texte(s) du SVG dépassant de leur détourage : gardé(s) entier(s)')),
                       ('spread', tr('{0} texte(s) du SVG écrit(s) d’un trait, alors que leurs morceaux avaient chacun '
                                     'leur place : à comparer avec l’original'))):
        if left[key]:
            doc.report.append(words.format(left[key]))
    if left['bare']:
        n = _put_aside(doc, unsure)
        if n:
            doc.report.append(tr('{0} forme(s) du SVG sans trait ni fond, invisible(s) dans le fichier : dans le '
                                 'calque masqué « {1} »').format(n, ASIDE))
    if texts[0]:
        doc.report.append(f'{texts[0]} texte(s) SVG repris en textes vivants')
        doc.report.extend(sorted(font_notes))
    doc.layers = [L for L in doc.layers if L.items] or [Layer(name='Calque 1')]
    from .colors import black_first
    black_first(doc, colors)
    return doc


#: marque, le temps de la lecture, d'une forme sans trait ni fond ; nom du calque masqué qui les reçoit
UNSEEN = 'svg_invisible'
ASIDE = 'SVG (invisible)'


def _put_aside(doc: Document, unsure: bool) -> int:
    """Les formes sans trait ni fond (cadre posé par les logiciels d'icônes, zone de clic) rangées dans un calque
    masqué : montrées, elles seraient gravées. Rend leur nombre. Laissées à leur place si tout le dessin est ainsi, ou
    si une règle de style du fichier n'a pas été lue (`unsure`) : on ne sait plus ce qui se voit."""
    leaves = list(doc.iter_leaves())
    some = any(UNSEEN not in it.extra for it in leaves)
    aside: list = []

    def sift(items: list) -> list:
        out = []
        for it in items:
            if isinstance(it, Group):
                it.children = sift(it.children)
                if not it.children:
                    continue
            elif UNSEEN in it.extra:
                aside.append(it)
                continue
            out.append(it)
        return out
    if some and not unsure:
        for L in doc.layers:
            L.items = sift(L.items)
        doc.layers.append(Layer(name=ASIDE, items=list(aside), visible=False))
    for it in leaves:
        it.extra.pop(UNSEEN, None)
    return len(aside)


# --- textes ------------------------------------------------------------------

_ANCHOR = {'start': 'left', 'middle': 'center', 'end': 'right'}


#: ce qu'un élément tient de ceux qui le contiennent, et sa valeur de départ (corps : 16 px, défaut CSS)
FIRST = {'stroke': None, 'fill': 'black', 'visibility': None, 'font-family': None, 'font-style': None,
         'text-anchor': None, 'font-size': 16.0, 'color': 'black', 'stroke-width': None, 'marker-start': None,
         'marker-mid': None, 'marker-end': None, 'context-stroke': None, 'context-fill': None}


def _inherit(el, st: dict, had: dict) -> dict:
    """`had` mis à jour par ce que dit l'élément (style `st`, puis attributs) ; le même objet s'il ne dit rien."""
    own = {k: v for d in (el.attrib, st) for k, v in d.items() if k in had and v != 'inherit'}      # (le style prime)
    line = st.get('marker')                              # les trois d'un coup (style seulement)
    if line is not None:
        own = {**{'marker-' + k: line for k in ('start', 'mid', 'end')}, **own}
    if not own:
        return had
    if own.get('color', '').strip().lower() == 'currentcolor':
        del own['color']
    if 'font-size' in own:
        own['font-size'] = _font_px(own['font-size'], had['font-size'])
    return {**had, **own}


def _font_px(text: str, had: float) -> float:
    """Un corps CSS en pixels : absolu, ou rapporté à celui d'avant (em, %)."""
    m = re.fullmatch(r'\s*([-+]?(?:\d+\.?\d*|\.\d+))\s*(em|rem|%)\s*', text)
    if m:
        return float(m.group(1)) * {'em': had, 'rem': 16.0, '%': had / 100.0}[m.group(2)]
    return (_length_mm(text, None) or 0.0) / (25.4 / 96)


def _svg_font(families: str | None, notes: set) -> tuple[str, float]:
    """(police du poste, hauteur des capitales / corps) pour une liste CSS
    « Arial, sans-serif » ; Arial si aucune n'est là (noté)."""
    from ..core import fonts
    names = [n.strip().strip('\'"') for n in (families or '').split(',') if n.strip()]
    for n in names:
        if n.lower() in ('serif', 'sans-serif', 'monospace', 'cursive', 'fantasy', 'system-ui'):
            continue
        f = fonts.find_font(n) if fonts.is_available(n) else None
        if f:
            m = fonts.metrics(*f)
            try:
                fam = fonts.load(*f)['name'].getDebugName(1) or n
            except Exception:
                fam = n
            return fam, m['cap'] / m['upem']
    if names and not all(n.lower() in ('serif', 'sans-serif', 'monospace') for n in names):
        notes.add(f'police SVG « {names[0]} » absente : Arial')
    f = fonts.find_font('Arial')
    ratio = 0.716
    if f:
        m = fonts.metrics(*f)
        ratio = m['cap'] / m['upem']
    return 'Arial', ratio


def _spread(el) -> bool:
    """Des morceaux d'une même ligne du texte ont chacun leur abscisse (colonnes, lettres espacées une à une)."""
    y, seen = el.get('y'), bool((el.text or '').strip())
    for ch in el.iter():
        if len((ch.get('x') or '').replace(',', ' ').split()) > 1:
            return True
        if ch is el:
            continue
        if ch.get('x') and seen and ch.get('dy') is None and ch.get('y') in (None, y):
            return True
        y = ch.get('y') or y
        seen = seen or bool(''.join(ch.itertext()).strip())
    return False


def _svg_text(el, mm: Affine, notes: set, given: dict, port=None):
    """<text> (et ses <tspan>) → texte vivant : ligne de base à (x, y),
    corps `font-size` (unités utilisateur ou absolues) ramené en hauteur de
    capitales, ancrage start/middle/end, un retour à la ligne par <tspan>
    posé sur un autre y (ou avec dy). `given` : police, corps, ancrage, hérités (`_inherit`) ou à lui."""
    lines, cur = [], [(el.text or '')]
    high = port and port[1]
    first_y = _user(el.get('y'), high)
    for ch in el:
        tag = ch.tag.replace(SVG_NS, '') if isinstance(ch.tag, str) else ''
        if tag == 'tspan':
            y = _user(ch.get('y'), high)
            new_line = ch.get('dy') is not None or (y is not None and first_y is not None and abs(y - first_y) > 1e-9
                                                   and ''.join(cur).strip())
            if new_line:
                lines.append(''.join(cur))
                cur = []
                if y is not None:
                    first_y = y
            cur.append(''.join(ch.itertext()))
        cur.append(ch.tail or '')
    lines.append(''.join(cur))
    lines = [' '.join(s.split()) for s in lines]
    text = '\n'.join(lines).strip('\n')
    if not text.strip():
        return None
    em_user = given['font-size']
    x, y = _user(el.get('x'), port and port[0]) or 0.0, _user(el.get('y'), high) or 0.0
    p0 = mm.apply((x, y))
    p1 = mm.apply((x + 1.0, y))
    s = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    rot = math.degrees(math.atan2(p1[1] - p0[1], p1[0] - p0[0]))
    fam, ratio = _svg_font(given['font-family'], notes)
    size_mm = em_user * s * ratio
    if size_mm <= 0:
        return None
    t = Text(text=text, font=fam, size=size_mm, align=_ANCHOR.get(str(given['text-anchor'] or 'start'), 'left'),
             name=el.get('id') or '')
    if str(given['font-style'] or '') in ('italic', 'oblique'):
        t.extra['italic'] = 12.0
    t.matrix = Affine.translation(p0[0], p0[1]) @ Affine.rotation(rot)
    return t


# --- écriture ----------------------------------------------------------------

def _fmt(v: float) -> str:
    s = f'{v:.4f}'.rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def path_d(p: Path, H: float) -> str:
    """Chemin SVG (Y retourné : y_svg = H − y)."""
    got = flux_native.svg_d(p, H)
    if got is not None:
        return got
    out = []
    P = lambda q: f'{_fmt(q[0])},{_fmt(H - q[1])}'
    for c in p.contours:
        if not c.segments:
            continue
        out.append('M' + P(c.start))
        for s in c.segments:
            if isinstance(s, Line):
                out.append('L' + P(s.p1))
            elif isinstance(s, Cubic):
                out.append('C' + ' '.join(P(q) for q in (s.p1, s.p2, s.p3)))
            elif isinstance(s, Conic):
                if abs(s.w - 1) < 1e-12:
                    out.append('Q' + P(s.p1) + ' ' + P(s.p2))
                    continue
                arc = s.circle_params()
                if arc:
                    _c, r, _a0, sweep = arc
                    # Y retourné : le sens s'inverse
                    out.append(f'A{_fmt(r)},{_fmt(r)} 0 {1 if abs(sweep) > 180 else 0} '
                               f'{0 if sweep > 0 else 1} ' + P(s.p2))
                else:
                    for cb in s.to_cubics():
                        out.append('C' + ' '.join(P(q) for q in (cb.p1, cb.p2, cb.p3)))
        if c.closed:
            out.append('Z')
    return ' '.join(out)


def write(doc: Document, path) -> None:
    pathlib.Path(path).write_text(to_string(doc, note=True), encoding='utf-8')


def to_string(doc: Document, *, include_plate: bool = True, note: bool = False) -> str:
    """Le SVG du dessin. `note` (fichier enregistré) : la racine porte la plaque et la place de la page dans le
    dessin, pour le relire tel quel."""
    bb = doc.page_box(include_plate=include_plate) or (0, 0, 100, 100)
    x0, y0, x1, y1 = bb
    w, h = max(x1 - x0, 1e-3), max(y1 - y0, 1e-3)
    H = y1
    extra = ''
    if note:
        from . import plate_note
        extra = plate_note.svg_attributes(doc.plate, x0, y0, w, h)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<svg xmlns="http://www.w3.org/2000/svg" '
             'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
             f'width="{_fmt(w)}mm" height="{_fmt(h)}mm" '
             f'viewBox="{_fmt(x0)} 0 {_fmt(w)} {_fmt(h)}"{extra}>',
             '<!-- VectorDrive -->']

    def emit(it, indent):
        if not it.visible:
            return
        if isinstance(it, Group):
            lines.append(f'{indent}<g>')
            for ch in it.children:
                emit(ch, indent + '  ')
            lines.append(f'{indent}</g>')
            return
        p = getattr(it, 'path', None) or getattr(it, 'outline', None)
        if not p:
            return
        color = doc.item_color(it)
        # pair-impair, comme à l'écran : sans cela un autre logiciel bouche les trous de même sens
        fill = f'{color}" fill-rule="evenodd' if getattr(it, 'filled', False) else 'none'
        lines.append(f'{indent}<path d="{path_d(p, H)}" fill="{fill}" stroke="{color}" '
                     f'stroke-width="0.1"/>')

    for L in doc.layers:
        if not L.visible:
            continue
        name = _NOT_XML.sub('', L.name).replace('&', '&amp;').replace('"', '&quot;').replace('<', '&lt;')
        lines.append(f'<g inkscape:groupmode="layer" inkscape:label="{name}">')
        for it in L.items:
            emit(it, '  ')
        lines.append('</g>')
    lines.append('</svg>')
    return '\n'.join(lines)
