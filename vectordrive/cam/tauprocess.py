"""Process laser exportés de TauDrive (`*.process.json`), repris de TauDrive (même auteur).

Le format est celui du fichier d'échange de TauDrive (`engrave/echange.py`) : un en-tête (`ecrit`, `poste`,
`programme`) et la liste `recipes` — ou la liste seule, comme l'écrivait une version d'avant ; le `recettes.json` du
poste a la même forme. Chaque entrée est un process (`engrave/model.Recipe`) : les champs repris, leurs valeurs par
défaut et le contrôle des valeurs relues (`value_like` : un nombre fini et dans ses bornes, un texte) sont recopiés
ici, pour que le cœur n'ait besoin ni de TauDrive ni d'un plugin.

Un process devient un **outil laser seul** (demande du 01/12 : « Process laser : uniquement couple F-T, vitesses,
+ form laser déjà en place retirer le reste ») : son numéro T (l'entrée du magasin de la machine, gardé quand l'outil
est employé : `model.keeps_number`), sa puissance (%), son couple F-T — fréquence (kHz) et durée d'impulsion (ns),
écrit « 200-60 » comme dans TauDrive (`model.couple`) —, sa vitesse (mm/min), son nom et son commentaire (les notes
de l'outil). Aucun modèle d'opération n'est créé : passages, hachures, wobble, remplissage, traitement et descente
entre passes sont ignorés ; l'opération se règle dans le formulaire laser de VectorDrive. (La version 1.86.0
enregistrait aussi un modèle d'opération par process, dans Mes modèles › TauDrive : ces modèles restent lisibles,
rien ne les efface.)

`hatch_outline` (TauDrive 1.272 : faux = remplissage sans le contour ; absent = contour gravé) est repris : l'outil
le porte (`outline_of`) et la Gravure laser qui le prend règle « Graver le contour » d'après lui (15/12).

Export (`write`, 15/12) : des outils laser en `*.process.json`, que TauDrive relit. L'outil importé garde l'entrée
d'origine entière (`RAW_KEY`) : les champs que VectorDrive n'emploie pas, inconnus compris, ressortent tels quels, et
les valeurs reprises aussi tant que l'outil ne les a pas changées. Ce que TauDrive n'a pas (nom exact, Ø, machines,
prix…) va dans un champ à part (`OWN_KEY`), qu'il ignore et que VectorDrive relit. L'arborescence passe dans `folder`
(« Laiton/Poli »), sans le dossier que l'import avait ajouté (`BASE_KEY` : le nom du fichier).

Réimport : un outil importé porte la clé de son process (`CATALOG_KEY` : « TauDrive[/dossier] / nom ») et, une fois
rangé dans Mes outils, l'empreinte de ses réglages tels que l'import les a enregistrés (`PRINT_KEY`, `seal`). Un
nouvel import du même process remplace l'outil resté tel quel ; un outil retouché depuis (réglages, machines, fiche :
prix, adresse…) ou copié est gardé (`reimport`). Un outil importé par la 1.86.0 (lié à son modèle, `LEGACY_KEY`) est
comparé, comme alors, à l'outil de son modèle.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math

from . import model

#: suffixe composé des fichiers d'échange de TauDrive (`echange.SUFFIX_PROCESS`)
SUFFIX = '.process.json'
#: champs repris d'un process de TauDrive et leurs valeurs par défaut (`model.Recipe`) — un champ absent prend celle-ci
FIELDS = {'name': 'Process', 'power_percent': 100.0, 'frequency_khz': 80.0, 'pulse_width_ns': 100,
          'speed_mm_min': 40000.0, 'tool_number': 1, 'folder': '', 'comment': '', 'hatch_outline': True}
#: champs d'un process que l'outil laser ne reprend pas (le formulaire laser de VectorDrive les règle) : ignorés sans
#: remarque — un champ ni repris ni ignoré est dit inconnu (version plus récente de TauDrive)
IGNORED = frozenset({'passes', 'hatch_mm', 'hatch_angle_deg', 'hatch_angle_step_deg', 'hatch_cross',
                     'hatch_inset_mm', 'link_paths', 'fill_style', 'wobble', 'wobble_amp_mm', 'wobble_pitch_mm',
                     'depth_mode', 'depth_step_mm', 'depth_total_mm', 'treatment'})
#: bornes (`model.BORNES`)
BOUNDS = {'power_percent': (0.0, 100.0), 'frequency_khz': (0.0, math.inf),
          'pulse_width_ns': (0, math.inf),        # au-delà de `model.PULSE_MAX_NS` : rognée à l'import (`normalize`)
          'speed_mm_min': (0.0, math.inf),
          'tool_number': (0, 999)}             # n° d'outil : de 0 à 999, comme le formulaire de TauDrive (app.py)
#: champs qui disent qu'une liste sans en-tête (ni suffixe `.process.json`) est une liste de process
SIGNS = ('power_percent', 'frequency_khz', 'speed_mm_min', 'pulse_width_ns', 'hatch_mm')
#: spot du faisceau de la source de TauDrive (mm) : le diamètre de l'outil laser
SPOT_MM = 0.03
#: décimales de l'avance dans la fiche de l'outil : la vitesse importée est écrite comme la fiche l'écrirait
FORM_DECIMALS = 3
#: caractères que la zone des notes (`QPlainTextEdit.toPlainText`) écrit autrement : fins de ligne, séparateurs de
#: ligne et de paragraphe, espace insécable
NOTES_CHARS = (('\r\n', '\n'), ('\r', '\n'), ('\u2028', '\n'), ('\u2029', '\n'), ('\u00a0', ' '))
#: premier dossier de la clé d'un process (le dossier du process dans TauDrive dessous)
FOLDER = 'TauDrive'
#: clé de la fiche (`CamTool.catalog`) : la clé du process de l'outil (`process_key`)
CATALOG_KEY = 'process_taudrive'
#: clé de la fiche : l'empreinte des réglages de l'outil tels que l'import les a rangés dans Mes outils (`seal`)
PRINT_KEY = 'empreinte_import'
#: clé de la fiche : l'entrée du fichier telle que TauDrive l'a écrite, rendue à l'export (`recipe_of`)
RAW_KEY = 'process_origine'
#: clé de la fiche : le dossier de Mes outils où l'import a rangé l'arborescence du fichier (`seal`)
BASE_KEY = 'dossier_import'
#: champ ajouté aux process écrits par VectorDrive : ce que TauDrive n'a pas (il ignore un champ inconnu)
OWN_KEY = 'vectordrive'
#: début du nom d'un outil repris d'un process
PREFIX = 'Laser — '
#: clé de la fiche d'un outil importé par la version 1.86.0 : le nom de son modèle d'opération (même écriture)
LEGACY_KEY = 'modele_fao'


class ProcessError(ValueError):
    """Fichier de process illisible, ou qui ne contient pas de process."""


def _finite(value) -> bool:
    """Un nombre fini — un entier trop grand pour un nombre à virgule n'en est pas un (OverflowError)."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _bad(field: str, default, value) -> bool:
    """La valeur ne convient pas au champ (`value_like` de TauDrive) : elle est remplacée par le défaut."""
    if isinstance(default, bool):                        # vrai, faux, ou 0 et 1
        return not isinstance(value, (bool, int, float)) or value not in (0, 1)
    if isinstance(default, (int, float)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not _finite(value):
            return True
        lo, hi = BOUNDS.get(field, (-math.inf, math.inf))
        if not lo <= value <= hi:
            return True
        return isinstance(default, int) and isinstance(value, float) and not value.is_integer()
    if isinstance(default, str):
        return not isinstance(value, str)
    return False


def normalize(data: dict, report: list | None = None) -> dict:
    """Les champs repris d'une entrée du fichier (`FIELDS` : défaut pour un champ absent ou illisible, noté dans
    `report`) et `inconnus` : les champs que TauDrive a écrits et que ce module ne connaît pas (version plus
    récente) ; les champs ignorés (`IGNORED`) ne sont pas lus."""
    report = report if report is not None else []
    if not isinstance(data, dict):
        report.append('process illisible, ignoré')
        return {}
    where = f'« {data.get("name", "")} » : ' if isinstance(data.get('name'), str) else ''
    out = {}
    for k, default in FIELDS.items():
        v = data.get(k, default)
        if k in data and _bad(k, default, v):
            report.append(f'{where}valeur illisible remplacée par celle d’origine : {k} = {str(v)[:40]!r}')
            v = default
        out[k] = bool(v) if isinstance(default, bool) else \
            int(v) if isinstance(default, int) else float(v) if isinstance(default, float) else v
    if out['pulse_width_ns'] > model.PULSE_MAX_NS:     # plus longue que ce que l'outil accepte : rognée, et dit
        report.append(f'{where}impulsion de {out["pulse_width_ns"]} ns rognée à {model.PULSE_MAX_NS} ns')
        out['pulse_width_ns'] = model.PULSE_MAX_NS
    out['inconnus'] = sorted(str(k) for k in data if k not in FIELDS and k not in IGNORED and k != OWN_KEY)
    out['origine'] = copy.deepcopy(data)                 # l'entrée entière, pour l'export
    return out


def entries(data, named: bool = False) -> list | None:
    """Les entrées d'un contenu JSON de process (en-tête et `recipes`, ou liste), telles quelles (une entrée qui n'est
    pas un dictionnaire comprise : `read` la dit), None si ce n'en est pas. Une liste nommée `*.process.json`
    (`named`) en est une, comme dans TauDrive, qui donne ses défauts aux champs absents ; sans ce nom, il faut qu'une
    de ses entrées porte un champ de process (`SIGNS`) : une liste d'outils reste une liste d'outils."""
    if isinstance(data, dict) and isinstance(data.get('recipes'), list):
        return list(data['recipes'])
    if isinstance(data, list) and data and (named or any(isinstance(e, dict) and any(k in e for k in SIGNS)
                                                         for e in data)):
        return list(data)
    return None


def detect(name: str, text: str):
    """Le contenu (JSON lu) d'un fichier de process de TauDrive, None si ce n'en est pas un. Un fichier nommé
    `*.process.json` qui n'en contient pas : `ProcessError` (TauDrive refuse de même un fichier de préréglages de
    code)."""
    named = str(name).lower().endswith(SUFFIX)
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as ex:
        if named:
            raise ProcessError(f'ce fichier n’est pas du JSON : {ex}') from None
        return None
    if entries(data, named) is not None:
        return data
    if named:
        if isinstance(data, dict) and 'presets' in data:
            raise ProcessError('ce fichier contient des préréglages de code TauDrive, pas des process')
        raise ProcessError('ce fichier ne contient pas de process TauDrive')
    return None


def read(data) -> tuple[list[dict], dict, list[str]]:
    """Les process (`normalize`), l'en-tête et les remarques de lecture d'un contenu `detect`é ; une entrée qui n'est
    pas un process est dite et ignorée."""
    report: list[str] = []
    found = entries(data, True) or []
    head = {k: data[k] for k in ('ecrit', 'poste', 'programme') if k in data} if isinstance(data, dict) else {}
    out = []
    for i, e in enumerate(found, 1):
        if not isinstance(e, dict):
            report.append(f'entrée n° {i} ({str(e)[:30]!r}) : pas un process, ignorée')
            continue
        out.append(normalize(e, report))
    return out, head, report


def folder_of(r: dict) -> str:
    """Le dossier du process dans sa clé : TauDrive, puis celui du process dans TauDrive."""
    parts = [p.strip() for p in str(r['folder'] or '').replace('\\', '/').split('/') if p.strip()]
    return '/'.join([FOLDER] + parts)


def process_key(r: dict) -> str:
    """La clé du process : « TauDrive[/dossier] / nom » (le nom du modèle qu'en faisait la version 1.86.0) —
    « Laiton/Poli » et « Inox/Poli » sont deux process, que leurs outils ont le même nom ou non."""
    label = str(r['name']).replace(' / ', ' - ').strip() or 'Process'
    return f'{folder_of(r)} / {label}'


def tool_of(r: dict) -> model.CamTool:
    """L'outil laser du process : numéro T, puissance (%), couple F-T (fréquence en kHz, durée d'impulsion en ns),
    vitesse (mm/min, comme TauDrive l'enregistre) ; ses notes : le commentaire du process. Écrit comme la fiche de
    la bibliothèque d'outils l'enregistrerait (nom rogné, notes de sa zone de texte : `NOTES_CHARS`, avance à 3
    décimales ; puissance et fréquence, qu'elle n'écrit pas, telles quelles) : une fiche enregistrée sans
    changement ne le rend pas « retouché » (`fingerprint`)."""
    notes = str(r['comment'])
    for a, b in NOTES_CHARS:
        notes = notes.replace(a, b)
    raw = r.get('origine')
    kept = {RAW_KEY: {k: v for k, v in raw.items() if k != OWN_KEY}} if isinstance(raw, dict) else {}
    tool = model.CamTool(name=f'{PREFIX}{str(r["name"]).strip()}'.strip(), kind='laser', diameter=SPOT_MM,
                         number=r['tool_number'], power=r['power_percent'], frequency=r['frequency_khz'],
                         pulse=r['pulse_width_ns'], feed=round(r['speed_mm_min'], FORM_DECIMALS), spindle=0.0,
                         cut_length=0.0, notes=notes,
                         catalog={'origine': model.TAUDRIVE, CATALOG_KEY: process_key(r), **kept})
    return _with_own(tool, raw.get(OWN_KEY)) if isinstance(raw, dict) else tool


# --- ce que VectorDrive ajoute aux process, export vers TauDrive (15/12) ----------------------------------------------
#: champs de l'outil jamais écrits dans `OWN_KEY` : ce que le process porte déjà, ce qui tient au poste ; la fiche
#: (prix, adresse…) est écrite à part
NOT_OWN = frozenset({'id', 'kind', 'number', 'power', 'frequency', 'pulse', 'feed', 'notes', 'folder', 'catalog',
                     'drawings', 'history', 'extra'})


def _with_own(tool: model.CamTool, own) -> model.CamTool:
    """L'outil et ce que VectorDrive avait ajouté à son process (`OWN_KEY`) ; une valeur qui n'a pas le genre du champ
    est laissée de côté."""
    if not isinstance(own, dict):
        return tool
    for k, v in own.items():
        if k == 'fiche' and isinstance(v, dict):
            tool.catalog.update({a: b for a, b in v.items() if a not in CARD_IGNORED})
        elif k not in NOT_OWN and k in tool.__dataclass_fields__:
            old = getattr(tool, k)
            if isinstance(old, (int, float)):
                if not isinstance(v, bool) and isinstance(v, (int, float)) and _finite(v) and v >= 0:
                    setattr(tool, k, type(old)(v))
            elif type(v) is type(old):
                setattr(tool, k, copy.deepcopy(v))
    return tool


def raw_of(tool) -> dict | None:
    """Le process tel que TauDrive l'a écrit (`RAW_KEY`) ; None : outil fait dans VectorDrive, ou importé avant la
    version qui le garde."""
    raw = _catalog(tool).get(RAW_KEY)
    return raw if isinstance(raw, dict) else None


def outline_of(tool) -> bool | None:
    """Le process de cet outil grave-t-il le contour d'une forme remplie (`hatch_outline` ; absent du fichier : oui) ?
    None : l'outil n'en dit rien."""
    raw = raw_of(tool) if getattr(tool, 'kind', '') == 'laser' else None
    if raw is None:
        return None
    v = raw.get('hatch_outline', True)
    return True if _bad('hatch_outline', True, v) else bool(v)


def _parts(folder) -> list[str]:
    return [p.strip() for p in str(folder or '').replace('\\', '/').split('/') if p.strip()]


def file_folder(tool) -> str:
    """Le dossier du process dans son fichier (`folder`), en dossier de Mes outils ; '' : à la racine."""
    raw = raw_of(tool)
    f = raw.get('folder') if raw is not None else ''
    return '/'.join(_parts(f)) if isinstance(f, str) else ''


def export_folder(tool, base: str | None = None) -> str:
    """Le dossier à écrire dans le process : celui de l'outil dans Mes outils, sous le dossier exporté `base` ; sans
    `base` (bibliothèque, sélection), sans le dossier que l'import avait ajouté (`BASE_KEY`)."""
    here = _parts(tool.folder)
    root = _parts(_catalog(tool).get(BASE_KEY) if base is None else base)
    return '/'.join(here[len(root):] if root and here[:len(root)] == root else here)


def recipe_of(tool: model.CamTool, base: str | None = None) -> dict:
    """L'entrée de fichier d'un outil laser : celle d'origine s'il en a une, où seules changent les valeurs que l'outil
    a changées depuis l'import ; sinon une entrée neuve (les champs qu'elle n'a pas prennent dans TauDrive les valeurs
    d'un process neuf)."""
    raw = raw_of(tool)
    out = copy.deepcopy(raw) if raw is not None else {}
    for k, default in FIELDS.items():                    # valeur illisible, remplacée à l'import : pas rendue
        if k in out and _bad(k, default, out[k]):
            out[k] = default
    ref = tool_of(normalize(out)) if raw is not None else None
    name = str(tool.name or '').strip()
    values = {'name': (name[len(PREFIX):] if name.startswith(PREFIX) else name) or 'Process',
              'power_percent': float(model.as_number(tool.power)),
              'frequency_khz': float(model.as_number(tool.frequency)),
              'pulse_width_ns': int(model.as_number(tool.pulse)),
              'speed_mm_min': float(model.as_number(tool.feed)),
              'tool_number': int(model.as_number(tool.number)), 'comment': str(tool.notes or '')}
    attrs = {'name': 'name', 'power_percent': 'power', 'frequency_khz': 'frequency', 'pulse_width_ns': 'pulse',
             'speed_mm_min': 'feed', 'tool_number': 'number', 'comment': 'notes'}
    for k, v in values.items():
        if ref is None or getattr(tool, attrs[k]) != getattr(ref, attrs[k]):
            out[k] = v
    folder = export_folder(tool, base)
    if ref is None or _parts(folder) != _parts(out.get('folder')):
        out['folder'] = folder
    again = tool_of(normalize(out)).to_dict()            # ce qu'un réimport donnerait : le reste va dans `OWN_KEY`
    mine = tool.to_dict()
    own = {k: v for k, v in mine.items() if k not in NOT_OWN and v != again.get(k)}
    if _card(mine):
        own['fiche'] = _card(mine)
    if own:
        out[OWN_KEY] = own
    return out


def file_name(name: str) -> str:
    """`name` avec le suffixe composé des process ; seul un suffixe posé par la fenêtre de fichiers est remplacé (dans
    « Laiton 1.5 », « .5 » est du nom)."""
    if name.lower().endswith(SUFFIX):
        return name
    for tail in ('.process', '.json'):
        if name.lower().endswith(tail):
            name = name[:-len(tail)]
            break
    return name + SUFFIX


def write(path, tools, base: str | None = None) -> tuple:
    """Écrit les outils laser de `tools` en process TauDrive (`base` : le dossier de Mes outils exporté) ; rend (chemin,
    nombre écrit, remarques). Les autres outils ne sont pas des process : laissés, et dits. Aucun laser :
    `ProcessError`, rien n'est écrit."""
    import datetime
    import pathlib
    from ..i18n import tr
    lasers = [t for t in tools if t.kind == 'laser']
    if not lasers:
        raise ProcessError(tr('Aucun outil laser à exporter : un process TauDrive est un outil laser'))
    recipes = [recipe_of(t, base) for t in lasers]
    data = {'ecrit': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), 'programme': 'VectorDrive',
            'recipes': recipes}                          # (pas de `poste` : le nom de ce PC n'a rien à y faire)
    p = pathlib.Path(path)
    p = p.with_name(file_name(p.name))
    tmp = p.with_name(p.name + '.tmp')
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
        tmp.replace(p)
    finally:
        tmp.unlink(missing_ok=True)
    notes = []
    if len(lasers) < len(tools):
        notes.append(tr('{0} outil(s) qui ne sont pas des lasers : pas exportés').format(len(tools) - len(lasers)))
    unset = [t.name for t in lasers if not model.couple(t) or model.as_number(t.frequency) <= 0
             or model.to_set(t)]
    if unset:
        notes.append(tr('Couple F-T non réglé, à régler dans TauDrive : {0}').format(', '.join(unset[:6])))
    old = [t.name for t in lasers if raw_of(t) is None and _catalog(t).get('origine') == model.TAUDRIVE]
    if old:                                              # ses hachures, ses passages… : perdus à l'import d'alors
        notes.append(tr('Importé de TauDrive avant que ses autres réglages soient gardés (hachures, passages…) : '
                        'réimportez son fichier avant de l’exporter — {0}').format(', '.join(old[:6])))
    names = [r['name'] for r in recipes]
    if len(set(names)) < len(names):
        notes.append(tr('Process de même nom : TauDrive donnera un autre nom aux suivants'))
    return p, len(lasers), notes


