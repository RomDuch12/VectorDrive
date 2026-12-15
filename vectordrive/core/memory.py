"""Ramasse-miettes et gros dessins.

Un dessin d'atelier compte des centaines de milliers d'objets Python
(segments, points) qui vivent tant qu'il est ouvert : chaque collecte
complète du ramasse-miettes les parcourt tous (50 à 100 ms sur un gros
VND) et fige l'interface — ou la sauvegarde de fond, qui tient alors le
verrou de l'interpréteur. Après le chargement d'un gros dessin, on les
« gèle » (`gc.freeze`) : les collectes les ignorent, le comptage de
références les libère toujours. Au chargement suivant, on dégèle et on
collecte d'abord, pour libérer les éventuels cycles de l'ancien dessin.
"""
from __future__ import annotations

import contextlib
import gc
import threading

#: segments à partir desquels un dessin est gelé après son chargement
LARGE = 20_000


def settle(segments: int) -> bool:
    """À appeler après le chargement d'un dessin de `segments` segments.
    Rend True si les objets vivants ont été gelés."""
    large = segments >= LARGE
    if not large and not gc.get_freeze_count():
        return False                       # petit dessin, rien de gelé : rien à faire
    gc.unfreeze()
    gc.collect()
    if large:
        gc.freeze()
    return large


#: créations en masse en cours (`bulk`, imbriquées ou dans plusieurs fils) ; ramasse-miettes actif avant la première
_BULK = [0, False]
_BULK_LOCK = threading.Lock()


@contextlib.contextmanager
def bulk():
    """Beaucoup d'objets créés d'un coup (Déplacer 20 000 formes : 230 000 segments neufs, des hachures : des dizaines
    de milliers de traits) : le ramasse-miettes attend la fin. Sinon, pendant la création, il parcourt plusieurs fois
    tous les objets vivants non gelés — trois collectes complètes, 0,4 à 0,65 s du fil de l'interface pour Déplacer
    20 000 formes ; après, une seule collecte des jeunes objets. Rien d'autre ne change : le comptage de références
    libère toujours ce qui ne sert plus. Imbriquable ; sûr entre fils (le dernier sorti rétablit l'état d'avant)."""
    with _BULK_LOCK:
        if _BULK[0] == 0:
            _BULK[1] = gc.isenabled()
            gc.disable()
        _BULK[0] += 1
    try:
        yield
    finally:
        with _BULK_LOCK:
            _BULK[0] -= 1
            if _BULK[0] == 0 and _BULK[1]:
                gc.enable()
