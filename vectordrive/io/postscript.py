"""EPS, PostScript et Illustrator ancien (AI ≤ 8) : lecture et écriture.

Lecture reprise de TauDrive (`engrave/vecimport.read_postscript`, même
auteur), adaptée pour **garder les Bézier** au lieu de les aplatir :

* en-tête binaire DOS des EPS Windows retiré ;
* lecture après le prologue (`%%EndProlog`, `%%EndSetup`…) : le prologue
  définit des procédures qu'il serait vain d'interpréter ;
* opérateurs de tracé PostScript et abrégés Illustrator (m, l/L, c/C,
  v/V, y/Y, h, f/F, s/S, b/B, n/N…), matrice (concat, cm, scale,
  translate), gsave/grestore (matrice, couleurs et tracé en cours) ; blocs `{…}` sautés ; un abrégé que le
  prologue du fichier définit simplement vaut ce qu'il définit (`ps_prologue`) ;
* les calculs simples (`10 2 mul`, `20 dup`, `/x 20 def`, `/mm {2.83 mul} def`) sont faits ; boucles, conditions et
  procédures ne sont pas exécutées ;
* un détourage n'est pas dessiné et n'est pas appliqué ; le tracé qui le suit, lui, est dessiné, et un tracé qui
  sert à la fois de détourage et de forme peinte aussi ;
* textes vifs, images, dégradés et dessins faits par une procédure du fichier ne sont pas repris : le compte rendu
  le dit ;
* un tracé rempli (f, F, b, B, fill, eofill…) est une surface : ses contours sont
  fermés, comme le fait le remplissage lui-même.

Écriture : EPS 3.0 en points, une couleur de trait par outil.
"""
from __future__ import annotations

import math
import pathlib
import re
import struct

from ..core import memory
from ..core.document import Document, Group, Layer, Shape
from ..core.geom import Affine, Conic, Contour, Cubic, Line, Path, PathBuilder, arc_conics, close_returning, dist
from ..i18n import tr
from . import flux_native
from .colors import from_operands
from .ps_prologue import BUILD, CLIP, IMAGE, PAINT, SHOW, TOKEN, DataSkipper, Effect, Prologue

PT_MM = 25.4 / 72.0

_PS_PATH = {'m': 2, 'mo': 2, 'moveto': 2, 'l': 2, 'L': 2, 'li': 2, 'lineto': 2,
            'c': 6, 'C': 6, 'cv': 6, 'curveto': 6, 'v': 4, 'V': 4, 'y': 4, 'Y': 4,
            'rmoveto': 2, 'rlineto': 2, 'rcurveto': 6, 're': 4, 'arc': 5, 'arcn': 5,
            'arct': 5, 'arcto': 5}
_PS_END = {'f', 'F', 'ef', 'eof', 's', 'S', 'b', 'B', 'n', 'N', '@', 'fill', 'stroke',
           'eofill', 'closepath_stroke', 'sf', 'ef*', 'f*', 'B*', 'b*'}
#: opérateurs qui peignent une surface : le remplissage ferme alors chaque tracé de lui-même
_PS_FILL = ('f', 'F', 'fill', 'eofill', 'f*', 'b', 'B', 'ef', 'eof', 'ef*', 'b*', 'B*')
#: détourage qui garde le tracé : celui-ci peut encore être peint (`clip stroke`, `W f`), ou jeté (`W n`)
_PS_CLIP = ('clip', 'eoclip', 'W', 'W*')
#: détourage qui vide le tracé : `rectclip`, et les abrégés du prologue d'Illustrator 9 et plus (`clip newpath`)
_PS_CLIP_NEWPATH = ('clp', 'eclp', 'clp_npth', 'eoclp_npth', 'rectclip')
#: abrégés d'Illustrator pour les textes et les images, pas repris : comptés pour le compte rendu
_PS_SHOW = ('sh', 'xsh')
_PS_IMAGE = (*IMAGE, 'img', 'XI')
#: ce qui exécute une procédure écrite dans le dessin : `{…} exec`, `{…} if`, `{…} repeat`
_PS_RUN = ('exec', 'stopped', 'if', 'ifelse', 'repeat', 'for', 'forall', 'loop')
#: les mots que `_operator` connaît : lus ainsi quand le prologue ne les définit pas, ou pas simplement
_BUILTIN = frozenset((*_PS_PATH, *_PS_END, *_PS_CLIP, *_PS_CLIP_NEWPATH, *SHOW, *_PS_SHOW, *_PS_IMAGE, *PAINT, 'shfill',
                      'def', 'put', 'print', 'pdfmark', 'To', 'TO', 'gsave', 'q', 'save', 'grestore', 'Q', 'restore',
                      'setrgbcolor', 'setgray', 'setcmykcolor', 'K', 'k', 'G', 'g', 'XA', 'Xa', 'ct', 'concat', 'cm',
                      'matrix', 'currentmatrix', 'setmatrix', 'scale', 'translate', 'rotate', 'np', 'newpath', 'cp',
                      'closepath', 'h', 'H', 'showpage', 'initgraphics', 'grestoreall'))