def follow_rename(tool, old: str, new: str) -> None:
    """Le dossier `old` de Mes outils renommé `new` : le dossier d'import de l'outil (`BASE_KEY`) le suit."""
    c = _catalog(tool)
    base, gone = _parts(c.get(BASE_KEY)), _parts(old)
    if base and gone and base[:len(gone)] == gone:
        c[BASE_KEY] = '/'.join(_parts(new) + base[len(gone):])


def import_data(data) -> tuple[list[model.CamTool], list[str]]:
    """Les outils laser d'un contenu de process (`detect`) et le bilan d'import : combien, les champs inconnus en une
    ligne, les valeurs illisibles. Une valeur que Python ne sait pas convertir : `ProcessError` (une erreur de
    lecture), jamais une autre exception."""
    try:
        recipes, head, report = read(data)
    except (OverflowError, TypeError, RecursionError) as ex:
        raise ProcessError(f'process TauDrive illisible : {ex}') from None
    where = ', '.join(x for x in (f'poste {head["poste"]}' if head.get('poste') else '',
                                  f'écrit le {head["ecrit"]}' if head.get('ecrit') else '') if x)
    notes = [f'{len(recipes)} process laser TauDrive' + (f' ({where})' if where else '')
             + f' : {len(recipes)} outil(s) laser (T, puissance, couple F-T, vitesse) ; l’opération se règle dans '
               'le formulaire laser']
    unknown = sorted({k for r in recipes for k in r['inconnus']})
    if unknown:
        notes.append('champs que VectorDrive n’emploie pas, rendus tels quels à l’export : ' + ', '.join(unknown))
    return [tool_of(r) for r in recipes], notes + report


