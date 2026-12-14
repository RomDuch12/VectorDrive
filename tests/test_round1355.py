"""Round « rrust4 » : effet de convoi du verrou de Python dans le moteur natif (`vdpathops`). Un appel court ne rend
plus le verrou (un autre fil Python occupé le prendrait, et l'appelant attendrait ensuite la bascule de Python, ≈ 15 ms
sous Windows, à chaque appel) ; un gros calcul le rend toujours (l'interface et les autres fils avancent pendant ce
temps). Fonctions touchées : `arcfit_points`, `arcfit_arc`, `segdist_samples`, `segdist_deviation`, `ray_tris`,
`dist_point_tris`, `dist_segs_segs`, `dist_segs_tris`, `dist_tris_tris`, `stamp_segment`, `stamp_many`,
`TileMap.stamp`. Résultats inchangés (même calcul) : l'échantillonnage du contrôle, découpé en plan + remplissage,
reste identique au code Python au bit près."""
import math
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrust4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.pop('VECTORDRIVE_CONTROLE_PYTHON', None)

import numpy as np  # noqa: E402

try:
    from vectordrive import vdpathops as V  # noqa: E402
except ImportError:                              # plate-forme sans moteur natif : rien à essayer ici
    V = None
from vectordrive.cam import postcheck as PC  # noqa: E402
from vectordrive.cam import segdist_native as SN  # noqa: E402

needs_engine = unittest.skipIf(V is None, 'moteur natif absent')


def released(call, n=40) -> bool:
    """Le verrou de Python a-t-il été rendu pendant (au plus) `n` appels de `call` ? Un fil voisin, réveillé avant
    les appels, attend le verrou : il ne peut écrire sa marque que si un appel le rend. L'intervalle de bascule est
    porté à 10 s pendant les appels, pour qu'aucune bascule forcée ne lui donne le verrou (indépendant de la charge
    du poste ; aucune durée mesurée)."""
    gate = threading.Lock()
    gate.acquire()
    hits: list = []

    def other():
        gate.acquire()                           # attend l'ouverture sans le verrou de Python
        hits.append(1)                           # … puis le verrou de Python pour écrire sa marque
        gate.release()

    th = threading.Thread(target=other, daemon=True, name='essai-convoi')
    th.start()
    time.sleep(0.05)                             # le voisin est bloqué sur `gate`
    old = sys.getswitchinterval()
    sys.setswitchinterval(10.0)
    try:
        gate.release()
        for _ in range(n):
            call()
            if hits:
                break
        got = bool(hits)
    finally:
        sys.setswitchinterval(old)
    th.join(10)
    return got


rng = np.random.default_rng(14)


def arc_pts(n):
    t = np.linspace(0, 1, n)
    r = 20 + 0.0005 * np.sin(t * 900)
    a = 6 * math.pi * t
    return np.ascontiguousarray(np.column_stack([r * np.cos(a) + 3 * t, r * np.sin(a)]))


def tris(m, dz=0.0):
    T = rng.uniform(-50, 50, (m, 1, 3)) + rng.uniform(-1, 1, (m, 3, 3))
    T[..., 2] += dz
    return np.ascontiguousarray(T)


def segs3(m, dz=0.0):
    S = rng.uniform(-50, 50, (m, 1, 3)) + rng.uniform(-1, 1, (m, 2, 3))
    S[..., 2] += dz
    return np.ascontiguousarray(S)


def stamp_segs(k, lo=5.0, hi=95.0):
    S = np.empty((k, 7))
    S[:, 0:2] = rng.uniform(lo, hi, (k, 2))
    S[:, 3:5] = S[:, 0:2] + rng.uniform(-0.3, 0.3, (k, 2))
    S[:, 2] = S[:, 5] = -1.0
    S[:, 6] = 1.0
    return S


