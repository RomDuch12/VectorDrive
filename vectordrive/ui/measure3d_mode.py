"""Mode « Mesurer une distance (3D) » de la vue 3D (demande du 12/12 : « Permettre en 3d de mesurer distances entre
points de controle, lignes, courbes et faces (selectionnables à la souris) »).

Survol : l'élément sous la souris est surligné (point, ligne, courbe ou face) ; clic gauche : premier élément ; second
clic : second élément, la mesure est tracée dans la vue (trait entre les deux points les plus proches, étiquette) et
écrite dans le volet au-dessus de la vue et dans la barre d'état (distance, ΔX, ΔY, ΔZ, angle ou parallélisme) ; un
troisième clic recommence ; Échap ou clic droit quitte. Le volet (`MeasureBar`) porte les cases de ce qui s'accroche
(points, lignes, courbes, faces, dessin), « Copier » (la mesure en texte) et « Quitter ».

Ce qui se choisit (`build_scene`) : la pièce 3D montrée, les trajectoires montrées, et les contours du dessin
(calques visibles), que le mode trace lui-même dans le plan du dessin — Z 0 des trajectoires — puisque la vue 3D ne
les trace pas : leurs nœuds et leurs poignées hors courbe (points de contrôle), leurs segments droits (lignes), leurs
courbes (un cercle ou un arc de cercle ENTIER, une Bézier, un arc d'ellipse : `drawing_parts`) et le centre de leurs
arcs de cercle. Le tracé et le choix se contentent d'un échantillonnage grossier (`DRAW_TOL`) ; la mesure
rééchantillonne les seuls éléments choisis à `FINE_TOL` (`Measure3D.fine`), flèche écrite avec la mesure. Un dessin
trop gros (`MAX_DRAW_SEGS`, `MAX_DRAW_HARD`) n'offre que ses nœuds et ses segments droits, ou rien : le volet le dit.

Le mode est un mode de clic de la vue comme « Faces » et « Contours fermés » : y entrer met le choix de faces de
côté (rendu en le quittant), choisir un autre mode de clic le quitte (`set_mode`, `Panel3D._select_mode`).

Tout le calcul, du rayon de la souris au résultat, est dans `core.measure3d` (pur, essayé sans OpenGL) : ce module
ne fait que réunir ce que la vue montre, appeler `pick` et `distance`, écrire et tracer. Le volet de lecture copiée
d'un clic et l'ordre point, arête, face viennent de SolidCraft (voir l'en-tête de `core/measure3d.py`).
"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QCheckBox, QHBoxLayout, QLabel, QPushButton, QWidget

from ..core import measure3d as M
from ..i18n import tr

#: l'élément s'accroche à moins de tant de pixels de la souris
TOL_PX = 10.0
#: au-delà de tant de sommets, les trajectoires ne s'accrochent pas (le survol resterait fluide sans elles)
MAX_PATH_POINTS = 60_000
#: au-delà de tant de triangles, une face surlignée n'est que détourée
MAX_FILL = 3000
#: flèche (mm) de l'échantillonnage des courbes du dessin pour le TRACÉ et le choix à la souris (grossier, rapide)
DRAW_TOL = 0.02
#: flèche (mm) de l'échantillonnage des seuls éléments choisis, refait au moment de la mesure : la précision annoncée
FINE_TOL = 1e-4
#: au-delà de tant de segments, seuls les nœuds et les segments droits du dessin s'accrochent ; au-delà de
#: `MAX_DRAW_HARD`, rien — le volet le dit dans les deux cas
MAX_DRAW_SEGS = 40_000
MAX_DRAW_HARD = 120_000                                  # mesuré : 100 000 segments droits, scène faite en 0,75 s
#: au-delà de tant de points du dessin, ses nœuds ne sont pas tracés (ils s'accrochent toujours)
MAX_DRAW_DOTS = 4000
#: scène plus grande que cela (triangles, segments du dessin, points des trajectoires) : faite dans un fil de travail
#: en entrant dans le mode (`Measure3D.prime`)
PRIME_MIN = 20_000
#: couleurs : survol, premier élément, second élément, trait de la mesure, contours du dessin
HOVER, FIRST, SECOND, RULE, DRAWING = '#f08c00', '#1971c2', '#2f9e44', '#e03131', '#7048e8'


def fmt(v: float, decimals: int = 3) -> str:
    """Nombre à la française, sans zéros inutiles."""
    s = f'{v:.{decimals}f}'.rstrip('0').rstrip('.').replace('.', ',')
    return '0' if s in ('-0', '') else s


def element_name(el) -> str:
    """Ce qu'est l'élément, en clair."""
    if el.kind == M.POINT:
        return {'sommet': tr('sommet'), 'noeud': tr('nœud'), 'centre': tr('centre'), 'milieu': tr('milieu'),
                'poignee': tr('poignée')}.get(el.what, tr('point'))
    if el.kind == M.LINE:
        return tr('ligne du dessin') if el.what == 'dessin' else tr('ligne')
    if el.kind == M.CURVE:
        return tr('courbe du dessin') if el.what == 'dessin' else tr('courbe')
    if el.plane() is not None:
        return tr('face plane')
    sh = el.shape()
    kind = getattr(sh, 'kind', None)
    if kind in ('cone', 'tore'):
        return tr('face conique') if kind == 'cone' else tr('face torique')
    return tr('face cylindrique') if kind == 'cylindre' else tr('face sphérique') if kind == 'sphere' else tr('face')


def _xyz(v) -> str:
    return '({0} ; {1} ; {2})'.format(*(fmt(float(x), 4) for x in v))


def shape_text(el) -> str:
    """Ce que la forme d'une face dit de plus (`core.shape3d`) : la normale d'un plan ; le diamètre, l'axe, la
    longueur, l'aire vraie d'un cylindre ; le diamètre, le centre, l'aire vraie d'une sphère ; le sommet, l'axe, le
    demi-angle, les diamètres aux bouts d'un cône ; le centre, l'axe, les deux rayons d'un tore ; '' sinon."""
    sh = el.shape() if el.kind == M.FACE else None
    kind = getattr(sh, 'kind', None)
    if kind == 'plan':
        return tr('normale {0}').format(_xyz(sh.axis))
    if kind == 'cylindre':
        return tr('Ø {0} mm (R {1}), axe {2} par {3}, longueur {4} mm, aire vraie {5} mm²').format(
            fmt(sh.diameter, 4), fmt(sh.radius, 4), _xyz(sh.axis), _xyz(sh.centre), fmt(sh.length),
            fmt(sh.true_area, 2))
    if kind == 'sphere':
        return tr('Ø {0} mm (R {1}), centre {2}, aire vraie {3} mm²').format(
            fmt(sh.diameter, 4), fmt(sh.radius, 4), _xyz(sh.centre), fmt(sh.true_area, 2))
    if kind == 'cone':                                    # demi-angle, angle au sommet (fraisure à 90°), Ø aux bouts
        h = math.degrees(sh.half_angle)
        text = tr('sommet {0}, axe {1}, demi-angle {2}° (angle au sommet {3}°), Ø {4} à {5} mm, longueur {6} mm, '
                  'aire vraie {7} mm²').format(
            _xyz(sh.apex), _xyz(sh.axis), fmt(h, 4), fmt(2 * h, 4), fmt(2 * sh.extra.get('r_min', 0.0), 4),
            fmt(2 * sh.extra.get('r_max', 0.0), 4), fmt(sh.length), fmt(sh.true_area, 2))
        if sh.extra.get('une_rangee'):                    # une rangée de facettes : un congé, une bande de sphère aussi
            text += tr(' ; une seule rangée de facettes : chanfrein, congé ou bande de sphère, le maillage ne dit pas '
                       'lequel')
        return text
    if kind == 'tore':
        return tr('centre {0}, axe {1}, grand rayon {2} mm, petit rayon {3} mm (Ø {4}), aire vraie {5} mm²').format(
            _xyz(sh.centre), _xyz(sh.axis), fmt(sh.radius, 4), fmt(sh.minor, 4), fmt(2 * sh.minor, 4),
            fmt(sh.true_area, 2))
    return ''


