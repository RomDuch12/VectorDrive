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

09/12 : chaque champ de la page (`PAGE_FIELDS`) suit l'état que la direction lui donne (`blackbox.policy`) ; ceux
« laissés au technicien » se règlent sur le poste (`CHOICES_KEY`) et passent avant la valeur scellée."""
from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import json
import math
import pathlib
from dataclasses import dataclass, field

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
DELAY_DURATIONS = {'standard': 'moins d’une semaine', 'eco': '1 à 2 semaines', 'garanti': 'prioritaire'}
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


def _num(v, default=None):
    """Un nombre (virgule ou point, espaces des milliers) ; illisible ou infini : `default`."""
    try:
        n = float(str(v).replace(',', '.').replace(' ', '').replace(' ', '')) if v not in (None, '') else None
    except (TypeError, ValueError):
        return default
    return n if n is not None and math.isfinite(n) else default


def line_total(line: dict) -> float:
    """Le total HT d'une ligne : le sien, sinon quantité × prix unitaire, remise de la ligne déduite."""
    t = _num(line.get('total'))
    if t is not None:
        return t
    q = _num(line.get('quantite'), 1.0)
    pu = _num(line.get('prix_unitaire'), 0.0)
    r = _num(line.get('remise'), 0.0)
    return q * pu * (1 - r / 100)


def normalized(data) -> dict:
    """Le devis reçu, ramené à sa forme : textes en texte, lignes en dicts (sans les lignes vides)."""
    d = dict(data) if isinstance(data, dict) else {}
    out = {k: str(d.get(k) or '') for k in ('titre', 'numero', 'date', 'client', 'client_info', 'client_logo',
                                            'reference', 'notes')}
    out['devise'] = str(d.get('devise') or '')
    delays = d.get('delais')
    if isinstance(delays, (list, tuple)):                # les délais à cocher (08/12), s'il en donne
        out['delais'] = [dict(x) for x in delays if isinstance(x, dict) and str(x.get('cle') or '').strip()]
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
    sont la somme des montants écrits. TVA décochée : pas de TVA (TTC = HT)."""
    d = int(layout.decimals)
    brut = round(sum(round(line_total(x), d) for x in normalized(data)['lignes']), d)
    remise = round(brut * float(layout.discount) / 100, d)
    ht = round(brut - remise, d)
    tva = round(ht * float(layout.tva) / 100, d) if layout.show_tva else 0.0
    return {'brut': brut, 'remise': remise, 'ht': ht, 'tva': tva, 'ttc': round(ht + tva, d)}


def delay_rows(data, layout: QuoteLayout) -> list:
    """Les délais à cocher du devis : [{'cle', 'libelle', 'duree', 'ht', 'ttc'}] ; [] si la mise en page ne les
    montre pas ou que le devis n'en donne pas. Libellé et durée : ceux du devis, sinon ceux de la mise en page, sinon
    ceux d'office. Prix : le total du devis pour ce délai (remise de la page déduite), sinon le HT de la page majoré
    du délai ; le TTC avec la TVA de la page (sans TVA : TTC = HT)."""
    L = layout
    given = normalized(data).get('delais')
    if not L.show_delays or not given:
        return []
    dec = int(L.decimals)
    ht_page = totals(data, L)['ht']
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
        total = _num(g.get('total'))
        if total is not None:
            ht = round(round(total, dec) * (1 - float(L.discount) / 100), dec)
        else:
            maj = _num(g.get('majoration'), _num(own.get('majoration'), 0.0))
            ht = round(ht_page * (1 + maj / 100), dec)
        tva = round(ht * float(L.tva) / 100, dec) if L.show_tva else 0.0
        out.append({'cle': k, 'libelle': lab, 'duree': dur, 'ht': ht, 'ttc': round(ht + tva, dec)})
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
    s = f'{float(v):,.{d}f}'.replace(',', ' ').replace('.', decimal_sep())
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


def cell(line: dict, key: str, layout: QuoteLayout, currency: str = '') -> str:
    """Le texte d'une case du tableau."""
    kind = COLUMNS[key][2]
    if key == 'total':
        return money(line_total(line), layout, currency)
    v = line.get(key)
    if v in (None, ''):
        return ''
    if kind == 'prix':
        n = _num(v)
        return money(n, layout, currency) if n is not None else str(v)
    if kind == 'nombre':
        return _qty(v)
    if kind == 'pct':
        n = _num(v)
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


class _Page:
    """Ce qu'on pose sur la page : primitives et textes écrits (pour les essais et la relecture)."""

    def __init__(self, layout: QuoteLayout):
        self.L = layout
        self.prims: list = []
        self.texts: list = []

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


