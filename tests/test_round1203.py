"""Round rrelief (demande du 29/11) : « gravures 2.5d et 3d (avec case gravure en relief ignore de cadre englobant),
option pas d'usinage entre le passage de la derniere fraise et le cadre extérieur (prends le dessus sur une éventuelle
limite de passes autour du contour); »."""
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrelief.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402
from shapely.geometry import LineString, Point, box  # noqa: E402

from vectordrive.cam import gamme, model as M, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : pas de case « pas d’usinage entre le passage de la dernière fraise et le cadre extérieur »'
FRAME = box(0, 0, 100, 60)                       # le cadre englobant
LOGO = box(40, 20, 60, 40)                       # la forme au milieu, qui reste en relief
RECTS = ((0, 0, 100, 60), (40, 20, 20, 20))
DEPTH = 0.5
TAN = math.tan(math.radians(30))                 # cône à 60°
D_FLAT = 0.1 + DEPTH * TAN                       # pointe de 0,2 : le rayon du cône au fond


def scene(rects):
    d = Document()
    d.plate = None
    for x, y, w, h in rects:
        d.add(Shape(path=geom.Path([geom.rect(x, y, w, h)]), tool=1))
    return d


def cone():
    return M.CamTool(name='V60', kind='conique', angle=60.0, tip=0.2, diameter=6.0)


def mill(d=2.0):
    return M.CamTool(name=f'F{d:g}', kind='fraise', diameter=d)


def run(kind='vcarve', rects=RECTS, **kw):
    d = scene(rects)
    setup = M.setup_of(d)
    if kind == 'vcarve':
        t = cone()
        op = dict(kind='vcarve', depth=DEPTH, tool_id=t.id, resolution=0.05)
    else:
        t = mill()
        op = dict(kind='poche', depth=DEPTH, tool_id=t.id, stepover_mm=1.0)
    setup.tools = [t]
    op.update(kw)
    return S.compute(d, setup, M.Operation(**op))


def cuts(tp, at=None):
    """Les traits en avance, à plat (x, y) ; `at` : seulement ceux à cette cote."""
    out, prev = [], None
    for m in tp.moves:
        if prev is not None and m.kind != 'rapid' and (m.x, m.y) != prev[:2] and \
                (at is None or (abs(m.z - at) < 1e-6 and abs(prev[2] - at) < 1e-6)):
            out.append(LineString([prev[:2], (m.x, m.y)]))
        prev = (m.x, m.y, m.z)
    return out


def points(tp, at=None):
    return [Point(c) for s in cuts(tp, at) for c in s.coords]


def far(tp, shape, at=None):
    """La plus grande distance d'un point de coupe au bord de `shape`."""
    return max(shape.boundary.distance(p) for p in points(tp, at))


def levels(tp):
    return sorted({round(m.z, 6) for m in tp.moves if m.kind != 'rapid' and m.z < -1e-6})


def same(a, b):
    return [(m.kind, round(m.x, 6), round(m.y, 6), round(m.z, 6)) for m in a.moves] == \
        [(m.kind, round(m.x, 6), round(m.y, 6), round(m.z, 6)) for m in b.moves]


def laps_above(tp):
    """Les tours au-dessus du logo : les y (depuis le logo) des traits qui coupent x = 50 entre le logo et le cadre."""
    v = LineString([(50, 40.001), (50, 59.999)])
    ys = set()
    for s in cuts(tp):
        x = s.intersection(v)
        for p in getattr(x, 'geoms', [x]):
            if not p.is_empty and p.geom_type == 'Point':
                ys.add(round(p.y - 40, 2))
    return sorted(ys)


