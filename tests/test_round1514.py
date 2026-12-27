"""Round « nvite » (26/12, « invest debug rust improve ») : les attentes restantes, sans rien changer aux résultats.
Étape liée au parcours précédent : le moteur natif répond oui ou non (`TileMap.keeps`, `over`) sans tout mesurer.
Gravure laser remplie : ses traits écrits d'une traite (`strategies.cut_strokes`). Ligne médiane : points dans une
région par le moteur natif (`usin_native.inside_at`). Aligner des milliers d'objets : par paquets. Lancement : numpy, le
réseau et les fils de calcul chargés à leur premier emploi, un seul filtre d'événements sur l'application
(`ui/fields.share`), couleurs des icônes retenues par thème.
Les essais comparent aux calculs d'avant, gardés dans les replis Python ou recopiés ici."""
import math
import os
import pathlib
import random
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'nvite.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from PySide6.QtCore import QEvent, QObject  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import advanced as A, linkprev as L, simulate as SIM  # noqa: E402
from vectordrive.cam import stamp_native as NS, strategies as S, usin_native as U  # noqa: E402
from vectordrive.cam.model import CamSetup, CamTool, Move, Operation, Toolpath  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]


def moves_of(tp) -> list:
    return [(m.kind, m.x, m.y, m.z, m.cx, m.cy, m.fin) for m in tp.moves]


