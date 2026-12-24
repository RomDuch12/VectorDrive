"""Round « d3d » (24/12) : la 3D, du fichier au parcours. Fraise qui mordait la pièce (dômes, parois), relief d'image
en miroir ou tournée, STEP en pouces, faces STEP coupées, imprécises ou perdues, OBJ rentrants, STL. Chaque pièce est
connue par sa formule : le juge ne se sert pas du code jugé."""
import io
import math
import os
import struct
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import tests  # noqa: F401,E402  (réglages et dossiers isolés)

import numpy as np  # noqa: E402

from vectordrive.cam import advanced, model, simplify_native, strategies  # noqa: E402
from vectordrive.core.document import Document, Image, Layer  # noqa: E402
from vectordrive.core.geom import Affine  # noqa: E402
from vectordrive.io import mesh3d, mesh_exchange  # noqa: E402
from vectordrive.io.neostep import step3d  # noqa: E402

MM = '(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.))'
RAD = '(NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.))'
Z, X = (0, 0, 1), (1, 0, 0)


def num(v):
    s = repr(float(v)).upper()
    return s if '.' in s else s.replace('E', '.E')


class Step:
    """Petit écrivain de STEP."""

    def __init__(self):
        self.rows, self.verts, self.lines = [], {}, {}

    def e(self, text):
        self.rows.append(text)
        return f'#{len(self.rows)}'

    def pt(self, p):
        return self.e(f"CARTESIAN_POINT('',({','.join(map(num, p))}))")

    def dir(self, p):
        return self.e(f"DIRECTION('',({','.join(map(num, p))}))")

    def ax(self, o, z=Z, x=X):
        return self.e(f"AXIS2_PLACEMENT_3D('',{self.pt(o)},{self.dir(z)},{self.dir(x)})")

    def vec(self, d):
        n = math.sqrt(sum(c * c for c in d))
        return self.e(f"VECTOR('',{self.dir([c / n for c in d])},1.)")

    def line(self, a, b):
        return self.e(f"LINE('',{self.pt(a)},{self.vec(np.subtract(b, a).tolist())})")

    def circle(self, o, r, z=Z, x=X):
        return self.e(f"CIRCLE('',{self.ax(o, z, x)},{num(r)})")

    def edge(self, a, b, curve=None):
        for p in (a, b):
            if p not in self.verts:
                self.verts[p] = self.e(f"VERTEX_POINT('',{self.pt(p)})")
        return self.e(f"EDGE_CURVE('',{self.verts[a]},{self.verts[b]},{curve or self.line(a, b)},.T.)")

    def loop(self, edges, outer=True):
        oe = [self.e(f"ORIENTED_EDGE('',*,*,{e},.{'T' if s else 'F'}.)") for e, s in edges]
        lp = self.e(f"EDGE_LOOP('',({','.join(oe)}))")
        return self.e(f"FACE_{'OUTER_' if outer else ''}BOUND('',{lp},.T.)")

    def face(self, bounds, surf):
        return self.e(f"ADVANCED_FACE('',({','.join(bounds)}),{surf},.T.)")

    def plane(self, o, z, x=X):
        return self.e(f"PLANE('',{self.ax(o, z, x)})")

    def poly(self, *loops):
        """Face plane : boucles de sommets, la première dehors, normale par le sens trigonométrique."""
        bounds = []
        for k, lp in enumerate(loops):
            lp = [tuple(map(float, p)) for p in lp]
            es = []
            for a, b in zip(lp, lp[1:] + lp[:1]):
                if (b, a) in self.lines:
                    es.append((self.lines[b, a], False))
                else:
                    self.lines[a, b] = self.lines.get((a, b)) or self.edge(a, b)
                    es.append((self.lines[a, b], True))
            bounds.append(self.loop(es, k == 0))
        q = np.array(loops[0], float)
        n = sum(np.cross(a, b) for a, b in zip(q, np.roll(q, -1, axis=0)))
        u = q[1] - q[0]
        return self.face(bounds, self.plane(q[0], n / np.linalg.norm(n), u / np.linalg.norm(u)))

    def solid(self, faces):
        shell = self.e("CLOSED_SHELL('',(" + ','.join(faces) + '))')
        return self.e(f"MANIFOLD_SOLID_BREP('P',{shell})")

    def text(self, item, units=None):
        lu, an = units or (self.e(MM), self.e(RAD))
        ctx = self.e(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT(({lu},{an})) "
                     "REPRESENTATION_CONTEXT('','3D'))")
        rep = self.e(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',({item}),{ctx})")
        ac = self.e("APPLICATION_CONTEXT('x')")
        pr = self.e(f"PRODUCT('P','P','',({self.e(f'PRODUCT_CONTEXT($,{ac},$)')}))")
        fo = self.e(f"PRODUCT_DEFINITION_FORMATION('','',{pr})")
        pd = self.e(f"PRODUCT_DEFINITION('design','',{fo},{self.e(f'PRODUCT_DEFINITION_CONTEXT($,{ac},$)')})")
        self.e(f"SHAPE_DEFINITION_REPRESENTATION({self.e(f'PRODUCT_DEFINITION_SHAPE($,$,{pd})')},{rep})")
        body = '\n'.join(f'#{i + 1}={t};' for i, t in enumerate(self.rows))
        return ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION((''),'2;1');\nFILE_NAME('p','',(''),(''),'','','');\n"
                f"FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\nENDSEC;\nDATA;\n{body}\nENDSEC;\nEND-ISO-10303-21;\n")