@needs_engine
class ConvoyTest(unittest.TestCase):
    """Petit calcul : le verrou est gardé ; gros calcul : il est rendu."""

    def test_engine_has_the_rule(self):
        self.assertGreaterEqual(getattr(V, 'CONVOY_API', 0), 1)

    def test_watch_sees_a_released_lock(self):
        # l'essai lui-même : un appel qui rend le verrou est vu (time.sleep le rend), un appel Python pur non
        self.assertTrue(released(lambda: time.sleep(0.001)))
        self.assertFalse(released(lambda: sum(range(100))))

    def test_arcfit(self):
        P = arc_pts(3000)
        self.assertFalse(released(lambda: V.arcfit_points(P, 0.002)))
        self.assertFalse(released(lambda: V.arcfit_arc(P, 0.01)))
        big = arc_pts(40000)
        self.assertTrue(released(lambda: V.arcfit_points(big, 0.002), n=3))

    def test_segdist(self):
        A = np.ascontiguousarray(rng.uniform(0, 100, (1000, 3)))
        B = np.ascontiguousarray(A + rng.uniform(-1, 1, (1000, 3)))
        P = np.ascontiguousarray(A[:500] + 0.01)
        self.assertFalse(released(lambda: V.segdist_samples(A, B, 0.2, 5_000_000)))
        self.assertFalse(released(lambda: V.segdist_deviation(P, A, B, 1.0)))
        A2 = np.ascontiguousarray(rng.uniform(0, 100, (60000, 3)))
        B2 = np.ascontiguousarray(A2 + rng.uniform(-1, 1, (60000, 3)))
        self.assertTrue(released(lambda: V.segdist_samples(A2, B2, 0.2, 5_000_000), n=3))
        self.assertTrue(released(lambda: V.segdist_deviation(np.ascontiguousarray(A2 + 0.01), A2, B2, 1.0), n=3))

    def test_mesh3d(self):
        o, d = np.array([0.0, 0.0, 100.0]), np.array([0.01, 0.02, -1.0])
        T = tris(1000)
        self.assertFalse(released(lambda: V.ray_tris(T, o, d)))
        self.assertFalse(released(lambda: V.dist_point_tris(o, T)))
        A, B, S, S2 = tris(200), tris(200, 200.0), segs3(200), segs3(200, 200.0)
        self.assertFalse(released(lambda: V.dist_tris_tris(A, B)))
        self.assertFalse(released(lambda: V.dist_segs_segs(S, S2)))
        self.assertFalse(released(lambda: V.dist_segs_tris(S, B)))
        big = tris(100000)
        self.assertTrue(released(lambda: V.ray_tris(big, o, d), n=3))
        self.assertTrue(released(lambda: V.dist_point_tris(o, big), n=3))
        self.assertTrue(released(lambda: V.dist_tris_tris(tris(10000), tris(10000, 200.0)), n=3))

    def test_stamp(self):
        H = np.zeros((2000, 2000))
        flat = V.StampTool(0, 1.0)
        S = stamp_segs(100)                               # ≈ 220 000 cellules
        self.assertFalse(released(lambda: V.stamp_many(H, S, flat, 0.0, 0.0, 0.05, None, 1)))
        wide = V.StampTool(0, 8.0)                        # ≈ 100 000 cellules : au-delà de l'ancien seuil
        self.assertFalse(released(lambda: V.stamp_segment(H, 50.0, 50.0, -2.0, 50.1, 50.0, -2.0, 8.0, wide, 0.0, 0.0,
                                                          0.05, None, 0)))
        block = np.zeros((16, 256, 256), dtype=np.float32)
        tm = V.TileMap(block, [(i, j) for i in range(4) for j in range(4)], 0.0, 0.0, 0.05, 256 * 0.05)
        T = stamp_segs(10, 2.0, 49.0)
        self.assertFalse(released(lambda: tm.stamp(T, flat)))
        big = stamp_segs(3000)
        self.assertTrue(released(lambda: V.stamp_many(H, big, flat, 0.0, 0.0, 0.05, None, 1), n=3))
        self.assertTrue(released(lambda: tm.stamp(stamp_segs(3000, 2.0, 49.0), flat), n=3))


@needs_engine
class SamplesTest(unittest.TestCase):
    """`segdist_samples` (plan puis remplissage) : les mêmes points que le code Python, au bit près."""

    def test_same_points_as_python(self):
        for m, step, cap in ((7, 0.3, 300_000), (1000, 0.2, 300_000), (40000, 0.05, 300_000), (500, 0.01, 1000)):
            A = np.ascontiguousarray(rng.uniform(0, 100, (m, 3)))
            B = np.ascontiguousarray(A + rng.uniform(-2, 2, (m, 3)))
            got = SN.samples(A, B, step, cap)
            self.assertIsNotNone(got)
            with mock.patch.object(SN, 'NATIVE', None), mock.patch.object(PC, 'MAX_POINTS', cap):
                want = PC.samples(A, B, step)
            self.assertEqual(got.shape, want.shape)
            self.assertEqual(got.tobytes(), want.tobytes())


if __name__ == '__main__':
    unittest.main()
