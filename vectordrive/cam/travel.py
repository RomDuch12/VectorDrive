"""Les déplacements hors matière d'un parcours, et leur trait à l'écran (demande du 16/12 : « corriger couleurs vive
déplacements hors matiere (ça laisse penser qu'on usine) »).

Une seule règle et une seule couleur pour toutes les vues (dessin, 3D, simulation, vignette d'un programme, fiche de
réglage) : ce qui n'enlève pas de matière se trace en pointillé gris fin, l'usinage garde sa couleur.

Gris seulement ce qui est PROUVÉ hors matière ; au moindre doute, la couleur de l'usinage :

- tout rapide, sauf un rapide non vertical sous le haut de la matière au début de l'opération, comme pour
  `rapid_check` (sa surépaisseur, 0 après un surfaçage de toute l'emprise, un Z de départ plus haut ; Z 0 s'il est
  inconnu ; une liaison baissée sur une zone vidée n'en est pas) : celui-là est une alerte (`ALERT`, nature 'danger'),
  jamais gris ;
- une avance strictement au-dessus du haut prouvé du brut (approche, liaison, dégagement) ; celle qui le traverse y
  est coupée ; une avance à la cote exacte du haut du brut est de l'usinage.

Le haut prouvé est celui que le calcul du parcours a connu (`stamp`, gardé dans `Toolpath.stock_top`) : Z 0, la
surépaisseur du brut réglé (sauf après un surfaçage de toute l'emprise) ou le Z de départ, le plus haut des trois.
Il n'est retenu que pour les opérations 2D et
2,5D du logiciel, et seulement si le réglage donne encore le même (`tops_of`) : brut changé, défait, opération changée
sans recalcul, parcours importé (TypeEdit) ou relu, laser, fil, enroulement, autre prise, pièce 3D, stratégie d'un
plugin : inconnu, seuls les rapides sont gris. Pour l'affichage seulement : aucun parcours, aucun programme n'est
changé. Sans Qt (sauf `pen`)."""
from __future__ import annotations

import functools
import math

#: écart sous lequel une cote est celle du haut du brut (mm)
EPS = 1e-6
#: pointillé des déplacements : trait et vide (pixels), 2D comme 3D
DASH = (3.0, 4.0)
#: contraste voulu entre le gris des déplacements et les fonds (WCAG ; 3 : un trait lisible, sans plus)
CONTRAST = 3.0
#: un rapide non vertical sous le haut du brut : l'alerte vive d'avant (orange), dans toutes les vues
ALERT = '#e06000'
#: natures dont le haut du brut est connu au calcul : 2D et 2,5D du logiciel, la pièce sous Z 0 (ou sous le brut)
KNOWN_KINDS = ('gravure', 'contour', 'poche', 'percage', 'vcarve', 'prismatique', 'chanfrein_bord', 'decoupe3d',
               'reste', 'finition25d', 'taraudage', 'percage_fraise', 'chanfrein', 'surfacage', 'texte_machine',
               'trochoidal')


# --- la règle ----------------------------------------------------------------------------------------------------
class Top(float):
    """Le haut du brut d'un parcours. Sa valeur : le haut PROUVÉ, le plus prudent (au-dessus : gris) ; `floor` : le
    haut de la matière au début de l'opération (`floor_of`), sous lequel un rapide non vertical est l'alerte, comme
    pour `rapid_check` ; `lows` : les cotes des liaisons baissées sur une
    zone déjà vidée (`strategies.apply_faced`), jamais une alerte."""

    def __new__(cls, value, floor=None, lows=()):
        self = super().__new__(cls, value)
        self.floor = float(value) if floor is None else float(floor)
        self.lows = frozenset(lows)
        return self


def crest(tool) -> float:
    """Hauteur au plus des crêtes que cet outil laisse entre deux passes d'un surfaçage (mm) : 0 pour un outil plat ; à
    la boule, au cône ou à l'outil de forme, son profil à mi-pas (le vrai pas, passes entières, est plus petit).
    `inf` : les passes ne se touchent pas, il reste des bandes de brut."""
    import numpy as np
    from .advanced import tool_profile
    from .simulate import drill_cone
    from .strategies import face_step
    step = face_step(tool)                               # (d'un foret, le sien : son cône d'image n'en a pas)
    tool = drill_cone(tool)
    if tool.kind not in ('boule', 'conique', 'profil'):
        return 0.0 if step <= tool.diameter + 1e-6 else math.inf
    return float(tool_profile(tool, np.array([step / 2]))[0])


