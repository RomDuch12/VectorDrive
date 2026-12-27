"""Post-processeurs : parcours → programme machine.

Tout programme sort avec un en-tête « à simuler avant usinage » et des
avertissements (cotes sous la profondeur prévue, hors de la machine,
outil sans régime…) : VectorDrive ne connaît ni la pièce bridée ni les
longueurs d'outil réelles.

Un post-processeur rend un ou plusieurs fichiers (`PostResult.files` :
nom, texte) ; `stem` est le nom choisi pour le programme. Celui qui écrit des
arcs le dit (attribut `arcs` de sa fonction) : ses parcours lui arrivent
ajustés en arcs à la tolérance du réglage (`CamSetup.arc_fit`, cam.arcfit).
Celui qui a un paramètre `machine_dir` reçoit, à l'écriture, le dossier tel que
la machine le voit s'il diffère (sinon rien : noms seuls) ; avec l'attribut
`full_paths` de sa fonction, il le reçoit toujours à l'écriture, en chemin
complet (laser TAU : ClTerm ne cherche pas un fichier cité par son nom seul) ;
en aperçu, comme les autres.

Le cœur n'en contient aucun : les post-processeurs et les fiches machine
viennent des plugins (`plugins.Api.add_post`, `add_post_provider` pour
ceux qu'on tire des fichiers machine d'un dossier). Sans plugin, les
parcours se calculent, se voient et se simulent, sans programme à écrire.
"""
from __future__ import annotations

import os
import pathlib

from dataclasses import dataclass, field


@dataclass
class PostResult:
    text: str
    warnings: list = field(default_factory=list)
    extension: str = '.nc'
    encoding: str = 'ascii'
    files: list = field(default_factory=list)       # [(nom de fichier, texte)]
    #: facultatif — les plages du programme : [{'file': rang du fichier (0 d'office), 'first', 'last' : lignes
    #: numérotées de 0, 'kind' : 'sequence', 'parcours'…, 'label' : son nom, 'path' : rang du parcours parmi ceux
    #: reçus (absent : aucun)}] ; la fenêtre du programme en fait son plan, ses blocs repliables et ses surlignages
    sections: list = field(default_factory=list)
    #: facultatif — fichiers binaires joints au programme, écrits à côté de lui : [(nom de fichier, octets)] (l'image
    #: de l'aperçu du programme Datron…) ; donnés seulement quand le post est appelé avec `attach` (à l'écriture)
    attachments: list = field(default_factory=list)


def attach_kw() -> dict:
    """{'attach': True} pour `run` à l'écriture ; {} si `run` a été remplacé par une fonction qui ne connaît pas ce
    paramètre (un essai, un plugin qui l'enveloppe) : l'écriture reste celle d'avant."""
    return {'attach': True} if _named(run, 'attach') else {}


def attachment_paths(res, folder) -> list:
    """Les chemins où iront les fichiers joints de `res` dans `folder` (nom seul ; contenus en octets seulement)."""
    out = []
    for name, data in list(getattr(res, 'attachments', None) or ()):
        name = pathlib.Path(str(name)).name
        if name and isinstance(data, (bytes, bytearray)):
            out.append((pathlib.Path(folder) / name, bytes(data)))
    return out


def write_text(path, text: str, encoding: str = 'utf-8') -> None:
    """Un programme (ou son rapport) écrit d'un coup, lignes finies par CR LF : jamais un programme coupé en route à la
    place de celui d'avant (`io.registry.write_whole`)."""
    from ...io.registry import write_whole
    write_whole(path, text.replace('\n', '\r\n').encode(encoding, errors='replace'))


def write_attachments(res, folder, skip=()) -> list:
    """Les fichiers joints de `res` écrits dans `folder` ; rend leurs chemins. Un nom avec un dossier est ramené à
    son nom seul (rien n'est écrit ailleurs) ; un contenu qui n'est pas en octets est laissé de côté ; `skip` : chemins
    à ne pas écrire. Un fichier qui ne s'écrit pas (verrouillé…) est noté dans les avertissements de `res`, sans
    arrêter le reste."""
    from ...io.registry import write_whole
    out = []
    banned = {str(pathlib.Path(x)).lower() for x in skip}
    for f, data in attachment_paths(res, folder):
        if str(f).lower() in banned:
            continue
        try:
            write_whole(f, data)
        except OSError as ex:
            res.warnings = list(res.warnings) + [f'fichier joint non écrit : {f.name} ({ex})']
            continue
        out.append(f)
    return out


