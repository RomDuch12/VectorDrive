"""Round rsc3d2 (demande du 14/12 : « Utilise solidcraft pour improve 3d ») : la mesure 3D et le sélecteur 3D contre
les pièces de référence de SolidCraft (`tests/sc3d` : STEP faits par SolidCraft, `refs.json` : ses mesures
exactes) — diamètres, axes, entraxes, distances face-face, aires vraies ; reconnaissance d'un plan, d'un cylindre et
d'une sphère sur un maillage (STL écrit puis relu, sommets en simple précision) ; centres des arêtes rondes d'un
maillage ; faces d'un STL qui ne se morcellent plus aux triangles aplatis."""
import json
import math
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsc3d2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402

from vectordrive.core import measure3d as M  # noqa: E402
from vectordrive.io import model3d  # noqa: E402

DATA = pathlib.Path(__file__).resolve().parent / 'sc3d'                 # posé par le round rsc3d
REFS = json.loads((DATA / 'refs.json').read_text(encoding='utf-8'))


def step_scene(name):
    """La pièce STEP du corpus telle que la mesure 3D la voit (natures des faces comprises, comme `build_scene`)."""
    m = model3d.load(DATA / name)
    sc = M.Scene.from_model(np.asarray(m.triangles, dtype=np.float64), m.face_ids(),
                            np.asarray(m.segments, dtype=np.float64), kinds=m.face_kinds)
    return m, sc


def faces_of(sc):
    """{face: élément (forme posée)} de toutes les faces d'une scène."""
    first = {}
    for i, f in enumerate(np.asarray(sc.face_of).tolist()):
        first.setdefault(f, i)
    return {f: sc.face_at(i) for f, i in first.items()}


def cylinders(sc):
    return [el for el in faces_of(sc).values() if el.shape().kind == 'cylindre']


# --- maillages fabriqués : sommets SUR la surface, semés sans régularité (comme un STL fin de SolidCraft) ------------
def _grid(F, nu, nv, rng, jitter=0.2):
    """Triangles d'une surface paramétrée F(u, v) (u, v dans [0, 1]) : grille nu × nv, points intérieurs décalés au
    hasard (sommets toujours sur la surface)."""
    u = np.linspace(0.0, 1.0, nu + 1)
    v = np.linspace(0.0, 1.0, nv + 1)
    U, V = np.meshgrid(u, v, indexing='ij')
    du, dv = 1.0 / nu, 1.0 / nv
    inner = (U > 0) & (U < 1) & (V > 0) & (V < 1)
    U = U + np.where(inner, rng.uniform(-jitter, jitter, U.shape) * du, 0.0)
    V = V + np.where(inner, rng.uniform(-jitter, jitter, V.shape) * dv, 0.0)
    P = F(U, V)                                          # (nu+1, nv+1, 3)
    a, b, c, d = P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]
    flip = rng.random(a.shape[:2]) < 0.5                  # diagonales au hasard
    t1 = np.where(flip[..., None, None], np.stack([a, b, d], axis=2), np.stack([a, b, c], axis=2))
    t2 = np.where(flip[..., None, None], np.stack([b, c, d], axis=2), np.stack([a, c, d], axis=2))
    return np.concatenate([t1.reshape(-1, 3, 3), t2.reshape(-1, 3, 3)])


def wall_with_fillet(rng):
    """Le coin de la plaque du corpus : flanc x = 40 (y de 0 à 20), congé r 5 d'axe Z en (35, 20), flanc y = 25 (x de
    35 à 0), hauteur 10 — une seule face lisse pour un maillage (raccords tangents), des sommets sur les lignes de
    raccord (comme le maillage d'un modeleur : chaque face maillée à part, bords communs)."""
    def flank1(U, V):
        return np.stack([np.full_like(U, 40.0), U * 20.0, V * 10.0], axis=-1)

    def fillet(U, V):
        a = U * 0.5 * math.pi
        return np.stack([35.0 + 5.0 * np.cos(a), 20.0 + 5.0 * np.sin(a), V * 10.0], axis=-1)

    def flank2(U, V):
        return np.stack([35.0 - U * 35.0, np.full_like(U, 25.0), V * 10.0], axis=-1)
    return np.concatenate([_grid(flank1, 50, 12, rng), _grid(fillet, 24, 12, rng), _grid(flank2, 90, 12, rng)])


