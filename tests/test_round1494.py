"""Round « rrust » (25/12) : les parcours à l'écran (tracés du dessin, tampon de la vue 3D) par le moteur natif. Chaque
résultat est comparé, au bit près, à celui du code Python resté en place. Et les reliefs à plusieurs solides, calculés
autour de chacun au lieu de toute la plaque."""
import dataclasses
import math
import os
import random
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
from PySide6.QtCore import QByteArray, QDataStream, QIODevice  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import travel  # noqa: E402
from vectordrive.cam.model import Move, Rate, Toolpath  # noqa: E402
from vectordrive.core import galbe as GB, primitives3d as P3, typeart as TA  # noqa: E402
from vectordrive.core import vif_native as VN  # noqa: E402
from vectordrive.core.document import Document, Layer  # noqa: E402
from vectordrive.ui import canvas as CV, view3d as V3  # noqa: E402

app = QApplication.instance() or QApplication([])
KINDS = ('rapid', 'feed', 'plunge', 'arc_cw', 'arc_ccw')


def flow(q) -> bytes:
    """Tout ce qu'un tracé retient : éléments, début du dernier contour, remplissage."""
    b = QByteArray()
    ds = QDataStream(b, QIODevice.OpenModeFlag.WriteOnly)
    ds << q
    return bytes(b)


def walk(r, n: int, odd: bool = False) -> list:
    """Un parcours au hasard ; `odd` : points confondus ou presque, cotes au ras du brut, arcs nuls ou énormes."""
    x, y, z = 0.0, 0.0, 5.0
    out = [Move(r.choice(KINDS[:3]), x, y, z)]
    for _ in range(n):
        k = r.choice(KINDS) if r.random() < .4 else out[-1].kind
        cx, cy = x + r.uniform(-4, 4), y + r.uniform(-4, 4)
        d = r.choice((0.0, 1e-13, 1e-12, 1e-9, 1e-7, 1e-6, 2e-6, 0.1, 5.0) if odd else (0.01, 0.3, 6.0))
        x, y = x + r.choice((-1, 0, 1)) * d, y + r.choice((-1, 0, 1)) * d
        if r.random() < .3:
            z = r.choice((5.0, 2.0, 1e-6, 5e-7, 0.0, -0.0, -5e-7, -1e-6, -1e-9, -0.0078125, -0.4, -1.0,
                          r.uniform(-3, 3)))
        if odd and r.random() < .05:
            cx, cy = r.choice(((x, y), (1e6, -1e6), (out[-1].x, out[-1].y)))
        out.append(Move(k, x, y, z, cx, cy, fin=r.choice((False, True, Rate(300.0)))))
    return out


def grounds(r):
    yield None
    yield 0.0
    yield travel.Top(0.0, 0.0)
    yield travel.Top(2.0, r.choice((0.0, 2.0, -0.5)), {2.0, -0.007812, -0.4, round(r.uniform(-3, 3), 6)})
    yield travel.Top(-10.0, 0.0)                         # rien ne descend sous lui


def python_only():
    return mock.patch.object(VN, 'NATIVE', None)


def bands(tp, tol, n, top) -> list:
    air, danger = QPainterPath(), QPainterPath()
    got, rapid = CV._bands_of(tp, tol, n, top, air, danger)
    return [flow(q) for q in (*got, rapid, air, danger)]


def batch(tps, **kw) -> tuple:
    meta, alerts = [], []
    arr, ranges = V3.path_batch(tps, meta=meta, alerts=alerts, **kw)
    return arr.shape, arr.dtype, arr.tobytes(), ranges, meta, alerts


class Native(unittest.TestCase):
    def test_present(self):
        self.assertIsNotNone(VN.NATIVE, 'moteur à reconstruire')
        self.assertTrue(VN._same_paths(), 'points confondus : pas comme ce Qt')


