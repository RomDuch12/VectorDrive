"""Round rpair2 (demande du 05/12) : « le ® n'est pas entièrement usiné au niveau de la boucle intérieure restée
pleine (règle pair-impair non respectée), j'ai dû m'y reprendre. La FAO doit etre fiabilisée ». Gravure en relief
(cadre englobant ignoré) d'un ® fabriqué — un cadre, l'anneau du cercle, un R et sa boucle, lus en pair-impair, droit
ou miroité — avec une gamme comme celle du cas : gravure au cône 30° pointe 0,6 (bords seuls, relief limité au
passage, paliers de 0,25), puis finition au cône 30° pointe 0,2 liée au parcours précédent (nombre de passes limité à
1). La finition vide les boucles que personne ne vide ; un contrôle avertit des boucles pas entièrement usinées
(données et outils inventés)."""
import math
import os
import re
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpair2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import Point, Polygon  # noqa: E402

from vectordrive.cam import gamme as G  # noqa: E402
from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import simulate as SIM  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.cam.model import Move, Toolpath  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : '
RES = 0.02
NOTE = re.compile(r'(\d+) boucle\(s\) intérieure\(s\) à usiner \(pair-impair\) pas entièrement usinée\(s\)')
FLOOR = 'finition : fond des boucles intérieures vidé à la pointe'


def letter_r(k):
    """Le R (contour extérieur) et sa boucle, hauteur 6 k, centrés en 0."""
    out = [(-2, -3), (-1, -3), (-1, -0.4), (0.0, -0.4), (1.3, -3), (2.5, -3), (1.1, -0.2), (1.6, 0.1), (2.0, 0.8),
           (2.0, 1.8), (1.5, 2.6), (0.6, 3), (-2, 3)]
    loop = [(-1, 0.5), (0.5, 0.5), (1.0, 1.0), (1.0, 1.6), (0.5, 2.1), (-1, 2.1)]
    return [(x * k, y * k) for x, y in out], [(x * k, y * k) for x, y in loop]


def ring(r, sx=1.0, n=96):
    return geom.polyline([(sx * r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n))
                          for i in range(n)], True)


def mark(k=2.0, one_shape=True, mirror=False, extra=()):
    """Un ® de rayon 5 k dans un cadre carré de 16 k de côté : le fond du cadre, l'anneau (de 5 k à 4,2 k) en relief,
    le fond entre l'anneau et le R, le R en relief, sa boucle à usiner. `one_shape` : le ® d'un seul objet (texte
    converti), sinon un objet par contour ; `mirror` : miroité (x → −x : chaque contour change de sens) ; `extra` :
    autres contours dans le même objet."""
    d = Document()
    d.plate = None
    out, loop = letter_r(k)
    sx = -1.0 if mirror else 1.0
    out, loop = [(sx * x, y) for x, y in out], [(sx * x, y) for x, y in loop]
    contours = [ring(5 * k, sx), ring(4.2 * k, sx), geom.polyline(out, True), geom.polyline(loop, True)] + list(extra)
    shapes = [Shape(path=geom.Path([geom.rect(-8 * k, -8 * k, 16 * k, 16 * k)]))]
    shapes += [Shape(path=geom.Path(contours))] if one_shape else [Shape(path=geom.Path([c])) for c in contours]
    for sh in shapes:
        d.add(sh)
    return d, [sh.id for sh in shapes], Polygon(loop)


def case_setup(ids, fine=True):
    """Une gamme comme celle du cas : gravure au cône 0,6 en relief limité, puis finition au cône 0,2 liée."""
    s = M.CamSetup()
    c06 = M.CamTool(name='V30-0.6', kind='conique', diameter=6.0, tip=0.6, angle=30.0, number=3, cut_length=3.0)
    c02 = M.CamTool(name='V30-0.2', kind='conique', diameter=0.2, tip=0.2, angle=30.0, number=4,
                    cut_length=15.0, geometry={'D1': 0.2, 'D2': 6.0, 'L1': 50.0, 'L2': 1.0, 'angle': 30.0})
    s.tools = [c06, c02]
    rough = M.Operation(name='Gravure 0.6', kind='vcarve', tool_id=c06.id, items=list(ids), depth=2.0, step_down=1.0,
                        vcarve_edges_only=True, relief_band=True, finish_skip_frame=True, vcarve_step=0.25,
                        vcarve_finish=True, resolution=0.1)
    s.operations = [rough]
    if fine:
        s.operations.append(M.Operation(name='Finition 0.2', kind='vcarve', tool_id=c02.id, items=list(ids),
                                        depth=1.5, step_down=1.5, vcarve_edges_only=True, finish_skip_frame=True,
                                        link_previous=True, vcarve_max_steps=1, resolution=0.1))
    return s


def evid(s, ids, diameter, enabled=False, depth=3.0):
    """Un évidement (poche au balayage ; inactif d'office : un programme à part) sur les mêmes objets."""
    t = M.CamTool(name=f'F{diameter:g}', kind='fraise', diameter=diameter, number=9, cut_length=4.0)
    s.tools.append(t)
    s.operations.append(M.Operation(name=f'Evid F{diameter:g}', kind='poche', tool_id=t.id, items=list(ids),
                                    depth=depth, step_down=3.0, stock=0.1, pocket_mode='balayage',
                                    stepover_mm=0.5 * diameter, enabled=enabled))


