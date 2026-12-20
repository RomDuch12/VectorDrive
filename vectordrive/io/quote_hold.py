"""Le devis gardé d'un BAT ouvert (19/12) : les réglages du devis sont communs à tout le poste, et un autre onglet peut
en changer pendant qu'un BAT attend dans le sien. Le BAT travaille donc sur sa copie, relevée à son ouverture : tout
ce qu'il calcule (aperçu, messages, page 2, PDF, impression) la lit, tout ce qu'il règle (quantité, remise, tarif…) y
reste.

Depuis un BAT, aucun tarif ni montant ne s'écrit dans les réglages du poste, et rien dans la boîte noire. Ce qui doit
servir aux prochains devis est montré (`changes`) et gardé sur demande (`keep` : « Garder pour les prochains devis »),
ces valeurs-là seulement. Les réglages d'affichage (page 2 choisie, mise en page : `OPTIONS`, et ceux que les plugins
disent) sont retenus pour le BAT suivant dès qu'ils changent, comme avant ; un réglage inconnu est traité comme un prix.
F10 › BAT peut aussi vouloir les tarifs gardés tout seuls, à la validation du BAT (`keep_all`, 20/12).
Une fenêtre du devis réécrit ses réglages, arrondis ou complétés, dès qu'elle s'ouvre : ce n'est pas un changement
(`opening`).

Le cœur et les plugins lisent leurs réglages par `portable.settings()` : `QuoteHold.active()` y pose, pour le fil
d'exécution (et le calcul suivi qu'il lance, `ui.progress.run`), une vue qui répond pour les clés du devis et laisse
passer toutes les autres. La boîte noire reste vérifiée à chaque lecture, à l'emplacement d'aujourd'hui (altérée,
introuvable : devis refusé) ; son contenu est celui de l'ouverture, ou du moment où elle est arrivée sur le poste."""
from __future__ import annotations

import contextlib
import copy
import itertools
import json
from typing import Any, NamedTuple

from .. import portable
from ..i18n import tr
from . import blackbox

#: réglages du devis : ceux du cœur et des plugins de devis (convention : `docs/plugins_api.md`)
PREFIXES = ('devis/', 'devis_page/')
KEYS = ('bat/quote_page',)
#: … sauf où est la boîte noire et sa clé : lus sur le poste, jamais écrits d'ici
BOX_KEYS = (blackbox.LOCATION_KEY, blackbox.PIN_KEY)
#: groupes entiers qui contiennent de ces clés : jamais retirés du poste d'ici ('' : tout)
GROUPS = ('', 'bat', 'devis', 'devis_page')
#: {nom : modèle} : un modèle est une seule valeur, jamais mélangée champ par champ
TEMPLATES = ('devis/modeles', 'devis_page/modeles')
#: méthodes de QSettings qui effaceraient tout le poste, ou changeraient le sens des clés : pas dans une vue
FORBIDDEN = frozenset(('clear', 'beginReadArray', 'beginWriteArray', 'endArray', 'setArrayIndex'))
#: la page du devis : ce qui ne change aucun montant. PAS ici, donc gardés sur demande : `tva` et `show_tva` (sans
#: elle, TTC = HT), `discount` (remise), `delays` (leurs majorations), `decimals` (arrondi), `currency` (devise)
PAGE_OPTIONS = ('page', 'orientation', 'margin_top', 'margin_bottom', 'margin_left', 'margin_right', 'font',
                'size_text', 'size_title', 'size_company', 'size_small', 'color_text', 'color_accent', 'color_header',
                'color_lines', 'logo', 'logo_h', 'company', 'company_side', 'show_client', 'client_logo', 'title',
                'show_number', 'show_date', 'show_reference', 'columns', 'labels', 'grid', 'zebra', 'show_ht',
                'show_ttc', 'conditions', 'footer', 'show_delays', 'delays_title', 'fillable')
