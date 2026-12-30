"""Gamme à plusieurs outils (manuel de TE, pages 619 à 621) : une ligne par outil, classées du plus gros au plus fin, qui donnent
autant d'opérations liées. Ébauche à la poche, reprises des restes, puis gravure à l'outil conique : avec ses tirés d'angle
(« Finition 3D » du manuel), ou contour 2D sans remontées d'angle.

Relevé dans TE13 sur 65 fichiers de parcours de mes dessins :
- une fraise reste à son rayon + la pente du cône à la profondeur + la surépaisseur, sans compter la pointe, s'il y a un cône dans la liste et que le
  contour est respecté en surface ; sinon à son rayon + la surépaisseur ;
- un cône ne fait pas de passes sur les flancs. Forme par forme et à chaque passe : le fond à sa cote, là où l'outil d'avant n'a pas pu aller, puis le
  contour à cette cote, à la pointe + la pente + la surépaisseur + la pointe du cône suivant. En Finition 3D, ce contour a ses tirés d'angle ; sinon les
  trous viennent avant l'extérieur. En fond de gravure : pas de pente, pas de tirés d'angle. La Finition 2D n'a rien changé sur mes dessins.
Différence voulue : TE reprend en carrés tout l'angle laissé par l'outil d'avant, même quand le contour l'a déjà enlevé (16 mm par angle droit, à vide).
VD ne reprend que ce qui reste : une reprise à la fraise est liée au parcours précédent (`link_previous`, `linkprev.remaining_only`), les morceaux
de son parcours qui n'enlèvent plus rien après ceux des lignes d'avant sont retirés ; le cône ne reprend déjà que ce que l'outil d'avant a laissé
(`cone_step`) : lié, il ne gagnerait presque rien et remonterait plus souvent."""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass

from .model import Operation
from ..core.pathops import bands, offset_region

#: écart toléré entre les angles des outils coniques (°)
ANGLE_TOL = 1e-3


@dataclass
class Step:
    """Une ligne de la gamme."""
    tool_id: str
    mode: str = 'balayage'          # poche : 'balayage' ou 'contournage'
    stepover: float = 0.0           # distance entre passes (mm, 0 : selon l'outil)
    depth: float = 0.0              # profondeur de cette ligne, si elle est moindre que celle de la gamme (mm, 0 : celle de la gamme)
    finish3d: bool = True           # outil conique : tirés d'angle ; sinon contour 2D, sans remontées
    sweep_angle: float = 0.0        # balayage : angle de départ (°)
    step_down: float = 0.0          # profondeur de passe (mm, 0 : fraise, selon l'outil ; cône, en une fois)


def is_cone(tool) -> bool:
    return tool.kind == 'conique' and 0 < tool.angle < 180


def ranked(setup, steps: list, depth: float) -> list:
    """[(ligne, outil)], du plus gros au plus fin, à leur taille et à leur forme : les fraises, puis les outils coniques (rayon
    à la profondeur de la gamme). Les lignes sans outil connu sont laissées de côté. À égalité, l'ordre donné."""
    pairs = [(s, setup.tool(s.tool_id)) for s in steps]
    pairs = [(s, t) for s, t in pairs if t is not None]
    return sorted(pairs, key=lambda p: (is_cone(p[1]), -(p[1].radius_at(depth) if is_cone(p[1]) else p[1].diameter / 2)))


def problem(setup, steps: list, depth: float) -> str:
    """Ce qui empêche la gamme ('' : rien). Le texte est en français : à traduire là où il est montré."""
    pairs = ranked(setup, steps, depth)
    if not pairs:
        return 'Choisissez au moins un outil.'
    if len(pairs) < len(steps):                          # une ligne sans outil (demande du 18/11)
        return 'Choisissez un outil pour chaque ligne de la gamme.'
    ids = [t.id for _s, t in pairs]
    if len(set(ids)) < len(ids):                         # sinon : une reprise des restes de son propre outil
        return 'Le même outil est sur deux lignes : chaque ligne de la gamme a son outil.'
    if depth <= 0:
        return 'La profondeur de la gamme doit être positive.'
    angles = [t.angle for _s, t in pairs if is_cone(t)]
    if angles and max(angles) - min(angles) > ANGLE_TOL:
        return 'Les outils coniques d\'une gamme doivent avoir le même angle.'
    return ''


