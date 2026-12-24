"""Page PDF du devis (demande du 28/11 : « Devis propose aussi sa page PDF totalement paramétrable, BaT peut
l'imprimer en page 2 »).

Une page (A4 d'office), toute réglable (`QuoteLayout`) : en-tête (logo, nom et coordonnées de l'entreprise, client
et ses coordonnées tirées du carnet de clients, son logo), titre, numéro et date, tableau des lignes (colonnes
choisies et rangées : désignation, quantité, prix unitaire, total, temps, matière…, leurs intitulés), totaux (HT,
remise, TVA réglable, TTC), conditions et pied de page en texte libre, police et tailles, couleurs, marges, format
et orientation. Les réglages se gardent (`devis_page/mise_en_page`) et en modèles nommés (`devis_page/modeles`) ;
d'office, une page neutre, en noir, sans aucune donnée d'entreprise.

Le devis lui-même vient d'un plugin (`Api.add_quote`) ou de la fenêtre qui l'a calculé : un dict

    {'titre', 'numero', 'date', 'client', 'client_info' (coordonnées, plusieurs lignes), 'client_logo',
     'reference', 'devise', 'notes', 'lignes': [{'designation', 'quantite', 'prix_unitaire', 'total', 'temps'
     (minutes, ou texte), 'matiere', 'reference', 'unite', 'remise' (%)}]}

Même écriture que le BAT (`io.proof`) : textes en contours vectoriels, PDF écrit par VectorDrive ; le BAT la met en
page 2 de son PDF (« Joindre le devis en page 2 »).

Délais (demande du 08/12 : « Cases à cocher pour les 3 types de délais eux aussi paramétrables et présents dans un
devis à choix multiple (pdf fillable) ») : trois délais (`DELAY_KEYS`) réglés dans la mise en page (libellé, durée,
majoration) ; un devis qui donne `'delais'` ([{'cle', 'total' (HT, avant la remise de la page), 'majoration' (%),
'libelle', 'duree'}], chaque champ facultatif sauf la clé) les montre sous les totaux, chacun avec sa case et son
prix ; dans le PDF, ces cases sont des champs de formulaire que le client coche (`QuoteLayout.fillable`). Ce que le
devis donne passe avant la mise en page ; sans total, le prix est le HT de la page majoré du délai.

Boîte noire (`io.blackbox`) : quand le poste en a une, la mise en page en vigueur est celle qu'elle scelle
(`saved_layout`) ; elle n'est réglable qu'en mode direction.

23/12 : une ligne peut proposer une option (`'option'` : {'cle', 'libelle', 'total' (HT)}) : sous la ligne, sa case à
cocher et son prix, jamais dans les totaux ; dans le PDF remplissable, un champ « option_<clé> ».

09/12 : chaque champ de la page (`PAGE_FIELDS`) suit l'état que la direction lui donne (`blackbox.policy`) ; ceux
« laissés au technicien » se règlent sur le poste (`CHOICES_KEY`) et passent avant la valeur scellée.

22/12 : frais de port, si le devis en donne (`'port'` : {'montant' (HT), 'libelle', 'logo' (image du transporteur)}) :
une ligne sous les totaux, hors remise, avec la TVA ; comptés dans le prix de chaque délai. Une durée qui finit par
« * » renvoie au pied de page (`DELAY_NOTE`)."""
from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import json
import math
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from ..core import geom, text
from ..core.geom import Affine, Path
from ..i18n import decimal_sep, tr
from . import proof

LAYOUT_KEY = 'devis_page/mise_en_page'                   # la mise en page du moment, en JSON
TEMPLATES_KEY = 'devis_page/modeles'                     # {nom : mise en page}, en JSON
#: colonnes du tableau : clé → (intitulé, alignement, nature) ; leur largeur relative dans `WEIGHTS`
COLUMNS = {'reference': ('Réf.', 'left', 'texte'), 'designation': ('Désignation', 'left', 'texte'),
           'matiere': ('Matière', 'left', 'texte'), 'quantite': ('Qté', 'right', 'nombre'),
           'unite': ('Unité', 'left', 'texte'), 'temps': ('Temps', 'right', 'temps'),
           'prix_unitaire': ('Prix unitaire HT', 'right', 'prix'), 'remise': ('Remise', 'right', 'pct'),
           'total': ('Total HT', 'right', 'prix')}
WEIGHTS = {'reference': 1.2, 'designation': 4.0, 'matiere': 1.6, 'quantite': 0.8, 'unite': 0.8, 'temps': 1.1,
           'prix_unitaire': 1.6, 'remise': 0.9, 'total': 1.6}
DEFAULT_COLUMNS = ('designation', 'quantite', 'prix_unitaire', 'total')
ORIENTATIONS = ('portrait', 'paysage')
COMPANY_SIDES = ('gauche', 'droite')
#: bornes des réglages (mm, %, décimales)
MARGIN = (0.0, 60.0)
SIZE = (1.0, 30.0)
LOGO = (0.0, 60.0)
RATE = (0.0, 100.0)
DECIMALS = (0, 4)
#: les trois délais du devis (08/12) : clé → libellé et durée d'office (ceux d'une case laissée vide)
DELAY_KEYS = ('standard', 'eco', 'garanti')
DELAY_LABELS = {'standard': 'Standard', 'eco': 'Éco', 'garanti': 'Garanti'}
DELAY_DURATIONS = {'standard': '5 jours ouvrés au plus*', 'eco': '5 à 10 jours ouvrés*', 'garanti': 'prioritaire'}
DELAY_NOTE = '* Délai en jours ouvrés.'                  # 22/12 : au pied de page, si une durée finit par « * »
MAJORATION = (-90.0, 500.0)                              # bornes de la majoration d'un délai (%)
#: champs de la page sous boîte noire (09/12) : clé → (libellé, réglages de `QuoteLayout` qu'il couvre)
PAGE_FIELDS = {
    'title': ('Titre', ('title',)),
    'show_fields': ('Numéro, date, référence et client montrés',
                    ('show_number', 'show_date', 'show_reference', 'show_client', 'client_logo')),
    'entete': ('En-tête (logo, entreprise)', ('logo', 'logo_h', 'company', 'company_side')),
    'tableau': ('Tableau (colonnes, traits)', ('columns', 'labels', 'grid', 'zebra')),
    'totaux': ('Totaux HT et TTC, devise, décimales', ('show_ht', 'show_ttc', 'currency', 'decimals')),
    'remise': ('Remise sur le total', ('discount',)),
    'tva': ('TVA', ('show_tva', 'tva')),
    'conditions': ('Conditions', ('conditions',)),
    'footer': ('Pied de page', ('footer',)),
    'delais': ('Délais à cocher', ('show_delays', 'fillable', 'delays_title', 'delays')),
    'style': ('Style (police, tailles, couleurs, marges, format)',
              ('font', 'size_title', 'size_company', 'size_text', 'size_small', 'color_text', 'color_accent',
               'color_header', 'color_lines', 'margin_top', 'margin_bottom', 'margin_left', 'margin_right', 'page',
               'orientation')),
}
CHOICES_KEY = 'devis_page/choix'                         # sous boîte noire : les champs laissés au technicien


