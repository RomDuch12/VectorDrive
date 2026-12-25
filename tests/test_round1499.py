"""Round « rposts » (25/12) : ce que les programmes des machines ont montré des parcours — une rampe le long d'un
chemin de quelques centièmes : des milliers de mouvements sur place ; un trait qui se recoupe arrêtait le calcul de
tous les parcours ; l'avis « sous la profondeur prévue » à tort sur les chanfreins et les profondeurs automatiques."""
import math
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import tests  # noqa: F401,E402

import shapely  # noqa: E402

from vectordrive.cam import linkprev, model as M, post, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

#: un trait en étoile (mm) dont l'empreinte de rayon 0,1 rendue par GEOS se croise elle-même
STAR = [(24.600350021530826, 15.617401864012406), (22.74651217880781, 14.27050983124842),
        (25.74608481796443, 12.091192743059853), (24.705496243954652, 15.941008661762384),
        (22.40625185546699, 14.27050983124842), (27.267775244036677, 9.996765552059934),
        (25.231227356073784, 17.55904265051228), (20.704950238762912, 14.270509831248422),
        (28.028620457072797, 8.949551956559977), (25.231227356073784, 17.55904265051228)]


def entry(length, drop=0.5, angle=5.0):
    """Les mouvements d'une entrée de balayage le long d'une rangée de `length` mm."""
    em = S.Emitter(M.Operation(kind='poche'), M.CamTool(id='t'))
    S._sweep_entry(em, [(0.0, 0.0), (length, 0.0)], 0.0, -drop, angle)
    return em.moves


def open_ramp(length, drop=0.5, angle=5.0):
    """Les mouvements d'un trait ouvert de `length` mm gravé en rampe."""
    em = S.Emitter(M.Operation(kind='gravure'), M.CamTool(id='t'))
    S.cut_chain(em, [(0.0, 0.0), (length, 0.0)], False, [-drop], ramp=True, ramp_angle=angle)
    return em.moves


def paths(path, tool, **op):
    doc, setup = Document(), M.CamSetup()
    setup.tools = [M.CamTool(id='c', name='c', kind='conique', diameter=6.0, tip=0.2, angle=90.0, cut_length=20),
                   M.CamTool(id='f', name='f', kind='fraise', diameter=2.0, cut_length=20, step_down=0.5)]
    shape = Shape(path=geom.Path([path]))
    doc.add(shape)
    setup.operations = [M.Operation(tool_id=tool, items=[shape.id], **op)]
    return S.compute_all(doc, setup), setup


def deep(tps, setup):
    return [w for w in post.check(tps, setup) if 'sous la profondeur prévue' in w]


class TestRampeSurPlace(unittest.TestCase):
    def test_trou_au_diametre_de_l_outil(self):
        for kind, mode in (('contour', 'concentrique'), ('poche', 'concentrique'), ('poche', 'balayage')):
            tps, _setup = paths(geom.circle((5, 5), 1.005), 'f', kind=kind, pocket_mode=mode, side='interieur',
                                depth=1.0, ramp=True)
            moves = tps[0].moves
            self.assertLess(len(moves), 1500, (kind, mode))
            self.assertAlmostEqual(min(m.z for m in moves), -1.0)
            flat, _setup = paths(geom.circle((5, 5), 1.005), 'f', kind=kind, pocket_mode=mode, side='interieur',
                                 depth=1.0)
            self.assertEqual(*({(round(m.x, 6), round(m.y, 6)) for m in ms if abs(m.z + 1.0) < 1e-9}
                               for ms in (moves, flat[0].moves)))       # le fond : fait comme sans rampe

    def test_trou_un_peu_plus_grand_toujours_en_rampe(self):
        tps, _setup = paths(geom.circle((5, 5), 1.05), 'f', kind='contour', side='interieur', depth=1.0, ramp=True)
        down = [(a.z, b.z) for a, b in zip(tps[0].moves, tps[0].moves[1:]) if b.kind == 'plunge' and b.z < -1e-9]
        self.assertFalse([d for d in down if min(d[0], 0.0) - d[1] > 1e-6], down)

    def test_petit_trait_ouvert(self):
        moves = open_ramp(0.04)
        self.assertLess(len(moves), 10)
        self.assertEqual((moves[-1].x, moves[-1].z), (0.04, -0.5))
        self.assertGreater(len(open_ramp(0.5)), 10)


