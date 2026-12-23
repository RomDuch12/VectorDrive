"""Ensembles liés de la liste des opérations (demande du 08/12 : « Encadrer les ensembles liés et ils ne peuvent etre
activés/désactivés uniquement en même temps pour éviter mes erreurs de production ») : une opération liée et toutes
celles dont elle a besoin. Une seule d'entre elles hors du programme et il serait faux : une finition sans son ébauche
(elle ne reprendrait que ce qu'une ébauche jamais passée aurait laissé), une reprise sans l'outil qu'elle reprend, une
poche « seulement le reste » sans les poches d'avant.

Réponse du 09/12 : « Opération liée à toutes celles utilisées ». Une opération est rattachée à TOUTES les opérations
d'avant dont son calcul utilise les parcours ou l'outil (`used`) — ce que lit chaque nature, d'après le calcul :
- liée au parcours précédent (`link_previous`, « ↳ » ; `CamPanel._previous_paths` → `linkprev.remaining_only`) et
  lettres prismatiques « reste jusqu'à l'outil d'avant » (`prism_rest`, `advanced._PrismRest`) : les parcours qui
  creusent (`linkprev.cutting` : ni instruction, ni laser) des opérations d'avant, là où ils passent — la carte des
  hauteurs n'est faite que sous le passage de l'outil : un parcours ailleurs n'y laisse rien (`_Zones`) ;
- ligne d'une gamme (`gamme.earlier_ops`, reprise, cône de gamme, relief : `gamme.chain_toolpaths`) : les lignes de la
  gamme passées avant elle ;
- poche « seulement le reste » (`rest_previous`, `strategies._pocket_rest`) : les poches d'avant au fond assez bas
  (`previous_pockets`, `floor_left_before`), là où elles passent — pas un contour, un perçage, une reprise ;
- reste matière, gravure 2,5D, reprise 3D, finition 2,5D qui lisent l'outil passé avant (`ref_tool_id`) : les
  opérations d'avant de cet outil, là où elles passent.
Les ensembles sont les composantes connexes de cette relation « utilise » (`groups`) : des lignes pas forcément à la
suite. Une opération entre deux membres que personne n'utilise (une autre pièce, un marquage laser, une instruction
machine) n'est pas de l'ensemble et ne bascule pas avec lui ; deux ensembles peuvent s'entrelacer (deux pièces, chacune
ébauche puis finition ↳).
« Là où elles passent » est une condition ajoutée (pas demandée ; relecture du 09/12 : élargie et réglable) : la zone
d'une opération (`_Zones`) est large et prudente, la marge se règle (F10 › FAO, `margin`), et la case « Lier sans tenir
compte de la place » (`anywhere`) la retire : toutes les opérations utilisées sont alors liées, où qu'elles usinent.
Ne lient pas : un modèle d'usinage appliqué, le regroupement par outil, les mêmes formes, la règle pair-impair, les
évidements que lit le contrôle des boucles (`strategies.loop_pockets` : comptés même désactivés, souvent un programme
à part), un surfaçage de tout le brut placé avant (`strategies.stock_top` : il vaut pour toutes les opérations —
question posée à l'utilisateur).

La règle ne lit jamais `enabled` ni les parcours calculés (règle du 09/12) : une opération désactivée reste membre de
l'ensemble où elle serait utilisée si elle était active. Le calcul saute une opération désactivée — elle n'est alors
plus « utilisée » ; si la règle suivait le calcul, désactiver l'ébauche la sortirait de l'ensemble de sa finition,
qui resterait seule active : la désactivation casserait le lien qu'elle devait suivre, et l'ensemble dépendrait de sa
propre bascule (une boucle). Les ensembles se lisent donc comme si tout était actif et chaque calque visible ; ils se
calculent sans aucun parcours (l'assistant IA, un dessin jamais calculé).

Ensembles faits à la main (demande du 14/12 : « opé_liées_affichages : plusieurs groupes liés plusieurs cadres
différenciés couleurs ») : les opérations du même `link_group` sont d'un même ensemble, réunies à celles que le calcul
lie (`groups`) — une finition ajoutée à la main garde son ébauche. Chaque ensemble a la couleur de son cadre
(`colors`) : celle gardée dans le dessin (`link_color`), sinon la première libre ; deux ensembles n'ont jamais la même.
`link`, `join`, `unlink`, `dissolve`, `paint` changent le réglage qu'on leur donne ; l'interface l'enregistre.

Rien ici n'écrit dans le dessin : l'interface marque et bascule les ensembles entiers (`ui.cam_panel`,
`ui.linked_frames`), la vérification avant l'écriture les signale (`cam.preflight`)."""
from __future__ import annotations

