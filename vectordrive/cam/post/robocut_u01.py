"""Post-processeur Fanuc Robocut, programme U01 au format de FANUC TAPE CUT (sortie « W0 ») — demande du 06/12 :
« Fanuc Robocut ne produit toujours pas de code U01 : doit le faire comme avec le fanuc tape cut w0 ».

Mêmes parcours, mêmes contrôles et mêmes blocs que le post ISO `cam.post.robocut` (avertissements bloquants, chutes
sur tout le programme, attaches, registres D, arcs à la tolérance de la FAO) ; seule la forme change, reprise d'un
programme U01 de TAPE CUT (structure seulement ; les valeurs ci-dessous sont inventées) :

```
%
O0001 (TITRE)                     numéro du programme : celui du nom du fichier « O1234 », sinon le réglage
G10 P9998 R0                      ligne de TAPE CUT, reprise telle quelle (réglage `ligne_g10` ; sens à confirmer)
G92 X0. Y0.                       trou de départ (G92 à chaque trou, comme TAPE CUT)
M60                               enfilage
G90 G40 G50 G1 Y-2. S1            départ du contour : G90, compensation, dépouille, G1, condition d'usinage S
X10. Y-2.5                        mots modaux : code et coordonnées écrits seulement quand ils changent
G3 X20. Y7.5 I0. J10.             arcs : X Y et I J (relatifs au départ) toujours écrits
G1 Y12.
M50                               coupe du fil
G0 X30. Y0.                       trou suivant (compensation et dépouille annulées sur ce mouvement)
G92 X30. Y0.
M60
G90 G40 G52 T2. G1 Y-2. S1        dépouille : G51 (gauche) / G52 (droite) T angle
…
M50
G0 X0. Y0.                        retour au premier trou (réglage `retour`)
M30
%
```

Nombres sans zéros inutiles (12. ; -2.75 ; 0.), aucun commentaire hors du titre de la ligne O (le DAT les retire
de toute façon), fins de ligne CRLF à l'écriture (le panneau FAO écrit en CRLF), fichier `<nom>.U01`. Numéro O de
1 à 9999 (un nom de fichier hors de ces bornes : le réglage, avec un avertissement).

Réglages de la machine repris du post ISO quand ils y sont réglés et pas ici (`INHERITED` : décimales, U V
inversés, codes G et M de la compensation, de la dépouille, de l'enfilage, de la coupe du fil, de l'arrêt).

Réglages (`OPTIONS`, gardés dans le dessin : `CamSetup.post_options['robocut_u01']`, fenêtre `ui.u01_dialog`) :
- **hauteurs** : épaisseur, plan de programmation, distance entre guides (0 / négatif : celles de l'opération) ;
  elles placent le dessus de la pièce dans le calque du programme et la ligne `ligne_hauteurs` (vide d'office :
  TAPE CUT n'en écrit pas) ;
- **U V forcés** : valeurs proposées `u` `v`, `uv_mode` 'modal' (jusqu'à la prochaine déclaration, d'office) ou
  'ponctuel' (sur ce point seulement : la ligne de mouvement suivante redéclare les U V d'avant, `uv_retour`
  'precedent', ou U0 V0 — fil droit —, 'zero'), et `forcages` [{'ligne', 'u', 'v', 'mode', 'x', 'y'}] récrits à
  chaque génération, chacun vérifié par le point X Y de sa ligne (`cam.fanuc_u01.apply_forcings`) ;
- **U V des contours haut et bas** (`uv_sur`, round rfanuc3 d'après le manuel de la Robocut) : 'guides' (d'office,
  comme avant : l'écart de la tête du haut sur la distance entre guides) ou 'epaisseur' (le mode de dépouille 11 du
  manuel : la ligne `mode_11` avant le premier G92, l'épaisseur I et le plan J sur chaque G92, U V = l'écart du fil
  du plan de programmation à l'autre face, ni G50 / G51 / G52 — refusés par la commande dans ce mode) ;
  `hauteurs_g92` : I J écrits sur chaque G92 aussi en dépouille par angle (sinon la commande prend ceux de son
  écran de dépouille).

Le programme écrit est relu d'après les règles d'écriture du manuel (`cam.fanuc_u01.review`) : ses écarts sont des
avertissements, jamais bloquants. Numéros O9000 à O9999 refusés (gardés par la commande), O8000 à O8999 signalés
(elle peut les récrire) ; décimales au plus 4 (résolution 0,0001 mm).

Après l'écriture — et dès le calcul des parcours, sans rien écrire (07/12) —, le panneau FAO pose le programme dans un
calque à lui (`write.u01_layer`, `cam.fanuc_u01`).

Demande du 07/12 (« Fanuc Robocut ne produit pas de U01 mais le MAH si ») : les tracés et contours (ce qu'une fiche
machine TypeEdit FANUC TAPE CUT écrit) sont écrits comme des passages du fil sur leur tracé (`autres_parcours`
'tracer', d'office ; 'tous' : aussi les gravures, poches… ; 'ignorer' : pas écrits) ; extension `.U01` d'office
(`.NC` proposé, `EXTENSIONS`) ; un dessin réglé sur l'ancien post ISO passe au U01 (`migrated`).
**Rien n'a été essayé sur une machine** : les questions ouvertes sont dans les notes du round.
"""
from __future__ import annotations

