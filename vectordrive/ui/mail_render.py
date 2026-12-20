"""L'aperçu d'une pièce jointe, calculé : image, page d'un PDF ou d'un .ai, dessin (contours et dimensions), texte.

Aucune fenêtre ici : `work` tourne dans un processus à part (`core.guarded_process`), appelé par `ui.mail_preview`.
La pièce vient d'un message non fiable : image au format imposé (`core.safe_image`), PDF dessiné par QtPdf (aucun
script, aucun lien suivi), dessin lu par les lecteurs de VectorDrive, qui n'ouvrent aucun fichier lié.
"""
from __future__ import annotations

import codecs
import pathlib
import tempfile
import zipfile
from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from ..core import safe_image
from ..i18n import tr

SIDE = 1800                                              # grand côté d'un aperçu (px) : net jusqu'à un fort zoom
MAX_PIXELS = safe_image.MAX_PIXELS                       # une image plus grande n'est pas décodée
MAX_ZIP = 200 * 1024 * 1024                              # un .vdz (zip) qui en annonce plus n'est pas décompressé
MAX_TEXT = 200_000                                       # octets d'un texte montrés
IMAGES = ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff', '.webp')
PAGES = ('.pdf', '.ai')
#: dessins lus par VectorDrive lui-même, en 2D (un .dwg : la vignette de son en-tête)
DRAWINGS = ('.svg', '.dxf', '.ai', '.eps', '.ps', '.plt', '.hpgl', '.vdz', '.vnd', '.vnl', '.dwg')
TEXTS = ('.txt', '.csv')
_APP = None                                              # application Qt du processus


@dataclass
class Preview:
    """Un aperçu : `image` ou `text` ; `size` : dimensions du dessin en mm (vide : inconnues) ; `info` : la ligne
    montrée dessous ; `error` : pourquoi il n'y en a pas."""
    image: QImage | None = None
    text: str = ''
    info: str = ''
    size: tuple = ()
    page: int = 0
    pages: int = 0
    error: str = ''


def _ext(name: str) -> str:
    return pathlib.PurePath(str(name)).suffix.lower()


def _mm(v: float) -> str:
    return f'{v:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


def has_preview(name: str) -> bool:
    return _ext(name) in IMAGES + PAGES + DRAWINGS + TEXTS


def render_piece(name: str, data: bytes, page: int = 0, folder: str = '') -> Preview:
    """L'aperçu de la pièce `name` de contenu `data` (page `page` d'un PDF). `folder` : où écrire, le temps de le lire,
    un dessin (vide : un dossier temporaire à lui)."""
    ext = _ext(name)
    if ext in TEXTS:
        return Preview(text=text_of(data), info=tr('Texte'))
    if ext in IMAGES:
        return _image(data)
    if ext in PAGES and b'%PDF' in data[:1024]:
        return _pdf(data, page)
    if ext in DRAWINGS:
        if folder:
            return _drawing(pathlib.Path(folder) / ('piece' + ext), data)
        with tempfile.TemporaryDirectory(prefix='vd_apercu_', ignore_cleanup_errors=True) as d:
            return _drawing(pathlib.Path(d) / ('piece' + ext), data)
    return Preview(error=tr('Pas d’aperçu pour ce type de fichier'))


def text_of(data: bytes) -> str:
    """Le début d'un texte : UTF-8 (un caractère coupé en deux par la limite est laissé), sinon celui de Windows."""
    try:
        return codecs.getincrementaldecoder('utf-8-sig')().decode(data[:MAX_TEXT], final=len(data) <= MAX_TEXT)
    except UnicodeDecodeError:
        return data[:MAX_TEXT].decode('cp1252', 'replace')


def _image(data: bytes) -> Preview:
    r = safe_image.reader(data)
    w, h = safe_image.size_of(r)
    if not w:
        return Preview(error=tr('Image illisible'))
    if w * h > MAX_PIXELS:
        return Preview(error=tr('Image trop grande pour un aperçu ({0} × {1} px)').format(w, h))
    r.setAutoTransform(True)
    if max(w, h) > SIDE:
        r.setScaledSize(QSize(w, h).scaled(QSize(SIDE, SIDE), Qt.AspectRatioMode.KeepAspectRatio))
    img = r.read()
    if img.isNull():
        return Preview(error=tr('Image illisible'))
    if (w > h) != (img.width() > img.height()) and w != h:          # tournée d'après l'appareil photo
        w, h = h, w
    return Preview(image=img, info=tr('Image de {0} × {1} px').format(w, h))