def shaft_with_ball(rng):
    """Le bout de l'arbre du corpus : cylindre r 6 d'axe X de x = 20 à 50, puis la demi-sphère r 6 de centre (50, 0, 0)
    (raccord tangent : une face lisse)."""
    def cyl(U, V):
        a = U * 2 * math.pi
        return np.stack([20.0 + V * 30.0, 6.0 * np.cos(a), 6.0 * np.sin(a)], axis=-1)

    def ball(U, V):
        a, b = U * 2 * math.pi, V * (0.5 * math.pi - 0.02)   # sans le pôle (triangles aplatis : voir plus bas)
        return np.stack([50.0 + 6.0 * np.sin(b), 6.0 * np.cos(b) * np.cos(a), 6.0 * np.cos(b) * np.sin(a)], axis=-1)
    return np.concatenate([_grid(cyl, 72, 30, rng), _grid(ball, 72, 12, rng)])


def pin(rng, cx=30.0, cy=17.5, r=3.3, h=10.0, n=96):
    """Un pion fermé (côté et deux disques) : ses deux bords sont des arêtes vives rondes."""
    a = np.linspace(0, 2 * math.pi, n + 1)
    ring = np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], axis=-1)
    side = []
    for i in range(n):
        p0, p1 = ring[i], ring[i + 1]
        side += [[[*p0, 0.0], [*p1, 0.0], [*p1, h]], [[*p0, 0.0], [*p1, h], [*p0, h]]]
    c0, c1 = [cx, cy, 0.0], [cx, cy, h]
    caps = [[c0, [*ring[i + 1], 0.0], [*ring[i], 0.0]] for i in range(n)]
    caps += [[c1, [*ring[i], h], [*ring[i + 1], h]] for i in range(n)]
    return np.asarray(side + caps, dtype=np.float64)


def single(T):
    """Des triangles en simple précision (comme relus d'un STL)."""
    return np.asarray(T, dtype=np.float64).astype(np.float32).astype(np.float64)


def rev(prof, nseg=64):
    """Surface de révolution d'axe Z d'un profil [(r, z), ...] : une rangée de triangles par segment du profil."""
    th = np.linspace(0, 2 * math.pi, nseg + 1)
    rings = [np.c_[r * np.cos(th), r * np.sin(th), np.full_like(th, z)] for r, z in prof]
    T = []
    for A, B in zip(rings[:-1], rings[1:]):
        T += [np.stack([A[:-1], A[1:], B[1:]], 1), np.stack([A[:-1], B[1:], B[:-1]], 1)]
    return single(np.concatenate(T))


def box(x0, y0, z0, x1, y1, z1, eps):
    """Boîte fermée dont le dessus a un triangle aplati le long de l'arête y = y0 (sommet décalé de `eps`, partagé
    avec le flanc y = y0 aux grands triangles)."""
    P = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    T = []
    for k, (a, b, c, d) in enumerate([(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6),
                                      (3, 0, 4, 7)]):
        if k not in (1, 2):
            T += [[P[a], P[b], P[c]], [P[a], P[c], P[d]]]
    m = np.array([(x0 + x1) / 2, y0 - eps, z1])
    T += [[P[4], m, P[5]], [P[4], P[5], P[6]], [P[4], P[6], P[7]]]
    T += [[P[0], P[1], m], [P[0], m, P[4]], [P[1], P[5], m]]
    return single(T)


def waves(narcs, nper, ny):
    """Tôle ondulée : profil de `narcs` arcs de 60° r 5 tangents, de courbure alternée, extrudé de 100 selon Y (une
    seule face lisse pour un maillage, autant de cylindres que d'arcs)."""
    pts, ang, sign = [np.zeros(2)], -math.pi / 6, 1
    for _k in range(narcs):
        p, t = pts[-1], np.array([math.cos(ang), math.sin(ang)])
        c = p + 5.0 * sign * np.array([-t[1], t[0]])
        a0 = math.atan2(p[1] - c[1], p[0] - c[0])
        for j in range(1, nper + 1):
            a = a0 + sign * math.radians(60) * j / nper
            pts.append(c + 5.0 * np.array([math.cos(a), math.sin(a)]))
        ang += sign * math.radians(60)
        sign = -sign
    prof = np.array(pts)
    y = np.linspace(0, 100, ny + 1)
    P = np.stack([np.repeat(prof[:, :1], len(y), 1), np.tile(y, (len(prof), 1)), np.repeat(prof[:, 1:], len(y), 1)],
                 -1)
    a, b, c, d = P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]
    return single(np.concatenate([np.stack([a, b, c], -2).reshape(-1, 3, 3),
                                  np.stack([a, c, d], -2).reshape(-1, 3, 3)]))