class Tuiles(unittest.TestCase):
    """L'étape liée : les deux questions du tri, contre la mesure entière faite par numpy."""

    def setUp(self):
        if NS.NATIVE is None:
            self.skipTest('moteur natif absent')

    def tool(self, rnd) -> CamTool:
        kind = rnd.choice(('fraise', 'boule', 'conique', 'conique', 'conique'))
        return CamTool(name='t', kind=kind, diameter=rnd.choice((.5, 1.0, 6.0)), tip=rnd.choice((0.0, .1, .2)),
                       angle=rnd.choice((10.0, 30.0, 60.0, 120.0)))

    def segment(self, rnd, side: float, deep: float) -> tuple:
        a = (rnd.uniform(0, side), rnd.uniform(0, side), -rnd.uniform(0, deep))
        k = rnd.randrange(5)
        if k == 0:                                       # plongée
            return a, (a[0], a[1], -rnd.uniform(0, deep))
        if k == 1:                                       # presque rien, ou rien
            return a, (a[0] + rnd.choice((0.0, 1e-4)), a[1], a[2])
        if k == 2:                                       # à plat
            return a, (a[0] + rnd.uniform(-.5, .5), a[1] + rnd.uniform(-.5, .5), a[2])
        if k == 3:                                       # raide, sort de la matière
            return a, (a[0] + rnd.uniform(-.5, .5), a[1], rnd.uniform(0, .5))
        return a, (rnd.uniform(0, side), rnd.uniform(0, side), -rnd.uniform(0, deep))

    def test_answers_are_those_of_the_measure(self):
        kept = asked = missing = 0
        for seed in range(60):
            rnd = random.Random(seed)
            tool, before = self.tool(rnd), self.tool(rnd)
            res, side, deep = rnd.choice((.0125, .025)), rnd.choice((.5, 3.0, 8.0)), rnd.choice((.05, .3, 1.0))
            pieces = [(*self.segment(rnd, side, deep), 0) for _ in range(8)]
            H = L._Tiles(pieces, tool, res)
            if seed % 5 == 0 and len(H.tiles) > 1:       # une tuile qui manque : de la matière
                H.tiles.pop(rnd.choice(list(H.tiles)))
                H.block = np.stack(list(H.tiles.values()))
                H.tiles = {k: H.block[n] for n, k in enumerate(H.tiles)}
            ref, nat = H.copy(), H.native()
            ref.native = lambda: None                    # la même carte, par numpy
            reach = SIM.cut_radius_of(tool, max(tool.body_diameter() / 2, res / 2), res)
            first = SIM.cut_radius_of(before, max(before.body_diameter() / 2, res / 2), res)
            nt, nr = NS.tool_of(tool), NS.reach_of(reach)
            with mock.patch.object(NS, 'NATIVE', None):
                for _ in range(rnd.choice((0, 12))):     # de la matière déjà enlevée
                    a, b = self.segment(rnd, side, deep)
                    ref.stamp(a, b, before, first(-min(a[2], b[2])))
            H.block[:] = ref.block
            for a, b in [p[:2] for p in pieces] + [self.segment(rnd, side, deep) for _ in range(4)]:
                rc, steep = reach(-min(a[2], b[2])), abs(b[2] - a[2]) > L.DZ_STEP

                def gain(p, q, r):
                    return max((L._gain(s) for s in ref.surfaces(p, q, tool, r)), default=0.0)
                with mock.patch.object(NS, 'NATIVE', None):
                    want = gain(a, b, rc) > L.TOL_Z or steep and L._steep_gain(a, b, reach, gain) > L.TOL_Z
                    most = L._gain_on(ref, a, b, tool, rc, 0, 0, 0)
                got = nat.keeps(*a, *b, rc, steep, L.DZ_STEP, nr, nt, L.TOL_Z)
                self.assertEqual(got, bool(want), (seed, a, b))
                missing += math.isinf(most)
                for lim in (L.TOL_Z, L.LINK_TOL, 0.0, min(most, 9.0), min(math.nextafter(most, math.inf), 9.0)):
                    self.assertEqual(L._over(H, a, b, tool, rc, 0, 0, 0, lim), most > lim, (seed, a, b, lim))
                asked, kept = asked + 1, kept + got
                if got:
                    nat.apply(*a, *b, rc, nt)
                    for old, new in (s[:2] for s in ref.surfaces(a, b, tool, rc)):
                        np.minimum(old, new, out=old)
                    self.assertEqual(H.block.tobytes(), ref.block.tobytes(), (seed, a, b))
        self.assertGreater(kept, 100)
        self.assertGreater(asked - kept, 100)
        self.assertGreater(missing, 10)

    def linked(self):
        """Des traits au cône par-dessus un dégrossi qui n'en a pris qu'une partie."""
        rnd = random.Random(4)
        cone = CamTool(id='v', name='V', kind='conique', diameter=6.0, tip=.2, angle=30.0, number=2)
        mill = CamTool(id='f', name='F', kind='fraise', diameter=1.0, number=1)
        rough, fine = Toolpath(op_id='a', tool_id='f'), Toolpath(op_id='b', tool_id='v')
        for tp, z, step in ((rough, -.3, 1.7), (fine, -.25, .23)):
            for k in range(int(6 / step)):
                y = k * step
                tp.moves += [Move('rapid', 0.0, y, 2.0), Move('plunge', 0.0, y, z)]
                tp.moves += [Move('feed', x / 2, y + rnd.uniform(-.05, .05), z + rnd.uniform(-.02, .02))
                             for x in range(1, 13)]
                tp.moves.append(Move('rapid', 6.0, y, 2.0))
        setup = CamSetup(tools=[mill, cone], operations=[
            Operation(id='a', name='a', kind='poche', tool_id='f', depth=.3),
            Operation(id='b', name='b', kind='vcarve', tool_id='v', depth=.35, link_previous=True)])
        return fine, [rough], setup, setup.operations[1]

    def test_same_moves_with_an_older_engine(self):
        """Un moteur natif d'avant ces questions (pas de `StampReach`) : la mesure entière, les mêmes mouvements."""
        self.assertTrue(hasattr(NS.NATIVE, 'StampReach'))
        got = L.remaining_only(*self.linked())
        with mock.patch.object(NS, 'reach_of', lambda reach: None):
            old = L.remaining_only(*self.linked())
        with mock.patch.object(NS, 'NATIVE', None):
            plain = L.remaining_only(*self.linked())
        feeds, whole = (sum(m.kind == 'feed' for m in tp.moves) for tp in (got, self.linked()[0]))
        self.assertTrue(50 < feeds < whole, (feeds, whole))
        self.assertEqual(moves_of(got), moves_of(old))
        self.assertEqual(moves_of(got), moves_of(plain))
        self.assertEqual(got.warnings, old.warnings)


