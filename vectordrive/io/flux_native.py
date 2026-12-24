"""Fichiers de tracés par le moteur natif (`vdpathops`, Rust, module `flux`) : écrire les opérateurs d'un tracé (PDF,
AI, EPS, SVG, HPGL), découper un flux PDF, suivre les tracés d'un PostScript, lire un chemin SVG ou des déplacements
HPGL. Mêmes octets écrits et mêmes valeurs lues qu'en Python : nombres arrondis comme `f'{v:.4f}'` (exact, au pair à
égalité).

Repli : le code Python d'origine, resté en place dans chaque module, quand le moteur natif manque ou date d'avant ces
fonctions (`FLUX_API`), quand `sin`, `acos`… de ce Python ne donnent pas les mêmes nombres, quand une écriture sort de
l'ordinaire (chaque fonction rend alors None), ou si la variable d'environnement VECTORDRIVE_FLUX_PYTHON vaut 1."""
from __future__ import annotations

import math
import os

from ..core.geom import _NEW, _SET, Affine, Conic, Contour, Cubic, Line, Path

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version attendue de ces fonctions du moteur natif
API = 1
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_FLUX_PYTHON', '').strip() not in ('', '0')
#: opérateurs d'un tracé : déplacer, droite, courbe, fermer
PDF_WORDS = ('m', 'l', 'c', 'h')
PS_WORDS = ('moveto', 'lineto', 'curveto', 'closepath')
#: ce que `PsWords` sait suivre (codes de `flux.rs`)
PS_KINDS = {**dict.fromkeys(('m', 'mo', 'moveto'), 0), **dict.fromkeys(('l', 'L', 'li', 'lineto'), 1),
            **dict.fromkeys(('c', 'C', 'cv', 'curveto'), 2), **dict.fromkeys(('cp', 'closepath', 'h', 'H'), 3),
            'v': 4, 'V': 4, 'y': 5, 'Y': 5, 'rmoveto': 7, 'rlineto': 8, 'rcurveto': 9}


def _same_numbers() -> bool:
    """Les fonctions de la bibliothèque C donnent-elles ici les mêmes nombres que dans le moteur natif ?"""
    x = 0.37
    for _ in range(60):
        x = (x * 3.7 + 0.31) % 1.0
        if _mod.flux_math(x) != [math.acos(x), math.sin(x), math.cos(x), math.atan2(x, 0.5), x ** 2, math.degrees(x),
                                 math.radians(x)]:
            return False
    return True


def _kit():
    if _mod is None or getattr(_mod, 'FLUX_API', 0) != API or FORCE_PYTHON or not _same_numbers():
        return None
    try:
        return _mod.FluxKit(_NEW, (Line, _SET[:2]), (Cubic, _SET[2:6]), (Conic, _SET[6:]), Contour, math.hypot)
    except TypeError:                                    # autre façon de ranger les segments : en Python
        return None


#: les fonctions natives, ou None : repli Python (les essais le remplacent par None pour comparer)
KIT = _kit()


def _laps(path) -> list:
    return [(c.segments, bool(c.closed)) for c in path.contours]


def lines(path, m: Affine, words: tuple) -> list | None:
    """Les opérateurs de `path` placé par `m`, un par ligne, ou None."""
    if KIT is None:
        return None
    try:
        return KIT.lines(_laps(path), m.to_tuple(), words)
    except (TypeError, OverflowError):
        return None


def svg_d(path, height: float) -> str | None:
    """`svg.path_d`, ou None."""
    if KIT is None:
        return None
    try:
        return KIT.svg(_laps(path), height)
    except (TypeError, OverflowError):
        return None


def svg_path(d: str, m: Affine) -> Path | None:
    """`svg.parse_path`, ou None (chemin illisible compris)."""
    if KIT is None:
        return None
    try:
        got = KIT.svg_path(d, m.to_tuple())
    except (TypeError, ValueError, OverflowError):
        return None
    return None if got is None else Path(got)


def pdf_ops(data) -> list | None:
    """`pdf.fast_operations`, où chaque suite d'opérateurs de tracé est réunie en un seul élément `(suite, None)`, à
    donner à `trace` ; None : à faire en Python."""
    if KIT is None or type(data) is not bytes:
        return None
    return _mod.pdf_ops(data)


def trace(run, b) -> bool:
    """Ajoute la suite `run` au tracé du `PathBuilder` `b` ; faux, sans y avoir touché : à faire en Python."""
    try:
        got = KIT.trace(run, b._cur, b.contours, b.matrix.to_tuple(), b._start, b._pos)
    except (TypeError, OverflowError):
        return False
    if got is None:
        return False
    b._cur, b._start, b._pos = got
    return True


def ps_words(kinds: dict):
    """Les mots de tracé d'un PostScript (`PS_KINDS`), prêts pour `ps_follow`, ou None."""
    return None if KIT is None else _mod.PsWords(kinds)


def ps_follow(words, body: bytes, at: int, b) -> int:
    """Suit dans `body`, depuis `at`, le tracé du `PathBuilder` `b` ; rend où reprendre (`at` : rien de fait)."""
    if b is None or b._pos is None or b._start is None:
        return at
    try:
        at, (b._cur, b._start, b._pos) = words.follow(KIT, body, at, b._cur, b.contours, b._start, b._pos,
                                                      b.matrix.to_tuple())
    except (TypeError, OverflowError):
        pass
    return at


def hpgl_args(raw: bytes, i: int) -> tuple | None:
    """(où finissent les nombres écrits à partir de `i`, ces nombres), ou None ; `raw` : le texte, un octet par
    caractère."""
    return None if KIT is None else _mod.hpgl_args(raw, i)


def hpgl_pen(numbers: list, x: float, y: float, absolute: bool, down: bool, m: Affine) -> tuple | None:
    """(x, y, traits) après `hpgl._Pen.go`, ou None."""
    if KIT is None:
        return None
    try:
        return KIT.pen(numbers, x, y, absolute, down, m.to_tuple())
    except (TypeError, OverflowError):
        return None


def hpgl_track(pts: list, ox: float, oy: float, tol: float, chunk: int, units: float) -> str | None:
    """Les lignes PU et PD d'un tracé en droites (« '' » : rien à écrire), ou None."""
    if KIT is None:
        return None
    try:
        return _mod.hpgl_track(pts, ox, oy, tol, chunk, units)
    except (TypeError, OverflowError):
        return None
