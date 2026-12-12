"""Round rface2d (demande du 12/12 : « Fonction de récupération 2D des faces sélectionnées facile et rapide pour obtenir
des calques 2d du fichier 3d en toute fluidité et transparence ») : faces choisies dans la vue 3D → calques 2D, un par
plan commun (ou par face), contour et trous à plat dans le repère de la face, vrais arcs et cercles, en un clic,
annulable, repère dit dans la barre d'état ; 1 000 faces en temps linéaire."""
import math
import os
import pathlib
import tempfile
import time
import unittest
import unittest.mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rface2d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import brep as B  # noqa: E402
from vectordrive.core import faces3d, geom, stepdraw  # noqa: E402
from vectordrive.io.model3d import Model3D  # noqa: E402

try:
    from vectordrive.core import face2d as F
except ImportError:                                      # avant : pas de faces → calques 2D
    F = None

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : aucune commande ne tirait des calques 2D des faces choisies (seule « Surface 2D » : une prise)'


def tris_of(path, thick=10.0, n_arc=64):
    bodies = stepdraw.bodies(path, thick)
    return np.concatenate([B.mesh(b, n_arc=n_arc) for b in bodies])


def model_of(path, thick=10.0, n_arc=64, kinds=None):
    t = tris_of(path, thick, n_arc).astype(np.float32)
    m = Model3D(t, np.zeros((len(t), 3), np.float32), np.zeros((0, 2, 3), np.float32))
    if kinds:
        m.face_ids()
        m.face_kinds = kinds(m)
    return m


def plate(nx, ny, pitch=10.0, r=3.0, corner=0.0, square=False):
    cs = [geom.rect(0, 0, nx * pitch, ny * pitch, corner)]
    for i in range(nx):
        for j in range(ny):
            c = ((i + 0.5) * pitch, (j + 0.5) * pitch)
            cs.append(geom.rect(c[0] - r, c[1] - r, 2 * r, 2 * r) if square else geom.circle(c, r))
    return geom.Path(cs)


def face_with(m, normal, where=lambda c: np.ones(len(c), bool)):
    """Faces dont des triangles ont cette normale (vers le dehors) et passent par `where` (centres)."""
    t = np.asarray(m.triangles, dtype=np.float64)
    n = faces3d.normals(t)
    ok = (n @ np.asarray(normal, dtype=float) > 0.999) & where(t.mean(axis=1))
    return sorted(set(m.face_ids()[ok].tolist()))


def circles(fl):
    out = []
    for p in fl['paths']:
        for c in p.contours:
            ps = [s.circle_params() for s in c.segments if isinstance(s, geom.Conic)]
            if ps and len(ps) == len(c.segments):
                out.append((ps[0][0], ps[0][1]))
    return out


def cylinder_kinds(m, centres, r):
    """Description STEP fabriquée : les parois des trous sont des cylindres (axe Z, centre, rayon)."""
    t = np.asarray(m.triangles, dtype=np.float64)
    fo = m.face_ids()
    kinds = [{} for _ in range(int(fo.max()) + 1)]
    c = t.mean(axis=1)
    for cx, cy in centres:
        near = np.abs(np.hypot(c[:, 0] - cx, c[:, 1] - cy) - r) < 0.05
        for f in set(fo[near].tolist()):
            kinds[f] = {'genre': 'cylindre', 'rayon': float(r), 'axe': [0.0, 0.0, 1.0],
                        'centre': [float(cx), float(cy), 5.0], 'creux': True}
    return kinds


def step_model(path, thick=10.0):
    """La pièce écrite en STEP (core.brep) puis relue par le lecteur : faces décrites, maillées une à une."""
    from vectordrive.io import model3d
    f = pathlib.Path(tempfile.mkdtemp()) / 'piece.step'
    B.write(str(f), stepdraw.bodies(path, thick))
    return model3d.from_step(f)


def top_of(m, sign=1):
    """Faces du dessus (du dessous) de la pièce, quel que soit le sens des triangles."""
    t = np.asarray(m.triangles, dtype=np.float64)
    n = faces3d.normals(t)
    z = float(t[:, :, 2].max() if sign > 0 else t[:, :, 2].min())
    ok = (np.abs(n[:, 2]) > 0.999) & (np.abs(t[:, :, 2].mean(axis=1) - z) < 1e-3)
    return sorted(set(m.face_ids()[ok].tolist()))