# --- réimport ------------------------------------------------------------------------------------------
#: champs d'une fiche sans effet sur ce qu'un outil importé règle (rangement, historique ; la fiche de catalogue
#: est comparée à part : `CARD_IGNORED`)
NOT_SETTINGS = ('folder', 'history', 'catalog')
#: clés de la fiche de catalogue ignorées : la clé du process, l'empreinte, l'origine et le modèle de la 1.86.0
#: (écrits par l'import), le fournisseur et la référence (recopies des champs `vendor` et `ref` de l'outil, comparés
#: avec les réglages) ; le reste (prix, adresse… saisis depuis) est comparé
CARD_IGNORED = (LEGACY_KEY, CATALOG_KEY, PRINT_KEY, RAW_KEY, BASE_KEY, model.AUTO_ENTRY, 'origine',
                'fournisseur', 'reference')


def _catalog(tool) -> dict:
    return tool.catalog if isinstance(tool.catalog, dict) else {}


def _card(d: dict) -> dict:
    c = d.get('catalog')
    return {k: v for k, v in (c if isinstance(c, dict) else {}).items() if k not in CARD_IGNORED}


def key_of(tool) -> str | None:
    """La clé du process d'un outil repris de TauDrive (`CATALOG_KEY`) ; un outil importé par la 1.86.0 : le nom de
    son modèle (`LEGACY_KEY`, même écriture) ; None pour un autre outil."""
    c = _catalog(tool)
    k = c.get(CATALOG_KEY)
    if isinstance(k, str) and k:
        return k
    k = c.get(LEGACY_KEY)
    return k if isinstance(k, str) and k and model.from_taudrive(tool) else None


