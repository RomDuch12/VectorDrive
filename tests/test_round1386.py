"""Round « rcoulfao » (demande du 16/12) : « FAO : corriger couleurs vive déplacements hors matiere (ça laisse penser
qu'on usine) » — un déplacement PROUVÉ hors matière (haut du brut connu au calcul et inchangé) en pointillé gris fin,
dans toutes les vues ; au moindre doute la couleur de l'usinage ; un rapide dans la matière en alerte orange ; les
parcours inchangés. « Liste modèles parcours : liste descend jusqu'à la taskbar »."""
import copy
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcoulfao.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout  # noqa: E402

app = QApplication.instance() or QApplication([])
from vectordrive.cam.model import CamSetup, CamTool, Move, Operation, Toolpath  # noqa: E402
from vectordrive.ui import template_picker as TP  # noqa: E402
from vectordrive.ui import theme, view3d as V  # noqa: E402

try:
    from vectordrive.cam import travel
except ImportError:
    travel = None
BEFORE = 'avant : les déplacements hors matière en couleur vive, comme un usinage'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def path(op='op', tool='t', **kw) -> Toolpath:
    """Deux traits à −1 ; entre eux, une remontée, une liaison en avance à 0,5 (y = 20) et des rapides à 2 (y = 40)."""
    return Toolpath(op, tool, name='P', moves=[
        Move('rapid', 10, 10, 2), Move('rapid', 10, 10, 0.5), Move('plunge', 10, 10, -1), Move('feed', 60, 10, -1),
        Move('feed', 60, 10, 0.5), Move('feed', 60, 20, 0.5), Move('feed', 10, 20, 0.5), Move('rapid', 10, 20, 2),
        Move('rapid', 10, 40, 2), Move('rapid', 60, 40, 2), Move('rapid', 60, 40, 0.5), Move('plunge', 60, 40, -1),
        Move('feed', 60, 60, -1), Move('rapid', 60, 60, 2)], **kw)


def crash(op='op') -> Toolpath:
    """Un rapide de travers à −1 (y = 30, de x 10 à 60) : dans la matière."""
    return Toolpath(op, 't', name='R', moves=[
        Move('rapid', 10, 30, 2), Move('rapid', 10, 30, -1), Move('rapid', 60, 30, -1), Move('rapid', 60, 30, 2),
        Move('plunge', 60, 30, -1), Move('feed', 60, 50, -1), Move('rapid', 60, 50, 2)])


def setup(**kw) -> CamSetup:
    return CamSetup(tools=[CamTool(id='t', diameter=2.0), CamTool(id='l', kind='laser')],
                    operations=[Operation(id='op', kind='poche', tool_id='t'),
                                Operation(id='haut', kind='poche', tool_id='t', z_start=3.0),
                                Operation(id='rond', kind='poche', tool_id='t', wrap='cylindre_x'),
                                Operation(id='las', kind='laser', tool_id='l')], **kw)


def stamped(tp, s=None):
    """Le parcours avec le haut du brut que son calcul aurait connu (`travel.stamp`)."""
    s = s or setup()
    if travel is not None:
        travel.stamp(tp, next((o for o in s.operations if o.id == tp.op_id), None) or Operation(id='?'), s)
    return tp


def spread(c) -> int:
    """Écart entre les composantes : 0 pour un gris, grand pour une couleur vive."""
    c = QColor(c)
    return max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue())


def orange(c) -> bool:
    c = QColor(c)
    return c.red() > 170 and 50 < c.green() < 140 and c.blue() < 60


