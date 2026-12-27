"""Round « vcontre » (27/12) : trouvé en éprouvant la version livrée. Un panneau sans largeur ou sans hauteur (une rangée
de trous, un trait droit) est tourné comme les autres ; les rapides d'une gamme en panneaux sont jugés dans le repère du
dessin."""
import math
import os
import unittest

import tests  # noqa: F401 — réglages, données et clés des essais, jamais ceux du poste

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import test_round1518 as r1518  # noqa: E402 (les places attendues, calculées à la main)
from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import panels as PN  # noqa: E402

app = QApplication.instance() or QApplication([])
POSE = r1518.POSE


def trou(x, y):
    return [M.Move('rapid', x, y, 5.0), M.Move('feed', x, y, -1.0), M.Move('rapid', x, y, 5.0)]


class PanneauSansLargeur(unittest.TestCase):

    def test_turned_like_the_others(self):
        """Chaque trou à sa place sur la pièce posée, depuis le zéro choisi ; le zéro est celui du rapport."""
        cases = {'rangée': [(10, 15), (50, 15), (130, 15)], 'colonne': [(20, 5), (20, 35), (20, 65)],
                 'un trou': [(20, 15)], 'deux rangées': [(10, 15), (50, 45)]}
        for nom, holes in cases.items():
            xs, ys = [p[0] for p in holes], [p[1] for p in holes]
            p = PN.Panel(1, 1, 1, min(xs), min(ys), max(xs), max(ys), 0.0, 0.0)
            W, H = p.width, p.height
            tp = M.Toolpath('o', 't', [m for h in holes for m in trou(*h)])
            for how, pose in POSE.items():
                for where, (u, v) in (('bottom_left', (0, 0)), ('top_left', (0, 1)), ('center', (.5, .5))):
                    with self.subTest(nom=nom, how=how, where=where):
                        (got,), zero, _box = PN.turned(p, [tp], how, where)
                        a, b = pose(0, 0, W, H), pose(W, H, W, H)
                        size = max(a[0], b[0]), max(a[1], b[1])
                        there = [(m.x - zero[0], m.y - zero[1]) for m in got.moves if m.z < 0]
                        for (x, y), q in zip(holes, there):
                            k = pose(x - p.x1, y - p.y1, W, H)
                            self.assertLess(math.dist((k[0] - u * size[0], k[1] - v * size[1]), q), 1e-9)
                        z = PN.zero_of(p, where, how)            # le point du dessin que le rapport pose au zéro
                        k = pose(z[0] - p.x1, z[1] - p.y1, W, H)
                        self.assertLess(math.dist(k, (u * size[0], v * size[1])), 1e-9)

    def test_a_plate_without_size_is_left_alone(self):
        from vectordrive.cam import post
        tp = M.Toolpath('o', 't', trou(3, 4))
        got, origin, box = post.oriented([tp], 'r90a', (0, 0, 10, 0), (0, 0), None)
        self.assertEqual(([tp], (0, 0), None), (got, origin, box))


class RapidesEnPanneaux(unittest.TestCase):
    setUp, close = r1518.Panneaux.setUp, r1518.Panneaux.close
    KEY = 'essai_vcontre'

    def test_seen_in_every_orientation(self):
        """Un Z de départ sous la surface, à droite d'une plaque longue : signalé dans les huit orientations, autant de
        fois que sans orientation, et la fenêtre d'écriture le dit."""
        from unittest import mock
        from vectordrive.ui import write_window as WW
        s = self.p.setup()
        s.operations[0].z_start, s.operations[0].items = -3.0, [self.shapes[1].id]       # le trait à X 52-75
        found, said = {}, {}
        for how in POSE:
            s.output_orient = how
            self.p.save(s)
            self.p.compute()
            tps = self.p.current_paths()
            found[how] = [i.kind for i in self.p.rapid_issues(tps, drawn=True)]
            win = mock.MagicMock()
            win.work.side_effect = lambda _t, fn: fn()
            values = {'overlap': 0.0, 'origin': 'bottom_left'}
            job = WW.Panels(self.p, s.post, tps, PN.plan((0, 0, 80, 30), 40, 30), values, (0, 0, 80, 30),
                            'essai').prepare(win)
            said[how] = sum('apide dans la mati' in str(n) for n in job.data.report.notes)
        self.assertTrue(found['normal'])
        self.assertTrue(said['normal'])
        self.assertEqual({how: found['normal'] for how in POSE}, found)
        self.assertEqual({how: said['normal'] for how in POSE}, said)


if __name__ == '__main__':
    unittest.main()