class TestEntreeDuBalayage(unittest.TestCase):
    def test_rangee_de_quelques_microns(self):
        for length in (0.0007, 0.04):
            moves = entry(length)
            self.assertLess(len(moves), 10, length)
            self.assertEqual(moves[-1].kind, 'plunge')
            self.assertAlmostEqual(moves[-1].z, -0.5)

    def test_rangee_courte_toujours_en_rampe(self):
        moves = entry(0.5)                               # 5,7 mm de rampe : 6 allers et retours
        self.assertEqual(sum(m.kind == 'feed' for m in moves), 12)
        self.assertAlmostEqual(moves[-1].z, -0.5)


class TestMatiereEnlevee(unittest.TestCase):
    def test_trait_qui_se_recoupe(self):
        self.assertFalse(shapely.LineString(STAR).buffer(0.1, quad_segs=8).is_valid, 'le cas ne se reproduit plus')
        tool = M.CamTool(id='f', name='f', kind='fraise', diameter=0.2)
        setup = M.CamSetup()
        setup.tools = [tool]
        tp = M.Toolpath(op_id='o', tool_id='f', name='o')
        tp.moves = [M.Move('rapid', *STAR[0], 2.0), M.Move('plunge', *STAR[0], -1.0)] + \
                   [M.Move('feed', x, y, -1.0) for x, y in STAR[1:]]
        got = linkprev.cleared([tp], setup, -1.0, 0.01)
        true = shapely.union_all([shapely.LineString(ab).buffer(0.1, quad_segs=8) for ab in zip(STAR, STAR[1:])])
        self.assertTrue(got.is_valid)
        self.assertLess(got.symmetric_difference(true).area, 1e-6)


class TestProfondeurPrevue(unittest.TestCase):
    def test_chanfreins(self):
        tps, setup = paths(geom.rect(0, 0, 20, 10), 'c', kind='chanfrein_bord')
        self.assertAlmostEqual(min(m.z for m in tps[0].moves), -0.3)
        self.assertEqual(deep(tps, setup), [])
        tps, setup = paths(geom.circle((5, 5), 2), 'c', kind='chanfrein')
        self.assertAlmostEqual(min(m.z for m in tps[0].moves), -2.1)
        self.assertEqual(deep(tps, setup), [])

    def test_profondeur_automatique(self):
        tps, setup = paths(geom.rect(0, 0, 20, 10), 'c', kind='vcarve', depth=0.0)
        self.assertLess(min(m.z for m in tps[0].moves), -2.0)
        self.assertEqual(deep(tps, setup), [])

    def test_surface_lisible(self):
        shape = geom.rect(0, 0, 60, 60)
        tps, _setup = paths(shape, 'f', kind='poche', side='interieur', depth=1.0, stepover_mm=5.0)
        said = [w for w in tps[0].warnings if 'passes écartées' in w]
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], r' \d{4} mm² restent pleins')

    def test_trop_bas_toujours_dit(self):
        tps, setup = paths(geom.rect(0, 0, 20, 10), 'f', kind='poche', side='interieur', depth=1.0)
        self.assertEqual(deep(tps, setup), [])
        low = min(tps[0].moves, key=lambda m: m.z)
        low.z -= 0.5
        self.assertTrue(math.isclose(min(m.z for m in tps[0].moves), -1.5))
        self.assertEqual(len(deep(tps, setup)), 1)


if __name__ == '__main__':
    unittest.main()
