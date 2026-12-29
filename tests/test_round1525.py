"""Round 1525 — PySide6 6.12, numpy 2.3 et plus, Shapely 2.2 : ce que ces versions ont changé sous VectorDrive."""
import json
import math
import tempfile
import unittest
import unittest.mock

import numpy as np
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QTabBar

from vectordrive.cam import arcfit, arcfit_native
from vectordrive.core import solids
from vectordrive.core.document import Shape
from vectordrive.core.geom import Path, polyline
from vectordrive.ui import layout_keep, shortcuts
from vectordrive.ui.main_window import MainWindow

app = QApplication.instance() or QApplication([])


def bars(w):
    return [b for b in w.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly) if b.count()]


class Docks(unittest.TestCase):
    def setUp(self):
        self.w = MainWindow()
        self.addCleanup(self.w.close)
        self.w.resize(1600, 900)
        self.w.show()
        app.processEvents()

    def extra(self, *names):
        out = []
        for n in names:
            d = QDockWidget(n, self.w)
            d.setObjectName(n)
            d.setWidget(QLabel(n))
            self.w.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, d)
            d.show()
            out.append(d)
        return out

    def test_a_tabbed_panel_changes_group(self):
        """Avant (6.12) : rien ne se passait, le panneau restait dans ses onglets."""
        a, b, c = self.extra('a', 'b', 'c')
        self.w.tabifyDockWidget(a, b)
        app.processEvents()
        self.w.tabifyDockWidget(c, b)
        app.processEvents()
        self.assertEqual(self.w.tabifiedDockWidgets(c), [b])
        self.assertEqual(self.w.tabifiedDockWidgets(a), [])
        self.assertFalse(b.isHidden())
        self.assertTrue(b.toggleViewAction().isChecked())

    def test_no_panel_in_two_bars_after_a_layout_put_back(self):
        """Avant (6.11) : l'ancienne barre restait à côté de la neuve ; y déplacer un onglet arrêtait VectorDrive."""
        a, b, c = self.extra('a', 'b', 'c')
        self.w.tabifyDockWidget(a, b)
        self.w.tabifyDockWidget(a, c)
        app.processEvents()
        state = self.w.saveState()
        b.hide()
        app.processEvents()
        self.assertTrue(self.w.restoreState(state))
        self.w.columns.dress_tabs()
        app.processEvents()
        kept = self.w.columns.tab_bars()
        held = [bar.tabData(i) for bar in kept for i in range(bar.count()) if bar.tabData(i)]
        self.assertEqual(len(held), len(set(held)))
        self.assertEqual({bar.tabText(i) for bar in bars(self.w) for i in range(bar.count())} & {'\u2063'}, set())

    def test_names_given_back_after_a_layout_put_back(self):
        names = sorted(d.objectName() for d in self.w.columns.docks())
        self.w.restoreState(self.w.saveState())
        self.assertEqual(sorted(d.objectName() for d in self.w.columns.docks()), names)

    def test_panels_noted_out_of_the_session(self):
        folder = tempfile.mkdtemp()
        self.w.start_session(folder)
        self.assertTrue(self.w.save_session())
        noted = str(self.w.settings.value(layout_keep.PANELS_KEY)).split('|')
        self.assertIn('dims', noted)
        import pathlib
        index = json.loads((pathlib.Path(folder) / 'session.json').read_text(encoding='utf-8'))
        self.assertNotIn('panneaux', index)

    def escape(self, to):
        ev = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        ev.ignore()
        QApplication.sendEvent(to, ev)
        return ev.isAccepted()

    def test_escape_kept_with_the_arrow(self):
        """Avant (6.11) : la commande « Sélection » prenait Échap ; marqueurs, geste et sélection restaient."""
        c = self.w.canvas
        c.snap.auto_marks = False
        c.snap.tracked[:] = []
        self.assertTrue(self.escape(c))
        c.snap.tracked.append((1.0, 1.0))
        self.addCleanup(c.snap.tracked.clear)
        self.assertTrue(self.escape(c))

    def test_escape_empties_the_selection_and_leaves_a_field(self):
        w = self.w
        w.show()
        w.activateWindow()
        QApplication.processEvents()
        c = w.canvas
        sh = Shape(path=Path([polyline([(0, 0), (20, 0), (20, 20), (0, 20)], closed=True)]))
        c.doc.layers[0].items.append(sh)
        self.addCleanup(c.doc.layers[0].items.remove, sh)
        c.setFocus()
        c.select([sh])
        QTest.keyClick(c, Qt.Key.Key_Escape)
        self.assertEqual(list(c.selection), [])
        field = w.dims.fields['w']
        w.dims.show()
        field.setEnabled(True)
        with unittest.mock.patch.object(w, '_back_to_canvas') as back:
            QTest.keyClick(field, Qt.Key.Key_Escape)
        self.assertEqual(back.call_count, 1)


class Turned(unittest.TestCase):
    def test_partial_revolution_keeps_its_divisions(self):
        """Avant (Manifold 4) : 6 divisions sur un quart de tour au lieu de 24."""
        ring = Path([polyline([(10, 0), (20, 0), (20, 5), (10, 5)], closed=True)])
        for angle in (20, 90, 180, 360):
            want = math.pi * 300 * 5 * angle / 360
            self.assertAlmostEqual(solids.revolve(ring, axis=((0, 0), (0, 1)), angle=angle).volume() / want, 1, delta=2e-3)


class Sums(unittest.TestCase):
    def test_sum_by_slices(self):
        r = np.random.default_rng(4)
        for n in (0, 1, 8192, 8193, 30000):
            x = r.uniform(-1, 1, n)
            want = 0.0
            for i in range(0, n, 8192):
                want += float(x[i:i + 8192].sum())
            self.assertEqual(arcfit.slice_sum(x), want)

    @unittest.skipIf(arcfit_native.NATIVE is None, 'pas de moteur natif')
    def test_the_engine_is_accepted(self):
        """Avant (numpy 2.3) : la somme différait au dernier chiffre, le moteur était écarté."""
        self.assertTrue(arcfit_native._probe(arcfit_native.NATIVE))


class Isolated(unittest.TestCase):
    def test_tests_do_not_take_the_keys_of_typeedit(self):
        with unittest.mock.patch.dict('os.environ', {'VECTORDRIVE_NO_TYPEEDIT': '1'}):
            self.assertEqual(shortcuts.candidate_files(), [])


if __name__ == '__main__':
    unittest.main()