class Rule(unittest.TestCase):
    """cam.travel : gris seulement ce qui est prouvé hors matière."""

    def setUp(self):
        self.assertIsNotNone(travel, BEFORE)

    def test_cut_runs(self):
        pts = [(0, 0, 0.5), (0, 0, -1), (5, 0, -1), (5, 0, 0.5), (5, 9, 0.5), (8, 9, -1)]
        got = travel.cut_runs(pts, 0.0)
        self.assertEqual([a for a, _p in got], [True, False, True, False])
        self.assertEqual(got[0][1], [(0, 0, 0.5), (0, 0, 0.0)])                    # la plongée, coupée à la surface
        self.assertEqual(got[2][1][0], (5, 0, 0.0))                               # la remontée aussi
        self.assertAlmostEqual(got[2][1][-1][0], 6.0)
        self.assertEqual(got[3][1][-1], (8, 9, -1))
        for (_a, p), (_b, q) in zip(got, got[1:]):
            self.assertEqual(p[-1], q[0])                                         # bout à bout
        low = [(0, 0, -1), (5, 0, -1), (5, 5, -2)]
        self.assertEqual(travel.cut_runs(low, 0.0), [(False, low)])
        flat = [(0, 0, 0.0), (20, 0, 0.0), (20, 0, -1), (0, 0, -1)]               # à la cote exacte : de l'usinage
        self.assertEqual(travel.split([('feed', flat)], 0.0), [('feed', flat)])
        self.assertEqual(travel.cut_runs([(0, 0, 0.0), (0, 0, 2)], 0.0), [(True, [(0, 0, 0.0), (0, 0, 2)])])

    def test_cut_runs_like_segment_by_segment(self):
        rnd = random.Random(16)
        for _ in range(400):
            pts = [(rnd.randint(0, 3), rnd.randint(0, 3), rnd.choice((-2, -1, -1, -1, 0, 0.5, 2)), 0)]
            while len(pts) < rnd.randint(2, 14):
                pts.append((rnd.randint(0, 3), rnd.randint(0, 3), rnd.choice((-2, -1, -1, -1, 0, 0.5, 2)), len(pts)))
            want = []                                                             # chaque segment à part, puis réunis
            for a, b in zip(pts, pts[1:]):
                for air, run in travel.cut_runs([a, b], 0.0):
                    self.assertTrue(not air or min(p[2] for p in run) >= -1e-9)   # jamais gris sous le haut
                    if want and want[-1][0] is air:
                        want[-1][1].extend(run[1:])
                    else:
                        want.append((air, list(run)))
            self.assertEqual(travel.cut_runs(pts, 0.0), want, pts)

    def test_top_known_only_when_proven(self):
        s = setup()
        tps = {'nu': path(), 'haut': path('haut'), 'rond': path('rond'), 'laser': path('las', 'l'),
               'relu': path(source='nc'), 'te': path(source='typeedit'), 'plugin': path('x')}
        for tp in tps.values():
            stamped(tp, s)
        tops = travel.tops_of(tps.values(), s)
        self.assertEqual({k: tops[id(tp)] for k, tp in tps.items()},
                         {'nu': 0.0, 'haut': 3.0, 'rond': None, 'laser': None, 'relu': None, 'te': None,
                          'plugin': None})
        bare = path()                                                             # pas calculé ici : inconnu
        self.assertIsNone(travel.tops_of([bare], s)[id(bare)])

    def test_typeedit_path_is_never_grey_above_zero(self):
        """Cas 1 de la relecture : une poche TypeEdit qui part de Z 1,5 — sa coupe entre 0 et 1,5 n'est pas grise."""
        from vectordrive.cam import typeedit
        s = setup()
        s.operations[1].z_start = 1.5
        tp = stamped(path('haut'), s)
        tp.moves = [Move(m.kind, m.x, m.y, m.z + 1.5) for m in tp.moves]
        with tempfile.TemporaryDirectory() as td:
            f = os.path.join(td, 'p.000')
            typeedit.write(tp, f)
            te = typeedit.read(f)
        top = travel.tops_of([te], s)[id(te)]
        self.assertIsNone(top)
        self.assertFalse([k for k, _p in travel.split(te.polylines(), top) if k == 'air'])

    def test_stock_changed_since_compute_is_not_proven(self):
        """Cas 4 : haut du brut d'un autre calcul (brut retiré, ajouté, Z de départ changé) : couleur de l'usinage."""
        from vectordrive.core import stock2d
        s = setup()
        s.stock2d = stock2d.to_dict(stock2d.Stock2D(kind='plaque', top=1.0))
        tp = stamped(path(), s)
        self.assertEqual(travel.tops_of([tp], s)[id(tp)], 1.0)
        s.stock2d = {}
        self.assertIsNone(travel.tops_of([tp], s)[id(tp)])
        tp = stamped(path(), s)
        s.operations[0].z_start = 0.4
        self.assertIsNone(travel.tops_of([tp], s)[id(tp)])

    def test_compute_keeps_its_top_and_its_moves(self):
        from vectordrive.cam import strategies
        from vectordrive.core import geom, stock2d
        from vectordrive.core.document import Document, Plate, Shape
        d = Document()
        d.plate = Plate(width=100.0, height=60.0, thickness=10.0)
        r = Shape(path=geom.Path([geom.rect(20.0, 15.0, 40.0, 30.0)]), tool=0)
        d.add(r)
        t = CamTool(name='Cyl 3', diameter=3.0, number=1, cut_length=20, step_down=0.5)
        s = CamSetup(tools=[t], operations=[Operation(name='A', kind='poche', tool_id=t.id, items=[r.id], depth=1.0)])
        s.stock2d = stock2d.to_dict(stock2d.Stock2D(kind='plaque', top=1.0))
        tp = strategies.compute(d, s, s.operations[0])
        self.assertEqual(getattr(tp, 'stock_top', None), 1.0, BEFORE)
        self.assertEqual(tp.moves, strategies._compute(d, s, s.operations[0]).moves, 'le parcours ne change pas')

    def test_rapid_in_material_is_an_alert(self):
        """Cas 3 : un rapide non vertical sous le haut du brut : 'danger', jamais gris — haut connu ou non (Z 0)."""
        for top in (0.0, None):
            kinds = [(k, p[0][1], p[-1][0]) for k, p in travel.split(crash().polylines(), top)]
            self.assertIn(('danger', 30, 60), kinds, top)
        self.assertEqual(travel.rapid_runs([(0, 0, 2), (0, 0, -1)], 0.0), [('rapid', [(0, 0, 2), (0, 0, -1)])])

    def test_alert_where_rapid_check_speaks_and_only_there(self):
        """Contre-vérification du 17/12 : brut +3 surfacé sur toute l'emprise, puis contour (son haut : 0) ; liaisons
        baissées sur la zone surfacée ; brut +3 sans surfaçage ; Z de départ +2 ; Z de départ −3 sans poche d'avant
        (ses liaisons à −1 traversent la matière d'une forme à l'autre : `rapid_check` le dit) ; un rapide de travers
        dans la matière. L'orange (`travel.split` → 'danger') là où `rapid_check` voit un rapide dans la matière, et
        seulement là ; après le surfaçage, les approches au-dessus de Z 0 sont grises."""
        from vectordrive.cam import rapid_check, strategies
        from vectordrive.core import geom, stock2d
        from vectordrive.core.document import Document, Plate, Shape

        def tri(x, y, w, h):
            pts = [(x, y), (x + w, y), (x + w / 2, y + h)]
            return geom.Contour([geom.Line(pts[i], pts[(i + 1) % 3]) for i in range(3)], True)

        def run(ops, top=None, extra=None):
            d = Document()
            d.plate = Plate(width=100.0, height=60.0, thickness=10.0)
            r = Shape(path=geom.Path([tri(20.0, 15.0, 40.0, 30.0)]), tool=0)    # (un rectangle : un cycle machine)
            r2 = Shape(path=geom.Path([tri(70.0, 15.0, 20.0, 20.0)]), tool=0)
            d.add(r)
            d.add(r2)
            t = CamTool(name='Cyl 3', diameter=3.0, number=1, cut_length=20, step_down=0.5)
            s = CamSetup(tools=[t], operations=ops(t.id, [r.id, r2.id]))
            if top is not None:
                s.stock2d = stock2d.to_dict(stock2d.Stock2D(kind='plaque', top=top))
            tps = [tp for tp in strategies.compute_all(d, s) if tp.moves]
            if extra is not None:
                tps.append(stamped(extra(s.operations[-1].id, t.id), s))
            tops = travel.tops_of(tps, s)
            orange = any(k == 'danger' for tp in tps for k, _p in travel.split(tp.polylines(0.05), tops[id(tp)]))
            seen = {i.kind for i in rapid_check.check_toolpaths(tps, s, d)}
            return tps, tops, orange, bool(seen & {'matiere', 'oblique'}), seen

        def surf(t, items):
            return Operation(name='surf', kind='surfacage', tool_id=t, depth=3.0)

        def cont(t, items, **kw):
            return Operation(name='cont', kind='contour', tool_id=t, items=items, depth=2.0, **kw)

        def bad(op, tool):
            tp = crash(op)
            tp.tool_id = tool
            return tp
        cases = {
            'surfaçage puis contour': (lambda t, i: [surf(t, i), cont(t, i)], 3.0, None),
            'liaisons baissées': (lambda t, i: [surf(t, i), cont(t, i, safe_z_faced=1.0)], 3.0, None),
            'brut +3': (lambda t, i: [cont(t, i)], 3.0, None),
            'Z de départ +2': (lambda t, i: [cont(t, i, z_start=2.0)], None, None),
            'Z de départ −3': (lambda t, i: [cont(t, i, z_start=-3.0)], None, None),
            'rapide dans la matière': (lambda t, i: [cont(t, i)], None, bad),
        }
        got = {}
        for name, (ops, top, extra) in cases.items():
            tps, tops, orange, speaks, seen = run(ops, top, extra)
            got[name] = orange
            self.assertEqual(orange, speaks, (name, seen))
            if name == 'surfaçage puis contour':
                after = tps[-1]
                self.assertEqual((tops[id(after)], tops[id(after)].floor), (0.0, 0.0), name)
                self.assertTrue(any(k == 'air' for k, _p in travel.split(after.polylines(0.05), tops[id(after)])),
                                'approches au-dessus de la zone surfacée : grises')
            if name == 'liaisons baissées':
                self.assertIsNotNone(tps[-1].unfaced, 'des liaisons baissées')
            if name.startswith('Z de départ'):              # haut prouvé et haut de l'alerte : Z 0, ou +2
                z0 = 2.0 if name.endswith('+2') else 0.0
                self.assertEqual((tops[id(tps[0])], tops[id(tps[0])].floor), (z0, z0), name)
        self.assertEqual(got, dict.fromkeys(cases, False) | {'Z de départ −3': True, 'rapide dans la matière': True})
        # une liaison baissée par `apply_faced` (absente du parcours d'origine) sous le haut de l'opération : jamais
        # l'alerte ; la même, sans parcours d'origine : l'alerte
        s = setup()
        s.stock2d = stock2d.to_dict(stock2d.Stock2D(kind='plaque', top=3.0))
        low = stamped(Toolpath('op', 't', name='B', moves=[
            Move('rapid', 10, 30, 5), Move('plunge', 10, 30, -1), Move('rapid', 10, 30, 1), Move('rapid', 60, 30, 1),
            Move('plunge', 60, 30, -1), Move('rapid', 60, 30, 5)]), s)

        def kinds():
            return {k for k, _p in travel.split(low.polylines(), travel.tops_of([low], s)[id(low)])}
        self.assertIn('danger', kinds())
        low.unfaced = [Move('rapid', 10, 30, 5), Move('plunge', 10, 30, -1), Move('rapid', 10, 30, 5),
                       Move('rapid', 60, 30, 5), Move('plunge', 60, 30, -1), Move('rapid', 60, 30, 5)]
        self.assertNotIn('danger', kinds())

    def test_one_grey_readable_everywhere(self):
        from vectordrive.ui import themes
        for key in ('clair', 'sable', 'sombre', 'typeedit', 'contraste_sombre'):
            cv = themes.get(key).canvas
            g = travel.color(cv['page'], cv['blank'], cv['plate'])
            self.assertEqual(spread(g), 0, key)
            for k in ('page', 'blank', 'plate'):
                self.assertGreaterEqual(themes.contrast(g, cv[k]), 2.9, (key, k))
        pen = travel.pen('#808080')
        self.assertEqual((pen.widthF(), pen.isCosmetic(), pen.style()), (0.0, True, Qt.PenStyle.CustomDashLine))