def _legacy(tool) -> bool:
    """Outil importé par la version 1.86.0 : lié à son modèle, sans clé ni empreinte."""
    c = _catalog(tool)
    return CATALOG_KEY not in c and PRINT_KEY not in c and key_of(tool) is not None


def stored_key(tool) -> str | None:
    """La clé d'un outil de process déjà rangé dans Mes outils (`seal`, ou importé par la 1.86.0) ; None pour un
    autre outil, et pour un outil d'un import en cours (clé sans empreinte)."""
    c = _catalog(tool)
    if CATALOG_KEY in c and PRINT_KEY not in c:
        return None
    return key_of(tool)


def import_keys(tools) -> set[str]:
    """Les clés des outils de process d'un import (`CATALOG_KEY`)."""
    return {k for k in (_catalog(t).get(CATALOG_KEY) for t in tools) if isinstance(k, str) and k}


def fingerprint(tool) -> str:
    """L'empreinte de ce qu'un outil règle : identifiant, réglages (machines comprises) et fiche de catalogue (prix,
    adresse…) — sans son dossier ni son historique."""
    d = tool.to_dict()
    body = {k: v for k, v in d.items() if k not in NOT_SETTINGS}
    body['fiche'] = _card(d)
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]


def seal(tools) -> int:
    """Les outils de process d'un import, rangés dans Mes outils (identifiant définitif donné) : l'empreinte de leurs
    réglages tels que l'import les enregistre (`PRINT_KEY`). Rend leur nombre."""
    n = 0
    for t in tools:
        c = _catalog(t)
        if isinstance(c.get(CATALOG_KEY), str):
            c[PRINT_KEY] = fingerprint(t)
            # où l'arborescence du fichier a été posée : l'export ne rend pas ce dossier-là (rangé autrement : tout)
            here, sub = _parts(t.folder), _parts(file_folder(t))
            if here[len(here) - len(sub):] == sub:
                c[BASE_KEY] = '/'.join(here[:len(here) - len(sub)])
            n += 1
    return n


