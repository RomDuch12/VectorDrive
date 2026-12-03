"""Apprendre des retours de l'utilisateur sur les dessins semblables (demande du 03/12 : « Recherche dessin :
possibilité d'ameliorer l'indexage de facon itérative car non concluant en précision pour l'instant (naviguer dans
les fichiers TE) »).

Sur un résultat de la recherche, l'utilisateur dit « bon », « mauvais » ou « c'est celui-là » (`GOOD`, `BAD`,
`THIS`). Chaque avis est gardé avec la signature cherchée et la ressemblance de chaque critère (`add`) ; deux usages,
tous deux locaux, sans IA ni réseau :
- **les poids appris** (`multipliers`, `adjust`) : un multiplicateur par critère, cherché pour que, dans chaque
  recherche jugée, les bons résultats passent devant les mauvais (classement par paires, descente de gradient,
  rappel vers 1 pour ne pas s'emballer sur peu d'avis) ; « c'est celui-là » compte double, et les résultats non
  jugés classés au-dessus de lui comptent comme mauvais. Appliqués par-dessus les poids réglés par l'utilisateur ;
- **les exemples** (`bonuses`, `apply`) : une nouvelle recherche très semblable à une recherche jugée (au moins
  EXEMPLAR_MIN) remonte les dessins dits bons (« c'est celui-là » : en tête si la recherche est la même) et descend
  les mauvais, d'autant plus que les deux recherches se ressemblent.

Les avis sont gardés dans `formes_retours.json`, à côté de l'index (MAX_ITEMS au plus, les plus récents) ; à
l'enregistrement, le fichier est relu et les changements de ce `Learner` y sont rejoués : deux fenêtres du programme
n'effacent pas les avis l'une de l'autre. Sans Qt."""
from __future__ import annotations

import hashlib
import json
import math
import os
import pathlib
import threading
import time

import numpy as np

from . import shape_index as SI

VERSION = 1
FEEDBACK_FILE = 'formes_retours.json'
#: les avis : bon, mauvais, c'est celui-là (0 : avis retiré)
GOOD, BAD, THIS = 1, -1, 2
#: au plus tant d'avis gardés (les plus récents), de recherches, de résultats « au-dessus » par avis
MAX_ITEMS = 3000
MAX_QUERIES = 500
MAX_ABOVE = 10
#: une recherche au moins aussi semblable (0 à 1) à une recherche jugée en reprend les avis
EXEMPLAR_MIN = 0.85
#: un dessin dit mauvais dans une recherche identique : son score multiplié par (1 - BAD_CUT)
BAD_CUT = 0.6
GOOD_LIFT = 0.5
#: l'apprentissage des poids : multiplicateurs de exp(-LIMIT) à exp(LIMIT), écart voulu entre un bon et un mauvais,
#: douceur, rappel vers 1, pas, tours
LIMIT = 3.0
MARGIN = 0.05
SOFT = 0.05
RIDGE = 0.01
STEP = 0.5
ROUNDS = 400


def qid(query: dict) -> str:
    """L'empreinte d'une signature cherchée."""
    return hashlib.sha1(json.dumps(query, sort_keys=True).encode()).hexdigest()[:16]


def default_path() -> pathlib.Path:
    return SI.default_path().parent / FEEDBACK_FILE


