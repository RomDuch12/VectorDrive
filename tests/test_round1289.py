"""Round « rtab » (demande du 05/12 : « Queue plugin tablette graphique; ») : la porte du cœur pour un plugin de
tablette graphique — le plan de travail propose les événements du stylet à des écouteurs (`tablet_listeners` ; non
pris : ignorés, Qt les rejoue en souris, comme avant), garde une pression (`pressure`) oubliée au premier événement
d'une vraie souris, et les outils à pinceau l'appliquent (rayon de la gomme et du pinceau à aplat, un par point ; force
de SculptArt et de Liquéfier). Événements du stylet synthétiques, sans tablette."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtab.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QInputDevice, QMouseEvent, QPointingDevice, QTabletEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
BEFORE = 'avant : le plan de travail n’avait ni écouteurs du stylet ni pression pour ses outils'
PEN = QPointingDevice.PointerType.Pen
_DEVICES = {}


def stylus(pointer=PEN):
    """Un stylet de tablette (pointe ou gomme), gardé pour la durée des essais."""
    if pointer not in _DEVICES:
        caps = (QInputDevice.Capability.Position | QInputDevice.Capability.Pressure
                | QInputDevice.Capability.XTilt | QInputDevice.Capability.YTilt)
        _DEVICES[pointer] = QPointingDevice('stylet rtab', 900 + len(_DEVICES), QInputDevice.DeviceType.Stylus,
                                            pointer, caps, 1, 3)
    return _DEVICES[pointer]


def tablet(kind, x, y, pressure=0.5, button=Qt.MouseButton.LeftButton, pointer=PEN):
    t = {'press': QEvent.Type.TabletPress, 'move': QEvent.Type.TabletMove, 'release': QEvent.Type.TabletRelease}[kind]
    buttons = Qt.MouseButton.NoButton if kind == 'release' else button
    return QTabletEvent(t, stylus(pointer), QPointF(x, y), QPointF(x, y), pressure, 0, 0, 0.0, 0.0, 0.0,
                        Qt.KeyboardModifier.NoModifier, button, buttons)


def mouse(kind, x, y, pen=False):
    """Un événement de souris ; `pen` : venu du stylet (périphérique du stylet), sinon d'une vraie souris."""
    t = {'press': QEvent.Type.MouseButtonPress, 'move': QEvent.Type.MouseMove,
         'release': QEvent.Type.MouseButtonRelease}[kind]
    button = Qt.MouseButton.NoButton if kind == 'move' else Qt.MouseButton.LeftButton
    buttons = Qt.MouseButton.NoButton if kind == 'release' else Qt.MouseButton.LeftButton
    p = QPointF(x, y)
    if pen:
        return QMouseEvent(t, p, p, p, button, buttons, Qt.KeyboardModifier.NoModifier, stylus())
    return QMouseEvent(t, p, p, button, buttons, Qt.KeyboardModifier.NoModifier)


def new_canvas():
    from vectordrive.ui.canvas import Canvas
    c = Canvas()
    c.resize(400, 300)
    c.scale, c.ox, c.oy = 2.0, 0.0, 300.0                # 2 px par mm, origine en bas à gauche
    return c


