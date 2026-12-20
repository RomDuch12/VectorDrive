"""Décalages enchaînés (demande du 16/12 : « 1x+8 puis 1x-5 »).

Une **suite** est une liste d'étapes (fois, distance) : « 3x+2 » fait trois décalages successifs de 2. Chaque décalage
part du résultat du précédent — +8 puis −5 n'est pas +3 : les coins s'arrondissent, les creux étroits se bouchent.
Calcul pur, sans interface : `clean` (une suite relue d'un réglage), `label`, `load` / `dump` (les suites gardées),
`unite` (réunir les décalages qui se croisent, comme la commande Décaler) et `chain`."""
from __future__ import annotations

import json
import math

from . import parallel, pathops, progress
from .geom import Path

MAX_TIMES = 200                                          # décalages au plus par étape (comme la fenêtre Décaler)
MAX_STEPS = 50
MAX_DISTANCE = 1000.0
MAX_NAME = 60
JOINS = ('round', 'miter', 'bevel')


class Vanished(Exception):
    """Une étape ne laisse rien d'une ou de plusieurs formes : `step` et `turn` (à partir de 1), `times` passages
    prévus, `count` formes perdues."""

    def __init__(self, step: int, turn: int, times: int, count: int):
        super().__init__(f'étape {step}, passage {turn}/{times} : {count} forme(s) sans résultat')
        self.step, self.turn, self.times, self.count = step, turn, times, count


def _step(x) -> tuple[int, float] | None:
    """Une étape (fois, distance en mm) valable, sinon None."""
    try:
        n, d = x
        if isinstance(n, (bool, str)) or isinstance(d, (bool, str)):
            return None
        n, d = float(n), float(d)
    except (TypeError, ValueError, OverflowError):
        return None
    if not (math.isfinite(n) and math.isfinite(d)) or n != int(n) or not 1 <= n <= MAX_TIMES:
        return None
    return (int(n), d) if 1e-6 < abs(d) <= MAX_DISTANCE else None


def clean(raw) -> list[tuple[int, float]]:
    """Les étapes de `raw` ; une seule étape illisible : liste vide (une suite amputée ferait un autre contour)."""
    if not isinstance(raw, (list, tuple)) or not 0 < len(raw) <= MAX_STEPS:
        return []
    steps = [_step(x) for x in raw]
    return [] if None in steps else steps


def step_label(n: int, d: float, point: str = '.') -> str:
    """« 1x+8 », « 3x−0.5 » (« 3x−0,5 » avec `point` = ',')."""
    return f'{n}x{d:+g}'.replace('-', '−').replace('.', point)


def label(steps, then: str = 'puis', point: str = '.') -> str:
    return f' {then} '.join(step_label(n, d, point) for n, d in steps)


def load(text) -> list[dict]:
    """Les suites gardées (JSON du réglage), dans l'ordre ; ce qui est illisible est laissé de côté, sans erreur, comme
    un nom déjà pris (le premier reste : deux boutons du même nom ne se distingueraient pas)."""
    try:
        raw = json.loads(str(text or '[]'))
    except (ValueError, RecursionError):
        return []
    out, seen = [], set()
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict) or not isinstance(e.get('nom'), str):
            continue
        name, steps = ' '.join(e['nom'].split())[:MAX_NAME], clean(e.get('etapes'))
        if name and steps and name not in seen:
            seen.add(name)
            out.append({'nom': name, 'etapes': steps, 'jonction': e.get('jonction') if e.get('jonction') in JOINS else
                        'round', 'intermediaires': e.get('intermediaires') is True, 'reunir': e.get('reunir') is not False})
    return out


def dump(suites: list[dict]) -> str:
    return json.dumps(suites, ensure_ascii=False)