def ascii_only(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize('NFKD', s)
    return ''.join(c for c in s if 32 <= ord(c) < 127)


#: instructions sans lesquelles la pièce est fausse : elles déplacent le zéro, ou usinent
MOVING = frozenset({'appel_programme', 'decalage_origine', 'repere_local', 'rotation_repere', 'miroir',
                    'retablir_miroir',
                    'mesure_orientation', 'bloc', 'palpage_z', 'palpage_memorise', 'palpage_coin', 'palpage_arete',
                    'palpage_rectangle', 'palpage_symetrie', 'palpage_u'})


def written_instructions(key: str):
    """Les instructions que le post `key` sait écrire (attribut `instructions` de sa fonction) (None : non dit)."""
    try:
        got = getattr(_resolve(key)[0], 'instructions', None)
        return None if got is None else frozenset(str(x) for x in got)
    except Exception:                                    # noqa: BLE001 — un plugin en défaut : rien à en dire
        return None


def single_program(key: str) -> bool:
    """Le post `key` veut-il la gamme de production entière dans un seul programme, lots à leur place et niveaux ajoutés
    aux Z (attribut `gamme_single` de sa fonction : vrai, ou une fonction de la fiche machine) ? Faux : non dit."""
    try:
        fn, machine = _resolve(key)
        got = getattr(fn, 'gamme_single', False)
        return bool(got(machine) if callable(got) else got)
    except Exception:                                    # noqa: BLE001 — un plugin en défaut : rien à en dire
        return False


def unwritten(fn, toolpaths) -> list[str]:
    """Les instructions du programme que ce post n'écrit pas (s'il dit lesquelles il écrit) : bloquant si la pièce est
    fausse sans elles."""
    known = getattr(fn, 'instructions', None)
    if known is None:
        return []
    from .. import instructions as INS
    out = []
    for tp in toolpaths:
        for cy in tp.cycles or ():
            name = cy.get('name', '') if isinstance(cy, dict) and cy.get('kind') == 'instruction' else ''
            if not name or name in known or name == 'externe':
                continue
            ins = INS.describe(name)
            text = f'« {tp.name or (ins.label if ins else name)} » : instruction que cette machine n\'écrit pas'
            out.append(f'BLOQUANT : {text}, la pièce serait fausse sans elle' if name in MOVING else text)
    return out


def moved_probes(toolpaths) -> list[str]:
    """Les palpages réglés pour la plaque entière dans sa position initiale, que la pose du programme (orientation de
    sortie, panneau) rend faux (`checked_probes`)."""
    out = []
    for tp in toolpaths:
        if any(isinstance(cy, dict) and cy.get('moved') for cy in tp.cycles or ()):
            out.append(f'BLOQUANT : « {tp.name or "palpage"} » : palpage réglé pour la plaque entière dans sa '
                       'position initiale. Ici, elle est tournée ou coupée en panneaux : le palpeur toucherait un '
                       'autre côté, ou le zéro irait ailleurs — remettre l\'orientation de sortie à « Position '
                       'initiale », ou retirer ce palpage et prendre l\'origine à la main')
    return out


#: opérations sans profondeur demandée : celle de la pointe vient de la largeur du chanfrein (et du trou) et du cône
OWN_DEPTH = frozenset({'chanfrein', 'chanfrein_bord'})


def check(toolpaths, setup, surfaces=None) -> list[str]:
    """Contrôles communs à tous les post-processeurs ; `surfaces` : {opération : hauteur de la pièce ronde}
    (`wrap.surface_of`) des parcours enroulés."""
    out = []
    ops = {o.id: o for o in setup.operations}
    tol_wrap = 2 * float(getattr(setup, 'tolerance', 0.0) or 0.0) + float(getattr(setup, 'arc_fit', 0.0) or 0.0)
    for tp in toolpaths:
        op = ops.get(tp.op_id)
        tool = setup.tool(tp.tool_id)
        if tp.source == 'vectordrive' and op is not None:
            lowest = min((m.z for m in tp.moves), default=0.0)
            floor = abs(op.depth) - float(getattr(op, 'z_start', 0.0) or 0.0)     # comptée depuis le Z de départ
            if (getattr(op, 'wrap', 'none') or 'none') != 'none':     # … et depuis la surface de la pièce ronde
                z_at, floor = (surfaces or {}).get(op.id), abs(op.depth)
                lowest = 0.0 if z_at is None else min((m.z - z_at(m.x, m.y) for m in tp.moves
                                                       if z_at(m.x, m.y) > float('-inf')), default=0.0) + tol_wrap
            if str(op.kind).startswith('laser'):         # passages laser descendus : le dernier, −(n − 1) × descente
                from ..strategies import _passes, pass_z
                floor = max(floor, -pass_z(op, _passes(op) - 1))
            elif op.kind in OWN_DEPTH or not op.depth:   # aucune cote demandée : chanfrein, profondeur 0 (automatique)
                floor = float('inf')
            if lowest < -floor - 1e-6:
                out.append(f'« {tp.name} » descend à {lowest:.3f} mm, sous la profondeur prévue')
        if tool is not None and tool.kind != 'laser' and not tool.spindle:
            out.append(f'outil « {tool.name} » sans régime de broche')
        wire = any(isinstance(c, dict) and c.get('kind') == 'fil_edm' for c in (tp.cycles or ()))
        out.extend(f'« {tp.name} » : {w}' for w in tp.warnings      # électroérosion à fil (round 1178) : ses
                   if not (wire and str(w).startswith('BLOQUANT')))   # bloquants, le post les reprend
    return out


#: post-processeurs du cœur : aucun (ils viennent des plugins)
BUILTIN: dict = {}


class PostError(ValueError):
    pass


def _plugin_posts() -> dict:
    from ...plugins import REGISTRY
    return REGISTRY.posts


def _providers() -> list:
    from ...plugins import REGISTRY
    return list(REGISTRY.post_providers)


def default_machines_dir() -> str:
    """Dossier de fiches machine livré par un plugin (`default_machines()`
    d'un fournisseur), pour quand l'utilisateur n'en a choisi aucun ; ''
    s'il n'y en a pas."""
    for prov in _providers():
        fn = getattr(prov, 'default_machines', None)
        if fn is None:
            continue
        try:
            d = fn()
        except Exception:                            # plugin en défaut : pas de dossier par défaut
            continue
        if d and pathlib.Path(d).is_dir():
            return str(d)
    return ''


def has_machine_files() -> bool:
    """Un plugin sait-il tirer des post-processeurs de fichiers machine ?"""
    return bool(_providers())


def posts(machines_dir: str = '') -> dict:
    """Post-processeurs disponibles : clé → libellé (ceux des plugins, puis
    ceux qu'ils tirent des fichiers machine du dossier `machines_dir`)."""
    out = dict(BUILTIN)
    out.update({k: v[0] for k, v in _plugin_posts().items()})
    if machines_dir:
        for prov in _providers():
            try:
                out.update(prov.posts(machines_dir))
            except Exception:                        # dossier illisible, fiche abîmée : on passe
                continue
    return out


def rotary(machine) -> bool:
    """Fiche machine qui enroule par l'axe rotatif (TypeEdit : Mset40 ≠ 0,
    bouton Cylindre/Cône du post-processeur)."""
    if machine is None or not hasattr(machine, 'get'):
        return False
    import re
    digits = re.sub(r'[^0-9]', '', str(machine.get('Mset40', '0') or '0').split(',')[0])
    return bool(digits) and int(digits) != 0


def double_wrap(toolpaths, setup, machine) -> list[str]:
    """Parcours enroulés pour une machine 3 axes (cam.wrap) alors que la fiche
    machine enroule déjà par l'axe rotatif : refus (ils le seraient deux fois)."""
    if not rotary(machine):
        return []
    ops = {o.id: o for o in setup.operations}
    names = [tp.name or getattr(ops.get(tp.op_id), 'name', '') for tp in toolpaths
             if tp.moves and (getattr(ops.get(tp.op_id), 'wrap', 'none') or 'none') != 'none']
    if not names:
        return []
    return [f'export refusé : {", ".join(f"« {n} »" for n in names[:5])} enroulé(s) pour une machine 3 axes, et la '
            'fiche machine enroule déjà par l\'axe rotatif (Mset40) — choisir l\'un ou l\'autre']


def family(key: str) -> str:
    """La machine désignée par une clé de post-processeur : la clé elle-même,
    ou pour une fiche machine celle du post-processeur qu'elle désigne
    (« mah:…Datron.MAH » → 'datron')."""
    if not key or key in _plugin_posts():
        return key or ''
    fns = {k: v[1] for k, v in _plugin_posts().items()}
    for prov in _providers():
        try:
            got = prov.resolve(key)
        except Exception:                                # fiche illisible : la clé telle quelle
            got = None
        if got:
            target = got[0]
            if isinstance(target, str):
                return target
            return next((k for k, fn in fns.items() if fn is target), key)
    return key


def _accepts(fn, name: str) -> bool:
    import inspect
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind == p.VAR_KEYWORD for p in params.values())


