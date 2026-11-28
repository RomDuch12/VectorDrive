"""L'image PNG du programme, comme NeoDrive l'exporte (demande du 28/11 : « proposer l'export png le même que ND »).

NeoDrive écrit à côté du programme une image du plan (celle que la machine montre dans son éditeur, `@image:`) :
sur un fond gris (#b8b8b8), en haut à gauche la légende — une ligne par opération, « ■ opération — outil
[référence] », à la couleur de son outil —, le brut en pointillés avec « Brut L × H × É », le dessin usiné en traits
fins et les parcours de chaque opération à la couleur de leur outil, teintes assombries pour tenir sur le fond clair
(couleurs « papier »), 1200 px de large. Les rapides n'y sont pas.

Ici, la même image d'après les parcours qui vont au programme : `render` (QImage), `png_bytes`, `save` ; `export`
écrit celle du panneau FAO de la fenêtre (bouton « PNG… » de la fenêtre du programme ; les plugins peuvent s'en
servir pour l'image jointe au programme). Une opération sans mouvement (instruction, opération d'un plugin) n'a que
sa ligne de légende si elle dit son outil ; une instruction qui ne coupe rien (question, message…) n'en a pas, comme
dans NeoDrive (« la légende dit quel outil coupe où »)."""
from __future__ import annotations

import pathlib

#: les teintes des outils de NeoDrive, dans l'ordre où ils paraissent
PALETTE = ('#89b4fa', '#a6e3a1', '#f9e2af', '#fab387', '#f38ba8', '#cba6f7', '#94e2d5', '#eba0ac', '#74c7ec',
           '#b4befe', '#f5c2e7', '#a6adc8')
#: le fond, la largeur (px) et la couleur du brut de l'image de NeoDrive
BACKGROUND = '#b8b8b8'
WIDTH = 1200
STOCK_COLOR = '#7f849c'
DRAWING_COLOR = '#6c7086'


def ink(color: str):
    """La teinte gardée, assombrie pour tenir sur un fond clair (couleurs « papier » de NeoDrive)."""
    from PySide6.QtGui import QColor
    c = QColor(color)
    h, s, light, a = c.getHslF()
    if light > 0.42:
        light = 0.28
    s = min(1.0, max(s, 0.35)) if s > 0.05 else 0.0
    out = QColor()
    out.setHslF(max(0.0, h), s, light, a)
    return out


def _external(tp) -> dict | None:
    """Les réglages de l'opération de plugin d'un parcours (instruction « externe »), None sinon."""
    for c in getattr(tp, 'cycles', None) or ():
        if isinstance(c, dict) and c.get('kind') == 'instruction' and c.get('name') == 'externe':
            return dict(c.get('params') or {})
    return None


def _tool_label(ext: dict, tool: str) -> str:
    """Le libellé de l'outil d'une opération de plugin : celui que son fournisseur donne (`tool_label(outil)`,
    facultatif : son 'tool' peut n'être qu'un identifiant), sinon le 'tool' tel quel."""
    try:
        from .external import providers
        p = providers().get(str(ext.get('provider') or ''))
        got = p.tool_label(tool) if callable(getattr(p, 'tool_label', None)) else None
    except Exception:                                    # noqa: BLE001 — un libellé seulement
        got = None
    return str(got or tool)


def legend(toolpaths, setup) -> list:
    """Les lignes de la légende, dans l'ordre du programme : [{'key', 'op', 'tool'}] — une par opération et outil
    (une opération en plusieurs parcours : une ligne). La clé de l'outil est sa référence s'il en a une (deux
    opérations du même outil : la même couleur), sinon son nom."""
    out, seen = [], set()
    ops = {o.id: o for o in getattr(setup, 'operations', None) or ()}
    for tp in toolpaths:
        ext = _external(tp)
        if ext is not None:
            tool = str(ext.get('tool') or '')
            if not tool:
                continue
            key, label = 'ext:' + tool, _tool_label(ext, tool)
        elif getattr(tp, 'moves', None):
            t = setup.tool(tp.tool_id) if hasattr(setup, 'tool') else None
            name = str(getattr(t, 'name', '') or '') or '?'
            ref = str(getattr(t, 'ref', '') or '').strip()
            key, label = (ref or name), (f'{name} [{ref}]' if ref else name)
        else:
            continue
        op = ops.get(getattr(tp, 'op_id', ''))
        what = str(getattr(op, 'name', '') or '') or str(getattr(tp, 'name', '') or '') or '?'
        if ext is not None:
            what = str(ext.get('label') or what)
        row = (key, what, label)
        if row not in seen:
            seen.add(row)
            out.append({'key': key, 'op': what, 'tool': label})
    return out