#: marge autour de la zone d'une opération (mm), par défaut (réglage `fao/liens_marge`) : en plus de deux diamètres du
#: plus gros outil en jeu, des surépaisseurs et décalages, et du plus grand dépassement (`_overhang`)
MARGIN = 5.0
#: natures dont la zone n'est pas l'encombrement des objets choisis (usinages 3D : la pièce) : partout
EVERYWHERE_KINDS = ('surface3d', 'ebauche3d', 'reprise3d', 'niveaux3d')
#: natures qui lisent l'outil passé avant (`ref_tool_id`) : reste matière, gravure 2,5D d'une gamme, reprise 3D,
#: finition 2,5D (le cône de la gravure)
REF_TOOL_KINDS = ('reste', 'vcarve', 'reprise3d', 'finition25d')
#: pourquoi une opération en utilise une autre, dans l'ordre où `attached` le dit : liée au parcours précédent, ligne
#: de gamme, poche « seulement le reste », prismatique « reste de l'outil d'avant », outil passé avant
REASONS = ('lien', 'gamme', 'reste', 'prisme', 'outil')
#: un objet dont on ne sait pas où il est (texte sans contour : dessin jamais affiché, assistant) : partout
_ANY = 'partout'


def _apart(op) -> bool:
    """Une instruction machine (arrêt, message, opération d'un plugin) : hors des ensembles."""
    return getattr(op, 'kind', '') == 'instruction'


def previous(ops, k: int) -> int:
    """Le rang de l'opération juste au-dessus de `k`, les instructions machine sautées ; -1 : aucune."""
    j = k - 1
    while j >= 0 and _apart(ops[j]):
        j -= 1
    return j


def _tool(setup, tool_id):
    """L'outil `tool_id` du réglage (None : inconnu, ou un réglage d'essai sans outils)."""
    find = getattr(setup, 'tool', None)
    return find(tool_id) if callable(find) and tool_id else None


def _diameter(setup, op) -> float:
    """Le plus grand diamètre qui coupe de l'outil de `op` : le corps d'un outil conique (D2, `body_diameter` : une
    fiche de NeoDrive dit 1 mm), deux fois le plus grand rayon d'un profil dessiné (0 : pas d'outil connu)."""
    t = _tool(setup, getattr(op, 'tool_id', ''))
    if t is None:
        return 0.0
    try:
        body = getattr(t, 'body_diameter', None)
        d = abs(float(body() if callable(body) else getattr(t, 'diameter', 0.0) or 0.0))
    except (TypeError, ValueError):
        d = 0.0
    for p in getattr(t, 'profile', None) or ():         # [[rayon, hauteur], …] (`CamTool.profile`)
        try:
            d = max(d, 2 * abs(float(p[0])))
        except (TypeError, ValueError, IndexError):
            continue
    return d


def _num(op, name: str) -> float:
    """La valeur absolue d'un réglage numérique de `op` (0 : absent ou illisible)."""
    try:
        return abs(float(getattr(op, name, 0.0) or 0.0))
    except (TypeError, ValueError):
        return 0.0


def _cuts(setup, op) -> bool:
    """Ses parcours creusent (`linkprev.cutting`) : ni instruction machine, ni laser."""
    if _apart(op) or str(getattr(op, 'kind', '')).startswith('laser'):
        return False
    t = _tool(setup, getattr(op, 'tool_id', ''))
    return t is None or getattr(t, 'kind', '') != 'laser'


def _union(boxes):
    """L'encombrement de plusieurs ; `_ANY` si l'un est partout ; None : aucun."""
    boxes = [b for b in boxes if b]
    if any(b == _ANY for b in boxes):
        return _ANY
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _overhang(op, diameter: float) -> float:
    """Le plus grand dépassement du parcours de `op` hors des objets, au-delà de l'outil (mm) : entrées et sorties
    (deux fois leur rayon), débordement du surfaçage, Ø du perçage à la fraise, fer à dorer « autour », boucles d'angle,
    rainure du trochoïdal."""
    out = [2 * _num(op, n) for n in ('lead_in', 'lead_out', 'lead_pierce', 'lead_transition')]
    out += [_num(op, 'extension'), _num(op, 'hole_diameter')]
    if getattr(op, 'kind', '') == 'fer_dorer' and getattr(op, 'emboss_side', '') == 'autour':
        out.append(_num(op, 'emboss_width'))
    if getattr(op, 'corner_loops', False):
        out.append(_num(op, 'loop_length') + 2 * _num(op, 'loop_radius'))
    if getattr(op, 'trochoidal', False):
        out.append(_num(op, 'troch_width') or 1.5 * diameter)
    if getattr(op, 'kind', '') == 'trochoidal':
        out.append(_num(op, 'troch_slot') or 1.5 * diameter)
    return max(out)