class Listeners(unittest.TestCase):
    def setUp(self):
        self.c = new_canvas()
        self.addCleanup(self.c.deleteLater)

    def test_listener_takes_the_event(self):
        self.assertTrue(hasattr(self.c, 'tablet_listeners'), BEFORE)
        got = []

        def fn(canvas, ev):
            got.append((canvas, ev.type(), round(ev.pressure(), 2), ev.pointerType()))
            canvas.pressure = ev.pressure()
            return True

        self.c.tablet_listeners.append(fn)
        ev = tablet('press', 50, 60, 0.3)
        QApplication.sendEvent(self.c, ev)
        self.assertTrue(ev.isAccepted())                 # pris : Qt n'en fait pas de souris
        self.assertEqual(got, [(self.c, QEvent.Type.TabletPress, 0.3, PEN)])
        self.assertAlmostEqual(self.c.pressure_scale(), 0.3, places=5)

    def test_not_taken_is_ignored_like_before(self):
        ev = tablet('press', 50, 60)
        QApplication.sendEvent(self.c, ev)
        self.assertFalse(ev.isAccepted())               # sans écouteur : Qt le rejoue en souris, comme avant
        self.assertIsNone(getattr(self.c, 'pressure', 'absent'), BEFORE)
        self.c.tablet_listeners.append(lambda canvas, ev: False)
        ev = tablet('move', 52, 60)
        QApplication.sendEvent(self.c, ev)
        self.assertFalse(ev.isAccepted())

    def test_first_taker_wins_and_errors_are_logged(self):
        self.assertTrue(hasattr(self.c, 'tablet_listeners'), BEFORE)
        seen = []

        def broken(canvas, ev):
            seen.append('cassé')
            raise RuntimeError('écouteur en panne')

        self.c.tablet_listeners += [broken, lambda c, e: seen.append('prend') or True,
                                    lambda c, e: seen.append('jamais')]
        from vectordrive import journal
        with mock.patch.object(journal, 'record') as rec:
            ev = tablet('press', 10, 10)
            QApplication.sendEvent(self.c, ev)
        self.assertTrue(ev.isAccepted())
        self.assertEqual(seen, ['cassé', 'prend'])
        self.assertEqual(rec.call_count, 1)
        self.assertIs(rec.call_args.args[0], RuntimeError)
        self.assertEqual(rec.call_args.kwargs.get('where'), 'tablette')


class Pressure(unittest.TestCase):
    def setUp(self):
        self.c = new_canvas()
        self.addCleanup(self.c.deleteLater)

    def test_scale_bounds(self):
        self.assertTrue(hasattr(self.c, 'pressure_scale'), BEFORE)
        self.assertEqual(self.c.pressure_scale(), 1.0)
        for p, want in ((0.0, 0.02), (0.5, 0.5), (9.0, 4.0), ('x', 1.0)):
            self.c.pressure = p
            self.assertAlmostEqual(self.c.pressure_scale(), want)

    def test_real_mouse_forgets_pressure_stylus_mouse_keeps_it(self):
        self.c.pressure = 0.4
        QApplication.sendEvent(self.c, mouse('move', 20, 20, pen=True))
        self.assertEqual(self.c.pressure, 0.4, BEFORE)
        QApplication.sendEvent(self.c, mouse('press', 20, 20, pen=True))
        QApplication.sendEvent(self.c, mouse('release', 20, 20, pen=True))
        self.assertEqual(self.c.pressure, 0.4)
        QApplication.sendEvent(self.c, mouse('move', 30, 30))
        self.assertIsNone(self.c.pressure)               # une vraie souris : les tailles réglées


def rect_shape(x0, y0, x1, y1):
    from vectordrive.core import geom
    from vectordrive.core.document import Shape
    return Shape(path=geom.Path([geom.polyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], closed=True)]))


