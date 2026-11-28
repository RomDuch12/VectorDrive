"""Le nuancier de 1000 couleurs nommées du panneau Couleur (demande du 28/11 : « Panneau couleur, proposer 1000
couleurs liste »).

Fait à la volée, sans fichier de données ni liste reprise d'ailleurs : une génération systématique dans l'espace TSL
(teinte, saturation, luminosité), nommée en français par composition :

- **40 gris**, du blanc au noir (« Blanc », « Gris 97 % »… la luminosité en pour cent, « Noir ») ;
- **24 familles de teintes**, de 15° en 15° (Rouge, Vermillon, Orange, Ambre, Jaune… Rose, Framboise), chacune en
  **8 luminosités** (très pâle, pâle, clair, lumineux, la teinte pleine, soutenu, foncé, sombre) × **5 saturations**
  (vif, —, doux, grisé, cendré) : « Bleu », « Bleu pâle doux », « Vert foncé grisé »…

Rangement : les gris d'abord, puis les familles dans l'ordre du cercle des teintes ; dans une famille, du clair au
foncé, et à luminosité égale du plus vif au plus gris. Les noms sont traduits mot à mot (`label`, gardés par langue) ;
`search` cherche par nom (sans souci des accents ni des majuscules) ou par bout de code (un code complet que personne
ne porte : les plus proches)."""
from __future__ import annotations

import colorsys
import re
import unicodedata
from typing import NamedTuple

from ..i18n import language, tr

#: les familles de teintes : (teinte en degrés, nom)
HUES = ((0, 'Rouge'), (15, 'Vermillon'), (30, 'Orange'), (45, 'Ambre'), (60, 'Jaune'), (75, 'Anis'),
        (90, 'Chartreuse'), (105, 'Vert pomme'), (120, 'Vert'), (135, 'Émeraude'), (150, 'Menthe'), (165, 'Jade'),
        (180, 'Cyan'), (195, 'Céruléen'), (210, 'Azur'), (225, 'Saphir'), (240, 'Bleu'), (255, 'Indigo'),
        (270, 'Violet'), (285, 'Pourpre'), (300, 'Magenta'), (315, 'Fuchsia'), (330, 'Rose'), (345, 'Framboise'))
#: les luminosités, du clair au foncé : (luminosité TSL, mot) ; '' = la teinte pleine
LIGHTS = ((0.92, 'très pâle'), (0.84, 'pâle'), (0.74, 'clair'), (0.62, 'lumineux'), (0.50, ''), (0.38, 'soutenu'),
          (0.26, 'foncé'), (0.15, 'sombre'))
#: les saturations, de la plus vive à la plus grise : (saturation TSL, mot)
SATS = ((1.0, 'vif'), (0.8, ''), (0.6, 'doux'), (0.4, 'grisé'), (0.2, 'cendré'))
#: nombre de gris, du blanc au noir
GREYS = 40
#: la famille des gris
GREY = 'Gris'


class Couleur(NamedTuple):
    """Une couleur du nuancier : son code « #rrggbb », sa famille (un nom de `HUES` ou `GREY`), les mots de son nom
    (teinte, luminosité, saturation ; pour un gris : 'Blanc', 'Noir' ou le pourcentage de luminosité)."""
    hex: str
    family: str
    words: tuple


def _hex(rgb) -> str:
    return '#' + ''.join(f'{max(0, min(255, int(round(v * 255)))):02x}' for v in rgb)


def _build() -> tuple:
    out = []
    for k in range(GREYS):                               # les gris, du blanc au noir
        light = 1.0 - k / (GREYS - 1)
        word = 'Blanc' if k == 0 else 'Noir' if k == GREYS - 1 else str(int(round(light * 100)))
        out.append(Couleur(_hex((light, light, light)), GREY, (word,)))
    for hue, name in HUES:
        for light, lw in LIGHTS:
            for sat, sw in SATS:
                out.append(Couleur(_hex(colorsys.hls_to_rgb(hue / 360.0, light, sat)), name, (name, lw, sw)))
    return tuple(out)


#: les 1000 couleurs, dans l'ordre du nuancier
COLORS: tuple = _build()
_BY_HEX = {c.hex: c for c in COLORS}
_LABELS: dict = {}                                       # {(langue, code) : nom montré}
_PLAIN: dict = {}                                        # {(langue, code) : nom sans accents ni majuscules}


def families() -> list:
    """Les familles dans l'ordre du nuancier : les gris, puis les teintes."""
    return [GREY] + [name for _h, name in HUES]


