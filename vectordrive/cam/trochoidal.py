"""Usinage trochoïdal : rainure le long d'un tracé, détourage, poche — l'outil avance en boucles, chacune ne prenant
qu'un mince croissant de matière.

Un seul principe, d'où vient la sûreté. Le centre de l'outil décrit des cercles (centre c, rayon r) ; un cercle parcouru
en entier dégage tout le disque (c, r + rayon de l'outil), et le centre de l'outil peut ensuite aller partout dans le
disque (c, r) sans rien couper. L'arc de l'outil dans la matière pendant une boucle qui suit une boucle déjà faite se
calcule exactement (`engagement`), et tout ce qui a été dégagé d'autre ne peut que le réduire. Chaque pas est pris au
plus long qui tient dans l'angle demandé : c'est vrai en ligne droite, dans les angles, dans une poche et à
l'élargissement du trou d'entrée.

- Rainure et détourage : des boucles de même rayon le long d'un axe ; les angles rentrants, où une boucle entière
n'entre pas, par des boucles de plus en plus petites vers le coin, jusqu'à la forme finie.
- Poche : des boucles aussi grandes que la place le permet, le long de l'axe médian de la poche (Voronoï), puis les
coins.
- Le retour se fait dans ce qui est déjà dégagé : aucun contact avec la matière.

L'entrée en hélice ou en rampe coupe en bout, sur la seule hauteur dont elle descend par tour : l'angle d'engagement
demandé vaut une fois l'outil au fond."""
from __future__ import annotations

import copy
import json
import math
import re
import unicodedata
from functools import lru_cache
from types import SimpleNamespace

from ..core.numpy_tard import np

from ..core import progress
from ..core.pathops import offset_region
from . import troch_native
from .advanced import _voronoi_edges
from .model import Move, Operation, Rate, op_feed, troch_auto

#: géométries : ce qu'on usine
GEOMETRIES = ('rainure', 'detourage', 'poche')
#: tolérance sur « déjà dégagé » (mm)
EPS = 1e-6
#: pas d'office : part du diamètre de l'outil (celle de l'ancienne case « Trochoïdal » du détourage)
STEP_PCT = 10.0
#: rainure d'office : part du diamètre (idem)
WIDTH_RATIO = 1.5
#: plus grand angle accepté : au-delà de 120° ce n'est plus du trochoïdal
ANGLE_MAX = 120.0
#: mode automatique : l'avance de la fiche, relevée de l'amincissement du copeau, jamais plus que tant de fois
THIN_MAX = 2.0
#: … et dans un parcours calculé avant ce plafond (`Operation.troch_rule` 0), tant qu'il n'est pas recalculé
THIN_BEFORE = 1.5
#: … et le retour, qui ne coupe pas, tant de fois plus vite que la coupe
BACK_RATIO = 1.5
#: le champ du pas, selon son unité
STEP_FIELDS = {'pct': 'troch_pct', 'mm': 'troch_pitch', 'angle': 'troch_angle'}
#: réglages qu'il décide seul (ceux du mode manuel, gardés dans l'opération, ne comptent pas)
AUTO = {'troch_slot': 0.0, 'troch_loop': 'd', 'troch_return': 0.0, 'troch_lift': 0.0, 'troch_chip': 0.0,
        'troch_entry': 'helice', 'troch_entry_angle': 3.0, 'troch_entry_d': 0.0, 'troch_exit': 'centre',
        'troch_fin_n': 1, 'troch_fin_e': 0.0, 'troch_corner_step': 100.0, 'troch_corner_feed': 100.0,
        'troch_reverse': False}
#: les trois crans du curseur d'agressivité (0 à 100) : un point de départ à vérifier, pas une table de coupe
NOTCHES = (('prudent', 'Prudent', 0), ('courant', 'Courant', 50), ('pousse', 'Poussé', 100))
#: ce qu'il règle, aux trois crans : pas (% du Ø), hauteur par passe (part de la longueur utile), copeau (part de celui
#: que donnent l'avance, la broche et les dents de la fiche : jamais plus), avance dans les angles (part de celle qui
#: garde ce copeau) et retour (fois l'avance de coupe)
PUSH = {'pct': (5.0, STEP_PCT, 15.0), 'down': (0.5, 1.0, 1.0), 'chip': (0.8, 1.0, 1.0), 'corner': (0.7, 1.0, 1.0),
        'back': (1.0, BACK_RATIO, 2.0)}
#: le tableau des crans par matière : ce que l'utilisateur y règle, sa clé dans les réglages, ses bornes (ap jamais plus
#: que la longueur utile)
TABLE_KEYS = ('pct', 'down')
TABLE_KEY = 'fao/trochoidal_crans'
TABLE_LIMITS = {'pct': (0.2, 75.0), 'down': (0.05, 1.0)}
#: matières du tableau (noms et motifs de `io.mail_request.MATERIALS`) ; toutes partent de
#: `PUSH` ; '' : « Autre matière »
MATERIALS = ('Laiton', 'Aluminium', 'Acier', 'Inox', 'Cuivre', 'Bronze', 'Composite aluminium', 'PMMA', 'Polycarbonate',
             'PVC', 'Stratifié', 'Plastique', 'Bois')
#: fraise longue : au-delà de tant de fois le Ø, le haut du curseur se resserre, jusqu'à `PUSH_LEAST`
SLENDER, PUSH_LEAST = 4.0, 50
#: fraise fine (Ø, mm) : le curseur ne dépasse pas `PUSH_THIN`
THIN_TOOL, PUSH_THIN = 2.0, 75


# --- géométrie d'une boucle ----------------------------------------------------------------
@lru_cache(maxsize=None)
def half_loop() -> tuple:
    """La moitié montante d'une boucle (cosinus et sinus de ses points) : l'engagement y est le plus grand."""
    phi = np.linspace(-math.pi, 0.0, 361)
    return np.cos(phi), -np.sin(phi)


def engagement(ra: float, v: float, r: float, R: float) -> float:
    """Le plus grand arc de l'outil (rayon R) dans la matière (°) pendant une boucle de rayon `r`, son centre à `v` de
    celui d'une boucle déjà faite de rayon `ra`. En un point à `d` du centre de celle-ci, la matière commence à
    ra + R : l'outil y touche sur l'angle `t` de part et d'autre de la direction qui l'éloigne ; ce qui est derrière
    lui vient d'être coupé par la boucle elle-même."""
    if v + r <= ra + 1e-12:
        return 0.0
    cos, sin = half_loop()
    x, y = v + r * cos, r * sin
    d = np.maximum(np.hypot(x, y), 1e-12)
    t = np.where(d > ra, np.arccos(np.clip(((ra + R) ** 2 - d * d - R * R) / (2 * d * R), -1.0, 1.0)), 0.0)
    lean = np.arcsin(np.clip(v * sin / d, -1.0, 1.0))    # entre « loin de la boucle d'avant » et « loin de la mienne »
    return math.degrees(float(np.minimum(2 * t, t + lean).max()))


@lru_cache(maxsize=4096)
def step_of(angle: float, loop: float, R: float) -> float:
    """Pas (mm) qui donne cet angle d'engagement (°) à une boucle de rayon `loop` après une pareille."""
    got = troch_native.largest(0, angle, loop, R, 2 * loop)
    return got if got is not None else _largest(lambda v: engagement(loop, v, loop, R) <= angle, 2 * loop)


def widening(angle: float, ra: float, most: float, R: float) -> float:
    """De combien une boucle peut grandir (rayon et centre) après une boucle de rayon `ra`, tangentes derrière."""
    got = troch_native.largest(1, angle, ra, R, most)
    return got if got is not None else _largest(lambda v: engagement(ra, v, ra + v, R) <= angle, most)


def _largest(ok, most: float) -> float:
    """Le plus grand v ≤ `most` où ok(v), croissant : vrai puis faux."""
    if ok(most):
        return most
    lo, hi = 0.0, most
    for _k in range(24):
        mid = (lo + hi) / 2
        if ok(mid):
            lo = mid
        else:
            hi = mid
    return lo


def angle_of(step: float, loop: float, R: float) -> float:
    """Angle d'engagement (°) d'une boucle de rayon `loop` qui avance de `step` mm."""
    return engagement(loop, step, loop, R)


def flute_count(tool) -> int:
    """Nombre de dents de la fiche de l'outil ; 0 : inconnu."""
    for v in (getattr(tool, 'flutes', 0), (getattr(tool, 'geometry', None) or {}).get('Z')):
        try:
            if int(v or 0) > 0:
                return int(v)
        except (TypeError, ValueError):
            pass
    return 0


def feed_for_chip(chip: float, angle: float, teeth: int, spindle: float) -> float:
    """Avance (mm/min) qui donne l'épaisseur de copeau `chip` (mm) au plus épais : un engagement de moins de 90° amincit
    le copeau (épaisseur = avance par dent × sinus de l'angle), l'avance le compense. 0 : il manque une donnée."""
    if chip <= 0 or teeth <= 0 or spindle <= 0 or angle <= 0:
        return 0.0
    return chip / math.sin(math.radians(min(angle, 90.0))) * teeth * spindle


