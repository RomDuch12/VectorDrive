"""Round rlinkprev : l'étape liée (`cam/linkprev.remaining_only`) allégée. Les morceaux de coupe sont des tableaux
numpy (`_piece_arrays`, `_Pieces` : 49 octets par morceau au lieu d'une liste de tuples de près de 350), lus par
paquets ; rayons de fenêtre et morceaux raides comptés d'un coup ; l'outil du moteur natif gardé par la carte ; les
tuiles comptées par numpy. Mêmes morceaux au bit près que `_pieces`, mêmes cartes, mêmes mouvements et
avertissements que le code d'avant (recopié ci-dessous), avec le moteur natif et sans lui ; moins de mémoire."""
import gc
import hashlib
import math
import os
import random
import tempfile
import tracemalloc
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rlinkprev.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import numpy as np  # noqa: E402

from vectordrive.cam import linkprev as L  # noqa: E402
from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import simulate as SIM  # noqa: E402
from vectordrive.cam import stamp_native as NS  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402


def old_remaining_only(tp, previous, setup, op):
    """`linkprev.remaining_only` d'avant ce round, recopiée telle quelle (morceaux en liste de tuples `_pieces`, un
    rayon `reach` par morceau, `_steep_gain` pour chacun) : la référence des essais."""
    import copy
    from vectordrive.cam import simulate as SIM
    z0 = float(getattr(op, 'z_start', 0.0) or 0.0)
    if z0:
        flat = copy.copy(op)
        flat.z_start = 0.0
        out = old_remaining_only(L._shifted(tp, -z0), [L._shifted(p, -z0) for p in previous], setup, flat)
        out.moves = L._shifted(out, z0).moves
        return out
    from vectordrive.core import progress
    prev = L.cutting(previous)
    if not prev:
        tp.warnings.append('lier au parcours précédent : aucun parcours avant celui-ci — usiné en entier')
        return tp
    tool0 = setup.tool(tp.tool_id)
    if tool0 is None:
        return tp
    tol = max(1e-3, setup.tolerance / 2)
    pieces = L._pieces(tp, tol)
    if not pieces:
        return tp
    r_tip = tool0.radius_at(0.0) if tool0.kind == 'conique' else tool0.diameter / 2
    res0 = min(0.05, max(0.01, r_tip / 3))
    res = min(res0, max(L.RES_MIN, r_tip / L.RES_DIV))
    H = L._Tiles(pieces, tool0, res)
    if H.coarse and H.res > min(L.COARSE_MAX, 3 * res0):
        tp.warnings.append(f'lier au parcours précédent : surface trop grande pour suivre la matière finement (pas de '
                           f'{H.res:.3f} mm) — parcours gardé en entier')
        return tp
    x0, y0, res = H.x0, H.y0, H.res
    coarse = H.coarse and res > res0 + 1e-12
    nat = H.native()
    for tp_prev in prev:
        tool = SIM.sim_tool(setup, tp_prev, res)
        r = max(tool.body_diameter() / 2, res / 2)
        reach = SIM.cut_radius_of(tool, r, res)
        if nat is not None:
            L._stamp_native(nat, tp_prev, tool, reach, res)
            continue
        p0 = None
        for i, m in enumerate(tp_prev.moves):
            if i % 500 == 0:
                progress.step(i, len(tp_prev.moves), L.SLOW_TEXT)
            here = (m.x, m.y, m.z)
            if p0 is not None and m.kind != 'rapid' and min(p0[2], m.z) < 0:
                pts = [p0] + (list(M.arc_points(p0, m, res / 2)) if m.is_arc else [here])
                for a, b in zip(pts, pts[1:]):
                    if a[2] < 0 or b[2] < 0:
                        H.stamp(a, b, tool, reach(-min(a[2], b[2])))
            p0 = here
    tool = SIM.sim_tool(setup, tp, res)
    r = max(tool.body_diameter() / 2, res / 2)
    reach = SIM.cut_radius_of(tool, r, res)
    if nat is not None:
        nt = NS.tool_of(tool)
    goal = L._goal(H, pieces, tool, reach, nt if nat is not None else None)
    moves: list = []
    pos = None
    n = 0
    for k, (a, b, kind) in enumerate(pieces):
        if k % 500 == 0:
            progress.step(k, len(pieces), 'Lier au parcours précédent : morceau {0} sur {1}' if nat is not None
                          else L.SLOW_TEXT)
        rc = reach(-min(a[2], b[2]))
        if nat is not None:
            if nat.gain(a[0], a[1], a[2], b[0], b[1], b[2], rc, nt)[0] <= L.TOL_Z and \
                    L._steep_gain(a, b, reach, lambda p, q, rp: nat.gain(*p, *q, rp, nt)[0]) <= L.TOL_Z:
                continue
        else:
            surfs = H.surfaces(a, b, tool, rc)
            if max((L._gain(s) for s in surfs), default=0.0) <= L.TOL_Z and \
                    L._steep_gain(a, b, reach, lambda p, q, rp: L._gain_on(H, p, q, tool, rp, x0, y0, res)) <= L.TOL_Z:
                continue
        down = False
        if pos is None or math.dist(pos, a) > 1e-6:
            down = kind.startswith('plunge') and b[2] < a[2] - 1e-9 and \
                L._join(moves, pos, b, op, tool, H, x0, y0, res, reach, goal, retract=False)
            if not down:
                L._join(moves, pos, a, op, tool, H, x0, y0, res, reach, goal)
        if nat is not None:
            nat.apply(a[0], a[1], a[2], b[0], b[1], b[2], rc, nt)
        else:
            for surf in surfs:
                np.minimum(surf[0], surf[1], out=surf[0])
        if not down:
            moves.append(M.Move('plunge' if kind.startswith('plunge') else 'feed', *b, fin=kind.endswith('+')))
        pos = b
        n += 1
    if pos is not None and pos[2] < op.safe_z:
        moves.append(M.Move('rapid', pos[0], pos[1], op.safe_z))
    out = copy.copy(tp)
    out.warnings = list(tp.warnings)
    out.moves = moves
    if not n:
        out.warnings.append('lier au parcours précédent : rien à reprendre, les parcours d\'avant ont tout enlevé')
    else:
        out.warnings.append(f'lier au parcours précédent : {100.0 * n / len(pieces):.0f} % du parcours gardé '
                            '(là où les parcours d\'avant ont laissé de la matière)')
    if coarse:
        out.warnings.append(f'lier au parcours précédent : grande surface, matière suivie au pas de {res:.3f} mm '
                            '(tri approché)')
    return out