import math
import re

from . import PostResult
from . import robocut as R

KEY = 'robocut_u01'
LABEL = 'Fanuc Robocut — programme U01 (format TAPE CUT W0)'

#: réglages du post (à vérifier sur la machine) et leurs valeurs d'office
OPTIONS = {
    'numero': 1,                    # numéro du programme (O) quand le nom du fichier n'en est pas un (« O1234 »)
    'titre': True,                  # titre entre parenthèses sur la ligne O (comme TAPE CUT)
    'ligne_g10': 'G10 P9998 R0',    # ligne écrite après la ligne O (celle de TAPE CUT ; vide : aucune)
    'ligne_hauteurs': '',           # ligne écrite ensuite : {epaisseur}, {plan}, {guides} (vide : aucune)
    'condition': 1,                 # condition d'usinage écrite au départ de chaque contour (S1) ; 0 : aucune
    'condition_depouille': 0,       # … d'un contour en dépouille (0 : la même)
    'mot_condition': 'S',
    'decimales': 3,
    'enfilage': 'M60',
    'coupe_fil': 'M50',
    'enfiler_debut': True,          # enfilage écrit au premier trou aussi (comme TAPE CUT)
    'g92_trous': True,              # G92 au point de chaque trou (comme TAPE CUT), pas seulement au premier
    'arret': 'M00',                 # arrêt avant la coupe d'une attache
    'fin': 'M30',
    'retour': 'depart',             # après la dernière coupe du fil : 'depart' (1er trou), 'zero' (X0 Y0), 'aucun'
    'gauche': 'G41',
    'droite': 'G42',
    'sans': 'G40',
    'mot_decalage': 'D',
    'cone_gauche': 'G51',
    'cone_droite': 'G52',
    'cone_sans': 'G50',
    'mot_angle': 'T',
    'arcs': True,
    'inverser_uv': False,
    'epaisseur': 0.0,               # hauteurs (mm) : 0, celle de l'opération
    'plan': -1.0,                   # plan de programmation au-dessus du dessous de la pièce ; négatif : celui de l'op.
    'guides': 0.0,                  # distance entre guides ; 0 : celle de l'opération
    'u': 0.0,                       # U V proposés pour un forçage
    'v': 0.0,
    'uv_mode': 'modal',             # 'modal' : jusqu'à la prochaine déclaration ; 'ponctuel' : sur ce point seulement
    'uv_retour': 'precedent',       # après un forçage ponctuel : 'precedent' (U V d'avant) ou 'zero' (U0 V0)
    'forcages': [],                 # [{'ligne': n, 'u', 'v', 'mode': '' | 'modal' | 'ponctuel', 'x', 'y' (vérifiés)}]
    'extension': '.U01',
    'autres_parcours': 'tracer',    # parcours qui ne sont pas de l'électroérosion (07/12) : 'tracer' (tracés et
                                    # contours : le fil sur leur tracé), 'tous', 'ignorer'
    'uv_sur': 'guides',             # contours haut et bas : 'guides' (écart de la tête du haut sur la distance entre
                                    # guides) ou 'epaisseur' (mode de dépouille 11 du manuel, rfanuc3)
    'mode_11': 'M15 P11',           # ligne du mode de dépouille 11, avant le premier G92 (`uv_sur` 'epaisseur')
    'hauteurs_g92': False,          # épaisseur I et plan J sur chaque G92 (sinon : l'écran de dépouille de la machine)
}
CHOICES = {'retour': ('depart', 'zero', 'aucun'), 'uv_mode': ('modal', 'ponctuel'), 'uv_retour': ('precedent', 'zero'),
           'autres_parcours': ('tracer', 'tous', 'ignorer'), 'uv_sur': ('guides', 'epaisseur')}
#: extensions proposées (le contenu est le même : .U01 comme FANUC TAPE CUT, .NC si la machine le demande)
EXTENSIONS = ('.U01', '.NC')
#: natures d'opération écrites d'office en passages du fil (« Tracé » = gravure qui suit le trait, « Découpe » =
#: contour) ; les autres (poche, perçage…) seulement avec `autres_parcours` 'tous'
TRACE_KINDS = ('gravure', 'contour')
#: marques de `post_options['robocut']` : le dessin garde exprès l'ancien programme ISO (.nc), jamais repassé au U01 ;
#: le dessin est passé de lui-même de l'ISO au U01 (07/12)
ISO_KEPT = 'iso_garde'
MIGRATED = 'passe_u01'
#: le nom montré pour l'ancien post ISO quand un dessin le garde (pas deux « Fanuc Robocut » dans la liste)
OLD_LABEL = 'Fanuc Robocut — ISO (.nc)'
#: réglages de la machine repris du post ISO (`post_options['robocut']`) quand ils n'en ont pas ici
INHERITED = ('decimales', 'inverser_uv', 'arcs', 'arret', 'enfilage', 'coupe_fil', 'gauche', 'droite', 'sans',
             'mot_decalage', 'cone_gauche', 'cone_droite', 'cone_sans', 'mot_angle')
#: numéro de programme le plus grand (O0001 à O9999)
MAX_NUMBER = 9999


