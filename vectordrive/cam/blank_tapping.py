"""Taraudage des bruts à la demande, depuis une plaque de reprise (demande du 02/12).

Les bruts sont posés sur le dessin d'une plaque de reprise, et les pièces à découper sur les bruts. Chaque pièce doit
rester vissée une fois découpée : elle prend une ou deux vis (selon sa taille), aux trous de la plaque qu'elle couvre.
Les vis sont regroupées par brut, au repère du brut (son centre), tel qu'il est taraudé : retourné (la face vissée est
celle de dessous) et, s'il est posé en hauteur sur la plaque, couché d'un quart de tour (son grand côté en X). Les
bruts qui ont les mêmes trous dans ce repère ont le même programme de taraudage, lancé autant de fois.

Ce module rend des nombres et des textes, sans interface : `plan` fait le plan, `sheet_rows` / `sheet_text` /
`sheet_html` la fiche de l'opérateur (brut, rangée de la plaque, orientation, nombre de vis). Les programmes sont écrits
par un module de la machine (`register_writer` : le plugin Datron écrit un SimPL par programme). `plan_for_doc` refait
le plan d'un dessin avec le choix gardé (`STORE_KEY`) : l'étape « taraudage des bruts » d'une gamme l'appelle.
Unités : mm."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import fixture as FX

#: le choix gardé dans le dessin (`doc.extra`) : {'plaque', 'bruts', 'pieces' : identifiants de calques, 'spec'}
STORE_KEY = 'taraudage_bruts'
#: retournement du brut pour son taraudage (miroir autour de son centre), comme `fixture.Spec.mirror`
MIRRORS = ('', 'x', 'y')


@dataclass
class TapSpec:
    """Réglage : les trous de la plaque retenus, la marge au bord de la pièce, le nombre de vis d'après la taille de la
    pièce, l'entraxe préféré pour deux vis, le retournement et la rotation du brut pour son taraudage, le filet."""
    min_diameter: float = 2.5
    max_diameter: float = 9.0
    common_only: bool = True        # seulement les trous du Ø le plus fréquent (`fixture.common`)
    margin: float = 1.5             # entre le trou et le bord de la pièce
    two_from: float = 30.0          # une pièce dont le grand côté a au moins ceci prend deux vis, sinon une
    entraxe: float = 20.0           # deux vis : l'entraxe préféré (0 : les plus écartées)
    mirror: str = 'y'               # le brut retourné de haut en bas pour son taraudage
    rotate: bool = True             # un brut posé en hauteur est taraudé couché, son grand côté en X
    thread: str = ''                # '' : d'après les trous de la plaque et sa fiche (`fixture.thread_for`)
    depth: float = 6.0              # profondeur taraudée (réglée)
    thickness: float = 0.0          # épaisseur des bruts (0 : inconnue)
    auto_depth: bool = True         # profondeur d'après l'épaisseur des bruts (`fixture.depth_for`)
    machined: float = 3.0           # ce que l'usinage de la face enlève (pour `auto_depth`)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}

    def depth_on(self) -> tuple:
        """(profondeur taraudée, réduite ?) — l'épaisseur des bruts connue : `auto_depth`, ce qui reste sous l'usinage
        de la face moins 0,5 mm, 6 mm au plus (`fixture.depth_for`) ; sinon la profondeur réglée, jamais plus que
        l'épaisseur moins ce que la face perd (`machined`) moins 0,5 mm (réduite : le taraudage ne débouche pas). 0 :
        brut trop mince (moins de 1 mm à tarauder). Épaisseur inconnue : la profondeur réglée (dit par `warnings`)."""
        d = round(float(self.depth), 3)
        if self.thickness <= 0:
            return d, False
        if self.auto_depth:
            return FX.depth_for(self.thickness, self.machined), False
        limit = round(float(self.thickness) - max(0.0, float(self.machined)) - FX.KEPT, 3)
        if d <= limit:
            return d, False
        return (limit if limit >= 1.0 else 0.0), True

    @classmethod
    def from_dict(cls, d) -> 'TapSpec':
        out = cls()
        for k, v in dict(d or {}).items():
            if k in cls.__dataclass_fields__:
                try:
                    was = getattr(out, k)
                    setattr(out, k, FX._flag(v, was) if isinstance(was, bool) else type(was)(v))
                except (TypeError, ValueError):
                    pass
        out.mirror = out.mirror if out.mirror in MIRRORS else 'y'
        out.margin, out.two_from, out.entraxe = max(0.0, out.margin), max(0.0, out.two_from), max(0.0, out.entraxe)
        out.depth, out.thickness = max(0.0, out.depth), max(0.0, out.thickness)
        out.machined = max(0.0, out.machined)
        from .model import THREADS
        out.thread = out.thread if out.thread in THREADS else ''
        return out