class Engraving3D(unittest.TestCase):
    """Gravure 2,5D / 3D à l'outil conique (vcarve)."""

    def test_only_the_tool_passage_around_the_shape(self):
        full = run(finish_skip_frame=True, relief_band=False)
        band = run(finish_skip_frame=True, relief_band=True)
        self.assertGreater(far(full, LOGO), 15.0)                          # avant : le fond vidé jusqu'au cadre
        self.assertLess(far(band, LOGO), D_FLAT + 0.02, BEFORE)            # le passage du cône le long de la forme
        self.assertTrue(all(FRAME.boundary.distance(p) > 15.0 for p in points(band)))   # le cadre pas usiné
        self.assertLess(len(band.moves), len(full.moves) / 5)
        self.assertAlmostEqual(levels(band)[0], -DEPTH, 3)                 # le tour au fond, à la profondeur
        self.assertTrue(any('rien jusqu’au cadre' in w for w in band.warnings))
        self.assertFalse(any('le fond va jusqu' in w for w in band.warnings))

    def test_wins_over_the_limited_passes(self):
        band = run(finish_skip_frame=True, relief_band=True)
        both = run(finish_skip_frame=True, relief_band=True, vcarve_max_steps=3)
        self.assertTrue(same(band, both), BEFORE)                          # le nombre limité sans effet
        self.assertTrue(any('nombre de passes limité sans effet' in w for w in both.warnings))
        lim = run(finish_skip_frame=True, relief_band=False, vcarve_max_steps=3)
        self.assertFalse(same(lim, both))                                  # seul, il coupait les flancs

    def test_unchanged_without_the_case(self):
        a = run(finish_skip_frame=True)
        b = run(finish_skip_frame=True, relief_band=False)
        self.assertTrue(same(a, b), BEFORE)
        c = run(relief_band=True)                                          # sans « pas de passe sur le cadre »
        self.assertTrue(same(run(), c))
        self.assertGreater(far(c, LOGO), 15.0)

    def test_without_frame_nothing_changes(self):
        rects = ((40, 20, 20, 20),)                                        # la forme seule : pas de cadre
        a = run(rects=rects, finish_skip_frame=True)
        b = run(rects=rects, finish_skip_frame=True, relief_band=True)
        self.assertTrue(same(a, b), BEFORE)

    def test_islands_are_still_emptied(self):
        rects = ((0, 0, 100, 60), (30, 15, 40, 30), (35, 20, 30, 20))    # un O : son intérieur n'est pas au cadre
        band = run(rects=rects, finish_skip_frame=True, relief_band=True)
        inner = box(35, 20, 65, 40)
        self.assertTrue(any(inner.boundary.distance(p) > 5.0 and inner.contains(p) for p in points(band)), BEFORE)
        outer = box(30, 15, 70, 45)
        out = [p for p in points(band) if not outer.contains(p)]
        self.assertTrue(out and max(outer.boundary.distance(p) for p in out) < D_FLAT + 0.02)

    def test_each_layer_reaches_the_final_passage(self):
        """Paliers comme TE13 (sans flancs, passe en Z) : à chaque palier la tranchée va jusqu'au passage de la
        profondeur finale — le dernier tour n'attaque pas le flanc extérieur sur toute la profondeur."""
        band = run(finish_skip_frame=True, relief_band=True, vcarve_walls=False, vcarve_step=0.2, stepover_mm=0.05)
        zs = levels(band)
        self.assertEqual(len(zs), 3, BEFORE)
        for z in zs:
            width = far(band, LOGO, z)
            self.assertLess(width, D_FLAT + 0.02, z)
            self.assertGreater(width, D_FLAT - 0.06, z)                    # avant : celui du palier, plus étroit
        self.assertTrue(all(FRAME.boundary.distance(p) > 15.0 for p in points(band)))

    def test_shape_near_the_frame_keeps_its_passage(self):
        """Une forme à moins de 2 d_flat du cadre : son trou rejoint le contour extérieur ; elle garde son passage le
        long d'elle (le tour au fond compris), pas celui du cadre."""
        logo = box(40, 0.6, 60, 20.6)
        band = run(rects=((0, 0, 100, 60), (40, 0.6, 20, 20)), finish_skip_frame=True, relief_band=True)
        deep = points(band, -DEPTH)
        self.assertTrue(deep, BEFORE)                                      # avant : les flancs peu profonds seuls
        top = [p for p in deep if p.y > 20.6]
        self.assertTrue(top and all(abs(logo.boundary.distance(p) - D_FLAT) < 0.03 for p in top))
        mid = LineString([(0.5, 10), (99.5, 10)])                         # les côtés, à mi-hauteur, au fond
        xs = [q.x for s in cuts(band, -DEPTH) for q in getattr(s.intersection(mid), 'geoms', [s.intersection(mid)])
              if not q.is_empty and q.geom_type == 'Point']
        self.assertTrue(any(abs(x - (40 - D_FLAT)) < 0.03 for x in xs) and any(abs(x - (60 + D_FLAT)) < 0.03
                                                                                 for x in xs))
        self.assertTrue(all(logo.boundary.distance(p) < D_FLAT + 0.02 for p in points(band)))

    def test_centre_line_warnings(self):
        band = run(finish_skip_frame=True, relief_band=True, vcarve_mode='axe')
        self.assertTrue(any('rien jusqu’au cadre' in w for w in band.warnings), BEFORE)
        self.assertFalse(any('passes décalées' in w for w in band.warnings))
        self.assertLess(far(band, LOGO), D_FLAT + 0.02)

    def test_gamme_cone_alone(self):                                       # cône de gamme sans outil d'avant
        full = run(finish_skip_frame=True, gamme_rule=885, stepover_mm=0.1)
        band = run(finish_skip_frame=True, gamme_rule=885, stepover_mm=0.1, relief_band=True)
        self.assertGreater(far(full, LOGO), 15.0)
        self.assertLess(far(band, LOGO), D_FLAT + 0.06, BEFORE)
        self.assertTrue(any('cadre englobant ignoré' in w for w in band.warnings))

    def test_gamme_cone_layers_reach_the_final_passage(self):
        band = run(finish_skip_frame=True, gamme_rule=885, stepover_mm=0.05, vcarve_step=0.2, relief_band=True)
        zs = levels(band)
        self.assertEqual(len(zs), 3)
        for z in zs[1:]:                                                   # (au premier palier : tout est dans le tour)
            self.assertGreater(far(band, LOGO, z), D_FLAT - 0.1, (z, BEFORE))
        self.assertLess(far(band, LOGO), D_FLAT + 0.06)


