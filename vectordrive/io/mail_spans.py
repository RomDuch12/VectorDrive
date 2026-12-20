"""D'où vient chaque indice d'une demande reçue par mail (15/12 : « Outils pour faciliter la vue d'ensemble ») : le
passage de l'objet ou du texte où `io.mail_request.hints` l'a lu, les autres valeurs du même genre citées dans le
message, et la recherche d'un mot dans le mail. Aucune interface ici, aucune lecture de fichier ; le message reste une
donnée : des positions dans un texte brut, rien d'interprété.

Les règles sont celles de `io.mail_request` (jamais recopiées) : les mêmes lectures, avec ce qui les rend douteuses
(point ambigu, négation, fourchette…).
"""
from __future__ import annotations

import itertools
import re
import unicodedata
from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from . import mail_request as MR

#: les champs relevés dans le message, dans l'ordre du formulaire
FIELDS = ('reference', 'products', 'material', 'quantity', 'dims', 'thickness', 'delay', 'others')
MAX_MATCHES = 200                                        # passages examinés par motif, au plus
MAX_FOUND = 2000                                         # résultats d'une recherche, au plus
FOUND, DOUBTFUL, MISSING = 'trouve', 'douteux', 'manquant'


@dataclass(frozen=True)
class Span:
    """Un passage : `where` 'objet' ou 'texte', [start, end[ dans celui-ci ; `value` : ce qu'il donne, écrit ;
    `same` : c'est la valeur retenue (sinon une autre valeur citée) ; `sure` faux : lue d'une façon incertaine
    (« une plaque », « 2 x 100 x 50 »)."""
    where: str
    start: int
    end: int
    value: str
    same: bool = True
    sure: bool = True


def _num(v: float) -> str:
    return f'{v:g}'.replace('.', ',')


def dims_text(d) -> str:
    return f'{_num(d[0])} × {_num(d[1])}'


def _found(rx, text, end):
    return itertools.islice(rx.finditer(text, 0, end), MAX_MATCHES)


def _first(got):
    return itertools.islice(got, MAX_MATCHES)


def _quantity(t, end, h):
    for a, b, n, digits, sure in _first(MR._counts(t, end)):
        if n and (digits or n == h.quantity):            # « une plaque » : pas une autre quantité
            yield a, b, str(n), n == h.quantity, sure
    for *_x, pieces, _sure in _first(MR._sizes(t, end)):
        if pieces and pieces[2] == h.quantity:           # « 2 x 100 x 50 » : 2 pièces
            yield pieces[0], pieces[1], str(h.quantity), True, False


def _sizes(t, end, h):
    for a, b, w, ht, _third, _pieces, sure in _first(MR._sizes(t, end)):
        if 0.5 <= w <= 5000 and 0.5 <= ht <= 5000:
            yield a, b, dims_text((w, ht)), bool(h.dims) and (w, ht) == h.dims[0], sure
    if not h.dims and h.diameter:
        for m in _found(MR._DIAM, t, end):
            d, sure = MR._length(m.group(1), m.group(2))
            yield m.start(), m.end(), 'Ø ' + _num(d), d == h.diameter, sure


def _thickness(t, end, h):
    for a, b, v, sure in _first(MR._thicknesses(t, end)):
        yield a, b, _num(v), v == h.thickness, sure
    for a, b, _w, _ht, v, _pieces, sure in _first(MR._sizes(t, end)):
        if 0 < v <= 50:
            yield a, b, _num(v), v == h.thickness, sure


def _material(t, end, h):
    got = list(MR._materials(t, end, MAX_MATCHES))
    for a, b, n, no in got:                              # « acier inoxydable » : inox, pas aussi acier
        if not any(x <= a and b <= y and (x, y) != (a, b) for x, y, *_n in got):
            yield a, b, n, n == h.material and not no, not no and not MR._looks(t, a, b)


def _delay(t, end, h):
    for rx in MR._DELAYS:
        for m in _found(rx, t, end):
            v = re.sub(r'\s+', ' ', m.group(0)).strip().lower()
            no = MR._negated(t, m.start(), m.end())
            yield m.start(), m.end(), v, v == h.delay and not no, \
                not no and not MR._unsure(MR._sentence(t, m.start(), m.end()), False)


def _reference(t, end, h):
    for m in _found(MR._REF, t, end):
        v = m.group(1).rstrip('./-')
        if MR._ref_ok(v):
            yield m.start(1), m.start(1) + len(v), v, v == h.reference, True


def _literal(t, end, value):
    """Le premier passage de `value` écrit tel quel (casse et espaces près, mots entiers), hors mentions légales."""
    parts = [re.escape(p) for p in str(value).split()]
    if not parts:
        return None
    for m in _found(re.compile(r'(?<!\w)' + r'\s+'.join(parts) + r'(?!\w)', re.I), t, end):
        a = t.rfind('\n', 0, m.start()) + 1
        b = t.find('\n', m.end())
        if not MR._LEGAL.search(t[a:b if b >= 0 else len(t)]):
            return m
    return None


def _products(t, end, h):
    for p in h.products:
        m = _literal(t, end, p)
        if m:
            yield m.start(), m.end(), p, True, True