def _g(v: float) -> str:
    """Une cote courte, au millième (113.437, 280, -10)."""
    v = round(float(v), 3)
    return f'{0.0 if v == 0 else v:g}'


def _fits(poly, h: FX.Hole, margin: float, shrunk: dict) -> bool:
    x0, y0, x1, y1 = poly.bounds
    if not (x0 < h.x < x1 and y0 < h.y < y1):
        return False
    if h.diameter not in shrunk:
        shrunk[h.diameter] = poly.buffer(-(max(margin, 0.0) + h.diameter / 2))
    from shapely.geometry import Point
    return shrunk[h.diameter].contains(Point(h.x, h.y))


def screws_wanted(poly, spec: TapSpec) -> int:
    """Le nombre de vis d'une pièce : deux si son grand côté a au moins `spec.two_from`, sinon une."""
    x0, y0, x1, y1 = poly.bounds
    return 2 if max(x1 - x0, y1 - y0) >= spec.two_from - 1e-6 else 1


def piece_screws(poly, candidates: list, spec: TapSpec) -> list:
    """Les vis d'une pièce `poly` parmi les trous de la plaque qu'elle couvre (à `spec.margin` de son bord) : une, le
    trou le plus près de son centre ; deux, la paire dont le milieu est le plus près de son centre, à l'entraxe
    préféré (sinon la plus écartée), le long de son grand côté à égalité. Moins de trous que voulu : ceux qu'il y a."""
    shrunk: dict = {}
    inside = [h for h in candidates if _fits(poly, h, spec.margin, shrunk)]
    if not inside:
        return []
    x0, y0, x1, y1 = poly.bounds
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    along_x = (x1 - x0) >= (y1 - y0)
    if screws_wanted(poly, spec) == 1 or len(inside) == 1:
        return [min(inside, key=lambda h: (round(math.hypot(h.x - cx, h.y - cy), 3), -h.y, h.x))]
    best, best_key = None, None
    for i, a in enumerate(inside):
        for b in inside[i + 1:]:
            mid = round(math.hypot((a.x + b.x) / 2 - cx, (a.y + b.y) / 2 - cy), 1)
            d = math.hypot(a.x - b.x, a.y - b.y)
            spread = round(abs(d - spec.entraxe), 3) if spec.entraxe > 0 else -round(d, 3)
            axis = abs(a.y - b.y) if along_x else abs(a.x - b.x)     # le long du grand côté : l'autre écart nul
            key = (mid, spread, round(axis, 3), -max(a.y, b.y), min(a.x, b.x))
            if best_key is None or key < best_key:
                best, best_key = (a, b), key
    return sorted(best, key=lambda h: (round(h.y, 3), round(h.x, 3)))


def local_holes(screws: list, center, mirror: str, turned: bool) -> list:
    """Les vis au repère du brut tel qu'il est taraudé : par rapport à son centre, retourné (`mirror` : 'x' de gauche à
    droite, 'y' de haut en bas), puis, `turned`, tourné d'un quart de tour dans le sens horaire (son grand côté en X).
    [(x, y)] arrondis au millième, triés."""
    out = []
    for h in screws:
        dx, dy = h.x - center[0], h.y - center[1]
        if mirror == 'x':
            dx = -dx
        elif mirror == 'y':
            dy = -dy
        if turned:
            dx, dy = dy, -dx
        out.append((round(dx, 3) + 0.0, round(dy, 3) + 0.0))
    return sorted(out, key=lambda p: (p[1], p[0]))


@dataclass
class Instance:
    """Un brut posé sur la plaque : son objet, son centre et sa taille sur la plaque, taraudé couché ou non, ses vis
    (repère de la plaque) et le nombre de ses pièces."""
    blank: object
    center: tuple
    size: tuple
    turned: bool
    screws: list
    pieces: int = 0
    alone: bool = False             # sans pièce : vissé comme une seule pièce