def options_of(setup) -> dict:
    """Les réglages du post : `OPTIONS`, ceux de la machine réglés au post ISO (`INHERITED`), puis ceux du dessin
    (types gardés, choix inconnus remis)."""
    o = dict(OPTIONS)
    allopts = (getattr(setup, 'post_options', None) or {}) if setup is not None else {}
    iso = allopts.get(R.KEY) if isinstance(allopts, dict) else None
    if isinstance(iso, dict) and any(k in iso for k in INHERITED):
        ro = R.options_of(setup)
        for k in INHERITED:
            if k in iso and isinstance(ro[k], type(o[k])):
                o[k] = ro[k]
    got = allopts.get(KEY) if isinstance(allopts, dict) else None
    if isinstance(got, dict):
        for k, v in got.items():
            if k not in o or isinstance(v, bool) != isinstance(o[k], bool):
                continue
            if isinstance(v, type(o[k])) or (isinstance(o[k], float) and isinstance(v, int)):
                o[k] = float(v) if isinstance(o[k], float) else v
    for k, allowed in CHOICES.items():
        if o[k] not in allowed:
            o[k] = OPTIONS[k]
    o['decimales'] = max(0, min(4, int(o['decimales'])))     # résolution de la commande : 0,0001 mm
    if not re.fullmatch(r'\.[A-Za-z0-9]{1,8}', str(o['extension'])):     # « U01 », « .n c », vide : celle d'office
        o['extension'] = OPTIONS['extension']
    o['forcages'] = [dict(f) for f in o['forcages'] if isinstance(f, dict)]
    o.update(absolu=True, numeroter=False, pas_numero=10, cone_seul=False)   # ce que lit l'écrivain du post ISO
    return o


def heights(setup, toolpaths) -> dict:
    """Les hauteurs du programme (épaisseur, plan, guides : réglage, sinon celles de la première opération
    d'électroérosion) et le mode des U V forcés : les réglages du calque du programme."""
    from ..wire_edm import KIND, split_wire
    o = options_of(setup)
    r = {}
    for tp in split_wire(toolpaths)[1]:
        cy = next((c for c in tp.cycles if isinstance(c, dict) and c.get('kind') == KIND), None)
        if cy is not None:
            r = cy.get('reglages') or {}
            break
    return {'epaisseur': o['epaisseur'] if o['epaisseur'] > 0 else float(r.get('epaisseur') or 0.0),
            'plan': o['plan'] if o['plan'] >= 0 else float(r.get('plan') or 0.0),
            'guides': o['guides'] if o['guides'] > 0 else float(r.get('guides') or 0.0),
            'uv_mode': o['uv_mode'], 'uv_retour': o['uv_retour'], 'decimales': o['decimales'],
            'uv_sur': o['uv_sur']}


def program_heights(reglages: dict):
    """(I, J) d'un G92 d'après les hauteurs d'une opération, ou None (épaisseur inconnue) : I, l'épaisseur du plan
    de programmation à l'autre face (+ : elle est au-dessus ; − : au-dessous, le plan est le dessus) ; J, la hauteur
    du plan au-dessus de la table (la pièce posée sur la table : le plan au-dessus du dessous de la pièce)."""
    T = float((reglages or {}).get('epaisseur') or 0.0)
    if T <= 0:
        return None
    zp = max(0.0, min(float(reglages.get('plan') or 0.0), T))
    return (T - zp if T - zp > 1e-9 else -T), zp


def _uv_scale(cy, o: dict) -> tuple:
    """(facteur des U V, (I, J) des G92 ou None) d'un cycle : U V comptés sur l'épaisseur (`uv_sur` 'epaisseur') =
    écart de la tête du haut × I ÷ distance entre guides ; sinon tels quels (facteur 1). I J : les hauteurs du
    réglage U01 quand elles y sont données (comme `heights`, le calque), sinon celles de l'opération ; la distance
    entre guides est celle du cycle (celle qui a donné ses U V)."""
    r = cy.get('reglages') or {}
    ij = program_heights({'epaisseur': o['epaisseur'] if o['epaisseur'] > 0 else r.get('epaisseur'),
                          'plan': o['plan'] if o['plan'] >= 0 else r.get('plan')})
    H = float(r.get('guides') or 0.0)
    if o['uv_sur'] != 'epaisseur' or ij is None or H <= 0:
        return 1.0, ij
    return ij[0] / H, ij


def _scaled(q, k: float):
    if k == 1.0 or len(q) < 4:
        return q
    return [q[0], q[1], float(q[2]) * k, float(q[3]) * k] + list(q[4:])


def _iso_marks(setup) -> dict:
    iso = (getattr(setup, 'post_options', None) or {}).get(R.KEY) if setup is not None else None
    return iso if isinstance(iso, dict) else {}


def iso_kept(setup) -> bool:
    """Le dessin garde exprès l'ancien programme ISO (.nc) de la machine (« Garder le programme ISO »)."""
    return bool(_iso_marks(setup).get(ISO_KEPT))


def migrated_here(setup) -> bool:
    """Le dessin est passé de lui-même de l'ancien programme ISO au U01 (il peut y revenir : « Garder l'ISO »)."""
    return bool(_iso_marks(setup).get(MIGRATED))