def old_keys(box, r, x0, y0, res):
    """`_Tiles._keys` d'avant ce round (une tuile à la fois)."""
    side = L.TILE * res
    i0 = np.floor((box[:, 0] - r - x0) / side).astype(int)
    i1 = np.floor((box[:, 1] + r - x0) / side).astype(int)
    j0 = np.floor((box[:, 2] - r - y0) / side).astype(int)
    j1 = np.floor((box[:, 3] + r - y0) / side).astype(int)
    one = (i0 == i1) & (j0 == j1)
    keys = set(zip(i0[one].tolist(), j0[one].tolist()))
    for a, b, c, d in zip(i0[~one].tolist(), i1[~one].tolist(), j0[~one].tolist(), j1[~one].tolist()):
        keys.update((i, j) for i in range(a, b + 1) for j in range(c, d + 1))
    return keys


def print_of(tps) -> str:
    """Empreinte des mouvements à pleine précision (repr des flottants), avertissements compris."""
    h = hashlib.sha256()
    for x in tps:
        for m in M.split_moves(x.moves):                 # (un mouvement par morceau, comme l'ancien code)
            h.update(f'{m.kind} {m.x!r} {m.y!r} {m.z!r} {m.cx!r} {m.cy!r} {m.fin}\n'.encode())
        h.update('\n'.join(x.warnings).encode())
    return h.hexdigest()


