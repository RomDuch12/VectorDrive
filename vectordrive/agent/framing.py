"""Le cadrage des demandes à l'assistant IA (demande du 05/12 : « Assistant IA : se bloque régulièrement car trop
d'éléments (dépenses pour aucun résultat) trouver un moyen de lui structurer la demande qui lui est faite ainsi que
son contexte »).

Sans aucun appel au modèle (analyse locale, gratuite) :

- `analyse(texte)` : l'intention (dessiner, modifier, question, FAO, STEP, dossiers…), l'objet visé, les cotes
  données ; `tools_without` en tire les groupes d'outils inutiles à la demande (moins de définitions envoyées à chaque
  tour) ;
- `compose` : la demande mise en forme (intention, objet, contraintes, résultat attendu, limites, puis les mots de
  l'utilisateur) avec un résumé compact du dessin et de la sélection (`doc_summary`) au lieu de tout : le détail se
  lit par les outils ;
- `shrink_result` : un résultat d'outil trop long raccourci (une liste, un texte), avec ce qui manque dit au modèle ;
- `digest` : la discussion d'avant résumée en quelques lignes quand elle devient trop longue (`agent.chat`) ;
- `estimate` : les jetons d'une requête, à peu près (3,5 caractères par jeton ; une image ≈ 1 600 jetons).

    a = analyse('Agrandis la sélection de 10 %')
    texte = compose('Agrandis la sélection de 10 %', a, doc_summary(fenetre), limits_text(conv))
"""
from __future__ import annotations

import json
import re
import unicodedata

from ..i18n import tr

#: réglages d’office (F10 › Assistant ; les autres sont dans `ui.options`) :
#: caractères au plus d’un résultat d’outil ; discussion résumée au-delà de tant de jetons
DEFAULT_RESULT_CHARS = 10000
DEFAULT_HISTORY = 20000
#: estimation : caractères par jeton ; jetons d'une image ; une chaîne plus longue sous « data » est une image
CHARS_PER_TOKEN = 3.5
IMAGE_TOKENS = 1600
_IMAGE_MIN = 2000
#: le résumé du dessin : au plus tant de calques, d'objets sélectionnés décrits, de caractères d'un texte
MAX_LAYERS = 12
MAX_SELECTED = 12
MAX_TEXT = 40
#: le résumé de la discussion : au plus tant de caractères ; d'une demande ; d'une réponse
DIGEST_CHARS = 4000
DIGEST_USER = 300
DIGEST_REPLY = 400

