"""Textes et contours par le moteur natif (`vdpathops`, Rust, module `texte`) : ajuster une suite de points par des
Bézier (`fitcurve` : Simplifier, Approximation, points minimaux), mesurer beaucoup de courbes (`geom.batch_lengths`),
chercher la première place libre d'une plaque en grille (`nesting_shape` : imbrication selon la forme).
Mêmes résultats au bit près : mêmes opérations dans le même ordre. Chaque fonction rend None quand c'est au code Python
de faire.

Repli : ce code Python, resté en place, quand le moteur natif manque ou date d'avant ces fonctions (`TEXTE_API`), quand
il ne donne pas ici les mêmes nombres (autre numpy, autre Python : sonde à la première demande), quand une valeur sort
de l'ordinaire, ou si la variable d'environnement VECTORDRIVE_GEOM_PYTHON vaut 1."""
from __future__ import annotations

import numpy as np

from . import geom
from .geom_native import FORCE_PYTHON, _mod

#: version attendue de ces fonctions du moteur natif
API = 1
#: le moteur natif, ou None : tout en Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if getattr(_mod, 'TEXTE_API', 0) == API and not FORCE_PYTHON else None

#: version des mesures faites courbe par courbe (`length`, `holds`), 0 si le moteur date d'avant elles
_VRAP = getattr(_mod, 'VRAP_API', 0)

_SAME: dict = {}                                         # sonde → ce moteur donne-t-il les nombres du code Python ?


def _same(name: str, probe) -> bool:
    """La sonde `probe`, une fois ; pendant qu'elle tourne, tout se fait en Python."""
    got = _SAME.get(name)
    if got is None:
        _SAME[name] = False
        got = _SAME[name] = bool(probe())
    return got


def _probe_fit() -> bool:
    """Quelques courbes de 3 à 700 points, à trois tolérances : les mêmes segments ? (≈ 20 ms)"""
    from . import fitcurve
    for n in (3, 4, 5, 9, 33, 70, 150, 700):
        t = np.linspace(0.0, 3.0, n)
        P = np.column_stack([17.3 * np.cos(t) + 0.21 * np.sin(9.1 * t) + 113.7, 11.9 * np.sin(1.3 * t) - 41.3])
        t0, t1 = fitcurve._unit(P[1] - P[0]), fitcurve._unit(P[-2] - P[-1])
        for tol in (0.3, 0.01, 0.0007):
            want = [fitcurve._to_segment(c, tol) for c in fitcurve.fit_points(P, t0, t1, tol)]
            if _fit(P, t0, t1, tol) != want:
                return False
    return True


def _fit(P, t0, t1, tol: float) -> list | None:
    try:
        got = NATIVE.fit_segments(np.ascontiguousarray(P, float), (float(t0[0]), float(t0[1])),
                                  (float(t1[0]), float(t1[1])), float(tol))
    except (TypeError, ValueError, BufferError):
        return None
    if got is None:
        return None
    return [geom.Line(a, d) if straight else geom.Cubic(a, b, c, d) for straight, a, b, c, d in got]


def fit_segments(P, t0, t1, tol: float) -> list | None:
    """Les segments (droites, cubiques) passant à `tol` des points `P` (n × 2), tangentes imposées ; None : Python."""
    if NATIVE is None or not _same('fit', _probe_fit):
        return None
    return _fit(P, t0, t1, tol)


