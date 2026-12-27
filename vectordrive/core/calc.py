"""Calculs tapés dans les champs de valeur (comme la calculatrice rapide des
logiciels de DAO) : « 25.4*3/2 », « (120-2*5)/7 », « sqrt(2)*10 »,
« 50*tan(30) » — opérations + − × ÷, puissance ** ou ^, modulo %,
parenthèses, virgule ou point décimal ; fonctions sqrt, abs, round, min,
max, sin, cos, tan (degrés), asin, acos, atan (en degrés), hypot ; pi ;
ans, le dernier résultat s'il est donné ; « 3x4 » vaut 3×4. Les valeurs d'une fonction se
séparent par « ; » ou par une virgule : « min(2;5) », « min(2, 5) »,
« hypot(3,4) » ; « min(2,5;3) » compare 2,5 et 3.

Unités (le résultat est en mm) : un nombre suivi de mm, cm, dm, m, in ou ",
ft ou ', pt — « 1in », « 2,5cm », « 10pt » ; fractions et pieds-pouces comme
en DAO : « 3/4" », « 6 1/2in », « 1'6" », « 1'-6 1/2" » (lecture d'après
CADCraft, voir THIRD_PARTY_NOTICES.md). Avec « ° », degrés minutes
secondes : « 30°15'36" » → 30,26.

Relèvements de géomètre (d'après CADCraft) : « N45°E », « S30d15'W »,
« N12.5W » ou un point cardinal seul « N », « E », « S », « W » donnent leur
direction en degrés depuis l'est, sens trigonométrique (Y vers le haut) :
N → 90, N45°E → 45, S30°W → 240.

Rien n'est exécuté : l'expression est lue par `ast` et seuls ces éléments
sont acceptés.
"""
from __future__ import annotations

import ast
import math
import operator
import re

from ..i18n import tr

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}
_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUN = {'sqrt': math.sqrt, 'abs': abs, 'round': round, 'min': min, 'max': max, 'hypot': math.hypot,
        'sin': lambda d: math.sin(math.radians(d)), 'cos': lambda d: math.cos(math.radians(d)),
        'tan': lambda d: math.tan(math.radians(d)), 'asin': lambda v: math.degrees(math.asin(v)),
        'acos': lambda v: math.degrees(math.acos(v)), 'atan': lambda v: math.degrees(math.atan(v))}
_FUN['round'] = lambda v, n=0.0: round(v, int(n))
_CONST = {'pi': math.pi}
#: fonctions qui n'ont de sens qu'avec plusieurs valeurs : une virgule seule y sépare (« hypot(3,4) »)
MANY = frozenset(('min', 'max', 'hypot'))


def evaluate(text: str, ans: float | None = None) -> float:
    """Valeur de l'expression (`ans` : le dernier résultat) ; ValueError si
    elle n'est pas un calcul permis."""
    b = bearing(text)
    if b is not None:
        return b
    expr = text.strip().replace('×', '*').replace('÷', '/').replace('^', '**')
    if not expr:
        raise ValueError('expression vide')
    expr = _TIMES.sub('*', _units(_TIMES.sub('*', _decimal_commas(_groups(expr), MANY))))
    expr = re.sub(r'(?<![\w.])0+(?=\d)', '', expr)           # « 05 » : 5 (Python refuse le zéro de tête)
    try:
        tree = ast.parse(expr, mode='eval')
    except SyntaxError as ex:
        raise ValueError(f'calcul illisible : {text}') from ex

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(b) > 64:
                raise ValueError('puissance trop grande')
            return float(_BIN[type(n.op)](a, b))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UN:
            return float(_UN[type(n.op)](ev(n.operand)))
        if isinstance(n, ast.Name) and n.id in _CONST:
            return _CONST[n.id]
        if isinstance(n, ast.Name) and n.id.lower() == 'ans':
            if ans is None:
                raise ValueError('pas encore de dernier résultat (ans)')
            return float(ans)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUN and not n.keywords:
            args = [ev(a) for a in n.args]
            try:
                return float(_FUN[n.func.id](*args))
            except (TypeError, ValueError) as ex:          # pas le bon nombre de valeurs ; sqrt(-1), asin(2)
                raise ValueError(tr('calcul impossible : {0}').format(ast.unparse(n))) from ex
        raise ValueError(tr('élément refusé dans le calcul : {0}').format(ast.unparse(n)[:40]))
    try:
        v = ev(tree)
    except ZeroDivisionError as ex:
        raise ValueError(tr('division par zéro')) from ex
    except OverflowError as ex:
        raise ValueError(tr('résultat trop grand')) from ex
    except TypeError as ex:                                # racine d'un nombre négatif écrite en puissance
        raise ValueError(tr('calcul impossible : {0}').format(text)) from ex
    if math.isnan(v) or math.isinf(v):
        raise ValueError('résultat non fini')
    return v