def box(x0, y0, z0, x1, y1, z1):
    a, b, c, d = (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)
    e, f, g, h = (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)
    return [[d, c, b, a], [e, f, g, h], [a, b, f, e], [b, c, g, f], [c, d, h, g], [d, a, e, h]]


def tube(st, r, h, surf):
    """Cylindre à couture porté par `surf`."""
    a, b = (r, 0., 0.), (r, 0., h)
    lo, hi, s = st.edge(a, a, st.circle((0, 0, 0), r)), st.edge(b, b, st.circle((0, 0, h), r)), st.edge(a, b)
    return st.solid([st.face([st.loop([(lo, True), (s, True), (hi, False), (s, False)])], surf),
                     st.face([st.loop([(hi, True)])], st.plane((0, 0, h), Z)),
                     st.face([st.loop([(lo, False)])], st.plane((0, 0, 0), (0, 0, -1)))])


def volume(t):
    t = np.asarray(t, float)
    return float(np.einsum('ij,ij->i', t[:, 0], np.cross(t[:, 1], t[:, 2])).sum()) / 6


def read(text):
    return step3d.lire_modele(text, axe_haut='Z')


def spline_surface(st, p, k, m, points):
    rows = ','.join('(' + ','.join(st.pt(q) for q in r) + ')' for r in points)
    ks, ms, no = ','.join(map(num, k)), ','.join(map(str, m)), '.UNSPECIFIED.,.F.,.F.,.F.'
    return st.e(f"B_SPLINE_SURFACE_WITH_KNOTS('',{p},{p},({rows}),{no},({ms}),({ms}),({ks}),({ks}),"
                ".UNSPECIFIED.)")


