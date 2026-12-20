"""Round rpoches : la Finition au cône (`cam/finish.py`) grave les très petites poches (l'intérieur d'un P, d'un R, d'un A,
groupé un niveau de plus que le reste). Trop étroites pour l'anneau au fond, elles n'avaient que l'axe médian, et les seuils
de l'opération (bouts raccordés à 0,3 mm, branches de moins de 0,4 mm enlevées) le faisaient disparaître : la pointe n'y
descendait pas. Lettres fabriquées, en relief dans un cadre, aux trois cônes de la séquence : pointe 0,6 ébauche et
finition, 0,2 liée, 0,1 liée en deux passes. Et une cote commune à deux passes n'est mesurée qu'une fois.
Les poches où la pointe n'entre pas (trop petites, derrière un goulet) sont dites et gardées avec le parcours.
« Passe en Z » et « Profondeurs des passes » ne sont pas lues par la gravure 2,5D : masquées dans son formulaire (valeurs
gardées), dites avant l'usinage. Une opération dont les formes ont disparu du dessin : bloquant."""
import math
import os
import random
import tempfile
import tracemalloc
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpoches.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.cam import finish as F  # noqa: E402
from vectordrive.cam import linkprev as LP  # noqa: E402
from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Group, Layer, Plate, Shape  # noqa: E402

TAN = math.tan(math.radians(15))


def arc(cx, cy, r, a0, a1, n):
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * k / n)), cy + r * math.sin(math.radians(a0 + (a1 - a0) * k / n)))
            for k in range(n + 1)]


def moved(pts, dx, dy):
    return [(x + dx, y + dy) for x, y in pts]


def bowl(w, h, c):
    """L'intérieur d'un P : droit à gauche (coins arrondis de c), rond à droite."""
    r = h / 2
    return arc(c, c, c, 180, 270, 4) + arc(w - r, r, r, -90, 90, 16) + arc(c, h - c, c, 90, 180, 4)


def wedge(w, h, c):
    """L'intérieur d'un A : un triangle aux coins arrondis de c."""
    a = math.degrees(math.atan2(h, w / 2))
    s = c / math.tan(math.radians(a / 2))
    top = h - c / math.cos(math.radians(a))
    return arc(s, c, c, 90 + a, 270, 6) + arc(w - s, c, c, 270, 450 - a, 6) + arc(w / 2, top, c, 90 - a, 90 + a, 8)


# lettres de 2 mm, l'intérieur d'un demi-millimètre
P_OUT = [(0, 0), (0.4, 0), (0.4, 0.8)] + arc(0.8, 1.4, 0.6, -90, 90, 24) + [(0, 2)]
P_IN = moved(bowl(0.7, 0.55, 0.1), 0.35, 1.12)
R_OUT = [(0, 0), (0.4, 0), (0.4, 0.8), (0.7, 0.8), (1.1, 0), (1.55, 0), (1.1, 0.88)] + arc(0.8, 1.4, 0.6, -55, 90, 20) + [(0, 2)]
R_IN = moved(bowl(0.6, 0.55, 0.1), 0.4, 1.12)
A_OUT = [(0, 0), (0.4, 0), (0.55, 0.4), (1.25, 0.4), (1.4, 0), (1.8, 0), (1.1, 2), (0.7, 2)]
A_IN = moved(wedge(0.75, 0.7, 0.1), 0.525, 0.55)
DOT = arc(0.0, 0.0, 0.3, 0, 337.5, 15)                   # un rond de 0,6 mm : l'intérieur d'un petit o
O_OUT = arc(0.0, 0.0, 0.8, 0, 345, 23)
FRAME = [(0, 0), (14, 0), (14, 6), (0, 6)]
LETTERS = {'P': (P_OUT, P_IN, (2, 2)), 'R': (R_OUT, R_IN, (5, 2)), 'A': (A_OUT, A_IN, (8, 2)), 'o': (O_OUT, DOT, (11.5, 3))}


def shape(pts):
    return Shape(path=geom.Path([geom.polyline(list(pts), closed=True)]))


def drawing(names='PRAo', nested=True):
    """Le cadre et les lettres (relief) ; `nested` : l'intérieur de chaque lettre groupé avec elle, un niveau de plus."""
    letters = [(shape(moved(LETTERS[n][0], *LETTERS[n][2])), shape(moved(LETTERS[n][1], *LETTERS[n][2]))) for n in names]
    items = [Group(children=[Group(children=list(two)) for two in letters])] if nested else [i for two in letters for i in two]
    doc = Document()
    doc.plate = Plate(width=14.0, height=6.0)
    doc.layers = [Layer(name='A', items=[shape(FRAME)] + items)]
    return doc


def tool(setup, tip):
    t = M.CamTool(name=f'Con 30 {tip}', kind='conique', diameter=6.0, tip=tip, angle=30.0)
    setup.tools.append(t)
    return t


def operation(t, depth, **kw):
    opts = dict(ramp=True, ramp_angle=15.0, start_policy='dessin', finish_skip_frame=True, relief_band=True, vcarve_edges_only=True,
                resolution=0.1)
    opts.update(kw)
    return M.Operation(kind='vcarve', tool_id=t.id, depth=depth, **opts)


def region(doc):
    geoms = [g for la in doc.layers for it in la.items if (g := S.item_geometry(it))]
    return S.region(geoms, 0.005)


def dug(runs, pts):
    """Profondeur creusée en chaque point de `pts` (n, 2) par les parcours [(parcours, demi-pointe)]."""
    out = np.zeros(len(pts))
    for tp, rt in runs:
        a = None
        for m in tp.moves:
            b = (m.x, m.y, m.z)
            if a is not None and m.kind != 'rapid' and min(a[2], b[2]) < 0:
                n = max(1, int(math.dist(a, b) / 0.02))
                for k in range(n + 1):
                    q = [a[i] + (b[i] - a[i]) * k / n for i in range(3)]
                    if q[2] < 0:
                        r = np.hypot(pts[:, 0] - q[0], pts[:, 1] - q[1])
                        out = np.maximum(out, -q[2] - np.maximum(0.0, r - rt) / TAN)
            a = b
    return out