def migrated(key: str, available) -> str:
    """Le post à prendre à la place de `key` (demande du 07/12) : KEY pour l'ancien post ISO de la machine Fanuc
    Robocut (`robocut` : celui des dessins, des sessions, des modèles d'usinage et du réglage F10 d'avant la 1.152.0)
    quand le U01 est disponible et qu'une machine déclarée le met avant l'ISO — l'ISO n'est alors plus proposé : la clé
    ne vient pas d'un choix fait depuis ; '' sinon (rien à changer). Le dessin qui garde exprès l'ISO : `iso_kept`."""
    if key != R.KEY or KEY not in available:
        return ''
    from .. import machines as MC
    m = MC.of_post(R.KEY)
    return KEY if m is not None and MC.resolve(m, available) == KEY else ''


def _trace_blocks(tp, tol: float = 0.01) -> tuple:
    """(blocs, passes répétées) d'un parcours qui n'est pas de l'électroérosion à fil (un tracé, un contour… — ce
    qu'écrit une fiche machine TypeEdit FANUC TAPE CUT, demande du 07/12) : chaque suite de mouvements d'usinage dans
    la pièce (Z ≤ 0) devient une coupe du fil, enfilé à son départ (trou : G92, enfilage), fil droit, sans décalage
    (G40 G50 remis : le chemin écrit est celui du parcours, comme la sortie W0), fil coupé à la fin ; un rapide ou une
    liaison au-dessus de la pièce (Z > 0) arrête la suite et n'est jamais une coupe, un mouvement seulement vertical
    (descente d'une passe à la suivante) aussi ; arcs aplatis à `tol` (l'écrivain les refait en G2 / G3 à la
    tolérance des arcs, s'il y en a une) ; une suite qui repasse par les mêmes points, dans un sens ou dans l'autre
    (passes en profondeur), n'est écrite qu'une fois."""
    from ..model import arc_sweep
    tol = max(1e-4, float(tol or 0.01))
    runs, cur, prev = [], [], None
    for m in tp.moves:
        vertical = (prev is not None and not m.is_arc and abs(m.x - prev[0]) < 1e-9 and abs(m.y - prev[1]) < 1e-9
                    and abs(m.z - prev[2]) > 1e-9)
        if m.kind == 'rapid' or m.z > 1e-6 or vertical:  # rapide, liaison au-dessus, descente : la suite s'arrête
            if len(cur) > 1:
                runs.append(cur)
            cur = []
        else:
            if not cur and prev is not None:
                cur = [(prev[0], prev[1])]
            pts = [(m.x, m.y)]
            if m.is_arc and prev is not None:
                r, a0, sweep = arc_sweep(prev, m)
                step = 2 * math.acos(max(-1.0, 1 - tol / r)) if r > tol else math.pi / 2
                n = min(720, max(2, math.ceil(abs(sweep) / max(step, 1e-3))))
                pts = [(m.cx + r * math.cos(a0 + sweep * k / n), m.cy + r * math.sin(a0 + sweep * k / n))
                       for k in range(1, n)] + pts
            for q in pts:
                if not cur or math.hypot(q[0] - cur[-1][0], q[1] - cur[-1][1]) > 1e-6:
                    cur.append(q)
        prev = (m.x, m.y, m.z)
    if len(cur) > 1:
        runs.append(cur)
    blocks, seen, repeats = [], set(), 0
    for run in runs:
        sig = tuple((round(x, 3), round(y, 3)) for x, y in run)
        if sig in seen or sig[::-1] in seen:
            repeats += 1
            continue
        seen.add(sig)
        blocks += [{'op': 'rapide', 'pt': [run[0][0], run[0][1]]}, {'op': 'enfiler'}, {'op': 'comp', 'cote': ''},
                   {'op': 'cone', 'cote': ''}, {'op': 'coupe', 'pts': [[x, y] for x, y in run[1:]]},
                   {'op': 'couper_fil'}]
    return blocks, repeats


def kept_number(n: int) -> bool:
    """Un numéro que la commande garde pour elle (O9000 à O9999 : ni modifiés ni sortis — manuel de la Robocut)."""
    from ..fanuc_u01 import RESERVED_NUMBERS
    return RESERVED_NUMBERS[0] <= int(n) <= RESERVED_NUMBERS[1]


def _taper_note(n: int) -> str:
    from ..fanuc_u01 import TAPER_NUMBERS
    a, b = TAPER_NUMBERS
    if a <= n <= b:
        return (f'Fanuc Robocut U01 : O{n:04d} est parmi les numéros que la commande peut récrire d’elle-même (O{a} à '
                f'O{b}, compensation de la dépouille) : en choisir un autre si cette fonction sert sur la machine')
    return ''