def build(data, layout: QuoteLayout | None = None) -> QuotePage:
    """La page du devis `data` selon `layout` (d'office : la mise en page neutre). Une seule page : les lignes qui ne
    tiennent pas sont dites au bas du tableau (« … n ligne(s) de plus »), toujours comptées dans les totaux."""
    L = (layout or QuoteLayout()).bounded()
    d = normalized(data)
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
    lines = [s for s in str(L.company or '').splitlines()]
    right = L.company_side == 'droite'
    cx = x1 if right else x0 + (logo_w + 4 if logo_w else 0)
    y = top - L.size_company
    for i, s in enumerate(lines):
        size = L.size_company if i == 0 else L.size_text
        if i:
            y -= size * 1.5
        pg.text(s, size, cx, y, 'right' if right else 'left')
    company_h = (top - y + L.size_text * 0.6) if lines else 0.0
    head = top - max(L.logo_h if logo_w else 0.0, company_h) - (6 if (logo_w or lines) else 0)
    # titre, numéro, date, référence (à gauche) ; client (à droite)
    y = head - L.size_title
    pg.text(L.title or d['titre'] or tr('Devis'), L.size_title, x0, y, color=L.color_accent)
    y -= L.size_title * 0.6
    for on, label, v in ((L.show_number, tr('N° {0}'), d['numero']), (L.show_date, tr('Date : {0}'), d['date']),
                         (L.show_reference, tr('Référence : {0}'), d['reference'])):
        if on and v.strip():
            y -= lead
            pg.text(label.format(v), L.size_text, x0, y)
    left_end = y
    y = head
    if L.show_client and (d['client'].strip() or d['client_info'].strip()):
        rx = x1
        if L.client_logo and d['client_logo']:
            h = min(L.logo_h or 14.0, 14.0)
            w = proof._logo_prims(pg.prims, d['client_logo'], rx, head, right=True, h=h, wmax=width / 4)
            rx -= (w + 3) if w else 0
        y -= L.size_text * 0.8
        pg.text(tr('Client'), L.size_small, rx, y, 'right', '#777777')
        y -= lead
        pg.text(d['client'], L.size_text * 1.15, rx, y, 'right')
        for s in d['client_info'].splitlines():
            y -= lead
            pg.text(s, L.size_text, rx, y, 'right')
    y = min(left_end, y) - 7
    # le bas, de la marge vers le haut : pied de page, conditions et remarques, totaux
    foot = [s for t in str(L.footer or '').splitlines() for s in (_wrap(t, fs, L.size_small, width) or [''])]
    notes = _wrap(d['notes'], fs, L.size_small, width) if d['notes'].strip() else []
    conds = _wrap(L.conditions, fs, L.size_small, width) if str(L.conditions or '').strip() else []
    t = totals(d, L)
    rows = []
    if L.show_ht:
        rows.append((tr('Total HT'), t['brut'], False))
    if L.discount > 0:
        rows.append((tr('Remise ({0} %)').format(_qty(L.discount)), -t['remise'], False))
        rows.append((tr('Total HT après remise'), t['ht'], False))
    if L.show_tva:
        rows.append((tr('TVA ({0} %)').format(_qty(L.tva)), t['tva'], False))
    if L.show_ttc:
        rows.append((tr('Total TTC'), t['ttc'], True))
    totals_h = len(rows) * lead + (L.size_text * 0.6 if rows else 0) + (4 if rows else 0)
    texts_h = (len(notes) + len(conds)) * small_lead + (4 if notes or conds else 0)
    foot_h = len(foot) * small_lead + (3 if foot else 0)
    drows = delay_rows(d, L)                             # les délais à cocher (08/12)
    delays_h = ((len(drows) + 1) * lead + 4) if drows else 0.0
    floor = mb + foot_h + texts_h + totals_h + delays_h
    # le tableau
    cols = [k for k in L.columns if k in COLUMNS] or list(DEFAULT_COLUMNS)
    total_w = sum(WEIGHTS[k] for k in cols)
    xs = [x0]
    for k in cols:
        xs.append(xs[-1] + width * WEIGHTS[k] / total_w)
    pad = 1.2
    hh = L.size_text * 2.2
    if L.color_header.strip():
        pg.rect(x0, y - hh, width, hh, L.color_header)
    for i, k in enumerate(cols):
        al = COLUMNS[k][1]
        lab = _fit(column_label(k, L), fs, L.size_text, xs[i + 1] - xs[i] - 2 * pad)
        pg.text(lab, L.size_text, xs[i + 1] - pad if al == 'right' else xs[i] + pad, y - hh + L.size_text * 0.65,
                al, L.color_accent)
    table_top = y
    y -= hh
    if L.grid:
        pg.line(x0, y, x1, y, 0.3)
    shown = 0
    lines_in = d['lignes']
    for n, line in enumerate(lines_in):
        cells = []
        for i, k in enumerate(cols):
            room = xs[i + 1] - xs[i] - 2 * pad
            s = cell(line, k, L, cur)
            cells.append(_lines(s, fs, L.size_text, room) if COLUMNS[k][2] == 'texte' else
                         [_fit(s, fs, L.size_text, room)])
        nl = max(1, max(len(c) for c in cells))
        rh = L.size_text * 0.9 + nl * lead
        left = len(lines_in) - n
        if y - rh - (lead + 1 if left > 1 else 0) < floor:  # la ligne (et le « … » des suivantes) ne tient pas
            break
        if L.zebra and n % 2:
            pg.rect(x0, y - rh, width, rh, '#f2f2f2')
        for i, k in enumerate(cols):
            al = COLUMNS[k][1]
            for j, s in enumerate(cells[i]):
                pg.text(s, L.size_text, xs[i + 1] - pad if al == 'right' else xs[i] + pad,
                        y - L.size_text * 0.45 - (j + 1) * lead + L.size_text * 0.35, al)
        y -= rh
        shown += 1
        if L.grid:
            pg.line(x0, y, x1, y)
    hidden = len(lines_in) - shown
    if hidden:
        y -= lead
        pg.text(tr('… {0} ligne(s) de plus (comprises dans les totaux)').format(hidden), L.size_small, x0 + pad, y,
                color='#777777')
        y -= 1
    if L.grid:                                           # le cadre et les traits des colonnes
        bottom = y if not hidden else y + lead + 1
        for xv in xs:
            pg.line(xv, table_top, xv, bottom)
        pg.line(x0, table_top, x1, table_top)
    # les totaux, sous le tableau, à droite
    y -= 4
    bx = x1 - min(width, 85.0)
    for label, v, strong in rows:
        y -= lead
        col = L.color_accent if strong else ''
        size = L.size_text * (1.15 if strong else 1.0)
        pg.text(label, size, bx, y, color=col)
        pg.text(money(v, L, cur), size, x1, y, 'right', col)
    if rows:
        y -= L.size_text * 0.6
    fields = []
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
    if notes or conds:
        y -= 4
    for s in notes + conds:
        y -= small_lead
        pg.text(s, L.size_small, x0, y)
    fy = mb + (len(foot) - 1) * small_lead
    for s in foot:
        pg.text(s, L.size_small, PW / 2, fy, 'center', '#555555')
        fy -= small_lead
    return QuotePage(pg.prims, PW, PH, pg.texts, cols, shown, hidden, fields, drows)


