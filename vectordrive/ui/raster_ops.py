"""Outils d'image pour comparer un dessin à une photo ou à un scan (demande du 19/12) : affichage retouché sans toucher
aux pixels (luminosité, contraste, seuil, inversé), rognage, et carte des écarts entre l'encre de l'image et les
contours remplis. Numpy et QImage, sans fenêtre."""
from __future__ import annotations

import math

import numpy as np

#: pixels d'une image retouchée pour l'affichage, au plus : au-delà, réduite (chaque cran du curseur la refait)
VIEW_PIXELS = 12_000_000
#: … et de toutes celles d'un dessin ensemble (144 Mo) : elles se le partagent, jamais sous `VIEW_LEAST` chacune
VIEW_TOTAL = 36_000_000
VIEW_LEAST = 1_000_000
#: plus grand côté de la carte des écarts (pixels)
GAP_SIDE = 1600
#: couleurs (rouge, vert, bleu, opacité) : encre sans contour, contour sans encre
INK_ONLY = (229, 72, 77, 190)
PATH_ONLY = (34, 139, 230, 190)


def table(view: dict) -> np.ndarray | None:
    """Les 256 niveaux d'affichage d'un canal d'après les réglages ; None : rien à changer. Le seuil, lui, porte sur le
    gris du pixel (`adjusted`)."""
    light, contrast, flip = view['lumiere'] / 100.0, view['contraste'] / 100.0, view['inverser']
    if not light and not contrast and not flip:
        return None
    x = np.arange(256) / 255.0
    slope = 1.0 + contrast if contrast <= 0 else 1.0 / max(0.02, 1.0 - contrast)
    x = np.clip((x - 0.5) * slope + 0.5 + light, 0.0, 1.0)
    if flip:
        x = 1.0 - x
    return np.round(x * 255.0).astype(np.uint8)


def share(count: int) -> int:
    """Pixels que garde chacune des `count` images retouchées d'un dessin."""
    return max(VIEW_LEAST, min(VIEW_PIXELS, VIEW_TOTAL // max(1, count)))


def adjusted(q, view: dict, limit: int | None = None):
    """La QImage `q` telle qu'elle se montre avec les réglages `view` (`core.underlay.view_of`) ; `q` elle-même s'ils
    sont ceux d'office. Le transparent le reste. Réduite au-delà de `limit` pixels (`VIEW_PIXELS` d'office)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    lut, cut = table(view), view['seuil']
    if lut is None and not cut:
        return q
    n = q.width() * q.height()
    limit = VIEW_PIXELS if limit is None else limit
    if n > limit:
        k = math.sqrt(limit / n)
        q = q.scaled(max(1, int(q.width() * k)), max(1, int(q.height() * k)), Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
    out = q.convertToFormat(QImage.Format.Format_RGBA8888)
    # (`bits` : une copie à soi, si `out` partageait encore les pixels de `q`)
    px = np.frombuffer(out.bits(), np.uint8, out.sizeInBytes()).reshape(out.height(), out.bytesPerLine())
    px = px[:, :out.width() * 4].reshape(out.height(), out.width(), 4)
    if lut is not None:
        px[..., :3] = lut[px[..., :3]]
    if cut:                                              # noir et blanc : plus sombre que le seuil = noir
        gray = (px[..., 0] * 0.299 + px[..., 1] * 0.587 + px[..., 2] * 0.114)
        px[..., :3] = np.where(gray < cut * 2.55, 0, 255).astype(np.uint8)[..., None]
    return out


def full_image(im):
    """QImage de l'objet Image, jamais réduite (ses pixels vont remplacer ceux du dessin) ; None si illisible."""
    if im.fmt == 'dib':
        from ..io.raster import qimage_of
        return qimage_of(im)
    from ..core import safe_image
    q = safe_image.decode(im.data, safe_image.MAX_SOURCE)
    return None if q is None or q.isNull() else q


def crop(im, box, q=None):
    """L'image `im` rognée à ce que couvre le rectangle `box` (x0, y0, x1, y1, mm) : un nouvel objet, mêmes place,
    échelle et pixels pour ce qui reste. Image tournée : le plus petit morceau droit (dans son sens à elle) qui contient
    le rectangle. None si le rectangle est hors de l'image ; `im` s'il la couvre toute."""
    import copy

    from PySide6.QtCore import QBuffer, QIODevice, QRect

    from ..core.document import drop_source_object
    from ..core.geom import Affine
    inv = im.matrix.inverse()
    uv = [inv.apply(p) for p in ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]))]
    q = q if q is not None else full_image(im)
    if q is None:
        return None
    W, H = q.width(), q.height()

    def span(values, n):                                 # en pixels entiers, au plus près du rectangle
        lo, hi = max(0.0, min(values)), min(1.0, max(values))
        a, b = int(math.floor(lo * n + 1e-6)), int(math.ceil(hi * n - 1e-6))
        return max(0, a), min(n, b)
    (a, b), (c, d) = span([p[0] for p in uv], W), span([p[1] for p in uv], H)
    if b <= a or d <= c:
        return None
    if (a, c, b, d) == (0, 0, W, H):
        return im
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not q.copy(QRect(a, c, b - a, d - c)).save(buf, 'PNG'):
        return None
    new = copy.copy(im)
    new.extra = dict(im.extra)
    new.data, new.fmt = bytes(buf.data()), 'png'
    new.matrix = im.matrix @ Affine((b - a) / W, 0, 0, (d - c) / H, a / W, c / H)
    drop_source_object(new)                              # plus la même image que dans le fichier TypeEdit
    return new