def _legacy_unchanged(tool, tpl: dict) -> bool:
    """Un outil importé par la 1.86.0 est-il celui auquel son modèle `tpl` est lié, tel que l'import l'a enregistré
    — même identifiant, mêmes réglages, rien d'ajouté à sa fiche ?"""
    tds = [d for d in tpl.get('tools') or [] if isinstance(d, dict)]
    if not tds:
        return False
    want, have = model.CamTool.from_dict(tds[0]).to_dict(), tool.to_dict()
    return (have['id'] == want['id'] and _card(have) == _card(want)
            and all(have.get(k) == v for k, v in want.items() if k not in NOT_SETTINGS))


def _legacy_template(tool, tpls: dict | None):
    """Le modèle d'un outil de la 1.86.0, dans `tpls` (Mes modèles ; None : lus ici) ; None s'il n'existe plus."""
    name = _catalog(tool).get(LEGACY_KEY)
    tpl = (legacy_templates([tool]) if tpls is None else tpls).get(name) if isinstance(name, str) else None
    return tpl if isinstance(tpl, dict) else None


def orphan(tool, tpls: dict | None = None) -> bool:
    """Outil importé par la 1.86.0 dont le modèle n'existe plus (supprimé, ou fichier illisible que Mes modèles
    saute) : rien ne dit plus s'il est resté tel quel — jamais remplacé, gardé à côté (et c'est dit)."""
    return _legacy(tool) and _legacy_template(tool, tpls) is None


