"""Images bitmap : ouverture d'une image comme document (à sa taille
réelle, d'après sa résolution) et export du dessin en PNG ou JPEG.

Qt (QtGui) sert au décodage et au rendu ; il faut une QGuiApplication
(l'interface en a une ; les outils en ligne de commande en créent une).
"""
from __future__ import annotations

import pathlib
import struct
from dataclasses import dataclass

from ..core import safe_image, underlay
from ..core.document import Document, Group, Image, Shape, Text
from ..core.geom import Affine, Path
from .heif import HEIF_EXT

MM_PER_INCH = 25.4
#: images lues (Ouvrir, Importer, Vectoriser, Photo, rapports, logos) ; HEIC, HEIF, AVIF : par `io.heif`
IMAGE_EXT = ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.gif', '.webp') + HEIF_EXT


def image_patterns(exts=IMAGE_EXT) -> str:
    """'*.png *.jpg …' : les extensions d'images pour le filtre d'une boîte Ouvrir."""
    return ' '.join('*' + e for e in exts)


def _app():
    from PySide6.QtGui import QGuiApplication
    return QGuiApplication.instance() or QGuiApplication([])


def qimage_of(item):
    """QImage d'un objet Image du dessin (DIB comme TypeEdit, PNG…) ; None
    si elle ne se lit pas."""
    if item.fmt == 'dib':
        from ..ui.canvas import dib_to_qimage
        q = dib_to_qimage(item.data)
    else:
        q = safe_image.decode(item.data)
    return None if q is None or q.isNull() else q


# --- lecture ----------------------------------------------------------------------

def image_size_mm(img, default_dpi: float = 96.0) -> tuple[float, float]:
    """Taille en mm d'une QImage d'après sa résolution (96 dpi si absente)."""
    dpmx, dpmy = img.dotsPerMeterX(), img.dotsPerMeterY()
    dx = dpmx / 1000.0 if dpmx > 100 else default_dpi / MM_PER_INCH
    dy = dpmy / 1000.0 if dpmy > 100 else default_dpi / MM_PER_INCH
    return img.width() / dx, img.height() / dy


def _jpeg_facts(raw: bytes) -> tuple:
    """((ppp en x, en y) de l'EXIF ou None, la fin du fichier est-elle là ?) d'un JPEG. La résolution de l'EXIF ne sert
    que si l'en-tête JFIF n'en donne pas ; 72 y veut dire « inconnue » (norme EXIF)."""
    at, dpi, jfif = 2, None, False
    while at + 4 <= len(raw) and raw[at] == 0xFF:
        kind, size = raw[at + 1], int.from_bytes(raw[at + 2:at + 4], 'big')
        if kind == 0xFF:
            at += 1
            continue
        part = raw[at + 4:at + 2 + size]
        if kind == 0xE0 and part[:5] == b'JFIF\0' and len(part) >= 12:
            jfif = part[7] in (1, 2) and part[8:12] != b'\0\1\0\1'
        elif kind == 0xE1 and part[:6] == b'Exif\0\0' and dpi is None:
            dpi = _exif_dpi(part[6:])
        elif kind == 0xDA:                               # les pixels : FF D9 n'y est jamais que la fin
            return (None if jfif else dpi), raw.find(b'\xff\xd9', at + 2 + size) >= 0
        at += 2 + size
    return (None if jfif else dpi), True                 # forme inhabituelle : on ne dit rien


