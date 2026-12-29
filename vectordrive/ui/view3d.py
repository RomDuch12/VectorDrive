"""Plan de travail en mode 3D : le modèle 3D du fichier ouvert (STEP,
STL, 3D XML : toute la pièce ou tout l'assemblage, faces, arêtes, couleurs),
ou la pièce telle que l'usinage la laissera (relief du dessin ou simulation
des parcours FAO), en OpenGL — tourner
(glisser), déplacer (clic droit ou molette enfoncée), zoomer (molette),
vues de dessus, de face, de côté, en perspective ; relief exagérable,
parcours d'outil affichés.

Rendu par QOpenGLWidget (pas de dépendance hors de Qt). Sans OpenGL (bureau
à distance…), une vue de dessus ombrée le remplace.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMatrix4x4, QPainter, QVector2D, QVector3D
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QToolButton,
                               QVBoxLayout, QWidget)

from ..i18n import tr

GL_TRIANGLES, GL_TRIANGLE_STRIP, GL_LINE_STRIP, GL_LINES = 0x0004, 0x0005, 0x0003, 0x0001
GL_FLOAT, GL_DEPTH_TEST, GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT = 0x1406, 0x0B71, 0x4000, 0x0100
GL_POLYGON_OFFSET_FILL = 0x8037

#: couleurs de la matière (comme une plaque bicouche : dessus, cœur, fond)
SURFACE = (0.80, 0.64, 0.47)
CORE = (0.60, 0.82, 0.64)
DEEP = (0.42, 0.52, 0.80)
SIDE = (0.66, 0.52, 0.38)
#: côté le plus long de la grille affichée (cellules)
MAX_SIDE = 420
#: finesse de la 3D : clé → (libellé, points de la grille calculée, côté le plus long de la surface affichée)
FINESSE = {'normale': ('Normale', 1_000_000, MAX_SIDE), 'fine': ('Fine', 4_000_000, 900),
           'tres_fine': ('Très fine', 16_000_000, 1800)}
FINESSE_KEY = '3d/finesse'
#: vues prédéfinies : (lacet, tangage) en degrés
VIEWS = {'dessus': (0.0, 89.9), 'face': (0.0, 12.0), 'cote': (90.0, 12.0), 'iso': (-35.0, 40.0),
         # vue 3D « graveur » de TypeEdit : la plaque vue de devant, d'en haut, comme à la machine
         'graveur': (0.0, 55.0),
         # vues 2D de TypeEdit : plans YZ (de côté) et ZX (de face), sans inclinaison
         'yz': (90.0, 0.0), 'zx': (0.0, 0.0)}

VS = """
attribute highp vec3 pos;
attribute highp vec3 nrm;
attribute highp vec3 col;
uniform highp mat4 mvp;
uniform highp vec3 light;
uniform highp float lit;
uniform highp float twosided;
varying highp vec3 vcol;
varying highp float vz;
varying highp float vi;
varying highp float vd;
void main() {
    vi = nrm.y;
    vd = nrm.x;        // trait de déplacement : 1 + longueur depuis le début de son morceau (mm) ; 0 : usinage
    vcol = col;
    if (lit > 0.0) {   // traits (normale nulle) : couleur telle quelle, normalize(0) donnerait NaN (noir)
        float c = dot(normalize(nrm), normalize(light));
        float d = mix(max(c, 0.0), abs(c), twosided);
        vcol = mix(col, col * (0.38 + 0.62 * d), lit);
    }
    vz = pos.z;
    gl_Position = mvp * vec4(pos, 1.0);
}
"""
FS = """
varying highp vec3 vcol;
varying highp float vz;
varying highp float vi;
uniform highp float alpha;
uniform highp float clipz;
uniform highp float playhead;
uniform highp float useidx;
uniform highp vec3 travel;
uniform highp vec2 dash;
uniform highp float hidetravel;
varying highp float vd;
void main() {
    if (vz > clipz) discard;
    highp vec3 c = vcol;
    if (useidx > 0.5 && vd > 0.5) {      // déplacement hors matière : pointillé gris (cam.travel)
        if (hidetravel > 0.5 || mod(vd - 1.0, dash.x + dash.y) > dash.x) discard;
        c = travel;
    }
    if (useidx > 0.5 && vi > playhead) {
        gl_FragColor = vec4(mix(c, vec3(0.62, 0.64, 0.68), 0.75), alpha);
        return;
    }
    gl_FragColor = vec4(c, alpha);
}
"""
#: modes d'affichage (modèle 3D et relief)
DISPLAY = {'aretes': 'Ombré et arêtes', 'ombre': 'Ombré', 'filaire': 'Filaire (arêtes, parcours)'}
#: éléments qu'on montre ou masque sans rien recharger (boutons de la barre, liste Éléments ; demande du 07/12) :
#: clé → drapeau de la vue qui le dit (None : dans `View3D.hidden`)
ELEMENT_FLAGS = {'matiere': None, 'plaque': 'show_plate', 'parcours': 'show_paths', 'rapides': 'show_rapids',
                 'outil': None, 'grille': 'grid', 'triedre': 'triad', 'cotes': 'overlay',
                 'origine': 'show_origin'}
#: réglage : la liste Éléments montrée (dans sa colonne ; d'office : non, 20/12)
LIST_KEY = 'vue3d/elements'
#: réglage : la légende sur l'image dépliée (d'office : une ligne)
LEGEND_KEY = 'vue3d/legende'
#: taille des icônes de la barre de la vue 3D (px), F10 › taille des icônes du ruban « normales » (au prorata sinon)
ICON_PX = 20
#: éléments d'un onglet neuf (sans état retenu) : tous montrés sauf les rapides
ELEMENTS_DEFAULT = {'hidden': ['rapides']}
#: clic sur le modèle 3D : rien (tourner seulement), choisir des faces, choisir des contours fermés
SELECT_MODES = {'off': 'Clic : points et cotes', 'faces': 'Clic : choisir des faces',
                'contours': 'Clic : choisir des contours fermés', 'filtre': 'Clic : sélecteur (F3)'}
#: réglage : les cases retenues du sélecteur de la vue 3D (menu F3 ; `core.pick3d.parse`)
FILTER_KEY = 'vue3d/filtres_clic'
#: au plus tant de contours fermés du dessin tracés dans la vue (case « Contours fermés 2D »)
MAX_2D_SHOWN = 2000
#: sélecteur : jusqu'à tant de segments, arêtes et contours 2D choisis tracés épais sur un liseré (QPainter) ;
#: au-delà, tracés par la vue en OpenGL (tampon refait au changement de sélection, rien par image)
MAX_THICK_SEGS = 1500
#: sélecteur : jusqu'à tant de points choisis, des disques lissés sur un liseré ; au-delà, des carrés d'un trait
MAX_ROUND_DOTS = 400
#: sélecteur : la couleur des contours fermés du dessin offerts (case « Contours fermés 2D »), celle de la mesure
OFFERED_2D = (0.44, 0.28, 0.91)
#: trou débouchant : le perçage descend de ceci sous la pièce (mm)
THROUGH_EXTRA = 0.5
#: faces choisies (orange), contours choisis (magenta)
PICKED_FACE = (1.0, 0.55, 0.10)
PICKED_LOOP = (0.93, 0.10, 0.62)
#: couleurs des corps (« Couleur par corps »)
BODY_COLORS = ((0.55, 0.70, 0.90), (0.95, 0.70, 0.45), (0.60, 0.85, 0.60), (0.85, 0.60, 0.85),
               (0.90, 0.85, 0.50), (0.55, 0.85, 0.85), (0.90, 0.55, 0.55), (0.70, 0.70, 0.70))
GL_BLEND, GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA = 0x0BE2, 0x0302, 0x0303


# --- géométrie (numpy, sans OpenGL : essais) -------------------------------------------------
def pool_min(H, k: int):
    """Carte réduite d'un facteur k en gardant le point le plus bas de chaque
    bloc (les traits fins restent visibles)."""
    import numpy as np
    if k <= 1:
        return H
    ny, nx = H.shape
    py, px = (-ny) % k, (-nx) % k
    P = np.pad(H, ((0, py), (0, px)), mode='edge')
    return P.reshape(P.shape[0] // k, k, P.shape[1] // k, k).min(axis=(1, 3))


def depth_colors(H, deepest: float):
    """Couleur selon la profondeur (mm) : surface intacte, gravure (cœur de
    la matière, jusqu'à 0,5 mm), puis de plus en plus bleu vers le fond des
    poches profondes."""
    import numpy as np
    d = np.clip(-H, 0.0, None)
    s, c, f = (np.array(v) for v in (SURFACE, CORE, DEEP))
    cut = (d > 0.01)[..., None]
    t = np.clip((d - 0.5) / max(1.5, deepest - 0.5), 0.0, 1.0)[..., None]
    return np.where(cut, c * (1 - t) + f * t, s)


def mesh(sim, *, exag: float = 1.0, max_side: int = MAX_SIDE):
    """Bandes de triangles de la carte : (lignes, 2·nx, 9) float32 —
    position, normale, couleur — et nombre de sommets par bande."""
    import numpy as np
    H, res = sim.H, sim.res
    k = max(1, int(math.ceil(max(H.shape) / max_side)))
    if k > 1:
        H, res = pool_min(H, k), res * k
    ny, nx = H.shape
    if ny < 2 or nx < 2:
        H = np.zeros((2, 2))
        ny = nx = 2
    X = sim.x0 + np.arange(nx) * res
    Y = sim.y0 + np.arange(ny) * res
    Z = H * exag
    gy, gx = np.gradient(Z, res)
    N = np.dstack([-gx, -gy, np.ones_like(Z)])
    N /= np.linalg.norm(N, axis=2, keepdims=True)
    C = depth_colors(H, -min(float(H.min()), 0.0))
    P = np.dstack([np.broadcast_to(X, (ny, nx)), np.broadcast_to(Y[:, None], (ny, nx)), Z])
    V = np.concatenate([P, N, C], axis=2).astype(np.float32)
    S = np.stack([V[:-1], V[1:]], axis=2).reshape(ny - 1, 2 * nx, 9)
    return np.ascontiguousarray(S), 2 * nx


def box(x0, y0, x1, y1, z0, z1):
    """Côtés et dessous d'un pavé (triangles : n×9 float32)."""
    import numpy as np
    col = SIDE
    faces = [((x0, y0), (x1, y0), (0, -1)), ((x1, y0), (x1, y1), (1, 0)),
             ((x1, y1), (x0, y1), (0, 1)), ((x0, y1), (x0, y0), (-1, 0))]
    tris = []
    for (ax, ay), (bx, by), (nx_, ny_) in faces:
        a, b, c, d = (ax, ay, z1), (bx, by, z1), (bx, by, z0), (ax, ay, z0)
        for q in (a, b, c, a, c, d):
            tris.append(q + (nx_, ny_, 0.0) + col)
    for q in ((x0, y0, z0), (x1, y1, z0), (x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)):
        tris.append(q + (0.0, 0.0, -1.0) + col)
    return np.array(tris, dtype=np.float32)


def box_edges(tris, color=(0.45, 0.40, 0.33)):
    """Arêtes (traits n×9) du pavé dont `box` donne les faces : les 12
    arêtes de sa boîte."""
    import numpy as np
    if not len(tris):
        return np.zeros((0, 9), np.float32)
    x0, y0, z0 = tris[:, 0].min(), tris[:, 1].min(), tris[:, 2].min()
    x1, y1, z1 = tris[:, 0].max(), tris[:, 1].max(), tris[:, 2].max()
    c = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    pairs = [(0, 1), (2, 3), (0, 2), (1, 3), (4, 5), (6, 7), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)]
    a = np.zeros((24, 9), np.float32)
    for i, (p, q) in enumerate(pairs):
        a[2 * i, :3], a[2 * i + 1, :3] = c[p], c[q]
    a[:, 6:9] = color
    return a


#: couleur des arêtes du modèle 3D (fond clair), et sur fond sombre
EDGE = (0.12, 0.14, 0.20)
EDGE_DARK_BG = (0.80, 0.84, 0.90)
#: réglages : couleur de la pièce et des arêtes choisies (« #rrggbb », vide : d'origine / selon le fond)
PART_COLOR_KEY = 'vue3d/couleur_piece'
EDGE_COLOR_KEY = 'vue3d/couleur_aretes'


def edge_for(bg, light=EDGE, dark=EDGE_DARK_BG) -> tuple:
    """Couleur de trait lisible sur le fond `bg` (QColor) : foncée sur fond
    clair, claire sur fond sombre."""
    return light if bg.lightness() >= 128 else dark


def rgb_of(text) -> tuple | None:
    """« #rrggbb » (réglages) → (r, g, b) entre 0 et 1 ; None : vide ou illisible."""
    c = QColor(str(text or ''))
    return (c.redF(), c.greenF(), c.blueF()) if text and c.isValid() else None


def hex_of(rgb) -> str:
    """(r, g, b) entre 0 et 1 → « #rrggbb » ; '' : aucune."""
    if rgb is None:
        return ''
    return QColor.fromRgbF(*[min(1.0, max(0.0, float(v))) for v in rgb]).name()
#: couleur des arêtes du brut (core.stock3d)
STOCK = (0.85, 0.50, 0.10)


#: couleurs du matériel de serrage (core.workspace) : table, étau et mandrin, le reste
FIXTURE = {'table': (0.36, 0.38, 0.42), 'etau': (0.52, 0.60, 0.70), 'mandrin': (0.52, 0.60, 0.70)}
FIXTURE_OTHER = (0.62, 0.62, 0.56)
FIXTURE_EDGE = (0.20, 0.22, 0.26)
FIXTURE_EDGE_DARK_BG = (0.62, 0.66, 0.72)


def fixture_arrays(ws, dz: float = 0.0):
    """Matériel de l'espace de travail `ws` (éléments montrés) → (triangles
    n·3×9, arêtes m·2×9) float32, décalés de `dz` en Z ; None, None : rien."""
    import numpy as np
    from ..core import workspace as WS
    tris, segs = [], []
    for e in ws.elements:
        if not e.visible:
            continue
        t = WS.triangles(e).astype(np.float32)
        if len(t):
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            ln = np.linalg.norm(n, axis=1)
            n = n / np.where(ln > 0, ln, 1.0)[:, None]
            rows = np.zeros((len(t), 3, 9), np.float32)
            rows[:, :, :3] = t
            rows[:, :, 2] += dz
            rows[:, :, 3:6] = n[:, None, :]
            rows[:, :, 6:9] = FIXTURE.get(e.kind, FIXTURE_OTHER)
            tris.append(rows.reshape(-1, 9))
        s = WS.edges(e).astype(np.float32).reshape(-1, 3)
        if len(s):
            rows = np.zeros((len(s), 9), np.float32)
            rows[:, :3] = s
            rows[:, 2] += dz
            rows[:, 6:9] = FIXTURE_EDGE
            segs.append(rows)
    if not tris and not segs:
        return None, None
    tri = np.ascontiguousarray(np.concatenate(tris)) if tris else np.zeros((0, 9), np.float32)
    edge = np.ascontiguousarray(np.concatenate(segs)) if segs else np.zeros((0, 9), np.float32)
    return tri, edge


def stock_edges(sb, dz: float = 0.0, color=STOCK):
    """Arêtes (traits n×9) du brut `sb` (core.stock3d.StockBox), décalé de
    `dz` en Z (haut de la pièce à Z = 0 pour la FAO, en haut du modèle) :
    pavé, ou cylindre (deux cercles et quatre génératrices)."""
    import numpy as np
    z0, z1 = sb.bottom + dz, sb.top + dz
    if sb.round:
        cx, cy = sb.center
        r = (sb.x1 - sb.x0) / 2
        ring = [(cx + r * math.cos(2 * math.pi * k / 64), cy + r * math.sin(2 * math.pi * k / 64)) for k in range(65)]
        segs = [((a[0], a[1], z), (b[0], b[1], z)) for z in (z0, z1) for a, b in zip(ring, ring[1:])]
        segs += [((ring[k][0], ring[k][1], z0), (ring[k][0], ring[k][1], z1)) for k in (0, 16, 32, 48)]
    else:
        c = [(sb.x0, sb.y0), (sb.x1, sb.y0), (sb.x1, sb.y1), (sb.x0, sb.y1)]
        segs = [((a[0], a[1], z), (b[0], b[1], z)) for z in (z0, z1) for a, b in zip(c, c[1:] + c[:1])]
        segs += [((x, y, z0), (x, y, z1)) for x, y in c]
    a = np.zeros((2 * len(segs), 9), np.float32)
    for i, (p, q) in enumerate(segs):
        a[2 * i, :3], a[2 * i + 1, :3] = p, q
    a[:, 6:9] = color
    return a


def model_arrays(model, picked=None, face_color=None, edge_color=EDGE):
    """Modèle 3D → (triangles n·3×9, arêtes m·2×9) float32 : position,
    normale de la face, couleur — tout d'un bloc (un seul tracé chacun).
    `picked` : indices des triangles des faces choisies (en orange) ;
    `face_color` : une couleur pour toute la pièce (None : celles du modèle) ;
    `edge_color` : celle des arêtes."""
    import numpy as np
    t = np.asarray(model.triangles, dtype=np.float32).reshape(-1, 3, 3)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ln = np.linalg.norm(n, axis=1)
    n = n / np.where(ln > 0, ln, 1.0)[:, None]
    N = np.repeat(n[:, None, :], 3, axis=1)
    cols = np.asarray(model.colors, dtype=np.float32).reshape(-1, 3)
    if face_color is not None:
        cols = np.tile(np.asarray(face_color, np.float32), (len(t), 1))
    if picked is not None and len(picked):
        cols = cols.copy()
        cols[np.asarray(picked, dtype=np.int64)] = PICKED_FACE
    C = np.repeat(cols.reshape(-1, 1, 3), 3, axis=1)
    tri = np.concatenate([t, N, C], axis=2).reshape(-1, 9).astype(np.float32)
    seg = np.asarray(model.segments, dtype=np.float32).reshape(-1, 3)
    edge = np.concatenate([seg, np.zeros_like(seg), np.tile(np.array(edge_color, np.float32), (len(seg), 1))],
                          axis=1)
    return np.ascontiguousarray(tri), np.ascontiguousarray(edge.astype(np.float32))


def loop_lines(loops, color=PICKED_LOOP):
    """Contours (polylignes (k, 3)) → (sommets ·×9 float32, [(premier, nombre)])
    pour un tracé GL_LINE_STRIP par contour."""
    import numpy as np
    parts, ranges, k = [], [], 0
    for L in loops:
        L = np.asarray(L, dtype=np.float32).reshape(-1, 3)
        if len(L) < 2:
            continue
        rows = np.zeros((len(L), 9), np.float32)
        rows[:, :3] = L
        rows[:, 6:] = color
        parts.append(rows)
        ranges.append((k, len(L)))
        k += len(L)
    arr = np.concatenate(parts) if parts else np.zeros((0, 9), np.float32)
    return np.ascontiguousarray(arr), ranges


def path_lines(toolpaths, *, exag: float = 1.0, rapids: bool = False):
    """Parcours : [(sommets n×9, couleur)] à tracer en lignes brisées."""
    import numpy as np
    from ..cam.model import arc_points
    out = []
    feed, rapid = (0.06, 0.38, 0.82), RAPID_COLOR
    g = 0                                               # numéro global du mouvement (tête de lecture)
    for tp in toolpaths:
        run, kind, prev = [], None, None
        for m in tp.moves:
            here = (m.x, m.y, m.z)
            k = 'rapid' if m.kind == 'rapid' else 'feed'
            if prev is not None:
                if k != kind and run:
                    out.append((run, kind))
                    run = [prev + (g - 1,)]
                pts = arc_points(prev, m, 0.05) if getattr(m, 'is_arc', False) else [here]
                run.extend(p + (g,) for p in pts)
            else:
                run = [here + (g,)]
            kind, prev = k, here
            g += 1
        if len(run) > 1:
            out.append((run, kind))
    lines = []
    for pts, kind in out:
        if kind == 'rapid' and not rapids:
            continue
        col = rapid if kind == 'rapid' else feed
        a = np.array([(x, y, z * exag if z < 0 else z, 0.0, float(i), 1.0) + col for x, y, z, i in pts],
                     dtype=np.float32)
        lines.append(a)
    return lines


#: couleurs des parcours (une par parcours, dans l'ordre) : avances ; les déplacements sont gris (cam.travel)
PATH_COLORS = [(0.06, 0.38, 0.82), (0.17, 0.58, 0.28), (0.70, 0.16, 0.55), (0.10, 0.60, 0.65),
               (0.55, 0.36, 0.10), (0.38, 0.30, 0.78), (0.78, 0.22, 0.20), (0.35, 0.45, 0.10)]
RAPID_COLOR = (0.50, 0.50, 0.50)          # à l'écran : `View3D.travel_rgb`, selon le fond
#: un rapide non vertical sous le haut du brut (cam.travel.ALERT) : l'orange vif d'avant, en trait plein
ALERT_COLOR = (0.88, 0.38, 0.0)
#: couleur par profondeur : surface, fond
DEPTH_TOP, DEPTH_BOTTOM = (0.55, 0.85, 0.35), (0.55, 0.05, 0.45)


def path_batch(toolpaths, *, exag: float = 1.0, rapids: bool = False, dz: float = 0.0, colors=True,
               meta=None, tops=None, alerts=None):
    """Toutes les trajectoires en un seul tableau (n×9) et ses morceaux
    [(début, nombre)] à tracer en lignes brisées : un seul tampon OpenGL
    même pour un programme de 150 000 mouvements. Avances : une couleur par
    parcours (`colors` vrai ou 'parcours'), dégradé de la surface au fond
    ('profondeur'), sinon bleu ; déplacements en gris, leur longueur dans la colonne 3 (1 + mm : le pointillé).
    `meta` (une liste) : reçoit (début, nombre, rang du parcours, rapide ?) de chaque morceau ; un morceau de rapides
    qui en a un dans la matière (`cam.travel.rapid_runs`, orange plein) n'est pas « rapide » : toujours montré.
    `tops` : {id(parcours) : haut du brut} (`cam.travel.tops_of`) — les avances hors matière sont alors des
    déplacements aussi, dans le même morceau que l'avance (pas un tracé de plus). `alerts` (une liste) : reçoit le
    rang des parcours qui ont un rapide dans la matière."""
    import numpy as np
    from ..cam import travel
    from ..cam.model import arc_points
    mode = 'parcours' if colors is True else ('unie' if not colors else str(colors))
    from ..core import vif_native
    got = vif_native.batch(toolpaths, tops or {}, [PATH_COLORS[k % len(PATH_COLORS) if mode == 'parcours' else 0]
                                                   for k in range(len(toolpaths))],
                           (DEPTH_TOP, DEPTH_BOTTOM) if mode == 'profondeur' else None, exag, dz, bool(rapids),
                           RAPID_COLOR, ALERT_COLOR)
    if got is not None:                                  # le même tableau, d'un bloc (25/12)
        arr, parts, away, warned = got
        if meta is not None:
            meta.extend(parts)
        if alerts is not None:
            alerts.extend(warned)
        return _grey_away(arr, away), [p[:2] for p in parts]
    deep = min((m.z for tp in toolpaths for m in tp.moves if m.kind != 'rapid'), default=0.0)
    deep = deep if deep < -1e-9 else -1.0
    chunks, ranges = [], []
    away = []                                            # (début, fin) des déplacements
    first = 0
    g = 0
    for ti, tp in enumerate(toolpaths):
        feed = PATH_COLORS[ti % len(PATH_COLORS)] if mode == 'parcours' else PATH_COLORS[0]
        run, kind, prev = [], None, None
        top = (tops or {}).get(id(tp))
        floor, lows = travel.alert_floor(top)            # un rapide non vertical sous lui : l'alerte
        if top is not None and not travel.descends(tp, top):
            top = None                                   # tracé 2D au-dessus du brut : rien à en dire

        def flush():
            nonlocal first
            if len(run) > 1 and (kind != 'rapid' or rapids):
                col = RAPID_COLOR if kind == 'rapid' else feed
                if kind == 'rapid':                      # 'away' : gris, pointillé ; 'alert' : vif ; 'cut' : usinage
                    cut = [('away' if k == 'rapid' else 'alert', qs)
                           for k, qs in travel.rapid_runs(run, floor, lows)]
                elif top is None:
                    cut = [('cut', run)]
                else:
                    cut = [('away' if air else 'cut', qs) for air, qs in travel.cut_runs(run, top)]
                pts = run
                if len(cut) > 1:                         # le point de passage, deux fois : deux couleurs
                    pts = [q for _s, qs in cut for q in qs]
                a = np.empty((len(pts), 9), dtype=np.float32)
                p = np.asarray(pts, dtype=np.float64)
                a[:, 0], a[:, 1] = p[:, 0], p[:, 1]
                a[:, 2] = np.where(p[:, 2] < 0, p[:, 2] * exag, p[:, 2]) + dz
                a[:, 3], a[:, 4], a[:, 5] = 0.0, p[:, 3], 1.0
                a[:, 6:9] = col
                if mode == 'profondeur' and kind != 'rapid':        # clair en surface, foncé au fond
                    t = np.clip(p[:, 2] / deep, 0.0, 1.0)[:, None]
                    a[:, 6:9] = (1 - t) * np.array(DEPTH_TOP) + t * np.array(DEPTH_BOTTOM)
                at, warn = 0, False
                for state, qs in cut:                    # déplacement : sa couleur, sa longueur pour le pointillé
                    if state == 'away':                  # … d'un coup pour tous, à la fin
                        away.append((first + at, first + at + len(qs)))
                    elif state == 'alert':               # rapide dans la matière : vif, plein, toujours montré
                        a[at:at + len(qs), 6:9] = ALERT_COLOR
                        warn = True
                    at += len(qs)
                if warn and alerts is not None:
                    alerts.append(ti)
                chunks.append(a)
                ranges.append((first, len(pts)))
                if meta is not None:
                    meta.append((first, len(pts), ti, kind == 'rapid' and not warn))
                first += len(pts)
        for m in tp.moves:
            here = (m.x, m.y, m.z)
            k = 'rapid' if m.kind == 'rapid' else 'feed'
            if prev is not None:
                if k != kind and run:
                    flush()
                    run = [prev + (g - 1,)]
                if getattr(m, 'is_arc', False):
                    run.extend(p + (g,) for p in arc_points(prev, m, 0.05))
                else:
                    run.append((m.x, m.y, m.z, g))
            else:
                run = [here + (g,)]
            kind, prev = k, here
            g += 1
        flush()
    return _grey_away(np.concatenate(chunks) if chunks else np.zeros((0, 9), np.float32), away), ranges


def _grey_away(arr, away):
    """Le tableau de `path_batch`, ses déplacements `away` [(début, fin)] en gris, avec leur longueur."""
    import numpy as np
    if len(away):                                        # gris, et la longueur pour le pointillé : en une fois
        r = np.asarray(away, dtype=np.int64)
        n = r[:, 1] - r[:, 0]
        start = np.repeat(r[:, 0], n)
        rows = start + np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)
        seg = np.zeros(len(arr))
        seg[1:] = np.sqrt(((arr[1:, :3].astype(np.float64) - arr[:-1, :3]) ** 2).sum(axis=1))
        cum = np.cumsum(seg)
        arr[rows, 3] = 1.0 + cum[rows] - cum[start]
        arr[rows, 6:9] = RAPID_COLOR
    return np.ascontiguousarray(arr)


#: grille au sol (fond clair), et sur fond sombre
GRID = (0.55, 0.58, 0.64)
GRID_DARK_BG = (0.30, 0.32, 0.36)


def grid_lines(x0, y0, x1, y1, z: float, color=GRID):
    """Grille au sol (traits n×9) sous la pièce : pas de 1, 2 ou 5 × 10ⁿ mm,
    une quinzaine de traits sur le grand côté, débordant un peu."""
    import numpy as np
    span = max(x1 - x0, y1 - y0, 1e-3)
    raw = span / 15
    mag = 10 ** math.floor(math.log10(raw))
    step = next(k * mag for k in (1, 2, 5, 10) if k * mag >= raw)
    m = step
    gx0, gy0 = math.floor((x0 - m) / step) * step, math.floor((y0 - m) / step) * step
    gx1, gy1 = math.ceil((x1 + m) / step) * step, math.ceil((y1 + m) / step) * step
    segs = []
    x = gx0
    while x <= gx1 + 1e-9:
        segs += [(x, gy0, z), (x, gy1, z)]
        x += step
    y = gy0
    while y <= gy1 + 1e-9:
        segs += [(gx0, y, z), (gx1, y, z)]
        y += step
    a = np.zeros((len(segs), 9), dtype=np.float32)
    a[:, :3] = segs
    a[:, 6:9] = color
    return a, step


def tool_lines(pos, diameter: float, kind: str = 'fraise', angle: float = 0.0, length: float = 12.0,
               exag: float = 1.0):
    """Silhouette de l'outil (traits n×9) à sa position : cylindre (fraise),
    cône (outil conique), avec sa pointe en `pos`."""
    import numpy as np
    x, y, z = pos
    z = z * exag if z < 0 else z
    r = max(diameter / 2, 0.05)
    col = (0.98, 0.78, 0.18)
    n = 24
    ring = [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]
    cone = 0.0
    if kind in ('conique', 'foret') and 0 < angle < 179:          # foret : sa pointe, à son angle
        cone = r / math.tan(math.radians(angle / 2))    # hauteur du cône jusqu'au plein diamètre
    top = z + cone + length
    segs = []
    for (a, b), (c, d) in zip(ring, ring[1:] + ring[:1]):
        segs.append(((x + r * a, y + r * b, top), (x + r * c, y + r * d, top)))
        segs.append(((x + r * a, y + r * b, z + cone), (x + r * c, y + r * d, z + cone)))
    for a, b in ring[::6]:
        segs.append(((x + r * a, y + r * b, z + cone), (x + r * a, y + r * b, top)))
        if cone > 0:
            segs.append(((x, y, z), (x + r * a, y + r * b, z + cone)))
    arr = [p + (0.0, 0.0, 1.0) + col for s in segs for p in s]
    return np.array(arr, dtype=np.float32)


# --- vue OpenGL -----------------------------------------------------------------------------
def samples() -> int:
    """Anticrénelage de la vue 3D (F10 › Performances) : 0, 2, 4 ou 8 échantillons ;
    aucun en rendu logiciel (sans carte graphique, chaque échantillon coûte au processeur)."""
    try:
        from .. import portable
        st = portable.settings()
        if str(st.value('affichage/gpu', 'auto') or 'auto') == 'logiciel':
            return 0
        n = int(st.value('vue3d/anticrenelage', 4))
    except (TypeError, ValueError, ImportError):
        n = 4
    return n if n in (0, 2, 4, 8) else 4


#: direction de la lumière par rapport à la vue (commande Éclairage) : azimut et hauteur, en degrés
LIGHT_DEFAULT = {'azimuth': 30.0, 'elevation': math.degrees(math.atan(1.4))}
LIGHT = dict(LIGHT_DEFAULT)


def ready_model(load, *args):
    """`load(*args)` — la pièce 3D lue, dans le fil de travail de `progress.run` — et ses calculs faits une fois que
    la vue, la liste Éléments, le sélecteur et la mesure demandent aussitôt après dans le fil de l'interface : corps,
    faces, corps des arêtes (plusieurs corps). Avant (15/12) : 1 à 2 s de gel au premier affichage d'un STL de
    300 000 triangles, autant au premier clic du sélecteur. Mêmes valeurs, dans le même ordre (corps d'abord, comme
    `elements3d`)."""
    from ..core import progress as P
    m = load(*args)
    if m is not None and len(m.triangles):
        P.check()
        m.body_ids()
        P.check()
        m.face_ids()
        if m.body_count() > 1 and len(m.segments):     # un seul corps : `_part_bodies` ne les demande pas
            P.check()
            m.segment_bodies()
    return m


def light_vector(yaw: float) -> tuple[float, float, float]:
    a = math.radians(yaw - LIGHT['azimuth'])
    return math.sin(a), -math.cos(a), math.tan(math.radians(min(85.0, max(0.0, LIGHT['elevation']))))