#: calculs sur les nombres en attente : ce qu'il en faut
_PS_MATH = {'add': 2, 'sub': 2, 'mul': 2, 'div': 2, 'exch': 2, 'neg': 1, 'abs': 1, 'dup': 1, 'pop': 1}
#: ce qui place ou agrandit la suite
_PS_PLACE = ('scale', 'translate', 'rotate', 'concat')
#: une valeur nommée par le prologue, seule sur sa ligne : « /marge 20 def »
_PS_VALUE = re.compile(rb'^[ \t]*+/([^\s/\[\]{}()<>%]+)[ \t]+([-+]?(?:\d++(?:\.\d*+)?|\.\d++))[ \t]+def\b', re.M)
_PS_BODY = ('%%EndPageSetup', '%%EndSetup', '%%EndProlog')


class PostScriptError(ValueError):
    pass


def postscript_section(raw: bytes) -> bytes:
    """Partie PostScript d'un EPS (en-tête binaire DOS retiré)."""
    if raw[:4] == b'\xc5\xd0\xd3\xc6':
        start, length = struct.unpack('<II', raw[4:12])
        if 0 < start < len(raw):
            return raw[start:start + length] if length else raw[start:]
    return raw


def _closed_surface(p: Path) -> Path:
    """Les contours d'une surface peinte, fermés (un trait droit seul reste un trait)."""
    out = []
    for c in p.contours:
        segs = list(c.segments)
        if c.closed or not segs or (len(segs) == 1 and isinstance(segs[0], Line)):
            out.append(c)
            continue
        if dist(c.end, c.start) > 1e-9:
            segs.append(Line(c.end, c.start))
        out.append(Contour(segs, True))
    return Path(out)


#: segments recopiés ou repeints au plus : au-delà (fichier piégé), la lecture s'arrête et le dessin déjà lu est gardé
_MAX_WORK = 20_000_000


class _TooMuch(Exception):
    """Borne de travail atteinte."""


def _first(b: PathBuilder | None):
    """Le premier segment du dernier contour en cours : il reconnaît ce contour, même repris après un grestore."""
    if b is None:
        return None
    return b._cur[0] if b._cur else b.contours[-1].segments[0] if b.contours else None


def _copy(b: PathBuilder) -> PathBuilder:
    """Le tracé en cours à part : ce qui est ajouté entre gsave et grestore ne reste pas dehors."""
    c = PathBuilder(b.matrix)
    c.contours, c._cur, c._start, c._pos = list(b.contours), list(b._cur), b._start, b._pos
    return c


def _points(s) -> tuple:
    return (s.p0, s.p1) if isinstance(s, Line) else (s.p0, s.p1, s.p2) if isinstance(s, Conic) else (s.p0, s.p1, s.p2,
                                                                                                    s.p3)


def _same(a, b) -> bool:
    """Le même segment, dans le même sens, à un micron près."""
    return a is b or type(a) is type(b) and all(dist(p, q) < 1e-3 for p, q in zip(_points(a), _points(b)))


def _same_side(a, b) -> bool:
    """Deux traits droits confondus, dans un sens ou dans l'autre."""
    return isinstance(a, Line) and isinstance(b, Line) and (_same(a, b) or _same(a, Line(b.p1, b.p0)))


def _common(a: list, b: list) -> int:
    """Combien de segments `a` et `b` ont en commun depuis le départ."""
    low, high = 0, min(len(a), len(b))
    while low < high:                                    # deux copies d'un même tracé partagent leurs premiers segments
        mid = (low + high + 1) // 2
        low, high = (mid, high) if a[mid - 1] is b[mid - 1] else (low, mid - 1)
    while low < len(a) and low < len(b) and _same(a[low], b[low]):
        low += 1
    return low


class _Drawn:
    """Un contour peint : sa place dans sa forme, pour le compléter si le même tracé est repeint prolongé ou fermé ;
    `others` : ce qui en a été peint d'autre (des suites différentes du même début)."""
    __slots__ = ('first', 'shape', 'index', 'surface', 'others')

    def __init__(self, first, shape, index, surface, others):
        self.first, self.shape, self.index, self.surface, self.others = first, shape, index, surface, others


class _Flaw:
    """Ce qu'on ne sait pas du tracé en cours : il lui manque un morceau (`gap`), une procédure l'a peut-être peint
    (`maybe`). Dit une seule fois (`told`), quand le tracé est peint, ou jeté."""
    __slots__ = ('gap', 'maybe', 'told')

    def __init__(self, gap, maybe):
        self.gap, self.maybe, self.told = gap, maybe, False