def run(d, s, cache=False):
    M.store(d, s)
    if not cache:
        S.clear_toolpath_cache()
    tps = S.compute_all(d, s)
    sim = SIM.simulate([tp for tp in tps if tp.moves], s, res=RES, margin=1.0)
    ny, nx = sim.H.shape
    xs = sim.x0 + np.arange(nx) * RES
    ys = sim.y0 + np.arange(ny) * RES

    def at(x, y):
        return float(sim.H[int(np.argmin(np.abs(ys - y))), int(np.argmin(np.abs(xs - x)))])

    def lowest_in(poly):
        X, Y = np.meshgrid(xs, ys)
        m = shapely.contains_xy(poly, X, Y)
        return float(sim.H[m].min()), float(sim.H[m].max())
    return tps, at, lowest_in


def middle(loop):
    """Le centre du cercle inscrit de la boucle."""
    return shapely.maximum_inscribed_circle(loop, 0.005).coords[0]


def loop_notes(tp):
    return [w for w in tp.warnings if NOTE.search(w)]


def deepest_in(tp, poly):
    zs = [m.z for m in tp.moves if m.kind != 'rapid' and poly.contains(Point(m.x, m.y))]
    return min(zs) if zs else 1.0


class Boucle(unittest.TestCase):
    def test_boucle_du_r_videe_par_la_finition(self):
        # boucle de 4 × 3,2 mm : la 0,6 n'en fait que le bord (Finition : à d_flat = 0,5 mm des bords), le milieu
        # restait plein (la finition liée ne reprenait que les fonds d'avant moins profonds qu'elle)
        d, ids, loop = mark(2.0)
        tps, at, lowest_in = run(d, case_setup(ids))
        self.assertLess(at(*middle(loop)), -1.4, BEFORE + 'le milieu de la boucle du R resté plein')
        self.assertLess(at(-7.0, 0.0), -1.4, BEFORE + 'le fond entre l’anneau et le R resté plein')
        self.assertGreater(at(-3.0, 0.0), -0.01)          # le corps du R intact
        self.assertGreater(at(9.2, 0.0), -0.01)           # l'anneau intact
        self.assertGreater(lowest_in(Polygon(letter_r(2.0)[0]).difference(loop.buffer(0.05)))[0], -0.02)
        self.assertGreaterEqual(min(m.z for m in tps[1].moves), -1.5 - 1e-6)
        self.assertFalse(loop_notes(tps[1]), tps[1].warnings)   # rien à dire : tout est vidé
        self.assertTrue(any(FLOOR in w for w in tps[1].warnings), tps[1].warnings)

    def test_quatre_niveaux_objets_separes(self):
        # le même ® en objets séparés (un par contour) : même région pair-impair, même résultat
        d, ids, loop = mark(2.0, one_shape=False)
        tps, at, _low = run(d, case_setup(ids))
        self.assertLess(at(*middle(loop)), -1.4, BEFORE + 'objets séparés : la boucle restée pleine')
        self.assertGreater(at(-3.0, 0.0), -0.01)

    def test_miroir(self):
        # le ® miroité (gravure en relief inversée) : chaque contour change de sens — la règle pair-impair n'en dépend
        # pas ; et un ® dont seuls certains contours sont retournés (objets séparés, miroités un sur deux)
        d, ids, loop = mark(2.0, mirror=True)
        tps, at, _low = run(d, case_setup(ids))
        self.assertLess(at(*middle(loop)), -1.4, BEFORE + 'miroité : la boucle restée pleine')
        self.assertLess(at(7.0, 0.0), -1.4)               # le fond entre l'anneau et le R (miroité : à droite)
        self.assertGreater(at(3.0, 0.0), -0.01)           # le corps du R
        self.assertGreater(at(-9.2, 0.0), -0.01)          # l'anneau
        self.assertFalse(loop_notes(tps[1]), tps[1].warnings)
        reg = S.region([S.item_geometry(it) for it in d.layers[0].items], 0.01)
        straight = S.region([S.item_geometry(it) for it in mark(2.0)[0].layers[0].items], 0.01)
        mirrored = shapely.affinity.scale(straight, -1.0, 1.0, origin=(0, 0))
        self.assertLess(reg.symmetric_difference(mirrored).area, 0.05)

    def test_laissee_a_l_evidement(self):
        # un évidement de la FAO (F1, actif) entre dans la boucle : la finition la lui laisse, rien à dire
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        evid(s, ids, 1.0, enabled=True)
        tps, _at, _low = run(d, s)
        self.assertGreater(deepest_in(tps[1], loop.buffer(-0.7)), -1.0)
        self.assertFalse(loop_notes(tps[1]) or loop_notes(tps[2]), [tp.warnings for tp in tps])
        # désactivé (programme à part) : laissée aussi, mais dit — sans l'évidement, elle resterait pleine
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        evid(s, ids, 1.0)
        tps, at, _low = run(d, s)
        self.assertGreater(at(*middle(loop)), -0.5)       # le milieu : à l'évidement (le flanc de la 0,6 seul)
        self.assertTrue(any(w.startswith('2 boucle(s) intérieure(s) laissée(s) à « Evid F1 », désactivée')
                            for w in tps[1].warnings), tps[1].warnings)
        # moins profond que la finition (1 mm sur 1,5) : ne vide pas la boucle jusqu'au fond, la finition la vide
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        evid(s, ids, 1.0, depth=1.0)
        tps, at, _low = run(d, s)
        self.assertLess(at(*middle(loop)), -1.4, BEFORE + 'évidement moins profond compté : boucle restée pleine')
        # trop gros pour la boucle (F6) : la finition la vide
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        evid(s, ids, 6.0)
        tps, at, _low = run(d, s)
        self.assertLess(at(*middle(loop)), -1.4, BEFORE + 'boucle que l’évidement F6 n’atteint pas, restée pleine')

    def test_memoire_des_parcours(self):
        # parcours gardés en mémoire : l'évidement désactivé retiré, la finition est recalculée et vide la boucle
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        evid(s, ids, 1.0)
        S.clear_toolpath_cache()
        tps, at, _low = run(d, s, cache=True)
        self.assertGreater(at(*middle(loop)), -0.5)
        run(d, s, cache=True)
        self.assertEqual(S.LAST_RUN['reused'], 2)         # rien de changé : les deux parcours repris
        s.operations = s.operations[:2]
        tps, at, _low = run(d, s, cache=True)
        self.assertLess(at(*middle(loop)), -1.4, BEFORE + 'finition périmée reprise de la mémoire')
        S.clear_toolpath_cache()

    def test_contour_ouvert(self):
        # un trait ouvert dans la boucle et un dans le fond du cadre : pas une boucle, rien ne casse
        d, ids, loop = mark(2.0, extra=[geom.polyline([(-1.5, 2.0), (0.5, 3.0)], False),
                                        geom.polyline([(-14.0, -14.0), (-12.0, -10.0)], False)])
        tps, at, _low = run(d, case_setup(ids))
        self.assertLess(at(*middle(loop)), -1.4, BEFORE + 'avec un contour ouvert : la boucle restée pleine')
        self.assertFalse(loop_notes(tps[1]), tps[1].warnings)