def faced_top(setup, op, top: float, doc=None) -> float:
    """Le dessus de la matière quand `op` commence, d'un brut dont le haut est à `top` : descendu par les surfaçages
    actifs de toute son emprise (ni objet ni couleur choisis) placés avant elle. Sans Z de départ, un surfaçage part du
    haut du brut et finit à Z 0 ou dessous : 0. Avec, il finit à son Z de départ moins sa profondeur, parfois encore
    au-dessus de Z 0 (25/12 : les cycles d'après descendaient en rapide dans ce reste). À la boule ou au cône, plus haut
    de ses crêtes (`crest`). Sans outil, au laser ou dans une autre prise de la pièce, il ne surface rien ici."""
    from ..core import workspace as WS
    top = max(0.0, float(top))
    for o in getattr(setup, 'operations', None) or ():
        if top <= 0 or o is op or o.id == op.id:
            break
        if not o.enabled or o.kind != 'surfacage' or o.items or o.sources:
            continue
        tool = setup.tool(o.tool_id)
        if tool is None or tool.kind == 'laser' or (getattr(o, 'wrap', 'none') or 'none') != 'none' \
                or WS.op_setup(o, doc) != ('', -1):
            continue
        z = float(getattr(o, 'z_start', 0.0) or 0.0)
        rough = crest(tool)
        left = z - abs(o.depth) + rough if z or rough else 0.0
        top = min(top, left if left > EPS else 0.0)
    return top


def top_of(tp, op, tool, s2, s3, setup=None) -> float | None:
    """Le haut prouvé du brut du parcours `tp` d'après ce réglage (mm) ; None : inconnu, ou pas prouvé. `op`, `tool` :
    son opération et son outil (ou None) ; `s2`, `s3` : les bruts 2D et 3D du réglage `setup` (sans lui, aucun
    surfaçage n'est vu d'avance)."""
    from .rapid_check import no_z
    if op is None or getattr(tp, 'source', 'vectordrive') != 'vectordrive' or op.kind not in KNOWN_KINDS:
        return None                                      # importé, relu, plugin, pièce 3D, relief : on ne sait pas
    if no_z(tp, op, tool) or (getattr(op, 'wrap', 'none') or 'none') != 'none':
        return None
    body = getattr(op, 'body3d', -1)
    if getattr(op, 'setup_face', '') or int(-1 if body is None else body) >= 0:
        return None                                     # autre prise : la matière au-dessus d'elle n'est pas connue
    top = max(0.0, float(getattr(op, 'z_start', 0.0) or 0.0))
    if s3.active():
        top = max(top, float(s3.top or 0.0))
    if s2.active():                                      # (surfacé avant : plus bas, c'est prouvé)
        high = float(s2.top or 0.0)
        top = max(top, high if setup is None else faced_top(setup, op, high))
    return top


def floor_of(op, setup, s2, s3, doc=None) -> float:
    """Le haut de la matière au début de l'opération, celui de `rapid_check` : la surépaisseur du brut 2D comme
    `strategies.stock_top` (0 après un surfaçage de toute l'emprise, ou sans emprise dans le dessin `doc`), le haut
    d'un brut 3D, un Z de départ plus haut. Un Z de départ négatif ne la baisse pas : rien ne prouve que la matière
    au-dessus a été enlevée (`rapid_check` y voit un rapide dans la matière)."""
    rise = 0.0
    if s2.active() and not s3.active():
        from ..core import stock2d
        rise = faced_top(setup, op, float(s2.top or 0.0), doc)
        if rise > 0 and doc is not None and stock2d.box_for(doc, setup) is None:
            rise = 0.0
    if s3.active():
        rise = max(rise, float(s3.top or 0.0))
    return max(rise, float(getattr(op, 'z_start', 0.0) or 0.0))