class _State:
    def __init__(self):
        self.ctm = Affine()
        self.stack: list[tuple] = []
        self.saves: list[int] = []                       # hauteurs de la pile après chaque save
        self.shapes: list[tuple] = []                    # (couleur, contours)
        self.b: PathBuilder | None = None
        self.shared = False                              # `b` est aussi dans la pile : à copier avant d'y toucher
        self.b_ctm = self.ctm                            # matrice du tracé en cours
        self.images = self.texts = self.shades = self.unread = 0         # ignorés, dits dans le compte rendu
        self.lost = False                                # données sautées sans savoir où elles finissent
        self.work = 0                                    # segments recopiés ou repeints
        self.flaw: _Flaw | None = None
        self.astray = False                              # point courant posé par une procédure non lue
        self.emptied = False                             # tracé jeté par une procédure, sans en être sûr
        self.string = False                              # un texte attend son opérateur
        self.object = False                              # dans un objet texte d'Illustrator ≤ 8 (To … TO)
        self.clip = False                                # le tracé en cours sert de détourage
        self.page_ops = False                            # `re` vu : opérateurs du PDF, où `n` jette le tracé
        self.paint = [None, None]                        # couleurs du trait et du fond
        self.drawn: dict[int, _Drawn] = {}               # contours déjà peints, qu'un grestore peut rendre
        self.clips: dict = {}                            # contours qui ont servi de détourage, de même
        self.kept: list[Affine] = []                     # matrices retenues (currentmatrix)
        self.named: dict[str, Affine] = {}               # « /nom matrix currentmatrix def »
        self.literal = ''
        self.numbers: dict[str, float] = {}              # « /x 20 def »
        self.space = ''                                  # couleurs de setcolor : DeviceRGB…
        self.adrift = False                              # échelle ou place qu'on n'a pas su lire (dit)
        self.array = 0                                   # nombres du dernier tableau, en haut des opérandes

    def compute(self, text: str, stack: list[float]) -> bool:
        """Un calcul simple sur les nombres en attente, ou le nom de l'un d'eux ; faux : `text` est autre chose."""
        if self.string or self.array:                    # un texte ou un tableau attend aussi : on ne sait plus lequel
            return False
        if text in self.numbers:
            stack.append(self.numbers[text])
            return True
        need = _PS_MATH.get(text)
        if need is None or len(stack) < need:
            return False
        b = stack.pop()
        if need == 2:
            a = stack.pop()
            if text == 'div' and not b:
                return False
            stack += (b, a) if text == 'exch' else \
                (a + b if text == 'add' else a - b if text == 'sub' else a * b if text == 'mul' else a / b,)
        elif text != 'pop':
            stack += (b, b) if text == 'dup' else (-b if text == 'neg' else abs(b),)
        return True

    def lose_place(self):
        """Une échelle ou un déplacement dont les nombres viennent d'un calcul non fait : dit une fois."""
        self.unread += not self.adrift
        self.adrift = True

    def spend(self, n: int):
        self.work += n
        if self.work > _MAX_WORK:
            raise _TooMuch

    def own(self) -> PathBuilder:
        """Le tracé en cours, à soi : `gsave` ne le recopie pas, seul le premier changement le fait."""
        if self.shared:
            self.spend(len(self.b.contours) + len(self.b._cur))
            self.b, self.shared = _copy(self.b), False
        return self.b

    def builder(self) -> PathBuilder:
        if self.b is None:
            self.b, self.shared = PathBuilder(Affine.scaling(PT_MM) @ self.ctm), False
            self.emptied = False
        elif self.b_ctm is not self.ctm:                 # matrice changée en cours de tracé : la suite la suit, le
            b, m = self.own(), Affine.scaling(PT_MM) @ self.ctm                          # début reste où il est
            if m != b.matrix and b.position is not None:
                try:
                    back = m.inverse() @ b.matrix
                except ZeroDivisionError:
                    return b
                b._pos, b._start = back.apply(b._pos), back.apply(b._start)
            b.matrix = m
        self.b_ctm = self.ctm
        return self.own() if self.shared else self.b

    def save(self):
        self.stack.append((self.ctm, list(self.paint), self.b, self.b_ctm, self.clip, self.shared, self.flaw,
                           self.astray))
        self.shared = self.b is not None

    def restore(self):
        if self.stack:
            (self.ctm, self.paint[:], self.b, self.b_ctm, self.clip, self.shared, self.flaw,
             self.astray) = self.stack.pop()
            self.emptied = False

    def clipped(self):
        first = _first(self.b)
        if first is not None:
            self.clips[id(first)] = first
        self.clip = True

    def mark(self, gap: bool = False, maybe: bool = False):
        f = self.flaw
        self.flaw = _Flaw(gap or bool(f and f.gap), maybe or bool(f and f.maybe))

    def tell(self, gap: bool):
        """Le tracé qui finit est peint (`gap` : il y manquait un morceau) ou jeté (il était peut-être à peindre)."""
        f = self.flaw
        if f is not None and not f.told and (f.gap if gap else f.maybe):
            f.told = True
            self.unread += 1

    def end(self, keep: bool = True, op: str = ''):
        b, self.b, clip, self.clip = self.b, None, self.clip, False
        self.shared = self.astray = False
        thrown = not keep or op in ('', 'n', 'N') and (clip or b is not None and id(_first(b)) in self.clips)
        self.tell(not thrown)                            # un détourage seul : jamais gravé
        self.flaw = None
        if thrown:
            return
        if b is None:
            self.unread += self.emptied and op not in ('', 'n', 'N')
            self.emptied = False
            return
        surface = op in _PS_FILL
        new: list[Contour] = []
        others = []
        # un grestore rend un tracé déjà peint (gsave fill grestore stroke) : ses contours ne se gravent pas deux fois ;
        # ceux d'avant le dernier déjà peint l'ont été avec lui
        for i in range(len(b.contours) - (not b._cur), -1, -1):
            c = b.contours[i] if i < len(b.contours) else Contour(list(b._cur), False)
            self.spend(len(c.segments))
            was = self.drawn.get(id(c.segments[0]))
            # tiré jusqu'à son départ, sans closepath : fermé aussi
            c = (_closed_surface if surface else close_returning)(Path([c])).contours[0]
            if was is None:
                new.append(c)
                others.append([])
                continue
            if self.complete(was, c, surface):
                new.append(c)                            # deux surfaces de tours différents
                others.append([was.shape[was.index].segments, *was.others][:8])
            if was.surface or not surface:
                break
            was.surface = True
        if not new:
            return
        new.reverse()
        others.reverse()
        fill_only = op in ('f', 'F', 'fill', 'eofill', 'f*')
        self.shapes.append(((self.paint[1] if fill_only else self.paint[0]) or self.paint[0] or self.paint[1], new))
        for i, c in enumerate(new):
            first = c.segments[0]
            self.drawn[id(first)] = _Drawn(first, new, i, surface, others[i])

    def complete(self, was: _Drawn, c: Contour, surface: bool) -> bool:
        """Ajoute au dessin ce que `c`, repeint, a de plus que ce qui en a déjà été peint ; vrai si c'est une surface
        d'un autre tour, à écrire en entier."""
        old, segs = was.shape[was.index], c.segments
        k = _common(old.segments, segs)
        if k == len(old.segments) and not old.closed:    # prolongé ou fermé : à sa place
            was.shape[was.index] = c
            return False
        if (k == len(segs) and c.closed and len(old.segments) == k + 2 and dist(old.segments[k].start, c.start) < 1e-3
                and _same_side(*old.segments[k:])):
            was.shape[was.index] = c                     # un cercle rempli avec un trait jusqu'à son centre, puis tiré
            return False                                 # seul : le cercle seul
        done = max((k, *(_common(o, segs) for o in was.others)))
        rest = segs[done:]
        while rest and isinstance(rest[-1], Line) and dist(rest[-1].p0, rest[-1].p1) < 1e-3:
            rest.pop()
        if rest and c.closed and any(_same_side(rest[-1], s) for s in old.segments[k:]):
            rest.pop()                                   # ce côté est déjà dans la forme
        if not rest:
            return False
        if surface and was.surface:
            return True
        was.others = was.others[-7:] + [segs]
        self.shapes.append((self.paint[0] or self.paint[1], [Contour(rest, False)]))
        return False

    def items(self) -> list[Shape]:
        out = []
        for color, contours in self.shapes:
            sh = Shape(path=Path(contours))
            sh.extra['_color'] = color
            out.append(sh)
        return out