class Controle(unittest.TestCase):
    def test_boucle_etroite_fond_en_v(self):
        # ® de 4 mm (boucle de 0,5 × 0,4 mm) : la 0,6 n'y entre pas, la 0,2 y descend jusqu'où son cône le permet
        # (0,37 mm sur 1,5) — un fond en V, pas un oubli : rien à dire
        d, ids, loop = mark(0.25)
        tps, at, _low = run(d, case_setup(ids))
        self.assertLess(at(*middle(loop)), -0.3)
        self.assertFalse(loop_notes(tps[1]), tps[1].warnings)
        self.assertFalse(loop_notes(tps[0]), tps[0].warnings)   # la 0,6 : reprise par la finition liée, rien dit
        self.assertAlmostEqual(S.loop_reach(loop, case_setup(ids).tools[1], 1.5, 0.01), 0.37, delta=0.03)

    def test_portee_selon_l_outil(self):
        # boucle de rayon inscrit 0,5 : cône, boule, fraise droite
        sq = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
        ball = M.CamTool(name='B2', kind='boule', diameter=2.0)
        flat = M.CamTool(name='F2', kind='fraise', diameter=2.0)
        self.assertAlmostEqual(S.loop_reach(sq, ball, 3.0, 0.001), 1 - math.sqrt(0.75), delta=0.01)
        self.assertEqual(S.loop_reach(sq, flat, 3.0, 0.001), 0.0)
        self.assertEqual(S.loop_reach(sq, M.CamTool(name='F1', kind='fraise', diameter=1.0), 3.0, 0.001), 3.0)

    def test_creusee_moins_bas_que_possible(self):
        # un parcours (fabriqué) qui ne descend qu'à 0,3 mm dans la boucle de 4 × 3,2 mm, où la 0,2 irait à 1,5
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        op, tool = s.operations[1], s.tools[1]
        op.link_previous = False
        cx, cy = middle(loop)
        tp = Toolpath(op_id=op.id, tool_id=tool.id, name=op.name, moves=[
            Move('rapid', cx - 1.0, cy, 1.0), Move('feed', cx - 1.0, cy, -0.3), Move('feed', cx + 1.0, cy, -0.3),
            Move('rapid', cx + 1.0, cy, 1.0)])
        M.store(d, s)
        S.loop_check(d, s, op, tool, tp, s.tolerance)
        notes = loop_notes(tp)
        self.assertEqual(len(notes), 1, tp.warnings)
        # la boucle du R : creusée à 0,30 sur 1,50 ; le fond entre l'anneau et le R : jamais touché
        self.assertRegex(notes[0], r'^2 boucle\(s\).* : 1 jamais touchée\(s\) ; 1 creusée\(s\) moins bas que l’outil '
                                   r'ne le peut \(au plus à 0\.30 mm sur 1\.50\) — ')
        # même parcours sous un Z de départ de 2 mm : lu dans son repère
        tp2 = Toolpath(op_id=op.id, tool_id=tool.id, name=op.name,
                       moves=[Move(m.kind, m.x, m.y, m.z + 2.0) for m in tp.moves])
        S.loop_check(d, s, op, tool, tp2, s.tolerance, top=2.0)
        self.assertEqual(loop_notes(tp2), notes)
        # le même trait fait par l'opération d'avant, sous son propre Z de départ (2 mm) : lu dans le sien
        first = s.operations[0]
        first.z_start = 2.0
        tp3 = Toolpath(op_id=first.id, tool_id=s.tools[0].id, name=first.name, moves=tp2.moves)
        here = Toolpath(op_id=op.id, tool_id=tool.id, name=op.name, moves=[Move('rapid', cx, cy, 1.0)])
        token = S._PREVIOUS.set([tp3])
        try:
            S.loop_check(d, s, op, tool, here, s.tolerance)
        finally:
            S._PREVIOUS.reset(token)
        self.assertEqual(len(loop_notes(here)), 1, here.warnings)
        self.assertIn('1 jamais touchée(s) ; 1 creusée(s) moins bas', loop_notes(here)[0])

    def test_trop_etroite_pour_l_outil(self):
        # la gravure au cône 0,6 seule (rien ne la reprend) : la boucle de 0,5 mm, où sa pointe n'entre pas, pleine
        d, ids, _loop = mark(0.25)
        tps, _at, _low = run(d, case_setup(ids, fine=False))
        notes = loop_notes(tps[0])
        self.assertTrue(notes and 'plus étroite(s) que l’outil, restée(s) pleine(s)' in notes[0],
                        BEFORE + repr(tps[0].warnings))

    def test_milieu_reste_plein_dit(self):
        # la 0,6 seule, relief limité au passage : la boucle de 4 × 3,2 mm n'a que son bord
        d, ids, _loop = mark(2.0)
        tps, _at, _low = run(d, case_setup(ids, fine=False))
        notes = loop_notes(tps[0])
        self.assertTrue(notes and 'au milieu resté plein' in notes[0], BEFORE + repr(tps[0].warnings))

    def test_gamme_poche_puis_cone(self):
        # gamme standard (fraise F2 au balayage, puis cône de gamme, non lié) : la poche ne dit rien (le cône la
        # reprend), le cône non plus (les boucles plus étroites que la fraise sont à lui) ; puis poche F1 puis reste
        d, ids, loop = mark(2.0)
        s = M.CamSetup()
        f2 = M.CamTool(name='F2', kind='fraise', diameter=2.0, number=5, cut_length=4.0)
        v = M.CamTool(name='V30-0.2', kind='conique', diameter=6.0, tip=0.2, angle=30.0, number=6, cut_length=4.0)
        s.tools = [f2, v]
        s.operations = G.build(s, [G.Step(f2.id), G.Step(v.id)], 1.5, skip_frame=True, items=list(ids))
        tps, _at, _low = run(d, s)
        self.assertEqual([loop_notes(tp) for tp in tps], [[], []], [tp.warnings for tp in tps])
        d, ids, loop = mark(2.0)
        s = M.CamSetup()
        f1 = M.CamTool(name='F1', kind='fraise', diameter=1.0, number=7, cut_length=4.0)
        f05 = M.CamTool(name='F0.5', kind='fraise', diameter=0.5, number=8, cut_length=4.0)
        s.tools = [f1, f05]
        s.operations = G.build(s, [G.Step(f1.id), G.Step(f05.id, 'contournage')], 1.0, skip_frame=True,
                               items=list(ids))
        tps, _at, _low = run(d, s)
        # (fraise droite : les angles de la boucle qu'elle arrondit ne sont pas « restés pleins »)
        self.assertEqual([loop_notes(tp) for tp in tps], [[], []], [tp.warnings for tp in tps])

    def test_rien_sans_relief_ni_boucle(self):
        # gravure en creux du même ® (cadre non ignoré) : pas de contrôle ; un O dans un cadre vidé : rien à dire
        d, ids, _loop = mark(0.25)
        s = case_setup(ids, fine=False)
        s.operations[0].finish_skip_frame = s.operations[0].relief_band = False
        tps, _at, _low = run(d, s)
        self.assertFalse(loop_notes(tps[0]), tps[0].warnings)
        d = Document()
        d.plate = None
        shapes = [Shape(path=geom.Path([geom.rect(-10, -10, 20, 20)])),
                  Shape(path=geom.Path([geom.circle((0, 0), 6), geom.circle((0, 0), 4)]))]
        for sh in shapes:
            d.add(sh)
        s = case_setup([sh.id for sh in shapes])
        evid(s, [sh.id for sh in shapes], 2.0, enabled=True)
        tps, at, _low = run(d, s)
        self.assertFalse(any(loop_notes(tp) for tp in tps), [tp.warnings for tp in tps])

    def test_jamais_d_echec(self):
        # le contrôle qui échoue (données imprévues) : le parcours est rendu, avec une note
        d, ids, loop = mark(2.0)
        s = case_setup(ids, fine=False)
        keep = S.inner_loops

        def boom(*_a, **_k):
            raise ValueError('essai')
        S.inner_loops = boom
        try:
            tps, _at, _low = run(d, s)
        finally:
            S.inner_loops = keep
        self.assertTrue(tps[0].moves)
        self.assertIn('contrôle des boucles intérieures non fait (ValueError)', tps[0].warnings)

    def test_boucles_lues_en_pair_impair(self):
        # cadre, anneau, R et sa boucle : les boucles intérieures sont le fond entre l'anneau et le R, et la boucle
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        reg = S.region([S.item_geometry(it) for it in d.layers[0].items], 0.01)
        loops = S.inner_loops(s.operations[0], reg)
        self.assertEqual(len(loops), 2)
        self.assertTrue(any(p.contains(loop.centroid) for p in loops))
        self.assertTrue(any(p.contains(Point(-7.0, 0.0)) for p in loops))
        self.assertFalse(any(p.contains(Point(-14.0, -14.0)) for p in loops))   # le fond du cadre : pas une boucle
        s.operations[0].finish_skip_frame = False
        self.assertEqual(S.inner_loops(s.operations[0], reg), [])


