"""Process laser de TauDrive qui reviennent : retrouver dans Mes outils l'outil dont un process importé est le retour.

La clé d'un process (`tauprocess.process_key`) suffit quand le fichier n'a pas bougé. Elle ne suffit plus quand :

* un dossier seul a été exporté puis relu : ses process n'ont plus le début de leur dossier (« Poli » au lieu de
  « Laiton/Poli ») ;
* TauDrive a renommé un process, sa bibliothèque n'admettant pas deux fois le même nom (« Poli » d'un autre dossier
  devient « Poli 2 ») ;
* l'outil est né dans VectorDrive : il n'a pas de clé ;
* deux noms différents donnent la même clé (« A / B » et « A - B »).

`related` compare alors le nom, le dossier et les réglages. Mêmes réglages : c'est le même outil, rien à ajouter.
Réglages différents : la différence est dite (`differences`) et le choix laissé — garder les deux, ou `take`.
"""
from __future__ import annotations

import re

from . import model
from . import tauprocess as TP

#: le rang que TauDrive ajoute à un nom déjà pris (`recipes.unique_name`)
RANK = re.compile(r'\s+\d+$')
#: réglages comparés et dits : champ du process → (libellé, unité)
SHOWN = {'power_percent': ('Puissance', '%'), 'pulse_width_ns': ('Durée T', 'ns'),
         'frequency_khz': ('Fréquence F', 'kHz'), 'speed_mm_min': ('Vitesse', 'mm/min'),
         'tool_number': ('Entrée du magasin laser (T)', ''), 'hatch_outline': ('Contour gravé', ''),
         'comment': ('Notes', '')}


def _name(tool) -> str:
    """Le nom de l'outil, sans le début qu'ajoute l'import."""
    n = str(tool.name or '').strip()
    return n.removeprefix(TP.PREFIX).strip()


def origin(tool) -> tuple:
    """(dossier, nom) du process de l'outil dans son fichier ; un outil né dans VectorDrive : les siens."""
    raw = TP.raw_of(tool)
    if raw is not None:
        r = TP.normalize(raw)
        return TP.file_folder(tool), str(r['name']).strip()
    key = TP.key_of(tool)
    if key is None:
        return '/'.join(TP._parts(tool.folder)), _name(tool)
    folder, _s, label = key.rpartition(' / ')
    mine = _name(tool)                                   # (la clé écrit « A - B » pour « A / B » : le nom de
    #                                                      l'outil le dit)
    return '/'.join(TP._parts(folder)[1:]), mine if mine.replace(' / ', ' - ') == label else label


def same_name(a, b) -> bool:
    return origin(a)[1] == origin(b)[1]


def _close(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= 5e-4                        # (l'avance de la fiche : 3 décimales)
    return a == b


def differences(old, new) -> list:
    """Ce qui change de `old` à `new` : [(libellé français, texte d'avant, texte d'après, unité)] ; [] : les deux
    règlent la même chose. Un champ que l'un des deux fichiers n'écrit pas n'est pas une différence, ni une note que
    `new` n'a pas : celle de `old`, écrite ici, est gardée (`take`, 17/12)."""
    a, b = TP.recipe_of(old), TP.recipe_of(new)
    na, nb = TP.normalize(a), TP.normalize(b)
    text = lambda v: f'{v:g}'.replace('.', ',') if isinstance(v, float) else str(v)        # noqa: E731
    out = [(label, text(na[k]), text(nb[k]), unit) for k, (label, unit) in SHOWN.items()
           if not _close(na[k], nb[k]) and (k != 'comment' or str(nb[k]).strip())]
    for k in a:
        if k in b and k not in TP.FIELDS and k != TP.OWN_KEY and not _close(a[k], b[k]):
            out.append((k, str(a[k])[:30], str(b[k])[:30], ''))
    return out


def _ends(path: list, tail: list) -> bool:
    return bool(tail) and path[len(path) - len(tail):] == tail


def related(tool, library, batch=()) -> tuple:
    """(l'outil de `library` dont `tool` est le retour sans en avoir la clé, vrai si rien n'a changé) ; (None, False) :
    un process nouveau. `batch` : les outils du même import."""
    folder, name = origin(tool)
    parts, hint = TP._parts(folder), TP._parts(tool.folder)
    others = {origin(b) for b in batch if b is not tool}
    names = {name}
    bare = RANK.sub('', name)
    if bare != name and (folder, bare) not in others and any(n == bare for _f, n in others):   # « Poli 2 » : le nom
        names.add(bare)                                  # « Poli » était pris par un autre du fichier
    changed, alone = None, []
    for x in library:
        if x is tool or x.kind != 'laser' or origin(x) in others or not names & {origin(x)[1], _name(x)}:
            continue
        here = TP._parts(x.folder)
        near = origin(x)[0] == folder or _ends(here, parts) or _ends(here, hint)
        if not near and parts:
            continue
        if not differences(x, tool):
            return x, True
        alone.append(x)
        if near and changed is None:
            changed = x
    return changed or (alone[0] if len(alone) == 1 else None), False     # (sans dossier : le seul de ce nom)


def take(mine, new) -> None:
    """Les réglages du process `new` dans l'outil `mine` de Mes outils, qui garde son dossier, son nom, son Ø, sa fiche
    et son historique ; l'import le scelle ensuite (`tauprocess.seal`). Sa note, écrite ici depuis l'import, est
    gardée (17/12) ; restée telle qu'importée, elle prend celle du fichier."""
    raw, old = TP.raw_of(new), TP.raw_of(mine)
    was = TP.tool_of(TP.normalize(old)).notes if old is not None else ''
    mine_note = bool(mine.notes) and mine.notes != was
    for k in ('power', 'frequency', 'pulse', 'feed', 'number') + (() if mine_note else ('notes',)):
        setattr(mine, k, getattr(new, k))
    model.confirm_entry(mine)
    if raw is not None:
        folder, name = origin(mine)
        raw = dict(raw, folder=old.get('folder', '') if old is not None else folder, name=name)
        mine.catalog = dict(mine.catalog or {}, **{TP.RAW_KEY: raw, 'origine': model.TAUDRIVE})
        mine.catalog.setdefault(TP.CATALOG_KEY, TP.process_key(TP.normalize(raw)))