@memory.bulk()                                           # des centaines de milliers de segments neufs (23/12)
def read_bytes(raw: bytes) -> tuple[list[Shape], list[str]]:
    ps = postscript_section(raw)
    if not ps.lstrip()[:2] == b'%!':
        raise PostScriptError('ce n\'est pas un fichier PostScript')
    start = 0
    for mark in _PS_BODY:
        i = ps.find(mark.encode('latin-1'))
        if i >= 0:
            start = max(start, i + len(mark))
    st = _State()
    st.numbers = _named_values(ps[:start])
    prologue = Prologue(ps[:start + 65536])
    stopped = cut = False
    try:
        reader = _Reader(st, ps[start:], prologue)
        reader.run()
        # ces marques finissent le dessin (Illustrator écrit ses données à lui après elles) ; elles manquent parfois à
        # un fichier entier : il faut aussi qu'il s'arrête au milieu d'une instruction, d'un tracé ou d'un gsave
        cut = (reader.pending or st.stack or st.b is not None or b'%%Creator: VectorDrive' in ps[:1024]) \
            and b'showpage' not in ps[-65536:] and ps.find(b'%%EOF', start) < 0 and ps.find(b'%%Trailer', start) < 0
        st.end()
    except _TooMuch:
        stopped = True
    report = []
    if cut:
        from . import file_check
        if not (st.shapes or st.texts or st.images):
            raise file_check.incomplete()
        report.append(file_check.cut_note())
    if stopped or prologue.limited:
        report.append(tr('fichier trop complexe, lu en partie : à comparer avec l’original'))
    if st.texts:
        report.append(tr('{0} texte(s) vif(s) ignoré(s) : à vectoriser dans le logiciel d’origine, puis à '
                         'réenregistrer').format(st.texts))
    if st.lost:
        report.append(tr('données d’image non reconnues : un tracé écrit après l’image a pu être perdu, à comparer '
                         'avec l’original'))
    if st.unread:
        report.append(tr('{0} tracé(s) fait(s) par une procédure du fichier, non lu(s) ou incomplet(s) : à comparer '
                         'avec l’original').format(st.unread))
    if st.images:
        report.append(tr('{0} image(s) matricielle(s) ignorée(s)').format(st.images))
    if st.shades:
        report.append(tr('{0} dégradé(s) ignoré(s)').format(st.shades))
    return st.items(), report