def _eroded(m: np.ndarray) -> np.ndarray:
    """Le masque moins son bord d'un pixel (les huit voisins ; au-delà de l'image : comme son bord)."""
    e = np.pad(m, 1, mode='edge')
    e = e[:-2] & e[1:-1] & e[2:]
    return e[:, :-2] & e[:, 1:-1] & e[:, 2:]


def _opened(m: np.ndarray, n: int) -> np.ndarray:
    """Le masque sans ce qui est plus mince que 2 n pixels environ (bords flous d'une photo)."""
    core = m
    for _ in range(n):
        core = _eroded(core)
    for _ in range(n):
        core = ~_eroded(~core)
    return core & m


def filled_mask(paths, im, w: int, h: int, ready: dict | None = None) -> np.ndarray:
    """Ce que les contours fermés de `paths` (tracés du dessin, ensemble, pair-impair) couvrent de l'image `im`, sur une
    grille w × h de ses pixels. `ready` : les tracés d'affichage déjà faits ({id du tracé : (tracé, QPainterPath, …)},
    ceux du plan de travail)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QTransform

    from ..core.geom import Path
    from .canvas import to_qpath
    m = im.matrix
    inv, ok = QTransform(m.a / w, m.b / w, m.c / h, m.d / h, m.e, m.f).inverted()
    q = QImage(w, h, QImage.Format.Format_RGB32)
    q.fill(QColor('black'))
    if ok:
        p = QPainter(q)
        p.setTransform(inv)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('white'))
        # pair-impair entre tracés : chacun inverse ce qu'il couvre (bien plus rapide qu'un seul tracé de tous)
        p.setCompositionMode(QPainter.CompositionMode.RasterOp_SourceXorDestination)
        for path in paths:
            closed = [c for c in path.contours if c.closed and c.segments]
            if not closed:
                continue
            e = ready.get(id(path)) if ready and len(closed) == len(path.contours) else None
            p.drawPath(e[1] if e is not None and e[0] is path else to_qpath(Path(closed)))
        p.end()
    a = np.frombuffer(q.constBits(), np.uint32, w * h).reshape(h, w)
    return (a & 0xff) > 127


def reduced(im, q=None):
    """L'image réduite à la taille de la carte des écarts (à garder : la décoder coûte une seconde pour une grande
    photo, la carte elle-même un dixième) ; `q` : déjà décodée. None si elle ne se lit pas."""
    from PySide6.QtCore import Qt

    from ..io.raster import qimage_of
    q = q if q is not None and not q.isNull() else qimage_of(im)
    if q is None or q.isNull() or max(q.width(), q.height()) <= GAP_SIDE:
        return q
    return q.scaled(GAP_SIDE, GAP_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)


def ink_of(q, view: dict) -> np.ndarray:
    """L'encre (le sombre) de la QImage `q` réduite, telle qu'elle se montre (`view` : inversée, seuil…) ; sans seuil
    choisi, celui d'Otsu."""
    from ..core.trace import otsu
    from .dialogs import qimage_gray
    gray = qimage_gray(adjusted(q, {**view, 'seuil': 0}), max_side=GAP_SIDE)
    return gray < (view['seuil'] / 100.0 if view['seuil'] else otsu(gray[::2, ::2] if gray.size > 500_000 else gray))


def gaps(im, paths, view: dict, q=None, tolerance: int = 1, ink=None, ready: dict | None = None):
    """La carte des écarts entre l'encre de l'image (`ink_of`) et les contours fermés `paths` remplis : (QImage à poser
    sur l'image, part de l'encre sans contour, part des contours sans encre), les parts sur 1 ; les écarts plus minces
    que `tolerance` pixels de part et d'autre sont oubliés. `q` : l'image décodée, ou `reduced` ; `ink` : son encre, si
    elle est déjà connue ; `ready` : voir `filled_mask`. None si l'image ne se lit pas."""
    from PySide6.QtGui import QImage
    if ink is None:
        q = q if q is not None else reduced(im)
        if q is None or q.isNull():
            return None
        ink = ink_of(q, view)
    h, w = ink.shape
    filled = filled_mask(paths, im, w, h, ready)
    over, empty = _opened(ink & ~filled, tolerance), _opened(filled & ~ink, tolerance)
    out = np.zeros((h, w), np.uint32)
    for mask, color in ((over, INK_ONLY), (empty, PATH_ONLY)):
        out[mask] = np.frombuffer(bytes(color), np.uint32)[0]
    data = out.tobytes()
    img = QImage(data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()
    return (img, int(np.count_nonzero(over)) / max(1, int(np.count_nonzero(ink))),
            int(np.count_nonzero(empty)) / max(1, int(np.count_nonzero(filled))))
