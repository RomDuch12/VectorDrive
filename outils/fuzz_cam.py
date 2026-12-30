"""Usinage au hasard : formes et réglages tirés au sort, parcours calculés, puis contrôlés par une géométrie à part.

    python outils/fuzz_cam.py [--n 400] [--graine 1] [--natures contour,poche] [--seul GRAINE]

Vérifie, pour chaque opération : aucune exception, coordonnées finies ; l'outil n'entame pas la matière à garder (la
pièce d'un détourage, les bords et les îlots d'une poche) ; aucun rapide en travers sous la surface ; une poche ne laisse
pas pleine une zone où l'outil entre. Chaque cas fautif est affiché avec sa graine et ses réglages, pour le rejouer."""
from __future__ import annotations

import argparse
import math
import pathlib
import random
import sys
import time
import traceback

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.cam import model as M, strategies as S  # noqa: E402
from vectordrive.core import geom, pathops  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.core.geom import Conic, Contour, Cubic, Line, Path  # noqa: E402

#: ce que l'outil peut mordre sans que ce soit une faute (mm) : tolérance d'aplatissement et des retraits
BITE = 0.03
KINDS = ('contour', 'poche', 'trochoidal', 'reste')


def shape(rng: random.Random, x: float, y: float, size: float) -> Contour:
    """Un contour fermé d'à peu près `size` mm autour de (x, y)."""
    kind = rng.choice(['rect', 'rond', 'cercle', 'etoile', 'poly', 'courbe', 'fente'])
    r = size / 2
    if kind == 'rect':
        return geom.rect(x - r, y - r, size, size * rng.uniform(0.2, 1.0), 0.0)
    if kind == 'rond':
        h = size * rng.uniform(0.3, 1.0)
        return geom.rect(x - r, y - r, size, h, h * rng.uniform(0.05, 0.5))
    if kind == 'fente':
        h = size * rng.uniform(0.04, 0.2)
        return geom.rect(x - r, y - h / 2, size, h, h * rng.choice([0.0, 0.5]))
    if kind == 'cercle':
        return geom.circle((x, y), r)
    if kind == 'etoile':
        return geom.star((x, y), r, r * rng.uniform(0.25, 0.8), rng.randint(3, 9), rng.uniform(0, 90))
    n = rng.randint(3, 11)
    turn = sorted(rng.uniform(0, 2 * math.pi) for _ in range(n))
    pts = [(x + r * rng.uniform(0.3, 1) * math.cos(a), y + r * rng.uniform(0.3, 1) * math.sin(a)) for a in turn]
    segs = []
    for a, b in zip(pts, pts[1:] + pts[:1]):
        k = rng.random() if kind == 'courbe' else 0.0
        mid = ((a[0] + b[0]) / 2 + rng.uniform(-0.2, 0.2) * size, (a[1] + b[1]) / 2 + rng.uniform(-0.2, 0.2) * size)
        segs.append(Line(a, b) if k < 0.3 else Conic(a, mid, b, rng.uniform(0.5, 1.0)) if k < 0.6 else
                    Cubic(a, mid, (mid[0] + rng.uniform(-0.1, 0.1) * size, mid[1] + rng.uniform(-0.1, 0.1) * size), b))
    return Contour(segs, True)


def drawing(rng: random.Random) -> Path:
    size = rng.uniform(4, 60)
    out = [shape(rng, rng.uniform(-50, 50), rng.uniform(-50, 50), size)]
    x0, y0, x1, y1 = out[0].bbox()
    for _ in range(rng.choice([0, 0, 1, 1, 2, 4])):      # îlots, trous, voisins, recouvrements
        out.append(shape(rng, rng.uniform(x0, x1), rng.uniform(y0, y1), size * rng.uniform(0.05, 0.5)))
    return Path([c.reversed() if rng.random() < 0.3 else c for c in out])