def kinds_of(c):
    return ''.join('A' if isinstance(s, geom.Conic) else 'L' for s in c.segments)


def faceted(w, h, r, step):
    """Rectangle w × h à coins de rayon r maillés en pans de `step` degrés (sommets sur les arcs)."""
    k = int(round(90 / step))
    P = []
    for cx, cy, a0 in ((w - r, h - r, 0), (r, h - r, 90), (r, r, 180), (w - r, r, 270)):
        P += [(cx + r * math.cos(math.radians(a0 + 90 * i / k)), cy + r * math.sin(math.radians(a0 + 90 * i / k)))
              for i in range(k + 1)]
    return np.array(P)


def off(P, c):
    """Écart le plus grand (mm) du contour rendu au polygone lu P."""
    q = np.array(c.flatten(1e-4))
    a, b = P, np.roll(P, -1, axis=0)
    ab = b - a
    t = np.clip(((q[:, None, :] - a[None]) * ab[None]).sum(-1) / np.maximum((ab * ab).sum(-1), 1e-300)[None], 0, 1)
    return float(np.min(np.linalg.norm(q[:, None, :] - (a[None] + t[..., None] * ab[None]), axis=-1), axis=1).max())


def wedge():
    """Coin : rampe de (20, y, 0) à (0, y, 10), inclinée de 26,57° (normale vers +X +Z)."""
    A_, B_, C, D = (20, 0, 0), (20, 10, 0), (0, 10, 10), (0, 0, 10)
    O, E = (0, 0, 0), (0, 10, 0)
    t = np.array([[A_, B_, C], [A_, C, D], [O, B_, A_], [O, E, B_], [O, C, E], [O, D, C], [O, A_, D], [E, C, B_]],
                 dtype=np.float32)
    return Model3D(t, np.zeros((len(t), 3), np.float32), np.zeros((0, 2, 3), np.float32))