@dataclass
class Job:
    """Un programme de taraudage : ses trous au repère du brut (centre), le filet, la profondeur, et les bruts qui le
    prennent (une fois chacun)."""
    name: str
    holes: list
    thread: str
    depth: float
    instances: list = field(default_factory=list)

    def sizes(self) -> list:
        """Les formats (grand côté en X quand le brut est couché), chacun une fois, dans l'ordre des bruts."""
        out = []
        for i in self.instances:
            w, h = i.size
            s = (round(h, 3), round(w, 3)) if i.turned else (round(w, 3), round(h, 3))
            if s not in out:
                out.append(s)
        return out

    def size(self) -> tuple:
        """Le brut déclaré du programme : le plus grand de ses formats."""
        s = self.sizes()
        return (max(a for a, _b in s), max(b for _a, b in s)) if s else (0.0, 0.0)

    def count(self) -> int:
        return len(self.instances)


@dataclass
class Plan:
    """Le plan du taraudage des bruts : les programmes (un par motif de trous), les pièces hors de tout brut, celles
    qui débordent de leur brut, celles sans aucun trou de la plaque dessous, celles qui n'ont qu'une vis sur deux
    voulues ; la profondeur (réduite d'après l'épaisseur des bruts, 0 : trop minces)."""
    jobs: list = field(default_factory=list)
    thread: str = ''
    mirror: str = 'y'
    orphans: list = field(default_factory=list)     # pièces hors de tout brut
    overflow: list = field(default_factory=list)    # pièces qui débordent de leur brut (vissées dans ce qu'il couvre)
    bare: list = field(default_factory=list)        # pièces sans trou de la plaque dessous
    short: list = field(default_factory=list)       # pièces à une vis sur deux voulues
    profile: str = ''                               # le nom de la fiche de la plaque
    depth: float = 0.0                              # profondeur taraudée
    wanted: float = 0.0                             # profondeur réglée
    reduced: bool = False                           # réduite : les bruts sont plus minces
    thickness: float = 0.0                          # épaisseur des bruts (0 : inconnue)
    machined: float = 0.0                           # ce que l'usinage de la face enlève
    round_small: int = 0                           # pièces rondes prises pour des trous (Ø au plus `round_limit`)
    round_limit: float = 0.0

    def too_thin(self) -> bool:
        """Les bruts sont trop minces pour être taraudés (épaisseur connue)."""
        return self.thickness > 0 and self.depth <= 0

    def screws(self) -> int:
        return sum(len(i.screws) for j in self.jobs for i in j.instances)

    def blanks(self) -> int:
        return sum(j.count() for j in self.jobs)

    def instances(self) -> list:
        """[(programme, brut posé)] dans l'ordre des programmes."""
        return [(j, i) for j in self.jobs for i in j.instances]


def _parts(item):
    poly = FX.blank_polygon(item)
    return [] if poly is None else list(getattr(poly, 'geoms', [poly]))


def _name(job: Job, taken: set) -> str:
    sizes = job.sizes()
    if len(sizes) == 1:
        base = f'{_g(sizes[0][0])}x{_g(sizes[0][1])}'
    elif len(job.holes) == 2:
        (ax, ay), (bx, by) = job.holes
        base = f'{job.thread or "T"}e{_g(math.hypot(ax - bx, ay - by))}'
    else:
        base = f'{job.thread or "T"}_{len(job.holes)}'
    name, k = base, 2
    while name.lower() in taken:
        name, k = f'{base}-{k}', k + 1
    taken.add(name.lower())
    return name


