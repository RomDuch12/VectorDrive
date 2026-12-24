"""Modèles d'usinage : un jeu d'outils et d'opérations enregistré sous un
nom, appliqué d'un clic à un autre dessin — une gamme de gravure, une
recette laser, le réglage habituel d'une pièce.

Modèles de l'utilisateur : fichiers JSON du dossier `modeles_fao` des
données (`VECTORDRIVE_CAM_TEMPLATES` pour les essais). Ceux des plugins :
`api.add_templates('fao', {nom: modèle})`.

Un modèle :

    {"name": "…", "description": "…", "tools": [CamTool…],
     "operations": [Operation…], "post": "", "machine": ""}

Ses opérations désignent ses outils par leur `id` ; à l'application, un
outil du modèle est retrouvé dans le réglage du document (même numéro et
même nature, à 0,01 mm près sur le diamètre ; sinon même nom, même nature
et même taille : diamètre, ou angle et pointe d'un cône), ou ajouté. Un
modèle repris d'un process de TauDrive (`from_taudrive`, version 1.86.0),
ou dont le laser en est repris (`model.from_taudrive`) : un laser n'est
retrouvé qu'aux mêmes puissance, fréquence, impulsion et vitesse, et un
laser ajouté garde son numéro T (l'entrée du magasin de la machine), même
porté par un autre laser du réglage.
Version 2 : les reprises de gamme sont liées au parcours précédent ; celles
des modèles d'avant le sont à leur application.
Les opérations reçoivent de nouveaux identifiants ; leurs couleurs
(`sources`) sont celles du modèle, ou celles choisies à l'application.
"""
from __future__ import annotations

import copy
import json
import os
import pathlib
import re

from . import model

KIND = 'fao'
#: version des modèles écrits : 2, reprises de gamme liées au parcours précédent (choix de l'utilisateur gardé)
VERSION = 2
#: origine des modèles (version 1.86.0) et des outils repris d'un process de TauDrive (`cam.tauprocess`)
TAUDRIVE = model.TAUDRIVE


def from_taudrive(tpl: dict) -> bool:
    """Modèle repris d'un process de TauDrive (écrit 'taudrive' par la version 1.70.0) : la version 1.86.0 en
    enregistrait un par process importé ; ils restent lisibles (01/12 : l'import ne fait plus que des outils)."""
    return str(tpl.get('origine') or '').lower() == TAUDRIVE.lower()


def keeps_number(tpl: dict, tool: model.CamTool) -> bool:
    """L'outil `tool` du modèle garde-t-il son numéro T, même pris ? Un laser d'un modèle de TauDrive, ou repris d'un
    process de TauDrive (`model.keeps_number`) : son T est l'entrée du magasin de la machine, et ses réglages sont
    sur l'outil."""
    return model.keeps_number(tool) or (from_taudrive(tpl) and tool.kind == 'laser' and tool.number > 0)


def _version(tpl: dict) -> int:
    try:
        return int(tpl.get('version', 1) or 1)
    except (TypeError, ValueError):
        return 1


def from_setup(setup: model.CamSetup, name: str, description: str = '') -> dict:
    """Modèle tiré d'un réglage (outils utilisés par les opérations seulement)."""
    used = {o.tool_id for o in setup.operations} | {o.ref_tool_id for o in setup.operations}
    tools = [t.to_dict() for t in setup.tools if t.id in used] or [t.to_dict() for t in setup.tools]
    for td in tools:
        td.pop('history', None)                  # historique des vitesses : propre au poste
    ops = []
    from ..core import surface2d
    from .external import is_external
    for o in setup.operations:
        if is_external(o):                       # opération d'un plugin : propre à ce dessin
            continue
        d = surface2d.strip(o.to_dict())         # surface posée d'un dessin : sans objet ailleurs
        d['items'] = []                          # objets d'un dessin : sans objet ailleurs
        d.pop('body3d_ref', None)                # volume d'un dessin : idem
        ops.append(d)
    return {'format': 'vectordrive-modele-fao', 'version': VERSION, 'name': name, 'description': description,
            'tools': tools, 'operations': ops, 'post': setup.post, 'machine': setup.machine}


