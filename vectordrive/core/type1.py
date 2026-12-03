"""Polices PostScript Type 1 (.pfb binaire, .pfa ASCII), lues par le cœur comme Windows et TypeEdit les lisent
(demande du 01/12 : « Univers Condensed Medium », installée dans Windows\\Fonts, vue par TypeEdit, pas par
VectorDrive, qui ne lisait que TrueType, OpenType et SVG).

Lecture : `fontTools.t1Lib` (licence MIT, déjà une dépendance). Contours exacts : les charstrings Type 1 sont des
cubiques (`Cubic`), lettres accentuées composées (`seac`) dépliées ; avances : la largeur `hsbw` de chaque glyphe.
Nom affiché : celui de Windows — le nom de face du .pfm voisin (« Bold », « Italic » ajoutés selon son poids et sa
pente, comme Windows nomme les styles), sinon FullName / FamilyName du dictionnaire de la police, sinon ceux de
l'.afm voisin ; les autres noms (nom PostScript « Univers-CondensedMedium », famille…) sont des alias. Crénage : les
paires KPX de l'.afm voisin (celui du .pfm n'est pas lu). Le .pfm et l'.afm sont cherchés à côté du .pfb, ou dans
les sous-dossiers « pfm » / « afm » (disposition d'Adobe Type Manager : C:\\psfonts\\pfm).

Format enregistré par le cœur (`fontformats.CORE`), avec l'API des formats des plugins : le texte, le crénage,
l'éditeur de polices et la reconnaissance des polices les lisent sans autre changement.
"""
from __future__ import annotations

import functools
import os
import pathlib
import re
import struct
import threading

from .geom import Path

EXTENSIONS = ('.pfb', '.pfa')
#: unités par cadratin quand la matrice de la police manque
UPEM = 1000.0
#: lecteur d'un dossier (un essai pose le sien : jamais `os.listdir` patché pour tout le processus)
LISTDIR = os.listdir
#: le temps d'un inventaire des polices (`listings`), dans le fil qui le fait seulement (`scan` : [génération,
#: {clé : valeur}]) : listages des dossiers, compagnons, .pfm et noms déjà lus ; ailleurs (fil d'aperçu qui lit une
#: police pendant l'inventaire, lecture hors inventaire) : rien de gardé, un .pfm ajouté se voit
_LOCAL = threading.local()
#: génération du cache : `clear` (une police réécrite, depuis n'importe quel fil) la change ; le fil de l'inventaire
#: oublie alors ce qu'il a gardé
_GEN = [0]


def listings(on: bool) -> None:
    """Début (`on`) ou fin d'un inventaire des polices (`fonts._scan`), pour ce fil : ce qu'il a lu des dossiers est
    gardé jusqu'à la fin, puis oublié — un partage réseau est listé une fois par dossier et par inventaire, pas
    plusieurs fois par police."""
    _LOCAL.scan = [_GEN[0], {}] if on else None


def scanning() -> bool:
    """Ce fil fait un inventaire (cache actif)."""
    return getattr(_LOCAL, 'scan', None) is not None


def _memo(key: tuple, fn):
    scan = getattr(_LOCAL, 'scan', None)             # lu une fois : propre à ce fil, nul autre ne le change
    if scan is None:
        return fn()
    if scan[0] != _GEN[0]:                           # `clear` depuis : tout est à relire
        scan[0] = _GEN[0]
        scan[1].clear()
    memo = scan[1]
    if key in memo:
        return memo[key]
    gen = scan[0]
    value = fn()
    if scan[0] == gen == _GEN[0]:                    # `clear` pendant le calcul : valeur à demi périmée, non gardée
        memo[key] = value
    return value


def _listdir(d) -> list:
    """Les noms d'un dossier, listé une fois par inventaire ; illisible : OSError."""
    def read():
        try:
            return list(LISTDIR(d))
        except OSError:
            return None
    got = _memo(('dossier', os.path.normcase(str(d))), read)
    if got is None:
        raise OSError(f'dossier illisible : {d}')
    return got