def unchanged(tool, tpls: dict | None = None) -> bool:
    """L'outil `tool` (Mes outils) est-il tel que l'import l'a enregistré — même identifiant, mêmes réglages
    (machines comprises), rien d'ajouté à sa fiche (prix, adresse…) ? Retouché depuis, ou copié (autre
    identifiant) : non. Un outil de la 1.86.0 : comparé à l'outil de son modèle, dans `tpls` (Mes modèles ; None :
    lus ici) ; son modèle n'existe plus : non (`orphan`)."""
    c = _catalog(tool)
    if PRINT_KEY in c:
        return c[PRINT_KEY] == fingerprint(tool)
    tpl = _legacy_template(tool, tpls) if _legacy(tool) else None
    return tpl is not None and _legacy_unchanged(tool, tpl)


def _same_process(a, b) -> bool:
    """Deux outils du même process aux mêmes réglages et à la même fiche, l'identifiant à part."""
    import dataclasses
    return fingerprint(dataclasses.replace(a, id='')) == fingerprint(dataclasses.replace(b, id=''))


def legacy_templates(library) -> dict:
    """Mes modèles, s'il y a dans `library` un outil importé par la 1.86.0 (pour savoir s'il est resté tel quel) ;
    sinon {} (rien n'est lu)."""
    if not any(_legacy(t) for t in library):
        return {}
    from . import templates
    return templates.user_templates()