def native_off():
    """Le moteur natif écarté (repli numpy de `linkprev` et de la simulation), comme les rounds 1293 et 1313."""
    return mock.patch.object(NS, 'NATIVE', None)


def tools():
    f2 = M.CamTool(name='f2', kind='fraise', diameter=2.0, step_down=0.3)
    cone = M.CamTool(name='k', kind='conique', diameter=6.0, tip=0.2, angle=30.0, step_down=0.5)
    return f2, cone


def mixed_path(tool_id, rnd, n_lines=12, step=0.25, rows=0):
    """Un parcours de cône fabriqué : lignes à des cotes diverses (avances courtes et longues recoupées), arcs des
    deux sens dont des hélices, plongées droites (morceaux de longueur nulle), passes de finition, remontées raides,
    rapides, un trait au-dessus de la pièce, une cote à -0.0, des coordonnées entières. `rows` : les lignes repassent
    sur autant de rangées (des passes qui n'enlèvent plus rien)."""
    mv = [M.Move('rapid', 0, 0, 2.0), M.Move('rapid', 0.5, 0.5, 0.5), M.Move('plunge', 0.5, 0.5, -0.05)]
    for i in range(n_lines):
        y = 0.5 + (i % rows if rows else i) * 0.6
        z = -0.04 - 0.03 * (i % 5)
        xs = [0.5 + k * step for k in range(int(8 / step) + 1)]
        for k, x in enumerate(xs):
            dz = 0.012 * math.sin(k * 0.7 + i)
            mv.append(M.Move('feed', x, y, z + dz, fin=(i % 4 == 1)))
        mv.append(M.Move('feed', 9.0, y, z))           # un long segment (recoupé en morceaux de PIECE)
        mv.append(M.Move('feed', 9.0, y, -0.35))       # une plongée droite
        mv.append(M.Move('arc_ccw', 9.0, y + 0.6, -0.2, 9.0, y + 0.3))
        mv.append(M.Move('arc_cw', 8.4, y + 0.6, -0.08, 8.7, y + 0.6))      # demi-tour en hélice
        mv.append(M.Move('feed', 8.4, y + 0.6, -0.0))
        mv.append(M.Move('feed', 7.9, y + 0.6, 0.2))   # au-dessus de la pièce
        mv.append(M.Move('rapid', 0.5 + rnd.random(), y + 0.6, 1.0))
        mv.append(M.Move('plunge', 0.5, y + 0.6, -0.03 * (1 + i % 3)))
    mv.append(M.Move('feed', 1, 9, -1))                 # entiers, raide
    mv.append(M.Move('rapid', 1, 9, 2))
    return M.Toolpath(op_id='v', tool_id=tool_id, moves=mv)


def pocket_path(tool_id, w=6.0, h=8.0, z=-0.1):
    """Une passe de fraise en zigzag sur une partie de la surface (ce que les parcours d'avant ont enlevé)."""
    mv = [M.Move('rapid', 0.0, 0.0, 2.0), M.Move('plunge', 0.0, 0.0, z)]
    for k in range(int(h / 0.8) + 1):
        y = k * 0.8
        mv += [M.Move('feed', 0.0 if k % 2 else w, y, z), M.Move('feed', 0.0 if k % 2 else w, y + 0.8, z)]
    mv.append(M.Move('rapid', 0.0, h + 0.8, 2.0))
    return M.Toolpath(op_id='p', tool_id=tool_id, moves=mv)


def case(seed=1, z_start=0.0, n_lines=12):
    f2, cone = tools()
    setup = M.CamSetup(tools=[f2, cone])
    op = M.Operation(kind='vcarve', name='V', tool_id=cone.id, depth=0.4, safe_z=2.0, clear_z=0.5)
    op.z_start = z_start
    tp = mixed_path(cone.id, random.Random(seed), n_lines=n_lines)
    prev = [pocket_path(f2.id)]
    if z_start:                                          # le parcours et ceux d'avant suivent le dessus de la matière
        tp, prev = L._shifted(tp, z_start), [L._shifted(p, z_start) for p in prev]
    return tp, prev, setup, op