class View3D(QOpenGLWidget):
    """Vue OpenGL du relief."""

    #: faces ou contours choisis au clic (modèle 3D)
    selectionChanged = Signal()
    orthoChanged = Signal(bool)             # projection orthogonale ou non (bouton, touches O et 5)
    #: le mode « Mesurer une distance (3D) » en cours (`ui.measure3d_mode.Measure3D`) ; None hors du mode
    measure3d = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.relief = None
        self.model = None                   # modèle 3D du fichier (prioritaire sur le relief)
        self.exag = 1.0
        self.show_paths = True
        self.max_side = MAX_SIDE            # finesse de la surface affichée (FINESSE)
        self.show_plate = True              # plaque de travail (bloc, arêtes en filaire)
        self.show_rapids = False
        self.path_tops = None               # trajectoires → {id : haut du brut} (cam.travel) ; None : rapides seuls
        self.path_alerts: list = []         # rangs des trajectoires qui ont un rapide dans la matière (légende)
        self.alpha = 1.0                    # opacité de la matière et des modèles (set_alpha)
        #: trajectoires tracées sur un modèle 3D, et leur décalage en Z (le haut de
        #: la pièce est Z = 0 pour la FAO, en haut du modèle dans le fichier)
        self.model_paths: list = []
        self.model_dz = 0.0
        self.stock_lines = None             # arêtes du brut autour du modèle (stock_edges), sous « Plaque »
        self.fixture = (None, None)         # matériel de serrage (fixture_arrays), sous « Plaque »
        self.yaw, self.pitch = VIEWS['iso']
        self.zoom = 1.0
        self.pan = QVector3D(0, 0, 0)
        self.ortho = False                  # projection orthogonale (sans perspective)
        self.display = 'filaire'            # DISPLAY (filaire par défaut)
        self.clip = None                    # coupe : rien au-dessus de ce Z (None : pas de coupe)
        self.triad = True                   # trièdre des axes dans le coin
        self.show_origin = True             # l'origine du programme (X0 Y0 Z0) : rond, croix, axes (demande du 12/12)
        self.grid = True                    # grille au sol sous la pièce
        self.overlay = True                 # cotes de la pièce et légende des parcours
        self.hidden: set = set()            # éléments masqués sans drapeau à eux : 'matiere', 'outil' (ELEMENT_FLAGS)
        self.hidden_paths: set = set()      # parcours masqués (rangs dans `drawn_paths()`), sans rien recharger
        self._tags: list = []               # l'élément de chaque tracé de `_draws` (visible_draws)
        self._path_arr = None               # sommets des trajectoires tracées, et leurs morceaux :
        self._path_meta: list = []          # (début, nombre, rang du parcours, rapide ?)
        self._paths_dirty = False           # leur tampon seul à refaire (refresh_paths)
        self._visible_cache = None          # (clé, tracés) de visible_draws, d'une image à l'autre
        self.path_colors = True             # 'parcours' (ou vrai), 'profondeur', 'unie' (ou faux)
        self.picks: list = []               # points choisis au clic (au plus deux) : (x, y, z) vrais
        self.select_mode = 'off'            # SELECT_MODES : ce que choisit un clic sur le modèle 3D
        self.sel_faces: set = set()         # faces choisies (numéros de `model.face_ids()`)
        self.sel_loops: list = []           # contours fermés choisis : polylignes (k, 3), repère du modèle
        self.edge_chains: list = []         # arêtes qu'un clic peut choisir (mode 'aretes') : polylignes (k, 3)
        self.sel_edges: set = set()         # leurs rangs
        self.sel_items: list = []           # sélecteur (mode 'filtre') : `core.pick3d.Item`, dans l'ordre du choix
        from ..core.pick3d import DEFAULT as _PICK_DEFAULT
        self.pick_filters: set = set(_PICK_DEFAULT)      # ses cases (menu F3)
        self._rect = None                   # rectangle du sélecteur en cours (x0, y0, x1, y1 à l'écran)
        self.band_host = None               # le plan de travail 2D, qui garde le mode du rectangle (touche E) ;
        self._band_touch = False            # sans lui, celui de la vue : objets touchés, sinon inclus
        self._rect_toggled = False          # E pendant ce rectangle : la notification reste, même sans glisser
        self._rect_key_held = False         # E encore tenue : ses répétitions après le rectangle
        self._sel_scene = None              # (clé, scène, contours du dessin, leurs objets, leur tracé) du sélecteur
        self._sel_priming = False           # la scène du sélecteur se fait dans un fil de travail (`selector_scene`)
        self._scene_rev = 0                 # change à chaque pièce ou relief posé : la scène du sélecteur à refaire
        self._sel_bodies = None             # (scène, corps des points et arêtes de la pièce : `_part_bodies`)
        self._items_moves = ()              # déplacements des corps que les éléments choisis suivent déjà
        self.hidden_bodies: set = set()     # corps masqués (numéros de `model.body_ids()`)
        self.body_moves: dict = {}          # corps déplacés (animation) : numéro → (R 3×3, t 3)
        self.body_colors = False            # une couleur par corps
        self.analysis = None                # ('depouille', direction, angle) ou ('acces', direction) : couleurs
        self._analysis_cache = None         # (clé, (triangles, couleurs, origines, parts)) de la dernière analyse
        self.part_color = None              # couleur choisie pour la pièce (r, g, b) ; None : celles du modèle
        self.edge_color = None              # couleur choisie des arêtes ; None : selon le fond (edge_for)
        self._dark_bg = None                # fond sombre au dernier chargement (thème changé : rechargé)
        self.setup = None                   # réglage FAO (avances) pour les temps de la légende
        self._deep: tuple = ([], [], 0.0)   # mouvements lus, leur nombre, leur point le plus bas
        self._stats: dict = {}              # parcours → (durée s, longueur en avance mm)
        self._pick_pts = None               # sommets des trajectoires montrées (pour le clic)
        self._press = None
        self._grab = None                   # à l'appui : (azimut, hauteur, décalage, usage) ; Échap les remet
        self._orbit_raw = None              # angles du geste sans pas de 15° (core.nav3d.orbit)
        self._far = 0.0                     # le plus grand écart à l'appui pendant le geste (pixels)
        self._origin_cache = None           # (clé, (X0, Y0)) du zéro du programme (program_xy)
        self.playhead = 1e12                # lecture : mouvements après ce numéro estompés
        self._tool_arr = None               # silhouette de l'outil (lecture)
        self.ok = None                      # OpenGL utilisable (après initializeGL)
        self._bounds_memo = None            # (modèle, ses triangles, ses arêtes, bornes) : `bounds`
        self._dirty = True
        self._last = None
        self._bufs = []
        self.setMinimumSize(200, 150)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.note = ''                                  # le message du panneau, dans la légende
        self._legend = None                             # dépliée ? (None : lu au premier besoin)
        self._legend_box = None                         # sa ligne cliquable, à l'écran
        self._legend_click = False
        from PySide6.QtGui import QSurfaceFormat
        fmt = QSurfaceFormat(self.format())
        fmt.setSamples(samples())                       # anticrénelage : traits et arêtes lissés (repli si absent)
        self.setFormat(fmt)

    # --- données ----------------------------------------------------------------------
    def set_relief(self, relief) -> None:
        self.relief = relief
        self.model = None
        self._selector_reset()                           # la pièce partie : sélecteur lâché, scène à refaire
        self.hidden_paths = set()
        self.picks, self._pick_pts = [], None
        self._dirty = True
        self.update()
        if self.measure3d is not None:                   # autre relief : la mesure en cours est oubliée
            self.measure3d.changed()

    def set_model(self, model) -> None:
        """Affiche un modèle 3D (`io.model3d.Model3D`) : faces ombrées des
        deux côtés, arêtes. Un autre modèle : la sélection est effacée."""
        self._selector_reset(model is not self.model)    # scène du sélecteur à refaire (même pièce retouchée)
        if model is not self.model and (self.sel_faces or self.sel_loops):
            self.sel_faces, self.sel_loops = set(), []
            self.selectionChanged.emit()
        if model is not self.model:
            self.hidden_bodies, self.body_moves = set(), {}
            self.hidden_paths = set()                    # rangs des parcours d'un autre modèle
        self.model = model
        self.relief = None
        self.zoom, self.pan = 1.0, QVector3D(0, 0, 0)
        self.picks, self._pick_pts = [], None
        self._dirty = True
        self.update()
        if self.measure3d is not None:                   # autre pièce : la mesure en cours est oubliée
            self.measure3d.changed()

    def bounds(self) -> tuple:
        """(x0, y0, z0, x1, y1, z1) de ce qui est affiché. Celles de la pièce sont gardées tant que la pièce et ses
        tableaux sont les mêmes : la caméra les demande à chaque image, chaque survol, chaque clic (15/12 : 50 ms à
        chaque fois sur 300 000 triangles)."""
        m = self.model
        if m is not None:
            memo = self._bounds_memo
            if memo is None or memo[0] is not m or memo[1] is not m.triangles or memo[2] is not m.segments:
                memo = self._bounds_memo = (m, m.triangles, m.segments, m.bounds())
            return memo[3]
        self._bounds_memo = None
        r = self.relief
        x0, y0, x1, y1 = r.area if r is not None else (0, 0, 100, 50)
        return (x0, y0, 0.0, x1, y1, 0.0)

    def set_exag(self, k: float) -> None:
        self.exag = max(0.1, float(k))
        self._dirty = True
        self.update()

    def set_view(self, name: str) -> None:
        self.yaw, self.pitch = VIEWS.get(name, VIEWS['iso'])
        self.zoom, self.pan = 1.0, QVector3D(0, 0, 0)
        self.update()

    def set_playhead(self, k: float, tool=None) -> None:
        """Lecture : mouvements jusqu'au numéro k en couleur, la suite
        estompée ; `tool` : (position, diamètre, nature, angle) de l'outil."""
        self.playhead = float(k)
        if tool is None:
            self._tool_arr = None
        else:
            pos, dia, kind, ang = tool
            dz = self.model_dz if self.model is not None else 0.0
            self._tool_arr = tool_lines((pos[0], pos[1], pos[2] + dz), dia, kind, ang,
                                        exag=self.exag if self.model is None else 1.0)
        self.update()

    def fit(self) -> None:
        """Tout voir : zoom et décalage remis, orientation gardée."""
        self.zoom, self.pan = 1.0, QVector3D(0, 0, 0)
        self.update()

    def set_ortho(self, on: bool) -> None:
        changed = self.ortho != bool(on)
        self.ortho = bool(on)
        self.update()
        if changed:
            self.orthoChanged.emit(self.ortho)          # le bouton Orthogonale suit (touches O, 5)

    def set_display(self, mode: str) -> None:
        self.display = mode if mode in DISPLAY else 'aretes'
        self._dirty = True
        self.update()

    def z_range(self) -> tuple[float, float]:
        """(Z bas, Z haut) de ce qui est affiché (relief : jusqu'au fond de la
        plaque ; pièce : avec son brut s'il est montré — grille dessous, coupe
        sur toute sa hauteur)."""
        if self.model is not None:
            b = self.bounds()
            s = self.stock_lines if self.show_plate else None
            if s is not None and len(s):
                return min(b[2], float(s[:, 2].min())), max(b[5], float(s[:, 2].max()))
            return b[2], b[5]
        r = self.relief
        if r is None:
            return -1.0, 0.0
        th = r.plate[4] if r.plate else max(2.0, 3 * -min(r.sim.deepest, 0.0))
        return -max(th, -min(r.sim.deepest, 0.0) * self.exag), 0.0

    def set_clip(self, frac: float | None) -> None:
        """Coupe horizontale : `frac` de 0 (fond) à 1 (haut) ; None ou ≥ 1 : aucune."""
        if frac is None or frac >= 0.999:
            self.clip = None
        else:
            z0, z1 = self.z_range()
            self.clip = z0 + (z1 - z0) * max(0.0, float(frac))
        self.update()

    def _geometry(self):
        import numpy as np
        r = self.relief
        strips, per = mesh(r.sim, exag=self.exag, max_side=getattr(self, 'max_side', MAX_SIDE))
        x0, y0, x1, y1 = r.area
        if r.plate:
            px, py, pw, ph, th = r.plate
            bx = box(px, py, px + pw, py + ph, -th, 0.0)
        else:
            th = max(2.0, 3 * -min(r.sim.deepest, 0.0))
            bx = box(x0, y0, x1, y1, -th, 0.0)
        lines = self._path_batch(r.toolpaths, exag=self.exag)         # montrées ou non : sans recharger
        return strips, per, np.ascontiguousarray(bx), lines

    # --- OpenGL -------------------------------------------------------------------------
    def initializeGL(self) -> None:
        from PySide6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram
        try:
            self.prog = QOpenGLShaderProgram(self)
            self.ok = bool(self.prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, VS)
                           and self.prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, FS)
                           and self.prog.link())
        except Exception:
            self.ok = False
        if self.ok:
            f = self.context().functions()
            f.glEnable(GL_DEPTH_TEST)
            try:
                from .. import gpu
                gpu.note_renderer(f.glGetString(0x1F01))          # GL_RENDERER : la carte utilisée
            except Exception:                                     # fiche seulement : sans elle
                pass

    def _buffer(self, arr):
        from PySide6.QtOpenGL import QOpenGLBuffer
        b = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        b.create()
        b.bind()
        data = arr.tobytes()
        b.allocate(data, len(data))
        b.release()
        return b

    def _upload(self) -> None:
        import numpy as np
        for b in self._bufs:
            b.destroy()
        self._bufs = []
        self._draws = []
        self._tags = []                                  # l'élément de chaque tracé (visible_draws)
        self._path_arr, self._path_meta, self._paths_dirty = None, [], False
        self._deep = ([], [], 0.0)
        self._visible_cache = None
        if self.model is not None:
            shown, keep = self.shown_model()
            picked = self.selected_triangles()
            if keep is not None and len(picked):                  # numéros dans le modèle montré
                picked = np.flatnonzero(np.isin(keep, picked))      # triangle recoupé : tous ses morceaux
            dark = self._background().lightness() < 128
            self._dark_bg = dark
            tri, edge = model_arrays(shown, picked, None if self.body_colors or self.analysis else self.part_color,
                                     self.edge_rgb())
            if len(tri) and self.display == 'filaire' and len(picked):   # filaire : les faces choisies seules
                tri = np.ascontiguousarray(tri.reshape(-1, 3, 9)[picked].reshape(-1, 9))
            if len(tri) and (self.display != 'filaire' or len(picked)):
                self._draw(tri, GL_TRIANGLES, [(0, len(tri))], 1.0, 1.0, 'matiere')
            if len(edge) and self.display != 'ombre':
                self._draw(edge, GL_LINES, [(0, len(edge))], 0.0, 0.0, 'matiere')
            if self.stock_lines is not None and len(self.stock_lines):     # même masqués : montrés sans recharger
                self._draw(self.stock_lines, GL_LINES, [(0, len(self.stock_lines))], 0.0, 0.0, 'plaque')
            ftri, fedge = self.fixture
            if ftri is not None and len(ftri) and self.display != 'filaire':
                self._draw(ftri, GL_TRIANGLES, [(0, len(ftri))], 1.0, 1.0, 'plaque')
            if fedge is not None and len(fedge):
                if dark:                                   # fond sombre : arêtes du matériel éclaircies
                    fedge = fedge.copy()
                    fedge[:, 6:9] = FIXTURE_EDGE_DARK_BG
                self._draw(fedge, GL_LINES, [(0, len(fedge))], 0.0, 0.0, 'plaque')
            if self.sel_loops:
                arr, ranges = loop_lines(self.sel_loops)
                if ranges:
                    self._draw(arr, GL_LINE_STRIP, ranges, 0.0, 0.0, 'selection')
            for heavy, rgb in ((self._selector_gl_lines(), PICKED_FACE), (self._offered_lines(), OFFERED_2D)):
                arr, ranges = loop_lines(heavy, rgb) if heavy else (None, [])
                if ranges:                               # sélecteur : beaucoup d'arêtes, contours 2D offerts
                    self._draw(arr, GL_LINE_STRIP, ranges, 0.0, 0.0, 'selection')
            if self.model_paths:
                arr, ranges = self._path_batch(self.model_paths, dz=self.model_dz)
                if ranges:
                    self._draw(arr, GL_LINE_STRIP, ranges, 0.0, 0.0, 'parcours')
            self._picks_shown()
            self._add_grid()
            return
        if self.relief is None:
            return
        strips, per, bx, lines = self._geometry()
        if self.display == 'filaire':                  # filaire : les parcours, et les arêtes de la plaque
            edges = box_edges(bx)
            if len(edges):
                self._draw(edges, GL_LINES, [(0, len(edges))], 0.0, 0.0, 'plaque')
        if self.display != 'filaire':                  # filaire : les parcours seuls
            self._draw(strips, GL_TRIANGLE_STRIP, [(j * per, per) for j in range(strips.shape[0])], 1.0, 0.0,
                       'matiere')
            self._draw(bx, GL_TRIANGLES, [(0, len(bx))], 1.0, 0.0, 'plaque')
        arr, ranges = lines
        if ranges:
            self._draw(arr, GL_LINE_STRIP, ranges, 0.0, 0.0, 'parcours')
        self._picks_shown()
        self._add_grid()

    def _draw(self, arr, mode, ranges, lit, two, tag) -> None:
        """Un tracé de plus : son tampon, et l'élément qu'il montre (`ELEMENT_FLAGS`, 'selection')."""
        self._bufs.append(self._buffer(arr))
        self._draws.append((self._bufs[-1], mode, ranges, lit, two))
        self._tags.append(tag)

    def _add_grid(self) -> None:
        """Grille au sol, sous le bas de tout ce qui peut se montrer (le brut compris, même masqué : elle ne bouge pas
        quand on le montre ou le masque) ; faite même cachée (`visible_draws` la saute)."""
        x0, y0, _z0, x1, y1, _z1 = self.bounds()
        keep, self.show_plate = self.show_plate, True
        try:
            z = self.z_range()[0] - 0.01
        finally:
            self.show_plate = keep
        dark = self._background().lightness() < 128      # fond sombre : grille discrète sous les arêtes claires
        g, self.grid_step = grid_lines(x0, y0, x1, y1, z, color=GRID_DARK_BG if dark else GRID)
        if len(g):
            self._draw(g, GL_LINES, [(0, len(g))], 0.0, 0.0, 'grille')

    def camera(self) -> QMatrix4x4:
        x0, y0, z0, x1, y1, z1 = self.bounds()
        size = max(x1 - x0, y1 - y0, z1 - z0, 1e-3 if self.model is not None else 1.0)
        c = QVector3D((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) + self.pan
        dist = size * 1.5 / self.zoom
        yaw, pitch = math.radians(self.yaw), math.radians(self.pitch)
        eye = c + QVector3D(dist * math.cos(pitch) * math.sin(yaw), -dist * math.cos(pitch) * math.cos(yaw),
                            dist * math.sin(pitch))
        m = QMatrix4x4()
        aspect = self.width() / max(1, self.height())
        if self.ortho:                                 # même cadrage que la perspective à la distance de visée
            h = dist * math.tan(math.radians(17.5))
            m.ortho(-h * aspect, h * aspect, -h, h, -dist * 10 - size, dist * 10 + size)
        else:
            m.perspective(35.0, aspect, max(dist * 0.01, 0.01), dist * 10 + size)
        up = QVector3D(0, 1, 0) if abs(self.pitch) > 89 else QVector3D(0, 0, 1)
        m.lookAt(eye, c, up)
        return m

    def _background(self) -> QColor:
        from .theme import canvas_colors
        return QColor(canvas_colors()['bg'].split(';')[0])

    def edge_rgb(self) -> tuple:
        """Couleur des arêtes du modèle : celle choisie, sinon lisible sur le fond."""
        return tuple(self.edge_color) if self.edge_color else edge_for(self._background())

    def release_gpu(self) -> int:
        """Tampons de la carte graphique rendus (vue masquée) ; rechargés au
        prochain affichage. Rend le nombre de tampons libérés."""
        bufs = list(self._bufs)
        if not bufs or self.context() is None:
            return 0
        self.makeCurrent()
        try:
            for b in bufs:
                b.destroy()
        finally:
            self.doneCurrent()
        self._bufs = []
        self._draws = []
        self._tags = []
        self._visible_cache = None
        self._paths_dirty = False                        # tout est à refaire (_dirty)
        self._dirty = True
        return len(bufs)

    def hideEvent(self, ev) -> None:                    # noqa: N802 (API Qt)
        # vue masquée (panneau fermé, onglet 2D) : la mémoire graphique revient aux autres programmes
        self.release_gpu()
        if self.measure3d is not None:                   # vue masquée ou fermée : la mesure est quittée
            self.measure3d.quit()
        super().hideEvent(ev)

    def paintGL(self) -> None:
        if not self.ok:
            self._paint_fallback()
            return
        f = self.context().functions()
        bg = self._background()
        f.glClearColor(bg.redF(), bg.greenF(), bg.blueF(), 1.0)
        f.glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        f.glEnable(GL_DEPTH_TEST)                      # à chaque image : le trièdre (QPainter) remet l'état à zéro
        if self.relief is None and self.model is None:
            if self.note:                              # rien à montrer : le message dit pourquoi
                p = QPainter(self)
                self.paint_overlay(p)
                p.end()
            return
        if self.model is not None and self._dark_bg is not None and self._dark_bg != (bg.lightness() < 128):
            self._dirty = True                         # thème clair ↔ sombre : arêtes recolorées
        if self._dirty:
            self._upload()
            self._dirty = False
        elif self._paths_dirty:                        # un œil de parcours : les trajectoires seules
            self._upload_paths()
        self.prog.bind()
        self.prog.setUniformValue('mvp', self.camera())
        self.prog.setUniformValue1f('clipz', float(self.clip) if self.clip is not None else 1e9)
        self.prog.setUniformValue1f('playhead', float(self.playhead))
        self.prog.setUniformValue('light', QVector3D(*light_vector(self.yaw)))
        self.prog.setUniformValue('travel', QVector3D(*self.travel_rgb()))
        self.prog.setUniformValue('dash', QVector2D(*self.dash_mm()))
        self.prog.setUniformValue1f('hidetravel', 0.0 if self.show_rapids else 1.0)  # « Rapides » : tous les gris
        stride = 9 * 4
        locs = [(self.prog.attributeLocation(n), off) for n, off in (('pos', 0), ('nrm', 12), ('col', 24))]
        see_through = self.alpha < 0.999
        if see_through:                                # matière translucide : les parcours se voient au travers
            f.glEnable(GL_BLEND)
            f.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        for buf, mode, ranges, lit, two in self.visible_draws():     # éléments masqués : sautés
            surface = mode in (GL_TRIANGLES, GL_TRIANGLE_STRIP)
            self.prog.setUniformValue1f('lit', float(lit))
            self.prog.setUniformValue1f('twosided', float(two))
            self.prog.setUniformValue1f('alpha', float(self.alpha) if surface else 1.0)
            self.prog.setUniformValue1f('useidx', 1.0 if mode == GL_LINE_STRIP else 0.0)
            if see_through:
                f.glDepthMask(not surface)             # les faces translucides ne masquent pas ce qui est derrière
            buf.bind()
            for loc, off in locs:
                self.prog.enableAttributeArray(loc)
                self.prog.setAttributeBuffer(loc, GL_FLOAT, off, 3, stride)
            offset = mode in (GL_TRIANGLES, GL_TRIANGLE_STRIP) and self.model is not None
            if offset:                                 # faces un peu en retrait : arêtes nettes par-dessus
                f.glEnable(GL_POLYGON_OFFSET_FILL)
                f.glPolygonOffset(1.0, 1.0)
            for first, count in ranges:
                f.glDrawArrays(mode, first, count)
            if offset:
                f.glDisable(GL_POLYGON_OFFSET_FILL)
            buf.release()
        if see_through:
            f.glDepthMask(True)
            f.glDisable(GL_BLEND)
        if self._tool_arr is not None and len(self._tool_arr) and 'outil' not in self.hidden:   # l'outil, dessus
            buf = self._buffer(self._tool_arr)
            self.prog.setUniformValue1f('lit', 0.0)
            self.prog.setUniformValue1f('useidx', 0.0)
            self.prog.setUniformValue1f('alpha', 1.0)
            buf.bind()
            for loc, off in locs:
                self.prog.enableAttributeArray(loc)
                self.prog.setAttributeBuffer(loc, GL_FLOAT, off, 3, stride)
            f.glDrawArrays(GL_LINES, 0, len(self._tool_arr))
            buf.release()
            buf.destroy()
        self.prog.release()
        if self.triad or self.overlay or self.show_origin or self.measure3d is not None or self._selector_shown():
            p = QPainter(self)
            if self.show_origin:
                self.paint_origin(p)
            if self.triad:
                self.paint_triad(p)
            if self.overlay:
                self.paint_overlay(p)
            if self._selector_shown():                 # sélecteur : points, arêtes, contours 2D, rectangle
                self.paint_selector(p)
            if self.measure3d is not None:             # éléments survolé et choisis, trait de la mesure
                self.measure3d.paint(p)
            p.end()

    def triad_axes(self) -> list:
        """[(nom, dx, dy)] : axes X, Y, Z vus de la caméra (vecteurs écran unitaires,
        y vers le bas), du plus loin au plus proche."""
        yaw, pitch = math.radians(self.yaw), math.radians(self.pitch)
        # repère caméra : droite, haut (même convention que camera())
        right = (math.cos(yaw), math.sin(yaw), 0.0)
        fwd = (-math.cos(pitch) * math.sin(yaw), math.cos(pitch) * math.cos(yaw), -math.sin(pitch))
        up = (right[1] * fwd[2] - right[2] * fwd[1], right[2] * fwd[0] - right[0] * fwd[2],
              right[0] * fwd[1] - right[1] * fwd[0])
        out = []
        for name, v in (('X', (1, 0, 0)), ('Y', (0, 1, 0)), ('Z', (0, 0, 1))):
            dx = sum(a * b for a, b in zip(v, right))
            dy = -sum(a * b for a, b in zip(v, up))
            depth = sum(a * b for a, b in zip(v, fwd))
            out.append((depth, name, dx, dy))
        return [(n, dx, dy) for _d, n, dx, dy in sorted(out, reverse=True)]

    def paint_triad(self, p: QPainter) -> None:
        """Trièdre des axes en bas à gauche (X rouge, Y vert, Z bleu)."""
        from PySide6.QtGui import QPen
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        o = QPointF(38.0, self.height() - 38.0)
        cols = {'X': QColor('#e03131'), 'Y': QColor('#2f9e44'), 'Z': QColor('#1971c2')}
        for name, dx, dy in self.triad_axes():
            e = QPointF(o.x() + dx * 26, o.y() + dy * 26)
            p.setPen(QPen(cols[name], 2.2))
            p.drawLine(o, e)
            p.drawText(QPointF(e.x() + dx * 7 - 4, e.y() + dy * 7 + 4), name)

    def origin_xyz(self) -> tuple:
        """L'origine du programme (X0 Y0 Z0 de la FAO) dans le repère affiché : X0 Y0 du panneau FAO
        (`program_xy`) ; pièce 3D, Z0 en haut de la pièce (`model_dz`) ; relief, Z0 à la surface."""
        x, y = self.program_xy()
        return x, y, float(self.model_dz) if self.model is not None else 0.0

    def program_xy(self) -> tuple:
        """X0 Y0 du programme en mm du dessin : `cam_panel.program_origin()` (zéro de la plaque, celui du post ou de
        la machine, origine du dessin), (0, 0) sans FAO ; recalculé quand le réglage FAO, l'origine du dessin, la
        plaque ou le post des Options changent, gardé sinon (le tracé de chaque image n'y repasse pas)."""
        win = getattr(self._panel(), 'win', None)
        cp = getattr(win, 'cam_panel', None)
        doc = getattr(cp, 'doc', None)
        if doc is None or not hasattr(cp, 'program_origin'):
            return 0.0, 0.0
        ex = doc.extra if isinstance(getattr(doc, 'extra', None), dict) else {}
        pl = getattr(doc, 'plate', None)
        st = getattr(win, 'settings', None)
        key = (id(doc), repr(ex.get('fao')), repr(ex.get('origine')),
               None if pl is None else (pl.x, pl.y, pl.width, pl.height),
               str(st.value('fao/post', '') or '') if st is not None else '')
        if self._origin_cache is not None and self._origin_cache[0] == key:
            return self._origin_cache[1]
        o = cp.program_origin()
        xy = (float(o[0]), float(o[1])) if o else (0.0, 0.0)
        self._origin_cache = (key, xy)
        return xy

    def origin_marker(self):
        """Le repère de l'origine à l'écran (`core.nav3d.origin_marker`), ou None (vue vide)."""
        if (self.relief is None and self.model is None) or self.width() <= 0 or self.height() <= 0:
            return None
        from ..core.nav3d import origin_marker
        x0, y0, z0, x1, y1, z1 = self.bounds()
        size = max(x1 - x0, y1 - y0, z1 - z0, 1e-3)
        return origin_marker(list(self.camera().data()), self.width(), self.height(), self.origin_xyz(),
                             size * 0.15)

    def paint_origin(self, p: QPainter) -> None:
        """L'origine dans la vue (d'après le repère de VectorCraft) : ses axes X rouge, Y vert, Z bleu, un rond et
        une croix ; hors de la vue, un rond épinglé au bord."""
        from PySide6.QtGui import QPen
        mk = self.origin_marker()
        if mk is None:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = self._background().lightness() < 128
        ink = QColor('#e9ecef') if dark else QColor('#343a40')
        cols = {'X': QColor('#e03131'), 'Y': QColor('#2f9e44'), 'Z': QColor('#1971c2')}
        if not mk['inside']:
            c = QPointF(*mk['pin'])
            p.setPen(QPen(ink, 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, 5.0, 5.0)
            p.drawText(QPointF(c.x() + 8, c.y() + 4), '0')
            return
        c = QPointF(*mk['center'])
        for name, x, y in mk['axes']:
            p.setPen(QPen(cols[name], 2.0))
            p.drawLine(c, QPointF(x, y))
            ux, uy = x - c.x(), y - c.y()
            n = math.hypot(ux, uy) or 1.0
            p.drawText(QPointF(x + ux / n * 8 - 4, y + uy / n * 8 + 4), name)
        p.setPen(QPen(ink, 1.5))
        p.setBrush(self._background())
        p.drawEllipse(c, 6.0, 6.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(c.x() - 4, c.y()), QPointF(c.x() + 4, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - 4), QPointF(c.x(), c.y() + 4))

    def overlay_lines(self) -> list:
        """Textes de la surimpression : cotes de la pièce, pas de la grille,
        projection, et la légende des parcours [(texte, couleur ou None)]."""
        x0, y0, z0, x1, y1, z1 = self.bounds()
        if self.relief is not None and self.model is None:
            z0, z1 = self.z_range()
        f = lambda v: f'{v:.2f}'.rstrip('0').rstrip('.').replace('.', ',')       # noqa: E731
        out = [(f'X {f(x1 - x0)} × Y {f(y1 - y0)} × Z {f(z1 - z0)} mm', None)]
        extra = [tr('orthogonale') if self.ortho else tr('perspective')]
        if self.grid and getattr(self, 'grid_step', 0):
            extra.append(tr('grille {0} mm').format(f(self.grid_step)))
        out.append(('  —  '.join(extra), None))
        tps = (self.model_paths if self.model is not None else
               (self.relief.toolpaths if self.relief is not None else [])) if self.show_paths else []
        if self.path_colors in (True, 'parcours') and len(tps) > 1:
            for i, tp in [(i, tp) for i, tp in enumerate(tps) if i not in self.hidden_paths][:12]:
                out.append((str(getattr(tp, 'name', '') or tr('Parcours {0}').format(i + 1)) + self._stat_text(tp),
                            PATH_COLORS[i % len(PATH_COLORS)]))
        tps = [tp for i, tp in enumerate(tps) if i not in self.hidden_paths]   # masqués : pas comptés
        if tps and self.path_colors == 'profondeur':          # échelle des couleurs de profondeur
            deep = self._deepest(tps)
            out.append((tr('Surface : 0 mm'), DEPTH_TOP))
            out.append((tr('Fond : {0} mm').format(f(deep)), DEPTH_BOTTOM))
        if tps:
            if self.show_rapids:                              # légende du pointillé gris
                out.append((tr('Pointillé gris : déplacements hors matière'), self.travel_rgb()))
            if self.path_alerts:                              # … et de l'alerte, montrée même sans les rapides
                out.append((tr('Orange plein : rapide dans la matière'), ALERT_COLOR))
            tot = sum(self._stat(tp)[0] for tp in tps)
            feed = sum(self._stat(tp)[1] for tp in tps)
            from ..cam.timing import format_duration
            out.append((tr('Total : {0} estimées, {1} m en avance').format(
                format_duration(tot), f'{feed / 1000:.2f}'.replace('.', ',')), None))
            mach = next((s for tp in tps if (s := getattr(tp, 'machine_seconds', None))), None)
            if mach:                                          # durée calculée par la machine (fichier joint)
                out.append((tr('Durée prévue par la machine : {0}').format(format_duration(mach)), None))
        out += [(t, None) for t in self.pick_lines()]        # points mesurés, en dernier
        return out

    def _deepest(self, tps) -> float:
        """Le point le plus bas des parcours `tps`, hors rapides : relu quand leurs mouvements changent, pas à chaque
        image (la légende est refaite pendant qu'on tourne la pièce)."""
        moves = [tp.moves for tp in tps]
        counts = [len(m) for m in moves]
        known, was, deep = self._deep
        if counts != was or any(a is not b for a, b in zip(known, moves)):
            deep = min((m.z for tp in tps for m in tp.moves if m.kind != 'rapid'), default=0.0)
            self._deep = (moves, counts, deep)
        return deep

    def _stat(self, tp) -> tuple:
        """(durée estimée s, longueur en avance mm) d'un parcours, en cache."""
        key = (id(tp), len(tp.moves))
        v = self._stats.get(key)
        if v is None:
            from ..cam import model as M, timing
            try:
                sec = timing.path_seconds(tp, self.setup or M.CamSetup())
            except Exception:                            # parcours incomplet : pas de temps
                sec = 0.0
            v = self._stats[key] = (sec, tp.lengths()[0])
            if len(self._stats) > 500:
                self._stats = {key: v}
        return v

    def _stat_text(self, tp) -> str:
        from ..cam.timing import format_duration
        sec, feed = self._stat(tp)
        return f'  — {format_duration(sec)}, {feed / 1000:.2f} m'.replace('.', ',')

    # --- légende sur l'image : une ligne, dépliable d'un clic (20/12) ---------------------------
    def _settings(self):
        """Les réglages de la fenêtre (panneau 3D, ou fenêtre posée sur la fenêtre principale), ou None."""
        w = self.parent()
        while w is not None:
            cand = getattr(getattr(w, 'win', None), 'settings', None) or getattr(w, 'settings', None)
            if hasattr(cand, 'value') and hasattr(cand, 'contains'):   # un QSettings
                return cand
            w = w.parent()
        return None

    def legend_open(self) -> bool:
        """La légende est-elle dépliée (retenu ; d'office : une ligne) ?"""
        if self._legend is None:
            st = self._settings()
            self._legend = st is not None and st.value(LEGEND_KEY, False) in (True, 'true', '1', 1)
        return self._legend

    def set_legend(self, on: bool) -> None:
        self._legend = bool(on)
        st = self._settings()
        if st is not None:
            st.setValue(LEGEND_KEY, self._legend)
        self.update()

    def legend_lines(self) -> list:
        """Ce que la légende écrit, [(texte, couleur ou None)] : dépliée, tout et le message du panneau ; repliée, les
        cotes et la durée sur une ligne, puis ce qu'on vient de choisir ou un avertissement ; vue vide, le message."""
        note = [(self.note, None)] if self.note else []
        if self.relief is None and self.model is None:
            return note
        lines = self.overlay_lines()
        if self.legend_open():
            return [('▾ ' + lines[0][0], None)] + lines[1:] + note
        picks = [(t, None) for t in self.pick_lines()]
        total = [t for t, c in lines[1:len(lines) - len(picks)] if c is None][1:2]   # la ligne « Total : … »
        told = note if self.sel_faces or self.sel_loops or self.sel_items or '⚠' in self.note else []
        return [('▸ ' + '  —  '.join([lines[0][0]] + total), None)] + picks + told

    def legend_at(self, pos) -> bool:
        """La souris est-elle sur la ligne qui plie et déplie la légende ?"""
        return self.overlay and self._legend_box is not None and self._legend_box.contains(pos)

    def paint_overlay(self, p: QPainter) -> None:
        from PySide6.QtGui import QFont
        dark = self._background().lightness() < 128
        ink = QColor('#e9ecef') if dark else QColor('#343a40')
        fnt = QFont(p.font())
        fnt.setPointSizeF(max(7.5, fnt.pointSizeF()))
        p.setFont(fnt)
        fm = p.fontMetrics()
        room = max(60, self.width() - 16)
        lines = [(fm.elidedText(t, Qt.TextElideMode.ElideRight, room - (20 if c is not None else 0)), c)
                 for t, c in self.legend_lines()]
        wide = max((fm.horizontalAdvance(t) + (20 if c is not None else 0) for t, c in lines), default=0)
        plate = QColor(self._background())               # fond voilé : lisible sur les trajectoires
        plate.setAlpha(190)
        if lines:
            p.fillRect(QRectF(3, 4, wide + 10, 16 * len(lines) + 4), plate)
        empty = self.relief is None and self.model is None
        self._legend_box = QRectF(3, 4, fm.horizontalAdvance(lines[0][0]) + 10, 18) if lines and not empty else None
        if not self.legend_open():
            ink.setAlpha(205)                            # repliée : discrète
        y = 18
        for text, col in lines:
            if col is not None:
                p.fillRect(8, y - 9, 14, 9, QColor.fromRgbF(*col))
                p.setPen(ink)
                p.drawText(28, y, text)
            else:
                p.setPen(ink)
                p.drawText(8, y, text)
            y += 16

    def save_image(self, path: str) -> bool:
        """Image de la vue (PNG, JPEG) à la taille de l'écran."""
        img = self.grabFramebuffer() if self.ok else self.grab().toImage()
        return bool(img.save(str(path)))

    def set_alpha(self, a: float) -> None:
        """Opacité de la matière et des modèles (0 = invisible, 1 = opaque) :
        les parcours et le dessin restent dessinés en plein."""
        self.alpha = max(0.0, min(1.0, float(a)))
        self.update()

    # --- éléments montrés ou masqués (demande du 07/12) ------------------------------------
    def hidden_tags(self) -> set:
        """Les éléments masqués (étiquettes des tracés à sauter)."""
        out = set(self.hidden)
        for key, attr in ELEMENT_FLAGS.items():
            if attr and not getattr(self, attr):
                out.add(key)
        return out

    def visible_draws(self) -> list:
        """Les tracés à faire (`_draws` sans ceux des éléments masqués) ; des trajectoires, les morceaux des parcours
        montrés et les rapides s'ils le sont. Rien n'est rechargé : montrer ou masquer ne coûte qu'une image. Gardés
        d'une image à l'autre tant que rien ne change (vidés par `_upload`, `_upload_paths`, `release_gpu`)."""
        off = frozenset(self.hidden_tags())
        key = (id(self._path_meta), frozenset(self.hidden_paths), bool(self.show_rapids), off, len(self._draws))
        kept = self._visible_cache
        if kept is not None and kept[0] == key:
            return kept[1]
        tags = self._tags if len(self._tags) == len(self._draws) else [''] * len(self._draws)
        ok = None
        out = []
        for d, tag in zip(self._draws, tags):
            if tag in off:
                continue
            if tag == 'parcours' and (self.hidden_paths or not self.show_rapids):
                if ok is None:
                    ok = {(f, n) for f, n, i, rapid in self._path_meta
                          if i not in self.hidden_paths and (self.show_rapids or not rapid)}
                ranges = [r for r in d[2] if tuple(r) in ok]
                if not ranges:
                    continue
                d = (d[0], d[1], ranges, d[3], d[4])
            out.append(d)
        self._visible_cache = (key, out)
        return out

    def shown(self, key: str) -> bool:
        """L'élément `key` (ELEMENT_FLAGS) est-il montré ?"""
        attr = ELEMENT_FLAGS.get(key)
        return bool(getattr(self, attr)) if attr else key not in self.hidden

    def set_shown(self, key: str, on: bool) -> None:
        """Un élément montré ou masqué tout de suite, sans rien recalculer ni recharger."""
        attr = ELEMENT_FLAGS.get(key)
        if attr:
            setattr(self, attr, bool(on))
        elif on:
            self.hidden.discard(key)
        else:
            self.hidden.add(key)
        if key in ('parcours', 'rapides') and not self._dirty:
            self._picks_shown()                          # le clic ne vise que ce qui se voit
        self.update()

    def set_hidden_paths(self, ranks) -> None:
        """Les parcours masqués (rangs dans `drawn_paths()`), sans rien recharger."""
        self.hidden_paths = set(int(i) for i in ranks)
        if not self._dirty:
            self._picks_shown()
        self.update()

    def drawn_paths(self) -> list:
        """Les trajectoires que la vue trace (masquées comprises)."""
        if self.model is not None:
            return list(self.model_paths)
        return list(self.relief.toolpaths) if self.relief is not None else []

    def travel_rgb(self) -> tuple:
        """Le gris des déplacements (cam.travel) sur ce fond, et sur la matière montrée : la couleur choisie pour la
        pièce, sinon celle de la surface usinée et de ses flancs."""
        from ..cam import travel
        if self.display == 'filaire':
            c = QColor(travel.color(self._background().name()))
        else:
            part = QColor.fromRgbF(*self.part_color).name() if self.part_color else '#cca378'   # SURFACE
            c = QColor(travel.color(self._background().name(), part, '#a88561', least=1.7))      # … SIDE
        return c.redF(), c.greenF(), c.blueF()

    def dash_mm(self) -> tuple:
        """(trait, vide) du pointillé des déplacements, en mm : les mêmes pixels à tout zoom (`camera`)."""
        from ..cam import travel
        x0, y0, z0, x1, y1, z1 = self.bounds()
        size = max(x1 - x0, y1 - y0, z1 - z0, 1e-3 if self.model is not None else 1.0)
        mm = 2 * size * 1.5 / self.zoom * math.tan(math.radians(17.5)) / max(1, self.height())
        return tuple(v * mm for v in travel.DASH)

    def _path_batch(self, toolpaths, exag: float = 1.0, dz: float = 0.0):
        """`path_batch` de toutes les trajectoires, rapides comprises (montrés ou non, sans recharger), ses morceaux
        notés (`_path_meta`)."""
        meta = []
        tops = self.path_tops(toolpaths) if self.path_tops is not None else None
        self.path_alerts = []
        arr, ranges = path_batch(toolpaths, exag=exag, rapids=True, dz=dz, colors=self.path_colors, meta=meta,
                                 tops=tops, alerts=self.path_alerts)
        self._path_arr, self._path_meta = arr, meta
        return arr, ranges

    def _path_points(self):
        """Sommets des trajectoires montrées (n, 3), ou None."""
        import numpy as np
        arr = self._path_arr
        if arr is None or not len(arr) or not self.show_paths:
            return None
        keep = [(f, n) for f, n, i, rapid in self._path_meta
                if i not in self.hidden_paths and (self.show_rapids or not rapid)]
        return np.concatenate([arr[f:f + n, :3] for f, n in keep]) if keep else None

    def _picks_shown(self) -> None:
        """Points visés au clic : les sommets des trajectoires montrées (et les arêtes du modèle)."""
        pts = self._path_points()
        self._pick_pts = self._model_points(pts) if self.model is not None else pts

    def refresh_paths(self) -> None:
        """Les trajectoires seules changées (l'œil d'un parcours) : leur tampon seul refait à la prochaine image ; la
        matière, le brut, la grille restent tels quels sur la carte graphique."""
        self._paths_dirty = True
        self._path_arr, self._pick_pts = None, None
        self.update()

    def _upload_paths(self) -> None:
        """Refait le tampon des trajectoires seul (voir `refresh_paths`), à sa place dans les tracés."""
        self._paths_dirty = False
        self._visible_cache = None
        k = next((i for i, t in enumerate(self._tags) if t == 'parcours'), -1)
        if k >= 0:
            old = self._draws[k][0]
            old.destroy()
            self._bufs = [b for b in self._bufs if b is not old]
            del self._draws[k], self._tags[k]
        exag, dz = (1.0, self.model_dz) if self.model is not None else (self.exag, 0.0)
        arr, ranges = self._path_batch(self.drawn_paths(), exag=exag, dz=dz)
        if ranges:
            at = k if k >= 0 else len(self._draws)
            buf = self._buffer(arr)
            self._bufs.append(buf)
            self._draws.insert(at, (buf, GL_LINE_STRIP, ranges, 0.0, 0.0))
            self._tags.insert(at, 'parcours')
        self._picks_shown()

    def _paint_fallback(self) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self._background())
        if self.model is not None and 'matiere' not in self.hidden:
            self._paint_wireframe(p)
        elif self.relief is not None:
            from ..cam.simulate import render
            img = render(self.relief.sim, width=max(200, self.width()))
            img = img.scaled(self.width(), self.height() - 24, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
            p.drawImage(QPointF((self.width() - img.width()) / 2, 24), img)
        p.setPen(QColor('#ffffff'))
        p.drawText(8, 16, tr('OpenGL indisponible : vue de dessus ombrée'))
        if self.show_origin and self.model is not None:  # filaire projeté par la caméra : l'origine aussi
            self.paint_origin(p)
        if self.measure3d is not None:
            self.measure3d.paint(p)
        p.end()

    def _paint_wireframe(self, p: QPainter) -> None:
        """Sans OpenGL : arêtes du modèle projetées (même caméra)."""
        import numpy as np
        seg = np.asarray(self.model.segments, dtype=np.float64).reshape(-1, 3)
        if not len(seg):
            return
        m = np.array(self.camera().data(), dtype=np.float64).reshape(4, 4)   # colonne par colonne
        h = np.c_[seg, np.ones(len(seg))] @ m
        w = np.where(np.abs(h[:, 3]) > 1e-9, h[:, 3], 1e-9)
        x = (h[:, 0] / w + 1) * 0.5 * self.width()
        y = (1 - h[:, 1] / w) * 0.5 * self.height()
        from PySide6.QtCore import QLineF
        p.setPen(QColor('#d8dde6') if self._background().lightness() < 128 else QColor('#1e2433'))
        p.drawLines([QLineF(x[i], y[i], x[i + 1], y[i + 1]) for i in range(0, len(x) - 1, 2)])

    # --- souris -------------------------------------------------------------------------
    # Commandes de VectorCraft (demande du 12/12, `core/nav3d.py`) : clic gauche = choisir, glisser droit = tourner
    # (Maj : pas de 15°), clic droit = menu de la vue, milieu ou Ctrl + droit = déplacer, Échap pendant le geste = la
    # vue d'avant ; F10 › « Vue 3D : boutons de la souris » › classique : l'usage d'avant.
    def _panel(self):
        """Le panneau de la vue (`Panel3D`), en remontant les parents (la vue est dans un QSplitter), ou None."""
        w = self.parent()
        while w is not None and not hasattr(w, 'elem_buttons'):
            w = w.parent()
        return w

    def _player(self):
        """Le lecteur des parcours du panneau (`Player`), ou None : la vue est dans un QSplitter, son parent n'a
        pas de lecteur (avant le 14/12, Espace ne lançait jamais la lecture)."""
        return getattr(self._panel(), 'player', None)

    def mouse_scheme(self) -> str:
        """L'usage des boutons de la souris (réglage `vue3d/souris`) : 'vectorcraft' ou 'classique' — les réglages
        de la fenêtre (panneau 3D, ou fenêtre d'analyse posée sur la fenêtre principale)."""
        from ..core.nav3d import scheme_of
        st = self._settings()
        if st is None:
            return scheme_of(None)
        from .options import value
        return scheme_of(value(st, 'vue3d/souris'))

    @staticmethod
    def _button_name(b):
        """'gauche', 'droit', 'milieu' (le premier tenu, dans cet ordre) ou None."""
        for flag, name in ((Qt.MouseButton.LeftButton, 'gauche'), (Qt.MouseButton.RightButton, 'droit'),
                           (Qt.MouseButton.MiddleButton, 'milieu')):
            if b & flag:
                return name
        return None

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self.legend_at(ev.position()):
            self.set_legend(not self.legend_open())      # la ligne de la légende : pliée, dépliée
            self._legend_click = True
            return
        self._last = ev.position()
        self._press = ev.position()
        self._grab = (self.yaw, self.pitch, QVector3D(self.pan), self.mouse_scheme())   # Échap : la vue d'avant
        self._orbit_raw = (self.yaw, self.pitch)        # angles sans pas (Maj : montrés au pas de 15°)
        self._far = 0.0                                  # le plus grand écart à l'appui pendant le geste
        self._rect = None
        if ev.button() == Qt.MouseButton.LeftButton and self.select_mode == 'filtre' and self.measure3d is None \
                and self._grab[3] != 'classique' and self.model is not None and self.pick_filters \
                and self.face_at(ev.position()) is None:  # sélecteur, glissé depuis le vide : rectangle
            x, y = ev.position().x(), ev.position().y()
            self._rect = (x, y, x, y)
            self._rect_toggled = False

    def mouseMoveEvent(self, ev) -> None:
        if self._last is None:
            if self.measure3d is not None:               # mode de mesure : l'élément sous la souris surligné
                self.measure3d.hover(ev.position())
            return
        from ..core import nav3d as NV
        d = ev.position() - self._last
        self._last = ev.position()
        if self._press is not None:                      # un aller-retour reste un glisser, pas un clic
            self._far = max(self._far, (ev.position() - self._press).manhattanLength())
        if self._rect is not None:                       # rectangle du sélecteur : il suit la souris, la vue reste
            self._rect = self._rect[:2] + (ev.position().x(), ev.position().y())
            self.update()
            return
        mods = ev.modifiers()
        scheme = self._grab[3] if self._grab is not None else NV.DEFAULT_SCHEME
        act = NV.drag_action(scheme, self._button_name(ev.buttons()),
                             ctrl=bool(mods & Qt.KeyboardModifier.ControlModifier))
        if act == 'tourner' and scheme == 'classique':  # comme avant
            self.yaw = (self.yaw - d.x() * 0.4) % 360
            self.pitch = max(-89.9, min(89.9, self.pitch + d.y() * 0.3))     # par-dessous aussi
        elif act == 'tourner':
            self._orbit_raw = NV.orbit(*(self._orbit_raw or (self.yaw, self.pitch)), d.x(), d.y())
            self.yaw, self.pitch = NV.snapped(*self._orbit_raw, snap=bool(mods & Qt.KeyboardModifier.ShiftModifier))
        elif act == 'deplacer':
            self._pan_by(d)
        self.update()

    def _pan_by(self, d) -> None:
        """La vue déplacée d'un glisser de `d` pixels (dans le plan du sol, comme avant)."""
        x0, y0, z0, x1, y1, z1 = self.bounds()
        k = max(x1 - x0, y1 - y0, z1 - z0, 1e-3) / max(1, self.height()) / self.zoom * 1.2
        yaw = math.radians(self.yaw)
        right = QVector3D(math.cos(yaw), math.sin(yaw), 0)
        fwd = QVector3D(-math.sin(yaw), math.cos(yaw), 0)
        self.pan += right * (-d.x() * k) + fwd * (d.y() * k)

    def mouseReleaseEvent(self, ev) -> None:
        from ..core import nav3d as NV
        if self._legend_click:
            self._legend_click = False
            return
        self._last = None
        p0, self._press = self._press, None
        grab, self._grab = self._grab, None
        moved = max(self._far, (ev.position() - p0).manhattanLength()) if p0 is not None else None
        rect, self._rect = self._rect, None
        if rect is not None:
            self.update()                                # le rectangle n'est plus tracé
            if moved is not None and moved >= 4 and self.measure3d is None:
                both = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
                self.select_rect(rect[:2] + (ev.position().x(), ev.position().y()), add=bool(ev.modifiers() & both))
                return
        act = NV.click_action(grab[3] if grab is not None else NV.DEFAULT_SCHEME, self._button_name(ev.button()),
                              moved, measuring=self.measure3d is not None)
        if self.measure3d is not None:                   # mode de mesure : clic gauche = élément, clic droit = quitter
            if act == 'mesure':
                self.measure3d.released(ev.position(), ev.button())
            return
        if act == 'choisir' and self.select_mode == 'filtre' and self.model is not None:   # le sélecteur (F3)
            both = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
            self.select_filtered(ev.position(), toggle=bool(ev.modifiers() & both))     # Ctrl, Maj : ajouter, retirer
            return
        if act == 'choisir':
            if self.select_mode != 'off' and self.model is not None:
                mods = ev.modifiers()
                add = bool(mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
                self.select_at(ev.position(), add=add)
            else:
                self.pick_at(ev.position())
        elif act == 'menu':
            self.context_menu(ev.position())

    def context_menu(self, pos=None, exec_menu: bool = True):
        """Le menu du clic droit (sans glisser) : origine, vues, tout voir, projection, sélection effacée. Montré
        sans bloquer (`popup`) ; `exec_menu=False` : construit seulement (essais). Rend le menu."""
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        a = m.addAction(tr('Origine'))
        a.setCheckable(True)
        a.setChecked(bool(self.show_origin))
        a.toggled.connect(lambda on: self.set_origin_shown(on))
        m.addSeparator()
        for key, label in (('dessus', tr('Dessus')), ('face', tr('Face')), ('cote', tr('Côté')),
                           ('iso', tr('Perspective'))):
            m.addAction(label).triggered.connect(lambda _=False, k=key: self.set_view(k))
        m.addAction(tr('Tout voir')).triggered.connect(lambda _=False: self.fit())
        o = m.addAction(tr('Orthogonale'))
        o.setCheckable(True)
        o.setChecked(bool(self.ortho))
        o.toggled.connect(lambda on: self.set_ortho(on))
        if self.sel_faces or self.sel_loops or self.sel_items:
            m.addSeparator()
            m.addAction(tr('Effacer la sélection')).triggered.connect(lambda _=False: self.clear_selection())
        if exec_menu and pos is not None:
            m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)   # fermé : détruit (pas un menu de plus par clic)
            self._menu = m                               # gardé le temps qu'il est montré
            m.popup(self.mapToGlobal(pos.toPoint()))
        return m

    def set_origin_shown(self, on: bool) -> None:
        """L'origine montrée ou masquée comme par l'élément « Origine » (son bouton, la commande du ruban)."""
        set_element = getattr(self._panel(), 'set_element', None)
        if callable(set_element):
            set_element('origine', bool(on))
        else:
            self.set_shown('origine', bool(on))

    # --- sélection de faces et de contours (modèle 3D) -----------------------------------
    def ray_at(self, pos):
        """Rayon de la caméra sous le point `pos` de l'écran : (origine,
        direction unitaire), repère du modèle ; None si la vue est vide."""
        import numpy as np
        if self.width() <= 0 or self.height() <= 0:
            return None
        m = np.array(self.camera().data(), dtype=np.float64).reshape(4, 4)
        try:
            inv = np.linalg.inv(m)
        except np.linalg.LinAlgError:
            return None
        x = 2.0 * pos.x() / self.width() - 1.0
        y = 1.0 - 2.0 * pos.y() / self.height()
        a = np.array([x, y, -1.0, 1.0]) @ inv
        b = np.array([x, y, 1.0, 1.0]) @ inv
        if abs(a[3]) < 1e-12 or abs(b[3]) < 1e-12:
            return None
        a, b = a[:3] / a[3], b[:3] / b[3]
        d = b - a
        n = np.linalg.norm(d)
        return (a, d / n) if n > 0 else None

    def shown_model(self):
        """(modèle montré, triangle d'origine de chacun ou None) : corps
        masqués retirés, corps déplacés (animation), couleur par corps,
        couleurs d'une analyse de surface (triangles recoupés pour
        l'accessibilité) — le modèle lui-même s'il n'y a rien de tout cela."""
        import numpy as np
        m = self.model
        if m is None or not (self.hidden_bodies or self.body_moves or self.body_colors or self.analysis):
            return m, None
        from ..io.model3d import Model3D
        bodies = m.body_ids()
        tris = np.asarray(m.triangles, dtype=np.float32)
        cols = np.asarray(m.colors, dtype=np.float32)
        segs = np.asarray(m.segments, dtype=np.float32)
        sb = m.segment_bodies() if (self.hidden_bodies or self.body_moves) and len(segs) else None
        if self.body_moves:
            tris = tris.copy()
            segs = segs.copy()
            for b, (R, t) in self.body_moves.items():
                sel = bodies == b
                R, t = np.asarray(R, dtype=np.float32), np.asarray(t, dtype=np.float32)
                tris[sel] = tris[sel] @ R.T + t
                if sb is not None:
                    ss = sb == b
                    segs[ss] = segs[ss] @ R.T + t
        if self.body_colors:
            pal = np.asarray(BODY_COLORS, dtype=np.float32)
            cols = pal[bodies % len(pal)]
        keep = None
        if self.hidden_bodies:
            keep = np.flatnonzero(~np.isin(bodies, list(self.hidden_bodies)))
            tris, cols = tris[keep], cols[keep]
            if sb is not None:
                segs = segs[~np.isin(sb, list(self.hidden_bodies))]
        if self.analysis:
            tris, cols, keep, _shares = self._analysed(tris, keep)
        return Model3D(tris, cols, segs, m.name), keep

    def _analysed(self, tris, keep):
        """Analyse de surface (core.analysis3d, d'après SolidCraft) des
        triangles montrés : (triangles, couleurs, triangle d'origine de
        chacun, parts de la surface par couleur) ; gardée tant que le modèle,
        l'analyse, les corps masqués ou déplacés ne changent pas."""
        import numpy as np
        from ..core import analysis3d as AN
        key = (id(self.model), self.analysis, tuple(sorted(self.hidden_bodies)),
               tuple((b, np.asarray(R).tobytes(), np.asarray(t).tobytes()) for b, (R, t) in sorted(self.body_moves.items())))
        if self._analysis_cache is not None and self._analysis_cache[0] == key:
            return self._analysis_cache[1]
        if self.analysis[0] == 'depouille':
            cls, pal = AN.draft_classes(tris, self.analysis[1], self.analysis[2]), AN.DRAFT_COLORS
        else:                                           # accessibilité : grands triangles recoupés, jugés morceau par morceau
            span = float(np.ptp(np.asarray(tris).reshape(-1, 3), axis=0).max()) if len(tris) else 1.0
            tris, parent = AN.subdivide(tris, max(span / 50, 1e-3), max(150_000, len(tris)))
            keep = parent if keep is None else np.asarray(keep)[parent]
            cls, pal = AN.access_classes(tris, self.analysis[1]), AN.ACCESS_COLORS
        out = (np.asarray(tris, dtype=np.float32), np.asarray(pal, dtype=np.float32)[cls], keep,
               AN.area_shares(tris, cls, len(pal)))
        self._analysis_cache = (key, out)
        return out

    def set_body_hidden(self, b: int, hidden: bool) -> None:
        (self.hidden_bodies.add if hidden else self.hidden_bodies.discard)(int(b))
        self._dirty = True
        self.update()

    def set_body_moves(self, moves: dict) -> None:
        """Corps déplacés : {numéro: (R 3×3, t 3)} ; {} : tous à leur place."""
        self.body_moves = dict(moves or {})
        self._dirty = True
        self.update()

    def face_at(self, pos):
        """(face, triangle, point touché) sous le clic, ou None (plan de
        coupe : ce qui est au-dessus ne compte pas ; corps masqués ou
        déplacés : tels qu'à l'écran)."""
        import numpy as np
        from ..core import faces3d
        if self.model is None or not len(self.model.triangles):
            return None
        ray = self.ray_at(pos)
        if ray is None:
            return None
        shown, keep = self.shown_model()
        tris = np.asarray(shown.triangles)
        idx = keep
        if self.clip is not None:
            low = np.flatnonzero(tris[:, :, 2].min(axis=1) <= self.clip)
            tris = tris[low]
            idx = low if idx is None else idx[low]
        i, t = faces3d.ray_hit(tris, *ray)
        if i < 0:
            return None
        if idx is not None:
            i = int(idx[i])
        hit = ray[0] + t * ray[1]
        return int(self.model.face_ids()[i]), i, hit

    def set_edge_chains(self, chains) -> None:
        """Les arêtes qu'un clic peut choisir (mode 'aretes')."""
        import numpy as np
        self.edge_chains = [np.asarray(c, dtype=np.float64) for c in chains]
        self.set_edge_selection(())

    def set_edge_selection(self, ranks) -> None:
        self.sel_edges = {int(k) for k in ranks if 0 <= int(k) < len(self.edge_chains)}
        self.set_selection(loops=[self.edge_chains[k] for k in sorted(self.sel_edges)])

    def edge_at(self, pos, radius: float = 12.0):
        """Le rang de l'arête sous le clic, à moins de `radius` pixels ; une arête vue passe avant
        une arête cachée. None : aucune."""
        import numpy as np
        from PySide6.QtCore import QPointF
        from ..core import faces3d
        if not self.edge_chains or self.width() <= 0 or self.height() <= 0:
            return None
        m = np.array(self.camera().data(), dtype=np.float64).reshape(4, 4)
        here = np.array([pos.x(), pos.y()], dtype=np.float64)
        found = []
        for k, chain in enumerate(self.edge_chains):
            h = np.c_[chain, np.ones(len(chain))] @ m
            front = h[:, 3] > 1e-9
            w = np.where(front, h[:, 3], 1.0)
            xy = np.c_[(h[:, 0] / w + 1.0) * 0.5 * self.width(), (1.0 - h[:, 1] / w) * 0.5 * self.height()]
            a, b = xy[:-1], xy[1:]
            ab = b - a
            t = np.clip(((here - a) * ab).sum(axis=1) / np.maximum((ab * ab).sum(axis=1), 1e-9), 0.0, 1.0)
            d = np.linalg.norm(here - (a + ab * t[:, None]), axis=1)
            d[~(front[:-1] & front[1:])] = np.inf
            j = int(np.argmin(d))
            if d[j] <= radius:
                found.append((float(d[j]), k, chain[j] + (chain[j + 1] - chain[j]) * t[j], a[j] + ab[j] * t[j]))
        if not found:
            return None
        found.sort(key=lambda f: f[0])
        tris = None if self.model is None else np.asarray(self.model.triangles)
        if tris is not None and len(tris):
            tol = max(self.bounds()[3] - self.bounds()[0], self.bounds()[4] - self.bounds()[1], 1e-3) * 0.01
            for _d, k, point, xy in found[:6]:
                ray = self.ray_at(QPointF(float(xy[0]), float(xy[1])))
                if ray is None:
                    continue
                i, t = faces3d.ray_hit(tris, *ray)
                if i < 0 or t >= float((point - ray[0]) @ ray[1]) - tol:
                    return k
        return found[0][1]

    def select_at(self, pos, add: bool = False):
        """Clic de sélection : la face visée (mode 'faces') ou le contour
        fermé de cette face le plus proche du point visé (mode 'contours') ;
        `add` (Ctrl ou Maj) : ajoutée à la sélection, ou retirée si elle y
        est déjà. Un clic dans le vide sans `add` efface tout. Rend la face
        ou le contour, ou None."""
        import numpy as np
        from ..core import faces3d
        if self.select_mode == 'aretes':                 # un clic ajoute ou retire ; dans le vide, rien ne change
            k = self.edge_at(pos)
            if k is not None:
                self.set_edge_selection(self.sel_edges ^ {k})
            return k
        hit = self.face_at(pos)
        if hit is None:
            if not add and (self.sel_faces or self.sel_loops):
                self.clear_selection()
            return None
        face, _tri, point = hit
        if self.select_mode == 'contours':
            loops = faces3d.boundary_loops(self.model.triangles,
                                           faces3d.face_triangles(self.model.face_ids(), [face]))
            if not loops:
                return None
            loop = min(loops, key=lambda L: _dist_to_polyline(point, L))
            same = [k for k, L in enumerate(self.sel_loops) if len(L) == len(loop) and np.allclose(L, loop)]
            if not add:
                self.sel_loops = [] if same and len(self.sel_loops) == 1 else [loop]
                self.sel_faces = set()
            elif same:
                del self.sel_loops[same[0]]
            else:
                self.sel_loops.append(loop)
            result = loop
        else:
            if not add:
                self.sel_faces = set() if self.sel_faces == {face} else {face}
                self.sel_loops = []
            elif face in self.sel_faces:
                self.sel_faces.discard(face)
            else:
                self.sel_faces.add(face)
            result = face
        self._dirty = True
        self.update()
        self.selectionChanged.emit()
        return result

    def set_selection(self, faces=(), loops=()) -> None:
        import numpy as np
        self.sel_faces = {int(f) for f in faces}
        self.sel_loops = [np.asarray(L, dtype=float) for L in loops] if loops else []
        self.sel_items = []                              # le sélecteur reprend ces faces et contours (selector_items)
        self._dirty = True
        self.update()
        self.selectionChanged.emit()

    def clear_selection(self) -> None:
        self.set_selection()

    # --- sélecteur multiple (demande du 12/12, `core/pick3d.py`) -------------------------------------------------
    def selector_items(self) -> list:
        """La sélection du sélecteur (`core.pick3d.Item`, dans l'ordre du choix), d'accord avec les faces et
        contours fermés choisis autrement (modes « Faces » et « Contours fermés », faces semblables, zone d'un
        usinage) : ceux-ci y sont repris, ceux qui n'y sont plus retirés."""
        from ..core import pick3d as PK
        keys = [PK.loop_key(L) for L in self.sel_loops]
        items = [it for it in self.sel_items if (it.kind == 'surface' and it.face in self.sel_faces)
                 or (it.kind == 'contour3d' and it.key in keys) or it.kind not in ('surface', 'contour3d')]
        have = {it.key for it in items}
        items += [PK.face_item(f) for f in sorted(self.sel_faces) if ('surface', f) not in have]
        items += [PK.loop_item(L) for L, k in zip(self.sel_loops, keys) if k not in have]
        return items

    def _apply_items(self, items) -> None:
        """La sélection du sélecteur posée : ses faces et ses contours fermés 3D deviennent `sel_faces` et
        `sel_loops` (faces → calques 2D, usinage, zone d'un usinage les lisent)."""
        import numpy as np
        self.sel_items = list(items)
        self.sel_faces = {it.face for it in self.sel_items if it.kind == 'surface' and it.face >= 0}
        self.sel_loops = [np.asarray(it.pts, dtype=float) for it in self.sel_items if it.kind == 'contour3d']
        self._dirty = True
        self.update()
        self.selectionChanged.emit()

    def _selector_reset(self, drop: bool = True) -> None:
        """Pièce ou relief posé : la scène du sélecteur est à refaire (`_scene_rev`, pas l'identité du modèle,
        qu'un autre peut reprendre) ; `drop` (autre pièce, relief) : ses éléments sont lâchés."""
        self._scene_rev += 1
        self._sel_scene = self._rect = self._sel_bodies = None
        if drop and self.sel_items:
            self.sel_items = []
            self.selectionChanged.emit()

    def selector_scene(self, lazy: bool = False, worker: bool = False):
        """(scène `core.measure3d.Scene` de ce que la vue montre — la pièce telle qu'à l'écran et, case « Contours
        fermés 2D » cochée, le dessin au plan du dessin, sans les trajectoires —, {rang: polyligne} des contours
        fermés du dessin) : faite au premier besoin (clic, rectangle, tracé du sélecteur), gardée tant que la pièce
        (`_scene_rev`), ses corps, la coupe ou le dessin ne changent pas ; refaite, la sélection est suivie
        (`_prune_items`). `lazy` (le tracé, à chaque image) : refaite seulement si la pièce ou le dessin ont changé —
        corps déplacés (animation), masqués, coupe : au prochain clic. `worker` (clic relâché, rectangle : jamais
        pendant un tracé) : une grande scène (`measure3d_mode.PRIME_MIN`) est faite dans un fil de travail
        (`progress.run`, Annuler : lève `Cancelled`) — 15/12 : un STL fin de 130 000 triangles, 4 à 6 s de gel au
        premier clic."""
        from ..core import pick3d as PK
        from . import measure3d_mode as MM
        win, doc, key = self._selector_key()
        old = self._sel_scene[0] if self._sel_scene is not None else None
        if old == key or (lazy and old is not None and (old[0], old[-1]) == (key[0], key[-1])):
            return self._sel_scene[1], self._sel_scene[2]
        if self._sel_priming:                            # scène en cours dans un fil de travail : une image pendant
            if self._sel_scene is not None:              # l'attente n'en refait pas une dans le fil de l'interface
                return self._sel_scene[1], self._sel_scene[2]
            from ..core.measure3d import Scene
            return Scene(), {}
        keep, self.show_paths = self.show_paths, False   # les trajectoires ne se choisissent pas ici
        try:
            parts = MM.scene_parts(self, doc)
        finally:
            self.show_paths = keep
        if worker and win is not None and MM.scene_weight(parts) >= MM.PRIME_MIN:
            from .progress import Cancelled, run
            self._sel_priming = True
            try:
                sc, _drawn = run(win, tr('Vue 3D'), MM.scene_of, parts)
            finally:
                self._sel_priming = False
            if self._selector_key()[2] != key:           # la pièce ou le dessin ont changé pendant le calcul :
                raise Cancelled()                        # résultat périmé, ni gardé ni utilisé
        else:
            sc, _drawn = MM.scene_of(parts)
        owners: list = []                                # l'objet du dessin de chaque contour
        contours = MM.drawing_contours(doc, owners) if doc is not None else []
        loops = PK.contours2d(sc, {n for n, (c, _h) in enumerate(contours) if c.closed})
        own = {n: owners[n] for n in loops if n < len(owners)}
        self._sel_scene = (key, sc, loops, own, [loops[n] for n in sorted(loops)[:MAX_2D_SHOWN]])
        self._dirty = True                               # les contours offerts : dans les tampons de la vue
        self.update()
        self._prune_items(sc, loops, own)
        return sc, loops

    def _selector_key(self):
        """(fenêtre, dessin offert ou None, clé de la scène du sélecteur) : ce dont elle dépend (`selector_scene`)."""
        import numpy as np
        from . import measure3d_mode as MM
        win = getattr(self._panel(), 'win', None)
        doc = getattr(getattr(win, 'canvas', None), 'doc', None) if 'contours2d' in self.pick_filters else None
        hist = getattr(win, 'history_signature', None)
        moves = tuple((b, np.asarray(R).tobytes(), np.asarray(t).tobytes())
                      for b, (R, t) in sorted(self.body_moves.items()))
        key = (self._scene_rev, tuple(sorted(self.hidden_bodies)), moves, self.clip, self.analysis,
               self.shown('matiere'), self.model_dz,
               None if doc is None else (id(doc), hist() if callable(hist) else (), MM.doc_signature(doc)))
        return win, doc, key

    def _stable2d(self, it):
        """Un contour 2D choisi reçoit l'identité de son objet du dessin (le rang change d'une scène à l'autre)."""
        if it is not None and it.kind == 'contour2d' and len(it.key) == 2 and self._sel_scene is not None:
            leaf, j = self._sel_scene[3].get(it.key[1], (None, 0))
            if leaf is not None:
                it.key, it.owner = ('contour2d', id(leaf), j), leaf
        return it

    def _prune_items(self, sc, loops, own) -> None:
        """La scène refaite (dessin retouché, corps masqué ou déplacé, coupe) : les points, arêtes et contours 2D
        choisis qui n'y sont plus sortent de la sélection ; un contour 2D dont l'objet reste suit sa forme."""
        import numpy as np
        from ..core import pick3d as PK
        if not any(it.kind in ('point', 'arete', 'contour2d') for it in self.sel_items):
            return
        self._follow_moves()
        pts = set(PK.point_keys(np.concatenate([e.pts[:1] for e in sc.point_els]))) if sc.point_els else set()
        edges = {PK.edge_key(e.pts) for e in sc.curve_els if e.what == 'arete'}
        now = {('contour2d', id(leaf), j): n for n, (leaf, j) in own.items()}
        keep = []
        for it in self.sel_items:
            if it.kind == 'contour2d':
                n = now.get(it.key)
                new = PK.contour2d_item(sc, n, loops) if n is not None else None
                if new is None:
                    continue
                new.key, new.owner = it.key, it.owner
                it = new
            elif it.body is not None:                    # de la pièce : suit son corps (coupe : gardé), masqué : sorti
                if it.body in self.hidden_bodies:
                    continue
            elif (it.kind == 'point' and it.key not in pts) or (it.kind == 'arete' and it.key not in edges):
                continue
            keep.append(it)
        if len(keep) != len(self.sel_items) or any(a is not b for a, b in zip(keep, self.sel_items)):
            self.sel_items = keep
            self._dirty = True
            self.update()
            self.selectionChanged.emit()

    def _moves_sig(self) -> tuple:
        import numpy as np
        return tuple((b, np.asarray(R, dtype=float).tobytes(), np.asarray(t, dtype=float).tobytes())
                     for b, (R, t) in sorted(self.body_moves.items()))

    def _part_bodies(self):
        """Le corps des points et arêtes de la pièce : un numéro (pièce d'un seul corps), ou {bout d'arête montré
        (x, y, z) : corps} — les mêmes nombres que la scène du sélecteur (`shown_model`)."""
        import numpy as np
        m = self.model
        ids = np.unique(m.body_ids()) if m is not None and len(m.triangles) else np.zeros(1, dtype=np.int64)
        if len(ids) <= 1:
            return int(ids[0]) if len(ids) else 0
        shown, _keep = self.shown_model()
        sb = np.asarray(m.segment_bodies())
        if self.hidden_bodies and len(sb):
            sb = sb[~np.isin(sb, list(self.hidden_bodies))]
        segs = np.asarray(shown.segments, dtype=np.float64).reshape(-1, 2, 3)
        if len(sb) != len(segs):
            return {}
        out: dict = {}
        for k in (0, 1):
            out.update(zip(map(tuple, segs[:, k].tolist()), sb.tolist()))
        return out

    def _localize(self, items, sc) -> list:
        """Points et arêtes de la pièce choisis : leur corps et leurs points dans le repère du corps, d'où vient leur
        clé — un corps déplacé (animation) ne les perd pas, `_follow_moves` les fait suivre."""
        import numpy as np
        from ..core import pick3d as PK
        bodies, chains = None, None
        for it in items:
            el = getattr(it, 'element', None)
            ref = el.ref if el is not None and isinstance(el.ref, tuple) else ()
            if it.kind not in ('point', 'arete') or len(ref) < 2 or ref[0] != 'arete':
                continue                                 # le dessin : ne bouge pas avec les corps
            if bodies is None:
                if self._sel_bodies is None or self._sel_bodies[0] is not sc:
                    self._sel_bodies = (sc, self._part_bodies())
                bodies = self._sel_bodies[1]
            if isinstance(bodies, int):
                b = bodies
            else:
                p0 = el.pts[0] if it.kind == 'arete' else None
                if p0 is None:                           # un point : le corps de son arête
                    if chains is None:
                        chains = {e.ref[1]: e for e in sc.curve_els
                                  if isinstance(e.ref, tuple) and e.ref[0] == 'arete'}
                    ch = chains.get(ref[1])
                    p0 = ch.pts[0] if ch is not None else None
                b = bodies.get(tuple(np.asarray(p0, dtype=np.float64).tolist())) if p0 is not None else None
            if b is None:
                continue
            mv = self.body_moves.get(int(b))
            it.body = int(b)
            if mv is None:
                it.local = np.asarray(it.pts, dtype=np.float64)
            else:
                R, t = np.asarray(mv[0], dtype=np.float64), np.asarray(mv[1], dtype=np.float64)
                it.local = (np.asarray(it.pts, dtype=np.float64) - t) @ R
                it.key = PK.rekey(it)
        return items

    def _follow_moves(self) -> None:
        """Corps déplacés depuis : les points et arêtes choisis de ces corps suivent (de leurs points `local`)."""
        import numpy as np
        sig = self._moves_sig()
        if sig == self._items_moves:
            return
        self._items_moves = sig
        groups: dict = {}
        for it in self.sel_items:
            if it.body is not None and it.local is not None:
                groups.setdefault(it.body, []).append(it)
        for b, its in groups.items():                    # d'un bloc par corps
            mv = self.body_moves.get(b)
            P = np.concatenate([it.local for it in its])
            if mv is not None:
                P = P @ np.asarray(mv[0], dtype=np.float64).T + np.asarray(mv[1], dtype=np.float64)
            for it, q in zip(its, np.split(P, np.cumsum([len(it.local) for it in its])[:-1])):
                it.pts, it.element = q, None             # la mesure le refait de ses points

    def pick_filtered(self, pos, worker: bool = False):
        """L'élément sous la souris selon les cases du menu F3 (`core.pick3d.Item`), ou None ; `worker` : voir
        `selector_scene`."""
        import numpy as np
        from ..core import pick3d as PK
        ray = self.ray_at(pos)
        if ray is None or not self.pick_filters or self.model is None:
            return None
        side = self.ray_at(QPointF(pos.x() + 1.0, pos.y()))     # le rayon du pixel voisin : la taille d'un pixel
        scale = (0.0, 1e-3) if side is None else (float(np.linalg.norm(side[0] - ray[0])),
                                                  float(np.linalg.norm(side[1] - ray[1])))
        sc, loops = self.selector_scene(worker=worker)
        it = self._stable2d(PK.pick_item(ray[0], ray[1], sc, self.pick_filters, scale=scale,
                                         through=self.display == 'filaire', closed2d=loops))
        return self._localize([it], sc)[0] if it is not None else None

    def select_filtered(self, pos, toggle: bool = False):
        """Clic du sélecteur : l'élément sous la souris selon les cases du menu F3 (`pick_filters`) remplace la
        sélection ; `toggle` (Ctrl ou Maj) : ajouté, ou retiré s'il y est. Un clic dans le vide sans `toggle` efface
        tout. Rend l'élément (`core.pick3d.Item`) ou None."""
        from ..core import pick3d as PK
        from .progress import Cancelled
        try:
            item = self.pick_filtered(pos, worker=True)
        except Cancelled:                                # scène annulée : la sélection reste telle quelle
            return None
        cur = self.selector_items()
        if item is None:
            if not toggle and cur:
                self.clear_selection()
            return None
        self._apply_items(PK.apply(cur, [item], 'toggle' if toggle else 'set'))
        return item

    @property
    def band_touch(self) -> bool:
        """Le rectangle prend-il les objets touchés (sinon : entièrement inclus) ? Un seul mode, 2D et 3D (22/12)."""
        return bool(self.band_host.band_touch) if self.band_host is not None else self._band_touch

    def toggle_band_mode(self) -> bool:
        """Objets touchés ↔ entièrement inclus (touche E pendant le rectangle) ; gardé, en 2D aussi. Rend le mode."""
        if self.band_host is not None:
            self.band_host.toggle_band_mode()
        else:
            self._band_touch = not self._band_touch
        self.update()
        return self.band_touch

    def event(self, ev) -> bool:
        from PySide6.QtCore import QEvent
        if ev.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease) \
                and ev.key() == Qt.Key.Key_E and self._rect_key(ev):
            return True
        if ev.type() == QEvent.Type.ShortcutOverride and (self._own_key(ev) or self._own_escape(ev)):
            ev.accept()
            return True
        return super().event(ev)

    def _own_escape(self, ev) -> bool:
        """Échap avec un geste, une mesure ou un choix en cours : pour `keyPressEvent`, pas pour la commande « Sélection »
        (même touche), qui la prenait depuis Qt 6.11."""
        return ev.key() == Qt.Key.Key_Escape and (
            self._rect is not None or self._grab is not None and self._press is not None or self.measure3d is not None
            or bool(self.sel_faces or self.sel_loops or self.sel_items or self.picks))

    @staticmethod
    def _own_key(ev) -> bool:
        """Les touches seules de la vue 3D (vues, tout voir, perspective) passent avant les raccourcis de la fenêtre :
        O et 0 y lançaient « Point de départ » et « Points doubles » sur le dessin 2D caché, et Origine le cadrait."""
        mods, k = ev.modifiers(), Qt.Key
        return mods in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier) and ev.key() in (
            k.Key_0, k.Key_1, k.Key_3, k.Key_5, k.Key_7, k.Key_F, k.Key_O, k.Key_Home, k.Key_F6)

    def _rect_key(self, ev) -> bool:
        """E pendant le rectangle : prise avant les raccourcis (ShortcutOverride), comme au plan de travail
        (`Canvas._band_key`) ; ses répétitions après lui ne lancent rien."""
        t = ev.type()
        if t == ev.Type.KeyRelease:
            if not ev.isAutoRepeat():
                self._rect_key_held = False
            return False
        if self._rect is None and not (self._rect_key_held and ev.isAutoRepeat()):
            return False
        ev.accept()
        if t == ev.Type.KeyPress and not ev.isAutoRepeat():
            self._rect_key_held = self._rect_toggled = True
            self.toggle_band_mode()
        return True

    def select_rect(self, rect, add: bool = False) -> list:
        """Rectangle du sélecteur (x0, y0, x1, y1 à l'écran) : ce qui y est entièrement ou ce qu'il touche
        (`band_touch`), selon les cases, et vu (filaire : tout) remplace la sélection ; `add` (Ctrl ou Maj) : ajouté.
        Rend les éléments du rectangle."""
        from ..core import pick3d as PK
        from .progress import Cancelled
        try:
            sc, loops = self.selector_scene(worker=True)
        except Cancelled:                                # scène annulée : la sélection reste telle quelle
            return []
        items = [self._stable2d(it) for it in PK.rect_items(sc, self.pick_filters, list(self.camera().data()),
                                                             self.width(), self.height(), rect,
                                                             through=self.display == 'filaire', closed2d=loops,
                                                             touch=self.band_touch)]
        self._localize(items, sc)
        if items or not add:
            self._apply_items(PK.apply(self.selector_items(), items, 'add' if add else 'set'))
        return items

    def selection_elements(self) -> list:
        """Les éléments choisis, à mesurer (`core.measure3d.Element`), dans l'ordre du choix."""
        from .measure3d_mode import face_element
        out = []
        for it in self.selector_items():
            el = it.measurable()
            if el is None and it.kind == 'surface' and self.model is not None:
                el = face_element(self, it.face)          # placée comme montrée, la nature du STEP gardée
            if el is not None and not el.is_empty():
                out.append(el)
        return out

    def feed_measure(self, mode) -> bool:
        """La mesure 3D qui commence reprend la sélection : un élément choisi en est le premier, deux donnent la
        mesure tout de suite. Rend vrai si elle l'a reprise."""
        import numpy as np
        from ..core import measure3d as M
        els = self.selection_elements()
        if mode is None or not 1 <= len(els) <= 2:
            return False

        def hit(el):
            p = el.pts[0] if len(el.pts) else np.nanmean(el.tris.reshape(-1, 3), axis=0)
            return M.Hit(el, np.array(p, dtype=np.float64), 0.0, 0.0)
        mode.first, mode.second = hit(els[0]), (hit(els[1]) if len(els) == 2 else None)
        mode.result = M.distance(els[0], els[1]) if len(els) == 2 else None
        mode.show_state()
        self.update()
        return True

    def _selector_lines(self) -> list:
        """Les polylignes des arêtes et contours 2D choisis au sélecteur (corps déplacés : suivis)."""
        self._follow_moves()
        return [it.pts for it in self.sel_items if it.kind in ('arete', 'contour2d') and len(it.pts) > 1]

    def _selector_gl_lines(self) -> list:
        """Ces polylignes quand elles sont trop nombreuses pour un tracé épais par image (`MAX_THICK_SEGS`) : la
        vue les trace alors en OpenGL ; sinon [] (`paint_selector` les trace)."""
        lines = self._selector_lines()
        return lines if sum(len(q) - 1 for q in lines) > MAX_THICK_SEGS else []

    def _selector_offered(self) -> bool:
        """Les contours fermés du dessin sont offerts : sélecteur, case « Contours fermés 2D », pas de mesure."""
        return self.select_mode == 'filtre' and 'contours2d' in self.pick_filters and self.measure3d is None \
            and self.model is not None

    def _offered_lines(self) -> list:
        """Les contours offerts, tracés par la vue en OpenGL (de la scène du sélecteur déjà faite : jamais faite
        ici), ou []."""
        return list(self._sel_scene[4]) if self._sel_scene is not None and self._selector_offered() else []

    def _selector_shown(self) -> bool:
        return bool(self.sel_items) or self._rect is not None or (
            self.select_mode == 'filtre' and 'contours2d' in self.pick_filters and self.model is not None)

    def paint_selector(self, p: QPainter) -> None:
        """Par-dessus la vue : les contours fermés du dessin offerts (case « Contours fermés 2D »), les points,
        arêtes et contours 2D choisis (surbrillance claire sur un liseré blanc ; les faces et les contours fermés 3D
        choisis sont tracés par la vue elle-même), le rectangle du glissé. D'un bloc par nature : une projection
        numpy, un `drawLines` des segments, un `drawPoints` des points (`measure3d_mode.polygon`)."""
        import numpy as np
        from PySide6.QtGui import QPen
        from ..core import pick3d as PK
        from .measure3d_mode import polygon
        W, H = self.width(), self.height()
        if W <= 0 or H <= 0:
            return
        mvp = list(self.camera().data())
        self._follow_moves()                             # corps déplacés (animation) : les éléments choisis suivent
        if self.hidden_bodies and any(it.body in self.hidden_bodies for it in self.sel_items):
            self.sel_items = [it for it in self.sel_items if it.body not in self.hidden_bodies]   # corps masqué
            self._dirty = True
            self.selectionChanged.emit()
        if self._selector_offered() or any(it.kind == 'contour2d' or (it.kind in ('point', 'arete') and it.body is None)
                                           for it in self.sel_items):
            self.selector_scene(lazy=True)               # dessin changé : contours offerts, sélection suivie
        items = self.selector_items()

        def pen(color, width):
            return QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        hi, halo = QColor(*(int(c * 255) for c in PICKED_FACE)), QColor(255, 255, 255, 220)
        lines = self._selector_lines()
        if lines and not self._selector_gl_lines():      # arêtes et contours 2D choisis (beaucoup : en OpenGL)
            xy = PK.segments(mvp, W, H, PK.pack(lines))
            if len(xy):
                segs = polygon(xy)
                for color, width in ((halo, 6.5), (hi, 3.5)):
                    p.setPen(pen(color, width))
                    p.drawLines(segs)
        P = [it.pts[:1] for it in items if it.kind == 'point' and len(it.pts)]
        if P:                                            # points choisis : un disque sur un liseré blanc
            xy, ok = PK.project(mvp, W, H, np.concatenate(P))
            if ok.any():
                dots = polygon(xy[ok])
                if len(P) <= MAX_ROUND_DOTS:
                    for color, width in ((halo, 15.0), (hi, 10.0)):
                        p.setPen(pen(color, width))
                        p.drawPoints(dots)
                else:                                    # beaucoup : des carrés, sans lissage
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                    p.setPen(QPen(hi, 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
                    p.drawPoints(dots)
                    p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._rect is not None:
            from PySide6.QtCore import QRectF
            x0, y0, x1, y1 = self._rect
            r = QRectF(QPointF(min(x0, x1), min(y0, y1)), QPointF(max(x0, x1), max(y0, y1)))
            from .canvas import CROSSING_COLOR
            touch = self.band_touch                      # objets touchés : vert, tirets longs, comme en 2D
            band = QColor(CROSSING_COLOR) if touch else hi
            fill = QColor(band)
            fill.setAlpha(40)
            p.setBrush(fill)
            p.setPen(QPen(band, 1.2, Qt.PenStyle.DashDotLine if touch else Qt.PenStyle.DashLine))
            p.drawRect(r)
            if r.width() >= 3 or r.height() >= 3 or self._rect_toggled:    # un simple clic ne montre rien
                from .band_note import paint_note
                paint_note(p, self, QPointF(x1, y1), band, touch)
        p.restore()

    def selected_triangles(self):
        """Indices des triangles des faces choisies."""
        import numpy as np
        from ..core import faces3d
        if self.model is None or not self.sel_faces:
            return np.zeros(0, dtype=np.int64)
        return faces3d.face_triangles(self.model.face_ids(), self.sel_faces)

    def selection_text(self) -> str:
        """Résumé de la sélection (nombre, aire, hauteurs), ou ''."""
        from ..core import faces3d
        if any(it.kind in ('point', 'arete', 'contour2d') for it in self.sel_items):   # sélecteur : par nature
            from ..core.pick3d import counts
            c = counts(self.selector_items())
            names = (('point', tr('point(s)')), ('arete', tr('arête(s)')), ('surface', tr('surface(s)')),
                     ('contour2d', tr('contour(s) fermé(s) 2D')), ('contour3d', tr('contour(s) fermé(s) 3D')))
            return tr('Sélection : {0}').format(', '.join(f'{c[k]} {n}' for k, n in names if c.get(k)))
        f = lambda v: f'{v:.2f}'.rstrip('0').rstrip('.').replace('.', ',')       # noqa: E731
        if self.sel_faces and self.model is not None:
            d = faces3d.describe(self.model.triangles[self.selected_triangles()])
            kind = tr(', horizontale') if d['plat'] else (tr(', verticale') if d['vertical'] else '')
            text = tr('{0} face(s) choisie(s) : {1} mm², Z {2} à {3}{4}').format(
                len(self.sel_faces), f(d['aire']), f(d['z_min']), f(d['z_max']),
                kind if len(self.sel_faces) == 1 else '')
            if len(self.sel_faces) <= 2:                 # ce qu'est la face, ou la mesure entre les deux
                from .step_select import short_text
                try:
                    more = short_text(self.model, self.sel_faces)
                except (ValueError, IndexError, KeyError, TypeError):
                    more = ''
                if more:
                    text += ' — ' + more
            return text
        if self.sel_loops:
            import numpy as np
            z = np.concatenate([np.asarray(L)[:, 2] for L in self.sel_loops])
            return tr('{0} contour(s) fermé(s) choisi(s), Z {1} à {2}').format(
                len(self.sel_loops), f(float(z.min())), f(float(z.max())))
        return ''

    def _points(self):
        """Sommets des trajectoires montrées (repère affiché : profondeurs exagérées)."""
        if (self._dirty or self._pick_pts is None) and (self.relief is not None or self.model is not None):
            if self._dirty or self._path_arr is None:     # pas encore tracées : leurs sommets calculés ici
                exag, dz = (1.0, self.model_dz) if self.model is not None else (self.exag, 0.0)
                self._path_batch(self.drawn_paths(), exag=exag, dz=dz)
            self._picks_shown()                          # parcours et rapides masqués : pas visés
        return self._pick_pts

    def _model_points(self, paths):
        """Points à viser sur un modèle 3D : sommets de ses arêtes, et ceux
        des trajectoires tracées dessus."""
        import numpy as np
        parts = []
        seg = getattr(self.model, 'segments', None)
        if seg is not None and len(seg):
            parts.append(np.asarray(seg, dtype=np.float32).reshape(-1, 3))
        if paths is not None and len(paths):
            parts.append(np.asarray(paths[:, :3], dtype=np.float32))
        return np.concatenate(parts) if parts else None

    def pick_at(self, pos, radius: float = 10.0):
        """Le sommet de trajectoire le plus proche du clic (à `radius` pixels
        près) devient un point choisi ; le troisième recommence. Rend le
        point (x, y, z vrais) ou None."""
        import numpy as np
        pts = self._points()
        if pts is None or not len(pts) or self.width() <= 0:
            return None
        m = np.array(self.camera().data(), dtype=np.float64).reshape(4, 4)
        h = np.c_[pts.astype(np.float64), np.ones(len(pts))] @ m
        ok = h[:, 3] > 1e-9
        if not ok.any():
            return None
        x = (h[:, 0] / np.where(ok, h[:, 3], 1) + 1) * 0.5 * self.width()
        y = (1 - h[:, 1] / np.where(ok, h[:, 3], 1)) * 0.5 * self.height()
        d = np.hypot(x - pos.x(), y - pos.y())
        d[~ok] = np.inf
        if self.clip is not None:
            d[pts[:, 2] > self.clip] = np.inf
        i = int(np.argmin(d))
        if not np.isfinite(d[i]) or d[i] > radius:
            return None
        px, py, pz = (float(v) for v in pts[i])
        if self.model is None and pz < 0 and self.exag > 0:
            pz /= self.exag                                # profondeur vraie
        elif self.model is not None:
            pz -= self.model_dz
        if len(self.picks) >= 2:
            self.picks = []
        self.picks.append((px, py, pz))
        self.update()
        return self.picks[-1]

    def pick_lines(self) -> list:
        """Textes des points choisis (et de leur distance)."""
        f = lambda v: f'{v:.3f}'.rstrip('0').rstrip('.').replace('.', ',')       # noqa: E731
        out = [tr('Point {0} : X {1}  Y {2}  Z {3}').format(i + 1, f(p[0]), f(p[1]), f(p[2]))
               for i, p in enumerate(self.picks)]
        if len(self.picks) == 2:
            a, b = self.picks
            d = math.dist(a, b)
            out.append(tr('Distance {0} mm (ΔX {1}, ΔY {2}, ΔZ {3})').format(
                f(d), f(b[0] - a[0]), f(b[1] - a[1]), f(b[2] - a[2])))
        return out

    def mouseDoubleClickEvent(self, ev) -> None:
        # la mesure : deux clics rapprochés, deux éléments, la vue reste ; la ligne de la légende : pliée, dépliée
        if self.measure3d is not None or self.legend_at(ev.position()):
            self.mousePressEvent(ev)
            return
        if self.select_mode == 'filtre' and self.model is not None and (
                self.face_at(ev.position()) is not None or self.pick_filtered(ev.position()) is not None):
            self.mousePressEvent(ev)                     # sélecteur : un 2e clic rapide (Ctrl, Maj), la vue reste
            return
        self.set_view('iso')

    def keyPressEvent(self, ev) -> None:
        k = ev.key()
        if k == Qt.Key.Key_Escape and self._rect is not None:   # le rectangle abandonné, la sélection gardée
            self._rect = self._grab = self._last = self._press = None
            self.update()
            return
        if k == Qt.Key.Key_Escape and self._grab is not None and self._press is not None \
                and self._grab[3] != 'classique' and self.measure3d is None:    # la mesure garde Échap
            self.yaw, self.pitch, self.pan = self._grab[0], self._grab[1], QVector3D(self._grab[2])
            self._grab = self._last = self._press = None   # le geste arrêté, la vue d'avant (VectorCraft)
            self.update()
            return
        if self.measure3d is not None and self.measure3d.key(ev):    # Échap : la mesure quittée
            return
        keypad = bool(ev.modifiers() & Qt.KeyboardModifier.KeypadModifier)
        views = {Qt.Key.Key_1: 'face', Qt.Key.Key_3: 'cote', Qt.Key.Key_7: 'dessus', Qt.Key.Key_0: 'iso'}
        if k in (Qt.Key.Key_F, Qt.Key.Key_Home):        # tout voir
            self.fit()
        elif k in views and (keypad or not ev.modifiers()):
            self.set_view(views[k])                      # pavé numérique : 1 face, 3 côté, 7 dessus, 0 perspective
        elif k == Qt.Key.Key_5:
            self.set_ortho(not self.ortho)
        elif self._solid_key(ev):                      # SolidCraft : F6, flèches 15°, Maj 90°, Ctrl déplace
            pass                                         # (Alt, Ctrl + Maj : la rotation d'avant, ci-dessous)
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.rotate(dyaw=15.0 if k == Qt.Key.Key_Left else -15.0)
        elif k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.rotate(dpitch=10.0 if k == Qt.Key.Key_Up else -10.0)
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_PageUp):
            self.zoom_at(1.25)
        elif k in (Qt.Key.Key_Minus, Qt.Key.Key_PageDown):
            self.zoom_at(1 / 1.25)
        elif k == Qt.Key.Key_Escape and (self.sel_faces or self.sel_loops or self.sel_items):   # sélection effacée
            self.clear_selection()
        elif k == Qt.Key.Key_Escape and self.picks:      # points choisis effacés
            self.picks = []
            self.update()
        elif k == Qt.Key.Key_O:                        # orthogonale / perspective
            self.set_ortho(not self.ortho)
        elif k == Qt.Key.Key_Space and not ev.modifiers() and self._player() is not None \
                and (self._player().isVisible() or len(self._player().moves)):   # caché : il est dans le ruban (20/12)
            # Espace seul : lecture / pause ; gardée appuyée, la
            if not ev.isAutoRepeat():                    # répétition ne fait pas alterner lecture et pause
                self._player().command('lecture')
        else:
            super().keyPressEvent(ev)

    def _solid_key(self, ev) -> bool:
        """Touches de la vue de SolidCraft (`core/keys3d.py`) : F6 tout voir, flèches 15°, Maj + flèches un quart de
        tour, Ctrl + flèches déplacer d'un dixième de la hauteur ; rend True si la touche est prise."""
        from ..core import keys3d
        names = {Qt.Key.Key_F6: 'F6', Qt.Key.Key_Left: 'left', Qt.Key.Key_Right: 'right', Qt.Key.Key_Up: 'up',
                 Qt.Key.Key_Down: 'down'}
        mods = ev.modifiers()
        act = keys3d.key_action(names.get(ev.key(), ''), bool(mods & Qt.KeyboardModifier.ShiftModifier),
                                bool(mods & Qt.KeyboardModifier.ControlModifier),
                                bool(mods & Qt.KeyboardModifier.AltModifier), self.height())
        if act is None:
            return False
        if act[0] == 'fit':
            self.fit()
        elif act[0] == 'rotate':
            self.rotate(dyaw=act[1], dpitch=act[2])
        else:
            self._pan_by(QPointF(act[1], act[2]))
            self.update()
        return True

    def wheelEvent(self, ev) -> None:
        steps = ev.angleDelta().y() / 120
        self.zoom_at(1.15 ** steps, ev.position())

    def zoom_at(self, factor: float, at=None) -> None:
        """Zoom de `factor` ; `at` (position à l'écran) : le point visé reste
        sous le curseur (approché dans le plan du centre de visée)."""
        old = self.zoom
        self.zoom = max(0.2, min(80.0, self.zoom * factor))
        if at is not None and self.width() > 0 and self.height() > 0 and abs(self.zoom - old) > 1e-12:
            x0, y0, z0, x1, y1, z1 = self.bounds()
            size = max(x1 - x0, y1 - y0, z1 - z0, 1e-3)
            dist = size * 1.5 / old
            h = dist * math.tan(math.radians(17.5))
            u = (at.x() / self.width() - 0.5) * 2 * h * self.width() / self.height()
            v = (0.5 - at.y() / self.height()) * 2 * h
            yaw, pitch = math.radians(self.yaw), math.radians(self.pitch)
            right = QVector3D(math.cos(yaw), math.sin(yaw), 0.0)
            fwd = QVector3D(-math.cos(pitch) * math.sin(yaw), math.cos(pitch) * math.cos(yaw), -math.sin(pitch))
            up = QVector3D.crossProduct(right, fwd)
            self.pan += (right * u + up * v) * (1.0 - old / self.zoom)
        self.update()

    def center_on(self, x: float, y: float, z: float) -> None:
        """La vue centrée sur le point (repère affiché : profondeur exagérée)."""
        x0, y0, z0, x1, y1, z1 = self.bounds()
        if self.model is None and z < 0:
            z *= self.exag
        elif self.model is not None:
            z += self.model_dz
        self.pan = QVector3D(x - (x0 + x1) / 2, y - (y0 + y1) / 2, z - (z0 + z1) / 2)
        self.update()

    def rotate(self, dyaw: float = 0.0, dpitch: float = 0.0) -> None:
        self.yaw = (self.yaw + dyaw) % 360
        self.pitch = max(-89.9, min(89.9, self.pitch + dpitch))
        self.update()


def _dist_to_polyline(p, L) -> float:
    """Distance du point p (3D) à la polyligne L (k, 3)."""
    import numpy as np
    L = np.asarray(L, dtype=np.float64)
    a, b = L[:-1], L[1:]
    ab = b - a
    den = np.einsum('ij,ij->i', ab, ab)
    t = np.clip(np.einsum('ij,ij->i', np.asarray(p) - a, ab) / np.where(den > 0, den, 1.0), 0.0, 1.0)
    q = a + ab * t[:, None]
    return float(np.linalg.norm(q - np.asarray(p), axis=1).min()) if len(q) else float('inf')


class MoveList:
    """Les mouvements de plusieurs parcours à la suite, comme la liste [(parcours, mouvement)…] qu'elle remplace —
    longueur, indice (négatif compris), tranche, parcours — sans la recopier : la lecture d'une ébauche 3D de millions
    de mouvements ne refait plus cette liste à chaque vue refaite (15/12 : 0,3 à 0,5 s par œil basculé). Les listes de
    mouvements sont celles du moment (un parcours recalculé en reçoit une autre : celle-ci reste)."""

    def __init__(self, toolpaths):
        import itertools
        self.paths = list(toolpaths)
        self.lists = [tp.moves for tp in self.paths]
        self.ends = list(itertools.accumulate(len(L) for L in self.lists))

    def __len__(self) -> int:
        return self.ends[-1] if self.ends else 0

    def __getitem__(self, k):
        import bisect
        n = len(self)
        if isinstance(k, slice):
            return [self[i] for i in range(*k.indices(n))]
        k = int(k)
        if k < 0:
            k += n
        if not 0 <= k < n:
            raise IndexError(k)
        j = bisect.bisect_right(self.ends, k)
        return self.paths[j], self.lists[j][k - (self.ends[j - 1] if j else 0)]

    def __iter__(self):
        for tp, L in zip(self.paths, self.lists):
            for m in L:
                yield tp, m


class Player(QWidget):
    """Lecture des parcours (comme la simulation de NeoDrive) : curseur sur
    les mouvements, lecture, pas à pas, vitesse ; l'outil est dessiné à sa
    place, la suite des parcours estompée et — en simulation — la matière
    enlevée jusque-là (étapes calculées à la suite, mises en cache)."""
    changed = Signal()                                   # parcours chargés, curseur, lecture ou pause (onglet du ruban)
    SPEEDS = (('×1', 1), ('×4', 4), ('×16', 16), ('×64', 64), ('×256', 256))

    def __init__(self, panel):
        super().__init__(panel)
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QSlider
        self.panel = panel
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 6, 3)
        self.buttons = {}
        from .icons import icon
        for key, text, tip, name in (('debut', '⏮', 'Début', 'v3d_first'),
                                     ('arriere', '◀', 'Mouvement précédent', 'v3d_prev'),
                                     ('lecture', '▶', 'Lecture / pause (Espace)', 'v3d_play'),
                                     ('avant', '▶|', 'Mouvement suivant', 'v3d_next'),
                                     ('fin', '⏭', 'Fin : tout l\'usinage', 'v3d_last')):
            b = QToolButton()                            # à icône (demande du 07/12), le signe pour texte
            b.setText(text)
            b.setProperty('vd_icon', name)
            b.setIcon(icon(name))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.setToolTip(tr(tip))
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, k=key: self.command(k))
            row.addWidget(b)
            self.buttons[key] = b
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.valueChanged.connect(self._moved)
        row.addWidget(self.slider, 1)
        self.speed = QComboBox()
        for label, v in self.SPEEDS:
            self.speed.addItem(label, v)
        self.speed.setCurrentIndex(2)
        self.speed.setToolTip(tr('Vitesse de lecture (mouvements par image)'))
        row.addWidget(self.speed)
        self.follow = QCheckBox(tr('Suivre l\'outil'))
        self.follow.setToolTip(tr('La vue reste centrée sur l\'outil pendant la lecture'))
        row.addWidget(self.follow)
        from .flow import ElideLabel
        self.label = ElideLabel('')
        self.label.setMinimumWidth(120)
        row.addWidget(self.label, 1)
        self._timed = None                              # (temps de chaque mouvement, durée machine ?) : `times`
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        self.cut = QTimer(self)                          # matière : recalculée quand le curseur s'arrête
        self.cut.setSingleShot(True)
        self.cut.setInterval(150)
        self.cut.timeout.connect(self._material)
        self.moves: list = []                           # [(parcours, mouvement)] à la suite
        self.toolpaths: list = []
        self.base = None                                # relief de départ (matière intacte) et grille
        self.full = None                                # relief complet (fin)
        self.stages: dict = {}                          # numéro → SimResult
        self.setVisible(False)

    def _playing(self, on: bool) -> None:
        """Le bouton Lecture : ▶ à l'arrêt, ⏸ pendant la lecture (son icône aussi)."""
        from .icons import icon
        b = self.buttons['lecture']
        b.setText('⏸' if on else '▶')
        b.setProperty('vd_icon', 'v3d_pause' if on else 'v3d_play')
        b.setIcon(icon(b.property('vd_icon')))
        self.changed.emit()

    def restyle(self) -> None:
        """Icônes à l'encre du thème."""
        from .icons import icon
        for b in self.buttons.values():
            b.setIcon(icon(b.property('vd_icon')))

    def load(self, toolpaths, relief=None) -> None:
        """Parcours à lire ; `relief` : relief de simulation complet (matière enlevée)."""
        self.timer.stop()
        self.toolpaths = [tp for tp in toolpaths if tp.moves]
        self.moves = MoveList(self.toolpaths)            # sans recopier les mouvements (15/12)
        self._timed = None                               # temps : au premier besoin (`times`), plus à chaque vue refaite
        self._timed_setup = getattr(self.panel.view, 'setup', None)
        self.full = relief if relief is not None and relief.source == 'simulation' else None
        self.base = None
        self.stages = {}
        if self.full is not None:
            from ..cam.simulate import SimResult, initial_heights
            s = self.full.sim
            st = getattr(s, 'stock', None)                # brut : la matière intacte part de son haut
            self.base = SimResult(initial_heights(st, s.x0, s.y0, s.res, s.H.shape), s.x0, s.y0, s.res, stock=st)
            self.stages[0] = self.base
        n = len(self.moves)
        self.slider.blockSignals(True)
        self.slider.setRange(0, n)
        self.slider.setValue(n)
        self.slider.blockSignals(False)
        self.setVisible(n > 0)
        self.panel.view.set_playhead(1e12)
        self.label.setText(tr('{0} mouvements — curseur ou lecture pour suivre l\'usinage').format(n) if n else '')
        self.changed.emit()

    @property
    def times(self) -> list:
        """Temps écoulé à la fin de chaque mouvement (s), calculé au premier besoin (curseur, lecture) et gardé
        jusqu'au prochain `load` : avant (15/12), à chaque vue 3D refaite (un œil, une prise…), 0,4 s pour une ébauche
        3D."""
        return self._timing()[0]

    @property
    def machine_timed(self) -> bool:
        """Les temps sont-ils calés sur la durée de la machine (programme relu) ?"""
        return self._timing()[1]

    def _timing(self) -> tuple:
        if self._timed is None:
            times, timed = [], False
            try:
                from ..cam import model as _M, timing
                times = timing.cumulative(self.toolpaths, getattr(self, '_timed_setup', None) or _M.CamSetup())
                mach = next((s for tp in self.toolpaths if (s := getattr(tp, 'machine_seconds', None))), None)
                timed = bool(mach and times and times[-1] > 0)
                if timed:                                # durée de la machine : l'estimation donne les proportions
                    k = mach / times[-1]
                    times = [t * k for t in times]
            except Exception:                            # temps impossible : la lecture reste
                times, timed = [], False
            self._timed = (times, timed)
        return self._timed

    def command(self, key: str) -> None:
        n = len(self.moves)
        k = self.slider.value()
        if key == 'lecture':
            if self.timer.isActive():
                self.timer.stop()
                self._playing(False)
            else:
                if k >= n:
                    self.slider.setValue(0)
                self.timer.start()
                self._playing(True)
            return
        self.timer.stop()
        self._playing(False)
        self.slider.setValue({'debut': 0, 'arriere': max(0, k - 1), 'avant': min(n, k + 1), 'fin': n}[key])

    def _tick(self) -> None:
        n = len(self.moves)
        k = self.slider.value() + int(self.speed.currentData() or 1)
        if k >= n:
            k = n
            self.timer.stop()
            self._playing(False)
        self.slider.setValue(k)
        import time
        if self.full is not None and time.monotonic() - getattr(self, '_last_cut', 0.0) > 0.5:
            self._last_cut = time.monotonic()               # pendant la lecture : la matière suit
            self.cut.stop()
            self._material()

    def tool_at(self, k: int):
        """(position, diamètre, nature, angle) de l'outil après k mouvements."""
        if not self.moves or k <= 0:
            return None
        tp, m = self.moves[min(k, len(self.moves)) - 1]
        setup = self.panel.win.cam_panel.setup() if hasattr(self.panel.win, 'cam_panel') else None
        t = setup.tool(tp.tool_id) if setup is not None else None
        if t is None:
            t = getattr(tp, 'tool_guess', None)            # programme lu : outil reconnu d'après son libellé
        dia = t.diameter if t is not None else 1.0
        return (m.x, m.y, m.z), dia, (t.kind if t is not None else 'fraise'), (t.angle if t is not None else 0.0)

    def _moved(self, k: int) -> None:
        n = len(self.moves)
        view = self.panel.view
        if k >= n:
            view.set_playhead(1e12)
        else:
            view.set_playhead(k - 0.5, self.tool_at(k))
        if 0 < k <= n:
            tp, m = self.moves[k - 1]
            kind = tr('rapide') if m.kind == 'rapid' else tr('avance')
            text = tr('Mouvement {0} / {1} — {2} — X {3:.3f}  Y {4:.3f}  Z {5:.3f} — {6}').format(
                k, n, kind, m.x, m.y, m.z, tp.name or '')
            if len(self.times) == n and n:
                from ..cam.timing import format_duration
                text += f' — {format_duration(self.times[k - 1])} / {format_duration(self.times[-1])}'
                if getattr(self, 'machine_timed', False):
                    text += ' ' + tr('(durée machine)')
            self.label.setText(text)
            if self.follow.isChecked():
                view.center_on(m.x, m.y, m.z)
        else:
            self.label.setText(tr('Début — {0} mouvements').format(n))
        self.changed.emit()
        if self.full is not None:
            self.cut.start()

    def stage(self, k: int):
        """Matière après k mouvements (depuis l'étape en cache la plus proche)."""
        from ..cam.simulate import simulate_range
        if k in self.stages:
            return self.stages[k]
        j = max(i for i in self.stages if i <= k)
        setup = self.panel.win.cam_panel.setup()
        s = simulate_range(self.toolpaths, setup, self.stages[j], j, k)
        if len(self.stages) > 40:                        # mémoire : on garde le départ et les plus récentes
            for old in sorted(self.stages)[1:-20]:
                self.stages.pop(old, None)
        self.stages[k] = s
        return s

    def _material(self) -> None:
        if self.full is None:
            return
        from ..cam.relief import Relief
        k = self.slider.value()
        r = self.full if k >= len(self.moves) else Relief(self.stage(k), self.full.plate, self.full.toolpaths,
                                                          'simulation', [])
        view = self.panel.view
        keep = (view.yaw, view.pitch, view.zoom, view.pan)
        view.relief = r
        view._dirty = True
        view.yaw, view.pitch, view.zoom, view.pan = keep
        view.update()


