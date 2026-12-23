"""Mise en page du BAT quand la face n'est pas seule (demande du 20/12 : « Dos gravure prend plus de place que les logos
eux-mêmes, sa place doit être à coté du logo 1:1 ; ajout possible vue iso ») : la face 'F', le dos 'B', la vue
isométrique 'I' et l'agrandissement 'E' de la face rangés dans la place du dessin.

Ce qui compte, dans l'ordre : la face à la plus grande échelle permise (1:1 d'abord), le dos à la même échelle qu'elle
(jamais agrandi : au plus 1:1 ; réduit seulement s'il ne tient pas), à côté d'elle plutôt que dessous, puis
l'agrandissement de la face aussi grand que possible, la vue isométrique dans ce qui reste."""
from __future__ import annotations

#: entre deux vues : côte à côte (les cotes de celle de droite), l'une sur l'autre (cotes et légendes)
GAP_H, GAP_V = 20.0, 23.0
#: un dos réduit plus que cela par rapport à la face : c'est la face qu'on réduit avec lui
BACK_LEAST = 1 / 2.5
#: agrandissements de la face essayés, près d'un dos ou d'une vue isométrique
ENLARGEMENTS = (20, 10, 8, 6, 5, 4, 3, 2.5, 2)
#: largeurs essayées pour la vue isométrique, en part de la place ; celle qui suffit ; hauteur / largeur du dessus
ISO_PARTS = (0.5, 0.42, 0.35, 0.28, 0.22)
ISO_ENOUGH = 0.3
#: plusieurs vues isométriques (22/12) : parts de la place essayées, largeur d'une vue au moins (mm)
ISO_MANY, ISO_CELL = (1.0, 0.75, 0.5, 0.42, 0.35), 16.0