class Learner:
    """Les avis de l'utilisateur et ce qui en est appris ; `path` None : le fichier d'office, False : en mémoire
    seulement (le banc de mesure)."""

    def __init__(self, path=None):
        self.path = None if path is False else (pathlib.Path(path) if path is not None else default_path())
        self.items: list = []                            # {'q', 'key', 'file', 'v', 'sims', 'above', 'at'}
        self.queries: dict = {}                          # empreinte → signature cherchée
        self.lock = threading.RLock()
        self.error = ''
        self._fit = None                                 # (empreinte des poids et des avis, multiplicateurs)
        self._journal: list = []                         # les changements depuis la dernière lecture du fichier
        self._version = 0                                # change avec les avis (l'empreinte des poids appris)
        self.load()

    # --- le fichier -----------------------------------------------------------------------------------------
    def _read(self):
        """(avis, recherches) du fichier ; None s'il manque ou est abîmé (JSON, version). Toute autre OSError
        (antivirus, partage violé pendant l'enregistrement d'une autre fenêtre) remonte : ne rien écrire alors."""
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return None
        try:
            data = json.loads(raw.decode('utf-8'))
            if not isinstance(data, dict) or data.get('version') != VERSION:
                return None
            queries = {k: v for k, v in (data.get('queries') or {}).items()
                       if isinstance(k, str) and SI._valid_sig(v)} if isinstance(data.get('queries'), dict) else {}
            items = [it for it in data.get('items') or [] if _valid_item(it) and it['q'] in queries] \
                if isinstance(data.get('items'), list) else []
        except (ValueError, TypeError, AttributeError, KeyError):
            return None
        return items, queries

    def load(self) -> None:
        error = ''
        try:
            got = self._read() if self.path is not None else None
        except OSError as ex:                            # (illisible pour l'instant : relu à l'enregistrement)
            got, error = None, f'{type(ex).__name__} : {ex}'
        items, queries = got if got is not None else ([], {})
        with self.lock:
            self.items, self.queries, self._fit, self._journal = items, queries, None, []
            self._version += 1
            self.error = error

    def _replay(self, items, queries):
        """Les avis `items` et recherches `queries` (relus du fichier) avec les changements du journal rejoués."""
        items, queries = list(items), dict(queries)
        for op in self._journal:
            if op[0] == 'clear':
                items, queries = [], {}
                continue
            q, key = op[1], op[2]
            items = [it for it in items if not (it['q'] == q and it['key'] == key)]
            if op[0] == 'set':
                items.append(op[3])
                queries[q] = op[4]
        return _bound(items, queries)

    def save(self) -> bool:
        """Les avis enregistrés (écriture atomique). Le fichier est d'abord relu et les changements faits ici depuis
        sa dernière lecture y sont rejoués : les avis donnés entre-temps dans une autre fenêtre du programme restent
        (demande du 03/12, relecture) ; fichier absent ou abîmé : les avis en mémoire. Faux (et `error`) si le
        fichier ne se lit pas pour une autre raison ou si l'écriture échoue : rien d'écrit, les changements
        restent à rejouer."""
        if self.path is None:
            return True
        with self.lock:
            try:
                disk = self._read()
            except OSError as ex:                        # (verrouillé un instant : ne pas écraser l'autre fenêtre)
                self.error = f'{type(ex).__name__} : {ex}'
                return False
            items, queries = self._replay(*disk) if disk is not None else (list(self.items), dict(self.queries))
            text = json.dumps({'version': VERSION, 'queries': queries, 'items': items}, ensure_ascii=False)
            tmp = self.path.with_suffix(f'.{os.getpid()}.{threading.get_ident()}.tmp')
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(text, encoding='utf-8')
                os.replace(tmp, self.path)
            except OSError as ex:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                self.error = f'{type(ex).__name__} : {ex}'
                return False
            if items != self.items:                      # (les avis d'une autre fenêtre repris)
                self._version += 1
            self.items, self.queries, self._journal = items, queries, []
            self.error = ''
            return True

    # --- les avis -------------------------------------------------------------------------------------------
    def add(self, query: dict, path, verdict: int, sims: dict | None = None, above=(), save: bool = True) -> None:
        """L'avis `verdict` (GOOD, BAD, THIS ; 0 : retiré) sur le dessin `path` trouvé pour la signature `query`,
        avec la ressemblance de chaque critère `sims` ; `above` (pour THIS) : la ressemblance des résultats non jugés
        classés au-dessus de lui. Un nouvel avis sur le même dessin pour la même recherche remplace l'ancien."""
        q, key = qid(query), SI.key_of(path)
        with self.lock:
            n = len(self.items)
            self.items = [it for it in self.items if not (it['q'] == q and it['key'] == key)]
            changed = len(self.items) != n
            item = None
            if verdict in (GOOD, BAD, THIS):
                self.queries[q] = query
                item = {'q': q, 'key': key, 'file': str(path), 'v': int(verdict),
                        'sims': _clean_sims(sims), 'above': [_clean_sims(s) for s in list(above)[:MAX_ABOVE]],
                        'at': time.time()}
                self.items.append(item)
                changed = True
            if self.path is not None:                    # (rejoué sur le fichier relu à l'enregistrement)
                self._journal.append(('set', q, key, item, query) if item is not None else ('del', q, key))
                self._journal = _compact(self._journal)
            self.items, self.queries = _bound(self.items, self.queries)
            if changed:
                self._version += 1
        if save:
            self.save()

    def verdict(self, query: dict, path) -> int:
        """L'avis donné sur `path` pour cette recherche (0 : aucun)."""
        q, key = qid(query), SI.key_of(path)
        with self.lock:
            return next((it['v'] for it in reversed(self.items) if it['q'] == q and it['key'] == key), 0)

    def counts(self) -> dict:
        with self.lock:
            v = [it['v'] for it in self.items]
            return {'good': v.count(GOOD), 'bad': v.count(BAD), 'this': v.count(THIS), 'queries': len(self.queries)}

    def forget(self) -> None:
        """Tous les avis oubliés (et ce qui en était appris)."""
        with self.lock:
            self.items, self.queries, self._fit = [], {}, None
            self._journal = [('clear',)] if self.path is not None else []
            self._version += 1
        self.save()

    def _stamp(self) -> int:
        """L'empreinte des avis (leur version, changée à chaque avis donné, retiré, relu ou oublié) : les poids
        appris ne sont recalculés que si elle change."""
        with self.lock:
            return self._version

    # --- les poids appris -----------------------------------------------------------------------------------
    def pairs(self, m: SI.Match):
        """(X des bons, masques, X des mauvais, masques, poids des paires) : dans chaque recherche jugée, chaque bon
        face à chaque mauvais (les résultats au-dessus d'un « c'est celui-là » : mauvais ; une paire avec lui compte
        double). X : la ressemblance de chaque critère, à la puissance de l'exigence."""
        crit = SI.CRITERIA
        groups: dict = {}
        with self.lock:
            for it in self.items:
                g = groups.setdefault(it['q'], ([], []))
                if it['v'] > 0:
                    g[0].append((it['sims'], 2.0 if it['v'] == THIS else 1.0))
                else:
                    g[1].append((it['sims'], 1.0))
                if it['v'] == THIS:
                    g[1].extend((s, 2.0) for s in it['above'])
        rows = []
        for pos, neg in groups.values():
            for sp, wp in pos:
                for sn, wn in neg:
                    rows.append((sp, sn, max(wp, wn)))

        def vec(s):
            x = np.array([float(s.get(c, 0.0)) ** m.severity for c in crit])
            k = np.array([1.0 if c in s else 0.0 for c in crit])
            return x, k
        if not rows:
            return None
        xp, kp = zip(*(vec(r[0]) for r in rows))
        xn, kn = zip(*(vec(r[1]) for r in rows))
        return np.array(xp), np.array(kp), np.array(xn), np.array(kn), np.array([r[2] for r in rows])

    def multipliers(self, m: SI.Match | None = None) -> dict:
        """Le multiplicateur appris de chaque critère (1 : rien appris), pour les poids réglés `m`."""
        m = (m or SI.Match()).clean()
        w = np.array([m.weight(c) for c in SI.CRITERIA])
        stamp = (tuple(w), m.severity, self._stamp())
        with self.lock:
            if self._fit is not None and self._fit[0] == stamp:
                return dict(self._fit[1])
        data = self.pairs(m)
        theta = np.zeros(len(SI.CRITERIA))
        if data is not None and w.sum() > 0:
            xp, kp, xn, kn, pw = data
            kp, kn = kp * (w > 0), kn * (w > 0)
            pw = pw / pw.sum()
            for _ in range(ROUNDS):
                a = w * np.exp(theta)
                dp, dn = np.maximum(kp @ a, 1e-12), np.maximum(kn @ a, 1e-12)
                fp, fn = (xp * kp) @ a / dp, (xn * kn) @ a / dn
                z = np.clip((MARGIN - (fp - fn)) / SOFT, -50, 50)
                sz = 1.0 / (1.0 + np.exp(-z))            # perte : sigmoïde (une paire sans espoir ne tire plus)
                gd = -sz * (1.0 - sz) / SOFT             # d(perte)/d(écart)
                gp = kp * a * (xp - fp[:, None]) / dp[:, None]
                gn = kn * a * (xn - fn[:, None]) / dn[:, None]
                grad = (pw * gd) @ (gp - gn) + 2 * RIDGE * theta
                theta = np.clip(theta - STEP * grad, -LIMIT, LIMIT)
        out = {c: (round(float(math.exp(t)), 4) if w[i] > 0 else 1.0) for i, (c, t) in enumerate(zip(SI.CRITERIA,
                                                                                                    theta))}
        with self.lock:
            self._fit = (stamp, out)
        return dict(out)

    def adjust(self, m: SI.Match) -> SI.Match:
        """Les poids réglés `m` multipliés par ceux appris."""
        import dataclasses
        m = m.clean()
        mult = self.multipliers(m)
        return dataclasses.replace(m, **{'w_' + c: min(100.0, getattr(m, 'w_' + c) * mult[c])
                                         for c in SI.CRITERIA}).clean()

    # --- les exemples ---------------------------------------------------------------------------------------
    def bonuses(self, query: dict, m: SI.Match | None = None) -> dict:
        """Clé d'un fichier → (avis, proximité de 0 à 1) d'après les recherches jugées semblables à `query` (au
        moins EXEMPLAR_MIN) ; pour chaque fichier, l'avis de la recherche la plus proche."""
        m = (m or SI.Match()).clean()
        with self.lock:
            queries, items = dict(self.queries), list(self.items)
        near = {}
        same = qid(query)
        for k, q in queries.items():
            s = 1.0 if k == same else SI.score(query, q, m)[0] / 100.0
            if s >= EXEMPLAR_MIN:
                near[k] = min(1.0, (s - EXEMPLAR_MIN) / (1.0 - EXEMPLAR_MIN)) if EXEMPLAR_MIN < 1 else 1.0
        out = {}
        for it in items:
            c = near.get(it['q'])
            if c is None:
                continue
            cur = out.get(it['key'])
            if cur is None or c > cur[1]:
                out[it['key']] = (it['v'], c)
        return out

    @staticmethod
    def apply(s: float, bonus) -> float:
        """Le score `s` (%) corrigé par un avis (avis, proximité) : « c'est celui-là » vers 100, bon vers 100 à
        moitié, mauvais vers 0."""
        v, c = bonus
        if v == THIS:
            s = s + (100.0 - s) * c
        elif v == GOOD:
            s = s + (100.0 - s) * GOOD_LIFT * c
        elif v == BAD:
            s = s * (1.0 - BAD_CUT * c)
        return round(max(0.0, min(100.0, s)), 2)