class Laser(unittest.TestCase):
    def test_strokes_like_chains(self):
        """Les traits d'une gravure laser remplie : les mouvements de `cut_chain`, un par un."""
        class Own(S.Emitter):                            # un émetteur à soi : `cut_chain`, comme avant
            pass
        for seed in range(80):
            rnd = random.Random(seed)
            p = [(rnd.uniform(0, 9), rnd.uniform(0, 9)) for _ in range(40)]
            rows = [[(a, rnd.choice((a, b, b, b, (a[0] + 1e-10, a[1])))) for a, b in zip(p[k::4], p[k + 1::4])]
                    for k in range(4)] + [[]]
            safe, clear = rnd.choice(((5.0, 1.0), (0.0, 0.0), (2.0, 2.0)))
            z = rnd.choice((0.0, -.1, clear))
            out = []
            for cls in (S.Emitter, S.Emitter, Own):
                em = cls(types.SimpleNamespace(safe_z=safe, clear_z=clear), None)
                em.fin = bool(seed % 3 == 0)
                if seed % 2:
                    em.travel(1.0, 1.0)
                if len(out) == 1:
                    n = sum(S.cut_chain(em, c, False, [z]) is None for row in rows for c in row)
                else:
                    n = S.cut_strokes(em, rows, z)
                out.append((moves_of(em), em.pos, n))
            self.assertEqual(out[0], out[1], seed)
            self.assertEqual(out[2], out[1], seed)


class Regions(unittest.TestCase):
    def test_points_inside_like_shapely(self):
        if not hasattr(U.NATIVE, 'usin_inside_at'):
            self.fail('moteur natif sans `usin_inside_at`') if U.NATIVE is not None else self.skipTest('moteur absent')
        for seed in range(150):
            rnd, r = random.Random(seed), np.random.default_rng(seed)
            parts = []
            for _ in range(rnd.randrange(1, 7)):
                x, y = rnd.uniform(-20, 20), rnd.uniform(-20, 20)
                disc = shapely.Point(x, y).buffer(rnd.uniform(1, 6), quad_segs=rnd.randrange(1, 30))
                parts.append(rnd.choice((
                    disc, disc.difference(shapely.Point(x + .3, y).buffer(.7)), shapely.box(round(x), round(y),
                                                                                         round(x) + 4, round(y) + 2),
                    shapely.Polygon([(x, y), (x + 5, y + 1e-9), (x + 5, y + 3)]))))
            reg = shapely.union_all(parts)
            c = shapely.get_coordinates(reg)
            P = np.concatenate((r.uniform(-30, 30, (1500, 2)), c, np.nextafter(c, 99), np.nextafter(c, -99),
                                (c[:-1] + c[1:]) / 2,
                                np.column_stack((r.uniform(-30, 30, 400), r.choice(c[:, 1], 400))),
                                np.column_stack((r.choice(c[:, 0], 400), r.uniform(-30, 30, 400))),
                                [(math.nan, 0.0), (math.inf, 1.0), (1e300, -1e300), (1e12, 3.0)]))
            got = U.inside_at(reg, P)
            self.assertIsNotNone(got)
            self.assertTrue(np.array_equal(got, shapely.contains_xy(reg, P[:, 0], P[:, 1])), seed)
        self.assertIsNone(U.inside_at(reg, P[:10]), 'peu de points : shapely')

    def test_sorted_points(self):
        r = np.random.default_rng(1)
        for n in (0, 1, 2, 500):
            P = np.round(r.uniform(-2, 2, (n, 2)), 1)
            self.assertTrue(np.array_equal(A._sorted_points(P), np.unique(P, axis=0) if n else P))


