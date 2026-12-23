"""Textes du cartouche du BAT (demande du 20/12 : « BaT Désignation déborde sur le champ à coté : choix user fit case,
retour à la ligne auto, taille police ») : aucun ne sort de sa case, quel que soit le choix (`ProofInfo.cell_text`).

* 'ajuster' (d'office) : le texte rapetisse pour tenir sur une ligne ; trop petit pour se lire, il passe à la ligne ;
* 'lignes' : il garde sa taille et passe à la ligne, la case s'allonge (le cartouche grandit, jusqu'à `TALL` de la page) ;
* 'taille' : le corps choisi (`cell_size`, en mm de haut des capitales ou en points), ce qui dépasse est coupé.

Ce qui reste coupé finit par « … » et se dit (`cut_cells`)."""
from __future__ import annotations

from ..core import text
from ..i18n import tr

MODES = ('ajuster', 'lignes', 'taille')
#: corps d'office d'une valeur, corps sous lequel une ligne seule ne se lit plus, plus petit corps (mm)
SIZE, READABLE, LEAST = 3.2, 2.0, 1.0
#: corps qu'on peut fixer (mm)
FIXED = (1.0, 8.0)
#: une case d'une ligne ; ce que l'intitulé et les bords y prennent
ROW, TAKEN = 10.5, 4.7
#: interligne, et hauteur d'une ligne avec accents et jambages (fois le corps)
PITCH, LINE = 1.5, 1.6
#: le cartouche, au plus, en part de la hauteur de la page
TALL = 0.4
PT = 25.4 / 72


def wide(s: str, size: float, font: str) -> float:
    b = text.layout_bbox(s, font, size) if s.strip() else None
    return max(0.0, b[2]) if b else 0.0


def points_to_mm(pt: float, font: str) -> float:
    """La hauteur des capitales (mm) d'une police de `pt` points."""
    from ..core import fonts
    ff = fonts.find_font(font)
    return pt * PT / text.em_for_height(ff, 1.0) if ff else pt * PT * 0.716


def fixed_size(info, font: str) -> float:
    """Le corps fixé (mm), dans ses bornes."""
    try:
        v = float(info.cell_size)
    except (TypeError, ValueError):
        v = SIZE
    if info.cell_unit == 'pt':
        v = points_to_mm(v, font)
    return max(FIXED[0], min(FIXED[1], v))


def shorten(s: str, size: float, width: float, font: str) -> str:
    """`s`, sa fin remplacée par « … » s'il dépasse `width` ; '' s'il n'y a même pas la place d'une lettre."""
    if wide(s, size, font) <= width:
        return s
    lo, hi = 0, len(s)
    while lo < hi:                                       # le plus long début qui tient
        k = (lo + hi + 1) // 2
        if wide(s[:k].rstrip() + '…', size, font) <= width:
            lo = k
        else:
            hi = k - 1
    return s[:lo].rstrip() + '…' if lo else ''


def one_line(s: str, size: float, width: float, font: str, least: float = LEAST) -> tuple:
    """(texte, corps) sur une ligne de `width` : rapetissé jusqu'à `least`, raccourci ensuite."""
    w = wide(s, size, font)
    if w > width:
        size = max(min(least, size), size * width / w * 0.998)
    return shorten(s, size, width, font), size


def _lines(s: str, size: float, width: float) -> list:
    from .proof import wrap_text
    return [x for x in wrap_text(s, size, max(0.1, width - 0.15 * size)) if x.strip()] or ['']   # (approches du texte)


