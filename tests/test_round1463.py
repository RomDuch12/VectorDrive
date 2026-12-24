"""Round « rtroch » (demande du 23/12 : « passe en rust tout ce qui fait gagner ressources et réactivité ») : l'usinage
trochoïdal par le moteur natif (`cam/troch_native.py`) rend les mêmes parcours, au bit près, que le code Python ; l'index
des formes se relit et se compare plus vite, mêmes fiches gardées et mêmes ressemblances."""
import copy
import math
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: F401,E402

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.cam import model as M, strategies as S, troch_native as TN, trochoidal as T  # noqa: E402
from vectordrive.core import geom, shape_index as SI  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

NATIF = 'moteur natif sans l’usinage trochoïdal : repli Python seul'


def python():
    """Le code Python, comme sans moteur natif."""
    return mock.patch.object(TN, 'NATIVE', None)


def forget():
    T.step_of.cache_clear()
    T._step.cache_clear()


def reglages(D=6.0, angle=60.0):
    return T.SimpleNamespace(D=D, R=D / 2, angle=angle, loop=D / 4, left=0.0, corner_step=1.0, shape='d')


def degage(r, n, D=6.0, ccw=True):
    """Un `Clearing` de `n` disques qui se suivent."""
    cl = T.Clearing(reglages(D), ccw)
    x = y = 0.0
    for k in range(n):
        cl.add(x, y, r.choice([0.0, r.uniform(0.01, D), r.uniform(0.5, D)]), k - 1 if k else None)
        x += r.uniform(-D, D) / 3
        y += r.uniform(-D, D) / 3
    return cl


def job(contours, D=4.0, closed_hole=None, **k):
    doc = Document()
    doc.plate = Plate(x=-10, y=-10, width=90, height=70, thickness=20)
    doc.add(Shape(path=geom.Path(contours)))
    ids = [doc.layers[0].items[0].id]
    if closed_hole:
        doc.add(Shape(path=geom.Path([geom.circle(*closed_hole)])))
    s = M.CamSetup()
    s.tools = [M.CamTool(name='F', kind='fraise', diameter=D, cut_length=12.0, number=1, feed=1000.0, plunge=200.0,
                         spindle=12000.0, step_down=1.0, flutes=3)]
    s.operations = [M.Operation(name='T', kind='trochoidal', tool_id=s.tools[0].id, items=ids,
                                **{'depth': 4.0, 'troch_mode': 'manuel', **k})]
    return doc, s, s.operations[0]


def trace(j):
    """Tout ce que le calcul rend, valeurs en hexadécimal, types compris."""
    forget()
    tp = S.compute(*j)

    def h(v):
        return None if v is None else (type(v).__name__, float(v).hex())
    return [(m.kind, h(m.x), h(m.y), h(m.z), h(m.cx), h(m.cy), type(m.fin).__name__, float(m.fin or 0))
            for m in tp.moves], list(tp.warnings), list(tp.skipped_pockets)


L = [(0, 0), (40, 0), (40, 14), (22, 14), (18, 30), (0, 34)]
FORMES = {
    'poche auto': lambda: job([geom.polyline(L, True), geom.circle((9, 10), 3)], troch_geom='poche',
                              troch_mode='auto'),
    'poche ronde, boucles rondes': lambda: job([geom.circle((20, 20), 11)], troch_geom='poche', troch_loop='cercle'),
    'poche, trou percé': lambda: job([geom.polyline(L, True)], closed_hole=((20, 8), 3), troch_geom='poche',
                                     troch_entry='trou'),
    'poche en avalant à l’envers, rampe': lambda: job([geom.polyline(L, True)], troch_geom='poche', climb=False,
                                                      troch_entry='rampe', troch_by='angle', troch_angle=40.0),
    'rainure, angles lents': lambda: job([geom.polyline(L, False)], troch_slot=7.0, troch_corner_step=50.0,
                                         troch_fin_n=1),
    'rainure, trou de côté': lambda: job([geom.polyline(L, False)], closed_hole=((1, 0.4), 2.6), troch_slot=9.0,
                                         troch_entry='trou'),
    'rainure depuis dehors': lambda: job([geom.polyline(L, False)], troch_slot=7.0, troch_entry='dehors'),
    'détourage à pontets': lambda: job([geom.polyline(L, True)], troch_geom='detourage', side='exterieur', tabs=2,
                                       tab_width=3.0, tab_height=1.0, troch_fin_n=1),
    'détourage dedans': lambda: job([geom.polyline(L, True)], troch_geom='detourage', side='interieur', troch_slot=6.0),
}


