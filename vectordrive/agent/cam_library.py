"""L'assistant et la bibliothèque d'outils d'usinage (réponse du 24/12) : chercher un outil dans Mes outils et les
bibliothèques des plugins, copier celui qu'il choisit TEL QUEL dans le dessin, ou, si rien ne convient, créer un outil dont
la broche et les avances restent VIDES : l'utilisateur les donne, et aucun programme ne s'écrit avant (`model.unfilled`).

La bibliothèque est lue, jamais écrite. Un outil copié ou créé fait un seul pas d'annulation. Appelé par
`agent.tools.ToolSet`, qui déclare ces outils ; un refus lève `ToolError`."""
from __future__ import annotations

import hashlib
import json
import unicodedata

from ..cam import model, toollib
from ..i18n import tr
from .protocol import ToolError

MAX_FOUND = 200
SIZE_MAX = 500.0                                         # mm : Ø et longueur utile d'un outil créé, au plus
#: réglages d'une opération qui remplacent ceux de l'outil : jamais donnés par l'assistant sur un outil à remplir
SPEEDS = ('spindle', 'feed', 'plunge', 'finish_feed', 'ramp_feed')
#: une source laser ou un profil dessiné ne se créent pas avec des cotes
CREATED_KINDS = tuple(k for k in model.TOOL_KINDS if k not in ('laser', 'profil'))
#: argument → (champ propre à la nature, `model.TOOL_KIND_FIELDS`)
OWN_FIELDS = {'angle': 'angle', 'tip': 'tip', 'flutes': 'flutes', 'corner_radius': 'R', 'pitch': 'pas'}


def _content(t) -> dict:
    """L'outil sans ce qui change en le copiant : identifiant, dossier, numéro."""
    return {k: v for k, v in t.to_dict().items() if k not in ('id', 'folder', 'number')}