def number_of(stem: str, o: dict) -> tuple:
    """(numéro, avertissement ou '') du programme : celui du nom du fichier (« O1234 », « 1234 »), sinon le
    réglage ; hors de 1 à `MAX_NUMBER` (quatre chiffres) ou gardé par la commande (O9000 à O9999, `kept_number`) :
    refusé, le réglage (sinon 1) pris, avec un avertissement ; O8000 à O8999 : pris, avec un avertissement."""
    setting, warn = int(o['numero']), ''
    if not 1 <= setting <= MAX_NUMBER or kept_number(setting):
        warn = (f'Fanuc Robocut U01 : numéro de programme du réglage {setting} hors de O0001 à O{MAX_NUMBER} ou gardé '
                f'par la commande (O9000 à O9999) : O0001 écrit')
        setting = 1
    m = re.fullmatch(r'[Oo]?(\d{1,8})', str(stem or '').strip())
    if not m:
        return setting, warn or _taper_note(setting)
    n = int(m.group(1))
    if 1 <= n <= MAX_NUMBER and not kept_number(n):
        return n, _taper_note(n)
    if 1 <= n <= MAX_NUMBER:
        return setting, (f'Fanuc Robocut U01 : le nom du fichier donne le numéro {n}, gardé par la commande (O9000 à '
                         f'O9999 : ni modifiés ni sortis) : O{setting:04d} écrit (réglage « numero »)')
    return setting, (f'Fanuc Robocut U01 : le nom du fichier donne le numéro {n}, hors de O0001 à O{MAX_NUMBER} '
                     f'(quatre chiffres) : O{setting:04d} écrit (réglage « numero »)')


def next_number(n: int) -> int:
    """Le numéro du programme des attaches : le suivant, sinon 1 (au-delà de `MAX_NUMBER` ou gardé par la
    commande)."""
    m = int(n) + 1
    return m if m <= MAX_NUMBER and not kept_number(m) else 1


class _TapeCut(R._Writer):
    """Les lignes d'un U01 à la façon de TAPE CUT : code de mouvement et coordonnées écrits seulement quand ils
    changent, nombres sans zéros inutiles ; au départ de chaque contour, G90 et l'état entier (compensation,
    dépouille), G1 et la condition d'usinage ; compensation et dépouille annulées sur le mouvement qui suit la
    remise (pas de ligne à part)."""

    def __init__(self, o: dict, four: bool):
        super().__init__(o, four)
        self.mode11 = four and o.get('uv_sur') == 'epaisseur'   # mode de dépouille 11 : ni G50 / G51 / G52 ni T
        self.motion = ''                                 # G0 / G1 / G2 / G3 en vigueur
        self.start = False                               # le prochain mouvement ouvre un contour
        self.home = None                                 # le premier trou (retour de fin)

    def num(self, v: float) -> str:
        from ..fanuc_u01 import fnum
        return fnum(v, self.o['decimales'])

    def words(self, pt, uv: bool = True) -> str:
        x, y = float(pt[0]), float(pt[1])
        u, v = (float(pt[2]), float(pt[3])) if len(pt) >= 4 else (0.0, 0.0)
        if self.o['inverser_uv']:
            u, v = -u, -v
        new = [float(self.num(c)) for c in (x, y, u, v)]
        old = self.pos
        if not (self.four and uv):
            new[2:] = list(old[2:]) if old is not None else [0.0, 0.0]
        out = []
        for i, letter in enumerate('XYUV'):
            if i >= 2 and not (self.four and uv):
                break
            if old is None or abs(new[i] - old[i]) > 1e-9:
                out.append(f'{letter}{self.num(new[i])}')
        self.pos = tuple(new)
        return ' '.join(out)

    def modal(self) -> str:
        if self.mode11:                                  # refusés par la commande en mode 11 : jamais écrits
            self.cone = self.want_cone
        return super().modal()

    def _condition(self) -> str:
        o = self.o
        c = o['condition_depouille'] if self.cone[0] and o['condition_depouille'] > 0 else o['condition']
        return f'{o["mot_condition"]}{int(c)}' if c > 0 else ''

    def move(self, code: str, pt) -> None:
        code = {'G00': 'G0', 'G01': 'G1', 'G02': 'G2', 'G03': 'G3'}.get(code, code)
        if self.start and code == 'G1':                  # départ du contour : l'état entier
            self.comp, self.cone = ('?', -1), ('?', -1.0)
            m = self.modal()
            line = ' '.join(w for w in ('G90', m, 'G1', self.words(pt), self._condition()) if w)
            self.start = False
        else:
            m = self.modal()
            w = self.words(pt)
            if not m and not w:                          # mouvement nul
                return
            line = ' '.join(x for x in (m, code if code != self.motion else '', w) if x)
        self.motion = code
        self.emit(line)

    def arc(self, pt, cx: float, cy: float, cw: bool) -> None:
        i, j = cx - self.pos[0], cy - self.pos[1]
        m = self.modal()
        code = 'G2' if cw else 'G3'
        x, y = float(self.num(pt[0])), float(self.num(pt[1]))
        self.emit(' '.join(w for w in (m, code if code != self.motion else '',
                                       f'X{self.num(x)} Y{self.num(y)} I{self.num(i)} J{self.num(j)}') if w))
        self.motion = code
        self.pos = (x, y, self.pos[2], self.pos[3])
        self.arcs += 1

    def cut(self, pts) -> None:
        if pts and self.start:                           # le départ du contour : toujours une droite (G1)
            pts = [[float(v) for v in q] for q in pts]
            self.move('G01', pts[0])
            pts = pts[1:]
        super().cut(pts)

    def plane(self) -> None:                             # TAPE CUT n'écrit pas G17
        pass

    def reset(self, force: bool = False) -> None:
        """Compensation et dépouille annulées sur le mouvement qui suit (U V ramenés à 0 par ses mots)."""
        self.want_comp = ('', 0)
        self.want_cone = ('', 0.0)

    def hole(self, pt, ij=None) -> None:
        """Un trou : G92 à son point (le premier, puis chaque trou si `g92_trous`) ; en mode de dépouille 11, la ligne
        du mode (`mode_11`) avant le premier, l'épaisseur I et le plan J (`ij`) sur chacun, sans U V — I J aussi avec
        `hauteurs_g92`."""
        first = self.home is None
        if first:
            self.home = (float(pt[0]), float(pt[1]))
            if self.mode11 and self.o['mode_11'].strip():
                self.emit(self.o['mode_11'].strip())
        if first or self.o['g92_trous']:
            line = f'G92 X{self.num(pt[0])} Y{self.num(pt[1])}'
            if self.four and not self.mode11:
                line += f' U{self.num(0)} V{self.num(0)}'
            if ij is not None and (self.mode11 or self.o['hauteurs_g92']):
                line += f' I{self.num(ij[0])} J{self.num(ij[1])}'
            self.emit(line)
        self.pos = (float(self.num(pt[0])), float(self.num(pt[1])), 0.0, 0.0)

    def finish(self) -> None:
        """Après la dernière coupe du fil : retour (`retour`), compensation et dépouille annulées, fin, %."""
        o = self.o
        self.reset()
        if o['retour'] == 'depart' and self.home is not None:
            self.move('G00', [self.home[0], self.home[1], 0.0, 0.0])
        elif o['retour'] == 'zero':
            self.move('G00', [0.0, 0.0, 0.0, 0.0])
        else:
            m = self.modal()
            back = self.four and self.pos is not None and (abs(self.pos[2]) > 1e-12 or abs(self.pos[3]) > 1e-12)
            if back:
                self.move('G00', [self.pos[0], self.pos[1], 0.0, 0.0] if self.pos else [0.0, 0.0, 0.0, 0.0])
            elif m:
                self.emit(m)
        self.emit(o['fin'])
        self.emit('%')


