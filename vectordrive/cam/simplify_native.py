"""Simplification des passes 3D par le moteur natif (`vdpathops`, Rust, module `simplify`) : les points alignés à la
tolérance près retirés de chaque ligne des finitions, ébauches et reprises 3D (`advanced._simplify`, appelé ligne
par ligne par `cam/mill3d.py`). C'est le même parcours que le code Python, avec les mêmes opérations flottantes dans
le même ordre (`sum` compensée de Python, `pow` de la bibliothèque C pour `** 2`, racine carrée) : les points gardés
sont identiques au bit près, donc les parcours aussi.

Repli : le code Python d'origine, tel quel, quand le moteur natif manque, est d'une version sans ces fonctions
(`SIMPLIFY_API`), reçoit autre chose qu'une liste de triplets de flottants (ou des lignes numpy float64), une
coordonnée non finie ou énorme, quand la sonde du premier appel trouve un écart avec Python (autre version de Python,
autre bibliothèque C), ou si la variable d'environnement VECTORDRIVE_SIMPLIFIE_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import os
import struct
import threading

from ..core.numpy_tard import np

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version des fonctions de simplification attendue du moteur natif (2 : points remis, `within`)
API = 2
#: forcer le calcul Python (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_SIMPLIFIE_PYTHON', '').strip() not in ('', '0')
#: le moteur natif, ou None : repli Python (les essais le remplacent par None pour comparer)
NATIVE = _mod if _mod is not None and getattr(_mod, 'SIMPLIFY_API', 0) >= API and not FORCE_PYTHON else None

_LOCK = threading.Lock()
_SURE = None                                     # le moteur dont la sonde a réussi
_ERRORS = (TypeError, ValueError, OverflowError, BufferError, MemoryError)


def within(pts: list, kept: list, tol) -> list:
    """`kept` (rangs croissants dans `pts`, premier et dernier compris) complété des rangs qu'il faut pour qu'aucun
    point ne soit à plus de `tol` du trajet : entre deux points gardés, le plus éloigné est remis, et ainsi de suite
    de part et d'autre. Le premier tri ne regarde qu'un point à la fois : sur une courbe douce, les écarts
    s'additionnaient (24/12 : 0,5 mm mordu dans un dôme de rayon 100). Rien à remettre : `kept` lui-même. Même calcul
    dans le moteur natif (`simplify.rs`)."""
    todo = [(a, b) for a, b in zip(kept, kept[1:]) if b - a > 1]
    if not todo:
        return kept
    try:
        P = np.array(pts, dtype=np.float64)
        lim = float(tol) + 1e-9                      # l'arrondi ne remet pas un point jugé à la tolérance
    except (TypeError, ValueError, OverflowError):
        return kept
    if not np.abs(P).max() < 1e60:                   # valeurs folles : les carrés déborderaient
        return kept
    add = []
    while todo:
        a, b = todo.pop()
        d, v = P[b] - P[a], P[a + 1:b] - P[a]
        L2 = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
        if L2 > 0:
            t = np.clip((v[:, 0] * d[0] + v[:, 1] * d[1] + v[:, 2] * d[2]) / L2, 0.0, 1.0)
            v = v - t[:, None] * d
        e2 = v[:, 0] * v[:, 0] + v[:, 1] * v[:, 1] + v[:, 2] * v[:, 2]
        k = int(e2.argmax())
        if e2[k] > lim * lim:
            k += a + 1
            add.append(k)
            todo += [s for s in ((a, k), (k, b)) if s[1] - s[0] > 1]
    return sorted(kept + add) if add else kept


def _tol(tol):
    """La tolérance en flottant, ou None : seul le code Python sait la prendre (la comparaison d'un entier exact
    à un flottant n'est la même que si l'entier tient dans un flottant)."""
    if type(tol) is float:
        return tol
    if type(tol) is int and abs(tol) < 2 ** 53:
        return float(tol)
    return None


def _line(a) -> bool:
    return type(a) is np.ndarray and a.dtype == np.float64 and a.ndim == 1


def _simplify(nat, pts, tol):
    t = _tol(tol)
    if t is None:
        return None
    try:
        return nat.simplify3d(pts, t)
    except _ERRORS:
        return None


def _row(nat, xs, y, zs, idx, tol):
    t = _tol(tol)
    if t is None or type(idx) is not range or idx.step not in (1, -1) or type(y) is not float \
            or not (_line(xs) and _line(zs)):
        return None
    try:
        return nat.simplify3d_row(xs, y, zs, idx.start, idx.stop, idx.step, t)
    except _ERRORS:
        return None


def _bits(v: float) -> bytes:
    return struct.pack('<d', v)


def _probe_values() -> list:
    """Triplets de la sonde : de 1e-12 à 1e12, compensations utiles (b ≈ -a), carrés où `pow` et `x * x`
    diffèrent sous Windows."""
    out = [(float.fromhex(h), 1.0, -1.0) for h in ('0x1.31d8e56df223bp-37', '-0x1.5904913fe35b5p+6',
                                                    '0x1.e7f65d47a11b3p+24', '0x1.4b3f06e4c923cp+36',
                                                    '0x1.4ad2da1fcaf68p+12', '-0x1.2f60b884745fep-11',
                                                    '0x1.574b5fbae62ccp-23', '0x1.519a8d573c9e7p+26')]
    k = np.arange(1, 3001, dtype=np.uint64)
    u = ((k * np.uint64(2654435761)) % np.uint64(2 ** 32)).astype(float) / 2.0 ** 32 - 0.5
    v = ((k * np.uint64(40503) + np.uint64(12345)) % np.uint64(2 ** 16)).astype(float) / 2.0 ** 16 - 0.5
    s = 10.0 ** ((k % np.uint64(25)).astype(float) - 12.0)
    for i in range(len(k)):
        a, b = float(u[i] * s[i]), float(v[i] * s[i])
        out.append((a, -a * (1.0 + b * 1e-9) if i % 3 == 0 else b, float(u[(i * 7) % len(k)])))
    return out


def _probe_rows():
    """Lignes de la sonde : bruit autour de la tolérance, points confondus, hélice, marches, retours en arrière."""
    t = np.linspace(0.0, 1.0, 400)
    yield [(float(x), 2.5, float(z)) for x, z in zip(20.0 * t, 0.01 * np.sin(91.0 * t) - 1.0)]
    yield [(float(x), float(y), float(z)) for x, y, z in zip(5.0 * np.cos(9 * t), 5.0 * np.sin(9 * t), -3.0 * t)]
    yield [(1.0, 1.0, 0.0)] * 5 + [(2.0, 1.0, 0.0), (2.0, 1.0, 0.0), (3.0, 1.0, -0.5), (4.0, 1.0, -0.5)]
    yield [(float(x), -7.0, float(np.floor(x * 3.0) * -0.1)) for x in 10.0 * t]
    yield [(float(x), 0.0, 0.0) for x in np.r_[np.linspace(0, 5, 50), np.linspace(5, 2, 30)]]


def _probe(nat) -> bool:
    """Le moteur rend-il, au bit près, `sum` et `** 2` de Python et les mêmes points gardés que le code Python sur
    quelques lignes ? Pendant la sonde, `advanced._simplify` prend le code Python."""
    global NATIVE
    from . import advanced as A
    vals = _probe_values()
    got = nat.simplify3d_probe(vals)
    if len(got) != len(vals):
        return False
    for (a, b, c), (s, p) in zip(vals, got):
        if _bits(s) != _bits(sum(v for v in (a, b, c))) or _bits(p) != _bits(a ** 2):
            return False
    NATIVE = None
    try:
        for pts in _probe_rows():
            for tol in (0.001, 0.005, 0.02):
                want = A._simplify(list(pts), tol)
                if _simplify(nat, list(pts), tol) != want:
                    return False
        t = np.linspace(-3.0, 4.0, 300)
        xs, zs = np.ascontiguousarray(t * 2.0), np.ascontiguousarray(np.abs(np.sin(5.0 * t)) - 2.0)
        for idx in (range(0, 300), range(299, -1, -1), range(40, 200), range(199, 39, -1)):
            want = A._simplify([(float(xs[i]), 1.5, float(zs[i])) for i in idx], 0.002)
            if _row(nat, xs, 1.5, zs, idx, 0.002) != want:
                return False
        return True
    finally:
        NATIVE = nat


def _native():
    """Le moteur natif éprouvé par la sonde, ou None (le moteur est alors écarté pour de bon)."""
    global NATIVE, _SURE
    nat = NATIVE
    if nat is None or nat is _SURE:
        return nat
    with _LOCK:
        nat = NATIVE
        if nat is None or nat is _SURE:
            return nat
        try:
            ok = _probe(nat)
        except Exception:                            # une sonde qui plante écarte le moteur sans gêner le calcul
            ok = False
        if ok:
            _SURE = nat
            return nat
        NATIVE = None
        return None


def simplify(pts, tol):
    """`advanced._simplify(pts, tol)` par le moteur natif : la liste des points gardés (les mêmes objets), ou None —
    à faire par le code Python."""
    nat = _native()
    return None if nat is None else _simplify(nat, pts, tol)


def row(xs, y, zs, idx, tol):
    """`advanced._simplify([(float(xs[i]), y, float(zs[i])) for i in idx], tol)` sans bâtir les points retirés
    (`idx` : un `range` de pas 1 ou -1) : la liste des points gardés, ou None — à faire par le code Python."""
    nat = _native()
    return None if nat is None else _row(nat, xs, y, zs, idx, tol)
