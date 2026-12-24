"""Ce que la lecture des EPS (`postscript`) tire du fichier sans l'interpréter : les abrégés que son prologue définit,
et l'endroit où le dessin reprend après des données d'image.

Chaque logiciel nomme ses abrégés à sa façon : `W` vaut `clip` chez Cairo, `clip newpath` chez Poppler. `Prologue` lit
les définitions (`/W {clip newpath} def`, `/f/fill ldf`) et rend, pour un abrégé simple, la suite d'opérateurs
PostScript qu'il remplace. Une procédure plus compliquée n'est pas exécutée : on sait seulement ce qu'elle atteint
(`Effect`) — à coup sûr, ou sous condition.

Un EPS peut venir d'un inconnu : tout est borné. Chaque expression régulière est linéaire, même sur `<`, `(`, `\\`,
des espaces ou des chiffres répétés ; un abrégé développé a une longueur et une profondeur maximales ; ce qu'une
procédure atteint est calculé une fois pour toutes.
"""
from __future__ import annotations

import re
from typing import NamedTuple

# un texte peut en contenir d'autres entre parenthèses (quatre niveaux) ; hors d'un texte, `\(` reste dans son mot :
# sans cela, une parenthèse jamais fermée ferait relire toute la suite à chaque `\(`
_TEXT = rb'\((?:[^()\\]|\\.)*+\)'
for _ in range(3):
    _TEXT = rb'\((?:[^()\\]|\\.|' + _TEXT + rb')*+\)'
TOKEN = re.compile(rb'(?:[^\s\[\]{}()<>%\\]++|\\.)++|[\[\]{}]|%[^\r\n]*+|' + _TEXT + rb'|<~[^~]*+~\s*+>|<<?[^<>]*+>', re.S)

PAINT = frozenset(('fill', 'eofill', 'stroke', 'rectfill', 'rectstroke'))
BUILD = frozenset(('moveto', 'rmoveto', 'lineto', 'rlineto', 'curveto', 'rcurveto', 'arc', 'arcn', 'arct', 'arcto'))
SHOW = frozenset(('show', 'ashow', 'widthshow', 'awidthshow', 'xshow', 'yshow', 'xyshow', 'kshow', 'cshow', 'glyphshow',
                  'charpath'))
IMAGE = frozenset(('image', 'colorimage', 'imagemask'))
CLIP = frozenset(('clip', 'eoclip'))
_READ = frozenset(('currentfile', 'readstring', 'readhexstring'))
#: opérateurs sans opérande, et avec : un abrégé simple en a un seul de la seconde sorte
_PLAIN = frozenset(('closepath', 'fill', 'eofill', 'stroke', 'clip', 'eoclip', 'newpath', 'gsave', 'grestore'))
_TAKES = (BUILD - {'arct', 'arcto'}) | {'concat', 'translate', 'scale', 'rotate', 'rectfill', 'rectstroke', 'rectclip'}
#: réglages sans effet sur la forme des tracés
_STYLE = frozenset(('setlinewidth', 'setlinecap', 'setlinejoin', 'setmiterlimit', 'setdash', 'setflat', 'setgray',
                    'setrgbcolor', 'setcmykcolor', 'sethsbcolor', 'setoverprint', 'setstrokeadjust', 'true', 'false',
                    '[', ']'))
_NUMBER = re.compile(r'[-+]?(?:\d++(?:\.\d*+)?|\.\d++)(?:[eE][-+]?\d++)?')
_IMAGE_NAME = re.compile(r'(?i)image(?:mask)?$')         # doNimage, beginimage, cairo_image…

#: calculs qu'une procédure peut faire sur les nombres donnés avant elle (« /mm {2.83 mul} def »)
MATH = frozenset(('add', 'sub', 'mul', 'div', 'neg', 'abs', 'dup', 'exch', 'pop'))

#: un abrégé simple, une fois développé : nombre d'opérateurs et profondeur d'abrégés d'abrégés
MAX_OPS, MAX_DEPTH = 64, 32