def settings(rng: random.Random, kind: str, tool, big) -> M.Operation:
    maybe = lambda p, v, other: v if rng.random() < p else other   # noqa: E731
    op = M.Operation(kind=kind, tool_id=tool.id, depth=rng.choice([0.2, 1.0, 3.0]), climb=rng.random() < 0.5,
                     stock=maybe(0.2, rng.uniform(0, 0.3), 0.0), finish=rng.random() < 0.3,
                     ramp=rng.random() < 0.4, ramp_angle=rng.choice([0.0, 2.0, 20.0]), start_policy=maybe(0.5, 'dessin', 'proche'),
                     pass_order=maybe(0.3, 'global', 'poche'), link_passes=rng.random() < 0.3)
    if kind == 'contour':
        op.side = rng.choice(['exterieur', 'interieur'])
        if rng.random() < 0.4:
            op.lead_in, op.lead_out = rng.uniform(0, 3), rng.uniform(0, 3)
            op.lead_mode = rng.choice(['arc', 'ligne'])
        op.tabs = maybe(0.2, rng.randint(1, 5), 0)
        op.common_line = rng.random() < 0.2
        op.corner_loops = op.side == 'exterieur' and rng.random() < 0.2
        op.trochoidal = rng.random() < 0.1
    elif kind == 'poche':
        op.pocket_mode = rng.choice(['concentrique', 'balayage'])
        op.pocket_spiral = rng.random() < 0.3
        op.pocket_outside_in = rng.random() < 0.3
        op.corner_opt = rng.random() < 0.3
        op.ramp_helix = maybe(0.3, rng.uniform(0.2, 2), 0.0)
        op.stepover_mm = maybe(0.4, tool.diameter * rng.uniform(0.1, 0.95), 0.0)
        op.sweep_angle = rng.choice([0.0, 30.0, 90.0])
        op.sweep_angle_mode = rng.choice(['fixe', 'optimise', 'croise'])
        op.sweep_direction = rng.choice(['aller_retour', 'opposition', 'avalant'])
        op.sweep_by_zone = rng.random() < 0.5
        op.sweep_contour = rng.choice(['sans', 'avant', 'apres'])
    elif kind == 'reste':
        op.ref_tool_id = big.id
    elif kind == 'trochoidal':
        op.troch_geom = rng.choice(['detourage', 'poche'])
        op.side = rng.choice(['exterieur', 'interieur'])
        op.troch_loop = rng.choice(['d', 'cercle'])
        op.troch_fin_n = rng.choice([0, 1])
        op.troch_entry = rng.choice(['helice', 'rampe'])
    return op


def straight(moves):
    """Les mouvements, arcs remplacés par des cordes (à 1 µm) : (nature, x, y, z)."""
    prev = None
    for m in moves:
        if m.is_arc and prev is not None:
            r = math.dist(prev[:2], (m.cx, m.cy))
            a0, a1 = math.atan2(prev[1] - m.cy, prev[0] - m.cx), math.atan2(m.y - m.cy, m.x - m.cx)
            turn = (a1 - a0) % (2 * math.pi) if m.kind == 'arc_ccw' else -((a0 - a1) % (2 * math.pi))
            if abs(turn) < 1e-9 or abs(abs(turn) - 2 * math.pi) < 1e-9:
                turn = math.copysign(2 * math.pi, 1 if m.kind == 'arc_ccw' else -1)      # un tour entier
            n = max(1, math.ceil(abs(turn) / (2 * math.acos(1 - min(0.5, 0.001 / max(r, 1e-6))))))
            for k in range(1, n):
                a = a0 + turn * k / n
                yield 'feed', m.cx + r * math.cos(a), m.cy + r * math.sin(a), prev[2] + (m.z - prev[2]) * k / n
        prev = (m.x, m.y, m.z)
        yield ('feed' if m.is_arc else m.kind), m.x, m.y, m.z


def parity(path, tol: float = 0.0005):
    """La région pair-impair de `path` sans passer par `core.pathops` : bords coupés à leurs croisements, chaque face
    gardée ou non d'après les bords à droite d'un de ses points."""
    lines, sides = [], []
    for c in path.contours:
        p = np.array([(q[0], q[1]) for q in c.flatten(tol)])
        if len(p) < 2:
            continue
        if tuple(p[0]) != tuple(p[-1]):
            p = np.vstack([p, p[:1]])
        p = p[np.r_[True, np.any(np.diff(p, axis=0) != 0, axis=1)]]
        if len(p) > 2:
            lines.append(shapely.LineString(p))
            sides.append(np.c_[p[:-1], p[1:]])
    if not lines:
        return shapely.Polygon()
    a, keep = np.vstack(sides), []
    for f in shapely.get_parts(shapely.polygonize([shapely.union_all(lines)])):
        q = f.representative_point()
        s = a[(a[:, 1] > q.y) != (a[:, 3] > q.y)]
        if f.area > 1e-9 and (s[:, 0] + (q.y - s[:, 1]) * (s[:, 2] - s[:, 0]) / (s[:, 3] - s[:, 1]) > q.x).sum() % 2:
            keep.append(f)
    return shapely.union_all(keep)


def swept(moves, r: float):
    """(surface couverte sous Z 0 par une fraise de rayon `r`, rapides en travers sous Z 0)."""
    lines, bad, prev, run = [], [], None, []
    for way, *p in straight(moves):
        p = tuple(p)
        if prev is not None:
            low = min(prev[2], p[2]) < -1e-6
            if low and way == 'rapid' and math.dist(prev[:2], p[:2]) > 1e-6:
                bad.append((prev, p))
            if low:
                run = run or [prev[:2]]
                run.append(p[:2])
            elif run:
                lines.append(run)
                run = []
        prev = p
    if run:
        lines.append(run)
    if not lines or r <= 0:
        return shapely.Polygon(), bad
    dots = [shapely.Point(q[0]).buffer(r, quad_segs=32) for q in lines if len(set(q)) == 1]
    ways = shapely.multilinestrings([shapely.LineString(q) for q in lines if len(set(q)) > 1] or [])
    return shapely.union_all([pathops.wide_line(ways, r, 32), *dots]), bad