def face_element(view, f: int):
    """La face `f` du modèle de la vue en élément à mesurer (sélecteur F3 : rectangle, faces reprises), placée
    comme montrée (corps déplacé) et sa forme posée comme au clic : la nature du STEP (`core.shape3d.from_kind`),
    sinon reconnue sur ses triangles."""
    from ..core import shape3d
    m = view.model
    idx = np.flatnonzero(np.asarray(m.face_ids()) == int(f))
    tris = np.asarray(m.triangles, dtype=np.float64).reshape(-1, 3, 3)[idx]
    kinds = list(getattr(m, 'face_kinds', None) or [])
    kind = kinds[f] if 0 <= f < len(kinds) else None
    moves = getattr(view, 'body_moves', None) or {}
    if len(idx) and moves:
        b = int(np.asarray(m.body_ids())[idx[0]])
        if b in moves:
            R, t = (np.asarray(x, dtype=np.float64) for x in moves[b])
            tris = tris @ R.T + t.reshape(3)
            kind = shape3d.placed_kinds([kind], [b], moves)[0]
    el = M.face(tris, 'face', ('face', int(f)))
    if kind and kind.get('genre') and not el.is_empty():
        el._shape = shape3d.from_kind(el.tris, kind)
    return el


def element_text(el) -> str:
    """L'élément et sa grandeur : la position d'un point, la longueur d'une ligne ou d'une courbe, l'aire d'une face."""
    name = element_name(el)
    if el.kind == M.POINT and not el.is_empty():
        p = el.pts[0]
        return tr('{0} (X {1}  Y {2}  Z {3})').format(name, fmt(p[0]), fmt(p[1]), fmt(p[2]))
    if el.kind in (M.LINE, M.CURVE):
        return tr('{0} (longueur {1} mm)').format(name, fmt(el.length()))
    if el.kind == M.FACE:
        more = shape_text(el)
        if more:
            return tr('{0} ({1} mm² ; {2})').format(name, fmt(el.area(), 2), more)
        return tr('{0} ({1} mm²)').format(name, fmt(el.area(), 2))
    return name


def measure_lines(m, a=None, b=None, draw_tol: float | None = None) -> list:
    """La mesure en lignes de texte : distance et écarts (séparés par des points-virgules : la virgule est la
    décimale), angle ou parallélisme, les deux éléments, et la flèche de l'échantillonnage si l'un d'eux est une
    courbe du dessin (`draw_tol`)."""
    if m is None or not m.ok:
        return [tr('Mesure impossible : un élément est vide')]
    out = [tr('Distance {0} mm (ΔX {1} ; ΔY {2} ; ΔZ {3})').format(fmt(m.distance), fmt(m.dx), fmt(m.dy), fmt(m.dz))]
    if m.parallel and tuple(m.supports) == ('axe', 'axe'):
        out.append(tr('Axes parallèles ; entraxe {0} mm').format(fmt(m.gap)))
    elif m.parallel and 'axe' in tuple(m.supports) and 'plan' in tuple(m.supports):
        out.append(tr('Axe parallèle au plan ; écart {0} mm').format(fmt(m.gap)))
    elif m.parallel:
        out.append(tr('Parallèles ; écart {0} mm').format(fmt(m.gap)))
    elif m.angle is not None:
        out.append(tr('Angle {0}°').format(fmt(m.angle)))
    if getattr(m, 'centres', None) is not None:
        out.append(tr('Entre centres {0} mm').format(fmt(m.centres)))
    if getattr(m, 'true_surface', False):
        out.append(tr('Distance prise sur les surfaces vraies (cylindre, sphère), pas sur leurs facettes'))
    if a is not None and b is not None:
        out.append(tr('De : {0}').format(element_text(a)))
        out.append(tr('À : {0}').format(element_text(b)))
        if draw_tol and any(e.kind == M.CURVE and e.what == 'dessin' for e in (a, b)):
            out.append(tr('Courbe du dessin échantillonnée : flèche {0} mm au plus').format(fmt(draw_tol, 4)))
    return out