# --- fichiers ------------------------------------------------------------------------------------
def user_dir() -> pathlib.Path:
    env = os.environ.get('VECTORDRIVE_CAM_TEMPLATES')
    if env:
        return pathlib.Path(env)
    from ..portable import data_dir
    return data_dir() / 'modeles_fao'


def _file(name: str) -> pathlib.Path:
    stem = re.sub(r'[^\w.-]+', '_', name, flags=re.UNICODE).strip('_') or 'modele'
    return user_dir() / f'{stem}.json'


def _clash(new: str, old: str | None = None) -> bool:
    """Le fichier du nom `new` existe-t-il déjà, sans être celui de `old` ? Le fichier est tiré du nom (caractères
    remplacés par _, casse ignorée par Windows) : « Plaque / laiton » et « Plaque_laiton » ont le même (07/12)."""
    f = _file(new)
    if not f.exists():
        return False
    return old is None or os.path.normcase(str(f)) != os.path.normcase(str(_file(old)))


def save_user(tpl: dict) -> pathlib.Path:
    f = _file(tpl['name'])
    f.parent.mkdir(parents=True, exist_ok=True)
    t = f.with_name(f.name + '.tmp')                 # écrit à côté, puis mis à sa place : jamais à moitié (07/12)
    try:
        t.write_text(json.dumps(tpl, ensure_ascii=False, indent=1), encoding='utf-8')
        t.replace(f)
    except OSError:
        _drop(t)
        raise
    return f


def _drop(t: pathlib.Path) -> None:
    """Le fichier provisoire d'une écriture qui a échoué, effacé s'il se peut."""
    try:
        t.unlink(missing_ok=True)
    except OSError:
        pass


def _moved(old: str, tpl: dict) -> None:
    """Le modèle `old` réécrit sous le nom de `tpl` : le nouveau fichier d'abord, l'ancien effacé ensuite, s'il en est
    un autre — une écriture qui échoue ne perd jamais le modèle (07/12)."""
    f, before = save_user(tpl), _file(old)
    if os.path.normcase(str(before)) != os.path.normcase(str(f)) and before.is_file():
        before.unlink()


def delete_user(name: str) -> bool:
    f = _file(name)
    if f.is_file():
        f.unlink()
        return True
    return False