def stl_model(tris):
    """Le maillage écrit en STL binaire puis relu par VectorDrive (simple précision, arêtes vives calculées)."""
    from vectordrive.io.stl_write import write_stl
    path = os.path.join(tempfile.mkdtemp(), 'piece.stl')
    write_stl(path, np.asarray(tris, dtype=np.float64))
    return model3d.load(path)


def mesh_scene(m):
    return M.Scene.from_model(np.asarray(m.triangles, dtype=np.float64), m.face_ids(),
                              np.asarray(m.segments, dtype=np.float64), ratio=M.LEN_RATIO)


def tri_near(sc, p):
    """Le triangle dont le centre est le plus près du point p."""
    c = np.asarray(sc.tris).mean(axis=1)
    return int(np.argmin(np.linalg.norm(c - np.asarray(p, dtype=np.float64), axis=1)))


class StepAgainstSolidCraft(unittest.TestCase):
    """Les faces des STEP de SolidCraft : nature, rayon, axe, centre, aire vraie — contre ses mesures exactes."""

    def test_plaque_cylinders_match_refs(self):
        _m, sc = step_scene('plaque.step')
        got = cylinders(sc)
        refs = REFS['plaque']['bodies']['Plaque']['cylindres']
        self.assertEqual(len(got), len(refs))           # 4 congés r 5 et 4 trous r 3,3 (avant : aucune forme)
        for ref in refs:
            near = [el.shape() for el in got if abs(el.shape().radius - ref['r']) < 1e-9
                    and np.allclose(el.shape().centre[:2], ref['centre_xy'], atol=1e-6)]
            self.assertEqual(len(near), 1, ref)
            sh = near[0]
            self.assertGreater(abs(float(sh.axis @ np.asarray(ref['axe'], float))), 1 - 1e-12)
            self.assertAlmostEqual(sh.length, 10.0, delta=1e-6)
            self.assertEqual(sh.hollow, ref['r'] < 4)    # les trous sont creux, les congés non
            quarter = 0.25 if ref['r'] == 5.0 else 1.0
            self.assertAlmostEqual(sh.true_area, quarter * 2 * math.pi * ref['r'] * 10.0, delta=1e-6)

    def test_plaque_area_counts_true_cylinders(self):
        """L'aire vraie de la pièce (faces planes du maillage + cylindres vrais) est plus près de celle de SolidCraft
        que l'aire du maillage (cordes)."""
        from vectordrive.core import shape3d
        _m, sc = step_scene('plaque.step')
        ref = REFS['plaque']['bodies']['Plaque']['area']
        true = sum(el.shape().true_area for el in faces_of(sc).values())
        mesh = shape3d.mesh_area(sc.tris)
        self.assertLess(abs(true - ref), abs(mesh - ref))
        self.assertLess(abs(true - ref) / ref, 1e-4)

    def test_hole_entraxe_and_wall(self):
        """Deux trous de la plaque : axes parallèles, entraxe 60 (et la diagonale), distance face à face 60 − 6,6."""
        from vectordrive.ui import measure3d_mode as MM
        _m, sc = step_scene('plaque.step')
        holes = {tuple(np.round(el.shape().centre[:2], 6)): el for el in cylinders(sc) if el.shape().hollow}
        a, b, c = holes[(30.0, 17.5)], holes[(-30.0, 17.5)], holes[(-30.0, -17.5)]
        m = M.distance(a, b)
        self.assertEqual(m.supports, ('axe', 'axe'))
        self.assertTrue(m.parallel)
        self.assertAlmostEqual(m.gap, 60.0, delta=1e-9)
        self.assertTrue(m.true_surface)                  # sur les cylindres vrais, pas sur les cordes (53,425)
        self.assertAlmostEqual(m.distance, 60.0 - 6.6, delta=1e-9)
        self.assertAlmostEqual(abs(m.pa[1] - 17.5) + abs(m.pb[1] - 17.5), 0.0, delta=1e-9)
        self.assertAlmostEqual(M.distance(a, c).gap, math.hypot(60.0, 35.0), delta=1e-9)
        text = '\n'.join(MM.measure_lines(m, a, b))
        self.assertIn('entraxe 60 mm', text)
        self.assertIn('Ø 6,6 mm', text)
        self.assertIn('face cylindrique', text)

    def test_axis_to_plane(self):
        """Un trou et le flanc x = 40 : axe parallèle au plan, écart 10."""
        from vectordrive.ui import measure3d_mode as MM
        _m, sc = step_scene('plaque.step')
        hole = [el for el in cylinders(sc) if el.shape().hollow and el.shape().centre[0] > 0
                and el.shape().centre[1] > 0][0]
        side = [el for el in faces_of(sc).values() if el.plane() is not None
                and abs(abs(float(el.plane()[0][0])) - 1) < 1e-9 and el.tris[:, :, 0].min() > 39.9][0]
        m = M.distance(hole, side)
        self.assertTrue(m.parallel)
        self.assertAlmostEqual(m.gap, 10.0, delta=1e-9)
        self.assertIn('Axe parallèle au plan ; écart 10 mm', '\n'.join(MM.measure_lines(m)))

    def test_arbre_sphere_and_cross_hole(self):
        _m, sc = step_scene('arbre.step')
        shapes = [el.shape() for el in faces_of(sc).values()]
        balls = [s for s in shapes if s.kind == 'sphere']
        self.assertTrue(balls)                           # la sphère r 6 (le STEP ne dit pas son rayon : ajusté)
        for s in balls:
            self.assertTrue(np.allclose(s.centre, [50, 0, 0], atol=1e-9))
            self.assertAlmostEqual(s.radius, 6.0, delta=1e-5)                # sommets en simple précision
        self.assertAlmostEqual(sum(s.true_area for s in balls), 2 * math.pi * 36.0, delta=1e-3)   # la demi-sphère
        cyl = {round(s.radius, 6): s for s in shapes if s.kind == 'cylindre'}
        self.assertEqual(sorted(cyl), [2.0, 6.0, 10.0])
        self.assertGreater(abs(cyl[2.0].axis[1]), 1 - 1e-12)                                    # trou selon Y
        self.assertTrue(np.allclose(cyl[2.0].centre, [35, 0, 0], atol=1e-6))
        self.assertTrue(np.allclose(cyl[6.0].centre, [35, 0, 0], atol=1e-6))                   # x de 20 à 50
        els = {round(el.shape().radius or 0, 6): el for el in faces_of(sc).values() if el.shape().kind == 'cylindre'}
        m = M.distance(els[2.0], els[6.0])
        self.assertAlmostEqual(m.angle, 90.0, delta=1e-9)  # le trou de goupille coupe l'arbre à angle droit

    def test_multi_bodies_and_oblique_axis(self):
        _m, sc = step_scene('multi.step')
        cyl = {round(el.shape().radius, 6): el for el in cylinders(sc)}
        biais, pion = cyl[3.0].shape(), cyl[5.0].shape()
        k = np.ones(3) / math.sqrt(3)
        self.assertGreater(abs(float(biais.axis @ k)), 1 - 1e-12)
        w = biais.centre - np.array([0.0, 40.0, 0.0])    # le centre est sur l'axe, au milieu des 15 mm
        self.assertAlmostEqual(float(np.linalg.norm(w - (w @ biais.axis) * biais.axis)), 0.0, delta=1e-9)
        self.assertAlmostEqual(abs(float(w @ biais.axis)), 7.5, delta=1e-6)
        self.assertTrue(np.allclose(pion.centre, [40, 10, 10], atol=1e-9))
        bb = REFS['multi']['bodies']['Biais']['bbox']
        P = cyl[3.0].tris.reshape(-1, 3)                  # ses sommets dans la boîte de SolidCraft
        self.assertTrue((P >= np.asarray(bb[0]) - 1e-6).all() and (P <= np.asarray(bb[1]) + 1e-6).all())
        m = M.distance(cyl[3.0], cyl[5.0])
        self.assertAlmostEqual(m.angle, math.degrees(math.acos(1 / math.sqrt(3))), delta=1e-6)

    def test_pick_reports_shape(self):
        """Le clic (mesure et sélecteur F3) sur le congé de la plaque rend la face cylindrique r 5, et sur un corps
        déplacé dans la vue, sa position déplacée."""
        from vectordrive.core import pick3d as PK
        from vectordrive.core import shape3d
        m, sc = step_scene('plaque.step')
        o, d = np.array([60.0, 36.0, 5.0]), np.array([-15.0, -10.0, 0.0])
        hit = M.pick(o, d, sc)
        self.assertEqual(hit.element.kind, M.FACE)
        self.assertEqual(hit.element.shape().kind, 'cylindre')
        self.assertAlmostEqual(hit.element.shape().radius, 5.0, delta=1e-12)
        it = PK.pick_item(o, d, sc, {'surfaces'})
        self.assertEqual(it.element.shape().kind, 'cylindre')
        R, t = np.eye(3), np.array([100.0, 0.0, 0.0])
        fb = np.zeros(m.face_count(), dtype=np.int64)
        moved = shape3d.placed_kinds(m.face_kinds, fb, {0: (R, t)})
        sc2 = M.Scene.from_model(np.asarray(m.triangles, dtype=np.float64) + t, m.face_ids(),
                                 np.asarray(m.segments, dtype=np.float64) + t, kinds=moved)
        hit2 = M.pick(o + t, d, sc2)
        self.assertTrue(np.allclose(hit2.element.shape().centre[:2], [135.0, 20.0], atol=1e-9))


