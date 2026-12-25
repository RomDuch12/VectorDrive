"""Gamme de production : un programme principal (« Main ») et les programmes qu'il appelle, assemblés depuis le dessin.

Une liste ordonnée d'étapes, gardée dans le dessin (`doc.extra['gamme_production']`, donc dans le .vdz) :

- **lot** : un lot nommé d'opérations du dessin (« logo », « évidement »…), écrit dans son propre programme à côté du
  programme principal, qui l'appelle (instruction `appel_programme`, chemin de la machine : `ncpaths.to_machine`) —
  plus besoin de cocher et décocher les opérations pour écrire chaque morceau ;
- **opérations** : des opérations de la liste FAO écrites dans le programme principal lui-même (celles de la machine,
  d'un plugin, en particulier) ;
- **machine** : une étape préparée par le plugin de la machine (`gamme_steps` du post-processeur) — par exemple le
  surfaçage des bruts d'un calque, la découpe des pièces d'un autre : le plugin crée ou met à jour ses opérations
  d'après les formes du calque, la gamme les écrit dans le programme principal ;
- **pause** : question à l'opérateur (Oui / Non : sur Non, la machine saute ce qui suit, jusqu'à la question
  suivante ou jusqu'à la fin, selon son post-processeur), position de parking, outil suivant préchargé, préchauffage
  de la broche à la reprise.

Chaque étape qui usine a un **niveau du zéro** (Z, mm, depuis le zéro de départ) : la gamme écrit les décalages
d'origine qui y mènent (`decalage_origine`, incrémentaux). Chaque morceau du programme entre deux questions revient
au zéro de départ avant la question suivante, et le dernier avant la fin (`levels`) : sauté ou non, un morceau laisse
le cumul à 0 — le cumul des décalages est nul en fin de programme sur tous les chemins (Oui ou Non à chaque pause,
questions imbriquées ou non). Le retour avant chaque question est nécessaire : un décalage de la gamme reste actif
jusqu'à la fin du programme, programmes appelés compris, et un Non saute le morceau qui suit, ses décalages avec lui.
Celui de la fin ne l'est pas sur une machine qui rend son origine d'avant l'exécution à la fin du programme (demande
du 05/12) ; il est gardé : le cœur ne sait rien de la machine. Les lots n'écrivent aucun décalage de la gamme :
appelés deux fois, ils ne décalent rien.

Tous les fichiers ont le même brut (la plaque du dessin, obligatoire) et vont dans le même dossier ; les noms des
fichiers sont en ASCII, et deux lots ne peuvent pas donner le même nom une fois accents, espaces et ponctuation
retirés (le post en ferait le même programme appelé). Un fichier n'est réécrit que s'il change (`same_program` :
seules les dates d'en-tête peuvent différer) : changer un lot ne réécrit que son programme ; un fichier qui existe,
diffère et n'est pas celui que la gamme y a écrit la dernière fois n'est remplacé qu'avec l'accord de l'opérateur
(`write(confirm=)`) ; chaque fichier est écrit à côté puis mis à sa place, les lots avant le programme principal.
Avant d'écrire : les contrôles de la gamme (`check` : une opération ou une instruction active hors de toute étape,
une opération désactivée dans une étape — jamais écrite —, un calque introuvable… sont signalés ; un ensemble lié
en partie dans la gamme la bloque, 08/12 : une finition sans son ébauche), ceux du plugin sur
l'ensemble des fichiers (`gamme_check` du post-processeur) ; un problème bloquant, et rien n'est écrit.

Une machine qui n'appelle pas de programme (23/12) : si son post le veut (`post.single_program`), tout va dans le
programme principal — les opérations des lots à leur place, un lot appelé deux fois écrit deux fois, les niveaux du zéro
ajoutés aux Z (`joined`), l'outil au plus haut entre deux opérations ; sinon la gamme est refusée.

Le cœur ne sait rien d'une machine : les noms SimPL, NeoDrive, Datron restent dans le plugin."""
from __future__ import annotations

import copy
import hashlib
import os
import pathlib
import re
import unicodedata
from dataclasses import dataclass, field

from ..i18n import tr
from . import model
from .preflight import ATTENTION, BLOQUANT, INFO

KEY = 'gamme_production'
#: natures d'étape
KINDS = ('lot', 'operations', 'machine', 'pause')
#: étapes qui usinent (elles ont un niveau du zéro)
LEVELLED = ('lot', 'operations', 'machine')
#: écart de niveau en dessous duquel aucun décalage n'est écrit (mm)
EPS = 1e-6
#: instructions de l'utilisateur que les niveaux et les pauses de la gamme ne suivent pas (signalées)
OUTSIDE = ('decalage_origine', 'question')
#: débuts d'une ligne de commentaire d'office (ISO, Fanuc : « ( » ; d'autres : « ; ») — jamais « # » : en Fanuc,
#: `#100=` est une variable ; un post dit les siens par l'attribut `remarks` de sa fonction (Datron : « # »)
REMARKS = ('(', ';')


def empty() -> dict:
    return {'main': 'Main', 'folder': '', 'last_folder': '', 'written': {}, 'lots': [], 'steps': []}