class Objets(unittest.TestCase):
    """Aligner des milliers d'objets."""

    def segment(self, rnd):
        p = [(rnd.uniform(-9, 9), rnd.uniform(-9, 9)) for _ in range(4)]
        k = rnd.randrange(3)
        if k == 0:
            return geom.Line(*p[:2])
        if k == 1:
            return geom.Conic(*p[:3], rnd.uniform(.2, 2))
        return geom.Cubic(*p)

    def test_moved_by_batches(self):
        """Une matrice par forme : les formes et les tracés d'affichage d'avant, sans un tour par forme."""
        from PySide6.QtGui import QTransform

        from vectordrive.ui import canvas as C
        rnd, jobs, want = random.Random(3), [], []
        for k in range(1200):
            s = Shape(path=geom.Path([geom.Contour([self.segment(rnd) for _ in range(3)], False)]))
            s.path.length(), s.path.bbox()
            m = geom.Affine.rotation(k * .1) if k % 3 else geom.Affine.translation(k * .5, -1.0)
            jobs.append((s, m, (s.path, C.to_qpath(s.path), None) if k % 2 else None))
            want.append(s.transformed(m))
        real, calls = C._transformed_shapes, []

        def spy(*a, **k):
            calls.append(len(a[0]))
            return real(*a, **k)
        with mock.patch.object(C, '_transformed_shapes', spy):
            got = C._transformed_each(jobs)
        self.assertEqual(sum(calls), 1200)
        self.assertLess(len(calls), 10)
        for (t, e), w, (_s, m, before) in zip(got, want, jobs):
            self.assertEqual((repr(t.path), t.id, t.path.length(), t.path.bbox()),
                             (repr(w.path), w.id, w.path.length(), w.path.bbox()))
            self.assertEqual(e is None, before is None)
            if e is not None:
                self.assertEqual(e[1], QTransform(m.a, m.b, m.c, m.d, m.e, m.f).map(before[1]))


class Filtre(unittest.TestCase):
    """Un seul filtre posé sur l'application ; les autres lui sont confiés, servis comme Qt le ferait."""

    def test_order_errors_and_forgotten(self):
        from vectordrive.ui import fields
        said, key, wheel = [], QEvent.Type.KeyPress, QEvent.Type.Wheel

        class Watch(QObject):
            def __init__(self, name, answer=False):
                super().__init__()
                self.name, self.answer = name, answer

            def eventFilter(self, _obj, _ev):            # noqa: N802 (API Qt)
                said.append(self.name)
                if self.answer is None:
                    raise ValueError(self.name)
                return self.answer
        f, target = fields.NumericInputFilter(), QObject()
        first, broken, last = Watch('premier'), Watch('fautif', None), Watch('dernier')
        for w in (first, broken, last):
            f.share(w, (key, wheel))
        with mock.patch.object(sys, 'excepthook') as hook:
            self.assertFalse(f.eventFilter(target, QEvent(key)))
        self.assertEqual(said, ['dernier', 'fautif', 'premier'])                # le dernier posé, le premier servi
        self.assertEqual(hook.call_count, 1)                                    # dite, et le suivant est servi
        f.share(first, (key,))                                                  # reposé : une fois, devant
        broken.answer, last.answer = False, True
        said.clear()
        self.assertTrue(f.eventFilter(target, QEvent(key)))
        self.assertEqual(said, ['premier', 'dernier'])                          # il l'a pris : les autres, non
        said.clear()
        f.eventFilter(target, QEvent(QEvent.Type.Show))
        self.assertEqual(said, [], 'un genre d’événement que personne n’a demandé')
        from shiboken6 import delete
        for w in (first, broken, last):
            delete(w)
        self.assertFalse(f.eventFilter(target, QEvent(key)))
        self.assertEqual(said, [])

    def test_shared_only_when_there(self):
        from vectordrive.ui import fields
        who, host = QObject(), mock.Mock()
        with mock.patch.object(fields, '_FILTER', None):
            fields.share(host, who, (QEvent.Type.Show,))
        host.installEventFilter.assert_called_once_with(who)