@dataclass
class QuoteLayout:
    page: str = 'A4'                     # A4, A3, A5, Letter (`proof.PAGES`)
    orientation: str = 'portrait'        # portrait, paysage
    margin_top: float = 15.0             # mm
    margin_bottom: float = 15.0
    margin_left: float = 15.0
    margin_right: float = 15.0
    font: str = proof.FONT
    size_text: float = 3.0               # hauteur des textes (mm) : tableau, numéro, client
    size_title: float = 7.0              # titre
    size_company: float = 3.6            # 1re ligne de l'entreprise (son nom)
    size_small: float = 2.4              # conditions, remarques, pied de page
    color_text: str = '#000000'
    color_accent: str = '#000000'        # titre, intitulés du tableau, total TTC
    color_header: str = '#e6e6e6'        # fond des intitulés du tableau ; vide : sans fond
    color_lines: str = '#808080'         # traits du tableau
    logo: str = ''                       # logo de l'entreprise (image ou dessin), en haut à gauche
    logo_h: float = 18.0                 # sa hauteur (mm) ; 0 : sans logo
    company: str = ''                    # nom et coordonnées de l'entreprise, une ligne par ligne
    company_side: str = 'gauche'         # 'gauche' : à côté du logo ; 'droite' : contre la marge de droite
    show_client: bool = True             # le client et ses coordonnées (carnet de clients)
    client_logo: bool = False            # le logo du client (carnet) à côté de son nom
    title: str = ''                      # vide : « Devis »
    show_number: bool = True
    show_date: bool = True
    show_reference: bool = True
    columns: list = field(default_factory=lambda: list(DEFAULT_COLUMNS))     # dans leur ordre
    labels: dict = field(default_factory=dict)       # intitulés propres de colonnes : {clé : texte}
    grid: bool = True                    # traits entre les lignes et les colonnes
    zebra: bool = False                  # une ligne sur deux sur fond clair
    show_ht: bool = True
    discount: float = 0.0                # remise sur le total (%)
    show_tva: bool = True
    tva: float = 20.0                    # taux de TVA (%)
    show_ttc: bool = True
    currency: str = '€'
    decimals: int = 2
    conditions: str = ''                 # conditions, mentions (texte libre, sous les totaux)
    footer: str = ''                     # pied de page (texte libre, centré au bas de la page)
    show_delays: bool = True             # les délais à cocher, quand le devis en donne (08/12)
    delays_title: str = ''               # vide : « Délai : cochez votre choix »
    delays: list = field(default_factory=lambda: clean_delays([]))   # libellé, durée, majoration des 3 délais
    fillable: bool = True                # cases des délais remplissables dans le PDF (formulaire)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d) -> 'QuoteLayout':
        """Réglages lus (JSON, modèle) : chaque valeur ramenée à son type et à ses bornes ; ce qui manque ou ne se lit
        pas garde sa valeur d'office."""
        out = cls()
        if not isinstance(d, dict):
            return out
        for f in dataclasses.fields(cls):
            if f.name not in d or d[f.name] is None:
                continue
            v, cur = d[f.name], getattr(out, f.name)
            try:
                if f.name == 'delays':
                    setattr(out, f.name, clean_delays(v))
                    continue
                if isinstance(cur, bool):
                    v = v in (True, 'true', 1, '1')
                elif isinstance(cur, int):
                    v = int(float(v))
                elif isinstance(cur, float):
                    v = float(v)
                    if not math.isfinite(v):
                        continue
                elif isinstance(cur, list):
                    v = [str(k) for k in v if str(k) in COLUMNS] if isinstance(v, (list, tuple)) else cur
                    v = list(dict.fromkeys(v))
                elif isinstance(cur, dict):
                    v = {str(k): str(x) for k, x in v.items() if str(k) in COLUMNS} if isinstance(v, dict) else cur
                else:
                    v = str(v)
                    if f.name.startswith('color_') and not (is_color(v) or (f.name == 'color_header' and not v)):
                        continue                         # couleur illisible : celle d'office
            except (TypeError, ValueError, OverflowError):
                continue
            setattr(out, f.name, v)
        return out.bounded()

    def bounded(self) -> 'QuoteLayout':
        """Les valeurs ramenées dans leurs bornes (rend la mise en page) ; un nombre illisible ou infini, une couleur
        qui n'est pas #rrvvbb : la valeur d'office."""
        base = QuoteLayout()

        def clamp(k, lo, hi):
            try:
                v = float(getattr(self, k))
            except (TypeError, ValueError):
                v = float(getattr(base, k))
            if not math.isfinite(v):
                v = float(getattr(base, k))
            return max(lo, min(hi, v))
        for k in ('margin_top', 'margin_bottom', 'margin_left', 'margin_right'):
            setattr(self, k, clamp(k, *MARGIN))
        for k in ('size_text', 'size_title', 'size_company', 'size_small'):
            setattr(self, k, clamp(k, *SIZE))
        self.logo_h = clamp('logo_h', *LOGO)
        self.tva, self.discount = clamp('tva', *RATE), clamp('discount', *RATE)
        self.decimals = int(clamp('decimals', *DECIMALS))
        for k in ('color_text', 'color_accent', 'color_header', 'color_lines'):
            v = str(getattr(self, k) or '').strip()
            setattr(self, k, v if is_color(v) or (k == 'color_header' and not v) else getattr(base, k))
        if self.page not in proof.PAGES:
            self.page = 'A4'
        if self.orientation not in ORIENTATIONS:
            self.orientation = 'portrait'
        if self.company_side not in COMPANY_SIDES:
            self.company_side = 'gauche'
        if not str(self.font or '').strip():
            self.font = proof.FONT
        self.delays = clean_delays(self.delays)
        return self


def clean_delays(v) -> list:
    """Les trois délais, dans l'ordre de `DELAY_KEYS` : [{'cle', 'libelle', 'duree', 'majoration'}] ; libellé et
    durée vides : ceux d'office ; majoration bornée ; ce qui manque ou ne se lit pas : sa valeur d'office."""
    got = {}
    for x in (v if isinstance(v, (list, tuple)) else ()):
        if isinstance(x, dict) and str(x.get('cle')) in DELAY_KEYS:
            got.setdefault(str(x['cle']), x)
    out = []
    for k in DELAY_KEYS:
        x = got.get(k, {})
        m = max(MAJORATION[0], min(MAJORATION[1], _num(x.get('majoration'), 0.0)))
        out.append({'cle': k, 'libelle': str(x.get('libelle') or '').strip(),
                    'duree': str(x.get('duree') or '').strip(), 'majoration': m})
    return out


# --- réglages et modèles ---------------------------------------------------------------------------------------------
def _settings(settings=None):
    if settings is not None:
        return settings
    from ..portable import settings as app_settings
    return app_settings()


def saved_layout(settings=None) -> QuoteLayout:
    """La mise en page en vigueur : celle scellée dans la boîte noire du devis si le poste en a une (`io.blackbox` ;
    lève `BlackBoxError`, message clair, si elle est inutilisable : le devis est refusé), sinon la dernière réglée sur
    le poste ; d'office, la page neutre."""
    from . import blackbox
    s = _settings(settings)
    sealed = blackbox.section(blackbox.PAGE_SECTION, s)
    if sealed is not None:                               # 09/12 : + les champs laissés au technicien
        d = dict(sealed)
        local = choices(s)
        for key in free_fields(s):
            d.update({a: local[a] for a in PAGE_FIELDS[key][1] if a in local})
        return QuoteLayout.from_dict(d)
    return settings_layout(s)


def sealed_layout(settings=None) -> QuoteLayout | None:
    """La mise en page scellée dans la boîte noire, sans les champs du technicien (mode direction) ; None sans
    boîte noire. Lève `BlackBoxError`."""
    from . import blackbox
    sealed = blackbox.section(blackbox.PAGE_SECTION, _settings(settings))
    return None if sealed is None else QuoteLayout.from_dict(sealed)


def free_fields(settings=None) -> list:
    """Les champs de la page laissés au technicien par la boîte noire ([] sans boîte noire). Lève
    `BlackBoxError`."""
    from . import blackbox
    got = blackbox.policy(blackbox.PAGE_SECTION, _settings(settings)) or {}
    return [k for k in PAGE_FIELDS if got.get(k) == blackbox.FREE]


def choices(settings=None) -> dict:
    """Les réglages du technicien sous boîte noire (`CHOICES_KEY`) : {réglage : valeur}."""
    try:
        d = json.loads(str(_settings(settings).value(CHOICES_KEY, '') or '{}'))
    except (ValueError, TypeError):
        d = {}
    return d if isinstance(d, dict) else {}


def save_choices(layout: QuoteLayout, settings=None) -> bool:
    """Sous boîte noire : les champs laissés au technicien gardés sur le poste (jamais dans la boîte, ni les
    autres champs) ; une valeur égale à celle scellée n'est pas gardée (elle suit alors la boîte). Rend vrai s'il y
    a des champs laissés au technicien."""
    s = _settings(settings)
    keys = free_fields(s)
    if not keys:
        return False
    d, cur, sealed = layout.to_dict(), choices(s), sealed_layout(s).to_dict()
    for a in (a for k in keys for a in PAGE_FIELDS[k][1]):
        if d[a] != sealed[a]:
            cur[a] = d[a]
        else:
            cur.pop(a, None)
    s.setValue(CHOICES_KEY, json.dumps(cur, ensure_ascii=False))
    return True


def settings_layout(settings=None) -> QuoteLayout:
    """La mise en page gardée dans les réglages du poste (la dernière réglée hors boîte noire)."""
    try:
        raw = json.loads(str(_settings(settings).value(LAYOUT_KEY, '') or '{}'))
    except (ValueError, TypeError):
        raw = {}
    return QuoteLayout.from_dict(raw)