def build(setup, steps: list, depth: float, *, stock: float = 0.0, contour_ref: str = 'surface', skip_frame: bool = False,
          z_start: float = 0.0, label: str = 'Gamme', relief_band: bool = False, **common) -> list:
    """Les opérations de la gamme, dans l'ordre d'usinage. Elles portent le nom de leur outil (TE, page 619). `common` : ce qui
    va à toutes (objets usinés, hauteurs de dégagement). Sans `problem` : à contrôler avant."""
    pairs = ranked(setup, steps, depth)
    cones = [t for _s, t in pairs if is_cone(t)]
    slope = math.tan(math.radians(cones[0].angle) / 2) if cones and contour_ref != 'fond' else 0.0
    ops: list = []

    def depth_of(step) -> float:
        return step.depth if 0 < step.depth < depth else depth

    cone_depth = next((depth_of(s) for s, t in pairs if is_cone(t)), depth)
    for i, (step, tool) in enumerate(pairs):
        d = depth_of(step)
        kw = dict(common, name=f'{label} : {tool.name}', tool_id=tool.id, depth=d, z_start=z_start, contour_ref=contour_ref,
                  finish_skip_frame=skip_frame, relief_band=relief_band)
        if is_cone(tool):
            later = next((t for _s, t in pairs[i + 1:] if is_cone(t)), None)
            op = Operation(kind='vcarve', stock=stock, ref_tool_id=pairs[i - 1][1].id if i else '', gamme_rule=885,
                           vcarve_mode='passes' if step.finish3d else 'contour', vcarve_offset=later.tip / 2 if later is not None else 0.0,
                           vcarve_step=step.step_down, stepover_mm=step.stepover if step.stepover > 0 else tool.tip / 2, **kw)
        else:
            # le cône prend le bord à partir de cette distance : voir `cone_step`. Relevé dans TE13 : à la profondeur du cône, pas à celle de la fraise
            wall = cone_depth * slope
            if i == 0:
                op = Operation(kind='poche', stock=stock + wall, stepover_mm=step.stepover, step_down=step.step_down,
                               pocket_mode='balayage' if step.mode == 'balayage' else 'concentrique', **kw)
                if step.mode == 'balayage':
                    op.sweep_angle = math.fmod(step.sweep_angle, 360.0)
            else:
                op = Operation(kind='reste', stock=stock + wall, stepover_mm=step.stepover, step_down=step.step_down,
                               ref_tool_id=pairs[i - 1][1].id, gamme_rule=885, **kw)
                op.link_previous = True                   # seulement ce que les lignes d'avant ont laissé, sans passe à vide
        ops.append(op)
    return ops


def chain_of(setup, op) -> list:
    """Les opérations de la gamme de `op` (celles de `build`, à la suite : chacune après la première reprend l'outil
    de celle d'avant, `ref_tool_id`, en reste ou au cône de gamme) ; [op] seule sinon."""
    ops = list(setup.operations)
    i = next((k for k, o in enumerate(ops) if o.id == op.id), None)
    if i is None:
        return [op]

    def linked(k: int) -> bool:
        o, p = ops[k], ops[k - 1]
        return o.kind in ('reste', 'vcarve') and getattr(o, 'gamme_rule', 0) >= 885 and bool(o.ref_tool_id) \
            and o.ref_tool_id == p.tool_id and p.kind in ('poche', 'reste', 'vcarve')
    a, b = i, i
    while a > 0 and linked(a):
        a -= 1
    while b + 1 < len(ops) and linked(b + 1):
        b += 1
    return ops[a:b + 1]