def path_polylines(view) -> list:
    """Les trajectoires montrées, en polylignes (k, 3) du repère affiché ; aucune si elles sont masquées, trop
    nombreuses (`MAX_PATH_POINTS`) ou si le relief est exagéré (les distances y seraient fausses)."""
    if not view.show_paths or (view.model is None and (view.relief is None or abs(view.exag - 1.0) > 1e-9)):
        return []
    view._points()                                       # sommets des trajectoires, calculés s'ils ne le sont pas
    arr = view._path_arr
    if arr is None or not len(arr) or len(arr) > MAX_PATH_POINTS:
        return []
    return [np.asarray(arr[f:f + n, :3], dtype=np.float64) for f, n, i, rapid in view._path_meta
            if n >= 2 and i not in view.hidden_paths and (view.show_rapids or not rapid)]


def drawing_contours(doc, owners: list | None = None) -> list:
    """Les contours du dessin montré : [(contour `core.geom.Contour`, poignées offertes ?)] des objets visibles des
    calques visibles — les formes avec leurs poignées, les textes par leur tracé sans poignées ; sans les plaques de
    reprise et les programmes posés, ni les calques d'une surface 2D posée (repère d'une autre prise). `owners`
    (une liste) : y sont ajoutés, dans le même ordre, (objet du dessin, rang du contour dans l'objet)."""
    if doc is None:
        return []
    import dataclasses

    from ..cam.fixture import is_view_layer
    from ..core import surface2d
    from ..core.document import Shape, Text
    keep = [L for L in doc.layers if not is_view_layer(L) and surface2d.of_layer(L) is None]
    shown = doc if len(keep) == len(doc.layers) else dataclasses.replace(doc, layers=keep)
    out = []
    for leaf in shown.iter_leaves(visible_only=True):
        path = leaf.path if isinstance(leaf, Shape) else (leaf.outline if isinstance(leaf, Text) else None)
        if path and path.contours:
            got = [(c, isinstance(leaf, Shape)) for c in path.contours if c.segments]
            out += got
            if owners is not None:                       # sélecteur 3D : (objet du dessin, rang) de chacun
                owners += [(leaf, j) for j in range(len(got))]
    return out


def true_arc(s):
    """(centre, rayon, angle de départ en degrés, balayage signé en degrés) si le segment `s` EST un arc de cercle,
    sinon None. `Conic.circle_params` admet un écart de forme (ARC_SHAPE_TOL : poids arrondi des fichiers) ;
    la mesure ne réunit en arc entier que les coniques exactes. Ici la conique elle-même
    est vérifiée : son poids vaut (demi-corde) / |p0 p1|, et ses points à t = 0,25 ; 0,5 ; 0,75 sont au rayon du
    centre, à 1e-9 près en relatif."""
    arc = s.circle_params() if hasattr(s, 'circle_params') else None
    if arc is None:
        return None
    (cx, cy), r = arc[0], arc[1]
    (x0, y0), (x1, y1), (x2, y2) = s.p0, s.p1, s.p2
    leg = math.hypot(x1 - x0, y1 - y0)
    if not (r > 0.0 and leg > 0.0) or abs(s.w - math.hypot(x2 - x0, y2 - y0) / 2.0 / leg) > 1e-9:
        return None
    for t in (0.25, 0.5, 0.75):
        x, y = s.point(t)
        if abs(math.hypot(x - cx, y - cy) - r) > 1e-9 * r:
            return None
    return arc


def drawing_parts(contours: list) -> list:
    """Les contours du dessin en parties mesurables : [(nature, rang du contour, segments, arc)] — 'L' un segment
    droit ; 'A' un arc de cercle ENTIER, fait des coniques consécutives d'un même contour qui ont même centre, même
    rayon et même sens (un cercle : ses quatre quarts ; un arc de 200° : ses trois morceaux), `arc` = (centre,
    rayon, angle de départ en degrés, balayage signé en degrés) ; 'C' une autre courbe (Bézier, arc d'ellipse)."""
    out = []
    for n, (c, _handles) in enumerate(contours):
        last = None                                      # la partie 'A' en cours de ce contour
        for s in c.segments:
            if s.kind == 'L':
                out.append(('L', n, [s], None))
                last = None
                continue
            arc = true_arc(s)
            if arc is None:
                out.append(('C', n, [s], None))
                last = None
                continue
            (cx, cy), r, a0, sw = arc
            if last is not None:
                (px, py), pr, pa0, psw = last[3]
                eps = 1e-6 * max(1.0, r)
                if abs(px - cx) <= eps and abs(py - cy) <= eps and abs(pr - r) <= eps and psw * sw > 0 \
                        and abs(psw + sw) <= 360.0 + 1e-6 and abs(((pa0 + psw - a0 + 180.0) % 360.0) - 180.0) < 1e-4:
                    last = ('A', n, last[2] + [s], ((px, py), pr, pa0, psw + sw))
                    out[-1] = last
                    continue
            last = ('A', n, [s], ((cx, cy), r, a0, sw))
            out.append(last)
    return out


def part_points(part, tol: float) -> np.ndarray:
    """Les points (k, 2) d'une partie du dessin (`drawing_parts`) échantillonnée à la flèche `tol` (mm) : un arc de
    cercle par ses angles (numpy), une autre courbe par `Segment.flatten`, un segment droit par ses deux bouts."""
    kind, _n, segs, arc = part
    if kind == 'A':
        (cx, cy), r, a0, sw = arc
        step = 2.0 * np.arccos(max(-1.0, 1.0 - tol / r)) if r > tol else np.pi / 2
        k = max(2, int(np.ceil(abs(np.radians(sw)) / max(step, 1e-9))))
        a = np.radians(a0 + sw * np.linspace(0.0, 1.0, k + 1))
        p = np.c_[cx + r * np.cos(a), cy + r * np.sin(a)]
        p[0], p[-1] = segs[0].start, segs[-1].end        # les bouts exacts
        return p
    s = segs[0]
    return np.asarray([s.start] + (list(s.flatten(tol)) if kind == 'C' else [s.end]), dtype=np.float64).reshape(-1, 2)