def _elsewhere(op) -> bool:
    """Une opération dont les coordonnées ne sont pas celles du dessin : usinage 3D, enroulé, autre prise (face, corps),
    rattachée à une surface posée — partout, par prudence."""
    if getattr(op, 'kind', '') in EVERYWHERE_KINDS or (getattr(op, 'wrap', 'none') or 'none') != 'none':
        return True
    try:
        body = int(getattr(op, 'body3d', -1))
    except (TypeError, ValueError):
        body = -1
    if getattr(op, 'setup_face', '') or body >= 0:
        return True
    rec = getattr(op, 'surface2d', None)                 # (`core.surface2d._record`)
    return isinstance(rec, dict) and bool(rec.get('layer'))


def _fingerprint(doc) -> tuple:
    """Ce dont dépend l'encombrement des objets : chaque objet (les tracés et contours ne sont jamais modifiés en
    place : un objet changé est un autre objet ou un autre tracé ; la `matrix` d'une image, elle, peut être
    remplacée sur la même image, `io.companion`), son outil, ses enfants ; calques à part."""
    def key(it):
        ch = getattr(it, 'children', None)
        return (id(it), id(getattr(it, 'path', None)), id(getattr(it, 'outline', None)),
                id(getattr(it, 'matrix', None)), getattr(it, 'tool', 0),
                tuple(key(c) for c in ch) if ch is not None else ())
    from .strategies import NOT_COMPUTED
    return tuple((L.id, bool((L.extra or {}).get(NOT_COMPUTED)), bool((L.extra or {}).get('plaque_reprise')),
                  tuple(key(it) for it in L.items)) for L in getattr(doc, 'layers', None) or [])


#: encombrements des objets, mémorisés tant que le dessin ne change pas : {id(dessin) : (empreinte, index)}
_INDEX: dict = {}


def zones_index(doc) -> tuple:
    """(encombrement de chaque objet, de chaque outil — couleur —, de tout le dessin), tous les calques et objets
    comptés, même cachés (une opération n'entre ni ne sort d'un ensemble parce qu'un calque est caché) ; mémorisé tant
    que le dessin ne change pas (`_fingerprint`)."""
    fp = _fingerprint(doc)
    hit = _INDEX.get(id(doc))
    if hit is not None and hit[0] == fp:
        return hit[1]
    from ..core.document import Group, Text
    from .strategies import NOT_COMPUTED
    boxes, by_tool, every = {}, {}, []

    def walk(it):
        if isinstance(it, Group):
            b = _union([walk(ch) for ch in it.children])
        else:
            if isinstance(it, Text) and getattr(it, 'outline', None) is None:
                b = _ANY                                 # texte sans contour : sa place n'est pas sûre
            else:
                try:
                    b = it.bbox()
                except Exception:                        # objet sans encombrement (vide) : rien
                    b = None
            if b:
                by_tool.setdefault(getattr(it, 'tool', 0), []).append(b)
                every.append(b)
        if b:
            boxes[it.id] = b
        return b
    for L in getattr(doc, 'layers', None) or []:
        extra = L.extra or {}
        if extra.get(NOT_COMPUTED) or extra.get('plaque_reprise'):   # jamais usinés (`strategies.source_items`)
            continue
        for it in L.items:
            walk(it)
    index = (boxes, {k: _union(v) for k, v in by_tool.items()}, _union(every))
    if len(_INDEX) > 8:
        _INDEX.clear()
    _INDEX[id(doc)] = (fp, index)
    return index