def stamp(tp, op, setup, doc=None) -> None:
    """Au calcul : le haut du brut connu à cet instant, gardé avec le parcours (`Toolpath.stock_top`, un `Top`) ; une
    autre prise de pièce (`core.workspace.op_setup` du dessin `doc`) : inconnu."""
    try:
        from ..core import stock2d, stock3d
        if doc is not None:
            from ..core import workspace as WS
            if WS.op_setup(op, doc) != ('', -1):
                tp.stock_top = None
                return
        s2, s3 = stock2d.of_setup(setup), stock3d.of_setup(setup)
        top = top_of(tp, op, setup.tool(op.tool_id), s2, s3, setup)
        tp.stock_top = None if top is None else Top(top, floor_of(op, setup, s2, s3, doc))
    except Exception:                                    # noqa: BLE001 — pour l'écran seulement : inconnu
        tp.stock_top = None


def lowered(tp) -> set:
    """Les cotes des liaisons que `strategies.apply_faced` a baissées sur une zone vidée (absentes du parcours
    d'origine `tp.unfaced`)."""
    was = getattr(tp, 'unfaced', None)
    if not was:
        return set()
    old = {round(m.z, 6) for m in was if m.kind == 'rapid'}
    return {round(m.z, 6) for m in tp.moves if m.kind == 'rapid'} - old


def tops_of(toolpaths, setup) -> dict:
    """{id(parcours): haut de son brut (`Top`)} — celui de son calcul, si le réglage donne encore le même ; sinon
    None."""
    from ..core import stock2d, stock3d
    out = {id(tp): None for tp in toolpaths or ()}
    try:
        s2, s3 = stock2d.of_setup(setup), stock3d.of_setup(setup)
        ops = {o.id: o for o in setup.operations}
        for tp in toolpaths or ():
            then = getattr(tp, 'stock_top', None)
            if then is None:
                continue
            now = top_of(tp, ops.get(tp.op_id), setup.tool(tp.tool_id), s2, s3, setup)
            if now is not None and abs(now - then) <= EPS:
                out[id(tp)] = Top(then, getattr(then, 'floor', then), lowered(tp))
    except Exception:                                    # noqa: BLE001 — pour l'écran : les rapides seuls
        pass
    return out


def alert_floor(top) -> tuple:
    """(cote, cotes permises) d'un haut de `tops_of` : sous la cote, un rapide non vertical est l'alerte, sauf à l'une
    des cotes permises (liaison baissée sur une zone vidée) ; haut inconnu : Z 0."""
    if top is None:
        return 0.0, frozenset()
    return getattr(top, 'floor', float(top)), getattr(top, 'lows', frozenset())


def cut_runs(pts, top: float) -> list:
    """Une avance `pts` [(x, y, z, …)] en morceaux [(hors matière ?, points)], bout à bout. Hors matière : un segment
    entièrement au-dessus du haut du brut `top` (l'un des bouts strictement) ; celui qui le traverse y est coupé (les
    valeurs de plus, après z, suivent au prorata) ; un segment à la cote exacte du haut : de l'usinage."""
    hi, lo = top + EPS, top - EPS
    high = [i for i, p in enumerate(pts) if p[2] > hi]
    if not high:                                         # tout dans la matière : le cas courant, sans rien recopier
        return [(False, pts)]
    out: list = []

    def add(air, seq):
        if out and out[-1][0] is air:
            out[-1][1].extend(seq[1:])
        else:
            out.append((air, list(seq)))
    last = 0
    for k in sorted({k for i in high for k in (i, i + 1) if 0 < k < len(pts)}):
        if k - 1 > last:                                 # les segments d'avant, ni l'un ni l'autre bout en haut
            add(False, pts[last:k])
        a, b = pts[k - 1], pts[k]
        za, zb = a[2], b[2]
        if min(za, zb) >= lo:
            add(True, (a, b))
        elif max(za, zb) <= hi:
            add(False, (a, b))
        else:                                            # il traverse : coupé au haut du brut
            t = (top - za) / (zb - za)
            c = tuple(u + (v - u) * t for u, v in zip(a, b))
            add(za > zb, (a, c))
            add(zb > za, (c, b))
        last = k
    if last < len(pts) - 1:
        add(False, pts[last:])
    return out