def add_drawing(sc: M.Scene, contours: list, z: float = 0.0):
    """Les contours du dessin (`drawing_contours`) ajoutés à la scène, à la hauteur `z` : chaque segment droit une
    ligne, chaque arc de cercle entier et chaque autre segment courbe une courbe (échantillonnée à `DRAW_TOL` pour
    le tracé et le choix ; la mesure rééchantillonne l'élément choisi : `Measure3D.fine`), les nœuds et les
    poignées hors courbe en points, le centre de chaque arc de cercle. Décidé avant d'échantillonner, sur le seul
    nombre de segments : au-delà de `MAX_DRAW_SEGS`, les nœuds et les segments droits seulement ; au-delà de
    `MAX_DRAW_HARD`, rien. Rend (polylignes (k, 3) à tracer, {id(élément): partie}, nombre de segments, ce qui
    est offert : 'tout', 'droits' ou 'rien')."""
    nseg = sum(len(c.segments) for c, _h in contours)
    if not nseg or nseg > MAX_DRAW_HARD:
        return [], {}, nseg, 'rien'
    curves = nseg <= MAX_DRAW_SEGS

    def lift(pts):
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
        return np.c_[p, np.full(len(p), float(z))]

    lines, src, seen = [], {}, set()
    z = float(z)
    finite, array, Element = math.isfinite, np.array, M.Element

    def dot(q, what, ref) -> None:
        x, y = float(q[0]), float(q[1])
        key = (round(x, 6), round(y, 6), what == 'poignee')
        if key not in seen and finite(x) and finite(y):
            seen.add(key)
            sc.point_els.append(Element(M.POINT, array([[x, y, z]]), what=what, ref=ref))

    for n, (c, _handles) in enumerate(contours):
        ref = ('dessin', n)
        for q in c.nodes():
            dot(q, 'noeud', ref)
    for part in drawing_parts(contours):
        kind, n, segs, arc = part
        ref = ('dessin', n)
        if kind == 'L':                                  # le cas de masse : sans détour, deux points
            (x0, y0), (x1, y1) = segs[0].start, segs[0].end
            if finite(x0) and finite(y0) and finite(x1) and finite(y1):
                p = array([[x0, y0, z], [x1, y1, z]], dtype=np.float64)
                sc.curve_els.append(Element(M.LINE, p, what='dessin', ref=ref))
                lines.append(p)
            continue
        if not curves:
            continue
        p = lift(part_points(part, DRAW_TOL))
        if len(p) < 2 or not np.isfinite(p).all():
            continue
        el = Element(M.CURVE, p, what='dessin', ref=ref)
        sc.curve_els.append(el)
        src[id(el)] = part
        lines.append(p)
        if contours[n][1]:
            for s in segs:
                for q in s.controls()[1:-1]:
                    dot(q, 'poignee', ref)
        if arc is not None:
            dot(arc[0], 'centre', ref)
    sc._cache = None
    return lines, src, nseg, 'tout' if curves else 'droits'


def doc_signature(doc) -> tuple:
    """Change dès que ce que le dessin montre change : par calque, sa visibilité et, pour chaque objet (groupes
    dépliés), son identité et sa visibilité."""
    def walk(items):
        h = 0
        for it in items:
            h = hash((h, id(it), bool(getattr(it, 'visible', True))))
            ch = getattr(it, 'children', None)
            if ch:
                h = hash((h, walk(ch)))
        return h
    return tuple((id(L), bool(L.visible), len(L.items), walk(L.items)) for L in doc.layers)


def polygon(xy) -> QPolygonF:
    """Un `QPolygonF` rempli d'un bloc depuis un tableau numpy (k, 2), sans objet Python par point."""
    xy = np.ascontiguousarray(xy, dtype=np.float64)
    poly = QPolygonF()
    poly.resize(len(xy))
    if len(xy):
        try:
            import shiboken6
            buf = shiboken6.VoidPtr(shiboken6.getCppPointer(poly.data())[0], 16 * len(xy), True)
            np.frombuffer(buf, dtype=np.float64).reshape(-1, 2)[:] = xy
        except Exception:                                # liaison Qt sans accès direct : point par point
            return QPolygonF([QPointF(x, y) for x, y in xy.tolist()])
    return poly


def build_scene(view, doc=None):
    """Ce que la vue 3D montre et qu'un clic peut désigner : la pièce (faces, arêtes, sommets, centres, milieux —
    corps masqués ou déplacés tels qu'à l'écran, rien au-dessus du plan de coupe), les trajectoires montrées
    (courbes et nœuds) et, si `doc` est donné, les contours du dessin dans le plan du dessin (Z 0 des trajectoires :
    le dessus de la pièce 3D, la surface de la matière). Rend (scène, ce que rend `add_drawing`)."""
    return scene_of(scene_parts(view, doc))


def scene_parts(view, doc=None) -> dict:
    """Ce que `build_scene` lit de la vue et du dessin, dans le fil de l'interface : la pièce montrée (tableaux,
    natures des faces, coupe), les trajectoires montrées, les contours du dessin et leur hauteur ; `scene_of` en fait
    la scène — un calcul seul, qui peut tourner dans un fil de travail (`Measure3D.prime`)."""
    parts = {'model': None, 'paths': path_polylines(view), 'drawing': None}
    if view.model is not None and view.shown('matiere'):
        shown, keep = view.shown_model()
        tris = np.asarray(shown.triangles, dtype=np.float64).reshape(-1, 3, 3)
        fo = np.asarray(view.model.face_ids())
        fo = fo if keep is None else fo[np.asarray(keep)]
        segs = np.asarray(shown.segments, dtype=np.float64).reshape(-1, 2, 3)
        if view.clip is not None and len(tris):
            low = tris[:, :, 2].min(axis=1) <= view.clip
            tris, fo = tris[low], fo[low]
        if view.clip is not None and len(segs):
            segs = segs[segs[:, :, 2].min(axis=1) <= view.clip]
        # un STEP donne ses vraies arêtes ; un maillage (STL, volumes) : un côté droit est séparé de l'arrondi qui suit
        exact = bool(getattr(view.model, 'face_kinds', None))
        kinds = None
        if exact:                                         # natures des faces (STEP), placées comme les corps montrés
            from ..core import shape3d
            fb = np.zeros(view.model.face_count(), dtype=np.int64)
            fb[np.asarray(view.model.face_ids())] = np.asarray(view.model.body_ids())
            kinds = shape3d.placed_kinds(view.model.face_kinds, fb, view.body_moves)
        parts['model'] = (tris, fo, segs, None if exact else M.LEN_RATIO, kinds, view.clip)
    if doc is not None:
        z = float(view.model_dz) if view.model is not None else 0.0
        if view.clip is None or z <= view.clip:
            parts['drawing'] = (drawing_contours(doc), z)
    return parts