#: réglages d'affichage, retenus d'office : {clé : champs de son JSON, ou None (toute la clé : le choix de la page 2)} ;
#: les plugins ajoutent les leurs (`api.add_quote_options`). Tout le reste est traité comme un prix, les modèles aussi
#: (ils portent TVA, remise et délais)
OPTIONS = {'bat/quote_page': None, 'devis_page/mise_en_page': PAGE_OPTIONS, 'devis_page/choix': PAGE_OPTIONS}
#: pas de valeur (champ jamais réglé, ou retiré)
ABSENT = type('Absent', (), {'__repr__': lambda _self: '—', '__deepcopy__': lambda self, _memo: self})()
_TAGS = itertools.count(1)


def is_quote_key(key) -> bool:
    key = str(key)
    return key in KEYS or key.startswith(PREFIXES) and key not in BOX_KEYS


def _plain(v):
    """Ce que dit un réglage, quelle que soit sa forme : JSON lu, « true » et « 10 » du fichier comme True et 10."""
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def leaves(key: str, raw) -> dict:
    """{chemin : valeur} du réglage `key` : les champs d'un JSON (une liste, un modèle : une valeur), () sinon."""
    v, out = _plain(raw), {}
    if v is None or v == '':                             # jamais réglé ; la page 2 : c'est non
        return {(): False} if key in KEYS else out
    if not isinstance(v, dict):
        return {(): v}

    def walk(d, path):
        for k, x in d.items():
            if isinstance(x, dict) and key not in TEMPLATES:
                walk(x, (*path, k))
            else:
                out[(*path, k)] = x
    walk(v, ())
    return out


class Change(NamedTuple):
    """Un réglage changé depuis le BAT : `before` (à l'ouverture de sa fenêtre) → `after` ; `now` : celui du poste en ce
    moment ; `moved` : il a changé depuis l'ouverture du BAT."""
    key: str
    path: tuple
    before: Any
    after: Any
    now: Any
    moved: bool


def options() -> dict:
    """`OPTIONS`, et ceux des plugins."""
    from ..plugins import REGISTRY
    return {**REGISTRY.quote_options, **OPTIONS}


def _unsaid() -> bool:
    """Un plugin propose une page 2 sans dire où il en garde le choix (`api.add_quote_options`, plugin d'avant)."""
    from ..plugins import REGISTRY
    from .quote_page import page_choices
    return bool(page_choices()) and None not in REGISTRY.quote_options.values()


def is_option(key: str, path: tuple) -> bool:
    """Un réglage d'affichage, connu comme tel ? Un champ : son nom, ou son chemin dans le JSON."""
    known = options()
    if key not in known:
        return False
    fields = known[key]
    return fields is None or any(path[:len(f)] == f for f in ((x,) if isinstance(x, str) else tuple(x) for x in fields))


def label_of(c: Change) -> str:
    """Le nom montré d'un réglage changé : du plugin (`api.add_quote_labels`), de la page du devis, sinon sa clé."""
    if c.key in TEMPLATES and c.path:
        page = c.key.startswith('devis_page/')
        return (tr('Modèle de page du devis « {0} »') if page else tr('Modèle de devis « {0} »')).format(c.path[0])
    try:
        from ..plugins import REGISTRY
        for fn in REGISTRY.quote_labels:
            got = fn(c.key, c.path)
            if got:
                return str(got)
    except Exception:                                    # noqa: BLE001 — plugin en défaut : la clé
        pass
    if c.key in KEYS:
        return tr('Page 2 du BAT')
    tail = ' › '.join(str(p) for p in c.path)
    if c.key.startswith('devis_page/') and c.path:
        from .quote_page import PAGE_FIELDS
        for name, attrs in PAGE_FIELDS.values():
            if c.path[0] in attrs:
                return tr('Page du devis') + ' : ' + tr(name) + (f' ({tail})' if len(attrs) > 1 else '')
    return c.key + (' › ' + tail if tail else '')