class _Zones:
    """Où passent les opérations, sans parcours : l'encombrement (x0, y0, x1, y1) des objets qu'elles usinent
    (`zones_index`), étendu à leur multicopie, agrandi de deux diamètres du plus gros outil en jeu (le sien ; pour des
    lettres prismatiques « reste de l'outil d'avant », aussi ceux d'avant : `_PrismRest` ferme au plus gros), de la
    valeur absolue des surépaisseurs et décalages, du plus grand dépassement (`_overhang`) et de la marge. None :
    partout (pas de dessin, `_elsewhere`, texte sans contour, rien de connu : prudence). `anywhere` : la place ne compte
    pas, tout se touche."""

    def __init__(self, doc, setup, margin=None, anywhere: bool = False):
        self.doc, self.setup = doc, setup
        self.margin = MARGIN if margin is None else max(0.0, float(margin))
        self.anywhere = bool(anywhere)
        self.memo: dict = {}
        #: `zones_index` du dessin, lu à la première zone demandée et gardé pour cette lecture : son empreinte parcourt
        #: tous les objets du dessin, et elle était refaite pour chaque opération (09/12 : 5 000 objets, 50 opérations,
        #: 0,13 s par lecture des ensembles — trois lectures par clic sur un bouton marche/arrêt)
        self.index = None

    def of(self, op, wide: float = 0.0):
        """La zone de `op` ; None : partout. `wide` : le plus gros Ø d'outil à compter en plus du sien."""
        key = (op.id, wide)
        if key in self.memo:
            return self.memo[key]
        z = None
        if self.doc is not None and not _elsewhere(op):
            if self.index is None:
                self.index = zones_index(self.doc)
            boxes, tools, every = self.index
            items, sources = list(getattr(op, 'items', None) or []), list(getattr(op, 'sources', None) or [])
            b = _union([boxes.get(i) for i in items]) if items else \
                _union([tools.get(t) for t in sources]) if sources else every
            if b is not None and b != _ANY:
                x0, y0, x1, y1 = b
                nx = max(1, int(getattr(op, 'copies_x', 1) or 1))
                ny = max(1, int(getattr(op, 'copies_y', 1) or 1))
                if nx > 1 or ny > 1:                     # multicopie (`strategies._multicopy`) : vers +X et +Y
                    gap = float(getattr(op, 'copies_gap', 5.0) or 0.0)
                    dx = float(getattr(op, 'copies_dx', 0.0) or 0.0) or (x1 - x0) + gap
                    dy = float(getattr(op, 'copies_dy', 0.0) or 0.0) or (y1 - y0) + gap
                    x0, x1 = min(x0, x0 + (nx - 1) * dx), max(x1, x1 + (nx - 1) * dx)
                    y0, y1 = min(y0, y0 + (ny - 1) * dy), max(y1, y1 + (ny - 1) * dy)
                d = max(_diameter(self.setup, op), wide)
                grow = self.margin + 2 * d + _overhang(op, d)
                grow += sum(_num(op, n) for n in ('stock', 'stock_xy', 'offset_add', 'vcarve_offset'))
                z = (x0 - grow, y0 - grow, x1 + grow, y1 + grow)
        self.memo[key] = z
        return z

    def meet(self, a, b, wide: float = 0.0) -> bool:
        """Les zones de `a` (d'avant) et de `b` se touchent-elles ? `wide` : voir `of` (pour `b`)."""
        if self.anywhere:
            return True
        za, zb = self.of(a), self.of(b, wide)
        if za is None or zb is None:
            return True
        return za[0] <= zb[2] and zb[0] <= za[2] and za[1] <= zb[3] and zb[1] <= za[3]


def _pocket_read(p, o) -> bool:
    """La poche « seulement le reste » `o` lit-elle la poche d'avant `p` ? Une poche au fond au moins aussi bas
    (`strategies.previous_pockets`), ou qui y serait descendue sans sa surépaisseur Z (`floor_left_before`)."""
    if getattr(p, 'kind', '') != 'poche':
        return False
    from . import strategies as S
    return S.pocket_bottom(p) - S.left_on_floor(p) <= S.pocket_bottom(o) + 1e-6