def grid(poly, step=0.04):
    x0, y0, x1, y1 = poly.bounds
    X, Y = np.meshgrid(np.arange(x0, x1, step), np.arange(y0, y1, step))
    X, Y = X.ravel(), Y.ravel()
    ok = shapely.contains_xy(poly, X, Y)
    return np.column_stack([X[ok], Y[ok]])


def counter(name):
    return shapely.Polygon(moved(LETTERS[name][1], *LETTERS[name][2]))


def left(runs, name, depth=1.5):
    """Part (0 à 1) du V parfait qui reste dans l'intérieur d'une lettre."""
    return left_in(runs, counter(name), depth)


def left_in(runs, poly, depth=1.5):
    pts = grid(poly)
    ideal = np.minimum(depth, shapely.distance(poly.exterior, shapely.points(pts)) / TAN)
    return float(np.clip(ideal - dug(runs, pts), 0, None).sum() / ideal.sum())


def moves_of(tp):
    return [(m.kind, m.x, m.y, m.z) for m in tp.moves]


def no_small():
    return mock.patch.object(F, '_small_forms', lambda *a, **k: ([], set()))


class Petites(unittest.TestCase):
    def one(self, name, tip=0.2, **kw):
        doc = drawing(name)
        setup = M.setup_of(doc)
        op = operation(tool(setup, tip), 1.5, **kw)
        setup.operations.append(op)
        return doc, S.compute(doc, setup, op, (0.0, 0.0))

    def test_l_interieur_de_chaque_lettre_est_grave(self):
        for name, limit in (('P', 0.15), ('R', 0.15), ('A', 0.25), ('o', 0.1)):
            with self.subTest(name):                     # (avant : rien du tout, la lettre restait pleine)
                _doc, tp = self.one(name)
                line = shapely.maximum_inscribed_circle(counter(name), tolerance=0.002)
                want = (line.length - 0.1) / TAN
                self.assertGreater(float(dug([(tp, 0.1)], np.array([line.coords[0]]))[0]), 0.9 * want)
                self.assertLess(left([(tp, 0.1)], name), limit)

    def test_un_rond_par_son_centre(self):
        _doc, tp = self.one('o')
        c = LETTERS['o'][2]
        low = min(m.z for m in tp.moves if m.kind != 'rapid' and math.dist((m.x, m.y), c) < 0.25)
        self.assertAlmostEqual(low, -(0.3 - 0.1) / TAN, delta=0.05)

    def test_rien_dans_le_relief(self):
        doc, tp = self.one('PRAo')
        relief = shapely.union_all([shapely.Polygon(moved(o, *d)).difference(shapely.Polygon(moved(i, *d)))
                                    for o, i, d in LETTERS.values()]).buffer(-0.012)
        self.assertLess(float(dug([(tp, 0.1)], grid(relief, 0.05)).max()), 0.02)

    def test_le_groupe_de_plus_ne_change_rien(self):
        def run(nested):
            doc = drawing('PRA', nested)
            setup = M.setup_of(doc)
            op = operation(tool(setup, 0.2), 1.5)
            return moves_of(S.compute(doc, setup, op, (0.0, 0.0)))
        self.assertEqual(run(True), run(False))

    def test_les_autres_formes_inchangees(self):
        # un grand rectangle à angle rentrant, une bande étroite (axe), un triangle : la reprise n'y touche pas
        doc = Document()
        doc.plate = Plate(width=80.0, height=40.0)
        doc.layers = [Layer(name='A', items=[shape([(0, 0), (30, 0), (30, 20), (18, 20), (18, 8), (0, 8)]),
                                             shape([(40, 0), (40.6, 0), (40.6, 30), (40, 30)]), shape([(50, 0), (70, 0), (60, 18)])])]
        setup = M.setup_of(doc)
        op = operation(tool(setup, 0.2), 1.5, relief_band=False, finish_skip_frame=False)
        new = moves_of(S.compute(doc, setup, op, (0.0, 0.0)))
        with no_small():
            old = moves_of(S.compute(doc, setup, op, (0.0, 0.0)))
        self.assertTrue(new)
        self.assertEqual(new, old)


def engrave(forms, tip=0.2, depth=1.5, relief=False, size=20.0, **kw):
    """Les `forms` (listes de points, trous compris) gravées par un cône de 30° ; `relief` : dans un cadre, en saillie."""
    doc = Document()
    doc.plate = Plate(width=size, height=size)
    frame = [[(0, 0), (size, 0), (size, size), (0, size)]] if relief else []
    doc.layers = [Layer(name='A', items=[shape(f) for f in frame + list(forms)])]
    setup = M.setup_of(doc)
    angle = kw.pop('angle', 30.0)
    op = operation(tool(setup, tip), depth, **{'relief_band': relief, 'finish_skip_frame': relief, **kw})
    setup.tools[-1].angle = angle
    setup.operations.append(op)
    return doc, setup, op, S.compute(doc, setup, op, (0.0, 0.0))


def rings(poly):
    return [list(r.coords)[:-1] for q in shapely.get_parts(poly) for r in (q.exterior, *q.interiors)]


def skipped_texts(tp):
    return [w for w in tp.warnings if 'pas gravée(s)' in w]