#: les seuls mots dont on suit la présence dans les procédures, un bit chacun
_GROUPS = (PAINT, BUILD, SHOW, IMAGE, CLIP, _READ, frozenset(('newpath',)), frozenset(('shfill',)))
_BIT = {w: 1 << i for i, w in enumerate(sorted(frozenset().union(*_GROUPS)))}
_MASKS = tuple(sum(_BIT[w] for w in g) for g in _GROUPS)


class Effect(NamedTuple):
    """Les opérateurs suivis qu'une procédure atteint : tous ; sans les blocs `{…} if`, `{…} {…} ifelse` comptant pour
    ses deux branches ; à coup sûr, quel que soit le chemin."""
    all: frozenset
    likely: frozenset
    sure: frozenset


class _Node:
    """Un bloc `{…}` du prologue : ses mots suivis, les procédures qu'il appelle, ses blocs selon ce qui les exécute."""
    __slots__ = ('own', 'calls', 'run', 'loops', 'others', 'pairs', 'first')

    def __init__(self):
        self.own = 0
        self.calls: set[str] = set()
        self.run: list[_Node] = []                       # {…} exec
        self.loops: list[_Node] = []                     # {…} forall, repeat… : peut-être aucune fois
        self.others: list[_Node] = []                    # {…} if, /nom {…} def
        self.pairs: list[tuple[_Node, _Node]] = []       # {…} {…} ifelse
        self.first: _Node | None = None


def _meet(a: int, b: int) -> int:
    """Ce que deux branches font toutes les deux, à une variante près (`fill` ou `eofill`)."""
    return sum((a | b) & g for g in _MASKS if a & g and b & g)