def used(setup, k: int, doc=None, zones=None, *, margin=None, anywhere: bool = False) -> dict:
    """Les opérations d'avant que le calcul de l'opération de rang `k` utilise : {rang : raison (`REASONS`)}.
    `doc` : le dessin, pour savoir où passent les opérations (sans lui : partout) ; `zones` : `_Zones`, déjà lues ;
    `margin`, `anywhere` : le réglage de la place (`_Zones`). Ni `enabled` ni les parcours ne comptent."""
    ops = list(setup.operations)
    if not 0 <= k < len(ops) or _apart(ops[k]):
        return {}
    o = ops[k]
    zones = zones if zones is not None else _Zones(doc, setup, margin, anywhere)
    found: dict = {}
    from . import gamme
    chain = gamme.earlier_ops(setup, o)
    at = {x.id: i for i, x in enumerate(ops)} if chain else {}
    for e in chain:                                   # ses lignes de gamme d'avant : l'outil qu'elle reprend
        if e.id in at and not _apart(e):
            found.setdefault(at[e.id], set()).add('gamme')
    prism = o.kind == 'prismatique' and bool(getattr(o, 'prism_rest', False))
    paths = 'lien' if getattr(o, 'link_previous', False) else 'prisme' if prism else ''
    rest = o.kind == 'poche' and bool(getattr(o, 'rest_previous', False))
    ref = (getattr(o, 'ref_tool_id', '') or '') if o.kind in REF_TOOL_KINDS else ''
    if paths or rest or ref:
        cutters = [j for j in range(k) if _cuts(setup, ops[j])]
        wide = max([_diameter(setup, ops[j]) for j in cutters], default=0.0) if prism else 0.0
        for j in cutters:
            p = ops[j]
            why = {paths} - {''}
            if rest and _pocket_read(p, o):
                why.add('reste')
            if ref and getattr(p, 'tool_id', '') == ref:
                why.add('outil')
            if why and zones.meet(p, o, wide):           # un parcours ailleurs ne change rien à son calcul
                found.setdefault(j, set()).update(why)
    return {j: min(w, key=REASONS.index) for j, w in sorted(found.items())}


def attached(setup, k: int, doc=None, **place) -> str:
    """Pourquoi l'opération de rang `k` est rattachée aux opérations qu'elle utilise (`used`) : 'lien', 'gamme',
    'reste', 'prisme', 'outil' (la première de `REASONS`) ; '' : elle n'en utilise aucune."""
    why = set(used(setup, k, doc, **place).values())
    return min(why, key=REASONS.index) if why else ''


def groups(setup, doc=None, *, margin=None, anywhere: bool = False) -> list:
    """Les ensembles liés : [[rangs des opérations]], deux opérations au moins chacun, rangs croissants, dans l'ordre
    de leur premier membre — les composantes connexes de la relation « utilise » (`used`) et des ensembles faits à
    la main (même `link_group`, 14/12 ; les instructions machine jamais). Les membres ne se suivent
    pas forcément : une opération entre eux qu'aucun n'utilise (ni une instruction machine) n'en est pas. `margin`,
    `anywhere` : le réglage de la place (`_Zones`)."""
    ops = list(setup.operations)
    up = list(range(len(ops)))

    def root(i: int) -> int:
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i
    zones = _Zones(doc, setup, margin, anywhere)
    for k in range(len(ops)):
        for j in used(setup, k, doc, zones):
            up[root(j)] = root(k)
    first: dict = {}                                     # faits à la main (14/12) : même identifiant, même ensemble
    for k, o in enumerate(ops):
        gid = str(getattr(o, 'link_group', '') or '')
        if gid and not _apart(o):
            if gid in first:
                up[root(k)] = root(first[gid])
            else:
                first[gid] = k
    parts: dict = {}
    for k in range(len(ops)):
        if not _apart(ops[k]):
            parts.setdefault(root(k), []).append(k)
    return sorted((g for g in parts.values() if len(g) > 1), key=lambda g: g[0])


#: couleurs des cadres des ensembles (`colors`) : violet, bleu, vert, framboise, bleu canard, moutarde, brun,
#: anthracite — au moins 29 d'écart (ΔE76) deux à deux et 39 de l'orangé (un ensemble à moitié actif), assez pour un
#: trait de 2 px ; contraste d'au moins 4 sur un fond clair
PALETTE = ('#6741d9', '#1864ab', '#2b8a3e', '#c2255c', '#0b7285', '#8a7400', '#8b4513', '#343a40')
#: les mêmes sur un fond sombre (`ui.linked_frames.shade`), une à une : même écart, contraste d'au moins 5
PALETTE_DARK = ('#b197fc', '#74c0fc', '#69db7c', '#faa2c1', '#66d9e8', '#ffe066', '#d2a679', '#e9ecef')


def _hex(c) -> str:
    """'#rrggbb' en minuscules ; '' : vide ou illisible."""
    c = str(c or '').strip().lower()
    return c if len(c) == 7 and c[0] == '#' and all(x in '0123456789abcdef' for x in c[1:]) else ''