def scene_weight(parts: dict) -> int:
    """La taille de la scène à faire : triangles de la pièce, plus segments du dessin et points des trajectoires."""
    n = len(parts['model'][0]) if parts['model'] is not None else 0
    n += sum(len(p) for p in parts['paths'])
    if parts['drawing'] is not None:
        n += sum(len(c.segments) for c, _h in parts['drawing'][0])
    return n


def scene_of(parts: dict):
    """La scène de `scene_parts` (calcul seul, sans la vue ni l'interface) : rend (scène, ce que rend
    `add_drawing`)."""
    sc = M.Scene()
    if parts['model'] is not None:
        tris, fo, segs, ratio, kinds, clip = parts['model']
        sc = M.Scene.from_model(tris, fo, segs, ratio=ratio, kinds=kinds)
        if clip is not None:                             # le haut d'une arête coupée : pas un point à viser
            sc.point_els = [e for e in sc.point_els if e.pts[0][2] <= clip]
    for pts in parts['paths']:
        sc.add_curve(pts, 'parcours')
    drawn = ([], {}, 0, 'rien')
    if parts['drawing'] is not None:
        drawn = add_drawing(sc, *parts['drawing'])
    sc.arrays()                                          # ce que le premier survol ou clic demande : fait ici aussi
    sc.spheres()
    return sc, drawn


def _safe(fn):
    """Une erreur de la mesure ne remonte jamais dans un gestionnaire de souris, de clavier ou de tracé de la vue :
    elle est écrite au journal, la vue continue."""
    import functools

    @functools.wraps(fn)
    def run(self, *args, **kw):
        try:
            return fn(self, *args, **kw)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('mesure 3D : %s', fn.__name__)
            return None
    return run