def save_layout(layout: QuoteLayout, settings=None) -> None:
    _settings(settings).setValue(LAYOUT_KEY, json.dumps(layout.to_dict(), ensure_ascii=False))


def templates(settings=None) -> dict:
    """Les modèles de mise en page enregistrés : {nom : réglages (dict)}."""
    try:
        d = json.loads(str(_settings(settings).value(TEMPLATES_KEY, '') or '{}'))
    except (ValueError, TypeError):
        return {}
    return {str(k): v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}


def save_template(name: str, layout: QuoteLayout, settings=None) -> str:
    """Garde `layout` sous `name` (remplace un modèle du même nom). Rend le nom, '' sans nom."""
    name = str(name or '').strip()
    if not name:
        return ''
    t = templates(settings)
    t[name] = layout.to_dict()
    _settings(settings).setValue(TEMPLATES_KEY, json.dumps(t, ensure_ascii=False))
    return name


def delete_template(name: str, settings=None) -> bool:
    t = templates(settings)
    if name not in t:
        return False
    del t[name]
    _settings(settings).setValue(TEMPLATES_KEY, json.dumps(t, ensure_ascii=False))
    return True


# --- le devis ---------------------------------------------------------------------------------------------------------
def is_color(v) -> bool:
    """« #rrvvbb » ?"""
    s = str(v or '').strip()
    return len(s) == 7 and s[0] == '#' and all(ch in '0123456789abcdefABCDEF' for ch in s[1:])


def cents(v: float, decimals: int = 2) -> float:
    """Un montant arrondi comme en comptabilité : la moitié s'éloigne de zéro (498,705 → 498,71 ; un avoir de même). Le
    seul arrondi des devis, appelé aussi par les modules : `round` va au chiffre pair, ou au hasard du binaire. Le bruit
    des calculs (498,70499999999998) est d'abord retiré, à 14 chiffres. Jamais « -0 »."""
    v = float(v)
    if not math.isfinite(v):
        return v
    v = round(v, max(int(decimals), min(9, 14 - len(str(int(abs(v)))))))
    return float(Decimal(repr(v)).quantize(Decimal(1).scaleb(-int(decimals)), ROUND_HALF_UP)) + 0.0


#: ce qui peut suivre un nombre selon la case, blancs retirés. « 25 € TTC », « 2 k€ », « 25 $ » restent illisibles : lus
#: tels quels, ils seraient faux
MONEY, PIECES, PERCENT = r'(?:€|euros?|eur)?(?:ht)?', r'(?:pi[eè]ces?|p?cs|pces?|pc|unit[eé]s?|u|exemplaires?|ex)\.?', '%'


def _num(v, default=None, unit: str = ''):
    """Un nombre (virgule ou point, séparateurs des milliers, `unit` à la fin) ; vide, illisible ou infini : `default`."""
    if v is None:
        return default
    s = ''.join(str(v).split()).casefold()               # tous les blancs : espace, insécable, fine insécable
    if unit:
        s = re.sub(rf'(?<=[0-9.,]){unit}$', '', s)
    for mil, dec in (('.', ','), (',', '.')):            # « 1.234,50 », « 1,234.50 », « 1.234.567 » ; « 1.234 » : 1,234
        if (dec in s or s.count(mil) > 1) and re.fullmatch(rf'[+-]?\d{{1,3}}(\{mil}\d{{3}})+(\{dec}\d*)?', s):
            s = s.replace(mil, '')
            break
    try:
        n = float(s.replace(',', '.'))
    except ValueError:
        return default
    return n if math.isfinite(n) else default


def _bad(v, unit: str = '') -> bool:
    """Une case remplie qu'on ne sait pas lire (vide : ce n'est pas une erreur)."""
    return v is not None and bool(str(v).strip()) and _num(v, None, unit) is None


def unreadable(data) -> list:
    """Les nombres du devis qu'on ne sait pas lire et qui compteraient dans un prix, dits à l'utilisateur ; [] sinon."""
    d = normalized(data)
    out = []

    def say(where, what, v):
        out.append(tr('Page du devis : {0}, {1} « {2} » illisible, non compté').format(where, what, str(v).strip()))
    for i, line in enumerate(d['lignes'], 1):
        where = tr('ligne {0}').format(i)
        keys = [('total', MONEY)]
        if _num(line.get('total'), None, MONEY) is None:     # sinon le total de la ligne suffit
            keys += [('quantite', PIECES), ('prix_unitaire', MONEY), ('remise', PERCENT)]
        for k, unit in keys:
            if _bad(line.get(k), unit):
                say(where, tr(COLUMNS[k][0]), line[k])
        opt = line.get('option')
        if isinstance(opt, dict) and _bad(opt.get('total'), MONEY):
            say(where, str(opt.get('libelle') or '').strip() or tr('option'), opt['total'])
    for x in d.get('delais') or ():
        for k, what, unit in (('total', tr('Total HT'), MONEY), ('majoration', tr('majoration'), PERCENT)):
            if _bad(x.get(k), unit):
                say(str(x.get('libelle') or x['cle']).strip(), what, x[k])
    if d.get('port_illisible'):
        out.append(tr('Page du devis : {0} « {1} » illisible, non compté').format(tr('Frais de port'),
                                                                                  d['port_illisible']))
    return out[:4] + ([tr('Page du devis : {0} autre(s) nombre(s) illisible(s)').format(len(out) - 4)] if out[4:] else [])


def line_total(line: dict) -> float:
    """Le total HT d'une ligne : le sien, sinon quantité × prix unitaire, remise de la ligne déduite."""
    t = _num(line.get('total'), None, MONEY)
    if t is not None:
        return t
    q = _num(line.get('quantite'), 1.0, PIECES)
    pu = _num(line.get('prix_unitaire'), 0.0, MONEY)
    r = _num(line.get('remise'), 0.0, PERCENT)
    return q * pu * (1 - r / 100)


def port_of(data) -> dict | None:
    """Les frais de port du devis : {'libelle', 'montant' (HT), 'logo'} ; None s'il n'en donne pas (0, illisible)."""
    p = data.get('port') if isinstance(data, dict) else None
    v = _num(p.get('montant'), None, MONEY) if isinstance(p, dict) else None
    if v is None or v <= 0:
        return None
    return {'libelle': str(p.get('libelle') or '').strip(), 'montant': v, 'logo': str(p.get('logo') or '')}


def normalized(data) -> dict:
    """Le devis reçu, ramené à sa forme : textes en texte, lignes en dicts (sans les lignes vides)."""
    d = dict(data) if isinstance(data, dict) else {}
    out = {k: str(d.get(k) or '') for k in ('titre', 'numero', 'date', 'client', 'client_info', 'client_logo',
                                            'reference', 'notes')}
    out['devise'] = str(d.get('devise') or '')
    delays = d.get('delais')
    if isinstance(delays, (list, tuple)):                # les délais à cocher (08/12), s'il en donne
        out['delais'] = [dict(x) for x in delays if isinstance(x, dict) and str(x.get('cle') or '').strip()]
    port = port_of(d)
    if port:                                             # 22/12
        out['port'] = port
    elif isinstance(d.get('port'), dict) and _bad(d['port'].get('montant'), MONEY):
        out['port_illisible'] = str(d['port']['montant']).strip()    # pas de port, mais dit (`unreadable`)
    elif d.get('port_illisible'):                        # (devis déjà passé ici)
        out['port_illisible'] = str(d['port_illisible'])
    lines = d.get('lignes') or []
    out['lignes'] = [dict(x) for x in lines if isinstance(x, dict) and any(str(v).strip() for v in x.values())]
    return out


def sample() -> dict:
    """Un devis d'exemple, pour régler la mise en page sans devis calculé (aucune donnée réelle)."""
    return {'titre': '', 'numero': '0001', 'date': dt.date.today().strftime('%d/%m/%Y'), 'client': tr('Client'),
            'client_info': '', 'reference': '', 'notes': '', 'delais': [{'cle': k} for k in DELAY_KEYS],
            'lignes': [{'designation': tr('Exemple de ligne'), 'quantite': 2, 'prix_unitaire': 10.0, 'temps': 30,
                        'matiere': tr('Laiton'), 'reference': 'A1', 'unite': tr('pièce')}]}