def colors(setup, sets, memo=None) -> list:
    """La couleur du cadre de chaque ensemble de `sets` (`groups`), dans le même ordre : celle gardée dans le dessin
    (`link_color` du premier membre qui en a une), sinon celle qu'il avait juste avant (`memo` : {id d'opération :
    couleur}, tenu par l'appelant et mis à jour ici — un ensemble ne change pas de couleur parce qu'un autre, au-dessus,
    disparaît), sinon la première de `PALETTE` qu'aucun autre n'a. Deux ensembles n'ont jamais la même tant que la
    palette suffit : une couleur gardée déjà prise par un ensemble d'avant (une opération copiée avec la sienne)
    cède."""
    ops = list(setup.operations)
    out: list = [''] * len(sets)
    taken: set = set()
    for i, g in enumerate(sets):                         # les couleurs gardées d'abord : jamais prises par une autre
        c = next((c for c in (_hex(getattr(ops[k], 'link_color', '')) for k in g) if c and c not in taken), '')
        if c:
            out[i] = c
            taken.add(c)
    for i, g in enumerate(sets):                         # puis celle d'avant
        c = next((c for c in ((memo or {}).get(ops[k].id, '') for k in g) if c and c not in taken), '') \
            if not out[i] else ''
        if c:
            out[i] = c
            taken.add(c)
    for i, _g in enumerate(sets):                        # puis la première libre
        if not out[i]:
            out[i] = next((c for c in PALETTE if c not in taken), PALETTE[i % len(PALETTE)])
            taken.add(out[i])
    if memo is not None:
        if len(memo) > 20000:                            # (bornée : des milliers de dessins ouverts)
            memo.clear()
        for g, c in zip(sets, out):
            for k in g:
                memo[ops[k].id] = c
    return out


def _members(setup, rows) -> list:
    """Les opérations des rangs `rows`, dans l'ordre, instructions machine écartées."""
    ops = list(setup.operations)
    return [ops[k] for k in sorted(set(rows)) if 0 <= k < len(ops) and not _apart(ops[k])]


def _drop_alone(setup) -> None:
    """Un ensemble fait à la main resté d'une seule opération n'en est plus un (son identifiant et sa couleur retirés :
    une couleur gardée sans ensemble primerait plus tard dans un ensemble né du calcul)."""
    count: dict = {}
    for o in setup.operations:
        if getattr(o, 'link_group', '') and not _apart(o):
            count[o.link_group] = count.get(o.link_group, 0) + 1
    for o in setup.operations:
        if getattr(o, 'link_group', '') and (_apart(o) or count.get(o.link_group, 0) < 2):
            o.link_group = o.link_color = ''


def paint(setup, k: int, color: str, doc=None, **place) -> list:
    """La couleur `color` gardée (`link_color`) sur tous les membres de l'ensemble de l'opération `k`. Rend leurs
    rangs ([] : couleur illisible)."""
    color = _hex(color)
    if not color:
        return []
    rows = group_rows(setup, k, None, doc, **place)
    for r in rows:
        setup.operations[r].link_color = color
    return rows


def link(setup, rows, *, color: str = '', taken=(), doc=None, **place) -> str:
    """Un ensemble fait à la main des opérations des rangs `rows` (instructions machine écartées) : un identifiant
    neuf (elles quittent celui qu'elles avaient), réunies à celles que le calcul lie ; la couleur `color` (vide : la
    première de `PALETTE` hors de `taken`, les couleurs des autres ensembles) gardée sur tous ses membres. Rend
    l'identifiant ; '' : moins de deux opérations, rien de changé."""
    mine = _members(setup, rows)
    if len(mine) < 2:
        return ''
    from .model import new_id
    gid = new_id()
    for o in mine:
        o.link_group = gid
    _drop_alone(setup)
    taken = {_hex(c) for c in taken}
    color = _hex(color) or next((c for c in PALETTE if c not in taken), PALETTE[0])
    paint(setup, next(k for k, o in enumerate(setup.operations) if o is mine[0]), color, doc, **place)
    return gid