class ViewScene(unittest.TestCase):
    """Ce que la vue 3D offre à la mesure et au sélecteur (`build_scene`) : les natures du STEP, placées comme les
    corps déplacés à l'écran ; un maillage découpé à la demande."""

    def test_build_scene_from_view(self):
        from PySide6.QtWidgets import QApplication
        from vectordrive.ui import measure3d_mode as MM
        from vectordrive.ui.view3d import View3D
        app = QApplication.instance() or QApplication([])
        v = View3D()
        try:
            m = model3d.load(DATA / 'multi.step')
            v.set_model(m)
            names = [m.body_name(k) for k in range(m.body_count())]
            pion = names.index('Pion') if 'Pion' in names else None
            self.assertIsNotNone(pion, names)
            R, t = np.eye(3), np.array([0.0, 0.0, 30.0])
            v.body_moves = {pion: (R, t)}
            sc, _drawn = MM.build_scene(v)
            self.assertIsNotNone(sc.kinds)
            self.assertFalse(sc.split)
            cyl = {round(el.shape().radius, 6): el.shape() for el in cylinders(sc)}
            self.assertTrue(np.allclose(cyl[5.0].centre, [40, 10, 40], atol=1e-5))   # 10 + 30 : déplacé
            self.assertTrue(cyl[5.0].exact)
            path = os.path.join(tempfile.mkdtemp(), 'pion.stl')
            from vectordrive.io.stl_write import write_stl
            write_stl(path, pin(np.random.default_rng(7)))
            v.body_moves = {}
            v.set_model(model3d.load(path))
            sc, _drawn = MM.build_scene(v)
            self.assertIsNone(sc.kinds)
            self.assertTrue(sc.split)
            side = sc.face_at(0).shape()
            self.assertEqual(side.kind, 'cylindre')
            self.assertAlmostEqual(side.radius, 3.3, delta=1e-4)
        finally:
            v.set_model(None)
            v.deleteLater()
            app.processEvents()

    def test_selector_faces_keep_step_kinds(self):
        """Faces reprises au sélecteur F3 (rectangle, faces choisies) : la nature du STEP gardée, placée comme le
        corps tourné à l'écran (avant : « surface » pour les trous, sphère r 8,08 pour le biais tourné de 37°)."""
        from PySide6.QtWidgets import QApplication
        from vectordrive.ui.view3d import View3D
        app = QApplication.instance() or QApplication([])
        v = View3D()
        try:
            m = model3d.load(DATA / 'plaque.step')
            v.set_model(m)
            holes = [f for f, k in enumerate(m.face_kinds) if k and k.get('genre') == 'cylindre'
                     and abs(float(k.get('rayon') or 0) - 3.3) < 1e-9]
            self.assertEqual(len(holes), 4)
            v.sel_faces = set(holes[:2])
            els = v.selection_elements()
            self.assertEqual([el.shape().kind for el in els], ['cylindre', 'cylindre'])
            mm = M.distance(els[0], els[1])
            self.assertEqual(mm.supports, ('axe', 'axe'))
            self.assertIn(round(mm.gap, 9), (35.0, 60.0, round(math.hypot(60.0, 35.0), 9)))
            m = model3d.load(DATA / 'multi.step')
            v.set_model(m)
            names = [m.body_name(k) for k in range(m.body_count())]
            b = names.index('Biais')
            f = [f for f, k in enumerate(m.face_kinds) if k and k.get('genre') == 'cylindre'
                 and abs(float(k.get('rayon') or 0) - 3.0) < 1e-9][0]
            a = math.radians(37.0)
            R = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1.0]]) @ \
                np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
            t = np.array([12.0, -7.0, 30.0])
            v.body_moves = {b: (R, t)}
            v.sel_faces = {f}
            el = v.selection_elements()[0]
            sh = el.shape()
            self.assertEqual(sh.kind, 'cylindre')
            self.assertAlmostEqual(sh.radius, 3.0, delta=1e-12)
            self.assertGreater(abs(float(sh.axis @ (R @ (np.ones(3) / math.sqrt(3))))), 1 - 1e-9)
            w = el.tris.reshape(-1, 3) - sh.centre          # les triangles tournés avec : sur le cylindre placé
            self.assertLess(float(np.abs(np.linalg.norm(w - np.outer(w @ sh.axis, sh.axis), axis=1) - 3.0).max()),
                            0.05)
        finally:
            v.set_model(None)
            v.deleteLater()
            app.processEvents()


