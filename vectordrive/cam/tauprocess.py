"""Process laser exportés de TauDrive (`*.process.json`), repris de TauDrive (même auteur).

Le format est celui du fichier d'échange de TauDrive (`engrave/echange.py`) : un en-tête (`ecrit`, `poste`,
`programme`) et la liste `recipes` — ou la liste seule, comme l'écrivait une version d'avant ; le `recettes.json` du
poste a la même forme. Chaque entrée est un process (`engrave/model.Recipe`) : ses champs, leurs valeurs par défaut
et le contrôle des valeurs relues (`value_like` : un nombre fini et dans ses bornes, un booléen, un choix connu) sont
recopiés ici, pour que le cœur n'ait besoin ni de TauDrive ni d'un plugin.

Un process n'est pas une fraise (avant le 01/12, la bibliothèque d'outils le lisait comme telle). Il devient :

- un **outil laser** (nature 'laser') : puissance, fréquence, vitesse, numéro T, spot de 0,03 mm ;
- un **modèle d'opération laser** (`cam.templates`, rangé dans Mes modèles › TauDrive) lié à cet outil : le
  formulaire de calcul de trajectoire rempli — passages, hachures (pas, angle, rotation par passe, croisement,
  retrait), wobble, épaisseur du trait du traitement —, à choisir dans la liste « Modèle » d'un parcours laser
  (Gravure laser s'il a un pas de hachure, Laser sinon). Appliqué, il garde le numéro T du process (l'entrée du
  magasin de la machine), même si un autre laser du dessin le porte déjà (`templates.from_taudrive`).

Un champ sans équivalent dans VectorDrive n'est pas passé sous silence : il est dit dans le bilan d'import et dans
la description du modèle, et le process entier est gardé tel quel dans le modèle (`process_taudrive`).
"""
from __future__ import annotations

import json
import math

from . import model
from .templates import TAUDRIVE

#: suffixe composé des fichiers d'échange de TauDrive (`echange.SUFFIX_PROCESS`)
SUFFIX = '.process.json'
#: champs d'un process de TauDrive et leurs valeurs par défaut (`model.Recipe`) — un champ absent prend celle-ci
FIELDS = {
    'name': 'Process', 'power_percent': 100.0, 'frequency_khz': 80.0, 'pulse_width_ns': 100,
    'speed_mm_min': 40000.0, 'passes': 1, 'hatch_mm': 0.0, 'hatch_angle_deg': 0.0, 'hatch_angle_step_deg': 0.0,
    'hatch_cross': False, 'hatch_inset_mm': 0.0, 'link_paths': False, 'fill_style': 'hatch', 'wobble': 'none',
    'wobble_amp_mm': 0.0, 'wobble_pitch_mm': 0.0, 'tool_number': 1, 'depth_mode': 'step',
    'depth_step_mm': 0.004673, 'depth_total_mm': 0.0, 'treatment': None, 'folder': '', 'comment': '',
}
#: champs du traitement figé dans un process (`model.Treatment` : mise en négatif du dessin avant la gravure)
TREATMENT = {'name': '', 'frame': 'rect', 'margin_mm': 1.0, 'offset_mm': 0.0, 'line_width_mm': 0.0,
             'line_step_mm': 0.05}
#: choix fermés (`model.CHOIX`), bornes (`model.BORNES`), pas (`model._PAS`), longueur maxi (`LONGUEUR_MAX_MM`)
CHOICES = {'wobble': ('none', 'circle', 'eight', 'transverse'), 'fill_style': ('hatch', 'rings'),
           'depth_mode': ('step', 'total'), 'frame': ('none', 'rect', 'circle')}
BOUNDS = {'passes': (1, 10_000), 'power_percent': (0.0, 100.0), 'frequency_khz': (0.0, math.inf),
          'pulse_width_ns': (0, math.inf), 'speed_mm_min': (0.0, math.inf),
          'tool_number': (0, 999)}             # n° d'outil : de 0 à 999, comme le formulaire de TauDrive (app.py)