class Views(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        theme.apply_light(app)
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def show(self, *tps):
        cp = self.w.cam_panel
        cp.save(setup())
        for tp in tps:
            stamped(tp, cp.setup())
        cp.display(list(tps))
        self.addCleanup(cp.display, [])
        c = self.w.canvas
        c.scale, c.ox, c.oy = 10.0, 0.0, 500.0
        c._tp_cache.clear()
        return cp, c

    def image(self, c) -> QImage:
        img = QImage(500, 500, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor('#808080'))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c._paint_toolpaths(p, c.view())
        p.end()
        return img

    def vivid(self, c, y: float, img=None) -> int:
        """Le plus vif des pixels du canevas le long de y, x de 20 à 50."""
        img = img or self.image(c)
        return max(spread(img.pixelColor(x, int(500 - y * 10) + d).name()) for x in range(200, 500) for d in (-1, 0, 1))

    def test_canvas(self):
        tp = path()
        before = copy.deepcopy(tp.moves)
        _cp, c = self.show(tp)
        for dark, fn in ((False, theme.apply_light), (True, theme.apply_dark)):
            fn(app)
            with self.subTest(sombre=dark):
                self.assertGreater(self.vivid(c, 10), 60, 'la coupe garde sa couleur')
                self.assertLess(self.vivid(c, 20), 12, BEFORE)                    # liaison en avance, au-dessus
                self.assertLess(self.vivid(c, 40), 12, 'le rapide : gris')
        self.assertEqual(tp.moves, before, 'le parcours ne change pas')
        c.show_rapids = False                                                     # « Rapides » : tous les gris
        self.addCleanup(setattr, c, 'show_rapids', True)
        img = self.image(c)
        self.assertEqual({img.pixelColor(x, 300).name() for x in range(200, 500)}, {'#808080'})
        self.assertEqual({img.pixelColor(x, 100).name() for x in range(200, 500)}, {'#808080'})

    def test_canvas_rapid_in_material(self):
        tp = crash()
        _cp, c = self.show(tp)
        c.show_rapids = False                                                     # l'alerte reste
        self.addCleanup(setattr, c, 'show_rapids', True)
        img = self.image(c)
        self.assertTrue([x for x in range(200, 500) if orange(img.pixelColor(x, 200))], 'cas 3 : alerte vive')

    def test_stock_follows_undo(self):
        """Cas 2 : brut changé puis défait — le canevas et la vue 3D suivent, sans recalcul."""
        from vectordrive.core import stock2d
        w = self.w
        tp = path()
        cp, c = self.show(tp)
        view = mock.Mock()
        with mock.patch.object(w, 'panel3d', SimpleNamespace(view=view), create=True):
            self.assertEqual(c.toolpath_tops.get(id(tp)), 0.0)
            self.assertGreater(c._toolpath_air(tp).boundingRect().width(), 40)
            cp.set_stock2d(stock2d.Stock2D(kind='plaque', top=1.0))
            self.assertIsNone(c.toolpath_tops.get(id(tp)), 'brut d\'après le calcul : pas prouvé')
            self.assertLess(c._toolpath_air(tp).boundingRect().width(), 1)
            self.assertTrue(view.refresh_paths.called, 'la 3D suit le brut 2D')
            view.reset_mock()
            w.undo()
            app.processEvents()
            self.assertEqual(stock2d.of_setup(cp.setup()).active(), False)
            self.assertEqual(c.toolpath_tops.get(id(tp)), 0.0, 'défait : le haut du calcul revient')
            self.assertGreater(c._toolpath_air(tp).boundingRect().width(), 40)
            self.assertTrue(view.refresh_paths.called)

    def test_3d_batch(self):
        self.assertLess(max(V.RAPID_COLOR) - min(V.RAPID_COLOR), 0.02, BEFORE)
        tp = path()
        meta, plain = [], V.path_batch([tp], rapids=True)
        arr, ranges = V.path_batch([tp], rapids=True, tops={id(tp): 0.0}, meta=meta)
        self.assertEqual(len(ranges), len(plain[1]), 'pas un tracé OpenGL de plus')
        self.assertEqual([m[:2] for m in meta], ranges)
        away = arr[:, 3] > 0.5
        self.assertTrue((arr[away][:, 6:9] == arr[away][:, 6:7]).all())           # gris
        self.assertTrue((arr[~away][:, 8] > arr[~away][:, 6] + 0.3).all())        # la coupe : bleue
        rapid = np.zeros(len(arr), bool)
        for f, n, _ti, is_rapid in meta:
            rapid[f:f + n] = is_rapid
        self.assertGreaterEqual(float(arr[away & ~rapid][:, 2].min()), 0.0)       # avance grise : jamais sous le haut
        self.assertTrue((arr[(arr[:, 1] == 20)][:, 3] > 0.5).all(), 'la liaison en avance')
        for f, n in ranges:                                                       # le pointillé avance, sans repartir
            d = arr[f:f + n, 3]
            self.assertTrue(all(b >= a or b in (0.0, 1.0) for a, b in zip(d, d[1:])))
        self.assertEqual(sorted({int(v) for v in arr[:, 4]}), list(range(len(tp.moves))))     # tête de lecture
        meta = []
        unknown = V.path_batch([tp], rapids=True, tops={id(tp): None}, meta=meta)[0]
        feeds = np.ones(len(unknown), bool)
        for f, n, _ti, is_rapid in meta:
            feeds[f:f + n] = not is_rapid
        self.assertFalse((unknown[feeds][:, 3] > 0.5).any(), 'haut inconnu : couleur d\'usinage')
        self.assertIn('hidetravel', V.FS)

    def test_3d_batch_rapid_in_material(self):
        tp = crash()
        meta, alerts = [], []
        arr, ranges = V.path_batch([tp], rapids=True, tops={id(tp): 0.0}, meta=meta, alerts=alerts)
        hot = (np.abs(arr[:, 6:9] - np.array(getattr(V, 'ALERT_COLOR', (9, 9, 9)))) < 1e-3).all(axis=1)
        self.assertEqual(sorted({float(x) for x in arr[hot][:, 0]}), [10.0, 60.0], BEFORE)
        self.assertTrue((arr[hot][:, 1] == 30).all() and (arr[hot][:, 2] == -1).all())
        self.assertTrue((arr[hot][:, 3] == 0).all(), 'plein, pas en pointillé')
        self.assertEqual(alerts, [0])
        self.assertFalse(next(m for m in meta if m[0] <= int(hot.argmax()) < m[0] + m[1])[3], 'toujours montré')

    def test_3d_view_colours_and_legend(self):
        v = V.View3D()
        self.addCleanup(v.deleteLater)
        self.assertTrue(hasattr(v, 'travel_rgb'), BEFORE)
        from vectordrive.cam import relief as RL
        from vectordrive.core.document import Document
        v.set_relief(RL.from_paths(Document(), [crash()], cut=False))
        v.resize(400, 300)
        for fn in (theme.apply_light, theme.apply_dark):
            fn(app)
            for display in V.DISPLAY:
                for part in (None, (0.83, 0.69, 0.25), (0.55, 0.56, 0.59)):      # laiton, acier choisis pour la pièce
                    v.display, v.part_color = display, part
                    r, g, b = v.travel_rgb()
                    self.assertEqual((r, g), (g, b))
                    self.assertTrue(0.15 < r < 0.85, (display, r))
        v.part_color = None
        a = v.dash_mm()
        v.zoom *= 4
        self.assertAlmostEqual(v.dash_mm()[0] * 4, a[0])                          # les mêmes pixels à tout zoom
        v._path_batch(v.relief.toolpaths)
        legend = [t for t, _c in v.overlay_lines()]
        self.assertIn('Orange plein : rapide dans la matière', legend)
        self.assertFalse([t for t in legend if t.startswith('Pointillé gris')], 'rapides cachés : pas de légende')
        v.show_rapids = True
        self.assertTrue([t for t in v.overlay_lines() if t[0].startswith('Pointillé gris')])

    def test_simulation_sheet_and_preview(self):
        from vectordrive.cam import setupsheet
        from vectordrive.ui import nc_preview
        from vectordrive.ui.sim_dialog import SimDialog
        s = setup()
        tp = stamped(path(), s)
        svg = setupsheet._svg([tp, stamped(crash(), s)], setup=s)
        self.assertEqual(len([ln for ln in svg.split('<polyline') if '#c33' in ln]), 3, BEFORE)
        self.assertTrue([ln for ln in svg.split('<polyline') if travel.ALERT in ln])
        dlg = SimDialog(None, [tp], s)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(len(dlg._tool_lines()), 1, 'un trait par parcours, comme avant')
        away, done, alerts = dlg._tool_runs()
        self.assertEqual((len(done), alerts), (2, []))
        self.assertTrue(all(p[2] <= 0 for pts in done for p in pts))
        self.assertTrue([1 for pts in away if pts[-1][1] == 20])
        d = tempfile.mkdtemp()
        f = os.path.join(d, 'essai.nc')
        with open(f, 'w', encoding='utf-8') as out:
            out.write('G21 G90\nG0 X0 Y0 Z2\nG1 Z-1 F100\nG1 X50\nG0 Z2\nG0 Y50\nG1 Z-1\nG1 X0\nM30\n')
        with mock.patch.object(travel, 'pen', wraps=travel.pen) as pen:
            self.assertIsNotNone(nc_preview.preview_image(f, 120))
        pen.assert_called_once()


RENDER = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1])
import tests  # noqa
from PySide6.QtWidgets import QApplication
app = QApplication([])
from vectordrive.cam import relief as RL
from vectordrive.cam.model import Move, Toolpath
from vectordrive.core.document import Document
from vectordrive.ui import view3d as V
tp = Toolpath('op', 't', name='R', moves=[
    Move('rapid', 10, 30, 2), Move('rapid', 10, 30, -1), Move('rapid', 60, 30, -1), Move('rapid', 60, 30, 2),
    Move('plunge', 60, 30, -1), Move('feed', 60, 50, -1), Move('rapid', 60, 50, 2)])