def drawing():
    """Un cadre, une lettre en équerre, un triangle : poche puis cône lié."""
    paths = [geom.polyline(p, closed=True) for p in (
        [(0, 0), (40, 0), (40, 30), (0, 30)],
        [(5, 5), (20, 5), (20, 9), (9, 9), (9, 24), (5, 24)],
        [(24, 5), (36, 5), (30, 25)])]
    doc = Document()
    layer = Layer(name='Plan 1', items=[Shape(path=geom.Path([p])) for p in paths])
    doc.layers[:] = [layer]
    doc.active = layer.id
    doc.plate = Plate(width=200, height=100)
    return doc


def linked_setup():
    f2 = M.CamTool(name='f2', kind='fraise', diameter=2.0, step_down=0.3)
    k = M.CamTool(name='k', kind='conique', diameter=6.0, tip=0.2, angle=30.0, step_down=0.5)
    setup = M.CamSetup(tools=[f2, k])
    p = M.Operation(kind='poche', name='P', tool_id=f2.id, depth=0.4, stock=0.15)
    v = M.Operation(kind='vcarve', name='V', tool_id=k.id, depth=0.4, resolution=0.05, vcarve_edges_only=True)
    v.link_previous, v.vcarve_step = True, 0.2
    setup.operations = [p, v]
    return setup


class Pieces(unittest.TestCase):
    """Les morceaux en tableaux : les mêmes que `_pieces`, au bit près, dans le même ordre."""

    def same(self, tp, tol):
        ref = L._pieces(tp, tol)
        got = L._piece_arrays(tp, tol)
        self.assertEqual(len(got), len(ref))
        P = np.array([a + b for a, b, _k in ref], dtype=float).reshape(-1, 6)
        self.assertEqual(got.P.tobytes(), P.tobytes(), 'mêmes coordonnées au bit près (signe des zéros compris)')
        K = [(L._Pieces.PLUNGE if k.startswith('plunge') else 0) | (L._Pieces.FIN if k.endswith('+') else 0)
             for _a, _b, k in ref]
        self.assertEqual(got.K.tolist(), K)
        self.assertEqual(got.K.dtype, np.int8)
        return ref, got

    def test_same_pieces_as_the_list(self):
        for seed in (1, 2, 3):
            tp, _prev, _s, _op = case(seed)
            ref, got = self.same(tp, 0.005)
            kinds = {k for _a, _b, k in ref}
            self.assertTrue({'feed', 'plunge', 'feed+'} <= kinds, kinds)
            self.assertTrue(any(math.hypot(b[0] - a[0], b[1] - a[1]) < L.PIECE * 0.999 for a, b, _k in ref))
        self.same(mixed_path('x', random.Random(5), n_lines=3), 0.05)        # arcs aplatis plus grossièrement

    def test_empty_and_rapid_only(self):
        tp = M.Toolpath(op_id='v', tool_id='x', moves=[M.Move('rapid', 0, 0, 2), M.Move('rapid', 5, 5, 2),
                                                       M.Move('feed', 6, 5, 0.5)])
        got = L._piece_arrays(tp, 0.005)
        self.assertEqual(len(got), 0)
        self.assertEqual(got.P.shape, (0, 6))
        self.assertEqual(len(L._piece_arrays(M.Toolpath(op_id='v', tool_id='x'), 0.005)), 0)

    def test_non_finite_coordinate_refused(self):
        tp = M.Toolpath(op_id='v', tool_id='x', moves=[M.Move('feed', 0, 0, -1), M.Move('feed', math.nan, 0, -1)])
        with self.assertRaises(ValueError):
            L._pieces(tp, 0.005)
        with self.assertRaises(ValueError):
            L._piece_arrays(tp, 0.005)

    def test_radii_and_steep_as_one_by_one(self):
        tp, _prev, setup, _op = case(2)
        got = L._piece_arrays(tp, 0.005)
        ref = L._pieces(tp, 0.005)
        tool = SIM.sim_tool(setup, tp, 0.0125)
        reach = SIM.cut_radius_of(tool, max(tool.body_diameter() / 2, 0.00625), 0.0125)
        radii = got.radii(reach)
        self.assertIs(got.radii(reach), radii, 'gardés pour le même `reach`')
        self.assertEqual(radii.tolist(), [float(reach(-min(a[2], b[2]))) for a, b, _k in ref])
        steep = [int(math.ceil(abs(b[2] - a[2]) / L.DZ_STEP - 1e-9)) > 1 for a, b, _k in ref]
        self.assertEqual(got.steep().tolist(), steep)
        self.assertTrue(any(steep) and not all(steep))

    def test_less_memory_than_the_list(self):
        """40 gravures liées : 1,56 million de morceaux, 520 Mo en liste de tuples gardés tout le tri (la pointe du
        calcul entier) ; en tableaux, sept fois moins au moins."""
        tp = mixed_path('x', random.Random(3), n_lines=40, step=0.1)
        gc.collect()
        tracemalloc.start()
        try:
            ref = L._pieces(tp, 0.005)
            list_size = tracemalloc.get_traced_memory()[0]
            del ref
            gc.collect()
            tracemalloc.reset_peak()
            base = tracemalloc.get_traced_memory()[0]
            got = L._piece_arrays(tp, 0.005)
            arr_size = tracemalloc.get_traced_memory()[0] - base
        finally:
            tracemalloc.stop()
        self.assertGreater(len(got), 3000)
        self.assertLess(arr_size * 5, list_size, f'{arr_size} octets en tableaux contre {list_size} en liste')


