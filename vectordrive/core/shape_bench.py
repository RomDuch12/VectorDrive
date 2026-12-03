"""Banc de mesure de la recherche de dessins semblables (demande du 03/12) : des dessins fabriqués, à la manière des
fichiers TypeEdit — plaques rectangulaires à trous et à textes (au même contour, au contenu différent : les
confusions d'une vraie bibliothèque), logos, pièces —, chacun décliné (déplacé, tourné, agrandi, en miroir, bruité,
posé sur une planche parmi d'autres plaques), mêlés à des dessins de remplissage. Chaque dessin de base est cherché ;
les bons résultats sont ses déclinaisons.

Mesures (`evaluate`) : précision du premier résultat (P@1), précision sur les R premiers (R : le nombre de bonnes
réponses), précision moyenne (MAP), rappel dans les 10 premiers, et — ce que voit l'utilisateur — précision et
rappel des résultats montrés au seuil. `learning` simule des retours de l'utilisateur (bon, mauvais) sur une moitié
des dessins et mesure l'autre moitié (poids appris) et des recherches voisines des dessins jugés (exemples).

Rien n'est lu ni écrit sur le disque : l'index est fait en mémoire. `evaluate(SI)` prend le module de l'index en
argument (le mesurer tel qu'il était, `core.shape_index` d'un arbre plus ancien). Sans Qt."""
from __future__ import annotations

import math
import random

from .document import Document, Shape, Text
from .geom import Affine, Path, circle, polyline, rect, star

#: graine du banc : toujours les mêmes dessins
SEED = 1203
#: les déclinaisons de chaque dessin de base, dans l'ordre
VARIANTS = ('deplace', 'tourne', 'echelle', 'miroir', 'bruit', 'planche')
#: les dessins de remplissage (aucun n'est une bonne réponse)
FILLERS = 30
WORDS = ('ATELIER', 'BUREAU', 'SORTIE', 'ENTREE', 'LOCAL', 'TECHNIQUE', 'ARCHIVES', 'ACCUEIL', 'SALLE', 'NIVEAU',
         'ZONE', 'QUAI', 'STOCK', 'VESTIAIRE', 'CHAUFFERIE', 'ESCALIER', 'PORTE', 'ISSUE', 'SECOURS', 'POMPE')


def _shape(*contours):
    return Shape(path=Path(list(contours)), tool=1)


def _glyph(ch: str, x: float, y: float, h: float):
    """Un signe fabriqué (pas une police) : un contour (ou deux, une lettre à trou) choisi par le caractère."""
    k = ord(ch) % 5
    w = h * 0.6
    if k == 0:
        return [rect(x, y, w, h)]
    if k == 1:
        return [polyline([(x, y), (x + w, y), (x + w / 2, y + h)], True)]
    if k == 2:
        return [circle((x + w / 2, y + h / 2), h / 2), circle((x + w / 2, y + h / 2), h / 4)]
    if k == 3:
        return [polyline([(x, y), (x + w * 0.3, y), (x + w * 0.3, y + h * 0.7), (x + w, y + h * 0.7), (x + w, y + h),
                          (x, y + h)], True)]
    return [polyline([(x, y), (x + w, y + h * 0.2), (x + w, y + h), (x + w * 0.2, y + h * 0.8)], True)]


def text(words: str, x: float, y: float, h: float, curves: bool = False) -> list:
    """Un texte fabriqué : un objet texte (ses mots retenus, son contour donné : aucune police lue) ou, `curves`,
    ses signes en courbes (un texte vectorisé)."""
    outs, cx = [], x
    for ch in words:
        if ch != ' ':
            outs.extend(_glyph(ch, cx, y, h))
        cx += h * 0.75
    if curves:
        return [_shape(c) for c in outs]
    return [Text(text=words, size=h, outline=Path(outs))]


def gear(r: float, teeth: int, depth: float):
    pts = []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4)
        rr = r if (i // 2) % 2 == 0 else r - depth
        pts.append((rr * math.cos(a), rr * math.sin(a)))
    return polyline(pts, True)


def heart(s: float):
    pts = []
    for i in range(60):
        t = 2 * math.pi * i / 60
        pts.append((s * 16 * math.sin(t) ** 3 / 16,
                    s * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)) / 16))
    return polyline(pts, True)