def companion(path, ext: str) -> pathlib.Path | None:
    """Le fichier compagnon (`ext` : '.pfm', '.afm') d'une police Type 1 : même nom, à côté d'elle ou dans le
    sous-dossier du même nom (« pfm », « afm ») à côté d'elle ou dans le dossier parent, sans casse (noms des
    fichiers et des dossiers : « PFM » aussi, comme l'inventaire les range). Chaque dossier listé une fois."""
    return _memo(('compagnon', os.path.normcase(str(path)), ext), lambda: _companion(pathlib.Path(path), ext))


def _companion(p: pathlib.Path, ext: str) -> pathlib.Path | None:
    want, sub = p.stem.lower() + ext, ext[1:]
    try:
        here = _listdir(p.parent)
    except OSError:
        here = []
    for n in here:
        if n.lower() == want:
            return p.parent / n
    todo = [p.parent / n for n in sorted(here) if n.lower() == sub]
    try:                                             # les sous-dossiers « pfm » du parent, quelle que soit leur casse
        todo += [p.parent.parent / n for n in sorted(_listdir(p.parent.parent)) if n.lower() == sub]
    except OSError:
        pass
    for d in todo:
        try:
            names = _listdir(d)
        except OSError:
            continue
        for n in names:
            if n.lower() == want:
                return d / n
    return None


def _pfm_bytes(path) -> bytes:
    """Les octets du .pfm (lus une fois par inventaire : nom, face, style) ; illisible : vide."""
    def read():
        try:
            return pathlib.Path(path).read_bytes()
        except OSError:
            return b''
    return _memo(('pfm', os.path.normcase(str(path))), read)


def pfm_name(path) -> str | None:
    """Le nom Windows d'une police d'après son .pfm (fichier de métriques de Windows) : son nom de face, « Bold » si
    son poids est gras (700 et plus), « Italic » si elle penche — comme Windows nomme les styles d'une famille."""
    try:
        data = _pfm_bytes(path)
        italic = data[80]
        weight, = struct.unpack_from('<H', data, 83)
        face, = struct.unpack_from('<I', data, 105)
        end = data.index(b'\0', face)
    except (OSError, IndexError, ValueError, struct.error):
        return None
    name = data[face:end].decode('cp1252', errors='replace').strip()
    if not name:
        return None
    low = name.lower()
    if weight >= 700 and 'bold' not in low:
        name += ' Bold'
    if italic and 'italic' not in low and 'oblique' not in low:
        name += ' Italic'
    return name


def pfm_face(path) -> str | None:
    """Le nom de face seul du .pfm (la famille, telle que Windows la range). Commun aux quatre styles d'une famille :
    un alias (clé faible de l'inventaire), que le nom propre du style droit reprend."""
    try:
        data = _pfm_bytes(path)
        face, = struct.unpack_from('<I', data, 105)
        name = data[face:data.index(b'\0', face)].decode('cp1252', errors='replace').strip()
    except (OSError, IndexError, ValueError, struct.error):
        return None
    return name or None


#: jeu de caractères d'un .pfm (octet 85) : polices de symboles (Symbol, Wingdings…)
SYMBOL_CHARSET = 2


def pfm_style(path) -> tuple | None:
    """(poids, penche ?, jeu de caractères) d'après le .pfm ; illisible : None."""
    try:
        data = _pfm_bytes(path)
        weight, = struct.unpack_from('<H', data, 83)
        return weight, bool(data[80]), data[85]
    except (OSError, IndexError, struct.error):
        return None


def style(path) -> tuple | None:
    """(poids, penche ?) de la police d'après son .pfm voisin ; sans .pfm : None."""
    pfm = companion(path, '.pfm')
    got = pfm_style(pfm) if pfm is not None else None
    return got[:2] if got else None


@functools.lru_cache(maxsize=64)
def afm(path) -> dict:
    """L'.afm (métriques Adobe, texte) : ses noms (FontName, FullName, FamilyName), Ascender, Descender, CapHeight
    et ses paires de crénage {(glyphe gauche, glyphe droit) : valeur}."""
    out: dict = {'kern': {}}
    try:
        text = pathlib.Path(path).read_text(encoding='latin-1')
    except OSError:
        return out
    for line in text.splitlines():
        parts = line.split(None, 1)
        if not parts:
            continue
        key = parts[0]
        if key in ('FontName', 'FullName', 'FamilyName') and len(parts) > 1:
            out[key] = parts[1].strip()
        elif key in ('Ascender', 'Descender', 'CapHeight') and len(parts) > 1:
            try:
                out[key] = float(parts[1])
            except ValueError:
                pass
        elif key in ('KPX', 'KP'):
            f = line.split()
            try:
                out['kern'][(f[1], f[2])] = float(f[3])
            except (IndexError, ValueError):
                pass
    return out