def plan(blanks, pieces, plate_items, spec: TapSpec, profile=None, skip=(), keepout=()) -> Plan:
    """Le plan du taraudage : `blanks` les bruts, `pieces` les pièces posées sur eux (formes fermées), `plate_items` le
    dessin de la plaque de reprise, `profile` sa fiche (`fixture.PlateProfile` : le filet d'après le Ø dessiné), `skip`
    les cercles à ne pas prendre pour des trous de la plaque, `keepout` les trous des pièces [(x, y, rayon)] : aucune vis
    dont le filet (Ø nominal, plus `spec.margin`) les approche. Une pièce va au brut qui la contient en entier ; une pièce qui déborde va au brut qu'elle couvre le plus,
    vissée dans ce qu'il en couvre, et c'est dit (`overflow`). Chaque vis est dans le brut, à `spec.margin` de son bord.
    Un brut sans pièce est vissé comme une seule pièce."""
    cand = FX.plate_holes(plate_items, spec.min_diameter, spec.max_diameter, skip)
    if spec.common_only:
        cand = FX.common(cand)
    if keepout:                                          # près du trou d'une pièce : le filet y serait entamé
        from .model import THREADS

        def clear(h) -> float:                           # le rayon du filet taraudé (pas le Ø dessiné) + la marge
            t = spec.thread or FX.thread_for(h.diameter, profile)
            return (THREADS[t][0] if t in THREADS else h.diameter) / 2 + max(0.0, float(spec.margin))
        cand = [h for h in cand if all(math.hypot(h.x - x, h.y - y) >= r + clear(h) for x, y, r in keepout)]
    depth, reduced = spec.depth_on()
    out = Plan(mirror=spec.mirror, profile=getattr(profile, 'name', '') or '', depth=depth,
               wanted=round(float(spec.depth), 3), reduced=reduced, thickness=float(spec.thickness),
               machined=float(spec.machined))
    parts = [(b, p) for b in blanks for p in _parts(b)]
    grown = [p.buffer(1e-4) for _b, p in parts]
    inside: dict = {}                                    # les trous de chaque brut, à la marge de son bord

    def holes_in(k):
        if k not in inside:
            shrunk: dict = {}
            inside[k] = [h for h in cand if _fits(parts[k][1], h, spec.margin, shrunk)]
        return inside[k]
    found: list = [[] for _ in parts]                    # les vis de chaque brut
    count = [0] * len(parts)
    for piece in pieces:
        for pp in _parts(piece):
            zone = pp
            k = next((i for i, g in enumerate(grown) if g.contains(pp)), None)
            if k is None:                                # elle déborde : le brut qu'elle couvre le plus
                cover = [(parts[i][1].intersection(pp).area, -i) for i in range(len(parts))]
                best = max(cover) if cover else (0.0, 0)
                if best[0] <= 1e-6:
                    out.orphans.append(piece)
                    continue
                k = -best[1]
                zone = pp.intersection(parts[k][1])
                out.overflow.append(piece)
            count[k] += 1
            got = piece_screws(zone, holes_in(k), spec)
            if not got:
                out.bare.append(piece)
            elif len(got) < screws_wanted(zone, spec):
                out.short.append(piece)
            for h in got:
                if all(abs(h.x - o.x) > 1e-6 or abs(h.y - o.y) > 1e-6 for o in found[k]):
                    found[k].append(h)
    used = []
    by_key: dict = {}
    taken: set = set()
    for k, (b, p) in enumerate(parts):
        alone = not count[k]
        screws = piece_screws(p, holes_in(k), spec) if alone else found[k]
        if not screws:
            continue
        used += screws
        x0, y0, x1, y1 = p.bounds
        w, h = x1 - x0, y1 - y0
        turned = bool(spec.rotate) and h > w + 1e-6
        center = ((x0 + x1) / 2, (y0 + y1) / 2)
        holes_ = local_holes(screws, center, spec.mirror, turned)
        inst = Instance(b, (round(center[0], 4), round(center[1], 4)), (round(w, 4), round(h, 4)), turned,
                        sorted(screws, key=lambda s: (round(s.y, 3), round(s.x, 3))), count[k], alone)
        key = tuple(holes_)
        if key not in by_key:
            by_key[key] = Job('', holes_, '', 0.0)
            out.jobs.append(by_key[key])
        by_key[key].instances.append(inst)
    out.thread = spec.thread or (FX.thread_for(min(h.diameter for h in used), profile) if used else '')
    for j in out.jobs:
        j.thread, j.depth = out.thread, depth
        j.name = _name(j, taken)
    return out


# ------------------------------------------------------------------ fiche de l'opérateur
def row_of(inst: Instance, num=_g) -> str:
    """Où le brut se pose sur la plaque, d'après ses vis : « Y −25.119 » (une rangée), « X −12.5, Y −240 / −260 »
    (une colonne), sinon ses rangées."""
    xs = sorted({round(h.x, 3) for h in inst.screws})
    ys = sorted({round(h.y, 3) for h in inst.screws}, reverse=True)
    if len(ys) == 1:
        return 'Y ' + num(ys[0])
    if len(xs) == 1:
        return f'X {num(xs[0])}, Y ' + ' / '.join(num(y) for y in ys)
    return 'Y ' + ' / '.join(num(y) for y in ys)