class Tiles(unittest.TestCase):
    """La carte bâtie des tableaux : mêmes tuiles, même pas, même origine que de la liste ; `_keys` : le même
    ensemble que la façon d'avant."""

    def test_keys_same_set(self):
        rnd = random.Random(4)
        for _round in range(30):
            n = rnd.randint(1, 400)
            res = rnd.choice((0.005, 0.0125, 0.03, 0.2))
            side = L.TILE * res
            cx, cy = rnd.uniform(-500, 500), rnd.uniform(-500, 500)
            span = rnd.choice((0.1, 1.0, 6.0)) * side
            xs = [cx + rnd.uniform(-3, 3) * side for _ in range(n)]
            ys = [cy + rnd.uniform(-3, 3) * side for _ in range(n)]
            box = np.array([(x, x + rnd.uniform(0, span), y, y + rnd.uniform(0, span)) for x, y in zip(xs, ys)])
            r = rnd.choice((0.0, 0.3, 2.0))
            x0, y0 = float(box[:, 0].min()) - r, float(box[:, 2].min()) - r
            self.assertEqual(L._Tiles._keys(box, r, x0, y0, res), old_keys(box, r, x0, y0, res))
        one = np.array([(0.0, 0.0, 0.0, 0.0)])                # un point : une tuile
        self.assertEqual(L._Tiles._keys(one, 0.1, -0.1, -0.1, 0.01), old_keys(one, 0.1, -0.1, -0.1, 0.01))
        self.assertEqual(L._Tiles._keys(np.empty((0, 4)), 0.1, 0.0, 0.0, 0.01), set())

    def test_same_map_from_arrays(self):
        _f2, cone = tools()
        for tp, res in ((case(1)[0], 0.0125), (mixed_path('x', random.Random(2), n_lines=6), 0.005)):
            ref, got = L._pieces(tp, 0.005), L._piece_arrays(tp, 0.005)
            a, b = L._Tiles(ref, cone, res), L._Tiles(got, cone, res)
            self.assertEqual((a.x0, a.y0, a.res, a.coarse), (b.x0, b.y0, b.res, b.coarse))
            self.assertEqual(list(a.tiles), list(b.tiles))
        with mock.patch.object(L, 'MAX_TILE_CELLS', 3 * L.TILE * L.TILE):   # grande surface : le pas grandit
            tp = case(3)[0]
            a, b = L._Tiles(L._pieces(tp, 0.005), cone, 0.005), L._Tiles(L._piece_arrays(tp, 0.005), cone, 0.005)
            self.assertTrue(a.coarse)
            self.assertEqual((a.x0, a.y0, a.res, a.coarse, list(a.tiles)), (b.x0, b.y0, b.res, b.coarse, list(b.tiles)))

    def goal_pair(self, native: bool):
        tp, _prev, setup, _op = case(1)
        _f2, cone = tools()
        ref, got = L._pieces(tp, 0.005), L._piece_arrays(tp, 0.005)
        res = 0.0125
        H = L._Tiles(ref, cone, res)
        H.block[:] = -0.02                               # de la matière déjà enlevée, pour voir le minimum
        tool = SIM.sim_tool(setup, tp, res)
        reach = SIM.cut_radius_of(tool, max(tool.body_diameter() / 2, res / 2), res)
        nt = NS.tool_of(tool) if native and H.native() is not None else None
        return L._goal(H, ref, tool, reach, nt), L._goal(H, got, tool, reach, nt), H

    def test_same_goal_map_native(self):
        if NS.NATIVE is None:
            self.skipTest('moteur natif absent')
        with mock.patch.object(L, 'NATIVE_CHUNK', 97):  # par paquets : la même carte (minimum)
            a, b, H = self.goal_pair(True)
        self.assertEqual(a.block.tobytes(), b.block.tobytes())
        self.assertLess(a.block.min(), np.float32(-0.02))
        self.assertEqual(H.block.min(), np.float32(-0.02), 'la carte d’origine n’est pas touchée')

    def test_same_goal_map_numpy(self):
        with native_off():
            a, b, _H = self.goal_pair(False)
        self.assertEqual(a.block.tobytes(), b.block.tobytes())
        self.assertLess(a.block.min(), np.float32(-0.02))

    def test_native_tool_kept_by_the_map(self):
        if NS.NATIVE is None:
            self.skipTest('moteur natif absent')
        tp = case(1)[0]
        f2, cone = tools()
        H = L._Tiles(L._piece_arrays(tp, 0.005), cone, 0.0125)
        reach = SIM.cut_radius_of(cone, 3.0, 0.0125)
        seen = []
        real = NS.tool_of

        def count(tool):
            seen.append(tool)
            return real(tool)
        with mock.patch.object(NS, 'tool_of', count):
            g = [L._gain_on(H, (1.0, 1.0, -0.1), (2.0, 1.0, -0.1), cone, reach(0.1), 0, 0, 0) for _ in range(50)]
            self.assertEqual(len(seen), 1, 'un seul `tool_of` pour 50 contrôles avec le même outil')
            self.assertIs(H.native_tool(cone), H.native_tool(cone))
            L._gain_on(H, (1.0, 1.0, -0.1), (2.0, 1.0, -0.1), f2, reach(0.1), 0, 0, 0)
            self.assertEqual(len(seen), 2, 'un autre outil : son outil natif')
        self.assertEqual(len(set(g)), 1)
        self.assertGreater(g[0], 0.0)