def totals(data: dict, layout: QuoteLayout) -> dict:
    """{'brut', 'remise', 'ht', 'tva', 'ttc'} : la somme des lignes, la remise du total, le HT après remise, la TVA
    et le TTC. Chaque ligne, la remise et la TVA arrondies à `decimals` avant d'être additionnées : les totaux écrits
    sont la somme des montants écrits. TVA décochée : pas de TVA (TTC = HT). Avec des frais de port, 'port' en plus :
    hors remise et hors 'ht', compris dans la TVA et le TTC."""
    d = int(layout.decimals)
    brut = cents(sum(cents(line_total(x), d) for x in normalized(data)['lignes']), d)
    remise = cents(brut * float(layout.discount) / 100, d)
    ht = cents(brut - remise, d)
    port = cents((port_of(data) or {}).get('montant', 0.0), d)
    tva = cents((ht + port) * float(layout.tva) / 100, d) if layout.show_tva else 0.0
    return dict({'brut': brut, 'remise': remise, 'ht': ht, 'tva': tva, 'ttc': cents(ht + port + tva, d)},
                **({'port': port} if port else {}))


def delay_rows(data, layout: QuoteLayout) -> list:
    """Les délais à cocher du devis : [{'cle', 'libelle', 'duree', 'ht', 'ttc'}] ; [] si la mise en page ne les
    montre pas ou que le devis n'en donne pas. Libellé et durée : ceux du devis, sinon ceux de la mise en page, sinon
    ceux d'office. Prix : le total du devis pour ce délai (remise de la page déduite), sinon le HT de la page majoré
    du délai, frais de port ajoutés ; le TTC avec la TVA de la page (sans TVA : TTC = HT)."""
    L = layout
    given = normalized(data).get('delais')
    if not L.show_delays or not given:
        return []
    dec = int(L.decimals)
    t = totals(data, L)
    ht_page, port = t['ht'], t.get('port', 0.0)
    mine = {x['cle']: x for x in clean_delays(L.delays)}
    out, seen = [], set()
    for g in given:
        k = str(g.get('cle') or '').strip()
        if field_name(k) in seen:                        # une clé donnée deux fois : la première (champs PDF uniques)
            continue
        seen.add(field_name(k))
        if len(out) >= 6:
            break
        own = mine.get(k, {})
        lab = str(g.get('libelle') or '').strip() or str(own.get('libelle') or '').strip() \
            or tr(DELAY_LABELS.get(k, k))
        dur = str(g.get('duree') or '').strip() or str(own.get('duree') or '').strip() \
            or (tr(DELAY_DURATIONS[k]) if k in DELAY_DURATIONS else '')
        total = _num(g.get('total'), None, MONEY)
        if total is not None:
            ht = cents(total, dec)                       # la remise arrondie comme dans `totals` : au centime près, le
            ht = cents(ht - cents(ht * float(L.discount) / 100, dec), dec)     # prix du délai est le HT de la page
        else:
            maj = _num(g.get('majoration'), _num(own.get('majoration'), 0.0), PERCENT)
            ht = cents(ht_page * (1 + maj / 100), dec)
        ht = cents(ht + port, dec)
        tva = cents(ht * float(L.tva) / 100, dec) if L.show_tva else 0.0
        out.append({'cle': k, 'libelle': lab, 'duree': dur, 'ht': ht, 'ttc': cents(ht + tva, dec)})
    return out


def field_name(key: str) -> str:
    """Le nom du champ PDF de la case d'un délai : « delai_<clé> » (lettres, chiffres, _)."""
    return 'delai_' + ''.join(ch if ch.isascii() and (ch.isalnum() or ch == '_') else '_' for ch in str(key))


class Refusal(str):
    """Message d'un devis refusé par la boîte noire du devis (`io.blackbox`), dans les `errors` de `quote_for` /
    `bat_page` : le BAT le dit tel quel (les autres messages restent muets)."""


def currency_of(data: dict, layout: QuoteLayout) -> str:
    """La devise écrite : celle de la mise en page, sinon celle du devis."""
    return str(layout.currency or '').strip() or str((data or {}).get('devise') or '').strip()


def money(v: float, layout: QuoteLayout, currency: str = '') -> str:
    """« 1 234,50 € » (espaces des milliers, séparateur décimal du document) ; `currency` : la devise écrite
    (`currency_of`), d'office celle de la mise en page."""
    d = int(layout.decimals)
    s = f'{cents(v, d):,.{d}f}'.replace(',', ' ').replace('.', decimal_sep())
    cur = currency or layout.currency
    return f'{s} {cur}'.rstrip()


def _qty(v) -> str:
    n = _num(v)
    if n is None:
        return str(v or '')
    s = f'{n:.0f}' if abs(n - round(n)) < 1e-9 else f'{n:.2f}'.rstrip('0').rstrip('.')
    return s.replace('.', decimal_sep())


def _minutes(v) -> str:
    """Un temps en minutes : « 45 min », « 1 h 05 » ; un texte reste tel quel."""
    n = _num(v)
    if n is None:
        return str(v or '')
    m = int(round(n))
    return f'{m} min' if m < 60 else f'{m // 60} h {m % 60:02d}'


def _unit_price(line: dict, layout: QuoteLayout, currency: str = '') -> str:
    """Le prix unitaire d'une ligne ; tout petit, avec les décimales qu'il faut (six au plus) pour que « quantité ×
    prix » retrouve le total à 0,5 % près : 10 000 pièces à 0,047 €, pas à 0,05 €."""
    v = _num(line.get('prix_unitaire'), None, MONEY)
    if v is None:
        return str(line.get('prix_unitaire'))
    d = int(layout.decimals)
    while d < 6 and abs(cents(v, d) - v) > 0.005 * abs(v):
        d += 1
    return money(v, dataclasses.replace(layout, decimals=d), currency)


def cell(line: dict, key: str, layout: QuoteLayout, currency: str = '') -> str:
    """Le texte d'une case du tableau."""
    kind = COLUMNS[key][2]
    if key == 'total':
        return money(line_total(line), layout, currency)
    v = line.get(key)
    if v in (None, ''):
        return ''
    if key == 'prix_unitaire':
        return _unit_price(line, layout, currency)
    if kind == 'prix':
        n = _num(v, None, MONEY)
        return money(n, layout, currency) if n is not None else str(v)
    if kind == 'nombre':
        return _qty(v)
    if kind == 'pct':
        n = _num(v, None, PERCENT)
        return (_qty(n) + ' %') if n is not None else str(v)
    if kind == 'temps':
        return _minutes(v)
    return str(v)


def column_label(key: str, layout: QuoteLayout) -> str:
    own = str((layout.labels or {}).get(key) or '').strip()
    return own or tr(COLUMNS[key][0])


# --- la page ----------------------------------------------------------------------------------------------------------
@dataclass
class QuotePage:
    """La page faite : ses primitives (mm, y vers le haut, comme le BAT), son format, et ce qu'elle écrit (`texts`,
    dans l'ordre de lecture), les colonnes du tableau, les lignes montrées et celles qui n'ont pas tenu."""
    prims: list
    width: float
    height: float
    texts: list
    columns: list
    shown: int
    hidden: int
    #: cases remplissables (08/12) : [{'nom', 'rect' (x0, y0, x1, y1 en mm), 'libelle'}] ; [] si non remplissable
    fields: list = field(default_factory=list)
    delays: list = field(default_factory=list)          # les délais montrés (`delay_rows`)
    cut: bool = False                                    # la fin des remarques ou des conditions ne tient pas
    rappels: list = field(default_factory=list)          # ce qui manque sur la page, dit une fois le BAT écrit
    #: les pages de suite (23/12), sur la première page d'un long devis : à écrire après elle ; [] : une seule page
    suite: list = field(default_factory=list)

    def pdf_fields(self) -> list:
        """Les cases remplissables en points PDF (pour `proof.pdf_bytes(forms=…)`)."""
        return [{'nom': f['nom'], 'libelle': f['libelle'], 'rect': tuple(v / proof.PT_MM for v in f['rect'])}
                for f in self.fields]


def page_size(layout: QuoteLayout) -> tuple:
    w, h = proof.PAGES.get(layout.page, proof.PAGES['A4'])
    return (h, w) if layout.orientation == 'paysage' else (w, h)


def _wide(s: str, font: str, size: float) -> float:
    return text.advance(s, font, size) if s else 0.0