@unittest.skipIf(VN.NATIVE is None, 'moteur natif absent')
class Bands(unittest.TestCase):
    def same(self, tp, tol, n, top):
        self.assertIsNotNone(VN.bands(tp, tol, n, top), 'rendu au code Python')
        got = bands(tp, tol, n, top)
        with python_only():
            want = bands(tp, tol, n, top)
        self.assertEqual(got, want, (len(tp.moves), tol, n, top))

    def test_random_paths(self):
        r = random.Random(2512)
        for k in range(120):
            tp = Toolpath('o', 't', moves=walk(r, r.choice((70, 300, 900)), odd=k % 2 == 1))
            for top in grounds(r):
                self.same(tp, r.choice((0.005, 0.05, 2.0)), r.choice((1, 4, 7)), top)

    def test_all_rapid_all_feed_all_flat(self):
        for kind in KINDS[:3]:
            for z in (5.0, 0.0, -1.0):
                tp = Toolpath('o', 't', moves=[Move(kind, float(k % 9), float(k % 5), z) for k in range(100)])
                for top in grounds(random.Random(1)):
                    self.same(tp, 0.05, 4, top)

    def test_same_picture(self):
        tp = Toolpath('o', 't', moves=walk(random.Random(7), 800))

        def picture():
            air, danger = QPainterPath(), QPainterPath()
            got, rapid = CV._bands_of(tp, 0.05, 4, travel.Top(0.0), air, danger)
            im = QImage(300, 300, QImage.Format.Format_ARGB32)
            im.fill(0xffffffff)
            p = QPainter(im)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.translate(150, 150)
            for k, q in enumerate((*got, rapid, air, danger)):
                pen = QPen(QColor.fromHsv(40 * k, 255, 200), 1.2)
                pen.setCosmetic(True)
                p.setPen(pen)
                p.drawPath(q)
            p.end()
            return bytes(im.constBits())
        got = picture()
        with python_only():
            self.assertEqual(got, picture())
        self.assertGreater(len(set(got)), 3)

    def test_two_threads(self):
        tps = [Toolpath('o', 't', moves=walk(random.Random(k), 25_000)) for k in range(4)]
        with python_only():
            want = [bands(tp, 0.05, 4, travel.Top(0.0)) for tp in tps]
        got = [None] * 4

        def work(k):
            got[k] = bands(tps[k], 0.05, 4, travel.Top(0.0))
        fs = [threading.Thread(target=work, args=(k,)) for k in range(4)]
        [f.start() for f in fs]
        [f.join() for f in fs]
        self.assertEqual(got, want)


@unittest.skipIf(VN.NATIVE is None, 'moteur natif absent')
class Batch(unittest.TestCase):
    def test_random_paths(self):
        r = random.Random(25)
        for k in range(60):
            tps = [Toolpath('o', 't', moves=walk(r, r.choice((0, 1, 80, 500)), odd=k % 2 == 1))
                   for _ in range(r.randint(1, 10))]
            tps.append(Toolpath('vide', 't'))
            tops = {id(tp): r.choice(list(grounds(r))) for tp in tps if r.random() < .8}
            kw = dict(exag=r.choice((1.0, 3.7)), dz=r.choice((0.0, -1.25)), rapids=r.random() < .7,
                      colors=r.choice((True, False, 'parcours', 'unie', 'profondeur')), tops=tops)
            if sum(len(tp.moves) for tp in tps) < VN.MIN_MOVES:
                continue
            with mock.patch.object(VN, 'batch', wraps=VN.batch) as asked:
                got = batch(tps, **kw)
            self.assertEqual(asked.call_count, 1)
            with python_only():
                self.assertEqual(got, batch(tps, **kw), kw)

    def test_native_does_the_work(self):
        tp = Toolpath('o', 't', moves=walk(random.Random(3), 300))
        with mock.patch.object(travel, 'cut_runs', side_effect=AssertionError('code Python')):
            arr, ranges = V3.path_batch([tp], tops={id(tp): travel.Top(0.0)}, rapids=True)
        self.assertEqual(sum(n for _k, n in ranges), len(arr))
        arr[0, 0] = 1.0                                  # le tableau reste modifiable


class Fallback(unittest.TestCase):
    """Hors de l'ordinaire : le code Python, et le même résultat que lui."""

    def odd_paths(self):
        good = walk(random.Random(5), 200)

        class Other(Move):
            pass

        def swap(m):
            return good[:90] + [m] + good[91:]
        yield swap(Other('feed', 1.0, 2.0, -1.0))
        yield swap(Move('feed', np.float64(1.5), 2.0, -1.0))
        yield swap(Move('feed', 1e13, 2.0, -1.0))
        yield [m for m in good if not m.is_arc] + [Move('feed', math.nan, 2.0, -1.0), Move('feed', math.inf, 2.0, -1.0)]
        yield swap(Move('autre', 1.0, 2.0, -1.0))
        yield tuple(good)

    def test_odd_moves(self):
        for moves in self.odd_paths():
            tp = Toolpath('o', 't', moves=moves)
            self.assertIsNone(VN.bands(tp, 0.05, 4, travel.Top(0.0)))
            self.assertIsNone(VN.batch([tp], {}, [V3.PATH_COLORS[0]], None, 1.0, 0.0, True, V3.RAPID_COLOR,
                                       V3.ALERT_COLOR))
            got = bands(tp, 0.05, 4, travel.Top(0.0))
            with python_only():
                self.assertEqual(got, bands(tp, 0.05, 4, travel.Top(0.0)))

    def test_whole_numbers(self):
        """Des coordonnées entières : prises, comme des `float`."""
        tp = Toolpath('o', 't', moves=[Move('feed', k % 7, k % 4, -(k % 3)) for k in range(200)])
        got = bands(tp, 0.05, 4, travel.Top(0.0))
        with python_only():
            self.assertEqual(got, bands(tp, 0.05, 4, travel.Top(0.0)))

    def test_older_engine(self):
        tp = Toolpath('o', 't', moves=walk(random.Random(9), 200))
        with mock.patch.object(VN, 'NATIVE', object()), mock.patch.object(VN, '_SAME', True):
            self.assertIsNone(VN.bands(tp, 0.05, 4, None))
            self.assertEqual(len(bands(tp, 0.05, 4, None)), 7)

    def test_paths_already_begun(self):
        """Des tracés `air` et `danger` déjà entamés (jamais par l'application) : complétés, comme avant."""
        tp = Toolpath('o', 't', moves=walk(random.Random(9), 200))
        air = QPainterPath()
        air.moveTo(1, 1)
        air.lineTo(2, 2)
        CV._bands_of(tp, 0.05, 4, travel.Top(0.0), air, QPainterPath())
        self.assertEqual((air.elementAt(1).x, air.elementAt(1).y), (2.0, 2.0))

    def test_moves_changed_in_place(self):
        """Rien n'est gardé d'un appel à l'autre : un mouvement retouché se voit."""
        tp = Toolpath('o', 't', moves=walk(random.Random(9), 200))
        a = bands(tp, 0.05, 4, None)
        tp.moves[100] = dataclasses.replace(tp.moves[100], x=77.0)
        b = bands(tp, 0.05, 4, None)
        self.assertNotEqual(a, b)
        with python_only():
            self.assertEqual(b, bands(tp, 0.05, 4, None))