class TestStep(unittest.TestCase):
    def assertVolume(self, text, want, rel=0.006):
        m = read(text)
        self.assertEqual(m.n_faces_maillees, m.n_faces)
        self.assertAlmostEqual(volume(m.triangles) / want, 1.0, delta=rel)
        return m

    def test_inches(self):
        """Le pouce est défini par le millimètre, écrit avant lui dans le fichier."""
        for first in (True, False):
            st = Step()

            def units():
                mm = st.e(MM)
                q = st.e(f"LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),{mm})")
                return st.e(f"(CONVERSION_BASED_UNIT('INCH',{q}) LENGTH_UNIT() NAMED_UNIT(*))"), st.e(RAD)
            u = units() if first else None
            s = st.solid([st.poly(p) for p in box(0, 0, 0, 1, 2, .5)])
            m = self.assertVolume(st.text(s, u or units()), 25.4 ** 3, 1e-6)
            np.testing.assert_allclose(np.ptp(m.triangles.reshape(-1, 3), axis=0), (25.4, 50.8, 12.7), atol=1e-6)

    def test_degrees(self):
        """Tronc de cône à 10°, le degré défini par le radian écrit avant lui."""
        st = Step()
        rad = st.e(RAD)
        q = st.e(f"PLANE_ANGLE_MEASURE_WITH_UNIT(PLANE_ANGLE_MEASURE({math.pi / 180!r}),{rad})")
        deg = st.e(f"(CONVERSION_BASED_UNIT('DEGREE',{q}) NAMED_UNIT(*) PLANE_ANGLE_UNIT())")
        r, h = 10.0, 5.0
        R = r + h * math.tan(math.radians(10))
        a, b = (r, 0., 0.), (R, 0., h)
        lo, hi, s = st.edge(a, a, st.circle((0, 0, 0), r)), st.edge(b, b, st.circle((0, 0, h), R)), st.edge(a, b)
        cone = st.e(f"CONICAL_SURFACE('',{st.ax((0, 0, 0))},{num(r)},10.)")
        item = st.solid([st.face([st.loop([(lo, True), (s, True), (hi, False), (s, False)])], cone),
                         st.face([st.loop([(hi, True)])], st.plane((0, 0, h), Z)),
                         st.face([st.loop([(lo, False)])], st.plane((0, 0, 0), (0, 0, -1)))])
        self.assertVolume(st.text(item, (st.e(MM), deg)), math.pi * h / 3 * (r * r + r * R + R * R))

    def test_face_of_many_triangles(self):
        """3600 trous dans une face : elle était coupée net à 20 000 triangles, sans avis."""
        n = 60
        st = Step()
        b = box(0, 0, 0, 2 * n, 2 * n, 3)
        low, high, walls = [b[0]], [b[1]], []
        for i in range(n):
            for j in range(n):
                t = [(2 * i + u, 2 * j + v) for u, v in ((.5, .5), (1.5, .5), (1.5, 1.5), (.5, 1.5))]
                high.append([(x, y, 3) for x, y in t[::-1]])
                low.append([(x, y, 0) for x, y in t])
                walls += [[(*q, 0), (*p, 0), (*p, 3), (*q, 3)] for p, q in zip(t, t[1:] + t[:1])]
        self.assertVolume(st.text(st.solid([st.poly(*low), st.poly(*high)] + [st.poly(w) for w in b[2:] + walls])),
                          9 * n * n, 1e-6)

    def test_whole_sphere(self):
        r = 8.0
        for seam in (True, False):
            st = Step()
            surf = st.e(f"SPHERICAL_SURFACE('',{st.ax((0, 0, 0))},{num(r)})")
            a, b = (0., 0., -r), (0., 0., r)
            if seam:
                s = st.edge(a, b, st.circle((0, 0, 0), r, (0, -1, 0)))
                bound = st.loop([(s, True), (s, False)])
            else:
                v = st.e(f"VERTEX_POINT('',{st.pt(a)})")
                lp = st.e(f"VERTEX_LOOP('',{v})")
                bound = st.e(f"FACE_OUTER_BOUND('',{lp},.T.)")
            m = self.assertVolume(st.text(st.solid([st.face([bound], surf)])), 4 / 3 * math.pi * r ** 3)
            self.assertLess(np.abs(np.linalg.norm(m.triangles.mean(axis=1), axis=1) - r).max(), 0.05)

    def test_tubes(self):
        """Un cylindre écrit comme une extrusion ou une révolution de cercle, ou comme une B-spline fermée."""
        r, h, w = 5.0, 12.0, math.sqrt(.5)
        want = math.pi * r * r * h
        st = Step()
        surf = st.e(f"SURFACE_OF_LINEAR_EXTRUSION('',{st.circle((0, 0, 0), r)},{st.vec(Z)})")
        self.assertVolume(st.text(tube(st, r, h, surf)), want)
        for swap in (False, True):                       # fermée en u, puis en v (normale à l'opposé : sens inversé)
            st = Step()
            ring = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1), (1, 0)]
            wt = [1, w] * 4 + [1]
            grid = [[st.pt((x * r, y * r, z)) for z in (0., h)] for x, y in ring]
            ww = [[num(v)] * 2 for v in wt]
            a, b = ('(3,2,2,2,3),(2,2)', '(0.,.25,.5,.75,1.),(0.,1.)')
            deg = '2,1'
            if swap:
                grid = [[g[k] for g in grid] for k in (1, 0)]
                ww = [[g[k] for g in ww] for k in (1, 0)]
                a, b, deg = '(2,2),(3,2,2,2,3)', '(0.,1.),(0.,.25,.5,.75,1.)', '1,2'
            g, q = (','.join('(' + ','.join(row) + ')' for row in t) for t in (grid, ww))
            surf = st.e(f"(BOUNDED_SURFACE() B_SPLINE_SURFACE({deg},({g}),.UNSPECIFIED.,.F.,.F.,.F.) "
                        f"B_SPLINE_SURFACE_WITH_KNOTS({a},{b},.UNSPECIFIED.) GEOMETRIC_REPRESENTATION_ITEM() "
                        f"RATIONAL_B_SPLINE_SURFACE(({q})) REPRESENTATION_ITEM('') SURFACE())")
            self.assertVolume(st.text(tube(st, r, h, surf)), want)

    def test_revolved_circle(self):
        """Demi-tore : révolution d'un cercle."""
        st = Step()
        R, r = 10.0, 3.0
        c = st.circle((R, 0, 0), r, (0, -1, 0))
        axis = st.e(f"AXIS1_PLACEMENT('',{st.pt((0, 0, 0))},{st.dir(Z)})")
        surf = st.e(f"SURFACE_OF_REVOLUTION('',{c},{axis})")
        a, b = (R + r, 0., 0.), (R - r, 0., 0.)
        e1, e2 = st.edge(a, a, st.circle((0, 0, 0), R + r)), st.edge(b, b, st.circle((0, 0, 0), R - r))
        s = st.edge(a, b, c)
        self.assertVolume(st.text(st.solid([
            st.face([st.loop([(e1, True), (s, True), (e2, False), (s, False)])], surf),
            st.face([st.loop([(e1, False)]), st.loop([(e2, True)], False)], st.plane((0, 0, 0), (0, 0, -1)))])),
            math.pi ** 2 * R * r * r)

    def test_wavy_spline(self):
        """Des vagues de 0,5 mm sur 60 mm : la maille s'en écartait de 0,1 mm."""
        st = Step()
        n, p, size = 30, 3, 60.0
        k = [i / (n - p) for i in range(n - p + 1)]
        m = [p + 1] + [1] * (n - p - 1) + [p + 1]
        t = np.repeat(k, m)
        g = np.array([t[i + 1:i + p + 1].mean() for i in range(n)]) * size
        z = .5 * np.outer(np.sin(2 * np.pi * g / 8), np.sin(2 * np.pi * g / 8))
        P = [[(x, y, z[i, j]) for j, y in enumerate(g)] for i, x in enumerate(g)]
        surf = spline_surface(st, p, k, m, P)
        c = [P[0][0], P[-1][0], P[-1][-1], P[0][-1]]
        rims = ([r[0] for r in P], P[-1], [r[-1] for r in P][::-1], P[0][::-1])
        es = []
        for i, q in enumerate(rims):
            cur = st.e(f"B_SPLINE_CURVE_WITH_KNOTS('',{p},({','.join(st.pt(v) for v in q)}),.UNSPECIFIED.,.F.,.F.,"
                       f"({','.join(map(str, m))}),({','.join(map(num, k))}),.UNSPECIFIED.)")
            a, b = (tuple(map(float, c[i])), tuple(map(float, c[(i + 1) % 4])))
            es.append((st.edge(a, b, cur), True))
        tris = read(st.text(st.solid([st.face([st.loop(es)], surf)]))).triangles
        self.assertGreater(len(tris), 0)

        def basis(x):
            """Base B-spline (Cox-de Boor) aux abscisses x."""
            u = np.clip(x / size, 0, 1 - 1e-12)
            B = [(t[i] <= u) & (u < t[i + 1]) for i in range(len(t) - 1)]
            for d in range(1, p + 1):
                B = [(np.where(t[i + d] > t[i], (u - t[i]) / max(t[i + d] - t[i], 1e-300), 0) * B[i]
                      + np.where(t[i + d + 1] > t[i + 1], (t[i + d + 1] - u) / max(t[i + d + 1] - t[i + 1], 1e-300), 0)
                      * B[i + 1]) for i in range(len(B) - 1)]
            return np.array(B)
        q = np.concatenate([tris.mean(axis=1), (tris[:, 0] + tris[:, 1]) / 2, (tris[:, 1] + tris[:, 2]) / 2])
        want = np.einsum('ik,ij,jk->k', basis(q[:, 0]), z, basis(q[:, 1]))
        self.assertLess(np.abs(q[:, 2] - want).max(), 0.06)

    def test_curves_said_or_read(self):
        """Une hyperbole est suivie ; une courbe inconnue, remplacée par une droite, est dite."""
        def plate(curve):
            st = Step()
            a, b = (math.cosh(1.0), -math.sinh(1.0), 0.), (math.cosh(1.0), math.sinh(1.0), 0.)
            e1 = st.edge(a, b, curve(st))
            return read(st.text(st.solid([st.face([st.loop([(e1, False), (st.edge(a, b), True)])],
                                                  st.plane((0, 0, 0), Z))])))
        m = plate(lambda st: st.e(f"HYPERBOLA('',{st.ax((0, 0, 0))},1.,1.)"))
        want = math.cosh(1) * math.sinh(1) - 1.0         # segment d'hyperbole x² - y² = 1
        t = m.triangles
        got = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() / 2 if len(t) else 0
        self.assertAlmostEqual(got, want, delta=0.005)
        m = plate(lambda st: st.e(f"CLOTHOID('',{st.ax((0, 0, 0))},1.)"))
        self.assertTrue(any('clothoid' in n and 'droite' in n for n in m.notes), m.notes)

    def test_other_writings(self):
        """Surfaces bornées ou décalées, B-splines sans nœuds écrits, courbes à la suite."""
        r, h = 5.0, 12.0
        want = math.pi * r * r * h
        for make in (
                lambda st: st.e(f"RECTANGULAR_TRIMMED_SURFACE('',{self.cyl(st, r)},0.,6.2831853071796,0.,12.,.T.,.T.)"),
                lambda st: st.e(f"OFFSET_SURFACE('',{self.cyl(st, r - 1)},1.,.F.)"),
                lambda st: st.e("OFFSET_SURFACE('',%s,1.,.F.)" % st.e(
                    f"SURFACE_OF_LINEAR_EXTRUSION('',{st.circle((0, 0, 0), r - 1)},{st.vec(Z)})"))):
            st = Step()
            self.assertVolume(st.text(tube(st, r, h, make(st))), want)
        for kind in ('BEZIER_SURFACE', 'QUASI_UNIFORM_SURFACE'):
            st = Step()
            g = [[st.pt((x, y, 0)) for y in (0, 10)] for x in (0, 10)]
            surf = st.e(f"{kind}('',1,1,(({','.join(g[0])}),({','.join(g[1])})),.UNSPECIFIED.,.F.,.F.,.F.)")
            c = [(0., 0., 0.), (10., 0., 0.), (10., 10., 0.), (0., 10., 0.)]
            t = read(st.text(st.solid([st.face([st.loop([(st.edge(*e), True) for e in
                                                               zip(c, c[1:] + c[:1])])], surf)])))
            n = np.cross(t.triangles[:, 1] - t.triangles[:, 0], t.triangles[:, 2] - t.triangles[:, 0]) / 2
            np.testing.assert_allclose(n.sum(axis=0), (0, 0, 100), atol=1e-6)

        def arch(st, x, kind):
            q = ','.join(st.pt(v) for v in ((x, 0, 0), (x + 5, 5, 0), (x + 10, 0, 0)))
            return st.e(f"{kind}('',2,({q}),.UNSPECIFIED.,.F.,.F.)")

        def chain(st):
            segs = [st.e(f"COMPOSITE_CURVE_SEGMENT(.CONTINUOUS.,.T.,{arch(st, x, 'BEZIER_CURVE')})") for x in (0, 10)]
            return st.e(f"COMPOSITE_CURVE('',({','.join(segs)}),.F.)")
        for end, make in ((10., lambda st: arch(st, 0, 'BEZIER_CURVE')),
                          (10., lambda st: arch(st, 0, 'QUASI_UNIFORM_CURVE')), (20., chain)):
            st = Step()
            a, b = (0., 0., 0.), (end, 0., 0.)
            t = read(st.text(st.solid([st.face([st.loop([(st.edge(a, b, make(st)), False), (st.edge(a, b), True)])],
                                               st.plane((0, 0, 0), Z))]))).triangles
            got = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() / 2
            self.assertAlmostEqual(got, end * 5 / 3, delta=0.003 * end)

    @staticmethod
    def cyl(st, r):
        return st.e(f"CYLINDRICAL_SURFACE('',{st.ax((0, 0, 0))},{num(r)})")

    def test_part_placed_by_an_operator(self):
        """MAPPED_ITEM placé par un CARTESIAN_TRANSFORMATION_OPERATOR_3D : la pièce restait à l'origine."""
        st = Step()
        body = st.solid([st.poly(q) for q in box(0, 0, 0, 10, 20, 5)])
        ctx = st.e(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT(({st.e(MM)},{st.e(RAD)})) "
                   "REPRESENTATION_CONTEXT('','3D'))")
        rep = st.e(f"ADVANCED_BREP_SHAPE_REPRESENTATION('p',({body}),{ctx})")
        src = st.e(f"REPRESENTATION_MAP({st.ax((0, 0, 0))},{rep})")
        op = st.e(f"CARTESIAN_TRANSFORMATION_OPERATOR_3D('','',{st.dir((0, 1, 0))},{st.dir((-1, 0, 0))},"
                  f"{st.pt((100, 0, 0))},1.,{st.dir(Z)})")
        item = st.e(f"MAPPED_ITEM('',{src},{op})")
        t = read(st.text(item)).triangles.reshape(-1, 3)
        np.testing.assert_allclose([t.min(axis=0), t.max(axis=0)], [(80, 0, 0), (100, 10, 5)], atol=1e-6)