class SameMoves(unittest.TestCase):
    """`remaining_only` : mêmes mouvements et avertissements que le code d'avant, avec et sans le moteur natif."""

    def setUp(self):
        S._TP_CACHE.clear()
        self.addCleanup(S._TP_CACHE.clear)

    def compare(self, *args, z_start=0.0, seeds=(1, 2)):
        for seed in seeds:
            new = L.remaining_only(*case(seed, z_start))
            old = old_remaining_only(*case(seed, z_start))
            self.assertEqual(print_of([new]), print_of([old]), f'graine {seed}')
            kinds = [m.kind for m in new.moves]
            self.assertIn('rapid', kinds)
            self.assertIn('plunge', kinds)
            self.assertTrue(any(m.fin for m in new.moves))
            self.assertTrue(any('% du parcours gardé' in w for w in new.warnings), new.warnings)

    def test_same_moves_native(self):
        if NS.NATIVE is None:
            self.skipTest('moteur natif absent')
        self.compare()

    def test_same_moves_numpy(self):
        with native_off():
            self.compare(seeds=(1,))

    def test_same_moves_z_start(self):
        self.compare(z_start=1.5, seeds=(3,))

    def test_same_moves_coarse_and_too_big(self):
        """Grande surface : tri approché (pas plus grossier) puis parcours gardé en entier, comme avant."""
        said = set()
        for tiles in (1, 2, 4, 6, 9):
            with mock.patch.object(L, 'MAX_TILE_CELLS', tiles * L.TILE * L.TILE):
                new, old = L.remaining_only(*case(2, n_lines=100)), old_remaining_only(*case(2, n_lines=100))
            self.assertEqual(print_of([new]), print_of([old]), f'{tiles} tuiles')
            said.update(k for k in ('tri approché', 'gardé en entier') if any(k in w for w in new.warnings))
        self.assertEqual(said, {'tri approché', 'gardé en entier'})

    def test_same_progress_steps(self):
        """L'avancement (et donc Annuler) vu aux mêmes morceaux qu'avant."""
        from vectordrive.core import progress
        tp = mixed_path('x', random.Random(1), n_lines=30, step=0.1)
        seen = {}
        for name, fn in (('new', L.remaining_only), ('old', old_remaining_only)):
            calls = []
            _tp, prev, setup, op = case(1)
            t = M.Toolpath(op_id='v', tool_id=op.tool_id, moves=list(tp.moves))
            with mock.patch.object(progress, 'step', lambda *a, **k: calls.append(a)):
                fn(t, prev, setup, op)
            seen[name] = calls
        self.assertEqual(seen['new'], seen['old'])
        self.assertGreater(len(seen['new']), 3)

    def test_cancel_stops_the_sort(self):
        from vectordrive.core import progress
        tp, prev, setup, op = case(1)

        def stop(k, *_a, **_k):
            if k >= 500:
                raise progress.Cancelled()
        tp = mixed_path(op.tool_id, random.Random(1), n_lines=30, step=0.1)
        with mock.patch.object(progress, 'step', stop):
            with self.assertRaises(progress.Cancelled):
                L.remaining_only(tp, prev, setup, op)

    def test_same_linked_computation(self):
        """Le calcul entier (poche, puis cône lié en paliers) : la même empreinte qu'avec le code d'avant."""
        doc, setup = drawing(), linked_setup()
        new = S.compute_all(doc, setup)
        S._TP_CACHE.clear()
        with mock.patch.object(L, 'remaining_only', old_remaining_only):
            old = S.compute_all(drawing(), linked_setup())
        self.assertEqual(print_of(new), print_of(old))
        self.assertTrue(any('% du parcours gardé' in w for w in new[1].warnings), new[1].warnings)

    def test_less_memory_than_before(self):
        """La pointe de mémoire de l'étape liée (allocations suivies : morceaux, cartes, mouvements rendus) : nettement
        plus basse qu'avec la liste de tuples d'avant."""
        if NS.NATIVE is None:
            self.skipTest('moteur natif absent : trop long')
        _tp, prev, setup, op = case(1)
        tp = mixed_path(op.tool_id, random.Random(9), n_lines=200, step=0.02, rows=12)
        peaks = {}
        for name, fn in (('old', old_remaining_only), ('new', L.remaining_only)):
            t = M.Toolpath(op_id='v', tool_id=op.tool_id, moves=list(tp.moves))
            gc.collect()
            tracemalloc.start()
            try:
                out = fn(t, prev, setup, op)
                peaks[name] = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            peaks[name + '_n'] = len(list(M.split_moves(out.moves)))
            del out
        self.assertEqual(peaks['new_n'], peaks['old_n'])
        self.assertGreater(len(L._pieces(tp, 0.005)), 70000)
        self.assertGreater(peaks['old_n'], 1000)
        self.assertLess(peaks['new'], 0.75 * peaks['old'], peaks)


if __name__ == '__main__':
    unittest.main()