def passage(setup, op) -> float:
    """La largeur que le passage de l'outil de `op` le long des formes usine au fond, depuis elles (mm) : une fraise,
    son tour à r + surépaisseur, soit 2 r + surépaisseur ; un cône, son tour au fond (pointe + pente + surépaisseur +
    ce qu'il laisse au suivant) plus sa pointe — au-delà, son flanc remonte. Gravure en relief : celle de la première
    fraise borne toute la gamme (`band_reach`)."""
    tool = setup.tool(op.tool_id)
    if tool is None:
        return 0.0
    depth = abs(op.depth)
    stock = max(0.0, float(op.stock or 0.0))
    if is_cone(tool):
        tan_h = math.tan(math.radians(tool.angle) / 2)
        slope = 0.0 if getattr(op, 'contour_ref', 'surface') == 'fond' else tan_h
        off = tool.tip / 2 + depth * slope + stock + max(0.0, float(op.vcarve_offset or 0.0))
        return off + tool.tip / 2
    return 2 * tool.radius_at(depth) + stock


def band_reach(setup, op):
    """Gravure en relief limitée au passage de l'outil, dans une gamme (demande du 01/12) : la largeur du passage de
    sa première fraise (`passage`) — elle fait son passage le long des formes, chaque outil suivant ne passe
    qu'entre le passage de l'outil d'avant et les formes : aucun ne va au-delà. None : outil inconnu."""
    width = passage(setup, chain_of(setup, op)[0])
    return width if width > 0 else None


def earlier_lines(setup, op, slope: float, stock: float) -> list:
    """Gravure en relief, cône d'une gamme : la ligne des centres de chaque outil passé avant lui dans la gamme
    (fraise : son rayon de coupe + surépaisseur — une boule : à sa cote ; cône : son tour au fond, comme l'outil d'avant
    de `cone_step`). Sa bande : la plus large. La reprise s'en sert aussi (`slope` 0)."""
    from . import strategies as S
    out = []
    for o in earlier_ops(setup, op):
        t = setup.tool(o.tool_id)
        if t is None or not o.enabled:                   # (désactivée : n'a rien coupé, relief8)
            continue
        if is_cone(t):
            out.append(t.tip / 2 + abs(o.depth) * slope + stock + max(0.0, float(o.vcarve_offset or 0.0)))
        else:
            out.append(S.cut_radius(o, t) + float(o.stock or 0.0))
    return out


def earlier_ops(setup, op) -> list:
    """Les opérations de la gamme de `op` passées avant elle (`chain_of`) ; [] : la première, ou hors gamme."""
    chain = chain_of(setup, op)
    return chain[:next((k for k, c in enumerate(chain) if c.id == op.id), 0)]


def tool_before(ops, k: int, get=getattr):
    """Le rang de l'opération de l'outil d'avant (`ref_tool_id`) d'un cône de gamme `ops[k]`, dont `cone_step` lit la
    profondeur et ce qu'elle laisse : la plus proche avant lui qui a cet outil et les mêmes objets, sinon un objet en
    commun, sinon celle juste avant lui si elle a cet outil. None : aucune (gamme uniforme). Jamais une opération
    d'ailleurs qui a le même outil : le cône d'un logo croyait la fraise passée comme sur l'autre, et laissait de la
    matière au fond (26/12) ; ni un détourage des mêmes objets avec la même fraise : il n'a pas vidé le fond. `get` :
    la lecture d'un champ (`ops` : des opérations, ou leurs dictionnaires)."""
    ref = get(ops[k], 'ref_tool_id', '')
    if not ref:
        return None

    def same(a, b) -> bool:                              # objets nommés des deux côtés : un en commun ; sinon les
        for f in ('items', 'sources'):                   # couleurs d'outil ; l'un nommé, l'autre non : peut-être
            x, y = set(get(a, f, None) or ()), set(get(b, f, None) or ())
            if x and y:
                return bool(x & y)
            if x or y:
                return True
        return True

    def twin(a, b) -> bool:                              # tout groupé par outil : la sienne a exactement ses objets
        return all(set(get(a, f, None) or ()) == set(get(b, f, None) or ()) for f in ('items', 'sources'))
    before = [i for i in range(k - 1, -1, -1) if get(ops[i], 'tool_id', '') == ref
              and get(ops[i], 'kind', '') in ('poche', 'reste', 'vcarve')]
    near = min((i for i in before if same(ops[i], ops[k])), key=lambda i: (not twin(ops[i], ops[k]), -i), default=None)
    return near if near is not None or k - 1 not in before else k - 1    # (un groupe, puis son contenu : à la suite)