def _others(t, end, h):
    for line in str(h.others or '').splitlines():        # « Libellé : valeur, valeur »
        value = line.partition(':')[2].strip()
        for v in ([value] if _literal(t, end, value) else value.split(',')):
            m = _literal(t, end, v)
            if m:
                yield m.start(), m.end(), v.strip(), True, True


_FIND = {'reference': _reference, 'products': _products, 'material': _material, 'quantity': _quantity,
         'dims': _sizes, 'thickness': _thickness, 'delay': _delay, 'others': _others}


def locate(subject: str, text: str, h) -> dict:
    """{champ : [Span]} des indices `h` (`mail_request.hints` de l'objet et du texte) : les passages de la valeur
    retenue d'abord, dans l'ordre du message, puis les autres valeurs citées. Comme `hints` : jamais dans une ligne
    citée « > », et rien après la première citation, sauf dans un message transféré."""
    whole = ((subject or '') + '\n' + (text or ''))[:MR.MAX_SCAN]
    off = len(subject or '') + 1
    end = len(whole) if MR.forwarded(whole) else len(MR.strip_quoted(whole))
    quoted = [(m.start(), m.end()) for m in re.finditer(r'^[ \t]*>.*$', whole[:end], re.M)]
    starts = [a for a, _b in quoted]

    def cited(pos):
        i = bisect_right(starts, pos) - 1
        return i >= 0 and pos < quoted[i][1]
    out = {}
    for key in FIELDS:
        spans, seen = [], set()
        for a, b, value, same, sure in _FIND[key](whole, end, h):
            if (a, b) in seen or b <= a or cited(a):
                continue
            seen.add((a, b))
            if b < off:
                spans.append(Span('objet', a, b, value, same, sure))
            elif a >= off:                               # (à cheval sur les deux : ni l'un ni l'autre)
                spans.append(Span('texte', a - off, b - off, value, same, sure))
        out[key] = sorted(spans, key=lambda s: (not s.same, s.where != 'objet', s.start))
    return out


def others_of(spans) -> list:
    """Les autres valeurs citées dans les passages `spans` d'un champ, sans doublon."""
    kept = {s.value for s in spans if s.same}
    out = []
    for s in spans:
        if not s.same and s.value not in kept and s.value not in out:
            out.append(s.value)
    return out


def state_of(key: str, h, spans) -> str:
    """`FOUND`, `DOUBTFUL` (plusieurs valeurs citées, lecture incertaine : fourchette, point ambigu, quantité en
    lettres ; ou seulement une valeur niée, « pas en inox ») ou `MISSING` pour le champ `key` des indices `h`."""
    value = (h.dims or h.diameter) if key == 'dims' else getattr(h, key, None)
    if not value:
        return DOUBTFUL if others_of(spans) else MISSING
    if key in ('products', 'others'):
        return FOUND
    kept = [s for s in spans if s.same]
    if key == 'dims' and h.doubtful or others_of(spans) or (kept and not any(s.sure for s in kept)):
        return DOUBTFUL
    return FOUND


# --- recherche ---------------------------------------------------------------------------------------------------
def folded(text: str) -> tuple:
    """`text` sans casse ni accents, et la position d'origine de chacun de ses caractères."""
    out, at = [], []
    for i, c in enumerate(text or ''):
        for d in (c.lower() if c < '\x80' else unicodedata.normalize('NFD', c.casefold())):
            if not unicodedata.combining(d):
                out.append("'" if d == '’' else d)
                at.append(i)
    return ''.join(out), at


def find_all(text: str, query: str, ready=None) -> list:
    """Les passages [(début, fin)] de `query` dans `text`, sans casse ni accents, espaces et retours à la ligne
    confondus ; au plus `MAX_FOUND`. `ready` : `folded(text)` déjà fait."""
    words = folded(query)[0].split()
    if not words:
        return []
    flat, at = ready or folded(text)
    rx = re.compile(r'\s+'.join(re.escape(w) for w in words))
    return [(at[m.start()], at[m.end() - 1] + 1) for m in itertools.islice(rx.finditer(flat), MAX_FOUND)]


class Utf16:
    """Positions d'un texte Python en unités UTF-16 (celles de Qt) et retour : un emoji y compte deux."""

    def __init__(self, text: str):
        self.wide = [i for i, c in enumerate(text or '') if ord(c) > 0xFFFF]
        self._qt = [i + n for n, i in enumerate(self.wide)]

    def qt(self, pos: int) -> int:
        return pos + bisect_left(self.wide, pos)

    def py(self, pos: int) -> int:
        return pos - bisect_left(self._qt, pos)


def excerpt(text: str, start: int, end: int, before: int = 16, after: int = 40) -> str:
    """Le passage [start, end[ avec ce qui l'entoure (mots entiers), sur une ligne."""
    a, b = max(0, start - before), min(len(text), end + after)
    while 0 < a < start and not text[a - 1].isspace():
        a += 1
    while end < b < len(text) and not text[b].isspace():
        b -= 1
    s = re.sub(r'\s+', ' ', text[a:b]).strip()
    return ('…' if a else '') + s + ('…' if b < len(text) else '')