#: « 3x4 », « 2,5 x (1+2) » : le x entre deux valeurs multiplie (celui de « max( » n'en suit pas une)
_TIMES = re.compile(r'(?<=[\d.)"\'°′″])\s*x\s*(?=[\d.(])', re.I)

_BEARING = re.compile(r'([NS])\s*(\d+(?:[.,]\d*)?)\s*(?:[d°]\s*(?:(\d+(?:[.,]\d*)?)\s*[\'′]\s*)?'
                      r'(?:(\d+(?:[.,]\d*)?)\s*["″]\s*)?)?([EW])', re.I)
_CARDINAL = {'E': 0.0, 'N': 90.0, 'W': 180.0, 'S': 270.0}


def bearing(text: str) -> float | None:
    """Direction d'un relèvement (« N45°E », « S30d15'W ») ou d'un point
    cardinal seul (« N », « e »…), en degrés depuis l'est, sens
    trigonométrique, dans [0, 360) ; None si le texte n'en est pas un, et
    ValueError si l'angle passe 90°."""
    t = text.strip()
    if t.upper() in _CARDINAL:
        return _CARDINAL[t.upper()]
    m = _BEARING.fullmatch(t)
    if m is None:
        return None
    ns, d, mi, se, ew = m.groups()
    a = sum(float((v or '0').replace(',', '.')) / k for v, k in ((d, 1), (mi, 60), (se, 3600)))
    if a > 90:
        raise ValueError(f'relèvement au-delà de 90° : {text}')
    base = _CARDINAL[ns.upper()]
    turn = -1 if (ns.upper() == 'N') == (ew.upper() == 'E') else 1        # N…E et S…W tournent en sens horaire
    return (base + turn * a) % 360.0


#: unités de longueur après un nombre → mm
UNITS = {'mm': 1.0, 'cm': 10.0, 'dm': 100.0, 'm': 1000.0, 'in': 25.4, '"': 25.4, 'ft': 304.8, "'": 304.8,
         'pt': 25.4 / 72}
_NUM = r'(?<![\w.])(?:(\d+)\s+(\d+)/(\d+)|(\d+)/(\d+)|(\d+(?:\.\d*)?(?:e[+-]?\d+)?|\.\d+(?:e[+-]?\d+)?))'
_PART = re.compile(_NUM + r'\s*(mm|cm|dm|m|in|ft|pt|"|\')(?![a-z])', re.I)
_DMS = re.compile(r'(\d+(?:\.\d*)?)\s*°(?:\s*(\d+(?:\.\d*)?)\s*\')?(?:\s*(\d+(?:\.\d*)?)\s*")?')
_JOIN = re.compile(r'\s*-?\s*')


def _part_value(m) -> float:
    """Longueur d'un nombre suivi de son unité, en mm."""
    a, b, c, n, d, x, unit = m.groups()
    if a is not None:
        if int(c) == 0:
            raise ValueError('fraction par zéro')
        v = int(a) + int(b) / int(c)
    elif n is not None:
        if int(d) == 0:
            raise ValueError('fraction par zéro')
        v = int(n) / int(d)
    else:
        v = float(x)
    return v * UNITS[unit.lower()]


def _units(expr: str) -> str:
    """Nombres suivis d'une unité → leur valeur en mm ; pieds puis pouces
    (« 1'6" », « 1'-6 1/2" ») additionnés ; degrés minutes secondes si
    l'expression a un « ° »."""
    expr = expr.replace('′', "'").replace('″', '"')
    if '°' in expr:
        expr = _DMS.sub(lambda m: '({0!r})'.format(float(m.group(1)) + float(m.group(2) or 0) / 60
                                                  + float(m.group(3) or 0) / 3600), expr)
    out, pos, prev = [], 0, None                  # prev : (valeur, unité) du dernier nombre lu
    for m in _PART.finditer(expr):
        v, unit = _part_value(m), m.group(7).lower()
        gap = expr[pos:m.start()]
        if prev is not None and prev[1] == "'" and unit == '"' and _JOIN.fullmatch(gap):   # 2'-6" : 2 pieds 6 pouces
            v += prev[0]
            out[-1] = '({0!r})'.format(v)
        else:
            out += [gap, '({0!r})'.format(v)]
        pos, prev = m.end(), (v, unit)
    out.append(expr[pos:])
    return ''.join(out)


#: espaces qui séparent les milliers (espace, insécable, fine insécable, fine)
_SPACES = ' \u00a0\u202f\u2009'
_GROUPS = re.compile(rf'(?<![\w.,])(\d{{1,3}})((?:[{_SPACES}]\d{{3}})+)(?![\d/])')


def _groups(expr: str) -> str:
    """« 1 250,5 » : l'espace des milliers retirée (« 6 1/2in », nombre et fraction, reste)."""
    return _GROUPS.sub(lambda m: m.group(1) + re.sub(rf'[{_SPACES}]', '', m.group(2)), expr)