def crescent(r: float):
    pts = [(r * math.cos(a), r * math.sin(a)) for a in [math.pi * (0.25 + 1.5 * i / 30) for i in range(31)]]
    r2 = r * 0.8
    pts += [(r * 0.45 + r2 * math.cos(a), r2 * math.sin(a))
            for a in [math.pi * (1.75 - 1.5 * i / 30) for i in range(31)]][1:-1]
    return polyline(pts, True)


def holes(pts, r: float):
    return [circle(p, r) for p in pts]


def plate(w, h, r, hole_pts, lines, curves=False, extra=()):
    """Une plaque : son contour (rectangle à coins arrondis `r`), ses trous, ses lignes de texte, `extra`."""
    items = [_shape(rect(0, 0, w, h, r), *holes(hole_pts, 1.5))]
    n = len(lines)
    for i, words in enumerate(lines):
        th = h * 0.18
        y = h - (i + 1) * h / (n + 1) - th / 2
        x = (w - len(words) * th * 0.75) / 2
        items += text(words, x, y, th, curves)
    return items + list(extra)


def corners(w, h, m=5.0):
    return [(m, m), (w - m, m), (w - m, h - m), (m, h - m)]


def bases() -> dict:
    """Les dessins de base : nom → objets."""
    d = {}
    d['plaque_a'] = plate(80, 30, 3, corners(80, 30), ['ATELIER NORD', 'SORTIE 12'])
    d['plaque_b'] = plate(80, 30, 3, [(5, 15), (75, 15)], ['BUREAU SUD'])
    d['plaque_c'] = plate(80, 30, 3, [], ['QUALITE PLUS'], extra=[_shape(star((12, 15), 9, 4, 5))])
    d['plaque_d'] = plate(80, 30, 0, corners(80, 30), ['DANGER'], curves=True)
    d['plaque_e'] = plate(80, 30, 3, corners(80, 30), ['ATELIER OUEST', 'SORTIE 14'])
    d['ronde'] = [_shape(circle((0, 0), 25), *holes([(0, 18), (-15.6, -9), (15.6, -9)], 2))] + \
        text('VANNE 3', -12, -3, 6)
    d['etoile'] = [_shape(star((0, 0), 20, 8, 5), circle((0, 0), 4))]
    d['engrenage'] = [_shape(gear(20, 12, 3), circle((0, 0), 5), *holes([(10, 0), (-10, 0), (0, 10), (0, -10)], 1.5))]
    d['fleche'] = [_shape(polyline([(0, 4), (25, 4), (25, 10), (40, 0), (25, -10), (25, -4), (0, -4)], True))]
    d['equerre'] = [_shape(polyline([(0, 0), (30, 0), (30, 10), (10, 10), (10, 40), (0, 40)], True))]
    d['croissant'] = [_shape(crescent(20))]
    d['coeur'] = [_shape(heart(20))]
    d['fenetre'] = [_shape(rect(0, 0, 100, 50), rect(30, 15, 40, 20),
                           *holes([(8, 8), (50, 8), (92, 8), (8, 42), (50, 42), (92, 42)], 2))]
    d['hexa'] = [_shape(polyline([(20 * math.cos(math.pi * i / 3), 20 * math.sin(math.pi * i / 3))
                                  for i in range(6)], True))] + text('EXIT', -11, -4, 8, curves=True)
    d['cadre'] = [_shape(rect(0, 0, 90, 60), rect(5, 5, 80, 50)),
                  _shape(gear(10, 8, 2).transformed(Affine.translation(45, 30)))]
    d['blason'] = [_shape(polyline([(0, 40), (30, 40), (30, 15), (15, 0), (0, 15)], True),
                           star((15, 22), 8, 3.5, 5))]
    return d


def filler(rng: random.Random) -> list:
    """Un dessin de remplissage : une plaque (taille, trous, mots au hasard) ou un polygone quelconque."""
    if rng.random() < 0.6:
        w, h = rng.choice([(80, 30), (60, 25), (100, 40), (80, 30), (50, 50)])
        nh = rng.choice([0, 2, 4, 4, 6])
        hp = corners(w, h)[:nh] if nh <= 4 else corners(w, h) + [(w / 2, 5), (w / 2, h - 5)]
        lines = [' '.join(rng.sample(WORDS, rng.randint(1, 2))) for _ in range(rng.randint(1, 2))]
        return plate(w, h, rng.choice([0, 2, 3]), hp, lines, curves=rng.random() < 0.3)
    n = rng.randint(5, 11)
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        rr = rng.uniform(10, 25)
        pts.append((rr * math.cos(a), rr * math.sin(a)))
    return [_shape(polyline(pts, True))]