def label(c: Couleur) -> str:
    """Le nom montré de la couleur `c`, traduit (« Bleu pâle doux », « Gris 47 % ») ; gardé, par langue."""
    key = (language(), c.hex)
    got = _LABELS.get(key)
    if got is None:
        got = _LABELS[key] = _label(c)
    return got


def _label(c: Couleur) -> str:
    if c.family == GREY:
        w = c.words[0]
        return tr(w) if not w.isdigit() else tr('Gris {0} %').format(w)
    hue, lw, sw = c.words
    text = tr('{teinte} {clarte} {saturation}').format(teinte=tr(hue), clarte=tr(lw) if lw else '',
                                                       saturation=tr(sw) if sw else '')
    text = ' '.join(text.split()).lower()
    return text[:1].upper() + text[1:]


def find(color: str) -> Couleur | None:
    """La couleur du nuancier de code `color` (« #rrggbb »), ou None."""
    return _BY_HEX.get(str(color or '').strip().lower())


def _rgb(code: str) -> tuple:
    return int(code[1:3], 16), int(code[3:5], 16), int(code[5:7], 16)


def distance(a: str, b: str) -> float:
    """L'écart entre deux codes « #rrggbb » (rouge, vert, bleu pondérés comme l'œil les voit)."""
    (r1, g1, b1), (r2, g2, b2) = _rgb(a), _rgb(b)
    rm = (r1 + r2) / 2.0
    return ((2 + rm / 256) * (r1 - r2) ** 2 + 4 * (g1 - g2) ** 2 + (2 + (255 - rm) / 256) * (b1 - b2) ** 2) ** 0.5


def nearest(color: str) -> Couleur:
    """La couleur du nuancier la plus proche de `color` (« #rrggbb »)."""
    code = full_code(color) or '#000000'
    return min(COLORS, key=lambda c: distance(c.hex, code))


def name_of(color: str) -> str:
    """Le nom de `color` : le sien s'il est au nuancier, sinon « ≈ » et celui de la plus proche."""
    code = full_code(color)
    if code is None:
        return str(color or '')
    c = find(code)
    return label(c) if c is not None else '≈ ' + label(nearest(code))


def full_code(text: str) -> str | None:
    """« #rrggbb » si `text` est un code complet (#RRVVBB ou #RVB, le « # » facultatif), sinon None."""
    t = str(text or '').strip().lower().lstrip('#')
    if re.fullmatch(r'[0-9a-f]{6}', t):
        return '#' + t
    if re.fullmatch(r'[0-9a-f]{3}', t):
        return '#' + ''.join(ch * 2 for ch in t)
    return None


def _plain(text: str) -> str:
    """Sans accents ni majuscules (la recherche)."""
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).lower()) if unicodedata.category(ch) != 'Mn')


def _plain_label(c: Couleur) -> str:
    """Le nom montré sans accents ni majuscules (gardé, par langue)."""
    key = (language(), c.hex)
    got = _PLAIN.get(key)
    if got is None:
        got = _PLAIN[key] = _plain(label(c))
    return got


def by_name(query: str, family: str | None = None) -> list:
    """Les couleurs (de la famille `family`) dont le nom contient tous les mots de `query`, sans souci des accents ni
    des majuscules."""
    words = _plain(query).split()
    if not words:
        return []
    return [c for c in COLORS if family in (None, '', c.family) and all(w in _plain_label(c) for w in words)]


def search(query: str = '', family: str | None = None, near: int = 40) -> list:
    """Les couleurs de la famille `family` (None : toutes) qui répondent à `query`, dans l'ordre du nuancier : « # » et
    un bout de code, celles dont le code le contient (pendant la frappe, jamais d'autre façon de lire) ; des mots,
    celles dont le nom les contient tous (ou dont le code contient le texte, s'il n'a que des chiffres hexadécimaux).
    Un code complet de 6 chiffres qu'aucune couleur ne porte : les `near` plus proches, la plus proche d'abord. Vide :
    toutes."""
    pool = [c for c in COLORS if family in (None, '', c.family)]
    q = str(query or '').strip()
    bit = (q[1:] if q.startswith('#') else q).lower()
    if not bit:
        return pool
    hexy = re.fullmatch(r'[0-9a-f]+', bit) is not None
    if q.startswith('#'):
        hits = [c for c in pool if bit in c.hex[1:]] if hexy else []
    else:
        named = {c.hex for c in by_name(q, family)}
        hits = [c for c in pool if c.hex in named or (hexy and bit in c.hex[1:])]
    if not hits and hexy and len(bit) == 6:
        code = '#' + bit
        return sorted(pool, key=lambda c: distance(c.hex, code))[:max(1, int(near))]
    return hits
