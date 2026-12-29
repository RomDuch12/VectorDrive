"""Round 1524 : volumes 3D avec Manifold 4.0 (d'autres noms, et une exception au lieu d'un volume vide) — règles de
remplissage, tolérance, erreurs dites en `SolidError`, corps mis bout à bout, et le lissage qui garde les arêtes vives."""
import os
import sys
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import tests  # noqa: F401,E402  (réglages et dossiers isolés)

import numpy as np  # noqa: E402

from vectordrive.core import edge_blend as EB  # noqa: E402
from vectordrive.core import solids as SO  # noqa: E402
from vectordrive.core import watertight as WT  # noqa: E402
from vectordrive.core.geom import Path, polyline  # noqa: E402


def square(x, y, side, turn=False):
    pts = [(x, y), (x + side, y), (x + side, y + side), (x, y + side)]
    return polyline(pts[::-1] if turn else pts, closed=True)


def corners(s):
    return np.asarray(s.verts)[np.asarray(s.tris)]


@unittest.skipUnless(SO.available(), 'manifold3d absent')
class Manifold4(unittest.TestCase):
    def test_even_odd_whatever_the_turn(self):
        """Pair-impair : un contour intérieur est un trou, qu'il tourne dans un sens ou dans l'autre."""
        for turn in (False, True):
            s = SO.extrude(Path([square(0, 0, 10), square(2, 2, 4, turn)]), 5.0)
            self.assertAlmostEqual(s.volume(), (100 - 16) * 5, places=3)

    def test_open_mesh_is_a_solid_error(self):
        s = SO.box(0, 0, 0, 10, 10, 10)
        with self.assertRaisesRegex(SO.SolidError, 'maillage non fermé'):
            SO.Solid(s.verts, s.tris[:-1]).manifold()

    def test_impossible_shapes_are_solid_errors(self):
        """Un calcul que Manifold refuse : `SolidError`, que les commandes affichent (jamais l'erreur brute)."""
        nan = float('nan')
        for fn in (lambda: SO.box(0, 0, 0, nan, 1, 1), lambda: SO.sphere(0, 0, 0, nan),
                   lambda: SO.cylinder(0, 0, 0, nan, 5)):
            with self.assertRaises(SO.SolidError):
                fn()
        crossed = [np.array([[0, 0, z], [5, 0, z], [5, 5, z]], float) for z in (0.0, nan)]
        with self.assertRaises(EB.EdgeBlendError):
            EB._sweep(crossed, False)

    def test_too_old_a_module_is_said(self):
        old = types.ModuleType('manifold3d')
        with mock.patch.dict(sys.modules, manifold3d=old):
            self.assertFalse(SO.available())
            with self.assertRaisesRegex(SO.SolidError, 'trop ancien'):
                SO.box(0, 0, 0, 1, 1, 1)

    def test_smoothing_keeps_sharp_edges(self):
        """Une plaque percée lissée : ses arêtes vives ne bougent pas (avant : 862 mm³ réduits à 610)."""
        plate = SO.boolean('subtract', [SO.box(0, 0, 0, 10, 20, 5), SO.cylinder(5, 8, -5, 3, 20, segments=16)])
        for steps in (2, 3):
            out = SO.smooth(plate, steps)
            self.assertAlmostEqual(out.volume() / plate.volume(), 1.0, delta=0.01)
            np.testing.assert_allclose(out.bounds(), plate.bounds(), atol=1e-4)
            self.assertGreater(len(out.tris), len(plate.tris))
            out.manifold()                                                     # toujours fermé
        same = SO.smooth(plate, 1)
        self.assertAlmostEqual(same.volume(), plate.volume(), places=3)

    def test_kept_bodies_end_to_end(self):
        """Débris sans volume ôtés : les corps restants gardés tels quels, dans un seul volume."""
        a, b = SO.box(0, 0, 0, 10, 10, 10), SO.box(30, 0, 0, 10, 10, 10)
        crumb = SO.box(60, 0, 0, 0.02, 0.02, 0.02)
        got = WT.to_solid(np.concatenate([corners(a), corners(b), corners(crumb)]), 'corps')
        self.assertAlmostEqual(got.volume(), 2000.0, places=3)
        self.assertLess(got.bounds()[3], 41.0)
        self.assertEqual(len(SO.components(got)), 2)
        self.assertEqual(got.name, 'corps')


if __name__ == '__main__':
    unittest.main()