_NAME_RE = {k: re.compile(rb'/' + k.encode() + rb'\s*\(((?:[^()\\]|\\.)*)\)') for k in ('FullName', 'FamilyName')}
_PSNAME_RE = re.compile(rb'/FontName\s*/([^\s/\[\]{}()<>]+)')


def header_names(path) -> dict:
    """Les noms écrits en clair au début de la police (FontName, FullName, FamilyName), sans la déchiffrer ; un
    fichier qui n'est pas une police Type 1 : erreur."""
    from fontTools import t1Lib
    if str(path).lower().endswith('.pfb'):
        head = t1Lib.readPFB(str(path), onlyHeader=True)
    else:
        with open(path, 'rb') as f:
            head = f.read(65536)
        t1Lib.assertType1(head)
    out = {}
    for k, rx in _NAME_RE.items():
        m = rx.search(head)
        if m:
            out[k] = m.group(1).decode('latin-1').strip()
    m = _PSNAME_RE.search(head)
    if m:
        out['FontName'] = m.group(1).decode('latin-1')
    return out


def names(path) -> list[str]:
    """Les noms de la police, celui à afficher en tête : .pfm, puis FullName, FamilyName, FontName (en clair dans la
    police), puis ceux de l'.afm ; lus une fois par inventaire (`font_name`, `aliases`). Pas une police Type 1 :
    erreur."""
    return list(_memo(('noms', os.path.normcase(str(path))), lambda: _names(path)))


def _names(path) -> list[str]:
    head = header_names(path)                         # vérifie aussi que c'est une police Type 1
    out = []
    pfm = companion(path, '.pfm')
    if pfm is not None:
        out += [pfm_name(pfm), pfm_face(pfm)]
    a = companion(path, '.afm')
    info = afm(str(a)) if a is not None else {}
    out += [head.get('FullName'), head.get('FamilyName'), info.get('FullName'), info.get('FamilyName'),
            head.get('FontName'), info.get('FontName')]
    return list(dict.fromkeys(n for n in out if n))


def font_name(path) -> str | None:
    """Le nom affiché (celui de Windows), sinon celui du fichier ; pas une police Type 1 : erreur."""
    got = names(path)
    return got[0] if got else pathlib.Path(path).stem


def aliases(path) -> list[str]:
    """Les autres noms sous lesquels un texte peut nommer la police (famille, nom PostScript…)."""
    return names(path)[1:]


class _Font:
    """Une police Type 1 lue : ses glyphes, sa table caractère → glyphe, ses mesures, son crénage."""

    def __init__(self, path: str):
        from fontTools import agl, t1Lib
        t1 = t1Lib.T1Font(path)
        t1.parse()
        self.font = t1.font
        self.glyphs = t1.getGlyphSet()
        fm = self.font.get('FontMatrix') or [0.001]
        self.upem = 1.0 / float(fm[0]) if fm and float(fm[0]) > 0 else UPEM
        bb = self.font.get('FontBBox') or [0, -200, 0, 800]
        self.bbox = [float(v) for v in bb]
        self.cmap: dict[int, str] = {}
        for g in self.glyphs.keys():                  # noms de glyphes Adobe : « eacute » → é
            u = agl.toUnicode(g)
            if len(u) == 1:
                self.cmap.setdefault(ord(u), g)
        enc = self.font.get('Encoding')
        # codes Windows (cp1252) du codage de la police. Jeu symbole du .pfm : toute la table, qui l'emporte sur les
        # noms Adobe (Symbol met « alpha » en 0x61 : « a » rend α, comme sous Windows et dans TypeEdit) ; sans .pfm
        # (ou .pfm illisible), codage qui n'est pas latin (`standard_like`) : toute la table, après les noms Adobe.
        # .pfm ANSI (ou d'un autre jeu), quel que soit le codage : par noms de glyphes, comme Windows — seulement les
        # glyphes sans nom Adobe à leur code (les places de StandardEncoding, 0xE1 « AE », ou de MacRoman, 0x8A « ä »,
        # ne sont pas celles de Windows)
        if isinstance(enc, (list, tuple)):
            pfm = companion(path, '.pfm')
            got = pfm_style(pfm) if pfm is not None else None
            symbol = bool(got) and got[2] == SYMBOL_CHARSET
            whole = symbol or (got is None and not standard_like(enc))   # .pfm illisible : comme sans .pfm
            for code, g in enumerate(enc[:256]):
                if not g or g == '.notdef' or g not in self.glyphs:
                    continue
                if whole or len(agl.toUnicode(g)) != 1:
                    ch = bytes([code]).decode('cp1252', errors='ignore') or chr(code)
                    if symbol:
                        self.cmap[ord(ch)] = g
                    else:
                        self.cmap.setdefault(ord(ch), g)
        a = companion(path, '.afm')
        self.afm = afm(str(a)) if a is not None else {'kern': {}}