def _blocks(w: _TapeCut, blocks: list, regs: dict) -> None:
    """Les blocs d'un cycle (`cam.wire_edm`) en lignes TAPE CUT."""
    o = w.o
    for b in blocks:
        op = b.get('op')
        if op == 'rapide':
            if w.home is not None:
                w.move('G00', b['pt'])
            w.hole(b['pt'], b.get('ij'))
        elif op == 'enfiler':
            if not w.threaded:
                w.emit(o['enfilage'])
            w.threaded = True
            w.start = True
        elif op == 'couper_fil':
            w.emit(o['coupe_fil'])
            w.threaded = False
        elif op == 'comp':
            side = b.get('cote') or ''
            d = regs.get(round(float(b.get('valeur') or 0.0), 4), int(b.get('d') or 0)) if side else 0
            w.want_comp = (side, d)
        elif op == 'remise':
            w.reset()
        elif op == 'cone':
            side = b.get('cote') or ''
            w.want_cone = (side, float(b.get('angle') or 0.0)) if side and float(b.get('angle') or 0) > 0 \
                else ('', 0.0)
        elif op == 'arret':
            w.emit('M00' if b.get('ferme') else o['arret'])      # pièce libérée : jamais un arrêt optionnel
        elif op == 'coupe':
            w.cut(b.get('pts') or [])


def _program(o: dict, four: bool, tol: float, dvals: dict, number: int, title: str, hts: dict,
             blocks: list, regs: dict) -> tuple:
    """(texte, écrivain, avertissements) d'un programme U01."""
    w = _TapeCut(o, four)
    w.tol = tol
    w.dvals = dvals
    warns = []
    w.emit('%')
    w.emit(f'O{number:04d}' + (' ' + R._comment(title) if o['titre'] and title else ''))
    if o['ligne_g10'].strip():
        w.emit(o['ligne_g10'].strip())
    if o['ligne_hauteurs'].strip():
        try:
            w.emit(o['ligne_hauteurs'].strip().format(epaisseur=w.num(hts['epaisseur']), plan=w.num(hts['plan']),
                                                      guides=w.num(hts['guides'])))
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):   # {epaisseur.x}, {0}, {plan:q}…
            warns.append('Fanuc Robocut U01 : ligne des hauteurs illisible (réglage « ligne_hauteurs »), pas écrite')
    if not o['enfiler_debut']:
        w.threaded = True                                # fil enfilé avant le départ : pas de M60 au premier trou
    _blocks(w, blocks, regs)
    w.finish()
    return '\n'.join(w.lines), w, warns