def cones(s, *tips):
    """Cônes 30° inventés (corps 6 mm), numérotés à partir de 11."""
    out = [M.CamTool(name=f'V30-{t:g}', kind='conique', diameter=6.0, tip=t, angle=30.0, number=11 + k, cut_length=4.0)
           for k, t in enumerate(tips)]
    s.tools += out
    return out


def reversed_mark(k=2.0):
    """Les contours du ® encore une fois, chacun dans l'autre sens (un ® en double, superposé, retourné)."""
    out, loop = letter_r(k)
    return [ring(5 * k, -1.0), ring(4.2 * k, -1.0), geom.polyline(out[::-1], True), geom.polyline(loop[::-1], True)]


class Gamme(unittest.TestCase):
    """Gamme de cônes non liés : le contrôle lit les parcours des outils d'avant de la gamme."""

    def test_cone_puis_cone(self):
        for with_mill in (False, True):
            d, ids, loop = mark(2.0)
            s = M.CamSetup()
            steps = []
            if with_mill:
                f2 = M.CamTool(name='F2', kind='fraise', diameter=2.0, number=10, cut_length=4.0)
                s.tools.append(f2)
                steps.append(G.Step(f2.id))
            v06, v02 = cones(s, 0.6, 0.2)
            steps += [G.Step(v06.id), G.Step(v02.id)]
            s.operations = G.build(s, steps, 1.5, skip_frame=True, items=list(ids))
            tps, _at, _low = run(d, s)
            self.assertEqual([loop_notes(tp) for tp in tps], [[]] * len(tps),
                             BEFORE + repr([tp.warnings for tp in tps]))

    def test_memoire_des_parcours_de_la_gamme(self):
        # le cône 0,2 lit les parcours du 0,6 : le 0,6 changé, le 0,2 est recalculé
        d, ids, _loop = mark(2.0)
        s = M.CamSetup()
        v06, v02 = cones(s, 0.6, 0.2)
        s.operations = G.build(s, [G.Step(v06.id), G.Step(v02.id)], 1.5, skip_frame=True, items=list(ids))
        S.clear_toolpath_cache()
        run(d, s, cache=True)
        run(d, s, cache=True)
        self.assertEqual(S.LAST_RUN['reused'], 2)
        s.operations[0].stock = 0.05
        run(d, s, cache=True)
        self.assertEqual(S.LAST_RUN['computed'], 2, BEFORE + 'le cône 0,2 repris de la mémoire, périmé')
        S.clear_toolpath_cache()