def _wrap(s: str, font: str, size: float, width: float) -> list:
    """Le texte coupé en lignes d'au plus `width` mm (entre deux mots ; un mot trop long, coupé) ; retours à la
    ligne gardés."""
    out = []
    for para in str(s or '').splitlines() or ['']:
        cur = ''
        for word in para.split():
            trial = f'{cur} {word}' if cur else word
            if _wide(trial, font, size) <= width:
                cur = trial
                continue
            if cur:
                out.append(cur)
            cur = word
            while _wide(cur, font, size) > width and len(cur) > 1:
                k = len(cur) - 1
                while k > 1 and _wide(cur[:k], font, size) > width:
                    k -= 1
                out.append(cur[:k])
                cur = cur[k:]
        out.append(cur)
    return out


def _fit(s: str, font: str, size: float, width: float) -> str:
    """Le texte sur une ligne d'au plus `width` mm, raccourci par « … » s'il le faut."""
    if _wide(s, font, size) <= width:
        return s
    while len(s) > 1 and _wide(s + '…', font, size) > width:
        s = s[:-1]
    return s.rstrip() + '…'


#: 23/12 : la page montre l'option d'une ligne avec sa case (lu par les plugins)
LINE_OPTIONS = True


def option_of(line: dict) -> dict | None:
    """L'option proposée par une ligne du devis ; None sans option, sans libellé ou sans prix."""
    x = line.get('option')
    if not isinstance(x, dict) or not str(x.get('libelle') or '').strip() or _num(x.get('total'), None, MONEY) is None:
        return None
    return x


def _option_rows(line: dict, L: QuoteLayout, currency: str, cols: list, xs: list, pad: float) -> tuple:
    """(lignes de texte, corps, abscisse) de l'option d'une ligne du devis, dans la colonne de la désignation (la première si
    elle n'est pas montrée) : d'un bloc, un peu plus petite s'il le faut, sinon à la ligne ; le prix toujours entier.
    Sans option : aucune ligne."""
    opt = option_of(line)
    if not opt or not cols:
        return [], L.size_text, 0.0
    i = cols.index('designation') if 'designation' in cols else 0
    x, fs = xs[i] + pad, L.font
    room = max(1.0, xs[i + 1] - pad - x - L.size_text * 1.1 - 1.5)     # à droite de la case à cocher
    name, price = str(opt['libelle']).strip(), tr('{0} HT').format(money(_num(opt['total'], None, MONEY), L, currency))
    whole = tr('{0} : {1}').format(name, price)
    size = _shrunk(whole, fs, L.size_text, room, L.size_text * 0.85)
    if _wide(whole, fs, size) <= room:
        return [whole], size, x
    size = L.size_text * 0.85
    rows = _lines(tr('{0} : {1}').format(name, '').rstrip(), fs, size, room)
    if _wide(rows[-1] + ' ' + price, fs, size) <= room:
        rows[-1] += ' ' + price
    else:
        rows.append(price)
    return rows, size, x


def _option(pg, line: dict, y: float, lead: float, currency: str, cols: list, xs: list, pad: float) -> None:
    """La case à cocher d'une option et son texte, la dernière ligne de base en `y`."""
    L = pg.L
    rows, size, x = _option_rows(line, L, currency, cols, xs, pad)
    if not rows:
        return
    box, y = L.size_text * 1.1, y + (len(rows) - 1) * lead
    by = y - box * 0.14
    pg.prims.append(proof.Prim(Path([geom.rect(x, by, box, box)]), proof._rgb(L.color_text), 0.25))
    room = next(v for v in xs if v > x) - pad - x - box - 1.5
    for k, s in enumerate(rows):
        pg.text(s, _shrunk(s, L.font, size, room), x + box + 1.5, y - k * lead)
    if L.fillable:
        opt = option_of(line)
        name = ''.join(c if c.isascii() and c.isalnum() else '_' for c in str(opt.get('cle') or ''))
        pg.options.append({'nom': f'option_{name}', 'rect': (x, by, x + box, by + box), 'libelle': ' '.join(rows)})


#: lignes d'une case de texte du tableau, au plus
CELL_LINES = 3


def _lines(s: str, font: str, size: float, width: float) -> list:
    """Le texte d'une case coupé en lignes, au plus `CELL_LINES` : la dernière finit par « … » s'il en reste."""
    rows = _wrap(s, font, size, width)
    if len(rows) <= CELL_LINES:
        return rows
    rows = rows[:CELL_LINES]
    rows[-1] = _fit(rows[-1] + '…', font, size, width)
    return rows


def _shrunk(s: str, font: str, size: float, width: float, low: float = 0.0) -> float:
    """La plus grande taille, de `size` à `low`, où `s` tient dans `width`."""
    w = _wide(s, font, size)
    return size if w <= width else max(low, size * width / w * 0.995)


class _Page:
    """Ce qu'on pose sur la page : primitives et textes écrits (pour les essais et la relecture)."""

    def __init__(self, layout: QuoteLayout):
        self.L = layout
        self.prims: list = []
        self.texts: list = []
        self.options: list = []                          # cases des options des lignes (23/12)

    def text(self, s: str, size: float, x: float, y: float, align: str = 'left', color: str = '') -> float:
        """Écrit `s` (point de base à `y`) ; rend sa largeur."""
        if not str(s).strip():
            return 0.0
        p = text.layout(str(s), self.L.font, size, align=align).transformed(Affine.translation(x, y))
        self.prims.append(proof.Prim(p, proof._rgb(color or self.L.color_text), 0, True))
        self.texts.append(str(s))
        return _wide(str(s), self.L.font, size)

    def rect(self, x: float, y: float, w: float, h: float, fill: str) -> None:
        self.prims.append(proof.Prim(Path([geom.rect(x, y, w, h)]), proof._rgb(fill), 0, True))

    def line(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.2) -> None:
        self.prims.append(proof.Prim(Path([geom.polyline([(x0, y0), (x1, y1)])]),
                                     proof._rgb(self.L.color_lines), width))


def file_word(text) -> str:
    """Un numéro ou une référence dans un nom de fichier : « 26/123 » donne « 26-123 » (sinon un dossier « 26 »)."""
    s = str(text or '')
    for ch in '/\\':
        s = s.replace(ch, '-')
    s = ''.join(' ' if ch in '<>:"|?*' or ord(ch) < 32 else ch for ch in s)
    return ' '.join(s.split())


def _own_names(page: QuotePage) -> QuotePage:
    """Un nom de champ PDF par case, sur toutes les pages : deux champs de même nom n'en font qu'un, cochés ensemble."""
    seen = set()
    for pg in [page, *page.suite]:
        for f in pg.fields:
            name, n = f['nom'], 2
            while f['nom'] in seen:
                f['nom'], n = f'{name}_{n}', n + 1
            seen.add(f['nom'])
    return page


def build(data, layout: QuoteLayout | None = None) -> QuotePage:
    """La page du devis `data` selon `layout` (d'office : la mise en page neutre). Un devis trop long continue sur des
    pages de suite (`QuotePage.suite`, 23/12) : en-tête et titres des colonnes repris, pages numérotées ; totaux,
    délais, remarques et conditions sur la dernière seulement."""
    L = (layout or QuoteLayout()).bounded()
    d = normalized(data)
    only = _sheet(d, L)
    if not only.hidden:
        return _own_names(only)
    pages, start, count = [], 0, len(d['lignes'])
    while True:
        end = _sheet(d, L, start, several=True)
        if not end.hidden:
            pages.append(end)
            break
        # pleine, sans les totaux ; une ligne au moins reste pour la page des totaux, sauf si elle n'y tient pas, ou si
        # les remarques et les conditions ont besoin de toute cette page
        full = _sheet(d, L, start, count if end.cut else max(start + 1, count - 1), several=True)
        if not full.shown:                               # même une ligne seule ne tient pas : page trop petite, dite
            return _own_names(only)
        pages.append(full)
        start += full.shown
    for i, page in enumerate(pages, 1):
        _number(page, L, i, len(pages))
    first = pages[0]
    first.suite, first.rappels, first.cut = pages[1:], end.rappels, end.cut
    return _own_names(first)


def _number(page: QuotePage, L: QuoteLayout, i: int, n: int) -> None:
    """« Page 1 / 2 » au bas de `page`, dans la place que `_sheet(several=True)` lui a gardée."""
    pg = _Page(L)
    pg.text(tr('Page {0} / {1}').format(i, n), L.size_small, page.width / 2, L.margin_bottom, 'center', '#555555')
    page.prims.extend(pg.prims)
    page.texts.extend(pg.texts)