class Relecture(unittest.TestCase):
    """Ce que la relecture du 19/12 a trouvé."""

    def test_deux_formes_qui_se_touchent(self):
        # une petite poche et une pointe fine par un sommet : leur tour commun était refait pour l'une, l'autre perdue
        pairs = (([(0, 0), (-0.64, 0.4), (-0.75, 0.1), (-0.72, -0.22), (-0.56, -0.5), (-0.31, -0.69)],
                  [(0, 0), (1.51, -0.34), (1.41, -0.65)]),
                 ([(0, 0), (-0.62, -0.34), (-0.48, -0.51), (-0.3, -0.64), (-0.09, -0.7), (0.13, -0.69), (0.34, -0.62), (0.51, -0.48)],
                  [(0, 0), (0.16, 2.42), (0.42, 2.39)]))
        for k, pair in enumerate(pairs):
            for forms in (pair, pair[::-1]):
                with self.subTest(paire=k, premiere=len(forms[0])):
                    tp = engrave([moved(f, 8, 8) for f in forms], tip=0.0, ramp=False)[3]
                    for f in forms:
                        self.assertLess(left_in([(tp, 0.0)], shapely.Polygon(moved(f, 8, 8))), 0.1)

    def test_une_poche_derriere_un_goulet(self):
        # l'intérieur d'un e presque fermé (relief), et un rond au bout d'un canal (creux) : la pointe de 0,2 ne passe pas
        ball = shapely.Point(0, 0).buffer(0.25, quad_segs=8)
        letter = shapely.Point(0, 0).buffer(0.75, quad_segs=8).difference(ball).difference(shapely.box(0, -0.04, 3, 0.04))
        tp = engrave([moved(r, 5, 5) for r in rings(letter)], relief=True)[3]
        self.assertLess(left_in([(tp, 0.1)], shapely.Polygon(moved(ball.exterior.coords, 5, 5))), 0.25)
        lobe = shapely.Point(2, 0).buffer(0.25, quad_segs=8)
        hole = shapely.union_all([shapely.box(-1, -1, 1, 1), shapely.box(0, -0.05, 2, 0.05), lobe])
        tp = engrave([moved(r, 5, 5) for r in rings(hole)])[3]
        self.assertLess(left_in([(tp, 0.1)], shapely.Polygon(moved(shapely.Point(2, 0).buffer(0.24).exterior.coords, 5, 5))), 0.25)

    def test_pas_d_entame_au_dela_de_la_tolerance(self):
        # douze côtés irréguliers de 0,3 mm, pointe nulle : 7 µm hors de la forme avec la première reprise
        pts = [(0.098, 0.0), (0.09, 0.052), (0.068, 0.118), (0.0, 0.072), (-0.042, 0.073), (-0.162, 0.094), (-0.115, 0.0),
               (-0.068, -0.039), (-0.087, -0.15), (0.0, -0.183), (0.044, -0.076), (0.108, -0.062)]
        tp = engrave([moved(pts, 5, 5)], tip=0.0, ramp=False)[3]
        edge = shapely.Polygon(moved(pts, 5, 5))
        worst, last, cut = 0.0, None, 0
        for m in tp.moves:
            if last is not None and m.kind != 'rapid':
                n = max(1, int(math.dist(last, (m.x, m.y, m.z)) / 0.002))
                for k in range(n + 1):
                    x, y, z = (u + (v - u) * k / n for u, v in zip(last, (m.x, m.y, m.z)))
                    if z < 0:
                        q = shapely.Point(x, y)
                        room = edge.exterior.distance(q) * (1 if edge.covers(q) else -1)
                        worst, cut = max(worst, -z * TAN - room), cut + 1
            last = (m.x, m.y, m.z)
        self.assertGreater(cut, 20)
        self.assertLess(worst, 0.0045)

    def test_le_cercle_inscrit_seulement_ou_il_sert(self):
        # cent traits de 0,6 mm bien gravés par leur axe : rien à reprendre, donc rien à mesurer
        forms = [moved([(0, 0), (4, 0), (4, 0.6), (0, 0.6)], 5 * (k % 10) + 1, 1.5 * (k // 10) + 1) for k in range(100)]
        with mock.patch('shapely.maximum_inscribed_circle', wraps=shapely.maximum_inscribed_circle) as circle:
            engrave(forms, size=60.0)
        whole = [q for c in circle.call_args_list for q in np.atleast_1d(c.args[0]) if q.area > 0.1]
        self.assertEqual(whole, [])                      # (les bouts de coin laissés par la pointe : mesurés, minuscules)


def pave(x, y, w, c=0.3):
    """Un carré de côté w, centré en (x, y), aux coins arrondis de c fois sa largeur."""
    q = shapely.Polygon([(x - w / 2, y - w / 2), (x + w / 2, y - w / 2), (x + w / 2, y + w / 2), (x - w / 2, y + w / 2)])
    return [(round(a, 3), round(b, 3)) for a, b in
            (q if not c else q.buffer(-c * w, join_style='mitre').buffer(c * w, quad_segs=6)).exterior.coords][:-1]


def drop(x, y):
    """Une goutte de 0,82 mm, la pointe en haut."""
    half = [(0.0, -0.409), (0.08, -0.401), (0.156, -0.378), (0.227, -0.34), (0.289, -0.289), (0.34, -0.227), (0.378, -0.156),
            (0.401, -0.08), (0.409, 0.0), (0.401, 0.08), (0.384, 0.14)]
    return moved([(-a, b) for a, b in half] + [(0.0, 1.194)] + half[:0:-1], x, y)


def framed(shapes, gap):
    """Les formes dans leur cadre, à `gap` de lui : [cadre, forme…]."""
    xs, ys = [x for r in shapes for x, _y in r], [y for r in shapes for _x, y in r]
    a, b, c, d = min(xs) - gap, min(ys) - gap, max(xs) + gap, max(ys) + gap
    return [[(a, b), (c, b), (c, d), (a, d)]] + shapes


class CadreIgnore(unittest.TestCase):
    """Deuxième relecture : un tour refait donné au cadre (« pas de passe sur le cadre ») n'était jamais gravé."""

    GAMME = dict(vcarve_edges_only=False, vcarve_mode='passes', gamme_rule=885)

    def left(self, forms, tip, depth, **kw):
        """Ce qui reste dans chaque forme de la région, avant (aucune reprise) puis maintenant."""
        out = []
        for old in (True, False):
            with no_small() if old else mock.patch.object(F, 'SMALL_Z', F.SMALL_Z):
                doc, _setup, _op, tp = engrave(forms, tip=tip, depth=depth, finish_skip_frame=True, **kw)
            rows = []
            for q in sorted(shapely.get_parts(region(doc)), key=lambda q: -q.area):
                pts = grid(q, 0.05)
                ideal = np.minimum(depth, shapely.distance(q.boundary, shapely.points(pts)) / TAN)
                rows.append(float(np.clip(ideal - dug([(tp, tip / 2)], pts), 0, None).sum() / ideal.sum()) if len(pts) else 0.0)
            out.append(rows)
        return list(zip(*out))

    def test_paves_et_gouttes(self):
        # (quatre pavés : 65 % restaient, puis 100 % avec la première reprise ; deux gouttes : 93 puis 97 %)
        paves = framed([pave(10 + 3.247 * i, 10 + 3.247 * j, 2.86, c) for c, i, j in ((0.3, 0, 0), (0, 0, 1), (0.1, 1, 0), (0, 1, 1))], 0.118)
        for name, forms, tip in (('pavés', paves, 0.2), ('gouttes', framed([drop(10, 10), drop(10, 11.466)], 0.103), 0.1)):
            for kw in (dict(relief_band=True), self.GAMME):
                with self.subTest(name, **kw):
                    (before, now), *_rest = self.left(forms, tip, 1.5, climb=False, **kw)
                    self.assertGreater(before, 0.5)
                    self.assertLess(now, 0.35, before)

    def test_jamais_moins_bien_videe(self):
        R = random.Random(19)
        changed = 0
        for k in range(30):
            w, e, gap = R.uniform(0.8, 3), R.uniform(0.02, 0.5), R.uniform(0.02, 0.6)
            nx, ny = R.randint(1, 3), R.randint(1, 2)
            make = R.choice((pave, lambda x, y, w: drop(x, y), lambda x, y, w: moved(arc(0, 0, w / 2, 0, 345, 23), x, y)))
            forms = framed([make(4 + i * (w + e), 4 + j * (w + e), w) for i in range(nx) for j in range(ny)], gap)
            tip, depth = R.choice(((0.1, 0.5), (0.1, 1.5), (0.2, 1.5), (0.6, 1.5)))
            kw = R.choice((dict(relief_band=True), dict(relief_band=False), self.GAMME))
            with self.subTest(k):
                for before, now in self.left(forms, tip, depth, ramp=k % 2 == 0, **kw):
                    self.assertLessEqual(now, before + 0.005)
                    changed += now < before - 0.05
        self.assertGreater(changed, 1)


def wave(y, w, n=200):
    xs = [20.0 * k / (n - 1) for k in range(n)]
    mid = [y + 0.12 * math.sin(3 * x + y) for x in xs]
    return [(x, v - w / 2) for x, v in zip(xs, mid)] + [(x, v + w / 2) for x, v in zip(xs[::-1], mid[::-1])]


class MatiereLaissee(unittest.TestCase):
    """`_left_over` : la portée entière autour de chaque point prenait 2,5 Go avec la profondeur automatique."""

    def test_memoire_bornee_en_profondeur_automatique(self):
        sizes, real = [], F._left_over

        def spy(*a, **k):
            tracemalloc.start()
            try:
                return real(*a, **k)
            finally:
                sizes.append(tracemalloc.get_traced_memory()[1] / 1e6)
                tracemalloc.stop()
        with mock.patch.object(F, '_left_over', spy):
            engrave([moved(wave(0.5 * k, 0.25), 2, 2) for k in range(8)], tip=0.1, depth=0.0, size=30.0)
        self.assertTrue(sizes)
        self.assertLess(max(sizes), 25.0)                # (avec la portée entière : plus de 200 Mo)

    def test_memes_decisions_qu_avec_la_portee_entiere(self):
        real, seen = F._left_over, []

        def both(g, pts, rt, tan_h, z, rough):
            new = real(g, pts, rt, tan_h, z, rough)
            segs = np.array([(*a, *b) for i, e in enumerate(g.he) if e[4] != 'dos' and (e[4] == 'anneau' or i % 2 == 0)
                             for a, b in zip(e[2], e[2][1:])], dtype=float).reshape(-1, 6)
            full = -pts[:, 2]
            for k, q in enumerate(pts):
                a, ab = segs[:, :3], segs[:, 3:] - segs[:, :3]
                n2 = (ab[:, :2] ** 2).sum(axis=1)
                t = np.clip(((q[:2] - a[:, :2]) * ab[:, :2]).sum(axis=1) / np.where(n2 > 1e-18, n2, 1), 0, 1)
                c = a + ab * t[:, None]
                full[k] = min(full[k], (c[:, 2] + np.maximum(0, np.hypot(*(q[:2] - c[:, :2]).T) - rt) / tan_h - q[2]).min(initial=9))
            enough = F._enough(z, rough)
            for lim in (enough, np.where(pts[:, 2] >= -F.SMALL_LEFT, -pts[:, 2] / 2, enough)):
                np.testing.assert_array_equal(new > lim + 1e-9, full > lim + 1e-9)
            seen.append(len(pts))
            return new
        forms = [moved(P_IN, 2, 2), moved(A_IN, 4, 2), moved(DOT, 7, 3), moved(wave(0, 0.3, 60), 2, 6), moved(bowl(1.4, 1.1, 0.1), 2, 8)]
        with mock.patch.object(F, '_left_over', both):
            for tip, depth, step in ((0.1, 0.0, 0.0), (0.2, 1.5, 0.5), (0.1, 0.1, 0.0)):
                engrave(forms, tip=tip, depth=depth, vcarve_step=step, size=30.0)
        self.assertGreater(len(seen), 4)


class DescenteDroite(unittest.TestCase):
    """Pas de longue descente droite en pleine matière avec une pointe fine : un rond, ou une poche presque ronde."""

    def drops(self, tp):
        """[(x, y, hauteur de matière traversée)] des descentes droites : sous ce que les mouvements d'avant y ont creusé."""
        out, a = [], None
        for k, m in enumerate(tp.moves):
            if a is not None and m.kind != 'rapid' and math.dist((m.x, m.y), a[:2]) < 0.01 and m.z < min(a[2], 0.0):
                done = float(dug([(M.Toolpath('', '', moves=tp.moves[:k]), 0.0)], np.array([(m.x, m.y)]))[0])
                out.append((m.x, m.y, max(0.0, -m.z - max(done, -a[2]))))
            a = (m.x, m.y, m.z)
        return out

    def test_un_rond_par_paliers(self):
        for step, most in ((0.0, F.PECK), (0.1, 0.1), (0.5, 0.5)):
            with self.subTest(step):
                tp = engrave([moved(DOT, 5, 5)], vcarve_step=step)[3]
                down = [d for d in self.drops(tp) if math.dist(d[:2], (5, 5)) < 0.02]
                self.assertLessEqual(max(h for _x, _y, h in down), most + 0.005)
                self.assertAlmostEqual(min(m.z for m in tp.moves), -(0.3 - 0.1) / TAN, delta=0.05)
        tp = engrave([moved(DOT, 5, 5)])[3]
        self.assertTrue(all(m.kind == 'plunge' for a, m in zip(tp.moves, tp.moves[1:])     # à l'avance de plongée
                            if m.kind != 'rapid' and m.z < a.z - 0.01 and math.dist((a.x, a.y), (m.x, m.y)) < 0.01))
        ups = [m.z - a.z for a, m in zip(tp.moves, tp.moves[1:]) if m.kind == 'feed' and (m.x, m.y) == (a.x, a.y) and m.z > a.z]
        self.assertTrue(ups and all(abs(u - F.PECK_LIFT) < 1e-6 for u in ups), ups)

    def test_le_milieu_laisse_par_la_passe_d_avant(self):
        # un rond où les passes du haut font un anneau, la dernière descend au centre : plein jusqu'en haut
        tp = engrave([moved(arc(0, 0, 0.48, 0, 348.75, 31), 5, 5)], tip=0.4, vcarve_step=0.5)[3]
        self.assertLessEqual(max(h for _x, _y, h in self.drops(tp)), 0.5 + 1e-6)

    def test_une_poche_presque_ronde(self):
        oval = [(0.3 * math.cos(math.radians(a)), 0.285 * math.sin(math.radians(a))) for a in range(0, 360, 12)]
        tp = engrave([moved(oval, 5, 5)], ramp_angle=10.0)[3]
        self.assertLess(len(tp.moves), 120)              # (avant : des centaines d'allers-retours sur quelques centièmes)
        self.assertLessEqual(max(h for _x, _y, h in self.drops(tp)), F.PECK + 1e-6)
        self.assertLess(left_in([(tp, 0.1)], shapely.Polygon(moved(oval, 5, 5))), 0.12)

    def test_un_chemin_trop_court(self):
        def out(path, descent=1.0, angle=10.0):
            em = S.Emitter(M.Operation(), M.CamTool())
            F._emit(em, path, 0.0, -descent, True, angle)
            return em.moves
        short = [(0.0, 0.0, -0.9), (0.05, 0.0, -1.0), (0.0, 0.0, -0.9)]
        ms = out(short)
        self.assertLess(len(ms), 20)
        low = [m for m in ms if m.kind == 'plunge']
        self.assertEqual({(m.x, m.y) for m in low}, {(0.05, 0.0)})                  # au point le plus bas
        self.assertEqual([round(m.z, 3) for m in low], [-0.25, -0.5, -0.75, -1.0])
        self.assertEqual([(m.x, m.z) for m in ms[-2:]], [(0.0, -0.9), (0.05, -1.0)])    # puis tout le tour
        ms = out([(0.0, 0.0, -0.8), (0.03, 0.0, -1.0), (0.06, 0.0, -0.9)])          # ouvert : tout le chemin, par ses points
        self.assertEqual([(m.x, m.z) for m in ms[-3:]], [(0.0, -0.8), (0.03, -1.0), (0.06, -0.9)])
        long = [(0.0, 0.0, -1.0), (2.0, 0.0, -1.0), (0.0, 0.0, -1.0)]
        self.assertFalse([m for m in out(long) if m.kind == 'plunge' and m.z < -1e-9])   # la place d'une pente : comme avant


class Refusee(unittest.TestCase):
    def test_une_partie_refusee_garde_ses_tours(self):
        forms = [moved(P_IN, 2, 2), moved(R_IN, 4, 2), moved(A_IN, 6, 2)]
        with no_small():
            old = moves_of(engrave(forms)[3])
        new, real, made = moves_of(engrave(forms)[3]), F._small_graph, []

        def boom(pockets, i, *a, **k):
            made.append(i)
            raise shapely.errors.GEOSException('TopologyException')
        with mock.patch.object(F, '_small_graph', boom):
            self.assertEqual(moves_of(engrave(forms)[3]), old)
        self.assertEqual(len(set(made)), 3)

        def one(pockets, i, *a, **k):                    # une seule refusée : les deux autres reprises
            if pockets.discs.get(i) is None and i == made[0]:
                raise shapely.errors.GEOSException('TopologyException')
            return real(pockets, i, *a, **k)
        with mock.patch.object(F, '_small_graph', one):
            tp = engrave(forms)[3]
        self.assertNotIn(moves_of(tp), (old, new))
        good = [left_in([(tp, 0.1)], shapely.Polygon(f)) < 0.3 for f in forms]
        self.assertEqual(sum(good), 2)


class PasGravees(unittest.TestCase):
    """`Toolpath.skipped_pockets` et son avis : ce que la pointe laisse plein."""

    BIG = [(0, 0), (4, 0), (4, 3), (0, 3)]
    TINY = arc(0, 0, 0.07, 0, 330, 11)                   # un rond de 0,14 mm : la pointe de 0,2 n'y entre pas

    def check(self, tp, n, reason, warned=True):
        self.assertEqual([d['reason'] for d in tp.skipped_pockets], [reason] * n)
        said = skipped_texts(tp)
        self.assertEqual(len(said), 1 if warned else 0, tp.warnings)
        if warned:
            self.assertIn(f'{n} poche(s)', said[0])

    def test_trop_petites_en_creux_et_en_relief(self):
        for relief in (False, True):
            with self.subTest(relief=relief):
                tiny = [moved(self.TINY, 8 + k, 3) for k in range(3)]
                forms = [moved(self.BIG, 2, 2)] + tiny if not relief else \
                    [moved([(0, 0), (6, 0), (6, 3), (0, 3)], 6, 2)] + tiny
                tp = engrave(forms, relief=relief)[3]
                self.check(tp, 3, 'trop petite', warned=not relief)
                if relief:                               # déjà dites par le contrôle des boucles du relief : une seule fois
                    self.assertEqual(len([w for w in tp.warnings if '3 boucle(s)' in w]), 1, tp.warnings)
                d = tp.skipped_pockets[0]
                self.assertEqual((set(d), d['trous']), ({'pts', 'trous', 'area', 'reason', 'left'}, []))
                poly = shapely.Polygon(d['pts'])
                self.assertTrue(poly.is_valid)
                self.assertAlmostEqual(d['area'], shapely.Polygon(self.TINY).area, delta=1e-4)
                self.assertAlmostEqual(poly.area, d['area'], delta=1e-4)
                self.assertTrue(any(poly.intersects(shapely.Point(8 + k, 3)) for k in range(3)))

    def test_derriere_un_goulet(self):
        # un rond de 0,18 au bout d'un canal de 0,05 : ni le canal ni le rond ne laissent entrer la pointe
        hole = shapely.union_all([shapely.box(-1, -1, 1, 1), shapely.box(0, -0.025, 2, 0.025), shapely.Point(2, 0).buffer(0.09)])
        tp = engrave([moved(r, 5, 5) for r in rings(hole)])[3]
        self.check(tp, 1, 'goulet')
        self.assertTrue(shapely.Polygon(tp.skipped_pockets[0]['pts']).intersects(shapely.Point(7, 5)))

    def test_les_ilots_et_le_cadre(self):
        # un filet de 0,12 mm autour d'un carré : la pointe n'y entre pas ; la poche a son îlot, la surface le déduit
        out, inner = [(0, 0), (3, 0), (3, 3), (0, 3)], [(0.12, 0.12), (2.88, 0.12), (2.88, 2.88), (0.12, 2.88)]
        forms = [moved(self.BIG, 2, 2), moved(out, 10, 2), moved(inner, 10, 2)]
        tp = engrave(forms, relief_band=False)[3]
        self.check(tp, 1, 'trop petite')
        (d,) = tp.skipped_pockets
        self.assertEqual(len(d['trous']), 1)
        self.assertAlmostEqual(d['area'], 9 - 2.76 ** 2, delta=1e-3)
        self.assertAlmostEqual(shapely.Polygon(d['pts'], d['trous']).area, d['area'], delta=1e-3)
        # le même filet est celui du cadre, ignoré : rien de sauté là
        tp = engrave(forms[1:], finish_skip_frame=True)[3]
        self.check(tp, 0, '', warned=False)

    def test_a_peine_plus_large_que_la_pointe(self):
        # un rond de 0,22 mm : la pointe de 0,2 n'y descendrait que de 0,04 ; pas de tour pour si peu, mais la poche est dite
        tp = engrave([moved(self.BIG, 2, 2), moved(arc(0, 0, 0.111, 0, 345, 23), 9, 3)])[3]
        self.check(tp, 1, 'trop petite')
        self.assertFalse([m for m in tp.moves if m.kind != 'rapid' and math.dist((m.x, m.y), (9, 3)) < 0.5])

    def test_gravee_a_une_autre_passe_n_est_pas_dite(self):
        # un rond de 0,152, pointe de 0,1, deux passes : refait à une passe, la dernière l'effleure
        dot = moved(arc(0, 0, 0.076, 0, 348.75, 31), 9, 3)
        tp = engrave([moved(self.BIG, 2, 2), dot], tip=0.1, depth=0.5, vcarve_step=0.25)[3]
        self.assertLess(min(m.z for m in tp.moves if m.kind != 'rapid' and math.dist((m.x, m.y), (9, 3)) < 0.1), -0.05)
        self.check(tp, 0, '', warned=False)

    def test_tout_grave_rien_a_dire(self):
        tp = engrave([moved(self.BIG, 2, 2), moved(arc(0, 0, 0.3, 0, 330, 11), 9, 3)])[3]
        self.check(tp, 0, '', warned=False)

    def test_jamais_d_effet_sur_les_mouvements(self):
        forms = [moved(self.BIG, 2, 2), moved(self.TINY, 9, 3)]
        with_it = engrave(forms)[3]
        self.assertTrue(with_it.skipped_pockets)
        self.assertEqual(moves_of(with_it), moves_of(engrave(forms[:1])[3]))

    def test_la_suite_liee_gardees_sans_avis(self):
        # 0,6 puis 0,2 liée, puis 0,04 liée : chaque pointe garde ses poches, seule la dernière en parle
        for relief in (False, True):
            with self.subTest(relief=relief):
                forms = [moved([(0, 0), (6, 0), (6, 3), (0, 3)] if relief else self.BIG, 2, 2), moved(self.TINY, 4 if relief else 9, 3),
                         moved(arc(0, 0, 0.04, 0, 330, 11), 5 if relief else 11, 3)]
                doc, setup, first, _tp = engrave(forms, tip=0.6, stock=0.1, vcarve_finish=True, relief=relief)
                same = dict(link_previous=True, relief_band=relief, finish_skip_frame=relief)
                setup.operations += [operation(tool(setup, 0.2), 1.5, **same), operation(tool(setup, 0.04), 0.5, **same)]
                M.store(doc, setup)
                tps = S.compute_all(doc, setup)
                self.assertEqual([len(tp.skipped_pockets) for tp in tps], [2, 2, 1])
                self.assertEqual([len(skipped_texts(tp)) for tp in tps[:2]], [0, 0])
                said = [w for w in tps[2].warnings if 'pas gravée(s)' in w or 'restée(s) pleine(s)' in w]
                self.assertEqual(len(said), 1, tps[2].warnings)
                setup.operations[2].enabled = False      # la dernière à l'arrêt : la deuxième le dit à son tour
                tps = S.compute_all(doc, setup)
                self.assertEqual(len(tps[1].skipped_pockets), 2)
                said = [w for w in tps[1].warnings if '1 poche(s) pas gravée(s)' in w or '1 boucle(s)' in w] if relief else \
                    [w for w in skipped_texts(tps[1]) if '2 poche(s)' in w] * 2
                self.assertEqual(len(said), 2, tps[1].warnings)     # (en relief, le contrôle des boucles en dit une)
                setup.operations[2].enabled = True       # … et s'en retrouve déchargée
                self.assertEqual(skipped_texts(S.compute_all(doc, setup)[1]), [])

    def test_gardees_par_la_memoire_des_parcours_et_par_la_session(self):
        doc, setup, _op, tp = engrave([moved(self.BIG, 2, 2), moved(self.TINY, 9, 3)])
        M.store(doc, setup)
        first, again = S.compute_all(doc, setup), S.compute_all(doc, setup)
        self.assertEqual(first[0].skipped_pockets, tp.skipped_pockets)
        self.assertEqual(again[0].skipped_pockets, tp.skipped_pockets)
        from vectordrive.ui import session
        (back,) = session.paths_from_bytes(session.paths_bytes([tp]))
        self.assertEqual(back.skipped_pockets, tp.skipped_pockets)
        self.assertEqual(moves_of(back), moves_of(tp))


class Sequence(unittest.TestCase):
    def chain(self, names='PRAo', **last):
        doc = drawing(names)
        setup = M.setup_of(doc)
        a, b, c = (tool(setup, t) for t in (0.6, 0.2, 0.1))
        opts = dict(link_previous=True, vcarve_step=0.25, ramp_angle=10.0, vcarve_walls=False)
        opts.update(last)
        setup.operations += [operation(a, 1.5, stock=0.1, vcarve_finish=True), operation(b, 1.5, link_previous=True),
                             operation(c, 0.5, **opts)]
        M.store(doc, setup)
        return doc, setup, S.compute_all(doc, setup)

    def test_les_trois_cones_gravent_tout(self):
        _doc, _setup, tps = self.chain()
        self.assertEqual(len(tps), 3)
        runs = list(zip(tps, (0.3, 0.1, 0.05)))
        # (part du V parfait, pointe nulle ; ces trois pointes laissent au mieux 9,3 %, 7,9 %, 9,3 % et 4,1 %)
        for name, limit in (('P', 0.1), ('R', 0.1), ('A', 0.14), ('o', 0.1)):
            with self.subTest(name):
                self.assertLess(left(runs, name), limit)

    def test_deux_passes_une_seule_mesure_de_la_matiere(self):
        doc, setup, tps = self.chain()
        with mock.patch.object(LP, 'remaining_only', wraps=LP.remaining_only) as once, \
                mock.patch.object(LP._Tiles, '__init__', autospec=True, side_effect=LP._Tiles.__init__) as maps:
            tp = S.compute_linked(doc, setup, setup.operations[2], tps[:2])
        self.assertEqual((once.call_count, maps.call_count), (1, 1))
        cotes = {round(m.z, 4) for m in tp.moves if m.kind != 'rapid'}
        self.assertTrue({-0.25, -0.5} <= cotes, sorted(cotes)[:5])

    def test_3d_uniquement_une_cote_commune_mesuree_une_fois(self):
        doc, setup, tps = self.chain(finish_3d_only=True)
        seen = []
        real = LP.cleared

        def spy(previous, st, z, tol, *a, **k):
            seen.append(z)
            return real(previous, st, z, tol, *a, **k)
        init = F._Bare.__init__

        def alone(self, prev, st, z, rt, tan_h, tol, memo=None):     # comme avant : chaque passe pour elle seule
            init(self, prev, st, z, rt, tan_h, tol)
        with mock.patch.object(LP, 'cleared', spy):
            new = moves_of(S.compute_linked(doc, setup, setup.operations[2], tps[:2]))
        levels = [z for z in seen if abs(z - round(z, 4)) > 1e-7]    # (les cotes de `_Bare` : 1 µm au-dessus)
        self.assertEqual(len(levels), len(set(levels)))
        self.assertGreater(len(levels), 4)
        with mock.patch.object(F._Bare, '__init__', alone):
            old = moves_of(S.compute_linked(doc, setup, setup.operations[2], tps[:2]))
        self.assertEqual(new, old)


class PasseEnZ(unittest.TestCase):
    """0,25 saisi dans « Passe en Z » : la gravure descendait en une fois à 0,5, sans le dire."""

    def setUp(self):
        self.doc = drawing('P')
        self.setup = M.setup_of(self.doc)
        self.op = operation(tool(self.setup, 0.1), 0.5, step_down=0.25, name='Gravure fine')
        self.setup.operations.append(self.op)

    def moves(self):
        return moves_of(S.compute(self.doc, self.setup, self.op, (0.0, 0.0)))

    def notes(self):
        from vectordrive.cam import preflight
        r = preflight.inspect(self.doc, self.setup, [S.compute(self.doc, self.setup, self.op, (0.0, 0.0))])
        return [(lv, t) for lv, t in r.notes if 'Passe en Z' in t and 'ne la lit pas' in t]

    def test_dite_avant_l_usinage(self):
        ((level, text),) = self.notes()
        self.assertEqual(level, 'attention')
        for part in ('Gravure fine', '0,25 mm', '0,5 mm sans palier', '« Passe en Z de la gravure »'):
            self.assertIn(part, text)

    def test_rien_a_dire(self):
        for kw in (dict(vcarve_step=0.25), dict(step_down=0.0), dict(step_down=0.5), dict(step_down=1.5)):
            with self.subTest(kw):
                self.setUp()
                for k, v in kw.items():
                    setattr(self.op, k, v)
                self.assertEqual(self.notes(), [])

    def test_le_parcours_ne_depend_pas_d_elle(self):
        one = self.moves()
        self.op.step_down = 0.0
        self.assertEqual(one, self.moves())

    def form(self, op):
        from PySide6.QtWidgets import QApplication
        from vectordrive.ui.cam_panel import FieldsDialog
        self.app = QApplication.instance() or QApplication([])
        dlg = FieldsDialog(None, 'Opération', op, doc=self.doc, tools=self.setup.tools)
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_masquee_dans_le_formulaire_et_gardee(self):
        before = self.moves()
        dlg = self.form(self.op)
        self.assertTrue(dlg.rows['step_down'][1].isHidden())
        self.assertTrue(dlg.rows['step_down'][0].isHidden())
        self.assertFalse(dlg.rows['vcarve_step'][1].isHidden())
        dlg.apply()
        self.assertEqual((self.op.step_down, self.op.vcarve_step), (0.25, 0.0))
        self.assertEqual(self.moves(), before)
        other = self.form(M.Operation(kind='poche', tool_id=self.op.tool_id, depth=0.5, step_down=0.25))
        self.assertFalse(other.rows['step_down'][1].isHidden())       # une poche la lit : toujours là
        self.assertFalse(other.rows['pass_depths'][1].isHidden())

    def test_profondeurs_des_passes(self):
        before = self.moves()
        self.op.step_down, self.op.pass_depths = 0.0, '0,3 0,2'
        self.assertEqual(self.moves(), before)
        dlg = self.form(self.op)
        self.assertTrue(dlg.rows['pass_depths'][1].isHidden())
        self.assertTrue(dlg.rows['pass_depths'][0].isHidden())
        dlg.apply()
        self.assertEqual(self.op.pass_depths, '0,3 0,2')
        from vectordrive.cam import preflight
        tps = [S.compute(self.doc, self.setup, self.op, (0.0, 0.0))]
        (text,) = preflight.unread_steps(self.setup, tps)
        for part in ('Gravure fine', '« 0,3 0,2 »', '0,5 mm sans palier', '« Passe en Z de la gravure »'):
            self.assertIn(part, text)
        self.op.vcarve_step = 0.25
        self.assertEqual(preflight.unread_steps(self.setup, tps), [])


class OperationVide(unittest.TestCase):
    """Un détourage dont la forme a été dégroupée : il ne produisait rien, et le cône d'après entrait en pleine matière."""

    def setUp(self):
        from vectordrive.cam import preflight
        self.PF = preflight
        self.doc = drawing('P')
        self.setup = M.setup_of(self.doc)
        mill = M.CamTool(name='Fraise 1', kind='fraise', diameter=1.0)
        self.setup.tools.append(mill)
        self.group = self.doc.layers[0].items[1]
        self.before = M.Operation(kind='contour', tool_id=mill.id, depth=1.5, side='exterieur', name='Détourage',
                                  items=[self.group.id])
        self.cone = operation(tool(self.setup, 0.6), 1.5, name='Cône')
        self.setup.operations += [self.before, self.cone]

    def ungroup(self):
        self.doc.layers[0].items[1:] = [Group(children=list(self.group.children))]

    def run_all(self, **kw):
        M.store(self.doc, self.setup)
        tps = S.compute_all(self.doc, self.setup)
        return tps, self.PF.inspect(self.doc, self.setup, tps, all_paths=tps), self.PF.safety(self.doc, self.setup, tps, **kw)

    def test_avec_sa_forme_rien_a_dire(self):
        tps, rep, safe = self.run_all()
        self.assertTrue(all(tp.moves for tp in tps))
        self.assertEqual((rep.blocking(), safe), ([], []))

    def test_forme_disparue_bloquant_et_le_cone_nomme(self):
        self.ungroup()
        tps, rep, safe = self.run_all()
        self.assertFalse(tps[0].moves)
        self.assertEqual(rep.blocking(), safe)               # même vérification coupée, et pour une série
        (text,) = safe
        for part in ('« Détourage » ne produit aucun parcours', 'ne sont plus dans le dessin', '« Cône »', '1,5 mm de profondeur en une passe'):
            self.assertIn(part, text)
        self.cone.vcarve_step = 0.5
        self.assertIn('0,5 mm de profondeur', self.run_all()[2][0])
        self.cone.enabled = False
        self.assertNotIn('ATTENTION', self.run_all()[2][0])

    def test_une_instruction_n_a_pas_de_forme(self):
        stop = M.Operation(kind='instruction', instruction='palpage_z', name='Pause', items=['disparu'])
        self.setup.operations.insert(0, stop)
        self.assertEqual([o.name for o in self.PF.lost_ops(self.doc, self.setup)], [])
        _tps, rep, safe = self.run_all()
        self.assertEqual((safe, [t for _lv, t in rep.notes if 'Pause' in t]), ([], []))

    def test_un_seul_avis(self):
        # avec « contours à rechoisir » (round 1416) : surfaçage et détourage, toutes leurs formes disparues, puis une sur deux
        self.setup.operations.insert(0, M.Operation(kind='surfacage', tool_id=self.before.tool_id, name='Plat', depth=0.1,
                                                    items=['disparu']))
        self.ungroup()
        _tps, rep, safe = self.run_all()
        for name in ('« Plat »', '« Détourage »'):
            said = [(lv, t) for lv, t in rep.notes if t.startswith(name)]
            self.assertEqual([lv for lv, _t in said], ['bloquant'], said)
            self.assertIn('ne sont plus dans le dessin', said[0][1])
            self.assertEqual([t for t in safe if t.startswith(name)], [said[0][1]])
        self.setup.operations.pop(0)
        self.before.items = [self.doc.layers[0].items[1].id, self.group.id]
        _tps, rep, safe = self.run_all()
        said = [(lv, t) for lv, t in rep.notes if t.startswith('« Détourage »')]
        self.assertEqual([lv for lv, _t in said], ['attention'], said)
        self.assertIn('contours à rechoisir', said[0][1])
        self.assertEqual(safe, [])

    def test_desactivee_ou_a_l_arret_voulu(self):
        self.ungroup()
        tps = self.run_all()[0]
        tps[0].on = False
        self.assertEqual(self.PF.safety(self.doc, self.setup, tps[1:], all_paths=tps), [])
        self.before.enabled = False
        self.assertEqual(self.run_all()[2], [])

    def test_vide_autrement_avis_seulement(self):
        # forme là mais ouverte : pas bloquant, la raison et le cône dits ; liée et rien à reprendre : pas d'alarme
        line = Shape(path=geom.Path([geom.polyline([(1, 1), (3, 1)], closed=False)]))
        self.doc.layers[0].items.append(line)
        self.before.items = [line.id]
        _tps, rep, safe = self.run_all()
        self.assertEqual((safe, rep.blocking()), ([], []))
        (text,) = [t for lv, t in rep.notes if 'ne produit aucun parcours' in t]
        self.assertIn('aucun contour fermé', text)
        self.assertIn('« Cône »', text)

    def test_panneau_ligne_et_compte_rendu(self):
        from PySide6.QtWidgets import QApplication
        from vectordrive.ui.main_window import MainWindow
        self.app = QApplication.instance() or QApplication([])
        win = MainWindow()
        self.addCleanup(win.deleteLater)
        self.ungroup()
        M.store(self.doc, self.setup)
        win.set_document(self.doc) if hasattr(win, 'set_document') else win.canvas.set_document(self.doc)
        panel = win.cam_panel
        panel.refresh()
        row = panel.ops.item(0, 0)
        self.assertIn('⚠', row.text())
        self.assertIn('aucune forme', row.text())
        self.assertIn('ne sont plus dans le dessin', row.toolTip())
        self.assertNotIn('⚠', panel.ops.item(1, 0).text())
        panel.compute()
        self.assertIn('« Détourage » ne produit aucun parcours : ses formes', panel.info.text())
        # arrêté exprès (parcours décoché) : le compte rendu ne le redit pas
        panel.toolpaths[0].on = False
        panel._report()
        self.assertNotIn('« Détourage » ne produit', panel.info.text())


if __name__ == '__main__':
    unittest.main()