def direct(_win, _title, fn, *a, **k):
    return fn(*a, **k)


class Cam:
    """Le panneau FAO réduit à ce que lit un recalcul d'opération : ses vraies méthodes (`_relief_chain`,
    `_with_chain`, `_rest_after`, `_relink_after`…), sans fenêtre."""
    from vectordrive.ui.cam_panel import CamPanel as _P
    _needs_previous = staticmethod(_P._needs_previous)
    _relief_chain = staticmethod(_P._relief_chain)
    _rest_after = _P._rest_after
    _relink_after = _P._relink_after
    _previous_paths = _P._previous_paths
    _with_chain = _P._with_chain
    _with_previous = _P._with_previous
    _linked = _P._linked
    _redone = _P._redone
    win = None

    def __init__(self, d, setup):
        self.doc, self.s = d, setup
        S.clear_toolpath_cache()
        self.toolpaths = S.compute_all(d, setup)

    def setup(self):
        return self.s

    def _memo(self, _key):
        return None

    def compute_op(self, op):
        s = self.s
        if op.link_previous:
            tp = self._linked(s, op)
        elif self._relief_chain(s, op):
            tp = self._with_chain(s, op)
        else:
            tp = S.compute(self.doc, s, op)
        self.toolpaths = self._relink_after(s, op, [tp if t.op_id == op.id else t for t in self.toolpaths])
        return tp