class Reliefs(unittest.TestCase):
    """Dômes et solides sur plusieurs marqueurs : la même carte que calculés sur toute la grille."""

    def pair(self, make, whole: tuple, solid: bool = True):
        with mock.patch.object(TA, 'window', lambda *_a: whole):          # tout : le calcul d'avant
            want = make()
        got = make()
        self.assertEqual(got.extra, want.extra)
        (h, *g), (h0, *g0) = GB.decode(got), GB.decode(want)
        self.assertEqual((h.tobytes(), h.shape, g), (h0.tobytes(), h0.shape, g0))
        if solid:
            self.assertGreater(float(h.max()), 0.0)

    def test_same_map(self):
        r = random.Random(31)
        full = (slice(None), slice(None))
        for k in range(12):
            cs = [(r.uniform(-9, 40), r.uniform(-9, 30)) for _ in range(r.randint(1, 9))]
            res, margin = r.choice((0.1, 0.37, 1.5)), r.choice((0.0, 1.0))
            onto = None
            if k % 3 == 0:                               # combiné avec un relief existant, plus petit ou plus grand
                onto = TA.dome([(r.uniform(0, 20), 5.0)], TA.DomeSpec(diameter=r.choice((4.0, 70.0)), resolution=.2))
            for shape, _t in TA.DOME_SHAPES:
                spec = TA.DomeSpec(shape=shape, diameter=r.uniform(0.5, 25), height=r.uniform(.2, 5), resolution=res,
                                   margin=margin)
                self.pair(lambda: TA.dome(cs, spec, 1, onto), full, spec.diameter > 4)
            for kind, _t in P3.KINDS:
                spec = P3.PrimitiveSpec(kind=kind, size_x=r.uniform(3, 25), size_y=r.uniform(3, 25), resolution=res,
                                        height=r.choice((0.0, 3.0)), radius2=r.choice((0.0, 1.0, 50.0)),
                                        axis=r.choice('xy'), margin=margin)
                self.pair(lambda: P3.primitive_relief(spec, cs, 1, onto), full, False)

    def test_small_windows(self):
        """Chaque solide n'est calculé que sur sa part de la carte."""
        seen, cs = [], [(10.0 * k, 0.0) for k in range(20)]
        real = P3.heights
        with mock.patch.object(P3, 'heights', lambda s, X, *a: (seen.append(X.size), real(s, X, *a))[1]):
            it = P3.primitive_relief(P3.PrimitiveSpec(size_x=6.0), cs)
        self.assertEqual(len(seen), 20)
        self.assertLess(sum(seen), GB.decode(it)[0].size)


class Memory(unittest.TestCase):
    """Un onglet fermé rend ses images décodées ; celles du dessin montré restent."""

    def doc(self, k):
        it = TA.dome([(5.0 + k, 5.0)], TA.DomeSpec(diameter=6.0 + k, resolution=0.5))
        return Document(layers=[Layer(name='a', items=[it])]), it

    def test_closed_drawings_give_back_their_images(self):
        c = CV.Canvas()
        self.addCleanup(c.deleteLater)
        c.resize(300, 200)
        kept, image = self.doc(0)
        for k in range(1, 6):
            doc, _it = self.doc(k)
            c.set_document(doc)
            before = c.grab().toImage()
            self.assertTrue(c._images and c._light_images)
            c.drop_paths(doc)                            # fermé pendant qu'il est montré
            self.assertEqual((len(c._images), len(c._light_images)), (0, 0))
            self.assertTrue(c.grab().toImage() == before)         # redécodées au besoin : la même
            c.set_document(kept)
            c.grab()
            c.drop_paths(doc)                            # fermé pendant qu'un autre est montré
            self.assertEqual((set(c._images), set(c._light_images)), ({id(image.data)}, {id(image.data)}))


if __name__ == '__main__':
    unittest.main()
