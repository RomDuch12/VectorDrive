"""Round rcone (demande du 14/12 : « Utilise solidcraft pour improve 3d ») : cônes et tores dans la mesure 3D — le
sommet, l'axe et le demi-angle d'un cône, le centre, l'axe, le grand et le petit rayon d'un tore, lus dans le STEP
(`tests/sc3d/formes.step`, fait par SolidCraft : pointe de cône, calotte, tore) ou ajustés sur un maillage (STL écrit
puis relu : simple précision), normales contrôlées, en temps borné ; écrits dans le volet de la mesure."""
import math
import os
import pathlib
import tempfile
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcone.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402

from vectordrive.core import measure3d as M  # noqa: E402
from vectordrive.io import model3d  # noqa: E402

DATA = pathlib.Path(__file__).resolve().parent / 'sc3d'                 # posé par le round 1353


def _frame(a):
    a = np.asarray(a, dtype=np.float64) / np.linalg.norm(a)
    u = np.cross(a, [1.0, 0, 0] if abs(a[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    return a, u, np.cross(a, u)


def _grid(F, nu, nv, rng, jitter=0.2):
    """Triangles d'une surface paramétrée F(U, V) (U, V dans [0, 1]) : grille nu × nv, points intérieurs décalés au
    hasard (sommets toujours sur la surface), triangles tous dans le même sens, sans triangle d'aire nulle."""
    U, V = np.meshgrid(np.linspace(0.0, 1.0, nu + 1), np.linspace(0.0, 1.0, nv + 1), indexing='ij')
    inner = (U > 0) & (U < 1) & (V > 0) & (V < 1)
    U = U + np.where(inner, rng.uniform(-jitter, jitter, U.shape) / nu, 0.0)
    V = V + np.where(inner, rng.uniform(-jitter, jitter, V.shape) / nv, 0.0)
    P = F(U, V)
    a, b, c, d = P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]
    flip = rng.random(a.shape[:2]) < 0.5
    t1 = np.where(flip[..., None, None], np.stack([a, b, d], axis=2), np.stack([a, b, c], axis=2))
    t2 = np.where(flip[..., None, None], np.stack([b, c, d], axis=2), np.stack([a, c, d], axis=2))
    T = np.concatenate([t1.reshape(-1, 3, 3), t2.reshape(-1, 3, 3)])
    area = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1)
    return T[area > 1e-12]


def cone_mesh(apex, axis, half, z0, z1, nu, nv, rng, jitter=0.2):
    """Cône de sommet `apex`, d'axe `axis` (vers l'ouverture), demi-angle `half`, de la cote z0 à z1 le long de l'axe
    (z0 = 0 : la pointe), tour complet."""
    a, u, v = _frame(axis)

    def F(U, V):
        th, z = U * 2 * math.pi, z0 + (z1 - z0) * V
        rho = z * math.tan(half)
        return (np.asarray(apex, float) + z[..., None] * a + (rho * np.cos(th))[..., None] * u
                + (rho * np.sin(th))[..., None] * v)
    return _grid(F, nu, nv, rng, jitter)


def torus_mesh(centre, axis, R, r, t0, t1, p0, p1, nu, nv, rng, jitter=0.2):
    """Tore de centre `centre`, d'axe `axis`, grand rayon R, petit r ; θ de t0 à t1 autour de l'axe, φ de p0 à p1
    autour du tube (φ = 0 : l'extérieur, π/2 : le dessus)."""
    a, u, v = _frame(axis)

    def F(U, V):
        th, ph = t0 + (t1 - t0) * U, p0 + (p1 - p0) * V
        rho = R + r * np.cos(ph)
        return (np.asarray(centre, float) + (rho * np.cos(th))[..., None] * u + (rho * np.sin(th))[..., None] * v
                + (r * np.sin(ph))[..., None] * a)
    return _grid(F, nu, nv, rng, jitter)


def single(T):
    """Des triangles en simple précision (comme relus d'un STL)."""
    return np.asarray(T, dtype=np.float64).astype(np.float32).astype(np.float64)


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


def boss_with_fillet(rng):
    """Un bossage r 20 de hauteur 8, son bord du dessus arrondi d'un congé r 2 : flanc cylindrique (z 0 à 6), congé
    torique (R 18, r 2, centre (0, 0, 6)), dessus plan (r ≤ 18, z 8) — raccords tangents : une seule face lisse pour un
    maillage."""
    def side(U, V):
        th = U * 2 * math.pi
        return np.stack([20 * np.cos(th), 20 * np.sin(th), 6.0 * V], axis=-1)

    def top(U, V):
        th, rho = U * 2 * math.pi, 18.0 * (1 - V) + 0.5 * V
        return np.stack([rho * np.cos(th), rho * np.sin(th), np.full_like(th, 8.0)], axis=-1)
    fil = torus_mesh([0, 0, 6], [0, 0, 1], 18.0, 2.0, 0, 2 * math.pi, 0, math.pi / 2, 128, 8, rng)
    return np.concatenate([_grid(side, 128, 12, rng), fil, _grid(top, 128, 20, rng)])


HOVER_RATIO = 15.0                  # survol / référence ; mesuré seul : 7,2-7,5 après la relecture, 29-51 avant


def _reference(T):
    """Calcul fixe sur tous les sommets et triangles d'une face (aires, angles, rayons) : l'étalon du temps."""
    E = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    return float(np.linalg.norm(E, axis=1).sum() + np.arctan2(T[..., 1], T[..., 0]).sum()
                 + np.hypot(T[..., 0], T[..., 1]).sum())


def hover_ratio(T, rounds=3):
    """Temps du premier survol (`face_at(0).shape()`, scène neuve) divisé par celui de `_reference` sur la même face,
    les deux mesurés tour à tour, le meilleur de `rounds` : la charge du poste les ralentit ensemble."""
    best_ref = best = math.inf
    sh = None
    for _ in range(rounds):
        t0 = time.perf_counter()
        _reference(T)
        best_ref = min(best_ref, time.perf_counter() - t0)
        sc = M.Scene.from_model(T, np.zeros(len(T), dtype=np.int64), np.zeros((0, 2, 3)), ratio=M.LEN_RATIO)
        t0 = time.perf_counter()
        sh = sc.face_at(0).shape()                                            # le survol de la vue
        best = min(best, time.perf_counter() - t0)
    return best / best_ref, sh


class StepFormes(unittest.TestCase):
    """Les grandeurs du fichier : pointe de cône r 10 × h 20, calotte r 10, tore 10 × 3 de SolidCraft."""

    @classmethod
    def setUpClass(cls):
        m = model3d.load(DATA / 'formes.step')
        cls.sc = M.Scene.from_model(np.asarray(m.triangles, dtype=np.float64), m.face_ids(),
                                    np.asarray(m.segments, dtype=np.float64), kinds=m.face_kinds)
        cls.kinds = m.face_kinds
        first = {}
        for i, f in enumerate(np.asarray(cls.sc.face_of).tolist()):
            first.setdefault(f, i)
        cls.faces = {f: cls.sc.face_at(i) for f, i in first.items()}

    def of(self, kind):
        got = [el for el in self.faces.values() if el.shape().kind == kind]
        self.assertEqual(len(got), 1, kind)
        return got[0]

    def test_reader_gives_cone_and_torus_sizes(self):
        cone = [k for k in self.kinds if k.get('genre') == 'cone'][0]
        tore = [k for k in self.kinds if k.get('genre') == 'tore'][0]
        self.assertAlmostEqual(cone['pente'], 0.5, delta=1e-12)               # tan(0,463647609 rad)
        self.assertAlmostEqual(cone['rayon_centre'], 0.0, delta=1e-12)
        self.assertEqual((tore['grand_rayon'], tore['petit_rayon']), (10.0, 3.0))

    def test_cone_apex_axis_half_angle(self):
        sh = self.of('cone').shape()
        self.assertTrue(sh.exact)
        self.assertTrue(np.allclose(sh.apex, [0, 0, 20], atol=1e-9))
        self.assertTrue(np.allclose(sh.axis, [0, 0, -1], atol=1e-12))          # du sommet vers l'ouverture
        self.assertAlmostEqual(math.degrees(sh.half_angle), math.degrees(math.atan(0.5)), delta=1e-9)
        self.assertAlmostEqual(sh.extra['r_max'], 10.0, delta=1e-6)
        self.assertAlmostEqual(sh.length, 20.0, delta=1e-6)
        self.assertLess(sh.extra['r_min'], 1e-6)
        exact = math.pi * 10 * math.hypot(10, 20)                               # π r l
        # le maillage du lecteur a des sommets sur les cordes du bord (ρ 9,9635 au lieu de 10) : l'aire vraie s'en
        # ressent (702,206) mais reste 5 fois plus près que celle des facettes (701,076)
        self.assertAlmostEqual(sh.true_area, exact, delta=exact * 5e-4)
        self.assertLess(abs(sh.true_area - exact) * 4, exact - self.of('cone').area())

    def test_torus_centre_axis_radii(self):
        sh = self.of('tore').shape()
        self.assertTrue(np.allclose(sh.centre, [80, 0, 0], atol=1e-9))
        self.assertGreater(abs(float(sh.axis[2])), 1 - 1e-12)
        self.assertEqual((sh.radius, sh.minor), (10.0, 3.0))
        exact = 4 * math.pi ** 2 * 10 * 3
        self.assertAlmostEqual(sh.true_area, exact, delta=exact * 2e-3)        # cos φ par les milieux des côtés
        self.assertLess(abs(sh.true_area - exact), abs(self.of('tore').area() - exact) / 3)

    def test_measure_panel_text(self):
        from vectordrive.ui import measure3d_mode as MM
        t = MM.element_text(self.of('cone'))
        self.assertIn('face conique', t)
        self.assertIn('sommet (0 ; 0 ; 20)', t)
        self.assertIn('demi-angle 26,5651°', t)
        self.assertIn('angle au sommet 53,1301°', t)
        self.assertIn('Ø 0 à 20 mm', t)
        t = MM.element_text(self.of('tore'))
        self.assertIn('face torique', t)
        self.assertIn('centre (80 ; 0 ; 0)', t)
        self.assertIn('grand rayon 10 mm, petit rayon 3 mm (Ø 6)', t)
        self.assertIn('face sphérique', MM.element_text(self.of('sphere')))      # la calotte reste une sphère

    def test_axis_supports_between_cone_and_torus(self):
        m = M.distance(self.of('cone'), self.of('tore'))
        self.assertEqual(tuple(m.supports), ('axe', 'axe'))
        self.assertTrue(m.parallel)
        self.assertAlmostEqual(m.gap, 80.0, delta=1e-9)                        # entre les deux axes
        self.assertFalse(m.true_surface)                                       # distance des facettes, comme avant

    def test_placed_body_keeps_cone_sizes(self):
        """Corps tourné de 37° autour de X dans la vue : sommet et axe tournés, demi-angle gardé."""
        from vectordrive.core import shape3d
        a = math.radians(37)
        R = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
        t = np.array([5.0, -3.0, 2.0])
        k = [kk for kk in self.kinds if kk.get('genre') == 'cone'][0]
        f = self.kinds.index(k)
        placed = shape3d.placed_kinds([k], [0], {0: (R, t)})[0]
        tris = self.sc.tris[self.sc.face_of == f] @ R.T + t
        sh = shape3d.from_kind(tris, placed)
        self.assertTrue(np.allclose(sh.apex, R @ [0, 0, 20] + t, atol=1e-9))
        self.assertTrue(np.allclose(sh.axis, R @ [0, 0, -1], atol=1e-12))
        self.assertAlmostEqual(sh.half_angle, math.atan(0.5), delta=1e-12)


#: `tests/sc3d/cones.step`, fait par SolidCraft pour ce round (session sans fenêtre) : plaque 80 × 50 × 10, bossage
#: r 12 h 10 au bord du dessus arrondi d'un congé r 2, fraisure à 90° (Ø 12) sur un trou Ø 6 en (40, 0), tronc de cône
#: r 8 → r 4 sur 6 mm en (-10, -15) qui mord sur le bossage ; ses faces selon `body_topology` (noyau de SolidCraft)
SC_CONES = {
    'conge': ([0.20497198951066536, -11.553874601200945, 19.256909100548967], 'tore',
              dict(centre=[0, 0, 18.000000000000004], axis=[0, 0, 1], major=9.999999999999996, minor=2.0,
                   area=222.5248292505055)),
    'fraisure': ([43.53577890176224, -4.350837078129314, 9.606381696118442], 'cone',
                 dict(apex=[40.0, 0.0, 4.0], axis=[0, 0, 1], half=44.99999999999999, area=119.95783933027509)),
    'tronc': ([-3.962083895873736, -16.73897963410485, 12.5749757369717], 'cone',
              dict(apex=[-10.0, -15.0, 22.0], axis=[0, 0, -1], half=33.690067525979785, area=251.58794575826226)),
}


class SolidCraftPiece(unittest.TestCase):
    """Les cônes et le tore d'une pièce de SolidCraft, lus dans son STEP, contre ses mesures exactes."""

    @classmethod
    def setUpClass(cls):
        m = model3d.load(DATA / 'cones.step')
        cls.sc = M.Scene.from_model(np.asarray(m.triangles, dtype=np.float64), m.face_ids(),
                                    np.asarray(m.segments, dtype=np.float64), kinds=m.face_kinds)

    def at(self, p):
        return self.sc.face_at(tri_near(self.sc, p))

    def test_faces_match_body_topology(self):
        for name, (p, kind, ref) in SC_CONES.items():
            el = self.at(p)
            sh = el.shape()
            self.assertEqual(sh.kind, kind, name)
            self.assertTrue(sh.exact, name)
            dot = float(sh.axis @ ref['axis'])                                  # un cône : du sommet vers l'ouverture
            self.assertGreater(dot if kind == 'cone' else abs(dot), 1 - 1e-12, name)
            if kind == 'tore':
                self.assertTrue(np.allclose(sh.centre, ref['centre'], atol=1e-9), name)
                self.assertAlmostEqual(sh.radius, ref['major'], delta=1e-9)
                self.assertAlmostEqual(sh.minor, ref['minor'], delta=1e-9)
            else:
                self.assertTrue(np.allclose(sh.apex, ref['apex'], atol=1e-9), name)
                self.assertAlmostEqual(math.degrees(sh.half_angle), ref['half'], delta=1e-9)
            # l'aire vraie plus près de SolidCraft que celle des facettes (le maillage du lecteur a des sommets sur
            # les cordes des bords ; écart relatif mesuré : congé 5,0e-3 → 3,5e-3, fraisure 3,5e-3 → 1,1e-3, tronc
            # 1,7e-3 → 2,6e-4)
            self.assertLessEqual(abs(sh.true_area - ref['area']), abs(el.area() - ref['area']) + 1e-9, name)

    def test_countersink_coaxial_with_hole(self):
        m = M.distance(self.at(SC_CONES['fraisure'][0]), self.at([42.69356, 1.32088, 6.59812]))
        self.assertEqual(tuple(m.supports), ('axe', 'axe'))
        self.assertAlmostEqual(m.gap, 0.0, delta=1e-9)
        m = M.distance(self.at(SC_CONES['conge'][0]), self.at(SC_CONES['tronc'][0]))
        self.assertAlmostEqual(m.gap, math.hypot(10, 15), delta=1e-9)           # entre l'axe du bossage et du tronc


class MeshCones(unittest.TestCase):
    """Cônes et tores sur un maillage sans natures (sommets semés sur la surface, simple précision)."""

    def check_cone(self, sh, apex, axis, half, tol=1e-4):
        self.assertEqual(sh.kind, 'cone')
        a = np.asarray(axis, float) / np.linalg.norm(axis)
        self.assertGreater(float(sh.axis @ a), 1 - 1e-8)
        self.assertLess(float(np.linalg.norm(sh.apex - apex)), tol)
        self.assertAlmostEqual(math.degrees(sh.half_angle), math.degrees(half), delta=1e-4)

    def test_pointed_cone_like_solidcraft(self):
        """La pointe de cône de formes.step (r 10, h 20, axe -Z), maillée fin et relue en STL."""
        rng = np.random.default_rng(1)
        m = stl_model(cone_mesh([0, 0, 20], [0, 0, -1], math.atan(0.5), 0.0, 20.0, 96, 24, rng))
        sh = mesh_scene(m).face_at(0).shape()
        self.check_cone(sh, [0, 0, 20], [0, 0, -1], math.atan(0.5))
        self.assertAlmostEqual(sh.extra['r_max'], 10.0, delta=1e-4)
        exact = math.pi * 10 * math.hypot(10, 20)
        self.assertAlmostEqual(sh.true_area, exact, delta=exact * 1e-4)

    def test_countersink_and_chamfer(self):
        """Une fraisure à 90° (Ø 6,6 à 12,6) et un chanfrein 1 × 45° d'une seule rangée de triangles (avant :
        surface libre)."""
        rng = np.random.default_rng(2)
        sh = M.face(single(cone_mesh([0, 0, -3.3], [0, 0, 1], math.radians(45), 3.3, 6.3, 64, 6, rng))).shape()
        self.check_cone(sh, [0, 0, -3.3], [0, 0, 1], math.radians(45))
        self.assertAlmostEqual(2 * sh.extra['r_min'], 6.6, delta=1e-4)
        self.assertAlmostEqual(2 * sh.extra['r_max'], 12.6, delta=1e-4)
        band = single(cone_mesh([0, 0, 5], [0, 0, 1], math.radians(45), 5.0, 6.0, 64, 1, rng, jitter=0.0))
        self.check_cone(M.face(band).shape(), [0, 0, 5], [0, 0, 1], math.radians(45))

    def test_oblique_cone(self):
        rng = np.random.default_rng(3)
        apex, axis = np.array([10.0, 20.0, 30.0]), np.array([1.0, 1.0, 1.0])
        m = stl_model(cone_mesh(apex, axis, math.radians(10), 20.0, 60.0, 72, 30, rng))
        self.check_cone(mesh_scene(m).face_at(0).shape(), apex, axis, math.radians(10), tol=2e-3)

    def test_full_torus(self):
        rng = np.random.default_rng(4)
        m = stl_model(torus_mesh([80, 0, 0], [0, 0, 1], 10, 3, 0, 2 * math.pi, 0, 2 * math.pi, 96, 32, rng))
        sh = mesh_scene(m).face_at(0).shape()
        self.assertEqual(sh.kind, 'tore')
        self.assertTrue(np.allclose(sh.centre, [80, 0, 0], atol=1e-4))
        self.assertGreater(abs(float(sh.axis[2])), 1 - 1e-8)
        self.assertAlmostEqual(sh.radius, 10.0, delta=1e-4)
        self.assertAlmostEqual(sh.minor, 3.0, delta=1e-4)
        exact = 4 * math.pi ** 2 * 30
        self.assertAlmostEqual(sh.true_area, exact, delta=exact * 1e-4)

    def test_oblique_torus_quarter(self):
        rng = np.random.default_rng(5)
        c, a = np.array([5.0, 5.0, 5.0]), np.array([1.0, 2.0, 3.0])
        sh = M.face(single(torus_mesh(c, a, 25, 4, 0, math.pi / 2, -1.0, 1.0, 48, 12, rng))).shape()
        self.assertEqual(sh.kind, 'tore')
        self.assertLess(float(np.linalg.norm(sh.centre - c)), 1e-3)
        self.assertGreater(abs(float(sh.axis @ a)) / np.linalg.norm(a), 1 - 1e-7)
        self.assertAlmostEqual(sh.radius, 25.0, delta=1e-3)
        self.assertAlmostEqual(sh.minor, 4.0, delta=1e-4)

    def test_fillet_torus_split_from_boss(self):
        """Le congé r 2 du bord d'un bossage r 20 : un clic sur le congé le désigne seul, tore R 18 × r 2 ; le flanc
        reste un cylindre r 20, le dessus un plan."""
        m = stl_model(boss_with_fillet(np.random.default_rng(6)))
        self.assertEqual(m.face_count(), 1)                                    # raccords tangents : une face lisse
        sc = mesh_scene(m)
        a = math.radians(30)
        fil = sc.face_at(tri_near(sc, [(18 + 2 * math.cos(0.7)) * math.cos(a), (18 + 2 * math.cos(0.7)) * math.sin(a),
                                       6 + 2 * math.sin(0.7)])).shape()
        self.assertEqual(fil.kind, 'tore')
        self.assertAlmostEqual(fil.radius, 18.0, delta=1e-3)
        self.assertAlmostEqual(fil.minor, 2.0, delta=1e-3)
        self.assertTrue(np.allclose(fil.centre, [0, 0, 6], atol=1e-3))
        side = sc.face_at(tri_near(sc, [20.0, 0.0, 3.0])).shape()
        self.assertEqual(side.kind, 'cylindre')
        self.assertAlmostEqual(side.radius, 20.0, delta=1e-4)
        self.assertEqual(sc.face_at(tri_near(sc, [5.0, 5.0, 8.0])).shape().kind, 'plan')
        m2 = M.distance(sc.face_at(tri_near(sc, [20.0, 0.0, 3.0])), sc.face_at(tri_near(sc, [0, 19.0, 7.5])))
        self.assertEqual(tuple(m2.supports), ('axe', 'axe'))                  # coaxiaux : entraxe nul
        self.assertAlmostEqual(m2.gap, 0.0, delta=1e-3)

    def test_countersink_coaxial_with_its_hole(self):
        """Une fraisure et le trou qu'elle prolonge : axes parallèles, entraxe nul (le perçage est centré)."""
        rng = np.random.default_rng(7)
        cs = M.face(single(cone_mesh([0, 0, -3.3], [0, 0, 1], math.radians(45), 3.3, 6.3, 64, 6, rng)))

        def hole(U, V):
            th = U * 2 * math.pi
            return np.stack([3.3 * np.cos(th), 3.3 * np.sin(th), -10.0 * V], axis=-1)
        h = M.face(single(_grid(hole, 64, 10, rng)))
        m = M.distance(cs, h)
        self.assertEqual(tuple(m.supports), ('axe', 'axe'))
        self.assertTrue(m.parallel)
        self.assertAlmostEqual(m.gap, 0.0, delta=1e-4)


class Robustness(unittest.TestCase):
    """Ce que la reconnaissance ne doit pas dire, et en combien de temps."""

    def test_other_shapes_unchanged(self):
        """Un cylindre, une calotte restent ce qu'ils sont ; une bosse quelconque reste surface libre."""
        from vectordrive.core import shape3d
        rng = np.random.default_rng(8)

        def cyl(U, V):
            th = U * 2 * math.pi
            return np.stack([4 * np.cos(th), 4 * np.sin(th), 12 * V], axis=-1)

        def cap(U, V):
            th, ph = U * 2 * math.pi, 0.05 + V * 0.6
            return np.stack([10 * np.sin(ph) * np.cos(th), 10 * np.sin(ph) * np.sin(th), 10 * np.cos(ph)], axis=-1)

        def bump(U, V):
            x, y = U * 20 - 10, V * 20 - 10
            return np.stack([x, y, 3 * np.exp(-(x * x + 2 * y * y) / 30) + 0.05 * x * y], axis=-1)
        self.assertEqual(shape3d.classify(single(_grid(cyl, 64, 12, rng))).kind, 'cylindre')
        self.assertEqual(shape3d.classify(single(_grid(cap, 64, 12, rng, jitter=0.0))).kind, 'sphere')
        # sommets intérieurs semés au hasard : `fit_sphere` la refuse (défaut d'avant ce round, contrôle des
        # normales) ; ici seulement : jamais un cône ni un tore à sa place
        self.assertIn(shape3d.classify(single(_grid(cap, 64, 12, rng))).kind, ('sphere', 'surface'))
        got = shape3d.classify(single(_grid(bump, 40, 40, rng)))
        self.assertEqual(got.kind, 'surface')

    def test_extrusions_are_neither_cones_nor_tori(self):
        """Une tôle ondulée (extrusion : ses normales ne rencontrent aucun axe) et une ellipse extrudée ne sont ni des
        cônes ni des tores ; une sphère aplatie (ellipsoïde) non plus."""
        from vectordrive.core import shape3d
        rng = np.random.default_rng(9)

        def wave(U, V):
            x = U * 60
            return np.stack([x, V * 30, 3 * np.sin(x / 5)], axis=-1)

        def ellipse(U, V):
            th = U * 2 * math.pi
            return np.stack([8 * np.cos(th), 5 * np.sin(th), 10 * V], axis=-1)

        def ellipsoid(U, V):
            th, ph = U * 2 * math.pi, 0.3 + V * 1.2
            return np.stack([10 * np.sin(ph) * np.cos(th), 10 * np.sin(ph) * np.sin(th), 6 * np.cos(ph)], axis=-1)
        for name, F in (('vague', wave), ('ellipse', ellipse), ('ellipsoïde', ellipsoid)):
            self.assertNotIn(shape3d.classify(single(_grid(F, 60, 20, rng))).kind, ('cone', 'tore'), name)

    def test_big_faces_in_bounded_time(self):
        """Un tore et un cône de 280 000 triangles (sous `MAX_CLASSIFY`) : le premier survol ne coûte que quelques
        passes de calcul sur la face (la forme de l'échantillon vérifiée sur tous les sommets). Borne relative à un
        calcul de référence fixe sur la même face, mesuré dans l'essai : tenue sous charge (essais en parallèle) ;
        avant la relecture, le rapport était 4 à 7 fois plus grand."""
        rng = np.random.default_rng(10)
        faces = {'tore': single(torus_mesh([0, 0, 0], [0, 0, 1], 40, 8, 0, 2 * math.pi, 0, 2 * math.pi, 560, 250,
                                           rng)),
                 'cone': single(cone_mesh([0, 0, 0], [0, 0, 1], math.radians(30), 5, 60, 700, 200, rng))}
        for kind, T in faces.items():
            self.assertGreater(len(T), 270_000)
            ratio, sh = hover_ratio(T)
            self.assertEqual(sh.kind, kind)
            self.assertLess(ratio, HOVER_RATIO, kind)
        self.assertAlmostEqual(sh.half_angle, math.radians(30), delta=1e-6)

    def test_no_false_cone_or_torus_on_other_revolutions(self):
        """Un dôme elliptique 10 × 6 et un tube de section elliptique 3 × 2 tourné à R 20 (joint ovale) : jamais un
        morceau conique ou torique, sur plusieurs maillages (avant la relecture : des morceaux « tore R 20,27 r 3,41 »
        sur 11 maillages sur 12, à 0,01-0,02 mm de leurs sommets)."""
        from vectordrive.core import shape3d

        def dome(U, V):
            th, ph = U * 2 * math.pi, 0.3 + V * 1.2
            return np.stack([10 * np.sin(ph) * np.cos(th), 10 * np.sin(ph) * np.sin(th), 6 * np.cos(ph)], axis=-1)

        def oval(U, V):
            th, ph = U * 2 * math.pi, -1.2 + V * 2.4
            rho = 20 + 3 * np.cos(ph)
            return np.stack([rho * np.cos(th), rho * np.sin(th), 2 * np.sin(ph)], axis=-1)
        for name, F, nu, nv in (('dôme', dome, 96, 40), ('tube ovale', oval, 128, 32)):
            for seed in range(6):
                T = single(_grid(F, nu, nv, np.random.default_rng(seed)))
                kinds = [s.kind for s in shape3d.patches(T)[1]]
                self.assertFalse({'cone', 'tore'} & set(kinds), (name, seed, kinds))

    def test_true_area_ignores_triangle_order(self):
        """L'aire vraie d'un tore et d'un cône ne dépend pas du sens des triangles (la moitié retournés)."""
        from vectordrive.core import shape3d
        rng = np.random.default_rng(11)
        tor = torus_mesh([0, 0, 0], [0, 0, 1], 10, 3, 0, 2 * math.pi, 0, 2 * math.pi, 96, 32, rng)
        con = cone_mesh([0, 0, 0], [0, 0, 1], math.radians(3), 0.0, 60.0, 64, 20, rng)
        for T, area in ((tor, lambda X: shape3d._torus_area(X, np.zeros(3), np.array([0, 0, 1.0]), 10, 3)),
                        (con, lambda X: shape3d._cone_area(X, np.zeros(3), np.array([0, 0, 1.0]), math.radians(3)))):
            flip = T.copy()
            flip[::2] = flip[::2][:, [0, 2, 1]]
            self.assertAlmostEqual(area(flip), area(T), delta=area(T) * 1e-12)
        self.assertAlmostEqual(shape3d._torus_area(tor, np.zeros(3), np.array([0, 0, 1.0]), 10, 3),
                               4 * math.pi ** 2 * 30, delta=1e-3)

    def test_single_row_said_in_panel(self):
        """Une seule rangée de facettes entre deux cercles : le volet le dit (un chanfrein, mais aussi un congé ou une
        bande de sphère maillés grossièrement) ; une fraisure de plusieurs rangées, non."""
        from vectordrive.ui import measure3d_mode as MM
        rng = np.random.default_rng(12)
        band = M.face(single(cone_mesh([0, 0, 5], [0, 0, 1], math.radians(45), 5.0, 6.0, 64, 1, rng, jitter=0.0)))
        self.assertIn('une seule rangée de facettes', MM.shape_text(band))
        rows = M.face(single(cone_mesh([0, 0, -3.3], [0, 0, 1], math.radians(45), 3.3, 6.3, 64, 6, rng)))
        self.assertEqual(rows.shape().kind, 'cone')
        self.assertNotIn('rangée', MM.shape_text(rows))

    def test_cone_distance_not_said_true(self):
        """Fraisure et pion : la distance est celle des facettes, jamais dite « prise sur les surfaces vraies »."""
        rng = np.random.default_rng(3)
        cone = M.face(single(cone_mesh([0, 0, -3.3], [0, 0, 1], math.radians(45), 3.3, 6.3, 16, 3, rng)))

        def pin(U, V):
            th = U * 2 * math.pi
            return np.stack([20 + 2 * np.cos(th), 2 * np.sin(th), 1.5 * V], axis=-1)
        cyl = M.face(single(_grid(pin, 16, 3, rng, jitter=0.0)))
        self.assertEqual((cone.shape().kind, cyl.shape().kind), ('cone', 'cylindre'))
        self.assertFalse(M.distance(cone, cyl).true_surface)


if __name__ == '__main__':
    unittest.main()