class FlatEngraving(unittest.TestCase):
    """Gravure à fond plat (poche), « 2,5D »."""

    def test_one_lap_around_the_shape(self):
        full = run('poche', finish_skip_frame=True)
        band = run('poche', finish_skip_frame=True, relief_band=True)
        self.assertGreater(far(full, LOGO), 15.0)
        self.assertEqual(laps_above(band), [1.0], BEFORE)                  # un seul tour, au rayon de la fraise
        self.assertLess(far(band, LOGO), 1.0 + 0.02)
        self.assertTrue(all(FRAME.boundary.distance(p) > 15.0 for p in points(band)))
        self.assertTrue(any('rien jusqu’au cadre' in w for w in band.warnings))

    def test_wins_over_the_limited_passes(self):
        band = run('poche', finish_skip_frame=True, relief_band=True)
        both = run('poche', finish_skip_frame=True, relief_band=True, vcarve_max_steps=4)
        self.assertTrue(same(band, both), BEFORE)
        self.assertTrue(any('nombre de passes limité sans effet' in w for w in both.warnings))
        self.assertGreater(far(run('poche', finish_skip_frame=True, vcarve_max_steps=4), LOGO), 4.0)

    def test_unchanged_without_frame_or_case(self):
        self.assertTrue(same(run('poche', finish_skip_frame=True), run('poche', finish_skip_frame=True,
                                                                         relief_band=False)), BEFORE)
        rects = ((0, 0, 30, 30),)                                          # pas de cadre : vidée en entier
        self.assertTrue(same(run('poche', rects=rects, finish_skip_frame=True),
                             run('poche', rects=rects, finish_skip_frame=True, relief_band=True)))


def gamme_ops(tools, band=True):
    d = scene(RECTS)
    setup = M.setup_of(d)
    setup.tools = list(tools)
    steps = [gamme.Step(t.id, 'contournage' if i else 'balayage') for i, t in enumerate(tools)]
    setup.operations = gamme.build(setup, steps, DEPTH, skip_frame=True, relief_band=band)
    return d, setup