def before_state(ops, k: int, get=getattr):
    """Ce qu'un cône de gamme `ops[k]` lit de l'opération de l'outil d'avant (`tool_before`), pour dire son parcours à
    refaire quand elle change ; None : rien (ni cône de gamme, ni outil d'avant)."""
    if get(ops[k], 'kind', '') != 'vcarve' or (get(ops[k], 'gamme_rule', 0) or 0) < 885:
        return None
    i = tool_before(ops, k, get)
    return None if i is None else [float(get(ops[i], f, 0.0) or 0.0) for f in ('depth', 'stock', 'vcarve_offset')]


def chain_toolpaths(doc, setup, op) -> list:
    """Gravure en relief, dans une gamme : les parcours des opérations actives passées avant `op` — ceux que
    `compute_all` ou le panneau ont déjà calculés (`strategies._CHAIN`), sinon calculés ici à la suite (chacune avec
    les parcours d'avant elle). Leur empreinte (`cut_of`) est ce qui a vraiment été vidé, pas les poches entières des
    outils (relief7). Une opération désactivée n'a rien coupé : absente. Rendus dans le repère de la stratégie de
    `op` : décalés de son Z de départ et du relevé du brut 2D (`_stock_rise`), qu'ont déjà les parcours (relief8)."""
    from . import linkprev, strategies as S
    earlier = [o for o in earlier_ops(setup, op) if o.enabled]
    if not earlier:
        return []
    have = {tp.op_id: tp for tp in S._CHAIN.get() or []}
    if all(o.id in have for o in earlier):
        out = [have[o.id] for o in earlier]
    else:
        out = []
        for o in earlier:
            token = S._CHAIN.set(list(out))
            try:
                out.append(S.compute(doc, setup, o))
            finally:
                S._CHAIN.reset(token)
    dz = float(getattr(op, 'z_start', 0.0) or 0.0) + float(getattr(op, '_stock_rise', 0.0) or 0.0)
    if not dz:
        return out
    moved = []
    for tp in out:                                       # (ses empreintes par cote gardées à part : `_level_cuts`)
        c = linkprev._shifted(tp, -dz)
        c._dz = getattr(tp, '_dz', 0.0) - dz
        moved.append(c)
    return moved


#: empreintes par cote des parcours de fraise droite (`_level_cuts`), les dernières : {(parcours, …) : {cote : …}}
_LEVELS: dict = {}
_LEVELS_LOCK = threading.Lock()                          # (le fil d'un calcul annulé peut continuer à côté)


def clear_levels() -> None:
    with _LEVELS_LOCK:
        _LEVELS.clear()