def orientation(inst: Instance, mirror: str) -> str:
    """Comment le brut est taraudé (texte traduit) : retourné, couché d'un quart de tour."""
    from ..i18n import tr
    flip = {'': tr('tel qu’il est posé'), 'x': tr('retourné de gauche à droite'),
            'y': tr('retourné de haut en bas')}.get(mirror, '')
    if inst.turned:
        return flip + ', ' + tr('puis tourné d’un quart de tour (sens horaire) : grand côté en X')
    return flip


def sheet_rows(p: Plan, num=_g) -> list:
    """Les lignes de la fiche, une par brut posé : {'program', 'blank', 'row', 'center', 'orientation', 'screws',
    'pieces', 'turned'}."""
    rows = []
    for j, i in p.instances():
        rows.append({'program': j.name, 'blank': f'{num(i.size[0])} × {num(i.size[1])}', 'row': row_of(i, num),
                     'center': f'X {num(i.center[0])}, Y {num(i.center[1])}', 'orientation': orientation(i, p.mirror),
                     'screws': len(i.screws), 'pieces': i.pieces, 'turned': i.turned})
    return rows


def job_rows(p: Plan, num=_g) -> list:
    """Les lignes des programmes : {'program', 'format', 'holes', 'runs', 'thread', 'depth'}."""
    return [{'program': j.name, 'format': ', '.join(f'{num(a)} × {num(b)}' for a, b in j.sizes()),
             'holes': '  '.join(f'({num(x)} ; {num(y)})' for x, y in j.holes), 'runs': j.count(),
             'thread': j.thread, 'depth': j.depth} for j in p.jobs]


def warnings(p: Plan, num=_g) -> list:
    """Ce qui manque au plan, ce qui a été réduit (textes traduits)."""
    from ..i18n import tr
    out = []
    if p.too_thin():
        out.append(tr('Bruts de {0} mm : trop minces pour être taraudés.').format(num(p.thickness)))
    elif p.reduced:
        out.append(tr('Profondeur réduite à {0} mm (au lieu de {1}) : bruts de {2} mm, {3} mm usinés en face, 0,5 mm '
                      'gardés.').format(num(p.depth), num(p.wanted), num(p.thickness), num(p.machined)))
    elif p.jobs and p.thickness <= 0:
        out.append(tr('Épaisseur des bruts inconnue : la profondeur réglée ({0} mm) n’est pas bornée, à vérifier.').format(
            num(p.depth)))
    if p.orphans:
        out.append(tr('{0} pièces hors de tout brut : sans vis.').format(len(p.orphans)))
    if p.overflow:
        out.append(tr('{0} pièces débordent de leur brut : vissées dans ce qu’il en couvre, à vérifier.').format(
            len(p.overflow)))
    if p.round_small:
        out.append(tr('{0} pièces rondes de Ø {1} mm ou moins prises pour des trous : sans vis.').format(
            p.round_small, num(p.round_limit)))
    if p.bare:
        out.append(tr('{0} pièces sans aucun trou de la plaque dessous (trop petites, ou à déplacer).').format(len(p.bare)))
    if p.short:
        out.append(tr('{0} pièces à une seule vis : un seul trou de la plaque dessous.').format(len(p.short)))
    if p.jobs and not p.thread:
        out.append(tr('Aucun filetage ne passe dans ces trous : choisissez-le.'))
    return out


def sheet_text(p: Plan, num=_g) -> str:
    """La fiche de l'opérateur en texte : les programmes, puis chaque brut (programme, brut, rangée de la plaque,
    orientation, vis)."""
    from ..i18n import tr
    lines = [tr('Taraudage des bruts : {0} programmes, {1} bruts, {2} vis {3}').format(
        len(p.jobs), p.blanks(), p.screws(), p.thread or '?')]
    if p.profile:
        lines.append(tr('Plaque : {0}').format(p.profile))
    for r in job_rows(p, num):
        lines.append(tr('Programme {0} : {1} ; {2} fois ; trous {3} ({4}, {5} mm)').format(
            r['program'], r['format'], r['runs'], r['holes'], r['thread'], num(r['depth'])))
    for r in sheet_rows(p, num):
        lines.append('  ' + tr('{0} : brut {1}, rangée {2} (centre {3}) ; {4} ; {5} vis').format(
            r['program'], r['blank'], r['row'], r['center'], r['orientation'], r['screws']))
    lines += warnings(p, num)
    return '\n'.join(lines) + '\n'