def already(tool, library, batch=()):
    """L'outil de `library` dont `tool` est le retour sans changement, sous un autre dossier ou un autre nom
    (`tauretour`) : rien à importer ; None sinon."""
    from . import tauretour
    if reimport(tool, library, {})[1:] != ([],) or any(
            stored_key(x) == _catalog(tool).get(CATALOG_KEY) and tauretour.same_name(x, tool) for x in library):
        return None
    x, same = tauretour.related(tool, library, batch)
    return x if same else None


def reimport(tool, library, tpls: dict | None = None, batch=()) -> tuple:
    """Pour un outil importé d'un process : (l'outil de `library` qu'il remplace — celui du même process, resté tel
    que l'import l'a enregistré —, [les autres outils du même process : retouchés ou copiés, gardés]) ; `tpls` :
    Mes modèles, pour les outils de la 1.86.0 (`legacy_templates`) ; `batch` : les outils du même import."""
    key = _catalog(tool).get(CATALOG_KEY)
    if not isinstance(key, str) or not key:
        return None, []
    from . import tauretour
    linked = [x for x in library if x is not tool and stored_key(x) == key and tauretour.same_name(x, tool)]
    old = next((x for x in linked if unchanged(x, tpls)), None) or \
        next((x for x in linked if _same_process(x, tool)), None)    # retouché, exporté, relu : le même, pas un double
    if not linked:                                       # revenu sous un autre dossier ou un autre nom, et changé
        x, same = tauretour.related(tool, library, batch)
        linked = [x] if x is not None and not same else []
    return old, [x for x in linked if x is not old]