def _decimal_commas(expr: str, many=frozenset()) -> str:
    """Virgule décimale (« 2,5 ») changée en point ; une virgule entre deux
    arguments de fonction (« min(2, 5) », suivie d'une espace) reste. « ; »
    sépare aussi les valeurs d'une fonction. Dans une fonction de `many`
    (« hypot(3,4) »), une seule virgule entre deux chiffres sépare ses deux
    valeurs quand rien d'autre ne les sépare ; plusieurs (« min(1,2,3) ») :
    illisible, 1,2 et 3 ou 1 et 2 et 3."""
    out = list(expr)
    stack = []                                    # une fonction ouverte : [nom, virgules entre chiffres, séparée ?]
    for i, ch in enumerate(expr):
        if ch == '(':
            m = re.search(r'([A-Za-z_]\w*)\s*$', expr[:i])
            stack.append([m.group(1) if m else '', [], False])
        elif ch == ')' and stack:
            name, commas, split = stack.pop()
            if name in many and commas and not split:
                if len(commas) > 1:
                    raise ValueError(tr('{0} : valeurs à séparer par « ; »').format(name))
                out[commas[0]] = ','
        elif ch == ';' and stack and stack[-1][0]:
            out[i] = ','
            stack[-1][2] = True
        elif ch == ',':
            if 0 < i < len(expr) - 1 and expr[i - 1].isdigit() and expr[i + 1].isdigit():
                out[i] = '.'
                if stack:
                    stack[-1][1].append(i)
            elif stack:
                stack[-1][2] = True
    return ''.join(out)


_PLAIN = re.compile(r'([+-]?)\s*((?:\d[\d.,]*|[.,]\d+))(e[+-]?\d{1,3})?', re.I)


def plain_number(text: str, group: str = '') -> float | None:
    """Le nombre écrit seul dans `text`, comme on le tape ou le copie d'ailleurs : « 12,5 », « 12.5 », « 1 250,5 »,
    « 1.250,50 », « 1,250.50 », « −3 », « ,5 ». Une virgule ou un point seul est décimal, sauf si c'est le séparateur
    des milliers `group` de la langue suivi de trois chiffres (« 1,250 » sur un poste anglais). None : autre chose
    qu'un nombre, ou deux lectures possibles."""
    t = _groups(str(text).strip().replace('\u2212', '-'))
    m = _PLAIN.fullmatch(t)
    if m is None:
        return None
    sign, body, power = m.groups()
    commas, points = body.count(','), body.count('.')
    if commas and points:                                  # le dernier est décimal, l'autre sépare les milliers
        dec = max(body.rfind(','), body.rfind('.'))
        whole, frac = body[:dec], body[dec + 1:]
        if len(set(re.findall(r'[.,]', whole))) != 1 or body[dec] in whole:
            return None
        if not re.fullmatch(r'\d{1,3}(?:[.,]\d{3})+', whole):
            return None
        body = re.sub(r'[.,]', '', whole) + '.' + frac
    elif commas + points > 1 or (group and group in body and re.fullmatch(r'[1-9]\d{0,2}[.,]\d{3}', body)):
        if not re.fullmatch(r'[1-9]\d{0,2}(?:[.,]\d{3})+', body):
            return None
        body = re.sub(r'[.,]', '', body)
    v = float(sign + body.replace(',', '.') + (power or ''))
    return v if math.isfinite(v) else None


_WITH_UNIT = re.compile(r'(.*?[\d.,])\s*(mm|cm|dm|m|in|ft|pt|"|\'|″|′)', re.I)


def plain_length(text: str, group: str = '') -> float | None:
    """Une longueur écrite seule, en mm : un nombre (`plain_number`), suivi ou non de son unité (« 12,5 mm »,
    « 2 cm », « 1in », « 0,5" »). None : autre chose."""
    t = str(text).strip()
    m = _WITH_UNIT.fullmatch(t)
    if m is None:
        return plain_number(t, group)
    v = plain_number(m.group(1), group)
    return None if v is None else v * UNITS[m.group(2).lower().replace('″', '"').replace('′', "'")]


_AFTER = re.compile(r'(?<=[\d.,])\s*(mm\b|°)', re.I)


def numbers(text: str) -> tuple[list[float], list[str]]:
    """Une liste de nombres tapée (« 0,6 0,5 ; 0.4 », « 0;90;180 », « 30 mm 50 mm », « 0,6, 0,5 ») : ses valeurs, et ses
    morceaux qui n'en sont pas (« 0,3,0,2 » : quatre nombres ou deux ?). Entre deux valeurs : une espace, « ; », « / »,
    ou une virgule suivie d'une espace."""
    out, bad = [], []
    for part in re.split(r'[\s;/]+', _AFTER.sub(' ', str(text or ''))):
        part = part[:-1] if len(part) > 1 and part[-1] == ',' else part
        if not part:
            continue
        v = plain_number(part)
        if v is None:
            bad.append(part)
        else:
            out.append(v)
    return out, bad