def _shift_instruction(cy: dict, dx: float, dy: float) -> dict:
    """Instruction machine : ses positions prises sur le dessin (palpages :
    x, y ; mesure d'orientation : x1, y1, x2, y2) décalées comme les
    parcours ; les décalages (incréments) et le reste inchangés."""
    from .. import instructions as INS
    ins = INS.describe(cy.get('name', ''))
    if ins is None or not ins.pick or not isinstance(cy.get('params'), dict):
        return cy
    keys = (('x1', 'y1'), ('x2', 'y2')) if ins.pick == 'two_circles' else (('x', 'y'),)
    p = dict(cy['params'])
    for kx, ky in keys:
        try:
            if kx in p:
                p[kx] = float(p[kx]) - dx
            if ky in p:
                p[ky] = float(p[ky]) - dy
        except (TypeError, ValueError):
            pass
    return dict(cy, params=p)


def shifted(toolpaths, origin) -> list:
    """Copies des parcours (et de leurs cycles de trous, et des positions de
    leurs palpages) dont l'origine `origin` (x, y en mm, celle du dessin)
    devient le zéro ; les mêmes parcours si l'origine est absente ou au zéro."""
    import copy
    from ..model import Move, keep_pass
    try:
        dx, dy = float(origin[0]), float(origin[1])
    except (TypeError, ValueError, IndexError):
        return list(toolpaths)
    if abs(dx) < 1e-12 and abs(dy) < 1e-12:
        return list(toolpaths)
    out = []
    for tp in toolpaths:
        c = copy.copy(tp)                                # attributs ajoutés en route (parts, brut…) gardés
        c.moves = [keep_pass(m, Move(m.kind, m.x - dx, m.y - dy, m.z, m.cx - dx, m.cy - dy, fin=m.fin)) if m.is_arc
                   else keep_pass(m, Move(m.kind, m.x - dx, m.y - dy, m.z, fin=m.fin)) for m in tp.moves]
        c.cycles = [dict(cy, x=float(cy['x']) - dx, y=float(cy['y']) - dy)
                    if isinstance(cy, dict) and 'x' in cy and 'y' in cy else
                    _shift_instruction(cy, dx, dy) if isinstance(cy, dict) and cy.get('kind') == 'instruction'
                    else cy for cy in (tp.cycles or [])]
        out.append(c)
    return out


#: le zéro des programmes (TypeEdit : positionnement de la pièce, fenêtre Usinage) : celui qu'attend la machine
#: ('machine' : son post-processeur ou sa fiche le disent, sinon l'origine du dessin), l'origine du dessin, ou un
#: point de la plaque que l'opérateur retrouve sur la machine quand il règle l'origine
ZEROS = ('machine', 'dessin', 'plaque_hg', 'plaque_centre', 'plaque_bg')
#: les points de la plaque
PLATE_ZEROS = ('plaque_hg', 'plaque_centre', 'plaque_bg')


def default_zero(key: str) -> str:
    """Le zéro qu'attend la machine du post-processeur `key`, pris quand le dessin laisse le choix à la machine
    ('machine') : celui que déclare la fonction d'écriture d'un plugin (attribut `program_zero`) ou le fournisseur
    d'une fiche machine (`default_zero(clé)`) — par exemple le coin supérieur gauche de la plaque, pour une machine où
    l'opérateur règle l'origine sur ce coin au lancement ; 'dessin' (l'origine du dessin) sinon, ou pour une réponse
    inconnue."""
    got = ''
    entry = _plugin_posts().get(key) if key else None
    if entry is not None:
        got = getattr(entry[1], 'program_zero', '') or ''
    elif key:
        for prov in _providers():
            fn = getattr(prov, 'default_zero', None)
            if fn is None:
                continue
            try:
                got = fn(key) or ''
            except Exception:                            # fiche illisible, plugin en défaut : aucun zéro demandé
                got = ''
            if got:
                break
    return got if got in ZEROS[1:] else 'dessin'