def unite(entries: list[tuple]) -> tuple[list[tuple], int, int]:
    """Réunir les décalages qui se croisent : `entries` = (clé, tracé, …), seuls ceux d'une même clé (outil, rang…) sont
    réunis. Morceau par morceau (une lettre d'un texte, une forme) : seuls ceux qui se croisent le sont, à la place du
    premier tracé d'où ils viennent ; le reste de chaque tracé reste tel quel. Rend (entrées, réunis, en combien)."""
    joined = into = 0
    by: dict = {}
    for i, e in enumerate(entries):
        by.setdefault(e[0], []).append(i)
    rest: dict = {}
    adds: dict = {}
    for idx in by.values():
        pieces, owner = [], []
        for i in idx:
            for r in pathops.regions(entries[i][1]):
                if any(c.closed for c in r.contours):    # un contour ouvert décalé : jamais réuni
                    pieces.append(r)
                    owner.append(i)
        groups = pathops.crossing_groups(pieces, owner)
        used = {m for g in groups for m in g}
        for g in groups:
            adds.setdefault(min(owner[m] for m in g), []).append(pathops.union_all([pieces[m] for m in g]))
            joined, into = joined + len(g), into + 1
        for i in {owner[m] for m in used}:
            rest[i] = [c for m, r in enumerate(pieces) if owner[m] == i and m not in used
                       for c in r.contours] + [c for c in entries[i][1].contours if not c.closed]
    kept = []
    for i, e in enumerate(entries):
        if i not in rest:
            kept.append(e)
        elif rest[i]:
            kept.append((e[0], Path(rest[i]), *e[2:]))
        kept += [(e[0], q, *e[2:]) for q in adds.get(i, [])]
    return kept, joined, into


def lost_pieces(before: Path, after: Path) -> int:
    """Combien de morceaux pleins de `before` un retrait a fait disparaître : ceux où rien de `after` ne se trouve (le
    retrait d'un morceau est dans ce morceau)."""
    import numpy as np

    from .punch import inside
    parts = [r for r in pathops.regions(before) if any(c.closed for c in r.contours)]
    if len(parts) < 2:
        return 0                                         # un seul : `after` vide, dit autrement (`Vanished`)
    starts = [c.segments[0].start for c in after.contours if c.closed and c.segments]
    n = 0
    for r in parts:
        x0, y0, x1, y1 = r.bbox()
        near = [q for q in starts if x0 <= q[0] <= x1 and y0 <= q[1] <= y1]
        polys = [np.asarray(c.flatten(1e-3), float) for c in r.contours] if near else []
        n += not any(inside(q, polys) for q in near)
    return n


def chain(entries: list[tuple], steps: list, join: str = 'round', union: bool = True, between: bool = False,
          fit: float = 0.0) -> dict:
    """Applique la suite aux `entries` = (clé, tracé, …). Chaque décalage part du résultat du précédent, réuni si
    `union`, puis allégé comme par la commande Décaler (`fit` : points minimaux à cette tolérance ; 0 : non) : le
    résultat est celui de décalages simples enchaînés à la main, et un tracé brut, aux milliers de petits segments, ne
    passe pas d'une étape à l'autre (relecture du 17/12 : carré à trou 2x+2 arrondi, 17 s → 0,2 s). Rend {'out' :
    entrées finales (avec `between`, précédées de celles de chaque passage), 'lost' : {étape : morceaux disparus en
    route}, 'joined', 'into' : réunions du dernier passage, 'exact', 'approx'}. Une forme dont il ne reste rien :
    `Vanished`, rien n'est rendu."""
    from . import curvefit, workers
    out, lost = [], {}
    joined = into = exact = approx = done = 0
    total = sum(n for n, _d in steps)
    cur = list(entries)
    for k, (times, d) in enumerate(steps, 1):
        for turn in range(1, times + 1):
            with progress.span(done / total, (done + 0.6) / total):
                res = workers.adaptive_map(parallel.offset_job, [(e[1], [d], join) for e in cur])
            gone = sum(1 for r in res if not r[0])
            if gone:
                raise Vanished(k, turn, times, gone)
            exact, approx = exact + sum(r[1] for r in res), approx + sum(r[2] for r in res)
            if d < 0:
                n = sum(lost_pieces(e[1], r[0][0]) for e, r in zip(cur, res))
                if n:
                    lost[k] = lost.get(k, 0) + n
            cur = [(e[0], r[0][0], *e[2:]) for e, r in zip(cur, res)]
            joined = into = 0
            if union:
                with progress.span((done + 0.6) / total, (done + 0.8) / total):
                    cur, joined, into = unite(cur)
            if fit > 0:
                with progress.span((done + 0.8) / total, (done + 1) / total):
                    cur = [(e[0], q, *e[2:]) for e, q in zip(cur, curvefit.minimal_paths([e[1] for e in cur], fit))]
            done += 1
            progress.check()
            if between or done == total:
                out += cur
    return {'out': out, 'lost': lost, 'joined': joined, 'into': into, 'exact': exact, 'approx': approx}