def sheet_html(p: Plan, num=_g, title: str = '') -> str:
    """La fiche de l'opérateur en page HTML (à imprimer)."""
    import html
    from ..i18n import tr

    def table(head, rows):
        out = ['<table border="1" cellspacing="0" cellpadding="4"><tr>']
        out += [f'<th>{html.escape(h)}</th>' for h in head]
        out.append('</tr>')
        for r in rows:
            out.append('<tr>' + ''.join(f'<td>{html.escape(str(c))}</td>' for c in r) + '</tr>')
        out.append('</table>')
        return '\n'.join(out)
    head = title or tr('Taraudage des bruts')
    parts = ['<!DOCTYPE html>', '<html><head><meta charset="utf-8">', f'<title>{html.escape(head)}</title>',
             '</head><body>', f'<h1>{html.escape(head)}</h1>',
             '<p>' + html.escape(tr('{0} programmes, {1} bruts, {2} vis {3}').format(
                 len(p.jobs), p.blanks(), p.screws(), p.thread or '?')) + '</p>']
    if p.profile:
        parts.append('<p>' + html.escape(tr('Plaque : {0}').format(p.profile)) + '</p>')
    parts.append(f'<h2>{html.escape(tr("Programmes"))}</h2>')
    parts.append(table([tr('Programme'), tr('Format'), tr('Fois'), tr('Trous (repère du brut)'), tr('Filet')],
                       [(r['program'], r['format'], r['runs'], r['holes'], f'{r["thread"]} {num(r["depth"])} mm')
                        for r in job_rows(p, num)]))
    parts.append(f'<h2>{html.escape(tr("Bruts sur la plaque"))}</h2>')
    parts.append(table([tr('Programme'), tr('Brut'), tr('Rangée'), tr('Centre'), tr('Orientation'), tr('Vis')],
                       [(r['program'], r['blank'], r['row'], r['center'], r['orientation'], r['screws'])
                        for r in sheet_rows(p, num)]))
    for w in warnings(p, num):
        parts.append('<p>' + html.escape(w) + '</p>')
    parts.append('</body></html>')
    return '\n'.join(parts) + '\n'


# ------------------------------------------------------------------ écriture des programmes (modules des machines)
_WRITERS: dict = {}


def register_writer(key: str, label: str, fn) -> None:
    """Un module de machine écrit les programmes de taraudage : `fn(plan, dossier, spec, confirm=None)` → [chemins
    écrits]. Un programme déjà là, au contenu différent : `confirm(chemins)` dit s'il est remplacé (faux : rien n'est
    écrit, [] rendu) ; `confirm=True` remplace ; `confirm=None` (sans fenêtre) : erreur, rien n'est écrit."""
    _WRITERS[str(key)] = (str(label), fn)


def writers() -> list:
    """[(clé, libellé, fonction)] des écritures connues, dans l'ordre où elles ont été données."""
    return [(k, lab, fn) for k, (lab, fn) in _WRITERS.items()]


# ------------------------------------------------------------------ le choix gardé dans le dessin
def store(doc, plate_layer, blank_layer, piece_layer, spec: TapSpec) -> None:
    """Le choix (calques de la plaque, des bruts, des pièces ; réglage) gardé dans le dessin, pour `plan_for_doc`."""
    doc.extra[STORE_KEY] = {'plaque': getattr(plate_layer, 'id', ''), 'bruts': getattr(blank_layer, 'id', ''),
                            'pieces': getattr(piece_layer, 'id', ''), 'spec': spec.to_dict()}


def stored(doc) -> dict:
    d = (getattr(doc, 'extra', None) or {}).get(STORE_KEY)
    return dict(d) if isinstance(d, dict) else {}


def layers_of(doc, choice: dict | None = None):
    """(calque de la plaque, des bruts, des pièces) d'après le choix gardé ; None pour ce qui manque. Sans choix : la
    plaque posée (`fixture.is_plate_layer`) ; ni bruts ni pièces."""
    choice = stored(doc) if choice is None else choice
    by_id = {L.id: L for L in doc.layers}
    plate = by_id.get(choice.get('plaque')) or next((L for L in doc.layers if FX.is_plate_layer(L)), None)
    return plate, by_id.get(choice.get('bruts')), by_id.get(choice.get('pieces'))