class Forms(Cam):
    """Le panneau après des calculs faits par les formulaires (double clic) : `_recompute` et `_whole_again`, les
    vrais, avant l'écriture du programme."""
    _whole_again = Cam._P._whole_again
    _recompute = Cam._P._recompute

    def __init__(self, d, setup):
        super().__init__(d, setup)                       # (les mêmes parcours que les formulaires, un par un)
        self.memo = {'_whole': {o.id for o in setup.operations}}

    def _memo(self, key):
        return self.memo.get(key)

    def _remember(self, key, value):
        self.memo[key] = value

    def display(self, tps):
        self.toolpaths = list(tps)

    def _placement_state(self):
        return None

    def _inputs_state(self, doc=None):
        return None


class Ecriture(unittest.TestCase):
    def test_tout_recalcule_avant_le_programme(self):
        # la gamme du cas calculée par les formulaires, un outil retouché, puis le programme : `_recompute` refait
        # chaque opération sur tous ses objets — la finition liée avec les parcours d'avant (avant : `compute` nu, ni
        # fonds repris ni boucles vidées dans le programme écrit)
        from unittest import mock
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        M.store(d, s)
        cam = Forms(d, s)
        s.tools[1].step_down = 0.5                       # (retouché : tout est refait)
        with mock.patch('vectordrive.ui.progress.run', direct):
            out = cam._recompute(dates=False)
        fine = next(t for t in out if t.op_id == s.operations[1].id)
        self.assertTrue(any(FLOOR in w for w in fine.warnings), BEFORE + 'finition sans les parcours d’avant : '
                        + repr(fine.warnings))
        sim = SIM.simulate([t for t in out if t.moves], s, res=RES, margin=1.0)
        cx, cy = middle(loop)
        h = float(sim.H[int(round((cy - sim.y0) / RES)), int(round((cx - sim.x0) / RES))])
        self.assertLess(h, -1.4, BEFORE + 'la boucle du R pleine dans le programme écrit')


class Panneau(unittest.TestCase):
    """Gamme en relief de cônes non liés, dans le panneau : le dernier cône recalculé seul ne recalcule pas sa gamme
    en silence ; une opération d'avant changée, il est refait (ses avertissements à jour)."""

    def test_cone_seul_et_gamme_changee(self):
        from unittest import mock
        d, ids, loop = mark(2.0)
        s = M.CamSetup()
        f2 = M.CamTool(name='F2', kind='fraise', diameter=2.0, number=10, cut_length=4.0)
        s.tools.append(f2)
        v06, v02 = cones(s, 0.6, 0.2)
        s.operations = G.build(s, [G.Step(f2.id), G.Step(v06.id), G.Step(v02.id)], 1.5, skip_frame=True,
                               items=list(ids))
        M.store(d, s)
        cam = Cam(d, s)
        first, mid, last = s.operations
        self.assertTrue(Cam._relief_chain(s, last), BEFORE + 'le cône de gamme calculé sans les parcours d\'avant')
        self.assertFalse(loop_notes(cam.toolpaths[2]), cam.toolpaths[2].warnings)
        with mock.patch('vectordrive.ui.progress.run', direct), \
                mock.patch.object(S, 'compute', wraps=S.compute) as f:
            tp = cam.compute_op(last)
        self.assertEqual(f.call_count, 1, BEFORE + 'F2 et le cône 0,6 recalculés en silence')
        self.assertFalse(loop_notes(tp), tp.warnings)
        self.assertEqual(cam._rest_after(s, first), {mid.id, last.id}, BEFORE + 'le cône gardé, périmé')
        # le cône 0,6 ne va plus qu'à 0,3 : le 0,2 (qui le croit à fond) est refait, et le dit
        mid.depth = 0.3
        with mock.patch('vectordrive.ui.progress.run', direct):
            cam.compute_op(mid)
        now = next(t for t in cam.toolpaths if t.op_id == last.id)
        self.assertTrue(loop_notes(now), BEFORE + 'avertissement périmé : ' + repr(now.warnings))

    def test_lot_une_fois_par_operation(self):
        # le logo déplacé (`Guard.update_paths`) : F2, V0,6, V0,2 recalculés une fois chacun — avant : 6 calculs (le
        # V0,6 deux fois, le V0,2 trois) ; de même la boucle d'« outil modifié » (`edit_op_tool`, un outil sur les
        # deux cônes) et de l'assistant, qui sautent ce que `_redone` dit déjà refait
        import types
        from unittest import mock
        from vectordrive.ui.fao_guard import Guard
        d, ids, _loop = mark(2.0)
        s = M.CamSetup()
        f2 = M.CamTool(name='F2', kind='fraise', diameter=2.0, number=10, cut_length=4.0)
        s.tools.append(f2)
        v06, v02 = cones(s, 0.6, 0.2)
        s.operations = G.build(s, [G.Step(f2.id), G.Step(v06.id), G.Step(v02.id)], 1.5, skip_frame=True,
                               items=list(ids))
        M.store(d, s)
        cam = Cam(d, s)
        bar = types.SimpleNamespace(showMessage=lambda *a: None)
        guard = types.SimpleNamespace(win=types.SimpleNamespace(cam_panel=cam, statusBar=lambda: bar),
                                      _watch=lambda: set(), watched={o.id: ((), ['logo']) for o in s.operations})
        with mock.patch('vectordrive.ui.progress.run', direct), \
                mock.patch.object(S, 'compute', wraps=S.compute) as f:
            Guard.update_paths(guard, ['logo'])
        self.assertEqual([c.args[2].id for c in f.call_args_list], [o.id for o in s.operations],
                         BEFORE + 'une opération calculée plusieurs fois')
        mid, last = s.operations[1:]
        with mock.patch('vectordrive.ui.progress.run', direct), \
                mock.patch.object(S, 'compute', wraps=S.compute) as f:
            done: set = set()
            for o in (mid, last):                        # (la boucle d'`edit_op_tool`)
                if o.id not in done:
                    cam.compute_op(o)
                    done = cam._redone(s, done)
        self.assertEqual([c.args[2].id for c in f.call_args_list], [mid.id, last.id])