def colors(rows) -> dict:
    """{clé d'outil : teinte} — la palette de NeoDrive, dans l'ordre où les outils paraissent."""
    out: dict = {}
    for r in rows:
        if r['key'] not in out:
            out[r['key']] = PALETTE[len(out) % len(PALETTE)]
    return out


def _cuts(tp) -> list:
    """Les traits de coupe d'un parcours : [(x0, y0, x1, y1)] — arcs en segments, rapides exclus."""
    from .model import arc_points
    out, cur = [], None
    for m in getattr(tp, 'moves', None) or ():
        if cur is not None and m.kind != 'rapid':
            pts = arc_points(cur, m) if m.kind in ('arc_cw', 'arc_ccw') else [(m.x, m.y, m.z)]
            a = cur
            for b in pts:
                out.append((a[0], a[1], b[0], b[1]))
                a = b
        cur = (m.x, m.y, m.z)
    return out


def _key_of(tp, setup) -> str:
    t = setup.tool(tp.tool_id) if hasattr(setup, 'tool') else None
    ref = str(getattr(t, 'ref', '') or '').strip()
    return ref or str(getattr(t, 'name', '') or '') or '?'


def render(toolpaths, setup, *, box=None, drawing=(), width: int = WIDTH, background: str = BACKGROUND,
           rows=None):
    """L'image du programme (QImage), comme celle de NeoDrive ; None s'il n'y a rien à montrer (ni coupe ni brut).
    `box` : le brut (x0, y0, z0, x1, y1, z1) en mm ; `drawing` : les contours usinés [[(x, y)…]] ; `rows` : la
    légende (d'office `legend(toolpaths, setup)`)."""
    from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
    from ..i18n import tr
    toolpaths = list(toolpaths or ())
    rows = legend(toolpaths, setup) if rows is None else list(rows)
    tint = colors(rows)
    cuts = [(_key_of(tp, setup), _cuts(tp)) for tp in toolpaths if getattr(tp, 'moves', None)]
    xs, ys = [], []
    for _k, cs in cuts:
        for a, b, c, d in cs:
            xs += [a, c]
            ys += [b, d]
    for pts in drawing or ():
        for p in pts:
            xs.append(p[0])
            ys.append(p[1])
    stock = None
    if box is not None and len(box) >= 6 and box[3] - box[0] > 0 and box[4] - box[1] > 0:
        stock = tuple(float(v) for v in box[:6])
        xs += [stock[0], stock[3]]
        ys += [stock[1], stock[4]]
    if not xs:
        return None
    width = max(200, min(4000, int(width)))
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    span = max(x1 - x0, y1 - y0, 1e-3)
    pad = span * 0.02 + 1.0                              # la marge de NeoDrive autour du dessin
    x0, x1, y0, y1 = x0 - pad, x1 + pad, y0 - pad, y1 + pad
    w_mm, h_mm = max(x1 - x0, 1e-3), max(y1 - y0, 1e-3)
    font = QFont('Segoe UI')
    font.setPixelSize(max(11, round(width / 92)))
    fm = QFontMetricsF(font)
    step = fm.height() * 1.9                             # l'interligne de la légende de NeoDrive
    margin = round(width / 40)
    top = margin + (len(rows) * step + margin if rows else 0)
    scale = (width - 2 * margin) / w_mm
    plan_h = h_mm * scale
    if plan_h > 3 * width:                               # pièce très haute : réduite pour tenir
        scale *= 3 * width / plan_h
        plan_h = h_mm * scale
    height = int(top + plan_h + margin)
    img = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(background))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setFont(font)
    ox = (width - w_mm * scale) / 2

    def px(x, y) -> QPointF:
        return QPointF(ox + (x - x0) * scale, top + (y1 - y) * scale)   # Y vers le haut, comme la machine
    for k, r in enumerate(rows):                         # la légende : ■ opération — outil [référence]
        p.setPen(ink(tint.get(r['key'], PALETTE[0])))
        p.drawText(QPointF(margin, margin + k * step + fm.ascent()), f'■ {r["op"]} — {r["tool"]}')
    if stock is not None:                                # le brut : pointillés et ses cotes
        pen = QPen(ink(STOCK_COLOR), max(1.5, width / 480), Qt.PenStyle.DashLine)
        p.setPen(pen)
        a, b = px(stock[0], stock[4]), px(stock[3], stock[1])
        p.drawRect(QRectF(a, b))
        p.drawText(QPointF(a.x() + 4, a.y() + fm.ascent() + 2),
                   tr('Brut {0} × {1} × {2}').format(f'{stock[3] - stock[0]:g}', f'{stock[4] - stock[1]:g}',
                                                     f'{stock[5] - stock[2]:g}'))
    p.setPen(QPen(ink(DRAWING_COLOR), 1.0))              # le dessin usiné, en traits fins
    for pts in drawing or ():
        for a, b in zip(pts, pts[1:]):
            p.drawLine(QLineF(px(a[0], a[1]), px(b[0], b[1])))
    for key, cs in cuts:                                 # les parcours, à la couleur de leur outil
        p.setPen(QPen(ink(tint.get(key, PALETTE[0])), max(1.2, width / 1000), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        for a, b, c, d in cs:
            p.drawLine(QLineF(px(a, b), px(c, d)))
    p.end()
    return img


def png_bytes(toolpaths, setup, **kw) -> bytes | None:
    """Les octets du PNG de `render` ; None s'il n'y a rien à montrer."""
    img = render(toolpaths, setup, **kw)
    if img is None:
        return None
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    ok = img.save(buf, 'PNG')
    buf.close()
    return bytes(data.data()) if ok else None


def save(path, toolpaths, setup, **kw) -> tuple | None:
    """L'image écrite dans `path` : (largeur, hauteur) en px ; None s'il n'y a rien à montrer."""
    img = render(toolpaths, setup, **kw)
    if img is None:
        return None
    if not img.save(str(path), 'PNG'):
        raise OSError(f'écriture impossible : {path}')
    return img.width(), img.height()


def window_paths(win, program: bool = False) -> tuple:
    """(parcours qui vont au programme, réglages FAO, brut, contours usinés) du panneau FAO de la fenêtre, en
    coordonnées du dessin ; `program` : en coordonnées du programme (son zéro, « Zéro du programme », à l'origine),
    celles d'un brut que le post donne en cotes machine (zone de travail du programme)."""
    cam = win.cam_panel
    s = cam.setup()
    tps = cam._writable(cam.checked_paths())
    box = cam._stock_box()
    try:
        drawing = cam._theory_lines(tps)
    except Exception:                                    # noqa: BLE001 — le dessin n'est qu'un repère
        drawing = []
    origin = cam.program_origin() if program else None
    if origin is not None:
        from . import post
        dx, dy = float(origin[0]), float(origin[1])
        tps = post.shifted(tps, origin)
        if box is not None:
            box = (box[0] - dx, box[1] - dy, box[2], box[3] - dx, box[4] - dy, box[5])
        drawing = [[(x - dx, y - dy) for x, y in pts] for pts in drawing]
    return tps, s, box, drawing


def export(win, path: str | None = None) -> str:
    """L'image du programme de la fenêtre écrite en PNG (`path`, sinon demandé : le dossier des programmes, le nom
    du dessin) ; rend le chemin écrit, '' si rien n'est écrit (la barre d'état dit pourquoi)."""
    from ..i18n import tr
    tps, s, box, drawing = window_paths(win)
    if not any(getattr(tp, 'moves', None) for tp in tps) and box is None:
        win.statusBar().showMessage(tr('Image du programme : aucun parcours à montrer (« Mettre à jour » les '
                                       'calcule)'), 8000)
        return ''
    if path is None:
        from PySide6.QtWidgets import QFileDialog
        src = win.path or win.canvas.doc.source_path
        stem = pathlib.Path(src).stem if src else 'programme'
        try:
            start = str(win.cam_panel.program_dir() / (stem + '.png'))
        except Exception:                                # noqa: BLE001
            start = stem + '.png'
        path, _ = QFileDialog.getSaveFileName(win, tr('Image du programme'), start, tr('Image PNG (*.png)'))
        if not path:
            return ''
    try:
        size = save(path, tps, s, box=box, drawing=drawing)
    except OSError:
        win.statusBar().showMessage(tr('Image du programme non écrite : {0} (dossier protégé, disque plein ?)')
                                    .format(path), 8000)
        return ''
    if size is None:
        win.statusBar().showMessage(tr('Image du programme : rien à montrer'), 8000)
        return ''
    win.statusBar().showMessage(tr('Image du programme écrite : {0} ({1} × {2} px)').format(path, *size), 8000)
    return str(path)