def cut_of(tps, setup, z: float, tol: float, memo: dict | None = None):
    """Ce que les parcours `tps` ont creusé jusqu'à la cote z ou plus bas (`linkprev.cleared`), à `tol` près (des
    arrondis grossiers laisseraient des éclats le long des formes) ; un polygone vide : rien. `memo` : pour plusieurs
    cotes, les fraises droites (rayon constant) ne sont élargies qu'une fois, cote par cote de leurs traits."""
    import shapely
    from . import linkprev, strategies as S
    memo = {} if memo is None else memo
    if 'mills' not in memo:
        rad = max([t.radius_at(-min((m.z for m in tp.moves), default=0.0)) for tp in tps
                   if (t := setup.tool(tp.tool_id)) is not None] + [tol])   # (le rayon coupé au plus, pas le corps)
        memo['qs'] = S._quad_segs(rad, tol)
        flat = [tp for tp in tps if (t := setup.tool(tp.tool_id)) is not None and t.kind == 'fraise']
        memo['others'] = [tp for tp in tps if all(tp is not f for f in flat)]
        levels: dict = {}
        for tp in flat:
            r = setup.tool(tp.tool_id).diameter / 2
            ends = tuple((m.kind, m.x, m.y, m.z) for m in (tp.moves[0], tp.moves[-1])) if tp.moves else ()
            key = (tp.uid, len(tp.moves), ends, getattr(tp, '_dz', 0.0), r, tol, memo['qs'])
            got = _LEVELS.get(key)                        # (la reprise et le cône d'après : élargis une fois)
            if got is None:
                got = _level_cuts(tp, r, tol, memo['qs'])
                with _LEVELS_LOCK:
                    _LEVELS[key] = got
                    while len(_LEVELS) > 8:
                        _LEVELS.pop(next(iter(_LEVELS)))
            for zm, cut in got.items():
                levels.setdefault(zm, []).append(cut)
        memo['mills'] = [(zm, levels[zm]) for zm in sorted(levels)]   # de bas en haut
        memo['cum'] = {0: shapely.Polygon()}              # {nombre de cotes : leur réunion}, à la demande
    k = sum(1 for zm, _c in memo['mills'] if zm <= z + 1e-6)   # tout ce qui est à cette cote ou plus bas
    if k not in memo['cum']:
        j = max(i for i in memo['cum'] if i < k)
        memo['cum'][k] = shapely.union_all([memo['cum'][j]] + [c for _zm, cs in memo['mills'][j:k] for c in cs])
    parts = [memo['cum'][k]]
    if memo['others']:
        got = linkprev.cleared(memo['others'], setup, z, tol, quad_segs=memo['qs'])
        if got is not None:
            parts.append(got)
    return shapely.union_all(parts)


def _level_cuts(tp, r: float, tol: float, qs: int) -> dict:
    """{cote : empreinte des traits de coupe à cette cote} d'un parcours de fraise droite (rayon `r` constant), comme
    `linkprev.cleared` (un trait compte à la cote de son point le plus haut)."""
    import shapely
    from shapely.geometry import LineString, MultiPoint
    from .model import arc_points, split_moves
    runs: dict = {}
    dots: dict = {}
    prev = None
    for m in split_moves(tp.moves):
        here = (m.x, m.y, m.z)
        if prev is not None and m.kind != 'rapid':
            pts = [prev] + (list(arc_points(prev, m, tol)) if m.is_arc else [here])
            for a, b in zip(pts, pts[1:]):
                zm = round(max(a[2], b[2]), 6)
                if zm >= 0:
                    continue
                if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-9:
                    dots.setdefault(zm, []).append(a[:2])
                    continue
                level = runs.setdefault(zm, [])
                if level and level[-1][-1] == a[:2]:
                    level[-1].append(b[:2])
                else:
                    level.append([a[:2], b[:2]])
        prev = here
    out = {}
    for zm in set(runs) | set(dots):
        parts = list(bands([LineString(run) for run in runs.get(zm, [])], r, qs))
        if zm in dots:
            parts.append(MultiPoint(dots[zm]).buffer(r, quad_segs=qs))
        out[zm] = shapely.union_all(parts)
    return out


def mixed_relief(setup, op, tp) -> None:
    """Avertit si la case de relief (pas d'usinage entre le passage de la dernière fraise et le cadre) n'est pas
    cochée pareil sur toutes les opérations de la gamme de `op`."""
    from . import strategies as S
    chain = chain_of(setup, op)
    if len(chain) > 1 and len({S.relief_band(o) for o in chain}) > 1:
        tp.warnings.append('gamme : « pas d’usinage entre le passage de la dernière fraise et le cadre extérieur » '
                           'n’est pas cochée pareil sur toutes ses opérations')


def _polygons(geom) -> list:
    return [p for p in getattr(geom, 'geoms', [geom]) if p.geom_type == 'Polygon' and not p.is_empty]