def _num(v, default: float = 0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if x == x and abs(x) < 1e6 else default


def normalized(data) -> dict:
    """La gamme lue telle qu'elle est gardée, complétée et nettoyée (un dessin d'une autre version, un champ abîmé :
    jamais d'exception)."""
    g = empty()
    if not isinstance(data, dict):
        return g
    for k in ('main', 'folder', 'last_folder'):
        if isinstance(data.get(k), str):
            g[k] = data[k]
    g['main'] = g['main'].strip() or 'Main'
    if isinstance(data.get('written'), dict):
        g['written'] = {str(k): str(v) for k, v in data['written'].items() if isinstance(v, str)}
    seen, owned = set(), set()
    for lot in data.get('lots') or []:
        if not isinstance(lot, dict):
            continue
        name = ' '.join(str(lot.get('name') or '').split())
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        ops = [str(i) for i in (lot.get('ops') or []) if isinstance(i, str) and i not in owned]
        owned.update(ops)
        g['lots'].append({'name': name, 'ops': ops})
    for st in data.get('steps') or []:
        if not isinstance(st, dict) or st.get('kind') not in KINDS:
            continue
        k = st['kind']
        if k == 'lot':
            s = {'kind': k, 'lot': str(st.get('lot') or ''), 'z': _num(st.get('z'))}
        elif k == 'operations':
            s = {'kind': k, 'ops': [str(i) for i in (st.get('ops') or []) if isinstance(i, str)],
                 'label': str(st.get('label') or ''), 'z': _num(st.get('z'))}
        elif k == 'machine':
            s = {'kind': k, 'action': str(st.get('action') or ''), 'layer': str(st.get('layer') or ''),
                 'refs': [str(r) for r in (st.get('refs') or []) if isinstance(r, (str, int))],
                 'state': dict(st['state']) if isinstance(st.get('state'), dict) else {},
                 'label': str(st.get('label') or ''), 'z': _num(st.get('z'))}
        else:
            s = {'kind': k, 'message': str(st.get('message') or tr('Continuer l\'usinage ?')),
                 'park': bool(st.get('park', True)), 'preload': bool(st.get('preload', True)),
                 'warmup': bool(st.get('warmup', True))}
        g['steps'].append(s)
    return g


def load(doc) -> dict:
    extra = getattr(doc, 'extra', None)
    return normalized(extra.get(KEY) if isinstance(extra, dict) else None)


def store(doc, g: dict) -> None:
    """La gamme gardée dans le dessin ; vide (ni lot ni étape), elle en est retirée."""
    g = normalized(g)
    if g['lots'] or g['steps']:
        doc.extra[KEY] = g
    else:
        doc.extra.pop(KEY, None)


# --- lots --------------------------------------------------------------------------------------------------------
def lot_names(g: dict) -> list:
    return [lot['name'] for lot in g.get('lots') or []]


def lot(g: dict, name: str) -> dict | None:
    key = str(name or '').casefold()
    return next((x for x in g.get('lots') or [] if x['name'].casefold() == key), None)


def lot_of(g: dict, op_id: str) -> str:
    """Le lot de l'opération `op_id` ('' : aucun)."""
    return next((x['name'] for x in g.get('lots') or [] if op_id in x['ops']), '')


def add_lot(g: dict, name: str) -> str:
    """Un lot neuf (nom libre, rendu unique) ; rend son nom."""
    base = ' '.join(str(name or '').split()) or tr('Lot')
    name, n = base, 1
    while lot(g, name) is not None:
        n += 1
        name = f'{base} {n}'
    g.setdefault('lots', []).append({'name': name, 'ops': []})
    return name


def rename_lot(g: dict, old: str, new: str) -> bool:
    """Renomme un lot (et ses étapes) ; faux si le nom est vide ou pris par un autre lot."""
    found = lot(g, old)
    new = ' '.join(str(new or '').split())
    other = lot(g, new)
    if found is None or not new or (other is not None and other is not found):
        return False
    for st in g.get('steps') or []:
        if st.get('kind') == 'lot' and st.get('lot', '').casefold() == found['name'].casefold():
            st['lot'] = new
    found['name'] = new
    return True


def remove_lot(g: dict, name: str) -> bool:
    """Retire un lot et les étapes qui l'appellent (ses opérations restent dans le dessin)."""
    found = lot(g, name)
    if found is None:
        return False
    g['lots'].remove(found)
    g['steps'] = [st for st in g.get('steps') or []
                  if not (st.get('kind') == 'lot' and st.get('lot', '').casefold() == found['name'].casefold())]
    return True


def set_lot(g: dict, op_ids, name: str) -> None:
    """Les opérations `op_ids` dans le lot `name` ('' : dans aucun) — retirées de tout autre lot : une opération est
    dans un seul lot."""
    ids = [str(i) for i in op_ids]
    for x in g.get('lots') or []:
        x['ops'] = [i for i in x['ops'] if i not in ids]
    target = lot(g, name) if name else None
    if target is not None:
        target['ops'] += [i for i in ids if i not in target['ops']]


def lot_ops(setup, g: dict, name: str) -> list:
    """Les opérations du lot, dans l'ordre de la liste FAO (celles qui n'y sont plus : laissées de côté)."""
    found = lot(g, name)
    if found is None:
        return []
    ids = set(found['ops'])
    return [o for o in setup.operations if o.id in ids]


# --- étapes ------------------------------------------------------------------------------------------------------
def new_step(kind: str, **kw) -> dict:
    return normalized({'steps': [dict(kw, kind=kind)]})['steps'][0]


def step_ops(setup, step: dict) -> list:
    """Les opérations FAO écrites par une étape « opérations » ou « machine », dans l'ordre de l'étape."""
    if step.get('kind') == 'operations':
        by_id = {o.id: o for o in setup.operations}
        return [by_id[i] for i in step.get('ops') or [] if i in by_id]
    if step.get('kind') == 'machine':
        from .external import is_external, ref_of
        by_ref = {ref_of(o): o for o in setup.operations if is_external(o)}
        return [by_ref[r] for r in step.get('refs') or [] if r in by_ref]
    return []


def step_missing(setup, step: dict) -> list:
    """(rgamme5) Les références d'une étape « machine » — ou les opérations d'une étape « opérations » — qui ne sont
    plus dans la liste FAO (opération supprimée du dessin, ligne retirée à la resynchronisation) : `step_ops` les
    saute, `check` les dit."""
    if step.get('kind') == 'operations':
        ids = {o.id for o in setup.operations}
        return [i for i in step.get('ops') or [] if i not in ids]
    if step.get('kind') == 'machine':
        from .external import is_external, ref_of
        refs = {ref_of(o) for o in setup.operations if is_external(o)}
        return [r for r in step.get('refs') or [] if r not in refs]
    return []


def levels(g: dict) -> list:
    """[(rang de l'étape, niveau du zéro visé, décalage écrit devant elle)] : devant une étape qui usine, de niveau
    courant au sien ; devant une pause, retour au zéro de départ (le morceau qui précède la question y revient) ;
    (None, 0, retour au zéro de départ) en fin. Entre deux questions, les décalages s'annulent donc : qu'un Non saute
    un morceau ou toute la suite, le cumul est nul à chaque question et en fin de programme (le retour de la fin, pas
    nécessaire sur une machine qui rend son origine à la fin du programme, est gardé : voir le module)."""
    out, cum = [], 0.0
    for i, st in enumerate(g.get('steps') or []):
        k = st.get('kind')
        if k == 'pause':
            z = 0.0
        elif k in LEVELLED:
            z = _num(st.get('z'))
        else:
            continue
        out.append((i, z, round(z - cum, 6) if abs(z - cum) > EPS else 0.0))
        cum = z
    out.append((None, 0.0, round(-cum, 6) if abs(cum) > EPS else 0.0))
    return out


def outcomes(g: dict, skip_rest: bool = False) -> set:
    """Les cumuls des décalages en fin de programme, sur tous les chemins (Oui ou Non à chaque pause) : un Non saute
    jusqu'à la question suivante, ou toute la suite (`skip_rest`). Pour les contrôles : {0.0} attendu."""
    lv = levels(g)
    shifts = {i: dz for i, _z, dz in lv if i is not None}
    sums = [0.0]                                         # les décalages de chaque morceau (avant la 1re question,
    for i, st in enumerate(g.get('steps') or []):        # puis après chacune)
        sums[-1] += shifts.get(i, 0.0)                   # devant une pause : écrit avant la question
        if st.get('kind') == 'pause':
            sums.append(0.0)
    sums[-1] += lv[-1][2]
    if skip_rest:                                        # Non à une question : fin du programme
        out, total = set(), 0.0
        for s in sums:
            total = round(total + s, 6)
            out.add(total)
        return out
    states = {round(sums[0], 6)}
    for s in sums[1:]:                                   # chaque question : Oui (le morceau) ou Non (sauté)
        states = states | {round(v + s, 6) for v in states}
    return states


def machine_steps(post_key: str) -> dict:
    """{clé : {'label', 'layer' (calque proposé), 'prepare'}} des étapes que le plugin de la machine prépare
    (`gamme_steps` de son post-processeur : un dict, ou une fonction qui le rend)."""
    from . import post
    try:
        fn, _machine = post._resolve(post_key)
    except Exception:                                    # noqa: BLE001 — un plugin en défaut : aucune étape
        return {}
    got = getattr(fn, 'gamme_steps', None) if fn is not None else None
    try:
        got = got() if callable(got) else got
    except Exception:                                    # noqa: BLE001
        return {}
    return {str(k): v for k, v in (got or {}).items() if isinstance(v, dict) and callable(v.get('prepare'))}


def find_layer(doc, name: str):
    """Le calque `name` du dessin (casse et espaces ignorés), None s'il n'y est pas."""
    key = ' '.join(str(name or '').split()).casefold()
    return next((L for L in getattr(doc, 'layers', None) or []
                 if ' '.join(str(L.name).split()).casefold() == key), None) if key else None


def prepare(doc, setup, step: dict, post_key: str, origin=None) -> tuple:
    """Une étape « machine » préparée par son plugin : ses opérations créées ou mises à jour d'après le calque, la
    liste FAO resynchronisée, `step['refs']` à jour. Rend (réussi, message du plugin ou pourquoi rien n'est fait).
    Un calque introuvable (faute de frappe, calque renommé), une étape inconnue, un plugin qui refuse (exception) :
    rien n'est touché — ni les opérations de la machine, ni `step['refs']` — et l'écriture est bloquée."""
    spec = machine_steps(post_key).get(step.get('action', ''))
    label = step.get('label') or (spec or {}).get('label') or step.get('action', '')
    if spec is None:
        return False, tr('Étape « {0} » : inconnue de cette machine').format(label)
    if find_layer(doc, step.get('layer', '')) is None:
        return False, tr('Étape « {0} » : calque « {1} » introuvable dans le dessin (rien n\'est changé)').format(
            tr(str(label)), step.get('layer', ''))
    try:
        refs, msg = spec['prepare'](doc, step, origin)
    except Exception as ex:                              # noqa: BLE001 — un plugin en défaut ne casse pas la gamme
        return False, tr('Étape « {0} » : {1}').format(tr(str(label)), ex)
    step['refs'] = [str(r) for r in refs or []]
    from . import external
    external.sync(setup, doc, post_key)
    return True, str(msg or '')


# --- le programme principal et les lots ---------------------------------------------------------------------------
def safe_name(name: str) -> str:
    """Le nom du fichier d'un lot ou du programme principal : ASCII (accents retirés), sans les caractères refusés
    par Windows ni espaces (le chemin est écrit dans le programme principal, lu par la machine)."""
    from .post import _file_part
    s = unicodedata.normalize('NFKD', str(name or '')).encode('ascii', 'ignore').decode('ascii')
    if not re.search(r'[A-Za-z0-9]', s):                 # « ★ », « Логотип » : rien d'écrivable
        return 'Programme'
    return re.sub(r'\s+', '_', _file_part(s).strip())


def name_keys(name: str) -> tuple:
    """Les clés sous lesquelles deux noms donneraient le même fichier ou le même programme appelé : le nom du fichier
    (`safe_name`, casse ignorée : « Programme » et « ★ ») et le nom sans accents, casse, espaces ni ponctuation
    (« évidement » et « evidement », « Lot 1 » et « Lot_1 », « a-b » et « ab »)."""
    s = unicodedata.normalize('NFKD', str(name or '')).encode('ascii', 'ignore').decode('ascii')
    return ('f:' + safe_name(name).casefold(), 'k:' + (re.sub(r'[^a-z0-9]', '', s.casefold()) or 'programme'))


def name_key(name: str) -> str:
    """La clé sans accents, casse, espaces ni ponctuation (voir `name_keys`)."""
    return name_keys(name)[1]


def _instruction(key: str, label: str, **params) -> model.Operation:
    return model.Operation(name=label, kind='instruction', instruction=key, params=params)


def next_tool(setup, g: dict, at: int):
    """L'outil de la première opération usinante qui suit l'étape `at` (une pause : l'outil à précharger) ; None si
    c'est une opération de la machine (le plugin la connaît seul) ou s'il n'y en a pas. Les opérations désactivées
    (jamais écrites) ne comptent pas."""
    steps = g.get('steps') or []
    for st in steps[at + 1:]:
        if st.get('kind') == 'pause':
            continue
        ops = lot_ops(setup, g, st.get('lot', '')) if st.get('kind') == 'lot' else step_ops(setup, st)
        ops = [o for o in ops if o.enabled]
        for o in ops:
            if o.kind == 'instruction':
                if o.instruction == 'externe':
                    return None
                continue
            return setup.tool(o.tool_id)
        if ops:
            return None
    return None


def main_plan(setup, g: dict, files: dict) -> list:
    """Le programme principal : [(opération, réglages ajoutés à son cycle ou None)] dans l'ordre — décalages
    d'origine (`levels` : retour au zéro de départ avant chaque pause et en fin), appels des lots (`files` : {nom du
    lot : chemin de son fichier}), opérations actives des étapes, pauses."""
    out = []
    lv = levels(g)
    shifts = {i: dz for i, _z, dz in lv if i is not None}
    for i, st in enumerate(g.get('steps') or []):
        k = st.get('kind')
        dz = shifts.get(i, 0.0)
        if dz:
            label = tr('Retour au zéro de départ') if k == 'pause' else \
                tr('Niveau du zéro : {0} mm').format(f'{st["z"]:g}')
            out.append((_instruction('decalage_origine', label, z=dz), None))
        if k == 'lot':
            found = lot(g, st.get('lot', ''))
            name = found['name'] if found else st.get('lot', '')
            path = str(files.get(name, ''))              # le programme appelé porte le nom de son fichier : deux
            out.append((_instruction('appel_programme', tr('Lot « {0} »').format(name),   # fichiers, deux noms
                                     name=pathlib.Path(path).stem if path else safe_name(name), path=path), None))
        elif k in ('operations', 'machine'):
            out += [(o, None) for o in step_ops(setup, st) if o.enabled]
        elif k == 'pause':
            extra = {}
            tool = next_tool(setup, g, i) if st.get('preload') else None
            if tool is not None:
                extra = {'preload_tool': str(tool.id), 'preload_ref': str(getattr(tool, 'ref', '') or ''),
                         'preload_name': str(tool.name), 'preload_number': int(getattr(tool, 'number', 0) or 0)}
            out.append((_instruction('question', tr('Pause'), message=st.get('message', ''),
                                     park=bool(st.get('park', True))), extra or None))
            if st.get('warmup'):
                out.append((_instruction('prechauffage', tr('Préchauffage')), None))
    last = lv[-1][2]
    if last:
        out.append((_instruction('decalage_origine', tr('Retour au zéro de départ'), z=last), None))
    return out


def joined(setup, g: dict, post_key: str) -> bool:
    """La gamme va-t-elle tout entière dans un seul programme : des lots ou des niveaux que la machine ne sait pas
    écrire, et un post qui le veut ?"""
    from .post import single_program, written_instructions
    known = written_instructions(post_key)
    if known is None:
        return False
    lots = any(st.get('kind') == 'lot' for st in g.get('steps') or [])
    return (lots and 'appel_programme' not in known or
            'decalage_origine' not in known and any(dz for _i, _z, dz in levels(g))) and single_program(post_key)


def _raised(m, dz: float):
    return model.keep_pass(m, model.Move(m.kind, m.x, m.y, m.z + dz, m.cx, m.cy, fin=m.fin))


def _soft_rapids(moves: list, top: float) -> list:
    """À un niveau plus bas, les rapides du parcours seraient dans la matière si rien n'y a été usiné : d'un endroit à
    l'autre, l'outil passe à `top`, et la descente sous `top` se fait à l'avance de plongée ; en rapide seulement
    jusqu'où l'outil vient de couper au même endroit (retours d'un perçage)."""
    out, prev, cut = [], None, top                       # `cut` : le fond déjà coupé sous l'outil
    for m in moves:
        same = prev is not None and abs(m.x - prev.x) + abs(m.y - prev.y) < 1e-9
        if not same and m.kind == 'rapid':
            if prev is not None and min(m.z, prev.z) < top - EPS:
                out += [model.Move('rapid', q.x, q.y, top) for q in (prev, m) if q.z < top - EPS]
            cut = top
        if m.kind != 'rapid':
            cut = min(cut, m.z) if same else m.z
        elif m.z < cut - EPS:
            if same and prev.z > cut + EPS:
                out.append(model.Move('rapid', m.x, m.y, cut))
            m, cut = model.Move('plunge', m.x, m.y, m.z), m.z
        out.append(m)
        prev = m
    return out


def joined_plan(setup, g: dict, by_op: dict, doc=None) -> tuple:
    """([(opération, None)], {opération : ses parcours}, {copie : opération d'origine}) d'un seul programme : les
    opérations actives des étapes, dans l'ordre ; à un niveau du zéro, une copie dont le Z de départ et les mouvements
    sont à ce niveau. Entre deux opérations, l'outil passe au plus haut des dégagements de tout le programme : chaque
    parcours en part et y revient. `doc` : le dessin, dont le brut plus haut que la plaque relève les rapides d'un
    niveau plus bas (25/12 : ils passaient dans ce brut)."""
    from . import strategies
    items, paths, origin, lowered = [], {}, {}, []
    for st in g.get('steps') or []:
        k = st.get('kind')
        if k == 'pause':
            items.append(_instruction('question', tr('Pause'), message=st.get('message', '')))
            if st.get('warmup'):
                items.append(_instruction('prechauffage', tr('Préchauffage')))
            continue
        z = _num(st.get('z'))
        for o in lot_ops(setup, g, st.get('lot', '')) if k == 'lot' else step_ops(setup, st):
            if not o.enabled:
                continue
            c = copy.copy(o)
            if o.kind != 'instruction':                  # sa propre identité : la même opération peut revenir plus bas
                c.id = model.Operation().id
                c.z_start = float(o.z_start or 0.0) + z
                origin[c.id] = o.id
                if z < -EPS and (getattr(o, 'wrap', 'none') or 'none') == 'none':
                    lowered.append((c, z))
                paths[c.id] = []
                for tp in by_op.get(o.id, []):
                    t = copy.copy(tp)
                    t.op_id, t.uid = c.id, model.Operation().id
                    t.moves = [_raised(m, z) for m in tp.moves]
                    t.cycles, t.uncut, t.unfaced = [], None, None       # leurs cotes sont celles d'avant
                    paths[c.id].append(t)
            items.append(c)
    order = copy.copy(setup)                             # l'ordre du programme : ce qui est surfacé avant, ou non
    order.operations = items
    low = {}
    for c, z in lowered:
        c2 = copy.copy(c)
        c2.z_start = c.z_start - z
        high = strategies.stock_top(doc, order, c2) if doc is not None else 0.0
        low[c.id] = max(0.0, c2.z_start, high) + c.clear_z
    every = [t for tps in paths.values() for t in tps if t.moves]
    own = [t for x in set(origin.values()) for t in by_op.get(x, [])]     # (les hauteurs d'avant comptent aussi)
    top = max([0.0, *low.values(), *(m.z for t in every + own for m in t.moves if m.kind == 'rapid')])
    for t in every:
        a, b = t.moves[0], t.moves[-1]
        t.moves = ([model.Move('rapid', a.x, a.y, top)] if a.z < top - EPS else []) + t.moves + \
            ([model.Move('rapid', b.x, b.y, top)] if b.z < top - EPS else [])
        if t.op_id in low:
            t.moves = _soft_rapids(t.moves, low[t.op_id])
    return [(o, None) for o in items], paths, origin


def derived_setup(setup, ops: list, kind: str = 'main') -> model.CamSetup:
    """Le réglage d'un des fichiers : ses opérations `ops` actives, dans cet ordre, puis toutes les autres de la liste,
    désactivées (le post de la machine les sait alors hors de ce fichier) ; un seul fichier. `gamme_file` : 'main'
    ou 'lot' (un lot n'est pas un programme de premier niveau : le post peut l'écrire autrement)."""
    s = model.CamSetup.from_dict(copy.deepcopy(setup.to_dict()))
    mine = []
    for o in ops:
        c = copy.copy(o)
        c.enabled = True
        mine.append(c)
    ids = {o.id for o in ops}
    rest = []
    for o in s.operations:
        if o.id in ids:
            continue
        o.enabled = False
        rest.append(o)
    s.operations = mine + rest
    s.program_group = 'tout'
    s.gamme_file = kind if kind in ('main', 'lot') else 'main'   # un fichier de la gamme : le post sait les autres
                                                        # opérations désactivées exprès (il n'a pas à le redire)
    return s


@dataclass
class FileOut:
    name: str                          # nom du fichier (avec son extension)
    text: str
    kind: str                          # 'main' ou 'lot'
    lot: str = ''
    encoding: str = 'utf-8'
    warnings: list = field(default_factory=list)
    paths: list = field(default_factory=list)     # les parcours écrits (relecture du programme)
    check: list = field(default_factory=list)     # [(nom, texte)] à relire contre `paths` (sans les opérations
                                                  # propres à la machine : `check_files` du post), sinon le texte


@dataclass
class Plan:
    folder: str
    files: list = field(default_factory=list)     # FileOut : les lots, puis le programme principal
    issues: list = field(default_factory=list)    # (niveau, texte)
    extension: str = ''
    remarks: tuple = REMARKS                      # débuts d'une ligne de commentaire du post (`remarks_of`)

    def blocking(self) -> list:
        return [t for lv, t in self.issues if lv == BLOQUANT]


def check(doc, setup, g: dict, toolpaths, post_key: str, folder: str, box_mm=None, linked=None) -> list:
    """Les contrôles de la gamme avant d'écrire : [(niveau, texte)]. `box_mm` : le brut commun (la plaque) ;
    `linked` : le réglage de la place des ensembles liés (`linked_sets.groups` : marge, place ignorée)."""
    out = []
    steps = g.get('steps') or []
    if not steps:
        out.append((BLOQUANT, tr('Gamme vide : ajouter des étapes')))
    if box_mm is None:
        out.append((BLOQUANT, tr('Pas de plaque dans le dessin : tous les fichiers de la gamme ont le même brut, la '
                                 'plaque — en poser une (Dessin › Plaque)')))
    if not str(folder or '').strip():
        out.append((BLOQUANT, tr('Dossier des programmes non choisi')))
    else:
        from . import ncpaths
        seen = ncpaths.to_machine(str(folder))
        if seen.replace('/', '\\').rstrip('\\').lower() == str(folder).replace('/', '\\').rstrip('\\').lower():
            out.append((ATTENTION, tr('Aucun chemin de la machine pour ce dossier (F10 › FAO › Programmes appelés) : '
                                      'les appels gardent le chemin du poste')))
        old = str(g.get('last_folder') or '')
        if old and pathlib.Path(old) != pathlib.Path(folder):
            out.append((INFO, tr('Le dossier a changé depuis la dernière écriture ({0}) : tous les programmes sont '
                                 'réécrits, les appels suivent le nouveau dossier').format(old)))
    if getattr(setup, 'output_orient', 'normal') not in ('normal', '', None):
        out.append((BLOQUANT, tr('Orientation de sortie : la gamme s\'écrit sans orientation (normale)')))
    names = {k: tr('programme principal') for k in name_keys(g.get('main') or 'Main')}
    for x in g.get('lots') or []:
        same = next((names[k] for k in name_keys(x['name']) if k in names), None)
        if same is not None:
            out.append((BLOQUANT, tr('Lot « {0} » : même programme appelé que « {1} » (accents, espaces et '
                                     'ponctuation retirés) — le renommer').format(x['name'], same)))
        for k in name_keys(x['name']):
            names.setdefault(k, x['name'])
    computed = {tp.op_id for tp in toolpaths or ()}
    by_id = {o.id: o for o in setup.operations}
    used: dict = {}
    placed = set()
    seats: dict = {}                                     # opération → les étapes qui l'écrivent
    for i, st in enumerate(steps, 1):
        k = st.get('kind')
        if k == 'lot':
            found = lot(g, st.get('lot', ''))
            if found is None:
                out.append((BLOQUANT, tr('Étape {0} : lot « {1} » inconnu').format(i, st.get('lot', ''))))
                continue
            used[found['name']] = used.get(found['name'], 0) + 1
            ops = lot_ops(setup, g, found['name'])
            placed |= {o.id for o in ops}
            gone = [x for x in found['ops'] if x not in by_id]
            if gone and used[found['name']] == 1:
                out.append((ATTENTION, tr('Lot « {0} » : {1} opération(s) retirée(s) du dessin').format(
                    found['name'], len(gone))))
            where = tr('Lot « {0} »').format(found['name'])
            empty_ = tr('Lot « {0} » : aucune opération active').format(found['name'])
        elif k in ('operations', 'machine'):
            if k == 'machine' and find_layer(doc, st.get('layer', '')) is None:
                out.append((BLOQUANT, tr('Étape {0} : calque « {1} » introuvable dans le dessin').format(
                    i, st.get('layer', ''))))
            ops = step_ops(setup, st)
            placed |= {o.id for o in ops}
            gone = step_missing(setup, st)               # (rgamme5) disparues de la liste FAO : dites, jamais
            if gone:                                     # sautées en silence (plus rien : le blocage ci-dessous)
                spec = machine_steps(post_key).get(st.get('action', ''), {}) if k == 'machine' else {}
                label = st.get('label') or spec.get('label') or (st.get('action') if k == 'machine' else '') or i
                out += [(ATTENTION, tr('Étape « {0} » : opération « {1} » introuvable, ignorée').format(
                    tr(str(label)), ref)) for ref in gone]
            where = tr('Étape {0}').format(i)
            empty_ = tr('Étape {0} : aucune opération active').format(i) if k == 'operations' else \
                tr('Étape {0} : rien à usiner (calque « {1} » vide, ou étape non préparée)').format(
                    i, st.get('layer', ''))
        else:
            continue
        if k == 'lot' and used[found['name']] > 1:
            continue                                     # déjà contrôlé à son premier appel (appelé deux fois :
        for o in ops:                                    # voulu, c'est dit plus bas)
            if o.enabled:
                seats.setdefault(o.id, []).append(where)
        if not [o for o in ops if o.enabled]:
            out.append((BLOQUANT, empty_))
        for o in ops:
            if not o.enabled:                            # partout la même règle : pas écrite, et c'est dit
                out.append((ATTENTION, tr('{0} : « {1} » désactivée, pas écrite').format(where, o.name or o.kind)))
            elif o.kind != 'instruction' and o.id not in computed:
                out.append((BLOQUANT, tr('{0} : « {1} » sans parcours (« Mettre à jour »)').format(
                    where, o.name or o.kind)))
            elif o.kind == 'instruction' and o.instruction in OUTSIDE:
                out.append((ATTENTION, tr('{0} : instruction « {1} » ({2}) hors des niveaux de la gamme — les '
                                          'décalages et les pauses de la gamme n\'en tiennent pas compte ; mettre '
                                          'plutôt une étape « pause » ou un niveau du zéro').format(
                    where, o.name or o.instruction, o.instruction)))
    for oid, where in seats.items():
        if len(where) > 1:                               # un lot et une étape, deux étapes : usinée deux fois
            o = by_id[oid]
            out.append((BLOQUANT, tr('« {0} » est dans plusieurs étapes ({1}) : elle serait usinée deux fois').format(
                o.name or o.kind, ', '.join(where))))
    from . import linked_sets                            # jamais à moitié actif (08/12) : un membre écrit par
    for grp in linked_sets.groups(setup, doc, **(linked or {})):   # une étape, un autre non (désactivé, ou dans
        members = [setup.operations[k] for k in grp]     # aucune étape) — la gamme ne le laisse pas passer
        left = [o for o in members if o.id not in seats]
        if left and len(left) < len(members):
            out.append((BLOQUANT, tr('Ensemble lié en partie dans la gamme : {0} — pas écrite(s) : {1} (désactivée(s) '
                                     'ou dans aucune étape) ; une finition sans son ébauche, une reprise sans ce '
                                     'qu’elle reprend. Pour écrire la gamme : activez {1} et mettez-la(les) dans une '
                                     'étape (un lot ou une étape « opérations »), ou désactivez tout l’ensemble '
                                     '(bouton marche/arrêt d’une de ses lignes, liste FAO)').format(
                linked_sets.names(members), linked_sets.names(left))))
    for name, n in used.items():
        if n > 1:
            out.append((INFO, tr('Lot « {0} » appelé {1} fois').format(name, n)))
    idle = [x['name'] for x in g.get('lots') or [] if x['name'] not in used and x['ops']]
    if idle:
        out.append((ATTENTION, tr('Lot(s) appelé(s) par aucune étape, pas écrit(s) : {0}').format(', '.join(idle))))
    loose = [o for o in setup.operations if o.enabled and o.id not in placed]
    if loose:                                            # opérations et instructions (palpage, message…) : aucune
        out.append((ATTENTION, tr('{0} opération(s) ou instruction(s) active(s) dans aucune étape, pas écrites : '
                                  '{1}').format(len(loose), ', '.join(o.name or o.kind for o in loose[:8]) +
                                                (' …' if len(loose) > 8 else ''))))
    from .post import written_instructions
    known = written_instructions(post_key)               # une machine qui n'appelle pas de programme : ses lots
    if joined(setup, g, post_key):
        out.append((ATTENTION, tr('Cette machine n\'appelle pas un programme depuis un autre : tout est écrit dans un '
                                  'seul programme, les lots à leur place et les niveaux du zéro ajoutés aux Z. '
                                  'Faire un premier essai à vide, l\'outil au-dessus de la pièce')))
        if any(st.get('kind') == 'pause' for st in steps):
            out.append((ATTENTION, tr('Pauses : dans un seul programme, il n\'y a pas de « Non » pour '
                                      'sauter la suite')))
    elif known is not None:                              # manqueraient au programme principal, sans un mot
        if used and 'appel_programme' not in known:
            out.append((BLOQUANT, tr('Cette machine n\'appelle pas un programme depuis un autre : les lots ne seraient '
                                     'pas usinés. Mettre leurs opérations dans des étapes « opérations », ou écrire un '
                                     'fichier par lot (Grouper les programmes : Par lot)')))
        if 'decalage_origine' not in known and any(dz for _i, _z, dz in levels(g)):
            out.append((BLOQUANT, tr('Cette machine n\'écrit pas les niveaux du zéro : les mettre à 0 dans les étapes, '
                                     'et donner un Z de départ aux opérations')))
    bad = sorted(v for v in outcomes(g) | outcomes(g, skip_rest=True) if abs(v) > EPS)
    if bad:                                              # garde-fou : `levels` l'empêche
        out.append((BLOQUANT, tr('Décalages d\'origine : le cumul en fin de programme n\'est pas nul sur tous les '
                                 'chemins ({0} mm)').format(', '.join(f'{v:g}' for v in bad))))
    return out


def _paths_of(doc, s, items, by_op) -> list:
    """Les parcours d'un fichier, dans l'ordre de `items` [(opération, réglages ajoutés au cycle)] : les instructions
    (celles de la machine comprises) calculées ici — rien de long —, les autres prises dans les parcours calculés."""
    from . import strategies
    by_new = {o.id: o for o in s.operations}
    out = []
    for o, extra in items:
        if o.kind == 'instruction':
            tp = strategies.compute(doc, s, by_new.get(o.id, o))
            if extra and tp.cycles:
                tp.cycles = [dict(c, params=dict(c.get('params') or {}, **extra)) for c in tp.cycles]
            out.append(tp)
        else:
            out += by_op.get(o.id, [])
    return out


def generate(doc, setup, g: dict, post_key: str, toolpaths, folder: str, *, title: str = '', box_mm=None,
             origin=None, run=None, linked=None) -> Plan:
    """Les textes de tous les fichiers de la gamme, sans rien écrire : les lots d'abord (leur extension donne les
    chemins des appels), puis le programme principal ; les contrôles de la gamme (`check`, `linked`) et ceux du
    plugin."""
    from . import post
    run = run or post.run
    plan = Plan(folder=str(folder or ''))
    plan.issues = check(doc, setup, g, toolpaths, post_key, folder, box_mm, linked)
    if plan.blocking():
        return plan

    plan.remarks = remarks_of(post_key)

    def outputs(res, stem: str, fallback_ext: str = '') -> tuple:
        """([(nom, texte)], [(nom, texte)] à relire, nom fixé par le post ?) d'un résultat du post. Un seul fichier :
        nommé `stem` — sauf si le post lui a donné un autre nom, celui qu'attend la machine (une touche de fonction
        du pupitre : FunctionKey4.simpl), gardé tel quel."""
        files = list(res.files) or ([(stem + res.extension, res.text)] if res.text else [])
        check_ = list(getattr(res, 'check_files', None) or files)
        fixed = False
        if len(files) == 1:
            given = pathlib.Path(files[0][0])
            fixed = given.stem.casefold() != stem.casefold()
            if not fixed:
                files = [(stem + (res.extension or fallback_ext or given.suffix), files[0][1])]
        return files, check_, fixed
    by_op: dict = {}
    for tp in toolpaths or ():
        by_op.setdefault(tp.op_id, []).append(tp)
    used = []
    single = joined(setup, g, post_key)                  # tout dans le programme principal : aucun fichier de lot
    for st in g.get('steps') or []:
        if st.get('kind') == 'lot' and not single:
            name = lot(g, st['lot'])['name']
            if name not in used:
                used.append(name)
    calls = {}
    for name in used:
        ops = [o for o in lot_ops(setup, g, name) if o.enabled]
        s = derived_setup(setup, ops, 'lot')
        paths = _paths_of(doc, s, [(o, None) for o in ops], by_op)
        res = run(post_key, paths, s, title=f'{title} - {name}' if title else name, stem=safe_name(name),
                  box_mm=box_mm, out_dir=plan.folder, origin=origin, doc=doc)
        files, check_, fixed = outputs(res, safe_name(name))
        plan.extension = plan.extension or res.extension
        if files and fixed:
            plan.issues.append((INFO, tr('Lot « {0} » écrit sous le nom donné par la machine : {1}').format(
                name, files[0][0])))
        if not files:
            plan.issues.append((BLOQUANT, tr('Lot « {0} » : aucun programme écrit').format(name)))
            plan.issues += [(BLOQUANT, f'{name} : {w}') for w in res.warnings[:10]]
            continue
        for k, (fname, text) in enumerate(files):
            plan.files.append(FileOut(fname, text, 'lot', name, res.encoding, list(res.warnings) if k == 0 else [],
                                      [tp for tp in paths if tp.moves] if k == 0 else [], check_ if k == 0 else []))
        calls[name] = str(pathlib.Path(plan.folder) / files[0][0])
    if plan.blocking():
        return plan
    origin_of = {}
    if single:
        items, by_op, origin_of = joined_plan(setup, g, by_op, doc)
    else:
        items = main_plan(setup, g, calls)
    ops = [o for o, _x in items]
    s = derived_setup(setup, ops, 'main')
    s.gamme_single = single                              # dit au post : un seul programme, même s'il en fait plusieurs
    paths = _paths_of(doc, s, items, by_op)
    main = safe_name(g.get('main') or 'Main')
    res = run(post_key, paths, s, title=title or main, stem=main, box_mm=box_mm, out_dir=plan.folder,
              origin=origin, doc=doc)
    files, check_, fixed = outputs(res, main, plan.extension)
    if not files:
        plan.issues.append((BLOQUANT, tr('Programme principal : aucun programme écrit')))
        plan.issues += [(BLOQUANT, w) for w in res.warnings[:10]]
        return plan
    if fixed:
        plan.issues.append((INFO, tr('Programme principal écrit sous le nom donné par la machine : {0}').format(
            files[0][0])))
    plan.extension = plan.extension or res.extension
    if single and len(files) > 1:
        plan.issues.append((ATTENTION, tr('La machine demande un programme par parcours : {0} fichiers, à lancer dans '
                                          'l\'ordre de leurs numéros').format(len(files))))
    for tp in paths:                                     # (les contrôles qui suivent lisent la liste FAO)
        tp.op_id = origin_of.get(tp.op_id, tp.op_id)
    for k, (fname, text) in enumerate(files):
        plan.files.append(FileOut(fname, text, 'main', '', res.encoding, list(res.warnings) if k == 0 else [],
                                  [tp for tp in paths if tp.moves] if k == 0 else [], check_ if k == 0 else []))
    seen: dict = {}
    for f in plan.files:                                 # deux fichiers du même nom : l'un écraserait l'autre
        other = seen.setdefault(f.name.casefold(), f)
        if other is not f:
            plan.issues.append((BLOQUANT, tr('Deux fichiers de la gamme portent le même nom : {0} ({1}, {2}) — '
                                             'renommer un lot').format(
                f.name, other.lot or tr('programme principal'), f.lot or tr('programme principal'))))
    if plan.blocking():
        return plan
    hook = None
    try:
        fn, _m = post._resolve(post_key)
        hook = getattr(fn, 'gamme_check', None)
    except Exception:                                    # noqa: BLE001
        hook = None
    if callable(hook):
        try:
            got = hook([(f.name, f.text) for f in plan.files], files[0][0]) or []
            plan.issues += [(lv if lv in (BLOQUANT, ATTENTION, INFO) else ATTENTION, str(t)) for lv, t in got]
        except Exception as ex:                          # noqa: BLE001 — le contrôle en défaut : on le dit
            plan.issues.append((ATTENTION, tr('Contrôle de la machine impossible : {0}').format(ex)))
    return plan


_HEAD = 10


def remarks_of(post_key: str) -> tuple:
    """Les débuts d'une ligne de commentaire dans les programmes du post `post_key` (attribut `remarks` de sa
    fonction : un tuple, ou une fonction qui le rend), `REMARKS` d'office."""
    from . import post
    try:
        fn, _m = post._resolve(post_key)
        got = getattr(fn, 'remarks', None) if fn is not None else None
        got = got() if callable(got) else got
    except Exception:                                    # noqa: BLE001
        got = None
    if isinstance(got, str):
        got = (got,)
    got = tuple(str(x) for x in got or () if str(x))
    return got or REMARKS


def same_program(old: str, new: str, remarks=REMARKS) -> bool:
    """Deux textes du même programme ? Fins de ligne ignorées ; dans les premières lignes (l'en-tête), une ligne
    de commentaire (`remarks` : ses débuts, ceux du post) qui ne diffère que par ses chiffres (la date d'écriture)
    compte pour la même."""
    a = old.replace('\r\n', '\n').split('\n')
    b = new.replace('\r\n', '\n').split('\n')
    if len(a) != len(b):
        return False
    marks = tuple(remarks or REMARKS)
    for k, (x, y) in enumerate(zip(a, b)):
        if x != y and (k >= _HEAD or not x.lstrip().startswith(marks)
                       or re.sub(r'\d', '', x) != re.sub(r'\d', '', y)):
            return False
    return True


def digest(text: str) -> str:
    """L'empreinte d'un texte de programme (fins de ligne ignorées) : la gamme retient celle de ce qu'elle a écrit."""
    return hashlib.sha1(str(text).replace('\r\n', '\n').encode('utf-8', 'replace')).hexdigest()


def _read(p: pathlib.Path, encoding: str):
    try:
        return p.read_bytes().decode(encoding or 'utf-8', 'replace')
    except OSError:
        return None


def pending(plan: Plan, g: dict | None = None, force: bool = False) -> tuple:
    """Ce que `write` ferait : ([(fichier du plan, chemin, texte actuel ou None)] à écrire — les lots d'abord, le
    programme principal en dernier —, [noms inchangés], [noms des fichiers qui existent, diffèrent et ne sont pas ce
    que la gamme y a écrit la dernière fois] : à remplacer avec l'accord de l'opérateur)."""
    folder = pathlib.Path(plan.folder)
    moved = g is not None and bool(g.get('last_folder')) and pathlib.Path(g['last_folder']) != folder
    force = force or moved
    mine = {} if moved else ((g or {}).get('written') or {})
    todo, same, foreign = [], [], []
    marks = getattr(plan, 'remarks', REMARKS)
    for f in sorted(plan.files, key=lambda f: f.kind == 'main'):
        p = folder / f.name
        old = _read(p, f.encoding) if p.is_file() else None
        if old is not None and not force and same_program(old, f.text, marks):
            same.append(f.name)
            continue
        if old is not None and not same_program(old, f.text, marks) and mine.get(f.name) != digest(old):
            foreign.append(f.name)
        todo.append((f, p, old))
    return todo, same, foreign


def write(plan: Plan, g: dict | None = None, force: bool = False, confirm=None):
    """Écrit les fichiers du plan qui ont changé (tous si `force` ou si le dossier a changé) : rend (écrits,
    inchangés), des noms de fichiers ; None si l'opérateur refuse de remplacer des fichiers (`confirm(noms)` : vrai
    pour remplacer ; sans `confirm`, ils le sont). Chaque fichier est écrit à côté (`.tmp`) puis mis à sa place, les
    lots avant le programme principal : une écriture coupée ne laisse ni fichier à moitié écrit, ni programme
    principal qui appelle un lot pas encore écrit. `g` : la gamme, qui retient le dossier et les empreintes écrites."""
    folder = pathlib.Path(plan.folder)
    todo, same, foreign = pending(plan, g, force)
    if foreign and confirm is not None and not confirm(foreign):
        return None
    folder.mkdir(parents=True, exist_ok=True)
    moved = g is not None and bool(g.get('last_folder')) and pathlib.Path(g['last_folder']) != folder
    marks = {} if g is None or moved else dict(g.get('written') or {})
    written = []
    for f, p, _old in todo:
        tmp = p.with_name(p.name + '.tmp')
        try:
            with open(tmp, 'w', encoding=f.encoding, errors='replace', newline='\r\n') as fh:
                fh.write(f.text)
            os.replace(tmp, p)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        marks[f.name] = digest(f.text.encode(f.encoding, 'replace').decode(f.encoding, 'replace'))
        written.append(f.name)
    for name in same:
        f = next(x for x in plan.files if x.name == name)
        old = _read(folder / name, f.encoding)
        if old is not None:
            marks[name] = digest(old)
    if g is not None:
        g['last_folder'] = str(folder)
        g['written'] = marks
    return written, same


def lot_groups(setup, g: dict):
    """Pour « Grouper les programmes › Par lot » : une fonction parcours → nom du lot de son opération ('' : aucun)."""
    owner = {i: x['name'] for x in g.get('lots') or [] for i in x['ops']}

    def lot_of_path(tp) -> str:
        return owner.get(getattr(tp, 'op_id', ''), '')
    return lot_of_path
