"""Round rpoches3 : `finish._Bare.prepare` juge l'anneau par paquets de points (un long contour les prenait tous d'un coup),
avec les mêmes morceaux ; la fiche `docs/petites_lettres.md` nomme les réglages comme l'interface ; une petite poche entre un
motif et le cadre ignoré est gravée ; une pointe de 0,1 ne descend droit que par paliers de 0,1 mm."""
import math
import os
import pathlib
import random
import tracemalloc
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.cam import finish as F, model as M, preflight, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]


def bare(covers):
    b = F._Bare.__new__(F._Bare)
    b.covers, b.length, b._memo = list(covers), 0.0, {}
    for c in b.covers:
        shapely.prepare(c)
    return b


class Paquets(unittest.TestCase):
    def test_les_memes_morceaux_quel_que_soit_le_paquet(self):
        R = random.Random(4)
        covers = [shapely.union_all([shapely.Point(R.uniform(0, 20), R.uniform(0, 20)).buffer(R.uniform(0.5, 4)) for _ in range(12)])
                  for _ in range(2)]
        paths = [[(R.uniform(0, 20), R.uniform(0, 20), -1.0) for _ in range(R.randint(1, 9))] for _ in range(40)]
        x, y = shapely.maximum_inscribed_circle(covers[0].intersection(covers[1])).coords[0]
        paths += [[(x, y, -1.0), (x + 0.1, y, -1.0), (x, y, -1.0)], [(x, y, -1.0), (x, y, -1.0)], [(0.0, 10.0, -1.0), (20.0, 10.0, -1.0), (0.0, 10.0, -1.0)]]

        def run(rows):
            b = bare(covers)
            with mock.patch.object(F, 'BARE_ROWS', rows):
                b.prepare(paths)
            kinds = {m[3] for m in b._memo.values()}
            return [b(p) for p in paths], b.length, kinds
        whole = run(10 ** 9)
        self.assertEqual(whole[2], {'fait', 'nu', ''})
        for rows in (1, 7, 500, 4096):
            with self.subTest(rows):
                self.assertEqual(run(rows), whole)

    def test_un_chemin_seul_ou_pas_prepare(self):
        half = shapely.box(-1, -1, 5, 1)
        path = [(0.0, 0.0, -1.0), (10.0, 0.0, -1.0)]
        for prepared in (True, False):
            b = bare([half])
            if prepared:
                b.prepare([path])
            ((a, c),) = b(path)
            self.assertAlmostEqual(a[0], 5.0, delta=0.011)
            self.assertEqual(c, path[1])
            self.assertAlmostEqual(b.length, 5.0, delta=0.011)

    def test_la_memoire_ne_suit_pas_la_longueur(self):
        # 60 m de contour, 3 millions de points : en paquets de 50 000
        covers = [shapely.box(0, -1, 1500, 100)]
        paths = [[(0.0, y, -1.0), (3000.0, y, -1.0)] for y in range(20)]
        b = bare(covers)
        with mock.patch.object(F, 'BARE_ROWS', 50_000):
            tracemalloc.start()
            try:
                b.prepare(paths)
                peak = tracemalloc.get_traced_memory()[1] / 1e6
            finally:
                tracemalloc.stop()
        self.assertLess(peak, 20.0)                      # (d'un coup : plus de 150 Mo)
        self.assertTrue(math.isclose(sum(math.dist(p[:2], q[:2]) for path in paths for p, q in b(path)), 30000.0, abs_tol=1.0))


def engrave(forms, tip, angle=30.0, **kw):
    doc = Document()
    doc.plate = Plate(width=20, height=20)
    doc.layers = [Layer(name='A', items=[Shape(path=geom.Path([geom.polyline(f, closed=True)])) for f in forms])]
    tool = M.CamTool(id='c', name='Cône', kind='conique', diameter=6.0, tip=tip, angle=angle)
    op = M.Operation(**{**dict(kind='vcarve', tool_id='c', name='Pointe', depth=1.0, ramp=True, ramp_angle=15.0, resolution=0.1,
                               vcarve_edges_only=True), **kw})
    setup = M.CamSetup(tools=[tool], operations=[op])
    return doc, setup, op, S.compute(doc, setup, op)


