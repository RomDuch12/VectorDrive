"""Vérification avant l'écriture du programme machine, reprise de TauDrive
(même auteur).

Le dernier moment où une erreur ne coûte rien : après, elle coûte une
plaque ou une pièce. Le récapitulatif rassemble ce qu'on vérifierait à la
main quand on n'est pas pressé — et c'est pressé qu'on se trompe. Il ne
bloque rien : il montre, et signale ce qui mérite un regard ; la décision
reste à l'opérateur, qui voit la matière et la pièce.
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field

BLOQUANT, ATTENTION, INFO = 'bloquant', 'attention', 'info'
_RANK = {BLOQUANT: 0, ATTENTION: 1, INFO: 2}
#: au-delà, un travail est « long » (s)
LONG_JOB_S = 3600.0


@dataclass
class Report:
    paths: int = 0
    operations: int = 0
    disabled: int = 0
    feed_mm: float = 0.0
    rapid_mm: float = 0.0
    duration_s: float = 0.0
    tool_changes: int = 0
    #: (numéro, nom, nature) des outils employés, dans l'ordre
    tools: list = field(default_factory=list)
    extent: tuple | None = None                     # (x0, y0, x1, y1) des parcours
    zero: str = ''                                  # où tombe le zéro du programme sur la plaque (vide : non dit)
    #: (niveau, texte), le plus grave d'abord
    notes: list = field(default_factory=list)
    #: rapides suspects (`cam.rapid_check.Issue`) ; textes de ceux qui bloquent la sortie (réglage F10)
    rapids: list = field(default_factory=list)
    locked: list = field(default_factory=list)

    def blocking(self) -> list[str]:
        return [t for lv, t in self.notes if lv == BLOQUANT]


def _extent(tp):
    from . import post_native
    b = post_native.box(tp.moves, True, cuts=True)
    if b:
        return b[0], b[1], b[3], b[4]
    xs = [m.x for m in tp.moves if m.kind != 'rapid']
    ys = [m.y for m in tp.moves if m.kind != 'rapid']
    from .model import arc_bulge
    for a, m in zip(tp.moves, tp.moves[1:]):             # un arc déborde de ses deux bouts
        if m.is_arc:
            for x, y in arc_bulge((a.x, a.y, a.z), m):
                xs.append(x)
                ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


#: instructions qui arrêtent la machine et attendent l'opérateur
STOPS = ('retournement', 'question')


class _Loose:
    """Parcours sans opération (TypeEdit, programme relu), vu comme une
    opération de la prise du dessin."""
    id, kind, instruction, enabled, setup_face, body3d, model_path = '', 'parcours', '', True, '', -1, ''

    def __init__(self, tp):
        self.name = tp.name or 'parcours'


def setup_changes(doc, setup, toolpaths) -> list:
    """Passages d'une prise à une autre sans arrêt entre les deux
    (`STOPS`) : [(niveau, texte)] — autre face vers l'outil : la pièce doit
    être retournée (bloquant) ; autre corps seul : il est peut-être tenu à
    côté, à regarder."""
    out = []
    for o, k, prev, before, weak, turned in _changes(doc, setup, toolpaths):
        name = before.name or before.kind
        if turned and weak:
            out.append((ATTENTION, f'« {o.name or o.kind} » usine la pièce tournée autrement que « {name} », avec '
                                   'seulement une question entre les deux : si elle ne demande pas de retourner la '
                                   'pièce, la machine enchaînerait sans — mettre plutôt une instruction '
                                   '« Retournement de la pièce ».'))
        elif turned and isinstance(o, _Loose):
            out.append((BLOQUANT, f'Le parcours « {o.name} » (sans opération : prise du dessin) vient après « {name} », '
                                  'sur la pièce tournée autrement, sans arrêt entre les deux : la machine '
                                  'l\'usinerait sur la pièce retournée — le remettre dans la liste avant le '
                                  'retournement, ou ajouter à la main un arrêt « Retournement de la pièce » juste '
                                  'avant lui.'))
        elif turned and isinstance(before, _Loose):
            out.append((BLOQUANT, f'« {o.name or o.kind} » usine la pièce tournée autrement que le parcours « {name} » '
                                  '(sans opération : prise du dessin), sans arrêt entre les deux : la machine '
                                  f'enchaînerait sans la retourner — si « {name} » vient après un retournement, le '
                                  'remettre dans la liste avant lui ; sinon, ajouter un arrêt « Retournement de la '
                                  f'pièce » avant « {o.name or o.kind} » (bouton « Ajouter les arrêts » s\'il est '
                                  'proposé, sinon à la main).'))
        elif turned:
            out.append((BLOQUANT, f'« {o.name or o.kind} » usine la pièce tournée autrement que « {name} », sans '
                                  'arrêt entre les deux : la machine enchaînerait sans la retourner — ajouter une '
                                  'instruction « Retournement de la pièce » avant (bouton « Ajouter les arrêts » ; '
                                  'parcours déplacés à la main : les remettre dans l\'ordre des opérations).'))
        elif weak:
            continue                                     # autre corps seul, après une question : laissé
        else:
            out.append((ATTENTION, f'« {o.name or o.kind} » usine un autre corps seul que « {name} », sans arrêt '
                                   'entre les deux : s\'il doit être posé ou repris, ajouter une instruction '
                                   '« Retournement de la pièce » avant.'))
    return out


def _changes(doc, setup, toolpaths, loose: bool = True):
    """(opération, sa prise, prise d'avant, opération d'avant, faible,
    tournée) à chaque passage d'une prise à une autre sans « Retournement »
    entre les deux — faible : seulement une question (elle arrête la
    machine, mais ne dit pas de retourner la pièce) ; tournée : autre face
    vers l'outil, aussi pour un corps positionné à part (sa face propre
    quand la prise n'en dit pas d'autre) — dans l'ordre des parcours écrits
    (`toolpaths` : cochés, déplacés, instructions comprises), pas celui des
    opérations ; `loose` : les parcours sans opération comptent (prise du
    dessin, `_Loose`)."""
    from ..core import workspace
    ops = {o.id: o for o in setup.operations}
    prev, stop, asked = None, False, False
    for tp in toolpaths:
        o = ops.get(tp.op_id)
        if o is None and loose and not tp.op_id:
            o = _Loose(tp)
        if o is None or not o.enabled:
            continue
        if o.kind == 'instruction':
            stop = stop or o.instruction == 'retournement'
            asked = asked or o.instruction in STOPS
            continue
        if not (tp.moves or tp.cycles):                   # perçages : cycles seulement
            continue
        k = workspace.op_setup(o, doc)
        if prev is not None and k != prev[0] and not stop:
            yield o, k, prev[0], prev[1], asked, _turned(doc, o, prev[1])
        prev, stop, asked = (k, o), False, False


def _turned(doc, o, before) -> bool:
    """`o` usine-t-il la pièce avec une autre face vers l'outil que
    `before` — face réelle (corps positionné à part : sa face propre) ; entre
    deux fichiers différents, la face de leur prise ?"""
    from . import mill3d
    from ..core import workspace
    if mill3d.model_path(doc, o) != mill3d.model_path(doc, before):
        return workspace.op_setup(o, doc)[0] != workspace.op_setup(before, doc)[0]
    return workspace.pose_face(o, doc) != workspace.pose_face(before, doc)


def add_stops(doc, setup, toolpaths) -> list:
    """Instruction « Retournement de la pièce » (broche coupée, parking,
    attente de l'opérateur) ajoutée quand une opération usine la pièce
    tournée autrement que celle d'avant sans arrêt entre les deux — après la
    dernière opération de la prise d'avant, même décochée, désactivée ou
    vide (cochée plus tard, elle ne se retrouve pas derrière l'arrêt), mais
    avant un palpage ou un message de la prise suivante ; un autre corps
    seul, sur la même face, est laissé (il peut être tenu à côté). Dans
    l'ordre des opérations (celui où les parcours sont remis une fois les
    arrêts calculés). L'arrêt garde la prise qu'il annonce (`stop_notes`).
    Rend les instructions ajoutées."""
    from .auto3d import pose_text
    from .model import Operation
    from ..core import placement3d as P3
    from ..core import workspace
    from ..i18n import tr
    order = {o.id: i for i, o in enumerate(setup.operations)}
    ranked = sorted(toolpaths, key=lambda t: order.get(t.op_id, len(order)))
    added, done = [], set()
    for o, k, prev, before, weak, turned in list(_changes(doc, setup, ranked, loose=False)):
        if not turned or weak or o.id in done:          # une question à sa place : l'opérateur l'a voulue
            continue
        done.add(o.id)
        who = tr('le corps {0}').format(k[1] + 1) if k[1] >= 0 else tr('la pièce')
        side = k[0] or (workspace.pose_face(o, doc) if P3.body_of(doc, k[1]) is not None else '')
        text = pose_text(who, side)                      # corps positionné à part : sa pose, pas « comme le dessin »
        stop = Operation(name=text, kind='instruction', instruction='retournement',     # pose annoncée gardée :
                         params={'message': text, 'park': True, 'setup': [side, k[1]]}, tool_id='')   # stop_notes
        ops = setup.operations
        at = ops.index(before)
        for i in range(at + 1, ops.index(o)):            # après la dernière de la pose d'avant (autre corps non
            q = ops[i]                                   # positionné à part, même face : même pose)
            if q.kind == 'instruction':
                continue
            g = workspace.op_setup(q, doc)
            if g == prev or (P3.body_of(doc, g[1]) is None and not _turned(doc, q, before)):
                at = i
        ops.insert(at + 1, stop)
        added.append(stop)
    return added


def _announced(o):
    """Prise (face telle que posée, corps) qu'annonce un arrêt posé par
    `add_stops`, ou None (arrêt fait à la main, autre instruction)."""
    v = (o.params if isinstance(o.params, dict) else {}).get('setup')
    try:
        return str(v[0] or ''), int(v[1])
    except (TypeError, ValueError, IndexError, KeyError, OverflowError):
        return None


def stop_notes(doc, setup, toolpaths) -> list:
    """[(niveau, texte)] des arrêts qui annoncent une prise (`add_stops`)
    suivis, dans l'ordre des parcours écrits, d'une opération d'une autre
    prise : l'opérateur poserait la pièce comme annoncé et la machine
    usinerait autre chose (opération de la prise d'avant cochée ou réactivée
    derrière l'arrêt, opération déplacée, parcours sans opération — prise du
    dessin) ; un autre corps seul : à regarder. Un « Retournement » fait à la
    main après lui pose la pièce autrement (plus rien n'est dit) ; une
    question (« Continuer ? ») ne change pas la pose annoncée."""
    from . import mill3d
    from ..core import workspace
    ops = {o.id: o for o in setup.operations}
    out, pending = [], None
    for tp in toolpaths:
        o = ops.get(tp.op_id)
        if o is None and not tp.op_id:
            o = _Loose(tp)
        if o is None or not o.enabled:
            continue
        if o.kind == 'instruction':
            want = _announced(o) if o.instruction in STOPS else None
            if want is not None:
                pending = (o, want)
            elif o.instruction == 'retournement':
                pending = None
            continue
        if not (tp.moves or tp.cycles):
            continue
        if pending is not None:
            stop, (face, body) = pending
            if face:                                       # face du dessin d'aujourd'hui : ''
                face = workspace.norm_face(doc, face, mill3d.model_path(doc, o), body)
            k = workspace.op_setup(o, doc)
            name, said = o.name or o.kind, stop.name or stop.instruction
            want = face or workspace.drawing_face(doc, mill3d.model_path(doc, o) or None, body)
            if workspace.pose_face(o, doc) != want:      # face réelle (corps positionné à part : la sienne)
                out.append((BLOQUANT, f'L\'arrêt « {said} » annonce une autre prise que celle de « {name} », qui '
                                      f'le suit : l\'opérateur poserait la pièce comme annoncé et la machine '
                                      f'usinerait « {name} » sur la pièce mal posée — mettre l\'arrêt juste avant '
                                      'la première opération de sa prise (ou le supprimer, puis « Ajouter les '
                                      'arrêts »), puis recalculer les parcours.'))
            elif k[1] != body:
                out.append((ATTENTION, f'L\'arrêt « {said} » annonce un autre corps que celui de « {name} », qui '
                                       'le suit : à regarder (corps tenu à côté ?).'))
        pending = None
    return out


def surface_notes(doc, setup) -> list:
    """[(niveau, texte)] des surfaces posées : calque qui a perdu sa pose
    (bloquant s'il a du contenu), opération rattachée à une surface disparue."""
    from ..core import surface2d
    out = []
    for L in surface2d.lost(doc):
        if any(not surface2d.is_outline(it) for it in L.items):
            out.append((BLOQUANT, f'Le calque « {L.name} » a le contour d\'une surface posée mais n\'est pas (ou '
                                  'plus) une surface posée — document enregistré par la version 0.523.0 à 0.527.0, '
                                  'ou contour copié hors de sa surface : son contenu serait usiné sur la prise du '
                                  'dessin, à Z 0 (modèle de dessin : sans sa pièce 3D). Refaire la pose (vue 3D, '
                                  'Utiliser ▸ Poser sur une surface 2D) et '
                                  'y remettre le contenu, ou supprimer ce contour.'))
    from ..io import model3d
    alone = []
    for L in doc.layers:
        d = surface2d.of_layer(L)
        if d is None or not d.get('path') or not any(not surface2d.is_outline(it) for it in L.items):
            continue
        if surface2d.placement_of(doc, d) is None:
            src = model3d.source_of(doc)
            if src is None:
                alone.append(L.name)
            elif model3d.same_name(src, d['path']):
                out.append((ATTENTION, f'La surface « {L.name} » n\'a pas pu être rapportée à la pièce du dessin ({src}) '
                                       ': pièce illisible ? Son contenu reste où il était, même si la pièce a été '
                                       'placée autrement depuis — vérifier sa place (vue 3D).'))
            else:
                out.append((ATTENTION, f'La surface « {L.name} » a été posée sur une autre pièce que celle du dessin '
                                       f'({d["path"]}) : son contenu reste où il était, même si la pièce a été placée '
                                       'autrement depuis — vérifier sa place (vue 3D).'))
        elif surface2d.other_part(doc, d):
            out.append((ATTENTION, f'La surface « {L.name} » a été posée sur {d["path"]} ; elle est rapportée à la '
                                   f'pièce du dessin {surface2d.part_of(doc, d)}, qui n\'a pas le même contenu : '
                                   'vérifier que c\'est la même pièce (révision, placement).'))
    if alone:
        out.append((ATTENTION, 'Pièce 3D du dessin introuvable : les surfaces posées '
                               + ', '.join(f'« {n} »' for n in alone) + ' restent où elles étaient, même si la pièce a '
                               'été placée autrement depuis.'))
    for o in setup.operations:
        if o.enabled and surface2d.orphaned(doc, o):
            out.append((ATTENTION, f'« {o.name or o.kind} » est rattachée à une surface posée qui n\'existe plus : '
                                   'elle n\'usine rien (la supprimer, ou annuler la suppression de la surface).'))
    return out


def half_notes(doc, setup, paths, linked=None) -> list:
    """Les ensembles liés à moitié actifs (`linked_sets.half_active` : `paths`, les parcours de la liste ;
    `linked` : le réglage de la place), un texte chacun (`linked_sets.half_text`)."""
    from . import linked_sets
    return [linked_sets.half_text(g) for g in linked_sets.half_active(setup, paths, doc=doc, **(linked or {}))]


def empty_speeds(setup, toolpaths) -> list:
    """Outils créés par l'assistant, vitesses encore vides (`model.unfilled`) : bloquant (24/12)."""
    from .model import unfilled
    return ['BLOQUANT : ' + t for t in unfilled(setup, toolpaths)]


def unset_lasers(setup, toolpaths) -> list:
    """Lasers créés d'office et jamais réglés (`model.to_set`), employés par ces parcours : bloquant. Lu dans l'outil,
    pas dans le parcours : l'outil réglé, l'avertissement part sans recalcul (15/12)."""
    from .model import TO_SET_NOTE, to_set
    tools = [setup.tool(i) for i in dict.fromkeys(tp.tool_id for tp in toolpaths if tp.moves or tp.cycles)]
    return [f'BLOQUANT : {TO_SET_NOTE} — « {t.name} » : validez la fiche de l’outil ou le formulaire de '
            'l’opération, ou choisissez un process.' for t in tools if to_set(t)]


def laser_entries(setup, toolpaths) -> list:
    """Deux lasers de ces parcours à la même entrée du magasin, aux durées d'impulsion différentes : bloquant — la
    machine n'a qu'une durée par entrée, un des usages graverait avec celle de l'autre (17/12)."""
    pulses: dict = {}
    for i in dict.fromkeys(tp.tool_id for tp in toolpaths if tp.moves or tp.cycles):
        t = setup.tool(i)
        if t is not None and t.kind == 'laser' and t.number > 0:
            pulses.setdefault(t.number, set()).add(t.pulse)
    return [f'BLOQUANT : l’entrée n° {n} du magasin laser est appelée avec {len(p)} durées d’impulsion '
            f'({" et ".join(str(x) for x in sorted(p))} ns) ; la machine n’en a qu’une par entrée — donnez à chaque '
            'outil son entrée (fiche de l’outil, « Entrée du magasin laser (T) »).'
            for n, p in sorted(pulses.items()) if len(p) > 1]


#: natures qui n'usinent pas les objets qu'elles gardent en mémoire : une consigne, un texte gravé par la machine
NO_ITEMS = ('instruction', 'texte_machine')


def to_pick_again(doc, setup, toolpaths, all_paths=None) -> list:
    """[(niveau, début, texte)] des opérations actives dont des objets choisis ne sont plus dans le dessin (19/12) :
    supprimés, ou fondus avec d'autres qu'elles ne visaient pas. BLOQUANT si elles n'usinent plus rien ; `début` : celui
    de l'avis « ne produit aucun parcours », pour ne pas le dire deux fois."""
    from ..core.document import Group
    from .external import is_external
    from .mill3d import KINDS
    ops = [o for o in setup.operations if o.enabled and o.items and o.kind not in KINDS
           and o.kind not in ('instruction', 'texte_machine') and not is_external(o)]
    if not ops:
        return []
    have, todo = set(), [it for layer in doc.layers for it in layer.items]
    while todo:
        it = todo.pop()
        have.add(it.id)
        if isinstance(it, Group):
            todo += it.children
    known = list(toolpaths) + list(all_paths or ())
    made = {tp.op_id for tp in known if tp.moves or tp.cycles or not getattr(tp, 'on', True)}     # (à l'arrêt : voulu)
    empty = {tp.op_id for tp in known} - made
    out = []
    for o in ops:
        chosen = set(o.items)
        gone = len(chosen - have)
        if not gone or o.kind in NO_ITEMS:
            continue
        nothing = o.id in empty or (gone == len(chosen) and o.id not in made)
        name = f'« {o.name or o.kind} »'
        out.append((BLOQUANT if nothing else ATTENTION, f'{name} ne produit aucun parcours',
                    f'{name} : contours à rechoisir, {gone} objet(s) choisi(s) sur {len(chosen)} ne sont plus dans le '
                    'dessin.'))
    return out


def rough_faster(setup, toolpaths) -> list:
    """Opérations dont le cadre Finition est actif et dont l'ébauche, qui prend l'avance d'ébauche (19/12), irait plus
    vite que la passe de finition : un texte chacune. Avant, tout y allait à l'avance de finition."""
    from .model import cut_op, pass_feeds
    by_op: dict = {}
    for tp in toolpaths:
        by_op.setdefault(tp.op_id, []).append(tp)
    out = []
    for o in setup.operations:
        if o.id in by_op and o.feed_frame == 'finition':
            cut = [m for tp in by_op[o.id] for m in tp.moves if m.kind not in ('rapid', 'plunge')]
            if not any(not m.fin for m in cut):                    # la finition a tout fait
                continue
            rough, fin = pass_feeds(cut_op(o, by_op[o.id]), setup.tool(o.tool_id))     # un morceau : comme l'entier
            if fin and rough > fin + 1e-9:
                r, f = (f'{v:g}'.replace('.', ',') for v in (rough, fin))
                out.append(f'« {o.name or o.kind} » : passes d’ébauche à {r} mm/min, plus vite que la finition ({f}) : '
                           'vérifier')
    return out


def same_twice(setup, toolpaths) -> list:
    """Opérations différentes qui font exactement la même coupe (même outil, mêmes mouvements en matière) : un texte par
    paire. Un parcours créé deux fois doublait la durée sans un mot. Pas pour un laser ni un fil : on y repasse exprès."""
    ops = {o.id: o for o in setup.operations}
    kept: dict = {}
    out = []
    for tp in toolpaths:
        op, tool = ops.get(tp.op_id), setup.tool(tp.tool_id)
        if op is None or tool is None or tool.kind == 'laser' or str(op.kind).startswith(('laser', 'fil')):
            continue
        cut = [m for m in tp.moves if m.kind != 'rapid']
        cycles = list(tp.cycles or ())
        if not cut and not cycles:
            continue
        near = kept.setdefault((tp.tool_id, len(cut), len(cycles)), [])
        twin = next((o for o, c, y in near if o is not op and c == cut and y == cycles), None)
        if twin is None:
            near.append((op, cut, cycles))
        else:
            out.append(f'« {op.name or op.kind} » (n° {setup.operations.index(op) + 1}) refait exactement la même coupe '
                       f'que « {twin.name or twin.kind} » (n° {setup.operations.index(twin) + 1}) : en double ?')
    return out


def unread_steps(setup, toolpaths) -> list:
    """Gravures 2,5D de ces parcours dont « Passe en Z » est réglée, plus petite que la profondeur, ou « Profondeurs des
    passes » remplie, et « Passe en Z de la gravure » à 0 : un texte chacune. La gravure ne lit que la dernière : l'outil
    y descend en une fois (19/12 : pointe de 0,1 crue en 2 × 0,25, descendue à 0,5)."""
    low: dict = {}
    for tp in toolpaths:
        z = min((m.z for m in tp.moves if m.kind != 'rapid'), default=None)
        if z is not None:
            low[tp.op_id] = min(z, low.get(tp.op_id, 0.0))
    out = []
    for o in setup.operations:
        if o.kind != 'vcarve' or o.id not in low or o.vcarve_step > 0:
            continue
        depth = abs(o.depth) if o.depth > 0 else -low[o.id]      # profondeur automatique : celle du parcours
        each = str(getattr(o, 'pass_depths', '') or '').strip()
        if 0 < o.step_down < depth - 1e-6:
            out.append(f'« {o.name or o.kind} » : « Passe en Z » vaut {_mm(o.step_down)} mm, mais la gravure 2,5D ne la lit '
                       f'pas — l’outil descend jusqu’à {_mm(depth)} mm sans palier. Pour des passes de {_mm(o.step_down)} '
                       'mm, les régler dans « Passe en Z de la gravure » puis recalculer.')
        elif each:
            out.append(f'« {o.name or o.kind} » : « Profondeurs des passes » vaut « {each} », mais la gravure 2,5D ne la lit '
                       f'pas — l’outil descend jusqu’à {_mm(depth)} mm sans palier. Régler « Passe en Z de la gravure » '
                       'puis recalculer.')
    return out


#: les stratégies qui descendent par « Profondeurs des passes » (`strategies.op_levels`) ; les autres ne la lisent pas
PASS_KINDS = ('gravure', 'contour', 'poche', 'reste', 'surfacage', 'decoupe3d', 'fer_dorer')


def unread_passes(setup, toolpaths) -> list:
    """Opérations de ces parcours dont « Profondeurs des passes » contient autre chose que des profondeurs
    (« 0,3,0,2 ») : un texte chacune ; les passes sont faites sans."""
    from .strategies import op_levels, unread_depths
    have = {tp.op_id for tp in toolpaths}
    out = []
    for o in setup.operations:
        if o.id not in have or o.kind not in PASS_KINDS or not str(getattr(o, 'pass_depths', '') or '').strip():
            continue
        bad, tool = unread_depths(o), next((t for t in setup.tools if t.id == o.tool_id), None)
        if not bad or tool is None or tool.kind == 'laser':
            continue
        zs = ' ; '.join(_mm(-z) for z in op_levels(o, tool)[:6])
        out.append(f'« {o.name or o.kind} » : dans « Profondeurs des passes » (« {o.pass_depths.strip()} »), '
                   f'« {bad[0]} » n’est pas une profondeur. Fonds des passes sans elle : {zs} mm. Écrire une espace '
                   'entre deux profondeurs (« 0,3 0,2 ») puis recalculer.')
    return out


def lost_ops(doc, setup) -> list:
    """Les opérations actives dont plus aucun objet choisi n'est dans le dessin : supprimés, ou remplacés par d'autres
    (éclatés, dégroupés, combinés… : les nouveaux n'ont plus leur identifiant). Leur calcul ne donne rien."""
    from ..core.document import Group
    from .external import is_external
    from .mill3d import KINDS
    ops = [o for o in setup.operations if o.enabled and o.items and o.kind not in KINDS
           and o.kind not in ('instruction', 'texte_machine') and not is_external(o)]
    if not ops:
        return []
    have, todo = set(), [it for layer in doc.layers for it in layer.items]
    while todo:
        it = todo.pop()
        have.add(it.id)
        if isinstance(it, Group):
            todo += it.children
    return [o for o in ops if have.isdisjoint(o.items) and o.kind not in NO_ITEMS]


def lost_text(op) -> str:
    return (f'« {op.name or op.kind} » ne produit aucun parcours : ses formes ne sont plus dans le dessin (supprimées, ou remplacées '
            'en les dégroupant, éclatant ou combinant). Sélectionner les formes à usiner, puis ⟳ sur sa ligne ; ou la '
            'désactiver.')


def _left_full(setup, op, toolpaths) -> str:
    """La suite d'un avis « ne produit aucun parcours » : la première gravure au cône d'après, qui trouvera la matière que cette
    opération (détourage, poche) devait enlever ; '' sinon."""
    if op is None or op.kind not in ('contour', 'poche', 'trochoidal') or op not in setup.operations:
        return ''
    paths = {tp.op_id: tp for tp in toolpaths if tp.moves}
    for o in setup.operations[setup.operations.index(op) + 1:]:
        t = setup.tool(o.tool_id)
        if o.enabled and o.kind == 'vcarve' and o.id in paths and t is not None and t.kind == 'conique':
            low = -min((m.z for m in paths[o.id].moves if m.kind != 'rapid'), default=0.0)
            if low <= 0:
                continue
            step = min(o.vcarve_step, low) if o.vcarve_step > 0 else low
            return (f' ATTENTION À L’OUTIL : « {o.name or o.kind} » ({t.name}) passera ensuite dans la matière qu’elle '
                    f'devait enlever, {_mm(step)} mm de profondeur en une passe.')
    return ''


def empty_ops(doc, setup, toolpaths, all_paths=None) -> list:
    """[(niveau, texte)] des opérations actives qui ne produisent rien (19/12 : un détourage sans ses formes, la pointe
    d'après descendue à 1,5 mm en pleine matière) : BLOQUANT si leurs formes ne sont plus dans le dessin, sinon
    ATTENTION, avec ce que le calcul en a dit. Un parcours à l'arrêt : voulu."""
    out, paths = [], list(toolpaths)
    known = paths + list(all_paths or ())
    made = {tp.op_id for tp in known if tp.moves or tp.cycles}
    off = {tp.op_id for tp in known if not getattr(tp, 'on', True)}
    lost = [o for o in lost_ops(doc, setup) if o.id not in made and o.id not in off]
    for o in lost:
        out.append((BLOQUANT, lost_text(o) + _left_full(setup, o, paths)))
    ops, gone = {o.id: o for o in setup.operations}, {o.id for o in lost}
    for tp in paths:
        if tp.moves or tp.cycles or tp.op_id in gone:
            continue
        op = ops.get(tp.op_id)
        text = f'« {tp.name or "opération"} » ne produit aucun parcours'
        if tp.warnings:
            text += ' (' + ' ; '.join(str(w) for w in tp.warnings[:2]) + ')'
        rest = op is not None and (op.link_previous or getattr(op, 'rest_previous', False))    # rien à reprendre : normal
        out.append((ATTENTION, text + '.' + ('' if rest else _left_full(setup, op, paths))))
    return out


def _first_drops(tp, reach: float) -> list:
    """[(x, y, z)] : là où `tp` descend à la verticale sous Z 0 dans une matière qu'il n'a pas encore touchée à moins de
    `reach` ; z : le plus bas où il redescend à cette place."""
    drops, cuts, prev = [], [], None
    for m in tp.moves:
        if prev is not None and m.kind != 'rapid' and min(prev.z, m.z) < -1e-6:
            if m.z < prev.z - 1e-9 and abs(m.x - prev.x) < 1e-9 and abs(m.y - prev.y) < 1e-9:
                same = next((d for d in drops if abs(d[0] - m.x) < 1e-6 and abs(d[1] - m.y) < 1e-6), None)
                if same is not None:
                    same[2] = min(same[2], m.z)
                elif not any(_seg_dist(m.x, m.y, c) <= reach for c in reversed(cuts)):
                    drops.append([m.x, m.y, m.z])
            cuts.append((prev.x, prev.y, m.x, m.y))
        prev = m
    return drops


def _seg_dist(x, y, seg) -> float:
    import math
    ax, ay, bx, by = seg
    dx, dy = bx - ax, by - ay
    n = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / n)) if n > 1e-18 else 0.0
    return math.hypot(x - ax - t * dx, y - ay - t * dy)


def _opened(tp, tool, x: float, y: float, reach: float) -> list:
    """[(tracé de l'axe, rayon, z)] de ce que `tp` enlève à moins de `reach` de (x, y)."""
    from .model import arc_points
    R = (tool.tip if tool.kind == 'conique' else tool.diameter) / 2
    got, prev = [], None
    for m in tp.moves:
        here = (m.x, m.y, m.z)
        if prev is not None and m.kind != 'rapid' and min(prev[2], m.z) < 0:
            if not m.is_arc:
                pts = [prev, here]
            elif _seg_dist(x, y, (m.cx, m.cy, m.cx, m.cy)) > reach + R + max(
                    abs(m.x - m.cx) + abs(m.y - m.cy), abs(prev[0] - m.cx) + abs(prev[1] - m.cy)):
                pts = []
            else:
                pts = [prev, *arc_points(prev, m)]
            for a, b in zip(pts, pts[1:]):
                if _seg_dist(x, y, (*a[:2], *b[:2])) <= reach + R:
                    # une plongée ouvre jusqu'en bas ; un segment en pente, jusqu'à son bout le plus haut
                    flat = abs(a[0] - b[0]) + abs(a[1] - b[1]) < 1e-9
                    got.append((a[:2], b[:2], R, min(a[2], b[2]) if flat else max(a[2], b[2])))
        prev = here
    if not tp.moves:                                     # perçages écrits en cycles seulement
        for c in tp.cycles:
            if c.get('kind') in ('percage', 'percage_fraise') and _seg_dist(x, y, (c['x'], c['y']) * 2) <= reach:
                got.append(((c['x'], c['y']),) * 2 + ((c.get('diameter') or 2 * R) / 2, -abs(c.get('depth') or 0.0)))
    return got


#: trou jugé assez profond, ou l'outil au large : à ces écarts près (mm ; part du rayon)
HOLE_Z, HOLE_R = 0.05, 0.98


def missing_holes(doc, setup, toolpaths) -> list:
    """Un usinage trochoïdal dont l'entrée est « Trou déjà percé » descend droit, à pleine profondeur : dit pour chaque
    descente que rien n'a ouverte avant dans le programme, ou pas assez (24/12). Le trou peut exister déjà dans le
    brut : à regarder, pas bloquant."""
    if not any(o.kind == 'trochoidal' and o.troch_entry == 'trou' for o in setup.operations):
        return []
    import shapely
    from ..core import workspace
    ops = {o.id: o for o in setup.operations}
    out, before = [], []
    e = float(getattr(getattr(doc, 'plate', None), 'thickness', 0.0) or 0.0)
    for tp in toolpaths:
        op, tool = ops.get(tp.op_id), setup.tool(tp.tool_id)
        if op is not None and tool is not None and op.kind == 'trochoidal' and op.troch_entry == 'trou' and tp.moves:
            R = tool.diameter / 2
            here = workspace.op_setup(op, doc)
            for x, y, z in _first_drops(tp, tool.diameter):
                disc = shapely.Point(x, y).buffer(R * HOLE_R, quad_segs=16)
                got = [b for o, p, t in before if o is None or workspace.op_setup(o, doc) == here
                       for b in _opened(p, t, x, y, R)]

                def free(deep: float) -> bool:
                    bits = [shapely.LineString([a, b]).buffer(r, quad_segs=32) if a != b else
                            shapely.Point(a).buffer(r, quad_segs=32) for a, b, r, low in got if low <= deep and r > 0]
                    area = shapely.union_all(bits) if bits else None
                    if area is None:
                        return False
                    if e > 0 and deep <= HOLE_Z - e:     # traversant : le milieu d'un trou détouré est tombé
                        area = shapely.union_all([shapely.Polygon(g.exterior) for g in shapely.get_parts(area)
                                                  if g.geom_type == 'Polygon'])
                    return area.buffer(1e-6).contains(disc)
                if free(z + HOLE_Z):
                    continue
                at = f'en X {_mm(x)} Y {_mm(y)} (axes du dessin)'
                low = min((b[3] for b in got if b[2] >= 0.2 * R and
                           _seg_dist(x, y, (*b[0], *b[1])) < 0.5 * R), default=None)
                if low is not None and low <= z + HOLE_Z:
                    why = f'le trou percé avant y est plus petit que l’outil (Ø {_mm(tool.diameter)} mm)'
                elif low is not None:
                    why = f'le trou percé avant n’y va qu’à {_mm(-low)} mm'
                else:
                    why = 'aucune opération d’avant n’y perce de trou'
                name = tp.name or op.name or 'usinage trochoïdal'
                out.append(f'« {name} » descend droit à {_mm(-z)} mm {at}, dans un '
                           f'trou déjà percé (« Entrée dans la matière ») ; {why} : l’outil plongerait en pleine '
                           'matière. Placer le perçage avant, choisir une autre entrée, ou vérifier que le trou est '
                           'déjà dans le brut.')
        if tool is not None and tool.kind != 'laser' and (op is None or op.kind != 'instruction'):
            before.append((op, tp, tool))
    return out


def _mm(v) -> str:
    return f'{v:.3f}'.rstrip('0').rstrip('.').replace('.', ',')


def _tip_shape(t) -> tuple:
    """Ce qui distingue deux outils de même nature et de même Ø : la pointe et l'angle d'un cône, le profil d'un outil
    de forme (26/12 : une pointe à 30° pour une à 60°, même numéro T, sans un mot)."""
    from .model import PROFILE_KINDS
    if t.kind == 'conique':
        return round(t.tip, 4), round(t.angle, 4)
    if t.kind not in PROFILE_KINDS:
        return ()
    return tuple((round(float(r), 4), round(float(h), 4)) for r, h in t.profile or ())


def safety(doc, setup, toolpaths, post_warnings=(), *, all_paths=None, linked=None, half: bool = True) -> list:
    """Ce qui rendrait le programme faux, signalé avant l'écriture même
    quand la vérification est coupée : ensemble lié à moitié actif, en tête
    (08/12 : une finition sans son ébauche ; `all_paths`, `linked` : comme
    `inspect`, sinon `toolpaths` et la place d'office ; `half` : False s'il
    est déjà lu, `half_notes`), arrêt qui manque entre deux prises,
    arrêt qui annonce une autre prise que celle qui le suit, surface qui a
    perdu sa pose, opération dont les formes ne sont plus dans le dessin
    (`empty_ops`), reprise d'usinage ignorée (tout serait usiné),
    avertissement « BLOQUANT » du post (arrêt qu'il ne sait pas écrire…).
    Rend les textes."""
    from . import restart
    out = half_notes(doc, setup, all_paths if all_paths is not None else toolpaths, linked) if half else []
    out += [t for lv, t in setup_changes(doc, setup, toolpaths) if lv == BLOQUANT]   # jamais à moitié actif (08/12)
    out += [t for lv, t in stop_notes(doc, setup, toolpaths) if lv == BLOQUANT]
    out += [t for lv, t in surface_notes(doc, setup) if lv == BLOQUANT]
    out += [t for lv, t in empty_ops(doc, setup, toolpaths, all_paths) if lv == BLOQUANT]
    out += empty_speeds(setup, toolpaths)
    out += unset_lasers(setup, toolpaths)
    out += laser_entries(setup, toolpaths)
    out += [f'{tp.name or "parcours"} : {w}' for tp in toolpaths if restart.ignored(tp)
            for w in tp.warnings if w.startswith(restart.NOTE)]
    out += [w for w in post_warnings if w.startswith('BLOQUANT')]
    out += [text for lv, start, text in to_pick_again(doc, setup, toolpaths, all_paths)      # n'usine plus rien
            if lv == BLOQUANT and not any(t.startswith(start) for t in out)]
    return out


def inspect(doc, setup, toolpaths, *, post_warnings=(), timing_spec=None, all_paths=None, zero=None,
            rapids=None, linked=None) -> Report:
    """Récapitulatif et points à regarder (cam.timing pour la durée) ;
    `all_paths` : tous les parcours de la liste, cochés ou non (opération
    active absente du programme) ; `zero` : (texte, repérable) de
    `cam.post.zero_text`, le zéro du programme sur la plaque ; `rapids` : les
    rapides suspects déjà cherchés (`cam.rapid_check`, parcours et programme
    écrit), sinon ceux des parcours ; `linked` : le réglage de la place des ensembles liés
    (`linked_sets.groups` : marge, place ignorée)."""
    from . import timing
    from ..core.document import Text
    r = Report()
    add = r.notes.append
    ops = {o.id: o for o in setup.operations}
    r.operations = sum(1 for o in setup.operations if o.enabled)
    r.disabled = len(setup.operations) - r.operations
    live = [tp for tp in toolpaths if tp.moves or tp.cycles]
    r.paths = len(live)
    seen_tools = []
    for tp in live:
        f, ra = tp.lengths()
        r.feed_mm += f
        r.rapid_mm += ra
        t = setup.tool(tp.tool_id)
        if t is not None and t.id not in [x[3] for x in seen_tools]:
            seen_tools.append((t.number, t.name, t.kind, t.id))
        e = _extent(tp)
        if e:
            r.extent = e if r.extent is None else (min(r.extent[0], e[0]), min(r.extent[1], e[1]),
                                                   max(r.extent[2], e[2]), max(r.extent[3], e[3]))
    r.tools = [x[:3] for x in seen_tools]
    est = timing.estimate(live, setup, timing_spec)
    r.duration_s, r.tool_changes = est['total'], est['changes']

    if not live:
        add((BLOQUANT, 'Aucun parcours à usiner : le programme serait vide.'))
    if zero is not None:                                       # l'opérateur règle l'origine de la machine sur ce point
        r.zero = zero[0]
        if not zero[1]:
            add((ATTENTION, f'Zéro du programme (X0 Y0) : {zero[0]}. L\'opérateur devra régler l\'origine de la '
                            'machine sur ce point précis, sans repère sur la plaque.'))
    for note in empty_ops(doc, setup, toolpaths, all_paths):        # rien d'usiné, et ce qui passe derrière
        add(note)
    # sortie de plaque, au-delà du rayon de l'outil (un détourage extérieur la déborde d'autant)
    pl = getattr(doc, 'plate', None)
    if pl is not None:
        for tp in live:
            e = _extent(tp)
            t = setup.tool(tp.tool_id)
            tol = (t.diameter / 2 if t else 0.0) + 0.5
            if e and (e[0] < pl.x - tol or e[1] < pl.y - tol or e[2] > pl.x + pl.width + tol
                      or e[3] > pl.y + pl.height + tol):
                add((ATTENTION, f'« {tp.name or "parcours"} » sort de la plaque ({pl.width:g} × {pl.height:g} mm).'))
    # objets masqués : jamais usinés
    hidden = sum(1 for L in doc.layers for it in L.items if not (L.visible and it.visible))
    if hidden:
        add((INFO, f'{hidden} objet(s) masqué(s) (ou sur un plan masqué) : ils ne seront pas usinés.'))
    # textes dont la police manque : contour de repli (Arial), pas celui voulu
    from ..core import fonts
    nofont = sum(1 for it in doc.iter_leaves() if isinstance(it, Text)
                 and (not it.outline or not fonts.is_available(it.font)))
    if nofont:
        add((ATTENTION, f'{nofont} texte(s) sans contour de leur police (police absente) : '
                        f'usinés avec la police de remplacement, ou pas du tout.'))
    # porte-outil : une descente plus profonde que le dépassement de l'outil le met dans la matière
    for tp in live:
        t = setup.tool(tp.tool_id)
        from .model import holder_of
        so = holder_of(t, setup)[0]
        low = min((m.z for m in tp.moves if m.kind != 'rapid'), default=0.0)
        if so > 0 and -low > so:
            add((ATTENTION, f'« {tp.name or "parcours"} » descend à {-low:.2f} mm, plus que le dépassement de '
                            f'« {t.name} » ({so:g} mm) : le porte-outil touchera la pièce là où la matière reste '
                            '— simuler pour voir où.'))
    # déplacements rapides : dans la matière, contre elle, sous le Z de sécurité (demande du 02/12)
    from . import rapid_check
    r.rapids = list(rapids) if rapids is not None else rapid_check.check_output(live, setup, doc)  # sûr
    for note in rapid_check.notes(r.rapids):
        add(note)
    # espace de travail : l'outil ou le porte-outil dans l'étau, le mandrin, une bride…
    from ..core import workspace
    for h in workspace.collisions_all(live, setup, doc):          # chaque prise contre son espace
        add((BLOQUANT, 'Espace de travail : ' + workspace.hit_text(h)))
    for text in workspace.unchecked(live, setup, doc):               # ce qui n'a pas pu l'être
        add((ATTENTION, 'Espace de travail : ' + text))
    for lv, text in setup_changes(doc, setup, toolpaths):            # pièce à tourner sans arrêt
        add((lv, text))
    for text in empty_speeds(setup, toolpaths):                    # créé par l'assistant, vitesses vides
        add((BLOQUANT, text))
    for text in unset_lasers(setup, toolpaths):                    # laser créé d'office, jamais réglé
        add((BLOQUANT, text))
    for text in laser_entries(setup, toolpaths):                   # deux durées pour une entrée
        add((BLOQUANT, text))
    for text in rough_faster(setup, toolpaths):                    # ébauche plus vive que la finition
        add((ATTENTION, text))
    for text in same_twice(setup, live):                           # créée deux fois
        add((ATTENTION, text))
    for text in missing_holes(doc, setup, live):                   # descente droite sans trou percé avant
        add((ATTENTION, text))
    for text in unread_steps(setup, toolpaths):                    # gravure : passe en Z réglée au mauvais endroit
        add((ATTENTION, text))
    for text in unread_passes(setup, toolpaths):                   # une profondeur de passe illisible
        add((ATTENTION, text))
    for note in surface_notes(doc, setup):                         # surface sans sa pose, disparue
        add(note)
    for note in stop_notes(doc, setup, toolpaths):                 # arrêt qui annonce une autre prise
        add(note)
    for lv, start, text in to_pick_again(doc, setup, toolpaths, all_paths):      # objets choisis disparus du dessin
        said = [n for n in r.notes if n[1].startswith(start)] if lv == BLOQUANT else []
        if any(n[0] == BLOQUANT for n in said):                    # déjà dit, bloquant
            continue
        for n in said:                                             # « ne produit aucun parcours » : un seul avis
            r.notes.remove(n)
            text = f'{n[1]} {text}'
        add((lv, text))
    if all_paths is not None:                                      # active, mais pas dans le programme
        listed: dict = {}
        for tp in all_paths:
            listed[tp.op_id] = listed.get(tp.op_id, False) or getattr(tp, 'on', True)    # marche/arrêt
        for o in setup.operations:
            if not o.enabled:
                continue
            if o.id not in listed:
                add((ATTENTION, f'« {o.name or o.kind} » est active mais n\'a pas de parcours calculé : elle ne '
                                'sera pas dans le programme — recalculer les parcours.'))
            elif not listed[o.id]:
                add((INFO, f'« {o.name or o.kind} » : parcours à l\'arrêt, pas dans le programme.'))
    from ..io import model3d
    twin = model3d.twin_note(doc)
    if twin:                                                       # deux pièces 3D du même nom
        add((ATTENTION, twin))
    # un même numéro d'outil pour des réglages différents : selon la machine, ceux de son magasin ou ceux que le
    # programme envoie au changement d'outil — dans les deux cas, un des usages n'aura pas les siens (01/12)
    by_number: dict = {}
    for tp in live:
        t = setup.tool(tp.tool_id)
        if t is not None and t.number:
            by_number.setdefault(t.number, set()).add((t.kind, round(t.diameter, 4), t.power, t.frequency,
                                                       t.pulse, _tip_shape(t)))
    for n, sets in sorted(by_number.items()):
        if len(sets) > 1 and all(x[0] == 'laser' for x in sets):     # (15/12 : le numéro d'un laser, son entrée)
            if len({x[4] for x in sets}) > 1:        # durées différentes : bloquant (`laser_entries`, 17/12)
                continue
            why = 'selon la machine, la puissance et la fréquence viennent de cette entrée ou du programme, et un de ' \
                'ces usages n’aurait pas les siennes'
            add((ATTENTION, f'L’entrée n° {n} du magasin laser est appelée pour {len(sets)} réglages différents : '
                            f'{why} — donnez à chaque outil son entrée (fiche de l’outil, « Entrée du magasin laser '
                            '(T) »).'))
        elif len(sets) > 1:
            add((ATTENTION, f'T{n} est appelé pour {len(sets)} outils ou réglages différents : selon la machine, '
                            f'c’est son magasin ou le programme qui règle T{n}, et un de ces usages n’aura pas ses '
                            'réglages — donnez-leur des numéros distincts.'))
    from .model import auto_entry
    for t in [setup.tool(i) for i in dict.fromkeys(tp.tool_id for tp in live)]:
        if t is not None and t.kind == 'laser' and (t.number <= 0 or auto_entry(t)):
            entry = 'l’entrée du magasin laser n’est pas réglée' if t.number <= 0 else \
                f'l’entrée n° {t.number} du magasin laser a été donnée d’office'
            add((ATTENTION, f'« {t.name} » : {entry} — la machine y prend la durée d’impulsion : vérifiez-la dans la '
                            'fiche de l’outil.'))
    from .model import cone_body_note
    for t in [setup.tool(i) for i in dict.fromkeys(tp.tool_id for tp in live)]:
        note = cone_body_note(t) if t is not None else None
        if note:                                                   # fiche conique incohérente (cas réel)
            guess = (f'd’après sa longueur de coupe et son angle, son corps ferait {note[2]:.2f} mm' if note[2] > 0
                     else 'sa longueur de coupe ou son angle manque : son corps ne peut pas être déduit')
            add((ATTENTION, f'« {t.name} » : Ø {note[0]:g} mm, pas plus que sa pointe ({note[1]:g} mm), sans Ø de '
                            'queue (D2) plus grand : le cône est vu comme un cylindre (profondeur automatique nulle, '
                            f'gravure bornée à sa pointe) ; {guess} — renseignez le Ø réel ou D2 dans la fiche de '
                            'l’outil.'))
    for tp in live:
        t = setup.tool(tp.tool_id)
        if t is not None and t.kind == 'laser' and t.power <= 0:
            add((ATTENTION, f'« {t.name} » à 0 % de puissance : il ne marquera rien.'))
            break
    for tp in toolpaths:
        for w in tp.warnings:
            lv = BLOQUANT if w.startswith('BLOQUANT') else ATTENTION
            add((lv, f'{tp.name or "parcours"} : {w}'))
    for w in post_warnings:
        add((BLOQUANT if w.startswith(('export refusé', 'BLOQUANT')) else INFO, w))
    from . import linked_sets                                      # ensemble lié à moitié actif (08/12)
    for g in linked_sets.half_active(setup, all_paths if all_paths is not None else toolpaths, doc=doc,
                                     **(linked or {})):
        add((ATTENTION, linked_sets.half_text(g)))
    if r.disabled:
        add((INFO, f'{r.disabled} opération(s) désactivée(s) : pas dans le programme.'))
    if r.duration_s > LONG_JOB_S:
        add((INFO, f'Travail long : {timing.format_duration(r.duration_s)} estimées.'))
    seen = set()
    r.notes = [n for n in sorted(r.notes, key=lambda n: _RANK[n[0]]) if not (n in seen or seen.add(n))]
    return r


def summary_html(r: Report, tr=lambda s: s) -> str:
    """Récapitulatif lisible (fenêtre de vérification) : les points à voir
    d'abord (bloquants, puis à surveiller, puis pour information), puis les
    chiffres du programme."""
    from . import timing
    rows = [(tr('Parcours'), f'{r.paths}'), (tr('Opérations actives'), f'{r.operations}'),
            (tr('Longueur en avance'), f'{r.feed_mm:.0f} mm'), (tr('Longueur en rapide'), f'{r.rapid_mm:.0f} mm'),
            (tr('Durée estimée'), timing.format_duration(r.duration_s)),
            (tr('Changements d\'outil'), f'{r.tool_changes}')]
    if r.zero:
        rows.insert(0, (tr('Zéro du programme (X0 Y0)'), r.zero))
    if r.extent:
        e = r.extent
        rows.append((tr('Encombrement des parcours'), f'{e[2] - e[0]:.1f} × {e[3] - e[1]:.1f} mm'))
    colors = {BLOQUANT: '#c92a2a', ATTENTION: '#e67700', INFO: '#868e96'}
    marks = {BLOQUANT: '⛔', ATTENTION: '⚠', INFO: 'ℹ'}
    rank = {BLOQUANT: 0, ATTENTION: 1, INFO: 2}
    if r.notes:
        notes = sorted(r.notes, key=lambda n: rank.get(n[0], 3))
        out = ['<p>' + '<br>'.join(f'<span style="color:{colors[lv]}">{marks[lv]} {html.escape(t)}</span>'
                                   for lv, t in notes) + '</p>']
    else:
        out = [f'<p>{html.escape(tr("Rien de particulier à signaler."))}</p>']
    out += ['<table>'] + [f'<tr><td>{html.escape(a)}</td><td><b>{html.escape(b)}</b></td></tr>' for a, b in rows]
    out.append('</table>')
    if r.tools:
        out.append(f'<p><b>{html.escape(tr("Outils"))}</b><br>' + '<br>'.join(
            html.escape(f'T{n} — {name} ({kind})') for n, name, kind in r.tools) + '</p>')
    return '\n'.join(out)