class MeshRecognition(unittest.TestCase):
    """Les mêmes formes sur un maillage sans natures (STL écrit puis relu : simple précision)."""

    def test_fillet_split_from_flat_sides(self):
        m = stl_model(wall_with_fillet(np.random.default_rng(1)))
        self.assertEqual(m.face_count(), 1)              # raccords tangents : une seule face lisse
        sc = mesh_scene(m)
        fil = sc.face_at(tri_near(sc, [35 + 5 * math.cos(0.7), 20 + 5 * math.sin(0.7), 5.0])).shape()
        self.assertEqual(fil.kind, 'cylindre')
        # un quart de cercle seulement, sommets en simple précision (±2 µm à 40 mm) : ±0,1 µm de plus sur le rayon
        self.assertAlmostEqual(fil.radius, 5.0, delta=1e-4)
        self.assertTrue(np.allclose(fil.centre, [35, 20, 5], atol=1e-4))
        self.assertGreater(abs(float(fil.axis[2])), 1 - 1e-9)
        self.assertAlmostEqual(fil.true_area, 0.25 * 2 * math.pi * 5 * 10, delta=0.25 * 2 * math.pi * 5 * 10 * 1e-3)
        flank = sc.face_at(tri_near(sc, [40.0, 8.0, 5.0]))
        self.assertEqual(flank.shape().kind, 'plan')
        self.assertGreater(abs(float(flank.shape().axis[0])), 1 - 1e-9)
        self.assertAlmostEqual(flank.area(), 200.0, delta=200.0 * 2e-3)   # le flanc seul, sans le congé
        back = sc.face_at(tri_near(sc, [10.0, 25.0, 5.0]))
        m2 = M.distance(back, flank)                     # deux flancs perpendiculaires : 90°
        self.assertAlmostEqual(m2.angle, 90.0, delta=1e-3)

    def test_ball_split_from_shaft(self):
        m = stl_model(shaft_with_ball(np.random.default_rng(2)))
        sc = mesh_scene(m)
        ball = sc.face_at(tri_near(sc, [50 + 6 * math.sin(0.8), 6 * math.cos(0.8), 0.0])).shape()
        self.assertEqual(ball.kind, 'sphere')
        self.assertAlmostEqual(ball.radius, 6.0, delta=2e-5)
        self.assertTrue(np.allclose(ball.centre, [50, 0, 0], atol=5e-5))
        shaft = sc.face_at(tri_near(sc, [30.0, 0.0, 6.0])).shape()
        self.assertEqual(shaft.kind, 'cylindre')
        self.assertAlmostEqual(shaft.radius, 6.0, delta=2e-5)
        self.assertGreater(abs(float(shaft.axis[0])), 1 - 1e-9)
        self.assertAlmostEqual(shaft.centre[1], 0.0, delta=5e-5)
        from vectordrive.ui import measure3d_mode as MM
        el = sc.face_at(tri_near(sc, [50 + 6 * math.sin(0.8), 6 * math.cos(0.8), 0.0]))
        self.assertIn('face sphérique', MM.element_text(el))
        self.assertIn('Ø 12 mm', MM.element_text(el))
        mm = M.distance(el, M.point([50.0, 0.0, 20.0]))
        self.assertAlmostEqual(mm.centres, 20.0, delta=1e-4)
        self.assertAlmostEqual(mm.distance, 14.0, delta=0.01)

    def test_oblique_pin_axis(self):
        """Le biais du corpus : cylindre r 3 d'axe (1, 1, 1), base (0, 40, 0), 15 mm — sur un maillage."""
        k = np.ones(3) / math.sqrt(3)
        u = np.cross(k, [1.0, 0, 0])
        u /= np.linalg.norm(u)
        v = np.cross(k, u)

        def F(U, V):
            a = U * 2 * math.pi
            return (np.array([0.0, 40.0, 0.0]) + 3.0 * (np.cos(a)[..., None] * u + np.sin(a)[..., None] * v)
                    + (V * 15.0)[..., None] * k)
        m = stl_model(_grid(F, 80, 20, np.random.default_rng(3)))
        sc = mesh_scene(m)
        sh = sc.face_at(0).shape()
        self.assertEqual(sh.kind, 'cylindre')
        self.assertAlmostEqual(sh.radius, 3.0, delta=2e-5)
        self.assertGreater(abs(float(sh.axis @ k)), 1 - 1e-8)
        self.assertTrue(np.allclose(sh.centre, np.array([0.0, 40.0, 0.0]) + 7.5 * k, atol=1e-4))

    def test_round_edge_centres_of_a_mesh(self):
        """Les bords d'un trou de la plaque (r 3,3 en (30, 17,5)) sur un STL : leurs centres sont des points à viser
        (avant : aucun, le cercle par trois points ne passait pas les sommets arrondis au µm)."""
        m = stl_model(pin(np.random.default_rng(4)))
        sc = mesh_scene(m)
        cen = np.array([e.pts[0] for e in sc.point_els if e.what == 'centre'])
        self.assertEqual(len(cen), 2)
        for z in (0.0, 10.0):
            self.assertLess(float(np.linalg.norm(cen - [30.0, 17.5, z], axis=1).min()), 2e-4)
        cap = sc.face_at(tri_near(sc, [30.0, 17.5, 10.0]))   # le disque du dessus : son bord est fait de cordes
        disc = math.pi * 3.3 ** 2
        self.assertEqual(cap.shape().kind, 'plan')
        self.assertGreater(disc - cap.area(), 0.02)      # le polygone inscrit (96 côtés)
        self.assertAlmostEqual(cap.shape().true_area, disc, delta=2e-4)
        side = sc.face_at(tri_near(sc, [30.0 + 3.3, 17.5, 5.0])).shape()
        self.assertAlmostEqual(side.true_area, 2 * math.pi * 3.3 * 10.0, delta=2e-4)

    def test_sliver_triangles_join_a_face(self):
        """Des triangles aplatis (pôle d'une sphère d'un STL) ne font plus chacun leur face."""
        tris = pin(np.random.default_rng(5))
        p, q = tris[0][0], tris[0][1]
        mid = (p + q) * 0.5
        slivers = [[p, mid + [0, 0, 1e-6], q], [p, mid + [1e-6, 0, 0], mid], [mid, q, mid + [0, 1e-6, 0]]]
        m = stl_model(np.concatenate([tris, np.asarray(slivers)]))
        self.assertEqual(m.face_count(), 3)              # le côté et les deux disques
        # jamais deux faces réunies : un triangle aplati le long d'une arête vive (dessus et flanc d'une boîte), près
        # de l'origine comme à 1000 mm (coordonnées machine)
        from vectordrive.core import faces3d
        for corner, eps in (((0, 0, 0), 1e-3), ((0, 0, 0), 3e-3), ((1000, 1000, 0), 5e-3), ((1000, 1000, 0), 1e-2)):
            x, y, z = corner
            fo = faces3d.segment(box(x, y, z, x + 100, y + 100, z + 300, eps))
            self.assertEqual(len(np.unique(fo)), 6, (corner, eps))