def cone_step(doc, setup, op, tool, tp, em, here) -> None:
    """Un cône de la gamme, relevé dans TE13 : voir l'en-tête du module. `vcarve_offset` : ce qu'il laisse au cône suivant. `ref_tool_id` : l'outil d'avant,
    dont on déduit ce qu'il a vidé."""
    import copy

    import shapely
    from . import strategies as S
    from .advanced import _body, _check_depth, _floor_step
    from .finish import _overlay, finish_order, finish_te
    tol = setup.tolerance
    lines = S.polylines([g for it in S.source_items(doc, op) if (g := S.item_geometry(it))], tol)
    reg = S.region_from_lines(lines, tol)                # aplatis une fois : la Finition s'en sert aussi
    if reg.is_empty:
        tp.warnings.append('gravure 2,5D : aucun contour fermé')
        return
    tan_h = math.tan(math.radians(tool.angle) / 2)
    rt = tool.tip / 2
    depth = abs(op.depth) if op.depth > 0 else (_body(tool) / 2 - rt) / tan_h
    fond = getattr(op, 'contour_ref', 'surface') == 'fond'
    slope = 0.0 if fond else tan_h
    stock = max(0.0, float(op.stock or 0.0))
    leave = max(0.0, float(op.vcarve_offset or 0.0))
    step = _floor_step(op, rt, tan_h)
    vstep = max(0.0, float(op.vcarve_step or 0.0))
    cotes = S.levels(depth, vstep) if vstep > 0 else [-depth]
    qs = S._quad_segs(max(rt + depth * tan_h, tol), tol)
    region_right = not op.climb
    cmax = None                                          # relief : le fond jusqu'au tour final, à chaque cote, dans ce
    if S.relief_band(op) and S.frames_of(reg) is not None:   # que l'outil d'avant a laissé (demande du 01/12)
        cmax = rt - cotes[-1] * slope + stock + leave
        tp.warnings.append('gravure 2,5D : ' + S.BAND_NOTE)
    prev = setup.tool(op.ref_tool_id) if op.ref_tool_id else None
    prev_is_cone = prev is not None and is_cone(prev)
    # l'opération de l'outil d'avant : sa profondeur et ce qu'elle a laissé. À défaut, celles d'une gamme uniforme
    ops = list(setup.operations)
    k = next((i for i, o in enumerate(ops) if o.id == op.id), None)
    at = tool_before(ops, k) if k is not None and prev is not None else None
    known = ops[at] if at is not None else None
    prev_depth = abs(known.depth) if known is not None and known.depth else depth
    prev_r = 0.0 if prev is None else prev.tip / 2 if prev_is_cone else prev.diameter / 2 if cmax is None else \
        S.cut_radius(known, prev) if known is not None else prev.radius_at(prev_depth)   # (relief : son rayon de
    # coupe, une boule à sa cote, relief7 ; hors relief inchangé, relief8)
    prev_stock = float(known.stock or 0.0) if known is not None else depth * slope + stock
    prev_leave = float(known.vcarve_offset or 0.0) if known is not None else rt
    parts = _polygons(reg)
    tree = shapely.STRtree(parts)
    frames = S.frames_of(reg) if getattr(op, 'finish_skip_frame', False) else None
    is_frame = [frames is not None and frames.covers(p.representative_point()) for p in parts]
    relief = S.relief_parts(op, reg)                     # relief limité au passage de l'outil (demande du 29/11)
    band = beyond = None                                 # (la bande des outils d'avant, et au-delà : toutes les cotes)
    if relief is not None and cmax is not None:
        line = cmax                                      # le fond : jusqu'à la ligne des centres de l'outil d'avant
        if prev is not None:                             # (fraise : r + surépaisseur ; cône : son tour au fond), au
            line = max(cmax, prev_r + (prev_depth * slope + stock + prev_leave if prev_is_cone else prev_stock),
                       *earlier_lines(setup, op, slope, stock))   # moins au tour final ; la plus large des bandes
        band = offset_region(relief[2], line + 1e-6, quad_segs=qs)   # des outils d'avant (une Ø 1 qui n'entre pas où la
        beyond = relief[0].difference(band)              # Ø 2 n'est pas passée ne la rétrécit pas : relief6)
        shapely.prepare(relief[2])
    ramp = bool(op.ramp)
    angle = S.ramp_angle_of(op) if ramp else None
    marks = S.start_marks(doc, op, tol)

    prev_off = prev_r + (prev_depth * slope + stock + prev_leave if prev_is_cone else prev_stock)
    # relief : ce que les outils d'avant de la gamme ont vraiment coupé (leurs parcours), pas leurs poches entières —
    # une reprise ne coupe que là où sa règle du disque l'a laissée (relief7)
    tps = chain_toolpaths(doc, setup, op) if beyond is not None and prev is not None else []
    prev_core = S.erode(reg, prev_off, qs) if prev is not None and not tps else None   # (une fois, pas à chaque cote)
    real: dict = {}
    memo: dict = {}

    def done_at(z: float):
        """Ce que les outils d'avant ont vidé à la cote z. None : rien de connu."""
        if prev is None:
            return None
        if tps:                                           # relief : leurs parcours, à cette cote ou plus bas
            if z not in real:
                real[z] = cut_of(tps, setup, z, tol, memo)
            return real[z]
        if prev_is_cone:                                  # son contour au fond, et son flanc à cette cote
            return offset_region(prev_core, prev_r + max(0.0, prev_depth + z) * slope, quad_segs=qs)
        # relevé dans TE13 : un cône plus profond que la fraise ne reprend pas le fond entre les deux
        return offset_region(prev_core, prev_r, quad_segs=qs)

    room = None                                          # relief : la bande des outils d'avant et ce qu'ils ont coupé,
    if beyond is not None and prev is not None:          # où l'emprise du cône peut déborder (règle du disque)
        room = S.relief_room(band, done_at(cotes[-1]))

    def plan(z: float) -> tuple:
        """Pour la cote z : ({forme : [(morceau du fond, anneaux)]}, {forme : anneaux du contour})."""
        off = rt - z * slope + stock + leave
        base = S.erode(reg, off - 1e-4, qs)               # une branche de la largeur exacte de la pointe garde son axe
        floors: dict = {}
        rings: dict = {}
        opens: dict = {}                                 # relief : le long des formes, sur le contour du cadre
        if base.is_empty:
            return floors, rings, off, base, opens
        keep = True if frames is None else frames      # S.keep_exteriors(op, reg), sans rechercher les cadres à chaque passe
        for poly in _polygons(base):
            who = int(tree.nearest(poly.representative_point()))
            rings.setdefault(who, []).extend(S.rings_of(poly, region_right, exteriors=keep)[::-1])
            if band is not None and frames is not None and frames.covers(poly.representative_point()):
                for pts, closed in S.along_shapes(poly, relief[2], off, region_right, tol, holes=False):
                    (rings if closed else opens).setdefault(who, []).append(pts)   # (le cadre, pas : 29/11)
        inner = S.erode(base, rt, qs)                     # le reste : ce que le passage du contour n'enlève pas
        done = done_at(z)
        if done is not None and not prev_is_cone:
            # relevé dans TE13, cône profond à plusieurs passes : à une passe haute, la bande entre le contour et la paroi de la fraise n'est pas vidée,
            # les passes suivantes l'enlèvent. Restent les angles (la dernière n'en a pas : une fraise qui a laissé
            # plus que prévu, sa surépaisseur montée à la main, et l'anneau restait plein, sans un mot : 26/12)
            arm = prev_stock - (off + rt)
            if arm > 0 and z > cotes[-1] + 1e-9:
                done = offset_region(done, arm, quad_segs=qs)
        todo = inner if done is None or inner.is_empty else _overlay('difference', inner, done)
        todo = todo.buffer(-0.005).buffer(0.005)
        if relief is not None and cmax is not None:      # relief : dans les régions d'un cadre (pair-impair), ce que
            todo = todo.difference(beyond).buffer(-0.005).buffer(0.005)   # l'outil d'avant a laissé entre lui et
            kept = S.relief_touching(todo, relief, line if tps else off + rt, tol)   # les formes, au contact du passage
            todo = S._polys(kept) if kept else shapely.Polygon()     # du contour (01/12, comme la reprise) ; avec ce
            # qu'ont coupé les outils d'avant : dans leur bande (derrière le passage d'un outil, ce qui reste n'est
            # plus au contact des formes, mais de ce qu'il a coupé : relief7)
        if todo.is_empty:
            return floors, rings, off, base, opens
        centers = _overlay('intersection', base, todo.buffer(rt / 2, quad_segs=qs))
        if relief is not None and cmax is not None:      # son emprise en surface tient dans la bande des outils d'avant
            inside = band if room is None else S.erode(room, rt - z * tan_h, qs).intersection(band)
            centers = centers.difference(relief[0]).union(centers.intersection(inside))
        for piece, group in S.rings_by_piece(centers, S.concentric(centers, step, tol), region_right):
            group = group[::-1]                           # du centre vers le bord, comme TE
            who = int(tree.nearest(piece.representative_point()))
            # cadre ignoré : ses angles ne sont pas repris (relief : rien le long du cadre de toute façon)
            if group and not (is_frame[who] and prev is not None and cmax is None
                              and parts[who].exterior.buffer(max(off, prev_stock) + prev_r).covers(piece)):
                floors.setdefault(who, []).append((piece, group))
        return floors, rings, off, base, opens

    plans = [plan(z) for z in cotes]

    def floor(who: int, k: int) -> None:
        pieces = list(plans[k][0].get(who, ()))
        z_from = cotes[k - 1] if k else 0.0
        while pieces:
            at = em.pos[:2] if em.pos is not None else here
            one = min(range(len(pieces)), key=lambda i: pieces[i][0].distance(shapely.Point(at[0], at[1])))
            piece, group = pieces.pop(one)
            if angle:
                S.ramp_floor(em, group, piece.buffer(1e-6), z_from, cotes[k], angle)
            S.mill_rings(em, group, [z_from, cotes[k]], piece.buffer(1e-6), only={1})

    outers = [list(p.exterior.coords) for p in parts]
    order, _tops = finish_order(outers, [shapely.Polygon(c) for c in outers], getattr(op, 'order_mode', 'auto') == 'dessin')
    if op.vcarve_mode == 'passes' and not fond:
        one = copy.copy(op)
        one.stock = stock + leave
        one.ramp = False                                  # relevé dans TE13 : plongée active ou non, les sommets restent en Z 0 ; seuls les fonds sont en rampe

        def by_shape(closed: list, polys: list) -> list:
            who = tree.nearest(shapely.points([tuple(c[0][:2]) for c in closed])).tolist()
            contours: dict = {}
            for c, w in enumerate(who):
                outer = polys[c].covers(parts[w].representative_point())
                if not (outer and is_frame[w]):           # relevé dans TE13 : le cadre seul, pas les formes sans trou
                    contours.setdefault(w, []).append((not outer, c))
            return [([c for _o, c in sorted(contours.get(w, []))], lambda k, w=w: floor(w, k)) for w in order]
        finish_te(doc, setup, one, tool, tp, em, here, by_shape=by_shape, lines=lines, reg=reg)
    else:
        visits = [(w, k) for k in range(len(cotes)) for w in order] if getattr(op, 'pass_order', 'poche') == 'global' else             [(w, k) for w in order for k in range(len(cotes))]
        for w, k in visits:
            floor(w, k)
            off = plans[k][2]
            chains = [(pts, True) for pts in plans[k][1].get(w, ())]
            chains, fixed = S.apply_starts(chains, marks, off + 1.0, off)
            for pts, _c in chains:
                if pts[0] not in fixed:
                    pts = S._start_nearest(pts, True, em.pos)
                S.cut_chain(em, pts, True, [cotes[k]], ramp=ramp, ramp_angle=S.ramp_angle_of(op), z_start=cotes[k - 1] if k else 0.0)
            for pts in plans[k][4].get(w, ()):          # relief : le long d'une forme fondue dans le contour du cadre
                S.cut_chain(em, pts, False, [cotes[k]], ramp=ramp, ramp_angle=S.ramp_angle_of(op),
                            z_start=cotes[k - 1] if k else 0.0)
        off, base = plans[-1][2], plans[-1][3]
        if base.is_empty:
            tp.warnings.append(f'contour 2D : formes plus étroites que le cône à {depth:g} mm de profondeur (il faut {2 * off:.3f} mm) ; '
                               'réduire la profondeur ou le décalage')
    _check_depth(tp, tool, cotes)