def _compact(journal) -> list:
    """Le journal réduit à son dernier « tout oublié » et, après lui, au dernier changement de chaque (recherche,
    fichier), dans l'ordre où ils ont été faits : rejoué, il donne le même résultat (chaque changement remplace le
    précédent de la même paire)."""
    start = max((i for i, op in enumerate(journal) if op[0] == 'clear'), default=-1)
    last: dict = {}
    for op in journal[start + 1:]:
        last.pop((op[1], op[2]), None)                   # (remis à la fin : l'ordre des derniers changements)
        last[(op[1], op[2])] = op
    return journal[start:start + 1] + list(last.values()) if start >= 0 else list(last.values())


def _bound(items, queries):
    """Les avis et recherches bornés : MAX_ITEMS avis au plus, ceux des MAX_QUERIES recherches les plus récentes."""
    items = items[-MAX_ITEMS:]
    keep = set(list(dict.fromkeys(reversed([it['q'] for it in items])))[:MAX_QUERIES])
    return [it for it in items if it['q'] in keep], {k: v for k, v in queries.items() if k in keep}


def _clean_sims(sims) -> dict:
    return {c: round(max(0.0, min(1.0, float(v))), 4) for c, v in (sims or {}).items()
            if c in SI.CRITERIA and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)}


def _valid_item(it) -> bool:
    if not isinstance(it, dict) or not isinstance(it.get('q'), str) or not isinstance(it.get('key'), str):
        return False
    if it.get('v') not in (GOOD, BAD, THIS) or not isinstance(it.get('sims'), dict):
        return False
    if not isinstance(it.get('above', []), list) or not all(isinstance(s, dict) for s in it.get('above', [])):
        return False
    it.setdefault('file', it['key'])
    it.setdefault('above', [])
    it['sims'] = _clean_sims(it['sims'])
    it['above'] = [_clean_sims(s) for s in it['above']]
    return True


_SHARED: dict = {}
_SHARED_LOCK = threading.Lock()


def shared(path=None) -> Learner:
    """Les avis de `path` (d'office à côté de l'index), un seul `Learner` par fichier pour tout le programme."""
    p = pathlib.Path(path) if path is not None else default_path()
    k = SI.key_of(p)
    with _SHARED_LOCK:
        if k not in _SHARED:
            _SHARED[k] = Learner(p)
        return _SHARED[k]
