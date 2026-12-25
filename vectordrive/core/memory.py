"""Ramasse-miettes et gros dessins.

Un dessin d'atelier compte des centaines de milliers d'objets Python
(segments, points) qui vivent tant qu'il est ouvert : chaque collecte
complète du ramasse-miettes les parcourt tous (50 à 100 ms sur un gros
VND) et fige l'interface — ou la sauvegarde de fond, qui tient alors le
verrou de l'interpréteur. Après le chargement d'un gros dessin, on les
« gèle » (`gc.freeze`) : les collectes les ignorent, le comptage de
références les libère toujours. Au chargement suivant, on dégèle et on
collecte d'abord, pour libérer les éventuels cycles de l'ancien dessin.
Pendant un calcul de parcours (`computing`), les collectes complètes sont
espacées : elles parcouraient les millions d'objets neufs du calcul.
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


def is_large(doc) -> bool:
    """Le dessin `doc` compte-t-il au moins `LARGE` segments ?"""
    n = 0
    for it in doc.iter_leaves():
        path = getattr(it, 'path', None) or getattr(it, 'outline', None)
        n += sum(len(c.segments) for c in path.contours) if path else 0
        if n >= LARGE:
            return True
    return False


def give_back() -> None:
    """Un gros dessin vient de se fermer : Python garde pour ses nombres et ses points la place qu'ils tenaient jusqu'à
    la prochaine collecte complète, qui ne vient pas au repos (110 Mo pour 1 500 textes). Une collecte tout de suite ;
    les dessins encore ouverts, gelés, n'y sont pas parcourus."""
    gc.collect()


#: créations en masse en cours (`bulk`, imbriquées ou dans plusieurs fils) ; ramasse-miettes actif avant la première
#: et rien que des objets sans cycle (`bulk(plain=True)`)
_BULK = [0, False, False]
_BULK_LOCK = threading.Lock()


#: objets neufs d'une création en masse à partir desquels ils sont gelés eux aussi (`_keep`)
GROWN = 100_000
#: objets gelés ainsi au bout desquels tout est dégelé et collecté une fois (cycles gelés par mégarde)
CLEAN_EVERY = 20_000_000
_KEPT = [0]


def _keep(count: int, plain: bool = False) -> None:
    """Les `count` objets qu'on vient de créer en masse (tracés d'un gros dessin déplacé, pas de Défaire) vivent
    longtemps : comme au chargement (`settle`), gelés après une collecte des jeunes. Sinon la collecte complète suivante
    parcourait tout l'historique : 0,9 à 1,2 s sans réponse, au hasard, une fois sur cinq Ctrl+Z environ (23/12).
    `plain` : aucun cycle parmi eux, et les jeunes d'avant déjà collectés (`bulk`) : gelés tels quels."""
    _KEPT[0] += count
    if _KEPT[0] >= CLEAN_EVERY:
        _KEPT[0] = 0
        gc.unfreeze()
        gc.collect()
    elif not plain:
        gc.collect(1)
    gc.freeze()


@contextlib.contextmanager
def bulk(grown: int | None = None, plain: bool = False):
    """Beaucoup d'objets créés d'un coup (Déplacer 20 000 formes : 230 000 segments neufs, des hachures : des dizaines
    de milliers de traits) : le ramasse-miettes attend la fin. Sinon, pendant la création, il parcourt plusieurs fois
    tous les objets vivants non gelés — trois collectes complètes, 0,4 à 0,65 s du fil de l'interface pour Déplacer
    20 000 formes ; après, une seule collecte des jeunes objets. Rien d'autre ne change : le comptage de références
    libère toujours ce qui ne sert plus. Imbriquable ; sûr entre fils (le dernier sorti rétablit l'état d'avant). Au
    moins `grown` objets neufs à la sortie (`GROWN` d'office) : gelés (`_keep`). `plain` : l'appelant ne crée que des
    objets sans cycle (tracés, segments, points) — les jeunes objets sont collectés avant, quand il y en a peu, et les
    neufs ne sont pas parcourus après (Déplacer 20 000 formes : 0,15 à 0,2 s de moins)."""
    with _BULK_LOCK:
        if _BULK[0] == 0:
            _BULK[1] = gc.isenabled()
            gc.disable()
            _BULK[2] = plain
            if plain and _BULK[1]:
                gc.collect(1)
        else:
            _BULK[2] = _BULK[2] and plain
        _BULK[0] += 1
    try:
        yield
    finally:
        with _BULK_LOCK:
            _BULK[0] -= 1
            if _BULK[0] == 0 and _BULK[1]:
                new = gc.get_count()[0]
                if new >= (GROWN if grown is None else grown):
                    _keep(new, _BULK[2])
                gc.enable()


#: seuil de la vieille génération pendant un calcul de parcours (`computing`) : passages de la génération du milieu
#: entre deux collectes complètes (10 d'office ; 2 000 objets neufs par jeune collecte, 10 jeunes par passage) — au
#: plus une collecte complète tous les ~20 millions d'objets suivis créés, borne si un très long calcul laissait des
#: cycles
HELD = 1000
#: calculs de parcours en cours (`computing`, imbriqués ou dans plusieurs fils) ; (seuils d'avant, seuils posés)
_HELD = [0, None]
_HELD_LOCK = threading.Lock()


@contextlib.contextmanager
def computing():
    """Calcul de parcours (`strategies.compute`, `compute_linked`, `compute_all`) : les collectes complètes du
    ramasse-miettes sont espacées le temps du calcul. Un calcul crée des millions d'objets qui vivent jusqu'à sa fin
    (mouvements, listes du graphe des passes de la Finition) ; une collecte complète les parcourt tous, et il en
    revenait une à chaque quart d'objets de plus — 40 gravures liées : 19 collectes complètes, 4,2 s, rien de libéré,
    le verrou de l'interpréteur tenu (les fils de calcul et l'interface attendent). Les jeunes générations sont
    collectées comme avant (cycles de courte vie) ; une collecte complète reste possible tous les `HELD` passages de
    la génération du milieu. Imbriquable, utilisable en décorateur, sûr entre fils : le premier calcul entré relève le
    seuil, le dernier sorti rend ceux d'avant — y compris après une annulation ou une erreur ; si quelqu'un les a
    changés entre-temps, les siens restent. Rien d'autre ne change : le comptage de références libère toujours ce qui
    ne sert plus, les mêmes objets sont créés (mêmes parcours), les objets gelés (`settle`) le restent."""
    with _HELD_LOCK:
        if _HELD[0] == 0:
            old = gc.get_threshold()
            new = (old[0], old[1], max(old[2], HELD)) if len(old) == 3 else old
            if new != old:
                gc.set_threshold(*new)
                _HELD[1] = (old, new)
            else:                                        # déjà au moins aussi haut (ou autre ramasse-miettes) : rien
                _HELD[1] = None
        _HELD[0] += 1
    try:
        yield
    finally:
        with _HELD_LOCK:
            _HELD[0] -= 1
            if _HELD[0] == 0 and _HELD[1] is not None:
                old, new = _HELD[1]
                _HELD[1] = None
                if gc.get_threshold() == new:            # changés entre-temps par un autre : les leurs restent
                    gc.set_threshold(*old)