def write(toolpaths, setup, *, title: str = '', machine=None, stem: str = 'programme', box_mm=None) -> PostResult:
    """Le programme U01 (format TAPE CUT W0) des parcours d'électroérosion à fil ; les tracés et contours en passages
    du fil sur leur tracé (`autres_parcours` 'tracer' ; 'tous' : tout parcours ; `_trace_blocks`), les autres laissés
    de côté (les noms des tracés : `PostResult.traced`). Attaches coupées « à part » : un second fichier
    `<nom>_attaches.U01`. Un avertissement bloquant : rien n'est écrit. Les U V forcés du réglage sont récrits sur
    leurs lignes."""
    from ..fanuc_u01 import apply_forcings, review
    from ..wire_edm import BLOCKING, KIND, split_wire
    o = options_of(setup)
    warnings = ['Fanuc Robocut U01 : format de FANUC TAPE CUT (W0) repris d\'un exemple — à vérifier sur la machine '
                'avant le premier usinage']
    others, wire = split_wire(toolpaths)
    mode = o['autres_parcours']                          # parcours ordinaires : le fil sur leur tracé (07/12)
    kinds = {op.id: op.kind for op in (getattr(setup, 'operations', None) or ())}
    traced, repeats = {}, 0
    for tp in others:
        if mode == 'tous' or (mode == 'tracer' and kinds.get(tp.op_id) in TRACE_KINDS):
            blocks, n = _trace_blocks(tp, float(getattr(setup, 'tolerance', 0.01) or 0.01))
            if blocks:
                traced[id(tp)] = blocks
                repeats += n
    names = [tp.name or 'parcours' for tp in others if id(tp) in traced]
    if traced:
        warnings.append(f"Fanuc Robocut U01 : {len(traced)} parcours qui ne sont pas de l'électroérosion à fil "
                        f"({', '.join(f'« {n} »' for n in names)}) écrits comme des passages du fil sur leur tracé, "
                        "comme le fait une fiche machine TypeEdit : fil droit, enfilé au départ de chaque tracé, sans "
                        "décalage (le chemin du parcours), sans attache ni contrôle des chutes — vérifier les trous "
                        "d'enfilage (réglage « autres_parcours » : « ignorer » pour ne pas les écrire)")
    if repeats:
        warnings.append(f'Fanuc Robocut U01 : {repeats} passe(s) qui repassent au même endroit (profondeurs) : '
                        'écrites une fois')
    if len(others) > len(traced):
        warnings.append(f"{len(others) - len(traced)} parcours qui ne sont pas de l'électroérosion à fil : pas écrits"
                        + (" (ni tracé ni contour : réglage « autres_parcours » « tous » pour les écrire aussi)"
                           if mode == 'tracer' else ''))
    if not wire and not traced:
        return PostResult('', warnings + ['aucun parcours d\'électroérosion à fil à écrire'], o['extension'])
    main, apart, cys, blockers = [], [], [], []
    wired = {id(tp) for tp in wire}
    for tp in toolpaths:                                 # dans l'ordre des parcours : tracés et cycles du fil
        if id(tp) in traced:
            main += traced[id(tp)]
        if id(tp) not in wired:
            continue
        cy = next(c for c in tp.cycles if isinstance(c, dict) and c.get('kind') == KIND)
        blockers += R._blockers(tp, cy, setup)
        dx, dy, _gap = R._shift(tp, cy)
        k, ij = _uv_scale(cy, o)                         # U V sur l'épaisseur (mode 11), I J des G92

        def moved(blocks, dx=dx, dy=dy, k=k, ij=ij):
            out = []
            for b in blocks:
                b = dict(b)
                if 'pt' in b:
                    b['pt'] = _scaled(R._moved(b['pt'], dx, dy), k)
                if 'pts' in b:
                    b['pts'] = [_scaled(R._moved(q, dx, dy), k) for q in b['pts']]
                if b.get('op') == 'rapide':
                    b['ij'] = ij
                out.append(b)
            return out
        cys.append(cy)
        main += moved(cy.get('blocs') or [])
        (apart if (cy.get('reglages') or {}).get('attache_coupe') == 'apart' else main).extend(
            moved(cy.get('attaches') or []))
    items = [(tp.name or 'électroérosion', cy, any(str(w).startswith(BLOCKING) and 'déjà détaché' in w
                                                   for w in tp.warnings)) for tp, cy in zip(wire, cys)]
    blockers += R._whole(items, [(getattr(tp, 'uid', ''), n, f) for tp, (n, _cy, f) in zip(wire, items)])
    if blockers:                                         # le fil ou la pièce en danger : rien n'est écrit
        return PostResult('', blockers + warnings, o['extension'])
    four = any(abs(float(q[2])) > 1e-12 or abs(float(q[3])) > 1e-12
               for b in main + apart for q in ([b['pt']] if 'pt' in b else []) + list(b.get('pts') or [])
               if len(q) >= 4)
    mode11 = four and o['uv_sur'] == 'epaisseur'
    if mode11 or o['hauteurs_g92']:                      # I sur chaque G92 (manuel) : les tracés, sans cycle à eux,
        ij0 = next((b['ij'] for b in main + apart        # prennent ceux du premier cycle
                    if b.get('op') == 'rapide' and b.get('ij')), None)
        for b in main + apart:
            if b.get('op') == 'rapide' and not b.get('ij'):
                b['ij'] = ij0
        if mode11 and ij0 is None:
            warnings.append("Fanuc Robocut U01 : mode de dépouille 11 sans épaisseur connue (ni dans les réglages du "
                            "programme U01, ni dans l'opération) : G92 écrits sans I J, que la commande exige dans ce "
                            "mode — donner l'épaisseur et le plan")
    tapered =[b for b in main + apart if b.get('op') == 'cone' and b.get('cote') and float(b.get('angle') or 0) > 0]
    if mode11 and tapered:                               # G51 / G52 T refusés en mode 11 : jamais avalés en silence
        return PostResult('', [f"{BLOCKING} : Fanuc Robocut U01 : une dépouille par angle (G51 / G52 T) et des "
                               "contours haut et bas dans le même programme, avec « U V des contours haut et bas » › "
                               "« écart du fil sur l'épaisseur » (mode de dépouille 11) : la commande refuse G51 / G52 "
                               "dans ce mode — écrire ces opérations dans deux programmes, ou garder l'écart de la "
                               "tête sur la distance entre guides"] + warnings, o['extension'])
    if mode11:
        warnings.append('Fanuc Robocut U01 : contours haut et bas en mode de dépouille 11 du manuel (ligne « '
                        + o['mode_11'].strip() + ' » avant le premier G92, épaisseur I et plan J sur chaque G92, U V = '
                        "écart du fil du plan de programmation à l'autre face, ni G50 / G51 / G52 ; arcs écrits en "
                        "droites : un arc y demande aussi l'écart de son centre, K L) — à vérifier sur la machine")
    elif four:
        warnings.append("Fanuc Robocut U01 : contours haut et bas — U V écrits en écart de la tête du haut sur la "
                        "distance entre guides ; le manuel de la Robocut compte les U V d'un programme sur "
                        "l'épaisseur de la pièce (mode de dépouille 11) : réglage « U V des contours haut et bas » › "
                        "« écart du fil sur l'épaisseur », à confirmer sur la machine")
    regs = R._registers(main + apart)
    if regs:
        warnings.append('Fanuc Robocut U01 : compensation par la commande (G41 / G42) — régler sur la machine les '
                        'registres ' + ', '.join(f'{o["mot_decalage"]}{i} = {d:.4f} mm' for d, i in regs.items()) +
                        ' ; TAPE CUT (W0) écrit le chemin du fil (G40) : « Décalage du fil : Calculé ici » pour '
                        'la même forme')
    tol = float(getattr(setup, 'arc_fit', 0.0) or 0.0) if o['arcs'] else 0.0
    if o['decimales'] < 3 or mode11:                    # mode 11 : droites seules (un arc y demande K L)
        tol = 0.0
    hts = heights(setup, wire)
    number, nwarn = number_of(stem, o)
    if nwarn:
        warnings.append(nwarn)
    dvals = {i: d for d, i in regs.items()}
    text, w, warns = _program(o, four, tol, dvals, number, title, hts, main, regs)
    text, fwarns = apply_forcings(text, o['forcages'], o['uv_mode'], o['uv_retour'], o['decimales'])
    warnings += warns + fwarns + review(text, 'Fanuc Robocut U01')
    text += '\n'
    files = [(stem + o['extension'], text)]
    tight = list(w.tight)
    if apart:
        t2, w2, warns2 = _program(o, four, tol, dvals, next_number(number),
                                  (title or 'programme') + ' attaches', hts, apart, regs)
        files.append((stem + '_attaches' + o['extension'], t2 + '\n'))
        warnings += warns2 + review(t2, 'Fanuc Robocut U01 (attaches)')
        warnings += ['attaches coupées dans un programme à part : ' + files[-1][0] +
                              ' (fil à placer au trou de départ de la première attache)']
        tight += w2.tight
    if tight:
        r, x, y, off, d = tight[0]
        warnings.append(f'Fanuc Robocut U01 : {len(tight)} arc(s) concave(s) pas plus grand(s) que le décalage du fil '
                        f'(le premier : rayon {r:.3f} mm en X {x:.3f} Y {y:.3f}, décalage {off:.3f} mm, D{d}) : '
                        'écrits en droites ; agrandir ces rayons du dessin')
    res = PostResult(text, warnings, o['extension'], files=files)
    res.traced = names                                   # les parcours écrits en passages du fil (avis, 07/12)
    return res


write.wire_edm = True                                    # électroérosion à fil : ce post écrit les cycles fil_edm
write.u01_layer = heights                                # le programme écrit va dans un calque (`cam.fanuc_u01`)


def register(api) -> None:
    """Déclaration par un plugin : le post-processeur U01 et la fenêtre de ses réglages (ruban FAO, groupe Robocut,
    machine Fanuc Robocut)."""
    api.add_post(KEY, LABEL, write)
    try:
        api.add_action('robocut_u01_reglages', 'Réglages du programme U01…', lambda win: _settings(win),
                       tab='FAO', group='Robocut', icon='settings',
                       tip='Hauteurs (épaisseur, plan de programmation, guides), U V forcés et leur durée '
                           '(jusqu’à la prochaine déclaration, ou sur ce point seulement), points forcés',
                       posts=('robocut', KEY))
    except TypeError:                                    # API sans `posts` : toujours montrée
        api.add_action('robocut_u01_reglages', 'Réglages du programme U01…', lambda win: _settings(win),
                       tab='FAO', group='Robocut', icon='settings')


def _settings(win):
    from ...ui import u01_dialog
    return u01_dialog.edit(win)