def _exif_dpi(tiff: bytes):
    order = {b'II': '<', b'MM': '>'}.get(tiff[:2])
    if order is None:
        return None
    try:
        at = struct.unpack_from(order + 'I', tiff, 4)[0]
        got = {}
        for k in range(struct.unpack_from(order + 'H', tiff, at)[0]):
            tag, _type, _n, value = struct.unpack_from(order + 'HHII', tiff, at + 2 + 12 * k)
            if tag in (0x011A, 0x011B):
                a, b = struct.unpack_from(order + 'II', tiff, value)
                got[tag] = a / b
            elif tag == 0x0128:
                got[tag] = struct.unpack_from(order + 'H', tiff, at + 2 + 12 * k + 8)[0]
        k = MM_PER_INCH / 10.0 if got.get(0x0128) == 3 else 1.0              # par cm
        x, y = got[0x011A] * k, got[0x011B] * k
    except (struct.error, ZeroDivisionError, KeyError):
        return None
    return (x, y) if 10.0 <= x <= 10000.0 and 10.0 <= y <= 10000.0 and (round(x), round(y)) != (72, 72) else None


def _facts(path, fmt: bytes, img) -> list:
    """Ce que Qt ne dit pas d'une image lue : résolution notée dans l'EXIF seul (posée sur `img`), pages suivantes d'un
    TIFF, fin manquante (le bas de l'image est alors gris ou noir, sans erreur)."""
    from ..i18n import tr
    notes, cut = [], False
    if fmt in (b'jpg', b'jpeg'):
        dpi, whole = _jpeg_facts(pathlib.Path(path).read_bytes())
        cut = not whole
        if dpi:
            img.setDotsPerMeterX(round(dpi[0] / MM_PER_INCH * 1000.0))
            img.setDotsPerMeterY(round(dpi[1] / MM_PER_INCH * 1000.0))
    elif fmt == b'gif':
        with open(path, 'rb') as f:
            f.seek(max(0, pathlib.Path(path).stat().st_size - 1024))
            cut = not f.read().rstrip(b'\0').endswith(b';')
    elif fmt == b'bmp':
        with open(path, 'rb') as f:
            head = f.read(54)
        if len(head) == 54 and struct.unpack_from('<I', head, 14)[0] >= 40:
            start, (w, h) = struct.unpack_from('<I', head, 10)[0], struct.unpack_from('<ii', head, 18)
            bits, packed = struct.unpack_from('<HI', head, 28)
            cut = packed in (0, 3) and pathlib.Path(path).stat().st_size < start + (w * bits + 31) // 32 * 4 * abs(h)
    elif fmt == b'tiff':
        pages = safe_image.reader(path).imageCount()     # (un lecteur neuf : celui-ci a fini sa lecture)
        if pages > 1:
            notes.append(tr('{0} pages dans ce fichier : seule la première est lue').format(pages))
    if cut:
        notes.insert(0, tr('image coupée avant la fin (téléchargement ou copie interrompus) : le bas manque'))
    return notes


#: pixels au-delà desquels une image est réduite à l'ouverture (≈ 7 000 × 7 000, 200 Mo décodés)
MAX_PIXELS = 50_000_000
#: pixels au-delà desquels une image n'est pas lue du tout ; un JPEG, réduit pendant le décodage, n'a pas cette limite
MAX_SOURCE = safe_image.MAX_SOURCE