class Brushes(unittest.TestCase):
    def setUp(self):
        self.c = new_canvas()
        self.addCleanup(self.c.deleteLater)
        self.c.eraser_radius = 4.0

    def stroke(self, tool, pressures, pen=True):
        """Un passage de gauche à droite (y = 20 mm, de x = 5 mm par pas de 12 mm), la pression posée avant chaque
        événement."""
        self.c.tool_obj = tool
        self.c.tool = 'eraser'
        xs = [5 + 12 * k for k in range(len(pressures))]
        for k, (x, p) in enumerate(zip(xs, pressures)):
            if pen:
                self.c.pressure = p                      # posée par un écouteur, avant chaque événement du stylet
            kind = 'press' if k == 0 else 'release' if k == len(xs) - 1 else 'move'
            QApplication.sendEvent(self.c, mouse(kind, x * 2, 300 - 40, pen=pen))

    def test_eraser_radius_per_point(self):
        from vectordrive.ui import tools as T
        with mock.patch.object(self.c, 'erase', return_value=0) as er:
            self.stroke(T.EraserTool(self.c), [0.25, 0.5, 0.75, 1.0])
        pts, radius = er.call_args.args
        self.assertIsInstance(radius, list, BEFORE)
        self.assertEqual(len(radius), len(pts))
        self.assertAlmostEqual(radius[0], 1.0)
        self.assertAlmostEqual(radius[-1], 4.0)
        self.assertEqual(radius, sorted(radius))
        self.c.pressure = 0.25                           # laissée par le stylet
        with mock.patch.object(self.c, 'erase', return_value=0) as er:            # puis la souris : un seul rayon,
            self.stroke(T.EraserTool(self.c), [None, None, None], pen=False)    # celui réglé
        self.assertEqual(er.call_args.args[1], 4.0)
        self.assertIsNone(self.c.pressure)

    def test_blob_brush_radius_per_point(self):
        from vectordrive.ui import tools as T
        with mock.patch.object(self.c, 'blob_paint', return_value=0) as bp:
            self.stroke(T.BlobBrushTool(self.c), [1.0, 0.5, 0.25])
        radius = bp.call_args.args[1]
        self.assertIsInstance(radius, list, BEFORE)
        self.assertAlmostEqual(radius[0], 4.0)
        self.assertAlmostEqual(radius[-1], 1.0)

    def test_variable_region_and_real_erase(self):
        from vectordrive.core import eraser as ER
        thin = ER.eraser_region([(0, 0), (40, 0)], 1.0)
        try:
            wedge = ER.eraser_region([(0, 0), (40, 0)], [1.0, 3.0])
        except Exception:                                # noqa: BLE001 — avant : un rayon seulement
            wedge = None
        self.assertTrue(hasattr(wedge, 'bounds'), BEFORE)
        self.assertAlmostEqual(wedge.bounds[1], -3.0, places=2)      # le bout le plus appuyé est le plus large
        self.assertLess(wedge.intersection(ER.eraser_region([(0, 0)], 0.5)).bounds[3], 1.01)
        self.assertGreater(wedge.area, thin.area)
        sh = rect_shape(10, 0, 70, 40)                               # 60 × 40 mm, coupé par le passage à y = 20
        self.c.doc.add(sh)
        from shapely.geometry import Point
        from vectordrive.core.pathops import _to_shapely
        from vectordrive.ui import tools as T
        self.stroke(T.EraserTool(self.c), [0.1, 0.4, 0.7, 1.0, 1.0, 1.0, 1.0])     # x = 5 … 77 mm
        self.assertGreaterEqual(len(sh.path.contours), 2)            # la forme est coupée en deux
        left = _to_shapely(sh.path)
        self.assertTrue(left.contains(Point(12, 21.5)))              # au début, appui léger : sillon fin
        self.assertFalse(left.contains(Point(65, 21.5)))             # à la fin, appui fort : 4 mm de rayon
        self.assertTrue(left.contains(Point(65, 25)))