#: les intentions : clé → (libellé pour le modèle, groupes d'outils utiles, débuts de mots reconnus, sans accents)
INTENTS = {
    # des verbes seulement : « combien de cercles ? » est une question, pas un tracé
    'draw': ('draw new shapes', (), ('dessine', 'trace', 'ajout', 'cree', 'creer', 'draw', 'add ', 'create')),
    'edit': ('change existing objects', (), ('deplace', 'bouge', 'decale', 'tourne', 'pivote', 'rotation',
                                             'agrandi', 'redui', 'echelle', 'aligne', 'centre', 'supprime', 'efface',
                                             'retire', 'combine', 'unis', 'reunis', 'soustrai', 'difference',
                                             'intersect',
                                             'decoupe', 'lisse', 'arrondi', 'miroir', 'symetri', 'offset', 'modifie',
                                             'change', 'corrige', 'remplace', 'poinconne', 'transforme', 'converti',
                                             'epaissi', 'perfore', 'dupliqu', 'convert', 'move', 'rotate', 'scale',
                                             'delete', 'align', 'mirror', 'smooth')),
    'question': ('answer a question (change nothing unless asked)', (),
                 ('combien', 'quel', 'pourquoi', 'comment', 'explique', 'decri', 'liste', 'mesure', 'est-ce',
                  'what', 'how', 'why', 'which', 'describe', 'explain')),
    'cam': ('prepare CAM (machine, operations, computation, program)', ('cam',),
            ('fao', 'usin', 'operation', 'parcours', 'fraise', 'fraisage', 'gravure', 'grave', 'poche', 'contourn',
             'perc', 'machine', 'programme', 'gcode', 'g-code', 'laser', 'datron', 'cam', 'toolpath', 'mill',
             'outil', 'foret', 'bibliotheque', 'profondeur', 'passe', 'vitesse', 'avance', 'engrav', 'pocket', 'drill')),
    'step': ('make a STEP part', ('step',), ('step', '3d', 'piece', 'extru', 'vis ', 'ecrou', 'rondelle',
                                             'catalogue', 'assemblage', 'solide', 'screw', 'nut', 'washer', 'part')),
    'folders': ('look in the indexed folders', ('folders',), ('dossier', 'fichier', 'semblable', 'similaire',
                                                              'ressemblant', 'index', 'folder', 'file', 'similar')),
    'scripts': ('use shape scripts', ('scripts',), ('script', 'vbscript', 'macro')),
    'copies': ('save a copy of the drawing', ('copies',), ('copie', 'enregistre', 'sauvegarde', 'copy', 'save')),
    'memory': ('use the memory', ('memory',), ('memoire', 'retiens', 'souviens', 'rappelle', 'memory', 'remember')),
    'commands': ('run application commands', ('commands',), ('commande', 'ruban', 'menu', 'command', 'ribbon')),
}
#: les groupes d'outils qu'une demande sans rapport n'emporte pas (la mémoire et les commandes, petites, restent)
OPTIONAL_GROUPS = ('cam', 'step', 'folders', 'scripts', 'copies')
#: le résultat attendu, selon l'intention principale (la première trouvée dans cet ordre)
EXPECTED = (('cam', 'CAM set up or computed as asked (the program written only if asked: cam_write_program); '
                    'report the operations'),
            ('step', 'a STEP file in your folder, read back'),
            ('folders', 'the paths of the matching drawings (the user opens them)'),
            ('edit', 'the drawing changed as asked; then a short report with the main dimensions'),
            ('draw', 'the drawing changed as asked; then a short report with the main dimensions'),
            ('question', 'an answer in words; change nothing'))
_SELECTION_WORDS = ('selection', 'selectionne', 'ces objets', 'cet objet', 'ceux-ci', 'celui-ci', 'celle-ci', 'ca ',
                    'this', 'these', 'selected')
_ALL_WORDS = ('tout', 'tous', 'toutes', 'all ', 'everything')
_NUM = r'\d+(?:[.,]\d+)?'
_CONSTRAINT = re.compile(rf'{_NUM}\s*[x×]\s*{_NUM}(?:\s*(?:mm|cm))?|{_NUM}\s*(?:mm|cm|m\b|°|%|degr\w*|pt\b)',
                         re.IGNORECASE)
_USER = re.compile(r'<user>\n(.*?)\n</user>', re.DOTALL)
#: le début d'une de nos balises, dans un texte qui n'est pas de nous
_TAG = re.compile(r'<(?=\s*/?\s*(?:request|drawing|limits|user|memory|earlier_conversation)\b)', re.IGNORECASE)


def inert(text) -> str:
    """Un texte venu d'un dessin, d'un fichier ou de la mémoire, sans aucune de nos balises (« < » y devient « ‹ ») : il
    ne ferme pas son cadre et ne se fait jamais passer pour les mots de l'utilisateur (26/12)."""
    return _TAG.sub('‹', str(text or ''))


def plain(text: str) -> str:
    """Le texte en minuscules, sans accents, espacé en fin (les débuts de mots suivis d'une espace se trouvent)."""
    t = unicodedata.normalize('NFD', str(text or '').lower())
    return ''.join(c for c in t if not unicodedata.combining(c)).replace('’', "'") + ' '


def _has(low: str, stem: str) -> bool:
    return re.search(r'(?<![a-z0-9])' + re.escape(stem), low) is not None