class InfoText(QLabel):
    """Le dernier message du panneau de la vue 3D : pas une rangée de plus, son texte va dans la légende et la barre
    d'état (`Panel3D.told`)."""

    def __init__(self, panel):
        super().__init__('', panel)
        self.setVisible(False)

    def setText(self, text: str) -> None:                # noqa: N802 (API Qt)
        super().setText(text)
        self.parentWidget().told(str(text))


#: donnée de la prise « toutes » (trajectoires recomposées) dans la liste des prises
ALL_SETUPS = '*'


class Panel3D(QWidget):
    """Plan de travail en mode 3D : la vue OpenGL, sur toute la place du dessin 2D. Ses réglages sont dans l'onglet de
    ruban « Vue 3D » (`ui.view3d_tab`, 20/12), ses listes « Éléments » et « Usinages » dans des panneaux de colonne.
    Sans l'onglet (ruban plié, onglet masqué, panneau hors de la fenêtre principale) : une barre compacte d'une rangée,
    le reste dans son menu « Réglages » (`self.bar`, les boutons et réglages qui gardent l'état de la vue)."""
    barChanged = Signal()                                # l'onglet du ruban se remet comme la vue
    lists = None                                         # l'onglet (`View3DTab`) dont les colonnes montrent les listes
    _anim_dlg = None                                     # la fenêtre ouverte par le bouton Animation

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        from .flow import FlowLayout
        from .view3d_tab import elements
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # une barre qui passe à la ligne : elle tient dans une fenêtre étroite (et ne l'élargit pas)
        self.bar = QWidget(self)
        bar = FlowLayout(self.bar)
        bar.setContentsMargins(6, 3, 6, 3)
        bar2 = bar
        bar.addWidget(QLabel(tr('Relief')))
        self.source = QComboBox()
        for key, label in (('auto', 'Automatique'), ('modele', 'Modèle 3D du fichier (STEP, STL, 3D XML)'),
                           ('volumes', 'Volumes du dessin'),
                           ('dessin', 'Dessin (profondeurs des outils)'), ('fao', 'Parcours FAO simulés'),
                           ('parcours', 'Trajectoires FAO calculées'),
                           ('simulation', 'Simulation des parcours FAO calculés')):
            self.source.addItem(tr(label), key)
        self.source.setToolTip(tr('Automatique : le modèle 3D si le dessin vient d\'un fichier 3D (STEP…), sinon '
                                  'ses volumes s\'il en a, sinon les parcours FAO s\'il y a des opérations actives, '
                                  'sinon le dessin (traits à la largeur de leur outil, profondeur de leur opération '
                                  'ou {0} mm)').format(0.3))
        self.source.currentIndexChanged.connect(lambda _i: self.refresh())
        bar.addWidget(self.source)
        # boutons à icônes groupés (demande du 07/12) : vues, affichage, éléments, actions
        self.icon_buttons: dict = {}                     # icône → bouton de la barre (restyle : libellés, thème)
        bar.addWidget(self._sep())
        for key, name, label, keys in (('dessus', 'v3d_top', tr('Dessus'), '7'), ('face', 'v3d_front', tr('Face'), '1'),
                                       ('cote', 'v3d_side', tr('Côté'), '3'),
                                       ('graveur', 'view_engraver', tr('Graveur'), 'Ctrl+4'),
                                       ('iso', 'view_iso', tr('Perspective'), '0')):
            b = self._ibtn(name, label, keys)
            b.clicked.connect(lambda _=False, k=key: self.view.set_view(k))
            bar.addWidget(b)
        b = self._ibtn('zoom_fit', tr('Tout voir'), 'F', tr('Cadrer toute la pièce'))
        b.clicked.connect(lambda _=False: self.view.fit())
        bar.addWidget(b)
        self.ortho = self._ibtn('v3d_ortho', tr('Orthogonale'), 'O, 5',
                                tr('Projection sans perspective : les cotes se lisent à l\'écran'), checkable=True)
        self.ortho.toggled.connect(lambda on: self.view.set_ortho(on))
        bar.addWidget(self.ortho)
        self.display = QComboBox()
        for key, label in DISPLAY.items():
            self.display.addItem(tr(label), key)
        self.display.setToolTip(tr('Affichage du modèle 3D ou de la matière'))
        self.display.setCurrentIndex(self.display.findData('filaire'))   # comme la vue : filaire par défaut
        self.display.currentIndexChanged.connect(lambda _i: self.view.set_display(self.display.currentData()))
        self.display.setParent(self)                     # le mode : trois boutons à icônes (07/12)
        self.display.setVisible(False)
        from PySide6.QtWidgets import QButtonGroup, QSlider
        bar.addWidget(self._sep())
        self.display_group = QButtonGroup(self)
        self.display_buttons: dict = {}
        for key, name, label in (('filaire', 'v3d_wire', tr('Filaire')), ('ombre', 'v3d_shaded', tr('Ombré')),
                                 ('aretes', 'v3d_edges', tr('Arêtes'))):
            b = self._ibtn(name, label, '', tr(DISPLAY[key]), checkable=True)
            b.setChecked(key == 'filaire')
            b.clicked.connect(lambda _=False, k=key: self._display_clicked(k))
            self.display_group.addButton(b)
            self.display_buttons[key] = b
            bar.addWidget(b)
        self.display.currentIndexChanged.connect(lambda _i: self._sync_display())
        self._alpha_last = 50                            # transparence rendue par son bouton
        self.xray = self._ibtn('v3d_xray', tr('Transparence'), '',
                               tr('Matière et modèle 3D translucides : les parcours (et le dessin) se voient au '
                                  'travers — 0 : opaque'), checkable=True)
        self.xray.toggled.connect(lambda on: self._xray(on))
        bar.addWidget(self.xray)
        self.alpha = QSlider(Qt.Orientation.Horizontal)
        self.alpha.setRange(0, 90)
        self.alpha.setValue(0)
        self.alpha.setFixedWidth(90)
        self.alpha.setToolTip(tr('Matière et modèle 3D translucides : les parcours (et le dessin) se voient au '
                                 'travers — 0 : opaque'))
        self.alpha.valueChanged.connect(lambda v: self.view.set_alpha(1.0 - v / 100.0))
        self.alpha.valueChanged.connect(lambda v: self._alpha_moved(v))
        bar.addWidget(self.alpha)
        self.select = QComboBox()
        for key, label in SELECT_MODES.items():
            self.select.addItem(tr(label), key)
        self.select.setToolTip(tr('Modèle 3D : un clic choisit une face ou un contour fermé (Ctrl ou Maj : '
                                  'plusieurs, un second clic retire) pour l\'usiner ou modifier un usinage ; '
                                  'Échap efface la sélection'))
        self.select.currentIndexChanged.connect(lambda _i: self._select_mode())
        self.select.activated.connect(lambda _i: self.measure_distance(False, restore=False))
        for w in (self.select,):                        # mode de clic : ruban FAO 3D (« Clic dans la vue »)
            w.setParent(self)
            w.setVisible(False)
        from PySide6.QtWidgets import QMenu
        self.use = QToolButton()
        self.use.setText(tr('Usinage 3D'))
        self.use.setToolTip(tr('Ébaucher ou balayer toute la pièce ou les faces et contours choisis, les mettre '
                               'dans le dessin, remplacer la zone d\'un usinage 3D'))
        self.use.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.use_menu = QMenu(self.use)
        self.use_menu.aboutToShow.connect(self._fill_use_menu)
        self.use.setMenu(self.use_menu)
        self.use.setParent(self)                         # ses commandes : ruban FAO 3D
        self.use.setVisible(False)
        self.color_btn = QToolButton()
        self.color_btn.setText(tr('Couleurs'))
        self.color_btn.setToolTip(tr('Couleur de la pièce et de ses arêtes (retenues) ; d\'origine : celles du '
                                     'fichier, arêtes claires sur fond sombre'))
        self.color_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        cm = QMenu(self.color_btn)
        cm.addAction(tr('Couleur de la pièce…'), lambda: self.choose_color('part'))
        cm.addAction(tr('Couleur des arêtes…'), lambda: self.choose_color('edge'))
        cm.addSeparator()
        cm.addAction(tr('Couleurs d\'origine'), self.reset_colors)
        self.color_btn.setMenu(cm)
        self.color_btn.setParent(self)
        self.color_btn.setVisible(False)
        self.bodies = QToolButton()
        self.bodies.setText(tr('Corps'))
        self.bodies.setToolTip(tr('Corps (solides) de la pièce : les montrer ou les masquer, une couleur par corps'))
        self.bodies.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.bodies_menu = QMenu(self.bodies)
        self.bodies_menu.aboutToShow.connect(self._fill_bodies_menu)
        self.bodies.setMenu(self.bodies_menu)
        self.bodies.setParent(self)
        self.bodies.setVisible(False)
        self.setup_view = QComboBox(self)                # prise montrée : choisie par les onglets (pas montrée)
        self.setup_view.setVisible(False)
        self.setup_view.currentIndexChanged.connect(lambda _i: self._setup_view_changed())
        bar.addWidget(self._sep())
        self.elem_buttons: dict = {}                     # élément → son bouton cochable (ELEMENT_FLAGS)
        traj = bool(getattr(getattr(win, 'canvas', None), 'toolpaths_visible', True))
        for key, name, label, tip in elements():
            b = self._ibtn(name, label, '', tip, checkable=True)
            b.setChecked(traj if key == 'parcours' else key != 'rapides')
            b.toggled.connect(lambda on, k=key: self._element_toggled(k, on))
            bar.addWidget(b)
            self.elem_buttons[key] = b
        del self.icon_buttons['v3d_origin']              # à part des boutons d'avant (liste gardée) : voir `restyle`
        E = self.elem_buttons                            # leurs noms d'avant (cases à cocher)
        self.paths, self.rapids, self.plate, self.grid, self.overlay = (E['parcours'], E['rapides'], E['plaque'],
                                                                         E['grille'], E['cotes'])
        self.list_btn = self._ibtn('v3d_elements', tr('Éléments'), '',
                                   tr('La liste des éléments de la vue 3D, à gauche : une case par élément, parcours, '
                                      'corps et calque'), checkable=True)
        self.list_btn.toggled.connect(lambda on: self._toggle_list(on))
        bar.addWidget(self.list_btn)
        bar.addWidget(self._sep())
        b = self._ibtn('refresh', tr('Recalculer'))
        b.clicked.connect(lambda _=False: self.refresh())
        bar.addWidget(b)
        b = self._ibtn('anim_3d', tr('Animation'), '', tr('Les corps de la pièce 3D en mouvement ; liaisons, course, '
                                                          'sens et collisions dans sa fenêtre'))
        b.clicked.connect(lambda _=False: self.animate())
        bar.addWidget(b)
        b = self._ibtn('v3d_image', tr('Image…'), '', tr('Enregistrer la vue 3D en image (PNG, JPEG)'))
        b.clicked.connect(lambda _=False: self.export_image())
        bar.addWidget(b)
        self.measure_btn = self._ibtn('cam3d_measure', tr('Mesurer'), '',
                                      tr('Mesurer une distance (3D) : survoler puis cliquer deux éléments (point, '
                                         'ligne, courbe, face) ; Échap ou clic droit pour quitter'), checkable=True)
        del self.icon_buttons['cam3d_measure']           # à part des boutons d'avant (liste gardée) : voir `restyle`
        self.measure_btn.toggled.connect(lambda on: self.measure_distance(on))
        bar.addWidget(self.measure_btn)
        bar.addWidget(self._sep())
        bar2.addWidget(QLabel(tr('Relief ×')))
        self.exag = QDoubleSpinBox()
        self.exag.setRange(0.5, 50.0)
        self.exag.setDecimals(1)
        self.exag.setValue(1.0)
        self.exag.setToolTip(tr('Exagération des profondeurs (1 = vraie grandeur)'))
        self.exag.valueChanged.connect(lambda v: self.view.set_exag(v))
        bar2.addWidget(self.exag)
        self.fill = QCheckBox(tr('Contours fermés évidés'))
        self.fill.setToolTip(tr('Relief du dessin : creuser l\'intérieur des contours fermés (sinon seulement le trait)'))
        self.fill.toggled.connect(lambda _on: self.refresh())
        bar2.addWidget(self.fill)
        bar2.addWidget(QLabel(tr('Coupe')))
        self.clip = QSlider(Qt.Orientation.Horizontal)
        self.clip.setRange(0, 100)
        self.clip.setValue(100)
        self.clip.setFixedWidth(90)
        self.clip.setToolTip(tr('Plan de coupe horizontal : rien n\'est montré au-dessus (100 : pas de coupe) — '
                                'pour voir l\'intérieur d\'une pièce ou le fond d\'une poche'))
        self.clip.valueChanged.connect(lambda v: self.view.set_clip(v / 100.0))
        bar2.addWidget(self.clip)
        self.finesse = QComboBox()
        for key, (label, _cells, _side) in FINESSE.items():
            self.finesse.addItem(tr(label), key)
        self.finesse.setToolTip(tr('Finesse de la simulation et du relief : grille de 1, 4 ou 16 millions de '
                                   'points, surface affichée plus détaillée (gravures fines) — plus lent'))
        st = getattr(win, 'settings', None)
        cur = str(st.value(FINESSE_KEY, 'normale') or 'normale') if st is not None else 'normale'
        self.finesse.setCurrentIndex(max(0, self.finesse.findData(cur)))
        self.finesse.currentIndexChanged.connect(lambda _i: self._finesse_changed())
        bar2.addWidget(QLabel(tr('Finesse')))
        bar2.addWidget(self.finesse)
        self.colors = QComboBox()
        for key, label in (('parcours', 'Couleur par parcours'), ('profondeur', 'Couleur par profondeur'),
                           ('unie', 'Couleur unie')):
            self.colors.addItem(tr(label), key)
        self.colors.setToolTip(tr('Trajectoires : une couleur par parcours (légende en haut à gauche), un dégradé '
                                  'de la surface (clair) au fond (foncé), ou toutes en bleu'))
        self.colors.currentIndexChanged.connect(
            lambda _i: self._set_view_flag('path_colors', self.colors.currentData(), as_bool=False))
        bar2.addWidget(self.colors)
        self.info = InfoText(self)
        self.player = Player(self)
        self.compact = self._compact_bar()
        lay.addWidget(self.compact)
        from .measure3d_mode import MeasureBar
        self.measure_bar = MeasureBar(self)              # volet de « Mesurer une distance (3D) », masqué hors du mode
        lay.addWidget(self.measure_bar)
        self.parts = self._parts_bar()
        lay.addWidget(self.parts)
        self.view = View3D(self)
        if st is not None:                                 # couleurs choisies une fois pour toutes
            self.view.part_color = rgb_of(st.value(PART_COLOR_KEY, ''))
            self.view.edge_color = rgb_of(st.value(EDGE_COLOR_KEY, ''))
        self.view.path_tops = self._path_tops
        self.view.band_host = getattr(win, 'canvas', None)     # touche E : le même mode de rectangle qu'en 2D
        self.view.selectionChanged.connect(self._selection_changed)
        from ..core.pick3d import parse as _parse_filters
        self.view.pick_filters = _parse_filters(st.value(FILTER_KEY) if st is not None else None)   # retenues
        was = self.select.blockSignals(True)             # clic gauche : le sélecteur multiple d'office (12/12)
        self.select.setCurrentIndex(self.select.findData('filtre'))
        self.select.blockSignals(was)
        self.view.select_mode = 'filtre'
        from PySide6.QtWidgets import QSplitter
        from .elements3d import Elements3D
        from .ops3d_list import Ops3DList
        self.split = QSplitter(Qt.Orientation.Horizontal)  # la liste Éléments, la vue, la liste des usinages
        self.elements = Elements3D(self)
        self.split.addWidget(self.elements)
        self.split.addWidget(self.view)
        self.ops_list = Ops3DList(self)
        self.split.addWidget(self.ops_list)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setCollapsible(1, False)
        self.split.setSizes([190, 900, 300])
        lay.addWidget(self.split, 1)
        self.relief = None
        self.model = None
        self._model_key = None
        self.stale = True
        self._sync_actions()
        self._init_elements()

    # --- barre compacte : sans l'onglet « Vue 3D » du ruban (20/12) --------------------------
    def _compact_bar(self) -> QWidget:
        """Une rangée : les vues et l'affichage en menus, la lecture, et « Réglages » (tout le reste)."""
        from PySide6.QtWidgets import QMenu, QWidgetAction
        w = QWidget(self)
        row = QHBoxLayout(w)
        row.setContentsMargins(4, 2, 4, 2)
        row.setSpacing(4)
        self.compact_menus = {}

        def button(text, tip, fill):
            b = QToolButton(w)
            b.setText(text)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            m = QMenu(b)
            m.aboutToShow.connect(lambda: fill(m))
            b.setMenu(m)
            row.addWidget(b)
            return m
        self.compact_menus['vues'] = button(tr('Vues'), tr('Vues de la pièce, projection'), self._fill_views_menu)
        self.compact_menus['affichage'] = button(tr('Affichage'), tr('Style de la vue, éléments montrés'),
                                                 self._fill_display_menu)
        m = self.compact_menus['reglages'] = button(
            tr('Réglages'), tr('Relief, coupe, couleurs, listes, image, mesure : tous les réglages de la vue 3D'),
            lambda _m: self.bar.setFixedHeight(self.bar.layout().heightForWidth(self.bar.width())))
        a = QWidgetAction(m)
        self.bar.setFixedWidth(640)
        a.setDefaultWidget(self.bar)
        m.addAction(a)
        row.addWidget(self.player, 1)
        row.addStretch(0)
        return w

    def _fill_views_menu(self, m) -> None:
        self._fill_buttons(m, ('v3d_top', 'v3d_front', 'v3d_side', 'view_engraver', 'view_iso', 'zoom_fit', None,
                               'v3d_ortho'))

    def _fill_display_menu(self, m) -> None:
        self._fill_buttons(m, ('v3d_wire', 'v3d_shaded', 'v3d_edges', 'v3d_xray', None)
                           + tuple(self.elem_buttons.values()))

    def _fill_buttons(self, m, buttons) -> None:
        """Le menu `m` refait : une entrée par bouton (son nom dans `icon_buttons`, ou lui), None : un trait."""
        m.clear()
        for b in buttons:
            if b is None:
                m.addSeparator()
                continue
            b = self.icon_buttons[b] if isinstance(b, str) else b
            a = m.addAction(b.icon(), b.text())
            a.setCheckable(b.isCheckable())
            a.setChecked(b.isChecked())
            a.triggered.connect(lambda _=False, b=b: b.click())

    def set_hosted(self, on: bool) -> None:
        """L'onglet « Vue 3D » du ruban est là (`on`) : pas de barre dans la vue ; sinon la barre compacte."""
        if self.compact.isHidden() != bool(on):
            self.compact.setVisible(not on)

    # --- barre à icônes, éléments montrés ou masqués (demande du 07/12) -------------------
    def _ibtn(self, name: str, label: str, keys: str = '', tip: str = '', checkable: bool = False) -> QToolButton:
        """Un bouton à icône de la barre : l'icône `name` (icons.py), le libellé `label` (traduit) dessous si les
        libellés du ruban sont montrés (F10), la bulle : libellé, touche, explication."""
        from .icons import icon
        b = QToolButton()
        b.setText(label)
        b.setProperty('vd_icon', name)
        b.setIcon(icon(name))
        b.setAutoRaise(True)
        b.setCheckable(checkable)
        b.setToolTip(label + (f'  ({keys})' if keys else '') + (f'\n{tip}' if tip else ''))
        self.icon_buttons[name] = b
        return b

    def _sep(self) -> QWidget:
        """Un trait vertical entre deux groupes de boutons."""
        from PySide6.QtWidgets import QFrame
        f = QFrame()
        f.setFrameShape(QFrame.Shape.VLine)
        f.setFrameShadow(QFrame.Shadow.Sunken)
        return f

    def restyle(self) -> None:
        """Libellés sous les icônes selon F10 › « Libellés sous les icônes du ruban », taille selon « Taille des
        icônes » du ruban, icônes à l'encre du thème."""
        from PySide6.QtCore import QSize
        from .icons import icon
        from .ribbon import ICON_SIZES
        st = getattr(self.win, 'settings', None)
        labels, px = True, ICON_PX
        if st is not None:
            from .options import value
            labels = bool(value(st, 'vue/ruban_libelles'))
            big = ICON_SIZES.get(value(st, 'vue/ruban_icones'), ICON_SIZES['normales'])[0]
            px = round(ICON_PX * big / ICON_SIZES['normales'][0])
        for name, b in list(self.icon_buttons.items()) + [('cam3d_measure', self.measure_btn),
                                                         ('v3d_origin', self.elem_buttons['origine'])]:
            b.setIcon(icon(b.property('vd_icon') or name))
            b.setIconSize(QSize(px, px))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon if labels
                                 else Qt.ToolButtonStyle.ToolButtonIconOnly)
        for name, b in getattr(self, 'setup_buttons', {}).items():     # barre des prises : à côté de l'icône
            b.setIcon(icon(name))                                       # (une ligne basse, sous les onglets)
            b.setIconSize(QSize(px, px))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if labels
                                 else Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.player.restyle()
        self.elements.restyle()

    def element_labels(self) -> dict:
        """Élément → son libellé (celui de son bouton), dans l'ordre de la barre."""
        return {k: b.text() for k, b in self.elem_buttons.items()}

    def _init_elements(self) -> None:
        """La vue faite : ses éléments comme leurs boutons, la liste Éléments montrée ou non (retenu), les
        libellés."""
        for k, b in self.elem_buttons.items():
            self.view.set_shown(k, b.isChecked())
        self.view.orthoChanged.connect(lambda _on: self._sync_ortho())   # touches O, 5 : le bouton suit
        st = getattr(self.win, 'settings', None)
        on = st is not None and st.value(LIST_KEY, False) in (True, 'true', '1', 1)   # masquée d'office (20/12)
        self.list_btn.blockSignals(True)
        self.list_btn.setChecked(on)
        self.list_btn.blockSignals(False)
        self.elements.setVisible(on)
        self.restyle()
        self.elements.fill()
        self._sync_origin_action()                       # décochée avant que la vue existe : elle suit la vue

    def _sync_origin_action(self) -> None:
        """La commande « Origine (3D) » cochée comme la vue montre l'origine (sans rien déclencher)."""
        a = (getattr(self.win, 'A', None) or {}).get('v3d_origin')
        on = bool(getattr(getattr(self, 'view', None), 'show_origin', True))
        if a is not None and a.isChecked() != on:
            a.blockSignals(True)
            a.setChecked(on)
            a.blockSignals(False)

    def _toggle_list(self, on: bool) -> None:
        if self.lists is not None:                       # dans sa colonne
            self.lists.toggle_list('elements', on)
            return
        self.elements.setVisible(bool(on))
        st = getattr(self.win, 'settings', None)
        if st is not None:
            st.setValue(LIST_KEY, bool(on))
        if on:
            self.elements.fill()

    def _element_toggled(self, key: str, on: bool) -> None:
        """Un élément montré ou masqué (son bouton, sa case dans la liste) : tout de suite dans la vue, sans rien
        recalculer ni recharger ; « Trajectoires » est le calque Trajectoires du dessin (2D et 3D)."""
        view = getattr(self, 'view', None)
        if view is None:
            return
        view.set_shown(key, on)
        if key == 'origine':                             # la commande « Origine (3D) » suit
            self._sync_origin_action()
        if key == 'parcours':
            c = getattr(self.win, 'canvas', None)
            if c is not None and bool(getattr(c, 'toolpaths_visible', on)) != bool(on) and \
                    hasattr(self.win, 'set_toolpaths_visible'):
                self.win.set_toolpaths_visible(on)
        self._sync_elements()

    def set_element(self, key: str, on: bool) -> None:
        """Un élément montré ou masqué comme par son bouton."""
        b = self.elem_buttons.get(key)
        if b is None:
            return
        if b.isChecked() != bool(on):
            b.setChecked(bool(on))                       # _element_toggled
        elif self.view.shown(key) != bool(on):
            self._element_toggled(key, on)

    def elements_state(self) -> dict:
        """Ce que retient l'onglet du dessin (MainWindow._view_state) : les éléments masqués."""
        return {'hidden': [k for k in self.elem_buttons if k != 'parcours' and not self.view.shown(k)]}

    def apply_state(self, state) -> None:
        """L'état d'un onglet remis (MainWindow._apply_view_state, _load_tab) : ses éléments masqués (« Trajectoires »
        suit le calque du dessin ; None, un onglet neuf : ceux d'office, les rapides masqués), la barre comme la vue
        (mode d'affichage, projection)."""
        if not isinstance(state, dict):
            state = ELEMENTS_DEFAULT
        hidden = set(state.get('hidden') or ())
        for k in self.elem_buttons:
            if k != 'parcours':
                self.set_element(k, k not in hidden)
        i = self.display.findData(self.view.display)
        if i >= 0 and i != self.display.currentIndex():
            self.display.blockSignals(True)
            self.display.setCurrentIndex(i)
            self.display.blockSignals(False)
        self._sync_display()
        self._sync_ortho()
        self._sync_origin_action()
        self.barChanged.emit()

    def _sync_ortho(self) -> None:
        """Le bouton Orthogonale comme la vue (sans la toucher)."""
        if self.ortho.isChecked() != bool(self.view.ortho):
            self.ortho.blockSignals(True)
            self.ortho.setChecked(bool(self.view.ortho))
            self.ortho.blockSignals(False)
            self.barChanged.emit()

    def _display_clicked(self, key: str) -> None:
        i = self.display.findData(key)
        if i >= 0:
            self.display.setCurrentIndex(i)              # la vue (set_display), puis les boutons

    def _sync_display(self) -> None:
        b = self.display_buttons.get(self.display.currentData())
        if b is not None and not b.isChecked():
            b.setChecked(True)

    def _xray(self, on: bool) -> None:
        """Le bouton Transparence : la dernière transparence choisie, ou opaque."""
        self.alpha.setValue(self._alpha_last if on else 0)

    def _alpha_moved(self, v: int) -> None:
        if v:
            self._alpha_last = v
        if self.xray.isChecked() != (v > 0):
            self.xray.blockSignals(True)
            self.xray.setChecked(v > 0)
            self.xray.blockSignals(False)

    def path_rows(self) -> list:
        """[(rang, nom, montré)] des parcours de la liste Éléments : ceux du panneau FAO (la case est leur œil),
        sinon ceux que la vue trace (programme ouvert comme dessin : masqués dans la vue seule)."""
        cp = getattr(self.win, 'cam_panel', None)
        name = lambda i, tp: str(getattr(tp, 'name', '') or tr('Parcours {0}').format(i + 1))   # noqa: E731
        if cp is not None and cp.toolpaths:
            return [(i, name(i, tp), bool(getattr(tp, 'shown', True))) for i, tp in enumerate(cp.toolpaths)]
        return [(i, name(i, tp), i not in self.view.hidden_paths) for i, tp in enumerate(self.view.drawn_paths())]

    def set_paths_shown(self, states: dict) -> None:
        """{rang: montré} des parcours de la liste : leur œil (panneau FAO, calque Trajectoires, dessin), la vue 3D
        suivant une fois pour toutes ; sans parcours du panneau FAO : dans la vue seule."""
        cp = getattr(self.win, 'cam_panel', None)
        if cp is None or not cp.toolpaths:
            h = set(self.view.hidden_paths)
            for i, on in states.items():
                (h.discard if on else h.add)(int(i))
            self.view.set_hidden_paths(h)
            self._sync_elements()
            return
        self._eyes_batch, self._eyes_pending = True, False
        try:
            for i, on in states.items():
                cp.set_path_shown(int(i), bool(on))      # _path_checked → eye_changed
        finally:
            self._eyes_batch = False
        if self._eyes_pending and self.relief is not None:
            self.player.load(self.relief.toolpaths or [], self.relief)
        self._sync_elements()

    def eye_changed(self, tp) -> bool:
        """L'œil d'un parcours changé (panneau FAO, calque Trajectoires, liste Éléments) : la vue suit sans rien
        recalculer — en simulation, ses traits masqués ou montrés (la matière ne change pas : l'œil n'est pas
        marche/arrêt) ; en trajectoires, leur tampon seul refait. Faux : à recalculer comme avant (pièce 3D, autre
        source, vue à refaire, parcours hors de la plaque montrée, plus aucun parcours montré)."""
        done = self._eye_dynamic(tp)
        self._sync_elements()
        return done

    def _eye_dynamic(self, tp) -> bool:
        r, cp = self.relief, getattr(self.win, 'cam_panel', None)
        if self.stale or r is None or self.view.relief is not r or self.view.model is not None or cp is None \
                or not cp.toolpaths or getattr(self.win, '_agent_away', 0):   # l'assistant dans son onglet
            return False
        if r.source == 'simulation':
            if getattr(self, '_sim_only_at', ''):          # une opération simulée seule : celle de tous à refaire
                return False
            self._apply_eyes()
            return True
        if r.source != 'parcours':
            return False
        shown = [t for t in self._shown_paths(cp) if t.moves]   # comme RL.build : sans mouvement, pas tracé
        if not shown or any(not self._inside(t, r) for t in shown if not any(t is u for u in r.toolpaths)):
            return False
        r.toolpaths = shown
        r.sim.deepest = min(0.0, min(m.z for t in shown for m in t.moves))   # comme relief.from_paths
        self.view.refresh_paths()
        if getattr(self, '_eyes_batch', False):
            self._eyes_pending = True                    # la lecture rechargée une fois, à la fin
        else:
            self.player.load(shown, r)
        return True

    @staticmethod
    def _inside(tp, r) -> bool:
        """Le parcours tient-il dans la surface du relief montré (sinon la vue est à refaire) ?"""
        x0, y0, x1, y1 = r.area
        tol = max(float(r.sim.res), 0.01) * 2
        return all(x0 - tol <= m.x <= x1 + tol and y0 - tol <= m.y <= y1 + tol for m in tp.moves)

    def _apply_eyes(self) -> None:
        """Simulation : les traits des parcours à l'œil fermé masqués (la matière enlevée reste)."""
        r, cp = self.relief, getattr(self.win, 'cam_panel', None)
        if r is not None and self.view.relief is r and r.source == 'simulation' and cp is not None and cp.toolpaths:
            self.view.set_hidden_paths({i for i, t in enumerate(r.toolpaths) if not getattr(t, 'shown', True)})

    def layers_changed(self) -> None:
        """La visibilité d'un calque du dessin changée (panneau Calques, onglets, liste Éléments) : la liste suit ; un
        relief tiré du dessin, ou ses volumes, sont à refaire (une carte de hauteurs, pas un objet par calque) — tout
        de suite si la vue 3D est montrée ; la pièce 3D d'un fichier et les trajectoires n'en dépendent pas."""
        self._sync_elements()
        r = self.relief
        drawn = (r is not None and r.source == 'dessin' and self.view.relief is r) or \
            (getattr(self, 'volumes_shown', False) and self.view.model is not None)
        if drawn:
            self.stale = True
            t = getattr(self.win, '_refresh3d', None)
            mode = getattr(self.win, 'view_mode', None)
            if t is not None and callable(mode) and mode() == '3d':
                t.start()

    def _sync_elements(self) -> None:
        el = getattr(self, 'elements', None)
        if el is not None:
            el.sync()

    def _sync_actions(self) -> None:
        """Boutons cochables du ruban FAO 3D comme la vue : mode de clic,
        couleur par corps."""
        A = getattr(self.win, 'A', None) or {}
        mode = None if self.view.measure3d is not None else (self.select.currentData() or 'off')
        for key, on in (('cam3d_pick_faces', mode == 'faces'), ('cam3d_pick_contours', mode == 'contours'),
                        ('cam3d_pick_off', mode == 'off'),
                        ('cam3d_body_colors', bool(getattr(self.view, 'body_colors', False)))):
            a = A.get(key)
            if a is not None and a.isChecked() != on:
                a.blockSignals(True)
                a.setChecked(on)
                a.blockSignals(False)
                if on and a.actionGroup() is not None:  # signaux bloqués : le groupe ne l'a pas vu cocher
                    a.actionGroup().addAction(a)

    def set_pick(self, mode: str) -> None:
        """Clic dans la vue : 'faces', 'contours' ou 'off' (points et cotes)."""
        self.measure_distance(False, restore=False)      # un autre mode de clic : la mesure est quittée
        i = self.select.findData(mode)
        if i >= 0:
            self.select.setCurrentIndex(i)
        self._sync_actions()

    def clear_pick(self) -> None:
        self.view.clear_selection()

    def filter_menu(self, exec_menu: bool = True):
        """F3 dans la vue 3D : le menu du sélecteur — « Clic gauche : sélecteur multiple », puis ses cases
        combinables (points, arêtes, surfaces, contours fermés 2D et 3D), retenues d'une fois sur l'autre ; cocher une
        case met le clic gauche sur le sélecteur. Les cases sont dans le menu : il reste ouvert pendant qu'on coche.
        Montré sans bloquer (`popup`) ; `exec_menu=False` : construit seulement (essais). Rend le menu."""
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu, QWidgetAction
        from ..core import pick3d as PK
        v = self.view
        m = QMenu(self)
        on = m.addAction(tr('Clic gauche : sélecteur multiple'))
        on.setCheckable(True)
        on.setChecked(v.select_mode == 'filtre' and v.measure3d is None)
        on.setToolTip(tr('Clic : choisir ; Ctrl ou Maj : ajouter ou retirer ; glisser depuis le vide : rectangle '
                         '(E, bouton tenu : objets touchés ou entièrement inclus) ; Échap : tout désélectionner'))
        on.toggled.connect(lambda c: self.set_pick('filtre' if c else 'off'))
        m.addSeparator()
        self.filter_boxes = {}
        for key in PK.FILTERS:
            box = QCheckBox(tr(PK.LABELS[key]))
            box.setChecked(key in v.pick_filters)
            box.setToolTip(tr(PK.TIPS[key]))
            box.setContentsMargins(12, 3, 12, 3)
            box.toggled.connect(lambda c, k=key: self.set_pick_filter(k, c))
            wa = QWidgetAction(m)
            wa.setDefaultWidget(box)
            m.addAction(wa)
            self.filter_boxes[key] = box
        m.addSeparator()
        clear = m.addAction(tr('Effacer la sélection'))
        clear.setEnabled(bool(v.sel_faces or v.sel_loops or v.sel_items))
        clear.triggered.connect(lambda _=False: v.clear_selection())
        if exec_menu:
            m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)   # fermé : détruit
            self._filter_menu = m                        # gardé le temps qu'il est montré
            at = QCursor.pos()
            if not v.rect().contains(v.mapFromGlobal(at)):  # souris hors de la vue : en haut à gauche de la vue
                at = v.mapToGlobal(QPointF(12.0, 12.0).toPoint())
            m.popup(at)
        return m

    def set_pick_filter(self, key: str, on: bool) -> None:
        """Une case du sélecteur cochée ou décochée (retenue) ; cochée, le clic gauche passe au sélecteur."""
        from ..core import pick3d as PK
        v = self.view
        f = set(v.pick_filters)
        (f.add if on else f.discard)(key)
        v.pick_filters = f
        st = getattr(self.win, 'settings', None)
        if st is not None:
            st.setValue(FILTER_KEY, PK.dump(f))
        if on and v.select_mode != 'filtre':
            self.set_pick('filtre')
        v._dirty = True                                  # contours 2D offerts ou non : tampons de la vue refaits
        v.update()
        names = ', '.join(tr(PK.LABELS[k]) for k in PK.FILTERS if k in f)
        self._say(tr('Sélecteur 3D : {0}').format(names or tr('aucune case cochée')))

    def event(self, ev) -> bool:
        """F3, le focus dans la vue 3D (ou ce panneau) : le menu du sélecteur (`filter_menu`). Touche propre à la
        vue 3D, prise avant les raccourcis de la fenêtre (ShortcutOverride) : l'action « Fenêtre des accrochages »
        n'est pas détournée et garde son sens au ruban et aux favoris."""
        from PySide6.QtCore import QEvent
        t = ev.type()
        if t in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and ev.key() == Qt.Key.Key_F3 \
                and ev.modifiers() == Qt.KeyboardModifier.NoModifier:
            ev.accept()
            if t == QEvent.Type.KeyPress:
                self.filter_menu()
            return True
        return super().event(ev)

    def measure_distance(self, on: bool = True, restore: bool = True):
        """Mode « Mesurer une distance (3D) » (demande du 12/12) : survol, deux clics sur un point, une ligne, une
        courbe ou une face de ce que la vue montre, la distance tracée et écrite ; `on` faux : quitté. Un mode de
        clic comme « Faces » et « Contours fermés », jamais deux à la fois : `restore` faux, le mode de clic mis de
        côté en entrant n'est pas rendu (un autre vient d'être choisi). Rend le mode
        (`ui.measure3d_mode.Measure3D`) ou None."""
        from .measure3d_mode import set_mode
        v = getattr(self, 'view', None)
        back = v.select_mode if on and v is not None and v.measure3d is None else None
        mode = set_mode(self, on, restore)
        if back == 'filtre' and mode is not None and mode.first is None:
            v.feed_measure(mode)                         # la sélection du sélecteur (un ou deux éléments) : mesurée
        return mode

    def set_body_colors(self, on: bool) -> None:
        self._set_view_flag('body_colors', on)
        self._sync_actions()

    def set_analysis(self, kind: str | None, direction: str = 'z+', angle: float = 1.0) -> list:
        """Analyse de surface de la pièce montrée (d'après SolidCraft) :
        'depouille' (faces par dépouille vers `direction`, angle minimal
        `angle`), 'acces' (faces atteintes le long de `direction`) ou None ;
        l'affichage filaire passe en ombré. Rend les parts de la surface par
        couleur ([] sans analyse ou sans pièce)."""
        v = self.view
        v.analysis = None if not kind else (kind, direction, float(angle)) if kind == 'depouille' else (kind, direction)
        v._analysis_cache = None
        if kind and v.display == 'filaire':
            self.display.setCurrentIndex(self.display.findData('aretes'))
        v._dirty = True
        v.update()
        if not kind or v.model is None:
            return []
        v.shown_model()
        return list(v._analysis_cache[1][3])

    def told(self, text: str) -> None:
        """Le texte d'`info` a changé (compte rendu d'un calcul, sélection, refus) : dans la légende de la vue et, la
        vue montrée, dans la barre d'état — un compte rendu de calcul n'y remplace pas un message affiché."""
        view = getattr(self, 'view', None)
        if view is None:
            return
        view.note = text
        view.update()
        sb, mode = getattr(self.win, 'statusBar', None), getattr(self.win, 'view_mode', None)
        if not text or not callable(sb) or not callable(mode) or mode() != '3d' or getattr(self.win, 'panel3d', None) \
                is not self:
            return
        if not (getattr(self, '_refreshing', False) and sb().currentMessage()):
            sb().showMessage(text, 8000)

    def _say(self, text: str) -> None:
        self.info.setText(text)
        self.win.statusBar().showMessage(text, 8000)

    def _has_part(self) -> bool:
        """Une pièce 3D à usiner est montrée ; sinon, le dire."""
        if self.view.model is None or self.machining_path() is None:
            self._say(tr('Pas de pièce 3D à usiner : ouvrir un STEP, un STL, un 3D XML, ou modéliser des volumes '
                         '(ruban 3D)'))
            return False
        return True

    def show_part(self) -> None:
        """La pièce 3D (fichier ou volumes du dessin) montrée au lieu des
        trajectoires, de la simulation ou du relief du dessin : les commandes
        du ruban FAO 3D la visent."""
        from ..core import solids as SO
        from ..io import model3d
        if (self.source.currentData() or 'auto') in ('auto', 'modele', 'volumes'):
            return
        doc = self.win.canvas.doc
        if model3d.source_of(doc) is not None or (SO.available() and SO.doc_solids(doc)):
            self.set_source('auto')

    def with_part(self, what: str, *args):
        """Commande du ruban qui vise la pièce : rien sans pièce (dit)."""
        return getattr(self, what)(*args) if self._has_part() else None

    def _has_selection(self) -> bool:
        if self.view.sel_faces or self.view.sel_loops:
            return True
        self._say(tr('Choisir d\'abord des faces ou des contours (ruban FAO 3D : « Faces », « Contours fermés »)'))
        return False

    def machine3d(self, kind: str, need_selection: bool = False, exec_dialog: bool = True):
        """Ruban FAO 3D : `kind` sur les faces et contours choisis, sinon sur
        toute la pièce (le corps, la pièce retournée de la prise montrée) ;
        `need_selection` : jamais toute la pièce."""
        if not self._has_part():
            return None
        has = bool(self.view.sel_faces or self.view.sel_loops)
        if need_selection and not self._has_selection():
            return None
        if not has and self.view.sel_items:              # sélecteur : points, arêtes, contours 2D seulement
            self._say(tr('Aucune surface choisie : toute la pièce'))
        return self.machine_selection(kind, exec_dialog=exec_dialog, whole=not has)

    def pocket_to_floor(self):
        """Ruban FAO 3D : poche jusqu'au fond plat choisi."""
        if not (self._has_part() and self._has_selection()):
            return None
        if not self.flat_selection():
            self._say(tr('Choisir un fond plat (faces à une seule hauteur)'))
            return None
        return self.contours_to_drawing(pocket=True)

    def selection_to_drawing(self):
        """Ruban FAO 3D : contours de la sélection dans le dessin."""
        if not (self._has_part() and self._has_selection()):
            return None
        return self.contours_to_drawing()

    def holes3d(self):
        """Ruban FAO 3D : trous de la pièce en perçages (prise du dessin)."""
        if not self._has_part():
            return None
        if self.current_setup() != ('', -1):             # « Toutes » : la pièce comme le dessin
            self._say(tr('Trous → perçages : dans la prise « Comme le dessin » de l\'ensemble'))
            return None
        return self.holes_to_drilling()

    def place_selected_body(self):
        """Ruban FAO 3D : le corps de l'onglet, sinon celui des faces choisies, posé à part."""
        part = self.current_part()
        return self.place_body(part if part >= 0 else None)

    def fill_zone_menu(self, m) -> None:
        """Menu « Zone d'un usinage » du ruban FAO 3D, sans sous-menus (rien
        ne reste d'une ouverture à l'autre)."""
        m.clear()
        cp = getattr(self.win, 'cam_panel', None)
        ops = cp.ops_3d() if cp is not None else []
        if not ops:
            m.addAction(tr('Aucun usinage 3D')).setEnabled(False)
            return
        has = bool(self.view.sel_faces or self.view.sel_loops)
        for o in ops:                                    # la sélection devient sa zone
            act = m.addAction(tr('Remplacer la zone de « {0} »').format(o.name or o.kind),
                              lambda _=False, oid=o.id: self.win._cam3d('replace_zone', oid))
            act.setEnabled(has)
        m.addSeparator()
        for o in ops:                                    # sa zone devient la sélection
            act = m.addAction(tr('Montrer la zone de « {0} »').format(o.name or o.kind),
                              lambda _=False, op=o: self.win._cam3d('show_zone', op))
            act.setEnabled(bool(o.faces3d or o.contours3d))

    def fill_bodies_list(self, m) -> None:
        """Menu « Corps » du ruban FAO 3D : chaque corps montré ou masqué."""
        self._fill_bodies_menu(m)

    def _select_mode(self) -> None:
        self.measure_distance(False, restore=False)      # un autre mode de clic : la mesure est quittée
        self._sync_actions()
        self.view.select_mode = self.select.currentData() or 'off'
        self.view._dirty = True                          # contours 2D offerts, arêtes choisies : tampons refaits
        if self.view.select_mode == 'filtre':            # le sélecteur : faces et contours déjà choisis repris
            self.view.sel_items = self.view.selector_items()
            self.view.update()
            return
        if self.view.sel_items:                          # hors du sélecteur : ses points, arêtes, contours 2D lâchés
            self.view.sel_items = []
            self.view.update()
        if self.view.select_mode == 'off':
            self.view.clear_selection()
        elif self.view.select_mode == 'faces' and self.view.sel_loops:
            self.view.set_selection(faces=self.view.sel_faces)
        elif self.view.select_mode == 'contours' and self.view.sel_faces:
            self.view.set_selection(loops=self.view.sel_loops)

    def _selection_changed(self) -> None:
        text = self.view.selection_text()
        self.info.setText(text or (tr('Modèle 3D : {0}').format(self.model.summary()) if self.model is not None
                                   else ''))

    # --- usinage de la sélection ----------------------------------------------------------
    def selection_loops(self) -> list:
        """Contours fermés de la sélection : ceux choisis, sinon ceux qui
        bordent les faces choisies (repère du modèle)."""
        from ..core import faces3d
        v = self.view
        if v.sel_loops:
            return [L.copy() for L in v.sel_loops]
        if v.sel_faces and v.model is not None:
            return faces3d.boundary_loops(v.model.triangles, v.selected_triangles())
        return []

    def selection_depth(self) -> float:
        """Profondeur sous le haut de la pièce du point le plus bas de la
        sélection (mm, ≥ 0)."""
        import numpy as np
        v = self.view
        if v.model is None:
            return 0.0
        top = float(v.bounds()[5])
        sel = v.selected_triangles() if v.sel_faces else []
        if len(sel):
            low = float(np.asarray(v.model.triangles)[sel][:, :, 2].min())
        elif v.sel_loops:
            low = min(float(np.asarray(L)[:, 2].min()) for L in v.sel_loops)
        else:
            return 0.0
        return max(0.0, top - low)

    def _fill_use_menu(self) -> None:
        m = self.use_menu
        m.clear()
        v = self.view
        cp = getattr(self.win, 'cam_panel', None)
        has = bool(v.sel_faces or v.sel_loops)
        a = m.addAction(tr('Ébauche 3D de la sélection (paliers en Z)…'), lambda: self.machine_selection('ebauche3d'))
        a.setEnabled(has and cp is not None)
        a = m.addAction(tr('Balayage 3D de la sélection (surface 3D)…'), lambda: self.machine_selection('surface3d'))
        a.setEnabled(has and cp is not None)
        a = m.addAction(tr('Niveaux constants de la sélection (parois)…'),
                        lambda: self.machine_selection('niveaux3d'))
        a.setEnabled(has and cp is not None)
        m.addSeparator()
        a = m.addAction(tr('Automatisme d\'usinage 3D…'), lambda: self.auto3d())
        a.setToolTip(tr('Ébauche, demi-finition, finition… d\'un coup, outils proposés d\'après la pièce, tout '
                        'modifiable et enregistrable — sur la sélection, sinon toute la pièce'))
        a.setEnabled(cp is not None)
        a = m.addAction(tr('Brut de la pièce 3D…'), lambda: cp.stock_dialog(model=self.model))
        a.setEnabled(cp is not None)
        a = m.addAction(tr('Espace de travail (étau, mandrin, brides)…'),
                        lambda: cp.workspace_dialog(model=self.model, setup=self.current_setup()))
        a.setEnabled(cp is not None)
        one = len(v.sel_faces) == 1 and self._model_source() is not None
        a = m.addAction(tr('Poser la pièce sur cette face (usiner le dessus)'), lambda: self.rest_on_selection())
        a.setToolTip(tr('La face plane choisie en bas, sur la table : le dessus vers l\'outil, pièce alignée sur les axes'))
        a.setEnabled(one)
        a = m.addAction(tr('Tourner cette face vers l\'outil'), lambda: self.rest_on_selection(up=True))
        a.setEnabled(one)
        a = m.addAction(tr('Positionner ce corps à part pour l\'usinage…'), lambda: self.place_body())
        a.setToolTip(tr('Pièce à plusieurs corps (moule…) : le corps choisi posé seul, sur la face voulue, tourné '
                        'et placé à part ; ses usinages se font dans cette pose, leurs trajectoires reviennent sur '
                        'l\'ensemble'))
        a.setEnabled(self.selected_body() is not None)
        m.addSeparator()
        a = m.addAction(tr('Ébauche 3D de toute la pièce…'), lambda: self.machine_selection('ebauche3d', whole=True))
        a.setEnabled(cp is not None)
        a = m.addAction(tr('Balayage 3D de toute la pièce…'), lambda: self.machine_selection('surface3d', whole=True))
        a.setEnabled(cp is not None)
        m.addSeparator()
        a = m.addAction(tr('Contours dans le dessin'), lambda: self.contours_to_drawing())
        a.setToolTip(tr('Les contours fermés de la sélection deviennent des formes du dessin (vue de dessus), '
                        'à usiner avec les parcours 2D'))
        a.setEnabled(has)
        a = m.addAction(tr('Poser sur une surface 2D (sous-onglet)'), lambda: self.surface_to_layer())
        a.setToolTip(tr('La face choisie, tournée vers l\'outil, devient un calque du dessin (sous-onglet) avec son '
                        'contour en guide : ce qu\'on y dessine s\'usine dans cette prise, à partir de la face'))
        a.setEnabled(bool(v.sel_faces) and self.machining_path() is not None)
        a = m.addAction(tr('Trous de la pièce → perçages'), lambda: self.holes_to_drilling())
        a.setToolTip(tr('Trous cylindriques verticaux de la pièce (STEP, maillage, volumes du dessin) : un cercle par '
                        'trou dans le dessin et un perçage par diamètre, à la profondeur du trou'))
        a.setEnabled(cp is not None and self.machining_path() is not None and (self.current_setup() == ('', -1)))
        a = m.addAction(tr('Poche jusqu\'à ce fond…'), lambda: self.contours_to_drawing(pocket=True))
        a.setToolTip(tr('Fond plat choisi : ses contours dans le dessin et une poche jusqu\'à sa profondeur'))
        a.setEnabled(has and cp is not None and self.flat_selection())
        ops = cp.ops_3d() if cp is not None else []
        if ops:
            sub = m.addMenu(tr('Remplacer la zone de'))
            sub.setEnabled(has)
            for o in ops:
                sub.addAction(o.name or o.kind, lambda _=False, oid=o.id: self.replace_zone(oid))
            sub2 = m.addMenu(tr('Montrer la zone de'))
            for o in ops:
                act = sub2.addAction(o.name or o.kind, lambda _=False, op=o: self.show_zone(op))
                act.setEnabled(bool(o.faces3d or o.contours3d))
        m.addSeparator()
        a = m.addAction(tr('Convertir la pièce en volumes du dessin (pour la modifier)'), lambda: self.to_volumes())
        a.setToolTip(tr('Chaque corps devient un volume du dessin (maillage réparé : jonctions, petits trous), à '
                        'modifier avec les outils 3D puis à usiner'))
        a.setEnabled(self._model_source() is not None)
        m.addSeparator()
        m.addAction(tr('Effacer la sélection (Échap)'), self.view.clear_selection)

    def flat_selection(self) -> bool:
        """La sélection est-elle à une seule hauteur (fond plat) ?"""
        import numpy as np
        v = self.view
        if v.model is None:
            return False
        if v.sel_faces:
            z = np.asarray(v.model.triangles)[v.selected_triangles()][:, :, 2]
        elif v.sel_loops:
            z = np.concatenate([np.asarray(L)[:, 2] for L in v.sel_loops])
        else:
            return False
        return bool(len(z)) and float(np.ptp(z)) < 1e-3

    def machine_selection(self, kind: str, exec_dialog: bool = True, whole: bool = False):
        """Nouvelle opération 3D sur la sélection, ou sur toute la pièce
        (`whole`) — panneau FAO. Ébauche : fraise, 0,3 mm de surépaisseur,
        entrée en rampe."""
        cp = getattr(self.win, 'cam_panel', None)
        src = self.machining_path()
        if cp is None or src is None:
            return None
        v = self.view
        kw = {'tool_kind': 'fraise', 'stock': 0.3, 'ramp': True} if kind == 'ebauche3d' else {}
        face, body = self.current_setup()                  # prise montrée : l'usinage la reprend
        if (face, body) != ('', -1):
            kw.update(setup_face=face, body3d=body)
        if whole:
            return cp.add_3d_operation(kind, model_path=src, depth=0.0, exec_dialog=exec_dialog, **kw)
        return cp.add_3d_operation(kind, faces=sorted(v.sel_faces), loops=self.loops_in_drawing(),
                                   model_path=src, depth=self.selection_depth(), exec_dialog=exec_dialog, **kw)

    def loops_in_drawing(self) -> list:
        """Contours choisis, ramenés de la prise montrée au repère de la pièce
        posée comme le dessin (celui des zones des usinages)."""
        loops = [L.tolist() for L in self.view.sel_loops]
        face, body = self.current_setup()
        src = self._model_source()
        if not loops or (face, body) == ('', -1) or src is None:
            return loops
        import numpy as np
        from ..cam import mill3d
        from ..core import placement3d as P3
        doc = self.win.canvas.doc
        shown = mill3d.side_placement(doc, src, face, body) or P3.Placement()
        view = mill3d.side_placement(doc, src, '') or P3.Placement()
        out = []
        for L in loops:
            a = np.asarray(L, dtype=np.float64).reshape(-1, 3).copy()
            a[:, 0] -= shown.dx
            a[:, 1] -= shown.dy
            out.append(view.apply(a @ shown.rotation()).tolist())
        return out

    def selected_body(self) -> int | None:
        """Corps des faces choisies (un seul, pièce du dessin à plusieurs
        corps ; celui de la prise montrée s'il est montré seul), sinon None."""
        import numpy as np
        v = self.view
        if v.model is None or not v.sel_faces or self._model_source() is None:
            return None
        shown = self.current_setup()[1]
        if shown >= 0:
            return shown
        if v.model.body_count() < 2:
            return None
        b = np.unique(np.asarray(v.model.body_ids())[v.selected_triangles()])
        return int(b[0]) if len(b) == 1 else None

    def place_body(self, body: int | None = None, *, exec_dialog: bool = True, placement=None, reset: bool = False):
        """Corps `body` (celui des faces choisies) positionné à part pour son
        usinage : face vers l'outil, rotation, position (fenêtre, ou
        `placement`) ; `reset` : de nouveau comme l'ensemble. Rend le
        placement gardé (None : rien de changé, ou remis comme l'ensemble) —
        ou la fenêtre, sans l'ouvrir."""
        from dataclasses import dataclass
        from ..cam import mill3d
        from ..core import placement3d as P3
        body = self.selected_body() if body is None else int(body)
        src = self._model_source()
        if body is None or src is None:
            self.info.setText(tr('Choisir une face d\'un des corps de la pièce'))
            return None
        doc = self.win.canvas.doc
        cur = P3.body_of(doc, body)
        if placement is None and not reset:
            from .dialogs import ParamsDialog
            base = cur or P3.of(doc)

            @dataclass
            class P:
                face: str = base.face
                rot: float = base.rot
                mode: str = base.mode if cur is not None else 'centre'
                dx: float = base.dx
                dy: float = base.dy
            labels = {'face': tr('Face tournée vers l\'outil'), 'rot': tr('Rotation autour de Z (°)'),
                      'mode': tr('Position'), 'dx': tr('Décalage X (mm, position libre)'),
                      'dy': tr('Décalage Y (mm, position libre)')}
            faces = [('', tr('Comme l\'ensemble (pas de pose à part)'))] + \
                [(k, tr(v)) for k, v in P3.FACE_LABELS.items()]
            try:                                           # faces d'appui stables du corps seul
                for key, area, _f in P3.rest_faces(mill3d.submodel(mill3d.raw_model(src), body)):
                    if key not in P3.FACES:
                        faces.append((key, tr('Posée sur une face plane de {0} mm²').format(f'{area:.0f}')))
            except Exception:                              # noqa: BLE001 — pièce illisible : les six faces
                pass
            if cur is not None and cur.face not in [k for k, _t in faces]:
                faces.append((cur.face, tr(P3.face_label(cur.face))))
            choices = {'face': faces, 'mode': [(k, tr(v)) for k, v in P3.MODES.items()]}
            names = self._body_names(src)
            name = names[body] if body < len(names) else f'Corps {body + 1}'
            dlg = ParamsDialog(self, tr('Positionner « {0} » pour l\'usinage').format(name), P(), labels,
                               choices=choices)
            if not exec_dialog:
                return dlg
            if not dlg.exec():
                return None
            r = dlg.result_params()
            reset = not r.face
            placement = None if reset else P3.Placement(r.face, float(r.rot), r.mode, float(r.dx), float(r.dy))
        self.win.push_undo(tr('Positionner un corps'), keys=(P3.KEY_BODIES,))
        P3.set_body(doc, body, None if reset else placement)
        from ..core import surface2d
        if surface2d.follow(doc):                          # ses surfaces posées le suivent
            self.win.canvas.invalidate()
        self.win.modified = True
        self._fill_setups(src)
        key = f'|{body}'
        i = self.setup_view.findData(key)
        if i >= 0 and not reset:
            self.setup_view.setCurrentIndex(i)            # le corps montré dans sa pose
        self.refresh()
        self.info.setText((tr('Corps remis comme l\'ensemble') if reset else
                           tr('Corps positionné à part : {0}, rotation {1}°').format(
                               tr(P3.face_label(placement.face)), f'{placement.rot:g}'.replace('.', ',')))
                          + self._outdated_note(getattr(self.win, 'cam_panel', None)))
        return None if reset else placement

    def rest_on_selection(self, up: bool = False):
        """La pièce posée sur la face plane choisie (usiner le dessus) — ou,
        `up`, cette face tournée vers l'outil —, alignée sur les axes ; rend
        le placement appliqué (None : pas une seule face plane)."""
        import numpy as np
        from ..cam import mill3d
        from ..core import placement3d as P3
        v = self.view
        src = self._model_source()
        if v.model is None or len(v.sel_faces) != 1 or src is None:
            self.info.setText(tr('Choisir une seule face plane de la pièce'))
            return None
        t = np.asarray(v.model.triangles, dtype=np.float64)[v.selected_triangles()]
        cr = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        area, s = 0.5 * float(np.linalg.norm(cr, axis=1).sum()), 0.5 * cr.sum(axis=0)
        if area <= 0 or np.linalg.norm(s) < area * math.cos(math.radians(1.0)):
            self.info.setText(tr('Face non plane : choisir une face plane'))
            return None
        from ..core import surface2d
        n = surface2d.outward_normal(v.model, v.selected_triangles())    # maillage retourné : vers le dehors
        doc = self.win.canvas.doc
        face, body = self.current_setup()
        shown = (mill3d.side_placement(doc, src, face, body) if (face, body) != ('', -1) else P3.of(doc)) \
            or P3.Placement()
        R = shown.rotation()
        key = P3.face_for_rest(-(R.T @ n) if up else R.T @ n)          # repère de la pièce redressée
        raw = (t.reshape(-1, 3) - np.array([shown.dx, shown.dy, 0.0])) @ R
        rot = P3.align_rot(raw @ P3.face_matrix(key).T)
        cur = P3.of(doc)
        return self.win.place_model3d(placement=P3.Placement(key, rot, cur.mode, cur.dx, cur.dy))

    def _stock_lines(self, m):
        """Arêtes du brut du réglage FAO autour de la pièce montrée, ou None."""
        cp = getattr(self.win, 'cam_panel', None)
        if cp is None or m is None or not len(getattr(m, 'triangles', ())):
            return None
        from ..core import stock3d
        box = stock3d.box_for(self.win.canvas.doc, cp.setup(), m)
        return stock_edges(box, self._top(m)) if box is not None else None

    def _top(self, m) -> float:
        """Le haut de la pièce `m` — celui que garde la vue (`View3D.bounds`) quand c'est la sienne."""
        return float((self.view.bounds() if m is self.view.model else m.bounds())[5])

    def show_stock(self) -> None:
        """Brut changé : ses arêtes redessinées autour de la pièce montrée."""
        self.view.stock_lines = self._stock_lines(self.view.model)
        self.view._dirty = True
        self.view.update()

    def _fixture(self, m):
        """Matériel de l'espace de travail de la prise montrée autour de la
        pièce (une pièce retournée a le sien, ou aucun)."""
        if m is None or not len(getattr(m, 'triangles', ())):
            return None, None
        from ..core import workspace as WS
        ws = WS.of(self.win.canvas.doc, *self.current_setup())
        return fixture_arrays(ws, self._top(m)) if ws.elements else (None, None)

    def show_workspace(self) -> None:
        """Espace de travail changé : matériel redessiné."""
        self.view.fixture = self._fixture(self.view.model)
        self.view._dirty = True
        self.view.update()

    def auto3d(self, exec_dialog: bool = True, sequence: str = ''):
        """Automatisme d'usinage 3D sur la sélection (sinon toute la pièce) :
        sa fenêtre, puis les opérations créées ; rend la fenêtre (sans
        l'ouvrir si `exec_dialog` est faux) ou les opérations."""
        from .auto3d_dialog import Auto3DDialog
        cp = getattr(self.win, 'cam_panel', None)
        src = self.machining_path()
        if cp is None or src is None or self.view.model is None:
            return None
        v = self.view
        whole = not (v.sel_faces or v.sel_loops)
        from ..cam import mill3d
        raw = mill3d.raw_model(src) if src else None      # prises (faces vers l'outil) : de la pièce telle que lue
        face, body = self.current_setup()                 # prise de l'onglet (corps seul, pièce retournée) : elle seule
        setup = None if self.all_setups() or (face, body) == ('', -1) else (face, body)
        dlg = Auto3DDialog(self, cp, v.model, model_path='', faces=sorted(v.sel_faces),     # '' : la pièce du dessin
                           loops=self.loops_in_drawing(), depth=0.0 if whole else self.selection_depth(),
                           sides_model=raw, setup=setup, view_loops=[L.tolist() for L in v.sel_loops])
        if sequence:
            i = dlg.choice.findData(sequence)
            if i >= 0:
                dlg.choice.setCurrentIndex(i)
        if not exec_dialog:
            return dlg
        ok = dlg.exec()
        if ok:
            dlg._replan()
        planned = dlg.planned if ok else []
        dlg.deleteLater()                                # fenêtre libérée (les étapes planifiées gardées)
        if not ok:
            return None
        ops = cp.apply_auto3d(planned)
        self._fill_setups(self._model_source())          # les prises créées se choisissent tout de suite
        self.ops_list.show_ops(ops)                      # à modifier, supprimer : la liste des usinages
        return ops

    # --- liste « Usinages » (ruban FAO 3D, groupe « Usinages ») ----------------------------
    def ops_toggle(self, on: bool) -> None:
        self.ops_list.toggle(on)

    def ops_command(self, what: str, *args):
        return getattr(self.ops_list, what)(*args)

    def surface_to_layer(self):
        """Faces choisies → sous-onglet « surface 2D » : la prise qui les tourne
        vers l'outil, leur contour dans un nouveau calque (actif) ; rend le
        calque (None : rien de posé)."""
        from ..core import surface2d
        v = self.view
        path = self.machining_path()
        if path is None or not v.sel_faces:
            self.info.setText(tr('Choisir une ou plusieurs faces de la pièce'))
            return None
        from ..core import placement3d as P3
        doc = self.win.canvas.doc
        body = self.selected_body() if path else None    # corps montré seul, ou positionné à part : sa prise
        if body is None or (self.current_setup()[1] < 0 and P3.body_of(doc, body) is None):
            body = -1
        info = surface2d.pose(doc, path, sorted(v.sel_faces), body)
        if info is None:
            self.info.setText(tr('Faces d\'orientations trop différentes : choisir une face, ou des faces tournées '
                                 'du même côté'))
            return None
        if info.get('down'):
            self.info.setText(tr('Cette face ne se tourne pas vers l\'outil : le maillage du fichier est '
                                 'incohérent à cet endroit (faces ouvertes ou retournées)'))
            return None
        self.win.push_undo(tr('Surface posée en 2D'))
        L = surface2d.add_layer(doc, info)
        self.win._on_doc_changed()
        msg = tr('Surface posée sur le calque « {0} » : prise {1}, face à Z {2} mm').format(
            L.name, surface2d.label(doc, info), f'{info["z"]:g}'.replace('.', ','))
        if info['flat'] > surface2d.FLAT_TOL:
            msg += ' — ' + tr('surface non plane (écart {0} mm) : le dessin y est vu à plat').format(
                f'{info["flat"]:g}'.replace('.', ','))
        self.info.setText(msg)
        self.win.statusBar().showMessage(msg, 10000)
        return L

    def contours_to_drawing(self, pocket: bool = False, exec_dialog: bool = True) -> list:
        """Contours fermés de la sélection → formes du dessin (vue de
        dessus) ; `pocket` : et une poche jusqu'à la profondeur du fond."""
        from ..core import geom
        from ..core.document import Shape
        loops = self.selection_loops()
        if not loops:
            return []
        doc = self.win.canvas.doc
        tool = doc.active_layer.tool if getattr(doc, 'active_layer', None) is not None else 0
        shapes = []
        for L in loops:
            pts = [(float(p[0]), float(p[1])) for p in L[:-1]]
            if len(pts) >= 3:
                sh = Shape(path=geom.Path([geom.polyline(pts, closed=True)]), tool=tool)
                sh.extra['contour3d'] = True
                shapes.append(sh)
        if not shapes:
            return []
        depth = self.selection_depth()
        self.win._add_items(shapes)
        if pocket:
            cp = getattr(self.win, 'cam_panel', None)
            if cp is not None:
                cp.add_pocket(shapes, depth, tr('Poche jusqu\'au fond (Z −{0})').format(
                    f'{depth:.2f}'.rstrip('0').rstrip('.')), exec_dialog=exec_dialog)
        self.win.statusBar().showMessage(tr('{0} contour(s) ajouté(s) au dessin').format(len(shapes)), 5000)
        return shapes

    def holes_to_drilling(self, exec_dialog: bool = False) -> tuple[list, list]:
        """Trous verticaux de la pièce (posée comme le dessin) : un cercle par
        trou dans un calque « Trous 3D », un perçage par diamètre (à la
        profondeur du plus profond) ; rend (cercles, opérations)."""
        from ..core import geom, holes3d
        from ..core.document import Shape
        cp = getattr(self.win, 'cam_panel', None)
        model = self.view.model
        if cp is None or model is None:
            return [], []
        holes = holes3d.find(model)
        if not holes:
            self.win.statusBar().showMessage(tr('Aucun trou vertical complet dans cette pièce'), 6000)
            return [], []
        tool = getattr(self.win.canvas, 'current_tool_index', 0)
        circles, by_d = [], {}
        for h in holes:
            sh = Shape(path=geom.Path([geom.circle((h.x, h.y), h.radius)]), tool=tool,
                       name=tr('Trou Ø{0}').format(f'{h.diameter:g}'.replace('.', ',')))
            sh.extra['trou3d'] = {'diametre': h.diameter, 'profondeur': h.depth, 'debouchant': h.through}
            circles.append(sh)
            by_d.setdefault((round(h.diameter, 3), round(h.depth, 2), h.through), []).append((sh, h))
        self.win._add_items(circles)
        ops = []
        for (d, _depth, _thr), pairs in sorted(by_d.items(), reverse=True):
            depth = max(h.depth + (THROUGH_EXTRA if h.through else 0.0) for _s, h in pairs)   # débouchant : un peu plus
            label = tr('Perçage Ø{0} ({1} trou(s), {2} mm)').format(f'{d:g}'.replace('.', ','), len(pairs),
                                                                     f'{depth:g}'.replace('.', ','))
            o = cp.add_drilling([s for s, _h in pairs], depth, d, label, exec_dialog=exec_dialog)
            if o is not None:
                ops.append(o)
        self.win.statusBar().showMessage(tr('{0} trou(s), {1} perçage(s)').format(len(holes), len(ops)), 6000)
        return circles, ops

    def replace_zone(self, op_id: str) -> bool:
        if not self._has_selection():                     # jamais une zone vidée sans le dire
            return False
        cp = getattr(self.win, 'cam_panel', None)
        v = self.view
        return bool(cp) and cp.set_op_zone(op_id, sorted(v.sel_faces), self.loops_in_drawing())

    def show_zone(self, op) -> None:
        """La zone d'une opération 3D devient la sélection de la vue."""
        self.measure_distance(False, restore=False)      # un autre mode de clic : la mesure est quittée
        mode = 'contours' if op.contours3d and not op.faces3d else 'faces'
        i = self.select.findData(mode)
        self.select.blockSignals(True)
        self.select.setCurrentIndex(i)
        self.select.blockSignals(False)
        self._sync_actions()
        self.view.select_mode = mode
        self.view.set_selection(faces=op.faces3d, loops=self._zone_loops_shown(op))

    def _zone_loops_shown(self, op) -> list:
        """Contours de la zone de `op` dans la prise montrée (gardés dans le
        repère de la pièce posée comme le dessin quand ils ont été choisis) :
        « Remplacer la zone » les ramène ensuite tels quels."""
        loops = list(op.contours3d or [])
        if not loops or self._model_source() is None:
            return loops
        import copy
        from ..cam import mill3d
        c = copy.copy(op)
        c.setup_face, c.body3d = self.current_setup()
        return [list(L) for L in mill3d.zone_op(self.win.canvas.doc, c).contours3d]

    def _finesse_changed(self) -> None:
        st = getattr(self.win, 'settings', None)
        if st is not None:
            st.setValue(FINESSE_KEY, self.finesse.currentData())
        if self.model is None:                           # relief ou simulation : recalculés à la finesse choisie
            self.refresh()

    def set_colors(self, part=..., edge=...) -> None:
        """Couleur de la pièce et/ou des arêtes ((r, g, b) entre 0 et 1, None :
        d'origine), retenues dans les réglages ; vue redessinée."""
        st = getattr(self.win, 'settings', None)
        for name, key, rgb in (('part_color', PART_COLOR_KEY, part), ('edge_color', EDGE_COLOR_KEY, edge)):
            if rgb is ...:
                continue
            setattr(self.view, name, tuple(rgb) if rgb is not None else None)
            if st is not None:
                st.setValue(key, hex_of(rgb))
        self.view._dirty = True
        self.view.update()

    def choose_color(self, which: str) -> None:
        """Couleur de la pièce ('part') ou des arêtes ('edge') choisie au nuancier."""
        from PySide6.QtWidgets import QColorDialog
        v = self.view
        cur = v.part_color if which == 'part' else (v.edge_color or edge_for(v._background()))
        if cur is None and v.model is not None and len(v.model.colors):
            import numpy as np
            cur = tuple(np.asarray(v.model.colors, np.float32).reshape(-1, 3)[0])
        start = QColor.fromRgbF(*cur) if cur is not None else QColor('#b3bdcc')
        c = QColorDialog.getColor(start, self, tr('Couleur de la pièce') if which == 'part'
                                  else tr('Couleur des arêtes'))
        if c.isValid():
            rgb = (c.redF(), c.greenF(), c.blueF())
            self.set_colors(**({'part': rgb} if which == 'part' else {'edge': rgb}))

    def reset_colors(self) -> None:
        """Couleurs du fichier, arêtes selon le fond."""
        self.set_colors(part=None, edge=None)

    def _set_view_flag(self, name: str, on, upload: bool = True, as_bool: bool = True) -> None:
        setattr(self.view, name, bool(on) if as_bool else on)
        if upload:
            self.view._dirty = True
        self.view.update()

    def export_image(self, path: str | None = None) -> str | None:
        """La vue 3D en image ; rend le chemin écrit."""
        if path is None:
            from PySide6.QtWidgets import QFileDialog
            path, _ = QFileDialog.getSaveFileName(self, tr('Image de la vue 3D'), 'vue3d.png',
                                                  tr('Images (*.png *.jpg)'))
            if not path:
                return None
        return path if self.view.save_image(path) else None

    def set_source(self, key: str) -> None:
        """Source du relief choisie (relief recalculé) : 'parcours', 'simulation'…"""
        i = self.source.findData(key)
        if i >= 0:
            self.source.blockSignals(True)
            self.source.setCurrentIndex(i)
            self.source.blockSignals(False)
        if key in ('parcours', 'simulation') and not self.paths.isChecked():
            self.paths.setChecked(True)
        self.refresh()

    def _computed_paths(self) -> list:
        """Parcours du panneau FAO : les cochés, ceux que le programme
        écrirait — aucun s'ils datent d'avant un changement du dessin (la vue
        ne recalcule pas : « Calculer ») —, sinon tous ; calculés au besoin."""
        cp = getattr(self.win, 'cam_panel', None)
        if cp is None:
            return []
        if cp.toolpaths:                                 # tous à l'arrêt : rien (pas tous, comme en marche)
            return self._checked_paths(cp)
        tps = list(cp.toolpaths)
        if not tps and not self._active_ops():          # programme ouvert comme dessin : ses trajectoires
            tps = self._program_paths()
        if not tps and not getattr(cp, '_computing', False):
            self._taking = True                         # parcours affichés pendant le calcul : vue faite après
            try:
                tps = cp.compute(dates=False) or []
            finally:
                self._taking = False
        return tps

    def _path_tops(self, paths) -> dict:
        """Le haut du brut des trajectoires montrées (`cam.travel.tops_of`) ; sur une pièce 3D, celles du panneau FAO
        seulement : les autres (prises recomposées) sont tournées, leur Z ne dit plus rien."""
        from ..cam import travel
        cp = getattr(self.win, 'cam_panel', None)
        if cp is None:
            return {}
        if self.view.model is not None:
            own = {id(tp) for tp in cp.toolpaths}
            paths = [tp for tp in paths if id(tp) in own]
        return travel.tops_of(paths, cp.setup())

    def _shown_paths(self, cp, partial: bool = False) -> list:
        """Les trajectoires montrées : celles dont l'œil est ouvert — l'œil, pas marche/arrêt (demande du 25/11) —,
        sauf celles d'une opération désactivée ou retirée, comme avant ; celles des opérations, d'avant un changement
        du dessin : pas montrées (la vue ne recalcule pas), sauf celles sans opération (`partial` : posées sur la
        pièce)."""
        ops = {o.id: o for o in cp.setup().operations} if cp is not None and cp.toolpaths else {}
        live = [tp for tp in (cp.toolpaths if cp is not None else []) if getattr(tp, 'shown', True)
                and (not tp.op_id or (tp.op_id in ops and ops[tp.op_id].enabled))]
        if any(tp.op_id for tp in live) and cp.outdated():
            return [tp for tp in live if not tp.op_id] if partial else []
        return live

    def _checked_paths(self, cp, partial: bool = False) -> list:
        """Parcours cochés que le programme écrirait (programme relu, parcours
        TypeEdit : tels quels) ; ceux des opérations ne sont pas montrés s'ils
        datent d'avant un changement du dessin — la vue ne recalcule pas,
        `_outdated_note` le dit — : aucun parcours (simulation), ou seulement
        ceux sans opération (`partial` : trajectoires posées sur la pièce)."""
        mine = cp.checked_paths() if cp is not None else []
        live = cp._writable(mine) if mine else []
        if any(tp.op_id for tp in live) and cp.outdated():
            return [tp for tp in live if not tp.op_id] if partial else []
        return live

    def _outdated_note(self, cp) -> str:
        """Suffixe du texte d'information quand des trajectoires cochées ne
        sont pas montrées (d'avant un changement du dessin, opérations
        désactivées)."""
        mine = cp.checked_paths() if cp is not None else []
        if not mine:
            return ''
        live = cp._writable(mine)
        if not live:
            return ' — ' + tr('trajectoires d\'opérations désactivées : pas montrées')
        if any(tp.op_id for tp in live) and cp.outdated():
            return ' — ' + tr('trajectoires calculées avant un changement du dessin : pas montrées (« Calculer » '
                              'du ruban FAO, ou « Parcours 3D »)')
        return ''

    #: extensions des programmes machine lus par le cœur (les plugins ajoutent les leurs)
    PROGRAM_EXTS = ('.nc', '.iso', '.tap', '.ngc', '.gcode', '.cnc', '.h')

    def _active_ops(self) -> bool:
        from ..cam import model as _M
        return any(o.enabled for o in _M.setup_of(self.win.canvas.doc).operations)

    def _program_paths(self) -> list:
        """Trajectoires du programme machine d'où vient le dessin (un parcours
        par outil), lues une fois par fichier et par date ; [] sinon."""
        import os
        src = getattr(self.win.canvas.doc, 'source_path', None)
        if not src:
            return []
        from ..plugins import REGISTRY
        ext = os.path.splitext(src)[1].lower()
        exts = set(self.PROGRAM_EXTS) | {e.lower() for _l, es, _r, _s in REGISTRY.nc_readers for e in es}
        if ext not in exts:                              # avant toute question au disque (15/12)
            return []
        from ..core import netguard                      # un partage : 0,8 s au plus, à chaque rafraîchissement
        mt = netguard.probe(lambda s: os.path.getmtime(s) if os.path.isfile(s) else None, src, None)
        if mt is None:
            return []
        key = (src, mt)
        cache = getattr(self, '_program_cache', None)
        if cache is None or cache[0] != key:
            from ..cam import ncread
            try:
                with open(src, encoding='utf-8', errors='replace') as f:
                    tp = ncread.read(f.read(), os.path.basename(src), path=src)
            except (OSError, ValueError):
                return []
            parts = list(getattr(tp, 'parts', None) or []) or [tp]
            for p in parts:
                for k in ('stock', 'machine_seconds'):
                    if getattr(tp, k, None) and not getattr(p, k, None):
                        setattr(p, k, getattr(tp, k))
            cache = self._program_cache = (key, [p for p in parts if p.moves])
        return list(cache[1])

    def machining_path(self) -> str | None:
        """Pièce que les usinages 3D de la vue visent : le fichier 3D du
        dessin, '' pour les volumes du dessin, None s'il n'y en a pas."""
        src = self._model_source()
        if src is not None:
            return src
        return '' if getattr(self, 'volumes_shown', False) and self.view.model is not None else None

    def _model_source(self) -> str | None:
        from ..io import model3d
        key = self.source.currentData() or 'auto'
        if key not in ('auto', 'modele'):
            return None
        return model3d.source_of(self.win.canvas.doc)

    def refresh(self) -> bool:
        """La vue refaite (`_refresh`), puis les yeux des parcours (simulation) et la liste Éléments."""
        self._refreshing = True                          # son compte rendu : jamais par-dessus un autre message
        try:
            done = self._refresh()
        finally:
            self._refreshing = False
        self._apply_eyes()
        self._sync_elements()
        self.barChanged.emit()
        return done

    def _refresh(self) -> bool:
        """Modèle 3D du fichier, ou relief du dessin courant (barre de
        progression)."""
        from ..cam import relief as RL
        from .progress import Cancelled, run
        if getattr(self, '_taking', False):              # parcours calculés pour cette vue : elle se fait ensuite
            self.stale = True
            return False
        doc = self.win.canvas.doc
        src = self._model_source()
        for w in (self.exag, self.fill):
            w.setEnabled(src is None)
        self.place.setVisible(src is not None)
        self._fill_setups(src)
        if src is not None:
            return self._show_model(src)
        key = self.source.currentData() or 'auto'
        if key in ('auto', 'volumes'):
            from ..core import solids as SO
            vols = SO.doc_solids(doc) if SO.available() else []
            if vols or key == 'volumes':
                return self._show_solids([s for _it, s in vols])
        if (self.source.currentData() or 'auto') == 'modele':
            self.view.set_model(None)
            self.model = None
            self.stale = False
            self.info.setText(tr('Ce dessin ne vient pas d\'un fichier 3D (STEP, STL, 3D XML)'))
            return False
        key = self.source.currentData() or 'auto'
        if key == 'auto' and not self._active_ops() and self._program_paths():
            key = 'parcours'                             # programme ouvert comme dessin : ses trajectoires
        sim_only = ''                                    # « Simuler » d'une seule opération (_eye_dynamic) :
        if key in ('parcours', 'simulation'):            # le 1er œil l'oublie, la simulation de tous est à refaire
            extra = {'toolpaths': self._computed_paths()}
            cp = getattr(self.win, 'cam_panel', None)
            if cp is not None and hasattr(cp, 'sim_paths'):    # simulation : marche/arrêt ; trajectoires : l'œil seul
                extra['toolpaths'] = (cp.sim_paths(extra['toolpaths']) if key == 'simulation' else
                                      self._shown_paths(cp) if cp.toolpaths else
                                      [tp for tp in extra['toolpaths'] if getattr(tp, 'shown', True)])
                sim_only = getattr(cp, '_sim_only', '') if key == 'simulation' else ''
            if not extra['toolpaths'] and cp is not None and cp.toolpaths:
                known = {o.id: o for o in cp.setup().operations}   # le message : ce qui manque vraiment
                pool = ([tp for tp in cp.toolpaths if getattr(tp, 'shown', True)] if key == 'parcours' else
                        cp.checked_paths())
                kept = [tp for tp in pool if not tp.op_id or (tp.op_id in known and known[tp.op_id].enabled)]
                self.info.setText(tr('Aucun parcours à montrer : leur œil est fermé (panneau FAO, calque Trajectoires)')
                                  if key == 'parcours' and not pool
                                  else tr('Aucun parcours à simuler : tous sont à l’arrêt (bouton marche/arrêt)')
                                  if not pool else
                                  tr('Aucun parcours à montrer : les parcours cochés sont ceux d\'opérations '
                                     'désactivées ou supprimées depuis le calcul')
                                  if not kept else
                                  tr('Aucun parcours à montrer : parcours calculés avant un changement du dessin '
                                     '(pièce 3D placée autrement, surface posée, session reprise) ; « Calculer » '
                                     'dans le ruban FAO'))
                self.view.set_relief(None)
                self.player.load([])
                self.relief, self.model, self.stale = None, None, False
                return False
        else:
            extra = {'fill_closed': self.fill.isChecked()}
        _label, cells, side = FINESSE.get(self.finesse.currentData(), FINESSE['normale'])
        extra['max_cells'] = cells
        self.view.max_side = side
        try:
            r = run(self.win, tr('Vue 3D'), RL.build, doc, key, **extra)
        except Cancelled:
            self.info.setText(tr('Calcul annulé'))
            return False
        self.relief = r
        self.model = None
        self.stale = False
        self._sim_only_at = sim_only
        from ..cam import model as _M
        self.view.setup = _M.setup_of(doc)              # avances du réglage : temps de la légende
        self.view.set_relief(r)
        self.player.load(r.toolpaths or [], r)          # lecture pas à pas des parcours
        src = {'fao': tr('parcours FAO simulés'), 'simulation': tr('parcours FAO calculés, simulés'),
               'parcours': tr('trajectoires FAO calculées')}.get(r.source, tr('dessin'))
        self.info.setText(tr('{0} — profondeur maxi {1:.3f} mm — volume enlevé {2:.1f} mm³ — pas {3:.3f} mm')
                          .format(src, -r.sim.deepest if r.sim.deepest < 0 else 0.0, r.sim.removed, r.sim.res)
                          + (' — ' + '; '.join(tr(w) for w in r.warnings) if r.warnings else ''))
        return True

    def _show_solids(self, solids: list) -> bool:
        """Les volumes du dessin ; la caméra reste où elle est quand ils
        changent (elle ne se recadre qu'à leur première apparition)."""
        from ..core import solids as SO
        for w in (self.exag, self.fill):
            w.setEnabled(False)
        self.place.setVisible(False)
        m = SO.to_model(solids) if solids else None
        self.stale = False
        self.relief = None
        self._model_key = None
        self.volumes_shown = m is not None              # les volumes se choisissent et s'usinent comme une pièce
        if m is None:
            self.model = None
            self.view.set_model(None)
            self.info.setText(tr('Aucun volume dans ce dessin (ruban 3D : Pavé, Extrusion…)'))
            return False
        first = self.view.model is None
        self.model = m
        if first:
            self.view.set_model(m)
        else:
            self.view.model, self.view.relief = m, None
        cp = getattr(self.win, 'cam_panel', None)             # trajectoires calculées, sur les volumes
        paths = self._shown_paths(cp, partial=True)       # l'œil seul (pas marche/arrêt)
        if cp is not None:                                     # volumes : une seule vue, prises recomposées
            paths = self._reassembled(paths)
        self.view.model_paths = paths
        self.view.model_dz = self._top(m)
        self.view.stock_lines = self._stock_lines(m)
        self.view.fixture = self._fixture(m)
        self.player.load(self.view.model_paths)
        self.view._dirty = True
        self.view.update()
        vol = sum(s.volume() for s in solids)
        self.info.setText(tr('{0} volume(s) — {1} triangles — {2:.1f} mm³').format(len(solids), len(m.triangles), vol)
                          + self._outdated_note(cp))
        return True

    def setup_groups(self) -> list:
        """Prises des usinages du réglage (3D, et 2D d'une surface posée) :
        [(face, corps)] dans l'ordre des opérations ; ('', -1) : la pièce comme
        le dessin."""
        from ..core import workspace as WS
        cp = getattr(self.win, 'cam_panel', None)
        doc = self.win.canvas.doc
        out = []
        for o in (cp.setup().operations if cp is not None else []):
            if o.kind == 'instruction':
                continue
            g = WS.op_setup(o, doc)                        # face du dessin écrite : ramenée à ''
            if g != ('', -1) and g not in out:
                out.append(g)
        from ..core import placement3d as P3
        for k in sorted((doc.extra.get(P3.KEY_BODIES) or {}), key=lambda s: int(s) if s.lstrip('-').isdigit() else 0):
            g = ('', int(k)) if k.lstrip('-').isdigit() else None
            if g is not None and g not in out and not any(b == g[1] for _f, b in out):
                out.append(g)                              # corps positionné à part : sa prise, même sans usinage
        for g in WS.extra_setups(doc):                     # ajoutées à la main, bridées : même sans usinage
            if g not in out:
                out.append(g)
        return out

    def _fill_setups(self, src) -> None:
        from ..cam.auto3d import SIDE_LABELS
        cur = self.setup_view.currentData()
        groups = self.setup_groups() if src is not None else []
        names = self._body_names(src)
        if len(names) > 1:                               # chaque corps a son onglet, même sans usinage
            groups += [('', b) for b in range(len(names)) if ('', b) not in groups]
        self.setup_view.blockSignals(True)
        self.setup_view.clear()
        self.setup_view.addItem(tr('Prise : comme le dessin'), '|-1')
        for face, body in groups:
            name = (names[body] if body < len(names) else f'Corps {body + 1}') if body >= 0 else ''
            side = tr(SIDE_LABELS.get(face, face)) if face else tr(SIDE_LABELS[''])   # '' : face du dessin
            bits = [b for b in (name, side) if b]
            self.setup_view.addItem(tr('Prise : {0}').format(', '.join(bits)), f'{face}|{body}')   # clé texte
        if groups:
            self.setup_view.addItem(tr('Prises : toutes (trajectoires recomposées)'), ALL_SETUPS)
        i = self.setup_view.findData(cur) if cur is not None else 0
        if i < 0 and cur not in (None, ALL_SETUPS):       # prise disparue (annulée…) : la première de sa pièce
            i = self.setup_view.findData('|' + str(cur).partition('|')[2])
        self.setup_view.setCurrentIndex(max(0, i))
        self.setup_view.blockSignals(False)
        if src is not None and self.setup_view.currentData() != cur:
            self._setup_memory()[self.current_part()] = self.setup_view.currentData()
        self._sync_tabs(src)
        self.ops_list.fill()                             # usinages de la prise montrée

    def _body_names(self, src) -> list:
        """Noms des corps de la pièce du fichier `src`, déjà lue (rien n'est lu
        ici, sans barre de progression) ; [] : pas encore lue, ou pas de pièce."""
        import os
        from ..cam import mill3d
        if not src:
            return []
        try:
            fk = (os.path.normcase(os.path.abspath(src)), os.path.getmtime(src))
        except OSError:
            return []
        known = getattr(self, '_names', {})
        if fk in known:                                    # retenus quand la pièce a été lue
            return known[fk]
        m = mill3d.cached_raw_model(src)
        key = self._model_key
        if m is None and self.model is not None and key and tuple(key[:2]) == fk and key[4] < 0:
            m = self.model                                 # la pièce entière montrée : les mêmes corps
        if m is None:
            return []
        self._names = {fk: [m.body_name(b) for b in range(m.body_count())]}   # la pièce montrée seule
        return self._names[fk]

    def _setup_memory(self) -> dict:
        """Dernière prise montrée de chaque pièce, pour le document courant."""
        import weakref
        doc = self.win.canvas.doc
        ref = getattr(self, '_memory_doc', None)
        if ref is None or ref() is not doc:
            self._memory_doc = weakref.ref(doc)
            self._last_setup = {}
        return self._last_setup

    # --- onglets « Pièce » et « Prise » ------------------------------------------------------
    def _parts_bar(self) -> QWidget:
        """Onglets « Pièce » (l'ensemble, chaque corps d'une pièce à plusieurs
        corps) et « Prise » de la pièce choisie (une par position, par
        bridage : les reprises), avec ce qui se règle pour elle."""
        from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QMenu, QTabBar
        from .flow import ElideLabel
        w = QWidget(self)
        g = QGridLayout(w)
        g.setContentsMargins(6, 0, 6, 2)
        g.setHorizontalSpacing(6)
        g.setVerticalSpacing(0)
        self._syncing = False
        self._tab_keys = {'part': [], 'setup': []}
        self._last_setup: dict = {}

        def tabs():
            t = QTabBar(w)
            t.setExpanding(False)
            t.setUsesScrollButtons(True)
            t.setDrawBase(False)
            t.setElideMode(Qt.TextElideMode.ElideNone)
            return t
        self.part_label = QLabel(tr('Pièce'))
        self.part_tabs = tabs()
        self.part_tabs.setToolTip(tr('L\'ensemble, ou un corps de la pièce : posé, bridé et usiné à part'))
        self.part_tabs.currentChanged.connect(lambda _i: self._part_tab_changed())
        g.addWidget(self.part_label, 0, 0)
        g.addWidget(self.part_tabs, 0, 1, 1, 3, Qt.AlignmentFlag.AlignLeft)
        self.setup_tabs = tabs()
        self.setup_tabs.setToolTip(tr('Prises (reprises) de la pièce choisie : posée et bridée autrement pour usiner '
                                      'd\'autres faces ; double clic : bridage ; clic droit : bridage, retirer'))
        self.setup_tabs.currentChanged.connect(lambda _i: self._setup_tab_changed())
        self.setup_tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setup_tabs.customContextMenuRequested.connect(self._setup_tab_menu)
        self.setup_tabs.tabBarDoubleClicked.connect(lambda i: self.clamping() if i >= 0 else None)
        g.addWidget(QLabel(tr('Prise')), 1, 0)
        g.addWidget(self.setup_tabs, 1, 1)
        #: barre des prises à icônes, comme le reste de la vue (icône → bouton ; libellés et taille : `restyle`)
        self.setup_buttons: dict = {}

        def sbtn(name, label, tip='', parent=None):
            from .icons import icon
            b = QToolButton(parent)
            b.setText(label)
            b.setIcon(icon(name))
            b.setAutoRaise(True)
            b.setToolTip(label + (f'\n{tip}' if tip else ''))      # la bulle : le libellé d'abord
            self.setup_buttons[name] = b
            return b
        self.add_btn = sbtn('v3d_setup_add', tr('+ Prise'), tr('Nouvelle prise de la pièce choisie : une autre face '
                                                                'vers l\'outil (pièce retournée, sur le côté), à '
                                                                'brider et usiner'), w)
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_menu = QMenu(self.add_btn)
        self.add_menu.aboutToShow.connect(self._fill_add_menu)
        self.add_btn.setMenu(self.add_menu)
        g.addWidget(self.add_btn, 1, 2)
        self.setup_note = ElideLabel('')
        g.addWidget(self.setup_note, 1, 3)
        g.setColumnStretch(3, 1)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.place = sbtn('v3d_place', tr('Placer…'))
        self.place.clicked.connect(lambda _=False: self.place_part())
        row.addWidget(self.place)
        self.clamp_btn = sbtn('cam3d_clamping', tr('Bridage…'), tr('Étau, mandrin, brides, cales de la prise montrée '
                                                                  '(la sienne : une pièce retournée, un corps posé à '
                                                                  'part sont tenus autrement)'))
        self.clamp_btn.clicked.connect(lambda _=False: self.clamping())
        row.addWidget(self.clamp_btn)
        b = sbtn('cam3d_stock', tr('Brut…'), tr('Bloc, barre ronde ou plaque d\'où la pièce est usinée'))
        b.clicked.connect(lambda _=False: self.stock())
        row.addWidget(b)
        self.auto_btn = sbtn('cam3d_auto', tr('Automatisme…'), tr('Automatisme d\'usinage 3D dans la prise montrée : '
                                                                 'toute la pièce (ou le corps), ou les faces et '
                                                                 'contours choisis'))
        self.auto_btn.clicked.connect(lambda _=False: self.auto3d())
        row.addWidget(self.auto_btn)
        g.addLayout(row, 1, 4)
        w.setVisible(False)
        return w

    def current_part(self) -> int:
        """Pièce de l'onglet choisi : -1 l'ensemble, sinon le corps."""
        return -1 if self.all_setups() else self.current_setup()[1]

    def _side_text(self, face: str) -> str:
        from ..cam.auto3d import SIDE_LABELS
        from ..core import placement3d as P3
        t = tr(SIDE_LABELS[face]) if face in SIDE_LABELS else tr(P3.face_label(face))
        return t[:1].upper() + t[1:]

    def _setup_tab_text(self, key, doc, count: dict) -> str:
        from ..core import placement3d as P3
        if key == ALL_SETUPS:
            return tr('Toutes (recomposées)')
        face, _s, body = str(key).partition('|')
        body = int(body or -1)
        text = self._side_text(face) if face else tr('Comme le dessin') if body < 0 else \
            tr('Posé à part') if P3.body_of(doc, body) is not None else tr('Comme l\'ensemble')
        c = count.get((face, body), 0)
        return text + (f' ({c})' if c else '')

    def _set_tabs(self, bar, kind: str, keys: list, labels: list, current, tips=()) -> None:
        if self._tab_keys[kind] != keys or [bar.tabText(i) for i in range(bar.count())] != labels:
            while bar.count():
                bar.removeTab(0)
            for text in labels:
                bar.addTab(text)
            self._tab_keys[kind] = list(keys)
        for i, tip in enumerate(tips):
            bar.setTabToolTip(i, tip)
        i = keys.index(current) if current in keys else 0
        if bar.currentIndex() != i:
            bar.setCurrentIndex(i)

    def _sync_tabs(self, src) -> None:
        """Onglets d'après la liste des prises : la pièce et la prise montrées
        choisies ; la ligne de la prise (usinages, bridage)."""
        from ..core import workspace as WS
        if src is None:
            self.parts.setVisible(False)
            return
        doc = self.win.canvas.doc
        names = self._body_names(src)
        keys = [self.setup_view.itemData(i) for i in range(self.setup_view.count())]
        bodies = set(range(len(names))) if len(names) > 1 else set()
        bodies |= {int(str(k).partition('|')[2] or -1) for k in keys if k != ALL_SETUPS}   # et ceux des prises
        parts = [(-1, tr('Ensemble'))] + [(b, names[b] if b < len(names) else f'Corps {b + 1}')
                                          for b in sorted(bodies - {-1})]
        part = self.current_part()
        cp = getattr(self.win, 'cam_panel', None)
        count: dict = {}
        for o in (cp.setup().operations if cp is not None else []):
            if o.kind != 'instruction':
                g = WS.op_setup(o, doc)
                count[g] = count.get(g, 0) + 1
        mine = [k for k in keys if (part < 0 if k == ALL_SETUPS else int(str(k).partition('|')[2] or -1) == part)]
        mine.sort(key=lambda k: (k == ALL_SETUPS, k != ALL_SETUPS and bool(str(k).partition('|')[0])))
        labels, tips = [], []
        for n, k in enumerate(mine, 1):
            text = self._setup_tab_text(k, doc, count)
            labels.append(text if k == ALL_SETUPS else f'{n}. {text}')
            if k == ALL_SETUPS:
                tips.append(tr('La pièce comme le dessin, les trajectoires de chaque prise et de chaque corps '
                               'recomposées sur elle'))
            else:
                face, _s, body = str(k).partition('|')
                tips.append(tr('{0} usinage(s) dans cette prise').format(count.get((face, int(body or -1)), 0)))
        self._syncing = True
        try:
            self._set_tabs(self.part_tabs, 'part', [b for b, _n in parts], [t for _b, t in parts], part)
            self._set_tabs(self.setup_tabs, 'setup', mine, labels, self.setup_view.currentData(), tips)
        finally:
            self._syncing = False
        self.part_label.setVisible(len(parts) > 1)
        self.part_tabs.setVisible(len(parts) > 1)
        self.parts.setVisible(True)
        self.place.setToolTip(self.place.text() + '\n' + (     # le libellé d'abord : bouton à icône
            tr('Pièce 3D : face tournée vers l\'outil, rotation, position sur la plaque') if part < 0
            else tr('Ce corps posé à part pour son usinage : face vers l\'outil, rotation, position')))
        if self.all_setups():
            self.setup_note.setText('')
            return
        ws = WS.of(doc, *self.current_setup())
        k = WS.clamping(ws) if ws.elements else -1
        self.setup_note.setText(tr('Bridage : aucun') if not ws.elements else
                                tr('Bridage : « {0} »').format(ws.elements[k].label()) if k >= 0 else
                                tr('Bridage : {0} élément(s)').format(len(ws.elements)))

    def _part_tab_changed(self) -> None:
        if self._syncing:
            return
        i, keys = self.part_tabs.currentIndex(), self._tab_keys['part']
        if not 0 <= i < len(keys):
            return
        part = keys[i]
        want = self._setup_memory().get(part)             # la prise montrée la dernière fois pour cette pièce
        j = self.setup_view.findData(want) if want is not None else -1
        if j < 0:
            j = self.setup_view.findData(f'|{part}')
        if j >= 0 and j != self.setup_view.currentIndex():
            self.setup_view.setCurrentIndex(j)
            if self.view.model is not None:
                self.view.fit()                            # l'autre pièce (un corps seul, l'ensemble) cadrée
        else:
            self._sync_tabs(self._model_source())

    def _setup_tab_changed(self) -> None:
        if self._syncing:
            return
        i, keys = self.setup_tabs.currentIndex(), self._tab_keys['setup']
        j = self.setup_view.findData(keys[i]) if 0 <= i < len(keys) else -1
        if j >= 0:
            self.setup_view.setCurrentIndex(j)

    def _used_setups(self) -> set:
        from ..core import workspace as WS
        cp = getattr(self.win, 'cam_panel', None)
        doc = self.win.canvas.doc
        return {WS.op_setup(o, doc) for o in (cp.setup().operations if cp is not None else [])
                if o.kind != 'instruction'}

    def removable(self, face: str, body: int) -> bool:
        """Prise ajoutée à la main (ou bridée), sans usinage : elle se retire."""
        from ..core import workspace as WS
        g = (face or '', int(body))
        return bool(g[0]) and g in WS.extra_setups(self.win.canvas.doc) and g not in self._used_setups()

    def _setup_tab_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        i = self.setup_tabs.tabAt(pos)
        keys = self._tab_keys['setup']
        if not 0 <= i < len(keys):
            return
        if i != self.setup_tabs.currentIndex():
            self.setup_tabs.setCurrentIndex(i)            # la prise montrée
        key = keys[i]
        face, _s, body = str(key).partition('|')
        m = QMenu(self)
        m.addAction(tr('Bridage…'), lambda: self.clamping())
        m.addAction(tr('Automatisme d\'usinage 3D…'), lambda: self.auto3d())
        m.addSeparator()
        a = m.addAction(tr('Retirer cette prise'), lambda: self.remove_setup(face, int(body or -1)))
        a.setEnabled(key != ALL_SETUPS and self.removable(face, int(body or -1)))
        m.exec(self.setup_tabs.mapToGlobal(pos))
        m.deleteLater()

    def _fill_add_menu(self) -> None:
        from ..core import access3d
        from ..core import workspace as WS
        m = self.add_menu
        m.clear()
        src = self._model_source()
        if src is None:
            return
        doc, part = self.win.canvas.doc, self.current_part()
        for s in access3d.SIDES:
            key = WS.setup_key(WS.norm_face(doc, s, src, part), part)
            a = m.addAction(self._side_text(s) + (tr(' (déjà là)') if self.setup_view.findData(key) >= 0 else ''),
                            lambda s=s: self.add_setup(s))
            a.setEnabled(self.setup_view.findData(key) < 0)

    def add_setup(self, face: str):
        """Nouvelle prise de la pièce choisie : `face` vers l'outil, gardée
        avec le dessin et montrée tout de suite (son onglet), à brider et
        usiner ; rend (face, corps) — face du dessin : ''."""
        from ..core import workspace as WS
        src = self._model_source()
        if src is None:
            return None
        doc, part = self.win.canvas.doc, self.current_part()
        face = WS.norm_face(doc, face or '', src, part)
        key = WS.setup_key(face, part)
        if self.setup_view.findData(key) < 0:
            self.win.push_undo(tr('Ajouter une prise'), keys=(WS.SETUPS_KEY,))
            WS.declare(doc, face, part)
            self.win.modified = True
            self._fill_setups(src)
        i = self.setup_view.findData(key)
        if i >= 0:
            self.setup_view.setCurrentIndex(i)
        return face, part

    def remove_setup(self, face: str, body: int) -> bool:
        """Prise ajoutée à la main retirée, avec son bridage (pas celle d'un
        usinage, ni la première de la pièce) ; False : rien de retiré."""
        from ..core import workspace as WS
        src = self._model_source()
        if src is None or not self.removable(face, body):
            return False
        doc = self.win.canvas.doc
        self.win.push_undo(tr('Retirer une prise'), keys=(WS.SETUPS_KEY, WS.KEY_SETUPS))
        WS.undeclare(doc, face, body)
        self.win.modified = True
        shown = self.setup_view.currentData() == WS.setup_key(face, body)
        self._fill_setups(src)
        if shown:
            i = self.setup_view.findData(f'|{int(body)}')
            if i >= 0 and i != self.setup_view.currentIndex():
                self.setup_view.setCurrentIndex(i)        # la première prise de la même pièce
            else:
                self._setup_view_changed()
        return True

    def place_part(self):
        """« Placer… » de la pièce choisie : l'ensemble comme sur la machine,
        un corps posé à part."""
        part = self.current_part()
        return self.win.place_model3d() if part < 0 else self.place_body(part)

    def clamping(self, exec_dialog: bool = True):
        """Bridage (espace de travail) de la prise montrée ; rend la fenêtre."""
        cp = getattr(self.win, 'cam_panel', None)
        if cp is None:
            return None
        model = self.model if self._model_source() is not None else None
        dlg = cp.workspace_dialog(exec_dialog=exec_dialog, model=model, setup=self.current_setup())
        if exec_dialog:
            self._fill_setups(self._model_source())        # bridée : la prise existe, sa ligne
        return dlg

    def stock(self, exec_dialog: bool = True):
        """Brut de la pièce 3D (pièce montrée : le contrôle autour d'elle) ; rend la fenêtre."""
        cp = getattr(self.win, 'cam_panel', None)
        if cp is None:
            return None
        return cp.stock_dialog(exec_dialog=exec_dialog, model=self.model if self._model_source() is not None
                               else None)

    def current_setup(self) -> tuple:
        """(face vers l'outil, corps) de la prise montrée ; « toutes » : la
        pièce comme le dessin ('', -1)."""
        g = self.setup_view.currentData() or '|-1'
        if g == ALL_SETUPS:
            return '', -1
        face, _s, body = str(g).partition('|')
        return face, int(body or -1)

    def all_setups(self) -> bool:
        """Prise « toutes » : trajectoires de chaque prise recomposées."""
        return self.setup_view.currentData() == ALL_SETUPS

    def _reassembled(self, paths) -> list:
        """Trajectoires de toutes les prises ramenées sur la pièce comme le dessin."""
        from ..cam import reassemble
        cp = getattr(self.win, 'cam_panel', None)
        return reassemble.reassemble(self.win.canvas.doc, paths, cp.setup().operations) if cp is not None else paths

    def _setup_view_changed(self) -> None:
        src = self._model_source()
        self._setup_memory()[self.current_part()] = self.setup_view.currentData()
        if src is not None:
            self.view.clear_selection()
            self._show_model(src)
        self._sync_tabs(src)
        self.ops_list.fill()

    def _show_model(self, path: str) -> bool:
        self.volumes_shown = False
        return self._show_file_model(path)

    def _show_file_model(self, path: str) -> bool:
        """Charge (une fois par fichier et par date) et affiche le modèle 3D —
        posé comme le dessin, ou comme la prise choisie (face vers l'outil,
        corps seul)."""
        import os
        from ..io import model3d
        from .progress import Cancelled, run
        from ..core import placement3d as P3
        doc = self.win.canvas.doc
        pl = P3.of(doc)
        face, body = self.current_setup()
        own = P3.body_of(doc, body)                            # corps posé à part : sa pose, la plaque
        plate = getattr(doc, 'plate', None)
        key = (os.path.normcase(os.path.abspath(path)), os.path.getmtime(path), tuple(P3.to_dict(pl).values()),
               face, body, tuple(P3.to_dict(own).values()) if own is not None else None,
               (plate.x, plate.y, plate.width, plate.height) if plate is not None else None)   # centrée, au coin…
        if self.model is None or self._model_key != key:
            try:
                if (face, body) != ('', -1):
                    from ..cam import mill3d
                    m = run(self.win, tr('Vue 3D'), ready_model, mill3d.load_model, self.win.canvas.doc, path, face,
                            body)
                else:
                    m = run(self.win, tr('Vue 3D'), ready_model, model3d.load, path, pl)
            except Cancelled:
                self.info.setText(tr('Chargement annulé'))
                return False
            except Exception as ex:
                self.info.setText(tr('Modèle 3D illisible : {0}').format(ex))
                return False
            self.model, self._model_key = m, key
            self._body_names(path)                         # noms des corps retenus (pièce lue à l'instant)
            self.view.set_model(m)
        elif self.view.model is not self.model:
            self.view.set_model(self.model)
        cp = getattr(self.win, 'cam_panel', None)              # trajectoires calculées, sur la pièce
        paths = self._shown_paths(cp, partial=True)       # l'œil seul (pas marche/arrêt)
        if cp is not None and self.all_setups():              # toutes, recomposées sur la pièce
            paths = self._reassembled(paths)
        elif cp is not None and self.setup_view.count() > 1:   # celles de la prise montrée seulement
            from ..core import workspace as WS                 # (2D comprises : surfaces posées, dessin)
            doc = self.win.canvas.doc
            ops = {o.id: o for o in cp.setup().operations}
            face, body = self.current_setup()
            want = (WS.norm_face(doc, face, path, body), body)
            paths = [t for t in paths if WS.op_setup(ops.get(t.op_id), doc) == want]   # sans opération : dessin
        self.view.model_paths = paths
        self.player.load(self.view.model_paths)
        self.view.model_dz = self._top(self.model)
        self.view.stock_lines = self._stock_lines(self.model)
        self.view.fixture = self._fixture(self.model)
        self.view._dirty = True
        self.view.update()
        self.stale = False
        self._fill_setups(path)                            # noms des corps, une fois le modèle lu
        if (key[3], key[4]) != self.current_setup() and not getattr(self, '_reshowing', False):
            self._reshowing = True                         # prise disparue de la liste : celle qui la remplace
            try:
                return self._show_file_model(path)
            finally:
                self._reshowing = False
        self.info.setText(tr('Modèle 3D : {0}').format(self.model.summary())
                          + (' — ' + '; '.join(self.model.notes[:2]) if self.model.notes else '')
                          + self._outdated_note(cp))
        return True

    def _fill_bodies_menu(self, m=None) -> None:
        import numpy as np
        m = self.bodies_menu if m is None else m
        m.clear()
        model = self.view.model
        if model is None:
            m.addAction(tr('Aucun corps : pas de pièce 3D')).setEnabled(False)
            return
        counts = np.bincount(model.body_ids(), minlength=model.body_count())
        for b in range(model.body_count()):
            a = m.addAction(tr('{0} ({1} triangles)').format(model.body_name(b), int(counts[b])))
            a.setCheckable(True)
            a.setChecked(b not in self.view.hidden_bodies)
            a.toggled.connect(lambda on, k=b: self._body_shown(k, on))
        m.addSeparator()
        m.addAction(tr('Tout montrer'), self.show_all_bodies)
        m.addAction(tr('Convertir en volumes du dessin'), lambda: self.to_volumes())
        a = m.addAction(tr('Mécanismes et animation…'), lambda: self.mechanisms())
        a.setToolTip(tr('Contacts et liaisons entre les corps (glissière, pivot, appui…), mouvement libre de chacun, '
                        'animation'))
        a = m.addAction(tr('Couleur par corps'))
        a.setCheckable(True)
        a.setChecked(self.view.body_colors)
        a.toggled.connect(lambda on: self.set_body_colors(on))

    def to_volumes(self, show_report: bool = True) -> tuple[list, list]:
        """Corps montrés du modèle 3D → volumes du dessin (maillage réparé) ;
        rend (formes ajoutées, [(corps, raison)] des échecs)."""
        import numpy as np
        from ..core import solids as SO
        from ..core import watertight as WT
        if getattr(self, 'volumes_shown', False):        # volumes du dessin montrés : ils y sont déjà
            self._say(tr('En volumes : la pièce d\'un fichier 3D (STEP, STL, 3D XML) ; les volumes du dessin y sont '
                         'déjà'))
            return [], []
        model = self.view.model
        if model is None or not SO.available():
            return [], []
        bodies = model.body_ids()
        shapes, failed = [], []
        tool = getattr(self.win.canvas, 'current_tool_index', 0)
        for b in range(model.body_count()):
            if b in self.view.hidden_bodies:
                continue
            try:
                s = WT.to_solid(np.asarray(model.triangles)[bodies == b].astype(float), model.body_name(b))
            except SO.SolidError as ex:
                failed.append((model.body_name(b), str(ex)))
                continue
            shapes.append(SO.make_shape(s, tool))
        if shapes:
            self.win._add_items(shapes)
        if show_report:
            msg = tr('{0} corps converti(s) en volumes du dessin').format(len(shapes))
            if failed:
                msg += '\n\n' + tr('Non convertis (maillage du fichier impossible à fermer) :') + '\n' + \
                    '\n'.join(f'• {n} — {r}' for n, r in failed)
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, tr('Convertir en volumes'), msg)
        return shapes, failed

    def mechanisms(self, show: bool = True):
        """Fenêtre « Mécanismes » (non modale) ; rend la fenêtre."""
        from .mechanics_dialog import MechanicsDialog
        if self.view.model is None or self.view.model.body_count() < 2:
            self.info.setText(tr('Un seul corps : pas de mécanisme à repérer'))
            return None
        dlg = MechanicsDialog(self)
        if show:
            dlg.show()
        return dlg

    def animate(self):
        """Le bouton Animation : la fenêtre des mécanismes, l'animation lancée s'il y a un mouvement. Rend la fenêtre, None s'il
        n'y a pas plusieurs corps."""
        dlg = self._anim_dlg
        if dlg is None or not dlg.isVisible() or dlg.model is not self.view.model:
            if dlg is not None:
                dlg.close()                              # la pièce revient fermée
            dlg = self._anim_dlg = self.mechanisms()
        if dlg is None:
            return None
        dlg.raise_()
        if dlg.active():
            dlg.play.setChecked(True)
        return dlg

    def show_all_bodies(self) -> None:
        self.view.hidden_bodies = set()
        self.view._dirty = True
        self.view.update()
        self._sync_elements()                            # leurs cases dans la liste Éléments

    def _body_shown(self, b: int, on: bool) -> None:
        """Un corps montré ou masqué (menu Corps) : la vue, sa case dans la liste Éléments."""
        self.view.set_body_hidden(b, not on)
        self._sync_elements()