class SculptAndLiquify(unittest.TestCase):
    def setUp(self):
        self.c = new_canvas()
        self.addCleanup(self.c.deleteLater)

    def test_sculpt_strength_follows_pressure(self):
        import numpy as np
        from vectordrive.core import galbe as GB
        from vectordrive.ui import tools as T
        peaks = {}
        for p in (None, 0.5):
            tool = T.SculptTool(self.c)
            H = np.zeros((40, 40))
            self.c.sculpt_params = {'brush': 'ajouter', 'radius': 3.0, 'strength': 0.2, 'mask': 'partout'}
            self.c.pressure = p
            with mock.patch.object(tool, 'target', return_value=object()), \
                    mock.patch.object(GB, 'decode', return_value=(H, 0.0, 40.0, 1.0)), \
                    mock.patch.object(tool, '_refresh'):
                tool.press(QPointF(0, 0), (20.0, 20.0), None)
            peaks[p] = float(H.max())
        self.assertGreater(peaks[None], 0.0)
        self.assertAlmostEqual(peaks[0.5] / peaks[None], 0.5, places=5, msg=BEFORE)

    def test_liquify_intensity_follows_pressure_during_the_stroke(self):
        from vectordrive.core import liquify as LQ
        from vectordrive.ui import tools as T
        params = LQ.Params(intensity=0.6)
        tool = T.LiquifyTool(self.c, params)
        seen = []

        class Spy:
            changed = False

            def dab(self, c):
                seen.append(round(params.intensity, 4))

        with mock.patch.object(tool, '_targets', return_value=[]):
            self.c.pressure = 1.0
            tool.press(QPointF(0, 0), (0.0, 0.0), None)
        tool.pool = [[None, Spy()]]
        self.c.pressure = 0.5
        tool.move(QPointF(0, 0), (30.0, 0.0), None)
        self.assertTrue(seen)
        self.assertEqual(seen[-1], 0.3, BEFORE)
        tool.release(QPointF(0, 0), (31.0, 0.0), None)
        self.assertAlmostEqual(params.intensity, 0.6)                 # la force réglée revient après le geste

    def test_liquify_intensity_restored_when_a_dab_fails(self):
        from vectordrive.core import liquify as LQ
        from vectordrive.ui import tools as T
        params = LQ.Params(intensity=0.6)
        tool = T.LiquifyTool(self.c, params)
        seen = []

        class Breaks:
            changed = False
            fail = False

            def dab(self, c):
                seen.append(round(params.intensity, 4))
                if self.fail:
                    raise RuntimeError('touche en échec')

        spy = Breaks()
        with mock.patch.object(tool, '_targets', return_value=[]):
            tool.press(QPointF(0, 0), (0.0, 0.0), None)
        tool.pool = [[None, spy]]
        self.c.pressure = 0.5
        tool.move(QPointF(0, 0), (30.0, 0.0), None)
        self.assertEqual(seen[-1], 0.3, BEFORE)
        spy.fail = True
        with self.assertRaises(RuntimeError):
            tool.release(QPointF(0, 0), (31.0, 0.0), None)
        self.assertAlmostEqual(params.intensity, 0.6)                 # rendue malgré l'échec
        spy.fail = False
        with mock.patch.object(tool, '_targets', return_value=[]):
            self.c.pressure = 1.0
            tool.press(QPointF(0, 0), (40.0, 0.0), None)            # le geste suivant part de la force réglée
        tool.pool = [[None, spy]]
        tool.move(QPointF(0, 0), (70.0, 0.0), None)
        self.assertEqual(seen[-1], 0.6)
        tool.cancel()
        self.assertAlmostEqual(params.intensity, 0.6)


class UndoStep(unittest.TestCase):
    def test_one_undo_step_per_stylus_pass(self):
        from shapely.geometry import Point
        from vectordrive.core.pathops import _to_shapely
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            c = w.canvas
            c.resize(400, 300)
            c.scale, c.ox, c.oy = 2.0, 0.0, 300.0
            c.doc.add(rect_shape(10, 0, 70, 40))
            w.set_tool('eraser')
            c.eraser_radius = 4.0
            before = getattr(w, '_undo_pushes', 0)
            pressures = [0.1, 0.4, 0.7, 1.0, 1.0, 1.0, 1.0]
            for k, p in enumerate(pressures):                       # x = 5 … 77 mm, y = 20 mm, au stylet
                c.pressure = p
                kind = 'press' if k == 0 else 'release' if k == len(pressures) - 1 else 'move'
                QApplication.sendEvent(c, mouse(kind, (5 + 12 * k) * 2, 300 - 40, pen=True))
            sh = c.doc.layers[0].items[0]
            self.assertTrue(_to_shapely(sh.path).contains(Point(12, 21.5)), BEFORE)    # sillon fin au début
            self.assertEqual(getattr(w, '_undo_pushes', 0) - before, 1)                  # un seul pas
            w.undo()                                                                     # Ctrl+Z
            items = c.doc.layers[0].items
            self.assertEqual(len(items), 1)
            self.assertEqual(len(items[0].path.contours), 1)                             # la forme entière
        finally:
            w.set_tool('select')
            w.modified = False
            w.close()
            w.deleteLater()


class Doc(unittest.TestCase):
    def test_documented_as_available(self):
        t = (ROOT / 'docs' / 'plugins_api.md').read_text(encoding='utf-8')
        available = t[:t.index('## 10. Proposé')]
        for word in ('### 6.1 Stylet d’une tablette graphique', 'window.canvas.tablet_listeners',
                     'window.canvas.pressure', 'window.canvas.pressure_scale()'):
            self.assertIn(word, available, BEFORE)


if __name__ == '__main__':
    unittest.main()