def analyse(text: str, selection: int = 0) -> dict:
    """L'analyse locale d'une demande : 'intents' (clés de `INTENTS`, dans l'ordre), 'groups' (groupes d'outils
    demandés), 'constraints' (cotes données), 'target' ('selection', 'all', 'words'), 'question' (vrai : une
    question). `selection` : le nombre d'objets sélectionnés."""
    low = plain(text)
    intents = [k for k, (_l, _g, words) in INTENTS.items() if any(_has(low, w) for w in words)]
    if '?' in str(text or '') and 'question' not in intents:
        intents.append('question')
    groups = sorted({g for k in intents for g in INTENTS[k][1]})
    constraints = list(dict.fromkeys(m.group(0).strip() for m in _CONSTRAINT.finditer(str(text or ''))))[:8]
    if selection and any(_has(low, w) for w in _SELECTION_WORDS):
        target = 'selection'
    elif any(_has(low, w) for w in _ALL_WORDS):
        target = 'all'
    elif selection:
        target = 'selection?'
    else:
        target = 'words'
    return {'intents': intents, 'groups': groups, 'constraints': constraints, 'target': target,
            'question': intents == ['question'], 'selection': int(selection or 0)}


def tools_without(analysis, without=()) -> tuple:
    """Les groupes d'outils retirés pour cette demande : ceux des réglages (`without`), et, si l'intention est
    reconnue, les groupes facultatifs qu'elle ne demande pas. Rien de reconnu : seulement ceux des réglages (le modèle
    garde tout ce qui est permis)."""
    out = set(without or ())
    if analysis and analysis.get('intents'):
        want = set(analysis.get('groups', ()))
        if 'cam' in want:                                # le programme écrit (`cam_write_program`) : un fichier, comme
            want.add('copies')                           # les copies — gardées pour une demande de FAO (les réglages
        out |= {g for g in OPTIONAL_GROUPS if g not in want}    # et un bouton IA les retirent toujours)
    return tuple(sorted(out))


def _box(bb) -> str:
    if not bb:
        return '-'
    return '[' + ', '.join(f'{float(v):.1f}' for v in bb) + ']'


def _kind(it) -> str:
    from ..core.document import Group, Image, Shape, Text
    return ('text' if isinstance(it, Text) else 'group' if isinstance(it, Group) else 'image'
            if isinstance(it, Image) else 'shape' if isinstance(it, Shape) else type(it).__name__.lower())


def doc_summary(win, max_chars: int = 1500) -> str:
    """Le dessin ouvert en quelques lignes : objets par type, calques, plaque, boîte, sélection (les premiers objets
    sélectionnés décrits) ; au plus `max_chars` caractères."""
    canvas = getattr(win, 'canvas', None)
    doc = getattr(canvas, 'doc', None)
    if doc is None:
        return 'no drawing open'
    counts: dict = {}
    for L in doc.layers:
        for it in L.items:
            k = _kind(it)
            counts[k] = counts.get(k, 0) + 1
    total = sum(counts.values())
    kinds = ', '.join(f'{k}s {n}' for k, n in sorted(counts.items(), key=lambda x: -x[1]))
    active = getattr(doc, 'active_layer', None)
    layers = []
    for L in doc.layers[:MAX_LAYERS]:
        flags = ''.join((' [active]' if L is active else '', ' [hidden]' if not L.visible else '',
                         ' [locked]' if L.locked else ''))
        name = ' '.join(str(L.name).splitlines())        # sur une ligne, sinon tel quel (les outils le comparent)
        layers.append(f'"{name}" {len(L.items)}{flags}')
    if len(doc.layers) > MAX_LAYERS:
        layers.append(f'… {len(doc.layers) - MAX_LAYERS} more')
    lines = [f'objects: {total}' + (f' ({kinds})' if kinds else '') + f'; layers ({len(doc.layers)}): '
             + ', '.join(layers)]
    plate = getattr(doc, 'plate', None)
    if plate is not None:
        lines.append(f'plate: {float(plate.width):.1f} × {float(plate.height):.1f} mm, lower-left corner at '
                     f'({float(plate.x):.1f}, {float(plate.y):.1f})')
    try:
        lines.append('drawing box [x0, y0, x1, y1]: ' + _box(doc.bbox()))
    except Exception:                                    # noqa: BLE001 — un résumé, jamais une panne
        pass
    sel = list(getattr(canvas, 'selection', []) or [])
    if sel:
        parts = []
        for it in sel[:MAX_SELECTED]:
            d = f'{it.id} ({_kind(it)}'
            text = getattr(it, 'text', None)
            if isinstance(text, str) and text:
                t = ' '.join(text.split())
                d += ' "' + (t[:MAX_TEXT] + '…' if len(t) > MAX_TEXT else t) + '"'
            try:
                d += ', box ' + _box(it.bbox())
            except Exception:                            # noqa: BLE001
                pass
            parts.append(d + ')')
        more = f'; … {len(sel) - MAX_SELECTED} more (get_document)' if len(sel) > MAX_SELECTED else ''
        lines.append(f'selection ({len(sel)}): ' + '; '.join(parts) + more)
    else:
        lines.append('selection: none')
    out = '\n'.join(lines)
    return out if len(out) <= max_chars else out[:max_chars - 1] + '…'