class TestMeshFiles(unittest.TestCase):
    @staticmethod
    def area_up(text):
        t = np.concatenate([b.triangles for b in mesh_exchange.read_obj(text.encode(), 'x').bodies])
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]) / 2
        return float(n[:, 2].sum()), float(np.linalg.norm(n, axis=1).sum())

    def test_obj_hollow_polygons(self):
        U = [(0, 0), (30, 0), (30, 20), (20, 20), (20, 5), (10, 5), (10, 20), (0, 20)]
        ring = [(0, 0), (30, 0), (30, 20), (0, 20), (0, 0), (10, 5), (10, 15), (20, 15), (20, 5), (10, 5)]  # trou relié
        rng = np.random.default_rng(2)
        star = [(float(20 * math.cos(a) * r), float(20 * math.sin(a) * r))
                for a, r in zip(np.linspace(0, 2 * math.pi, 41)[:-1], rng.uniform(.3, 1, 40))]
        for P in (U, ring, star, U[3:] + U[:3]):
            want = sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(P, P[1:] + P[:1])) / 2
            for order in (1, -1):
                text = '\n'.join([f'v {x!r} {y!r} 5' for x, y in P]
                                 + ['f ' + ' '.join(str(i + 1) for i in range(len(P))[::order])])
                signed, total = self.area_up(text)
                self.assertAlmostEqual(signed, order * want, 6)
                self.assertAlmostEqual(total, want, 6)               # aucun recouvrement

    def test_obj_layout(self):
        base = ['v 0 0 0', 'v 9 0 0', 'v 9 9 0', 'v 0 9 0', 'f 1 2 3 4']
        for text in ('\n'.join(base).replace(' ', '\t'), '\n'.join(base).replace('2 3', '2 \\\n3')):
            self.assertAlmostEqual(self.area_up(text)[0], 81.0, 9)
        b = mesh_exchange.read_obj('\n'.join(base).encode(), 'x').bodies[0].triangles
        np.testing.assert_array_equal(b[:, :, :2], [[(0, 0), (9, 0), (9, 9)], [(0, 0), (9, 9), (0, 9)]])

    def test_stl(self):
        tris = [((0, 0, 0), (1, 0, 0), (0, 1, 0)), ((0, 0, 1), (1, 0, 1), (0, 1, 1))]

        def binary(t):
            return b' ' * 80 + struct.pack('<I', len(t)) + b''.join(
                struct.pack('<12fH', 0, 0, 0, *np.ravel(v), 0) for v in t)
        text = 'solid a\n' + ''.join(
            'facet normal 0 0 1\nouter loop\n' + ''.join('vertex %g %g %g\n' % v for v in t) + 'endloop\nendfacet\n'
            for t in tris) + 'endsolid a\n'
        path = os.path.join(tempfile.mkdtemp(), 'a.stl')

        def load(data):
            with open(path, 'wb') as f:
                f.write(data)
            return mesh3d.read_stl(path)
        for data in (binary(tris), binary(tris) + b'\0' * 7, text.encode(), text.upper().encode(),
                     binary(tris + [((math.nan, 0, 0), (1, 0, 0), (0, 1, 0))])):
            np.testing.assert_array_equal(load(data), np.array(tris, float))
        self.assertEqual(len(load(binary([]))), 0)
        for data in (text[:-60].encode(), binary(tris)[:-9], b'x' * 20, b'x' * 34):
            with self.assertRaises(ValueError):
                load(data)