def _sheet(d: dict, L: QuoteLayout, start: int = 0, stop: int | None = None, several: bool = False) -> QuotePage:
    """Une page du devis, à partir de la ligne `start`. `stop` : une page de suite pleine, sans rien de ce qui va à la
    fin, qui s'arrête avant cette ligne au plus ; None : la dernière page, dont `hidden` dit les lignes qui ne tiennent
    pas. `several` : la place du numéro de page gardée au bas."""
    last = stop is None
    lines_in = d['lignes'][start:stop]
    PW, PH = page_size(L)
    pg = _Page(L)
    ml, mr, mt, mb = L.margin_left, L.margin_right, L.margin_top, L.margin_bottom
    x0, x1 = ml, PW - mr
    width = max(10.0, x1 - x0)
    fs, cur = L.font, currency_of(d, L)
    lead = L.size_text * 1.55
    small_lead = L.size_small * 1.5
    # en-tête : logo, entreprise (à côté du logo ou à droite)
    top = PH - mt
    logo_w = proof._logo_prims(pg.prims, L.logo, x0, top, h=L.logo_h, wmax=width / 2) \
        if L.logo and L.logo_h > 0 else 0.0
    right = L.company_side == 'droite'
    cx = x1 if right else x0 + (logo_w + 4 if logo_w else 0)
    room = max(10.0, width - (logo_w + 4 if logo_w else 0))
    lines = [(s, size) for i, t in enumerate(str(L.company or '').splitlines())
             for size in (L.size_company if i == 0 else L.size_text,) for s in _wrap(t, fs, size, room)]
    y = top - L.size_company
    for i, (s, size) in enumerate(lines):
        if i:
            y -= size * 1.5
        pg.text(s, size, cx, y, 'right' if right else 'left')
    company_h = (top - y + L.size_text * 0.6) if lines else 0.0
    head = top - max(L.logo_h if logo_w else 0.0, company_h) - (6 if (logo_w or lines) else 0)
    # titre, numéro, date, référence (à gauche) ; client (à droite)
    title = L.title or d['titre'] or tr('Devis')
    mine = [label.format(v) for on, label, v in (
        (L.show_number, tr('N° {0}'), d['numero']), (L.show_date, tr('Date : {0}'), d['date']),
        (L.show_reference, tr('Référence : {0}'), d['reference'])) if on and v.strip()]
    client = [(d['client'], L.size_text * 1.15)] + [(s, L.size_text) for s in d['client_info'].splitlines()]
    if not (L.show_client and (d['client'].strip() or d['client_info'].strip())):
        client = []
    mark = 0.0                                           # la place du logo du client, à droite de son nom
    if client and L.client_logo and d['client_logo']:
        mark = proof._logo_prims(pg.prims, d['client_logo'], x1, head, right=True, h=min(L.logo_h or 14.0, 14.0),
                                 wmax=width / 4)
        mark += 3 if mark else 0
    # chacun sa largeur : s'ils se toucheraient, le côté le plus long passe à la ligne (le titre, plus petit)
    lw = max([_wide(title, fs, L.size_title)] + [_wide(s, fs, L.size_text) for s in mine]) + 0.05
    rw = max([0.0] + [_wide(s, fs, size) for s, size in client])
    if lw + rw + mark + (5 if client else 0) > width:
        half = (width - 5) / 2 if client else width
        rw = min(rw, max(half, width - 5 - lw) - mark) if client else 0.0
        lw = width - (rw + mark + 5 if client else 0)
        mine = [s for t in mine for s in _wrap(t, fs, L.size_text, lw)]
        client = [(s, size) for t, size in client for s in _wrap(t, fs, size, rw)]
    size = _shrunk(title, fs, L.size_title, lw, L.size_title * 0.6)
    y = head - L.size_title
    for i, s in enumerate(_wrap(title, fs, size, lw)):
        y -= size * 1.4 if i else 0.0
        pg.text(s, size, x0, y, color=L.color_accent)
    y -= L.size_title * 0.6
    for s in mine:
        y -= lead
        pg.text(s, L.size_text, x0, y)
    left_end = y
    y = head
    if client:
        y -= L.size_text * 0.8
        pg.text(tr('Client'), L.size_small, x1 - mark, y, 'right', '#777777')
        for i, (s, size) in enumerate(client):
            y -= max(lead, size * 1.5) if i else lead
            pg.text(s, size, x1 - mark, y, 'right')
    y = min(left_end, y) - 7
    # le bas, de la marge vers le haut : pied de page, conditions et remarques, totaux
    drows = delay_rows(d, L) if last else []             # les délais à cocher (08/12)
    star = '*' not in str(L.footer or '') and any(r['duree'].endswith('*') for r in drows)       # 22/12 : le renvoi
    foot = _wrap(tr(DELAY_NOTE), fs, L.size_small, width) if star else []
    foot += [s for t in str(L.footer or '').splitlines() for s in (_wrap(t, fs, L.size_small, width) or [''])]
    t = totals(d, L)
    rows = []
    if L.show_ht:
        rows.append((tr('Total HT'), t['brut'], False))
    if L.discount > 0:
        rows.append((tr('Remise ({0} %)').format(_qty(L.discount)), -t['remise'], False))
        rows.append((tr('Total HT après remise'), t['ht'], False))
    port = d.get('port') if t.get('port') else None
    if port:                                             # 22/12
        rows.append((port['libelle'] or tr('Frais de port'), t['port'], False))
        if L.show_ht:
            rows.append((tr('Total HT, port compris'), t['ht'] + t['port'], False))
    if L.show_tva:
        rows.append((tr('TVA ({0} %)').format(_qty(L.tva)), t['tva'], False))
    if L.show_ttc:
        rows.append((tr('Total TTC'), t['ttc'], True))
    if not last:
        rows = []
    totals_h = len(rows) * lead + (L.size_text * 0.6 if rows else 0) + (4 if rows else 0)
    foot_h = (len(foot) + several) * small_lead + (3 if foot or several else 0)
    delays_h = ((len(drows) + 1) * lead + 4) if drows else 0.0
    floor = mb + foot_h + totals_h + delays_h
    cols = [k for k in L.columns if k in COLUMNS] or list(DEFAULT_COLUMNS)
    hh = L.size_text * 2.2                               # la ligne des titres
    if start and not lines_in:                           # il ne restait que les totaux : pas de tableau vide
        cols, hh = [], 0.0
    total_w = sum(WEIGHTS[k] for k in cols)
    xs = [x0]
    for k in cols:
        xs.append(xs[-1] + width * WEIGHTS[k] / total_w)
    pad = 1.2
    # remarques et conditions : la place qui reste sous la première ligne du tableau ; plus petites, puis coupées
    one = sum(len(_option_rows(x, L, cur, cols, xs, pad)[0]) for x in lines_in[:1])     # 23/12 : son option, dessous
    one += max([1 if cols else 0] + [len(_lines(cell(x, k, L, cur), fs, L.size_text, xs[i + 1] - xs[i] - 2 * pad))
                     for x in lines_in[:1] for i, k in enumerate(cols) if COLUMNS[k][2] == 'texte'])
    room = y - hh - L.size_text * 0.9 - one * lead - (lead + 1 if len(lines_in) > 1 else 0) - floor - 4
    size_notes, texts, cut = L.size_small, [], False
    for k in (1.0, 0.9, 0.8, 0.7):
        size_notes = L.size_small * k
        texts = [s for t in (d['notes'], str(L.conditions or '')) if last and t.strip()
                 for s in _wrap(t, fs, size_notes, width)]
        if len(texts) * size_notes * 1.5 <= room:
            break
    else:
        keep = max(0, int(room / (size_notes * 1.5)))
        cut, texts = len(texts) > keep, texts[:keep]
        if cut and texts:
            texts[-1] = _fit(texts[-1] + ' …', fs, size_notes, width)
    floor += len(texts) * size_notes * 1.5 + (4 if texts else 0)
    # le tableau
    if L.color_header.strip() and cols:
        pg.rect(x0, y - hh, width, hh, L.color_header)
    for i, k in enumerate(cols):
        al = COLUMNS[k][1]
        lab = _fit(column_label(k, L), fs, L.size_text, xs[i + 1] - xs[i] - 2 * pad)
        pg.text(lab, L.size_text, xs[i + 1] - pad if al == 'right' else xs[i] + pad, y - hh + L.size_text * 0.65,
                al, L.color_accent)
    table_top = y
    y -= hh
    if L.grid and cols:
        pg.line(x0, y, x1, y, 0.3)
    shown = 0
    for n, line in enumerate(lines_in):
        cells = []
        for i, k in enumerate(cols):
            room = xs[i + 1] - xs[i] - 2 * pad
            s = cell(line, k, L, cur)
            cells.append(_lines(s, fs, L.size_text, room) if COLUMNS[k][2] == 'texte' else [s])
        nl = max(1, max(len(c) for c in cells)) + len(_option_rows(line, L, cur, cols, xs, pad)[0])
        rh = L.size_text * 0.9 + nl * lead
        left = len(lines_in) - n
        if y - rh - (lead + 1 if left > 1 and last else 0) < floor:  # la ligne (et le « … » des suivantes) ne tient pas
            break
        if L.zebra and (start + n) % 2:
            pg.rect(x0, y - rh, width, rh, '#f2f2f2')
        for i, k in enumerate(cols):
            al = COLUMNS[k][1]
            for j, s in enumerate(cells[i]):             # un montant se rapetisse, il n'est jamais coupé
                pg.text(s, _shrunk(s, fs, L.size_text, xs[i + 1] - xs[i] - 2 * pad),
                        xs[i + 1] - pad if al == 'right' else xs[i] + pad,
                        y - L.size_text * 0.45 - (j + 1) * lead + L.size_text * 0.35, al)
        _option(pg, line, y - L.size_text * 0.1 - nl * lead, lead, cur, cols, xs, pad)
        y -= rh
        shown += 1
        if L.grid:
            pg.line(x0, y, x1, y)
    hidden = len(lines_in) - shown if last else 0        # (page pleine : la suite est sur la page d'après)
    if hidden:
        y -= lead
        pg.text(tr('… {0} ligne(s) de plus (comprises dans les totaux)').format(hidden), L.size_small, x0 + pad, y,
                color='#777777')
        y -= 1
    if L.grid and cols:                                  # le cadre et les traits des colonnes
        bottom = y if not hidden else y + lead + 1
        for xv in xs:
            pg.line(xv, table_top, xv, bottom)
        pg.line(x0, table_top, x1, table_top)
    # les totaux, sous le tableau, à droite
    y -= 4
    need = max([85.0] + [_wide(lab, fs, z) + _wide(money(v, L, cur), fs, z) + 4 for lab, v, strong in rows
                         for z in (L.size_text * (1.15 if strong else 1.0),)])     # grands montants, gros textes
    bx = x1 - min(width, need)
    port_row = len(rows) - 1 - int(L.show_ttc) - int(L.show_tva) - int(L.show_ht) if port and port['logo'] else -1
    for i, (label, v, strong) in enumerate(rows):
        y -= lead
        if i == port_row:                                # le logo du transporteur, à gauche de sa ligne
            h = lead * (2.0 if L.show_ht else 1.0)
            proof._logo_prims(pg.prims, port['logo'], bx - 4, y + L.size_text * 1.1, True, h, max(5.0, bx - x0 - 4))
        col = L.color_accent if strong else ''
        size = L.size_text * (1.15 if strong else 1.0)
        pg.text(label, size, bx, y, color=col)
        pg.text(money(v, L, cur), size, x1, y, 'right', col)
    if rows:
        y -= L.size_text * 0.6
    fields = pg.options
    if drows:                                            # les délais, chacun sa case et son prix (08/12)
        y -= 4 + lead
        pg.text(L.delays_title or tr('Délai : cochez votre choix'), L.size_text, x0, y, color=L.color_accent)
        box = L.size_text * 1.25
        for r in drows:
            y -= lead
            by = y - box * 0.18
            pg.prims.append(proof.Prim(Path([geom.rect(x0, by, box, box)]), proof._rgb(L.color_text), 0.25))
            price = tr('{0} HT').format(money(r['ht'], L, cur))
            if L.show_tva and L.show_ttc:
                price += ' · ' + tr('{0} TTC').format(money(r['ttc'], L, cur))
            pw = pg.text(price, L.size_text, x1, y, 'right')
            label = r['libelle'] + (f' ({r["duree"]})' if r['duree'] else '')
            pg.text(_fit(label, fs, L.size_text, max(5.0, width - box - 2 - pw - 4)), L.size_text, x0 + box + 2, y)
            if L.fillable:
                fields.append({'nom': field_name(r['cle']), 'rect': (x0, by, x0 + box, by + box), 'libelle': label})
    # remarques du devis, conditions, puis le pied de page au bas
    if texts:
        y -= 4
    for s in texts:
        y -= size_notes * 1.5
        pg.text(s, size_notes, x0, y)
    short = last and y < mb + foot_h - 0.5               # totaux et délais descendent dans le pied, ou plus bas
    fy = mb + (len(foot) - 1 + several) * small_lead
    for s in foot:
        pg.text(s, L.size_small, PW / 2, fy, 'center', '#555555')
        fy -= small_lead
    missing = unreadable(d) if last else []
    if hidden:
        missing.append(tr('Page du devis : {0} ligne(s) ne tiennent pas sur la page').format(hidden))
    if cut:
        missing.append(tr('Page du devis : la fin des remarques ou des conditions ne tient pas sur la page'))
    if short:
        missing.append(tr('Page du devis : tout ne tient pas (page trop petite, ou textes trop gros)'))
    return QuotePage(pg.prims, PW, PH, pg.texts, cols, shown, hidden, fields, drows, cut, missing)