def doc_signature(win) -> tuple:
    """Une empreinte légère du dessin et de la sélection : le résumé n'est redonné que s'il a changé."""
    canvas = getattr(win, 'canvas', None)
    doc = getattr(canvas, 'doc', None)
    if doc is None:
        return ()
    try:
        box = tuple(round(float(v), 2) for v in (doc.bbox() or ()))
    except Exception:                                    # noqa: BLE001
        box = ()
    return (id(doc), tuple((L.name, len(L.items)) for L in doc.layers), box,
            tuple(it.id for it in getattr(canvas, 'selection', []) or []))


def limits_text(conv) -> str:
    """Les limites de la demande, dites au modèle : tours, budget, résultats raccourcis."""
    parts = [f'at most {int(getattr(conv, "max_steps", 0) or 0)} model turns']
    budget = int(getattr(conv, 'budget', 0) or 0)
    if budget > 0:
        parts.append(f'about {budget} tokens')
    return ('This request: ' + ', '.join(parts) + '. The drawing above is a summary: read only the details you need '
            '(get_object with max_points, list_objects with layer or limit, read_documentation with query); long '
            'tool results are shortened. Do the task in few steps, then stop and report.')


_TARGETS = {'selection': 'the selection ({n} object(s))',
            'selection?': 'probably the selection ({n} object(s)), unless the words say otherwise',
            'all': 'the whole drawing', 'words': 'as described in the words below'}


def compose(text: str, analysis: dict, summary: str, limits: str = '') -> str:
    """La demande mise en forme pour le modèle : <request> (intention, objet, contraintes, résultat attendu),
    <drawing> (le résumé), <limits>, puis <user> (les mots de l'utilisateur, tels quels)."""
    a = analysis or {}
    intents = a.get('intents') or []
    intent = '; '.join(INTENTS[k][0] for k in intents) if intents else 'not recognised: follow the words'
    expected = next((e for k, e in EXPECTED if k in intents), 'what the words ask, then a short report')
    lines = ['<request>', f'intent: {intent}',
             'target: ' + _TARGETS.get(a.get('target', 'words'), _TARGETS['words']).format(n=a.get('selection', 0))]
    if a.get('constraints'):
        lines.append('values given: ' + ', '.join(a['constraints']))
    lines += [f'expected result: {expected}', '</request>']
    if summary:
        lines += ['<drawing>', inert(summary), '</drawing>']
    if limits:
        lines += ['<limits>', limits, '</limits>']
    lines += ['<user>', str(text or ''), '</user>', 'Reply in the language of the words in <user>.']
    return '\n'.join(lines)


def user_words(text: str) -> str:
    """Les mots de l'utilisateur d'une demande mise en forme (`compose`), sinon le texte tel quel."""
    m = _USER.search(str(text or ''))
    return m.group(1) if m else str(text or '')


