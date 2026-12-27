"""Reconnaissance de dessins et de formes, entièrement réglable, et index des dossiers choisis (demande du 27/11 :
« New fonction reconnaissance dessin/forme user_full_parametrable : Indexage manuel de certains dossiers pour
accélérer par la suite. Assistant IA peut accèder à cet index. »).

La signature d'un dessin (ou d'une sélection) se calcule sur ses contours, courbes aplaties (`Contour.flatten`), les
trop petits écartés :
- la silhouette : le plus grand contour fermé (sinon le plus long ouvert), rééchantillonné à pas égal, centré, de
  norme 1 et tourné dans le sens trigonométrique ; deux silhouettes se comparent par la corrélation la meilleure sur
  tous les points de départ (transformée de Fourier), en complexe : la rotation se trouve d'elle-même ;
- les moments de ligne normalisés (ordre 2 et 3, tous les contours) : leurs invariants de Hu quand la rotation ne
  compte pas, le 7e en valeur absolue quand le miroir ne compte pas ;
- l'allongement (axes d'inertie, ou largeur / hauteur quand la rotation compte), le nombre de contours, le nombre de
  trous (contours fermés dans un nombre impair d'autres), le remplissage (aire pleine / aire de l'enveloppe convexe),
  la taille et la position (comptées seulement si l'échelle, la position comptent).

Chaque critère donne une ressemblance de 0 à 1 ; le score est leur moyenne pondérée (poids réglables), en %. Les
réglages de la ressemblance (`Match`) s'appliquent à l'index tel quel ; ceux de l'indexation (`Params` : taille
mini des contours, textes, finesse) changent les signatures : les fichiers sont relus à la mise à jour suivante.

L'index (JSON, dans le dossier des données comme celui des favoris) garde par fichier sa taille, sa date, sa
signature, ses dimensions, ses calques, ses textes et un petit croquis pour la liste : la recherche ne relit aucun
fichier. Sa mise à jour est lancée à la main, dans un fil de calcul (`IndexJob`, avancement et Annuler par
`core.progress`), incrémentale (taille et date de modification).

Priorité basse (demande du 01/12 : « priorité basse à l'indexage, garder les perfs pour le reste de l'appli ») : le
travail lourd (lecture des fichiers, aplatissement, signatures) se fait dans un processus à part (`ProcessReader`), en
priorité basse (`lower_priority` : classe « inactive » et mode arrière-plan de Windows, disque et mémoire compris) —
un fil du programme partagerait le verrou de Python avec l'interface. Le fil de la mise à jour ne fait plus que
parcourir les dossiers, attendre et ranger les fiches.

Demande du 03/12 (« Recherche dessin : possibilité d'ameliorer l'indexage de facon itérative car non concluant en
précision pour l'instant (naviguer dans les fichiers TE) ») — descripteurs de version 2 (`SIG_VERSION`) :
- d'ensemble, tous les contours comptés, invariants par échelle, rotation et miroir : distances entre points des
  traits (`spread`), répartition autour du centre (`radial`), directions des traits (`strokes`, la rotation trouvée
  par décalage), tailles des contours (`detail` : beaucoup de petits contours, un texte ; quelques grands, un logo),
  mots des textes (`words`, comptés seulement si les deux dessins en ont) ;
- les pièces d'un dessin (`parts_of`) : chaque contour fermé avec ce qu'il contient (une plaque d'une planche, un
  logo dans son cadre), son contenu sans lui, les groupes de traits voisins hors de tout contour ; un dessin
  cherché ressemble à une fiche si elle lui ressemble entière ou par l'une de ses pièces (`Match.parts`) — sur une
  planche TypeEdit, le plus grand contour (la planche, une plaque rectangulaire) ne décide plus de tout ;
- une fiche d'une version plus ancienne est relue à la mise à jour suivante (incrémental, `outdated`) et reste
  cherchable en attendant, sur les critères qu'elle a.
L'apprentissage des retours de l'utilisateur (bon, mauvais, « c'est celui-là ») : `core.shape_learn`, passé à
`ShapeIndex.search(learn=…)` ; le banc de mesure : `core.shape_bench`.

Sans Qt."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import pathlib
import re
import sys
import threading
import time
import unicodedata

import numpy as np

from . import progress

VERSION = 1
#: le fichier de l'index, à côté de celui des favoris de la fenêtre Ouvrir
INDEX_FILE = 'formes_index.json'
#: formats proposés d'office (lus par le cœur sans autre logiciel) ; l'utilisateur en ajoute ou en retire
DEFAULT_EXTS = ('.vdz', '.vnd', '.vnl', '.vnm', '.gvt', '.dxf', '.svg', '.smb', '.plt', '.hpgl')
#: jamais indexés : lus par un autre logiciel (le lancer pour chaque fichier d'un dossier), ou des images
NEVER_KEYS = ('dwg', 'inkscape', 'catia', 'metafile', 'image', 'solidcraft')
#: les critères, dans l'ordre de la fenêtre (les cinq derniers : descripteurs de version 2, demande du 03/12)
CRITERIA = ('contour', 'moments', 'aspect', 'count', 'holes', 'fill', 'size', 'position', 'spread', 'radial',
            'strokes', 'detail', 'words')
#: croquis de la liste : au plus tant de contours, de points par contour (coordonnées de 0 à 255)
SKETCH_CONTOURS = 12
SKETCH_POINTS = 48
#: textes retenus d'un dessin : au plus tant de caractères chacun, tous ensemble
TEXT_CHARS = 200
TEXTS_CHARS = 4000
#: pendant une mise à jour, l'index est enregistré toutes les tant de fiches lues, ou de secondes
SAVE_EVERY = 200
SAVE_SECONDS = 60.0
#: les fiches oubliées (« pierres tombales » datées, gardées dans le fichier) : une autre fenêtre ne les fait pas
#: revenir ; oubliées elles-mêmes après TOMB_DAYS jours, au plus MAX_TOMBS
TOMB_DAYS = 30
MAX_TOMBS = 20000
#: les calques retenus par fiche, et la longueur de leur nom
MAX_LAYERS = 50
LAYER_CHARS = 80
#: la mise à jour lit les fichiers dans un processus à part, de priorité basse (faux : dans son fil, avec une pause
#: de PAUSE_S secondes après chaque fichier pour rendre la main à l'interface)
PROCESS = True
PAUSE_S = 0.01
#: un fichier attendu du processus de lecture : Annuler regardé toutes les tant de secondes
POLL_S = 0.2
#: Windows (SetPriorityClass) : classe « inactive », mode arrière-plan (processeur, disque et mémoire)
IDLE_PRIORITY_CLASS = 0x40
PROCESS_MODE_BACKGROUND_BEGIN = 0x00100000
#: la version des descripteurs d'une signature (clé `v`, 1 si absente) : une fiche plus ancienne est relue à la mise
#: à jour suivante (demande du 03/12)
SIG_VERSION = 2
#: points répartis sur tous les contours (selon leur longueur) pour les histogrammes d'ensemble
HIST_POINTS = 160
#: histogrammes : distances entre points (rapportées à leur moyenne, de 0 à D2_MAX), distances au centre (de 0 à
#: RADIAL_MAX), directions des traits (sur un demi-tour), tailles des contours (log2 de la part du dessin)
D2_BINS, D2_MAX = 12, 3.0
RADIAL_BINS, RADIAL_MAX = 10, 2.5
STROKE_BINS = 24
#: les directions : chaque trait partagé sur les cases voisines, à tant de cases de part et d'autre (tourner d'une
#: fraction de case reste juste)
STROKE_WIDTH = 2.0
DETAIL_BINS, DETAIL_MIN = 8, -8.0
#: mots des textes retenus dans une signature (sans casse ni accents, deux lettres au moins)
MAX_WORDS = 80
#: les pièces d'un dessin : au plus tant (les plus grandes), leur silhouette en tant de points, au moins tant de mm ;
#: une pièce trouvée compte un peu moins que le dessin entier (PART_FACTOR)
MAX_PARTS = 8
PART_POINTS = 32
PART_MIN_MM = 2.0
PART_FACTOR = 0.97
#: au plus tant de contours fermés pour le découpage en pièces (les plus grands)
MAX_RINGS = 3000


class Busy(RuntimeError):
    """Une mise à jour de l'index est déjà en cours (le message est dit, traduit, par l'interface)."""


@dataclasses.dataclass
class Params:
    """Réglages de l'indexation : ils changent les signatures (un changement : fichiers relus à la mise à jour)."""
    min_size: float = 0.5        # mm : un contour plus petit (diagonale de son encombrement) est ignoré
    min_rel: float = 1.0         # % de la taille du dessin : de même
    texts: bool = False          # les contours des textes comptés (leurs mots sont toujours retenus)
    hidden: bool = False         # les objets et calques masqués comptés
    points: int = 64             # points de la silhouette rééchantillonnée (finesse de la comparaison)
    precision: float = 0.2       # % de la taille du dessin : écart toléré à l'aplatissement des courbes
    max_contours: int = 400      # au plus tant de contours (les plus grands) pour les trous et le remplissage

    def clean(self) -> 'Params':
        p = dataclasses.replace(self)
        p.min_size = _clamp(p.min_size, 0.0, 1000.0, 0.5)
        p.min_rel = _clamp(p.min_rel, 0.0, 50.0, 1.0)
        p.texts, p.hidden = bool(p.texts), bool(p.hidden)
        p.points = int(_clamp(p.points, 16, 512, 64))
        p.precision = _clamp(p.precision, 0.01, 5.0, 0.2)
        p.max_contours = int(_clamp(p.max_contours, 10, 5000, 400))
        return p

    def digest(self) -> str:
        return hashlib.sha1(json.dumps(dataclasses.asdict(self.clean()), sort_keys=True).encode()).hexdigest()[:12]


@dataclasses.dataclass
class Match:
    """Réglages de la ressemblance : appliqués à l'index tel quel."""
    scale: bool = True           # vrai : la taille ne compte pas (agrandie, réduite : reconnue)
    rotation: bool = True        # vrai : l'orientation ne compte pas
    mirror: bool = True          # vrai : une forme retournée (miroir) est reconnue
    position: bool = True        # vrai : l'emplacement sur la plaque ne compte pas
    w_contour: float = 4.0       # poids de chaque critère (0 : ignoré)
    w_moments: float = 2.0
    w_aspect: float = 1.0
    w_count: float = 1.0
    w_holes: float = 1.0
    w_fill: float = 1.0
    w_size: float = 1.0          # compté seulement si la taille compte
    w_position: float = 1.0      # compté seulement si l'emplacement compte
    w_spread: float = 0.5        # descripteurs de version 2 (demande du 03/12 ; poids réglés sur `core.shape_bench`)
    w_radial: float = 1.0
    w_strokes: float = 1.0
    w_detail: float = 0.5
    w_words: float = 4.0         # compté seulement si les deux dessins ont des mots
    severity: float = 3.0        # exigence : chaque ressemblance élevée à cette puissance (1 : indulgent ; 2 avant
    #                              le 03/12 : le banc montre deux fois moins de mauvais résultats au seuil à 3)
    threshold: float = 70.0      # % : en dessous, pas montré
    limit: int = 50              # résultats au plus
    parts: bool = True           # vrai : une fiche ressemble aussi par l'une de ses pièces (une plaque d'une planche)

    def clean(self) -> 'Match':
        m = dataclasses.replace(self)
        for f in ('scale', 'rotation', 'mirror', 'position', 'parts'):
            setattr(m, f, bool(getattr(m, f)))
        for c in CRITERIA:
            setattr(m, 'w_' + c, _clamp(getattr(m, 'w_' + c), 0.0, 100.0, 1.0))
        m.severity = _clamp(m.severity, 0.25, 10.0, Match.severity)    # (illisible : la valeur d'office)
        m.threshold = _clamp(m.threshold, 0.0, 100.0, 70.0)
        m.limit = int(_clamp(m.limit, 1, 10000, 50))
        return m

    def weight(self, c: str) -> float:
        if c == 'size' and self.scale or c == 'position' and self.position:
            return 0.0
        return float(getattr(self, 'w_' + c))