def write(path, data, layout: QuoteLayout | None = None) -> QuotePage:
    """Écrit la page du devis, et ses pages de suite, dans un PDF ; rend la (première) page faite."""
    page = build(data, layout)
    pages = [page, *page.suite]
    m = Affine.scaling(1 / proof.PT_MM)
    all_ops: list = []
    images: list = []
    shared: dict = {}                                    # le logo, repris à chaque page : une seule image
    for pg in pages:
        all_ops.append(['1 J 1 j'])
        proof._page_ops(pg.prims, m, all_ops[-1], images, shared)
    d = normalized(data)
    title = (tr('Devis') + ' ' + d['numero']).strip()
    from .registry import write_whole
    forms = [pg.pdf_fields() for pg in pages] if any(pg.fields for pg in pages) else ()
    write_whole(path, proof.pdf_bytes(all_ops[0], page.width / proof.PT_MM, page.height / proof.PT_MM, images, title,
                                      all_ops[1:], forms=forms))
    return page


# --- le devis du BAT (page 2) -----------------------------------------------------------------------------------------
def client_entry(name: str, settings=None) -> dict | None:
    """Le client `name` dans le carnet de clients (ses coordonnées : `adresse`), ou None."""
    if not str(name or '').strip():
        return None
    try:
        from . import clients as CL
        return CL.find(CL.folder(_settings(settings)), name)
    except Exception:                                    # carnet hors d'atteinte : sans ses coordonnées
        return None


def with_client(data: dict, settings=None) -> dict:
    """Le devis complété par le carnet de clients : coordonnées (`adresse`) et logo du client, s'il y est."""
    d = normalized(data)
    c = client_entry(d['client'], settings)
    if c is not None:
        if not d['client_info'].strip():
            d['client_info'] = str(c.get('adresse') or '')
        if not d['client_logo']:
            try:
                from . import clients as CL
                d['client_logo'] = str(CL.logo_path(CL.folder(_settings(settings)), c) or '')
            except Exception:                            # noqa: BLE001 — carnet hors d'atteinte : sans son logo
                pass
    return d


#: numéro, date, référence et client du devis gardés dans le dessin (`doc.extra[DOC_KEY]`) : la fenêtre de la page du
#: devis y écrit ceux que l'utilisateur a tapés ('' pour les autres), la page 2 du BAT les relit
DOC_KEY = 'devis'
DOC_FIELDS = ('numero', 'date', 'reference', 'client')


def doc_fields(doc) -> dict:
    """Numéro, date, référence et client du devis gardés dans le dessin (vides s'il n'y en a pas)."""
    got = (getattr(doc, 'extra', None) or {}).get(DOC_KEY)
    got = got if isinstance(got, dict) else {}
    return {k: str(got.get(k) or '') for k in DOC_FIELDS}


def keep_doc_fields(doc, values: dict) -> bool:
    """Garde dans le dessin numéro, date, référence et client du devis. Rend vrai s'ils ont changé."""
    extra = getattr(doc, 'extra', None)
    if extra is None:
        return False
    new = {k: str(values.get(k) or '') for k in DOC_FIELDS}
    if doc_fields(doc) == new and DOC_KEY in extra:
        return False
    extra[DOC_KEY] = new
    return True


