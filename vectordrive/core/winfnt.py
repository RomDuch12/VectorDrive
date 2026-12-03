"""Polices à traits de Windows (.fon vectoriels : Modern, Roman, Script), lues comme polices monotrait : traits
ouverts, gravés en un passage, comme les polices intégrées « VD Trait » et « VD Géo » (demande du 01/12).

Format, d'après sa spécification publique (Microsoft, « Font-File Format », KB Q65123, et le chapitre « Font File
Format » du kit des pilotes de Windows 3.1) : un .fon est un exécutable NE dont les ressources RT_FONT (type 0x8008)
sont des fichiers FNT. En-tête FNT (versions 1.0, 2.0, 3.0) : dfType bit 0 = police vectorielle ; dfPixHeight :
hauteur de la grille de dessin ; dfAscent : ligne de base sous le haut de la case ; dfPixWidth 0 : chasse variable ;
dfFirstChar…dfLastChar ; dfFace : décalage du nom ; dfBitsOffset : début des traits. La table des caractères suit
l'en-tête (octet 117 en version 1.0, 118 en 2.0, 148 en 3.0) : dfLastChar − dfFirstChar + 2 entrées (une de plus pour
la longueur du dernier) de 4 octets (décalage, largeur) en chasse variable, 2 octets (décalage) en chasse fixe.
Traits : couples (x, y) relatifs à la position de la plume, signés sur un octet (deux si la grille dépasse 128) ; la
valeur −128 (−32768) lève la plume pour le couple suivant ; origine en haut à gauche de la case, y vers le bas.

Les .fon bitmap (polices d'écran : pas de tracé) ne sont pas des polices pour VectorDrive : listés au diagnostic des
polices (`why`). Format enregistré par le cœur (`fontformats.CORE`).
"""
from __future__ import annotations

import functools
import pathlib
import struct

from .geom import Contour, Line, Path

EXTENSIONS = ('.fon',)
RT_FONT = 0x8008
#: début de la table des caractères selon la version de l'en-tête FNT
CHAR_TABLE = {0x100: 117, 0x200: 118, 0x300: 148}


def resources(data: bytes) -> list[bytes]:
    """Les ressources RT_FONT (fichiers FNT) d'un exécutable NE ; pas un exécutable NE : erreur ValueError."""
    if data[:2] != b'MZ' or len(data) < 0x40:
        raise ValueError('pas un exécutable')
    ne, = struct.unpack_from('<I', data, 0x3C)
    if data[ne:ne + 2] != b'NE':
        raise ValueError('pas un exécutable NE')
    rt = ne + struct.unpack_from('<H', data, ne + 0x24)[0]
    shift, = struct.unpack_from('<H', data, rt)
    p = rt + 2
    out = []
    while True:
        tid, count = struct.unpack_from('<HH', data, p)
        if tid == 0:
            break
        p += 8
        for _ in range(count):
            off, length = struct.unpack_from('<HH', data, p)
            p += 12
            if tid == RT_FONT:
                out.append(data[off << shift:(off << shift) + (length << shift)])
    return out