def _pdf(data: bytes, page: int) -> Preview:
    try:
        from PySide6.QtPdf import QPdfDocument
    except ImportError:
        return Preview(error=tr('Pas d’aperçu des PDF sur ce poste'))
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    doc = QPdfDocument()
    doc.load(buf)
    try:
        if doc.error() == QPdfDocument.Error.IncorrectPassword:
            return Preview(error=tr('PDF protégé par un mot de passe'))
        n = doc.pageCount()
        if n <= 0:
            return Preview(error=tr('PDF illisible'))
        page = min(max(0, int(page)), n - 1)
        pt = doc.pagePointSize(page)
        if pt.width() <= 0 or pt.height() <= 0:
            return Preview(error=tr('PDF illisible'))
        k = SIDE / max(pt.width(), pt.height())
        got = doc.render(page, QSize(max(1, round(pt.width() * k)), max(1, round(pt.height() * k))))
        if got.isNull():
            return Preview(error=tr('PDF illisible'))
        img = QImage(got.size(), QImage.Format.Format_RGB32)
        img.fill(QColor('white'))                        # la page : du papier, quel que soit le thème
        p = QPainter(img)
        p.drawImage(0, 0, got)
        p.end()
    finally:
        doc.close()
    info = tr('Page de {0} × {1} mm').format(_mm(pt.width() * 25.4 / 72), _mm(pt.height() * 25.4 / 72))
    return Preview(image=img, info=info, page=page, pages=n)


def _drawing(path: pathlib.Path, data: bytes) -> Preview:
    from . import symbols
    path.write_bytes(data)
    try:
        if path.suffix == '.dwg':
            img = symbols.dwg_preview_image(path, 512)
            return Preview(image=img, info=tr('Vignette enregistrée dans le DWG')) if img is not None else \
                Preview(error=tr('Pas d’aperçu dans ce DWG'))
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                if sum(i.file_size for i in z.infolist()) > MAX_ZIP:
                    return Preview(error=tr('Trop gros une fois décompressé'))
        leaves, doc = symbols._leaves_of(path)
        bb = doc.bbox()
        img = symbols.preview_image(path, SIDE, got=(leaves, doc), line=3.0)
    finally:
        path.unlink(missing_ok=True)
    if img is None or not bb:
        return Preview(error=tr('Dessin vide'))
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    m = max(3, SIDE // 24)                               # la vignette est carrée : ses bandes blanches ôtées
    k = (SIDE - 2 * m) / max(w, h, 1e-9)
    cw, ch = min(SIDE, round(w * k) + 2 * m), min(SIDE, round(h * k) + 2 * m)
    img = img.copy((SIDE - cw) // 2, (SIDE - ch) // 2, cw, ch)
    info = tr('Dessin de {0} × {1} mm, {2} objet(s)').format(_mm(w), _mm(h), len(leaves))
    return Preview(image=img, info=info, size=(w, h))


# --- d'un processus à l'autre --------------------------------------------------------------------------------------
def work(name: str, data: bytes, page: int, folder: str) -> tuple:
    """`render_piece` dans le processus à part : (dictionnaire, pixels)."""
    global _APP
    from ..io.raster import _app
    _APP = _APP or _app()
    got = render_piece(name, data, page, folder)
    head = {'info': got.info, 'size': list(got.size), 'page': got.page, 'pages': got.pages, 'error': got.error,
            'text': got.text}
    if got.image is None or got.image.isNull():
        return head, b''
    img = got.image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    head.update(w=img.width(), h=img.height(), bpl=img.bytesPerLine())
    return head, bytes(img.constBits())


def received(head: dict, body: bytes) -> Preview:
    """L'aperçu d'après ce que `work` a rendu, contrôlé : des nombres et du texte seulement."""
    if head.get('failed'):
        return Preview(error=tr('Illisible : {0}').format(str(head['failed'])[:200]))
    img = None
    if body:
        w, h, bpl = (int(head.get(k) or 0) for k in ('w', 'h', 'bpl'))
        if not (0 < w <= 4096 and 0 < h <= 4096 and 4 * w <= bpl <= 4 * w + 64 and len(body) == bpl * h):
            return Preview(error=tr('Image illisible'))
        img = QImage(body, w, h, bpl, QImage.Format.Format_ARGB32_Premultiplied).copy()
    size = tuple(float(v) for v in list(head.get('size') or ())[:2])
    return Preview(image=img, text=str(head.get('text') or ''), info=str(head.get('info') or ''),
                   size=size if len(size) == 2 else (), page=int(head.get('page') or 0),
                   pages=int(head.get('pages') or 0), error=str(head.get('error') or ''))