class QuoteHold:
    """Les réglages du devis relevés dans `settings` (d'office : ceux du poste)."""

    def __init__(self, settings=None):
        s = settings if settings is not None else portable.base_settings()
        self.kept = {k: copy.deepcopy(s.value(k)) for k in s.allKeys() if is_quote_key(k)}
        self.opened = {k: leaves(k, v) for k, v in self.kept.items()}         # le poste, à l'ouverture
        self.base = copy.deepcopy(self.opened)           # … tel que les fenêtres le montrent avant qu'on y touche
        self.tag = next(_TAGS)
        self._opening = self._late = False               # `_late` : page 2 changée, à trancher (`_settle`)
        self.box = None
        self.declined = []                               # décochés dans « Garder » : pas pour les prochains devis
        with contextlib.suppress(blackbox.BlackBoxError):     # inutilisable : refusée à chaque lecture, comme avant
            blackbox.sections(self.view(s))

    def view(self, real) -> 'HeldSettings':
        return HeldSettings(self, real)

    @contextlib.contextmanager
    def active(self, win=None):
        """Le temps du bloc, `portable.settings()` rend ces réglages-ci ; `win` : ses réglages aussi (une fenêtre de
        plugin ouverte depuis le BAT reçoit `win.settings`)."""
        token = portable.VIEW.set(self.view)
        real = getattr(win, 'settings', None)
        if real is not None and not isinstance(real, HeldSettings):
            win.settings = self.view(real)
        try:
            yield self
        finally:
            self._settle()
            if real is not None:
                win.settings = real
            portable.VIEW.reset(token)

    @contextlib.contextmanager
    def opening(self):
        """Une fenêtre du devis s'ouvre : ce qu'elle écrit n'est pas un changement, jusqu'à la fin du bloc ou au premier
        geste (`opened_up`)."""
        self._opening = True
        try:
            yield
        finally:
            self._opening = False

    def opened_up(self) -> None:
        self._opening = False

    def put(self, key: str, v) -> None:
        """`v` (ABSENT : retiré) devient le réglage `key` de ce BAT."""
        if self._opening:
            old, new = leaves(key, self.kept.get(key)), leaves(key, None if v is ABSENT else v)
            base = self.base.setdefault(key, leaves(key, None))
            for p in {*old, *new}:
                o, n = old.get(p, ABSENT), new.get(p, ABSENT)
                if o == n or base.get(p, ABSENT) != o:   # (changé plus tôt par l'utilisateur : reste un changement)
                    continue
                if n is ABSENT:
                    base.pop(p, None)
                else:
                    base[p] = copy.deepcopy(n)
        if v is ABSENT:
            self.kept.pop(key, None)
        else:
            self.kept[key] = v

    def retain(self, key: str, real, settled: bool = False) -> None:
        """Les réglages d'affichage que `key` vient de changer vont sur le poste `real`, eux seuls. La page 2 est un
        seul choix en plusieurs réglages (les clés entières) : ils y vont ensemble."""
        known = options()
        if self._opening or key not in known:
            return
        if key in KEYS and not settled and _unsaid():
            self._late = True
            return
        mine = [c for c in self._differ(key) if is_option(key, c[0])]
        if not mine:
            return
        whole = [k for k in known if known[k] is None] if known[key] is None else [key]
        todo = []
        for k in whole:
            had = leaves(k, real.value(k))
            todo += [Change(k, p, a, b, had.get(p, ABSENT), False)
                     for p, a, b in (self._differ(k) if k == key else
                                     [(p, had.get(p, ABSENT), leaves(k, self.kept.get(k)).get(p, ABSENT))
                                      for p in {*had, *leaves(k, self.kept.get(k))}]) if is_option(k, p)]
        self._write(todo, real)                          # (illisible : rien n'est écrit, `changes` le montre)

    def _settle(self) -> None:
        """Le choix de la page 2, avec un plugin qui ne dit pas où il garde le sien : la page du plugin n'est pas
        retenue (le BAT suivant aurait « Joindre le devis » sans elle, donc une autre page) ; les autres choix, si."""
        if not self._late:
            return
        self._late = False
        from .quote_page import page_choices
        for p in page_choices():
            with contextlib.suppress(Exception):         # plugin en défaut : pas choisie
                if p['chosen']():
                    return
        for k in KEYS:
            self.retain(k, portable.base_settings(), settled=True)

    def _differ(self, key: str) -> list:
        """[(chemin, avant, après)] : ce que ce BAT a changé dans `key`."""
        mine, base = leaves(key, self.kept.get(key)), self.base.get(key, leaves(key, None))
        return [(p, base.get(p, ABSENT), mine.get(p, ABSENT)) for p in dict.fromkeys((*mine, *base))
                if base.get(p, ABSENT) != mine.get(p, ABSENT)]

    # --- garder pour les prochains devis -----------------------------------------------------------------------------
    def changes(self, settings=None) -> list:
        """Les réglages changés depuis ce BAT (`Change`) que le poste n'a pas."""
        real, out = settings if settings is not None else portable.base_settings(), []
        for key in sorted({*self.kept, *self.base}):
            got = self._differ(key)
            now, was = leaves(key, real.value(key)) if got else {}, self.opened.get(key, leaves(key, None))
            for p, a, b in got:
                n = now.get(p, ABSENT)
                if b != n:
                    out.append(Change(key, p, a, b, n, n != was.get(p, ABSENT)))
        return out

    def keep(self, chosen: list, settings=None) -> str:
        """Écrit sur le poste les changements `chosen`, rien d'autre. Rend '' ou pourquoi rien n'a été écrit : le poste
        a changé depuis qu'ils ont été montrés, ou un réglage y est illisible."""
        real = settings if settings is not None else portable.base_settings()
        real.sync()                                      # un autre VectorDrive a pu en changer
        now = self.changes(real)
        if any(c not in now for c in chosen):
            return tr('Les réglages du poste viennent de changer : relisez la liste.')
        had = {c.key: (real.contains(c.key), real.value(c.key)) for c in chosen}
        marks = copy.deepcopy((self.base, self.opened))
        bad = self._write(chosen, real)
        real.sync()
        if not bad and not _stored(chosen, real):        # fichier en lecture seule… : comme si de rien n'était
            for key, (was, v) in had.items():
                real.setValue(key, v) if was else real.remove(key)
            self.base, self.opened = marks
            return tr('Les réglages de ce poste ne s’écrivent pas (lecture seule ?) : rien n’y a été gardé.')
        return tr('Réglages du devis illisibles sur ce poste ({0}) : rien n’y a été écrit.').format(', '.join(bad)) \
            if bad else ''

    def decline(self, changes: list) -> None:
        """Décochés par l'utilisateur : `keep_all` ne les gardera pas, tels qu'ils sont."""
        self.declined = [(c.key, c.path, c.after) for c in changes]

    def keep_all(self, settings=None) -> tuple:
        """Le BAT est validé et F10 veut ses tarifs gardés tout seuls : écrits par le chemin du bouton, sauf les lignes
        écartées. Rend (les changements gardés, pourquoi rien n'a pu l'être ou '').

        Personne ne relit la liste : un tarif que le poste a changé aussi depuis l'ouverture du BAT y reste tel quel, et
        `changes` le dit encore ; d'une liste de fiches (outils, suppléments), seul ce qui a été changé ici est repris.
        Les réglages de même nom vont ensemble."""
        real = settings if settings is not None else portable.base_settings()
        self._settle()
        why = ''
        for _ in range(3):                               # un autre VectorDrive écrit peut-être au même moment
            real.sync()
            for c in self._wanted(real):
                if _whole(c):
                    self._merge(c)
            rows = self._wanted(real)
            stuck = {label_of(c) for c in rows if c.moved}
            rows = [c for c in rows if label_of(c) not in stuck]
            why = self.keep(rows, real) if rows else ''
            if not why:
                return rows, ''
        return [], why

    def _wanted(self, real) -> list:
        return [c for c in self.changes(real) if (c.key, c.path, c.after) not in self.declined]

    def _merge(self, c: Change) -> None:
        """`c`, une liste de fiches : celle du poste, avec les seuls changements d'ici (`_both`) ; elle n'est plus en
        conflit. Pas démêlable : laissée telle quelle."""
        new = _both(c.before, c.after, self.opened.get(c.key, {}).get(c.path, ABSENT), c.now)
        if new is None:
            return
        raw = self.kept.get(c.key)
        if c.path:
            d = copy.deepcopy(_plain(raw))
            _set(d, c.path, new)
            self.kept[c.key] = json.dumps(d, ensure_ascii=False)
        else:
            self.kept[c.key] = json.dumps(new, ensure_ascii=False) if isinstance(raw, str) else new
        for d in (self.base, self.opened):               # ce qui la sépare encore de celle du poste est d'ici
            d.setdefault(c.key, {})[c.path] = copy.deepcopy(c.now)

    def _write(self, chosen: list, real) -> list:
        """`chosen` écrits sur le poste, chacun dans sa valeur relue, et plus des changements. Rend les réglages
        illisibles ([] : tout est écrit ; sinon rien ne l'est)."""
        todo, bad = {}, []
        for key in dict.fromkeys(c.key for c in chosen):
            mine = [c for c in chosen if c.key == key]
            if all(c.path == () for c in mine):
                todo[key] = self.kept.get(key, ABSENT)
                continue
            raw = real.value(key)
            d = {} if raw in (None, '') else copy.deepcopy(_plain(raw))
            if not isinstance(d, dict):
                bad.append(key)
                continue
            for c in mine:
                if c.path:
                    _set(d, c.path, c.after)
            todo[key] = json.dumps(d, ensure_ascii=False)
        if bad:
            return bad
        for key, v in todo.items():
            if v is ABSENT:
                real.remove(key)
            else:
                real.setValue(key, v)
        for c in chosen:                                 # gardé : ce n'est plus un changement
            for d in (self.base.setdefault(c.key, {}), self.opened.setdefault(c.key, {})):
                if c.after is ABSENT:
                    d.pop(c.path, None)
                else:
                    d[c.path] = copy.deepcopy(c.after)
        return []