def _key(t, source: str) -> str:
    """La clé d'un outil trouvé : tirée de sa fiche (certaines bibliothèques n'ont pas d'identifiants stables) ; la
    fiche changée depuis la recherche, la clé ne vaut plus."""
    d = dict(t.to_dict(), id='', source=source)
    return hashlib.sha1(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _shelf(cam) -> tuple:
    """([(clé, outil, bibliothèque)], raison si Mes outils ne se lit pas)."""
    sources: dict = {}
    mine, why = cam.library_tools(), ''
    if not mine:
        path = toollib.default_path()
        try:
            if path.exists():
                toollib.load(path)
        except (OSError, ValueError) as ex:
            why = f'the user\'s own library could not be read: {ex}'
    return [(_key(t, sources.get(t.id, '')), t, sources.get(t.id, ''))
            for t in toollib.with_plugins(mine, sources)], why


def _plain(text) -> str:
    t = unicodedata.normalize('NFD', str(text or '').casefold())
    return ''.join(c for c in t if not unicodedata.combining(c)).replace(',', '.')


def _describe(key: str, t, source: str) -> dict:
    out = {'key': key, 'name': t.name, 'library': source, 'folder': toollib.folder_of(t), 'kind': model.nature_of(t),
           'diameter': t.diameter, 'angle': t.angle, 'tip': t.tip, 'flutes': t.flutes, 'cut_length': t.cut_length,
           'number': t.number, 'ref': t.ref, 'vendor': t.vendor, 'step_down': t.step_down}
    if t.kind == 'laser':
        out.update(power=t.power, frequency=t.frequency, pulse=t.pulse, feed=t.feed)
    else:
        out.update({k: getattr(t, k) for k in SPEEDS})
    if t.machines:
        out['only_for_machines'] = [str(m) for m in t.machines]
    return out


def _empty(t) -> list:
    """Broche et avances que la fiche d'un outil de la bibliothèque ne donne pas."""
    names = ('feed',) if t.kind == 'laser' else ('feed', 'plunge') if t.kind == 'couteau' else model.FILL_LABELS
    return [k for k in names if float(getattr(t, k, 0.0) or 0.0) <= 0]


def search(ts, args: dict) -> dict:
    """Les outils des bibliothèques qui répondent à tous les critères donnés ; rien n'est changé."""
    from .tools import _int, _num
    cam = ts._cam()
    for k in ('text', 'kind', 'vendor'):
        if not isinstance(args.get(k, ''), str):
            raise ToolError(f'"{k}" must be a text')
    kind = args.get('kind', '')
    if kind and kind not in model.TOOL_KINDS:
        raise ToolError('"kind": one of ' + ', '.join(model.TOOL_KINDS))
    everywhere = args.get('all_machines', False)
    if not isinstance(everywhere, bool):
        raise ToolError('"all_machines" must be true or false')
    words = _plain(args.get('text', '')).split()
    lo, hi = _num(args, 'diameter_min', 0.0), _num(args, 'diameter_max', 0.0)
    angle, length = _num(args, 'angle', 0.0), _num(args, 'cut_length_min', 0.0)
    limit = _int(args, 'limit', 40, 1, MAX_FOUND)
    vendor, machine = _plain(args.get('vendor', '')).strip(), cam.setup().post
    shelf, why = _shelf(cam)
    found, others = [], 0
    for key, t, source in shelf:
        if kind and kind not in (t.kind, model.nature_of(t)):
            continue
        if lo and t.diameter < lo - 1e-9 or hi and t.diameter > hi + 1e-9:
            continue
        if angle and abs(t.angle - angle) > 0.05 or length and t.cut_length < length - 1e-9:
            continue
        if vendor and _plain(t.vendor).strip() != vendor:
            continue
        hay = _plain(f'{t.name} {t.ref} {t.vendor} {t.diameter:g} T{t.number} {toollib.folder_of(t)} {source} '
                     f'{tr(model.TOOL_KINDS.get(model.nature_of(t), t.kind))}')
        if not all(w in hay for w in words):
            continue
        if not everywhere and not toollib.for_machine(t, machine):
            others += 1                                  # réservé à d'autres machines : compté, pas montré
            continue
        found.append((key, t, source))
    found.sort(key=lambda x: (x[1].diameter, x[1].name.casefold()))
    out = {'found': len(found), 'library_size': len(shelf), 'tools': [_describe(*x) for x in found[:limit]]}
    if len(found) > limit:
        out['note'] = f'only the first {limit} are listed: narrow the search'
    if others:
        out['reserved_for_other_machines'] = others
    if why:
        out['warning'] = why
    return out


def copy(ts, args: dict) -> dict:
    """L'outil choisi, copié tel quel dans les outils du dessin ; déjà là, le même : rien n'est ajouté."""
    cam = ts._cam()
    key = args.get('key')
    hit = next(((t, source) for k, t, source in _shelf(cam)[0] if k == key), None) if isinstance(key, str) else None
    if hit is None:
        raise ToolError(f'no library tool "{key}": take a "key" from cam_library_search (search again if the library '
                        'changed since)')
    t, source = hit
    s = cam.setup()
    have = next((x for x in s.tools if _content(x) == _content(t)), None)
    out = {'copied': have is None, 'library': source, 'folder': toollib.folder_of(t), 'name': t.name, 'ref': t.ref,
           'specs': toollib.specs(t)}
    if have is None:
        ts._cam_step()
        have = cam.add_library_tool(t)
        notes = ['copied unchanged from the library, which was not modified']
    else:
        notes = ['this very tool was already in the drawing: nothing was added, use its tool_id']
    out.update(tool_id=have.id, number=have.number)
    if have.number != t.number:
        notes.append(f'its number is T{have.number} here: T{t.number} (its number in the library) is '
                     'taken in this drawing' if t.number > 0 else f'it had no number in the library: T{have.number} here')
    if not toollib.for_machine(t, s.post):
        notes.append('its sheet reserves it for other machines than the one of this drawing')
    empty = _empty(have)
    if empty:
        out['empty_in_the_library'] = empty
        notes.append('its library sheet does not give these values: do not invent them, tell the user')
    out['note'] = '; '.join(notes) + '. Tell the user which tool you chose (name, library, specs).'
    return out


def create(ts, args: dict) -> dict:
    """Un outil neuf dans le dessin seulement : ses cotes, jamais sa broche ni ses avances."""
    from .tools import _int, _num
    cam = ts._cam()
    name, kind = args.get('name'), args.get('kind')
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ToolError('"name": a text of 1 to 120 characters')
    name = ' '.join(name.split())
    if kind not in CREATED_KINDS:
        raise ToolError('"kind": one of ' + ', '.join(CREATED_KINDS) + ' (a laser source or a drawn profile is set up '
                        'by the user)')
    own = model.kind_fields(kind) or set()
    for k, field in OWN_FIELDS.items():
        if k in args and field not in own:
            raise ToolError(f'"{k}" has no meaning for a tool of kind "{kind}"')
    size = {k: _num(args, k, 0.0, positive=True) for k in ('diameter', 'cut_length')}
    for k, v in size.items():
        if v > SIZE_MAX:
            raise ToolError(f'"{k}": at most {SIZE_MAX:g} mm')
    diameter = size['diameter']
    angle, tip = _num(args, 'angle', 0.0), _num(args, 'tip', 0.0)
    corner, pitch = _num(args, 'corner_radius', 0.0), _num(args, 'pitch', 0.0)
    flutes = _int(args, 'flutes', 1, 1, 50)
    if kind == 'conique' and not 0 < angle < 180:
        raise ToolError('"angle": the full angle at the tip of a conical tool, between 0 and 180 degrees, is needed')
    if not 0 <= angle <= 180 or min(tip, corner, pitch) < 0:
        raise ToolError('"angle" is from 0 to 180 degrees; "tip", "corner_radius" and "pitch" are not negative')
    if kind == 'conique' and tip >= diameter:
        raise ToolError('"tip" must be smaller than "diameter" (the large diameter of the cone)')
    if kind in ('fraise', 'surfacage') and corner > diameter / 2 + 1e-9:
        raise ToolError('"corner_radius" cannot exceed half the diameter')
    s = cam.setup()
    if any(_plain(t.name) == _plain(name) for t in s.tools):
        raise ToolError(f'this drawing already has a tool named "{name}" (cam_tools): use it, or give another name')
    empty = [k for k in model.FILL_LABELS if not (k == 'spindle' and kind == 'couteau')]   # (un couteau ne tourne pas)
    t = model.CamTool(name=name, kind=kind, diameter=diameter, cut_length=size['cut_length'], angle=angle, tip=tip,
                      flutes=flutes, number=max([x.number for x in s.tools] + [0]) + 1, spindle=0.0, feed=0.0,
                      plunge=0.0, extra={model.TO_FILL: empty},
                      notes=tr('Créé par l’assistant : broche et avances à remplir'))
    for k, v in (('R', corner), ('pas', pitch)):
        if v:
            t.geometry[k] = v
    ts._cam_step()
    s = cam.setup()
    s.tools.append(t)
    cam.save(s)
    check = {'step_down': t.step_down, 'stepover': t.stepover}
    if 'flutes' in own and 'flutes' not in args:
        check['flutes'] = t.flutes
    out = {'tool_id': t.id, 'number': t.number, 'name': t.name, 'specs': toollib.specs(t), 'to_fill_by_the_user': empty,
           'defaults_to_check': check,
           'note': 'created in this drawing only (the library was not modified), with its spindle speed and feeds EMPTY: '
                   'tell the user to fill them in the tool sheet (CAM panel, tools of the drawing), and to check '
                   '"defaults_to_check" (the defaults of any new tool). No machine program can be written with this '
                   'tool until then; never give these values yourself.'}
    same = [x for x in _shelf(cam)[0] if kind in (x[1].kind, model.nature_of(x[1]))
            and abs(x[1].diameter - diameter) < 0.005 and abs(x[1].angle - angle) < 0.05]
    if same:                                             # il y en avait peut-être un : dit, l'utilisateur jugera
        out['similar_in_the_library'] = [_describe(*x) for x in same[:5]]
    return out


def no_speeds(s, tool_id, settings: dict) -> None:
    """Refuse une broche ou une avance donnée par l'assistant à une opération dont l'outil attend les siennes."""
    given = [k for k in SPEEDS if settings.get(k)]
    if given and model.to_fill(s.tool(tool_id)):
        raise ToolError(', '.join(f'"{k}"' for k in given) + ': the spindle speed and feeds of this tool are empty and '
                        'must be filled by the user in the tool sheet; do not give them here')