def rapid_runs(pts, floor: float, lows=()) -> list:
    """Des rapides `pts` en morceaux [(nature, points)] : 'rapid', ou 'danger' pour un segment non vertical dont un bout
    est sous `floor` (le haut que l'opération a utilisé), sauf un segment à plat à l'une des cotes `lows` (une
    liaison baissée sur une zone vidée)."""
    lim = floor - EPS
    if all(p[2] >= lim for p in pts):
        return [('rapid', pts)]
    out: list = []
    for a, b in zip(pts, pts[1:]):
        bad = min(a[2], b[2]) < lim and (abs(a[0] - b[0]) > 1e-6 or abs(a[1] - b[1]) > 1e-6) \
            and not (abs(a[2] - b[2]) <= EPS and round(a[2], 6) in lows)
        kind = 'danger' if bad else 'rapid'
        if out and out[-1][0] == kind:
            out[-1][1].append(b)
        else:
            out.append((kind, [a, b]))
    return out


def descends(tp, top: float) -> bool:
    """Le parcours coupe-t-il sous le haut du brut ? (Sinon, un tracé 2D : rien à en dire.)"""
    lim = top - EPS
    return any(m.z < lim for m in tp.moves if m.kind != 'rapid')


def split(lines, top: float | None) -> list:
    """Les tracés d'un parcours (`Toolpath.polylines`) : [(nature, points)], nature 'rapid' (gris), 'air' (avance hors
    matière, grise), 'danger' (rapide non vertical sous le haut que l'opération a utilisé, ou sous Z 0 s'il est
    inconnu : alerte, `alert_floor`) ou 'feed'. `top` None, ou aucune coupe sous lui : les avances telles quelles."""
    floor, lows = alert_floor(top)
    out = []
    lim = None if top is None else top - EPS
    if lim is not None and not any(p[2] < lim for kind, pts in lines if kind != 'rapid' for p in pts[1:]):
        lim = None                                       # tracé 2D au-dessus du brut : ses avances restent l'usinage
    for kind, pts in lines:
        if kind == 'rapid':
            out += rapid_runs(pts, floor, lows)
        elif lim is None:
            out.append((kind, pts))
        else:
            out += [('air' if air else 'feed', run) for air, run in cut_runs(pts, top)]
    return out


def lengths(pts) -> list:
    """La longueur depuis le premier point, plus 1 (une valeur jamais nulle : la marque d'un déplacement en 3D)."""
    out, n, a = [], 1.0, pts[0][:3]
    for p in pts:
        b = p[:3]
        n += math.dist(a, b)
        out.append(n)
        a = b
    return out


# --- le trait ----------------------------------------------------------------------------------------------------
@functools.lru_cache(maxsize=64)
def color(*grounds, least: float = CONTRAST) -> str:
    """Le gris des déplacements sur ces fonds ('#rrggbb') : le plus discret qui garde sur tous le contraste `least` (le
    plus moyen, à égalité) ; aucun ne le garde : celui qui se lit le mieux sur le pire des fonds."""
    from ..ui.themes import contrast, hexa
    worst = {g: min(contrast(hexa(g, g, g), b) for b in grounds) for g in range(0x10, 0xF8, 4)}
    good = [g for g in worst if worst[g] >= least]
    g = min(good, key=lambda v: (round(worst[v]), abs(v - 128))) if good else max(worst, key=worst.get)
    return hexa(g, g, g)


def pen(shade: str, width: float = 0):
    """Le trait des déplacements (QPen à largeur d'écran) ; `width` 0 : le plus fin — Qt y trace le pointillé aussi vite
    qu'un trait plein (100 000 segments : 40 ms)."""
    from PySide6.QtGui import QColor, QPen
    p = QPen(QColor(shade), width)
    p.setDashPattern([v / (width or 1.0) for v in DASH])
    p.setCosmetic(True)
    return p


def alert_pen(width: float = 2.0):
    """Le trait d'un rapide dans la matière : plein, vif, plus large (à largeur d'écran)."""
    from PySide6.QtGui import QColor, QPen
    p = QPen(QColor(ALERT), width)
    p.setCosmetic(True)
    return p
