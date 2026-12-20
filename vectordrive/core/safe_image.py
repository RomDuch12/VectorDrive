"""Décoder une image venue d'un fichier ou d'un document : le seul endroit où Qt reçoit des octets inconnus (15/12).

Livré à lui-même, `QImageReader` devine le format d'après le contenu : un SVG renommé .tif (ou rangé comme image dans un
.vdz) va au module SVG de Qt, qui ouvre le chemin de ses `<image>` — un fichier du poste ou d'un partage, lu sans un
clic. Ici la signature est vérifiée d'abord (une image en pixels connue, jamais SVG ni PDF), son format est imposé, la
détection automatique est coupée, et la taille annoncée est bornée avant tout décodage (bombe d'image).

Lecture d'une image choisie par l'utilisateur (réduite si elle est grande, HEIC…) : `io.raster.load_image`, qui passe
par `reader`.
"""
from __future__ import annotations

#: pixels d'une image décodée au plus (256 Mo en 32 bits) : au-delà, réduite à la lecture ; le document garde ses octets
MAX_PIXELS = 64_000_000
#: pixels annoncés au-delà desquels rien n'est décodé (bombe d'image : 2 Go) ; dit à l'ouverture (`problem`)
MAX_SOURCE = 500_000_000
#: (format de Qt, débuts de contenu)
SIGNATURES = (('png', (b'\x89PNG\r\n\x1a\n',)), ('jpg', (b'\xff\xd8',)), ('gif', (b'GIF87a', b'GIF89a')),
              ('bmp', (b'BM',)), ('tiff', (b'II*\0', b'MM\0*', b'II+\0', b'MM\0+')))
HEAD = 16                                                # octets qu'il faut pour `kind`


def kind(head: bytes) -> str:
    """Le format d'une image d'après ses premiers octets ; '' : pas une image en pixels connue."""
    head = bytes(head[:HEAD])
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'webp'
    return next((f for f, starts in SIGNATURES if head.startswith(starts)), '')


def reader(source):
    """Un `QImageReader` sur `source` (octets, ou chemin d'un fichier), format imposé ; None : pas une image en pixels
    connue. Rien n'est décodé. OSError si le fichier ne se lit pas."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImageReader
    data = isinstance(source, (bytes, bytearray, memoryview))
    if data:
        head = bytes(source[:HEAD])
    else:
        with open(source, 'rb') as f:
            head = f.read(HEAD)
    fmt = kind(head)
    if not fmt:
        return None
    if data:
        buf = QBuffer()
        buf.setData(QByteArray(bytes(source)))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        r = QImageReader(buf, fmt.encode())
        r._kept = buf                                    # (Qt n'en garde que l'adresse)
    else:
        r = QImageReader(str(source), fmt.encode())
    r.setAutoDetectImageFormat(False)
    r.setDecideFormatFromContent(False)
    return r


def size_of(r) -> tuple:
    """(largeur, hauteur) annoncées par le lecteur `r`, en pixels ; (0, 0) : inconnues, donc rien à décoder."""
    s = r.size() if r is not None else None
    if s is None or not s.width() or not s.height():
        return 0, 0
    return abs(s.width()), abs(s.height())               # (un BMP écrit de haut en bas a une hauteur négative)


def decode(data, max_pixels: int | None = None):
    """QImage des octets `data`, comme `QImage.fromData` ; réduite si elle a plus de `max_pixels` (`MAX_PIXELS` :
    affichage, rapports ; `MAX_SOURCE` : jamais réduite, quand ses pixels remplaceront ceux du document). Nulle si ce
    n'est pas une image en pixels connue, si elle est abîmée, ou si elle annonce plus de `MAX_SOURCE` pixels."""
    import math

    from PySide6.QtCore import QSize
    from PySide6.QtGui import QImage, QImageReader
    if max_pixels is None:
        kept, q = _READY.pop(id(data), (None, None))
        if kept is data and q is not None:
            return q
    r = reader(data or b'')
    w, h = size_of(r)
    if not w or w * h > MAX_SOURCE:
        return QImage()
    cap = MAX_PIXELS if max_pixels is None else max_pixels
    if w * h > cap:
        k = math.sqrt(cap / (w * h))
        r.setScaledSize(QSize(max(1, int(w * k)), max(1, int(h * k))))
    if 8 * w * h > 256 * 1024 * 1024:
        QImageReader.setAllocationLimit(0)               # (la taille est déjà bornée ici)
    return r.read()


#: grandes images réduites d'avance dans le fil de calcul (`prepare`), prises une fois : {id des octets : (octets,
#: QImage)}
_READY: dict = {}


def dib_size(data) -> tuple:
    """(largeur, hauteur) d'un DIB ; (0, 0) : trop court."""
    import struct
    if len(data) < 16:
        return 0, 0
    w, h = struct.unpack_from('<ii', data, 4)
    return abs(w), abs(h)


def problem(data, fmt: str = '') -> str:
    """Pourquoi l'image `data` d'un document ne sera pas montrée, '' si elle le sera (sans la décoder)."""
    from ..i18n import tr
    if not data:
        return ''
    w, h = dib_size(data) if fmt == 'dib' else size_of(reader(data))
    if w * h > MAX_SOURCE:
        return tr('image trop grande pour être montrée : {0} × {1} px (500 millions de pixels au plus)').format(w, h)
    return '' if w else tr('image non montrée : son format n’est pas reconnu, ou elle est abîmée')


def prepare(doc) -> None:
    """Après la lecture d'un document, dans le fil de calcul : ses images qui ne se verront pas sont dites en tête du
    compte rendu (une image ne disparaît jamais sans un mot), les très grandes sont réduites d'avance (des secondes,
    sinon prises au premier repeint)."""
    from .document import Image
    notes: list = []
    _READY.clear()
    for it in doc.iter_leaves():
        if not isinstance(it, Image) or not it.data:
            continue
        why = problem(it.data, it.fmt)
        if why:
            if why not in notes:
                notes.append(why)
        elif it.fmt != 'dib' and len(_READY) < 2 and id(it.data) not in _READY:
            w, h = size_of(reader(it.data))
            if w * h > MAX_PIXELS:
                _READY[id(it.data)] = (it.data, decode(it.data))
    doc.report[:0] = notes