class Parcours(unittest.TestCase):
    @unittest.skipUnless(TN.ready(), NATIF)
    def test_memes_parcours(self):
        for nom, f in FORMES.items():
            with self.subTest(nom):
                got = trace(f())
                with python():
                    want = trace(f())
                self.assertGreater(len(want[0]), 100)
                self.assertEqual(got, want)

    @unittest.skipUnless(TN.ready(), NATIF)
    def test_le_moteur_sert_vraiment(self):
        """Aucun appel ne retombe dans le code Python sur une poche ordinaire."""
        with mock.patch.object(T, '_largest', side_effect=AssertionError('repli')), \
                mock.patch.object(T, 'engagement', wraps=T.engagement) as e:
            trace(FORMES['poche auto']())
        self.assertLess(e.call_count, 5)                 # l'angle affiché seulement, jamais une recherche de pas

    def test_repli(self):
        with python():
            self.assertFalse(TN.ready())
            self.assertGreater(len(trace(FORMES['rainure, angles lents']())[0]), 100)
        if TN.NATIVE is not None:                        # des fonctions de calcul qui diffèrent : au code Python
            faux = mock.Mock(wraps=TN.NATIVE)
            faux.troch_math = lambda x, y: (0.0, 0.0, 0.0, 0.0)
            with mock.patch.object(TN, 'NATIVE', faux), mock.patch.object(TN, '_SAME_MATH', None):
                self.assertFalse(TN.ready())