class Prologue:
    """Les définitions lues dans `text` (le prologue, et le début du dessin quand il n'y a pas de prologue)."""

    def __init__(self, text: bytes):
        words: list[str] = []
        for m in TOKEN.finditer(text):
            t = m.group()
            if t[:1] == b'%':
                continue
            w = t.decode('latin-1')
            if w[0] == '/' and w.count('/') == 2 and w[1] != '/':      # /f/fill ldf
                words += ['/' + w.split('/')[1], '/' + w.split('/')[2]]
            else:
                words.append(w)
        self._words = words
        self._defs: dict[str, list[tuple[int, int]]] = {}
        self._close: dict[int, int] = {}                 # accolade ouvrante → fermante
        opened = []
        for i, w in enumerate(words):
            if w == '{':
                opened.append(i)
            elif w == '}' and opened:
                a = opened.pop()
                self._close[a] = i
                if a and words[a - 1][0] == '/' and len(words[a - 1]) > 1:
                    self._defs.setdefault(words[a - 1][1:], []).append((a + 1, i))
            elif (w in ('load', 'ldf', 'ldef') and i >= 2 and words[i - 1][0] == '/' and words[i - 2][0] == '/'
                  and len(words[i - 2]) > 1):
                words[i - 1] = words[i - 1][1:]          # « /cp /closepath ldf » : le nom vaut son corps
                self._defs.setdefault(words[i - 2][1:], []).append((i - 1, i))
        self._flat: dict[str, tuple[str, ...] | None] = {}
        self._over: set[str] = set()                     # abrégés trop longs ou trop profonds
        self.limited = False                             # l'un d'eux a servi
        self._known = {}
        self._calc: dict[str, tuple] = {}
        self._blocks: dict[int, _Node] | None = None
        self._masks: dict = {}                           # nom ou bloc → (tout, sans les « if », à coup sûr)
        self._effects: dict[str, Effect] = {}
        self._sets: dict[int, frozenset] = {}
        self._saves = any(self._of(n) == ('gsave',) for n in self._defs)

    def __contains__(self, name: str) -> bool:
        return name in self._defs

    # --- abrégés simples

    def simple(self, name: str) -> tuple[str, ...] | None:
        """Les opérateurs que l'abrégé remplace ; None s'il n'est pas défini, ou pas simple."""
        if name in self._known:
            return self._known[name]
        seq = self._of(name) if name in self._defs else None
        self.limited = self.limited or name in self._over
        # « T {grestore} » dont le gsave est dans une procédure qui n'est pas exécutée : l'état ne serait pas le sien
        if seq and not self._saves and seq.count('gsave') != seq.count('grestore'):
            seq = None
        self._known[name] = seq
        return seq

    def numeric(self, name: str) -> tuple:
        """Les nombres et les calculs (`MATH`) d'une procédure qui ne fait que calculer ; () sinon."""
        if name not in self._defs:
            return ()
        got = self._calc.get(name)
        if got is None:
            bodies = {tuple(w for w in self._words[a:b] if w != 'bind') if b - a <= MAX_OPS else ()
                      for a, b in self._defs[name]}
            words = bodies.pop() if len(bodies) == 1 else ()
            ok = any(w in MATH for w in words) and all(w in MATH or _NUMBER.fullmatch(w) for w in words)
            got = self._calc[name] = tuple(w if w in MATH else float(w) for w in words) if ok else ()
        return got

    def _of(self, name: str, depth: int = 0) -> tuple[str, ...] | None:
        if name in self._flat:
            return self._flat[name]
        self._flat[name] = None                          # une définition qui se cite elle-même
        if depth >= MAX_DEPTH:
            self._over.add(name)
            return None
        got = {self._body(name, a, b, depth) for a, b in self._defs[name]}
        self._flat[name] = got.pop() if len(got) == 1 else None         # définitions différentes : on ne sait pas
        return self._flat[name]

    def _body(self, name: str, a: int, b: int, depth: int) -> tuple[str, ...] | None:
        out: list[str] = []
        seen = takes = 0                                 # mots de `out` regardés ; ceux qui prennent des opérandes
        loose = False                                    # des nombres ou des réglages : pas avec une opérande
        for i in range(a, b):
            w = self._words[i]
            if w in _PLAIN or w in _TAKES:
                out.append(w)
            elif w == 'bind':
                continue
            elif w in _STYLE or _NUMBER.fullmatch(w):
                loose = True
            elif w in self._defs:
                sub = self._of(w, depth + 1)
                if w in self._over:
                    self._over.add(name)
                if sub is None:
                    return None
                out += sub
            else:
                return None
            while seen < len(out):
                takes += out[seen] in _TAKES
                seen += 1
            if takes > 1 or takes and loose:
                return None
            if len(out) > MAX_OPS:
                self._over.add(name)
                return None
        return tuple(out) or None

    # --- ce qu'une procédure atteint

    def effect(self, name: str) -> Effect:
        """Ce que fait la procédure `name`, celles qu'elle appelle comprises."""
        e = self._effects.get(name)
        if e is None:
            e = self._effects[name] = Effect(*map(self._words_of, self._mask(name)))
        return e

    def effect_of(self, proc: bytes) -> Effect:
        """Comme `effect`, pour une procédure écrite dans le dessin (`{… image} exec`) ; ses blocs intérieurs ne
        comptent pas pour sûrs."""
        every = likely = sure = depth = 0
        for m in TOKEN.finditer(proc):
            w = m.group().decode('latin-1')
            if w in ('{', '}'):
                depth += 1 if w == '{' else -1
            elif w[0] not in '%/({[<':
                a, b, c = self._mask(w) if w in self._defs else (0, 0, 0)
                own = _BIT.get(w, 0)
                every |= a | own
                if depth <= 0:
                    likely, sure = likely | b | own, sure | c | own
        return Effect(*map(self._words_of, (every, likely, sure)))

    def _words_of(self, mask: int) -> frozenset:
        if mask not in self._sets:
            self._sets[mask] = frozenset(w for w, b in _BIT.items() if mask & b)
        return self._sets[mask]

    def _graph(self) -> dict[int, _Node]:
        """Les blocs du prologue, par leur premier mot ; chaque mot n'est compté que dans le sien."""
        words, close, last = self._words, self._close, len(self._words) - 1
        blocks: dict[int, _Node] = {}
        ends = set(close.values())
        stack: list[_Node] = []
        for i, w in enumerate(words):
            if w == '{':
                if i not in close:
                    continue
                node = blocks[i + 1] = _Node()
                if stack:
                    up, e = stack[-1], close[i]
                    then = words[e + 1] if e < last else ''
                    if words[i - 1][0] == '/' or then == 'if':
                        up.others.append(node)
                    elif then == 'ifelse' and up.first is not None and words[i - 1] == '}':
                        up.pairs.append((up.first, node))
                    elif then == '{' and e + 1 in close and close[e + 1] < last and words[close[e + 1] + 1] == 'ifelse':
                        up.first = node
                    else:
                        (up.run if then in ('exec', 'stopped') else up.loops).append(node)
                stack.append(node)
            elif w == '}':
                if i in ends:
                    stack.pop()
            elif stack and w[0] not in '/({[<':
                stack[-1].own |= _BIT.get(w, 0)
                if w in self._defs:
                    stack[-1].calls.add(w)
        for spans in self._defs.values():                # « /f /fill ldf » : un bloc d'un seul mot
            for a, _ in spans:
                if a not in blocks:
                    node = blocks[a] = _Node()
                    node.own = _BIT.get(words[a], 0)
                    if words[a] in self._defs:
                        node.calls.add(words[a])
        return blocks

    def _after(self, node) -> list:
        if isinstance(node, str):
            return [self._blocks[a] for a, _ in self._defs[node]]
        return [*node.calls, *node.run, *node.loops, *node.others, *(n for p in node.pairs for n in p)]

    def _mask(self, root: str) -> tuple[int, int, int]:
        """(tout, sans les « if », à coup sûr) ; chaque procédure est calculée une fois, après celles qu'elle appelle.
        Celles qui s'appellent en rond sont réunies (composantes fortement connexes, algorithme de Tarjan)."""
        if self._blocks is None:
            self._blocks = self._graph()
        done = self._masks
        if root in done:
            return done[root]
        num, low = {root: 0}, {root: 0}
        path, todo = [root], [(root, iter(self._after(root)))]
        while todo:
            v, after = todo[-1]
            for w in after:
                if w in done:
                    continue
                if w not in num:
                    num[w] = low[w] = len(num)
                    path.append(w)
                    todo.append((w, iter(self._after(w))))
                    break
                low[v] = min(low[v], num[w])
            else:
                todo.pop()
                if todo:
                    low[todo[-1][0]] = min(low[todo[-1][0]], low[v])
                if low[v] == num[v]:
                    i = len(path) - 1
                    while path[i] is not v:
                        i -= 1
                    ring = path[i:]
                    del path[i:]
                    done.update(zip(ring, [self._combine(n) for n in ring]))
                    if len(ring) > 1:
                        self._around(ring)
        return done[root]

    def _around(self, ring: list) -> None:
        """Des procédures qui s'appellent en rond : chacune atteint tout ce qu'atteignent les autres ; ne reste sûr que
        ce que chacune fait sans les autres."""
        done, every = self._masks, 0
        for n in ring:
            every |= done[n][0]
        for _ in range(8):
            before = [done[n] for n in ring]
            for n, (_, likely, sure) in zip(ring, before):
                done[n] = (every, likely | self._combine(n)[1], sure)
            if before == [done[n] for n in ring]:
                return
        likely = 0                                       # un rond démesuré : sans finesse
        for n in ring:
            likely |= done[n][1]
        for n in ring:
            done[n] = (every, likely, done[n][2])

    def _combine(self, node) -> tuple[int, int, int]:
        done, none = self._masks, (0, 0, 0)
        every = likely = sure = 0
        if isinstance(node, str):
            for i, sub in enumerate(self._after(node)):  # défini plusieurs fois : sûr, ce que toutes les versions font
                a, b, c = done.get(sub, none)
                every, likely, sure = every | a, likely | b, _meet(sure, c) if i else c
            return every, likely, sure
        every = likely = sure = node.own
        for sub in (*node.calls, *node.run):
            a, b, c = done.get(sub, none)
            every, likely, sure = every | a, likely | b, sure | c
        for sub in node.loops:
            a, b, _ = done.get(sub, none)
            every, likely = every | a, likely | b
        for sub in node.others:
            every |= done.get(sub, none)[0]
        for one, two in node.pairs:
            x, y = done.get(one, none), done.get(two, none)
            every, likely, sure = every | x[0] | y[0], likely | x[1] | y[1], sure | _meet(x[2], y[2])
        return every, likely, sure

    def is_image(self, name: str) -> bool:
        return (name in IMAGE or bool(_IMAGE_NAME.search(name))
                or bool(name in self._defs and self.effect(name).all & IMAGE))

    def reads_file(self, name: str) -> bool:
        return name in self._defs and bool(self.effect(name).all & _READ)