class Profondeur(unittest.TestCase):
    """Ce que le contrôle attend : la région rognée de la surépaisseur, la profondeur auto d'une gravure."""

    def test_surepaisseur(self):
        # cône 30° pointe 0,2, surépaisseur 0,05, boucle de rayon inscrit 0,3 : il descend à (0,3 − 0,05 − 0,1) / tan
        # 15° = 0,56 (pas 0,75) — rien à dire
        d, ids, loop = mark(0.375)
        s = case_setup(ids)
        s.operations[1].stock = 0.05
        tps, at, lowest_in = run(d, s)
        self.assertFalse(loop_notes(tps[1]), BEFORE + repr(tps[1].warnings))
        self.assertAlmostEqual(S.loop_reach(loop, s.tools[1], 1.5, 0.005, 0.05), 0.56, delta=0.02)
        self.assertLess(at(*middle(loop)), -0.45)

    def test_profondeur_auto(self):
        # gravure à profondeur 0 (auto : un cône jusqu'à son corps, ici 1,49 mm) : contrôlée à cette profondeur
        d, ids, _loop = mark(2.0)
        s = M.CamSetup()
        v = M.CamTool(name='V30-0.2c', kind='conique', diameter=1.0, tip=0.2, angle=30.0, number=31, cut_length=4.0)
        s.tools = [v]
        s.operations = [M.Operation(name='Gravure auto', kind='vcarve', tool_id=v.id, items=list(ids), depth=0.0,
                                    vcarve_edges_only=True, relief_band=True, finish_skip_frame=True,
                                    vcarve_step=0.25, resolution=0.1)]
        self.assertAlmostEqual(S.loop_depth(s.operations[0], v), 0.4 / math.tan(math.radians(15)), delta=0.01)
        tps, _at, _low = run(d, s)
        notes = loop_notes(tps[0])
        self.assertTrue(notes and 'au milieu resté plein' in notes[0], BEFORE + repr(tps[0].warnings))