class Icones(unittest.TestCase):
    def test_colours_kept_by_theme(self):
        """La palette d'un thème n'est calculée qu'une fois, et celle d'un autre thème n'est pas la sienne ; revenir à
        une palette rend ses couleurs, sans celles d'entre-temps."""
        from vectordrive.ui import icons, theme
        light = {'icon': '#112233', 'icon_accent': '#445566', 'ribbon': '#f0f0f0', 'window': '#ffffff'}
        dark = {**light, 'icon': '#ddeeff', 'ribbon': '#202020'}
        bare = {'ribbon': '#f0f0f0'}                     # sans encre à lui : suit la fenêtre, jamais gardé
        odd = {**light, 'icon_' + tuple(icons.TEINTES)[0]: ['#fff']}   # une couleur qui n'est pas un texte
        seen, asked, real = {}, [], icons._inks

        def inks():
            asked.append(1)
            return real()
        with mock.patch.object(icons, '_LUES', {}), mock.patch.object(icons, '_inks', inks):
            for name, colors, n in (('clair', light, 1), ('sombre', dark, 1), ('nu', bare, 4), ('bizarre', odd, 4)):
                asked.clear()
                with mock.patch.object(theme, 'current', lambda c=colors: types.SimpleNamespace(colors=c)):
                    got = {icons._palette() for _ in range(4)}
                self.assertEqual((len(got), len(asked)), (1, n), name)
                seen[name] = got.pop()
        self.assertEqual(seen['clair'][:2], ('#112233', '#445566'))
        self.assertEqual(seen['sombre'][0], '#ddeeff')
        self.assertNotEqual(seen['clair'][2:], seen['sombre'][2:])
        pal = seen['clair']
        with mock.patch.object(icons, '_CHARGES', {}):
            icons._charge(pal)
            first = {k: v.name() for k, v in icons._PAL.items()}
            icons._charge(seen['sombre'])
            self.assertNotEqual({k: v.name() for k, v in icons._PAL.items()}, first)
            icons._charge(pal)
            self.assertEqual({k: v.name() for k, v in icons._PAL.items()}, first)


LAUNCH = """
import os, sys
sys.path.insert(0, os.getcwd())
import tests
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox
from PySide6.QtCore import QEvent, Qt
app = QApplication([])
from vectordrive.ui.main_window import MainWindow
from vectordrive.ui import fields
w = MainWindow()
w.show_at_start(False)
app.processEvents()
print('modules', [m for m in ('numpy', 'urllib.request', 'concurrent.futures.thread') if m in sys.modules])
others = {who().__class__.__name__ for refs in fields._FILTER.others.values() for who in refs}
print('confiés', sorted(others))
wrong = 0
for sb in w.findChildren(QAbstractSpinBox):
    sb.ensurePolished()
    before = sb.sizeHint()
    QApplication.sendEvent(sb, QEvent(QEvent.Type.StyleChange))
    wrong += sb.sizeHint() != before or sb.buttonSymbols() != QAbstractSpinBox.ButtonSymbols.NoButtons \\
        or sb.focusPolicy() == Qt.FocusPolicy.WheelFocus
print('champs', len(w.findChildren(QAbstractSpinBox)) > 10, wrong)
from vectordrive.core.numpy_tard import np
import numpy
print('numpy', np.float32 is numpy.float32, np.pi == numpy.pi, 'float32' in vars(np), 'linspace' in dir(np))
sys.stdout.flush()
os._exit(0)
"""


class Lancement(unittest.TestCase):
    def test_window_opens_without_them(self):
        """La fenêtre principale ouverte dans un processus neuf : ni numpy, ni le réseau, ni les fils de calcul ; un
        seul filtre d'événements ; les champs mis en forme avant sa pose ont la largeur et l'allure des autres."""
        env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'VECTORDRIVE_NO_PLUGINS': '1'}
        for k in ('VECTORDRIVE_SETTINGS', 'VECTORDRIVE_SESSION'):
            env.pop(k, None)
        with tempfile.TemporaryDirectory() as d:
            script = pathlib.Path(d) / 'lance.py'
            script.write_text(LAUNCH, encoding='utf-8')
            env['VECTORDRIVE_SESSION'] = str(pathlib.Path(d) / 'session')
            got = subprocess.run([sys.executable, str(script)], cwd=ROOT, env=env, timeout=300, capture_output=True,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        said = dict(line.split(' ', 1) for line in got.stdout.decode('utf-8', 'replace').splitlines() if ' ' in line)
        why = got.stderr.decode('utf-8', 'replace')[-2000:]
        self.assertEqual(said.get('modules'), '[]', why)
        self.assertIn('MainWindow', said.get('confiés', ''), why)
        self.assertEqual(said.get('champs'), 'True 0', why)
        self.assertEqual(said.get('numpy'), 'True True True True', why)


if __name__ == '__main__':
    unittest.main()