def _probe_lengths() -> bool:
    """Des cubiques et des coniques de toutes tailles : les longueurs de `geom.batch_lengths` sans moteur natif ?"""
    k = np.arange(1.0, 401.0)
    C = np.column_stack([np.sin(k * (j + 1.37)) * 10.0 ** (k % 7 - 3) for j in range(8)])
    segs = [geom.Cubic((a, b), (c, d), (e, f), (g, h)) for a, b, c, d, e, f, g, h in C.tolist()]
    want = geom.batch_lengths(segs)                      # (en Python : la sonde tourne)
    # poids ≥ 1 : jamais un arc de cercle
    K = np.column_stack([C[:, :6], np.where(k % 3 == 0, 1.0, 1.0 + np.abs(C[:, 6]))])
    arcs = geom.batch_lengths([geom.Conic((a, b), (c, d), (e, f), w) for a, b, c, d, e, f, w in K.tolist()])
    return _lengths(C, *geom._GL_NODES[0]) == want and _lengths(K, *geom._GL_NODES[0]) == arcs


def _lengths(curves, nodes, weights) -> list | None:
    try:
        return NATIVE.curve_lengths(np.array(curves, float), nodes.tolist(), weights.tolist())
    except (TypeError, ValueError, BufferError):
        return None


def curve_lengths(curves: list, nodes, weights) -> list | None:
    """Les longueurs des courbes (cubiques : huit nombres chacune ; coniques : six et leur poids) aux points et poids de
    `geom.batch_lengths` ; None : en Python."""
    if NATIVE is None or not _same('lengths', _probe_lengths):
        return None
    return _lengths(curves, nodes, weights)


def _probe_length() -> bool:
    """Des cubiques et des coniques de toutes tailles : les longueurs de `Cubic.length` et `Conic.length` ? (≈ 20 ms)"""
    k = np.arange(1.0, 33.0)
    C = np.column_stack([np.sin(k * (j + 2.39)) * 10.0 ** (k % 7 - 3) for j in range(8)]).tolist()
    # poids ≥ 1 : jamais un arc de cercle
    K = [(*c[:6], 1.0 + abs(c[6]) * (i % 3)) for i, c in enumerate(C)]
    want = [geom.Cubic(c[:2], c[2:4], c[4:6], c[6:]).length() for c in map(tuple, C)]            # (la sonde tourne : en
    want += [geom.Conic(c[:2], c[2:4], c[4:6], c[6]).length() for c in K]                        # Python)
    return [NATIVE.curve_length(c) for c in C + K] == want


def length(*numbers) -> float | None:
    """La longueur d'une cubique (ses huit nombres) ou d'une conique qui n'est pas un arc de cercle (six et son poids) ;
    None : en Python."""
    if _VRAP != 1 or NATIVE is None or not _same('length', _probe_length):
        return None
    try:
        return NATIVE.curve_length(numbers)
    except (TypeError, ValueError, OverflowError):
        return None


def holds(P, segs: list, basis: list, limit: float) -> bool:
    """`fitcurve._held` garde-t-il `segs` tels quels ? Faux aussi quand c'est au code Python de le dire."""
    if _VRAP != 1 or NATIVE is None:
        return False
    try:
        return NATIVE.fit_holds(np.ascontiguousarray(P, float), [s.end for s in segs],
                                [(*s.p0, *s.p1, *s.p2, *s.p3) if isinstance(s, geom.Cubic) else None for s in segs],
                                basis, limit)
    except (TypeError, ValueError, BufferError):
        return False


def nest_mask(grid) -> object | None:
    """La grille d'un objet (booléens, lignes × colonnes) prête pour `find` de `nest_board`, ou None."""
    return _nest('NestMask', grid)


def nest_board(grid) -> object | None:
    """Les cases occupées d'une plaque ; `find(masque)` : la première place libre (ligne, colonne), ou None."""
    return _nest('NestBoard', grid)


def _nest(name: str, grid):
    if NATIVE is None:
        return None
    try:
        return getattr(NATIVE, name).of(np.ascontiguousarray(grid).view(np.uint8))
    except (TypeError, ValueError, BufferError):
        return None


def flat(seg, tol: float) -> list:
    """`seg.flatten(tol)` (points de l'aplatissement, sans le départ)."""
    kit = geom._GN.KIT
    got = kit.flatten([seg], tol) if kit is not None else None
    return seg.flatten(tol) if got is None else got