def _named_values(head: bytes) -> dict:
    """Les nombres que le prologue nomme, hors de ses procédures."""
    out, at, depth = {}, 0, 0
    for m in _PS_VALUE.finditer(head):
        depth += head.count(b'{', at, m.start()) - head.count(b'}', at, m.start())
        at = m.start()
        if depth == 0:
            out[m.group(1).decode('latin-1')] = float(m.group(2))
    return out


class _Reader:
    """Lit les opérateurs du dessin ; les données d'image sont sautées (une accolade isolée y ferait sauter toute la
    suite), les abrégés simples du prologue sont remplacés par ce qu'ils valent."""

    def __init__(self, st: _State, body: bytes, prologue: Prologue):
        self.st, self.body, self.prologue = st, body, prologue
        self.skipper = DataSkipper(body)
        self.inline = False                              # entre BI et ID
        self.block = (0, True)                           # fin du bloc %%BeginData en cours ; est-elle sûre ?
        self.pending = False                             # fini au milieu d'une instruction
        self.proc = (0, 0)                               # dernière procédure écrite dans le dessin
        self.kinds: dict[str, int] = {}                  # mots de tracé rencontrés (`flux_native.PS_KINDS`)…
        self.words = None                                # … prêts pour le moteur natif

    def run(self) -> None:
        pos: int | None = 0
        while pos is not None:
            pos = self.scan(pos)

    def scan(self, start: int) -> int | None:
        """Lit depuis `start` ; rend où reprendre après des données d'image, None à la fin."""
        st, prologue = self.st, self.prologue
        stack: list[float] = []
        array: list[float] | None = None
        depth = opened = named = 0
        for m in TOKEN.finditer(self.body, start):
            tok = m.group()
            if tok[:1] == b'%':
                if tok[:7] == b'%%Begin' and not depth:
                    self.block = self.skipper.block(m.start()) or self.block
                continue
            if tok == b'{':
                if not depth:
                    opened = m.end()
                depth += 1
                continue
            if tok == b'}':
                depth = max(0, depth - 1)
                if not depth:
                    self.proc = (opened, m.start())
                continue
            if depth:
                continue
            if tok == b'[':
                array = []
                continue
            if tok == b']':
                stack += array or []
                st.array = len(array or [])
                array = None
                continue
            if tok[:1] in b'(<':
                if tok[:2] != b'<<' and tok[1:-1].strip():
                    st.string = True
                    named = len(stack)
                continue
            text = tok.decode('latin-1')
            try:
                num = float(text)
            except ValueError:
                num = None
            if num is not None and -1e300 < num < 1e300:         # « inf » et « nan » sont des mots
                if array is not None:
                    array.append(num)
                    continue
                stack.append(num)
                if st.array:
                    st.array = 0
                if len(stack) > 64:
                    del stack[:-64]
                continue
            if text == 'ID' and self.inline:
                st.images += 1
                self.inline = False
                pos, sure = self.skipper.inline(m.end())
                st.lost = st.lost or not sure
                return pos
            self.inline = text == 'BI' or self.inline and text[0] == '/'
            if self.image(text, m.start()):
                st.images += 1
                st.string = False
                pos, sure = self.block if m.end() < self.block[0] else self.skipper.after_image(m.end())
                st.lost = st.lost or not sure
                if pos > m.end():
                    return pos
                stack.clear()
                continue
            if st.compute(text, stack):
                continue
            if text in ('x', 'X') and st.string and len(stack) == 5 and named == 4:    # Illustrator : « c m j n (nom)
                # teinte x », une encre nommée
                st.paint[text == 'x'] = from_operands([v * (1.0 - stack[-1]) for v in stack[-5:-1]])
                st.string = False
                stack.clear()
                continue
            calc = prologue.numeric(text)                # « /mm {2.83 mul} def » : 10 mm 20 mm moveto
            if calc:
                for w in calc:
                    if isinstance(w, float):
                        stack.append(w)
                    elif not st.compute(w, stack):
                        stack.clear()
                continue
            seq = prologue.simple(text) if text not in ('n', 'N') else None
            if seq:
                for op in seq:
                    _operator(st, op, stack)
                if len(seq) == 1 and seq[0] in flux_native.PS_KINDS:
                    pos = self.follow(text, seq[0], m.end())
                    if pos > m.end():
                        return pos
            elif text not in prologue:
                _operator(st, text, stack)
                if text in flux_native.PS_KINDS:
                    pos = self.follow(text, text, m.end())
                    if pos > m.end():
                        return pos
            elif text not in _BUILTIN:
                self.procedure(prologue.effect(text), stack)
            elif text in _PS_CLIP and _empties(prologue.effect(text)):
                self.procedure(prologue.effect(text), stack)
            else:
                _operator(st, text, stack)
        self.pending = bool(stack or array or depth)
        return None

    def follow(self, word: str, op: str, at: int) -> int:
        """Après `word`, qui vaut l'opérateur de tracé `op` : le mot est retenu ; s'il commence un contour, le moteur
        natif suit la suite du tracé, tant qu'elle n'a que des nombres et des mots déjà retenus. Rend où reprendre."""
        if word not in self.kinds:
            self.kinds[word] = flux_native.PS_KINDS[op]
            self.words = flux_native.ps_words(self.kinds)
        st = self.st
        if self.words is None or self.kinds[word] != 0 or at < self.block[0]:
            return at
        if st.shared or st.astray or st.b_ctm is not st.ctm:     # « 5 moveto », sans effet : le tracé n'est pas prêt
            return at
        return flux_native.ps_follow(self.words, self.body, at, st.b)

    def image(self, text: str, at: int) -> bool:
        """`text` pose-t-il une image : opérateur, abrégé (`doNimage`, `cairo_image`) ou `{… image} exec` ?"""
        if text[0] == '/' or text in _BUILTIN and text not in _PS_IMAGE:
            return False
        if text in _PS_RUN and self.proc[1] > self.proc[0]:
            (a, b), self.proc = self.proc, (0, 0)
            if self.body[b + 1:at].strip():
                return False
            effect = self.prologue.effect_of(self.body[a:b])
            if not effect.all & IMAGE and text not in ('if', 'ifelse'):
                self.procedure(effect, [])
            elif effect.all & BUILD and effect.all & PAINT:                  # un dessin sous condition : pas lu
                self.st.unread += 1
            return bool(effect.all & IMAGE)
        if text in _PS_IMAGE or self.prologue.is_image(text):
            return True
        return at < self.block[0] and self.prologue.reads_file(text)     # bloc de données lu par une procédure

    def procedure(self, effect: Effect, stack: list[float]) -> None:
        """Une procédure trop compliquée pour être remplacée : elle peint le tracé en cours, le jette, ou fait son
        propre dessin, qu'on ne lit pas mais qu'on compte."""
        st = self.st
        empties = _empties(effect)
        # peint sous condition (`{…} if`, message d'erreur d'un prologue) : ce n'est pas une peinture
        ink = (effect.sure if empties else effect.likely) & PAINT
        if effect.all & SHOW and st.string:
            st.texts += not st.object
            st.string = False
        elif 'shfill' in effect.all:
            st.shades += 1
        elif ink:
            if effect.likely & (BUILD | {'rectfill', 'rectstroke'}):
                st.unread += 1
            else:
                _operator(st, 'stroke' if 'stroke' in ink else 'fill', stack)
        else:
            if effect.all & PAINT and _first(st.b) is not None:
                st.mark(maybe=True)
            if empties:
                st.end(keep=False)
                st.emptied = True
            elif effect.all & BUILD and not effect.all & (PAINT | SHOW):
                if effect.all & BUILD <= {'moveto', 'rmoveto'}:
                    st.astray = True
                else:
                    st.mark(gap=True)
        stack.clear()


