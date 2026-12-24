"""Parcours du dessin pour les gestes du plan de travail, par le moteur natif (`vdpathops`, Rust, module `scene`) : les
objets près d'un point (`near`), l'encombrement et les longueurs d'une sélection (`union`, `facts`), la copie de
structure des pas de Défaire (`copies`), les objets qui portent une donnée (`with_extra`), ce que montre le plan de
travail (`KIT.rows`, appelé par `ui/canvas.py`).

Rien n'est gardé d'un appel à l'autre : le dessin est relu tel qu'il est à chaque fois, aucune réponse ne peut dater.

Repli : le même parcours en Python (ici ou chez l'appelant) quand le moteur natif manque ou date d'avant ces fonctions
(`SCENE_API`), quand le dessin sort de l'ordinaire (classe d'objet d'un plugin…), ou si la variable d'environnement
VECTORDRIVE_GEOM_PYTHON vaut 1."""
from __future__ import annotations

from . import geom
from .document import Group, Image, Shape, Text
from .geom_native import FORCE_PYTHON, _mod

#: version attendue de ces fonctions du moteur natif
API = 1
#: les fonctions natives, ou None : tout en Python (les essais le remplacent par None pour comparer)
KIT = None
if getattr(_mod, 'SCENE_API', 0) >= API and not FORCE_PYTHON:
    KIT = _mod.Scene(Shape, Text, Image, Group, geom.Path, geom.Contour)


def _ask(name: str, *args):
    """La réponse du moteur natif, ou None : à faire en Python (données qu'il n'attend pas comprises)."""
    if KIT is None:
        return None
    try:
        return getattr(KIT, name)(*args)
    except (TypeError, OverflowError):
        return None


def near(items, x0: float, y0: float, x1: float, y1: float, tol: float = 0.0) -> list:
    """Ceux de `items` dont l'encombrement passe à moins de `tol` du rectangle (bords compris), dans l'ordre."""
    items = items if type(items) is list else list(items)
    got = _ask('near', items, x0, y0, x1, y1, tol)
    if got is None:
        got = [it for it in items if (b := it.bbox())
               and b[0] - tol <= x1 and x0 <= b[2] + tol and b[1] - tol <= y1 and y0 <= b[3] + tol]
    return got


def union(items):
    """`geom.bbox_union` des encombrements de `items`."""
    got = _ask('union', items if type(items) is list else list(items))
    if got is None:
        return geom.bbox_union(it.bbox() for it in items)
    return tuple(got) or None


def facts(items: list, name: str) -> tuple | None:
    """(les tracés non vides de `items`, le nombre de segments de ceux dont la mesure `name` ('length', 'lengths')
    n'est pas gardée avec eux, toutes ces mesures si elles le sont, sinon None) ; None : à chercher en Python."""
    return _ask('facts', items, name)


def with_extra(items: list, key: str, visible_only: bool = False) -> list | None:
    """Les objets et groupes de `items`, à tous les niveaux, dont `extra` porte `key` ; None : à chercher en Python."""
    return _ask('with_extra', items, key, visible_only)


def leaves(lists: list, visible_only: bool = False) -> tuple | None:
    """(nombre d'objets terminaux, les images parmi eux) ; None : à compter en Python."""
    return _ask('leaves', lists, visible_only)
