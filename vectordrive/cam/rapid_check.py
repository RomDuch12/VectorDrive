"""Vérification des déplacements rapides d'un programme (demande du 02/12 : « Module de vérification post pro :
surveiller tous les déplacements rapides »).

Cas d'origine (02/12) : des rapides ont rayé une pièce, des traits fins rectilignes d'une poche à l'autre. Un rapide
ne coupe pas : il ne doit jamais toucher la matière, et passer assez haut au-dessus d'elle pour ce qu'on ne sait pas
(brut voilé, copeau, plaque pas tout à fait plane).

Deux entrées pour chaque machine :

- les mouvements de VectorDrive (`check_toolpaths`, les parcours `tp.moves` avec le Z de sécurité de leur opération) ;
- le texte du programme écrit, relu (`check_program`) : ISO et Heidenhain par `cam.ncread`, SimPL (DATRON) par une
  lecture propre à ce module, qui garde la ligne de chaque mouvement, suit les sous-programmes, les séquences et les
  programmes appelés (usermodule, comme un programme d'ensemble qui appelle des modules écrits par VectorDrive), en
  tenant compte des décalages `ShiftWcsInc` (les autres changements de repère sont dits non suivis), et trace les
  cycles de la machine qui enlèvent de la matière (surfaçage RectangleFace, contour RectFromMid, poches et perçages :
  à peu près) ; leur course rapide (`strokeRapidZ`) est vérifiée au centre du cycle, comme une descente rapide.

Les décalages `ShiftWcsInc` d'un SimPL suivent la règle de la DATRON (demande du 05/12 : « Datron ShiftWcsInc n'est
actif que pendant le programme, à la fin prog l'origine machine revient à la même valeur qu'avant l'execution ») : un
décalage s'ajoute aux précédents et reste actif dans tout le reste du programme, sous-programmes, séquences et
programmes appelés ensuite compris ; un décalage fait dans un programme appelé reste actif après son retour (appelé
deux fois, il décale deux fois) ; à la fin du programme, le repère revient à sa valeur d'avant l'exécution : chaque
programme relu (chaque fichier de `check_program`, `check_output`) repart de zéro, rien n'est hérité d'un programme
vérifié avant.

Sans Z réel, rien à vérifier : électroérosion à fil (fichiers .uNN, et tout programme ISO sans Z, comme le fil
écrit en .nc : un avis, sauf pour une sortie fil ou laser connue), laser, et toute suite dont le Z ne varie pas
et ne descend pas sous le haut du brut (tracé 2D au-dessus de la pièce) ; une suite plate plus basse est vérifiée.
Le haut du brut est le même partout : `top` (surépaisseur comprise), avant la carte des hauteurs comme dans elle.
`check_output` réunit le tout pour une sortie : le programme écrit relu s'il y en a un (ce qui va à la
machine), sinon les parcours — un même rapide n'est compté qu'une fois — et ne lève jamais d'exception (une erreur
devient un cas « relecture » ou « erreur »). Les boucles longues disent leur avancement (`core.progress`, Annuler).

La matière : le brut (plaque, brut 2D ou 3D du dessin, ou l'en-tête WorkpieceGeometry du SimPL) sur une carte de
hauteurs, creusée au fil du programme par l'outil (rayon, cône, boule : `cam.simulate`). Pour chaque rapide, l'écart
entre l'outil (son profil compris) et la matière dessous, le long du mouvement, comparé au Z de sécurité qui convient :
au-dessus du brut jamais usiné (le plus haut), au-dessus de ce qui est déjà usiné (surfacé, poche vidée). Signalé :

- un rapide qui entre dans la matière (bloquant), un rapide oblique qui y plonge, une descente rapide qui s'y arrête
  ou s'arrête à moins de `GRAZE` mm d'elle, un rapide qui la frôle ;
- un rapide plus bas que le Z de sécurité de la zone traversée (ou que le seuil réglé dans F10) ;
- dans un SimPL qui appelle des modules : un module lancé à un décalage ShiftWcsInc qui ne tombe pas sur la surface
  laissée par le surfaçage (ex. surfaçage à +0,04 avec 0,1 de passe, surface à -0,06, modules lancés à -0,02 : 0,04 mm
  au-dessus de la surface).

Une remontée verticale en rapide est sûre (l'outil sort par où il est entré) : jamais signalée. Pour chaque cas : la
ligne du programme (ou le rang du mouvement), la position, la hauteur de la matière dessous, l'outil.

Les Z de sécurité sont lus par la seule fonction `safe_heights` (réglages des opérations, sinon F10), à rebrancher sur
les deux Z de sécurité des programmes machines (brut jamais usiné > déjà usiné) quand ils existent.
"""
from __future__ import annotations

import math
import pathlib
import re
from dataclasses import dataclass, field

from . import fao_native as _FN
from . import post_native as _PN
from .model import CamTool, Move, arc_points

BLOQUANT, ATTENTION = 'bloquant', 'attention'
#: pénétration tolérée d'un rapide dans la matière (mm, comme `simulate.RAPID_TOL`)
TOL = 0.02
#: un rapide plus près que cela de la matière la frôle (mm) : il la touchera au moindre défaut de planéité
GRAZE = 0.05
#: écart toléré sous un Z de sécurité (arrondis des cotes écrites, mm)
EPS = 0.005
#: une cellule plus basse que le brut de tant est « déjà usinée » (mm)
CUT_EPS = 0.005
#: décalage ShiftWcsInc toléré par rapport à la surface laissée par le surfaçage (mm)
SHIFT_TOL = 0.005
#: cellules de la carte de hauteurs au plus (le pas suit)
MAX_CELLS = 1_500_000
#: pas le plus fin de la carte (mm)
MIN_RES = 0.01
#: profondeur des programmes appelés suivis
CALL_DEPTH = 8
#: matière absente (hors du brut)
NO_MATTER = -1e9
#: réglages F10 : sortie bloquée ('non', 'matiere', 'tous') ; hauteur minimale des rapides (0 : le Z de la zone)
BLOCK_KEY = 'fao/rapides_bloquer'
FLOOR_KEY = 'fao/rapides_seuil'

#: genres de cas, dans l'ordre où ils sont montrés : (niveau, libellé)
KINDS = {
    'matiere': (BLOQUANT, 'rapide dans la matière'),
    'oblique': (BLOQUANT, 'rapide oblique qui plonge dans la matière'),
    'descente': (BLOQUANT, 'descente rapide dans la matière ou contre elle'),
    'frole': (BLOQUANT, 'rapide qui frôle la matière'),
    'bas_brut': (ATTENTION, 'rapide sous le Z de sécurité, au-dessus du brut jamais usiné'),
    'bas_usine': (ATTENTION, 'rapide sous le Z de sécurité, au-dessus de la zone déjà usinée'),
    'decalage': (ATTENTION, 'module lancé à un décalage ShiftWcsInc hors de la surface'),
    'repere': (ATTENTION, 'changement de repère non suivi'),
    'module': (ATTENTION, 'programme appelé introuvable'),
    'relecture': (ATTENTION, 'relecture du programme impossible'),
    'parcours': (ATTENTION, 'vérification des parcours impossible, programme écrit sans rapide à vérifier'),
    'sans_z': (ATTENTION, 'programme sans Z, rapides non vérifiés'),
    'annule': (ATTENTION, 'vérification des rapides annulée'),
    'erreur': (ATTENTION, 'vérification des rapides en défaut'),
}
#: genres qui disent que rien n'a été vérifié : la sortie est bloquée si le réglage F10 bloque
UNCHECKED_KINDS = ('annule', 'erreur')
#: les genres qui sont des rapides (les seuls qui bloquent la sortie, réglage F10) ; les autres sont des avis
RAPID_KINDS = ('matiere', 'oblique', 'descente', 'frole', 'bas_brut', 'bas_usine')
#: opérations et natures d'outil sans Z réel : rien à vérifier (le fil, le faisceau ne touchent pas en rapide)
NO_Z_OPS = ('fil_edm', 'laser', 'laser_decoupe', 'laser_gravure')
NO_Z_TOOLS = ('laser',)
#: changements de repère SimPL que la relecture ne suit pas
WCS_WORDS = ('ShiftWcsAbs', 'SetWcs', 'LoadWcs')
#: avancement dit tous les tant de mouvements (et lignes SimPL)
PROGRESS_EVERY = 512


# --- les Z de sécurité --------------------------------------------------------------------------------------------
@dataclass
class Heights:
    """Hauteurs au-dessus de la matière (mm) : `raw` au-dessus du brut jamais usiné, `cut` au-dessus de ce qui est déjà
    usiné, `approach` hauteur d'approche ; `floor` : seuil réglé (F10) qui remplace les deux premiers (0 : sans)."""
    raw: float = 2.0
    cut: float = 0.2
    approach: float = 0.5
    floor: float = 0.0

    def need(self, virgin: bool) -> float:
        if self.floor > 0:
            return self.floor
        return self.raw if virgin else min(self.cut, self.raw)