def load_image(path, max_pixels: int | None = None):
    """QImage d'un fichier image, quelle que soit sa taille. Qt refuse par
    défaut toute image de plus de 256 Mo décodés (une photo de 8 200 px de
    côté) : la limite est levée, et une image de plus de `max_pixels` est
    réduite à la lecture (JPEG : décodage réduit, l'original n'est jamais
    chargé). Rend (image, taille d'origine en px, remarque ou None) ;
    ValueError avec la raison de Qt si elle ne se lit pas."""
    import math
    _app()
    from . import heif
    cap = MAX_PIXELS if max_pixels is None else max_pixels
    if heif.is_heif(path) and not heif.qt_reads(path):  # HEIC, HEIF, AVIF : le décodeur du poste (redressée, sRGB)
        return heif.load(path, cap)
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QImageReader
    QImageReader.setAllocationLimit(0)
    r = safe_image.reader(path)                          # format d'après la signature, jamais un SVG ni un PDF
    if r is None:
        raise ValueError(f'image illisible : {pathlib.Path(path).name} (son contenu n\'est pas une image)')
    w, h = safe_image.size_of(r)
    if not w:
        raise ValueError(f'image illisible : {pathlib.Path(path).name} ({r.errorString()})')
    if w * h > MAX_SOURCE and bytes(r.format()) not in (b'jpg', b'jpeg'):
        raise ValueError(f'image trop grande : {pathlib.Path(path).name} ({w} × {h} px, soit '
                         f'{w * h / 1e6:.0f} millions de pixels ; {MAX_SOURCE / 1e6:.0f} au plus). La réduire dans un '
                         'logiciel d\'images, ou la numériser à une résolution plus faible.')
    r.setAutoTransform(True)                         # photo de téléphone : redressée d'après l'orientation EXIF
    size = r.size()
    note = None
    if size.isValid() and cap and size.width() * size.height() > cap:
        k = math.sqrt(cap / (size.width() * size.height()))
        w, h = max(1, int(size.width() * k)), max(1, int(size.height() * k))
        r.setScaledSize(QSize(w, h))
        note = f'image réduite de {size.width()} × {size.height()} à {w} × {h} px à l\'ouverture'
    img = r.read()
    if img.isNull():
        raise ValueError(f'image illisible : {pathlib.Path(path).name} ({r.errorString()})')
    fmt = bytes(r.format())
    more = _facts(path, fmt, img)
    if r.transformation().value & 4:                     # la résolution tourne avec l'image
        dx, dy = img.dotsPerMeterX(), img.dotsPerMeterY()
        img.setDotsPerMeterX(dy)
        img.setDotsPerMeterY(dx)
    if size.isValid() and r.transformation().value & 4:  # tournée d'un quart de tour : côtés échangés
        size = QSize(size.height(), size.width())
        if note:
            note = note.replace(f'à {w} × {h} px', f'à {h} × {w} px')
    return img, (size if size.isValid() else img.size()), ' ; '.join([*more, *filter(None, [note])]) or None


def read_qimage(path, max_pixels: int | None = None):
    """QImage d'un fichier image (HEIC compris, photo redressée, grande image réduite) ; nulle si elle ne se lit
    pas (le message : `heif.problem`)."""
    from PySide6.QtGui import QImage
    if not path:
        return QImage()
    try:
        return load_image(path, max_pixels)[0]
    except (ValueError, OSError):
        return QImage()


def pixel_size(path) -> tuple[int, int] | None:
    """(largeur, hauteur) en pixels d'une image, sans la décoder quand Qt sait la lire (HEIC : décodée une fois
    tant que le fichier ne change pas) ; None si elle ne se lit pas."""
    _app()
    from . import heif
    if heif.is_heif(path) and not heif.qt_reads(path):
        try:
            return heif.pixel_size(path)
        except (ValueError, OSError):
            return None
    try:
        w, h = safe_image.size_of(safe_image.reader(path))
    except OSError:
        return None
    return (w, h) if w else None


def read(path) -> Document:
    from PySide6.QtCore import QBuffer, QIODevice
    img, orig, note = load_image(path)
    w_mm, h_mm = image_size_mm(img)
    if (img.width(), img.height()) != (orig.width(), orig.height()):     # réduite : taille réelle de l'original
        w_mm, h_mm = w_mm * orig.width() / img.width(), h_mm * orig.height() / img.height()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, 'PNG')
    im = Image(data=bytes(buf.data()), fmt='png', matrix=Affine(w_mm, 0, 0, -h_mm, 0, h_mm),
               name=pathlib.Path(path).stem)
    doc = Document(source_path=str(path), source_format='image')
    doc.add(im)
    doc.report.append(f'image {orig.width()} × {orig.height()} px, {w_mm:.1f} × {h_mm:.1f} mm')
    if note:
        doc.report.append(note)
    return doc