# --- données d'image -------------------------------------------------------------

_BLOCK = re.compile(rb'%%Begin(Data|Binary)(?::[ \t]*+(\d+)?[ \t]*+(\S+)?[ \t]*+(\S+)?)?[^\r\n]*+(?:\r\n|\r|\n|$)')
_BLOCK_END = {b'Data': re.compile(rb'%%EndData'), b'Binary': re.compile(rb'%%EndBinary')}
_SPACE = re.compile(rb'\s*+')
_LINE = re.compile(rb'[^\r\n]{0,400}')
_HEX = re.compile(rb'(?:[0-9A-Fa-f]{12,}+\s*+)++(?:[0-9A-Fa-f]*+\s*+>)?')
#: fin de la base 85, et ce qui n'en est pas : un autre caractère, une espace au milieu d'une ligne, un « ~ » isolé
_A85_END = re.compile(rb'~\s*+>')
_A85_BAD = re.compile(rb'[^!-uz~\s]|[!-uz][ \t]++(?=[!-uz])|~(?!\s*+>)')
_REAL = rb'[-+]?(?:\d++(?:\.\d*+)?|\.\d++)'
_WORD = re.compile(_REAL + rb'(?:[eE][-+]?\d++)?|/?[A-Za-z_@*][\w*@.]{0,30}|/\d+|[\[\]{}]+|<<|>>')
_READABLE = rb'[\x09\x0a\x0d\x20-\x7e]'
#: reprise après des données illisibles : une ligne qui ferme l'état, la page ou le bloc, suivie de texte lisible
_RESUME = re.compile(rb'(?<=[\r\n])(?=(?:(?:grestore|grestoreall|restore|showpage|end|Q)[ \t]*+[\r\n]|'
                     rb'(?:grestore|showpage|gsave|newpath)\s|%%[A-Z][A-Za-z]{3,20}|'
                     rb'[ \t]*+(?:' + _REAL + rb'[ \t]++){1,6}[A-Za-z]{1,12}\s)'
                     rb'(?:' + _READABLE + rb'{24}|' + _READABLE + rb'{0,24}$))')