class Core(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(F, BEFORE)

    def test_top_face_outer_and_holes_true_circles(self):
        centres = [((i + 0.5) * 10, (j + 0.5) * 10) for i in range(3) for j in range(2)]
        m = model_of(plate(3, 2), kinds=lambda m: cylinder_kinds(m, centres, 3.0))
        top = face_with(m, (0, 0, 1), lambda c: np.abs(c[:, 2] - 10) < 1e-4)
        flats, left = F.extract(m, top)
        self.assertEqual((len(flats), left), (1, []))
        fl = flats[0]
        self.assertEqual(F.layer_name(fl), 'Face dessus · Z 10')
        self.assertEqual(F.frame_text(fl), 'x → +X, y → +Y, vue depuis +Z')
        self.assertEqual(len(fl['paths']), 1)                               # une forme : le bord et ses trous
        cs = fl['paths'][0].contours
        self.assertEqual(len(cs), 7)
        self.assertGreater(cs[0].signed_area(), 0)                          # bord : sens trigonométrique
        self.assertTrue(all(c.signed_area() < 0 for c in cs[1:]))          # trous : sens inverse
        x0, y0, x1, y1 = cs[0].bbox()
        self.assertEqual([round(v, 4) for v in (x0, y0, x1, y1)], [0, 0, 30, 20])   # coordonnées de la pièce
        got = sorted((round(c[0], 6), round(c[1], 6), round(r, 12)) for c, r in circles(fl))
        self.assertEqual(got, sorted((cx, cy, 3.0) for cx, cy in centres))  # rayon du fichier exact, centre au
        #                                                                     float32 près (sommets du maillage)

    def test_mesh_circle_without_description(self):
        m = model_of(plate(1, 1))                                           # STL : pas de description
        top = face_with(m, (0, 0, 1), lambda c: np.abs(c[:, 2] - 10) < 1e-4)
        fl = F.extract(m, top)[0][0]
        (c, r), = circles(fl)
        self.assertLess(math.dist(c, (5, 5)), 1e-3)
        self.assertLess(abs(r - 3.0), 1e-3)                                 # le cercle du maillage, à 1 µm près

    def test_exact_arcs_on_rounded_corners(self):
        P = []
        for cx, cy, a0 in ((26, 16, 0), (4, 16, 90), (4, 4, 180), (26, 4, 270)):   # rectangle à coins de rayon 4
            P += [(cx + 4 * math.cos(math.radians(a0 + 90 * k / 12)), cy + 4 * math.sin(math.radians(a0 + 90 * k / 12)))
                  for k in range(13)]
        c = F._contour(np.array(P), True, F.TOL)
        arcs = [s.circle_params() for s in c.segments if isinstance(s, geom.Conic)]
        self.assertEqual(len(arcs), 4)
        for (x, y), r, _a, sw in arcs:
            self.assertAlmostEqual(r, 4.0, 6)                               # recalé sur les sommets : exact
            self.assertAlmostEqual(abs(sw), 90.0, 4)
        self.assertEqual(sum(isinstance(s, geom.Line) for s in c.segments), 4)
        self.assertAlmostEqual(c.signed_area(), 30 * 20 - 4 * (16 - 4 * math.pi), 1)    # aire aplatie au 1/100

    def test_sides_bottom_and_frames(self):
        m = model_of(plate(3, 2))
        faces = sorted(set(m.face_ids().tolist()))
        flats, left = F.extract(m, faces)
        self.assertEqual(len(left), 6)                                      # les parois des trous : tout autour
        by = {F.layer_name(fl): fl for fl in flats}
        self.assertEqual(sorted(by), sorted(['Face dessus · Z 10', 'Face dessous · Z 0', 'Face côté +X · X 30',
                                             'Face côté −X · X 0', 'Face arrière (+Y) · Y 20',
                                             'Face avant (−Y) · Y 0']))
        fl = by['Face côté +X · X 30']
        self.assertEqual(F.frame_text(fl), 'x → +Y, y → +Z, vue depuis +X')
        bb = fl['paths'][0].bbox()
        self.assertEqual([round(v, 4) for v in bb], [0, 0, 20, 10])        # x = Y, y = Z
        fl = by['Face dessous · Z 0']
        self.assertEqual(F.frame_text(fl), 'x → −X, y → +Y, vue depuis −Z')   # retournée de gauche à droite
        self.assertEqual([round(v, 4) for v in fl['paths'][0].bbox()], [-30, 0, 0, 20])
        self.assertEqual(len(circles(fl)), 6)
        fl = by['Face avant (−Y) · Y 0']
        self.assertEqual(F.frame_text(fl), 'x → +X, y → +Z, vue depuis −Y')
        for fl in flats:                                                    # repère direct, vu de l'extérieur
            self.assertTrue(np.allclose(np.cross(fl['u'], fl['v']), fl['n']))

    def test_common_plane_or_one_per_face(self):
        m = model_of(geom.Path([geom.rect(0, 0, 10, 10), geom.rect(20, 0, 10, 10)]))   # deux blocs, même dessus
        top = face_with(m, (0, 0, 1), lambda c: np.abs(c[:, 2] - 10) < 1e-4)
        self.assertEqual(len(top), 2)
        flats, _ = F.extract(m, top)
        self.assertEqual(len(flats), 1)
        self.assertEqual(len(flats[0]['paths']), 2)
        self.assertEqual(F.layer_name(flats[0]), 'Faces dessus ×2 · Z 10')
        self.assertEqual(len(F.extract(m, top, by_plane=False)[0]), 2)

    def test_inclined_and_curved(self):
        m = wedge()
        ramp = face_with(m, (0.4472136, 0, 0.8944272))
        fl, = F.extract(m, ramp)[0]
        self.assertTrue(fl['plane'])
        self.assertEqual(F.layer_name(fl), 'Face inclinée 26,565° · n (0,447 ; 0 ; 0,894) · Z 5')   # angle, hauteur
        self.assertGreater(fl['v'][2], 0)                                   # y vers le haut de la pente
        w, h = (lambda b: (b[2] - b[0], b[3] - b[1]))(fl['paths'][0].bbox())
        self.assertAlmostEqual(w, 10.0, 4)
        self.assertAlmostEqual(h, math.hypot(20, 10), 4)                    # la rampe en vraie grandeur
        m = model_of(geom.Path([geom.rect(0, 0, 20, 10, 5.0)]))            # bout arrondi : demi-cylindres
        faces = sorted(set(m.face_ids().tolist()))
        flats, left = F.extract(m, faces)
        self.assertEqual(len(left), 1)                                     # la paroi : tout autour, laissée
        half = Model3D(*(lambda t: (t, np.zeros((len(t), 3), np.float32), np.zeros((0, 2, 3), np.float32)))(
            np.array([[(math.cos(a), 0, math.sin(a)), (math.cos(b), 0, math.sin(b)), (math.cos(b), 5, math.sin(b))]
                      for a, b in zip(np.linspace(0, math.pi, 13)[:-1], np.linspace(0, math.pi, 13)[1:])] +
                     [[(math.cos(a), 0, math.sin(a)), (math.cos(b), 5, math.sin(b)), (math.cos(a), 5, math.sin(a))]
                      for a, b in zip(np.linspace(0, math.pi, 13)[:-1], np.linspace(0, math.pi, 13)[1:])],
                     dtype=np.float32)))
        half.face_of = np.zeros(len(half.triangles), np.int64)
        fl, = F.extract(half, [0])[0]
        self.assertFalse(fl['plane'])
        self.assertRegex(F.layer_name(fl), r'^Face courbe à plat 0° · n \+Z · Z 0,[0-9]+$')   # angle, hauteur
        self.assertAlmostEqual(fl['flat'], 1.0, 3)                          # demi-tube de rayon 1 : écart 1 mm

    def test_layers_named_unique_free_and_kept(self):
        from vectordrive.core.document import Document
        m = model_of(plate(1, 1))
        top = face_with(m, (0, 0, 1), lambda c: np.abs(c[:, 2] - 10) < 1e-4)
        doc = Document()
        flats, _ = F.extract(m, top)
        L1, = F.add_layers(doc, flats)
        self.assertEqual(doc.active, L1.id)                                 # le calque créé, actif
        L2, = F.add_layers(doc, flats)
        self.assertEqual((L1.name, L2.name), ('Face dessus · Z 10', 'Face dessus · Z 10 (2)'))
        sh = L1.items[0]
        self.assertFalse(sh.locked)                                         # du dessin, pas un guide
        self.assertEqual(L1.extra[F.KEY]['faces'], top)
        self.assertEqual(L1.extra[F.KEY]['n'], [0.0, 0.0, 1.0])

    def test_thousand_faces_linear(self):
        small, big = model_of(plate(5, 5, square=True)), model_of(plate(16, 16, square=True))
        fs, fb = sorted(set(small.face_ids().tolist())), sorted(set(big.face_ids().tolist()))
        self.assertGreaterEqual(len(fb), 1000)

        def best(m, faces):
            out = []
            for _ in range(3):
                t0 = time.perf_counter()
                flats, _ = F.extract(m, faces, by_plane=False)
                out.append(time.perf_counter() - t0)
            return min(out), flats
        ts, flats_s = best(small, fs)
        tb, flats_b = best(big, fb)
        self.assertEqual((len(flats_s), len(flats_b)), (len(fs), len(fb)))   # un calque par face
        ratio = len(fb) / len(fs)                                           # ≈ 9,7
        self.assertLess(tb, 2.5 * ratio * ts, (tb, ts))                     # linéaire (quadratique : ≈ 95 fois)


class Review(unittest.TestCase):
    """Un essai par défaut relevé à la relecture (12/12)."""

    def setUp(self):
        self.assertIsNotNone(F, BEFORE)

    def test_g1_faceted_corners_never_bend_a_straight_side(self):
        # coins en 3 pans de 30° : pan, côté, pan forment un trapèze toujours cocyclique ; avant : le côté droit d'un
        # 50 × 30 à coins R1 devenait un arc de rayon 55,06 (flèche 1,8 mm), pour toutes les tailles essayées
        for w, h, r in ((50, 30, 1), (30, 20, 4), (20, 8, 2), (9, 9, 4), (12, 10, 5)):
            for shift in (0, 3, 7):
                P = np.roll(faceted(w, h, r, 30), shift, axis=0)
                c = F._contour(P, True, F.TOL)
                if (w, h, r) != (12, 10, 5):                                # côté droit bien plus long que les pans
                    self.assertNotIn('A', kinds_of(c), (w, h, r, shift))
                    self.assertEqual([round(v, 9) for v in c.bbox()], [0, 0, w, h])
                # jamais plus loin du bord lu que la flèche d'un pan (12 × 10 R5 : côté de 2 entre deux pans de 2,59,
                # pris en arc de même flèche, comme d'un maillage de congé)
                self.assertLessEqual(off(P, c), r * (1 - math.cos(math.radians(15))) + 1e-6, (w, h, r, shift))

    def test_g1_irregular_fillets_stay_one_arc(self):
        rng = np.random.default_rng(3)
        for _ in range(10):                                                 # congés R5, pas irréguliers de ±20 %
            P = []
            for cx, cy, a0 in ((55, 35, 0), (5, 35, 90), (5, 5, 180), (55, 5, 270)):
                st = 1 + 0.2 * (2 * rng.random(18) - 1)
                a = a0 + 90 * np.concatenate([[0], np.cumsum(st)]) / st.sum()
                P += [(cx + 5 * math.cos(math.radians(t)), cy + 5 * math.sin(math.radians(t))) for t in a]
            c = F._contour(np.array(P), True, F.TOL)
            self.assertEqual(sum(isinstance(s, geom.Line) for s in c.segments), 4)   # 4 droites, 4 arcs entiers
            self.assertAlmostEqual(sum(abs(s.circle_params()[3]) for s in c.segments if isinstance(s, geom.Conic)),
                                   360.0, 6)
        P = []                                                              # pas alternés 5,625° / 3,375° (5/3)
        for cx, cy, a0 in ((55, 35, 0), (5, 35, 90), (5, 5, 180), (55, 5, 270)):
            a = a0 + np.concatenate([[0], np.cumsum([5.625, 3.375] * 10)])
            P += [(cx + 5 * math.cos(math.radians(t)), cy + 5 * math.sin(math.radians(t))) for t in a]
        c = F._contour(np.array(P), True, F.TOL)
        self.assertEqual(sum(isinstance(s, geom.Line) for s in c.segments), 4)
        self.assertAlmostEqual(sum(abs(s.circle_params()[3]) for s in c.segments if isinstance(s, geom.Conic)), 360, 6)
        a = np.radians(np.cumsum([0] + [5.0, 3.0] * 45)[:-1])               # trou maillé en pas alternés : un cercle
        c = F._contour(np.column_stack([30 + 3 * np.cos(a), 20 + 3 * np.sin(a)]), True, F.TOL)
        self.assertTrue(all(isinstance(s, geom.Conic) for s in c.segments))
        self.assertAlmostEqual(c.segments[0].circle_params()[1], 3.0, 9)
        # pans plus fins : de vrais arcs, au rayon des coins, les côtés droits restés droits
        for step in (22.5, 15):
            c = F._contour(faceted(30, 20, 4, step), True, F.TOL)
            self.assertEqual(kinds_of(c).replace('AA', 'A').count('A'), 4)
            self.assertEqual({round(s.circle_params()[1], 9) for s in c.segments if isinstance(s, geom.Conic)}, {4.0})
            self.assertEqual(sum(isinstance(s, geom.Line) for s in c.segments), 4)

    def test_m1_step_hole_in_two_halves_is_left_out(self):
        m = step_model(plate(3, 2))                                        # le lecteur coupe chaque trou en deux
        halves = [i for i, k in enumerate(m.face_kinds) if k and k.get('genre') == 'cylindre']
        self.assertEqual(len(halves), 12)
        info = {}
        flats, left = F.extract(m, range(m.face_count()), info=info)
        self.assertEqual(sorted(left), halves)                              # avant : 12 « Face courbe… »
        self.assertEqual(info['whole'], 6)                                  # six trous entiers laissés
        self.assertEqual(len(flats), 6)                                     # dessus, dessous, quatre côtés
        self.assertFalse(any(F.layer_name(fl).startswith('Face courbe') for fl in flats))
        from vectordrive.ui.face2d_cmd import message
        self.assertIn('6 cylindre(s) entier(s) laissé(s) (12 face(s)', message(flats, [], left, info))

    def test_m2_step_description_decides(self):
        for k in (16, 24):                                                  # poche à pans, décrite en plans
            pts = [(30 + 5 * math.cos(2 * math.pi * i / k), 20 + 5 * math.sin(2 * math.pi * i / k)) for i in range(k)]
            m = step_model(geom.Path([geom.rect(0, 0, 60, 40), geom.polyline(pts, closed=True)]))
            self.assertEqual({q.get('genre') for q in m.face_kinds if q}, {'plan'})
            fl, = F.extract(m, top_of(m))[0]
            self.assertEqual(fl['arcs'], 0, k)                              # avant : un cercle
            self.assertEqual(sorted(len(c.segments) for c in fl['paths'][0].contours), [4, k])
        m = step_model(geom.Path([geom.rect(0, 0, 60, 40, 5.0), geom.circle((30, 20), 3.0),
                                  geom.circle((10, 10), 0.5)]))            # cylindres décrits : rayons exacts
        fl, = F.extract(m, top_of(m))[0]
        outer, *holes = fl['paths'][0].contours
        self.assertEqual({round(s.circle_params()[1], 9) for s in outer.segments if isinstance(s, geom.Conic)}, {5.0})
        self.assertEqual(sorted(round(r, 9) for _c, r in circles(fl)), [0.5, 3.0])

    def test_m3_twelve_sides_stable_under_rotation(self):
        for k, want in ((12, 'L' * 12), (10, 'L' * 10)):                 # polygones voulus : des droites
            for rot in (0.0, 7.5, 15.0, 22.5, 33.3, 45.0, 90.0):
                for shift in (0, 1, 5):
                    a = np.radians(rot) + 2 * np.pi * np.arange(k) / k
                    P = np.roll(np.column_stack([30 + 5 * np.cos(a), 20 + 5 * np.sin(a)]), shift, axis=0)
                    self.assertEqual(kinds_of(F._contour(P, True, F.TOL)), want, (k, rot, shift))
        for rot in (0.0, 7.5, 33.3):                                        # 24 pans de 15° : un cercle
            a = np.radians(rot) + 2 * np.pi * np.arange(24) / 24
            c = F._contour(np.column_stack([30 + 5 * np.cos(a), 20 + 5 * np.sin(a)]), True, F.TOL)
            self.assertTrue(all(isinstance(s, geom.Conic) for s in c.segments))
            self.assertAlmostEqual(c.segments[0].circle_params()[1], 5.0, 9)

    def test_m4_face_capped_by_the_reader_is_said(self):
        from vectordrive.io.neostep import step3d
        from vectordrive.ui.face2d_cmd import message
        info = {}
        with unittest.mock.patch.object(step3d, '_MAX_TRI_FACE', 100):    # plafond bas : le dessus est tronqué
            m = step_model(plate(3, 2))
            flats, left = F.extract(m, top_of(m), info=info)
        self.assertEqual(info['cut'], top_of(m))
        self.assertTrue(flats[0]['cut'])
        with unittest.mock.patch.object(step3d, '_MAX_TRI_FACE', 100):
            msg = message(flats, [type('L', (), {'name': 'x'})()], left, info)
        self.assertTrue(msg.startswith('attention : 1 face(s) tronquée(s) à la lecture du STEP (plus de 100 '
                                       'triangles), contour incomplet'), msg)
        info = {}
        F.extract(step_model(plate(3, 2)), [0, 1], info=info)               # sous le plafond : rien à dire
        self.assertEqual((info['cut'], info['gap']), ([], 0))

    def test_minor_near_flat_names_and_active_top(self):
        t = tris_of(plate(3, 2)).astype(np.float64)
        a = math.radians(0.5)                                               # tournée de 0,5° : repère du dessus
        R = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
        m = Model3D((t @ R.T).astype(np.float32), np.zeros((len(t), 3), np.float32), np.zeros((0, 2, 3), np.float32))
        top = face_with(m, (math.sin(a), 0, math.cos(a)))
        fl, = F.extract(m, top)[0]
        self.assertEqual(F.frame_text(fl), 'x → +X, y → +Y, vue depuis +Z')   # avant : « inclinée 0,5° »
        self.assertTrue(F.layer_name(fl).startswith('Face dessus · Z '))
        x0, y0, x1, y1 = fl['paths'][0].contours[0].bbox()                 # mise à plat dans le plan réel : les
        self.assertAlmostEqual(x1 - x0, 30.0, 5)                            # longueurs vraies (avant : 30 · cos 0,5°)
        self.assertAlmostEqual(y1 - y0, 20.0, 5)
        self.assertLess(fl['flat'], 1e-5)                                   # plane, pas « penchée de 0,26 mm »
        from vectordrive.core.document import Document
        m = model_of(plate(3, 2))
        doc = Document()
        made = F.add_layers(doc, F.extract(m, face_with(m, (0, 0, -1)) + face_with(m, (1, 0, 0))
                                           + face_with(m, (0, 0, 1), lambda c: np.abs(c[:, 2] - 10) < 1e-4))[0])
        self.assertEqual(len(made), 3)
        self.assertEqual(next(L for L in made if L.id == doc.active).name, 'Face dessus · Z 10')   # le dessus actif


class Window(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(F, BEFORE)
        from vectordrive.io import stl_write
        from vectordrive.ui.main_window import MainWindow
        f = pathlib.Path(tempfile.mkdtemp()) / 'plaque.stl'
        stl_write.write_stl(str(f), tris_of(plate(3, 2)))
        self.w = MainWindow()
        self.w.open_path(str(f))
        self.w._ensure_panel3d()
        self.p = self.w.panel3d
        self.assertTrue(self.p.refresh())

    def tearDown(self):
        self.w.modified = False
        self.w.close()

    def test_one_click_undo_and_status(self):
        w, p = self.w, self.p
        doc = w.canvas.doc
        before = [L.id for L in doc.layers]
        self.assertEqual(w._faces2d(), [])                                  # rien de choisi : dit, rien fait
        self.assertEqual([L.id for L in doc.layers], before)
        self.assertIn('une ou plusieurs faces dans la vue 3D', w.statusBar().currentMessage())
        m = p.view.model
        top = face_with(m, (0, 0, 1), lambda c: np.abs(c[:, 2] - float(m.bounds()[5])) < 1e-4)
        side = face_with(m, (1, 0, 0), lambda c: np.abs(c[:, 0] - float(m.bounds()[3])) < 1e-4)
        p.view.sel_faces = set(top + side)
        n_undo = len(w._undo)
        act = w.A['cam3d_faces2d']
        self.assertEqual(act.property('vd_icon'), 'cam3d_faces2d')         # son icône à elle
        act.trigger()
        self.assertEqual(len(w._undo), n_undo + 1)                          # une seule annulation
        new = [L for L in doc.layers if L.id not in before]
        self.assertEqual(len(new), 2)
        self.assertEqual(sorted(L.name.split(' · ')[0] for L in new), ['Face côté +X', 'Face dessus'])
        self.assertEqual(next(L for L in new if L.id == doc.active).name, 'Face dessus · Z 10')   # le dessus actif
        msg = w.statusBar().currentMessage()
        self.assertIn('2 calques 2D', msg)
        self.assertIn('x → +X, y → +Y, vue depuis +Z', msg)
        self.assertIn('x → +Y, y → +Z, vue depuis +X', msg)
        top_layer = next(L for L in new if L.name.startswith('Face dessus'))
        self.assertEqual(len(top_layer.items[0].path.contours), 7)          # le bord et les six trous
        w.undo()
        self.assertEqual([L.id for L in w.canvas.doc.layers], before)       # annulé d'un coup

    def test_in_the_ribbon(self):
        r = self.w.ribbon
        from tests.test_round672 import full_hd
        found = [t for t in range(r.count()) if r.page(t) is not None
                 for g in r.page(t).groups() for b in g.buttons()
                 if b.defaultAction() is self.w.A['cam3d_faces2d']]
        self.assertTrue(found)
        for t in found:
            self.assertTrue(r.page(t).fit(full_hd()), r.tabText(t))          # l'onglet tient toujours en 1920
        self.assertEqual([r.tabText(t) for t in found], ['CAO 3D'])         # pas FAO 3D, presque plein (rrub3d)

    def test_without_a_3d_part(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()                                                    # rien d'ouvert
        try:
            self.assertEqual(w._faces2d(), [])
            self.assertIn('Ouvrir d\'abord une pièce 3D', w.statusBar().currentMessage())
        finally:
            w.modified = False
            w.close()


if __name__ == '__main__':
    unittest.main()