class Measure3D:
    """Le mode en cours sur une vue 3D : ce qui est survolé, les deux éléments choisis, la mesure."""

    def __init__(self, panel, view):
        self.panel, self.view = panel, view
        self.kinds = set(M.KINDS)                        # ce qui s'accroche (cases du volet)
        self.drawing = True                              # les contours du dessin s'accrochent (case « Dessin »)
        self.hovered = self.first = self.second = None   # `core.measure3d.Hit`
        self.result = None                               # `core.measure3d.Measure`
        self.draw_tol = None                             # flèche (mm) des courbes du dessin mesurées ; None : aucune
        self.draw_note = ''                              # dessin trop gros : ce que le volet en dit
        self._scene, self._key = None, None
        self._priming = False                            # `prime` : la scène se fait dans un fil de travail
        self._draw_lines: list = []                      # polylignes (k, 3) du dessin, à tracer
        self._draw_src: dict = {}                        # id(élément du dessin) → sa partie (`drawing_parts`)
        self._draw_screen = (None, [], None)             # (caméra, polygones à l'écran, points) : gardés
        self._outlines: dict = {}

    # --- candidats ----------------------------------------------------------------------------------------------------
    def doc(self):
        """Le dessin de la fenêtre (None : pas de fenêtre, ou case « Dessin » décochée)."""
        canvas = getattr(getattr(self.panel, 'win', None), 'canvas', None)
        return getattr(canvas, 'doc', None) if self.drawing else None

    def _scene_key(self) -> tuple:
        v = self.view
        moves = tuple((b, np.asarray(R).tobytes(), np.asarray(t).tobytes())
                      for b, (R, t) in sorted(v.body_moves.items()))
        paths = tuple(id(tp) for tp in v.drawn_paths()) if v.show_paths else ()
        doc = self.doc()
        sig = getattr(getattr(self.panel, 'win', None), 'history_signature', None)
        drawing = (id(doc), doc_signature(doc), sig() if callable(sig) else ()) if doc is not None else None
        return (id(v.model), id(v.relief), tuple(sorted(v.hidden_bodies)), moves, v.clip, v.analysis,
                v.shown('matiere'), paths, tuple(sorted(v.hidden_paths)), bool(v.show_rapids), v.model_dz, v.exag,
                drawing)

    @staticmethod
    def _drawn(hit) -> bool:
        """L'élément désigné vient-il du dessin ?"""
        ref = hit.element.ref if hit is not None else None
        return bool(ref) and ref[0] == 'dessin'

    def scene(self, built=None) -> M.Scene:
        """Les candidats, refaits quand ce que la vue montre change : le survol est alors oublié (son élément n'est
        plus un candidat) ; une autre pièce, ou le dessin changé (objet déplacé, masqué, ajouté, annulation, case
        « Dessin ») quand la mesure porte sur lui : la mesure en cours aussi, et le volet le dit (`reset`).
        `built` : (clé, ce que rend `build_scene`) déjà fait (`prime`), pris s'il est de la même clé. Pendant `prime`
        (une image, un survol dans la boucle d'attente) : rien n'est refait ici, la scène d'avant (ou vide) sert."""
        if self._priming and built is None:
            return self._scene if self._scene is not None else M.Scene()
        key = self._scene_key()
        if key != self._key:
            old = self._key
            self._key, self._outlines, self.hovered = key, {}, None
            self._scene, (self._draw_lines, self._draw_src, nseg, offered) = (
                built[1] if built is not None and built[0] == key else build_scene(self.view, self.doc()))
            self._draw_screen = (None, [], None)
            self.draw_note = '' if offered == 'tout' or not nseg else (
                tr('Dessin trop gros ({0} segments, limite {1}) : seuls ses nœuds et ses segments droits s’accrochent')
                .format(nseg, MAX_DRAW_SEGS) if offered == 'droits' else
                tr('Dessin trop gros pour être accroché ici : {0} segments, limite {1}').format(nseg, MAX_DRAW_HARD))
            if old is not None and (key[:2] != old[:2] or (key[-1] != old[-1] and (
                    self._drawn(self.first) or self._drawn(self.second)))):
                self.reset()
            elif old is not None and self.first is None:
                self.show_state()                        # la consigne suit (dessin trop gros, plus rien à mesurer)
        return self._scene

    @_safe
    def prime(self) -> None:
        """Les candidats d'une grande scène (`PRIME_MIN` : pièce de 300 000 triangles, assemblage STEP de 60 corps
        et son dessin de dessus) faits en entrant dans le mode, dans un fil de travail (`progress.run` : avancement,
        Annuler), au lieu du premier survol dans le fil de l'interface (15/12 : 0,5 à 1 s de gel). Ce qui se lit de
        la vue et du dessin est lu ici (`scene_parts`), la scène se fait à côté (`scene_of`) ; annulé, en erreur
        (journal, `_safe` : le mode est pris quand même), ou la vue changée entre-temps : faite au premier besoin,
        comme avant. Pendant le calcul (`_priming`), une image ou un survol ne refait pas la scène dans le fil de
        l'interface (relecture du 15/12 : 13 s de gel, la scène faite deux fois)."""
        win = getattr(self.panel, 'win', None)
        key = self._scene_key()
        if win is None or key == self._key:
            return
        parts = scene_parts(self.view, self.doc())
        if scene_weight(parts) < PRIME_MIN:              # petite scène : tout de suite, sans fil ni curseur d'attente
            self.scene((key, scene_of(parts)))
            return
        from .progress import Cancelled, run
        self._priming = True
        try:
            built = run(win, tr('Mesurer une distance (3D)'), scene_of, parts)
        except Cancelled:
            return
        finally:
            self._priming = False
        if self._scene_key() == key:                     # la vue a changé pendant le calcul : résultat périmé, laissé
            self.scene((key, built))

    def fine(self, el):
        """L'élément du dessin `el` rééchantillonné à `FINE_TOL` pour la mesure (le tracé et le choix se contentent
        de `DRAW_TOL`) : la distance affichée est à la précision annoncée quel que soit le dessin. Un autre élément,
        ou un segment droit (exact) : lui-même."""
        part = self._draw_src.get(id(el))
        if part is None or part[0] == 'L' or el.is_empty():
            return el
        p = part_points(part, FINE_TOL / 2.0)            # deux courbes en jeu : l'erreur reste sous `FINE_TOL`
        return M.Element(M.CURVE, np.c_[p, np.full(len(p), float(el.pts[0][2]))], what='dessin', ref=el.ref)

    def reset(self) -> None:
        """La mesure remise à zéro (autre pièce, autre relief) : plus d'élément survolé ni choisi, plus de résultat —
        donc plus rien de l'ancienne pièce n'est gardé ni tracé —, le volet et « Copier » suivent."""
        self.hovered = self.first = self.second = self.result = None
        self._outlines, self.draw_tol = {}, None
        self.show_state()
        self.view.update()

    def changed(self) -> None:
        """La vue montre autre chose (`View3D.set_model`, `set_relief`) : candidats à refaire, mesure oubliée."""
        self._scene, self._key = None, None
        self._draw_lines, self._draw_screen = [], (None, [], None)
        try:
            self.reset()
        except Exception:                                # la vue doit montrer sa pièce quoi qu'il arrive à la mesure
            import logging
            logging.getLogger(__name__).exception('mesure 3D : candidats de la nouvelle pièce')
            self.hovered = self.first = self.second = self.result = None
            self.quit()

    def hit_at(self, pos):
        """L'élément sous le point `pos` de la vue (`core.measure3d.Hit`), ou None."""
        v = self.view
        ray = v.ray_at(pos)
        if ray is None:
            return None
        side = v.ray_at(QPointF(pos.x() + 1.0, pos.y()))  # le rayon du pixel voisin : la taille d'un pixel
        scale = (0.0, 1e-3) if side is None else (float(np.linalg.norm(side[0] - ray[0])),
                                                  float(np.linalg.norm(side[1] - ray[1])))
        return M.pick(ray[0], ray[1], self.scene(), tol_px=TOL_PX, scale=scale, kinds=self.kinds,
                      through=v.display == 'filaire')

    # --- souris et clavier --------------------------------------------------------------------------------------------
    @_safe
    def hover(self, pos):
        """Survol : l'élément sous la souris surligné. Rend l'élément désigné ou None."""
        old = self.hovered
        hit = self.hit_at(pos)
        self.hovered = hit
        if (hit.element if hit else None) is not (old.element if old else None):
            self.view.update()
        return hit

    @_safe
    def click(self, pos):
        """Clic gauche : le premier élément, puis le second (la mesure est faite) ; le troisième recommence. Un clic
        dans le vide ne change rien. Une courbe du dessin est rééchantillonnée finement à cet instant (`fine`).
        Rend l'élément désigné ou None."""
        hit = self.hit_at(pos)
        if hit is None:
            return None
        hit.element = self.fine(hit.element)
        if self.first is None or self.second is not None:
            self.first, self.second, self.result = hit, None, None
        else:
            self.second = hit
            self.result = M.distance(self.first.element, self.second.element)
        curved = any(self._drawn(h) and h.element.kind == M.CURVE for h in (self.first, self.second))
        self.draw_tol = FINE_TOL if curved else None
        self.show_state()
        self.view.update()
        return hit

    @_safe
    def released(self, pos, button) -> None:
        """Bouton relâché sans avoir glissé : gauche choisit, droit quitte le mode."""
        if button == Qt.MouseButton.LeftButton:
            self.click(pos)
        elif button == Qt.MouseButton.RightButton:
            self.quit()

    @_safe
    def key(self, ev) -> bool:
        """Touche dans la vue : Échap quitte le mode (vrai : la touche est prise)."""
        if ev.key() == Qt.Key.Key_Escape:
            self.quit()
            return True
        return False

    def quit(self) -> None:
        self.panel.measure_distance(False)

    def set_kinds(self, kinds) -> None:
        """Ce qui s'accroche : les natures de `core.measure3d.KINDS` gardées."""
        self.kinds = {k for k in kinds if k in M.KINDS}
        self.hovered = None
        self.view.update()

    def set_drawing(self, on: bool) -> None:
        """Les contours du dessin s'accrochent (et sont tracés) ou non."""
        self.drawing = bool(on)
        self.hovered = None
        self.scene()                                     # refaite : une mesure qui portait sur le dessin est oubliée
        self.show_state()
        self.view.update()

    # --- textes -------------------------------------------------------------------------------------------------------
    def lines(self) -> list:
        """Ce que dit le volet : la consigne, le premier élément, ou la mesure."""
        sc = self.scene()
        note = [self.draw_note] if self.draw_note else []
        if self.first is None and sc.is_empty():
            return [tr('Rien à mesurer dans cette vue : montrer une pièce 3D (STEP, STL, volumes), des trajectoires '
                       'ou un dessin')] + note
        if self.first is None:
            return [tr('Cliquer le premier élément : point, ligne, courbe ou face (Échap ou clic droit : '
                       'quitter)')] + note
        if self.second is None:
            return [tr('Premier élément : {0} — cliquer le second').format(element_text(self.first.element))]
        return measure_lines(self.result, self.first.element, self.second.element, self.draw_tol)

    def text(self) -> str:
        """La mesure en texte (à copier) ; '' tant qu'il n'y en a pas."""
        return '\n'.join(self.lines()) if self.second is not None else ''

    def show_state(self) -> None:
        """Le volet et la barre d'état suivent."""
        lines = self.lines()
        bar = getattr(self.panel, 'measure_bar', None)
        if bar is not None:
            bar.set_text(' — '.join(lines[:2]), '\n'.join(lines), bool(self.text()))
        sb = getattr(getattr(self.panel, 'win', None), 'statusBar', None)
        if callable(sb):
            sb().showMessage(' — '.join(lines[:2]), 15000)

    # --- tracé --------------------------------------------------------------------------------------------------------
    def _outline(self, el) -> list:
        loops = self._outlines.get(id(el))
        if loops is None:
            from ..core import faces3d
            loops = self._outlines[id(el)] = faces3d.boundary_loops(el.tris)
        return loops

    def _drawing_on_screen(self, m, screen):
        """Les contours du dessin à l'écran (polygones, points des nœuds et poignées) : refaits quand la caméra
        bouge seulement."""
        cam = m.tobytes()
        if self._draw_screen[0] != cam:
            sizes = np.array([len(line) for line in self._draw_lines], dtype=np.int64)
            xy, ok = screen(np.concatenate(self._draw_lines))        # tout le dessin projeté d'un bloc
            starts = np.r_[0, np.cumsum(sizes)[:-1]]
            whole = np.logical_and.reduceat(ok, starts)              # polylignes entièrement devant l'œil
            polys = [polygon(xy[s:s + k]) for s, k, w in zip(starts.tolist(), sizes.tolist(), whole.tolist()) if w]
            dots = None
            pts = [e.pts[0] for e in self._scene.point_els if e.ref and e.ref[0] == 'dessin'] if polys else []
            if 0 < len(pts) <= MAX_DRAW_DOTS:
                xy, ok = screen(np.array(pts))
                dots = polygon(xy[ok])
            self._draw_screen = (cam, polys, dots)
        return self._draw_screen[1], self._draw_screen[2]

    @_safe
    def paint(self, p: QPainter) -> None:
        """Par-dessus la vue : les contours du dessin (qu'elle ne trace pas), les éléments survolé et choisis
        surlignés, le trait de la mesure et son étiquette."""
        v = self.view
        if v.width() <= 0 or v.height() <= 0:
            return
        self.scene()                                     # autre pièce depuis le dernier survol : rien de périmé
        m = np.array(v.camera().data(), dtype=np.float64).reshape(4, 4)
        W, H = v.width(), v.height()

        def screen(pts):
            pts = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
            h = np.c_[pts, np.ones(len(pts))] @ m
            ok = h[:, 3] > 1e-9
            w = np.where(ok, h[:, 3], 1.0)
            return np.c_[(h[:, 0] / w + 1.0) * 0.5 * W, (1.0 - h[:, 1] / w) * 0.5 * H], ok

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._draw_lines:
            polys, dots = self._drawing_on_screen(m, screen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(DRAWING), 1.2))
            for poly in polys:
                p.drawPolyline(poly)
            if dots is not None:
                p.setPen(QPen(QColor(DRAWING), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawPoints(dots)
        chosen = [h.element for h in (self.first, self.second) if h is not None]
        marks = [(self.hovered, HOVER)] if self.hovered is not None and self.hovered.element not in chosen else []
        for hit, color in marks + [(self.first, FIRST), (self.second, SECOND)]:
            if hit is not None:
                self._paint_element(p, hit.element, QColor(color), screen)
        r = self.result
        if r is not None and r.ok and self.second is not None:
            xy, ok = screen(np.array([r.pa, r.pb]))
            if ok.all():
                a, b = QPointF(*xy[0]), QPointF(*xy[1])
                p.setPen(QPen(QColor(RULE), 2.0))
                p.drawLine(a, b)
                p.setBrush(QColor(RULE))
                for q in (a, b):
                    p.drawEllipse(q, 3.5, 3.5)
                label = tr('{0} mm').format(fmt(r.distance))
                fm = p.fontMetrics()
                box = QRectF(0, 0, fm.horizontalAdvance(label) + 10, fm.height() + 4)
                box.moveCenter(QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2 - fm.height()))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 225))
                p.drawRoundedRect(box, 3, 3)
                p.setPen(QColor(RULE))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
        p.restore()

    def _paint_element(self, p: QPainter, el, color: QColor, screen) -> None:
        if el.is_empty():
            return
        p.setBrush(Qt.BrushStyle.NoBrush)
        if el.kind == M.POINT:
            xy, ok = screen(el.pts[:1])
            if ok[0]:
                p.setPen(QPen(color, 2.0))
                p.drawEllipse(QPointF(*xy[0]), 6.5, 6.5)
                p.setBrush(color)
                p.drawEllipse(QPointF(*xy[0]), 2.5, 2.5)
        elif el.kind in (M.LINE, M.CURVE):
            xy, ok = screen(el.pts)
            if ok.all():
                p.setPen(QPen(color, 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in xy.tolist()]))
        else:
            if len(el.tris) <= MAX_FILL:                 # face teintée (petite), détourée dans tous les cas
                xy, ok = screen(el.tris)
                fill = QColor(color)
                fill.setAlpha(70)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(fill)
                tri = xy.reshape(-1, 3, 2)
                for k in np.flatnonzero(ok.reshape(-1, 3).all(axis=1)).tolist():
                    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in tri[k].tolist()]))
                p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(color, 2.5))
            for loop in self._outline(el):
                xy, ok = screen(loop)
                if ok.all():
                    p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in xy.tolist()]))