STEPS = frozenset({'hatch_mm', 'line_step_mm', 'wobble_pitch_mm'})
LENGTH_MAX_MM = 1e4
STEP_MIN_MM = 1e-4
#: champs qui disent qu'une liste sans en-tête (ni suffixe `.process.json`) est une liste de process
SIGNS = ('power_percent', 'frequency_khz', 'speed_mm_min', 'pulse_width_ns', 'hatch_mm')
#: spot du faisceau de la source de TauDrive (mm) : le diamètre de l'outil laser
SPOT_MM = 0.03
#: écart des passages d'un trait épaissi sans pas donné (TauDrive : `toolpath`, `treatment.apply`) (mm)
LINE_STEP_MM = 0.05
#: pas des lignes le plus fin que la gravure laser de VectorDrive accepte (`strategies._laser_fill`) (mm)
HATCH_MIN_MM = 0.005
#: décimales des champs du formulaire d'une opération (`cam_panel.FieldsDialog`)
FORM_DECIMALS = 3
#: dossier des modèles dans Mes modèles (le dossier du process dans TauDrive dessous)
FOLDER = 'TauDrive'
#: passages qu'une opération laser de VectorDrive fait au plus (`strategies._passes`)
VD_PASSES_MAX = 100
#: clé de la fiche (`CamTool.catalog`) qui porte le process d'un outil importé, jusqu'à l'enregistrement du modèle
CATALOG_KEY = 'process_taudrive'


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
    if isinstance(default, bool):
        return not (isinstance(value, bool) or (isinstance(value, (int, float)) and value in (0, 1)))
    if isinstance(default, (int, float)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not _finite(value):
            return True
        if field.endswith('_mm') and abs(value) > LENGTH_MAX_MM:
            return True
        if field in STEPS and (value < 0 or 0 < value < STEP_MIN_MM):
            return True
        lo, hi = BOUNDS.get(field, (-math.inf, math.inf))
        if not lo <= value <= hi:
            return True
        return isinstance(default, int) and isinstance(value, float) and not value.is_integer()
    if isinstance(default, str):
        return not isinstance(value, str) or (field in CHOICES and value not in CHOICES[field])
    return False


def _clean(data: dict, defaults: dict, report: list, where: str) -> tuple[dict, list[str]]:
    """Les champs connus (défaut pour un champ absent ou illisible, noté dans `report`) et les champs inconnus."""
    out = {}
    for k, default in defaults.items():
        if k == 'treatment':
            continue
        v = data.get(k, default)
        if k in data and _bad(k, default, v):
            report.append(f'{where}valeur illisible remplacée par celle d’origine : {k} = {str(v)[:40]!r}')
            v = default
        if isinstance(default, bool):
            v = bool(v)
        elif isinstance(default, int):
            v = int(v)
        elif isinstance(default, float):
            v = float(v)
        out[k] = v
    return out, sorted(k for k in data if k not in defaults)


def normalize(data: dict, report: list | None = None) -> dict:
    """Un process complet d'après une entrée du fichier : tous les champs (`FIELDS`), le traitement complété
    (`TREATMENT`) ou None, et `inconnus` : les champs que TauDrive a écrits et que ce module ne connaît pas (version
    plus récente) — gardés dans `brut`, l'entrée telle quelle."""
    report = report if report is not None else []
    if not isinstance(data, dict):
        report.append('process illisible, ignoré')
        return {}
    where = f'« {data.get("name", "")} » : ' if isinstance(data.get('name'), str) else ''
    r, unknown = _clean(data, FIELDS, report, where)
    t = data.get('treatment')
    if isinstance(t, dict):
        r['treatment'], t_unknown = _clean(t, TREATMENT, report, where + 'traitement, ')
        unknown += [f'treatment.{k}' for k in t_unknown]
    else:
        if t is not None:
            report.append(f'{where}traitement illisible, retiré')
        r['treatment'] = None
    r['inconnus'] = unknown
    r['brut'] = json.loads(json.dumps(data, ensure_ascii=False, default=str))
    return r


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
    """Les process (complets, `normalize`), l'en-tête et les remarques de lecture d'un contenu `detect`é ; une entrée
    qui n'est pas un process est dite et ignorée."""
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


def depth_step(r: dict) -> float:
    """Descente entre deux passes du process (`Recipe.depth_step`) ; un seul passage : aucune."""
    if r['depth_mode'] == 'total':
        return max(0.0, r['depth_total_mm']) / (r['passes'] - 1) if r['passes'] > 1 else 0.0
    return max(0.0, r['depth_step_mm']) if r['passes'] > 1 else 0.0


def kind_of(r: dict) -> str:
    """Le parcours de VectorDrive : Gravure laser (remplissage) avec un pas de hachure, Laser (le trait) sinon."""
    return 'laser_gravure' if r['hatch_mm'] > 0 else 'laser'


def tool_of(r: dict) -> model.CamTool:
    """L'outil laser du process : puissance (%), fréquence (kHz), vitesse (mm/min, comme TauDrive l'enregistre),
    numéro T ; sa note : le commentaire du process."""
    return model.CamTool(name=f'Laser — {r["name"]}', kind='laser', diameter=SPOT_MM, number=r['tool_number'],
                         power=r['power_percent'], frequency=r['frequency_khz'], feed=r['speed_mm_min'],
                         spindle=0.0, cut_length=0.0, notes=r['comment'], catalog={'origine': TAUDRIVE})


def operation_of(r: dict, tool: model.CamTool) -> model.Operation:
    """L'opération laser du process : le formulaire de calcul de trajectoire rempli. Avec un pas de hachure, le
    contour est gravé aussi (`finish`), comme TauDrive grave le contour de toute forme — VectorDrive le grave après
    le remplissage de chaque passage ; l'épaisseur du trait du traitement va au marquage (Laser), avec 0,05 mm
    d'écart entre ses passages s'il n'en donne pas (comme TauDrive)."""
    o = model.Operation(name=r['name'], kind=kind_of(r), tool_id=tool.id,
                        laser_passes=max(1, min(VD_PASSES_MAX, r['passes'])), wobble=r['wobble'],
                        wobble_amplitude=r['wobble_amp_mm'], wobble_pitch=r['wobble_pitch_mm'])
    if o.kind == 'laser_gravure':
        o.resolution = r['hatch_mm']
        o.hatch_angle = r['hatch_angle_deg']
        o.hatch_step = r['hatch_angle_step_deg']
        o.hatch_cross = r['hatch_cross']
        o.hatch_inset = r['hatch_inset_mm']
        o.finish = True
    t = r.get('treatment')
    if o.kind == 'laser' and t and t['line_width_mm'] > 0:
        o.line_width = t['line_width_mm']
        o.line_step = t['line_step_mm'] or LINE_STEP_MM
    return o


def unmatched(r: dict) -> list[str]:
    """Ce que le process règle et que VectorDrive ne sait pas reprendre tel quel (une valeur sans effet dans TauDrive
    non plus n'y est pas)."""
    out = [f'durée d’impulsion {r["pulse_width_ns"]} ns (pas de réglage d’impulsion dans VectorDrive)']
    if r['passes'] > VD_PASSES_MAX:
        out.append(f'{r["passes"]} passages (VectorDrive : {VD_PASSES_MAX} au plus)')
    hatch = r['hatch_mm']
    if 0 < hatch < HATCH_MIN_MM:
        out.append(f'pas de hachure {hatch:g} mm : VectorDrive grave au pas de {HATCH_MIN_MM:g} mm au moins')
    elif hatch > 0 and abs(round(hatch, FORM_DECIMALS) - hatch) > 1e-12:
        out.append(f'pas de hachure {hatch:g} mm : le formulaire l’arrondit à {round(hatch, FORM_DECIMALS):g} mm '
                   f'({FORM_DECIMALS} décimales) s’il est validé')
    step = depth_step(r)
    if step > 0:
        how = (f'profondeur finale {r["depth_total_mm"]:g} mm' if r['depth_mode'] == 'total'
               else f'{step * 1000:g} µm par passe')
        out.append(f'descente entre passes ({how}) : VectorDrive fait tous les passages laser à Z 0')
    if hatch > 0 and r['fill_style'] == 'rings':
        out.append('remplissage en anneaux (VectorDrive : lignes parallèles)')
    if r['link_paths']:
        out.append('tracés enchaînés (moins d’allumages)')
    t = r.get('treatment')
    if t:
        label = f' « {t["name"]} »' if t['name'] else ''
        if t['frame'] != 'none':
            out.append(f'traitement{label} : cadre {t["frame"]}, marge {t["margin_mm"]:g} mm')
        if t['offset_mm']:
            out.append(f'traitement{label} : offset de contour {t["offset_mm"]:+g} mm')
        if t['line_width_mm'] > 0 and kind_of(r) != 'laser':
            out.append(f'traitement{label} : épaisseur du trait {t["line_width_mm"]:g} mm (VectorDrive : '
                       'au marquage seulement, pas avec le remplissage)')
    out += [f'champ inconnu « {k} »' for k in r.get('inconnus') or ()]
    return out


def describe(r: dict) -> str:
    """La description du modèle : les réglages repris, le commentaire, ce qui n'a pas d'équivalent."""
    bits = [f'{r["power_percent"]:g} %', f'{r["frequency_khz"]:g} kHz',
            f'{r["speed_mm_min"] / 1000:g} m/min', f'{r["passes"]} passage(s)']
    if r['hatch_mm'] > 0:
        bits.append(f'hachures {r["hatch_mm"]:g} mm à {r["hatch_angle_deg"]:g}°'
                    + (f' (+{r["hatch_angle_step_deg"]:g}° par passe)' if r['hatch_angle_step_deg'] else '')
                    + (' croisées' if r['hatch_cross'] else '') + ', contour gravé après le remplissage')
    if r['wobble'] != 'none':
        bits.append(f'wobble {r["wobble"]} {r["wobble_amp_mm"]:g} mm, pas {r["wobble_pitch_mm"]:g} mm')
    text = 'Process TauDrive : ' + ', '.join(bits)
    if r['comment']:
        text += f' — {r["comment"]}'
    miss = unmatched(r)
    if miss:
        text += ' — sans équivalent : ' + ' ; '.join(miss)
    return text


def folder_of(r: dict) -> str:
    """Le dossier du modèle dans Mes modèles : TauDrive, puis celui du process."""
    parts = [p.strip() for p in str(r['folder'] or '').replace('\\', '/').split('/') if p.strip()]
    return '/'.join([FOLDER] + parts)


def template_name(r: dict) -> str:
    """Le nom du modèle du process : « TauDrive[/dossier] / nom »."""
    label = str(r['name']).replace(' / ', ' - ').strip() or 'Process'
    return f'{folder_of(r)} / {label}'


def template_of(r: dict, tool: model.CamTool, source: str = '') -> dict:
    """Le modèle d'opération laser du process, lié à son outil (`templates.single`), rangé dans son dossier ;
    à nom égal, il remplace celui d'un import d'avant (comme dans TauDrive)."""
    from . import templates
    tpl = templates.single(operation_of(r, tool), tool, template_name(r), preset=kind_of(r),
                           description=describe(r))
    tpl.update({'dossier': folder_of(r), 'origine': TAUDRIVE, 'source_import': source,
                'process_taudrive': r.get('brut') or {}, 'sans_equivalent': unmatched(r)})
    return tpl


def import_data(data, source: str = '') -> tuple[list[model.CamTool], list[str]]:
    """Les outils laser d'un contenu de process (`detect`) et le bilan d'import. Chaque outil porte son process
    (`catalog[CATALOG_KEY]`) jusqu'à `save_templates`, qui enregistre les modèles des outils retenus. Une valeur
    que Python ne sait pas convertir : `ProcessError` (une erreur de lecture), jamais une autre exception."""
    try:
        recipes, head, report = read(data)
    except (OverflowError, TypeError, RecursionError) as ex:
        raise ProcessError(f'process TauDrive illisible : {ex}') from None
    where = ', '.join(x for x in (f'poste {head["poste"]}' if head.get('poste') else '',
                                  f'écrit le {head["ecrit"]}' if head.get('ecrit') else '') if x)
    notes = [f'{len(recipes)} process laser TauDrive' + (f' ({where})' if where else '')
             + ' : un outil laser et un modèle d’opération laser chacun (Mes modèles › TauDrive)']
    tools = []
    for r in recipes:
        t = tool_of(r)
        t.catalog[CATALOG_KEY] = dict(r, source=source)
        tools.append(t)
        miss = unmatched(r)
        if miss:
            notes.append(f'« {r["name"]} » — sans équivalent : ' + ' ; '.join(miss))
    return tools, notes + report


#: champs d'une fiche sans effet sur ce qu'un outil importé règle (rangement, historique ; la fiche de catalogue
#: est comparée à part : `CARD_IGNORED`)
NOT_SETTINGS = ('folder', 'history', 'catalog')
#: clés de la fiche de catalogue ignorées (01/12) : le lien au modèle, le process et l'origine (écrits par l'import),
#: le fournisseur et la référence (recopies des champs `vendor` et `ref` de l'outil, comparés avec les réglages) ;
#: le reste (prix, adresse… saisis depuis) est comparé
CARD_IGNORED = ('modele_fao', CATALOG_KEY, 'origine', 'fournisseur', 'reference')


def _card(d: dict) -> dict:
    return {k: v for k, v in (d.get('catalog') or {}).items() if k not in CARD_IGNORED}


def unchanged(tool: model.CamTool, tpl: dict) -> bool:
    """L'outil `tool` (Mes outils) est-il celui auquel le modèle `tpl` est lié, tel que l'import l'a enregistré —
    même identifiant, mêmes réglages (machines comprises), rien d'ajouté à sa fiche (prix, adresse…) ? Retouché
    depuis, ou copié (autre identifiant) : non."""
    tds = [d for d in tpl.get('tools') or [] if isinstance(d, dict)]
    if not tds:
        return False
    want, have = model.CamTool.from_dict(tds[0]).to_dict(), tool.to_dict()
    return (have['id'] == want['id'] and _card(have) == _card(want)
            and all(have.get(k) == v for k, v in want.items() if k not in NOT_SETTINGS))


def reimport(tool: model.CamTool, library, tpls: dict) -> tuple:
    """Pour un outil importé d'un process pas encore enregistré : (l'outil de `library` qu'il remplace — celui du
    modèle de même nom, inchangé depuis l'import —, [les autres outils liés à ce modèle : retouchés ou copiés,
    gardés], modèle introuvable — supprimé de Mes modèles : rien n'est remplacé) ; `tpls` : les modèles de
    l'utilisateur (`templates.user_templates`)."""
    r = (tool.catalog or {}).get(CATALOG_KEY)
    if not isinstance(r, dict):
        return None, [], False
    name = template_name(r)
    tpl = tpls.get(name)
    linked = [x for x in library if x is not tool and (x.catalog or {}).get('modele_fao') == name]
    old = next((x for x in linked if unchanged(x, tpl)), None) if isinstance(tpl, dict) else None
    return old, [x for x in linked if x is not old], not isinstance(tpl, dict)


def pending_names(tools) -> set[str]:
    """Les noms des modèles que `save_templates` enregistrera pour ces outils (process pas encore enregistrés)."""
    return {template_name(t.catalog[CATALOG_KEY]) for t in tools
            if isinstance((t.catalog or {}).get(CATALOG_KEY), dict)}


def save_templates(tools) -> list[dict]:
    """Enregistre le modèle d'opération laser de chaque outil importé d'un process, une fois son identifiant
    définitif donné (et retire le process de sa fiche : il est gardé dans le modèle, que la fiche nomme —
    `catalog['modele_fao']`). Rend les modèles enregistrés."""
    from . import templates
    made = []
    for t in tools:
        r = (t.catalog or {}).pop(CATALOG_KEY, None)
        if not isinstance(r, dict):
            continue
        source = str(r.pop('source', '') or '')
        tpl = template_of(r, t, source)
        templates.save_user(tpl)
        t.catalog['modele_fao'] = tpl['name']
        made.append(tpl)
    return made