# --- les estimations ------------------------------------------------------------------------------------------
def estimate(obj) -> int:
    """Les jetons d'un contenu (consignes, outils, messages ; objets du SDK compris), à peu près."""
    chars, images = 0, 0
    stack = [obj]
    seen = 0
    while stack:
        o = stack.pop()
        seen += 1
        if seen > 2000000:                               # jamais une boucle sans fin sur un objet étrange
            break
        if isinstance(o, str):
            chars += len(o)
        elif isinstance(o, dict):
            for k, v in o.items():
                if k in ('data', 'image_url') and isinstance(v, str) and len(v) >= _IMAGE_MIN:
                    images += 1
                    continue
                chars += len(str(k)) + 4
                stack.append(v)
        elif isinstance(o, (list, tuple)):
            chars += 2
            stack.extend(o)
        elif o is None or isinstance(o, (bool, int, float)):
            chars += 4
        else:
            dump = getattr(o, 'model_dump', None)
            if callable(dump):
                try:
                    stack.append(dump())
                    continue
                except Exception:                        # noqa: BLE001
                    pass
            stack.append(dict(vars(o)) if hasattr(o, '__dict__') else str(o))
    return int(chars / CHARS_PER_TOKEN) + images * IMAGE_TOKENS


def _candidates(o, path: tuple, out: list) -> None:
    """Les morceaux raccourcissables d'un JSON : (taille, profondeur, chemin) des listes de plus d'un élément et des
    longs textes."""
    if isinstance(o, dict):
        for k, v in o.items():
            _candidates(v, path + (k,), out)
    elif isinstance(o, list):
        if len(o) > 1:
            out.append((len(json.dumps(o, ensure_ascii=False)), len(path), path))
        for i, v in enumerate(o):
            _candidates(v, path + (i,), out)
    elif isinstance(o, str) and len(o) > 200:
        out.append((len(o), len(path), path))


def _largest(data):
    """Le chemin du plus gros morceau raccourcissable (à 10 % près, le plus profond : les points d'un contour plutôt
    que la liste des contours) ; None s'il n'y en a pas."""
    found: list = []
    _candidates(data, (), found)
    if not found:
        return None
    top = max(s for s, _d, _p in found)
    return max((c for c in found if c[0] >= 0.9 * top), key=lambda c: (c[1], c[0]))[2]


def _get(o, path):
    for k in path:
        o = o[k]
    return o


def _set(o, path, v):
    if not path:
        return v
    _get(o, path[:-1])[path[-1]] = v
    return o


def shrink_result(text: str, limit: int) -> str:
    """Un résultat d'outil d'au plus `limit` caractères (à peu près) : un JSON garde sa forme — sa plus grosse liste
    ou son plus long texte raccourci, autant de fois qu'il faut, « _shortened » dit quoi au modèle ; sinon le texte
    coupé, la fin dite."""
    text = str(text or '')
    if limit <= 0 or len(text) <= limit:
        return text
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, (dict, list)):
        notes: dict = {}
        out = text
        for _i in range(80):
            if len(out) <= limit:
                break
            path = _largest(data)
            if path is None:
                break
            part = _get(data, path)
            name = '.'.join(str(k) for k in path) or 'result'
            total = notes.get(name, (0, len(part), ''))[1]
            if isinstance(part, list):
                keep = len(part) // 2 if len(part) > 3 else len(part) - 1
                data = _set(data, path, part[:keep])
                notes[name] = (keep, total, 'items')
            else:
                keep = max(100, int(len(part) * 0.6))
                data = _set(data, path, part[:keep] + ' […]')
                notes[name] = (keep, total, 'characters')
            out = json.dumps(data, ensure_ascii=False)
        if notes:
            said = ('shortened by VectorDrive to keep the conversation short: ' + '; '.join(
                f'{n}: {k} of {t} {u} kept' for n, (k, t, u) in notes.items())
                + '. Ask for less at once (layer, limit, ids, query, max_points) if you need the rest.')
            if isinstance(data, dict):
                data['_shortened'] = said
                out = json.dumps(data, ensure_ascii=False)
            else:
                out += f'\n[{said}]'
        if len(out) <= limit + 600:
            return out
        text = out
    return (text[:limit] + f'\n[shortened by VectorDrive: {limit} of {len(text)} characters shown; ask for a '
            f'smaller part (layer, limit, ids, query, max_points) if you need the rest]')