def user_templates() -> dict[str, dict]:
    out = {}
    d = user_dir()
    if d.is_dir():
        for f in sorted(d.glob('*.json')):
            try:
                t = json.loads(f.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(t, dict) and t.get('name') and isinstance(t.get('operations'), list):
                out[str(t['name'])] = t
    return out


def plugin_templates() -> dict[str, dict]:
    from ..plugins import REGISTRY
    out = {}
    for name, t in (REGISTRY.templates.get(KIND) or {}).items():
        if isinstance(t, dict):
            t = dict(t)
            t.setdefault('name', name)
            out[name] = t
    return out


def all_templates() -> dict[str, tuple[str, dict]]:
    """{nom: (origine, modèle)} : ceux des plugins, puis ceux de
    l'utilisateur (qui l'emportent à nom égal)."""
    out = {n: ('plugin', t) for n, t in plugin_templates().items()}
    out.update({n: ('utilisateur', t) for n, t in user_templates().items()})
    return out


# --- dossiers des modèles de l'utilisateur ---------------------------------------------------------
def label_of(tpl: dict) -> str:
    """Nom du modèle sans son dossier."""
    name, folder = str(tpl.get('name') or ''), str(tpl.get('dossier') or '')
    return name[len(folder) + 3:] if folder and name.startswith(folder + ' / ') else name


def folder_parts(folder: str) -> list[str]:
    return [p.strip() for p in str(folder or '').replace(' / ', '/').split('/') if p.strip()]


def _empty_file() -> pathlib.Path:
    return user_dir() / '.dossiers'


def empty_folders() -> list[str]:
    """Dossiers créés par l'utilisateur, gardés même vides."""
    try:
        v = json.loads(_empty_file().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return ['/'.join(folder_parts(f)) for f in v if isinstance(f, str) and folder_parts(f)] \
        if isinstance(v, list) else []


def _save_empty(folders) -> None:
    f = _empty_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    from ..io.registry import write_whole_text
    write_whole_text(f, json.dumps(sorted(set(folders), key=str.lower), ensure_ascii=False))


def add_folder(folder: str) -> str:
    """Nouveau dossier (vide) ; rend son chemin normalisé."""
    folder = '/'.join(folder_parts(folder))
    if folder and folder not in empty_folders():
        _save_empty(empty_folders() + [folder])
    return folder


def user_folders() -> list[str]:
    """Dossiers (et dossiers parents) des modèles de l'utilisateur, et
    ceux qu'il a créés (même vides)."""
    out = set()
    for f in [t.get('dossier') for t in user_templates().values()] + empty_folders():
        parts = folder_parts(f)
        for i in range(1, len(parts) + 1):
            out.add('/'.join(parts[:i]))
    return sorted(out, key=str.lower)


def rename_template(name: str, label: str) -> str | None:
    """Renomme un modèle (dans son dossier) ; rend son nouveau nom, None
    s'il n'existe pas ou si le nom est déjà pris."""
    tpl = user_templates().get(name)
    label = str(label or '').replace(' / ', ' - ').strip()
    if tpl is None or not label:
        return None
    folder = '/'.join(folder_parts(tpl.get('dossier')))
    new = f'{folder} / {label}' if folder else label
    if new == name:
        return name
    if new in user_templates() or _clash(new, name):     # jamais le fichier d'un autre modèle (07/12)
        return None
    _moved(name, dict(tpl, name=new))
    _order_renamed({ORDER_MODEL + name: ORDER_MODEL + new})     # sa place dans l'ordre du panneau, gardée
    return new


def set_folder(name: str, folder: str, extra: dict | None = None) -> str | None:
    """Range le modèle `name` dans `folder` (vide : hors dossier), avec les clés
    `extra` ; rend son nouveau nom, ou None s'il n'existe pas ou qu'un autre
    modèle porte déjà ce nom dans `folder` (il n'est jamais écrasé : les
    dossiers des process et des modèles sont montrés à part)."""
    tpl = user_templates().get(name)
    if tpl is None:
        return None
    label = label_of(tpl)
    folder = '/'.join(folder_parts(folder))
    new = f'{folder} / {label}' if folder else label
    if new == name and not extra:
        return name
    if new != name and (new in user_templates() or _clash(new, name)):
        return None
    _moved(name, dict(tpl, name=new, dossier=folder, **(extra or {})))
    if new != name:
        _order_renamed({ORDER_MODEL + name: ORDER_MODEL + new})
    return new


def _in(folder: str, root: str) -> bool:
    f, r = '/'.join(folder_parts(folder)), '/'.join(folder_parts(root))
    return f == r or f.startswith(r + '/')


#: le dossier d'import d'un modèle repris de TypeEdit (« TypeEdit 13 — Meca3 »), suivi quand l'utilisateur le renomme
#: ou le déplace ; le nom d'origine de ce dossier (celui du fichier importé), pour refaire l'import au même endroit
ROOT_KEY, SOURCE_KEY = 'racine_import', 'source_import'


def imported(t: dict) -> bool:
    """Modèle repris de TypeEdit : paramètres de parcours (TPP) ou fichier .ttpl."""
    return t.get('origine') == 'typeedit' or isinstance(t.get('typeedit'), dict)


def _root_path(t: dict) -> str:
    """Le chemin du dossier d'import d'un modèle repris de TypeEdit ('' : aucun). Importé avant le 15/11 (sans
    `ROOT_KEY`) : son premier dossier, si son nom commence par « TypeEdit »."""
    if not imported(t):
        return ''
    if ROOT_KEY in t:
        return '/'.join(folder_parts(t.get(ROOT_KEY)))
    parts = folder_parts(t.get('dossier'))
    return parts[0] if parts and parts[0].startswith('TypeEdit') else ''


def import_root(t: dict) -> str | None:
    """Le dossier d'import (premier dossier) d'un modèle repris de TypeEdit et resté dedans, même renommé ; None :
    modèle non importé, ou rangé ailleurs par l'utilisateur (son dossier d'import aussi, mis dans un autre dossier)."""
    root = _root_path(t)
    parts = folder_parts(t.get('dossier'))
    return root if root and '/' not in root and parts and parts[0] == root else None


def root_of_source(source: str) -> str:
    """Le dossier d'import actuel du fichier `source` (« TypeEdit 13 — Meca3 », peut-être renommé depuis) : un
    nouvel import s'y refait."""
    for t in user_templates().values():
        if t.get(SOURCE_KEY) == source:
            root = import_root(t)
            if root:
                return root
    return source


def rename_folder(old: str, new: str, which=None, order_prefix: str = 'g:') -> int:
    """Renomme (ou déplace, ou fusionne dans un existant) un dossier et ses
    sous-dossiers ; rend le nombre de modèles déplacés. Un dossier d'import de
    TypeEdit renommé le reste (`ROOT_KEY`). `which(modèle)` : ces modèles
    seulement (les process de la palette ont leurs dossiers à part) ; `order_prefix` : les clés de ses dossiers
    dans l'ordre du panneau « Modèles FAO » (`order`), qui gardent leur place."""
    old_p, new_p = '/'.join(folder_parts(old)), '/'.join(folder_parts(new))
    n = 0
    for name, t in list(user_templates().items()):
        f = '/'.join(folder_parts(t.get('dossier')))
        if _in(f, old_p) and (which is None or which(t)):
            extra = {}
            root = _root_path(t)
            if root and _in(root, old_p):
                if ROOT_KEY not in t and SOURCE_KEY not in t and t.get('origine') == 'typeedit':
                    extra[SOURCE_KEY] = root             # importé avant : le dossier porte le nom de son fichier
                extra[ROOT_KEY] = (new_p + root[len(old_p):]).strip('/')
            n += set_folder(name, (new_p + f[len(old_p):]).strip('/'), extra) is not None
    empty = empty_folders()
    if any(_in(f, old_p) for f in empty):
        _save_empty([(new_p + f[len(old_p):]).strip('/') if _in(f, old_p) else f for f in empty])
    order_folder_renamed(old_p, new_p, order_prefix)
    return n


def folder_clashes(old: str, new: str, which=None) -> list[str]:
    """Les modèles du dossier `old` (de `which`) que `rename_folder(old, new)` ne déplacerait pas : leur nom, ou
    leur fichier, déjà pris là-bas. Vide : tout le dossier passe (le panneau « Modèles FAO » refuse sinon le tout,
    07/12)."""
    old_p, new_p = '/'.join(folder_parts(old)), '/'.join(folder_parts(new))
    users = user_templates()
    out = []
    for name, t in users.items():
        f = '/'.join(folder_parts(t.get('dossier')))
        if not _in(f, old_p) or (which is not None and not which(t)):
            continue
        folder, label = (new_p + f[len(old_p):]).strip('/'), label_of(t)
        dest = f'{folder} / {label}' if folder else label
        if dest != name and (dest in users or _clash(dest, name)):
            out.append(name)
    return out


def delete_folder(folder: str, which=None) -> int:
    """Supprime les modèles du dossier (sous-dossiers compris) ; rend leur nombre.
    `which(modèle)` : ces modèles seulement."""
    n = 0
    for name, t in list(user_templates().items()):
        if _in(t.get('dossier'), folder) and (which is None or which(t)):
            n += delete_user(name)
    empty = empty_folders()
    if any(_in(f, folder) for f in empty):
        _save_empty([f for f in empty if not _in(f, folder)])
    return n


def delete_imported(root: str) -> int:
    """Supprime les modèles importés de TypeEdit rangés sous `root` (avant
    un nouvel import du même fichier : l'arborescence est refaite) ; ceux
    que l'utilisateur a déplacés ailleurs restent."""
    n = 0
    for name, t in list(user_templates().items()):
        if t.get('origine') == 'typeedit' and _in(t.get('dossier'), root):
            n += delete_user(name)
    return n


# --- modifier, dupliquer (demande du 14/12 : « Parcours_modele : click droit modifier, dupliquer ») ----------------
def free_name(folder: str, label: str) -> str:
    """Un nom libre pour `label` dans `folder` : ni celui d'un modèle (des vôtres ou d'un plugin), ni celui d'un
    fichier pris (`_clash`) ; sinon suivi d'un numéro (« … (2) »)."""
    folder = '/'.join(folder_parts(folder))
    label = str(label or '').replace(' / ', ' - ').strip() or 'modele'
    every = all_templates()

    def make(lab: str) -> str:
        return f'{folder} / {lab}' if folder else lab
    name, n = make(label), 2
    while name in every or _clash(name):
        name = make(f'{label} ({n})')
        n += 1
    return name


def copy_of(name: str, label: str) -> dict | None:
    """Copie (non enregistrée) du modèle `name` sous le libellé `label` : le vôtre, dans son dossier ; celui d'un
    plugin, à vous, hors dossier. Copie d'un modèle repris de TypeEdit : toujours dans son dossier, mais à vous (un
    nouvel import n'efface que ce qu'il a lui-même importé, `delete_imported`). None : modèle inconnu."""
    found = all_templates().get(name)
    if found is None:
        return None
    origin, tpl = found
    folder = '/'.join(folder_parts(tpl.get('dossier'))) if origin == 'utilisateur' else ''
    new = copy.deepcopy(tpl)
    new['name'], new['dossier'] = free_name(folder, label), folder
    if new.get('origine') == 'typeedit':
        new['origine'] = 'typeedit-copie'
        if not isinstance(new.get('typeedit'), dict):    # toujours reconnu comme repris de TypeEdit (`imported`)
            new['typeedit'] = {}
    return new


def duplicate(name: str, label: str) -> str | None:
    """Copie enregistrée du modèle `name` (`copy_of`), juste après lui dans l'ordre du panneau « Modèles FAO » s'il
    y a une place ; rend son nom (None : modèle inconnu). OSError : rien d'écrit."""
    new = copy_of(name, label)
    if new is None:
        return None
    save_user(new)
    keys = order()
    if ORDER_MODEL + name in keys:
        keys.insert(keys.index(ORDER_MODEL + name) + 1, ORDER_MODEL + new['name'])
        set_order(keys)
    return str(new['name'])


def reimport_erases(tpl: dict) -> bool:
    """Le modèle `tpl` est-il refait (et ses changements perdus) par un nouvel import de TypeEdit ? Importé tel quel
    et resté dans son dossier d'import (`delete_imported`) ; jamais une copie (`copy_of`)."""
    return tpl.get('origine') == 'typeedit' and import_root(tpl) is not None


def _used(ops) -> set:
    return {d.get(k) for d in ops if isinstance(d, dict) for k in ('tool_id', 'ref_tool_id')} - {'', None}


def _pruned(before: set, out: dict) -> dict:
    """`out` sans les outils qu'employait une opération (`before`) et que plus aucune n'emploie ; un outil que rien
    n'employait déjà reste (import TypeEdit hors gamme, modèle « aucun employé : tous »)."""
    gone = before - _used(out.get('operations') or [])
    out['tools'] = [t for t in out.get('tools') or [] if not (isinstance(t, dict) and t.get('id') in gone)]
    return out


def with_operation(tpl: dict, index: int, op: model.Operation, tools) -> dict:
    """Le modèle `tpl` (copie) dont l'opération `index` devient `op` (« Modifier… », 14/12) — ses objets d'origine
    gardés (un modèle n'en a pas), ses clés inconnues de cette version gardées, son outil et son outil d'ébauche
    pris dans `tools` (les `CamTool` proposés au formulaire) — ; un outil que la modification laisse sans emploi est
    retiré (`_pruned`) ; le reste (nom, dossier, description, ordre, machine…) inchangé."""
    from ..core import surface2d
    out = copy.deepcopy(tpl)
    ops = out.get('operations') or []
    before = _used(ops)
    have = [t for t in out.get('tools') or [] if isinstance(t, dict)]
    d = {**ops[index], **surface2d.strip(op.to_dict())}     # (clés d'une version plus récente, d'un plugin : gardées)
    d['items'] = list(ops[index].get('items') or [])
    d.pop('body3d_ref', None)                        # volume d'un dessin : sans objet ailleurs
    ops[index] = d
    by_id = {t.id: t for t in tools}
    for tid in (op.tool_id, op.ref_tool_id):
        t = by_id.get(tid) if tid else None
        if t is None:
            continue
        td = t.to_dict()
        td.pop('history', None)                      # historique des vitesses : propre au poste
        at = next((i for i, x in enumerate(have) if x.get('id') == tid), None)
        if at is None:
            td['folder'] = ''
            have.append(td)
        else:
            have[at] = {**have[at], **td}
    out['operations'], out['tools'] = ops, have
    return _pruned(before, out)


def without_operation(tpl: dict, index: int) -> dict:
    """Le modèle `tpl` (copie) sans son opération `index` ; l'outil qu'elle seule employait retiré."""
    out = copy.deepcopy(tpl)
    ops = out.get('operations') or []
    before = _used(ops)
    del ops[index]
    out['operations'] = ops
    return _pruned(before, out)


# --- ordre manuel (panneau « Modèles FAO », demande du 07/12) ---------------------------------------
#: clés de l'ordre : un modèle (son nom), un dossier (son chemin)
ORDER_MODEL, ORDER_FOLDER = 'm:', 'g:'


def _order_file() -> pathlib.Path:
    return user_dir() / '.ordre'


def order() -> list[str]:
    """L'ordre choisi dans le panneau « Modèles FAO » : les clés des modèles et des dossiers, dans l'ordre (ceux qui
    n'y sont pas — un modèle d'avant, d'un autre poste — viennent après, par nom)."""
    try:
        v = json.loads(_order_file().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [k for k in v if isinstance(k, str)] if isinstance(v, list) else []


def set_order(keys) -> bool:
    """Retient l'ordre `keys` (une clé en double : sa première place). L'ordre n'est qu'un affichage : une écriture
    qui échoue est laissée de côté (rend False), le reste continue (la palette, l'import de TypeEdit l'appellent)."""
    out = list(dict.fromkeys(k for k in keys if isinstance(k, str) and k))
    f = _order_file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_name(f.name + '.tmp')
        t.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding='utf-8')
        t.replace(f)
    except OSError:
        _drop(f.with_name(f.name + '.tmp'))
        return False
    return True


def _order_renamed(pairs: dict) -> None:
    """Un modèle ou un dossier renommé, ou déplacé, garde sa place (`pairs` : {ancienne clé: nouvelle} ; jamais
    d'erreur : `set_order`)."""
    keys = order()
    if pairs and any(k in pairs for k in keys):
        set_order([pairs.get(k, k) for k in keys])


def order_folder_renamed(old: str, new: str, prefix: str = ORDER_FOLDER) -> None:
    """Le dossier `old` (et ses sous-dossiers) devenu `new` : leurs clés `prefix` (« g: » modèles, « q: » process)
    gardent leur place dans l'ordre."""
    old_p, new_p = '/'.join(folder_parts(old)), '/'.join(folder_parts(new))
    if not old_p or old_p == new_p:
        return
    _order_renamed({k: prefix + (new_p + k[len(prefix) + len(old_p):]).strip('/') for k in order()
                    if k.startswith(prefix) and _in(k[len(prefix):], old_p)})


# --- application -------------------------------------------------------------------------------------
def _match(setup: model.CamSetup, t: model.CamTool, settings: bool = False) -> model.CamTool | None:
    """L'outil du réglage qui vaut l'outil `t` d'un modèle, ou None ; `settings` (modèle de TauDrive,
    `from_taudrive`) ou laser : seulement aux mêmes réglages (`_same_laser` ; tout laser depuis le 15/12 — un
    homonyme réglé autrement graverait à sa puissance, pas à celle que montre le formulaire). Une fraise homonyme :
    aussi aux mêmes réglages de coupe (`same_settings`), sauf si c'est le même outil (même identifiant : les
    dernières valeurs d'un formulaire de ce dessin) — 17/12."""
    strict = t.kind == 'laser' and not settings and not model.from_taudrive(t)
    settings = settings or t.kind == 'laser'      # (les lasers de TauDrive portent presque tous le même T)
    for s in setup.tools:
        if s.number == t.number and s.kind == t.kind and abs(s.diameter - t.diameter) <= 0.01 \
                and (s.kind != 'conique' or abs(s.angle - t.angle) <= 0.01) \
                and (not settings or _same_laser(s, t, strict)) and _same_namesake(s, t):
            return s
    for s in setup.tools:                       # même nom : aussi la même sorte et la même taille (deux fiches TypeEdit
        if t.name and s.name == t.name and s.kind == t.kind and _same_size(s, t):     # peuvent porter le même nom)
            if (not settings or _same_laser(s, t, strict)) and _same_namesake(s, t):
                return s
    return None


#: réglages de coupe d'une fraise (tout outil autre qu'un laser) que le programme écrit ou que le calcul suit : deux
#: homonymes ne se valent qu'aux mêmes (17/12 : « pour les fraises outil à part et affiche la valeur d'usinage, idem
#: laser »)
CUT_SETTINGS = ('spindle', 'feed', 'plunge', 'ramp_feed', 'finish_feed', 'step_down', 'stepover', 'tip', 'angle')


def setting_changes(a: model.CamTool, b: model.CamTool) -> list:
    """Les réglages de coupe (`CUT_SETTINGS`) de la fraise `a` que la fraise `b` règle autrement ; deux lasers, ou un
    laser : [] (leurs réglages : `_same_laser`)."""
    if a.kind == 'laser' or b.kind == 'laser':
        return []
    keys = [k for k in CUT_SETTINGS if k not in ('tip', 'angle') or a.kind not in FLAT_KINDS]
    return [k for k in keys
            if abs(round(cut_value(a, k), FEED_DECIMALS) - round(cut_value(b, k), FEED_DECIMALS)) > 1e-6]


#: natures d'outil sans pointe ni angle au sommet : ces deux cotes n'y font rien
FLAT_KINDS = ('fraise', 'boule')


def cut_value(t: model.CamTool, k: str) -> float:
    """Le réglage `k` avec lequel la fraise `t` usine : avance en rampe à 0, celle de plongée ; avance de finition
    à 0, celle de coupe."""
    v = model.as_number(getattr(t, k))
    if v <= 0 and k in ('ramp_feed', 'finish_feed'):
        v = model.as_number(t.plunge if k == 'ramp_feed' else t.feed)
    return v


def same_settings(a: model.CamTool, b: model.CamTool) -> bool:
    """Deux fraises aux mêmes réglages de coupe : l'une vaut l'autre ; un laser : vrai (`_same_laser`)."""
    return not setting_changes(a, b)


def _same_namesake(s: model.CamTool, t: model.CamTool) -> bool:
    """L'outil `s` du dessin vaut-il l'outil `t` d'un modèle, à son nom ? Un homonyme réglé autrement : non — il
    usinerait à ses vitesses, pas à celles que montre le formulaire (17/12) ; le même outil (même identifiant) : oui."""
    return s.name != t.name or s.id == t.id or same_settings(s, t)


def _same_laser(a: model.CamTool, b: model.CamTool, strict: bool = False) -> bool:
    """Deux lasers ne se valent qu'aux mêmes réglages : puissance, couple F-T et vitesse sont sur l'outil, et les
    process de TauDrive ont presque tous le même numéro T (01/12) ; les autres outils : vrai. L'impulsion n'est
    comparée que si les deux en ont une : l'outil d'un modèle de la 1.86.0 n'en a pas, et vaut le laser réimporté
    du même process. `strict` : l'impulsion toujours, et l'entrée du magasin (le numéro) si `b` en a une."""
    if a.kind != 'laser' or b.kind != 'laser':
        return True
    if strict and (model.as_number(a.pulse) != model.as_number(b.pulse) or b.number > 0 and a.number != b.number
                   or model.to_set(a) != model.to_set(b)):
        return False
    keys = ['power', 'frequency']
    if model.as_number(a.pulse) > 0 and model.as_number(b.pulse) > 0:
        keys.append('pulse')
    feed = round(model.as_number(a.feed), FEED_DECIMALS) == round(model.as_number(b.feed), FEED_DECIMALS)
    return feed and all(abs(model.as_number(getattr(a, k)) - model.as_number(getattr(b, k))) <= 1e-6 for k in keys)


#: décimales de l'avance comparée de deux lasers : l'import la range à 3 décimales (celles de la fiche de l'outil),
#: le laser d'un modèle de la 1.86.0 la garde brute (1666.66667 vaut 1666.667)
FEED_DECIMALS = 3


def _same_size(a: model.CamTool, b: model.CamTool) -> bool:
    """Même taille : le diamètre ; pour un cône, l'angle et la pointe (son corps peut manquer à une fiche)."""
    if a.kind == 'conique':
        return abs(a.angle - b.angle) <= 0.01 and abs((a.tip or 0.0) - (b.tip or 0.0)) <= 0.01
    return abs(a.diameter - b.diameter) <= 0.01


def from_operation(setup: model.CamSetup, op: model.Operation, name: str, description: str = '') -> dict:
    """Modèle d'une seule opération (le formulaire rempli) et de ses outils,
    à réappliquer sur d'autres formes."""
    one = model.CamSetup.from_dict(setup.to_dict())
    keep = {op.tool_id, op.ref_tool_id} - {''}
    one.tools = [t for t in one.tools if t.id in keep]
    one.operations = [o for o in one.operations if o.id == op.id]
    tpl = from_setup(one, name, description)
    tpl['post'] = tpl['machine'] = ''
    return tpl


def single(op: model.Operation, tool: model.CamTool | None, name: str, preset: str = '',
           description: str = '') -> dict:
    """Modèle d'un formulaire de parcours (une opération et son outil), à
    retrouver sous ce parcours (`preset` : bouton de la palette)."""
    from ..core import surface2d
    d = surface2d.strip(op.to_dict())
    d['items'], d['sources'] = [], []
    d.pop('body3d_ref', None)                    # volume d'un dessin : sans objet ailleurs
    tools = []
    if tool is not None:
        td = tool.to_dict()
        td['folder'] = ''
        td.pop('history', None)                  # historique des vitesses : propre au poste
        tools = [td]
        d['tool_id'] = td['id']
    return {'format': 'vectordrive-modele-fao', 'version': VERSION, 'name': name, 'description': description,
            'tools': tools, 'operations': [d], 'post': '', 'machine': '', 'preset': preset}


def apply(setup: model.CamSetup, tpl: dict, *, sources: list | None = None,
          replace: bool = False, items: list | None = None) -> tuple[model.CamSetup, list[str]]:
    """Le réglage avec le modèle appliqué (copie) et un compte rendu ;
    `items` : objets du dessin à usiner (les formes choisies) au lieu des
    couleurs."""
    s = copy.deepcopy(setup)
    report = []
    if replace:
        s.operations = []
    ids = {}
    taken = {t.number for t in s.tools}
    for d in tpl.get('tools') or []:
        t = model.CamTool.from_dict(d)
        found = _match(s, t, from_taudrive(tpl))
        if found is not None:
            ids[t.id] = found.id
            continue
        new = copy.deepcopy(t)
        new.id = model.new_id()
        if new.number in taken and not keeps_number(tpl, new):     # laser de TauDrive : son T, même pris
            new.number = max(taken | {0}) + 1
        taken.add(new.number)
        s.tools.append(new)
        ids[t.id] = new.id
        report.append('outil ajouté : ' + ('' if new.kind == 'laser' else f'T{new.number} ') + new.name)
    n = 0
    groups: dict = {}                            # ensembles faits à la main du modèle : neufs à chaque application
    old = _version(tpl) < VERSION                # avant la version 2 : reprises de gamme non liées d'office
    for d in tpl.get('operations') or []:
        o = model.Operation.from_dict(d)
        o.id = model.new_id()
        o.tool_id = ids.get(o.tool_id, o.tool_id)
        o.ref_tool_id = ids.get(o.ref_tool_id, o.ref_tool_id) if o.ref_tool_id else ''
        o.items = list(items) if items else []
        if o.link_group:                         # (14/12) : jamais réunis à ceux d'une autre application
            o.link_group = groups.setdefault(o.link_group, model.new_id())
        o.body3d_ref = {}                        # volume d'un autre dessin : le numéro seul
        if o.kind == 'prismatique':              # une opération neuve : la règle du moment (1113 : le relief hors
            o.prism_rule = max(int(o.prism_rule or 0), model.Operation.prism_rule)    # des formes)
        if o.kind == 'trochoidal':               # opération neuve : l'avance automatique d'aujourd'hui
            o.troch_rule = model.Operation.troch_rule
        if old and o.kind == 'reste' and getattr(o, 'gamme_rule', 0) >= 885:   # reprise de gamme d'un modèle d'avant
            o.link_previous = True               # la version 2 : seulement ce que les lignes d'avant ont laissé
        if sources is not None:
            o.sources = list(sources)
        s.operations.append(o)
        n += 1
    if tpl.get('post') and (replace or not setup.operations):
        s.post = tpl['post']
    if tpl.get('machine') and (replace or not setup.machine):
        s.machine = tpl['machine']
    report.insert(0, f'{n} opération(s) ajoutée(s)')
    return s, report