@unittest.skipUnless(TN.ready(), NATIF)
class Fonctions(unittest.TestCase):
    def same(self, f):
        got = f()
        with python():
            want = f()
        self.assertEqual(got, want)
        return got

    def test_pas_et_agrandissements(self):
        r = random.Random(1)
        for _ in range(400):
            R = r.uniform(0.2, 10)
            ra, angle = r.choice([r.uniform(0, 3) * R, r.uniform(0, 0.05) * R]), r.uniform(5, 120)

            def f():
                forget()
                return float(T.step_of(angle, ra, R)).hex(), float(T.widening(angle, ra, 2 * R, R)).hex()
            self.same(f)
        for v in (0.0, 1e-9, 90.0, 180.0, 360.0):
            self.same(lambda: (forget(), T.step_of(v, 1.0, 3.0), T.widening(v, 0.0, 5.0, 3.0))[1:])

    def test_agrandir_sur_place(self):
        r = random.Random(2)
        for _ in range(25):
            ra, most, angle = r.uniform(0.2, 3), r.uniform(3, 9), r.uniform(20, 100)

            def f():
                cl = T.Clearing(reglages(6.0, angle), True)
                cl.add(1.0, 2.0, ra, None)
                cl.pos = (1.0 + ra, 2.0)
                cl.swell(0, most)
                return cl.out, cl.C[:cl.n].tolist()
            self.same(f)

    def test_degage(self):
        r = random.Random(3)
        cas = set()
        for k in range(300):
            cl = degage(r, r.choice([1, 2, 8, 60, 700]), r.choice([0.5, 3.0, 12.0]), r.random() < .5)
            D = cl.s.D
            P = np.array([[r.uniform(-4, 4) * D, r.uniform(-4, 4) * D] for _ in range(r.choice([1, 5, 90]))])
            c = cl.C[r.randrange(cl.n)]
            P[0] = c[0] + c[2], c[1]                     # juste sur un bord
            a, b = tuple(P[0]), tuple(c[:2] + [r.uniform(-1, 1) * D, r.uniform(-.1, .1) * D])
            x, y, rad = c[0] + r.uniform(-1, 1) * D, c[1], r.uniform(0.01, 1) * D
            own = r.randrange(cl.n)
            self.same(lambda: cl.gap(P).tolist())
            self.same(lambda: cl.holder(P[-1]))
            cas.add(self.same(lambda: cl.free_line(a, b)))
            self.same(lambda: cl.free_line(a, a))
            cas.add(self.same(lambda: tuple(cl.free_run(x, y, rad)))[0])
            self.same(lambda: tuple(cl.free_run(x, y, rad, own)))
        self.assertTrue({True, False} <= cas and {0, 1, 2} <= {int(c) for c in cas})

    def test_valeurs_limites(self):
        """Rien de dégagé, valeur non finie ou démesurée : la réponse du code Python, sans panique."""
        cl = T.Clearing(reglages(), True)
        self.assertEqual(cl.gap(np.zeros((3, 2))).tolist(), [math.inf] * 3)
        cl.add(0.0, 0.0, 2.0, None)
        with np.errstate(all='ignore'):
            for v in (math.nan, math.inf, 1e300, 1e9):
                P = np.array([[0.0, 0.0], [v, 1.0]])
                self.assertIsNone(TN.gap(cl.C, cl.n, P, 6.0))
                self.assertIsNone(TN.free_line(cl.C, cl.n, (0, 0), (v, 0), (6, 6), 6.0, T.EPS))
                self.assertIsNone(TN.free_run(cl.C, cl.n, v, 0.0, 1.0, True, 6.0, T.EPS))
                got = cl.gap(P)
                with python():
                    self.assertEqual(repr(got.tolist()), repr(cl.gap(P).tolist()))
        for mal in (np.zeros((4, 2)), np.zeros(3)):
            with self.assertRaises(ValueError):
                TN.NATIVE.troch_gap(mal, 1, np.zeros((1, 2)), 6.0)
        with self.assertRaises(ValueError):              # plus de disques que le tableau n'en a
            TN.NATIVE.troch_gap(cl.C, 1000, np.zeros((1, 2)), 6.0)

    def test_distance_aux_lignes(self):
        r = random.Random(4)
        for k in range(60):
            lines = [[(r.uniform(-50, 50), r.uniform(-50, 50)) for _ in range(r.choice([2, 3, 17, 18, 200]))]
                     for _ in range(r.choice([1, 1, 3]))]
            lines[0].insert(1, lines[0][0])              # un segment nul
            g = shapely.LineString(lines[0]) if len(lines) == 1 else shapely.MultiLineString(lines)
            P = np.array([[r.uniform(-80, 80), r.uniform(-80, 80)] for _ in range(80)] + lines[0][:3])
            want = shapely.distance(shapely.points(P), g).tolist()
            self.assertEqual(TN.distances(P, g).tolist(), want)
            rim = T.Rim(g, 7.0, -1.0)
            self.assertEqual([rim(x, y) for x, y in P.tolist()], [7.0 - d for d in want])
        for g in (shapely.LineString(), shapely.box(0, 0, 1, 1), shapely.Point(1, 2)):
            self.assertIsNone(TN.wall(g))