# --- le résumé de la discussion ----------------------------------------------------------------------------------
def _cut(text: str, n: int) -> str:
    t = ' '.join(str(text or '').split())
    return t if len(t) <= n else t[:n - 1] + '…'


def digest(log, max_chars: int = DIGEST_CHARS) -> str:
    """La discussion d'avant en quelques lignes, d'après son journal (`agent.chat.Conversation.log` : ('user',
    texte), ('assistant', texte), ('tool', nom, erreur), ('summary', texte)) : chaque demande, les outils appelés, la
    réponse — les plus récentes d'abord gardées si la place manque."""
    blocks, cur, older = [], None, ''
    for e in log or ():
        kind = e[0]
        if kind == 'summary':
            older = e[1]
        elif kind == 'user':
            cur = {'user': _cut(user_words(e[1]), DIGEST_USER), 'tools': {}, 'errors': 0, 'reply': ''}
            blocks.append(cur)
        elif cur is None:
            continue
        elif kind == 'tool':
            cur['tools'][e[1]] = cur['tools'].get(e[1], 0) + 1
            cur['errors'] += 1 if len(e) > 2 and e[2] else 0
        elif kind == 'assistant':
            cur['reply'] = _cut((cur['reply'] + ' ' + str(e[1])).strip(), DIGEST_REPLY)
    rendered = []
    for b in blocks:
        lines = [f'- user: {b["user"]}']
        if b['tools']:
            t = ', '.join(n + (f' ×{c}' if c > 1 else '') for n, c in b['tools'].items())
            lines.append(f'  tools used: {t}' + (f' ({b["errors"]} refused)' if b['errors'] else ''))
        if b['reply']:
            lines.append(f'  you answered: {b["reply"]}')
        rendered.append('\n'.join(lines))
    head = ('<earlier_conversation>\nSummary made by VectorDrive to keep the conversation short (the details are no '
            'longer available: read the drawing again if you need them):')
    tail = '</earlier_conversation>'
    room = max_chars - len(head) - len(tail) - 4
    kept = []
    for r in reversed(rendered):                         # les plus récentes d'abord
        if len(r) + 1 > room:
            break
        kept.insert(0, r)
        room -= len(r) + 1
    skipped = len(rendered) - len(kept)
    body = []
    if older and room > 200:
        body.append(_cut(older.replace('<earlier_conversation>', '').replace('</earlier_conversation>', ''),
                         min(room - 50, 1200)))
    if skipped:
        body.append(f'- … {skipped} earlier request(s) left out')
    return '\n'.join([head] + body + kept + [tail])


def describe(analysis, cut=()) -> str:
    """La demande comprise, en clair pour le panneau (traduite)."""
    a = analysis or {}
    names = {'draw': tr('dessiner'), 'edit': tr('modifier'), 'question': tr('question'), 'cam': tr('FAO'),
             'step': tr('pièce STEP'), 'folders': tr('dossiers'), 'scripts': tr('scripts'), 'copies': tr('copie'),
             'memory': tr('mémoire'), 'commands': tr('commandes')}
    parts = [', '.join(names[k] for k in a.get('intents') or ()) or tr('intention non reconnue')]
    n = a.get('selection', 0)
    if a.get('target') in ('selection', 'selection?'):
        parts.append(tr('la sélection ({0})').format(n))
    elif a.get('target') == 'all':
        parts.append(tr('tout le dessin'))
    if a.get('constraints'):
        parts.append(', '.join(a['constraints']))
    off = [g for g in OPTIONAL_GROUPS if g in set(cut or ())]
    if off:
        groups = {'cam': tr('FAO'), 'step': tr('STEP'), 'folders': tr('dossiers'), 'scripts': tr('scripts'),
                  'copies': tr('copies')}
        parts.append(tr('outils laissés : {0}').format(', '.join(groups[g] for g in off)))
    return ' · '.join(parts)