def plan_layers(plate_layer, blank_layer, piece_layer, spec: TapSpec) -> Plan:
    """Le plan d'après trois calques : la plaque (sa fiche, `fixture.layer_profile`), les bruts, les pièces."""
    plate_items = list(plate_layer.items) if plate_layer is not None else []
    blank_items = list(blank_layer.items) if blank_layer is not None else []
    piece_items = list(piece_layer.items) if piece_layer is not None and piece_layer is not blank_layer else []
    blanks = FX.find_blanks(blank_items, plate_items, spec.min_diameter, spec.max_diameter)
    pieces = FX.blanks_of(piece_items, max_hole=spec.max_diameter)
    skip = FX.skip_for(blank_items + piece_items + plate_items, blanks)
    # les petits cercles du calque des pièces : dans une pièce, ses trous (aucune vis dessous) ; seuls, des pièces
    # rondes assez petites pour être prises pour des trous (sans vis) : dites
    from shapely.geometry import Point, Polygon
    from ..core import holes
    outlines = [Polygon(pp.exterior) for pc in pieces for pp in _parts(pc)]
    small = [c for it in FX._leaves(piece_items) if (c := holes.circle_of(it)) is not None
             and 2 * c[2] <= spec.max_diameter + 1e-6]
    inner = [c for c in small if any(o.contains(Point(c[0], c[1])) for o in outlines)]
    out = plan(blanks, pieces, plate_items, spec, FX.layer_profile(plate_layer), skip, keepout=inner)
    out.round_limit = float(spec.max_diameter)
    out.round_small = len(small) - len(inner)
    return out


def blank_thickness(doc) -> float:
    """L'épaisseur des bruts du dessin, comme le panneau FAO (`cam_panel.blank_thickness`) : celle du brut 2D du
    réglage FAO s'il en donne une, sinon celle de la plaque du dessin ; 0 : inconnue."""
    from ..core import stock2d
    from . import model
    try:
        stock = stock2d.from_dict(model.setup_of(doc).stock2d)
        if stock.active() and stock.thickness > 0:
            return float(stock.thickness)
    except (AttributeError, TypeError, ValueError):
        pass
    plate = getattr(doc, 'plate', None)
    return max(0.0, float(getattr(plate, 'thickness', 0.0) or 0.0)) if plate is not None else 0.0


def thickness_source(doc) -> str:
    """D'où `blank_thickness` lit l'épaisseur : 'brut' (le brut 2D du réglage FAO), 'plaque' (la plaque du dessin),
    '' (inconnue)."""
    from ..core import stock2d
    from . import model
    try:
        stock = stock2d.from_dict(model.setup_of(doc).stock2d)
        if stock.active() and stock.thickness > 0:
            return 'brut'
    except (AttributeError, TypeError, ValueError):
        pass
    plate = getattr(doc, 'plate', None)
    return 'plaque' if plate is not None and float(getattr(plate, 'thickness', 0.0) or 0.0) > 0 else ''


def set_blank_thickness(doc, thickness: float) -> str:
    """L'épaisseur des bruts écrite là où `blank_thickness` la lit (le brut 2D du réglage FAO, sinon la plaque du
    dessin) ; rend la source écrite ('' : épaisseur inconnue, rien n'est écrit)."""
    from ..core import stock2d
    from . import model
    src = thickness_source(doc)
    if src == 'brut':
        setup = model.setup_of(doc)
        stock = stock2d.from_dict(setup.stock2d)
        stock.thickness = float(thickness)
        setup.stock2d = stock2d.to_dict(stock)
        model.store(doc, setup)
    elif src == 'plaque':
        doc.plate.thickness = float(thickness)
    return src


def plan_for_doc(doc, spec: TapSpec | None = None, thickness: float | None = None) -> Plan | None:
    """Le plan du dessin avec le choix gardé (étape « taraudage des bruts » d'une gamme) ; None : pas de choix gardé
    (ni calque des bruts, ni plaque). L'épaisseur des bruts du dessin (`thickness`, sinon `blank_thickness`), dès
    qu'elle est connue, l'emporte sur celle du réglage gardé : jamais un taraudage d'après les bruts d'un autre
    travail."""
    choice = stored(doc)
    plate, blanks, pieces = layers_of(doc, choice)
    if plate is None or blanks is None:
        return None
    spec = TapSpec.from_dict((spec or TapSpec.from_dict(choice.get('spec'))).to_dict())
    real = blank_thickness(doc) if thickness is None else max(0.0, float(thickness or 0.0))
    if real > 0:
        spec.thickness = real
    return plan_layers(plate, blanks, pieces, spec)