def to_dib(data: bytes, fmt: str) -> bytes | None:
    """Image (PNG, JPEG…) → DIB 24 bits (BITMAPINFOHEADER + pixels), la
    forme que TypeEdit range dans ses VND."""
    if fmt == 'dib':
        return data
    _app()
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter
    img = safe_image.decode(data)
    if img.isNull():
        return None
    flat = QImage(img.size(), QImage.Format.Format_RGB888)
    flat.fill(QColor('white'))
    p = QPainter(flat)
    p.drawImage(0, 0, img)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    flat.save(buf, 'BMP')
    bmp = bytes(buf.data())
    return bmp[14:] if bmp[:2] == b'BM' else None


# --- export -------------------------------------------------------------------------

@dataclass
class RasterSpec:
    dpi: float = 300.0
    transparent: bool = False
    include_plate: bool = True
    margin: float = 2.0              # mm autour du dessin
    line_mm: float = 0.1             # épaisseur des traits (mm)
    filled: bool = False             # contours fermés remplis (pair-impair)
    parity: bool = False             # coloration pair-impair, comme à l'écran (`ui.parity_fill`) ; passe avant `filled`
    tool_widths: bool = True         # largeur de l'outil quand elle est connue
    tool_colors: bool = True         # traits à la couleur de leur outil (sinon noirs)
    orientation: bool = False        # sens des contours : vert horaire, bleu anti-horaire, noir ouvert


def _leaves(items):
    for it in items:
        if not it.visible:
            continue
        if isinstance(it, Group):
            yield from _leaves(it.children)
        else:
            yield it


