"""Programme U01 d'électroérosion à fil (Fanuc Robocut, format de FANUC TAPE CUT) : lu, retouché, et montré dans un
calque du dessin créé pour lui (demande du 06/12 : « Fanuc Robocut ne produit toujours pas de code U01 : doit le
faire comme avec le fanuc tape cut w0, et le fichier doit être visualisé modifiable et exploitable dans un calque créé
pour l'occasion, avec les réglages hauteurs, u et v (user décide si le forcage u et v dure jusqu'à la prochaine
déclaration) »).

Sans Qt. Le programme est écrit par `cam.post.robocut_u01` ; ici :

- `read(text)` : les mouvements du programme, chacun avec sa ligne (1 : la première) — G0 / G1 / G2 / G3 (I J
  relatifs au départ, comme sur les Robocut), G90 / G91, G92 (le point courant renommé : le tracé reste continu,
  en coordonnées de la machine, le premier G92 posant le zéro), G50 / G51 / G52 et l'angle T, U V déclarés (en
  vigueur jusqu'aux suivants, comme les axes de la commande), M60 / M50 (fil enfilé, coupé). G10 et G04 ne bougent
  rien. Tant qu'aucun U ni V n'est déclaré, `Move.uv` vaut None : la commande penche le fil d'après la dépouille
  (G51 / G52 T) ; un U V déclaré, U0 V0 compris, est l'écart de la tête du haut (U0 V0 : fil droit) ;
- `force_uv(text, ligne, u, v, mode)` : U V forcés sur une ligne de mouvement. `mode` 'modal' : ils durent jusqu'à
  la prochaine déclaration (rien d'autre n'est écrit ; un M50 / M60 / M30 avant elle est signalé) ; 'ponctuel' :
  sur ce point seulement — la ligne de mouvement suivante redéclare les U V d'avant (`retour` 'precedent' ; U0 V0
  si aucun n'était déclaré, refusé dans une dépouille où U0 V0 redresserait le fil), ou U0 V0, fil droit
  (`retour` 'zero'), U et V chacun à part : celui qu'elle déclare déjà est gardé. Ce qui est écrit est ce que la
  machine reçoit : le texte se lit toujours « U V en vigueur jusqu'aux suivants » ;
- `apply_forcings` : les points forcés des réglages, chacun vérifié (le point X Y retenu doit être celui de sa
  ligne : sinon ignoré, avec un avertissement) ;
- le calque du programme (`put_layer`) : un calque par programme (retrouvé par le nom du fichier, `LAYER_KEY` dans
  `Layer.extra` : texte, chemin, zéro, réglages), créé ou rempli à neuf (même calque, même place) quand le programme
  est refait. Ses objets : chaque coupe (de l'enfilage à la coupe du fil) en un trait, chaque déplacement à vide,
  le dessus de la pièce quand le fil penche (U V déclarés, sinon ceux de la dépouille d'après les hauteurs), les
  U V forcés marqués d'une croix. Ils ne s'usinent pas (`strategies.DRAWN_PATH`, et le calque est marqué
  `strategies.NOT_COMPUTED` : hors du calcul et de son empreinte, un programme posé ne fait rien recalculer ; comme
  une plaque de reprise, `cam.fixture.is_view_layer` : seul le VDZ le reçoit — ni le VND, ni le BAT, l'impression,
  les exports, les gravures cherchées dans les bruts).
  Chaque point d'un trait retient la ligne qui y va : un point déplacé dans le dessin récrit X Y de sa ligne
  (`text_from_layer`), et la ligne de mouvement suivante, si elle omettait X ou Y, les reçoit écrits (sa valeur
  d'avant : son point ne bouge pas) ; l'arrivée d'un G0 déplacée récrit avec elle le G92 qui la suit au même point.

Hypothèses à faire valider par les techniciens (NOTES du round, questions du compte rendu Fanuc) : U V forcés =
écart de la tête du haut sur la tête du bas, à la place de celui que la commande calcule (`UV_ABSOLUS`) ; le fil
passe par le point programmé au plan de programmation, sa pente = U V ÷ distance entre guides.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from ..i18n import tr

#: clé de `Layer.extra` : le programme du calque ({'nom', 'texte', 'chemin', 'origine', 'reglages', 'post'})
LAYER_KEY = 'fanuc_u01'
#: clé de `Item.extra` des objets du calque : {'role', 'rang', 'lignes'} (ligne de chaque point, None : pas réécrit)
ITEM_KEY = 'u01'
#: outils (couleurs) des objets du calque
TOOLS = {'coupe': 3, 'rapide': 7, 'dessus': 6, 'force': 1}
#: U V forcés : l'écart de la tête du haut tel quel (à la place de celui de la dépouille) — question aux techniciens
UV_ABSOLUS = True
#: modes du forçage des U V et retour après un forçage ponctuel
UV_MODES = ('modal', 'ponctuel')
UV_RETOURS = ('precedent', 'zero')
#: codes M qui finissent une coupe ou le programme (un U V modal qui les traverse est signalé)
CUT_ENDS = (50.0, 60.0, 30.0, 2.0)
#: pas d'aplatissement des arcs dans le calque (°)
ARC_STEP = 5.0
#: demi-largeur de la croix d'un U V forcé (mm)
CROSS = 0.6

_WORD = re.compile(r'([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))')
_UV = re.compile(r'\s*[UV]\s*[-+]?(?:\d+\.?\d*|\.\d+)')
_XY = re.compile(r'\s*[XY]\s*[-+]?(?:\d+\.?\d*|\.\d+)')


def fnum(v: float, decimals: int = 3) -> str:
    """Un nombre à la façon de TAPE CUT : sans zéros inutiles, toujours un point (12. ; -2.75 ; 0.)."""
    s = f'{float(v):.{decimals}f}'
    if '.' in s:
        s = s.rstrip('0')
    if not s or float(s.rstrip('.') or 0) == 0:
        return '0.'
    return s if '.' in s else s + '.'


def code_part(line: str) -> str:
    """La ligne sans ses commentaires (une « ( » jamais refermée retire la fin), en majuscules."""
    return re.sub(r'\([^)]*\)?', ' ', line).upper()


def words_of(line: str) -> list:
    """[(lettre, valeur)] des mots de la ligne (hors commentaires)."""
    return [(a, float(b)) for a, b in _WORD.findall(code_part(line))]


def _codes(line: str, letter: str) -> set:
    return {round(v, 3) for a, v in words_of(line) if a == letter}


def _split(line: str) -> tuple:
    """(code, commentaire de la fin) : le commentaire commence à la première « ( »."""
    i = line.find('(')
    return (line, '') if i < 0 else (line[:i], line[i:])


def is_motion(line: str) -> bool:
    """Une ligne de mouvement (X, Y, U ou V), hors G92 (zéro), G10 (réglage) et G04 (temporisation)."""
    ws = words_of(line)
    if not ws or ws[0][0] == 'O':
        return False
    gs = {round(v, 3) for a, v in ws if a == 'G'}
    if gs & {92.0, 10.0, 4.0}:
        return False
    return any(a in 'XYUV' for a, _v in ws)


def uv_letters(line: str) -> set:
    """Les lettres U et V que la ligne déclare."""
    return {a for a, _v in words_of(line) if a in 'UV'}


def has_uv(line: str) -> bool:
    """La ligne déclare U ou V (au moins l'un des deux)."""
    return bool(uv_letters(line))


def _set_words(line: str, pattern, new: str, compact: bool) -> str:
    code, tail = _split(line)
    code = pattern.sub('', code).rstrip()
    if compact:
        code += new.replace(' ', '')
    else:
        code += (' ' if code.strip() else '') + new
    return code + ((' ' if tail and not compact else '') + tail if tail else '')


def set_uv(line: str, u: float, v: float, decimals: int = 3, compact: bool = False) -> str:
    """La ligne avec U V écrits (ceux qu'elle avait remplacés), avant son commentaire ; `compact` : sans espaces
    (DAT)."""
    return _set_words(line, _UV, f'U{fnum(u, decimals)} V{fnum(v, decimals)}', compact)


def set_xy(line: str, x: float, y: float, decimals: int = 3, compact: bool = False) -> str:
    """La ligne avec X Y écrits (ceux qu'elle avait remplacés, à la place du premier), suivis de ses U V, avant le
    reste de la ligne (I J, S…) et son commentaire ; sans X ni Y : à la fin du code."""
    code, tail = _split(line)
    uv = ' '.join(m.group(0).strip() for m in _UV.finditer(code))
    new = f'X{fnum(x, decimals)} Y{fnum(y, decimals)}' + (' ' + uv if uv else '')
    if compact:
        new = new.replace(' ', '')
    first = _XY.search(code)
    if first is None:
        code = _UV.sub('', code).rstrip()
        code += new if compact else (' ' if code.strip() else '') + new
    else:
        head = _UV.sub('', code[:first.start()]).rstrip()
        rest = _UV.sub('', _XY.sub('', code[first.start():])).rstrip()
        code = head + ('' if compact or not head else ' ') + new + rest
    return code + ((' ' if tail and not compact else '') + tail if tail else '')


def is_compact(text: str) -> bool:
    """Programme écrit sans espaces (un DAT) : aucune ligne de mouvement n'a d'espace hors commentaire."""
    motions = [code_part(ln).strip() for ln in text.splitlines() if is_motion(ln)]
    return bool(motions) and not any(' ' in m for m in motions)


@dataclass
class Move:
    line: int                                            # ligne du programme (1 : la première)
    kind: str                                            # 'rapide', 'coupe', 'arc'
    start: tuple                                         # (x, y) du dessin (zéro du programme), départ
    end: tuple                                           # … arrivée
    center: tuple | None = None                          # arc : centre
    cw: bool = False                                     # arc : horaire (G2)
    uv: tuple | None = None                              # U V déclarés en vigueur à l'arrivée ; None : aucun
    forced: bool = False                                 # la ligne déclare U ou V
    taper: tuple = ('', 0.0)                             # dépouille en vigueur : ('gauche' | 'droite' | '', angle °)
    threaded: bool = False                               # fil enfilé
    shifted: bool = False                                # un G92 a renommé le point courant (zéro déplacé)
    absolute: bool = True                                # G90 en vigueur
    run: int = 0                                         # rang de l'enfilage (M60) en vigueur : une coupe par enfilage

    def points(self, step: float = ARC_STEP) -> list:
        """Les points du mouvement après le départ (un arc aplati : ses points, l'arrivée en dernier)."""
        if self.kind != 'arc' or self.center is None:
            return [self.end]
        cx, cy = self.center
        a0 = math.atan2(self.start[1] - cy, self.start[0] - cx)
        a1 = math.atan2(self.end[1] - cy, self.end[0] - cx)
        sweep = a1 - a0
        if self.cw:
            sweep = sweep if sweep < 0 else sweep - 2 * math.pi
        else:
            sweep = sweep if sweep > 0 else sweep + 2 * math.pi
        if abs(sweep) < 1e-12:
            sweep = -2 * math.pi if self.cw else 2 * math.pi
        r = math.hypot(self.start[0] - cx, self.start[1] - cy)
        n = max(2, int(math.ceil(abs(math.degrees(sweep)) / step)))
        pts = [(cx + r * math.cos(a0 + sweep * k / n), cy + r * math.sin(a0 + sweep * k / n)) for k in range(1, n)]
        return pts + [self.end]


@dataclass
class Program:
    moves: list = field(default_factory=list)
    number: str = ''                                     # ligne O (sans le titre)
    warnings: list = field(default_factory=list)

    def uv_before(self, line: int):
        """Les U V déclarés en vigueur avant la ligne `line`, ou None (aucun déclaré)."""
        prev = [m for m in self.moves if m.line < line]
        return prev[-1].uv if prev else None

    def move_of(self, line: int):
        return next((m for m in self.moves if m.line == line), None)


def read(text: str) -> Program:
    """Le programme `text` (U01 ou DAT) en mouvements ; ce qui n'est pas lu est ignoré."""
    prog = Program()
    x = y = 0.0
    u = v = None                                         # U V déclarés (None : aucun encore)
    off = (0.0, 0.0)                                     # point du dessin = point programmé + off (G92)
    defined = False
    absolute = True
    motion = None
    taper = ('', 0.0)
    threaded = False
    run = 0
    for no, raw in enumerate(text.splitlines(), 1):
        ws = words_of(raw)
        if not ws:
            continue
        if ws[0][0] == 'O':
            if not prog.number:
                prog.number = f'O{int(ws[0][1])}'
            continue
        gs = {round(val, 3) for a, val in ws if a == 'G'}
        ms = {round(val, 3) for a, val in ws if a == 'M'}
        if 60.0 in ms:
            threaded = True
            run += 1
        if 50.0 in ms:
            threaded = False
        if gs & {10.0, 4.0}:                             # réglage, temporisation : rien ne bouge
            continue
        if 90.0 in gs:
            absolute = True
        if 91.0 in gs:
            absolute = False
        got = {a: val for a, val in ws if a in 'XYUVIJT'}
        if 92.0 in gs:                                   # le point courant renommé
            nx, ny = got.get('X', x), got.get('Y', y)
            if defined:
                off = (off[0] + x - nx, off[1] + y - ny)
            x, y, defined = nx, ny, True              # U V d'un G92 (« G92 X… Y… U0. V0. » en 4 axes) : les axes
            continue                                     # renommés, pas une déclaration — la dépouille reste en vigueur
        if 50.0 in gs:
            taper = ('', 0.0)
        if 51.0 in gs or 52.0 in gs:
            taper = ('gauche' if 51.0 in gs else 'droite', abs(got.get('T', taper[1])))
        for g in (0.0, 1.0, 2.0, 3.0):
            if g in gs:
                motion = int(g)
        if not any(a in got for a in 'XYUV'):
            continue
        nx = (got['X'] if absolute else x + got['X']) if 'X' in got else x
        ny = (got['Y'] if absolute else y + got['Y']) if 'Y' in got else y
        forced = 'U' in got or 'V' in got
        if forced:
            u0, v0 = u or 0.0, v or 0.0
            u = (got['U'] if absolute else u0 + got['U']) if 'U' in got else u0
            v = (got['V'] if absolute else v0 + got['V']) if 'V' in got else v0
        if motion is None:
            prog.warnings.append(tr('ligne {0} : coordonnées sans code de mouvement (G0 / G1 / G2 / G3)').format(no))
            motion = 0
        start, end = (x + off[0], y + off[1]), (nx + off[0], ny + off[1])
        kind = 'rapide' if motion == 0 else 'coupe' if motion == 1 else 'arc'
        center = None
        if kind == 'arc':
            if 'I' in got or 'J' in got:
                center = (start[0] + got.get('I', 0.0), start[1] + got.get('J', 0.0))
            else:
                kind = 'coupe'
                prog.warnings.append(tr('ligne {0} : arc sans I J, lu comme une droite').format(no))
        prog.moves.append(Move(no, kind, start, end, center, motion == 2, None if u is None else (u, v), forced,
                               taper, threaded, off != (0.0, 0.0), absolute, run))
        x, y = nx, ny
    return prog


def point_of(text: str, line: int):
    """Le point (x, y) du dessin où va la ligne `line` du programme (zéro du programme), ou None (pas un
    mouvement)."""
    m = read(text).move_of(int(line))
    return None if m is None else (round(m.end[0], 6), round(m.end[1], 6))


def uv_at(text: str, line: int):
    """Les U V déclarés en vigueur au point de la ligne `line` (None : aucun ; pas un mouvement : None)."""
    m = read(text).move_of(int(line))
    return None if m is None else m.uv


def force_uv(text: str, line: int, u: float, v: float, mode: str = 'modal', retour: str = 'precedent',
             decimals: int = 3, before=Ellipsis) -> tuple:
    """(texte, ligne du retour ou None, note) : U V forcés sur la ligne `line` (1 : la première), un mouvement en
    absolu. 'ponctuel' : la ligne de mouvement suivante redéclare les U V d'avant (ou U0 V0), U et V chacun à part
    (celui qu'elle déclare déjà est gardé). « D'avant » : ceux du point dans `text` (`uv_at`), ou `before` ((u, v)
    ou None) quand la ligne est déjà forcée — ceux d'avant tout forçage, retenus avec le premier. ValueError (texte
    rendu tel quel) : pas un mouvement, en relatif (G91), ou retour aux U V d'avant impossible à écrire (dépouille
    sans U V déclarés avant)."""
    eol = '\r\n' if '\r\n' in text else '\n'
    lines = text.replace('\r\n', '\n').split('\n')
    if not 1 <= line <= len(lines) or not is_motion(lines[line - 1]):
        raise ValueError(tr('ligne {0} : pas un mouvement (X, Y, U ou V)').format(line))
    prog = read(text)
    m = prog.move_of(line)
    if m is None:
        raise ValueError(tr('ligne {0} : pas un mouvement (X, Y, U ou V)').format(line))
    if not m.absolute:
        raise ValueError(tr('ligne {0} : en relatif (G91), U V non forcés').format(line))
    compact = is_compact(text)
    if before is Ellipsis:                               # ceux du point avant le forçage : un retour déjà écrit sur
        before = m.uv                                    # sa ligne (forçage ponctuel juste avant) compris
    elif before is not None:
        before = (float(before[0]), float(before[1]))
    notes, back, back_text = [], None, ''
    if mode == 'ponctuel':
        nxt = next((k for k in range(line + 1, len(lines) + 1) if is_motion(lines[k - 1])), None)
        has = uv_letters(lines[nxt - 1]) if nxt is not None else set()
        if nxt is None:
            notes.append(tr('pas de mouvement après : rien à redéclarer'))
        elif has >= {'U', 'V'}:
            notes.append(tr('ligne {0} : déclare déjà U et V, gardés').format(nxt))
        else:
            nm = prog.move_of(nxt)
            if nm is not None and not nm.absolute:
                raise ValueError(tr('ligne {0} : en relatif (G91), le retour des U V ne s’écrit pas — U V non '
                                    'forcés').format(nxt))
            tapered = nm is not None and bool(nm.taper[0]) and nm.taper[1] > 0
            if retour == 'zero' or before is None:
                if retour != 'zero' and tapered:
                    raise ValueError(tr('ligne {0} : dans une dépouille G51 / G52 sans U V déclarés avant, le retour '
                                        'aux U V d’avant ne s’écrit pas (U0 V0 redresserait le fil) — choisir le '
                                        'retour U0 V0 (fil droit) ou la durée « jusqu’à la prochaine déclaration »'
                                        ).format(nxt))
                bu, bv = 0.0, 0.0
                if tapered:
                    notes.append(tr('U0 V0 écrits ligne {0} dans une dépouille G51 / G52 : fil droit jusqu’à la '
                                    'prochaine déclaration').format(nxt))
            else:
                bu, bv = before
            mine = {a: val for a, val in words_of(lines[nxt - 1]) if a in 'UV'}
            bu, bv = mine.get('U', bu), mine.get('V', bv)    # celui que la ligne déclare déjà : gardé (4 axes)
            back, back_text = nxt, set_uv(lines[nxt - 1], bu, bv, decimals, compact)
    else:
        for k in range(line + 1, len(lines) + 1):
            ends = _codes(lines[k - 1], 'M') & set(CUT_ENDS)
            if ends:
                notes.append(tr('encore en vigueur après M{0} (ligne {1}) : jusqu’à la prochaine déclaration').format(
                    int(min(ends)), k))
                break
            if has_uv(lines[k - 1]):
                break
    lines[line - 1] = set_uv(lines[line - 1], u, v, decimals, compact)
    if back is not None:
        lines[back - 1] = back_text
    return eol.join(lines), back, ' ; '.join(notes)


def apply_forcings(text: str, forcings, mode: str = 'modal', retour: str = 'precedent', decimals: int = 3) -> tuple:
    """(texte, avertissements) : les U V forcés `forcings` ([{'ligne', 'u', 'v', 'mode' ('' : `mode`), 'retour'
    ('' : `retour`), 'x', 'y'}]) écrits dans l'ordre des lignes, un par ligne (deux de la même ligne : le dernier).
    Chacun est vérifié : son point X Y retenu doit être celui où va sa ligne (le programme refait autrement a déplacé
    les lignes) — sinon ignoré, avec un avertissement ; sans X Y retenus, écrit et signalé « non vérifié ». Un
    forçage sur une ligne qui n'est pas un mouvement est ignoré."""
    out = []
    items = {}
    for f in forcings or []:
        try:
            pt = (float(f['x']), float(f['y'])) if f.get('x') is not None and f.get('y') is not None else None
            back = str(f.get('retour') or retour)
            items[int(f['ligne'])] = (int(f['ligne']), float(f.get('u', 0.0)), float(f.get('v', 0.0)),
                                      str(f.get('mode') or mode), pt, back if back in UV_RETOURS else retour)
        except (AttributeError, KeyError, TypeError, ValueError):
            out.append(tr('U V forcés illisibles, ignorés : {0}').format(repr(f)))
    tol = max(1e-3, 1.5 * 10 ** -decimals)
    for n, fu, fv, m, pt, ret in sorted(items.values(), key=lambda t: t[0]):
        if pt is not None:
            got = point_of(text, n)
            if got is None or math.dist(got, pt) > tol:
                out.append(tr('U V forcés ligne {0} ignorés : la ligne ne va plus au point X{1} Y{2} (programme refait '
                              'autrement) — à reprendre dans les réglages du programme U01').format(
                    n, fnum(pt[0], decimals), fnum(pt[1], decimals)))
                continue
        try:
            text, _back, note = force_uv(text, n, fu, fv, m if m in UV_MODES else mode, ret, decimals)
        except ValueError as ex:
            out.append(tr('U V forcés ignorés : {0}').format(ex))
            continue
        if pt is None:
            out.append(tr('U V forcés ligne {0} : point non vérifié (X Y non retenus)').format(n))
        if note:
            out.append(tr('U V forcés ligne {0} : {1}').format(n, note))
    return text, out


# --- le calque du programme ----------------------------------------------------------------------------------------
def record(layer) -> dict | None:
    """Le programme d'un calque de programme U01, ou None."""
    r = (getattr(layer, 'extra', None) or {}).get(LAYER_KEY)
    return r if isinstance(r, dict) else None


def layers(doc) -> list:
    return [L for L in doc.layers if record(L) is not None]


def layer_of(doc, name: str):
    """Le calque du programme `name` (nom du fichier, sans tenir compte des majuscules), ou None."""
    key = str(name or '').lower()
    return next((L for L in doc.layers if (record(L) or {}).get('nom', '').lower() == key), None)


def _heights(reglages: dict | None) -> tuple:
    r = reglages or {}
    T = float(r.get('epaisseur') or 0.0)
    zp = float(r.get('plan') or 0.0)
    G = float(r.get('guides') or 0.0)
    return T, max(0.0, min(zp, T)) if T > 0 else 0.0, G


def _decimals(reglages: dict | None, default: int = 3) -> int:
    try:
        return max(0, min(6, int((reglages or {}).get('decimales', default))))
    except (TypeError, ValueError):
        return default


def _chains(prog: Program) -> list:
    """Les coupes : [mouvements de coupe consécutifs (G1 / G2 / G3)], et les déplacements à vide à part."""
    out, cur = [], []
    for m in prog.moves:
        if m.kind == 'rapide':
            if cur:
                out.append(cur)
                cur = []
            out.append([m])
            continue
        if cur and (math.dist(cur[-1].end, m.start) > 1e-6 or cur[-1].run != m.run):   # fil recoupé, réenfilé
            out.append(cur)
            cur = []
        cur.append(m)
    if cur:
        out.append(cur)
    return out


def _top(chain: list, T: float, zp: float, G: float) -> list:
    """Le dessus de la pièce le long d'une coupe : chaque point décalé de U V × (épaisseur − plan) ÷ distance entre
    guides — U V déclarés (`UV_ABSOLUS` : U0 V0 compris, fil droit), sinon ceux de la dépouille (H × tan T, normale
    du côté de la dépouille, à l'onglet aux coins : `wire_edm.taper_uv`). [] si le fil reste droit."""
    from .wire_edm import taper_uv
    if T <= 0 or G <= 0:
        return []
    pts = [(chain[0].start, chain[0])]
    for m in chain:
        pts += [(p, m) for p in m.points()]
    uvs = [None] * len(pts)
    k = 0
    while k < len(pts):                                  # dépouille : par suites de même côté et même angle
        side, angle = pts[k][1].taper
        j = k
        while j + 1 < len(pts) and pts[j + 1][1].taper == (side, angle):
            j += 1
        if side and angle > 0 and j > k:
            signed = angle if side == 'gauche' else -angle
            run = [p for p, _m in pts[k:j + 1]]
            for i, w in enumerate(taper_uv(run, signed, G, closed=math.dist(run[0], run[-1]) < 1e-6)):
                uvs[k + i] = w
        k = j + 1
    out, leaning = [], False
    for i, (p, m) in enumerate(pts):
        uv = m.uv if (UV_ABSOLUS and m.uv is not None) else (uvs[i] or (0.0, 0.0))
        leaning = leaning or abs(uv[0]) > 1e-9 or abs(uv[1]) > 1e-9
        f = (T - zp) / G
        out.append((p[0] + uv[0] * f, p[1] + uv[1] * f))
    return out if leaning else []


def shapes(text: str, origin=(0.0, 0.0), reglages: dict | None = None) -> list:
    """Les objets du calque du programme `text` ; `origin` : le zéro du programme dans le dessin."""
    from ..core import geom
    from ..core.document import Shape
    from .strategies import DRAWN_PATH
    ox, oy = float(origin[0]), float(origin[1])
    prog = read(text)
    T, zp, G = _heights(reglages)
    dec = _decimals(reglages)
    out = []

    def shape(name, role, rank, pts, lines, closed=False, contours=None):
        sh = Shape(path=geom.Path(contours or [geom.polyline([(a + ox, b + oy) for a, b in pts], closed=closed)]),
                   name=name, tool=TOOLS[role])
        sh.extra = {DRAWN_PATH: True, ITEM_KEY: {'role': role, 'rang': rank, 'lignes': lines}}
        out.append(sh)
    rank = 0
    for chain in _chains(prog):
        first = chain[0]
        if first.kind == 'rapide':
            if math.dist(first.start, first.end) > 1e-6:
                shape(tr('Déplacement — ligne {0}').format(first.line), 'rapide', rank, [first.start, first.end],
                      [None, first.line if first.absolute and not first.shifted else None])
                rank += 1
            continue
        pts, lines = [first.start], [None]
        for m in chain:
            ps = m.points()
            editable = m.absolute and not m.shifted
            for p in ps[:-1]:
                pts.append(p)
                lines.append(None)                       # point d'un arc : pas une ligne du programme
            pts.append(ps[-1])
            lines.append(m.line if editable else None)
        keep_p, keep_l = [pts[0]], [lines[0]]
        for p, n in zip(pts[1:], lines[1:]):             # points confondus : un seul (le dernier dit sa ligne)
            if math.dist(p, keep_p[-1]) <= 1e-9:
                keep_l[-1] = n if n is not None else keep_l[-1]
                continue
            keep_p.append(p)
            keep_l.append(n)
        if len(keep_p) < 2:
            continue
        shape(tr('Coupe — lignes {0} à {1}').format(chain[0].line, chain[-1].line), 'coupe', rank, keep_p, keep_l)
        rank += 1
        top = _top(chain, T, zp, G)
        if len(top) >= 2:
            shape(tr('Dessus de la pièce — lignes {0} à {1}').format(chain[0].line, chain[-1].line), 'dessus', rank,
                  top, [None] * len(top))
            rank += 1
    for m in prog.moves:                                 # U V forcés : une croix au point
        if not m.forced or m.uv is None:
            continue
        x, y = m.end[0] + ox, m.end[1] + oy
        cross = [geom.polyline([(x - CROSS, y - CROSS), (x + CROSS, y + CROSS)]),
                 geom.polyline([(x - CROSS, y + CROSS), (x + CROSS, y - CROSS)])]
        shape(tr('U V forcés — ligne {0} : U{1} V{2}').format(m.line, fnum(m.uv[0], dec), fnum(m.uv[1], dec)),
              'force', rank, [], [], contours=cross)
        rank += 1
    return out


def nodes(sh) -> list:
    """Les points d'un trait du calque, dans l'ordre (départ du premier segment, puis chaque arrivée)."""
    out = []
    for c in sh.path.contours:
        if not c.segments:
            continue
        out.append(tuple(c.segments[0].start))
        out += [tuple(s.end) for s in c.segments]
    return out


def _mark(layer, rec: dict) -> None:
    """Le programme gardé dans le calque, marqué hors du calcul (`strategies.NOT_COMPUTED`) ; un dictionnaire neuf
    (les pas d'annulation partagent l'ancien)."""
    from .strategies import NOT_COMPUTED
    layer.extra = {**(layer.extra or {}), LAYER_KEY: rec, NOT_COMPUTED: True}


def is_main(layer) -> bool:
    """Le calque du programme principal (pas celui des attaches coupées à part) : les points forcés des réglages ne
    s'appliquent qu'à lui."""
    return bool((record(layer) or {}).get('principal', True))


def main_layers(doc) -> list:
    return [L for L in layers(doc) if is_main(L)]


def put_layer(doc, name: str, text: str, *, path: str = '', origin=(0.0, 0.0), reglages: dict | None = None,
              label: str = '', post: str = '', main: bool = True) -> tuple:
    """(calque, créé) : le calque du programme `name`, créé à la fin du dessin (le calque actif ne change pas) ou,
    s'il existe, rempli à neuf (même calque, même place, même visibilité) ; ses objets d'avant sont retirés. `main`
    faux : le programme des attaches coupées à part (les points forcés ne s'y appliquent pas)."""
    from ..core.document import Layer
    rec = {'nom': str(name), 'texte': str(text), 'chemin': str(path or ''),
           'origine': [float(origin[0]), float(origin[1])], 'reglages': dict(reglages or {}), 'post': str(post or ''),
           'principal': bool(main)}
    items = shapes(text, origin, reglages)
    L = layer_of(doc, name)
    created = L is None
    if created:
        L = Layer(name=label or tr('Programme U01 : {0}').format(name), items=items)
        if not doc.active and doc.layers:
            doc.active = doc.layers[0].id                # le calque actif reste celui du dessin
        doc.layers.append(L)
    else:
        L.items = items
        if label:
            L.name = label
    _mark(L, rec)
    return L, created


def set_text(doc, layer, text: str) -> None:
    """Le programme du calque retouché : son texte gardé, ses objets refaits."""
    rec = dict(record(layer) or {})
    rec['texte'] = str(text)
    layer.items = shapes(text, rec.get('origine') or (0.0, 0.0), rec.get('reglages'))
    _mark(layer, rec)


def set_path(layer, path: str) -> None:
    """Le chemin du fichier du programme retenu dans le calque (enregistré ailleurs)."""
    rec = dict(record(layer) or {})
    rec['chemin'] = str(path or '')
    _mark(layer, rec)


def _g92_between(lines: list, a: int, b: int):
    """La première ligne G92 entre les lignes `a` et `b` (exclues), ou None."""
    return next((k for k in range(a + 1, b) if 92.0 in _codes(lines[k - 1], 'G')), None)


def text_from_layer(layer, decimals: int | None = None) -> tuple:
    """(texte, lignes récrites, avertissements) : les points des traits du calque déplacés dans le dessin récrivent
    X Y de leur ligne (absolu, sans zéro déplacé par un G92). La ligne de mouvement suivante qui omettait X ou Y les
    reçoit écrits, à sa valeur d'avant (son point ne bouge pas) ; l'arrivée d'un G0 déplacée récrit le G92 qui la
    suit au même point (un G92 qui renomme le point autrement : déplacement refusé, avertissement). Un trait dont on
    a ajouté ou retiré des points n'est pas relu (avertissement) ; une extrémité d'arc déplacée garde son centre
    (I J) : à vérifier."""
    rec = record(layer) or {}
    text = str(rec.get('texte') or '')
    reg = rec.get('reglages') or {}
    dec = _decimals(reg) if decimals is None else int(decimals)
    ox, oy = (rec.get('origine') or (0.0, 0.0))[:2]
    ref = {(s.extra.get(ITEM_KEY) or {}).get('rang'): s for s in shapes(text, (ox, oy), reg)}
    eol = '\r\n' if '\r\n' in text else '\n'
    lines = text.replace('\r\n', '\n').split('\n')
    compact = is_compact(text)
    prog = read(text)
    moved, warns = {}, []
    if layer.items and not any(ITEM_KEY in (getattr(sh, 'extra', None) or {}) for sh in layer.items):
        warns.append(tr('les objets du calque ont perdu leurs lignes (calque relu d’un autre format ?) : rien relu — '
                        'refaire le programme, ou retoucher le texte'))
    for sh in layer.items:
        info = (getattr(sh, 'extra', None) or {}).get(ITEM_KEY) or {}
        if info.get('role') not in ('coupe', 'rapide'):
            continue
        old = ref.get(info.get('rang'))
        now, before = nodes(sh), nodes(old) if old is not None else []
        if len(now) != len(before) or len(now) != len(info.get('lignes') or []):
            warns.append(tr('« {0} » : points ajoutés ou retirés, pas relu').format(sh.name))
            continue
        for p, q, n in zip(now, before, info['lignes']):
            if n is not None and math.dist(p, q) > 1e-6:
                moved[n] = (p[0] - ox, p[1] - oy)        # ligne éditable : sans zéro déplacé, point du programme
    done = []
    for n in sorted(moved):
        m = prog.move_of(n)
        if m is None:
            continue
        x, y = moved[n]
        nxt = next((k for k in prog.moves if k.line > n), None)
        g92 = _g92_between(lines, n, nxt.line if nxt is not None else len(lines) + 1)
        if g92 is not None and m.kind == 'rapide':       # le trou : le G92 au même point suit
            ws = dict((a, val) for a, val in words_of(lines[g92 - 1]) if a in 'XY')
            if math.dist((ws.get('X', m.end[0]), ws.get('Y', m.end[1])), m.end) > 1e-6:
                warns.append(tr('ligne {0} : le G92 de la ligne {1} renomme le point autrement — déplacement refusé'
                                ).format(n, g92))
                continue
        lines[n - 1] = set_xy(lines[n - 1], x, y, dec, compact)
        done.append(n)
        if g92 is not None and m.kind == 'rapide':
            lines[g92 - 1] = set_xy(lines[g92 - 1], x, y, dec, compact)
            done.append(g92)
            g92 = None                                   # renomme maintenant le point déplacé : la suite en part
        if m.kind == 'arc':
            warns.append(tr('ligne {0} : extrémité d’arc déplacée, centre (I J) gardé — à vérifier').format(n))
        if nxt is None or nxt.line in moved or g92 is not None:
            continue                                     # (après un G92 qui n'est pas le sien : la suite part de lui)
        if nxt.kind == 'arc':
            warns.append(tr('ligne {0} : arc parti d’un point déplacé, centre (I J) gardé — à vérifier').format(
                nxt.line))
        if not nxt.absolute:
            warns.append(tr('ligne {0} : en relatif (G91), part du point déplacé — à vérifier').format(nxt.line))
            continue
        has = {a for a, _v in words_of(lines[nxt.line - 1]) if a in 'XY'}
        if has >= {'X', 'Y'} or nxt.shifted:
            continue
        lines[nxt.line - 1] = set_xy(lines[nxt.line - 1], nxt.end[0], nxt.end[1], dec, compact)
        done.append(nxt.line)                            # X ou Y omis : écrit à sa valeur d'avant
    return eol.join(lines), sorted(set(done)), warns