# --- l'index des formes --------------------------------------------------------------------------------------------
def valide_avant(sig) -> bool:
    """`_valid_sig` telle qu'avant ce round."""
    if not isinstance(sig, dict):
        return False
    for key, bins in (('d2', SI.D2_BINS), ('rad', SI.RADIAL_BINS), ('ori', SI.STROKE_BINS), ('det', SI.DETAIL_BINS),
                      ('box', 4)):
        v = sig.get(key)
        if v is not None and not (isinstance(v, list) and len(v) == bins and all(
                isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in v)):
            return False
    w = sig.get('words')
    if w is not None and not (isinstance(w, list) and len(w) <= SI.MAX_WORDS and all(isinstance(x, str) for x in w)):
        return False
    if isinstance(sig.get('v', 1), bool) or not isinstance(sig.get('v', 1), int):
        return False
    try:
        nums = [sig[k] for k in ('n', 'holes', 'w', 'h', 'size', 'axes', 'fill')]
        ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in nums)
        ok = ok and isinstance(sig['eta'], list) and len(sig['eta']) == 7 and isinstance(sig['main'], list) \
            and len(sig['main']) >= 4 and len(sig['main']) % 2 == 0 and isinstance(sig['center'], list) \
            and len(sig['center']) == 2 and all(isinstance(v, (int, float)) for v in sig['eta'] + sig['main']
                                                + sig['center'])
    except (KeyError, TypeError):
        return False
    return bool(ok)


def dessin(r):
    out = []
    for _ in range(r.randint(1, 3)):
        x, y, q, n = r.uniform(0, 100), r.uniform(0, 100), r.uniform(10, 40), r.randint(3, 8)
        pts = [(x + q * r.uniform(.4, 1) * math.cos(6.28 * i / n), y + q * r.uniform(.4, 1) * math.sin(6.28 * i / n))
               for i in range(n)]
        out.append(Shape(path=geom.Path([geom.polyline(pts, r.random() < .8), geom.circle((x, y), 3)])))
    return out


class Index(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = random.Random(5)
        cls.P = SI.Params().clean()
        cls.sigs = [SI.signature(dessin(r), cls.P) for _ in range(40)]
        cls.recs = [{'path': f'C:/x/{i}.vnd', 'sig': s, 'p': cls.P.digest()} for i, s in enumerate(cls.sigs)]

    def test_fiche_abimee(self):
        r = random.Random(6)
        bad = [math.nan, math.inf, -math.inf, True, None, 'x', [1], 1e308, 3, 2.5, -0.0]
        seen = set()
        for k in range(3000):
            s = copy.deepcopy(self.sigs[k % len(self.sigs)])
            for _ in range(r.randint(0, 2)):
                key = r.choice(sorted(s))
                v = s[key]
                if isinstance(v, list) and v and r.random() < .8:
                    v[r.randrange(len(v))] = r.choice(bad)
                    if r.random() < .2:
                        v[:2] = [1e308, 1e308]           # finies, leur somme non
                elif r.random() < .3:
                    del s[key]
                else:
                    s[key] = r.choice(bad)
            want = valide_avant(s)
            seen.add(want)
            self.assertEqual(SI._valid_sig(s), want, s)
        self.assertEqual(seen, {True, False})

    def test_silhouette_gardee(self):
        """Changer un poids ne compare pas à nouveau ; une autre silhouette, l'orientation ou le miroir, si — toujours
        la réponse d'un index neuf."""
        b = SI.Batch(self.recs)
        with mock.patch.object(SI.Batch, '_compare', autospec=True, side_effect=SI.Batch._compare) as f:
            for q in self.sigs[:3]:
                b.best(q, SI.Match())
                n = f.call_count
                b.best(q, SI.Match(w_contour=1.0, severity=1.0, w_fill=0.0))
                self.assertEqual(f.call_count, n)
        for q in (self.sigs[0], dict(self.sigs[0], closed=not self.sigs[0]['closed']), self.sigs[7]):
            for rot in (True, False):
                for mir in (True, False):
                    m = SI.Match(rotation=rot, mirror=mir)
                    got = b._contour(q, m)
                    self.assertEqual(got.tolist(), SI.Batch(self.recs)._contour(q, m).tolist())
                    got[:] = -1                          # une copie : l'appelant peut y écrire
                    self.assertEqual(b._contour(q, m).tolist(), SI.Batch(self.recs)._contour(q, m).tolist())
                    one = [SI.contour_similarity(q, r['sig'], m) for r in self.recs]
                    np.testing.assert_allclose(b._contour(q, m), one, atol=1e-6)


if __name__ == '__main__':
    unittest.main()