def _clamp(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if v != v:
        return default
    return min(hi, max(lo, v))


def from_dict(cls, d):
    """Un `Params` ou un `Match` d'un dictionnaire (réglages relus) : clés inconnues ignorées, valeurs bornées."""
    names = {f.name for f in dataclasses.fields(cls)}
    obj = cls(**{k: v for k, v in (d or {}).items() if k in names})
    return obj.clean()


def fold(text: str) -> str:
    """Sans casse ni accents (comparer des mots)."""
    t = unicodedata.normalize('NFKD', str(text or '')).casefold()
    return ''.join(c for c in t if not unicodedata.combining(c))


# --- les contours d'un dessin -----------------------------------------------------------------------------------
def leaves_of(items, hidden: bool = False) -> list:
    """Les objets feuilles de `items` (groupes dépliés) ; masqués omis sauf `hidden`."""
    from .document import Group
    out, stack = [], list(reversed(list(items)))
    while stack:
        it = stack.pop()
        if not hidden and not getattr(it, 'visible', True):
            continue
        if isinstance(it, Group):
            stack.extend(reversed(list(it.children)))
        else:
            out.append(it)
    return out


def doc_items(doc, hidden: bool = False) -> list:
    """Les objets de premier niveau du dessin (calques masqués omis sauf `hidden`)."""
    from ..cam.fixture import is_program_layer          # programme U01 posé : pas une forme du dessin
    return [it for L in doc.layers if (hidden or getattr(L, 'visible', True)) and not is_program_layer(L)
            for it in L.items]


def _paths_and_texts(items, params: Params):
    from .document import Image, Shape, Text
    paths, texts = [], []
    for it in leaves_of(items, params.hidden):
        if isinstance(it, Text):
            if str(it.text or '').strip():
                texts.append(str(it.text))
            if params.texts and it.outline:
                paths.append(it.outline)
        elif isinstance(it, Shape):
            paths.append(it.path)
        elif not isinstance(it, Image):
            p = getattr(it, 'path', None)
            if p is not None and hasattr(p, 'contours'):
                paths.append(p)
    return paths, texts


def polylines(items, params: Params):
    """([(points (k, 2), fermé)], textes) : les contours retenus de `items`, courbes aplaties."""
    lines, texts, smallest = _contours(items, params)
    return [(p, c) for p, c, s in lines if s >= smallest], texts


def _contours(items, params: Params):
    """([(points (k, 2), fermé, taille)], textes, seuil) : les contours de `items` d'au moins `min_size` (diagonale
    de leur encombrement), courbes aplaties ; `seuil` : la taille sous laquelle un contour ne compte pas dans la
    signature du dessin entier (`min_rel` aussi) — les plus petits servent aux pièces (`parts_of`)."""
    paths, texts = _paths_and_texts(items, params)
    contours = [c for p in paths for c in p.contours if c.segments]
    boxes = []
    for c in contours:
        try:
            boxes.append(c.bbox())
        except (ValueError, TypeError):
            boxes.append(None)
    good = [b for b in boxes if b]
    if not good:
        return [], texts, 0.0
    x0, y0 = min(b[0] for b in good), min(b[1] for b in good)
    x1, y1 = max(b[2] for b in good), max(b[3] for b in good)
    diag = math.hypot(x1 - x0, y1 - y0)
    if diag <= 1e-9:
        return [], texts, 0.0
    tol = max(diag * params.precision / 100.0, 1e-5)
    smallest = max(params.min_size, diag * params.min_rel / 100.0)
    out = []
    for c, b in zip(contours, boxes):
        size = math.hypot(b[2] - b[0], b[3] - b[1]) if b else 0.0
        if not b or size < params.min_size:
            continue
        pts = np.asarray(c.flatten(tol), dtype=float)
        if len(pts) < 2 or not np.isfinite(pts).all():
            continue
        closed = bool(c.closed) or (len(pts) > 3 and np.hypot(*(pts[0] - pts[-1])) <= tol)
        if closed and np.hypot(*(pts[0] - pts[-1])) > 1e-12:
            pts = np.vstack([pts, pts[:1]])
        out.append((pts, closed, size))
    return out, texts, smallest


def _area(pts) -> float:
    x, y = pts[:, 0], pts[:, 1]
    return 0.5 * float(np.dot(x[:-1], y[1:]) - np.dot(x[1:], y[:-1]))


def _resample(pts, n: int, closed: bool):
    """`n` points à pas égal le long de la ligne (sans répéter le premier pour un contour fermé)."""
    d = np.hypot(*np.diff(pts, axis=0).T)
    s = np.concatenate([[0.0], np.cumsum(d)])
    total = s[-1]
    if total <= 1e-12:
        return np.repeat(pts[:1], n, axis=0)
    t = np.linspace(0.0, total, n, endpoint=not closed)
    return np.column_stack([np.interp(t, s, pts[:, 0]), np.interp(t, s, pts[:, 1])])


def _inside(pt, poly) -> bool:
    """Le point dans le polygone (règle pair-impair)."""
    x, y = pt
    xs, ys = poly[:-1, 0], poly[:-1, 1]
    xe, ye = poly[1:, 0], poly[1:, 1]
    cross = (ys > y) != (ye > y)
    with np.errstate(divide='ignore', invalid='ignore'):
        xi = xs + (y - ys) * (xe - xs) / (ye - ys)
    return bool(np.count_nonzero(cross & (x < xi)) % 2)


def _hull_area(pts) -> float:
    """Aire de l'enveloppe convexe (chaîne monotone)."""
    p = np.unique(np.round(pts, 9), axis=0)
    if len(p) < 3:
        return 0.0
    p = p[np.lexsort((p[:, 1], p[:, 0]))]

    def half(seq):
        h = []
        for q in seq:
            while len(h) >= 2 and ((h[-1][0] - h[-2][0]) * (q[1] - h[-2][1])
                                   - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0])) <= 0:
                h.pop()
            h.append(tuple(q))
        return h
    lower, upper = half(p), half(p[::-1])
    hull = np.asarray(lower[:-1] + upper[:-1] + lower[:1])
    return abs(_area(hull))


def signature(items, params: Params | None = None) -> dict | None:
    """La signature des objets `items` (dictionnaire JSON) ; None s'il n'y reste aucun contour."""
    params = (params or Params()).clean()
    lines, texts = polylines(items, params)
    return signature_of(lines, params, texts)


def words_of(texts) -> list:
    """Les mots des textes (sans casse ni accents, deux signes au moins), sans doublon, dans l'ordre des textes :
    MAX_WORDS au plus."""
    out = {}
    for t in texts or ():
        cur = []
        for ch in fold(t) + ' ':
            if ch.isalnum():
                cur.append(ch)
            else:
                if len(cur) >= 2:
                    out.setdefault(''.join(cur), None)
                cur = []
            if len(out) >= MAX_WORDS:
                return list(out)
    return list(out)


def _soft_hist(values, weights, bins: int, vmax: float, wrap: bool = False, width: float = 1.0) -> np.ndarray:
    """Histogramme de `values` (de 0 à `vmax`) de somme 1, chaque valeur partagée entre les cases voisines (noyau
    triangulaire de demi-largeur `width` cases : pas de saut au bord d'une case) ; `wrap` : la dernière case voisine
    de la première (des angles)."""
    h = np.zeros(bins)
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    if not len(v) or w.sum() <= 0:
        return h
    x = v / vmax * bins - 0.5
    base = np.floor(x).astype(int)
    reach = int(math.ceil(width))
    offs = np.arange(-reach + 1, reach + 1)
    js = base[:, None] + offs[None, :]
    k = np.maximum(0.0, 1.0 - np.abs(x[:, None] - js) / width)
    k = k / np.maximum(k.sum(axis=1, keepdims=True), 1e-12)
    js = js % bins if wrap else np.clip(js, 0, bins - 1)
    np.add.at(h, js.ravel(), (w[:, None] * k).ravel())
    s = h.sum()
    return h / s if s > 0 else h


def _hround(h) -> list:
    return [round(float(v), 3) for v in h]


def overall(lines, length: float, cx: float, cy: float) -> dict:
    """Les descripteurs d'ensemble (version 2) des contours `lines` : histogrammes des distances entre points
    (`d2`), des distances au centre (`rad`), des directions des traits (`ori`), des longueurs des contours
    rapportées à celle du plus long (`det`)."""
    pts = []
    for p, c in lines:
        ln = float(np.hypot(*np.diff(p, axis=0).T).sum())
        if ln > 1e-12:
            pts.append(_resample(p, max(1, int(round(HIST_POINTS * ln / length))), c))
    pts = np.vstack(pts) if pts else np.zeros((0, 2))
    if len(pts) > 2 * HIST_POINTS:                       # (des milliers de petits contours : un point chacun)
        pts = pts[np.linspace(0, len(pts) - 1, 2 * HIST_POINTS).astype(int)]
    out = {}
    if len(pts) >= 2:
        d = np.hypot(pts[:, None, 0] - pts[None, :, 0], pts[:, None, 1] - pts[None, :, 1])
        d = d[np.triu_indices(len(pts), 1)]
        mean = float(d.mean())
        out['d2'] = _hround(_soft_hist(d / mean if mean > 1e-12 else d * 0, np.ones(len(d)), D2_BINS, D2_MAX))
        r = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
        mr = float(r.mean())
        out['rad'] = _hround(_soft_hist(r / mr if mr > 1e-12 else r * 0, np.ones(len(r)), RADIAL_BINS, RADIAL_MAX))
    seg = np.vstack([np.diff(p, axis=0) for p, _c in lines if len(p) >= 2]) if lines else np.zeros((0, 2))
    ln = np.hypot(seg[:, 0], seg[:, 1]) if len(seg) else np.zeros(0)
    keep = ln > 1e-12
    if keep.any():
        ang = np.mod(np.arctan2(seg[keep, 1], seg[keep, 0]), math.pi)
        out['ori'] = _hround(_soft_hist(ang, ln[keep], STROKE_BINS, math.pi, wrap=True, width=STROKE_WIDTH))
    lens = np.array([float(np.hypot(*np.diff(p, axis=0).T).sum()) for p, _c in lines])
    if lens.max() > 1e-12:                               # (la longueur : ni la rotation ni l'échelle n'y changent rien)
        lg = np.clip(np.log2(np.maximum(lens, 1e-12) / lens.max()), DETAIL_MIN, 0.0) - DETAIL_MIN
        out['det'] = _hround(_soft_hist(lg, np.ones(len(lg)), DETAIL_BINS, -DETAIL_MIN))
    return out