def _room(size: float, height: float) -> int:
    """Le nombre de lignes de corps `size` qui tiennent dans `height`."""
    return int((height - LINE * size + 1e-9) // (PITCH * size)) + 1 if height >= LINE * size - 1e-9 else 0


def fitted(s: str, width: float, height: float, info, font: str) -> tuple:
    """Une valeur dans sa case (`width` × `height` mm, intitulé retiré) : (lignes, corps, coupée ?)."""
    s = ' '.join(str(s or '').split())
    if not s:
        return [], SIZE, False
    mode = info.cell_text if info.cell_text in MODES else 'ajuster'
    if mode == 'taille':
        size = min(fixed_size(info, font), height / LINE)
    else:
        size = min(SIZE, height / LINE)
        w = wide(s, size, font)
        one = min(size, size * width / w * 0.998) if w > 0 and mode == 'ajuster' else 0.0
        if one >= READABLE:
            return [s], one, False
        if len(_lines(s, size, width)) > _room(size, height):
            lo, hi = LEAST, size                         # le plus grand corps où toutes les lignes tiennent
            for _ in range(6):
                size = (lo + hi) / 2
                if len(_lines(s, size, width)) > _room(size, height):
                    hi = size
                else:
                    lo = size
            size = lo
        if one >= max(size, LEAST):
            return [s], one, False
    lines, most = _lines(s, size, width), max(1, _room(size, height))
    over = [x for x in lines if wide(x, size, font) > width]
    if len(lines) <= most and not over:
        return lines, size, False
    kept = lines[:most]
    if len(lines) > most:
        kept[-1] = shorten(kept[-1] + ' ' + ' '.join(lines[most:]), size, width, font)
    return [shorten(x, size, width, font) for x in kept], size, True


def row_heights(columns: list, info, font: str, page_h: float) -> list:
    """La hauteur de chaque rangée du cartouche, de haut en bas ; `columns` : [(largeur, [une valeur par rangée])].
    D'office `ROW` ; « retour à la ligne » : celle de ses lignes ; « taille fixée » : celle du corps."""
    n = max(len(values) for _w, values in columns)
    if info.cell_text == 'taille':
        return [max(ROW, TAKEN + LINE * fixed_size(info, font))] * n
    if info.cell_text != 'lignes':
        return [ROW] * n
    size = SIZE
    while True:
        out = []
        for k in range(n):
            most = max(len(_lines(' '.join(str(v[k] or '').split()), size, w)) for w, v in columns)
            out.append(max(ROW, TAKEN + (LINE + PITCH * (most - 1)) * size + 0.05))
        if sum(out) <= max(n * ROW, TALL * page_h):
            return out
        if size <= LEAST:                                # au plus petit corps, le texte sera coupé
            k = max(n * ROW, TALL * page_h) - n * ROW
            extra = sum(out) - n * ROW
            return [ROW + (h - ROW) * k / extra for h in out]
        size = max(LEAST, size - 0.2)


#: les colonnes du cartouche, en part de sa largeur : client, référence, désignation ; date, numéro, auteur ; signature
COLUMNS = (0.0, 0.42, 0.68, 1.0)


def columns_of(tx: float, tw: float) -> list:
    """Les abscisses des colonnes du cartouche (et son bord droit)."""
    return [tx + tw * k for k in COLUMNS]


def labels() -> tuple:
    """Les intitulés des deux premières colonnes (22/12 : ni matière, ni dimensions, ni échelle — celles-ci sont sur le
    dessin — ; « Établi par » a sa case)."""
    return ([tr('Client'), tr('Référence'), tr('Désignation')], [tr('Date'), tr('BAT n°'), tr('Établi par')])


def values(info) -> tuple:
    """Les valeurs des deux premières colonnes, dans l'ordre de `labels`."""
    return [info.client, info.reference, info.designation], [info.date, info.bat_number, info.author]


def cut_note(names: list) -> str:
    """Ce que disent la fenêtre et la barre d'état des champs coupés ; '' : aucun."""
    return tr('Cartouche, texte coupé : {0}').format(', '.join(names)) if names else ''


def warning(doc, info, items=None) -> str:
    """`cut_note` de la page qui sera faite ; sans cartouche : ''."""
    from . import proof
    if not info.title_block:
        return ''
    return cut_note(proof.title_cells(doc, info, proof._geometry(doc, info, items))[1])