def effective_zero(zero: str, key: str) -> str:
    """Le zéro du réglage `zero` pour le post-processeur `key` : celui qu'attend la machine pour 'machine' (ou un
    réglage inconnu), sinon le réglage lui-même."""
    return zero if zero in ZEROS[1:] else default_zero(key)


def zero_point(zero: str, plate, origin=None):
    """Le zéro du programme (x, y en mm du dessin) : un point de la plaque `plate` pour 'plaque_hg' (coin supérieur
    gauche ; TE : « Origine-plaque au coin supérieur gauche »), 'plaque_centre' (TE : « Centre-plaque au centre ») ou
    'plaque_bg' (coin inférieur gauche) ; `origin` (l'origine du dessin, None au zéro du dessin) pour 'dessin', pour un
    choix inconnu ou sans plaque."""
    if plate is None or zero not in PLATE_ZEROS:
        return origin
    x0, y0, w, h = float(plate.x), float(plate.y), float(plate.width), float(plate.height)
    if w <= 0 or h <= 0:
        return origin
    return {'plaque_hg': (x0, y0 + h), 'plaque_centre': (x0 + w / 2, y0 + h / 2), 'plaque_bg': (x0, y0)}[zero]


def zero_text(plate, origin) -> tuple:
    """Où tombe le zéro du programme `origin` (x, y en mm du dessin ; None : le zéro du dessin) sur la plaque
    `plate` : (texte, repérable). Un coin ou le centre de la plaque se retrouvent sur la machine quand l'opérateur
    règle l'origine ; un autre point, ou un dessin sans plaque, non."""
    try:
        ox, oy = (float(origin[0]), float(origin[1])) if origin is not None else (0.0, 0.0)
    except (TypeError, ValueError, IndexError):
        ox, oy = 0.0, 0.0
    if plate is None or not (plate.width > 0 and plate.height > 0):
        return 'zéro du dessin, sans plaque : sa place sur la pièce n\'est pas connue', False
    x0, y0, w, h = float(plate.x), float(plate.y), float(plate.width), float(plate.height)
    for (u, v), name in (((0, 1), 'coin supérieur gauche de la plaque'), ((0.5, 0.5), 'centre de la plaque'),
                         ((0, 0), 'coin inférieur gauche de la plaque'), ((1, 1), 'coin supérieur droit de la plaque'),
                         ((1, 0), 'coin inférieur droit de la plaque')):
        if abs(ox - (x0 + u * w)) <= 0.01 and abs(oy - (y0 + v * h)) <= 0.01:
            return name, True
    return (f'X {round(ox - x0, 3):g} ; Y {round(oy - y0, 3):g} mm depuis le coin inférieur gauche de la plaque, '
            'ni un coin ni le centre'), False


def _file_part(text: str) -> str:
    """Un morceau de nom de fichier : sans les caractères refusés par Windows."""
    out = ''.join('_' if c in '<>:"/' + chr(92) + '|?*' or ord(c) < 32 else c for c in str(text))
    return out.strip(' .') or 'sans_nom'


def _program_groups(toolpaths, how: str, plan_of=None, lot_of=None) -> list:
    """Les programmes à écrire (TE : Grouper) : [(suffixe du fichier, parcours)], dans l'ordre de la liste. 'plan' : un par plan
    (`plan_of(parcours)` rend son nom) ; 'parcours' : un par opération, numérotés ; 'lot' : un par lot nommé de la gamme
    de production (`lot_of(parcours)` rend son nom, '' : hors lot, sans suffixe) ; sinon tout dans un fichier, sans
    suffixe."""
    paths = list(toolpaths)
    if how == 'lot' and lot_of is not None:
        out = {}
        for tp in paths:
            out.setdefault(lot_of(tp) or '', []).append(tp)
        if len(out) > 1 or '' not in out:
            groups, taken = [], set()
            for name, group in out.items():              # deux lots, un même morceau de nom (« a/b », « a_b ») :
                suffix = base = _file_part(name) if name else ''     # numérotés, jamais le même fichier
                k = 2
                while suffix.casefold() in taken:
                    suffix, k = f'{base}_{k}', k + 1
                taken.add(suffix.casefold())
                groups.append((suffix, group))
            return groups
        return [('', paths)]
    if how == 'plan' and plan_of is not None:
        out: dict = {}
        for tp in paths:
            out.setdefault(plan_of(tp) or '', []).append(tp)
        if len(out) > 1:
            return [(_file_part(name), group) for name, group in out.items()]
    elif how == 'parcours':
        out = {}
        for tp in paths:
            out.setdefault(tp.op_id or id(tp), []).append(tp)
        if len(out) > 1:
            return [(f'{i:02d}_{_file_part(group[0].name)}', group) for i, group in enumerate(out.values(), 1)]
    return [('', paths)]


def program_groups(toolpaths, how: str, plan_of=None, lot_of=None) -> list:
    """Les programmes à écrire (`_program_groups`). Électroérosion à fil (round 1178) : ses parcours (ceux qui
    vont au programme) répartis dans plusieurs programmes ne se contrôlent plus ensemble (ordre des opérations,
    chutes) : chacun y va en copie, avec un avertissement bloquant que le post-processeur reprend."""
    import copy
    from ..wire_edm import BLOCKING, split_wire
    paths = list(toolpaths)                             # une fois (un itérateur ne se relit pas)
    groups = _program_groups(paths, how, plan_of, lot_of)
    spread = sum(1 for _suffix, part in groups if split_wire(part)[1])
    if spread < 2:
        return groups
    note = (f'{BLOCKING} : électroérosion à fil répartie en plusieurs programmes ({spread}, « Programmes » : un par '
            'plan ou par parcours) : l\'ordre des opérations et leurs chutes ne se contrôlent que dans un seul '
            'programme — choisir un seul fichier, ou mettre l\'électroérosion sur un même plan')
    wire = {id(tp) for tp in split_wire(paths)[1]}

    def marked(tp):
        c = copy.copy(tp)
        c.warnings = list(tp.warnings) + [note]
        return c
    return [(suffix, [marked(tp) if id(tp) in wire else tp for tp in part]) for suffix, part in groups]


