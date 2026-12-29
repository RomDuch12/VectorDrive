"""Round rram : la mémoire des parcours liés. Une gravure 2,5D à paliers contrôlait ses liaisons au fond par un retrait
de toute la région à chaque distance, toutes en même temps (une par fil) : fils × gravures × coût d'un retrait, plus de
10 Go pour 28 gravures. Forme par forme, autant de calculs à la fois que la mémoire disponible en permet (relue au
départ de chacun), Annuler entre deux formes ; retraits concentriques rendus déjà simplifiés. Parcours identiques."""
import ctypes
import hashlib
import itertools
import math
import os
import random
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rram.ini'))

import shapely  # noqa: E402

from vectordrive.cam import model, strategies as S  # noqa: E402
from vectordrive.core import geom, progress as P, workers  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

GB = 2 ** 30


def motif(seed=3, strokes=46, side=34.0, size=20.0, pitch=0.05):
    """Un motif fabriqué, très découpé (traits soudés au hasard), dans un fond ouvert : peu de trous, beaucoup de
    points, de grandes distances au bord."""
    rnd = random.Random(seed)
    c, parts = side / 2, []
    for _k in range(strokes):
        a, r = rnd.random() * 2 * math.pi, size / 2 * rnd.random() ** 0.5
        x, y, t = c + r * math.cos(a), c + r * math.sin(a), rnd.random() * 2 * math.pi
        pts, bend = [(x, y)], rnd.uniform(-0.12, 0.12)
        for _i in range(rnd.randint(25, 60)):
            t += bend + rnd.uniform(-0.15, 0.15)
            x, y = x + 0.12 * math.cos(t), y + 0.12 * math.sin(t)
            pts.append((x, y))
        parts.append(shapely.LineString(pts).buffer(rnd.uniform(0.12, 0.35), quad_segs=6))
    g = shapely.box(0, 0, side, side).difference(shapely.union_all(parts))
    g = max(getattr(g, 'geoms', [g]), key=lambda p: p.area)

    def ring(q):
        return shapely.get_coordinates(shapely.segmentize(q, pitch))[:-1].tolist()
    return shapely.Polygon(ring(g.exterior), [ring(h) for h in g.interiors if shapely.Polygon(h).area > 0.05])


def plates(n, **kw):
    one = motif(**kw)
    return shapely.MultiPolygon([shapely.affinity.translate(one, 40 * k, 0) for k in range(n)])


def private_bytes() -> int:
    """Mémoire privée du processus (Windows) ; 0 ailleurs."""
    if os.name != 'nt':
        return 0

    class Counters(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_ulong), ('faults', ctypes.c_ulong)] + [(k, ctypes.c_size_t) for k in (
            'peak_ws', 'ws', 'qpp', 'qp', 'qnpp', 'qnp', 'page', 'peak_page', 'private')]
    c = Counters()
    c.cb = ctypes.sizeof(c)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(k32.GetCurrentProcess()), ctypes.byref(c), c.cb)
    return int(c.private)


def peak_of(fn):
    """(résultat, pointe de mémoire privée au-dessus du départ, en octets) de fn()."""
    base = private_bytes()
    top = [base]
    live = [True]

    def watch():
        while live[0]:
            top[0] = max(top[0], private_bytes())
            time.sleep(0.003)
    th = threading.Thread(target=watch, daemon=True)
    th.start()
    try:
        out = fn()
    finally:
        live[0] = False
        th.join()
    return out, top[0] - base