def signature_of(lines, params: Params, texts=None) -> dict | None:
    if not lines:
        return None
    allpts = np.vstack([p for p, _c in lines])
    x0, y0 = allpts.min(axis=0)
    x1, y1 = allpts.max(axis=0)
    w, h = float(x1 - x0), float(y1 - y0)
    # moments de ligne (densité uniforme le long des contours : ouverts et fermés de même), sur des points pris à
    # pas égal (8 fois ceux de la silhouette, répartis selon la longueur de chaque contour)
    lens = [float(np.hypot(*np.diff(p, axis=0).T).sum()) for p, _c in lines]
    length = float(sum(lens))
    if length <= 1e-12:
        return None
    mids, ws = [], []
    for (p, c), ln in zip(lines, lens):
        if ln <= 1e-12:
            continue
        k = max(4, int(round(8 * params.points * ln / length)))
        mids.append(_resample(p, k, c))
        ws.append(np.full(k, ln / k))
    mid, seg = np.vstack(mids), np.concatenate(ws)
    cx, cy = (mid * seg[:, None]).sum(axis=0) / length
    dx, dy = mid[:, 0] - cx, mid[:, 1] - cy

    def eta(p, q):
        return float((seg * dx ** p * dy ** q).sum() / length ** (p + q + 1))
    etas = [eta(2, 0), eta(1, 1), eta(0, 2), eta(3, 0), eta(2, 1), eta(1, 2), eta(0, 3)]
    # la silhouette : le plus grand contour fermé, sinon le plus long ouvert
    closed = [(abs(_area(p)), p) for p, c in lines if c and len(p) >= 4]
    if closed and max(closed, key=lambda t: t[0])[0] > 1e-12:
        main, main_closed = max(closed, key=lambda t: t[0])[1], True
    else:
        main, main_closed = max(lines, key=lambda t: float(np.hypot(*np.diff(t[0], axis=0).T).sum()))[0], False
    n = params.points
    r = _resample(main, n, main_closed)
    if main_closed and _area(np.vstack([r, r[:1]])) < 0:
        r = r[::-1]                                      # sens trigonométrique
    z = (r[:, 0] - r[:, 0].mean()) + 1j * (r[:, 1] - r[:, 1].mean())
    norm = float(np.sqrt((np.abs(z) ** 2).sum()))
    z = z / norm if norm > 1e-12 else z * 0
    # trous et remplissage : les plus grands contours fermés
    rings = sorted(((abs(_area(p)), p) for p, c in lines if c and len(p) >= 4), key=lambda t: -t[0])
    rings = [t for t in rings if t[0] > 1e-12][:params.max_contours]
    bx = np.array([(p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()) for _a, p in rings]).reshape(-1, 4)
    holes, filled = 0, 0.0
    for i, (ai, pi) in enumerate(rings):
        # seuls les plus grands, dont l'encombrement contient le sien, peuvent le contenir (tri par aire, filtre
        # des encombrements d'un seul coup : quelques milliers de contours restent rapides)
        b = bx[i]
        cand = np.nonzero((bx[:i, 0] <= b[0]) & (bx[:i, 1] <= b[1]) & (bx[:i, 2] >= b[2]) & (bx[:i, 3] >= b[3]))[0]
        depth = sum(1 for j in cand if _inside(pi[0], rings[j][1]))
        if depth % 2:
            holes += 1
            filled -= ai
        else:
            filled += ai
    hull = _hull_area(allpts)
    fill = max(0.0, min(1.0, filled / hull)) if hull > 1e-12 else 0.0
    m = np.array([[etas[0], etas[1]], [etas[1], etas[2]]])
    ev = np.linalg.eigvalsh(m)
    axes = float(math.sqrt(max(ev[0], 0.0) / ev[1])) if ev[1] > 1e-18 else 1.0
    sig = {'n': len(lines), 'open': sum(1 for _p, c in lines if not c), 'holes': holes,
           'bbox': [_r(x0), _r(y0), _r(x1), _r(y1)], 'w': _r(w), 'h': _r(h), 'size': _r(math.hypot(w, h)),
           'center': [_r(cx), _r(cy)], 'eta': [float(f'{e:.6g}') for e in etas], 'axes': round(axes, 5),
           'fill': round(fill, 5), 'closed': main_closed,
           'main': [round(float(v), 5) for v in np.column_stack([z.real, z.imag]).ravel()]}
    sig['v'] = SIG_VERSION                               # (demande du 03/12) descripteurs d'ensemble, mots
    sig.update(overall(lines, length, float(cx), float(cy)))
    words = words_of(texts)
    if words:
        sig['words'] = words
    return sig


def _r(v) -> float:
    return round(float(v), 4)


def _frame(lines):
    """(coin bas gauche, côté) du carré du croquis de `lines`."""
    allpts = np.vstack([t[0] for t in lines])
    lo = allpts.min(axis=0)
    return lo, float(max((allpts.max(axis=0) - lo).max(), 1e-9))


def parts_of(lines, params: Params | None = None, frame=None) -> list:
    """Les pièces d'un dessin (demande du 03/12), d'après ses contours `lines` [(points, fermé, taille)] — les petits
    compris (seulement `min_size`) : chaque contour fermé qui en contient d'autres, avec eux (une plaque, un cadre et
    son logo), et ce qu'il contient sans lui (le contenu d'une plaque) ; les groupes de contours voisins hors de tout
    contour fermé (un logo fait de traits, un mot). Les plus grandes d'abord, MAX_PARTS au plus, au moins PART_MIN_MM,
    sans doublon (les plaques identiques d'une planche : une seule) ; jamais le dessin entier. Chacune : sa signature
    (silhouette en PART_POINTS points) et `box`, son encombrement dans le carré du croquis (`frame`)."""
    params = (params or Params()).clean()
    n = len(lines)
    if n < 2:
        return []
    frame = frame or _frame(lines)
    boxes = np.array([(p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()) for p, _c, _s in lines])
    sizes = np.hypot(boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1])
    areas = np.array([abs(_area(p)) if c and len(p) >= 4 else 0.0 for p, c, _s in lines])
    rings = [i for i in np.argsort(-areas, kind='stable') if areas[i] > 1e-12][:MAX_RINGS]
    rb = boxes[rings] if rings else np.zeros((0, 4))
    ra = areas[rings] if rings else np.zeros(0)
    rid = np.array(rings, dtype=int)
    parent = [-1] * n                                    # le plus petit contour fermé qui le contient
    for i in range(n):
        b = boxes[i]
        cand = np.nonzero((rb[:, 0] <= b[0]) & (rb[:, 1] <= b[1]) & (rb[:, 2] >= b[2]) & (rb[:, 3] >= b[3])
                          & (ra > areas[i]) & (rid != i))[0]
        for j in cand[::-1]:                             # (du plus petit au plus grand)
            if _inside(lines[i][0][0], lines[rid[j]][0]):
                parent[i] = int(rid[j])
                break
    kids: dict = {}
    for i, p in enumerate(parent):
        if p >= 0:
            kids.setdefault(p, []).append(i)

    def subtree(r):
        out, stack = [], [r]
        while stack:
            k = stack.pop()
            out.append(k)
            stack.extend(kids.get(k, ()))
        return out
    cands = []
    for r in kids:                                       # un contour fermé et ce qu'il contient ; son contenu seul
        members = subtree(r)
        cands.append(members)
        cands.append([k for k in members if k != r])
    loose = [i for i in range(n) if parent[i] < 0 and i not in kids]
    if loose:                                            # hors de tout contour : les voisins regroupés
        lb = boxes[loose]
        grow = 0.25 * sizes[loose]
        g = np.column_stack([lb[:, 0] - grow, lb[:, 1] - grow, lb[:, 2] + grow, lb[:, 3] + grow])
        root = list(range(len(loose)))

        def find(a):
            while root[a] != a:
                root[a] = root[root[a]]
                a = root[a]
            return a
        for a in range(len(loose)):
            near = np.nonzero((g[a + 1:, 0] <= g[a, 2]) & (g[a + 1:, 2] >= g[a, 0]) & (g[a + 1:, 1] <= g[a, 3])
                              & (g[a + 1:, 3] >= g[a, 1]))[0] + a + 1
            for b in near:
                ra_, rb_ = find(a), find(int(b))
                if ra_ != rb_:
                    root[rb_] = ra_
        groups: dict = {}
        for a in range(len(loose)):
            groups.setdefault(find(a), []).append(loose[a])
        cands.extend(groups.values())
    lo, span = frame
    least = max(PART_MIN_MM, params.min_size)
    pp = dataclasses.replace(params, points=PART_POINTS)
    scored = []
    for members in cands:
        if not members or len(members) >= n:
            continue
        mb = boxes[members]
        box = (mb[:, 0].min(), mb[:, 1].min(), mb[:, 2].max(), mb[:, 3].max())
        size = math.hypot(box[2] - box[0], box[3] - box[1])
        if size >= least:
            scored.append((size, box, members))
    scored.sort(key=lambda t: -t[0])
    out, seen = [], set()
    for size, box, members in scored:
        if len(out) >= MAX_PARTS:
            break
        smallest = max(params.min_size, size * params.min_rel / 100.0)
        sub = [(lines[k][0], lines[k][1]) for k in sorted(members) if lines[k][2] >= smallest]
        sig = signature_of(sub, pp)
        if sig is None:
            continue
        key = (sig['n'], sig['holes'], round(sig['size'], 1), round(sig['axes'], 2), round(sig['fill'], 2))
        if key in seen:
            continue
        seen.add(key)
        sig['box'] = [int(v) for v in np.clip(np.round((np.array(box) - np.r_[lo, lo]) / span * 255), 0, 255)]
        out.append(_compact(sig))
    return out


def _compact(sig: dict) -> dict:
    """Une signature de pièce allégée pour l'index (une planche en a jusqu'à MAX_PARTS) : sans son encombrement ni
    son nombre de contours ouverts (inutiles à la ressemblance), silhouette et histogrammes moins précis."""
    sig.pop('bbox', None)
    sig.pop('open', None)
    sig['main'] = [round(v, 3) for v in sig['main']]
    for k in ('d2', 'rad', 'ori', 'det'):
        if k in sig:
            sig[k] = [round(v, 2) for v in sig[k]]
    return sig


def sketch(lines, params: Params | None = None) -> list:
    """Petit croquis pour la liste des résultats : les plus grands contours, coordonnées entières de 0 à 255 dans
    le carré de l'encombrement (Y vers le haut)."""
    if not lines:
        return []
    lo, span = _frame(lines)
    big = sorted(lines, key=lambda t: -float(np.ptp(t[0], axis=0).sum()))[:SKETCH_CONTOURS]
    out = []
    for p, _c in big:
        k = max(1, int(math.ceil(len(p) / SKETCH_POINTS)))
        q = p[::k]
        if len(p) > 1 and k > 1:
            q = np.vstack([q, p[-1:]])
        out.append([int(v) for v in np.clip(np.round((q - lo) / span * 255), 0, 255).astype(int).ravel()])
    return out


# --- la ressemblance --------------------------------------------------------------------------------------------
def _z(sig) -> np.ndarray:
    v = np.asarray(sig.get('main') or [], dtype=float)
    return v[0::2] + 1j * v[1::2]


def _match_len(za, zb):
    if len(za) == len(zb) or not len(zb):
        return zb
    t = np.linspace(0, 1, len(za), endpoint=False)
    s = np.linspace(0, 1, len(zb), endpoint=False)
    zb = np.interp(t, s, zb.real) + 1j * np.interp(t, s, zb.imag)
    n = float(np.sqrt((np.abs(zb) ** 2).sum()))
    return zb / n if n > 1e-12 else zb


def _corr(za, zb, rotation: bool, cyclic: bool) -> float:
    """La meilleure corrélation des deux silhouettes (norme 1) : 1 si elles se superposent."""
    if cyclic:
        c = np.fft.ifft(np.fft.fft(za) * np.conj(np.fft.fft(zb)))
        vals = [c]
    else:                                                # ligne ouverte : ses deux sens
        vals = [np.array([np.vdot(zb, za)]), np.array([np.vdot(zb[::-1], za)])]
    best = max(float((np.abs(v) if rotation else v.real).max()) for v in vals)
    return max(0.0, min(1.0, best))


def contour_similarity(a: dict, b: dict, m: Match) -> float:
    za, zb = _z(a), _z(b)
    if not len(za) or not len(zb):
        return 0.0
    zb = _match_len(za, zb)
    cyclic = bool(a.get('closed')) and bool(b.get('closed'))
    cands = [zb]
    if m.mirror:                                         # retournée : de gauche à droite, de haut en bas
        cands += [np.conj(zb)[::-1], -np.conj(zb)[::-1]]
    best = max(_corr(za, c, m.rotation, cyclic) for c in cands)
    # la corrélation de deux formes quelconques reste haute (deux taches se ressemblent) : la distance de
    # Procuste (0 : la même ; √2 : opposées) ramenée de 0 à 1
    return max(0.0, 1.0 - math.sqrt(max(0.0, 2.0 - 2.0 * best)))