def _f(op, name: str) -> float:
    try:
        return float(getattr(op, name, 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def push_most(tool) -> tuple:
    """(cran le plus haut permis à cet outil, pourquoi) : 100, moins pour une fraise longue ou fine."""
    D = float(getattr(tool, 'diameter', 0.0) or 0.0)
    if D <= 0:
        return 100, ''
    slender = max(float(getattr(tool, n, 0.0) or 0.0) for n in ('cut_length', 'stickout')) / D
    long = 100 - 12.5 * max(0.0, slender - SLENDER)
    most = int(max(PUSH_LEAST, min(100, long)))
    if D < THIN_TOOL and most > PUSH_THIN:
        return PUSH_THIN, 'fine'
    return most, 'longue' if most < 100 else ''


# --- les crans par matière -----------------------------------------------------------------
def folded(text: str) -> str:
    """Un nom de matière sans accents, casse ni espaces doubles."""
    plain = unicodedata.normalize('NFD', str(text or '').casefold())
    return ' '.join(''.join(c for c in plain if unicodedata.category(c) != 'Mn').split())


def plain_row() -> dict:
    """Les crans d'origine, les mêmes pour toutes les matières."""
    return {k: PUSH[k] for k in TABLE_KEYS}


def clean_row(row, base: dict | None = None) -> dict:
    """Une ligne du tableau bornée ; une valeur manquante ou illisible : celle de `base` (d'office, l'origine)."""
    base, out = base or plain_row(), {}
    for k in TABLE_KEYS:
        got = row.get(k) if isinstance(row, dict) else None
        got = got if isinstance(got, (list, tuple)) and len(got) == len(NOTCHES) else base[k]
        vals = []
        for v, b in zip(got, base[k]):
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = b
            vals.append(min(TABLE_LIMITS[k][1], max(TABLE_LIMITS[k][0], v)) if math.isfinite(v) else b)
        out[k] = tuple(vals)
    return out


def ordered_table(table: dict) -> dict:
    """Le tableau dans son ordre : les matières connues, celles de l'utilisateur, « Autre matière »."""
    own = sorted((n for n in table if n and n not in MATERIALS), key=folded)
    return {n: table.get(n) or plain_row() for n in (*MATERIALS, *own, '')}


def load_table(settings) -> dict:
    """{matière: {'pct': (…), 'down': (…)}} : le tableau de l'utilisateur ; illisible : celui d'origine."""
    raw = settings.value(TABLE_KEY, '') if settings is not None else ''
    try:
        data = json.loads(raw) if isinstance(raw, str) and raw else {}
    except ValueError:
        data = {}
    return ordered_table({str(n): clean_row(r) for n, r in data.items()} if isinstance(data, dict) else {})


def save_table(settings, table: dict) -> None:
    """Garde ce que l'utilisateur a changé ou ajouté (les réglages survivent aux mises à jour)."""
    keep = {n: {k: list(v) for k, v in clean_row(r).items()} for n, r in table.items()
            if clean_row(r) != plain_row() or (n and n not in MATERIALS)}
    settings.setValue(TABLE_KEY, json.dumps(keep, ensure_ascii=False))


def drawing_material(doc) -> str:
    """La matière que dit le dessin : celle de sa plaque, sinon de son brut (2D, puis 3D) ; '' : aucune."""
    extra = getattr(doc, 'extra', None)
    fao = extra.get('fao') if isinstance(extra, dict) else None
    fao = fao if isinstance(fao, dict) else {}
    said = [getattr(getattr(doc, 'plate', None), 'material', '')]
    said += [(fao.get(k) or {}).get('material') for k in ('stock2d', 'stock3d') if isinstance(fao.get(k), dict)]
    return next((str(v).strip() for v in said if str(v or '').strip()), '')


def material_row(text: str, table: dict) -> str:
    """La ligne du tableau pour la matière `text` : le même nom, sinon la seule matière que `text` cite (« Laiton
    CuZn39 » : Laiton ; « acier inoxydable » : Inox) ; aucune, ou plusieurs : '' (« Autre matière »)."""
    want = folded(text)
    if not want:
        return ''
    for n in table:
        if n and folded(n) == want:
            return n
    from ..io.mail_request import MATERIALS as KNOWN     # les mêmes noms que ceux lus dans une demande
    words, found = dict(KNOWN), []
    for n in table:
        if n:
            pat = words.get(n) if n in MATERIALS else None
            where, pat = (str(text), pat) if pat else (want, re.escape(folded(n)))
            found += [(n, m.start(), m.end()) for m in re.finditer(rf'(?<![\w])(?:{pat})(?![\w])', where, re.I)]
    # un nom dans un plus long (« alu » dans « composite alu ») ne compte pas
    names = {n for n, a, b in found if not any(c <= a and b <= d and d - c > b - a for _m, c, d in found)}
    return names.pop() if len(names) == 1 else ''


def taken(name: str, table: dict) -> dict:
    """La ligne `name` du tableau, telle qu'une opération la garde (`Operation.troch_table`)."""
    name = name if name in table else ''
    return {'mat': name, **{k: list(v) for k, v in clean_row(table.get(name)).items()}}


def adopted(doc, settings) -> dict:
    """Ce que prend une opération neuve : la ligne de la matière du dessin."""
    table = load_table(settings)
    return taken(material_row(drawing_material(doc), table), table)


def aged(ops) -> set:
    """Les opérations à l'avance automatique calculées avant le plafond d'aujourd'hui."""
    return {o.id for o in ops if troch_auto(o) and not _f(o, 'feed') > 0 and o.troch_rule < Operation.troch_rule}


def renew(ops) -> list:
    """Avant un calcul : ces opérations (`aged`) passent au plafond d'aujourd'hui ; rend celles qui changent."""
    ids = aged(ops)
    changed = [o for o in ops if o.id in ids]
    for o in changed:
        o.troch_rule = Operation.troch_rule
    return changed


def thin_max(op) -> float:
    """L'avance automatique ne dépasse pas tant de fois celle de la fiche."""
    return THIN_MAX if int(_f(op, 'troch_rule')) >= 1 else THIN_BEFORE


def pushed(op, tool) -> SimpleNamespace:
    """Ce que règle le curseur d'agressivité de l'opération pour cet outil : `PUSH`, ae et ap tels que l'opération les a
    pris au tableau de sa matière (`troch_table`), entre les crans."""
    most, why = push_most(tool)
    asked = min(100, max(0, int(_f(op, 'troch_push'))))
    at = min(asked, most)
    table = getattr(op, 'troch_table', None)
    notches = {**PUSH, **clean_row(table)} if table else PUSH
    return SimpleNamespace(at=at, most=most, why=why, held=asked > most,
                           **{k: float(np.interp(at, (0, 50, 100), v)) for k, v in notches.items()})


def resolved(op, tool):
    """L'opération telle qu'elle est usinée : en mode automatique, une copie aux réglages d'office ; le pas (ae) et la
    profondeur par passe (ap) laissés à 0 suivent le curseur, donnés ils restent, comme l'avance et la surépaisseur."""
    if not troch_auto(op):
        return op
    push = pushed(op, tool)
    op = copy.copy(op)
    for k, v in AUTO.items():
        setattr(op, k, v)
    if not _f(op, STEP_FIELDS.get(op.troch_by, 'troch_pct')) > 0:
        op.troch_by, op.troch_pct = 'pct', push.pct
    if not _f(op, 'troch_down') > 0:
        op.troch_down = push.down * float(getattr(tool, 'cut_length', 0.0) or 0.0)
    return op


def _reference(op, D: float) -> tuple:
    """(largeur de rainure, passes de finition, leur épaisseur, rayon de la boucle de référence)."""
    stock = max(0.0, _f(op, 'stock'))
    passes = max(0, min(20, int(_f(op, 'troch_fin_n'))))
    skin = (_f(op, 'troch_fin_e') if _f(op, 'troch_fin_e') > 0 else max(0.02 * D, 0.02)) if passes else 0.0
    left = passes * skin                                 # laissé par les boucles pour la finition
    width = _f(op, 'troch_slot') if _f(op, 'troch_slot') > 0 else WIDTH_RATIO * D
    if op.troch_geom == 'poche':
        loop = D / 2                                     # boucle de référence du pas : deux diamètres
    elif op.troch_geom != 'detourage' and op.troch_side not in ('gauche', 'droite'):
        loop = (width - D) / 2 - stock - left
    else:
        loop = (width - D - stock - left) / 2
    return width, passes, skin, loop


@lru_cache(maxsize=4096)
def _step(by: str, pct: float, pitch: float, angle: float, loop: float, D: float) -> tuple:
    """(pas, angle d'engagement, pas demandé s'il a fallu le réduire, sinon 0)."""
    R = D / 2
    if by == 'angle' and angle > 0:
        angle = min(ANGLE_MAX, max(5.0, angle))
        return step_of(angle, loop, R), angle, 0.0
    step = pitch if by == 'mm' and pitch > 0 else (pct if by == 'pct' and pct > 0 else STEP_PCT) / 100 * D
    most, asked = step_of(ANGLE_MAX, loop, R), 0.0
    if step > most:
        step, asked = most, step
    step = max(step, 0.002 * D)
    return step, angle_of(step, loop, R), asked


def thinning(op, tool) -> float:
    """Mode automatique : ce qui multiplie l'avance de la fiche de l'outil. Sous 90° d'engagement le copeau est plus
    mince que l'avance par dent (× sinus de l'angle) ; l'avance le compense, au plus × `thin_max` ; le bas du curseur
    vise un copeau plus mince que celui de la fiche."""
    D = float(getattr(tool, 'diameter', 0.0) or 0.0)
    if D <= 0:
        return 1.0
    chip, most = pushed(op, tool).chip, thin_max(op)
    op = resolved(op, tool)
    loop = max(_reference(op, D)[3], 0.03 * D)
    angle = _step(op.troch_by, _f(op, 'troch_pct'), _f(op, 'troch_pitch'), _f(op, 'troch_angle'), loop, D)[1]
    return chip * min(most, slimming(angle))


def slimming(angle: float) -> float:
    """Ce que l'avance doit gagner pour rendre au copeau l'épaisseur que lui ôte un engagement de `angle` °."""
    return 1 / math.sin(math.radians(min(90.0, max(1.0, angle))))


def settings(op, tool, depth: float | None = None):
    """Les réglages de l'opération, les zéros remplacés par leur valeur d'office (tirée de l'outil), bornés ; `error` :
    pourquoi rien ne peut être usiné ('' : rien ne l'empêche) ; `notes` : ce qui a été ramené dans ses bornes."""
    D = float(tool.diameter)
    R = D / 2
    s = SimpleNamespace(D=D, R=R, error='', notes=[], auto=troch_auto(op))
    s.push, given = pushed(op, tool), op
    op = resolved(op, tool)
    s.geom = op.troch_geom if op.troch_geom in GEOMETRIES else 'rainure'
    s.depth = abs(float(op.depth if depth is None else depth))
    s.stock = max(0.0, _f(op, 'stock'))
    s.width, s.passes, s.skin, s.loop = _reference(op, D)
    s.left = s.passes * s.skin                           # laissé par les boucles pour la finition
    least = 0.03 * D
    if tool.kind != 'fraise' or getattr(tool, 'family', '') in ('tslot', 'filetage'):
        s.error = 'usinage trochoïdal : une fraise droite est attendue'
    elif D <= 0:
        s.error = 'usinage trochoïdal : l’outil n’a pas de diamètre'
    elif s.loop < least:
        need = D + 2 * least + (2 if s.geom == 'rainure' and op.troch_side not in ('gauche', 'droite') else 1) * (
            s.stock + s.left)
        s.error = (f'usinage trochoïdal : rainure de {s.width:g} mm trop étroite pour une fraise de Ø {D:g} mm avec '
                   f'ses surépaisseurs — au moins '
                   f'{math.ceil(need * 100) / 100:g} mm, ou un outil plus petit')
    loop = max(s.loop, least)
    s.step, s.angle, asked = _step(op.troch_by, _f(op, 'troch_pct'), _f(op, 'troch_pitch'), _f(op, 'troch_angle'),
                                   loop, D) if D > 0 else (0.0, 0.0, 0.0)
    if asked:
        s.notes.append(f'usinage trochoïdal : pas de {asked:g} mm ramené à {s.step:.3g} mm (engagement de '
                       f'{ANGLE_MAX:g}° au plus)')
    s.corner_step = min(100.0, max(10.0, _f(op, 'troch_corner_step') or 100.0)) / 100
    s.corner_feed = min(100.0, max(10.0, _f(op, 'troch_corner_feed') or 100.0)) / 100
    s.shape = 'cercle' if op.troch_loop == 'cercle' else 'd'
    s.lift = max(0.0, _f(op, 'troch_lift'))
    useful = float(tool.cut_length or 0.0)
    s.down = _f(op, 'troch_down') if _f(op, 'troch_down') > 0 else (useful if useful > 0 else s.depth)
    s.own_step = s.auto and _f(given, STEP_FIELDS.get(given.troch_by, 'troch_pct')) > 0     # donnés à la main
    s.own_down = s.auto and _f(given, 'troch_down') > 0
    s.passes_z = max(1, math.ceil(s.depth / s.down - 5e-3)) if s.down > 0 else 1    # passes égales, jusqu'au fond
    s.ap = s.depth / s.passes_z
    if s.auto and useful <= 0 and _f(op, 'troch_down') <= 0 and not s.error:
        s.error = ('usinage trochoïdal : la fiche de l’outil ne dit pas sa longueur utile — donner la profondeur par '
                   'passe (ap)')
    s.entry = op.troch_entry if op.troch_entry in ('helice', 'rampe', 'trou', 'dehors') else 'helice'
    s.slope = min(45.0, max(0.2, _f(op, 'troch_entry_angle') or 3.0))
    s.entry_d = _f(op, 'troch_entry_d')
    s.feed = op_feed(op, tool)
    s.sheet = _f(op, 'feed') or float(getattr(tool, 'feed', 0.0) or 0.0)     # donnée par l'opération ou la fiche
    s.gain = s.feed / s.sheet if s.sheet > 0 else 1.0    # mode automatique : l'amincissement du copeau
    s.thin, s.thin_max = slimming(s.angle), thin_max(op)     # … ce qu'il demande, et le plafond
    if s.auto and s.sheet <= 0:
        s.notes.append('usinage trochoïdal : la fiche de l’outil n’a pas d’avance — la donner dans « Vitesses »')
    if s.auto:                                           # dans les angles : l'avance de la fiche, sans la compenser
        s.corner_feed = s.push.corner * min(1.0, 1 / max(s.gain, 1e-9)) if s.gain > 1 else s.push.corner
    s.back = _f(op, 'troch_return') or s.feed * (s.push.back if s.auto else 1.0)
    s.enter = float(getattr(tool, 'ramp_feed', 0.0) or 0.0) or float(op.plunge or tool.plunge or 0.0)
    s.teeth = flute_count(tool)
    s.spindle = float(op.spindle or tool.spindle or 0.0)
    s.chip = max(0.0, _f(op, 'troch_chip'))
    s.advice = feed_for_chip(s.chip, s.angle, s.teeth, s.spindle)
    s.fz = s.feed / (s.teeth * s.spindle) if s.teeth and s.spindle else 0.0
    s.thick = s.fz * math.sin(math.radians(min(s.angle, 90.0)))      # copeau réel, au plus épais
    return s


def loop_seconds(s, loop: float | None = None) -> float:
    """Temps d'une boucle en ligne droite (s), sans les accélérations."""
    r = s.loop if loop is None else loop
    if s.feed <= 0 or s.back <= 0 or r <= 0:
        return 0.0
    b = math.asin(min(1.0, s.step / (2 * r)))
    cut = r * (math.pi + 2 * b)
    back = 2 * r * math.cos(b) if s.shape == 'd' else 2 * math.pi * r - cut + s.step
    return 60 * (cut / s.feed + back / s.back)


def removal(s) -> float:
    """Débit de matière moyen (cm³/min) d'une boucle en ligne droite, une passe pleine."""
    t = loop_seconds(s)
    ap = s.ap if s.depth > 0 else s.down
    return s.step * 2 * (s.loop + s.R) * ap / t * 60 / 1000 if t > 0 else 0.0


# --- boucles dans la matière ------------------------------------------------------------------
class Rim:
    """Le plus grand rayon permis à une boucle en un point : `base` + `sign` × la distance à `line`, au moins `least`."""

    def __init__(self, line, base: float = 0.0, sign: float = 1.0, least: float = -math.inf):
        self.line, self.base, self.sign, self.least = line, base, sign, least
        self.wall = troch_native.wall(line)              # None : mesurée par shapely

    def __call__(self, x, y) -> float:
        if self.wall is not None:
            d = self.wall.distance(x, y)
        else:
            from shapely.geometry import Point
            d = self.line.distance(Point(x, y))
        return max(self.least, self.base + self.sign * d)


class Clearing:
    """Ce que les boucles ont dégagé à une cote (des disques où le centre de l'outil est libre), et le trajet, à plat :
    [(genre, x, y, cx, cy)] — 'coupe' et 'angle' (arcs de coupe, le second ralenti), 'retour' (droite, dans le dégagé),
    'tour' (arc de retour, dans le dégagé), 'saut' (relevé, déplacé, redescendu dans le dégagé)."""

    def __init__(self, s, ccw: bool):
        self.s, self.sg = s, 1.0 if ccw else -1.0
        self.n = 0
        self.C = np.zeros((256, 3))                      # x, y, r
        self.parent: list = []
        self.out: list = []
        self.pos = None
        self.at = 0                                      # le disque où est l'outil
        self.start = None
        self.rims: dict = {}                             # le bord de chaque coin (`corner`), lu une fois

    # --- ce qui est dégagé
    def add(self, x, y, r, parent) -> int:
        if self.n == len(self.C):
            self.C = np.vstack([self.C, np.zeros_like(self.C)])
        self.C[self.n] = x, y, r
        self.parent.append(parent)
        self.n += 1
        return self.n - 1

    def gap(self, P) -> np.ndarray:
        """Distance de chaque point au plus proche endroit libre pour le centre de l'outil (≤ 0 : libre)."""
        P = np.atleast_2d(P)
        got = troch_native.gap(self.C, self.n, P, self.s.D)
        if got is not None:
            return got
        C = self.C[:self.n]
        lo, hi = P.min(0), P.max(0)
        near = C[(C[:, 0] + C[:, 2] >= lo[0] - self.s.D) & (C[:, 0] - C[:, 2] <= hi[0] + self.s.D)
                 & (C[:, 1] + C[:, 2] >= lo[1] - self.s.D) & (C[:, 1] - C[:, 2] <= hi[1] + self.s.D)]
        if not len(near):
            return np.full(len(P), np.inf)
        out = np.full(len(P), np.inf)
        for k in range(0, len(near), 512):
            c = near[k:k + 512]
            out = np.minimum(out, (np.hypot(P[:, :1] - c[:, 0], P[:, 1:2] - c[:, 1]) - c[:, 2]).min(1))
        return out

    def holder(self, p) -> int:
        """Le disque libre qui tient le mieux le point `p`."""
        got = troch_native.holder(self.C, self.n, p)
        if got is not None:
            return got
        C = self.C[:self.n]
        return int(np.argmin(np.hypot(C[:, 0] - p[0], C[:, 1] - p[1]) - C[:, 2]))

    def free_line(self, a, b) -> bool:
        L = math.dist(a, b)
        if L < 1e-9:
            return True
        # puis finement : les crêtes entre deux petites boucles
        counts = [min(4000, max(6, math.ceil(L / (part * self.s.D)))) for part in (0.02, 0.003)]
        got = troch_native.free_line(self.C, self.n, a, b, counts, self.s.D, EPS)
        if got is not None:
            return got
        for n in counts:
            t = np.linspace(0, 1, n + 1)[:, None]
            if not bool((self.gap(np.asarray(a) * (1 - t) + np.asarray(b) * t) <= EPS).all()):
                return False
        return True

    # --- déplacements dans le dégagé
    def go(self, p, home: int) -> None:
        """Rejoindre `p`, dans le disque `home`, sans toucher la matière : tout droit si c'est dégagé, sinon par les
        centres des boucles déjà faites ; trop long : relevé."""
        if self.pos is None:
            self.out.append(('saut', *p, 0.0, 0.0))
        elif math.dist(self.pos, p) > 1e-9:
            if self.free_line(self.pos, p):
                self.out.append(('retour', *p, 0.0, 0.0))
            else:
                way = [tuple(self.C[i][:2]) for i in self._tree(self.at, home)] + [tuple(p)]
                pts, k = [self.pos], 0
                while k < len(way):                      # le plus loin possible en ligne droite
                    j, jump = k, 1
                    while k + jump < len(way) and self.free_line(pts[-1], way[k + jump]):
                        j, jump = k + jump, jump * 2
                    pts.append(way[j])
                    k = j + 1
                if sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) > 12 * self.s.D:
                    self.out.append(('saut', *p, 0.0, 0.0))
                else:
                    self.out += [('retour', *q, 0.0, 0.0) for q in pts[1:] if math.dist(q, self.pos) > 1e-9]
        self.pos, self.at = tuple(p), home

    def _tree(self, a: int, b: int) -> list:
        """Les disques à traverser de `a` à `b`, chacun touchant le suivant."""
        up, i = [], a
        while i is not None:
            up.append(i)
            i = self.parent[i]
        rank = {i: k for k, i in enumerate(up)}
        down, i = [], b
        while i is not None and i not in rank:
            down.append(i)
            i = self.parent[i]
        return up[:rank.get(i, len(up) - 1) + 1] + down[::-1]

    def arc(self, kind, x, y, r, a0, sweep) -> None:
        """Arc autour de (x, y) depuis l'angle `a0` : jamais plus d'un demi-tour par morceau."""
        n = max(1, math.ceil(abs(sweep) / (math.pi * 0.999)))
        for k in range(1, n + 1):
            a = a0 + self.sg * sweep * k / n
            self.out.append((kind, x + r * math.cos(a), y + r * math.sin(a), x, y))
        self.pos = self.out[-1][1:3]

    # --- boucles
    def loop(self, x, y, r, prev: int, slow: bool = False) -> int:
        """Une boucle autour de (x, y), après la boucle `prev` : seulement la partie du cercle encore dans la matière,
        prise et quittée dans le dégagé."""
        kind = 'angle' if slow else 'coupe'
        if r < 1e-4:                                     # au fond d'un coin : l'outil y va tout droit
            home = self.holder((x, y))
            q = self.C[home]
            d = math.hypot(x - q[0], y - q[1])
            if d > q[2] + EPS:
                self.go((q[0] + (x - q[0]) * q[2] / d, q[1] + (y - q[1]) * q[2] / d), home)
                self.out.append((kind, x, y, None, None))
                self.pos = (x, y)
            i = self.add(x, y, max(r, 0.0), prev)
            self.at = i if d > q[2] + EPS else self.at
            return i
        N, (ang, cos, sin) = troch_native.RING, troch_native.ring()
        for own in (False, True):                        # secours : partir de la boucle d'avant seule
            case, n, i0, i1 = self.free_run(x, y, r, prev if own else None)
            if case == 0:
                return self.add(x, y, r, prev)
            if case == 1:
                continue
            S = (x + r * cos[i0], y + r * sin[i0])
            sweep = (N - n + 1) * 2 * math.pi / N if n > 1 else 2 * math.pi
            home = self.holder(S)
            if not own and self.pos is not None and not self.free_line(self.pos, S) and \
                    (self.C[prev][2] >= math.hypot(S[0] - self.C[prev][0], S[1] - self.C[prev][1]) - EPS):
                home = prev
            self.go(S, home)
            self.arc(kind, x, y, r, float(ang[i0]), sweep)
            if self.s.shape == 'cercle' and sweep < 2 * math.pi - 1e-9:
                self.arc('tour', x, y, r, float(ang[i1]), 2 * math.pi - sweep)
            i = self.add(x, y, r, prev)
            self.at = i
            return i
        return prev                                      # (ne touche pas la boucle d'avant : jamais prise)

    def free_run(self, x, y, r, own=None) -> tuple:
        """La plus longue part libre du cercle (x, y, r), dans le sens du parcours : (0 : tout est libre, 1 : rien, 2 :
        une part ; sa longueur en points ; son dernier point, où la matière reprend ; son premier). `own` : d'après ce
        seul disque."""
        got = troch_native.free_run(self.C, self.n, x, y, r, self.sg > 0, self.s.D, EPS, own)
        if got is not None:
            return got
        N = troch_native.RING
        _ang, cos, sin = troch_native.ring()
        P = np.column_stack([x + r * cos, y + r * sin])
        if own is None:
            free = self.gap(P) <= EPS
            if free.all():
                return 0, N, 0, 0
        else:
            c = self.C[own]
            free = np.hypot(P[:, 0] - c[0], P[:, 1] - c[1]) <= c[2] + EPS
        if not free.any():
            return 1, 0, 0, 0
        order = np.arange(N) if self.sg > 0 else np.arange(N)[::-1]
        f = free[order]
        first = int(np.argmin(f))                        # une boucle encore dans la matière
        f = np.roll(f, -first)
        order = np.roll(order, -first)
        best, k = (0, 0), 0                              # (longueur, début) de la plus longue part libre
        while k < N:
            if f[k]:
                j = k
                while j < N and f[j]:
                    j += 1
                best = max(best, (j - k, k))
                k = j
            else:
                k += 1
        n, k = best
        return 2, n, int(order[(k + n - 1) % N]), int(order[k])

    def open_up(self, x, y, r, u, ra) -> int:
        """Du trou d'entrée (rayon libre `ra`) à la première boucle (centre x, y, rayon r) : des cercles entiers de plus
        en plus grands, tous tangents en un même point, derrière (`u` : direction de l'arrière)."""
        s, q = self.s, (x + r * u[0], y + r * u[1])
        a = math.atan2(u[1], u[0])
        self.start = (x + (r - ra) * u[0], y + (r - ra) * u[1], ra, a, q)
        i = self.add(self.start[0], self.start[1], ra, None)
        self.pos, self.at = q, i
        rk = ra
        while rk < r - 1e-9:
            rk = min(r, rk + max(1e-5 * s.D, widening(s.angle, rk, r, s.R)))
            cx, cy = x + (r - rk) * u[0], y + (r - rk) * u[1]
            self.arc('coupe', cx, cy, rk, a, 2 * math.pi)
            i = self.add(cx, cy, rk, i)
            self.at = i
        return i

    def from_hole(self, hole, to, room, most: float, u) -> int:
        """D'un trou percé (x, y, rayon libre) au centre `to` : des boucles de plus en plus grandes, puis sur place
        jusqu'au rayon `most` ; `room(x, y)` : le plus grand rayon permis là."""
        x, y, ra = hole
        i = self.open_up(x, y, ra, u, ra)
        if math.dist((x, y), to) > 1e-6:
            i = self.walk([(x, y), to], room, i)
        cx, cy, rc = self.C[i]
        if rc < most - 1e-9:                             # l'outil sur le bord du dernier disque, puis en grand
            p = self.pos
            L = math.dist(p, (cx, cy))
            if L < 1e-9:
                p, L = (cx + rc, cy), rc
            self.go((cx + (p[0] - cx) / L * rc, cy + (p[1] - cy) / L * rc), i)
            i = self.swell(i, most)
        return i

    def swell(self, i: int, most: float) -> int:
        """Agrandir sur place le disque `i` (l'outil est sur son bord) jusqu'au rayon `most` : un demi-tour tangent,
        puis un tour entier un peu plus grand, et ainsi de suite."""
        s, (x, y, rk) = self.s, self.C[i]
        while rk < most - 1e-9:
            a = math.atan2(self.pos[1] - y, self.pos[0] - x)

            def fits(g, ra=float(rk)):
                return max(engagement(ra, 0.0, ra + g, s.R), engagement(ra, g / 2, ra + g / 2, s.R)) <= s.angle
            got = troch_native.largest(2, s.angle, float(rk), s.R, min(most - rk, 2 * s.R))
            g = max(1e-5 * s.D, got if got is not None else _largest(fits, min(most - rk, 2 * s.R)))
            u = (math.cos(a), math.sin(a))
            self.arc('coupe', x - u[0] * g / 2, y - u[1] * g / 2, rk + g / 2, a, math.pi)
            rk += g
            self.arc('coupe', x, y, rk, a + math.pi, 2 * math.pi)
            i = self.add(x, y, rk, i)
            self.at = i
        return i

    def walk(self, pts, radius, prev: int, slow=None, on_loop=None) -> int:
        """Des boucles le long de la polyligne `pts`, qui part du centre de la boucle `prev` ; `radius(x, y)` : leur
        rayon (None : celui de l'opération). Chaque pas : le plus long dont l'engagement tient dans l'angle demandé."""
        s = self.s
        P = np.asarray(pts, float)
        seg = np.hypot(*np.diff(P, axis=0).T)
        cum = np.concatenate([[0.0], np.cumsum(seg)])
        L = float(cum[-1])

        def at(v):
            k = min(len(seg) - 1, max(0, int(np.searchsorted(cum, v, 'right')) - 1))
            t = (v - cum[k]) / seg[k] if seg[k] > 1e-15 else 0.0
            return P[k][0] + (P[k + 1][0] - P[k][0]) * t, P[k][1] + (P[k + 1][1] - P[k][1]) * t
        done, flat = 0.0, radius is None                 # (`flat` : toutes les boucles de même rayon)
        if flat:
            def radius(_x, _y): return s.loop
        creep = 0
        for _guard in range(200000):
            progress.check()                             # Annuler : vu à chaque boucle, le calcul s'arrête vraiment
            if L - done < 1e-9:
                break
            ax, ay, ra = self.C[prev]
            ease = s.corner_step if slow is not None and slow(done) else 1.0
            even = step_of(s.angle, s.loop, s.R) if flat else 0.0

            def fits(v):
                x, y = at(v)
                d = math.hypot(x - ax, y - ay) / ease
                if flat:
                    return d <= even
                r = min(radius(x, y), ra + 0.95 * d)     # au plus presque tangente : elle part du dégagé
                return d <= ra + 0.9 * r + 1e-12 and engagement(ra, d, r, s.R) <= s.angle
            lo, hi = done, min(L, done + 2 * max(ra, s.R))
            got = troch_native.step(P, seg, cum, done, hi, self.C[prev], ease, s, even if flat else None, radius)
            if got is not None:
                v = got
            elif fits(hi):
                v = hi
            else:
                for _k in range(30):
                    mid = (lo + hi) / 2
                    if fits(mid):
                        lo = mid
                    else:
                        hi = mid
                    if hi - lo < 1e-5 * s.D:
                        break
                v = lo
            if v - done < 1e-7 * s.D:                    # plus de place pour avancer : le reste est dit à la fin
                break
            creep = creep + 1 if v - done < 2e-4 * s.D else 0
            if creep > 100 and done + 0.01 * s.D < L and radius(*at(done + 0.01 * s.D)) < 1e-3 * s.D:
                done += 0.01 * s.D                       # passage juste à la taille de l'outil : des milliers de
                prev = self.loop(*at(done), 0.0, prev, slow is not None and slow(done))    # boucles pour rien, tout droit
                continue
            x, y = at(v)
            r = max(0.0, min(radius(x, y), ra + 0.95 * math.hypot(x - ax, y - ay)))
            gain = math.hypot(x - ax, y - ay) + r - ra
            if gain > (3e-5 if slow is not None and L < 4 * s.D else 0.002) * s.D or (v >= L and gain > 3e-5 * s.D):
                prev = self.loop(x, y, r, prev, slow is not None and slow(v))
            elif math.hypot(x - ax, y - ay) > ra * 0.5:   # rien à y prendre, mais la suite en part
                prev = self.add(x, y, min(r, max(0.0, ra - math.hypot(x - ax, y - ay))), prev)
            done = v
            if on_loop is not None:
                prev = on_loop(done, prev)
        return prev

    def corner(self, apex, wall, prev: int) -> int:
        """Des boucles de plus en plus petites vers le fond d'un coin (`apex`, sur `wall`, le bord de ce que le centre
        de l'outil peut atteindre), depuis la boucle `prev` ; rend le dernier disque."""
        ax, ay, ra = self.C[prev]
        radius = self.rims.get(id(wall))
        if radius is None:                               # (la ligne est gardée avec lui : son `id` reste le sien)
            radius = self.rims[id(wall)] = Rim(wall)
        i = prev
        L = math.dist((ax, ay), apex)
        for _k in range(400):
            cx, cy, rc = self.C[i]
            left = math.dist((cx, cy), apex)
            if left - rc < 4e-5 * self.s.D or left < 1e-6:
                break
            j = self.walk([(cx, cy), apex], radius, i, slow=lambda _v: True)
            if j == i:
                break
            i = j
        return i if L > 0 else prev


# --- rainure et détourage : un axe et des boucles de même rayon -------------------------------------
def turning(pts, reach_mm: float) -> object:
    """slow(v) : l'axe tourne-t-il de plus de 20° autour de l'abscisse v ?"""
    P = np.asarray([p[:2] for p in pts], float)
    seg = np.hypot(*np.diff(P, axis=0).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    ang = np.unwrap(np.arctan2(*np.diff(P, axis=0).T[::-1]))
    closed = math.dist(P[0], P[-1]) < 1e-9
    L = float(cum[-1])

    def heading(v):
        turns = 0.0
        if closed:
            total = ang[-1] - ang[0]
            back = math.atan2(math.sin(ang[0] - ang[-1]), math.cos(ang[0] - ang[-1]))
            while v < 0:
                v += L
                turns -= total + back
            while v > L:
                v -= L
                turns += total + back
        k = min(len(seg) - 1, max(0, int(np.searchsorted(cum, v, 'right')) - 1))
        return ang[k] + turns
    return lambda v: abs(heading(v + reach_mm) - heading(v - reach_mm)) > math.radians(20)


def apexes(near, axis, loop: float, over: float, s) -> list:
    """Les coins du bord `near` (lignes, où le centre de l'outil finit) que les boucles de rayon `loop` le long de
    `axis` n'atteignent pas : [(point, reste)] — un par creux, là où il en reste le plus."""
    import shapely
    out = []
    for line in getattr(near, 'geoms', [near]):
        dense = np.asarray(shapely.segmentize(line, max(0.05 * s.D, 1e-3)).coords)[:, :2]
        if len(dense) < 3:
            continue
        g = troch_native.distances(dense, axis) - loop - over
        out += peaks(dense, g, max(0.01 * s.D, 1e-3), max(loop, s.R) * 0.5)
    return out


def peaks(P, g, least: float, apart: float) -> list:
    """Les maximums de `g` le long de la ligne P, au-dessus de `least`, à au moins `apart` l'un de l'autre."""
    out = []
    for i in np.argsort(-g):
        if g[i] <= least:
            break
        p = (float(P[i][0]), float(P[i][1]))
        if all(math.dist(p, q) > apart for q, _g in out):
            lo, hi = P[max(0, i - 1)], P[min(len(P) - 1, i + 1)]
            if g[i] >= g[max(0, i - 1)] - 1e-9 and g[i] >= g[min(len(g) - 1, i + 1)] - 1e-9 or \
                    math.dist(lo, hi) < 1e-9:
                out.append((p, float(g[i])))
    return out


def _room(area, x, y) -> float:
    from shapely.geometry import Point
    p = Point(x, y)
    return area.boundary.distance(p) if area.covers(p) else 0.0


def entry_radius(s, room: float, notes: list) -> float:
    """Rayon libre laissé par l'entrée (hélice, rampe) : celui demandé, sinon le plus grand qui ne laisse pas de
    noyau."""
    most = min(room, 0.9 * s.R)
    if s.entry_d > 0 and s.entry != 'trou':
        want = s.entry_d / 2 - s.R
        got = min(most, max(0.05 * s.D, want))
        if abs(got - want) > 1e-6:
            note = (f'usinage trochoïdal : entrée de Ø {s.entry_d:g} mm ramenée à Ø {2 * (got + s.R):.4g} mm (la '
                    f'place, et '
                    'pas de noyau au milieu)')
            notes += [note] if note not in notes else []
        return got
    return most


# --- mise en mouvements -------------------------------------------------------------------------
class Writer:
    """Le trajet à plat d'un niveau, écrit à sa cote : arcs, avances propres, relevage au retour."""

    def __init__(self, em, s):
        self.em, self.s = em, s
        self.back = Rate(s.back) if abs(s.back - s.feed) > 1e-6 and s.back > 0 else False
        self.slow = Rate(s.feed * s.corner_feed) if s.corner_feed < 1 and s.feed > 0 else False
        self.enter = Rate(s.enter) if s.enter > 0 else False

    def line(self, x, y, z, fin=False) -> None:
        em = self.em
        if math.dist(em.pos, (x, y, z)) > 1e-9:
            em.moves.append(Move('feed', x, y, z, fin=fin))
            em.pos = (x, y, z)

    def arc(self, x, y, z, cx, cy, ccw, fin=False) -> None:
        self.em.moves.append(Move('arc_ccw' if ccw else 'arc_cw', x, y, z, cx, cy, fin=fin))
        self.em.pos = (x, y, z)

    def retour(self, x, y, z) -> None:
        """Le retour, relevé de `lift` au milieu s'il est assez long pour monter et redescendre en pente douce."""
        x0, y0, _z = self.em.pos
        lift, L = self.s.lift, math.hypot(x - x0, y - y0)
        if lift > 0 and L > 2 * lift:
            t = min(0.35, max(0.15, 2 * lift / L))
            self.line(x0 + (x - x0) * t, y0 + (y - y0) * t, z + lift, self.back)
            self.line(x0 + (x - x0) * (1 - t), y0 + (y - y0) * (1 - t), z + lift, self.back)
        self.line(x, y, z, self.back)

    def tour(self, x, y, z, cx, cy, ccw) -> None:
        """L'arc de retour d'une boucle ronde ; relevé : en segments (peu de machines montent sur un arc)."""
        if self.s.lift <= 0:
            self.arc(x, y, z, cx, cy, ccw, self.back)
            return
        x0, y0, z0 = self.em.pos
        r, a0 = math.hypot(x0 - cx, y0 - cy), math.atan2(y0 - cy, x0 - cx)
        sw = (math.atan2(y - cy, x - cx) - a0) % (2 * math.pi) if ccw else \
            -((a0 - math.atan2(y - cy, x - cx)) % (2 * math.pi))
        n = max(6, math.ceil(abs(sw) / 0.2))
        for k in range(1, n):                            # par l'intérieur : la corde ne sort pas du dégagé
            up = self.s.lift * min(1.0, 3 * k / n, 3 * (n - k) / n)
            a = a0 + sw * k / n
            self.line(cx + r * math.cos(a), cy + r * math.sin(a), z + up, self.back)
        self.line(x, y, z, self.back)

    def descend(self, start, z0: float, z: float, ccw: bool, slot: float = 0.0, u=(1.0, 0.0)) -> None:
        """Descente de z0 à z en tournant (hélice ; `slot` > 0 : boucle allongée vers l'avant), puis un tour au fond."""
        x, y, ra, a0, q = start
        em, s = self.em, self.s
        em.travel(*q)
        em.plunge(z0)
        sg = 1.0 if ccw else -1.0
        n = max(8, math.ceil(2 * math.pi / (2 * math.acos(max(-1.0, 1 - 0.005 / max(ra, 0.0051))))))
        lap = [(x + ra * math.cos(a0 + sg * 2 * math.pi * k / n), y + ra * math.sin(a0 + sg * 2 * math.pi * k / n))
               for k in range(1, n + 1)]
        if slot > 0:                                     # le demi-tour avant avancé de `slot`
            f = (-u[0] * slot, -u[1] * slot)
            quarter = n // 4
            shape = []
            for k in range(1, n + 1):
                a = a0 + sg * 2 * math.pi * k / n
                p = (x + ra * math.cos(a), y + ra * math.sin(a))
                front = n * 0.25 < k <= n * 0.75
                if front and not (n * 0.25 < k - 1 <= n * 0.75):
                    b = a0 + sg * math.pi / 2
                    c = (x + ra * math.cos(b), y + ra * math.sin(b))
                    shape += [c, (c[0] + f[0], c[1] + f[1])]
                if not front and n * 0.25 < k - 1 <= n * 0.75:
                    b = a0 - sg * math.pi / 2
                    c = (x + ra * math.cos(b), y + ra * math.sin(b))
                    shape += [(c[0] + f[0], c[1] + f[1]), c]
                shape.append((p[0] + f[0], p[1] + f[1]) if front else p)
            lap = shape if quarter else lap
        long = math.dist(q, lap[0]) + sum(math.dist(a, b) for a, b in zip(lap, lap[1:]))
        turns = max(1, math.ceil((z0 - z) / (long * math.tan(math.radians(s.slope)))))
        run = 0.0
        prev = q
        for _t in range(turns):
            for p in lap:
                run += math.dist(prev, p)
                self.line(*p, z0 + (z - z0) * min(1.0, run / (long * turns)), self.enter)
                prev = p
        if slot <= 0:                                    # le tour au fond : en arcs, juste au rayon dégagé
            self.arc(2 * x - q[0], 2 * y - q[1], z, x, y, ccw, self.enter)
            self.arc(*q, z, x, y, ccw, self.enter)
            return
        for p in lap:
            self.line(*p, z, self.enter)

    def level(self, clearing, z0: float, z: float, how: str, slot: float = 0.0, u=(1.0, 0.0)) -> None:
        """Un niveau entier. `how` : 'helice' ou 'rampe' (descente dans la matière), 'trou' (à la verticale dans le trou
        percé), 'dehors' (à la verticale hors de la matière)."""
        ccw = clearing.sg > 0
        if how in ('helice', 'rampe') and clearing.start is not None:
            self.descend(clearing.start, z0, z, ccw, slot if how == 'rampe' else 0.0, u)
        else:
            x, y, ra, a0, q = clearing.start
            self.em.travel(x, y)
            self.em.plunge(z)
            self.line(*q, z, self.back)
        for kind, x, y, cx, cy in clearing.out:
            if kind == 'retour':
                self.retour(x, y, z)
            elif kind == 'saut':
                self.em.travel(x, y)
                self.em.plunge(z)
            elif kind == 'tour':
                self.tour(x, y, z, cx, cy, ccw)
            elif cx is None:
                self.line(x, y, z, self.slow)
            else:
                self.arc(x, y, z, cx, cy, ccw, self.slow if kind == 'angle' else False)

    def leave(self, clearing, how: str) -> None:
        """La sortie : vers le milieu de la dernière boucle, décollé de la paroi, ou sur place."""
        if how != 'place' and clearing.n and clearing.pos is not None:
            c = clearing.C[clearing.at]
            if clearing.free_line(clearing.pos, (float(c[0]), float(c[1]))):
                self.line(float(c[0]), float(c[1]), self.em.pos[2], self.back)
        self.em.retract()


def finish_ring(w: Writer, pts, closed: bool, z: float, free_left: bool, radius: float, free, wall=None) -> None:
    """Une passe de finition le long de `pts`, prise et quittée en quart de cercle du côté dégagé ; `free(points)` : ces
    points sont-ils dans ce que les boucles ont dégagé ? `wall` : la ligne entière dont `pts` est un morceau, qu'un
    quart de cercle ne franchit pas (morceau pris juste après un angle : il entamait la pièce de 0,03 mm)."""
    from shapely.geometry import LineString
    em = w.em
    edge = LineString([p[:2] for p in (wall or pts)])
    P = [tuple(p[:2]) for p in pts]
    if closed:                                           # départ au milieu du plus long côté
        k = max(range(len(P) - 1), key=lambda i: math.dist(P[i], P[i + 1]))
        m = ((P[k][0] + P[k + 1][0]) / 2, (P[k][1] + P[k + 1][1]) / 2)
        P = [m] + P[k + 1:-1] + P[:k + 1] + [m]
    P = [P[0]] + [b for a, b in zip(P, P[1:]) if math.dist(a, b) > 1e-9]
    if len(P) < 2:
        return

    def lead(p, t, sign):
        """Quart de cercle qui arrive en p (sign −1) ou en part (+1), tangent à t."""
        n = (-t[1], t[0]) if free_left else (t[1], -t[0])
        for rho in (radius, radius / 2, radius / 4, radius / 8):
            c = (p[0] + n[0] * rho, p[1] + n[1] * rho)
            e = (c[0] + sign * t[0] * rho, c[1] + sign * t[1] * rho)
            turn = [k * math.pi / 64 for k in range(1, 33)]
            arc = LineString([(c[0] - n[0] * rho * math.cos(q) + sign * t[0] * rho * math.sin(q),
                               c[1] - n[1] * rho * math.cos(q) + sign * t[1] * rho * math.sin(q)) for q in turn])
            if rho > 0.01 * w.s.D and free([e]) and not arc.intersects(edge):
                return c, e
        return None

    def unit(a, b):
        L = math.dist(a, b)
        return (b[0] - a[0]) / L, (b[1] - a[1]) / L
    a, b = lead(P[0], unit(P[0], P[1]), -1), lead(P[-1], unit(P[-2], P[-1]), 1)
    em.travel(*(a[1] if a else P[0]))
    em.plunge(z)
    if a:
        w.arc(*P[0], z, *a[0], free_left, True)
    for p in P[1:]:
        w.line(*p, z, True)
    if b:
        w.arc(*b[1], z, *b[0], free_left, True)
    em.retract()


# --- poche : l'axe médian ----------------------------------------------------------------------
def medial(poly, s) -> tuple:
    """(nœuds [(x, y)], voisins {i: {j}}) : l'axe médian de `poly` par le diagramme de Voronoï de son bord, sans les
    brins qui ne mènent qu'à un arrondi ou au bruit de l'échantillonnage."""
    import shapely
    edge = poly.boundary
    h = max(edge.length / 4000, 0.04 * s.D)
    pts = shapely.get_coordinates(shapely.segmentize(edge, h))
    a, b = _voronoi_edges(np.unique(pts.round(9), axis=0))     # (`shapely.voronoi_polygons` : 2,5 s par poche, 30/12)
    shapely.prepare(poly)
    ok = shapely.contains_xy(poly, a) & shapely.contains_xy(poly, b)
    a, b = a[ok], b[ok]
    L = np.hypot(*(b - a).T)
    a, b, L = a[L > 1e-9], b[L > 1e-9], L[L > 1e-9]
    if not len(a):
        return [], {}
    m = (a + b) / 2
    foot = shapely.get_coordinates(shapely.shortest_line(shapely.points(m), edge)).reshape(-1, 2, 2)[:, 1]
    r = np.hypot(*(foot - m).T)
    t = (b - a) / L[:, None]
    sep = 2 * np.abs((foot - m)[:, 0] * t[:, 1] - (foot - m)[:, 1] * t[:, 0])     # entre les deux points d'appui
    keep = (sep > 0.5 * r) & (sep > 2.5 * h)
    nodes: list = []
    where: dict = {}
    near: dict = {}
    good: set = set()

    def node(p):
        k = (round(p[0] * 1e6), round(p[1] * 1e6))
        if k not in where:
            where[k] = len(nodes)
            nodes.append((float(p[0]), float(p[1])))
            near[where[k]] = set()
        return where[k]
    for p, q, g in zip(a, b, keep):
        i, j = node(p), node(q)
        if i != j:
            near[i].add(j)
            near[j].add(i)
            if g:
                good.add((min(i, j), max(i, j)))
    leaves = [i for i, v in near.items() if len(v) == 1]  # brins inutiles ôtés par le bout : l'axe reste d'un tenant
    while leaves:
        i = leaves.pop()
        if len(near[i]) != 1:
            continue
        j = next(iter(near[i]))
        if (min(i, j), max(i, j)) in good:
            continue
        near[i].discard(j)
        near[j].discard(i)
        if len(near[j]) == 1:
            leaves.append(j)
    return nodes, near


def pocket(poly, s, ccw: bool, start=None, notes=None):
    """Les boucles qui vident `poly` (ce que le centre de l'outil peut atteindre, forme finie) ; `start` : où entrer
    (sinon là où il y a le plus de place). None : aucune place pour entrer."""
    import shapely
    from shapely.geometry import LineString
    edge = poly.boundary
    nodes, near = medial(poly, s)
    used = [i for i, v in near.items() if v]
    radius = Rim(edge, -s.left, least=0.0)
    if used:
        rad = troch_native.distances(np.array([nodes[i] for i in used]), edge, radius.wall)
        k = int(np.argmax(rad))
        if start is not None:                            # la place d'entrer, au plus près du point choisi
            d = np.hypot(*(np.array([nodes[i] for i in used]) - np.asarray(start[:2])).T)
            fine = rad >= min(float(rad.max()), 0.4 * s.D + s.left)
            order = np.argsort(np.where(fine, d, np.inf))[:200]
            k = next((int(j) for j in order if fine[j]
                      and poly.covers(LineString([start[:2], nodes[used[j]]]))), None)
            if k is None:                                # pas de chemin droit depuis le trou
                return None
        root = used[k]
        c0 = nodes[root]
    else:                                                # un rond : un seul centre
        far = shapely.maximum_inscribed_circle(poly, tolerance=1e-4 * s.D).coords[0]
        root, c0 = None, (far[0], far[1])

    r0 = radius(*c0)
    if r0 < 0.05 * s.D:
        return None
    cl = Clearing(s, ccw)
    u = (1.0, 0.0)
    if root is not None:
        q = nodes[next(iter(near[root]))]
        L = math.dist(q, c0)
        u = ((c0[0] - q[0]) / L, (c0[1] - q[1]) / L)
    hole = getattr(s, 'hole', None)
    cl.u = u
    if hole is not None:                                 # trou déjà percé : de lui au premier centre, puis en grand
        i0 = cl.from_hole((*hole[:2], min(hole[2], radius(*hole[:2]))), c0, radius, r0, u)
    else:
        i0 = cl.open_up(*c0, r0, u, entry_radius(s, r0, notes if notes is not None else []))
    if root is not None:
        size: dict = {}

        def chain(i, j):
            """De i par j jusqu'au prochain embranchement (ou bout)."""
            way = [i, j]
            while len(near[way[-1]]) == 2:
                n = next(k for k in near[way[-1]] if k != way[-2])
                way.append(n)
                if n == i:
                    break
            return way
        done: set = set()
        stack = [(root, i0)]
        while stack:
            i, disc = stack.pop()
            ways = []
            for j in near[i]:
                if (i, j) in done:
                    continue
                w = chain(i, j)
                size[(i, j)] = sum(math.dist(nodes[a], nodes[b]) for a, b in zip(w, w[1:]))
                ways.append(w)
            if not ways:
                continue
            w = min(ways, key=lambda w: size[(w[0], w[1])])    # les petites branches d'abord
            for a, b in zip(w, w[1:]):
                done.add((a, b))
                done.add((b, a))
            stack.append((i, disc))
            c = cl.C[disc]
            end = cl.walk([(float(c[0]), float(c[1]))] + [nodes[k] for k in w], radius, disc)
            stack.append((w[-1], end))
    dense = [np.asarray(shapely.segmentize(ring, max(0.05 * s.D, 1e-3)).coords)[:, :2]
             for ring in [poly.exterior, *poly.interiors]]
    fine = min(0.01 * s.D, 0.25 * s.skin) if s.passes else 0.01 * s.D    # moins que ce que prend la finition
    for _k in range(3):                                  # les coins, un par un ; ce qu'il en reste, une autre fois
        tips = [t for P in dense for t in peaks(P, cl.gap(P) - s.left, max(fine, 1e-3), 0.25 * s.D)]
        if not tips:
            break
        n = cl.n
        while tips:                                      # au plus près de l'outil
            t = min(tips, key=lambda t: math.dist(t[0], cl.pos))
            tips.remove(t)
            if float(cl.gap(np.array([t[0]]))[0]) - s.left > 0.5 * fine:
                cl.corner(t[0], edge, cl.holder(t[0]))
        if cl.n == n:
            break
    for t in _tight(poly, dense, s) if s.passes else ():  # les arrondis à peine plus gros que l'outil
        cl.corner(t, edge, cl.holder(t))
    return cl


def _tight(poly, dense, s) -> list:
    """Les fonds d'angles arrondis d'un rayon à peine plus gros que l'outil : les boucles y vont, mais la surépaisseur
    qu'elles laissent y serait prise d'un coup sur un grand arc de l'outil (62° au lieu de 52°). Le rayon qui convient :
    la finition d'épaisseur `skin` n'y engage que 80 % de l'angle."""
    import shapely
    t, R = s.skin, s.R
    low = 2 * R * (1 - math.cos(math.radians(0.8 * s.angle))) - 2 * t
    if low <= 1e-9:
        return []
    rho = min((2 * R * t - t * t) / low, R)
    wide = poly.buffer(-rho, quad_segs=32).buffer(rho, quad_segs=32)
    if wide.is_empty:
        return []
    out = []
    for P in dense:
        P = np.asarray(shapely.segmentize(shapely.LineString(P), max(0.1 * rho, 1e-3)).coords)
        out += [p for p, _g in peaks(P, shapely.distance(shapely.points(P), wide), max(0.25 * t, 1e-3), rho)]
    return out


# --- l'opération -------------------------------------------------------------------------------
def _plate(doc, setup):
    """Le contour de la matière : le brut du dessin 2D, sinon la plaque ; None : inconnu."""
    from shapely.geometry import box

    from ..core import stock2d
    b = stock2d.box_for(doc, setup)
    if b is not None:
        return box(b.x0, b.y0, b.x1, b.y1)
    p = getattr(doc, 'plate', None)
    return box(p.x, p.y, p.x + p.width, p.y + p.height) if p is not None else None


def _drilled(doc, op, s, near_to, reach_mm: float):
    """Le trou déjà percé : le cercle du dessin (hors des objets usinés) d'où partir, le plus près de `near_to` (une
    géométrie du centre de l'outil) et dessus à `reach_mm` près ; (x, y, rayon libre) ou None."""
    from shapely.geometry import Point

    from ..core.holes import circle_of
    from .strategies import source_items
    mine = {it.id for it in source_items(doc, op)}
    best = None
    for layer in doc.layers:
        if not getattr(layer, 'visible', True):
            continue
        for it in layer.walk() if hasattr(layer, 'walk') else layer.items:
            c = circle_of(it) if it.id not in mine else None
            if c is None:
                continue
            free = (s.entry_d / 2 if s.entry_d > 0 else c[2]) - s.R
            d = near_to.distance(Point(c[0], c[1]))
            if free >= 0.05 * s.D and d <= reach_mm and (best is None or d < best[0]):
                best = (d, (c[0], c[1], free))
    return best[1] if best else None


def _offset_open(pts, d: float, left: bool, dropped: list | None = None):
    """La polyligne ouverte décalée de d d'un côté : le plus long morceau, dans le même sens ; None : rien. `dropped`
    reçoit les autres (un tracé qui se croise)."""
    import shapely
    from shapely.geometry import LineString
    if d <= 1e-9:
        return LineString(pts)
    g = LineString(pts).offset_curve(d if left else -d, quad_segs=32)
    parts = [p for p in shapely.get_parts(g) if p.length > 1e-6]
    best = max(parts, key=lambda p: p.length) if parts else None
    if dropped is not None:
        dropped += [p for p in parts if p is not best]
    return best


def compute(doc, setup, op, tool, tp, em, here) -> None:
    """La stratégie : remplit `em` (voir `strategies.STRATEGIES`)."""
    from . import strategies as S
    s = settings(op, tool)
    op = resolved(op, tool)
    if s.error:
        tp.warnings.append(s.error)
        return
    if s.depth <= 0:
        tp.warnings.append('usinage trochoïdal : profondeur nulle, rien n’est usiné')
        return
    notes = tp.warnings
    notes += s.notes
    tol = setup.tolerance
    geoms = [g for it in S.source_items(doc, op) if (g := S.item_geometry(it))]
    lines = S.polylines(geoms, min(tol, 0.005))
    if not lines:
        notes.append('usinage trochoïdal : aucun tracé parmi les objets choisis')
        return
    e_max = min(s.R * (1 - math.cos(math.radians(s.angle))) - s.step ** 2 / (8 * (s.loop + s.R)),
                s.loop + s.R - math.sqrt(max(0.0, s.loop ** 2 + s.R ** 2 + 2 * s.loop * s.R * math.cos(
                    math.radians(s.angle)))))
    # au fond d'un angle droit, l'outil touche deux surépaisseurs : trois fois l'angle d'un bord droit (un peu plus dans
    # un angle aigu)
    e_max = min(e_max, s.R * (1 - math.cos(math.radians(s.angle) / 3.4)))
    if s.auto and s.passes and s.skin > e_max > 0:
        s.skin = s.left = e_max
    elif s.passes and s.skin > e_max > 0:                # la finition aussi tient dans l'angle : passes plus fines
        n = math.ceil(s.left / e_max)
        notes.append(f'usinage trochoïdal : finition en {n} passe(s) de {s.left / n:.3g} mm au lieu de {s.passes} de '
                     f'{s.skin:g} mm, pour rester dans l’angle d’engagement')
        s.passes, s.skin = n, s.left / n
    s.passes_left = [s.skin * (s.passes - 1 - k) for k in range(s.passes)]
    if s.geom == 'poche':
        _pocket(doc, setup, op, tool, tp, em, here, s, geoms, tol, S)
    else:
        _slots(doc, setup, op, tool, tp, em, here, s, geoms, lines, tol, S)


def _polys(g) -> list:
    return [p for p in getattr(g, 'geoms', [g]) if p.geom_type == 'Polygon' and not p.is_empty]


def _levels(op, s, tab_z, S) -> list:
    """[(cote d'où descendre, cote de coupe, pontets à laisser ?)]."""
    if tab_z is None or tab_z <= -s.depth + 1e-9:
        zs = S.levels(s.depth, s.down)
        return [(a, b, False) for a, b in zip([0.0] + zs, zs)]
    top = S.levels(-tab_z, s.down) if tab_z < -1e-9 else []
    low = [tab_z + z for z in S.levels(s.depth + tab_z, s.down)]
    zs = top + low
    return [(a, b, k >= len(top)) for k, (a, b) in enumerate(zip([0.0] + zs, zs))]


def _slots(doc, setup, op, tool, tp, em, here, s, geoms, lines, tol, S) -> None:
    """Rainure le long d'un tracé, détourage : `jobs` = (axe des boucles, fermé, bord fini ou None, finitions)."""
    import shapely
    from shapely.geometry import LineString, MultiLineString
    qs = S._quad_segs(max(s.width, tol), min(tol, 0.005))
    climb = bool(op.climb)
    edge = s.R + s.stock                                 # du trait au centre de l'outil, forme finie
    axis_at = edge + s.left + s.loop
    jobs = []
    marks = S.start_marks(doc, op, tol)
    if s.geom == 'detourage':
        reg = S.region(geoms, tol)
        if reg.is_empty:
            tp.warnings.append('usinage trochoïdal : aucun contour fermé à détourer')
            return
        n_open = sum(1 for _p, c in lines if not c)
        if n_open:
            tp.warnings.append(f'usinage trochoïdal : {n_open} contour(s) ouvert(s) ignoré(s) — choisir « Rainure » '
                               f'pour '
                               'les suivre')
        out = op.side != 'interieur'
        if op.side == 'sur':
            tp.warnings.append('usinage trochoïdal : un détourage passe dehors ou dedans, pas sur le tracé — fait '
                               'dehors (« Rainure » passe sur le tracé)')
        sign = 1.0 if out else -1.0
        path = offset_region(reg, sign * axis_at, quad_segs=qs)
        wall = offset_region(reg, sign * edge, quad_segs=qs)
        if path.is_empty:
            tp.warnings.append('usinage trochoïdal : pas la place d’une boucle dans la forme — rainure plus étroite, '
                               'ou outil plus petit')
            return

        def count(g):
            ps = _polys(g)
            return len(ps), sum(len(p.interiors) for p in ps)
        split = count(path) != count(wall)
        if split:
            tp.warnings.append('usinage trochoïdal : passage trop étroit entre deux formes (ou forme trop petite) : la '
                               f'rainure de {s.width:g} mm n’y passe pas, cet endroit n’est pas usiné')
        elif not s.passes or not out and S.lost_parts(wall, path):       # (sinon la finition le dit : `_blind`)
            S.tell_narrow(tp, reg, path, sign * axis_at, qs, 'usinage trochoïdal',
                          f'où la rainure de {s.width:g} mm n’entre pas')
        right = climb if out else not climb
        rings = S.holes_first(path, right, here, getattr(op, 'small_first', False),
                              getattr(op, 'small_first_by', 'aire'),
                              rank=S.drawing_rank(geoms, tol, axis_at))
        near = MultiLineString([LineString(r) for r in S.rings_of(wall, right)])
        rings, _fixed = S.apply_starts(rings, marks, 3 * axis_at + 10 * tol, axis_at)
        for pts, _c in rings:
            jobs.append((pts, True, near, ('mur', reg, sign, right, split)))
    else:
        for pts, closed in S.order_chains(lines, here):
            pts = [tuple(p[:2]) for p in pts]
            if op.troch_side in ('gauche', 'droite'):
                left = op.troch_side == 'gauche'
                if closed:                               # gauche ou droite du sens du tracé : dedans ou dehors
                    from shapely.geometry import LinearRing, Polygon
                    ccw = LinearRing(pts).is_ccw
                    sign = -1.0 if ccw == left else 1.0
                    poly = Polygon(pts).buffer(0)        # (d'un huit, la seule boucle qui tourne comme `ccw`)
                    lost = [f for f, _t in S.crossed_faces(pts) if f.area > s.D ** 2
                            and poly.intersection(f).area < 0.5 * f.area] or \
                        S.crossed_trouble(pts, s.D ** 2, tol)     # (ou la boucle qu'il refait en lui-même)
                    if lost:                             # un huit : gauche y est dedans, puis dehors
                        q = lost[0].representative_point()
                        tp.warnings.append('usinage trochoïdal : un tracé se croise, une de ses boucles n’est pas '
                                           f'usinée (vers X {q.x:.2f} Y {q.y:.2f}) — séparer ses boucles dans le '
                                           'dessin, ou passer sur l’axe du tracé')
                    path, wall = poly.buffer(sign * axis_at, quad_segs=qs), poly.buffer(sign * edge, quad_segs=qs)
                    right = climb if sign > 0 else not climb
                    edges = [LineString(r) for r in S.rings_of(wall, right)] if not wall.is_empty else []
                    near = MultiLineString(edges) if edges else None
                    found = S.rings_of(path, right) if not path.is_empty else []
                    if not found:
                        tp.warnings.append('usinage trochoïdal : pas la place d’une boucle dans un des tracés — il est '
                                           'laissé')
                    jobs += [(r, True, near, ('mur', poly, sign, right, False)) for r in found]
                    continue
                rest: list = []
                axis = _offset_open(pts, axis_at, left, rest)
                rest = [g for g in rest if g.length > s.D]
                if rest:                                 # il se croise : un seul morceau est usiné (25/12)
                    q = max(rest, key=lambda g: g.length).interpolate(0.5, normalized=True)
                    tp.warnings.append('usinage trochoïdal : un tracé ouvert se croise, une partie de ce côté n’est pas '
                                       f'usinée (vers X {q.x:.2f} Y {q.y:.2f}) — le couper à ses croisements dans le '
                                       'dessin, ou passer sur l’axe du tracé')
                near = _offset_open(pts, edge, left)
                if axis is None or near is None:
                    tp.warnings.append('usinage trochoïdal : pas la place d’une boucle de ce côté d’un des tracés — il '
                                       'est laissé')
                    continue
                jobs.append((list(axis.coords), False, near, ('bord', pts, left, climb == left)))
            else:
                if closed:
                    pts = S.apply_starts([(pts, True)], marks, 3 * s.width, 0.0)[0][0][0]
                line = LineString(pts)
                if line.length < 1e-6:
                    continue
                jobs.append((pts, closed, None, ('rainure', line)))
    if op.troch_reverse:
        jobs = [([tuple(p[:2]) for p in pts][::-1], c, n, f) for pts, c, n, f in jobs]
    if not jobs:
        return
    # pontets : des bandes en travers de la rainure, laissées sous leur hauteur
    manual = [tuple(p[:2]) for it in S.source_items(doc, op)
              for p in (getattr(it, 'extra', {}) or {}).get('tabs_xy', [])]
    tab_z = None
    if S.has_tabs(op) or manual:
        tab_z = -(s.depth - max(0.0, op.tab_height)) if op.tab_height > 0 else None
    levels = _levels(op, s, tab_z, S)
    half = s.loop + s.left + s.R                         # demi-largeur que prennent les boucles
    plate = _plate(doc, setup)
    trace, rims = None, [None] * len(jobs)               # les tracés choisis, si l'outil reste d'un de leurs côtés
    if s.geom != 'detourage' and op.troch_side in ('gauche', 'droite'):
        trace = MultiLineString([[p[:2] for p in pts] for pts, _c in lines if len(pts) > 1])
        rims = [_around_ends(near, f[1], edge, f[2], axis_at) if f[0] == 'bord' else None
                for _p, _c, near, f in jobs]
        _over_drawn(jobs, trace, s, tp)
    plans = [_plan(pts, closed, near, s, climb, None, plate, doc, op, tp, trace, rim)
             for (pts, closed, near, _f2), rim in zip(jobs, rims)]
    tabs_of = []
    for pts, closed, _near, _f2 in jobs:
        zones = []
        if tab_z is not None:
            line = LineString(pts)
            got = S.manual_tab_intervals(pts, manual, op.tab_width, s.width + s.D) if manual else \
                S.tab_intervals(pts, S.tab_count(op, pts, 2 * half), op.tab_width + 2 * half)
            for a, b in got or []:
                zones.append(_tab(line, (a + b) / 2, s, op.tab_width))
                if not manual:                           # dans un angle, il tiendrait bien plus large : à côté
                    zones[-1] = _off_corner(pts, zones[-1], line, s, op.tab_width, half, closed,
                                            line.length / (4 * len(got)))
            if not zones:
                tp.warnings.append('usinage trochoïdal : contour trop court pour ses pontets — aucun pontet')
        tabs_of.append(zones)
    w = Writer(em, s)
    for z0, z, low in levels:
        for (pts, closed, near, fin), whole, zones, rim in zip(jobs, plans, tabs_of, rims):
            keep = shapely.union_all([zone for _v, zone in zones]) if low and zones else None
            runs = [whole]
            if keep is not None:
                pieces = S.dashes(pts, [iv for iv in _tab_gaps(pts, zones, op.tab_width / 2 + half + 0.02 * s.D, closed,
                                                               keep, half)], closed)
                runs = [_plan(p, False, near, s, climb, keep, None, doc, op, tp, trace, rim) for p in pieces
                        if LineString(p).length > 1e-6]
                if not runs:
                    note = 'usinage trochoïdal : pontets trop serrés, plus rien à usiner entre eux sous leur hauteur'
                    tp.warnings += [note] if note not in tp.warnings else []
            for cl in runs:
                if cl is None:
                    continue
                w.level(cl, z0, z, cl.how, cl.slot, cl.u)
                w.leave(cl, op.troch_exit)
            runs = [cl for cl in runs if cl is not None]
            if s.passes and runs:
                if _finish(w, s, fin, runs, z, keep, climb, qs, S, pts):
                    note = (f'usinage trochoïdal : passage trop étroit au bout d’une forme : la rainure de '
                            f'{s.width:g} mm n’y passe pas, cet endroit n’est pas usiné')
                    tp.warnings += [note] if note not in tp.warnings else []
    _say(tp, s, em)


def _tab(line, v: float, s, width: float) -> tuple:
    """(abscisse, bande en travers de la rainure) d'un pontet à `v` de l'axe."""
    from shapely.geometry import LineString
    p, q = (np.array(line.interpolate(max(0.0, min(line.length, v + k))).coords[0]) for k in (-1e-3, 1e-3))
    t = (q - p) / max(1e-12, math.dist(p, q))
    m = np.array(line.interpolate(v).coords[0])
    n = np.array([-t[1], t[0]]) * (s.width + s.D)
    return v, LineString([m - n, m + n]).buffer(width / 2, cap_style='flat')


def _off_corner(pts, zone, line, s, width: float, half: float, closed: bool, most: float) -> tuple:
    """Le pontet `zone`, glissé d'au plus `most` le long de l'axe là où il laisse le moins de matière."""
    gap = width / 2 + half + 0.02 * s.D

    def kept(z) -> float:
        return sum(b - a for a, b in _tab_gaps(pts, [z], gap, closed, z[1], half))
    best, size = zone, kept(zone)
    step = max(s.D / 4, most / 24)
    for k in range(1, int(most / step) + 1):
        if size <= 2.02 * gap:
            break
        for v in (zone[0] + k * step, zone[0] - k * step):
            if gap < v < line.length - gap:
                z = _tab(line, v, s, width)
                got = kept(z)
                if got < size - 1e-6:
                    best, size = z, got
    return best


def _tab_gaps(pts, zones, gap: float, closed: bool, keep, half: float) -> list:
    """Les intervalles de l'axe où aucune boucle ne va : autour de chaque pontet, élargis tant qu'une boucle y
    touche."""
    from shapely.geometry import LineString, Point
    line = LineString(pts)
    L = line.length
    out = []
    for v, _zone in zones:
        a, b = v - gap, v + gap
        for _k in range(400):
            at = line.interpolate(a % L if closed else max(0.0, a))
            if (not closed and a <= 0) or Point(at).distance(keep) >= half - 1e-6:
                break
            a -= gap / 20
        for _k in range(400):
            at = line.interpolate(b % L if closed else min(L, b))
            if (not closed and b >= L) or Point(at).distance(keep) >= half - 1e-6:
                break
            b += gap / 20
        out.append((a, b))
    cut = []
    for a, b in out:
        if closed and a < 0:
            cut += [(a + L, L), (0.0, b)]
        elif closed and b > L:
            cut += [(a, L), (0.0, b - L)]
        else:
            cut.append((max(0.0, a), min(L, b)))
    merged: list = []
    for a, b in sorted(cut):
        if merged and a <= merged[-1][1] + 1e-6:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def _over_drawn(jobs, trace, s, tp) -> None:
    """Dit où une rainure tenue d'un côté d'un tracé passe quand même sur un tracé choisi : le voisin, plus près que
    sa largeur, ou une petite boucle que le tracé refait."""
    from shapely.geometry import LineString
    from shapely.ops import nearest_points
    worst = None
    for pts, _closed, near, _fin in jobs:                # l'axe des boucles, le bord de ses coins et de sa finition
        for line, least in ((LineString(pts), s.loop + s.left + s.R), (near, s.R)):
            d = line.distance(trace) - least if line is not None else 0.0
            if d < -0.05 and (worst is None or d < worst[0]):
                worst = d, nearest_points(line, trace)[1]
    if worst:
        tp.warnings.append('usinage trochoïdal : la rainure à gauche ou à droite d’un tracé passe sur un tracé choisi '
                           f'(vers X {worst[1].x:.2f} Y {worst[1].y:.2f}) et l’entame — « Détourage » garde les pièces '
                           'entières')


def _around_ends(near, pts, d: float, left: bool, axis_at: float):
    """Le bord `near` d'un tracé ouvert, à `d` de lui, avec un demi-cercle autour de ses deux bouts : une boucle
    d'angle passait par là et mordait sur le tracé. Un tracé qui se resserre (l'axe, à `axis_at`, est en morceaux) :
    tout ce qui est à `d` de lui, `near` n'en a qu'une partie."""
    from shapely.geometry import LineString, MultiLineString
    more: list = []
    _offset_open(pts, d, left, more)
    _offset_open(pts, axis_at, left, more)
    if more:
        ring = LineString(pts).buffer(d, quad_segs=32).boundary
        return MultiLineString([list(g.coords) for g in getattr(ring, 'geoms', [ring])])
    out = [list(near.coords)]
    for a, b in ((pts[0], pts[1]), (pts[-1], pts[-2])):
        q = math.atan2(a[1] - b[1], a[0] - b[0])
        out.append([(a[0] + d * math.cos(q + k * math.pi / 64), a[1] + d * math.sin(q + k * math.pi / 64))
                    for k in range(-32, 33)])
    return MultiLineString(out)


def _plan(pts, closed: bool, near, s, climb: bool, keep, plate, doc, op, tp, trace=None, rim=None):
    """Les boucles d'un axe, à plat : son entrée, ses pas, ses coins. `keep` : la matière des pontets, jamais touchée
    (alors l'entrée est en hélice). `trace` : les tracés choisis, d'un côté desquels l'outil reste ; `rim` : le bord
    que ses coins ne passent pas (`near` d'office)."""
    from shapely.geometry import LineString, Point
    pts = [tuple(float(v) for v in p[:2]) for p in pts]
    pts = [pts[0]] + [b for a, b in zip(pts, pts[1:]) if math.dist(a, b) > 1e-9]
    if len(pts) < 2:
        return None
    cl = Clearing(s, climb)
    r, how = s.loop, s.entry if keep is None else 'helice'
    axis = LineString(pts)
    lead: list = []
    hole = None
    if how == 'trou':
        hole = _drilled(doc, op, s, axis, r - 0.05 * s.D)
        if hole is not None:
            v = axis.project(Point(hole[:2]))
            if closed and v > 1e-6:
                from .strategies import begin_at
                pts = begin_at(pts, axis.interpolate(v).coords[0])
            elif not closed and v > axis.length / 2:
                pts, v = pts[::-1], axis.length - v
            if not closed and v > 3 * (r + s.R):
                note = 'usinage trochoïdal : trou percé trop loin du début de la rainure — entrée en hélice'
                tp.warnings += [note] if note not in tp.warnings else []
                how = 'helice'
        elif s.entry_d / 2 - s.R < 0.05 * s.D:
            note = ('usinage trochoïdal : aucun trou percé trouvé sur le parcours (un cercle du dessin, ou son Ø, au '
                    'moins 10 % plus gros que l’outil) — entrée en hélice')
            tp.warnings += [note] if note not in tp.warnings else []
            how = 'helice'
    elif how == 'dehors':
        lead = _from_outside(pts, closed, s, plate, near, trace)
        if lead is None:
            note = ('usinage trochoïdal : pas de chemin depuis l’extérieur de la matière (plaque inconnue, ou trop '
                    'loin) — entrée en hélice')
            tp.warnings += [note] if note not in tp.warnings else []
            how, lead = 'helice', []
        elif closed and lead:
            from .strategies import begin_at
            pts = begin_at(pts, lead[-1])
        elif lead and math.dist(lead[-1], pts[-1]) < 1e-9:
            pts = pts[::-1]
    t = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
    L = math.hypot(*t)
    u = (-t[0] / L, -t[1] / L)
    cl.how, cl.slot, cl.u = how, 0.0, u
    axis = LineString(pts)
    if how == 'dehors':                                  # la première boucle est tout entière hors de la matière
        x, y = lead[0]
        i = cl.add(x, y, r, None)
        cl.start = (x, y, r, 0.0, (x, y))
        cl.pos, cl.at = (x, y), i
        if len(lead) > 1:
            i = cl.walk(lead, None, i)
    elif how == 'trou':
        x, y = pts[0]
        if hole is None:                                 # Ø donné, aucun cercle dessiné : attendu au début du tracé
            hole = (x, y, s.entry_d / 2 - s.R)
            tp.warnings.append(f'usinage trochoïdal : trou de Ø {s.entry_d:g} mm attendu en X {x:.3f} Y {y:.3f}')
        off = axis.distance(Point(hole[:2]))
        i = cl.from_hole((hole[0], hole[1], min(hole[2], r - off)), (x, y),
                         Rim(axis, r, -1.0), r, u)
    else:
        ra = entry_radius(s, r, tp.warnings)
        i = cl.open_up(*pts[0], r, u, ra)
        if how == 'rampe':
            cl.slot = _ramp_room(cl.start, axis, u, s, ra, tp)
            cl.how = 'rampe' if cl.slot > 0 else 'helice'
    tips = []
    if near is not None:
        tips = [(axis.project(Point(p)), p) for p, _g in apexes(near, axis, r, s.left, s)
                if axis.distance(Point(p)) < 4 * (r + s.left) + s.R]
        if trace is not None:                            # (l'autre bras d'une spirale : à travers le tracé, 25/12)
            tips = [(v, p) for v, p in tips if not LineString([axis.interpolate(v), p]).intersects(trace)]
        if keep is not None:
            tips = [(v, p) for v, p in tips if keep.distance(Point(p)) > s.R + 1e-6]
        tips.sort()
    slow = turning(pts, r + s.step)

    def corners(done, j):
        while tips and tips[0][0] <= done + 1e-9:
            _v, p = tips.pop(0)
            cl.corner(p, near if rim is None else rim, j)
        return j
    i = corners(0.0, i)
    i = cl.walk(pts, None, i, slow=slow, on_loop=corners)
    corners(math.inf, i)
    return cl


def _ramp_room(start, axis, u, s, ra: float, tp) -> float:
    """Longueur droite d'une descente en rampe (boucle allongée) : deux diamètres si la rainure est droite sur cette
    longueur, sinon moins ; 0 : pas la place, hélice."""
    from shapely.geometry import LineString
    x, y = start[0], start[1]
    band = axis.buffer(s.loop + 1e-6, quad_segs=32)
    for k in (2.0, 1.5, 1.0, 0.75, 0.5):
        L = k * s.D
        if band.covers(LineString([(x, y), (x - u[0] * L, y - u[1] * L)]).buffer(max(1e-6, ra - 1e-4))):
            return L
    note = 'usinage trochoïdal : pas la place d’une rampe au départ — entrée en hélice'
    tp.warnings += [note] if note not in tp.warnings else []
    return 0.0


def _from_outside(pts, closed: bool, s, plate, near, trace=None):
    """Le chemin depuis l'extérieur de la matière jusqu'à l'axe (son dernier point est sur l'axe) ; None : aucun.
    `trace` : les tracés que l'outil ne franchit pas."""
    from shapely.geometry import LineString, Point
    out = s.loop + s.R + 0.5                             # la première boucle à un demi-millimètre de la matière
    if not closed:
        best = None

        def clear(p, a):
            return trace is None or LineString([p, a]).distance(trace) >= s.loop + s.left + s.R + s.stock - 0.02
        for a, b in ((pts[0], pts[1]), (pts[-1], pts[-2])):
            L = math.dist(a, b)
            t = ((a[0] - b[0]) / L, (a[1] - b[1]) / L)
            if plate is None:
                p = (a[0] + t[0] * out, a[1] + t[1] * out)
                if clear(p, a):
                    return [p, a]
                continue
            for k in range(0, 400):
                d = k * 0.25 * s.D
                p = (a[0] + t[0] * d, a[1] + t[1] * d)
                if plate.distance(Point(p)) >= out:
                    if (best is None or d < best[0]) and clear(p, a):
                        best = (d, [p, a] if d > 1e-9 else [a])
                    break
        return best[1] if best else None
    if plate is None:
        return None
    axis = LineString(pts)
    ways = []
    x0, y0, x1, y1 = plate.bounds
    for p in (axis.interpolate(v / 200, normalized=True).coords[0] for v in range(200)):
        for q in ((x0 - out, p[1]), (x1 + out, p[1]), (p[0], y0 - out), (p[0], y1 + out)):
            ways.append((math.dist(p, q), q, p))
    for _d, q, p in sorted(ways)[:120]:                  # au plus court, sans toucher aucune pièce
        way = LineString([q, p])
        if near is None or way.distance(near) >= s.loop + s.left - 1e-6:
            return [q, p]
    return None


def _finish(w, s, fin, runs, z, keep, climb, qs, S, pts) -> None:
    """Les passes de finition d'un axe : le long du bord fini, hors des pontets."""
    from shapely.geometry import LineString

    def free(points):
        P = np.array(points, float)
        return bool((np.min([cl.gap(P) for cl in runs], axis=0) <= 1e-3).all())
    axis = LineString([p[:2] for p in pts])
    kind = fin[0]
    blind = False                                        # un cul-de-sac laissé
    for more in s.passes_left:
        if kind == 'rainure':
            area = S.widened([axis], s.loop + s.left - more, qs)[0]   # (un axe fermé qui se croise compris)
            rings = [(r, True) for r in S.rings_of(area, not climb)]
        elif kind == 'mur':
            _k, reg, sign, right, split = fin
            area = offset_region(reg, sign * (s.R + s.stock + more), quad_segs=qs)
            along = [(r, True) for r in S.rings_of(area, right)
                     if LineString(r).distance(axis) < s.loop + s.left + 1e-3]
            rings = [(r, c) for r, c in along
                     if split or LineString(r).hausdorff_distance(axis) < 6 * (s.loop + s.left + s.R) + s.width]
            rings = rings if split else _own_rings(rings, axis, s)
            lone = not rings and bool(along)             # une grande part du bord est hors de portée des boucles : il
            rings = along if lone else rings             # n'avait aucune finition, sans un mot (25/12)
        else:
            _k, line, left, same = fin
            g = _offset_open(line, s.R + s.stock + more, left)
            rings = [] if g is None else [(list(g.coords) if same else list(g.coords)[::-1], False)]
        for r, closed in rings:
            pieces, cut = [(r, closed)], keep is not None
            # passage trop étroit pour les boucles : ce qu'elles dégagent
            split = kind == 'mur' and (fin[4] or lone)
            blind = blind or kind == 'mur' and lone
            if not cut and kind != 'rainure' and (split or _blind(r, runs, s)):
                got = _cleared(r, runs, s.left - more + 0.004 * s.D, s)
                blind = blind or not split
                if len(got) != 1 or LineString(got[0][0]).length < LineString(r).length - 0.05 * s.D:
                    pieces, cut = _joined(got), True
            if keep is not None:
                left_over = LineString(r).difference(keep.buffer(s.R + 1e-3, quad_segs=16))
                pieces = [(list(g.coords), False) for g in getattr(left_over, 'geoms', [left_over])
                      if g.length > 0.05 * s.D]
                pieces = [q for p, _c in _joined(pieces) for q in _cleared(p, runs, s.left - more + 0.004 * s.D, s)]
            for p, c in S.order_chains(pieces, w.em.pos):
                if not c and cut and p[0] != pieces[0][0][0]:
                    want = next((q for q, _c in pieces if q[0] == p[-1] and q[-1] == p[0]), None)
                    p = want or p                        # jamais à contresens
                finish_ring(w, p, c, z, climb, min(0.8 * s.loop, s.R), free, r)
    return blind


def _blind(r, runs, s) -> bool:
    """L'anneau de finition entre-t-il dans un endroit que les boucles n'ont pas ouvert (le bras étroit d'un L : le
    même nombre de contours, rien ne le disait) ? Au moins un diamètre de long à plus d'un demi-diamètre de ce qu'elles
    ont dégagé : ni un angle, ni la crête entre deux boucles."""
    import shapely
    from shapely.geometry import LineString
    P = np.asarray(shapely.segmentize(LineString(r), 0.25 * s.D).coords)[:, :2]
    far = np.min([cl.gap(P) for cl in runs], axis=0) > 0.5 * s.D
    if not far.any():
        return False
    if far.all():
        return True
    k = int(np.argmin(far))                              # l'anneau lu depuis un point dégagé
    P, far = (np.concatenate([a[k:-1], a[:k + 1]]) for a in (P, far))
    run = 0.0
    for a, b, bad in zip(P, P[1:], far[1:]):
        run = run + math.dist(a, b) if bad else 0.0
        if run >= s.D:
            return True
    return False


def _own_rings(rings, axis, s) -> list:
    """Les anneaux de finition qui longent cet axe (un seul bord par axe)."""
    from shapely.geometry import Point
    out = []
    for r, c in rings:
        n = len(r)
        test = [r[i] for i in range(0, n, max(1, n // 8))]
        near = [axis.distance(Point(p[:2])) for p in test]
        if sorted(near)[len(near) // 2] <= 1.6 * (s.loop + s.left) + 1e-3:
            out.append((r, c))
    return out


def _cleared(p, runs, most: float, s) -> list:
    """Les morceaux de la ligne `p` à `most` au plus de ce que les boucles ont dégagé : au bout d'un tronçon, contre un
    pontet, la finition ne prend pas ce que les boucles ont laissé — sauf la crête entre deux boucles."""
    import shapely
    from shapely.geometry import LineString
    P = np.asarray(shapely.segmentize(LineString(p), 0.02 * s.D).coords)[:, :2]
    gap = np.min([cl.gap(P) for cl in runs], axis=0)
    ok = gap <= most
    if len(P) > 3 and math.dist(P[0], P[-1]) < 1e-9 and ok.any() and not ok[0]:      # anneau : départ sur du dégagé
        k = int(np.argmax(ok))
        P, gap = (np.concatenate([a[k:-1], a[:k + 1]]) for a in (P, gap))
        ok = gap <= most
    at = np.nonzero(ok)[0]
    for a, b in zip(at, at[1:]):                         # crête : peu de matière, la ligne ne revient pas sur elle
        if b - a > 1 and gap[a:b + 1].max() <= most + 0.05 * s.D and \
                float(np.dot(P[a + 1] - P[a], P[b] - P[b - 1])) > 0:
            ok[a:b + 1] = True
    out, run = [], []
    for q, good in zip(P, ok):
        if good:
            run.append((float(q[0]), float(q[1])))
        elif run:
            out.append(run)
            run = []
    out += [run] if run else []
    return [(list(LineString(r).simplify(1e-7).coords), False) for r in out
            if len(r) > 1 and math.dist(r[0], r[-1]) > 0.05 * s.D]


def _joined(pieces) -> list:
    """Le premier et le dernier morceau d'un anneau coupé, réunis s'ils se touchent."""
    if len(pieces) > 1 and math.dist(pieces[-1][0][-1], pieces[0][0][0]) < 1e-9:
        last = pieces.pop()
        pieces[0] = (last[0] + pieces[0][0][1:], False)
    return pieces


def _pocket(doc, setup, op, tool, tp, em, here, s, geoms, tol, S) -> None:
    import shapely
    from shapely.geometry import Point
    reg = S.region(geoms, tol)
    if reg.is_empty:
        tp.warnings.append('usinage trochoïdal : aucun contour fermé à vider')
        return
    qs = S._quad_segs(max(s.R + s.stock, tol), min(tol, 0.005))
    whole = reg.buffer(-(s.R + s.stock), quad_segs=qs)
    thin = 0.05 * s.D + s.left                           # un goulet plus étroit ne laisse pas la place d'une boucle
    area = whole.buffer(-thin, quad_segs=qs).buffer(thin * 1.0001, quad_segs=qs).intersection(whole)
    parts = [p for p in _polys(area) if p.area > 1e-9]
    if not parts:
        tp.warnings.append('usinage trochoïdal : poche trop étroite pour des boucles avec cet outil — un outil plus '
                           'petit')
        return
    # les coins vifs que l'ouverture a arrondis, rendus ; pas les bras plus étroits qu'une boucle
    bits = [b for b in _polys(whole.difference(area)) if b.area < thin ** 2]
    parts = [q for p in parts for q in _polys(shapely.union_all([p] + [
        b.buffer(1e-6 * s.D) for b in bits if b.distance(p) < 1e-6 * s.D and
        sum(b.distance(o) < 1e-6 * s.D for o in parts) == 1]).intersection(whole)) if q.area > 1e-9]
    climb = bool(op.climb)
    marks = S.start_marks(doc, op, tol)
    if s.entry == 'dehors':
        tp.warnings.append('usinage trochoïdal : une poche fermée n’a pas d’entrée par l’extérieur — entrée en hélice')
    done = []
    pos = here or (0.0, 0.0)
    while parts:                                         # au plus près
        p = min(parts, key=lambda q: q.distance(Point(pos[:2])))
        parts.remove(p)
        s.hole = _drilled(doc, op, s, p, 0.0) if s.entry == 'trou' else None
        how = 'helice'
        if s.entry == 'trou':
            how = 'trou'
            if s.hole is None:
                how = 'helice'
                tp.warnings.append('usinage trochoïdal : aucun trou percé dans la poche (un cercle du dessin au moins '
                                   '10 % plus gros que l’outil) — entrée en hélice')
        mark = next((m for m in marks if reg.buffer(1e-6).covers(Point(m[:2]))
                     and p.distance(Point(m[:2])) < s.D + s.stock), None)
        if s.hole is not None and _room(p, *s.hole[:2]) - s.left < 0.05 * s.D:
            s.hole = None
        cl = pocket(p, s, climb, s.hole or mark, tp.warnings)
        if cl is None and s.hole is not None:
            s.hole = None
        if how == 'trou' and s.hole is None:             # trou inutilisable : dit, et la descente se fait en hélice
            how = 'helice'
            tp.warnings.append('usinage trochoïdal : trou percé trop près du bord de la poche — entrée en hélice')
            cl = pocket(p, s, climb, mark, tp.warnings)
        if cl is None and mark is not None:
            cl = pocket(p, s, climb, None, tp.warnings)
        if cl is None:
            tp.warnings.append('usinage trochoïdal : une partie de la poche est trop étroite pour entrer — laissée')
            continue
        cl.how, cl.slot = how, 0.0
        if s.entry == 'rampe':
            room = p.buffer(-s.left)
            for k in (2.0, 1.5, 1.0, 0.75, 0.5):
                from shapely.geometry import LineString
                x, y, ra = cl.start[0], cl.start[1], cl.start[2]
                far = (x - cl.u[0] * k * s.D, y - cl.u[1] * k * s.D)
                if room.covers(LineString([(x, y), far]).buffer(max(1e-6, ra - 1e-4))):
                    cl.how, cl.slot = 'rampe', k * s.D
                    break
        done.append((p, cl))
        pos = cl.pos
    w = Writer(em, s)
    for z0, z, _low in _levels(op, s, None, S):
        for p, cl in done:
            w.level(cl, z0, z, cl.how, cl.slot, cl.u)
            w.leave(cl, op.troch_exit)

            def free(points, c=cl):
                return bool((c.gap(np.array(points, float)) <= 1e-3).all())
            for more in s.passes_left:
                ring_area = p.buffer(-more, quad_segs=qs) if more > 0 else p
                for r, c in S.order_chains([(r, True) for r in S.rings_of(ring_area, not climb)], em.pos):
                    finish_ring(w, r, c, z, climb, 0.4 * s.R, free, r)
    got = [shapely.buffer(shapely.points(cl.C[:cl.n, :2]), cl.C[:cl.n, 2] + s.R + 1e-3, quad_segs=24)
           for _p, cl in done]
    miss = offset_region(whole, s.R - s.left - 0.01 * s.D, quad_segs=24)
    miss = miss.difference(shapely.union_all(np.concatenate(got))) if got else miss
    miss = [m for m in _polys(miss.buffer(-0.01 * s.D)) if m.area > (0.01 * s.D) ** 2]
    miss = [m.buffer(0.02 * s.D) for m in miss]
    if done:                                             # … et les goulets où aucune passe ne va
        left = offset_region(whole, s.R, quad_segs=qs).difference(shapely.union_all([p for p, _cl in done]).buffer(
            s.R + 1e-3, quad_segs=qs))
        miss += [m.buffer(0.0025 * s.D) for m in _polys(left.buffer(-0.0025 * s.D))]
        miss = _polys(shapely.union_all(miss).intersection(reg)) if miss else []
    _narrow(tp, s, reg, whole, miss, qs)
    _say(tp, s, em)


def _narrow(tp, s, reg, whole, miss, qs) -> None:
    """Dit et garde (`tp.skipped_pockets` : montrés sur le dessin, avec les poches trop petites d'une gravure) les
    endroits que l'opération laisse pleins : ceux où l'outil n'entre pas — les angles moins fermés que 60° environ,
    qu'il arrondit comme toute fraise, ne comptent pas —, et `miss`, où il entre sans la place d'une boucle."""
    import shapely
    out = _polys(reg.buffer(-s.stock).difference(whole.buffer(s.R + 0.01 * s.D, quad_segs=qs))) if not whole.is_empty \
        else _polys(reg)
    out = [q for q in out if q.area > 0.65 * s.R ** 2]
    if not out and not miss:
        return
    for q in out + miss:
        rings = [[[round(x, 4), round(y, 4)] for x, y in r.coords] for r in (q.exterior, *q.interiors)]
        tp.skipped_pockets.append({'pts': rings[0], 'trous': rings[1:], 'area': round(float(q.area), 5),
                                   'reason': 'passage', 'left': 1.0})
    for found, why in ((out, 'où l’outil n’entre pas (passages ou angles trop étroits)'),
                       (miss, 'trop étroit(s) pour une boucle')):
        if found:
            size = sum(m.area for m in found)
            worst = shapely.point_on_surface(max(found, key=lambda m: m.area))
            tp.warnings.append(f'usinage trochoïdal : {len(found)} endroit(s) {why}, pas vidé(s) (environ {size:.3g} '
                               f'mm², surtout vers X {worst.x:.4g} Y {worst.y:.4g}) — un outil plus petit, ou un reste '
                               'matière')


def _say(tp, s, em) -> None:
    if s.lift > 0 and s.lift >= s.depth:
        tp.warnings.append(f'usinage trochoïdal : relevage au retour de {s.lift:g} mm, plus que la profondeur')
    if s.back > 0 and s.feed > 0 and s.back < s.feed:
        tp.warnings.append('usinage trochoïdal : retour plus lent que la coupe')
