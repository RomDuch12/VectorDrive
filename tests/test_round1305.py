"""Round rfixfc (contrôle final de la chaîne 1296-1302) : le calcul d'une opération sur le panneau FAO réduit des
essais de l'assistant (sans `u01_later`, round 1301) ne lève plus ; un panneau qui sait poser le programme U01 le
demande toujours, une fois par calcul."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfixfc.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from tests.test_round1227 import RUN, Cam, direct, scene  # noqa: E402  (panneau réduit, vrai compute_op)

BEFORE = 'avant (round 1301) : '


class Reduced(unittest.TestCase):

    def test_without_u01_later(self):
        """Le panneau réduit n'a pas `u01_later` : le calcul se fait, son parcours rendu."""
        self.assertFalse(hasattr(Cam, 'u01_later'))
        d, setup = scene()
        cam = Cam(d, setup)
        with mock.patch(RUN, direct):
            try:
                tp = cam.compute_op(setup.operations[0])
            except AttributeError as ex:                                   # noqa: PERF203
                self.fail(BEFORE + str(ex))
        self.assertIsNotNone(tp)

    def test_with_u01_later(self):
        """Un panneau qui sait poser le programme U01 : la pose demandée une fois par calcul, comme avant."""
        calls = []

        class Full(Cam):
            def u01_later(self):
                calls.append(1)
        d, setup = scene()
        cam = Full(d, setup)
        with mock.patch(RUN, direct):
            cam.compute_op(setup.operations[0])
        self.assertEqual(calls, [1])


if __name__ == '__main__':
    unittest.main()