def _empties(effect: Effect) -> bool:
    """Détoure puis vide le tracé, et ne le peint pas à coup sûr : il n'en reste rien pour la peinture suivante."""
    return bool(effect.all & CLIP) and 'newpath' in effect.all and not effect.sure & PAINT


def _arc(b: PathBuilder, x: float, y: float, r: float, a0: float, a1: float, sign: int) -> None:
    """`arc` (sens trigonométrique) et `arcn` : reliés au point courant s'il y en a un."""
    sweep = sign * (a1 - a0)
    if sweep < 0:
        sweep %= 360.0
    elif sweep > 360:
        sweep = sweep % 360.0 + 360.0
    t = math.radians(a0)
    start = (x + r * math.cos(t), y + r * math.sin(t))
    (b.line_to if b.position is not None else b.move_to)(start)
    for c in arc_conics((x, y), r, r, a0, sign * sweep):
        b.quad_to(c.p1, c.p2, c.w)


def _corner(b: PathBuilder, p0, x1: float, y1: float, x2: float, y2: float, r: float) -> None:
    """`arct`, `arcto` : un trait vers (x1, y1), arrondi au rayon `r` pour repartir vers (x2, y2)."""
    ux, uy, vx, vy = p0[0] - x1, p0[1] - y1, x2 - x1, y2 - y1
    lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
    cross = ux * vy - uy * vx
    if r <= 0 or not lu or not lv or abs(cross) < 1e-9 * lu * lv:            # alignés : le trait seul
        b.line_to((x1, y1))
        return
    ux, uy, vx, vy = ux / lu, uy / lu, vx / lv, vy / lv
    half = math.acos(max(-1.0, min(1.0, ux * vx + uy * vy))) / 2.0
    t, h = r / math.tan(half), r / math.sin(half)
    bx, by = ux + vx, uy + vy
    n = math.hypot(bx, by)
    center = (x1 + bx / n * h, y1 + by / n * h)
    start = (x1 + ux * t, y1 + uy * t)
    b.line_to(start)
    turn = math.degrees(math.pi - 2.0 * half) * (-1.0 if cross > 0 else 1.0)
    for c in arc_conics(center, r, r, math.degrees(math.atan2(start[1] - center[1], start[0] - center[0])), turn):
        b.quad_to(c.p1, c.p2, c.w)


def _rect(b: PathBuilder, x: float, y: float, w: float, h: float) -> None:
    b.move_to((x, y))
    for q in ((x + w, y), (x + w, y + h), (x, y + h)):
        b.line_to(q)
    b.close()