def join(setup, rows, k: int, *, color: str = '', doc=None, **place) -> str:
    """Les opérations des rangs `rows` ajoutées à l'ensemble de l'opération `k` : son identifiant fait à la main
    (s'il n'en a pas, un neuf sur tous ses membres : l'ensemble devient aussi fait à la main), sa couleur (`color`,
    celle qu'il montre) gardée sur tous. Rend l'identifiant ; '' : rien à ajouter."""
    ops = list(setup.operations)
    if not 0 <= k < len(ops) or _apart(ops[k]):
        return ''
    target = _members(setup, group_rows(setup, k, None, doc, **place))
    there = {o.id for o in target}
    mine = [o for o in _members(setup, rows) if o.id not in there]
    if not mine:
        return ''
    gid = next((o.link_group for o in target if getattr(o, 'link_group', '')), '')
    if not gid:
        from .model import new_id
        gid = new_id()
    for o in target + mine:
        o.link_group = gid
    _drop_alone(setup)
    if _hex(color):
        paint(setup, k, color, doc, **place)
    return gid


def unlink(setup, rows) -> list:
    """Les opérations des rangs `rows` retirées de leur ensemble fait à la main (un ensemble resté seul : défait).
    Rend celles qui en sont sorties ; une opération que le calcul lie reste dans son ensemble (`groups`)."""
    out = [o for o in _members(setup, rows) if getattr(o, 'link_group', '')]
    for o in out:
        o.link_group = o.link_color = ''
    _drop_alone(setup)
    return out


def dissolve(setup, k: int, doc=None, **place) -> list:
    """L'ensemble de l'opération `k` défait : l'identifiant fait à la main retiré de tous ses membres. Rend ceux qui
    en avaient un ; ceux que le calcul lie restent ensemble."""
    return unlink(setup, group_rows(setup, k, None, doc, **place))


def group_rows(setup, k: int, sets=None, doc=None, **place) -> list:
    """Les rangs de l'ensemble de l'opération `k` ([k] : elle n'est dans aucun ; `sets` : `groups`, déjà lus)."""
    for g in (groups(setup, doc, **place) if sets is None else sets):
        if k in g:
            return list(g)
    return [k]


def member_state(op, paths=()) -> str:
    """Où en est une opération pour le programme : 'on' (active, ses parcours calculés tous en marche), 'off'
    (désactivée, ou tous ses parcours à l'arrêt), 'part' (active, une partie de ses parcours à l'arrêt)."""
    if not getattr(op, 'enabled', True):
        return 'off'
    ons = [bool(getattr(tp, 'on', True)) for tp in paths or () if getattr(tp, 'op_id', '') == op.id]
    if ons and not any(ons):
        return 'off'
    return 'part' if ons and not all(ons) else 'on'


def is_half(ops, paths=()) -> bool:
    """Un ensemble à moitié actif : ses opérations n'en sont pas toutes au même point (`member_state`) ; ou incomplet :
    un membre actif sans parcours calculé quand d'autres en ont (recalcul annulé à sa remise en marche…)."""
    states = {member_state(o, paths) for o in ops}
    if len(states) > 1 or 'part' in states:
        return True
    have = {getattr(tp, 'op_id', '') for tp in paths or ()}
    mine = [o.id in have for o in ops]
    return any(mine) and any(getattr(o, 'enabled', True) and not m for o, m in zip(ops, mine))


def half_active(setup, paths=(), sets=None, doc=None, **place) -> list:
    """Les ensembles à moitié actifs ([[opérations]]) : un dessin d'avant cette règle, un lien posé entre une opération
    active et une désactivée… Signalés, jamais corrigés ici. `paths` : les parcours calculés (leur bouton
    marche/arrêt compte) ; `sets` : `groups`, déjà lus ; `doc`, `place` : voir `groups`."""
    ops = list(setup.operations)
    out = []
    for g in (groups(setup, doc, **place) if sets is None else sets):
        members = [ops[k] for k in g]
        if is_half(members, paths):
            out.append(members)
    return out


def names(ops) -> str:
    """Les noms des opérations d'un ensemble, pour un message : « Ébauche », « Finition »."""
    return ', '.join('« ' + (getattr(o, 'name', '') or getattr(o, 'kind', '') or '—') + ' »' for o in ops)


def half_text(ops) -> str:
    """Le message d'un ensemble à moitié actif (vérification avant l'écriture, vérification coupée, série)."""
    from ..i18n import tr
    return tr('Ensemble lié à moitié actif : {0} — une partie seulement ira au programme (une finition sans son '
              'ébauche, une reprise sans ce qu’elle reprend). Activez ou désactivez tout l’ensemble.').format(
        names(ops))