class MeasureBar(QWidget):
    """Le volet du mode, au-dessus de la vue 3D : ce qui s'accroche, la mesure, « Copier », « Quitter »."""

    def __init__(self, panel):
        super().__init__(panel)
        from .flow import ElideLabel
        self.panel = panel
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.addWidget(QLabel(tr('Mesure 3D — s’accroche à :')))
        self.boxes: dict = {}                            # nature → sa case
        for kind, label, tip in (
                (M.POINT, tr('Points de contrôle'), tr('Sommets des arêtes, nœuds et poignées des courbes, centres '
                                                       'des arcs et des arêtes rondes, milieux des arêtes droites')),
                (M.LINE, tr('Lignes droites'), tr('Arêtes et segments droits')),
                (M.CURVE, tr('Courbes'), tr('Arêtes courbes, courbes du dessin et trajectoires')),
                (M.FACE, tr('Faces'), tr('Faces de la pièce'))):
            b = QCheckBox(label)
            b.setChecked(True)
            b.setToolTip(tip)
            b.toggled.connect(lambda _on: self._kinds_changed())
            lay.addWidget(b)
            self.boxes[kind] = b
        self.draw_box = QCheckBox(tr('Dessin'))
        self.draw_box.setChecked(True)
        self.draw_box.setToolTip(tr('Les contours du dessin (calques visibles), tracés dans le plan du dessin : nœuds, '
                                    'poignées, segments droits et courbes'))
        self.draw_box.toggled.connect(lambda on: self._drawing_changed(on))
        lay.addWidget(self.draw_box)
        self.text = ElideLabel('')
        lay.addWidget(self.text, 1)
        self.copy_btn = QPushButton(tr('Copier'))
        self.copy_btn.setToolTip(tr('Copier la mesure en texte : distance, écarts, angle, les deux éléments'))
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(lambda _=False: self.copy())
        lay.addWidget(self.copy_btn)
        self.quit_btn = QPushButton(tr('Quitter'))
        self.quit_btn.setToolTip(tr('Quitter la mesure (Échap ou clic droit dans la vue)'))
        self.quit_btn.clicked.connect(lambda _=False: self.panel.measure_distance(False))
        lay.addWidget(self.quit_btn)
        self.setVisible(False)

    def kinds(self) -> set:
        """Les natures cochées."""
        return {k for k, b in self.boxes.items() if b.isChecked()}

    def _kinds_changed(self) -> None:
        mode = getattr(self.panel.view, 'measure3d', None)
        if mode is not None:
            mode.set_kinds(self.kinds())

    def _drawing_changed(self, on: bool) -> None:
        mode = getattr(self.panel.view, 'measure3d', None)
        if mode is not None:
            mode.set_drawing(on)

    def set_text(self, short: str, full: str, can_copy: bool) -> None:
        self.text.setText(short)
        self.text.setToolTip(full)
        self.copy_btn.setEnabled(bool(can_copy))

    def copy(self) -> str:
        """La mesure dans le presse-papiers ; rend le texte copié ('' : pas encore de mesure)."""
        mode = getattr(self.panel.view, 'measure3d', None)
        text = mode.text() if mode is not None else ''
        if text:
            QApplication.clipboard().setText(text)
            sb = getattr(getattr(self.panel, 'win', None), 'statusBar', None)
            if callable(sb):
                sb().showMessage(tr('Mesure copiée'), 4000)
        return text