def standard_like(enc) -> bool:
    """Le codage est latin : StandardEncoding, partiel, complété (Euro en 0x80…) ou retouché (quelques cases
    remplacées), ISOLatin1, MacRoman… — au moins 3 lettres A-Z, a-z à leur place, et 3 fois plus que de cases de
    lettres données à d'autres glyphes (une police de symboles y met les siens : « alpha » en 0x61). Moins de preuves :
    aucune case de lettre donnée à un autre glyphe, et là où StandardEncoding et lui nomment un glyphe, le même."""
    from fontTools import agl
    from fontTools.encodings.StandardEncoding import StandardEncoding
    good = bad = 0
    for code in (*range(0x41, 0x5B), *range(0x61, 0x7B)):
        g = enc[code] if code < len(enc) else None
        if g and g != '.notdef':
            if g == chr(code) or agl.toUnicode(g) == chr(code):
                good += 1
            else:
                bad += 1
    if good >= 3 and good >= 3 * bad:
        return True
    if bad:                                          # peu de lettres, une seule à une autre place : symboles
        return False
    for code, g in enumerate(enc[:256]):
        std = StandardEncoding[code] if code < len(StandardEncoding) else '.notdef'
        if g and g != '.notdef' and std != '.notdef' and g != std:
            return False
    return True


@functools.lru_cache(maxsize=16)
def load(path: str) -> _Font:
    return _Font(path)


def glyph(path, char: str) -> tuple:
    """(tracé en unités de la police, avance hsbw) ; caractère absent : vide."""
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from .fonts import _Pen
    f = load(str(path))
    g = f.cmap.get(ord(char))
    if g is None:
        return Path(), 0.0
    rec = DecomposingRecordingPen(f.glyphs)
    f.glyphs[g].draw(rec)
    pen = _Pen()
    for op, args in rec.value:
        getattr(pen, op)(*args)
    pen._flush(False)
    return Path(pen.contours), float(getattr(f.glyphs[g], 'width', 0.0) or 0.0)


def metrics(path) -> dict:
    """Unités par cadratin (matrice de la police), ascendante et descendante (Ascender / Descender de l'.afm, sinon
    la boîte de la police), hauteur des capitales mesurée sur le « H » (sinon CapHeight de l'.afm, sinon 70 % de
    l'ascendante)."""
    f = load(str(path))
    ascent = float(f.afm['Ascender']) if f.afm.get('Ascender') else f.bbox[3]
    descent = -float(f.afm['Descender']) if f.afm.get('Descender') else -f.bbox[1]
    cap = 0.0
    g, _adv = glyph(path, 'H')
    if g:
        cap = g.bbox()[3]
    if cap <= 0:
        cap = float(f.afm.get('CapHeight') or 0.7 * ascent)
    return {'upem': f.upem, 'ascent': ascent, 'descent': descent, 'cap': cap}


def kerning(path, left: str, right: str) -> float:
    f = load(str(path))
    a, b = f.cmap.get(ord(left)), f.cmap.get(ord(right))
    if a is None or b is None:
        return 0.0
    return float(f.afm['kern'].get((a, b), 0.0))


def characters(path):
    return load(str(path)).cmap.keys()


def clear() -> None:
    load.cache_clear()
    afm.cache_clear()
    _GEN[0] += 1                                     # l'inventaire en cours (un autre fil) relira tout