def kept_fields(doc, info=None) -> dict:
    """`doc_fields`, sans le client ni la référence que le cartouche `info` a corrigés depuis : ils étaient ceux du BAT
    gardé dans le dessin (un brouillon fait d'après un mail écrit les deux), pas une valeur propre au devis."""
    kept = doc_fields(doc)
    bat = proof.doc_fields(doc) if info is not None else {}
    for k in ('client', 'reference'):
        now, was = str(getattr(info, k, '') or '').strip(), kept[k].strip()
        if now and was and now != was and was == bat.get(k, '').strip():
            kept[k] = ''
    return kept


def follow_bat(doc, info) -> bool:
    """Le BAT `info` validé, avant que le dessin ne garde son cartouche : le client et la référence du devis qui le
    suivaient le suivent encore. Rend vrai si le dessin a changé."""
    kept = kept_fields(doc, info)
    return kept != doc_fields(doc) and keep_doc_fields(doc, kept)


def same_client(a, b) -> bool:
    return ' '.join(str(a or '').split()).casefold() == ' '.join(str(b or '').split()).casefold()


def quote_ready() -> bool | None:
    """Un devis est-il réglé, sans le calculer (sondes `ready` d'`Api.add_quote`) ? Vrai, faux, ou None si un plugin
    donne un devis sans sonde (on ne le sait qu'en le calculant). Faux sans plugin de devis."""
    from ..plugins import REGISTRY
    fns = list(getattr(REGISTRY, 'quotes', []) or [])
    probes = getattr(REGISTRY, 'quote_ready', {}) or {}
    unknown = False
    for fn in fns:
        probe = probes.get(fn)
        if probe is None:
            unknown = True
            continue
        try:
            if probe():
                return True
        except Exception:                                # noqa: BLE001 — sonde en défaut : ce devis-là, non
            pass
    return None if unknown else False


def quote_for(doc, info=None, items=None, errors: list | None = None, raw: dict | None = None) -> dict | None:
    """Le devis du dessin donné par un plugin (`Api.add_quote` : `fn(dessin, gravures, réglage du BAT)` → dict ou
    None), complété par le cartouche du BAT (client et référence passent avant ceux du plugin ; date, second logo),
    ce que l'utilisateur a tapé dans la fenêtre du devis et que le dessin garde (numéro, date, référence, client :
    `doc_fields`, avant tout) et le carnet ; None sans devis (aucun plugin, aucun devis réglé,
    devis vide). Un devis en défaut ou mal formé : None, la raison ajoutée à `errors`. Calcule le devis (le plugin
    mesure les gravures) : à appeler une fois, à l'écriture ou à la demande. `raw` : reçoit le devis du plugin, à
    compléter de nouveau (`completed`) quand le cartouche change, sans le recalculer."""
    from ..plugins import REGISTRY
    fns = list(getattr(REGISTRY, 'quotes', []) or [])
    if not fns:
        return None
    try:
        eng = [it for it in proof.engravings(doc, info or proof.ProofInfo(), items) if it.bbox()]
    except Exception:                                    # noqa: BLE001 — sans gravures : le plugin décide
        eng = []
    for fn in fns:
        try:
            v = fn(doc, eng, info)
            d = normalized(v) if isinstance(v, dict) else None
        except Exception as ex:                          # noqa: BLE001 — devis d'un plugin en défaut : sans devis
            from .blackbox import BlackBoxError
            if errors is not None:                       # boîte noire inutilisable : sa raison, telle quelle
                errors.append(Refusal(ex) if isinstance(ex, BlackBoxError) else tr('Devis illisible : {0}').format(ex))
            continue
        if d is None or not d['lignes']:
            continue
        if raw is not None:
            raw.update(d)
        return completed(d, doc, info)
    return None


def completed(raw: dict, doc, info=None) -> dict:
    """Le devis d'un plugin complété par le cartouche `info`, le dessin et le carnet (voir `quote_for`)."""
    d = dict(raw)
    first, kept = d['client'], kept_fields(doc, info)
    if info is not None:
        for k in ('client', 'reference'):                # le cartouche du BAT passe avant le devis du plugin…
            v = str(getattr(info, k, '') or '').strip()
            if v:
                d[k] = v
        if not d['date'].strip():
            d['date'] = str(getattr(info, 'date', '') or '')
    for k in DOC_FIELDS:                                 # … et ce que l'utilisateur a tapé dans la fenêtre avant tout
        if kept[k].strip():
            d[k] = kept[k]
    if d['client'] != first:
        d['client_logo'] = ''                            # un autre client que celui du plugin : pas son logo…
        if first.strip() and not same_client(d['client'], first):
            d['client_info'] = ''                        # … ni son adresse
    bat_client = str(getattr(info, 'client', '') or '').strip()
    if info is not None and not d['client_logo'] and d['client'] == bat_client:
        d['client_logo'] = str(getattr(info, 'logo2', '') or '')    # le second logo du cartouche, son client
    return with_client(d)


class PageRefused(Exception):
    """La page 2 d'un plugin ne peut pas être écrite (`Api.add_quote_page`) : son message, dit tel quel à l'utilisateur,
    dit quoi faire."""


def page_choices() -> list:
    """Les pages 2 du BAT que des plugins proposent au choix (16/12) : celles qui ont un nom et se choisissent."""
    from ..plugins import REGISTRY
    known = getattr(REGISTRY, 'quote_page_choices', {}) or {}
    got = [known.get(fn) for fn in getattr(REGISTRY, 'quote_pages', []) or []]
    return [d for d in got if d and d['name'] and d['chosen'] is not None and d['choose'] is not None]


@contextlib.contextmanager
def prepared(win):
    """Autour de l'écriture d'un BAT, dans le fil de l'interface (16/12) : `prepare` des plugins avant, ce qu'elles ont
    rendu après. Un plugin en défaut n'arrête pas le BAT : sa page dira ce qui lui manque."""
    from ..plugins import REGISTRY
    after = []
    for d in list((getattr(REGISTRY, 'quote_page_choices', {}) or {}).values()):
        try:
            after.append(d['prepare'](win) if d['prepare'] is not None else None)
        except Exception:                                # noqa: BLE001 — plugin en défaut
            pass
    try:
        yield
    finally:
        for fn in after:
            try:
                if fn is not None:
                    fn()
            except Exception:                            # noqa: BLE001
                pass


def plugin_page(doc, info, items, data: dict, errors: list | None = None):
    """La page 2 du BAT donnée par un plugin (`Api.add_quote_page`, 16/12) : (vrai, page) si l'un d'eux la donne, ou si
    elle est en défaut (page : None, la raison dans `errors`) ; (faux, None) sinon : la page du devis."""
    from ..plugins import REGISTRY
    fns = list(getattr(REGISTRY, 'quote_pages', []) or [])
    if not fns:
        return False, None
    try:
        eng = [it for it in proof.engravings(doc, info or proof.ProofInfo(), items) if it.bbox()]
    except Exception:                                    # noqa: BLE001 — sans gravures : le plugin décide
        eng = []
    for fn in fns:
        try:
            page = fn(doc, eng, info, dict(data))
        except Exception as ex:                          # noqa: BLE001 — page en défaut : jamais une autre à sa place
            from .blackbox import BlackBoxError
            if errors is not None:
                errors.append(Refusal(ex) if isinstance(ex, (BlackBoxError, PageRefused)) else
                              Refusal(tr('page du module illisible ({0})').format(ex)))
            return True, None
        if page is not None:
            return True, page
    return False, None


def bat_page(doc, info, items=None, layout: QuoteLayout | None = None, errors: list | None = None) -> QuotePage | None:
    """La page du devis pour le BAT (« Joindre le devis en page 2 » coché) ; None si la case est décochée ou
    qu'aucun devis n'est disponible (la raison d'un devis refusé ajoutée à `errors`). La mise en page : celle en
    vigueur (`saved_layout` : boîte noire, sinon fenêtre « Page PDF du devis »)."""
    if not getattr(info, 'quote_page', False):
        return None
    data = quote_for(doc, info, items, errors)
    if data is None:
        return None
    given, page = plugin_page(doc, info, items, data, errors)        # 16/12 : celle d'un plugin, s'il en donne une
    if given:
        return page
    return build(data, layout or saved_layout())