def transformed(items, m: Affine) -> list:
    return [it.transformed(m) for it in items]


def _jitter_contour(c, rng, amp):
    pts = c.flatten(max(amp, 1e-3))
    out = []
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        for t in (0.0, 0.5):                             # chaque segment coupé en deux
            out.append((x0 + (x1 - x0) * t + rng.uniform(-amp, amp), y0 + (y1 - y0) * t + rng.uniform(-amp, amp)))
    if not c.closed:
        out.append(tuple(pts[-1]))
    return polyline(out, bool(c.closed))


def jittered(items, rng: random.Random, rel: float = 0.004) -> list:
    """Les contours aplatis, coupés autrement et bruités (rel : part de la taille du dessin)."""
    bb = _bbox(items)
    amp = rel * math.hypot(bb[2] - bb[0], bb[3] - bb[1])
    out = []
    for it in items:
        if isinstance(it, Text):
            t = Text(text=it.text, size=it.size, outline=Path([_jitter_contour(c, rng, amp) for c in it.outline.contours]))
            out.append(t)
        else:
            out.append(_shape(*[_jitter_contour(c, rng, amp) for c in it.path.contours]))
    return out


def _bbox(items):
    bs = [it.bbox() for it in items if it.bbox()]
    return (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))


def sheet(main, rng: random.Random, others: int = 5) -> list:
    """Une planche : `main` parmi `others` dessins de remplissage, rangés en grille, dans le contour de la planche."""
    pieces = [main] + [filler(rng) for _ in range(others)]
    rng.shuffle(pieces)
    out, x, y, row = [], 10.0, 10.0, 0.0
    for i, p in enumerate(pieces):
        bb = _bbox(p)
        out += transformed(p, Affine.translation(x - bb[0], y - bb[1]))
        x += bb[2] - bb[0] + 15
        row = max(row, bb[3] - bb[1])
        if i % 3 == 2:
            x, y, row = 10.0, y + row + 15, 0.0
    bb = _bbox(out)
    out.insert(0, _shape(rect(0, 0, bb[2] + 10, bb[3] + 10)))
    return out


def variant(name: str, items, rng: random.Random) -> list:
    if name == 'deplace':
        return transformed(items, Affine.translation(rng.uniform(-500, 500), rng.uniform(-500, 500)))
    if name == 'tourne':
        return transformed(items, Affine.rotation(rng.uniform(20, 160)))
    if name == 'echelle':
        return transformed(items, Affine.rotation(90) @ Affine.scaling(rng.choice([0.4, 0.6, 2.0, 3.0])))
    if name == 'miroir':
        return transformed(items, Affine.translation(200, 0) @ Affine.mirror_y(0))
    if name == 'bruit':
        return jittered(items, rng)
    if name == 'planche':
        return sheet(items, rng)
    raise ValueError(name)


def collection(seed: int = SEED):
    """(requêtes {base: objets}, dessins [(chemin, base ou None, objets)]) du banc."""
    rng = random.Random(seed)
    queries = bases()
    drawings = []
    for b, items in queries.items():
        for v in VARIANTS:
            drawings.append((f'banc/{b}/{v}.vdz', b, variant(v, items, rng)))
    for i in range(FILLERS):
        drawings.append((f'banc/remplissage/{i:02d}.vdz', None, filler(rng)))
    return queries, drawings


def build_index(SI, drawings, params=None, path=None):
    """Un index en mémoire (`SI.ShapeIndex` sur un fichier jamais écrit) des `drawings`."""
    import os
    import tempfile
    params = (params or SI.Params()).clean()
    idx = SI.ShapeIndex(path or os.path.join(tempfile.gettempdir(), f'vd_banc_{os.getpid()}_jamais_ecrit.json'))
    idx.files = {}
    digest = params.digest()
    for p, _b, items in drawings:
        doc = Document()
        for it in items:
            doc.add(it)
        rec = {'path': p, 'size': 1, 'mtime': 0.0, 'p': digest, 'at': 0.0}
        rec.update(SI.describe(doc, params))
        idx.files[SI.key_of(p)] = rec
    return idx