out = {}
for shown in (False, True):
    v = V.View3D()
    v.resize(500, 360)
    v.set_relief(RL.from_paths(Document(), [tp], cut=False))
    v.display, v.show_rapids = 'filaire', shown
    v.grabFramebuffer()
    img = v.grabFramebuffer()
    n = 0
    for y in range(0, img.height(), 2):
        for x in range(0, img.width(), 2):
            c = img.pixelColor(x, y)
            n += c.red() > 170 and 50 < c.green() < 140 and c.blue() < 60
    out[str(shown)] = [bool(v.ok), n]
print(json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''


class Render3D(unittest.TestCase):
    """Un vrai rendu OpenGL (plateforme windows, fenêtre jamais montrée), dans un processus à part."""

    def test_rapid_in_material_drawn_orange_even_without_rapids(self):
        if sys.platform != 'win32':
            self.skipTest('rendu OpenGL hors écran : plateforme windows')
        with tempfile.TemporaryDirectory() as td:
            f = os.path.join(td, 'rendu.py')
            with open(f, 'w', encoding='utf-8') as out:
                out.write(RENDER)
            env = dict(os.environ, QT_QPA_PLATFORM='windows', PYTHONIOENCODING='utf-8')
            r = subprocess.run([sys.executable, f, ROOT], capture_output=True, text=True, timeout=90, env=env,
                               encoding='utf-8')
        line = next((ln for ln in r.stdout.splitlines() if ln.startswith('{')), None)
        if line is None:
            self.skipTest('pas de rendu OpenGL : ' + (r.stderr or '')[-200:])
        got = json.loads(line)
        if not got['False'][0]:
            self.skipTest('pas de contexte OpenGL')
        self.assertGreater(got['False'][1], 5, 'cas 3 : le rapide dans la matière, en orange, rapides cachés')
        self.assertGreater(got['True'][1], 5)


class Drop(unittest.TestCase):
    """La liste déroulée des modèles : jusqu'à la barre des tâches, jamais dessous."""

    def setUp(self):
        self.assertTrue(hasattr(TP, 'drop_rect'), 'avant : 380 px de haut, quelle que soit la place')

    def test_rect(self):
        for area in (QRect(0, 0, 1366, 720), QRect(0, 48, 1366, 720), QRect(0, 0, 1920, 1032), QRect(60, 0, 1860, 1080),
                     QRect(-1920, 100, 1920, 1032), QRect(1366, -300, 1536, 816), QRect(0, 0, 1280, 672)):
            end, bottom = area.y() + area.height(), area.y() + area.height() // 4
            with self.subTest(area=area):
                r = TP.drop_rect(area, QRect(area.x() + 200, bottom, 300, 24), 900, 5000)
                self.assertEqual((r.y(), r.y() + r.height()), (bottom + 24, end))             # toute la place dessous
                r = TP.drop_rect(area, QRect(area.x() + 200, bottom, 300, 24), 900, 140)
                self.assertEqual((r.y(), r.height()), (bottom + 24, 140))                     # peu de modèles
                r = TP.drop_rect(area, QRect(area.x() + 200, end - 100, 300, 24), 900, 5000)
                self.assertEqual((r.y(), r.y() + r.height()), (area.y(), end - 100))          # au-dessus, jusqu'en haut
                r = TP.drop_rect(area, QRect(area.x() + 200, end - 100, 300, 24), 900, 140)
                self.assertEqual((r.y(), r.height()), (end - 240, 140))                       # juste au-dessus du champ
                for x in (area.x() - 50, area.x() + area.width() - 100):                  # champ à cheval sur le bord
                    for y in (area.y() - 10, end - 10, end + 5):
                        r = TP.drop_rect(area, QRect(x, y, 300, 24), 900, 5000)
                        self.assertTrue(area.contains(r), (x, y, r))
        tiny = QRect(0, 0, 800, 200)
        self.assertTrue(tiny.contains(TP.drop_rect(tiny, QRect(10, 90, 300, 24), 900, 5000)))

    def drop(self, n: int, area: QRect, y: int):
        """La vraie liste de `n` modèles, déroulée d'un formulaire modal sur un écran de place `area`."""
        from vectordrive.cam import templates as TPL

        class Screen:
            def availableGeometry(self):                 # noqa: N802 (API Qt)
                return QRect(area)
        every = {f'M{i:02d}': ('utilisateur', {'name': f'M{i:02d}'}) for i in range(n)}
        dlg = QDialog()
        dlg.setModal(True)
        box = TP.TemplateCombo()
        box.addItem('(réglages ci-dessous)', '')
        for k in every:
            box.addItem(k, k)
        QVBoxLayout(dlg).addWidget(box)
        dlg.setGeometry(100, y, 500, 60)
        dlg.show()
        app.processEvents()
        self.addCleanup(dlg.deleteLater)
        self.addCleanup(dlg.close)
        with mock.patch.object(TPL, 'all_templates', lambda: every), \
                mock.patch.object(TP.TemplateCombo, '_screen', lambda s: Screen()), \
                mock.patch.object(TP.TemplatePopup, 'setScreen', lambda s, o: None):
            box.showPopup()
        app.processEvents()
        self.addCleanup(box.hidePopup)
        return box, box._popup

    def test_many_templates_reach_the_taskbar(self):
        for area in (QRect(0, 0, 1366, 720), QRect(0, 0, 1920, 1032)):
            box, p = self.drop(80, area, 150)
            g = p.geometry()
            self.assertEqual(g.y() + g.height(), area.height(), 'avant : 380 px')
            self.assertGreater(p.tree.viewport().height(), g.height() - 150)
            head, foot = p.tree.header(), p.status
            self.assertTrue(p.filter.isVisible() and head.isVisible() and foot.isVisible())
            self.assertTrue(p.rect().contains(foot.geometry()) and p.rect().contains(p.filter.geometry()))
            p.filter.setText('M07')                                               # la recherche ne bouge pas la liste
            app.processEvents()
            self.assertEqual((p.visible_names(), p.geometry()), (['M07'], g))
            box.hidePopup()

    def test_few_templates_take_their_height_only(self):
        _box, p = self.drop(6, QRect(0, 0, 1920, 1032), 150)
        self.assertEqual(p.tree.verticalScrollBar().maximum(), 0)
        line = p.tree.visualItemRect(p.tree.topLevelItem(0)).height()
        last = p.tree.visualItemRect(p.tree.topLevelItem(5))
        self.assertLess(p.tree.viewport().height() - last.bottom(), 3 * line + 2)   # pas de vide (une barre au plus)

    def test_dragged_height_is_not_kept(self):
        """La hauteur tirée à la poignée n'est plus lue : elle n'est plus écrite ; la largeur, si."""
        from PySide6.QtCore import QSettings
        st = QSettings(os.path.join(tempfile.mkdtemp(), 'liste.ini'), QSettings.Format.IniFormat)
        p = TP.TemplatePopup(settings=st)
        self.addCleanup(p.deleteLater)
        p._user_size = (820, 640)
        p.save_state()
        got = st.value(TP.SIZE_KEY)
        self.assertNotIn('640', str(got))
        self.assertEqual(p.wanted_size(300)[0], 820)

    def test_series_list(self):
        from vectordrive.ui.batch_dialog import BatchDialog
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.deleteLater)
        dlg = BatchDialog(w)
        self.addCleanup(dlg.deleteLater)
        self.assertGreaterEqual(dlg.template.maxVisibleItems(), 100)


if __name__ == '__main__':
    unittest.main()