def _operator(st: _State, op: str, stack: list[float]) -> None:
    need = _PS_PATH.get(op)
    if need is not None:
        if len(stack) >= need:
            a = stack[-need:]
            b = st.builder()
            pos = b.position
            if st.astray:                                # point courant inconnu : sans effet si le tracé repart ailleurs
                st.astray = False
                if op not in ('m', 'mo', 'moveto', 're'):
                    st.mark(gap=True)
            if op in ('m', 'mo', 'moveto'):
                b.move_to((a[0], a[1]))
            elif op == 'rmoveto':
                b.move_to(((pos or (0, 0))[0] + a[0], (pos or (0, 0))[1] + a[1]))
            elif op in ('l', 'L', 'li', 'lineto'):
                b.line_to((a[0], a[1]))
            elif op == 'rlineto' and pos:
                b.line_to((pos[0] + a[0], pos[1] + a[1]))
            elif op in ('c', 'C', 'cv', 'curveto'):
                b.cubic_to((a[0], a[1]), (a[2], a[3]), (a[4], a[5]))
            elif op == 'rcurveto' and pos:
                x, y = pos
                b.cubic_to((x + a[0], y + a[1]), (x + a[2], y + a[3]), (x + a[4], y + a[5]))
            elif op in ('v', 'V') and pos:
                b.cubic_to(pos, (a[0], a[1]), (a[2], a[3]))
            elif op in ('y', 'Y'):
                b.cubic_to((a[0], a[1]), (a[2], a[3]), (a[2], a[3]))
            elif op == 're':
                st.page_ops = True
                _rect(b, *a)
            elif op in ('arc', 'arcn'):
                _arc(b, *a, 1 if op == 'arc' else -1)
            elif op in ('arct', 'arcto'):
                if pos:
                    _corner(b, pos, *a)
                else:
                    st.mark(gap=True)
        else:                                            # ses nombres viennent d'un calcul non fait : dit
            st.mark(gap=True)
        stack.clear()
        st.array = 0
        if need == 5 and op == 'arcto':                  # rend ses deux points de contact, d'ordinaire jetés
            stack += (0.0,) * 4
        return
    if op in SHOW or op in _PS_SHOW:
        # `sh` sans texte : autre chose, ou rien à montrer
        st.texts += (st.string or op == 'glyphshow') and not st.object
        st.string = st.astray = False
    elif op in ('def', 'put', 'print', 'pdfmark'):       # le texte en attente n'était pas à montrer
        st.string = False
        if op == 'def' and st.literal:
            if st.kept:
                st.named[st.literal] = st.kept.pop()
            elif len(stack) == 1 and not st.array:
                st.numbers[st.literal] = stack[0]
            else:                                        # autre chose que ce nombre désormais
                st.numbers.pop(st.literal, None)
        st.literal = ''
    elif op in ('To', 'TO'):                             # Illustrator ≤ 8 : un objet texte, de To à TO
        st.texts += op == 'TO'
        st.object, st.string = op == 'To', False
    elif op == 'shfill':
        st.shades += 1
    elif op in _PS_END:
        if op in ('s', 'b', 'b*', 'closepath_stroke') and st.b is not None:
            st.own().close()
        st.end(keep=op not in ('n', 'N') or not st.page_ops, op=op)
    elif op in ('rectfill', 'rectstroke'):
        n = st.array
        if n == 6 and op == 'rectstroke':                # « x y l h matrice rectstroke » : la matrice est pour la plume
            del stack[-6:]
            n = 0
        rects = stack[-n:] if n and n % 4 == 0 else stack[-4:]
        if len(rects) >= 4:                              # peint à part : le tracé en cours reste
            st.save()
            st.b, st.clip, st.flaw, st.astray = None, False, None, False
            for i in range(0, len(rects), 4):
                _rect(st.builder(), *rects[i:i + 4])
            st.end(op='fill' if op == 'rectfill' else 'stroke')
            st.restore()
    elif op in ('gsave', 'q', 'save'):
        st.save()
        if op == 'save':
            st.saves.append(len(st.stack))
    elif op in ('grestore', 'Q'):
        st.restore()
    elif op in ('restore', 'grestoreall'):               # jusqu'au dernier save, ou au premier gsave
        if st.saves:
            del st.stack[st.saves[-1]:]
            if op == 'restore':
                st.saves.pop()
        elif op == 'grestoreall':
            del st.stack[1:]
        st.restore()
        if op == 'grestoreall' and st.saves:
            st.save()
    elif op in ('setrgbcolor', 'setgray', 'setcmykcolor'):
        n = {'setrgbcolor': 3, 'setgray': 1, 'setcmykcolor': 4}[op]
        if len(stack) >= n:
            c = from_operands(stack[-n:])
            st.paint[:] = [c, c]
    elif op == 'sethsbcolor':
        if len(stack) >= 3:
            import colorsys
            c = from_operands(colorsys.hsv_to_rgb(*(max(0.0, min(1.0, v)) for v in stack[-3:])))
            st.paint[:] = [c, c]
    elif op == 'setcolorspace':
        st.space = st.literal
    elif op == 'setcolor':                               # une encre (Separation) : sa couleur n'est pas lue
        if len(stack) in (3, 4) or len(stack) == 1 and st.space == 'DeviceGray':
            c = from_operands(stack)
            st.paint[:] = [c, c]
    elif op in ('K', 'k', 'G', 'g', 'XA', 'Xa'):         # Illustrator : trait (majuscule) ou fond
        n = {'K': 4, 'k': 4, 'G': 1, 'g': 1, 'XA': 3, 'Xa': 3}[op]
        if len(stack) >= n:
            st.paint[0 if op in ('K', 'G', 'XA') else 1] = from_operands(stack[-n:])
    elif op in ('ct', 'concat', 'cm'):
        if len(stack) >= 6:
            st.ctm = st.ctm @ Affine(*stack[-6:])
        elif op == 'concat':
            st.lose_place()
    elif op == 'matrix':                                 # « matrix currentmatrix … setmatrix » : l'ellipse de ReportLab
        st.kept.append(Affine())
    elif op == 'currentmatrix':
        st.kept[-1:] = [st.ctm]
    elif op == 'setmatrix':
        if len(stack) >= 6:
            st.ctm = Affine(*stack[-6:])
        elif st.kept:
            st.ctm = st.kept.pop()
    elif op == 'scale' and len(stack) >= 2:
        st.ctm = st.ctm @ Affine.scaling(stack[-2], stack[-1])
    elif op == 'translate' and len(stack) >= 2:
        st.ctm = st.ctm @ Affine.translation(stack[-2], stack[-1])
    elif op == 'rotate' and stack:
        st.ctm = st.ctm @ Affine.rotation(stack[-1])
    elif op in _PS_PLACE:                                # ses nombres viennent d'un calcul non fait
        st.lose_place()
    elif op in ('np', 'newpath', 'showpage', 'initgraphics') or op in _PS_CLIP_NEWPATH:
        st.end(keep=False)
    elif op in ('cp', 'closepath', 'h', 'H'):
        if st.b is not None:
            st.own().close()
        return
    elif op in _PS_CLIP:
        st.clipped()                                     # jeté ensuite : jamais gravé ; peint ensuite : dessiné
    elif op[0] == '/':
        st.literal = op[1:]
    elif op in st.named:
        st.kept.append(st.named[op])
    stack.clear()
    st.array = 0