#: orientations de sortie (TE, page 819) : (u, v) dans la plaque de W x H -> position dans la plaque orientée
ORIENTATIONS = {
    'normal': lambda u, v, W, H: (u, v),
    'miroir_y': lambda u, v, W, H: (W - u, v),
    'miroir_x': lambda u, v, W, H: (u, H - v),
    'r180': lambda u, v, W, H: (W - u, H - v),
    'miroir_r90a': lambda u, v, W, H: (H - v, W - u),
    'r90h': lambda u, v, W, H: (v, W - u),
    'r90a': lambda u, v, W, H: (H - v, u),
    'miroir_r90h': lambda u, v, W, H: (v, u),
}
#: celles qui retournent la plaque : les arcs changent de sens, et l'usinage aussi (avalant et opposition)
MIRRORS = frozenset({'miroir_y', 'miroir_x', 'miroir_r90a', 'miroir_r90h'})
#: celles qui échangent la largeur et la hauteur
QUARTERS = frozenset({'miroir_r90a', 'r90h', 'r90a', 'miroir_r90h'})


def _mapped_instruction(cy: dict, fn) -> dict:
    """Instruction machine : ses positions prises sur le dessin (voir `_shift_instruction`) passées par `fn`."""
    from .. import instructions as INS
    ins = INS.describe(cy.get('name', ''))
    if ins is None or not ins.pick or not isinstance(cy.get('params'), dict):
        return cy
    keys = (('x1', 'y1'), ('x2', 'y2')) if ins.pick == 'two_circles' else (('x', 'y'),)
    p = dict(cy['params'])
    for kx, ky in keys:
        try:
            if kx in p and ky in p:
                p[kx], p[ky] = fn(float(p[kx]), float(p[ky]))
        except (TypeError, ValueError):
            pass
    if ins.pick == 'two_circles':                        # un quart de tour : les repères alignés sur l'autre axe
        zero, q = fn(0.0, 0.0), INS.params_of(cy['name'], p)
        along = INS.AXES[0] if abs(q['x2'] - q['x1']) >= abs(q['y2'] - q['y1']) else INS.AXES[1]
        if q['axis'] != along:                           # (sauf s'il est déjà réglé pour la plaque posée)
            p['axis'] = INS.turned_params(cy['name'], p, lambda u, v: [a - b for a, b in zip(fn(u, v), zero)])['axis']
    return dict(cy, params=p)


def _outline_probe(cy: dict, rect, size, origin, new_origin) -> dict | None:
    """Palpage d'un coin, d'une arête ou du contour de la plaque `rect` elle-même : posée autrement (`size` :
    largeur, hauteur), elle a le même coin à la même place du zéro du programme. None : ce n'est pas elle, ou le zéro
    serait ailleurs."""
    from .. import instructions as INS
    name, (x0, y0, x1, y1), (w, h) = cy['name'], rect, size
    p = INS.params_of(name, cy.get('params'))
    W, H = x1 - x0, y1 - y0
    quarter = abs(w - W) > 1e-6
    if name == 'palpage_coin' and p['view'] == INS.VIEWS[0]:
        sx, sy = INS.CORNER_SIDE[p['corner']]
        if max(abs(p['x'] - (x1 if sx > 0 else x0)), abs(p['y'] - (y1 if sy > 0 else y0))) > 0.01:
            return None
        q = dict(p, x=x0 + (w if sx > 0 else 0.0), y=y0 + (h if sy > 0 else 0.0))
    elif name == 'palpage_arete' and not (quarter and p['rotation_offset'] > 0):
        sx, sy = INS.EDGE_SIDE[p['direction']]
        gap = (x1 - p['x'] if sx > 0 else p['x'] - x0) if sx else (y1 - p['y'] if sy > 0 else p['y'] - y0)
        if abs(gap - abs(p['z_edge_offset'])) > 0.01:
            return None
        u, v = (p['x'] - x0) / W * w, (p['y'] - y0) / H * h      # le long de l'arête : en proportion
        q = dict(p, x=x0 + (u if not sx else w - gap if sx > 0 else gap),
                 y=y0 + (v if not sy else h - gap if sy > 0 else gap))
    elif name == 'palpage_rectangle' and p['probe_side'] == INS.VIEWS[0]:
        sx, sy = INS.CORNER_SIDE.get(p['origin'], (0, 0))    # son centre, ou un coin
        off = (p['width_x'] - W, p['width_y'] - H, p['x'] - x0 - W * (1 + sx) / 2, p['y'] - y0 - H * (1 + sy) / 2)
        places = [p[k] for k in p if 'measure_' in k and k.endswith('_shift')] + [p['rotation_distance']]
        if max(map(abs, off)) > 0.01 or quarter and any(places):     # (des points choisis pour l'autre sens)
            return None
        q = dict(p, x=x0 + w * (1 + sx) / 2, y=y0 + h * (1 + sy) / 2, width_x=w, width_y=h)
        p = dict(p, width_x=w, width_y=h)                # le contour de la plaque posée : ses cotes à elle
    else:
        return None
    same = INS.same_seat(INS.probe_seat(name, p, origin), INS.probe_seat(name, q, new_origin))
    return dict(cy, params=q) if same else None


def _set_as_posed(cy: dict, rect, size, origin) -> bool:
    """Palpage déjà réglé pour la plaque posée (avant le 27/12, la seule façon d'en écrire un juste) : tel quel, il est
    au coin, à l'arête ou au contour de la plaque posée en `size`, et il met l'origine au zéro du programme."""
    from .. import instructions as INS
    x0, y0 = rect[:2]
    if _outline_probe(cy, (x0, y0, x0 + size[0], y0 + size[1]), size, origin, origin) is None:
        return False
    p = INS.params_of(cy['name'], cy.get('params'))
    side, gap = INS.EDGE_SIDE.get(p.get('direction'), (0, 0)), abs(p.get('z_edge_offset', 0.0))
    return all(at is None or abs(at + s * gap + p[k]) <= 0.01 for at, s, k in zip(
        INS.probe_seat(cy['name'], p, origin)[-2:], side, ('origin_x_shift', 'origin_y_shift')))