#: fin d'une image BI … ID … EI : « EI » peut se lire par hasard dans les données, pas suivi de texte lisible
_INLINE_END = re.compile(rb'\sEI(?=\s(?:' + _READABLE + rb'{16}|' + _READABLE + rb'{0,16}$))')
_CONTROL = re.compile(rb'[\x00-\x08\x0e-\x1f\x7f]|(%%Begin)')


class DataSkipper:
    """Où reprendre après les données d'une image, dans `body`. Chaque réponse est (place, sûr) ; pas sûr : des données
    qu'on ne sait pas lire ont été sautées jusqu'à la première ligne reconnue, ou jusqu'à la fin."""

    def __init__(self, body: bytes):
        self.body = body
        self._seen: dict = {}                            # motif → (cherché depuis, trouvé)
        self._last_begin: dict[int, int] = {}            # marque de fin → dernier %%Begin… avant elle
        self._lines = 2_000_000                          # lignes qu'on accepte encore de compter
        self._reread = 4 * len(body) + 1_000_000         # octets qu'on accepte encore de relire

    def _next(self, pattern, at: int):
        """`pattern` à partir de `at` : une recherche allée loin, ou sans résultat, sert aux suivantes."""
        since, m = self._seen.get(pattern, (at + 1, None))
        if since > at or m is not None and m.start() < at:
            m = pattern.search(self.body, at)
            self._seen[pattern] = (at, m)
        return m

    def _resume(self, at: int) -> tuple[int, bool]:
        m = self._next(_RESUME, at)
        return (m.start() if m else len(self.body)), False

    def block(self, at: int) -> tuple[int, bool] | None:
        """Fin du bloc %%BeginData ou %%BeginBinary écrit en `at` : sa marque de fin, sinon la taille annoncée."""
        m = _BLOCK.match(self.body, at)
        if not m:
            return None
        kind, count, start = m.group(1), int((m.group(2) or b'0')[:12]), m.end()
        stop = None
        if count and (m.group(4) or b'').lower() == b'lines':
            stop = start
            for _ in range(min(count, self._lines)):
                self._lines -= 1
                stop = self.body.find(b'\n', stop) + 1
                if not stop:
                    stop = None
                    break
            if not self._lines:
                stop = None
        elif count and start + count <= len(self.body):
            stop = start + count
        mark = self._next(_BLOCK_END[kind], start)
        if mark is None:
            return None if stop is None else (stop, True)
        end = mark.start()
        if stop is None or stop >= end:
            return end, True
        if end not in self._last_begin:
            self._last_begin[end] = max(self.body.rfind(b'%%BeginData', start, end),
                                        self.body.rfind(b'%%BeginBinary', start, end))
        if self._last_begin[end] >= stop:                # la marque d'un autre bloc
            return stop, True
        if end - stop > 64:                              # la marque est loin de la taille annoncée : du dessin avant ?
            self._reread -= end - stop
            if self._reread < 0:
                return end, False
            m = _RESUME.search(self.body, max(start, stop - 1), end)
            if m:
                return m.start(), False
        return end, True

    def _looks_ps(self, at: int) -> bool:
        line = _LINE.match(self.body, at).group()
        m = _CONTROL.search(self.body, at, at + max(200, len(line)))
        if m and not m.group(1):
            return False
        if line[:1] == b'%':
            return line[:2] != b'%%' or line[2:3].isalpha()
        if line.count(b'(') != line.count(b')'):
            return False
        return all(_WORD.fullmatch(w) or b'(' in w or b')' in w or w[:1] == b'<' and w[-1:] == b'>'
                   for m in list(TOKEN.finditer(line))[:8] for w in (m.group(),)) and b'~' not in line

    def inline(self, at: int) -> tuple[int, bool]:
        """Fin d'une image écrite dans le dessin à la façon du PDF (BI … ID données EI), après `ID`."""
        m = self._next(_INLINE_END, at)
        return (m.end(), True) if m else self._resume(at)

    def after_image(self, at: int) -> tuple[int, bool]:
        """Après un opérateur d'image qui finit en `at`."""
        body = self.body
        p = _SPACE.match(body, at).end()
        if p >= len(body):
            return at, True
        end = self.block(p)
        if end is not None:                              # données annoncées après l'opérateur
            return end
        m = _HEX.match(body, p)
        if m:
            return m.end(), True
        if self._looks_ps(p):                            # l'image avait ses données dans une chaîne
            return at, True
        m = self._next(_A85_END, p)
        if m:
            bad = self._next(_A85_BAD, p + 2 * (body[p:p + 2] == b'<~'))
            if bad is None or bad.start() >= m.start():
                return m.end(), True
        return self._resume(p)