class Fnt:
    """Une police FNT vectorielle : nom, grille, table des caractères, traits."""

    def __init__(self, f: bytes):
        self.version, = struct.unpack_from('<H', f, 0)
        typ, = struct.unpack_from('<H', f, 66)
        self.vector = bool(typ & 1)
        self.ascent, = struct.unpack_from('<H', f, 74)
        self.internal, = struct.unpack_from('<H', f, 76)
        self.charset = f[85]
        self.pix_width, self.pix_height = struct.unpack_from('<HH', f, 86)
        self.max_width, = struct.unpack_from('<H', f, 93)
        self.first, self.last = f[95], f[96]
        face, = struct.unpack_from('<I', f, 105)
        self.bits, = struct.unpack_from('<I', f, 113)
        self.name = f[face:f.index(b'\0', face)].decode('cp1252', errors='replace').strip() if face else ''
        self.data = f
        self.wide = self.pix_height > 128 or self.max_width > 128      # traits sur deux octets
        self.table: list[tuple[int, int]] = []
        if self.vector:
            at = CHAR_TABLE.get(self.version & 0xFF00, 117)
            n = self.last - self.first + 2
            if self.pix_width == 0:
                self.table = [struct.unpack_from('<HH', f, at + 4 * k) for k in range(n)]
            else:
                self.table = [(struct.unpack_from('<H', f, at + 2 * k)[0], self.pix_width) for k in range(n)]

    @property
    def encoding(self) -> str:
        """Le jeu de caractères de ses codes : Windows ANSI (cp1252), Latin-1 pour une police de symboles. Modern,
        Roman et Script se déclarent OEM (255) mais leurs lettres accentuées sont aux places de Windows ANSI (vu en
        les dessinant : « é » en 0xE9)."""
        return 'latin-1' if self.charset == 2 else 'cp1252'

    def code(self, char: str) -> int | None:
        """Le code de la police d'un caractère, None s'il n'en a pas."""
        try:
            b = char.encode(self.encoding)
        except UnicodeEncodeError:
            return None
        return b[0] if len(b) == 1 and self.first <= b[0] <= self.last else None

    def strokes(self, code: int) -> tuple[list, float]:
        """(traits : listes de points dans la grille, y vers le bas ; largeur) du caractère `code`."""
        k = code - self.first
        start, width = self.table[k]
        end = self.table[k + 1][0]
        size = 2 if self.wide else 1
        fmt, mark = ('<h', -32768) if self.wide else ('<b', -128)
        x = y = 0
        runs: list = []
        cur = None
        up = False
        p, stop = self.bits + start, self.bits + end
        while p + size <= stop:
            v, = struct.unpack_from(fmt, self.data, p)
            p += size
            if v == mark:
                up = True
                continue
            if p + size > stop:
                break
            dy, = struct.unpack_from(fmt, self.data, p)
            p += size
            nx, ny = x + v, y + dy
            if up or cur is None:
                if cur is not None and len(cur) > 1:
                    runs.append(cur)
                cur = [(nx, ny)] if up else [(x, y), (nx, ny)]
                up = False
            else:
                cur.append((nx, ny))
            x, y = nx, ny
        if cur is not None and len(cur) > 1:
            runs.append(cur)
        return runs, float(width)


def _vector_fonts(path) -> list:
    return [f for f in (Fnt(r) for r in resources(pathlib.Path(path).read_bytes())) if f.vector]


@functools.lru_cache(maxsize=16)
def load(path: str) -> Fnt:
    """La première police vectorielle du fichier ; aucune : erreur ValueError."""
    got = _vector_fonts(path)
    if not got:
        raise ValueError('police bitmap')
    return got[0]


def font_name(path) -> str | None:
    """Le nom de la police vectorielle du fichier ; un .fon bitmap : None (pas une police à graver)."""
    try:
        got = _vector_fonts(path)
    except (ValueError, struct.error, IndexError):
        return None
    return (got[0].name or pathlib.Path(path).stem) if got else None


def why(path) -> str:
    """Pourquoi ce .fon n'est pas lu : 'bitmap' (police d'écran), 'inconnu' (exécutable 32 bits « PE », format
    non lu), sinon 'abime'."""
    try:
        data = pathlib.Path(path).read_bytes()
    except OSError:
        return 'abime'
    try:
        return 'bitmap' if resources(data) else 'abime'
    except (ValueError, struct.error, IndexError):
        pass
    try:
        ne, = struct.unpack_from('<I', data, 0x3C)
        return 'inconnu' if data[:2] == b'MZ' and data[ne:ne + 4] == b'PE\0\0' else 'abime'
    except struct.error:
        return 'abime'


def glyph(path, char: str) -> tuple:
    """(traits ouverts, y vers le haut depuis la ligne de base, en unités de la grille ; avance)."""
    f = load(str(path))
    code = f.code(char)
    if code is None:
        return Path(), 0.0
    runs, width = f.strokes(code)
    contours = []
    for run in runs:
        pts = [(float(px), float(f.ascent - py)) for px, py in run]
        segs = [Line(a, b) for a, b in zip(pts, pts[1:]) if a != b]
        if segs:
            contours.append(Contour(segs, len(segs) > 1 and pts[0] == pts[-1]))
    return Path(contours), width


def metrics(path) -> dict:
    """Grille de la police : hauteur de la case (cadratin), ascendante, descendante ; capitales mesurées sur le « H »
    (sinon l'ascendante moins l'interligne interne)."""
    f = load(str(path))
    cap = 0.0
    g, _adv = glyph(path, 'H')
    if g:
        cap = g.bbox()[3]
    if cap <= 0:
        cap = float(f.ascent - f.internal) or float(f.ascent)
    return {'upem': float(f.pix_height or f.ascent or 1), 'ascent': float(f.ascent),
            'descent': float(max(0, f.pix_height - f.ascent)), 'cap': cap}


def characters(path):
    f = load(str(path))
    out = []
    for code in range(max(f.first, 0x20), f.last + 1):
        try:
            ch = bytes([code]).decode(f.encoding)
        except UnicodeDecodeError:
            continue
        if f.strokes(code)[0] or ch == ' ':
            out.append(ord(ch))
    return out


def clear() -> None:
    load.cache_clear()