def iso_sizes(aw: float, iso: float, count: int) -> list:
    """Les places essayées pour les vues isométriques : [(largeur, hauteur, vues par rangée, largeur d'une vue)]."""
    from .proof_iso import GAP, NAME
    if not iso:
        return [(0.0, 0.0, 1, 0.0)]
    if count <= 1:
        return [(aw * p, aw * p * iso, 1, aw * p) for p in ISO_PARTS]
    out = []
    for w in (aw * p for p in ISO_MANY):
        for cols in range(1, count + 1):
            cell = (w - GAP * (cols - 1)) / cols
            if cell >= ISO_CELL:
                out.append((w, -(-count // cols) * (cell * iso + NAME), cols, cell))
    return out or [(aw, -(-count // 4) * (aw / 4 * iso + NAME), 4, aw / 4 - GAP)]


def _trees(back: bool, iso: bool) -> list:
    """Les rangements essayés : ('h', de gauche à droite) ou ('v', de haut en bas), les préférés d'abord."""
    if back and iso:
        return [('h', 'F', 'B', 'I'), ('h', 'F', ('v', 'B', 'I')), ('v', ('h', 'F', 'B'), 'I'),
                ('h', ('v', 'F', 'B'), 'I'), ('v', 'F', ('h', 'B', 'I')), ('v', 'F', 'B', 'I')]
    other = 'B' if back else 'I'
    return [('h', 'F', other), ('v', 'F', other)]


def beside(tree) -> bool:
    """Le dos est-il à côté de la face (pas dessous) ?"""
    if isinstance(tree, str):
        return False
    if tree[0] == 'h' and 'F' in tree and any(t == 'B' or (not isinstance(t, str) and 'B' in t) for t in tree[1:]):
        return True
    return any(beside(t) for t in tree[1:])


def size(tree, dims: dict) -> tuple:
    if isinstance(tree, str):
        return dims[tree]
    got = [size(t, dims) for t in tree[1:]]
    if tree[0] == 'h':
        return sum(w for w, _h in got) + GAP_H * (len(got) - 1), max(h for _w, h in got)
    return max(w for w, _h in got), sum(h for _w, h in got) + GAP_V * (len(got) - 1)


def place(tree, dims: dict, box: tuple) -> dict:
    """{vue: (x0, y0, x1, y1)} : chacune dans sa part de `box`, ce qui reste partagé entre elles."""
    if isinstance(tree, str):
        return {tree: box}
    x0, y0, x1, y1 = box
    kids = tree[1:]
    got = [size(t, dims) for t in kids]
    out = {}
    if tree[0] == 'h':
        more = (x1 - x0 - size(tree, dims)[0]) / len(kids)
        for t, (w, _h) in zip(kids, got):
            out.update(place(t, dims, (x0, y0, x0 + w + more, y1)))
            x0 += w + more + GAP_H
    else:
        more = (y1 - y0 - size(tree, dims)[1]) / len(kids)
        for t, (_w, h) in zip(kids, got):
            out.update(place(t, dims, (x0, y1 - h - more, x1, y1)))
            y1 -= h + more + GAP_V
    return out


def arrange(box: tuple, face: tuple, scales, back: tuple | None, legend: float, reductions, iso: float,
            enlargements=(), isos: int = 1) -> dict:
    """Le meilleur rangement dans `box` : {'k' (échelle de la face), 'kb' (du dos), 'ke' (de l'agrandissement, 0 : pas
    de place), 'cols' (vues isométriques par rangée), 'zones' : {'F', 'B', 'I', 'E'}}. `face`, `back` :
    (largeur, hauteur) vraies ; `scales` : les échelles
    de la face permises, de la plus grande à la plus petite ; `legend` : largeur de la légende du dos (mm) ;
    `reductions` : celles qu'on peut donner au dos ; `iso` : hauteur / largeur de la vue isométrique (0 : sans),
    `isos` : leur nombre ; `enlargements` : agrandissements de la face essayés. Rien ne tient : la plus petite
    échelle, vues serrées."""
    aw, ah = box[2] - box[0], box[3] - box[1]
    FW, FH = face
    sizes = iso_sizes(aw, iso, isos)
    best = None
    for k in scales:
        target = min(1.0, k)
        backs = [target] + [r for r in reductions if target * BACK_LEAST - 1e-9 <= r < target - 1e-9] if back else [0.0]
        for kb in backs:
            for tree in _trees(bool(back), bool(iso)):
                for wi, hi, cols, cell in sizes:
                    dims = {'F': (FW * k, FH * k), 'I': (wi, hi)}
                    if back:
                        dims['B'] = (max(back[0] * kb, legend), back[1] * kb)
                    w, h = size(tree, dims)
                    if w > aw + 1e-6 or h > ah + 1e-6:
                        continue
                    ke, whole = 0.0, tree
                    for e in enlargements:               # au-dessus (ou à droite) du groupe, à la plus grande échelle
                        over = h + GAP_V + FH * e <= ah and FW * e <= aw
                        right = w + GAP_H + FW * e <= aw and FH * e <= ah
                        if over or right:
                            ke, whole = e, ('v', 'E', tree) if over else ('h', tree, 'E')
                            break
                    score = (kb, beside(tree), min(cell, ISO_ENOUGH * aw), ke, cell)
                    if best is None or score > best[0]:
                        best = (score, k, kb, ke, whole, dict(dims, E=(FW * ke, FH * ke)), cols)
        if best is not None:
            break
    if best is None:
        k = scales[-1]
        kb = min(1.0, k)
        last = min(sizes, key=lambda e: e[1])
        tree = _trees(bool(back), bool(iso))[-1]
        dims = {'F': (FW * k, FH * k), 'I': last[:2], 'B': (0.0, 0.0)}
        if back:
            dims['B'] = (back[0] * kb, back[1] * kb)
        best = (None, k, kb, 0.0, tree, dims, last[2])
    _s, k, kb, ke, tree, dims, cols = best
    return {'k': k, 'kb': kb, 'ke': ke, 'cols': cols, 'zones': place(tree, dims, box), 'tient': _s is not None}


def largest(box: tuple, face: tuple, back: tuple | None, legend: float, reductions, iso: float,
            isos: int = 1) -> float:
    """La plus grande échelle de la face qui laisse tenir le dos (à la même échelle, au plus 1:1) et la vue isométrique :
    « ajustée à la page »."""
    aw, ah = box[2] - box[0], box[3] - box[1]
    lo, hi = 0.0, min(aw / max(face[0], 1e-9), ah / max(face[1], 1e-9))
    for _ in range(40):
        k = (lo + hi) / 2
        if arrange(box, face, (k,), back, legend, (), iso, (), isos)['tient']:
            lo = k
        else:
            hi = k
    return lo or hi


def tight(zone: tuple, h: float, above: float = 6.0) -> tuple:
    """La zone d'une vue haute de `h`, serrée sur elle (son libellé s'écrit juste au-dessus de la zone)."""
    x0, y0, x1, y1 = zone
    mid, half = (y0 + y1) / 2, h / 2 + above
    return (x0, max(y0, mid - half), x1, min(y1, mid + half))