def _whole(c: Change) -> bool:
    """Une seule valeur qui en porte plusieurs : l'écrire remet aussi celles qui n'ont pas été changées."""
    return any(isinstance(v, (list, dict)) for v in (c.before, c.after, c.now))


def _stored(chosen: list, real) -> bool:
    """`chosen` est-il vraiment sur le poste ? Demandé au fichier (ou au registre) : `real` rend ce qu'on vient de lui
    donner, même s'il n'a pas pu l'écrire."""
    from PySide6.QtCore import QSettings
    if not isinstance(real, QSettings):
        return True
    disk = QSettings(real.fileName(), real.format())
    disk.sync()
    return disk.status() == QSettings.Status.NoError and \
        all(leaves(c.key, disk.value(c.key)).get(c.path, ABSENT) == c.after for c in chosen)


def _both(base, mine, was, now):
    """Une liste de fiches nommées (outils, suppléments, délais) changée ici (`base` → `mine`) et peut-être sur le
    poste (`was` → `now`) : celle du poste, avec ce qui a été changé, ajouté ou retiré ici ; le reste y garde sa valeur
    exacte, pas celle qu'une fenêtre a arrondie (`base`). None : pas démêlable (pas une liste de fiches, ordre
    changé), ou la même valeur changée des deux côtés, une fiche retirée ou renommée d'un côté et changée de l'autre."""
    named = []
    for rows in (base, mine, was, now):
        if not isinstance(rows, list) or not all(isinstance(r, dict) and (r.get('name') or r.get('cle')) for r in rows):
            return None
        named.append({str(r.get('name') or r.get('cle')): r for r in rows})
        if len(named[-1]) != len(rows):                  # deux fiches de même nom
            return None
    base, mine, was, now = named
    if [k for k in mine if k in base] != [k for k in base if k in mine]:
        return None
    if any(k not in mine and k not in now for k in base) and set(mine) - set(base) and set(now) - set(was):
        return None                                      # renommée des deux côtés : ce serait deux fiches
    out = {}
    for name in (*now, *(k for k in mine if k not in now)):
        a, b, w, n = (d.get(name) for d in (base, mine, was, now))
        if a == b or b == n:                             # pas touchée ici, ou pareil : comme sur le poste
            row = n
        elif b is None or n is None or a is None or w is None:
            if n != w:
                return None
            row = b
        else:
            row = dict(n)
            for f in {**a, **b}:
                x, y = b.get(f, ABSENT), n.get(f, ABSENT)
                if x != a.get(f, ABSENT):
                    if y not in (x, w.get(f, ABSENT)):
                        return None
                    _set(row, (f,), x)
        if row is not None:
            out[name] = copy.deepcopy(row)
    order = mine if list(now) == list(was) else out      # (une fiche renommée ici reste à sa place)
    return [out[k] for k in order if k in out]