def checked_probes(before, origin, after, new_origin, how: str = 'normal', rect=None, size=None) -> list:
    """Les parcours `after` (ceux de `before` posés autrement, zéro du programme `new_origin`), les palpages qui n'y
    sont plus justes marqués `moved` : ils touchent un autre côté de la plaque tournée par `how`, ou prennent l'origine
    ailleurs qu'au zéro du programme (27/12 : écrits tels quels, le palpeur descendait sur la pièce). `rect` : la plaque
    entière, posée en `size` — un palpage de son coin ou de son arête s'y refait au même coin, sauf s'il est déjà réglé
    pour elle (`_set_as_posed`) : écrit tel quel."""
    import copy
    from .. import instructions as INS
    fn, out = ORIENTATIONS.get(how) or ORIENTATIONS['normal'], []

    def seat(cy, zero, turn=None):
        params = INS.params_of(cy['name'], cy.get('params'))
        return INS.probe_seat(cy['name'], INS.turned_params(cy['name'], params, turn) if turn else params, zero)
    for a, b in zip(before, after):
        moved = [isinstance(x, dict) and x.get('kind') == 'instruction' and INS.describe(x.get('name', '')) is not None
                 and not INS.same_seat(seat(x, origin), seat(y, new_origin, lambda u, v: fn(u, v, 0.0, 0.0)))
                 and not (rect and _set_as_posed(y, rect, size, new_origin))
                 for x, y in zip(a.cycles or (), b.cycles or ())]
        if any(moved):
            b = copy.copy(b)
            b.cycles = [(rect and _outline_probe(x, rect, size, origin, new_origin) or dict(y, moved=True)) if m else y
                        for x, y, m in zip(a.cycles, b.cycles, moved)]
        out.append(b)
    return out


def _turned_cycle(cy: dict, how: str) -> dict:
    """Cycle machine déjà déplacé (copie), ses cotes tournées avec la plaque : un quart de tour échange la largeur
    et la hauteur d'un rectangle (poche, découpe, surfaçage : `width` selon X, `height` selon Y) — avant, seul le
    centre suivait, et la machine aurait usiné le rectangle dans l'autre sens ; une plaque retournée inverse l'angle
    des passes d'un surfaçage (`angle`). Un texte machine tourne avec elle ; retournée, il reste lisible (la police de
    la machine ne se retourne pas)."""
    if cy.get('kind') == 'texte_machine':
        turn = {'r180': 180.0, 'r90h': -90.0, 'r90a': 90.0, 'miroir_r90h': 90.0, 'miroir_r90a': -90.0}.get(how, 0.0)
        angle = float(cy.get('rotation') or 0.0)
        cy['rotation'] = (turn + (-angle if how in MIRRORS else angle)) % 360.0
    if how in QUARTERS and 'width' in cy and 'height' in cy:
        cy['width'], cy['height'] = cy['height'], cy['width']
    if how in MIRRORS and cy.get('angle'):
        cy['angle'] = -cy['angle']
    return cy


def _helix_center(moves):
    """Axe du filet d'un trou (ses mouvements, entre deux traversées) : le centre du cercle qui porte les points dont
    la cote change en avance ; None : pas de filet."""
    import math
    pts = [((a.x, a.y), (b.x, b.y)) for a, b in zip(moves, moves[1:])
           if b.kind not in ('rapid', 'plunge') and abs(b.z - a.z) > 1e-9]
    if len(pts) < 2:
        return None
    pts = [pts[0][0]] + [b for _a, b in pts]
    a = pts[0]
    b = max(pts, key=lambda q: math.dist(a, q))

    def area(q):
        return (b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0])
    c = max(pts, key=lambda q: abs(area(q)))
    d = 2 * area(c)
    if abs(d) < 1e-9:
        return None
    ux, uy, vx, vy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
    u2, v2 = ux * ux + uy * uy, vx * vx + vy * vy
    return a[0] + (vy * u2 - uy * v2) / d, a[1] + (ux * v2 - vx * u2) / d


def _kept_threads(moves, at):
    """Mouvements d'un taraudage dans une plaque retournée : chaque filet va à sa nouvelle place sans être retourné —
    en miroir, un filet à droite serait usiné à gauche. None : filet introuvable."""
    from ..model import Move, keep_pass
    parts, prev = [], None
    for m in moves:                                      # un trou par traversée rapide
        if prev is None or (m.kind == 'rapid' and (abs(m.x - prev.x) > 1e-9 or abs(m.y - prev.y) > 1e-9)):
            parts.append([])
        parts[-1].append(m)
        prev = m
    out = []
    for part in parts:
        c = _helix_center(part)
        if c is None:
            return None
        nx, ny = at(*c)
        dx, dy = nx - c[0], ny - c[1]
        out += [keep_pass(m, Move(m.kind, m.x + dx, m.y + dy, m.z, m.cx + dx, m.cy + dy, fin=m.fin) if m.is_arc
                          else Move(m.kind, m.x + dx, m.y + dy, m.z, fin=m.fin)) for m in part]
    return out