def read(path) -> Document:
    raw = pathlib.Path(path).read_bytes()
    items, report = read_bytes(raw)
    doc = Document(layers=[Layer(name=pathlib.Path(path).stem, items=items)],
                   source_path=str(path), source_format='eps')
    doc.report = report
    from .colors import ToolColors
    colors = ToolColors(doc)                             # une couleur = un outil (F10 › Fichiers)
    for it in items:
        it.tool = colors.tool(it.extra.pop('_color', None))
    from .colors import black_first
    black_first(doc, colors)
    return doc


# --- écriture --------------------------------------------------------------------

def _f(v: float) -> str:
    s = f'{v:.4f}'.rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def write(doc: Document, path, *, line_width_mm: float = 0.1) -> None:
    bb = doc.bbox(include_plate=True) or (0, 0, 100, 100)
    m = Affine.scaling(1 / PT_MM) @ Affine.translation(-bb[0], -bb[1])
    W, H = (bb[2] - bb[0]) / PT_MM, (bb[3] - bb[1]) / PT_MM
    out = ['%!PS-Adobe-3.0 EPSF-3.0', f'%%BoundingBox: 0 0 {int(W + 0.999)} {int(H + 0.999)}',
           f'%%HiResBoundingBox: 0 0 {_f(W)} {_f(H)}', '%%Creator: VectorDrive',
           f'%%Title: ({pathlib.Path(path).stem})', '%%EndComments', '%%EndProlog', '%%Page: 1 1',
           f'{_f(line_width_mm / PT_MM)} setlinewidth 1 setlinejoin 1 setlinecap']
    P = lambda q: ' '.join(_f(v) for v in m.apply(q))

    def emit(it):
        if not it.visible:
            return
        if isinstance(it, Group):
            for ch in it.children:
                emit(ch)
            return
        p = getattr(it, 'path', None) or getattr(it, 'outline', None)
        if not p:
            return
        col = doc.item_color(it).lstrip('#')
        r, g, b = (int(col[i:i + 2], 16) / 255 for i in (0, 2, 4))
        out.append(f'{_f(r)} {_f(g)} {_f(b)} setrgbcolor newpath')
        rows = flux_native.lines(p, m, flux_native.PS_WORDS)
        out.extend(rows or ())
        for c in p.contours if rows is None else ():
            if not c.segments:
                continue
            out.append(f'{P(c.start)} moveto')
            for s in c.segments:
                if isinstance(s, Line):
                    out.append(f'{P(s.p1)} lineto')
                elif isinstance(s, Cubic):
                    out.append(f'{P(s.p1)} {P(s.p2)} {P(s.p3)} curveto')
                elif isinstance(s, Conic):
                    for cb in s.to_cubics():
                        out.append(f'{P(cb.p1)} {P(cb.p2)} {P(cb.p3)} curveto')
            if c.closed:
                out.append('closepath')
        out.append('eofill' if getattr(it, 'filled', False) else 'stroke')

    for L in doc.layers:
        if L.visible:
            for it in L.items:
                emit(it)
    out += ['showpage', '%%EOF', '']
    pathlib.Path(path).write_text('\n'.join(out), encoding='latin-1', errors='replace')