def _hu(e, mirror: bool) -> np.ndarray:
    n20, n11, n02, n30, n21, n12, n03 = e
    h1 = n20 + n02
    h2 = math.sqrt((n20 - n02) ** 2 + 4 * n11 ** 2)
    h3 = math.sqrt((n30 - 3 * n12) ** 2 + (3 * n21 - n03) ** 2)
    h4 = math.sqrt((n30 + n12) ** 2 + (n21 + n03) ** 2)
    h7 = ((3 * n21 - n03) * (n30 + n12) * ((n30 + n12) ** 2 - 3 * (n21 + n03) ** 2)
          - (n30 - 3 * n12) * (n21 + n03) * (3 * (n30 + n12) ** 2 - (n21 + n03) ** 2))
    h7 = math.copysign(abs(h7) ** 0.25, h7)              # (même degré que les autres)
    return np.array([h1, h2, h3, h4, abs(h7) if mirror else h7])


def _rel(fa, fb) -> float:
    """1 - |a - b| / (|a| + |b|) : 1 pour deux vecteurs égaux, 0 pour opposés."""
    den = float(np.linalg.norm(fa) + np.linalg.norm(fb))
    return 1.0 if den <= 1e-15 else max(0.0, 1.0 - float(np.linalg.norm(fa - fb)) / den)


def moments_similarity(a: dict, b: dict, m: Match) -> float:
    ea, eb = a.get('eta'), b.get('eta')
    if not ea or not eb or len(ea) != 7 or len(eb) != 7:
        return 0.0
    if m.rotation:
        return _rel(_hu(ea, m.mirror), _hu(eb, m.mirror))
    va, vb = np.asarray(ea), np.asarray(eb)
    # les moments d'ordre 3 au même degré que ceux d'ordre 2 (racine cubique gardant le signe)
    va, vb = np.cbrt(va), np.cbrt(vb)
    best = _rel(va, vb)
    if m.mirror:                                         # x → -x : p impair change de signe ; y → -y : q impair
        for flip in (np.r_[1, -1, 1, -1, 1, -1, 1], np.r_[1, -1, 1, 1, -1, 1, -1]):
            best = max(best, _rel(va, vb * flip))
    return best


def _ratio(x, y) -> float:
    x, y = abs(float(x)), abs(float(y))
    return 1.0 if max(x, y) <= 1e-12 else min(x, y) / max(x, y)


def _hist(sig, key, bins) -> np.ndarray | None:
    v = sig.get(key)
    if not isinstance(v, list) or len(v) != bins:
        return None
    return np.clip(np.asarray(v, dtype=float), 0.0, None)


def _hist_sim(ha, hb) -> float:
    """1 - distance de Hellinger de deux histogrammes de somme 1 : 1 s'ils sont égaux, 0 s'ils ne se recouvrent
    pas."""
    sa, sb = float(ha.sum()), float(hb.sum())
    if sa <= 0 or sb <= 0:
        return 0.0
    bc = float(np.sqrt(ha / sa * hb / sb).sum())
    return max(0.0, 1.0 - math.sqrt(max(0.0, 1.0 - min(1.0, bc))))


def strokes_similarity(ha, hb, m: Match) -> float:
    """Les directions des traits : la rotation trouvée par décalage des cases, d'un quart de case à la fois (si elle
    ne compte pas), le miroir par retournement (θ → π - θ)."""
    cands = [hb, hb[::-1]] if m.mirror else [hb]
    if not m.rotation:
        return max(_hist_sim(ha, c) for c in cands)
    sa = float(ha.sum())
    if sa <= 0:
        return 0.0
    turned = _turns(ha / sa)                             # (le dessin cherché tourné, d'un quart de case à la fois)
    best = 0.0
    for c in cands:
        sc = float(c.sum())
        if sc > 0:
            best = max(best, float(np.sqrt(turned * (c / sc)[None, :]).sum(axis=1).max()))
    return max(0.0, 1.0 - math.sqrt(max(0.0, 1.0 - min(1.0, best))))


def _turns(h) -> np.ndarray:
    """(4 n, n) : l'histogramme circulaire `h` décalé de k/4 de case (k = 0 … 4 n - 1), interpolé."""
    n = len(h)
    k = np.arange(4 * n) / 4.0
    lo = np.floor(k).astype(int)
    f = (k - lo)[:, None]
    idx = (np.arange(n)[None, :] - lo[:, None]) % n
    return np.clip((1 - f) * h[idx] + f * h[(idx - 1) % n], 0.0, None)


def words_similarity(wa, wb) -> float:
    """La part des mots du dessin cherché `wa` qu'on retrouve dans `wb` (une plaque cherchée dans une planche :
    ses mots y sont, parmi d'autres)."""
    a, b = set(wa), set(wb)
    return len(a & b) / len(a) if a else 0.0


def similarities(a: dict, b: dict, m: Match, words=None) -> dict:
    """La ressemblance (0 à 1) de chaque critère compté ; les descripteurs de version 2 seulement si les deux
    signatures les ont (une fiche pas encore relue : sans eux), les mots seulement si les deux dessins en ont
    (`words` : ceux de la fiche, pour une pièce). Quand l'orientation compte, les répartitions qui ne la voient pas
    (distances, centre, longueurs) ne sont pas comptées : seules les directions des traits restent."""
    out = {}
    for c, key, bins in (('spread', 'd2', D2_BINS), ('radial', 'rad', RADIAL_BINS), ('detail', 'det', DETAIL_BINS),
                         ('strokes', 'ori', STROKE_BINS)):
        if m.weight(c) and (m.rotation or c == 'strokes'):
            ha, hb = _hist(a, key, bins), _hist(b, key, bins)
            if ha is not None and hb is not None:
                out[c] = strokes_similarity(ha, hb, m) if c == 'strokes' else _hist_sim(ha, hb)
    wb = b.get('words') if words is None else words
    if m.weight('words') and a.get('words') and wb:
        out['words'] = words_similarity(a['words'], wb)
    if m.weight('contour'):
        out['contour'] = contour_similarity(a, b, m)
    if m.weight('moments'):
        out['moments'] = moments_similarity(a, b, m)
    if m.weight('aspect'):
        if m.rotation:
            out['aspect'] = _ratio(a.get('axes', 1), b.get('axes', 1))
        else:                                            # largeur / hauteur (le miroir n'y change rien)
            ra = float(a.get('w', 0)) / max(float(a.get('h', 0)), 1e-12)
            rb = float(b.get('w', 0)) / max(float(b.get('h', 0)), 1e-12)
            out['aspect'] = _ratio(math.atan(ra), math.atan(rb))
    if m.weight('count'):
        out['count'] = _ratio(a.get('n', 0), b.get('n', 0))
    if m.weight('holes'):
        out['holes'] = (min(a.get('holes', 0), b.get('holes', 0)) + 1) / (max(a.get('holes', 0), b.get('holes', 0)) + 1)
    if m.weight('fill'):
        out['fill'] = max(0.0, 1.0 - abs(float(a.get('fill', 0)) - float(b.get('fill', 0))))
    if m.weight('size'):
        if m.rotation:
            out['size'] = _ratio(a.get('size', 0), b.get('size', 0))
        else:
            out['size'] = (_ratio(a.get('w', 0), b.get('w', 0)) + _ratio(a.get('h', 0), b.get('h', 0))) / 2
    if m.weight('position'):
        ca, cb = a.get('center') or [0, 0], b.get('center') or [0, 0]
        d = math.hypot(ca[0] - cb[0], ca[1] - cb[1])
        out['position'] = max(0.0, 1.0 - d / max(float(a.get('size', 0)), float(b.get('size', 0)), 1e-9))
    return out


def score(a: dict, b: dict, m: Match | None = None, words=None) -> tuple[float, dict]:
    """(score en %, ressemblance de chaque critère) de la signature `b` à la signature cherchée `a`."""
    m = (m or Match()).clean()
    sims = similarities(a, b, m, words)
    total = sum(m.weight(c) for c in sims)
    if total <= 0:
        return 0.0, sims
    s = sum(m.weight(c) * (v ** m.severity) for c, v in sims.items()) / total
    return round(100.0 * s, 2), sims


def best_score(query: dict, rec: dict, m: Match | None = None) -> tuple:
    """(score en %, ressemblance de chaque critère, pièce) d'une fiche à la signature cherchée : le dessin entier,
    ou la meilleure de ses pièces (`Match.parts`, demande du 03/12 ; PART_FACTOR), pièce = son rang (None : le
    dessin entier)."""
    m = (m or Match()).clean()
    sig = rec.get('sig') or {}
    s, sims = score(query, sig, m)
    part = None
    if m.parts:
        words = sig.get('words') or None                 # (les mots de la fiche valent pour ses pièces)
        for i, p in enumerate(rec.get('parts') or ()):
            ps, psims = score(query, p, m, words)
            ps = round(ps * PART_FACTOR, 2)
            if ps > s:
                s, sims, part = ps, psims, i
    return s, sims, part


# --- la ressemblance de tout un index d'un coup (demande du 03/12 : les pièces multiplient les comparaisons) --------
_HISTS = (('spread', 'd2', D2_BINS), ('radial', 'rad', RADIAL_BINS), ('detail', 'det', DETAIL_BINS),
          ('strokes', 'ori', STROKE_BINS))
#: `Batch` compare les signatures par tranches de tant : sa mémoire de travail reste bornée (quelques dizaines de Mo
#: au plus, même pour 10 000 planches et leurs pièces)
CHUNK = 4096


def _vratio(x, y):
    x, y = np.abs(x), np.abs(y)
    mx = np.maximum(x, y)
    return np.where(mx <= 1e-12, 1.0, np.minimum(x, y) / np.where(mx > 0, mx, 1.0))


def _vhu(e, mirror: bool):
    n20, n11, n02, n30, n21, n12, n03 = (e[:, i] for i in range(7))
    h7 = ((3 * n21 - n03) * (n30 + n12) * ((n30 + n12) ** 2 - 3 * (n21 + n03) ** 2)
          - (n30 - 3 * n12) * (n21 + n03) * (3 * (n30 + n12) ** 2 - (n21 + n03) ** 2))
    h7 = np.sign(h7) * np.abs(h7) ** 0.25
    return np.column_stack([n20 + n02, np.sqrt((n20 - n02) ** 2 + 4 * n11 ** 2),
                            np.sqrt((n30 - 3 * n12) ** 2 + (3 * n21 - n03) ** 2),
                            np.sqrt((n30 + n12) ** 2 + (n21 + n03) ** 2), np.abs(h7) if mirror else h7])


def _vrel(fa, fb):
    """`_rel` du vecteur `fa` à chaque rangée de `fb`."""
    den = np.linalg.norm(fa) + np.linalg.norm(fb, axis=1)
    d = np.linalg.norm(fb - fa[None, :], axis=1)
    return np.where(den <= 1e-15, 1.0, np.maximum(0.0, 1.0 - d / np.where(den > 0, den, 1.0)))


def _vhell(ha, H):
    """`_hist_sim` de l'histogramme `ha` à chaque rangée de `H`."""
    sa = float(ha.sum())
    sb = H.sum(axis=1)
    if sa <= 0:
        return np.zeros(len(H))
    bc = np.sqrt(ha[None, :] / sa * H / np.where(sb > 0, sb, 1.0)[:, None]).sum(axis=1)
    out = np.maximum(0.0, 1.0 - np.sqrt(np.maximum(0.0, 1.0 - np.minimum(1.0, bc))))
    return np.where(sb > 0, out, 0.0)