class Gamme(unittest.TestCase):
    def test_big_mill_skipped_cone_does_the_passage(self):
        d, setup = gamme_ops([mill(2.0), cone()])
        self.assertTrue(all(o.relief_band for o in setup.operations), BEFORE)
        rough, fin = setup.operations
        width = gamme.passage(setup, fin)
        self.assertEqual(gamme.band_width(setup, rough), width)
        self.assertIsNone(gamme.band_width(setup, fin))
        tp = S.compute(d, setup, rough)
        self.assertFalse(cuts(tp))                                         # la grosse fraise n'y tient pas
        self.assertTrue(any('sauté' in w for w in tp.warnings))
        tp = S.compute(d, setup, fin)
        self.assertLess(far(tp, LOGO), width)                              # rien au-delà du passage du cône
        self.assertAlmostEqual(levels(tp)[0], -DEPTH, 3)

    def test_small_mill_stays_in_the_band(self):
        d, setup = gamme_ops([mill(0.2), cone()])                         # (pas plus large que la pointe : rrelief2)
        rough, fin = setup.operations
        width = gamme.passage(setup, fin)
        tp = S.compute(d, setup, rough)
        self.assertTrue(cuts(tp), BEFORE)
        self.assertLess(far(tp, LOGO), width - 0.1 + 0.02)                 # le centre : la fraise reste dans la bande
        self.assertTrue(all(FRAME.boundary.distance(p) > 15.0 for p in points(tp)))

    def test_mixed_cases_warned(self):
        d, setup = gamme_ops([mill(2.0), cone()])
        setup.operations[0].relief_band = False
        tp = S.compute(d, setup, setup.operations[1])
        self.assertTrue(any('pas cochée pareil' in w for w in tp.warnings), BEFORE)
        d, setup = gamme_ops([mill(2.0), cone()])
        tp = S.compute(d, setup, setup.operations[1])
        self.assertFalse(any('pas cochée pareil' in w for w in tp.warnings))

    def test_dialog_shows_and_passes_the_case(self):
        from vectordrive.ui.gamme_dialog import GammeDialog
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            p = w.cam_panel
            s = p.setup()
            f, c = mill(2.0), cone()
            s.tools += [f, c]
            p.save(s)                                                      # le réglage du document
            steps = [gamme.Step(f.id), gamme.Step(c.id, 'contournage')]
            dlg = GammeDialog(None, s, steps, DEPTH)
            self.addCleanup(dlg.deleteLater)
            self.assertFalse(dlg.relief_band)
            dlg.w_band.setChecked(True)
            self.assertTrue(dlg.w_frame.isChecked())                       # elle coche « Ignorer le cadre »
            self.assertTrue(dlg.w_band.toolTip())
            dlg.w_frame.setChecked(False)
            self.assertFalse(dlg.relief_band)                              # et se décoche avec lui
            dlg.w_band.setChecked(True)
            with mock.patch.object(p, 'gamme_dialog', lambda *_a, **_k: dlg), \
                    mock.patch.object(dlg, 'exec', lambda: True), \
                    mock.patch.object(p, '_scope', lambda: {'items': [], 'sources': []}), \
                    mock.patch.object(p, 'compute', lambda *_a, **_k: None):
                ops = p.new_gamme(exec_dialog=True)
            self.assertTrue(ops and all(o.relief_band and o.finish_skip_frame for o in ops))
        finally:
            w.modified = False
            w.close()
            w.deleteLater()
            app.processEvents()


class Model(unittest.TestCase):
    def test_saved_and_read_back(self):
        op = M.Operation(kind='vcarve', finish_skip_frame=True, relief_band=True)
        d = op.to_dict()
        self.assertTrue(d['relief_band'], BEFORE)
        self.assertTrue(M.Operation.from_dict(d).relief_band)
        old = {k: v for k, v in d.items() if k != 'relief_band'}           # un fichier d'avant
        self.assertFalse(M.Operation.from_dict(old).relief_band)
        self.assertTrue(S.relief_band(op))
        op.finish_skip_frame = False
        self.assertFalse(S.relief_band(op))


class Form(unittest.TestCase):
    def test_case_in_the_form(self):
        from vectordrive.ui import cam_panel as CP
        for kind in ('vcarve', 'poche'):
            self.assertIn('relief_band', CP.KIND_FIELDS[kind], BEFORE)
        self.assertNotIn('relief_band', CP.KIND_FIELDS['contour'])
        self.assertIn('dernière fraise', CP.LABELS['relief_band'])
        o = M.Operation(kind='vcarve', depth=0.3, vcarve_max_steps=3)
        d = CP.FieldsDialog(None, 'Opération', o)
        try:
            d.show()
            band, skip, steps = d.widgets['relief_band'], d.widgets['finish_skip_frame'], d.widgets['vcarve_max_steps']
            self.assertTrue(band.isVisible() and band.isEnabled())
            self.assertTrue(band.toolTip())
            self.assertTrue(steps.isEnabled())
            band.setChecked(True)
            self.assertTrue(skip.isChecked())                              # elle coche « pas de passe sur le cadre »
            self.assertFalse(steps.isEnabled())                            # l'autre grisée : la nouvelle l'emporte
            self.assertIn('Sans effet', steps.toolTip())
            skip.setChecked(False)
            self.assertFalse(band.isChecked())                             # décochée avec elle
            self.assertTrue(steps.isEnabled())
            band.setChecked(True)
            d.apply()
            self.assertTrue(o.relief_band and o.finish_skip_frame)
            self.assertEqual(o.vcarve_max_steps, 3)                        # sa valeur gardée
        finally:
            d.close()
            d.deleteLater()
        d = CP.FieldsDialog(None, 'Opération', M.Operation(kind='contour'))
        try:
            d.show()
            self.assertFalse(d.widgets['relief_band'].isVisible())
        finally:
            d.close()
            d.deleteLater()


if __name__ == '__main__':
    unittest.main()