class TestPasses(unittest.TestCase):
    def test_simplify_keeps_the_curve(self):
        """Un dôme de rayon 100 : les écarts s'additionnaient jusqu'à 0,5 mm sous la surface."""
        x = np.arange(-60, 60, .1)
        for tol in (.002, .01, .05):
            pts = [(float(a), 3.0, float(b)) for a, b in zip(x, np.sqrt(100.0 ** 2 - x * x) - 100)]
            native = advanced._simplify(list(pts), tol)
            with mock.patch.object(simplify_native, 'NATIVE', None):
                self.assertEqual(advanced._simplify(list(pts), tol), native)
            q = np.array(native)
            chord = np.interp(x, q[:, 0], q[:, 2])
            self.assertLess(np.abs(chord - np.array(pts)[:, 2]).max(), tol * 1.3)   # en Z, pente jusqu'à 37°
            self.assertLess(len(q), 400)

    @staticmethod
    def compute(kind, tool, **kw):
        """Bloc 24 × 20, fond à -4, îlot au dessus (0) dont aucun bord ne tombe sur la grille."""
        out = io.BytesIO()
        T = []
        for b in (box(0, 0, -6, 24, 20, -4), box(6.037, 5.061, -4, 13.063, 12.017, 0)):
            for a, c, d, e in b:
                T += [(a, c, d), (a, d, e)]
        out.write(b' ' * 80 + struct.pack('<I', len(T)))
        for t in T:
            out.write(struct.pack('<12fH', 0, 0, 0, *np.ravel(t), 0))
        path = os.path.join(tempfile.mkdtemp(), 'p.stl')
        with open(path, 'wb') as f:
            f.write(out.getvalue())
        doc = Document(layers=[])
        doc.source_path, doc.source_format = path, 'stl'
        s = model.CamSetup()
        s.tools.append(tool)
        op = model.Operation(kind=kind, tool_id=tool.id, depth=0.0, **{'resolution': .2, 'step_down': 2.0, **kw})
        s.operations.append(op)
        return strategies.compute(doc, s, op)

    def bite(self, tp, r):
        """De combien l'outil (son flanc) entre dans l'îlot."""
        worst, last = 0.0, None
        for m in strategies_moves(tp):
            p = np.array([m.x, m.y, m.z])
            if last is not None:
                q = last + (p - last) * np.linspace(0, 1, 2 + int(np.linalg.norm(p - last) / .05))[:, None]
                q = q[q[:, 2] < -r - .01]                # sous le dessus de l'îlot de plus que le nez de la boule
                dx = np.maximum(np.maximum(6.037 - q[:, 0], q[:, 0] - 13.063), 0)
                dy = np.maximum(np.maximum(5.061 - q[:, 1], q[:, 1] - 12.017), 0)
                if len(q):
                    worst = max(worst, r - float(np.hypot(dx, dy).min()))
            last = p
        return worst

    def test_walls(self):
        for kind, shape, kw in (('surface3d', 'fraise', {}), ('surface3d', 'boule', {}), ('niveaux3d', 'fraise', {}),
                                ('surface3d', 'fraise', {'scan_mode': 'angle', 'raster_angle': 30.0}),
                                ('surface3d', 'boule', {'scan_mode': 'spirale'}), ('ebauche3d', 'fraise', {})):
            tool = model.CamTool(diameter=3.0, kind=shape, cut_length=20, step_down=2.0)
            tp = self.compute(kind, tool, **kw)
            self.assertGreater(len(tp.moves), 100, (kind, kw))
            self.assertLess(min(m.z for m in tp.moves), -3.8, (kind, kw))
            self.assertLess(self.bite(tp, 1.5), 0.05, (kind, shape, kw))