def _set(d: dict, path: tuple, v) -> None:
    for k in path[:-1]:
        if not isinstance(d.get(k), dict):
            d[k] = {}
        d = d[k]
    if v is ABSENT:
        d.pop(path[-1], None)
    else:
        d[path[-1]] = copy.deepcopy(v)


class HeldSettings:
    """Des réglages dont les clés du devis sont celles de `hold` ; le reste est `real` (QSettings)."""

    #: `io.blackbox` : pas de mode direction d'ici
    held_for_bat = True

    def __init__(self, hold: QuoteHold, real):
        self._hold, self._real, self._groups = hold, real, []

    def _full(self, key) -> str:
        """La clé entière, écrite comme QSettings la garde ; les groupes sont tenus ici (`real` sert à toute la
        fenêtre)."""
        return '/'.join(p for g in (*self._groups, str(key)) for p in g.split('/') if p)

    def beginGroup(self, name) -> None:                  # noqa: N802 — API de QSettings
        self._groups.append(str(name))

    def endGroup(self) -> None:                          # noqa: N802
        if self._groups:
            self._groups.pop()

    def group(self) -> str:
        return self._full('')

    def value(self, key, default=None, type=None):       # noqa: A002
        key = self._full(key)
        if key == blackbox.PIN_KEY:
            return str(self._real.value(key, '') or '{}') + self._mark()
        if not is_quote_key(key):
            return self._real.value(key, default) if type is None else self._real.value(key, default, type=type)
        v = self._hold.kept.get(key, default)
        if type is None or v is None:
            return v
        return v in (True, 1, '1', 'true') if type is bool else type(v)

    def _mark(self) -> str:
        """Le numéro de ce BAT en blancs, après le JSON de la clé : un plugin qui retient ses lectures de la boîte noire
        les retient selon cette clé, et ne rend donc jamais à un BAT le contenu vu par un autre, ou par le poste."""
        return ''.join(' \t'[int(b)] for b in f'{self._hold.tag:b}')

    def setValue(self, key, v) -> None:                  # noqa: N802
        key = self._full(key)
        if is_quote_key(key):
            self._hold.put(key, v)
            self._hold.retain(key, self._real)
        elif key not in BOX_KEYS:                        # (la clé vue de la boîte noire : retenue par le poste à sa
            self._real.setValue(key, v)                  # prochaine lecture à lui)

    def remove(self, key) -> None:
        key = self._full(key)
        for k in [k for k in self._hold.kept if k == key or k.startswith(key + '/')]:
            self._hold.put(k, ABSENT)
            self._hold.retain(k, self._real)
        if not (is_quote_key(key) or key in BOX_KEYS or key in GROUPS):
            self._real.remove(key)

    def contains(self, key) -> bool:
        key = self._full(key)
        return key in self._hold.kept if is_quote_key(key) else self._real.contains(key)

    def allKeys(self) -> list:                           # noqa: N802
        at = self._full('')
        at += '/' if at else ''
        return [k[len(at):] for k in (*(k for k in self._real.allKeys() if not is_quote_key(k)), *self._hold.kept)
                if k.startswith(at)]

    def childKeys(self) -> list:                         # noqa: N802
        return [k for k in self.allKeys() if '/' not in k]

    def childGroups(self) -> list:                       # noqa: N802
        return list(dict.fromkeys(k.split('/')[0] for k in self.allKeys() if '/' in k))

    def box_sections(self, fresh: dict) -> dict:
        """Le contenu de la boîte noire lu et vérifié à l'instant (`fresh`) : celui de l'ouverture du BAT, ou de la
        première lecture si elle n'était pas encore là."""
        if self._hold.box is None:
            self._hold.box = copy.deepcopy(fresh)
        return copy.deepcopy(self._hold.box)

    def __getattr__(self, name):                         # sync, fileName, status…
        if name in FORBIDDEN:
            raise AttributeError(name)
        return getattr(self._real, name)