def oriented(toolpaths, how: str, rect, origin=None, box_mm=None, setup=None, zero=None, share=None) -> tuple:
    """Les parcours quand la plaque `rect` (x0, y0, x1, y1) est orientée par `how` : elle garde son coin inférieur
    gauche, le zéro du programme garde sa place relative sur elle (centre, coin…). Rend (parcours, origine, boîte) ;
    les mêmes si l'orientation est normale, inconnue, ou s'il n'y a pas de plaque. `setup` : reconnaît les taraudages, dont le filet
    garde sa main dans une plaque retournée ; `zero` : le zéro pour lequel les palpages sont réglés, d'office
    `origin` ; `share` : la place du zéro sur la plaque, en parts de sa largeur et de sa hauteur, à donner pour un
    panneau sans largeur ou sans hauteur (une rangée de trous, un trait droit) où `origin` ne la dit pas."""
    fn = ORIENTATIONS.get(how)
    if fn is None or how == 'normal' or rect is None:
        return list(toolpaths), origin, box_mm
    import copy
    from ..model import Move, keep_pass
    x0, y0, x1, y1 = [float(v) for v in rect]
    W, H = x1 - x0, y1 - y0
    if (W <= 0 or H <= 0) and share is None:
        return list(toolpaths), origin, box_mm
    W2, H2 = (H, W) if how in QUARTERS else (W, H)
    swap = {'arc_cw': 'arc_ccw', 'arc_ccw': 'arc_cw'} if how in MIRRORS else {}

    def at(x: float, y: float) -> tuple:
        u, v = fn(x - x0, y - y0, W, H)
        return x0 + u, y0 + v
    out = []
    threads = {o.id for o in setup.operations if o.kind == 'taraudage'} if setup is not None else set()
    for tp in toolpaths:
        c = copy.copy(tp)
        moves = []
        kept = _kept_threads(tp.moves, at) if swap and tp.op_id in threads else None
        for m in tp.moves if kept is None else ():
            x, y = at(m.x, m.y)
            if m.is_arc:
                cx, cy = at(m.cx, m.cy)
                moves.append(keep_pass(m, Move(swap.get(m.kind, m.kind), x, y, m.z, cx, cy, fin=m.fin)))
            else:
                moves.append(keep_pass(m, Move(m.kind, x, y, m.z, fin=m.fin)))
        c.moves = moves if kept is None else kept
        cycles = []
        for cy in tp.cycles or []:
            if isinstance(cy, dict) and 'x' in cy and 'y' in cy:
                nx, ny = at(float(cy['x']), float(cy['y']))
                cycles.append(_turned_cycle(dict(cy, x=nx, y=ny), how))
            elif isinstance(cy, dict) and cy.get('kind') == 'instruction':
                cycles.append(_mapped_instruction(cy, at))
            else:
                cycles.append(cy)
        c.cycles = cycles
        c.turned = True                                  # (la pièce ronde de ses réglages n'est plus sous lui)
        out.append(c)
    ox, oy = (float(origin[0]), float(origin[1])) if origin is not None else (0.0, 0.0)
    if share is None:
        new_origin = (x0 + (ox - x0) / W * W2, y0 + (oy - y0) / H * H2)
    else:
        new_origin = (x0 + share[0] * W2, y0 + share[1] * H2)
    box = None if box_mm is None else (x0, y0, box_mm[2], x0 + W2, y0 + H2, box_mm[5])
    plate = ((x0, y0, x1, y1), (W2, H2)) if zero is None else (None, None)         # (un panneau : pas toute la plaque)
    return checked_probes(toolpaths, origin if zero is None else zero, out, new_origin, how, *plate), new_origin, box


def _named(fn, name: str) -> bool:
    """La fonction a-t-elle un paramètre de ce nom (pas seulement **kwargs) ?"""
    import inspect
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def _resolve(key: str, machine=None) -> tuple:
    """(fonction du post-processeur `key`, fiche machine) : celui d'un plugin, ou celui que le plugin qui sait lire la
    fiche machine désigne ; (None, fiche) s'il n'y en a pas."""
    fns = {k: v[1] for k, v in _plugin_posts().items()}
    fn = fns.get(key)
    if fn is None:                                     # fiche machine : son plugin dit quel post et quelle fiche
        for prov in _providers():
            got = prov.resolve(key)
            if got:
                target, found = got[0], got[1]
                machine = found if machine is None else machine
                fn = target if callable(target) else fns.get(target)
                break
    return fn, machine


def doc_operations(key: str, doc) -> int:
    """Le nombre d'opérations propres à la machine que le dessin porte et que le post-processeur `key` écrit lui-même
    dans le programme (attribut `doc_operations(dessin)` de sa fonction — les opérations NeoDrive sur le Datron) : avec
    elles, un programme s'écrit même sans parcours. 0 sans elles, ou si le plugin est en défaut."""
    if doc is None or not key:
        return 0
    try:
        fn, _machine = _resolve(key)
        count = getattr(fn, 'doc_operations', None)
        return max(0, int(count(doc) or 0)) if callable(count) else 0
    except Exception:                                  # noqa: BLE001 — un plugin en défaut : rien de plus
        return 0


def doc_keys(key: str) -> tuple:
    """Les données du dessin (`doc.extra`) dont le programme du post `key` dépend en plus des réglages FAO :
    l'attribut `doc_keys` de sa fonction (les opérations NeoDrive du Datron…) ; () sans elles (14/12)."""
    if not key:
        return ()
    try:
        fn, _machine = _resolve(key)
        return tuple(str(k) for k in (getattr(fn, 'doc_keys', None) or ()))
    except Exception:                                  # noqa: BLE001 — un plugin en défaut : rien de plus
        return ()


def text_faults(key: str, text: str) -> list | None:
    """Les fautes du programme `text` (retouché à la main) selon le post `key` : l'attribut `check_text(texte)` de
    sa fonction (le contrôle du SimPL du Datron…) ; None : ce post ne sait pas relire un texte (14/12)."""
    try:
        fn, _machine = _resolve(key)
    except Exception:                                  # noqa: BLE001
        return None
    check = getattr(fn, 'check_text', None)
    if not callable(check):
        return None
    try:
        return [str(f) for f in (check(text) or [])]
    except Exception as ex:                            # noqa: BLE001 — un contrôle en défaut : dit comme une faute
        return [f'contrôle impossible : {ex}']