def write(path, data, layout: QuoteLayout | None = None) -> QuotePage:
    """Écrit la page du devis dans un PDF d'une page ; rend la page faite."""
    page = build(data, layout)
    m = Affine.scaling(1 / proof.PT_MM)
    ops = ['1 J 1 j']
    images: list = []
    proof._page_ops(page.prims, m, ops, images, {})
    d = normalized(data)
    title = (tr('Devis') + ' ' + d['numero']).strip()
    pathlib.Path(path).write_bytes(proof.pdf_bytes(ops, page.width / proof.PT_MM, page.height / proof.PT_MM, images,
                                                   title, forms=[page.pdf_fields()] if page.fields else ()))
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


def quote_for(doc, info=None, items=None, errors: list | None = None) -> dict | None:
    """Le devis du dessin donné par un plugin (`Api.add_quote` : `fn(dessin, gravures, réglage du BAT)` → dict ou
    None), complété par le cartouche du BAT (client et référence passent avant ceux du plugin ; date, second logo),
    ce que l'utilisateur a tapé dans la fenêtre du devis et que le dessin garde (numéro, date, référence, client :
    `doc_fields`, avant tout) et le carnet ; None sans devis (aucun plugin, aucun devis réglé,
    devis vide). Un devis en défaut ou mal formé : None, la raison ajoutée à `errors`. Calcule le devis (le plugin
    mesure les gravures) : à appeler une fois, à l'écriture ou à la demande."""
    from ..plugins import REGISTRY
    fns = list(getattr(REGISTRY, 'quotes', []) or [])
    if not fns:
        return None
    try:
        eng = [it for it in proof.engravings(doc, info or proof.ProofInfo(), items) if it.bbox()]
    except Exception:                                    # noqa: BLE001 — sans gravures : le plugin décide
        eng = []
    kept = doc_fields(doc)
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
        first = d['client']
        if info is not None:
            for k in ('client', 'reference'):            # le cartouche du BAT passe avant le devis du plugin…
                v = str(getattr(info, k, '') or '').strip()
                if v:
                    d[k] = v
            if not d['date'].strip():
                d['date'] = str(getattr(info, 'date', '') or '')
        for k in DOC_FIELDS:                             # … et ce que l'utilisateur a tapé dans la fenêtre avant tout
            if kept[k].strip():
                d[k] = kept[k]
        if d['client'] != first:
            d['client_logo'] = ''                        # un autre client que celui du plugin : pas son logo
        bat_client = str(getattr(info, 'client', '') or '').strip()
        if info is not None and not d['client_logo'] and d['client'] == bat_client:
            d['client_logo'] = str(getattr(info, 'logo2', '') or '')    # le second logo du cartouche, son client
        return with_client(d)
    return None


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