def rank(SI, idx, query, match, params, learn=None) -> list:
    """Les chemins de tous les dessins indexés, du plus semblable au moins semblable, et leur score."""
    import dataclasses
    m = dataclasses.replace(match, threshold=0.0, limit=100000)
    kw = {'learn': learn} if learn is not None else {}
    return [(r['path'], s) for s, r, _sims in idx.search(query, m, params, **kw)]


def measure(ranked, relevant: set, threshold: float) -> dict:
    hits, ap = 0, 0.0
    for i, (p, _s) in enumerate(ranked, 1):
        if p in relevant:
            hits += 1
            ap += hits / i
    R = len(relevant)
    top = [p for p, _s in ranked]
    shown = [p for p, s in ranked if s >= threshold]
    good = sum(1 for p in shown if p in relevant)
    return {'p1': 1.0 if top and top[0] in relevant else 0.0, 'rprec': sum(1 for p in top[:R] if p in relevant) / R,
            'map': ap / R, 'r10': sum(1 for p in top[:10] if p in relevant) / R,
            'pseuil': good / len(shown) if shown else 0.0, 'rseuil': good / R,
            'planche': 1.0 if any(p.endswith('/planche.vdz') and p in relevant for p in top[:R]) else 0.0}


def mean(rows) -> dict:
    keys = rows[0].keys() if rows else ()
    return {k: round(sum(r[k] for r in rows) / len(rows), 3) for k in keys}


def evaluate(SI, match=None, params=None, seed: int = SEED, learn=None, data=None) -> dict:
    """Les mesures du banc pour le module d'index `SI` (moyennes sur les dessins de base cherchés) ; `data` :
    (requêtes, index, dessins) déjà faits."""
    params = (params or SI.Params()).clean()
    match = (match or SI.Match()).clean()
    queries, idx, drawings = data or prepare(SI, params, seed)
    rows = []
    for b, items in queries.items():
        rel = {p for p, bb, _i in drawings if bb == b}
        q = SI.signature(items, params)
        rows.append(measure(rank(SI, idx, q, match, params, learn), rel, match.threshold))
    return mean(rows)


def prepare(SI, params=None, seed: int = SEED):
    params = (params or SI.Params()).clean()
    queries, drawings = collection(seed)
    return queries, build_index(SI, drawings, params), drawings


def learning(SI, learner, match=None, params=None, seed: int = SEED, rounds: int = 3, top: int = 10) -> list:
    """Retours simulés : à chaque tour, chaque dessin de base de rang pair est cherché, ses `top` premiers résultats
    jugés (bon : une de ses déclinaisons, mauvais sinon) ; mesuré avant le premier tour et après chacun, sur :
    - `jugees` : les dessins jugés, cherchés de nouveau sous une autre forme (tournés de 45°, agrandis 1,5 fois) — les
      exemples jouent, et les poids appris ;
    - `autres` : les dessins de rang impair, jamais jugés — seuls les poids appris jouent.
    Rend [(tour, mesures jugées, mesures autres, multiplicateurs)]."""
    params = (params or SI.Params()).clean()
    match = (match or SI.Match()).clean()
    queries, idx, drawings = prepare(SI, params, seed)
    names = list(queries)
    judged, others = names[0::2], names[1::2]
    turn = Affine.rotation(45) @ Affine.scaling(1.5)

    def score_on(group, again):
        rows = []
        for b in group:
            rel = {p for p, bb, _i in drawings if bb == b}
            items = transformed(queries[b], turn) if again else queries[b]
            q = SI.signature(items, params)
            rows.append(measure(rank(SI, idx, q, match, params, learner), rel, match.threshold))
        return mean(rows)
    out = [(0, score_on(judged, True), score_on(others, False), learner.multipliers(match))]
    for t in range(1, rounds + 1):
        for b in judged:
            rel = {p for p, bb, _i in drawings if bb == b}
            q = SI.signature(queries[b], params)
            m = dataclasses_replace(match, threshold=0.0, limit=top)
            for s, r, sims in idx.search(q, m, params, learn=learner):
                learner.add(q, r['path'], 1 if r['path'] in rel else -1, sims, save=False)
        out.append((t, score_on(judged, True), score_on(others, False), learner.multipliers(match)))
    return out


def dataclasses_replace(obj, **kw):
    import dataclasses
    return dataclasses.replace(obj, **kw)