def run(key: str, toolpaths, setup, *, title: str = '', machine=None, stem: str = 'programme',
        box_mm=None, out_dir: str = '', origin=None, doc=None, preview: bool = False,
        attach: bool = False) -> PostResult:
    """Programme machine des parcours par le post-processeur `key` (d'un
    plugin, ou tiré d'une fiche machine par le plugin qui sait la lire) ;
    `out_dir` : dossier où les fichiers seront écrits — un post-processeur
    qui le demande (`machine_dir`) reçoit ce dossier tel que la machine le
    voit (F10 › FAO › chemins des programmes), s'il diffère du dossier —
    toujours, en chemin complet, si sa fonction a l'attribut `full_paths`
    (la correspondance, sinon le chemin absolu du dossier), sauf en aperçu
    (`preview` : comme les autres posts) ; `origin` : l'origine du
    dessin (x, y), zéro du programme comme dans TypeEdit (parcours et brut
    décalés) ; `doc` : le dessin, donné au post-processeur qui a un paramètre
    `doc` (et `origin`, s'il l'a aussi) pour qu'il écrive les opérations
    propres à la machine que le dessin porte (voir `doc_operations`) ;
    `preview` : un aperçu (fenêtre Programme), dit au post qui a ce paramètre
    — il peut y écrire plus vite (calculs longs laissés à l'écriture) ; `attach` : l'écriture du programme, dite au
    post qui a ce paramètre — il y joint ses fichiers binaires (`PostResult.attachments`)."""
    fn, machine = _resolve(key, machine)
    if fn is None:
        raise PostError(f'post-processeur « {key} » absent (il est apporté par un plugin)')
    skipped = []
    if not getattr(fn, 'wire_edm', False):              # électroérosion à fil (round 1178) : seulement un post qui
        from ..wire_edm import split_wire               # la connaît (`cam.post.robocut`) ; les autres l'écriraient
        toolpaths, wire = split_wire(toolpaths)         # comme un fraisage à Z 0
        skipped = [f'« {tp.name or "électroérosion"} » : électroérosion à fil, pas écrite par ce post-processeur'
                   for tp in wire]
    if origin is not None:                             # origine du dessin : zéro du programme
        toolpaths = shifted(toolpaths, origin)
        try:
            dx, dy = float(origin[0]), float(origin[1])
        except (TypeError, ValueError, IndexError):
            dx = dy = 0.0
        if box_mm is not None:
            box_mm = (box_mm[0] - dx, box_mm[1] - dy, box_mm[2], box_mm[3] - dx, box_mm[4] - dy, box_mm[5])
    tol = float(getattr(setup, 'arc_fit', 0.0) or 0.0)
    if tol > 0 and getattr(fn, 'arcs', False) and not rotary(machine):   # axe rotatif : segments
        from ..arcfit import fit_toolpaths
        toolpaths = fit_toolpaths(toolpaths, tol)
    from ..model import unfilled                        # outil créé par l'assistant, vitesses vides : jamais écrit
    refused = double_wrap(toolpaths, setup, machine) + [f'export refusé : {t}' for t in unfilled(setup, toolpaths)]
    if refused:                                        # rien n'est écrit
        return PostResult('', refused, '.nc')
    extra = {}
    if out_dir and _accepts(fn, 'machine_dir'):
        from .. import ncpaths
        if getattr(fn, 'full_paths', False) and not preview:   # chemins complets à l'écriture (laser TAU) : la
            extra['machine_dir'] = ncpaths.to_machine(os.path.abspath(str(out_dir)))   # correspondance, sinon
        else:                                          # le dossier absolu ; aperçu : jamais un chemin du profil
            seen = ncpaths.to_machine(str(out_dir))
            if seen and seen.lower() != str(pathlib.Path(out_dir)).replace('/', '\\').lower():
                extra['machine_dir'] = seen              # sinon : noms seuls, à côté du travail
    if doc is not None and _named(fn, 'doc'):           # le dessin : ses opérations propres à la machine
        extra['doc'] = doc
        if _named(fn, 'origin'):                       # leur zéro : l'origine du dessin (les parcours sont décalés)
            extra['origin'] = origin
    if preview and _named(fn, 'preview'):
        extra['preview'] = True
    if attach and not preview and _named(fn, 'attach'):
        extra['attach'] = True
    from ..wrap import is_round, surface_of             # parcours enroulés ou projetés : la hauteur de la pièce
    turned = {tp.op_id for tp in toolpaths if getattr(tp, 'turned', False)}
    written = {tp.op_id for tp in toolpaths}
    surfaces = {o.id: surface_of(o, origin) for o in setup.operations
                if o.id not in turned and (is_round(o) or o.id in written)}
    surfaces = {k: z_at for k, z_at in surfaces.items() if z_at is not None}
    if surfaces and _named(fn, 'surfaces'):
        extra['surfaces'] = surfaces
    from ..model import cut_setup                      # une passe de finition demandée mais absente du parcours : pas
    res = fn(toolpaths, cut_setup(setup, toolpaths), title=title, machine=machine, stem=stem, box_mm=box_mm, **extra)
    if not res.files and res.text:                     # texte vide : export refusé ou rien à écrire
        res.files = [(stem + res.extension, res.text)]
    rounds = {o.id for o in setup.operations if is_round(o)}               # (profondeur : pas sur une pièce modelée,
    surfaces = {k: z_at for k, z_at in surfaces.items() if k in rounds}    # dont la carte est arrondie vers le bas)
    res.warnings = moved_probes(toolpaths) + unwritten(fn, toolpaths) + \
        check(toolpaths, setup, surfaces) + skipped + res.warnings
    if getattr(fn, 'wire_edm', False):                  # électroérosion : les bloquants en tête (les listes montrées
        res.warnings = sorted(res.warnings, key=lambda w: not str(w).startswith('BLOQUANT'))   # sont tronquées)
    return res