def render(doc: Document, spec: RasterSpec):
    """Dessin → QImage à `spec.dpi` (repère : y vers le haut) ; une plaque de reprise posée n'y est pas, sauf
    choisie exprès (`export_dialog.export_items` ôte alors sa marque) - question 43 du 17/11."""
    _app()
    from ..cam.fixture import without_plates
    doc = without_plates(doc)
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QTransform
    bb = doc.bbox(include_plate=spec.include_plate and doc.plate is not None)
    if not bb:
        raise ValueError('dessin vide : rien à exporter')
    m = spec.margin
    x0, y0, x1, y1 = bb[0] - m, bb[1] - m, bb[2] + m, bb[3] + m
    k = spec.dpi / MM_PER_INCH                    # px par mm
    W, H = max(1, int(round((x1 - x0) * k))), max(1, int(round((y1 - y0) * k)))
    if W * H > 400_000_000:
        raise ValueError(f'image trop grande ({W} × {H} px) : baisser la résolution')
    img = QImage(W, H, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0) if spec.transparent else QColor('white'))
    dpm = int(round(k * 1000))
    img.setDotsPerMeterX(dpm)
    img.setDotsPerMeterY(dpm)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    view = QTransform(k, 0, 0, -k, -x0 * k, y1 * k)

    def qpath(path: Path) -> QPainterPath:
        q = QPainterPath()
        q.setFillRule(Qt.FillRule.OddEvenFill)
        for poly, closed in ((c.flatten(0.25 / k), c.closed) for c in path.contours if c.segments):
            q.moveTo(*poly[0])
            for pt in poly[1:]:
                q.lineTo(*pt)
            if closed:
                q.closeSubpath()
        return q
    if spec.include_plate and doc.plate is not None and doc.plate.visible:
        from ..core import geom
        pl = doc.plate
        p.setTransform(view)
        p.setPen(QPen(QColor('#8a7a50'), 0))
        p.setBrush(QColor('#e8e2d0'))
        p.drawPath(qpath(Path([geom.rect(pl.x, pl.y, pl.width, pl.height, pl.corner_radius)])))
    def filled(leaf) -> bool:
        return not spec.parity and bool(spec.filled or getattr(leaf, 'filled', False))

    def look(leaf) -> tuple:                             # pour `underlay.sink`
        if isinstance(leaf, Image):
            return leaf, leaf.matrix
        return None, (getattr(leaf, 'path', None) or getattr(leaf, 'outline', None)) if filled(leaf) else None
    leaves = [leaf for L in doc.layers if L.visible for leaf in _leaves(L.items)]

    def picture(leaf) -> None:
        q = qimage_of(leaf)
        if q is None:
            return
        mm = leaf.matrix
        t = QTransform(mm.a / q.width(), mm.b / q.width(), mm.c / q.height(), mm.d / q.height(), mm.e, mm.f)
        p.setTransform(t * view)
        p.setOpacity(underlay.view_of(leaf)['opacite'])
        p.drawImage(0, 0, q)
        p.setOpacity(1.0)
    page, fills, early, drawn = None, {}, {}, set()
    if spec.parity:                                      # 22/12 : les teintes de l'écran, au même rang que là
        from ..ui.parity_fill import PageFill
        page = PageFill(doc, W, H, k, view, spec.tool_colors)
        under = {id(leaf) for leaf in leaves
                 if isinstance(leaf, Image) and underlay.rule() and underlay.goes_under(leaf)}
        fills, early = page.plan(_leaves, under)
    for leaf in underlay.sink(leaves, look):             # 19/12 : les images sous les contours, comme à l'écran
        if fills and id(leaf) in fills:
            for im in early.get(id(leaf), ()):
                picture(im)
                drawn.add(id(im))
            page.paint(p, fills.pop(id(leaf)))
        p.setTransform(view)
        if isinstance(leaf, Image):
            if id(leaf) not in drawn:
                picture(leaf)
            continue
        path = leaf.path if isinstance(leaf, Shape) else (leaf.outline if isinstance(leaf, Text) else None)
        if not path:
            continue
        color = QColor(doc.item_color(leaf) if spec.tool_colors else '#000000')
        tw = doc.tool_width(leaf.tool) if spec.tool_widths else 0.0
        pen = QPen(color, tw if tw > 0 else max(spec.line_mm, 0.0))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        if filled(leaf):
            c2 = QColor(color)
            p.setBrush(c2)
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
        if spec.orientation:
            from ..core.orient import COLORS, split
            if p.brush().style() != Qt.BrushStyle.NoBrush:
                p.setPen(Qt.PenStyle.NoPen)
                p.drawPath(qpath(path))
                p.setBrush(Qt.BrushStyle.NoBrush)
            for key, part in split(path).items():
                op = QPen(pen)
                op.setColor(QColor(COLORS[key]))
                p.setPen(op)
                p.drawPath(qpath(part))
            continue
        p.drawPath(qpath(path))
    if None in fills:                                    # groupe fini par une image : ses teintes, par-dessus
        page.paint(p, fills.pop(None))
    p.end()
    return img


def write(doc: Document, path, spec: RasterSpec | None = None) -> None:
    spec = spec or RasterSpec()
    img = render(doc, spec)
    suffix = pathlib.Path(path).suffix.lower()
    if suffix in ('.jpg', '.jpeg', '.bmp'):                # sans transparence : fond blanc
        from PySide6.QtGui import QColor, QImage, QPainter
        flat = QImage(img.size(), QImage.Format.Format_RGB32)
        flat.fill(QColor('white'))
        flat.setDotsPerMeterX(img.dotsPerMeterX())
        flat.setDotsPerMeterY(img.dotsPerMeterY())
        p = QPainter(flat)
        p.drawImage(0, 0, img)
        p.end()
        img = flat
    ok = img.save(str(path), None, 92 if suffix in ('.jpg', '.jpeg') else -1)
    if not ok:
        raise ValueError(f'écriture impossible : {path}')


def dib_info(data: bytes) -> tuple[int, int, int]:
    """(largeur, hauteur, bits par pixel) d'une DIB."""
    _h, w, hh, _pl, bpp = struct.unpack_from('<IiiHH', data, 0)
    return w, abs(hh), bpp