def _show_pick(panel, mode: str) -> None:
    """La liste « Clic » du panneau et la vue mises sur `mode` sans rien effacer de ce qui est choisi (la liste, elle,
    efface la sélection en passant sur « off »)."""
    i = panel.select.findData(mode)
    if i >= 0:
        was = panel.select.blockSignals(True)
        panel.select.setCurrentIndex(i)
        panel.select.blockSignals(was)
    panel.view.select_mode = mode
    panel._sync_actions()


def set_mode(panel, on: bool, restore: bool = True):
    """Entre dans le mode de mesure de la vue 3D du panneau, ou le quitte ; le bouton de la barre et la commande du
    ruban suivent. La mesure est un mode de clic comme « Faces » et « Contours fermés », jamais deux à la fois : en y
    entrant, le mode de clic en cours est mis de côté (la vue passe sur « off », les faces choisies restent) ; en la
    quittant il est rendu, sauf `restore` faux — un autre mode de clic vient d'être choisi, c'est lui qui reste.
    Rend le mode (`Measure3D`), ou None hors du mode."""
    v = getattr(panel, 'view', None)
    on = bool(on)
    if v is None or (not on and v.measure3d is None):    # rien à quitter (panneau en construction compris)
        return None
    if on and v.measure3d is None:
        panel._measure_back = v.select_mode
        if v.select_mode != 'off':
            _show_pick(panel, 'off')
        v.measure3d = Measure3D(panel, v)
        panel._sync_actions()                            # pendant la mesure, aucun des trois modes de clic n'est coché
        v.measure3d.kinds = panel.measure_bar.kinds()
        v.measure3d.drawing = panel.measure_bar.draw_box.isChecked()
        v.setMouseTracking(True)                         # le survol, sans bouton enfoncé
        v.setCursor(Qt.CursorShape.CrossCursor)
        panel.measure_bar.setVisible(True)
        v.measure3d.prime()                              # grande scène : faite dans un fil de travail (15/12)
        v.measure3d.show_state()
    elif not on and v.measure3d is not None:
        back, panel._measure_back = getattr(panel, '_measure_back', 'off'), 'off'
        v.measure3d = None                               # le mode et tout ce qu'il gardait (scène, maillage) lâchés
        v.setMouseTracking(False)
        v.unsetCursor()
        panel.measure_bar.set_text('', '', False)
        panel.measure_bar.setVisible(False)
        if restore and back != 'off' and v.select_mode == 'off':
            _show_pick(panel, back)
        else:
            panel._sync_actions()                        # le mode de clic en cours est de nouveau coché
    v.update()
    actions = getattr(getattr(panel, 'win', None), 'A', None) or {}
    for w in (getattr(panel, 'measure_btn', None), actions.get('cam3d_measure')):
        if w is not None and w.isChecked() != on:
            was = w.blockSignals(True)
            w.setChecked(on)
            w.blockSignals(was)
    return v.measure3d