class Robustness(unittest.TestCase):
    """Ce que la reconnaissance ne doit pas dire : une sphère sur un cône, un cylindre sur une tôle qu'il ne porte
    pas ; et un temps borné au survol d'une grande face."""

    def test_cone_and_torus_bands_are_not_spheres(self):
        """Deux cercles parallèles sont toujours sur une sphère : un chanfrein, une fraisure, une bande de tore n'en
        sont pas une (avant : sphère r 7,81, r 7,11…) ; la nature « cône » d'un STEP non plus."""
        from vectordrive.core import shape3d
        bands = {'chanfrein 1 x 45°': rev([(5.0, 10.0), (6.0, 11.0)]),
                 'fraisure 90°': rev([(3.3, 0.0), (6.3, 3.0)]),
                 'tore, une bande': rev([(10.0, -2.0), (12.0, 0.0)])}
        for name, T in bands.items():
            self.assertNotEqual(shape3d.classify(T).kind, 'sphere', name)
            self.assertEqual(shape3d.from_kind(T, {'genre': 'cone', 'axe': [0, 0, 1], 'centre': [0, 0, 0]}).kind,
                             'surface', name)
            self.assertNotIn('sphere', [s.kind for s in shape3d.patches(T)[1]], name)
        a = M.face(bands['fraisure 90°'], 'face', ('face', 0))
        b = M.face(bands['fraisure 90°'] + [40.0, 0, 0], 'face', ('face', 1))
        m = M.distance(a, b)
        self.assertIsNone(m.centres)                      # pas d'« entre centres » de fausses sphères
        self.assertFalse(m.true_surface)
        # une vraie calotte reste une sphère (plusieurs rangées : des sommets intérieurs)
        cap = rev([(10 * math.sin(v), 10 * math.cos(v)) for v in np.linspace(1e-3, math.radians(20), 7)])
        sh = shape3d.classify(cap)
        self.assertEqual(sh.kind, 'sphere')
        self.assertAlmostEqual(sh.radius, 10.0, delta=1e-4)

    def test_tolerance_follows_radius_not_length_nor_orientation(self):
        """Un pion r 0,5 × 200 légèrement conique (r 0,5 à 0,52) n'est pas un cylindre (avant : tolérance 0,04 mm,
        tirée de sa longueur) ; la tolérance ne change pas quand on tourne les points."""
        from vectordrive.core import shape3d
        T = rev([(0.5 + 0.02 * k / 50, 4.0 * k) for k in range(51)], nseg=32)
        self.assertNotEqual(shape3d.classify(T).kind, 'cylindre')
        straight = rev([(0.5, 4.0 * k) for k in range(51)], nseg=32)
        sh = shape3d.classify(straight)
        self.assertEqual(sh.kind, 'cylindre')
        self.assertAlmostEqual(sh.radius, 0.5, delta=1e-5)
        P = np.random.default_rng(8).uniform(-30, 30, (200, 3)) * [1.0, 0.2, 0.1]
        a = math.radians(37.0)
        R = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1.0]])
        self.assertAlmostEqual(shape3d._tol(P, None), shape3d._tol(P @ R.T, None), delta=1e-12)

    def test_leftovers_never_take_a_wrong_shape(self):
        """Tôle de 70 congés tangents (plus que `MAX_PATCHES`) : chaque morceau reconnu porte tous ses sommets, le
        reste est surface libre ; la mesure à 1 mm au-dessus de chaque congé donne 1 mm (avant : 8,8 mm « sur les
        surfaces vraies »)."""
        from vectordrive.core import shape3d
        T = waves(70, 16, 2)
        label, shapes = shape3d.patches(T)
        self.assertIn('cylindre', [s.kind for s in shapes])
        for k, sh in enumerate(shapes):
            if sh.kind == 'cylindre':                     # chaque sommet du morceau sur son cylindre
                w = T[label == k].reshape(-1, 3) - sh.centre
                gap = np.abs(np.linalg.norm(w - np.outer(w @ sh.axis, sh.axis), axis=1) - sh.radius).max()
                self.assertLess(float(gap), 1e-3, sh.describe())
            if sh.kind == 'cylindre':
                self.assertAlmostEqual(sh.radius, 5.0, delta=1e-3)
        fo = np.zeros(len(T), dtype=np.int64)
        sc = M.Scene.from_model(T, fo, np.zeros((0, 2, 3)), ratio=M.LEN_RATIO)
        N = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        N /= np.linalg.norm(N, axis=1)[:, None]
        for i in range(0, len(T), 64):                    # un triangle sur 64 : toute la tôle
            p = T[i].mean(axis=0) + N[i]
            m = M.distance(sc.face_at(i), M.point(p))
            self.assertAlmostEqual(m.distance, 1.0, delta=0.05, msg=i)

    def test_big_faces_in_bounded_time(self):
        """Survol d'une grande face : relief lisse de 288 800 triangles en une face (avant : classify sur toute la
        face, 3 s), tôle de 19 840 triangles et 20 congés (avant : jusqu'à 5 s) — rendu en temps borné."""
        import time
        n = 380
        x = np.linspace(0, 200, n + 1)
        X, Y = np.meshgrid(x, x, indexing='ij')
        P = np.stack([X, Y, 3 * np.sin(X / 17.0) * np.cos(Y / 23.0)], -1)
        a, b, c, d = P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]
        T = single(np.concatenate([np.stack([a, b, c], -2).reshape(-1, 3, 3),
                                   np.stack([a, c, d], -2).reshape(-1, 3, 3)]))
        sc = M.Scene.from_model(T, np.zeros(len(T), dtype=np.int64), np.zeros((0, 2, 3)), ratio=M.LEN_RATIO)
        t0 = time.perf_counter()
        el = sc.face_at(len(T) // 2)
        kind = el.shape().kind
        self.assertLess(time.perf_counter() - t0, 1.5)
        self.assertEqual(kind, 'surface')
        W = waves(20, 16, 31)
        self.assertLessEqual(len(W), 20_000)
        sc = M.Scene.from_model(W, np.zeros(len(W), dtype=np.int64), np.zeros((0, 2, 3)), ratio=M.LEN_RATIO)
        t0 = time.perf_counter()
        sc.face_at(len(W) // 2).shape()
        self.assertLess(time.perf_counter() - t0, 1.5)


if __name__ == '__main__':
    unittest.main()
