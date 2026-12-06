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
  chaque génération, chacun vérifié par le point X Y de sa ligne (`cam.fanuc_u01.apply_forcings`).

Après l'écriture, le panneau FAO pose le programme dans un calque à lui (`write.u01_layer`, `cam.fanuc_u01`).
**Rien n'a été essayé sur une machine** : les questions ouvertes sont dans les notes du round.
"""
from __future__ import annotations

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
}
CHOICES = {'retour': ('depart', 'zero', 'aucun'), 'uv_mode': ('modal', 'ponctuel'), 'uv_retour': ('precedent', 'zero')}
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
    o['decimales'] = max(0, min(6, int(o['decimales'])))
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
            'uv_mode': o['uv_mode'], 'uv_retour': o['uv_retour'], 'decimales': o['decimales']}


def number_of(stem: str, o: dict) -> tuple:
    """(numéro, avertissement ou '') du programme : celui du nom du fichier (« O1234 », « 1234 »), sinon le
    réglage ; hors de 1 à `MAX_NUMBER` (quatre chiffres) : refusé, le réglage (sinon 1) pris, avec un avertissement."""
    setting, warn = int(o['numero']), ''
    if not 1 <= setting <= MAX_NUMBER:
        warn = (f'Fanuc Robocut U01 : numéro de programme du réglage {setting} hors de O0001 à O{MAX_NUMBER} : '
                f'O0001 écrit')
        setting = 1
    m = re.fullmatch(r'[Oo]?(\d{1,8})', str(stem or '').strip())
    if not m:
        return setting, warn
    n = int(m.group(1))
    if 1 <= n <= MAX_NUMBER:
        return n, ''
    return setting, (f'Fanuc Robocut U01 : le nom du fichier donne le numéro {n}, hors de O0001 à O{MAX_NUMBER} '
                     f'(quatre chiffres) : O{setting:04d} écrit (réglage « numero »)')


class _TapeCut(R._Writer):
    """Les lignes d'un U01 à la façon de TAPE CUT : code de mouvement et coordonnées écrits seulement quand ils
    changent, nombres sans zéros inutiles ; au départ de chaque contour, G90 et l'état entier (compensation,
    dépouille), G1 et la condition d'usinage ; compensation et dépouille annulées sur le mouvement qui suit la
    remise (pas de ligne à part)."""

    def __init__(self, o: dict, four: bool):
        super().__init__(o, four)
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

    def hole(self, pt) -> None:
        """Un trou : G92 à son point (le premier, puis chaque trou si `g92_trous`)."""
        first = self.home is None
        if first:
            self.home = (float(pt[0]), float(pt[1]))
        if first or self.o['g92_trous']:
            self.emit(f'G92 X{self.num(pt[0])} Y{self.num(pt[1])}' +
                      (f' U{self.num(0)} V{self.num(0)}' if self.four else ''))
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
            w.hole(b['pt'])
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
            w.emit(o['arret'])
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
    """Le programme U01 (format TAPE CUT W0) des parcours d'électroérosion à fil ; les autres parcours sont laissés
    de côté. Attaches coupées « à part » : un second fichier `<nom>_attaches.U01`. Un avertissement bloquant : rien
    n'est écrit. Les U V forcés du réglage sont récrits sur leurs lignes."""
    from ..fanuc_u01 import apply_forcings
    from ..wire_edm import BLOCKING, KIND, split_wire
    o = options_of(setup)
    warnings = ['Fanuc Robocut U01 : format de FANUC TAPE CUT (W0) repris d\'un exemple — à vérifier sur la machine '
                'avant le premier usinage']
    others, wire = split_wire(toolpaths)
    if others:
        warnings.append(f'{len(others)} parcours qui ne sont pas de l\'électroérosion à fil : pas écrits')
    if not wire:
        return PostResult('', warnings + ['aucun parcours d\'électroérosion à fil à écrire'], o['extension'])
    main, apart, cys, blockers = [], [], [], []
    for tp in wire:
        cy = next(c for c in tp.cycles if isinstance(c, dict) and c.get('kind') == KIND)
        blockers += R._blockers(tp, cy, setup)
        dx, dy, _gap = R._shift(tp, cy)

        def moved(blocks, dx=dx, dy=dy):
            out = []
            for b in blocks:
                b = dict(b)
                if 'pt' in b:
                    b['pt'] = R._moved(b['pt'], dx, dy)
                if 'pts' in b:
                    b['pts'] = [R._moved(q, dx, dy) for q in b['pts']]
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
    regs = R._registers(main + apart)
    if regs:
        warnings.append('Fanuc Robocut U01 : compensation par la commande (G41 / G42) — régler sur la machine les '
                        'registres ' + ', '.join(f'{o["mot_decalage"]}{i} = {d:.4f} mm' for d, i in regs.items()) +
                        ' ; TAPE CUT (W0) écrit le chemin du fil (G40) : « Décalage du fil : Calculé ici » pour '
                        'la même forme')
    tol = float(getattr(setup, 'arc_fit', 0.0) or 0.0) if o['arcs'] else 0.0
    if o['decimales'] < 3:
        tol = 0.0
    hts = heights(setup, wire)
    number, nwarn = number_of(stem, o)
    if nwarn:
        warnings.append(nwarn)
    dvals = {i: d for d, i in regs.items()}
    text, w, warns = _program(o, four, tol, dvals, number, title, hts, main, regs)
    text, fwarns = apply_forcings(text, o['forcages'], o['uv_mode'], o['uv_retour'], o['decimales'])
    warnings += warns + fwarns
    text += '\n'
    files = [(stem + o['extension'], text)]
    tight = list(w.tight)
    if apart:
        t2, w2, warns2 = _program(o, four, tol, dvals, number + 1 if number < MAX_NUMBER else 1,
                                  (title or 'programme') + ' attaches', hts, apart, regs)
        files.append((stem + '_attaches' + o['extension'], t2 + '\n'))
        warnings += warns2 + ['attaches coupées dans un programme à part : ' + files[-1][0] +
                              ' (fil à placer au trou de départ de la première attache)']
        tight += w2.tight
    if tight:
        r, x, y, off, d = tight[0]
        warnings.append(f'Fanuc Robocut U01 : {len(tight)} arc(s) concave(s) pas plus grand(s) que le décalage du fil '
                        f'(le premier : rayon {r:.3f} mm en X {x:.3f} Y {y:.3f}, décalage {off:.3f} mm, D{d}) : '
                        'écrits en droites ; agrandir ces rayons du dessin')
    return PostResult(text, warnings, o['extension'], files=files)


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