def _num(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _settings(settings=None):
    """Les réglages donnés, sinon ceux du poste (None s'ils sont indisponibles)."""
    if settings is not None:
        return settings
    try:
        from ..portable import settings as _poste
        return _poste()
    except Exception:                                    # réglages indisponibles : valeurs d'office
        return None


def safe_heights(op=None, settings=None, ops=None) -> Heights:
    """Les Z de sécurité à respecter, lus ici et nulle part ailleurs (à rebrancher sur les deux Z de sécurité des
    programmes machines) : ceux de l'opération `op` (safe_z au-dessus du brut, safe_z_faced au-dessus de l'usiné —
    0 : sans, le premier partout —, clear_z) ; sinon les plus bas des opérations `ops` ; sinon ceux des nouvelles
    opérations (F10 › FAO : fao/z_degagement, fao/z_surface, fao/z_approche). Le seuil F10 « fao/rapides_seuil »
    s'y ajoute ; `settings` : réglages (QSettings), sinon ceux du poste ; illisibles : les valeurs d'office."""
    h = Heights()
    vals = None
    if op is not None:
        vals = [(_num(op.safe_z, 2.0), _num(getattr(op, 'safe_z_faced', 0.0)), _num(getattr(op, 'clear_z', 0.5)))]
    elif ops:
        vals = [(_num(o.safe_z, 2.0), _num(getattr(o, 'safe_z_faced', 0.0)), _num(getattr(o, 'clear_z', 0.5)))
                for o in ops]
    st = _settings(settings)
    if st is not None:
        try:
            from ..ui.options import value
            if vals is None:
                vals = [(_num(value(st, 'fao/z_degagement'), 2.0), _num(value(st, 'fao/z_surface'), 0.2),
                         _num(value(st, 'fao/z_approche'), 0.5))]
            h.floor = max(0.0, _num(value(st, FLOOR_KEY)))
        except Exception:                                # réglage inconnu (plugin ancien…) : valeurs d'office
            pass
    if vals:
        h.raw = min(v[0] for v in vals)
        h.cut = min((v[1] if v[1] > 0 else v[0]) for v in vals)
        h.approach = min(v[2] for v in vals)
    h.cut = min(h.cut, h.raw)
    return h


def block_mode(settings=None) -> str:
    """Le réglage F10 « Vérification des rapides : bloquer la sortie » : 'non', 'matiere' ou 'tous'."""
    try:
        from ..ui.options import value
        v = str(value(_settings(settings), BLOCK_KEY) or 'non')
    except Exception:                                    # réglage illisible : avertir seulement
        v = 'non'
    return v if v in ('non', 'matiere', 'tous') else 'non'


# --- les cas signalés ---------------------------------------------------------------------------------------------
def _mm(v: float) -> str:
    return f'{v:.3f}'.replace('.', ',')


@dataclass
class Issue:
    """Un rapide suspect (ou un décalage) : genre (`KINDS`), où (fichier et ligne, ou parcours et rang du mouvement),
    position de l'outil, matière dessous, écart outil-matière, Z de sécurité demandé, outil."""
    kind: str
    name: str = ''                  # parcours, ou fichier du programme
    line: int = 0                   # ligne du programme (1 = la première) ; 0 : inconnue
    index: int = 0                  # rang du mouvement dans le parcours (1 = le premier)
    x: float | None = None
    y: float | None = None
    z: float | None = None
    under: float | None = None      # haut de la matière sous l'outil (Z)
    gap: float = 0.0                # écart outil-matière (négatif : dedans)
    need: float = 0.0               # Z de sécurité demandé au-dessus de la matière
    tool: str = ''
    detail: str = ''                # texte propre (décalage, programme introuvable)

    @property
    def level(self) -> str:
        return KINDS.get(self.kind, (ATTENTION, ''))[0]

    def where(self) -> str:
        if self.line:
            return f'{self.name} l. {self.line}' if self.name else f'l. {self.line}'
        if self.index:
            return f'« {self.name} », mouvement {self.index}' if self.name else f'mouvement {self.index}'
        return f'« {self.name} »' if self.name else ''

    def text(self) -> str:
        if self.detail:
            return self.detail
        pos = '' if self.x is None else f'X {_mm(self.x)} Y {_mm(self.y)} Z {_mm(self.z)}'
        under = '' if self.under is None else f', matière à Z {_mm(self.under)} dessous'
        if self.kind in ('matiere', 'oblique') or (self.kind == 'descente' and self.gap < 0):
            how = f'{_mm(-self.gap)} mm dedans'
        elif self.kind in ('descente', 'frole'):
            how = f'à {_mm(self.gap)} mm d’elle'
        else:
            how = f'à {_mm(self.gap)} mm au-dessus, Z de sécurité {_mm(self.need)} mm'
        label = KINDS.get(self.kind, (ATTENTION, self.kind))[1]
        tool = f', outil « {self.tool} »' if self.tool else ''
        return f'{label[0].upper()}{label[1:]} ({self.where()}) : {pos}{under} ({how}){tool}.'


def notes(issues, limit: int = 6) -> list:
    """[(niveau, texte)] pour le récapitulatif avant l'écriture : les `limit` premiers cas de chaque genre, puis le
    nombre des autres."""
    out = []
    for kind, (level, label) in KINDS.items():
        mine = [i for i in issues if i.kind == kind]
        out += [(level, 'Rapides : ' + i.text()) for i in mine[:limit]]
        if len(mine) > limit:
            out.append((level, f'Rapides : … et {len(mine) - limit} autre(s) cas « {label} ».'))
    return out


def locking(issues, mode: str) -> list:
    """Les textes des cas qui bloquent la sortie selon le réglage F10 `mode` : 'non' (aucun), 'matiere' (les
    rapides dans la matière ou contre elle), 'tous' (tout rapide suspect) ; les avis (décalage, programme appelé
    introuvable, relecture impossible) ne bloquent jamais. Vérification annulée ou en défaut (`UNCHECKED_KINDS`)
    avec un réglage qui bloque : la sortie est bloquée aussi (rien n'est écrit sans le contrôle demandé)."""
    stop = [i.text() for i in issues if i.kind in UNCHECKED_KINDS]
    if mode == 'tous':
        return stop + [i.text() for i in issues if i.kind in RAPID_KINDS]
    if mode == 'matiere':
        return stop + [i.text() for i in issues if i.level == BLOQUANT]
    return []


def called_programs(files, rules=None) -> list:
    """[(fichier, date)] des programmes appelés (usermodule) par les SimPL `files` [(nom, texte)], et par ceux qu'ils
    appellent (date : None si illisible) — pour savoir si une vérification d'avant vaut encore."""
    import os
    from . import ncpaths
    out, seen = [], set()
    todo = [(t, None, 0) for _n, t in files]
    while todo:
        text, caller, depth = todo.pop()
        if depth > CALL_DEPTH:
            continue
        for _word, target in _USERMODULE.findall(text):
            raw = target[8:] if target.lower().startswith('network:') else target
            found = ncpaths.resolve(raw, caller, rules) or ncpaths.resolve(target, caller, rules)
            if not found or _key(found) in seen:
                continue
            seen.add(_key(found))
            try:
                out.append((found, os.path.getmtime(found)))
                todo.append((pathlib.Path(found).read_text(encoding='utf-8', errors='replace'), found, depth + 1))
            except OSError:
                out.append((found, None))
    return sorted(out)


def summary(issues) -> str:
    """Les cas en une ligne : « 3 rapide(s) dans la matière, 12 sous le Z de sécurité… » ('' : aucun)."""
    parts = []
    for kind, (_level, label) in KINDS.items():
        n = sum(1 for i in issues if i.kind == kind)
        if n:
            parts.append(f'{n} {label}')
    return ' ; '.join(parts)


# --- le moteur : carte de hauteurs, outil, rapides ----------------------------------------------------------------
@dataclass
class Run:
    """Une suite de mouvements d'un même outil : pas (genre, x, y, z, cx, cy, ligne) ou ('area', forme shapely, z,
    ligne) pour la matière enlevée par un cycle de la machine ; `continuous` : la position suit celle de la suite
    d'avant (faux après un changement d'outil : position inconnue)."""
    name: str
    tool: CamTool | None
    tool_name: str = ''
    heights: Heights = field(default_factory=Heights)
    steps: list = field(default_factory=list)
    continuous: bool = False


def _engine_tool(tool: CamTool | None, res: float) -> CamTool:
    """L'outil tel que la carte le creuse (comme `simulate.sim_tool`)."""
    from .simulate import MAX_TOOL, drill_cone
    tool = tool or CamTool(diameter=0.2)
    if tool.kind == 'laser':
        tool = CamTool(diameter=max(tool.diameter, res))
    tool = drill_cone(tool)
    if tool.kind not in ('boule', 'conique'):
        tool = CamTool(kind='fraise', diameter=max(tool.diameter, res))
    if tool.diameter > MAX_TOOL:
        tool = CamTool(kind='fraise', diameter=1.0)
    return tool


def _extent(runs):
    xs, ys = [], []
    for run in runs:
        b = _PN.steps_box(run.steps)                     # sans cycle : par le moteur natif
        if b is not None:
            xs += [b[0], b[2]]
            ys += [b[1], b[3]]
            continue
        for s in run.steps:
            if s[0] == 'area':
                b = s[1].bounds
                xs += [b[0], b[2]]
                ys += [b[1], b[3]]
            else:
                xs.append(s[1])
                ys.append(s[2])
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


class _Map:
    """La matière : hauteurs H sur une grille (H0 : le brut intact), `top` le haut du brut."""

    def __init__(self, runs, box, top: float, max_cells: int):
        import numpy as np
        e = _extent(runs)
        r = max([(_engine_tool(run.tool, 0.01).body_diameter() / 2) for run in runs] + [0.5])
        m = min(r, 10.0) + 1.0
        x0, y0, x1, y1 = e[0] - m, e[1] - m, e[2] + m, e[3] + m
        res = max(math.sqrt((x1 - x0) * (y1 - y0) / max_cells), MIN_RES)
        self.x0, self.y0, self.res, self.top = x0, y0, res, top
        nx, ny = int(math.ceil((x1 - x0) / res)) + 1, int(math.ceil((y1 - y0) / res)) + 1
        self.H = np.full((ny, nx), float(top))
        if box is not None:
            xs = x0 + np.arange(nx) * res
            ys = y0 + np.arange(ny) * res
            if hasattr(box, 'heights'):                  # pièce ronde (`wrap.RoundStock`)
                self.H = np.asarray(box.heights(xs[None, :], ys[:, None]), dtype=float)
            elif hasattr(box, 'inside'):
                inside = box.inside(xs[None, :], ys[:, None])
                self.H = np.where(inside, max(float(top), float(getattr(box, 'top', top) or 0.0)), NO_MATTER)
            else:
                bx0, by0, bx1, by1 = box[0], box[1], box[3], box[4]
                inside = (xs[None, :] >= bx0 - 1e-9) & (xs[None, :] <= bx1 + 1e-9) & \
                         (ys[:, None] >= by0 - 1e-9) & (ys[:, None] <= by1 + 1e-9)
                self.H = np.where(inside, float(top), NO_MATTER)
        self.H0 = self.H.copy()
        self.peak = float(self.H0.max())                 # le plus haut du brut

    def area(self, poly, z: float) -> None:
        """Matière enlevée par un cycle : tout ce qui est dans `poly` descend à `z`."""
        import numpy as np
        import shapely
        bx0, by0, bx1, by1 = poly.bounds
        ny, nx = self.H.shape
        res = self.res
        i0, i1 = max(0, int(math.floor((bx0 - self.x0) / res))), min(nx - 1, int(math.ceil((bx1 - self.x0) / res)))
        j0, j1 = max(0, int(math.floor((by0 - self.y0) / res))), min(ny - 1, int(math.ceil((by1 - self.y0) / res)))
        if i1 < i0 or j1 < j0:
            return
        X, Y = np.meshgrid(self.x0 + np.arange(i0, i1 + 1) * self.res, self.y0 + np.arange(j0, j1 + 1) * self.res)
        inside = shapely.contains_xy(poly, X, Y)
        sub = self.H[j0:j1 + 1, i0:i1 + 1]
        sub[inside] = np.minimum(sub[inside], z)


class _Probe:
    """Le pied de l'outil sur la grille : décalages des cellules autour de la cellule la plus proche du point (rayon du
    corps, plus une cellule), rangés par la plus basse hauteur du profil qu'ils peuvent avoir — de quoi lire d'un coup
    l'écart outil-matière, aux distances exactes (celles de `simulate`, qui a creusé la carte)."""

    def __init__(self, tool: CamTool, res: float):
        import numpy as np
        from .advanced import tool_profile
        self.tool, self.res = tool, res
        self.r = r = max(tool.body_diameter() / 2, res / 2)
        k = int(math.ceil(r / res)) + 1
        di, dj = np.meshgrid(np.arange(-k, k + 1), np.arange(-k, k + 1))
        lo = np.maximum(0.0, np.hypot(di, dj) * res - res * 0.7072)      # au plus près, le point hors du centre
        keep = lo <= r + 1e-9
        di, dj, lo = di[keep], dj[keep], lo[keep]
        prof = tool_profile(tool, lo)
        ok = np.isfinite(prof)
        order = np.argsort(prof[ok], kind='stable')
        self.di, self.dj, self.prof_lo = di[ok][order], dj[ok][order], prof[ok][order]
        tip = tool.tip / 2 if tool.kind == 'conique' else tool.diameter / 2 if tool.kind != 'boule' else 0.0
        self.tip_r = max(tip, res * 0.75)                # sous la pointe (ou le plat) : au moins la cellule voisine
        from .advanced import _body
        self.native = _FN.rapid_probe(tool, _body(tool) / 2, self.di, self.dj, self.prof_lo, self.tip_r, res,
                                      NO_MATTER, CUT_EPS)

    def gaps(self, M: _Map, P, need: float):
        """(écart outil-matière, haut de la matière sous la pointe, vierge ?) pour chaque point P (n, 3) ; seules les
        cellules où le profil peut rester sous `need` comptent (au-delà, l'écart y est plus grand de toute façon)."""
        import numpy as np
        from .advanced import tool_profile
        if self.native is not None and self.res == M.res:    # moteur natif : les mêmes valeurs, au bit près
            got = _FN.rapid_gaps(self.native, M.H, M.H0, P, M.x0, M.y0, need, M.peak)
            if got is not None:
                return got
        m = max(int(np.searchsorted(self.prof_lo, need, side='right')), 1)
        di, dj = self.di[:m], self.dj[:m]
        ny, nx = M.H.shape
        ci = np.rint((P[:, 0] - M.x0) / M.res).astype(int)
        cj = np.rint((P[:, 1] - M.y0) / M.res).astype(int)
        out_g, out_u, out_v = [], [], []
        step = max(1, 1_000_000 // m)
        for a in range(0, len(P), step):
            Q = P[a:a + step]
            I = ci[a:a + step, None] + di[None, :]
            J = cj[a:a + step, None] + dj[None, :]
            valid = (I >= 0) & (I < nx) & (J >= 0) & (J < ny)
            Ic, Jc = np.clip(I, 0, nx - 1), np.clip(J, 0, ny - 1)
            H = np.where(valid, M.H[Jc, Ic], NO_MATTER)
            H0 = np.where(valid, M.H0[Jc, Ic], NO_MATTER)
            d = np.hypot(M.x0 + I * M.res - Q[:, 0, None], M.y0 + J * M.res - Q[:, 1, None])
            g = (Q[:, 2, None] + tool_profile(self.tool, d) - H).min(axis=1)
            tip = d <= self.tip_r + 1e-9
            u = np.where(tip, H, NO_MATTER).max(axis=1)
            v = (tip & (H >= H0 - CUT_EPS) & (H0 > NO_MATTER / 2)).any(axis=1)
            out_g.append(g)
            out_u.append(u)
            out_v.append(v)
        return np.concatenate(out_g) + 0.0, np.concatenate(out_u) + 0.0, np.concatenate(out_v)     # (jamais −0)


def _leaving(g, P, r: float) -> int:
    """Rapide qui part du point de coupe : rang du premier échantillon à juger. L'outil touche ce qu'il vient de
    couper (écart nul au départ) : le départ est sauté, puis les échantillons où il s'en éloigne (écart qui croît)
    tant qu'il reste à moins d'un rayon d'outil `r` du départ (en XY) ou hors de la matière (écart ≥ -TOL) — un
    rapide qui monte en entrant dans une paroi intacte a lui aussi un écart qui croît, mais négatif ; len(g) : il
    ne fait que s'éloigner."""
    k = 1
    while k < len(g) and g[k] > g[k - 1] + 1e-9 and \
            (math.hypot(P[k][0] - P[0][0], P[k][1] - P[0][1]) < r or g[k] >= -TOL):
        k += 1
    return k


def _check_rapid(M: _Map, probe: _Probe, a, b, heights: Heights, top: float, from_cut: bool = False):
    """Le cas d'un rapide a → b, ou None (`top` : le plus haut du brut ; `from_cut` : il part du point où une coupe
    s'arrête). Remontée verticale : jamais."""
    import numpy as np
    flat = math.hypot(b[0] - a[0], b[1] - a[1])
    if flat < 1e-9 and b[2] >= a[2] - 1e-9:
        return None                                      # remontée verticale (ou immobile) : sûre
    zmin = min(a[2], b[2])
    worst_need = max(heights.need(True), heights.need(False), GRAZE)
    if zmin - top >= worst_need + EPS:
        return None                                      # au-dessus de tout le brut, plus haut que le Z demandé
    need = worst_need + max(0.0, top - zmin) + EPS
    if flat < 1e-9:                                      # descente verticale : jugée à son point le plus bas
        P = np.array([b], dtype=float)
    else:
        n = max(2, int(math.ceil(max(flat, abs(b[2] - a[2])) / M.res)) + 1)
        t = np.linspace(0.0, 1.0, n)[:, None]
        P = np.asarray(a, dtype=float)[None, :] + t * (np.asarray(b, dtype=float) - np.asarray(a, dtype=float))[None, :]
    g, u, v = probe.gaps(M, P, need)
    if from_cut and flat >= 1e-9:
        k0 = _leaving(g, P, probe.r)
        if k0 >= len(g):
            return None                                  # il ne fait que s'éloigner de ce qu'il vient de couper
        P, g, u, v = P[k0:], g[k0:], u[k0:], v[k0:]
    has = u > NO_MATTER / 2                            # de la matière sous la pointe (sinon : hors du brut)
    k = int(np.argmin(g))
    if not np.isfinite(g[k]) or g[k] > 1e8:
        return None                                      # aucune matière à portée
    under = float(u[k]) if has[k] else None
    if flat < 1e-9:
        if g[k] < GRAZE:
            return 'descente', P[k], under, float(g[k]), 0.0
        return None
    if g[k] < -TOL:
        return ('oblique' if b[2] < a[2] - EPS else 'matiere'), P[k], under, float(g[k]), 0.0
    if g[k] < GRAZE:
        return 'frole', P[k], under, float(g[k]), 0.0
    req = np.where(v, heights.need(True), heights.need(False))
    deficit = req - g
    k = int(np.argmax(deficit))
    if deficit[k] <= EPS:
        return None
    return ('bas_brut' if v[k] else 'bas_usine'), P[k], (float(u[k]) if has[k] else None), float(g[k]), float(req[k])


def check_runs(runs, box=None, top: float = 0.0, max_cells: int = MAX_CELLS) -> list:
    """Les cas de tous les rapides des suites `runs` (dans l'ordre du programme, la matière creusée au fil des
    mouvements de coupe) ; `box` : brut (x0, y0, z0, x1, y1, z1), ou objet `inside` / `top` (`core.stock2d`,
    `core.stock3d`), None : matière partout à `top`."""
    from ..core import progress
    from . import stamp_native as NS
    from .simulate import BATCH, MAX_WINDOW, WINDOWS, _flush, _stamp_batch, _stamp_long, _stamp_rows, cut_radius_of
    runs = [r for r in runs if r.steps]
    if not runs or _extent(runs) is None or all(is_flat(r, None, _top_of(box, top)) for r in runs):
        return []
    M = _Map(runs, box, top, max_cells)
    H, x0, y0, res = M.H, M.x0, M.y0, M.res
    top_cut = M.peak
    fast = NS.NATIVE is not None and _FN.ready()
    out = []
    prev, prev_kind = None, 'rapid'
    total, done = sum(len(r.steps) for r in runs), 0
    for run in runs:
        if not run.continuous:
            prev, prev_kind = None, 'rapid'
        if is_flat(run, prev, top_cut):                  # sans Z réel (fil, laser, 2D en l'air) : rien à vérifier
            last = next((s for s in reversed(run.steps) if s[0] != 'area'), None)
            prev = (last[1], last[2], last[3]) if last is not None else prev
            prev_kind = 'rapid'
            done += len(run.steps)
            continue
        tool = _engine_tool(run.tool, res)
        r = max(tool.body_diameter() / 2, res / 2)
        reach = cut_radius_of(tool, r, res)
        probe = _Probe(tool, res)
        batches: dict = {w: [] for w in WINDOWS}
        ahead = 0                                        # pas déjà creusés avec les précédents
        for idx, s in enumerate(run.steps):
            done += 1
            if done % PROGRESS_EVERY == 0:                # `step` dit i + 1 : `done` mouvements faits
                progress.step(done - 1, total, 'Vérification des rapides : mouvement {0} sur {1}')
            if idx < ahead:
                continue
            if s[0] == 'area':
                M.area(s[1], s[2])
                continue
            if fast and s[0] != 'rapid' and prev is not None:    # moteur natif : les coupes qui se suivent, d'un coup
                got = _FN.cut_rows(run.steps, idx, PROGRESS_EVERY, prev, top_cut, res / 2)
                if got is not None:
                    ahead, rows = got
                    _stamp_rows(H, rows, tool, reach, x0, y0, res, top_cut)
                    prev, prev_kind = run.steps[ahead - 1][1:4], 'feed'
                    continue
            kind, x, y, z, cx, cy, line = s
            here = (x, y, z)
            if prev is not None and kind != 'rapid' and min(prev[2], z) < top_cut:
                m = Move(kind, x, y, z, cx, cy)
                pts = [prev] + (arc_points(prev, m, res / 2) if m.is_arc else [here])
                for a, b in zip(pts, pts[1:]):
                    if a[2] >= top_cut and b[2] >= top_cut:
                        continue
                    rc = reach(top_cut - min(a[2], b[2]))
                    span = max(abs(b[0] - a[0]), abs(b[1] - a[1])) + 2 * rc
                    if span > MAX_WINDOW * res:
                        _stamp_long(H, batches, a, b, tool, rc, x0, y0, res, top_cut)
                    else:
                        batch = batches[next(w for w in WINDOWS if span <= w * res)]
                        batch.append((a[0], a[1], a[2], b[0], b[1], b[2], rc))
                        if len(batch) >= BATCH:
                            _stamp_batch(H, batch, tool, r, x0, y0, res)
                            batch.clear()
            elif prev is not None and kind == 'rapid':
                _flush(H, batches, tool, r, x0, y0, res)
                got = _check_rapid(M, probe, prev, here, run.heights, top_cut, from_cut=prev_kind != 'rapid')
                if got is not None:
                    k, p, under, gap, need = got
                    out.append(Issue(k, name=run.name, line=line, index=0 if line else idx + 1,
                                     x=float(p[0]), y=float(p[1]), z=float(p[2]), under=under, gap=gap, need=need,
                                     tool=run.tool_name))
            prev, prev_kind = here, kind
        _flush(H, batches, tool, r, x0, y0, res)
    return out


def is_flat(run: Run, prev=None, top: float = 0.0) -> bool:
    """Suite sans Z réel, à sauter : aucun cycle, un seul Z pour tous ses points (et celui d'où elle part), et ce Z
    pas sous le haut du brut `top` (à `TOL` près) — électroérosion à fil relue à Z 0, laser, tracé 2D au-dessus de
    la pièce. Une suite plate plus basse (fraisage 2D à Z négatif, suite qui reprend au sortir d'un module resté
    bas) est vérifiée."""
    zs = [s[3] for s in run.steps if s[0] != 'area']
    if len(zs) != len(run.steps) or not zs:
        return False
    if prev is not None:
        zs.append(prev[2])
    return len(zs) > 1 and max(zs) - min(zs) < 1e-6 and min(zs) >= top - TOL


def _top_of(box, top: float) -> float:
    """Le haut du brut, le même que celui de la carte (`_Map`) : `top` (la surépaisseur comprise ; le z1 d'une
    boîte tuple, la face de la plaque, n'en dit rien), le plus haut de `top` et de celui d'un objet `top`."""
    if box is not None and hasattr(box, 'inside'):
        return max(float(top), float(getattr(box, 'top', top) or 0.0))
    return float(top)


# --- entrée 1 : les parcours de VectorDrive -----------------------------------------------------------------------
def material_of(doc, setup, toolpaths=()):
    """Le brut des parcours : celui du réglage FAO (`simulate.stock_of`), sinon la plaque du dessin (haut à Z 0),
    sinon None (matière partout à Z 0). Parcours tous enroulés sur la même pièce ronde : elle."""
    from .simulate import stock_of
    from .wrap import round_stock
    if toolpaths:
        ops = {o.id: o for o in getattr(setup, 'operations', None) or ()}
        got = round_stock([ops.get(tp.op_id) for tp in toolpaths if tp.moves], getattr(doc, 'plate', None))
        if got is not None:
            return got, max(0.0, got.top)
    try:
        stock = stock_of(doc, setup, toolpaths)
    except Exception:                                    # brut illisible : la plaque
        stock = None
    if stock is not None:
        return stock, max(0.0, float(getattr(stock, 'top', 0.0) or 0.0))
    pl = getattr(doc, 'plate', None)
    if pl is not None and getattr(pl, 'width', 0) > 0 and getattr(pl, 'height', 0) > 0:
        return (pl.x, pl.y, -(getattr(pl, 'thickness', 0.0) or 0.0), pl.x + pl.width, pl.y + pl.height, 0.0), 0.0
    return None, 0.0


class PlacedStock:
    """Un brut du dessin (`inside`, `top`) dans le repère du programme, dont le zéro est `origin`."""

    def __init__(self, stock, origin=None):
        self.stock, self.top = stock, max(0.0, float(getattr(stock, 'top', 0.0) or 0.0))
        self.origin = (float(origin[0]), float(origin[1])) if origin is not None else (0.0, 0.0)

    def inside(self, x, y):
        return self.stock.inside(x + self.origin[0], y + self.origin[1])


def placed_stock(doc, setup, toolpaths=(), origin=None) -> PlacedStock | None:
    """Le brut du réglage FAO (marges autour de la plaque, contour dessiné, brut d'une pièce 3D) dans le repère du
    programme écrit ; None : aucun, la matière est la plaque. Avant le 25/12 le programme relu n'était jugé que contre
    la plaque : un rapide dans le brut à côté d'elle passait sans un mot."""
    from .simulate import stock_of
    try:
        stock = stock_of(doc, setup, toolpaths)
    except Exception:                                    # noqa: BLE001 — brut illisible : la plaque (`material_of`)
        return None
    return None if stock is None else PlacedStock(stock, origin)


class TurnedStock:
    """Le brut d'une sortie orientée (`post.oriented`) : `stock` (brut du réglage, pièce ronde ou modelée, boîte de la
    plaque ; None : de la matière partout), en mm du dessin, vu à travers l'orientation `how` de la plaque `rect` (x0,
    y0, x1, y1). `origin` : le zéro du programme, dans la plaque orientée (None : les parcours orientés, encore en mm du
    dessin)."""

    def __init__(self, stock, top: float, how: str, rect, origin=None):
        from .post import ORIENTATIONS
        x0, y0, x1, y1 = (float(v) for v in rect)
        fn = ORIENTATIONS[how]
        b, u, v = (fn(p, q, x1 - x0, y1 - y0) for p, q in ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))
        self.turn = (u[0] - b[0], u[1] - b[1], v[0] - b[0], v[1] - b[1])     # une rotation, ou un miroir : son inverse
        self.corner = (x0, y0)                                               # est sa transposée
        ox, oy = (float(origin[0]), float(origin[1])) if origin is not None else (0.0, 0.0)
        self.shift = (ox - x0 - b[0], oy - y0 - b[1])
        self.stock, self.top = stock, float(top)

    def heights(self, x, y):
        import numpy as np
        p, q = np.asarray(x, dtype=float) + self.shift[0], np.asarray(y, dtype=float) + self.shift[1]
        a, b, c, d = self.turn
        x, y = a * p + b * q + self.corner[0], c * p + d * q + self.corner[1]
        if self.stock is None:
            return np.full(np.broadcast(x, y).shape, self.top)
        if hasattr(self.stock, 'heights'):
            return self.stock.heights(x, y)
        if hasattr(self.stock, 'inside'):
            inside = self.stock.inside(x, y)
        else:
            bx0, by0, bx1, by1 = self.stock[0], self.stock[1], self.stock[3], self.stock[4]
            inside = (x >= bx0 - 1e-9) & (x <= bx1 + 1e-9) & (y >= by0 - 1e-9) & (y <= by1 + 1e-9)
        return np.where(inside, self.top, NO_MATTER)

    def inside(self, x, y):
        return self.heights(x, y) > NO_MATTER / 2


def no_z(tp, op=None, tool=None) -> bool:
    """Parcours sans Z réel à vérifier : électroérosion à fil, laser (opération ou outil)."""
    from .wire_edm import is_wire
    return is_wire(tp) or getattr(op, 'kind', '') in NO_Z_OPS or getattr(tool, 'kind', '') in NO_Z_TOOLS


def known_no_z(setup=None, toolpaths=()) -> bool:
    """Sortie dont on sait déjà qu'elle n'a pas de Z (un programme sans Z y est attendu, sans avis) : une opération
    active ou son outil fil ou laser, un parcours sans Z réel (`no_z` : cycle fil…), un post-processeur
    d'électroérosion à fil (`wire_edm`) ou d'une machine laser (`cam.machines.kind_of`)."""
    tools = {t.id: t for t in getattr(setup, 'tools', None) or ()}
    ops = {o.id: o for o in getattr(setup, 'operations', None) or () if getattr(o, 'enabled', True)}
    if any(o.kind in NO_Z_OPS or getattr(tools.get(o.tool_id), 'kind', '') in NO_Z_TOOLS for o in ops.values()):
        return True
    if any(no_z(tp, ops.get(tp.op_id), tools.get(tp.tool_id)) for tp in toolpaths or ()):
        return True
    key = str(getattr(setup, 'post', '') or '')
    if not key:
        return False
    try:
        from . import machines, post
        if machines.kind_of(key) == 'laser':
            return True
        return bool(getattr(post._resolve(key, getattr(setup, 'machine', None))[0], 'wire_edm', False))
    except Exception:                                    # post absent ou illisible : nature inconnue
        return False


def check_toolpaths(toolpaths, setup, doc=None, *, settings=None, heights=None, heights_by_op=None,
                    top: float | None = None, max_cells: int = MAX_CELLS, stock=None) -> list:
    """Les cas des rapides des parcours de VectorDrive (dans l'ordre), chacun avec le Z de sécurité de son opération
    (`heights` : les mêmes pour tous ; `heights_by_op` : {opération : Heights} lus d'avance — un calcul dans un autre
    fil ne lit pas les réglages). `stock` : le brut de parcours tournés (`TurnedStock`) ; sans lui ni `doc` : matière
    partout au haut du brut `top`. Fil, laser, parcours sans Z réel : sautés."""
    ops = {o.id: o for o in getattr(setup, 'operations', [])}
    st = None
    runs = []
    for tp in toolpaths:
        if not tp.moves:
            continue
        tool = setup.tool(tp.tool_id) if setup is not None else None
        op = ops.get(tp.op_id)
        if no_z(tp, op, tool):
            continue
        h = heights or (heights_by_op or {}).get(tp.op_id)
        if h is None:
            st = _settings(settings) if st is None else st
            h = safe_heights(op, st)
        runs.append(Run(tp.name or 'parcours', tool, tool.name if tool is not None else '', h,
                        [(m.kind, m.x, m.y, m.z, m.cx, m.cy, 0) for m in tp.moves]))
    if not runs:
        return []
    if stock is not None:
        box, top = stock, stock.top
    else:
        box, top = material_of(doc, setup, toolpaths) if doc is not None else (None, float(top or 0.0))
    return check_runs(runs, box, top, max_cells)


def check_output(toolpaths=(), setup=None, doc=None, files=(), *, box=None, top=None, settings=None, heights=None,
                 heights_by_op=None, rules=None, tools=None, max_cells: int = MAX_CELLS, stock=None) -> list:
    """Les cas d'une sortie, sans jamais lever d'exception (Annuler excepté ; programme illisible : un cas
    « relecture », les parcours vérifiés à sa place ; parcours en défaut : un cas « erreur », rien de vérifié, ou
    « parcours », un avis, si le programme écrit, relu, n'avait rien à vérifier — pas s'il a été écarté faute de Z
    (« sans_z ») ou si un module appelé manque (« module ») : rien n'y a été vérifié) : les
    rapides du programme écrit `files` [(nom, texte)] relu s'il en a de vérifiables (ce qui va à la machine), sinon
    ceux des parcours — un même rapide n'est compté qu'une fois. `box`, `top` : brut dans le repère du programme
    (`top` None : celui des parcours) ; `heights` : Z de sécurité du programme (sinon ceux des opérations) ;
    `heights_by_op` : ceux des parcours ; `rules` : correspondances des chemins (`cam.ncpaths`) ; `tools` : l'outil des
    programmes qui n'en nomment aucun (`file_tools`) ; `stock` : le brut de parcours tournés (`check_toolpaths`)."""
    from ..core.progress import Cancelled
    from .postcheck import is_program
    out, checked, read = [], False, False
    progs = [(n, t) for n, t in (files or ()) if is_program(n)]
    if progs:
        try:
            if top is None:
                top = material_of(doc, setup, list(toolpaths or ()))[1] if doc is not None else 0.0
            runs, issues, b, t = _program_runs(progs, setup, box=box, top=top, heights=heights, settings=settings,
                                               rules=rules, toolpaths=toolpaths, tools=tools)
            out += issues
            live = [r for r in runs if r.steps]
            if live and not all(is_flat(r, None, _top_of(b, t)) for r in live):
                out += check_runs(runs, b, t, max_cells)
                checked = True                           # en défaut : les parcours à sa place
            # relu, rien à vérifier (plat au-dessus du brut, sortie fil ou laser) ; pas un programme écarté faute de Z
            # (`sans_z` : fraisage ou inconnu) ni un module appelé introuvable (`module`) : ceux-là, rien de vérifié
            read = not checked and not any(i.kind in ('sans_z', 'module') for i in issues)
        except Cancelled:
            raise
        except Exception as ex:                          # noqa: BLE001 — lecteur en défaut : dit, rien de bloqué
            out.append(Issue('relecture', detail=f'Programme écrit : relecture des rapides impossible ({ex}) ; '
                                                 'les rapides des parcours sont vérifiés à sa place.'))
    if not checked and toolpaths:
        try:
            out += check_toolpaths(list(toolpaths), setup, doc, settings=settings, heights_by_op=heights_by_op,
                                   top=top, max_cells=max_cells, stock=stock)
        except Cancelled:
            raise
        except Exception as ex:                          # noqa: BLE001 — rien de vérifié : bloque si F10 « bloquer »
            if read:                                     # le programme écrit, relu, n'a rien à vérifier : un avis
                out.append(Issue('parcours', detail=f'Parcours : vérification des rapides impossible ({ex}) ; le '
                                                     'programme écrit, relu, n’a pas de rapide à vérifier.'))
            else:
                out.append(Issue('erreur', detail=f'Parcours : vérification des rapides impossible ({ex}).'))
    return out


# --- entrée 2 : le programme écrit, relu --------------------------------------------------------------------------
def is_simpl(name: str, text: str) -> bool:
    head = text[:200000]
    return str(name).lower().endswith('.simpl') or '$$$ SEQUENCE' in head or \
        bool(re.search(r'^\s*endprogram\b', head, re.M))


def _setup_tool(setup, ref: str = '', name: str = '', number: int = 0):
    """L'outil du réglage FAO de même référence, de même nom ou de même numéro, sinon None."""
    tools = list(getattr(setup, 'tools', None) or [])
    ref, low = (ref or '').strip().lower(), (name or '').strip().lower()
    for t in tools:
        if ref and str(getattr(t, 'ref', '') or '').strip().lower() == ref:
            return t
    for t in tools:
        if low and t.name.strip().lower() == low:
            return t
    for t in tools:
        if number and t.number == number:
            return t
    return None


def _plain(text: str, ascii_first: bool) -> str:
    """`text` comme les posts l'écrivent dans un nom d'outil : lettres, chiffres et « _ », les accents ôtés ou non."""
    if ascii_first:
        import unicodedata
        text = ''.join(c for c in unicodedata.normalize('NFKD', text) if ord(c) < 127)
    return re.sub('[^A-Za-z0-9]+', '_', text).strip('_').lower()


def _shape(tool) -> tuple:
    return tool.kind, tool.diameter, tool.tip, tool.angle, repr(getattr(tool, 'profile', None))


def _written_tool(setup, name: str):
    """L'outil du réglage FAO dont le programme porte le nom écrit par les posts (numéro et nom, « 1_Fraise_a_graver »
    ou « T1_Fraise_a_graver », suivi de « _2 » pour un second du même nom) ; None : aucun, ou plusieurs de formes
    différentes. Sans référence, l'outil n'était pas reconnu (26/12) : la carte le prenait pour un fil de 0,2 mm, un
    surfaçage n'y enlevait presque rien, et tout ce qui le suivait était bloqué à tort."""
    want = re.sub('_+', '_', name).strip('_').lower()
    if not want:
        return None
    names = [(t, {_plain(f'{pre}{t.number} {t.name}', first) for pre in ('', 'T') for first in (True, False)})
             for t in getattr(setup, 'tools', None) or ()]
    for w in (want, re.sub(r'_\d+$', '', want)):
        found = [t for t, mine in names if w in mine]
        if found:
            return found[0] if len({_shape(t) for t in found}) == 1 else None
    return None


def file_tools(files, groups, setup) -> dict:
    """{nom de fichier : outil} des programmes `files` [(nom, texte)] dont tous les parcours ont le même outil ;
    `groups` : [(suffixe, parcours)] (`post.program_groups`). Pour les machines sans changeur, dont le programme ne dit
    pas l'outil (26/12 : il y était pris pour un fil de 0,2 mm)."""
    out = {}
    for name, _text in files or ():
        stem = pathlib.Path(str(name)).stem
        best, mine = -1, None
        for suffix, part in groups:                      # (la fiche peut ajouter son propre bout : « _1 », « b »)
            if len(suffix) > best and (not suffix or re.search(rf'_{re.escape(suffix)}_?\w{{0,3}}$', stem, re.I)):
                best, mine = len(suffix), part
        used = {tp.tool_id for tp in mine or () if tp.moves}
        tool = setup.tool(used.pop()) if len(used) == 1 else None
        if tool is not None:
            out[name] = tool
    return out


def check_program(files, setup=None, *, path=None, box=None, top: float = 0.0, heights=None, settings=None,
                  rules=None, max_cells: int = MAX_CELLS) -> list:
    """Les cas des rapides du programme écrit `files` [(nom, texte)], relu (ISO, Heidenhain, SimPL) ; `path` : le
    fichier sur le disque du premier (programmes appelés cherchés à côté) ; `box` : brut dans le repère du programme
    (x0, y0, z0, x1, y1, z1), sinon celui de l'en-tête SimPL, sinon matière partout à `top` ; `heights` : Z de
    sécurité (sinon `safe_heights` des opérations du réglage) ; `rules` : correspondances des chemins
    (`cam.ncpaths`). Électroérosion à fil (.uNN, ou ISO sans mot Z), laser, suites sans Z réel : sautés."""
    runs, issues, box, top = _program_runs(files, setup, path=path, box=box, top=top, heights=heights,
                                           settings=settings, rules=rules)
    return issues + check_runs(runs, box, top, max_cells)


def _program_runs(files, setup=None, *, path=None, box=None, top: float = 0.0, heights=None, settings=None,
                  rules=None, toolpaths=(), tools=None) -> tuple:
    """(suites, cas propres de la lecture, brut, haut du brut) du programme écrit `files` (voir `check_program`) ;
    programme écarté faute de Z : un avis « sans_z », sauf pour une sortie sans Z connue (`known_no_z` du réglage
    et des parcours `toolpaths`)."""
    if heights is None:
        ops = [o for o in getattr(setup, 'operations', []) if getattr(o, 'enabled', True)] if setup else None
        heights = safe_heights(None, settings, ops=ops or None)
    runs, issues, stock, known = [], [], None, None
    for k, (name, text) in enumerate(files):
        if re.fullmatch(r'\.u\d\d', pathlib.Path(str(name)).suffix.lower()):
            continue                                     # électroérosion à fil : sans Z réel
        if is_simpl(name, text):
            rd = _SimplReader(setup, heights, rules)     # un lecteur par programme : ses décalages partent de 0
            rd.read(text, pathlib.Path(name).name, path if k == 0 else None)
            runs += rd.runs
            issues += rd.issues
            stock = stock or rd.stock
        else:
            known = known_no_z(setup, toolpaths) if known is None else known     # une fois (post : peut-être lu)
            got = _nc_runs(text, name, setup, heights, cycles=not known,        # fil, laser : un cycle seul, pas un Z
                           tool=(tools or {}).get(name))
            if got is not None:
                runs += got
            elif not known:                              # aucun Z, fraisage ou nature inconnue : écarté, mais dit
                issues.append(Issue('sans_z', name=str(name), detail=f'Programme {name} sans Z (fil, laser ?) : ses '
                                                                     'rapides ne sont pas vérifiés.'))
    if box is None and stock is not None:
        box = stock if _covers(stock, runs) else None
        # l'en-tête donne la plaque : le brut réglé plus haut qu'elle reste (26/12 : sortie tournée, rapides muets)
        top = max(stock[5], top) if box is not None and top > 0 else stock[5] if box is not None else top
    return runs, issues, box, top


_COMMENT = re.compile(r'\([^)\n]*\)|;[^\n]*')
#: un Z donné : Z ou IZ (incrémental, Heidenhain), suivi d'un nombre, ou d'un signe ou de « = » puis d'un nombre ou
#: d'un paramètre Q ou R (« L Z+Q1 », « Z=R1 ») — pas l'axe seul de « TOOL CALL 1 Z S3000 »
_Z_WORD = re.compile(r'(?<![A-Za-z_])I?Z[ \t]*(?:(?:=[ \t]*[-+]?|[-+])[ \t]*(?:\.?\d|[QR]\d)|\.?\d)', re.I)
#: cycles dont les profondeurs sont des paramètres : ISO G81 à G89 ; Heidenhain CYCL DEF 200 à 205 (Q201, Q203…),
#: les seuls que `ncread.read_heidenhain` trace
_DEPTH_CYCLE = re.compile(r'\bCYCL[ \t]+DEF[ \t]+20[0-5](?![\d.])|(?<![A-Za-z_\d])G8[1-9](?!\d)', re.I)


#: déplacement en cotes de la machine
_G53 = re.compile(r'(?<![A-Za-z_\d])G0*53(?![\d.])', re.I)


def has_z(text: str, cycles: bool = True) -> bool:
    """Le programme ISO ou Heidenhain `text` donne-t-il un Z (hors commentaires entre parenthèses ou après « ; ») :
    un mot Z ou IZ (nombre, ou paramètre Q / R après un signe ou « = »), ou, avec `cycles`, un cycle de profondeur
    (G81 à G89, CYCL DEF 200 à 205) ? Sans Z, le fil (électroérosion écrite en .nc, sans extension .uNN) ou le
    laser : écarté ; un avis (cas « sans_z ») seulement si la sortie n'est pas connue sans Z (`known_no_z`). Sortie
    connue sans Z : `cycles` faux, un cycle seul (recherche de bord d'un fil : G80 à G82…) ne fait pas un Z."""
    bare = _COMMENT.sub('', text)
    return bool(_Z_WORD.search(bare) or (cycles and _DEPTH_CYCLE.search(bare)))


def check_file(path, setup=None, **kw) -> list:
    """`check_program` d'un fichier lu sur le disque (lecture seule)."""
    p = pathlib.Path(path)
    return check_program([(p.name, p.read_text(encoding='utf-8', errors='replace'))], setup, path=str(p), **kw)


def _covers(stock, runs) -> bool:
    """Le brut de l'en-tête contient-il les mouvements de coupe ? (un en-tête d'office, ±250 × ±200, ne vaut rien)"""
    xs = [s[1] for r in runs for s in r.steps if s[0] not in ('area', 'rapid')]
    ys = [s[2] for r in runs for s in r.steps if s[0] not in ('area', 'rapid')]
    if not xs:
        return False
    return min(xs) >= stock[0] - 1.0 and max(xs) <= stock[3] + 1.0 and min(ys) >= stock[1] - 1.0 and \
        max(ys) <= stock[4] + 1.0


def _nc_runs(text: str, name: str, setup, heights: Heights, cycles: bool = True, tool=None) -> list | None:
    """Suites d'un programme ISO ou Heidenhain (lignes : `tp.lines`), lu par `ncread.read_iso` / `read_heidenhain`,
    ou par le lecteur du plugin que `ncread.dialect` désigne, appelé directement (`fn(texte, nom)`) — jamais
    `ncread.read`, qui charge Mes outils, les bibliothèques et les alias à chaque appel. Outil laser, ISO ou
    Heidenhain sans Z (`has_z` : fil écrit en .nc, relu à Z 0, qui paraîtrait dans une surépaisseur) : None (dit
    par l'appelant, cas « sans_z ») ; `cycles` : voir `has_z` ; `tool` : l'outil d'un programme qui n'en nomme aucun."""
    alone = tool
    tp = _read_nc(text, name, cycles)
    if tp is None:
        return None
    lines = list(getattr(tp, 'lines', None) or [])
    cuts = sorted(getattr(tp, 'tool_changes', None) or [])
    infos = getattr(tp, 'tool_infos', None) or {}
    bounds = [0] + [i for i, _l in cuts if i > 0] + [len(tp.moves)]
    labels = [''] + [lab for i, lab in cuts if i > 0]
    if cuts and cuts[0][0] == 0:
        labels[0] = cuts[0][1]
    runs = []
    above = _Above(text, tp.moves) if getattr(tp, 'iso', False) and tp.moves else None
    for k in range(len(bounds) - 1):
        a, b = bounds[k], bounds[k + 1]
        if a >= b:
            continue
        info = infos.get(labels[k], {}) if labels[k] else {}
        tool = _setup_tool(setup, name=str(info.get('name', '')), number=int(info.get('number', 0) or 0))
        if tool is None and not labels[k]:
            tool = alone
        if getattr(tool, 'kind', '') in NO_Z_TOOLS:
            continue                                     # laser : sans Z réel
        tname = tool.name if tool is not None else labels[k]
        steps = [(m.kind, m.x, m.y, m.z, m.cx, m.cy, lines[i] if i < len(lines) else 0)
                 for i, m in enumerate(tp.moves[a:b], start=a)]
        if above is not None:
            steps = above.steps(steps)
        runs.append(Run(name, tool, tname, heights, steps))
    return runs


class _Above:
    """Un programme ISO dont la cote Z n'est pas encore connue : l'outil y est en haut, il n'est pas à Z 0. Au début
    (un en-tête « X0 Y0 » sans Z), et après une cote de la machine (« G53 Z0 ») jusqu'au Z suivant : lu à Z 0 (avant le
    25/12), un en-tête était un rapide dans la matière, et une approche « G43 Z5 » dans un brut de 7 mm une remontée."""

    def __init__(self, text: str, moves):
        self.high = max(m.z for m in moves) + 100.0
        self.rows = _COMMENT.sub('', text).splitlines()
        self.machine = {i for i, row in enumerate(self.rows, 1) if '53' in row and _G53.search(row)}
        self.unknown = True

    def _gives_z(self, line: int) -> bool:
        return not 0 < line <= len(self.rows) or _Z_WORD.search(self.rows[line - 1]) is not None

    def steps(self, steps: list) -> list:
        out = []
        for i, s in enumerate(steps):
            kind, x, y, line = s[0], s[1], s[2], s[6]
            if line in self.machine:                     # XY et Z de la machine : pas des points de la pièce
                self.unknown = self.unknown or self._gives_z(line)
                continue
            if self.unknown and kind == 'rapid' and not self._gives_z(line):
                s = (kind, x, y, self.high, 0.0, 0.0, line)
            else:                                        # (première cote en X Y Z d'un coup : pas jugée, comme avant)
                self.unknown = False
                if not self.machine:                     # plus rien à changer dans ce programme
                    return out + steps[i:]
            out.append(s)
        return out


def _read_nc(text: str, name: str, cycles: bool = True):
    """Le parcours d'un programme non SimPL : lecteur du plugin désigné par `ncread.dialect`, sinon Heidenhain ou
    ISO (sans rien de plus que la lecture) ; None : ISO ou Heidenhain sans Z, écarté d'office (`has_z`, `cycles`
    faux : un cycle seul ne compte pas)."""
    from . import ncread
    from ..plugins import REGISTRY
    d = ncread.dialect(text, name)
    if d != 'heidenhain':
        for label, _exts, fn, _sniff in REGISTRY.nc_readers:
            if label == d:
                return fn(text, name)
    if not has_z(text, cycles):
        return None
    if d == 'heidenhain':
        return ncread.read_heidenhain(text, name)
    tp = ncread.read_iso(text, name)
    tp.iso = True                                        # (`_Above`)
    return tp


# --- lecture SimPL avec les lignes, les appels et les décalages ----------------------------------------------------
_KV = re.compile(r'\b(dX|dY|X|Y|Z)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+))')
_PARAM = re.compile(r'(\w+)\s*=\s*("[^"]*"|[-+]?(?:\d+\.?\d*|\.\d+)|\w+)')
_USERMODULE = re.compile(r'^\s*usermodule\s+([A-Za-z_]\w*)\s*=\s*"([^"]+)"', re.M)
_DESC = re.compile(r'ToolDescription\s*:\s*(.*?)@')
_PAIR = re.compile(r'"([^"]+)"\s*:\s*("[^"]*"|[-+]?(?:\d+\.?\d*|\.\d+))')
_WP = re.compile(r'WorkpieceGeometry\s*:\s*"MinEdge"\s*:\s*\{(.*?)\}\s*,\s*"MaxEdge"\s*:\s*\{(.*?)\}')
_AX = re.compile(r'"([XYZ])"\s*:\s*([-+]?\d+\.?\d*)')
_TOOL = re.compile(r'Tool\s+(name|type)\s*=\s*"([^"]*)"(?:[^#\n]*#\s*(\S[^\n]*))?')
_PROGRAM = re.compile(r'(?:export\s+)?program\s+(\w+)\s*$')
_RADIUS = re.compile(r'\bradius\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+))')


def _arc_center(a, b, r: float, cw: bool) -> tuple:
    """Centre d'un arc a → b de rayon `r` (« Arc CW X= Y= radius= ») : le plus court (r > 0) ou le plus long (r < 0)
    des deux arcs ; corde plus longue que le diamètre : son milieu."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = math.hypot(dx, dy)
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    if d < 1e-12:
        return mx, my
    h = math.sqrt(max(r * r - d * d / 4, 0.0))
    side = 1.0 if cw else -1.0                           # le plus court : centre à droite de la corde en sens horaire
    if r < 0:
        side = -side
    return mx + side * h * dy / d, my - side * h * dx / d
#: cycles de la machine tracés (matière enlevée, à peu près) ; les autres sont dits non vérifiés
CYCLES = ('RectangleFace', 'RectFromMid', 'RectangleCavity', 'CircleCavity', 'CircleFace', 'CircleFromMid',
          'DrillMilling', 'Drill', 'Thread')
#: lignes à parenthèses qui ne sont pas des cycles
NOT_CYCLES = ('SetFeedTechnology', 'if', 'while', 'for', 'Dialog', 'result')


def _key(path) -> str:
    import os
    return os.path.normcase(os.path.normpath(str(path)))


@dataclass
class _Facing:
    poly: object
    floor: float


def _structure(lines: list) -> tuple[dict, dict]:
    """({programme : (première, dernière ligne du corps)}, {séquence : (…)}), indices de `lines` (0 = la première)."""
    programs, seqs = {}, {}
    cur, start, seq = None, 0, None
    for i, raw in enumerate(lines):
        s = raw.strip()
        if s.startswith('$$$'):
            if seq is not None:
                seqs[seq] = (seqs[seq][0], i)
            seq = s[3:].strip()
            seqs[seq] = (i + 1, len(lines))
            continue
        if seq is not None:
            continue
        m = _PROGRAM.match(s)
        if m:
            cur, start = m.group(1), i + 1
        elif s.startswith('endprogram') and cur is not None:
            programs[cur] = (start, i)
            cur = None
    return programs, seqs


def _tool_of_desc(d: dict, k: float) -> CamTool | None:
    """Outil d'un en-tête « ToolDescription » qui donne ses cotes (NeoDrive), sinon None."""
    dia = _num(d.get('Diameter'), 0.0) * k
    if dia <= 0:
        return None
    angle, tipd = _num(d.get('TipAngle'), 0.0), _num(d.get('TipDiameter'), dia / k) * k
    corner = _num(d.get('CornerRadius'), 0.0) * k
    if 0 < angle < 180:
        return CamTool(name=str(d.get('Name', '')), kind='conique', diameter=dia, tip=min(tipd, dia), angle=angle)
    if corner >= dia / 2 - 1e-6:
        return CamTool(name=str(d.get('Name', '')), kind='boule', diameter=dia)
    return CamTool(name=str(d.get('Name', '')), kind='fraise', diameter=dia)


class _SimplReader:
    """Lecture d'un programme SimPL pour la vérification : ses suites de mouvements (`runs`, position réelle =
    position écrite + décalages ShiftWcsInc), ses cas propres (`issues` : décalages, programmes introuvables), son
    brut (`stock`, en-tête du premier fichier). Les décalages (`shift`) se cumulent dans tout le programme, programmes
    appelés compris, et restent au retour d'un programme appelé ; un lecteur ne lit qu'un programme (le suivant, un
    lecteur neuf : la machine rend son origine à la fin du programme)."""

    def __init__(self, setup, heights: Heights, rules=None):
        self.setup, self.heights, self.rules = setup, heights, rules
        self.runs: list = []
        self.issues: list = []
        self.stock = None
        self.shift = [0.0, 0.0, 0.0]
        self.cmd = [None, None, None]                   # cotes écrites (modales), sans les décalages
        self.pos = None                                 # position réelle de l'outil
        self.tool, self.tool_name = None, ''
        self.run = None
        self.relative = False
        self.safe_wp = 0.0                              # SafeZHeightForWorkpiece
        self.wp_top = 0.0                               # haut du brut de l'en-tête (Z écrit)
        self.faced: list = []
        self.stack: tuple = ()                          # fichiers en cours de lecture (appels imbriqués)
        self.read_lines = 0                             # lignes lues (avancement)
        self.cut_shift = None                           # décalage en Z du premier usinage du programme appelé lu

    # la position et les pas
    def _here(self, ctx) -> Run:
        """La suite du fichier lu (une neuve en entrant dans un autre fichier : elle suit la position s'il y en a)."""
        if self.run is None or self.run.name != ctx['name']:
            self.run = Run(ctx['name'], self.tool, self.tool_name, self.heights, [], continuous=self.pos is not None)
            self.runs.append(self.run)
        return self.run

    def _step(self, ctx, kind, x, y, z, cx=0.0, cy=0.0, line=0) -> None:
        self._here(ctx).steps.append((kind, x, y, z, cx, cy, line))
        self.pos = (x, y, z)
        if kind != 'rapid' and self.cut_shift is None:
            self.cut_shift = self.shift[2]

    def _area(self, ctx, poly, z: float, line: int) -> None:
        self._here(ctx).steps.append(('area', poly, z, line))

    def _target(self, v: dict):
        for i, a in enumerate('XYZ'):
            if a in v:
                self.cmd[i] = (self.cmd[i] or 0.0) + v[a] if self.relative else v[a]
        if None in self.cmd:
            return None
        return tuple(self.cmd[i] + self.shift[i] for i in range(3))

    # la lecture
    def read(self, text: str, name: str, path=None) -> None:
        self._file(text, name, path)

    def _file(self, text: str, name: str, path) -> None:
        lines = text.splitlines()
        k = 25.4 if re.search(r'MeasuringSystem\s*=\s*"Imperial"', text[:5000]) else 1.0
        programs, seqs = _structure(lines)
        desc = {}
        for m in _DESC.finditer(text[:200000]):
            d = {a: b.strip('"') for a, b in _PAIR.findall(m.group(1))}
            if d.get('Name'):
                desc[d['Name']] = d
        wp = _WP.search(text[:200000])
        top = None
        if wp:
            lo, hi = dict(_AX.findall(wp.group(1))), dict(_AX.findall(wp.group(2)))
            try:
                box = tuple(float(dd[a]) * k for dd in (lo, hi) for a in 'XYZ')
                top = box[5]
                if self.stock is None and not self.stack:
                    self.stock = box
            except KeyError:
                pass
        ctx = {'lines': lines, 'programs': programs, 'seqs': seqs, 'modules': dict(_USERMODULE.findall(text)),
               'desc': desc, 'k': k, 'name': name, 'path': path}
        saved = (self.wp_top, self.relative)
        self.wp_top = top if top is not None else self.wp_top
        self.stack = self.stack + (_key(path or name),)
        try:
            if 'Main' in programs:
                self._block(ctx, *programs['Main'], depth=0)
            elif programs:
                self._block(ctx, *next(iter(programs.values())), depth=0)
            else:
                for first, last in seqs.values():
                    self._block(ctx, first, last, depth=0)
        finally:
            self.stack = self.stack[:-1]
            self.wp_top, self.relative = saved

    def _block(self, ctx, first: int, last: int, depth: int) -> None:
        if depth > 32:
            return
        from ..core import progress
        lines, k = ctx['lines'], ctx['k']
        i = first
        while i < last:
            raw = lines[i]
            i += 1
            self.read_lines += 1
            if self.read_lines % PROGRESS_EVERY == 0:
                progress.check()                         # Annuler pendant la lecture d'un long programme
            code = raw.split('#', 1)[0].strip()
            if not code:
                continue
            word = code.split(None, 1)[0]
            if code == word:
                if word in ctx['programs']:
                    self._block(ctx, *ctx['programs'][word], depth=depth + 1)
                    continue
                if word in ctx['seqs']:
                    self._block(ctx, *ctx['seqs'][word], depth=depth + 1)
                    continue
                if word in ctx['modules']:
                    self._call(ctx, word, i)
                    continue
                if word in ('Absolute', 'Relative'):
                    self.relative = word == 'Relative'
                    continue
            if word == 'Tool':
                self._tool(ctx, raw)
                continue
            if word.startswith('SafeZHeightForWorkpiece'):
                m = re.search(r'=\s*([-+]?\d+\.?\d*)', code)
                self.safe_wp = float(m.group(1)) * k if m else self.safe_wp
                continue
            if word == 'ShiftWcsInc':
                for a, v in _KV.findall(code):
                    if a in 'XYZ':
                        self.shift['XYZ'.index(a)] += float(v) * k
                continue
            if word.split('(', 1)[0] in WCS_WORDS:
                self.issues.append(Issue('repere', name=ctx['name'], line=i,
                                         detail=f'Changement de repère non suivi ({ctx["name"]} l. {i}) : « {code} » — '
                                                'la vérification garde le décalage d’avant : les rapides qui suivent '
                                                'peuvent être mal placés.'))
                continue
            if word in ('Rapid', 'SafeRapid', 'PrePositioning', 'Line', 'Arc'):
                self._move(ctx, word, code, i)
                continue
            name = word.split('(', 1)[0]
            if name in CYCLES or ('(' in code and name not in NOT_CYCLES):
                line = i                                 # cycle : ses paramètres jusqu'à la parenthèse fermante
                while code.count('(') > code.count(')') and i < last:
                    code += ' ' + lines[i].split('#', 1)[0].strip()
                    i += 1
                self._cycle(ctx, name, code, line)

    def _tool(self, ctx, raw: str) -> None:
        m = _TOOL.search(raw)
        if not m:
            return
        kind, value, note = m.groups()
        note = (note or '').strip()
        ref = value if kind == 'type' else ''
        d = next((dd for dd in ctx['desc'].values()
                  if ref and (dd.get('ArticleNr') or '').strip().lower() == ref.strip().lower()), None)
        if d is None:
            d = ctx['desc'].get(value if kind == 'name' else note, {})
        name = (d.get('Name') or note or value).strip()
        tool = _setup_tool(self.setup, ref=ref or str(d.get('ArticleNr', '')), name=name) \
            or _tool_of_desc(d, ctx['k']) or _written_tool(self.setup, name)
        self.tool, self.tool_name = tool, (tool.name if tool is not None and tool.name else name)
        self.run = Run(ctx['name'], self.tool, self.tool_name, self.heights, [], continuous=False)
        self.runs.append(self.run)
        self.pos = None                                  # changement d'outil : l'outil est remonté, ailleurs

    def _move(self, ctx, word: str, code: str, line: int) -> None:
        k = ctx['k']
        v = {a: float(b) * k for a, b in _KV.findall(code)}
        start = self.pos
        t = self._target(v)
        if t is None:
            return
        if word == 'Line':                               # premier mouvement après un changement d'outil : la
            self._step(ctx, 'feed', *t, line=line)       # position est gardée comme un pas (départ du rapide d'après)
            return
        if word == 'Arc':
            if start is not None:
                cw = ' CW' in f' {code}' and ' CCW' not in f' {code}'
                cx, cy = start[0] + v.get('dX', 0.0), start[1] + v.get('dY', 0.0)
                rm = _RADIUS.search(code)
                if rm and 'dX' not in v and 'dY' not in v:
                    cx, cy = _arc_center(start, t, float(rm.group(1)) * k, cw)
                self._step(ctx, 'arc_cw' if cw else 'arc_ccw', *t, cx=cx, cy=cy, line=line)
            else:
                self._step(ctx, 'feed', *t, line=line)   # départ inconnu : la position seule, comme pour Line
            return
        level = t[2]
        if word == 'SafeRapid':
            level = max(level, self.shift[2] + self.wp_top + self.safe_wp)
        if start is None:                                # après un changement d'outil : l'outil arrive d'en haut
            start = (t[0], t[1], max(level, self.shift[2] + self.wp_top + 100.0))
            self._step(ctx, 'rapid', *start, line=line)
        if word == 'Rapid':                              # en ligne droite
            self._step(ctx, 'rapid', *t, line=line)
            return
        # SafeRapid, PrePositioning : monte, traverse, descend
        level = max(level, start[2])
        if level > start[2] + 1e-9:
            self._step(ctx, 'rapid', start[0], start[1], level, line=line)
        if abs(t[0] - start[0]) > 1e-9 or abs(t[1] - start[1]) > 1e-9:
            self._step(ctx, 'rapid', t[0], t[1], level, line=line)
        if t[2] < level - 1e-9:
            self._step(ctx, 'rapid', *t, line=line)

    def _cycle(self, ctx, name: str, code: str, line: int) -> None:
        """Matière enlevée par un cycle de la machine, centré sur la position de l'outil (à peu près)."""
        from shapely.geometry import Point, box
        k = ctx['k']
        p = {a: b.strip('"') for a, b in _PARAM.findall(code)}
        flags = set(re.findall(r'\b(Outside|Inside|Over)\b', code))
        if self.pos is not None and self.cut_shift is None:
            self.cut_shift = self.shift[2]               # tout cycle usine, tracé ou non (texte gravé…)
        if self.pos is not None:
            self._drop(ctx, p, line)
        if name not in CYCLES or self.pos is None:
            return                                       # cycle sans matière enlevée connue (texte gravé…)
        x, y = self.pos[0], self.pos[1]
        depth = abs(_num(p.get('depth'), 0.0)) * k
        floor = self.shift[2] + self.wp_top - depth
        r = (self.tool.diameter / 2) if self.tool is not None else 0.0
        poly = None
        if name in ('RectangleFace', 'RectangleCavity', 'RectFromMid'):
            w, h = _num(p.get('widthX')) * k, _num(p.get('widthY')) * k
            if w <= 0 or h <= 0:
                return
            cr = min(_num(p.get('cornerRadius')) * k, w / 2, h / 2)
            rect = box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)
            if cr > 0:
                rect = rect.buffer(-cr).buffer(cr)
            if name == 'RectFromMid':                    # contour : la bande balayée par l'outil
                off = r if 'Outside' in flags else -r if 'Inside' in flags else 0.0
                ring = rect.buffer(off) if off else rect
                if ring.is_empty:
                    return
                poly = ring.exterior.buffer(max(r, 0.01))
            else:
                poly = rect
                if name == 'RectangleFace':
                    self.faced.append(_Facing(rect, floor))
        elif name in ('CircleCavity', 'CircleFace', 'CircleFromMid', 'DrillMilling'):
            d = _num(p.get('diameter')) * k
            if d <= 0:
                return
            poly = Point(x, y).buffer(d / 2 + (r if name == 'CircleFromMid' and 'Outside' in flags else 0.0))
        elif name == 'Thread':
            m = re.search(r'M(\d+(?:\.\d+)?)', p.get('threadName', ''))
            poly = Point(x, y).buffer((float(m.group(1)) if m else 2 * r) / 2)
        elif name == 'Drill':
            poly = Point(x, y).buffer(max(r, 0.05))
        if poly is None or poly.is_empty:
            return
        self._area(ctx, poly, floor, line)
        srz = p.get('strokeRapidZ')
        if srz is not None:                              # fin du cycle : l'outil au plan de dégagement du cycle
            self.pos = (x, y, self.shift[2] + self.wp_top + _num(srz) * k)

    def _drop(self, ctx, p: dict, line: int) -> None:
        """La course rapide d'un cycle (`strokeRapidZ`) : une descente rapide de la cote où il trouve l'outil, puis le
        retour à cette cote (25/12 : un cycle qui descendait dans un brut plus haut que la plaque passait sans un mot).
        Une course de coupe plus courte que `GRAZE` est celle du réglage de la machine : elle n'est pas une alerte. Un
        en-tête dont le brut ne finit pas à Z 0 : pas jugé, le cycle compte alors depuis ce haut."""
        srz = _num(p.get('strokeRapidZ')) * ctx['k']
        if srz <= 0 or abs(self.wp_top) > TOL:
            return
        x, y, z = self.pos
        low = z - srz + max(0.0, GRAZE + TOL - _num(p.get('strokeCuttingZ')) * ctx['k'])
        if low < z - 1e-9:
            self._step(ctx, 'rapid', x, y, low, line=line)
            self._step(ctx, 'rapid', x, y, z, line=line)

    def _call(self, ctx, word: str, line: int) -> None:
        """Programme appelé (usermodule) : suivi à sa place, avec les décalages du moment — les siens s'y ajoutent et
        restent actifs après son retour, jusqu'à la fin du programme ; le décalage où il usine (celui de son premier
        usinage — mouvement de coupe ou cycle, tracé ou non, texte gravé compris —, ses propres décalages compris)
        comparé à la surface laissée par le surfaçage ; un programme appelé qui n'usine rien (qui ne fait que décaler
        le repère, par exemple) n'est pas comparé."""
        from . import ncpaths
        target = ctx['modules'][word]
        raw = target[8:] if target.lower().startswith('network:') else target
        found = None
        for cand in dict.fromkeys((raw, target)):
            found = ncpaths.resolve(cand, ctx['path'], self.rules)
            if found:
                break
        label = pathlib.Path(raw.replace('\\', '/')).name
        if found is None:
            self.issues.append(Issue('module', name=ctx['name'], line=line,
                                     detail=f'Programme appelé introuvable ({ctx["name"]} l. {line}) : {target} — '
                                            'ses rapides ne sont pas vérifiés (F10 › FAO › Programmes appelés).'))
            return
        if _key(found) in self.stack or len(self.stack) > CALL_DEPTH:
            return
        try:
            text = pathlib.Path(found).read_text(encoding='utf-8', errors='replace')
        except OSError:
            return
        before = len(self.runs)
        outer, self.cut_shift = self.cut_shift, None
        self._file(text, pathlib.Path(found).name, found)
        shift_z = self.cut_shift                         # où il usine ; None : il n'usine rien
        self.cut_shift = outer if outer is not None else shift_z
        cut = [s for r in self.runs[before:] for s in r.steps if s[0] not in ('area', 'rapid')]
        bb = (min(s[1] for s in cut), min(s[2] for s in cut), max(s[1] for s in cut), max(s[2] for s in cut)) \
            if cut else None
        if shift_z is not None:
            self._check_shift(ctx, label, line, shift_z, bb)
        self.run = None                                  # la suite reprend dans l'appelant, à la même position

    def _check_shift(self, ctx, label: str, line: int, shift_z: float, bb) -> None:
        if not self.faced:
            return
        from shapely.geometry import box
        mine = [f for f in self.faced if bb is None or f.poly.intersects(box(*bb))]
        if not mine:
            return                                       # module hors de tout surfaçage : rien à comparer
        floor = mine[-1].floor                          # le surfaçage le plus récent de la zone du module
        zero = shift_z + self.wp_top
        diff = zero - floor
        if abs(diff) <= SHIFT_TOL:
            return
        where = 'au-dessus de la surface (tout y est moins profond d’autant)' if diff > 0 else \
            'sous la surface (tout y est plus profond d’autant, ses rapides plus bas)'
        self.issues.append(Issue('decalage', name=ctx['name'], line=line, z=zero, under=floor, gap=diff,
                                 detail=f'Décalage ({ctx["name"]} l. {line}) : « {label} » usine au décalage '
                                        f'ShiftWcsInc cumulé Z {_mm(zero)}, alors que le surfaçage laisse la surface à '
                                        f'Z {_mm(floor)} : son zéro est {_mm(abs(diff))} mm {where}.'))