def strategies_moves(tp):
    return model.split_moves(tp.moves)


class TestReliefImage(unittest.TestCase):
    def test_posed_images(self):
        """Le noir est creusé là où l'image le montre : en miroir, retournée, tournée."""
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImage
        q = QImage(200, 100, QImage.Format.Format_Grayscale8)
        q.fill(0xffffffff)
        for x in range(20, 60):
            for y in range(10, 30):
                q.setPixel(x, y, 0xff000000)             # en haut à gauche
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        q.save(buf, 'PNG')
        buf.close()
        base = Affine(20, 0, 0, -10, 3, 12)

        def turned(deg):
            c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
            return Affine(c, s, -s, c, 0, 0) @ base
        for name, m in (('droite', base), ('miroir', Affine(-1, 0, 0, 1, 30, 0) @ base),
                        ('retournée', Affine(1, 0, 0, -1, 0, 5) @ base), ('180', turned(180)), ('90', turned(90)),
                        ('37', turned(37))):
            doc = Document(layers=[Layer(name='a', items=[Image(data=bytes(data), fmt='png', matrix=m, tool=1)])])
            s = model.CamSetup()
            t = model.CamTool(diameter=.2, kind='boule', cut_length=5, step_down=2)
            s.tools = [t]
            tp = strategies.compute(doc, s, model.Operation(kind='relief', tool_id=t.id, depth=1.0, resolution=.1))
            deep = np.array([(v.x, v.y) for v in tp.moves if v.kind == 'feed' and v.z < -.9])
            self.assertGreater(len(deep), 10, name)
            self.assertLess(math.dist(deep.mean(axis=0), m.apply((.2, .2))), 0.3, name)
            self.assertEqual(tp.warnings, [], name)


if __name__ == '__main__':
    unittest.main()