class Releve(unittest.TestCase):
    """Fiabilité : boucles étroites, grille bornée, évidements, pas de repli, ® en double."""

    def test_petit_r_boucle_etroite(self):
        # ® de 3,75 mm : la boucle du R (rayon inscrit 0,3) trop étroite pour la pointe 0,2 au fond (d_flat 0,5) —
        # creusée en V par le milieu jusqu'où le cône descend sans toucher les bords (0,75 mm)
        d, ids, loop = mark(0.375)
        s = case_setup(ids)
        tps, at, lowest_in = run(d, s)
        reach = S.loop_reach(loop, s.tools[1], 1.5, 0.005)
        self.assertGreater(reach, 0.6)
        self.assertLess(at(*middle(loop)), -(reach - 0.1), BEFORE + 'la boucle du petit R à moitié creusée')
        self.assertTrue(any('creusée(s) en V par le milieu' in w for w in tps[1].warnings), tps[1].warnings)
        self.assertFalse(loop_notes(tps[1]), tps[1].warnings)
        body = Polygon(letter_r(0.375)[0]).difference(loop.buffer(0.03))
        self.assertGreater(lowest_in(body)[0], -0.03)    # le R intact autour de sa boucle

    def test_grande_contre_forme_grille_bornee(self):
        # un O de 80 mm dans un cadre, une fraise de 6 qui n'en fait qu'une partie : contrôle borné en temps et en
        # mémoire (avant : 16 M cases au pas de 0,02, des tableaux points × disque), et annulable
        import time
        import tracemalloc
        from unittest import mock
        from vectordrive.core import progress
        d = Document()
        d.plate = None
        shapes = [Shape(path=geom.Path([geom.rect(-60, -60, 120, 120)])),
                  Shape(path=geom.Path([geom.circle((0, 0), 45), geom.circle((0, 0), 40)]))]
        for sh in shapes:
            d.add(sh)
        s = M.CamSetup()
        f6 = M.CamTool(name='F6', kind='fraise', diameter=6.0, number=21, cut_length=4.0)
        s.tools = [f6]
        op = M.Operation(name='Evid F6', kind='poche', tool_id=f6.id, items=[sh.id for sh in shapes], depth=1.0,
                         finish_skip_frame=True)
        s.operations = [op]
        M.store(d, s)
        moves = []
        for k, y in enumerate(np.arange(-36.0, 37.0, 4.0)):
            if -10 < y < 10:
                continue                                 # une bande du milieu jamais faite
            xa, xb = (-36.0, 36.0) if k % 2 else (36.0, -36.0)
            moves += [Move('rapid', xa, y, 1.0), Move('feed', xa, y, -1.0), Move('feed', xb, y, -1.0),
                      Move('rapid', xb, y, 1.0)]
        tp = Toolpath(op_id=op.id, tool_id=f6.id, name=op.name, moves=moves)
        tracemalloc.start()
        t0 = time.perf_counter()
        S.loop_check(d, s, op, f6, tp, s.tolerance)
        # la grille elle-même, ouverture fine (le pas suit la borne de cases) : la bande du milieu, 20 × ~80 mm
        left = S._Prints(s, [tp], 0.05, 3.0).left_full(-0.5, Point(0, 0).buffer(40.0), 0.05)
        self.assertGreater(left, 0.6 * 20 * 75)
        spent = time.perf_counter() - t0
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertLess(spent, 30.0)
        self.assertLess(peak, 400e6, BEFORE + 'grille sans borne')
        self.assertTrue(any('au milieu resté plein' in w for w in loop_notes(tp)), tp.warnings)
        calls = [0]

        def stop():
            calls[0] += 1
            if calls[0] > 3:
                raise progress.Cancelled()
        tp2 = Toolpath(op_id=op.id, tool_id=f6.id, name=op.name, moves=moves)
        with mock.patch.object(progress, 'check', stop):
            with self.assertRaises(progress.Cancelled):
                S.loop_check(d, s, op, f6, tp2, s.tolerance)

    def test_evidement_reel_ou_modele_rogne(self):
        # évidement actif : son vrai parcours s'il est là, sinon son modèle rogné de LOOP_TRIM
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        evid(s, ids, 1.0, enabled=True)
        M.store(d, s)
        ev, tool = s.operations[2], s.tools[2]
        model = S.cleared_by(d, ev, tool, s.tolerance, s)
        [(g, o)] = S.loop_pockets(d, s, s.operations[1], 1.5, s.tolerance)
        self.assertIs(o, ev)
        self.assertAlmostEqual(g.area, model.buffer(-S.LOOP_TRIM).area, delta=0.01)
        self.assertLess(g.area, model.area)
        cx, cy = middle(loop)
        slot = Toolpath(op_id=ev.id, tool_id=tool.id, name=ev.name, moves=[
            Move('rapid', cx - 1.0, cy, 1.0), Move('feed', cx - 1.0, cy, -3.0), Move('feed', cx + 1.0, cy, -3.0),
            Move('rapid', cx + 1.0, cy, 1.0)])
        [(g2, _o)] = S.loop_pockets(d, s, s.operations[1], 1.5, s.tolerance, {ev.id: slot})
        self.assertAlmostEqual(g2.area, 2.0 + math.pi * 0.25, delta=0.15)   # la rainure : 2 × 1 + deux demi-disques
        # désactivé et ne couvrant qu'un coin de la boucle : dit quand même
        ev.enabled = False
        ring_part = [Polygon([(cx - 0.3, cy - 0.3), (cx + 0.3, cy - 0.3), (cx + 0.3, cy + 0.3), (cx - 0.3, cy + 0.3)])]
        tp = Toolpath(op_id=s.operations[1].id, tool_id=s.tools[1].id, name='x')
        S.loop_emptied([loop], [(ring_part[0], ev)], tp)
        self.assertIn('1 boucle(s) intérieure(s) laissée(s) à « Evid F1 », désactivée : à usiner aussi', tp.warnings)

    def test_pas_de_repli(self):
        # la pointe 0,2 sans passe réglée (0) : la boucle pleine vidée en paliers de LOOP_STEP, pas d'un coup
        d, ids, loop = mark(2.0)
        s = case_setup(ids)
        s.tools[1].step_down = 0.0
        tps, at, _low = run(d, s)
        inside = loop.buffer(-0.6)
        zs = sorted({round(m.z, 3) for m in tps[1].moves if m.kind != 'rapid' and inside.contains(Point(m.x, m.y))
                     and m.z < -0.05})
        self.assertGreater(len(zs), 3, BEFORE + repr(zs))
        self.assertLess(at(*middle(loop)), -1.4)

    def test_r_en_double_retourne(self):
        # le ® deux fois, superposé, l'un retourné : chaque contour compté une fois (pair-impair), dit ; la boucle
        # vidée comme pour un seul
        d, ids, loop = mark(2.0, extra=reversed_mark(2.0))
        tps, at, _low = run(d, case_setup(ids))
        self.assertTrue(any(w.startswith('4 contour(s) en double') for w in tps[1].warnings), tps[1].warnings)
        self.assertLess(at(*middle(loop)), -1.4, BEFORE + 'le ® en double : boucle restée pleine')
        self.assertLess(at(-7.0, 0.0), -1.4)
        self.assertGreater(at(-3.0, 0.0), -0.01)
        self.assertFalse(loop_notes(tps[1]), tps[1].warnings)


if __name__ == '__main__':
    unittest.main()