def run_case(seed: int, kinds=KINDS) -> tuple[str, list[str]]:
    """(description, fautes) d'un cas."""
    rng = random.Random(seed)
    path = drawing(rng)
    kind = rng.choice(kinds)
    d = rng.choice([0.5, 1.0, 2.0, 3.0, 6.0])
    tool = M.CamTool(name='f', diameter=d, step_down=rng.choice([0.5, 1.0, 5.0]), cut_length=10.0,
                     stepover=rng.choice([0.2, 0.4, 0.5, 0.8]))
    big = M.CamTool(name='g', diameter=d * rng.choice([2.0, 3.0]), step_down=1.0, cut_length=10.0)
    op = settings(rng, kind, tool, big)
    base = M.Operation()
    text = f'{kind} Ø {d} ' + ' '.join(f'{k}={v!r}' for k, v in sorted(vars(op).items())
                                       if k not in ('id', 'tool_id', 'ref_tool_id', 'kind') and v != getattr(base, k, None))
    doc = Document()
    doc.add(Shape(path=path, tool=1))
    setup = M.CamSetup(tools=[tool, big], operations=[op])
    try:
        tp = S.compute(doc, setup, op)
    except Exception:                                    # noqa: BLE001 — c'est ce qu'on cherche
        return text, ['exception\n' + traceback.format_exc(limit=-4)]
    faults = []
    if not all(math.isfinite(v) for m in tp.moves for v in (m.x, m.y, m.z)):
        return text, ['coordonnée non finie']
    region = parity(path)
    r = d / 2
    core, bad = swept(tp.moves, r - BITE)
    outside = kind in ('contour', 'trochoidal') and getattr(op, 'side', '') == 'exterieur' and \
        getattr(op, 'troch_geom', '') != 'poche' if kind == 'trochoidal' else kind == 'contour' and op.side == 'exterieur'
    keep = region if outside else shapely.box(-500, -500, 500, 500).difference(region)
    hit = core.intersection(keep)
    if hit.area > 0.02:
        p = max(shapely.get_parts(hit), key=lambda g: g.area).representative_point()
        faults.append(f'matière entamée : {hit.area:.3f} mm² vers ({p.x:.3f}, {p.y:.3f})')
    if bad:
        a, b = max(bad, key=lambda ab: math.dist(ab[0][:2], ab[1][:2]))
        faults.append(f'{len(bad)} rapide(s) sous la surface, {math.dist(a[:2], b[:2]):.2f} mm à Z {min(a[2], b[2]):.2f} '
                      f'vers ({a[0]:.2f}, {a[1]:.2f})')
    if kind == 'poche' and (op.pocket_mode == 'concentrique' or op.sweep_contour != 'sans'):    # (sans : bord en dents)
        room = region.buffer(-(r + op.stock + 0.02), quad_segs=32)
        reach = room.buffer(r - 0.02, quad_segs=32) if not room.is_empty else room
        whole, _bad = swept(tp.moves, r + 0.02)
        left = reach.difference(whole).buffer(-0.03).buffer(0.03) if not reach.is_empty else reach
        if left.area > 0.05:
            p = max(shapely.get_parts(left), key=lambda g: g.area).representative_point()
            faults.append(f'zone laissée pleine : {left.area:.2f} mm² sur {reach.area:.1f} vers ({p.x:.2f}, {p.y:.2f}) ; '
                          f'{tp.warnings[:3]}')
    return text, faults


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--n', type=int, default=400)
    ap.add_argument('--graine', type=int, default=1)
    ap.add_argument('--natures', default=','.join(KINDS))
    ap.add_argument('--seul', type=int, default=0, help='une seule graine, telle qu’affichée')
    a = ap.parse_args(argv)
    kinds = tuple(k for k in a.natures.split(',') if k)
    seeds = [a.seul] if a.seul else [a.graine * 1_000_003 + k for k in range(a.n)]
    bad, t0, worst = 0, time.perf_counter(), (0.0, 0)
    for s in seeds:
        t = time.perf_counter()
        text, faults = run_case(s, kinds)
        worst = max(worst, (time.perf_counter() - t, s))
        if faults:
            bad += 1
            print(f'— graine {s} : {text}')
            for f in faults:
                print('   ' + f.rstrip().replace('\n', '\n   '), flush=True)
    print(f'{len(seeds)} cas, {bad} fautifs, {time.perf_counter() - t0:.0f} s ; le plus lent : {worst[0]:.1f} s '
          f'(graine {worst[1]})')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