class ColleAuCadre(unittest.TestCase):
    def test_une_petite_poche_entre_un_motif_et_le_cadre(self):
        """Un triangle posé contre un côté du cadre ignoré et jusqu'à l'autre : l'angle qu'il ferme est une forme sans trou, bordée par
        les deux. Son tour allait au cadre, jamais gravé : la poche restait pleine."""
        frame = [(0, 0), (2, 0), (2, 2), (0, 2)]
        tp = engrave([frame, [(0, 1.0), (0.7, 1.0), (0.35, 2.0)]], 0.1, 60.0, finish_skip_frame=True, relief_band=True)[3]
        corner = shapely.Polygon([(0, 1.0), (0.35, 2.0), (0, 2.0)])
        cut = [m for m in tp.moves if m.kind != 'rapid' and m.z < -0.05 and corner.contains(shapely.Point(m.x, m.y))]
        self.assertTrue(cut)
        for m in cut:                                    # sans entamer le motif ni le cadre
            self.assertGreater(corner.exterior.distance(shapely.Point(m.x, m.y)) + 0.005, 0.05 - m.z * math.tan(math.radians(30)))

    def test_a_qui_va_un_tour(self):
        frame, motif = ([*r, r[0]] for r in ([(0, 0), (10, 0), (10, 10), (0, 10)], [(4, 0), (6, 0), (6, 3), (4, 3)]))
        corner = shapely.Polygon([(0, 0), (4, 0), (4, 3), (0, 3)])
        for stock in (0.0, 0.1):
            form = corner.buffer(-stock)
            with self.subTest(stock):
                never = F._Never({0}, [frame, motif], stock)
                far, near = [(0.5, 0.5, -1.0), (0.5, 2.0, -0.5)], [(0.5, 0.5, -1.0), (3.4, 1.5, -0.3)]
                self.assertEqual(never.owner(0, far, form), 0)        # rien que le cadre : toujours pas gravé
                self.assertEqual(never.owner(0, near, form), 1)       # il longe aussi le motif, loin de son point le plus bas
                self.assertEqual(never.owner(1, far, form), 1)
                self.assertEqual(F._Never({0}, [frame], stock).owner(0, near, form), 0)


class Paliers(unittest.TestCase):
    ROUND = [[(5 + 0.3 * math.cos(math.pi * k / 24), 5 + 0.3 * math.sin(math.pi * k / 24)) for k in range(48)]]

    def drops(self, tp, tip):
        """La matière prise par chaque descente droite (mm) : sous ce que les mouvements d'avant ont creusé là."""
        dug, out, a = [], [], None
        for m in tp.moves:
            b = (m.x, m.y, m.z)
            if a is not None and m.kind != 'rapid':
                if math.dist(a[:2], b[:2]) < 1e-9 and b[2] < a[2] - 1e-9:
                    q = np.array(dug or [(0.0, 0.0, 9.0)])
                    d = np.maximum(np.hypot(q[:, 0] - b[0], q[:, 1] - b[1]) - tip / 2, 0.0)
                    here = max(0.0, float((-q[:, 2] - d / math.tan(math.radians(15))).max()))
                    out.append(max(0.0, -b[2] - max(here, -a[2])))
                n = max(1, math.ceil(math.dist(a, b) / 0.01))
                dug += [tuple(u + (v - u) * k / n for u, v in zip(a, b)) for k in range(n + 1)]
            a = b
        return out

    def test_pointe_de_un_dixieme(self):
        for tip, step, most in ((0.1, 0.0, 0.1), (0.1, 0.25, 0.1), (0.05, 0.5, 0.1), (0.1, 0.06, 0.06), (0.2, 0.0, 0.25)):
            with self.subTest(tip=tip, step=step):
                got = max(self.drops(engrave(self.ROUND, tip, vcarve_step=step)[3], tip))
                self.assertLessEqual(got, most + 1e-6)
                self.assertGreater(got, most * 0.7)

    def test_la_rampe_reste_preferee(self):
        """Un canal assez long pour la pente en huit allers-retours : pas un palier."""
        slot = [[(2, 2), (8, 2), (8, 2.5), (2, 2.5)]]
        tp = engrave(slot, 0.1)[3]
        self.assertFalse([h for h in self.drops(tp, 0.1) if h > 1e-6])
        self.assertLess(min(m.z for m in tp.moves), -0.7)


class TexteMachine(unittest.TestCase):
    def test_pas_de_contours_a_rechoisir(self):
        """Un texte machine ne lit aucun contour du dessin : ceux qu'il a gardés d'un autre parcours ne manquent pas."""
        doc, setup, op, tp = engrave(Paliers.ROUND, 0.2)
        op.items = ['disparu']
        self.assertEqual(preflight.lost_ops(doc, setup), [op])
        self.assertEqual(len(preflight.to_pick_again(doc, setup, [tp])), 1)
        op.kind = 'texte_machine'
        self.assertEqual(preflight.lost_ops(doc, setup), [])
        self.assertEqual(preflight.to_pick_again(doc, setup, [tp]), [])


class Fiche(unittest.TestCase):
    def test_les_noms_de_l_interface(self):
        from vectordrive.ui import cam_panel
        text = (ROOT / 'docs' / 'petites_lettres.md').read_text(encoding='utf-8').replace('’', "'")
        plain = ' '.join(text.split())
        for field, said in (('vcarve_step', 'Passe en Z de la gravure'), ('link_previous', 'Lier au parcours précédent'),
                            ('vcarve_edges_only', "Finition : bords et tirés d'angle seulement"), ('finish', 'Passe de finition'),
                            ('stock', 'Surépaisseur'), ('depth', 'Profondeur'),
                            ('relief_band', "Relief : pas d'usinage entre le passage de la dernière fraise et le cadre extérieur")):
            with self.subTest(field):
                self.assertIn(said, cam_panel.LABELS[field].replace('’', "'"))
                self.assertIn(said, plain)
        self.assertEqual([name for _k, name, _f in cam_panel.FEED_FRAMES], ['Ébauche', 'Finition'])


if __name__ == '__main__':
    unittest.main()