class TestRoom(unittest.TestCase):
    """Calculs simultanés : bornés par la mémoire disponible, relue au départ de chacun, et par leur pointe estimée."""

    def tearDown(self):
        workers.set_count(0)

    def busy(self, n, cost, free, drop=None, hold=0.1, task=None):
        """(calculs menés à la fois au plus, au plus après la baisse) de `pmap_room` sur n éléments de pointe `cost`,
        mémoire disponible simulée `free` ; drop = (élément qui la fait tomber à 256 Mo, premier élément observé)."""
        lock, now, top, after, memory = threading.Lock(), [0], [0], [0], [free]
        meet, fell = threading.Barrier(8), threading.Event()       # (baisse) les 8 premiers ensemble, puis après elle

        def fn(x):
            with lock:
                now[0] += 1
                top[0] = max(top[0], now[0])
                if drop and x >= drop[1]:
                    after[0] = max(after[0], now[0])
            if task is not None:
                task.cancel()
            if drop and x < 8:
                meet.wait(20)
            time.sleep(hold)
            if drop and x == drop[0]:
                memory[0] = GB // 4
                fell.set()
            elif drop and x < 8:
                fell.wait(20)
            with lock:
                now[0] -= 1
            return 2 * x
        with mock.patch.object(workers, 'available_memory', side_effect=lambda: memory[0]):
            self.assertEqual(workers.pmap_room(fn, range(n), lambda x: cost), [2 * x for x in range(n)])
        return top[0], after[0]

    def test_room_follows_available_memory(self):
        cost = 300 * 2 ** 20
        for free, threads, want in ((2, 4, 3), (2, 16, 3), (2, 32, 3), (8, 4, 4), (8, 16, 10), (8, 32, 10),
                                    (64, 4, 4), (64, 16, 10), (64, 32, 10)):
            workers.set_count(threads)
            self.assertEqual(self.busy(24, cost, free * GB)[0], want, (free, threads))
        workers.set_count(16)
        self.assertEqual(self.busy(4, cost, GB // 4)[0], 1)                       # jamais moins d'un
        self.assertEqual(self.busy(20, cost, None)[0], 10)                        # inconnue : le plafond
        workers.set_count(8)                                                      # relue à chaque départ
        self.assertEqual(self.busy(24, cost, 64 * GB, drop=(2, 16)), (8, 1))
        with mock.patch.object(workers, 'available_memory', side_effect=AssertionError('lue')) as read:
            self.assertEqual(workers.pmap_room(lambda x: x, range(30), lambda x: 1e5), list(range(30)))
        read.assert_not_called()                                                  # petit calcul : rien à lire
        workers.set_count(1)
        self.assertEqual(self.busy(3, 100 * GB, 64 * GB, hold=0)[0], 1)
        free = workers.available_memory()
        self.assertTrue(free is None or free > 0)

    def test_start_in_order_and_error_at_once(self):
        """Départs dans l'ordre de la liste : un plus petit ne passe pas devant un gros qui attend de la mémoire ; une
        erreur remonte sans attendre les calculs qui suivent."""
        workers.set_count(8)
        lock, order = threading.Lock(), []

        def fn(x):
            with lock:
                order.append(x)
            time.sleep(0.03)
            return x
        costs = [900 * 2 ** 20 if x % 3 == 0 else 100 * 2 ** 20 for x in range(30)]      # budget : 3 Go
        with mock.patch.object(workers, 'available_memory', return_value=64 * GB):
            self.assertEqual(workers.pmap_room(fn, range(30), lambda x: costs[x]), list(range(30)))
        # (deux départs presque ensemble peuvent s'inscrire l'un après l'autre : à 3 rangs près)
        self.assertLessEqual(max(abs(rank - x) for rank, x in enumerate(order)), 3, order)
        started = []

        def bad(x):
            started.append(x)
            if x == 0:
                raise ValueError('essai')
            time.sleep(0.4)
            return x
        t = time.perf_counter()
        with mock.patch.object(workers, 'available_memory', return_value=2 * GB):
            with self.assertRaises(ValueError):
                workers.pmap_room(bad, range(40), lambda x: 300 * 2 ** 20)
        self.assertLess(time.perf_counter() - t, 1.0)
        self.assertLess(len(started), 40)

    def test_cancel_before_each_start(self):
        """Annuler : plus aucun départ, y compris des calculs qui attendaient de la mémoire."""
        workers.set_count(4)
        for free in (64 * GB, GB // 4):
            task = P.Task('essai')
            token = P.attach(task)
            try:
                t = time.perf_counter()
                with self.assertRaises(P.Cancelled):
                    self.busy(20, 300 * 2 ** 20, free, hold=0.3, task=task)
                self.assertLess(time.perf_counter() - t, 1.0)
            finally:
                P.detach(token)


class TestOffsets(unittest.TestCase):
    def tearDown(self):
        workers.set_count(0)

    def test_erode_each_same_regions_and_bounded_peak(self):
        """Les retraits des liaisons : la même région que `erode` à chaque distance ; forme par forme, autant à la fois
        que la mémoire disponible en permet (ici deux des plus gros), au lieu de toutes les formes à chaque fil."""
        reg = plates(4)
        qs = S._quad_segs(0.2, 0.01)
        dists = [0.3 + 0.5 * k for k in range(9)]
        workers.set_count(8)
        biggest = S.offset_peak(int(shapely.get_num_coordinates(reg.geoms[0])), max(dists))
        with mock.patch.object(workers, 'available_memory', return_value=4 * biggest):
            got, new = peak_of(lambda: S.erode_each(reg, dists, qs))
        old_way, old = peak_of(lambda: workers.pmap(lambda d: S.erode(reg, d, qs), dists))
        self.assertEqual(len(got), len(dists))
        for a, b in zip(got, old_way):
            self.assertLess(a.symmetric_difference(b).area, 1e-9)
            self.assertEqual(len(shapely.get_parts(a)), len(shapely.get_parts(b)))
        if os.name == 'nt':
            self.assertLess(new, old / 2, (new / 2 ** 20, old / 2 ** 20))

    def together(self, fn, n=8):
        """fn(), ses n premiers retraits menés ensemble, un par fil : chacun attend les autres avant son calcul. Bridés
        (pointe surestimée : 2 ou 3 à la fois), ils ne se retrouvent jamais (BrokenBarrierError)."""
        meet, rank, real = threading.Barrier(n), itertools.count(), shapely.buffer

        def buffer(*a, **k):
            if next(rank) < n:
                meet.wait(20)
            return real(*a, **k)
        with mock.patch.object(shapely, 'buffer', buffer):
            fn()
        self.assertGreaterEqual(next(rank), n)

    def test_single_big_form_not_slower(self):
        """Une grande forme seule à bord dense, mémoire disponible faible : retraits aussi vite qu'avant (une distance
        par fil : autant à la fois, sans plus de calcul) — l'estimation de la pointe ne la bride plus."""
        reg = motif(seed=5, strokes=70, side=90.0, size=72.0)
        qs = S._quad_segs(0.3, 0.01)
        dists = [0.5 + 0.8 * k for k in range(8)]
        workers.set_count(8)
        timings: dict = {}
        with mock.patch.object(workers, 'available_memory', return_value=2 * GB):
            for name, fn in 2 * (('avant', lambda: workers.pmap(lambda d: S.erode(reg, d, qs), dists)),
                                 ('chaque', lambda: S.erode_each(reg, dists, qs)),
                                 ('retraits', lambda: S.erosions(reg, dists, qs))):
                t = time.process_time()                                          # le calcul de tous les fils
                fn()
                timings[name] = min(timings.get(name, 1e9), time.process_time() - t)
            self.together(lambda: S.erode_each(reg, dists, qs))
            self.together(lambda: S.erosions(reg, dists, qs))
        self.assertGreater(timings['avant'], 0.2)                                # (un vrai calcul)
        for name in ('chaque', 'retraits'):
            self.assertLess(timings[name], 1.5 * timings['avant'], timings)
        # la même avec trois petits carrés à côté : une région de plusieurs formes, dont la pointe est comptée ; un
        # poste qui a 8 Go de libre ne doit pas la ralentir (17/12 : estimée 4 Ko par point et par mm, 2 fois plus lent)
        reg = shapely.MultiPolygon([reg] + [shapely.box(100 + 8 * k, 0, 105 + 8 * k, 5) for k in range(3)])
        timings = {}
        with mock.patch.object(workers, 'available_memory', return_value=8 * GB):
            for name, fn in 2 * (('avant', lambda: workers.pmap(lambda d: S.erode(reg, d, qs), dists)),
                                 ('chaque', lambda: S.erode_each(reg, dists, qs))):
                t = time.process_time()
                fn()
                timings[name] = min(timings.get(name, 1e9), time.process_time() - t)
            self.together(lambda: S.erode_each(reg, dists, qs))
        self.assertLess(timings['chaque'], 1.5 * timings['avant'], timings)

    def test_erode_each_cancel_between_forms(self):
        """Annuler arrête un gros retrait forme par forme : rendu en moins d'une seconde."""
        reg = plates(12, pitch=0.2)
        task = P.Task('essai')
        workers.set_count(1)
        out = {}

        def work():
            token = P.attach(task)
            try:
                S.erode_each(reg, [5.0, 5.5, 6.0], 5)
                out['fini'] = True
            except P.Cancelled:
                out['annulé'] = time.perf_counter()
            finally:
                P.detach(token)
        th = threading.Thread(target=work)
        th.start()
        time.sleep(0.3)
        t = time.perf_counter()
        task.cancel()
        th.join(10)
        self.assertIn('annulé', out)
        self.assertLess(out['annulé'] - t, 1.0)

    def test_erosions_then_same_as_before(self):
        """Les retraits concentriques rendus déjà simplifiés : les mêmes qu'avant (simplifiés après coup)."""
        reg = plates(3, strokes=20)
        workers.set_count(4)
        tol = 0.01
        got = S.concentric(reg, 0.3, tol)
        dists, qs = [k * 0.3 for k in range(10000)], S._quad_segs(max(0.3, tol), tol)
        want = [S.simplify_parts(g, tol / 2) for g in S.erosions(reg, dists, qs)]
        self.assertEqual([g.wkb for g in got], [g.wkb for g in want])
        then = S.erosions(reg, dists, qs, lambda g: S.simplify_parts(g, tol / 2))   # chaque retrait brut tout de suite
        self.assertEqual([g.wkb for g in then], [g.wkb for g in want])


def doc_of(n, **kw):
    d = Document()
    for poly in getattr(plates(n, **kw), 'geoms', []):
        cs = [geom.polyline([tuple(p) for p in list(r.coords)[:-1]], True) for r in [poly.exterior, *poly.interiors]]
        d.layers[0].items.append(Shape(path=geom.Path(cs), tool=2, filled=True))
    return d


def iso(tps, digits):
    """Un post ISO de l'essai, à `digits` décimales."""
    out = []
    for tp in tps:
        out.append(f'(T{tp.tool_id[:4]})')
        for m in tp.moves:
            g = {'rapid': 'G0', 'feed': 'G1', 'plunge': 'G1'}.get(m.kind, 'G2' if m.kind == 'cw' else 'G3')
            words = [g] + [f'{k}{v:.{digits}f}' for k, v in (('X', m.x), ('Y', m.y), ('Z', m.z))]
            if m.cx is not None:
                words += [f'I{m.cx:.{digits}f}', f'J{m.cy:.{digits}f}']
            out.append(' '.join(words))
    return '\n'.join(out).encode('ascii')


def fingerprint(tps) -> str:
    h = hashlib.sha256()
    for tp in tps:
        for m in tp.moves:
            h.update(f'{m.kind} {m.x!r} {m.y!r} {m.z!r} {m.cx!r} {m.cy!r} {m.fin}\n'.encode())
        h.update('\n'.join(tp.warnings).encode())
    return h.hexdigest()


class TestSamePaths(unittest.TestCase):
    """Les parcours d'une gravure 2,5D à paliers (liaisons contrôlées à chaque distance), d'une poche et d'une gravure
    liée : identiques au mouvement près, quels que soient les fils, la mémoire et l'ancienne façon de faire."""

    def tearDown(self):
        workers.set_count(0)

    def setup_of(self):
        pocket = model.CamTool(name='Fr2', diameter=2.0, step_down=0.3, id='fr2')       # ids fixes : mêmes en-têtes
        cone = model.CamTool(name='Fr30 0,2', kind='conique', diameter=3.0, angle=30.0, tip=0.2, step_down=0.5,
                             id='cone')
        s = model.CamSetup(tools=[pocket, cone])
        s.operations = [
            model.Operation(kind='poche', name='P', tool_id=pocket.id, sources=[2], depth=0.3, stock=0.15),
            model.Operation(kind='vcarve', name='V', tool_id=cone.id, sources=[2], depth=0.4, resolution=0.05,
                            vcarve_step=0.2, link_previous=True)]
        return s

    def run_all(self, d, threads, free, old=False):
        workers.set_count(threads)
        S._TP_CACHE.clear()
        S.faced_clear()
        patches = [mock.patch.object(workers, 'available_memory', return_value=free)]
        if old:                                          # comme avant : toute la région, une distance par fil
            patches.append(mock.patch.object(S, 'erode_each', lambda reg, dists, qs: workers.pmap(
                lambda x: S.erode(reg, x, qs), dists)))
        for p in patches:
            p.start()
        try:
            return S.compute_all(d, self.setup_of())
        finally:
            for p in patches:
                p.stop()

    def test_identical_paths_and_programs(self):
        d = doc_of(2, strokes=20)
        ref = self.run_all(d, 15, 64 * GB, old=True)
        self.assertTrue(all(tp.moves for tp in ref))
        for threads, free in ((15, 64 * GB), (4, 2 * GB), (1, GB // 2)):
            got = self.run_all(d, threads, free)
            self.assertEqual(fingerprint(got), fingerprint(ref), (threads, free))
            for digits in (3, 4):
                self.assertEqual(iso(got, digits), iso(ref, digits))


if __name__ == '__main__':
    unittest.main()