class Batch:
    """Les signatures de fiches rangées en tableaux, chacune avec ses pièces : une recherche les compare toutes
    d'un coup (`scores`), comme `best_score` le ferait une à une."""

    def __init__(self, recs):
        sigs, owner, part, words = [], [], [], []
        for i, r in enumerate(recs):
            sig = r['sig']
            w = frozenset(sig.get('words') or ())
            for j, s in enumerate([sig] + list(r.get('parts') or ())):
                sigs.append(s)
                owner.append(i)
                part.append(j - 1)
                words.append(w)
        self.recs = recs
        self._last = None                                # la dernière silhouette comparée (`_contour`)
        self.keys = [key_of(r['path']) for r in recs]
        self.owner, self.part = np.array(owner, dtype=int), np.array(part, dtype=int)
        self.words = words
        n = len(sigs)
        self.size = n

        def col(key, default=0.0):
            return np.array([float(s.get(key, default) or 0.0) for s in sigs]) if n else np.zeros(0)
        self.cnt, self.holes, self.fill = col('n'), col('holes'), col('fill')
        self.axes, self.w, self.h, self.sz = col('axes', 1.0), col('w'), col('h'), col('size')
        self.center = np.array([(s.get('center') or [0, 0])[:2] for s in sigs], dtype=float).reshape(n, 2)
        self.closed = np.array([bool(s.get('closed')) for s in sigs], dtype=bool)
        self.eta = np.array([s.get('eta') if len(s.get('eta') or ()) == 7 else [0.0] * 7 for s in sigs],
                            dtype=float).reshape(n, 7)
        self.eta_ok = np.array([len(s.get('eta') or ()) == 7 for s in sigs], dtype=bool)
        self.mains = {}
        groups: dict = {}
        for i, s in enumerate(sigs):
            groups.setdefault(len(s.get('main') or ()) // 2, []).append(i)
        for k, rows in groups.items():
            if k:
                v = np.array([sigs[i]['main'] for i in rows], dtype=float)
                self.mains[k] = (np.array(rows, dtype=int), v[:, 0::2] + 1j * v[:, 1::2])
        self.hists = {}
        for c, key, bins in _HISTS:
            ok = np.array([isinstance(s.get(key), list) and len(s[key]) == bins for s in sigs], dtype=bool)
            H = np.array([s[key] if o else [0.0] * bins for s, o in zip(sigs, ok)], dtype=float).reshape(n, bins)
            self.hists[c] = (np.clip(H, 0.0, None), ok)

    def _contour(self, query: dict, m: Match) -> np.ndarray:
        """Gardé tant que la silhouette cherchée est la même : changer un poids ou le seuil ne la compare pas à
        nouveau."""
        key = (tuple(query.get('main') or ()), bool(query.get('closed')), m.rotation, m.mirror)
        last = self._last
        if last is None or last[0] != key:
            last = self._last = (key, self._compare(query, m))
        return last[1].copy()

    def _compare(self, query: dict, m: Match) -> np.ndarray:
        out = np.zeros(self.size)
        za = _z(query)
        L = len(za)
        if not L:
            return out
        Fa = np.fft.fft(za)
        f = np.abs if m.rotation else np.real
        for K, (rows_all, Z_all) in self.mains.items():
            for s0 in range(0, len(rows_all), CHUNK):    # (par tranches : la mémoire reste bornée)
                rows, Z = rows_all[s0:s0 + CHUNK], Z_all[s0:s0 + CHUNK]
                if K != L:                               # (`_match_len`) ramenée au nombre de points cherché
                    pos = np.arange(L) / L * K
                    j = np.minimum(np.floor(pos).astype(int), K - 1)
                    jn = np.minimum(j + 1, K - 1)
                    fr = np.where(j >= K - 1, 0.0, pos - j)
                    Z = Z[:, j] * (1 - fr) + Z[:, jn] * fr
                    nz = np.sqrt((np.abs(Z) ** 2).sum(axis=1))
                    Z = np.where(nz[:, None] > 1e-12, Z / np.where(nz > 0, nz, 1.0)[:, None], Z)
                cands = [Z]
                if m.mirror:
                    cands.append(np.conj(Z)[:, ::-1])
                    if not m.rotation:                   # (orientation libre : son opposée a les mêmes modules)
                        cands.append(-np.conj(Z)[:, ::-1])
                cyc = self.closed[rows] & bool(query.get('closed'))
                best = np.full(len(rows), -np.inf)
                for C in cands:
                    if cyc.any():
                        c = np.fft.ifft(Fa[None, :] * np.conj(np.fft.fft(C[cyc], axis=1)), axis=1)
                        best[cyc] = np.maximum(best[cyc], f(c).max(axis=1))
                    if (~cyc).any():
                        C2 = C[~cyc]
                        v1 = f((np.conj(C2) * za[None, :]).sum(axis=1))
                        v2 = f((np.conj(C2[:, ::-1]) * za[None, :]).sum(axis=1))
                        best[~cyc] = np.maximum(best[~cyc], np.maximum(v1, v2))
                best = np.clip(best, 0.0, 1.0)
                out[rows] = np.maximum(0.0, 1.0 - np.sqrt(np.maximum(0.0, 2.0 - 2.0 * best)))
        return out

    def _moments(self, query: dict, m: Match) -> np.ndarray:
        ea = query.get('eta')
        if not ea or len(ea) != 7 or not self.size:
            return np.zeros(self.size)
        if m.rotation:
            out = _vrel(_hu(ea, m.mirror), _vhu(self.eta, m.mirror))
        else:
            va, vb = np.cbrt(np.asarray(ea, dtype=float)), np.cbrt(self.eta)
            out = _vrel(va, vb)
            if m.mirror:
                for flip in (np.r_[1, -1, 1, -1, 1, -1, 1], np.r_[1, -1, 1, 1, -1, 1, -1]):
                    out = np.maximum(out, _vrel(va, vb * flip[None, :]))
        return np.where(self.eta_ok, out, 0.0)

    def similarities(self, query: dict, m: Match) -> dict:
        """Critère → (ressemblances, comptée ?) de chaque signature, comme `similarities`."""
        n, yes = self.size, np.ones(self.size, dtype=bool)
        out = {}
        for c, key, bins in _HISTS:
            if m.weight(c) and (m.rotation or c == 'strokes'):
                ha = _hist(query, key, bins)
                H, ok = self.hists[c]
                if ha is None or not ok.any():
                    continue
                if c == 'strokes':
                    cands = [H, H[:, ::-1]] if m.mirror else [H]
                    if m.rotation:
                        sa = float(ha.sum())
                        v = np.zeros(n)
                        if sa > 0:
                            # coefficient de Bhattacharyya de chaque signature avec chaque rotation r du dessin
                            # cherché : Σ_k √(t_rk · c_k) = (√c · √t_r), les deux positifs ; un produit de matrices
                            # par tranches, sans le tableau (signatures × rotations × cases) d'avant
                            rt = np.sqrt(_turns(ha / sa)).T      # (cases, rotations)
                            bc = np.zeros(n)
                            for s0 in range(0, n, CHUNK):
                                Hs = H[s0:s0 + CHUNK]
                                sb = Hs.sum(axis=1)
                                inv = 1.0 / np.where(sb > 0, sb, 1.0)[:, None]
                                for C in ([Hs, Hs[:, ::-1]] if m.mirror else [Hs]):
                                    r = (np.sqrt(C * inv) @ rt).max(axis=1)
                                    bc[s0:s0 + CHUNK] = np.maximum(bc[s0:s0 + CHUNK], np.where(sb > 0, r, 0.0))
                            v = np.maximum(0.0, 1.0 - np.sqrt(np.maximum(0.0, 1.0 - np.minimum(1.0, bc))))
                    else:
                        v = np.max([_vhell(ha, C) for C in cands], axis=0)
                else:
                    v = _vhell(ha, H)
                out[c] = (v, ok)
        qw = query.get('words')
        if m.weight('words') and qw:
            a = set(qw)
            ok = np.array([bool(w) for w in self.words], dtype=bool)
            out['words'] = (np.array([len(a & w) / len(a) if w else 0.0 for w in self.words]), ok)
        if m.weight('contour'):
            out['contour'] = (self._contour(query, m), yes)
        if m.weight('moments'):
            out['moments'] = (self._moments(query, m), yes)
        if m.weight('aspect'):
            if m.rotation:
                out['aspect'] = (_vratio(float(query.get('axes', 1)), self.axes), yes)
            else:
                ra = float(query.get('w', 0)) / max(float(query.get('h', 0)), 1e-12)
                rb = self.w / np.maximum(self.h, 1e-12)
                out['aspect'] = (_vratio(math.atan(ra), np.arctan(rb)), yes)
        if m.weight('count'):
            out['count'] = (_vratio(float(query.get('n', 0)), self.cnt), yes)
        if m.weight('holes'):
            qh = float(query.get('holes', 0))
            out['holes'] = ((np.minimum(qh, self.holes) + 1) / (np.maximum(qh, self.holes) + 1), yes)
        if m.weight('fill'):
            out['fill'] = (np.maximum(0.0, 1.0 - np.abs(float(query.get('fill', 0)) - self.fill)), yes)
        if m.weight('size'):
            if m.rotation:
                out['size'] = (_vratio(float(query.get('size', 0)), self.sz), yes)
            else:
                out['size'] = ((_vratio(float(query.get('w', 0)), self.w) + _vratio(float(query.get('h', 0)), self.h))
                               / 2, yes)
        if m.weight('position'):
            ca = query.get('center') or [0, 0]
            d = np.hypot(self.center[:, 0] - ca[0], self.center[:, 1] - ca[1])
            out['position'] = (np.maximum(0.0, 1.0 - d / np.maximum(np.maximum(float(query.get('size', 0)), self.sz),
                                                                    1e-9)), yes)
        return out

    def scores(self, query: dict, m: Match) -> list:
        """[(score %, ressemblance par critère, pièce)] de chaque fiche, comme `best_score`."""
        best, pick, sims = self.best(query, m)
        return [(float(best[o]),) + self.row(o, pick, sims) for o in range(len(self.recs))]

    def row(self, o: int, pick, sims) -> tuple:
        """(ressemblance par critère, pièce) de la fiche `o` d'après `best`."""
        i = pick[o]
        return ({c: float(v[i]) for c, (v, ok) in sims.items() if ok[i]},
                None if self.part[i] < 0 else int(self.part[i]))

    def best(self, query: dict, m: Match) -> tuple:
        """(score % de chaque fiche, la signature retenue de chacune — le dessin entier ou une pièce —,
        ressemblances de toutes les signatures)."""
        if not self.size:
            return np.zeros(len(self.recs)), np.zeros(len(self.recs), dtype=int), {}
        sims = self.similarities(query, m)
        num, den = np.zeros(self.size), np.zeros(self.size)
        for c, (v, ok) in sims.items():
            w = m.weight(c)
            num += np.where(ok, w * np.clip(v, 0.0, None) ** m.severity, 0.0)
            den += np.where(ok, w, 0.0)
        s = np.round(100.0 * np.where(den > 0, num / np.where(den > 0, den, 1.0), 0.0), 2)
        is_part = self.part >= 0
        s = np.where(is_part, np.round(s * PART_FACTOR, 2), s)
        if not m.parts:
            s = np.where(is_part, -1.0, s)
        # la meilleure signature de chaque fiche ; à égalité, la première (le dessin entier, puis ses pièces) : tri
        # par fiche, score décroissant, rang croissant
        order = np.lexsort((np.arange(self.size), -s, self.owner))
        first = np.ones(self.size, dtype=bool)
        first[1:] = self.owner[order][1:] != self.owner[order][:-1]
        top = order[first]
        best = np.zeros(len(self.recs))
        pick = np.zeros(len(self.recs), dtype=int)
        best[self.owner[top]] = s[top]
        pick[self.owner[top]] = top
        return best, pick, sims


# --- l'index ------------------------------------------------------------------------------------------------------
def key_of(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def default_path() -> pathlib.Path:
    """Le fichier de l'index : à côté des autres caches (VECTORDRIVE_CACHE pour les essais)."""
    from .fonts import cache_file
    return cache_file().parent / INDEX_FILE


def norm_exts(exts) -> tuple:
    """Les extensions « .dxf » en minuscules, sans doublon ; jamais celles lues par un autre logiciel ni les images."""
    out = []
    for e in exts or ():
        e = str(e).strip().lower()
        if not e:
            continue
        e = e if e.startswith('.') else '.' + e
        if e not in out and readable(e):
            out.append(e)
    return tuple(out)


def readable(ext: str) -> bool:
    """Une extension que le cœur lit lui-même (pas par un autre logiciel), qui n'est pas une image."""
    from ..io import registry
    f = registry.by_extension('x' + ext)
    return f is not None and f.reader is not None and f.key not in NEVER_KEYS


def read_drawing(path):
    """Le dessin `path` lu comme à l'ouverture, sans ses plaques de reprise."""
    from ..io import companion
    return companion.open_document(str(path), plates=False)


def describe(doc, params: Params | None = None) -> dict:
    """Ce que l'index retient d'un dessin : signature, dimensions, contours, calques, textes, croquis."""
    params = (params or Params()).clean()
    items = doc_items(doc, params.hidden)
    every_line, texts, smallest = _contours(items, params)
    lines = [(p, c) for p, c, s in every_line if s >= smallest]
    sig = signature_of(lines, params, texts)
    every = 0                                            # tous les contours, même petits ou masqués
    for it in leaves_of(items, True):
        p = getattr(it, 'path', None) or getattr(it, 'outline', None)
        every += len(getattr(p, 'contours', None) or ())
    bb = doc.bbox()
    out = {'sig': sig, 'w': _r(bb[2] - bb[0]) if bb else 0.0, 'h': _r(bb[3] - bb[1]) if bb else 0.0,
           'contours': every, 'layers': clip_layers(doc.layers), 'texts': clip_texts(texts),
           'sketch': sketch(lines, params)}
    parts = parts_of(every_line, params, _frame(lines)) if sig is not None else []
    if parts:                                            # (demande du 03/12) les pièces : une plaque d'une planche
        out['parts'] = parts
    return out


def clip_layers(layers) -> list:
    """Les calques d'un dessin bornés : MAX_LAYERS au plus, noms à LAYER_CHARS caractères."""
    return [{'name': ' '.join(str(getattr(L, 'name', '')).split())[:LAYER_CHARS],
             'objects': len(getattr(L, 'items', ()) or ())} for L in list(layers or ())[:MAX_LAYERS]]


def clip_texts(texts, each: int | None = None, total: int | None = None) -> list:
    """Les textes d'un dessin bornés : chacun à `each` caractères (TEXT_CHARS), tous ensemble à `total`
    (TEXTS_CHARS) ; les blancs répétés réduits."""
    each = TEXT_CHARS if each is None else each
    total = TEXTS_CHARS if total is None else total
    out, used = [], 0
    for t in texts or ():
        t = ' '.join(str(t).split())[:each]
        if not t:
            continue
        if used + len(t) > total:
            break
        out.append(t)
        used += len(t)
    return out


def _valid(rec) -> bool:
    """Une fiche relue du disque de la bonne forme (sinon : écartée, le fichier sera relu)."""
    if not isinstance(rec, dict) or not isinstance(rec.get('path'), str) or not isinstance(rec.get('p'), str):
        return False
    if isinstance(rec.get('size'), bool) or not isinstance(rec.get('size'), int) \
            or not isinstance(rec.get('mtime'), (int, float)):
        return False
    for k in ('w', 'h'):
        if not isinstance(rec.get(k, 0), (int, float)):
            return False
    if not isinstance(rec.get('contours', 0), int) or not isinstance(rec.get('texts', []), list) \
            or not all(isinstance(t, str) for t in rec.get('texts', [])) or not isinstance(rec.get('sketch', []), list):
        return False
    if isinstance(rec.get('at', 0), bool) or not isinstance(rec.get('at', 0), (int, float)):
        return False
    layers = rec.get('layers', [])
    if not isinstance(layers, list) or len(layers) > MAX_LAYERS or not all(
            isinstance(L, dict) and isinstance(L.get('name'), str) and len(L['name']) <= LAYER_CHARS
            and isinstance(L.get('objects', 0), int) and not isinstance(L.get('objects', 0), bool) for L in layers):
        return False
    sig = rec.get('sig')
    if sig is None:
        return 'parts' not in rec
    parts = rec.get('parts', [])
    if not isinstance(parts, list) or len(parts) > MAX_PARTS or not all(_valid_sig(p) for p in parts):
        return False
    return _valid_sig(sig)


def _plain(v: list) -> bool:
    """Rien que des entiers et des décimaux (pas de booléen) : dit d'un coup, sans passer par chaque valeur."""
    return _NUMBERS.issuperset(map(type, v))


def _finite(v: list) -> bool:
    """Rien que des nombres finis, pas de booléen. La somme dit tout d'un coup : infinie ou indéfinie dès qu'une valeur
    l'est ; elle seule trop grande (ou un autre type) : chaque valeur est regardée."""
    if _plain(v):
        try:
            if math.isfinite(sum(v)):
                return True
        except OverflowError:
            pass
    return all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in v)


_NUMBERS = frozenset((int, float))


def _valid_sig(sig) -> bool:
    """Une signature relue du disque de la bonne forme (les descripteurs de version 2 : facultatifs, de la bonne
    forme s'ils y sont)."""
    if not isinstance(sig, dict):
        return False
    every: list = []
    for key, bins in (('d2', D2_BINS), ('rad', RADIAL_BINS), ('ori', STROKE_BINS), ('det', DETAIL_BINS),
                      ('box', 4)):
        v = sig.get(key)
        if v is not None:
            if not (isinstance(v, list) and len(v) == bins):
                return False
            every += v
    if not _finite(every):
        return False
    w = sig.get('words')
    if w is not None and not (isinstance(w, list) and len(w) <= MAX_WORDS and all(isinstance(x, str) for x in w)):
        return False
    if isinstance(sig.get('v', 1), bool) or not isinstance(sig.get('v', 1), int):
        return False
    try:
        nums = [sig[k] for k in ('n', 'holes', 'w', 'h', 'size', 'axes', 'fill')]
        ok = _finite(nums)
        ok = ok and isinstance(sig['eta'], list) and len(sig['eta']) == 7 and isinstance(sig['main'], list) \
            and len(sig['main']) >= 4 and len(sig['main']) % 2 == 0 and isinstance(sig['center'], list) \
            and len(sig['center']) == 2
        every = sig['eta'] + sig['main'] + sig['center'] if ok else []
        ok = ok and (_plain(every) or all(isinstance(v, (int, float)) for v in every))
    except (KeyError, TypeError):
        return False
    return bool(ok)


class ShapeIndex:
    """L'index, gardé dans `path` (JSON). `files` : clé du fichier → fiche (avec l'empreinte `p` des réglages de
    l'indexation : une fiche d'autres réglages est relue à la mise à jour suivante).

    Le verrou `lock` n'est tenu que le temps d'une courte lecture (copie des fiches) ou écriture (une fiche) : jamais
    pendant la lecture d'un fichier ; une recherche, un résumé restent instantanés pendant une mise à jour."""

    def __init__(self, path=None):
        self.path = pathlib.Path(path) if path is not None else default_path()
        self.files: dict = {}
        self.dirty = False
        self.lock = threading.RLock()
        #: une seule mise à jour à la fois
        self.updating = threading.Lock()
        #: la dernière écriture manquée ('' : aucune), dite à l'utilisateur
        self.error = ''
        self._disk = None                                # (taille, date) du fichier tel que lu ou écrit
        self._tombs: dict = {}                           # clé → date de l'oubli (gardées dans le fichier)
        self._saving = threading.Lock()                  # une écriture à la fois (hors du verrou des fiches)
        self._batch = None                               # (empreinte, `Batch`) des fiches de la dernière recherche
        self.load()

    # --- le fichier ------------------------------------------------------------------------------------------
    def _stamp(self):
        try:
            st = os.stat(self.path)
        except OSError:
            return None
        return st.st_size, st.st_mtime_ns

    def _read_disk(self) -> tuple:
        """(fiches, pierres tombales) du fichier ; (None, {}) s'il manque ou ne se lit pas."""
        try:
            data = json.loads(self.path.read_text(encoding='utf-8', errors='surrogatepass'))
        except (OSError, ValueError):
            return None, {}
        if not (isinstance(data, dict) and data.get('version') == VERSION and isinstance(data.get('files'), dict)):
            return None, {}
        files = {k: v for k, v in data['files'].items() if isinstance(k, str) and _valid(v)}   # abîmées : écartées
        tombs = data.get('removed')
        tombs = {k: float(t) for k, t in tombs.items() if isinstance(k, str) and isinstance(t, (int, float))
                 and not isinstance(t, bool) and math.isfinite(t)} if isinstance(tombs, dict) else {}
        return files, tombs

    def load(self) -> None:
        files, tombs = self._read_disk()
        with self.lock:
            self.files = files or {}
            self._tombs = tombs
            self._disk = self._stamp()
            self.dirty = False

    def snapshot(self) -> dict:
        """Une copie des fiches (le temps de la copie seulement sous le verrou)."""
        with self.lock:
            return dict(self.files)

    def save(self) -> bool:
        """Réécrit l'index s'il a changé (remplacement atomique). Sous le verrou, seulement la copie des fiches : la
        relecture du fichier, la fusion et l'écriture se font hors du verrou (une recherche n'attend jamais). Si le
        fichier a changé sur le disque depuis (une autre fenêtre), ses fiches plus récentes sont reprises et ses
        oublis (pierres tombales datées) appliqués aux fiches lues avant : rien n'est écrasé à l'aveugle, rien
        d'oublié ne revient. Rend vrai s'il a été écrit ; un échec est retenu dans `error`."""
        with self._saving:
            with self.lock:
                if not self.dirty:
                    return False
                files, tombs, seen = dict(self.files), dict(self._tombs), self._disk
                self.dirty = False
            adds, drops = {}, {}
            if self._stamp() not in (None, seen):        # écrit ailleurs depuis notre dernière lecture/écriture
                other, otombs = self._read_disk()
                for k, t in otombs.items():
                    if t > tombs.get(k, -1.0):
                        tombs[k] = t
                for k, rec in (other or {}).items():
                    cur = files.get(k)
                    if _at(rec) > (-1.0 if cur is None else _at(cur)) and _at(rec) > tombs.get(k, -1.0):
                        files[k] = adds[k] = rec
                for k in [k for k in files if _at(files[k]) < tombs.get(k, -1.0)]:
                    drops[k] = tombs[k]                  # oubliée ailleurs après sa lecture ici
                    del files[k]
            tombs = _prune(tombs, files)
            tmp = self.path.with_suffix(f'{self.path.suffix}.{os.getpid()}.{threading.get_ident()}.tmp')
            try:
                text = json.dumps({'version': VERSION, 'files': files, 'removed': tombs}, ensure_ascii=False)
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(text, encoding='utf-8', errors='surrogatepass')
                st = os.stat(tmp)                        # le fichier qu'on écrit, pas celui d'un autre entre-temps
                os.replace(tmp, self.path)
            except (OSError, ValueError, TypeError) as ex:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                with self.lock:
                    self.dirty = True                    # à réécrire la fois suivante
                    self.error = f'{type(ex).__name__} : {ex}'
                return False
            with self.lock:
                self._disk = (st.st_size, st.st_mtime_ns)
                for k, rec in adds.items():              # les fiches ont pu changer pendant l'écriture : fusion
                    cur = self.files.get(k)
                    if (cur is None or _at(cur) < _at(rec)) and self._tombs.get(k, -1.0) < _at(rec):
                        self.files[k] = rec
                for k, t in drops.items():
                    cur = self.files.get(k)
                    if cur is not None and _at(cur) < t:
                        del self.files[k]
                for k, t in tombs.items():
                    if t > self._tombs.get(k, -1.0):
                        self._tombs[k] = t
                self._tombs = _prune(self._tombs, self.files)
                self.error = ''
            return True

    # --- mise à jour ------------------------------------------------------------------------------------------
    def update(self, folders, exts=DEFAULT_EXTS, params: Params | None = None, reader=None, hidden=None,
               describer=None) -> dict:
        """Les dossiers `folders` parcourus (sous-dossiers compris ; liens et jonctions jamais suivis) : chaque fichier
        d'une extension de `exts` neuf, changé (taille, date) ou indexé avec d'autres réglages est lu (`reader`,
        d'office `read_drawing`) — ou décrit par `describer(chemin, réglages)` (`ProcessReader` : dans un processus
        de priorité basse) ; lu dans ce fil, une courte pause (`_pause`) suit chaque fichier ;
        les fiches des fichiers disparus et des dossiers retirés sont oubliées (pas celles
        d'un dossier injoignable ou momentanément illisible). Enregistré toutes les SAVE_EVERY fiches ou
        SAVE_SECONDS secondes, et à la fin, même après Annuler (core.progress : ce qui est lu est gardé). Rend les
        comptes : lus, gardés, oubliés, illisibles, annulé, injoignables, erreur d'écriture. `Busy` si une autre
        mise à jour est en cours."""
        from .fav_index import top_roots
        if not self.updating.acquire(blocking=False):
            raise Busy('update already running')
        try:
            params = (params or Params()).clean()
            reader = reader or read_drawing
            exts = tuple(e.lower() for e in exts)
            digest = params.digest()
            stats = {'lus': 0, 'gardes': 0, 'oublies': 0, 'illisibles': 0, 'fichiers': 0, 'annule': False,
                     'injoignables': [], 'erreur': ''}
            last, since = time.monotonic(), 0
            try:
                known = self.snapshot()
                todo, seen, unreadable = [], set(), []
                for root in top_roots(folders):
                    if not os.path.isdir(str(root)):
                        stats['injoignables'].append(str(root))
                        continue
                    for path, st in self._walk(str(root), exts, hidden, unreadable):
                        k = key_of(path)
                        seen.add(k)
                        rec = known.get(k)
                        if (rec is not None and rec.get('size') == st.st_size and rec.get('mtime') == st.st_mtime
                                and rec.get('p') == digest and not outdated(rec)     # (03/12 : descripteurs neufs)
                                and not _AWAY.match(str(rec.get('error') or ''))):   # (26/12 : tenu ce jour-là)
                            stats['gardes'] += 1
                        else:
                            todo.append((k, path, st))
                keep = [key_of(r) for r in stats['injoignables'] + unreadable]
                with self.lock:                          # disparus, ou hors des dossiers choisis
                    now = time.time()
                    for k in [k for k in self.files if k not in seen and not any(_under(k, g) for g in keep)]:
                        del self.files[k]
                        self._tombs[k] = now
                        stats['oublies'] += 1
                        self.dirty = True
                for i, (k, path, st) in enumerate(todo):
                    progress.check()
                    task = progress.current()
                    if task is not None:
                        task.report(i / max(1, len(todo)), f'{i + 1} / {len(todo)} : {os.path.basename(path)}')
                    rec = {'path': path, 'size': st.st_size, 'mtime': st.st_mtime, 'p': digest}
                    try:                                 # (hors du verrou : la lecture peut durer)
                        if describer is not None:        # (dans le processus de lecture, de priorité basse)
                            rec.update(describer(path, params))
                        else:
                            rec.update(describe(reader(path), params))
                    except progress.Cancelled:
                        raise
                    except ReaderLost:                   # processus de lecture tué (mémoire, antivirus…) : aucune
                        progress.check()                 # fiche gardée, le fichier relu à la mise à jour suivante
                        stats['illisibles'] += 1
                        continue
                    except Exception as ex:              # noqa: BLE001 — illisible : retenu, relu s'il change
                        if _is_away(ex):                 # tenu par un autre programme, partage coupé (26/12) : pas
                            progress.check()             # abîmé — aucune fiche, relu à la mise à jour suivante
                            stats['illisibles'] += 1
                            continue
                        name = ex.args[0] if isinstance(ex, ReadFailed) else type(ex).__name__   # (du processus)
                        rec.update({'sig': None, 'error': f'{name} : {str(ex)[:160]}'})
                        stats['illisibles'] += 1
                    rec['at'] = time.time()              # date de la lecture : la plus récente gagne à la fusion
                    with self.lock:
                        self.files[k] = rec
                        self._tombs.pop(k, None)
                        self.dirty = True
                    stats['lus'] += 1
                    since += 1
                    if describer is None:
                        _pause()                         # l'interface reprend la main (verrou de Python)
                    if since >= SAVE_EVERY or time.monotonic() - last >= SAVE_SECONDS:
                        self.save()
                        since, last = 0, time.monotonic()
            except progress.Cancelled:
                stats['annule'] = True
            finally:
                self.save()
            stats['fichiers'] = len(self.snapshot())
            stats['erreur'] = self.error
            return stats
        finally:
            self.updating.release()

    @staticmethod
    def _walk(root: str, exts, hidden=None, unreadable=None):
        """(chemin, stat) des fichiers d'extension `exts` sous `root`, dans l'ordre des noms ; les dossiers qui ne se
        lisent pas (droits, réseau coupé en cours) vont dans `unreadable`."""
        from .fav_index import _reparse
        stack = [root]
        while stack:
            folder = stack.pop()
            progress.check()
            time.sleep(0)                                # (un dossier à la fois : l'interface reprend la main)
            try:
                with os.scandir(folder) as sc:
                    entries = sorted(sc, key=lambda e: e.name.lower())
            except OSError:
                if unreadable is not None:
                    unreadable.append(folder)
                continue
            subs = []
            for e in entries:
                try:
                    if e.name.startswith(('.', '$')) or _reparse(e) or (hidden is not None and hidden(e)):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        subs.append(e.path)
                    elif e.is_file(follow_symlinks=False) and os.path.splitext(e.name)[1].lower() in exts:
                        yield e.path, e.stat(follow_symlinks=False)
                except OSError:
                    continue
            stack.extend(reversed(subs))

    # --- recherche ------------------------------------------------------------------------------------------------
    def records(self, params: Params | None = None, folders=None) -> list:
        """Les fiches à jour (réglages `params`) qui ont une signature, des dossiers `folders` si donnés."""
        digest = (params or Params()).clean().digest()
        keys = [key_of(f) for f in folders] if folders is not None else None
        return [r for k, r in self.snapshot().items() if r.get('sig') and r.get('p') == digest
                and (keys is None or any(_under(k, f) for f in keys))]

    def stale(self, params: Params | None = None, folders=None) -> int:
        """Les fiches indexées avec d'autres réglages (relues à la prochaine mise à jour)."""
        digest = (params or Params()).clean().digest()
        keys = [key_of(f) for f in folders] if folders is not None else None
        return sum(1 for k, r in self.snapshot().items() if r.get('p') != digest
                   and (keys is None or any(_under(k, f) for f in keys)))

    def outdated(self, params: Params | None = None, folders=None) -> int:
        """Les fiches à jour de ces réglages mais aux descripteurs d'une version plus ancienne (relues à la prochaine
        mise à jour, cherchables en attendant)."""
        digest = (params or Params()).clean().digest()
        keys = [key_of(f) for f in folders] if folders is not None else None
        return sum(1 for k, r in self.snapshot().items() if r.get('p') == digest and outdated(r)
                   and (keys is None or any(_under(k, f) for f in keys)))

    def search(self, query: dict, match: Match | None = None, params: Params | None = None, folders=None,
               exclude=(), learn=None) -> list:
        """[(score %, fiche, ressemblance par critère)] des dessins indexés (des dossiers `folders` si donnés) qui
        ressemblent à la signature `query`, du plus semblable au moins semblable, au moins au seuil, au plus
        `limit`. `exclude` : chemins écartés (le dessin lui-même). Une fiche trouvée par l'une de ses pièces est
        rendue copiée, avec `part` (son rang dans `parts`). `learn` (`core.shape_learn.Learner`, demande du 03/12) :
        les poids appris des retours de l'utilisateur, et ses avis sur des recherches semblables."""
        m = (match or Match()).clean()
        bonus = {}
        if learn is not None:
            m = learn.adjust(m)
            bonus = learn.bonuses(query, m)
        skip = {key_of(p) for p in exclude if p}
        keys = [key_of(f) for f in folders] if folders is not None else None
        b = self.batch(params)                           # (toutes les fiches comparées d'un coup : `Batch`)
        best, pick, sims = b.best(query, m)
        cand = []
        for o, k in enumerate(b.keys):
            if k in skip or (keys is not None and not any(_under(k, f) for f in keys)):
                continue
            s = float(best[o])
            if k in bonus:
                s = learn.apply(s, bonus[k])
            if s >= m.threshold:
                cand.append((s, o))
        cand.sort(key=lambda t: (-t[0], b.recs[t[1]]['path'].lower()))
        out = []
        for s, o in cand[:m.limit]:
            row, part = b.row(o, pick, sims)
            rec = b.recs[o]
            out.append((s, rec if part is None else dict(rec, part=part), row))
        return out

    def batch(self, params: Params | None = None) -> 'Batch':
        """Les fiches à jour (réglages `params`) rangées en tableaux (`Batch`), gardées tant qu'elles ne changent
        pas (mêmes fiches : une nouvelle recherche ne refait rien)."""
        digest = (params or Params()).clean().digest()
        recs = [r for r in self.snapshot().values() if r.get('sig') and r.get('p') == digest]
        stamp = (digest, tuple(map(id, recs)))
        cached = self._batch
        if cached is not None and cached[0] == stamp:
            return cached[1]
        b = Batch(recs)                                  # (il garde les fiches : leurs numéros ne resservent pas)
        self._batch = (stamp, b)
        return b

    def find(self, *, width=None, height=None, contours=None, text: str = '', name: str = '', folders=None,
             limit: int = 200) -> list:
        """Les fiches selon des critères : largeur, hauteur, nombre de contours ((mini, maxi), None : sans borne),
        un texte contenu (mots sans casse ni accents), un nom de fichier contenant `name`."""
        def ok(v, rng):
            if not rng:
                return True
            lo, hi = rng
            return (lo is None or v >= lo) and (hi is None or v <= hi)
        words = fold(text).split()
        nm = fold(name)
        keys = [key_of(f) for f in folders] if folders is not None else None
        out = []
        for k, r in self.snapshot().items():
            if 'error' in r or (keys is not None and not any(_under(k, f) for f in keys)):
                continue
            if not (ok(r.get('w', 0), width) and ok(r.get('h', 0), height) and ok(r.get('contours', 0), contours)):
                continue
            if words:
                hay = fold(' '.join(r.get('texts') or ()))
                if not all(w in hay for w in words):
                    continue
            if nm and nm not in fold(os.path.basename(r['path'])):
                continue
            out.append(r)
        out.sort(key=lambda r: r['path'].lower())
        return out[:limit]

    def summary(self, folders=None) -> dict:
        keys = [key_of(f) for f in folders] if folders is not None else None
        recs = [r for k, r in self.snapshot().items() if keys is None or any(_under(k, f) for f in keys)]
        return {'files': len(recs), 'drawings': sum(1 for r in recs if r.get('sig')),
                'unreadable': sum(1 for r in recs if 'error' in r)}


def outdated(rec) -> bool:
    """Une fiche lue avec des descripteurs plus anciens que SIG_VERSION (relue à la mise à jour suivante)."""
    sig = rec.get('sig') if isinstance(rec, dict) else None
    return isinstance(sig, dict) and sig.get('v', 1) < SIG_VERSION


def _at(rec) -> float:
    """La date de lecture d'une fiche (0 : d'avant les dates)."""
    v = rec.get('at', 0) if isinstance(rec, dict) else 0
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def _prune(tombs: dict, files: dict) -> dict:
    """Les pierres tombales encore utiles : de moins de TOMB_DAYS jours, sans fiche relue depuis, MAX_TOMBS au plus
    (les plus récentes)."""
    old = time.time() - TOMB_DAYS * 86400
    out = {k: t for k, t in tombs.items() if t >= old and not (k in files and _at(files[k]) >= t)}
    if len(out) > MAX_TOMBS:
        out = dict(sorted(out.items(), key=lambda kv: -kv[1])[:MAX_TOMBS])
    return out


def _under(key: str, root_key: str) -> bool:
    return key == root_key or key.startswith(root_key.rstrip(os.sep) + os.sep)


_SHARED: dict = {}
_SHARED_LOCK = threading.Lock()


def shared(path=None) -> ShapeIndex:
    """L'index de `path` (d'office celui des données), un seul par fichier pour tout le programme."""
    p = pathlib.Path(path) if path is not None else default_path()
    k = key_of(p)
    with _SHARED_LOCK:
        idx = _SHARED.get(k)
        if idx is None:
            idx = _SHARED[k] = ShapeIndex(p)
        return idx


# --- la lecture des fichiers dans un processus de priorité basse (demande du 01/12) ---------------------------------
def _kernel32():
    """kernel32 avec les types des fonctions de priorité (poignée 64 bits)."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.SetPriorityClass.restype = wintypes.BOOL
    k.GetPriorityClass.argtypes = [wintypes.HANDLE]
    k.GetPriorityClass.restype = wintypes.DWORD
    return k


def lower_priority() -> dict:
    """Le processus courant en priorité basse, sans jamais lever : sous Windows, le mode arrière-plan (ses lectures
    du disque et sa mémoire passent après celles des autres programmes) puis la classe « inactive » (le processeur
    seulement quand les autres n'en veulent pas) — dans cet ordre : le mode arrière-plan remet la classe à
    « normale » ; ailleurs, `os.nice(19)`. Rend ce qui a été fait."""
    done = {'idle': False, 'background': False, 'nice': False}
    if sys.platform == 'win32':
        try:
            k = _kernel32()
            h = k.GetCurrentProcess()
            done['background'] = bool(k.SetPriorityClass(h, PROCESS_MODE_BACKGROUND_BEGIN))
            done['idle'] = bool(k.SetPriorityClass(h, IDLE_PRIORITY_CLASS))
        except (AttributeError, OSError):
            pass
    elif hasattr(os, 'nice'):
        try:
            os.nice(19)
            done['nice'] = True
        except OSError:
            pass
    return done


def priority() -> dict:
    """Le processus courant : son numéro, sa classe de priorité et celle de ses lectures du disque (Windows : 0 très
    basse, en arrière-plan ; 2 normale), ou sa gentillesse (ailleurs)."""
    out = {'pid': os.getpid(), 'class': None, 'io': None, 'nice': None}
    try:
        if sys.platform == 'win32':
            import ctypes
            from ctypes import wintypes
            k = _kernel32()
            h = k.GetCurrentProcess()
            out['class'] = int(k.GetPriorityClass(h))
            nt = ctypes.WinDLL('ntdll')
            nt.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                                                     ctypes.c_void_p]
            v = ctypes.c_ulong(0)
            if nt.NtQueryInformationProcess(h, 33, ctypes.byref(v), 4, None) == 0:   # ProcessIoPriority
                out['io'] = int(v.value)
        elif hasattr(os, 'nice'):
            out['nice'] = os.nice(0)
    except (AttributeError, OSError):
        pass
    return out


def _start_reader(plugins: bool) -> None:
    """Le processus de lecture : en priorité basse d'abord (son chargement aussi), puis préparé comme ceux des calculs
    (formats des plugins, arrêté avec l'application)."""
    lower_priority()
    from . import workers
    workers._start_process(plugins)


#: une fiche « illisible » d'avant le 26/12 dont l'erreur est celle du système (« PermissionError : [Errno 13] … »),
#: pas celle du contenu : le fichier est relu
_AWAY = re.compile(r'\w+ : \[(?:Errno|WinError) ')


def _is_away(ex) -> bool:
    """Le fichier ne s'est pas ouvert (erreur numérotée du système), rien n'est su de son contenu ; un lecteur qui
    refuse un contenu ne lève pas d'erreur numérotée (image abîmée : OSError sans numéro)."""
    if isinstance(ex, ReadFailed):                       # du processus de lecture : (nom, message)
        return _AWAY.match(f'{ex.args[0]} : {ex}') is not None
    return isinstance(ex, OSError) and ex.errno is not None


class ReadFailed(Exception):
    """(Du processus de lecture) le fichier ne se lit pas : `args` = (nom de l'exception, message). Une exception
    d'un lecteur ne repasse pas toujours d'un processus à l'autre (UnreadableFile demande d'autres arguments) : le
    processus de lecture tomberait avec elle."""

    def __str__(self) -> str:
        return str(self.args[-1]) if self.args else ''


def _read_in_process(path: str, params: Params) -> dict:
    """(Dans le processus de lecture) ce que l'index retient du fichier `path`."""
    try:
        return describe(read_drawing(path), params)
    except Exception as ex:                              # noqa: BLE001 — dit à la mise à jour (fichier illisible)
        raise ReadFailed(type(ex).__name__, str(ex)) from None


def _pause() -> None:
    """Après un fichier lu dans le fil de la mise à jour : l'interface reprend la main (verrou de Python)."""
    time.sleep(PAUSE_S)


class ReaderLost(RuntimeError):
    """Le processus de lecture s'est arrêté pendant un fichier (le fichier est dit illisible), ou n'a pas pu être
    lancé."""


_READERS: list = []                                      # (références faibles) les lecteurs dont un processus a vécu
_EXIT_LOCK = threading.Lock()
_EXIT_HOOKED = False


def _watch_exit(reader) -> None:
    """Le processus de `reader` arrêté à la sortie de l'interpréteur, même sans fermeture de la fenêtre : le crochet
    de concurrent.futures (`_python_exit`, joué par `threading._shutdown`) attendrait sinon la fin du fichier en
    cours. Le nôtre est inscrit après le sien (concurrent.futures.process déjà importé) : il est joué avant."""
    global _EXIT_HOOKED
    import weakref
    with _EXIT_LOCK:
        _READERS[:] = [r for r in _READERS if r() is not None]
        _READERS.append(weakref.ref(reader))
        if _EXIT_HOOKED:
            return
        _EXIT_HOOKED = True
    try:
        threading._register_atexit(_kill_readers)
    except (AttributeError, RuntimeError):               # (autre Python, ou sortie déjà commencée)
        import atexit
        atexit.register(_kill_readers)


def _kill_readers() -> None:
    """(Sortie de l'interpréteur) les processus de lecture encore là arrêtés."""
    with _EXIT_LOCK:
        readers = [r() for r in _READERS]
    for r in readers:
        if r is not None:
            try:
                r.kill()
            except Exception:                            # noqa: BLE001 — (déjà parti)
                pass


class ProcessReader:
    """Décrit les fichiers de l'index (`describer` de `ShapeIndex.update`) dans UN processus à part, de priorité
    basse (`_start_reader` → `lower_priority`) : la lecture, l'aplatissement et les signatures ne prennent ni le verrou
    de Python de l'interface ni son processeur. Le processus est lancé au premier fichier et gardé jusqu'à `close`
    (fin de la mise à jour) ; Annuler est regardé pendant l'attente (POLL_S) et `kill` l'arrête aussitôt (le fichier
    en cours laissé). Un processus arrêté pendant un fichier (`ReaderLost`) : aucune fiche pour ce fichier (relu à la
    mise à jour suivante), un processus neuf au suivant. Un processus
    qui ne se lance pas du tout sur ce poste : les fichiers lus dans le fil (`fallback`, avec pauses)."""

    def __init__(self):
        self._pool = None
        self._lock = threading.Lock()
        self.killed = False
        self.fallback = False                            # pas de processus possible : lu dans le fil
        self.ok = 0                                      # réponses du processus
        from . import workers                            # (pris maintenant : à la sortie, `kill` ne pourrait plus
        self._terminate = workers.terminate_pool         # importer workers, qui inscrit un crochet de sortie)

    def _executor(self):
        """(Sous `_lock`) le réservoir d'un processus, fait au besoin."""
        if self._pool is not None and getattr(self._pool, '_broken', False):
            self._pool = None
        if self._pool is None:
            import multiprocessing
            from concurrent.futures import ProcessPoolExecutor
            from .. import plugins as PL
            self._pool = ProcessPoolExecutor(1, mp_context=multiprocessing.get_context('spawn'),
                                             initializer=_start_reader, initargs=(bool(PL.REGISTRY.plugins),))
            _watch_exit(self)
        return self._pool

    def submit(self, fn, *args):
        """`fn(*args)` dans le processus de lecture (fonction du module, données simples), attendu : Annuler regardé
        toutes les POLL_S secondes (le processus arrêté aussitôt) ; `ReaderLost` s'il s'arrête en cours. Le processus
        est lancé sous le verrou que prend `kill` : il ne peut pas lui échapper."""
        from concurrent.futures import CancelledError, wait
        from concurrent.futures.process import BrokenProcessPool
        try:
            with self._lock:
                if self.killed:
                    raise progress.Cancelled()
                fut = self._executor().submit(fn, *args)
        except progress.Cancelled:
            raise
        except (OSError, ImportError, ValueError, RuntimeError) as ex:     # (cassé, ou pas de processus ici)
            if self.killed:
                raise progress.Cancelled() from ex
            self._drop()
            raise ReaderLost(f'processus de lecture : {type(ex).__name__} : {ex}') from ex
        while True:
            try:
                progress.check()
            except progress.Cancelled:
                fut.cancel()
                self.kill()
                raise
            if not wait([fut], timeout=POLL_S).done:
                continue
            try:
                out = fut.result()
            except (CancelledError, BrokenProcessPool) as ex:   # le processus arrêté (ou Annuler)
                if self.killed:
                    raise progress.Cancelled() from ex
                progress.check()
                self._drop()
                raise ReaderLost(f'processus de lecture arrêté ({type(ex).__name__})') from ex
            except Exception:                            # fichier illisible : dit par le processus, qui reste
                self.ok += 1
                raise
            self.ok += 1
            return out

    def __call__(self, path, params: Params) -> dict:
        while not self.fallback:
            try:
                return self.submit(_read_in_process, str(path), params)
            except ReaderLost:
                if self.ok or self._alive():             # il marche : c'est ce fichier qui l'a arrêté
                    raise
                self.fallback = True                     # jamais lancé : la suite lue dans le fil
        out = describe(read_drawing(path), params)
        _pause()
        return out

    def _alive(self) -> bool:
        try:
            self.submit(priority)
        except ReaderLost:
            return False
        return True

    def probe(self) -> dict:
        """Le processus de lecture (lancé au besoin) : son numéro, sa priorité (`priority`)."""
        return self.submit(priority)

    def _drop(self) -> None:
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            self._terminate(pool)

    def kill(self) -> None:
        """Le processus arrêté tout de suite (Annuler, fin de l'application) ; plus rien n'est lu ensuite."""
        with self._lock:
            self.killed = True
            pool, self._pool = self._pool, None
        if pool is not None:
            self._terminate(pool)

    def close(self) -> None:
        """Le processus rendu (fin de la mise à jour)."""
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)


class IndexJob:
    """Une mise à jour de l'index dans un fil de calcul : `task` (avancement, Annuler), `result` (les comptes) ou
    `error` à la fin, `done`. L'interface la suit sans attendre (minuterie) : elle n'est jamais bloquée. Sans `reader`
    ni `describer` (et PROCESS vrai), les fichiers sont lus dans un processus de priorité basse (`ProcessReader`,
    rendu à la fin) ; avec un `reader`, dans le fil (une pause après chaque fichier)."""

    def __init__(self, index: ShapeIndex, folders, exts, params: Params, reader=None, hidden=None, describer=None):
        self.index = index
        self.task = progress.Task('index')
        self.result: dict | None = None
        self.error: BaseException | None = None
        self.done = False
        self._own = describer is None and reader is None and PROCESS
        if self._own:
            describer = ProcessReader()
        self.describer = describer
        self._args = (list(folders), tuple(exts), params, reader, hidden, describer)
        self.thread = threading.Thread(target=self._work, name='vd-index-formes', daemon=True)

    def _work(self) -> None:
        token = progress.attach(self.task)
        try:
            self.result = self.index.update(*self._args)
        except BaseException as ex:                      # noqa: BLE001 — rendue à l'interface
            self.error = ex
        finally:
            if self._own:
                try:
                    self.describer.close()
                except Exception:                        # noqa: BLE001 — (déjà arrêté)
                    pass
            progress.detach(token)
            self.done = True

    def start(self) -> 'IndexJob':
        self.thread.start()
        return self

    def cancel(self) -> None:
        self.task.cancel()
        kill = getattr(self.describer, 'kill', None)
        if kill is not None:                             # le processus de lecture arrêté aussitôt
            kill()

    @property
    def running(self) -> bool:
        return not self.done

    def wait(self, timeout: float | None = None) -> bool:
        self.thread.join(timeout)
        return self.done
