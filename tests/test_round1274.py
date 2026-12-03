"""Round rtronq (demande du 03/12 : « CAD si on coupe un contour fermé au niveau de 2 points Maj+T tronque l'ouvert
selectionné ») : un contour fermé coupé en deux points (Mode Point « Couper », Couper un contour) donne deux morceaux
ouverts bout à bout dans la même forme. Tronquer (Maj+T, jeu TypeEdit : ID_COMPO_TRIM) retire désormais le morceau
voulu : en Mode Point, celui dont des points sont sélectionnés, tout de suite (le Mode Point reste) ; avec l'outil
Tronquer, celui qu'on clique. Un seul Ctrl+Z rend les deux morceaux. Ailleurs, Maj+T comme avant : l'outil Tronquer,
« Rien à tronquer » sur un trait isolé ou posé d'un seul bout.

Les menus ne sont jamais ouverts (`QMenu.exec`)."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtronq.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from tests import test_round1204 as r1204  # noqa: E402  (le banc d'essai du round 1204, sans ses essais)
from vectordrive.core import geom  # noqa: E402
from vectordrive.core import trim as TR  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.core.geom import Contour, Line, Path  # noqa: E402

pump = r1204.pump
BEFORE = 'avant : les bouts d\'un trait ouvert ne coupaient rien — le morceau entre les deux coupes restait'


def ends(path):
    return sorted((tuple(round(v, 6) for v in c.segments[0].start[:2]), tuple(round(v, 6) for v in c.segments[-1].end[:2]),
                   c.closed) for c in path.contours)


def halves():
    """Le carré 0..20 × 0..10 ouvert en (20, 0) et (0, 10) : deux morceaux bout à bout, dans la même forme."""
    a = Contour([Line((20, 0), (20, 10)), Line((20, 10), (0, 10))], False)
    b = Contour([Line((0, 10), (0, 0)), Line((0, 0), (20, 0))], False)
    return Path([a, b])


class Core(unittest.TestCase):
    """`trim.ends_on` et `trim.trim` seuls."""

    def test_piece_between_two_cuts_removed(self):
        p = halves()
        res = TR.trim(p, [], (20, 5))
        self.assertIsNotNone(res, BEFORE)
        self.assertEqual(ends(res), [((0, 10), (20, 0), False)])
        self.assertEqual(ends(TR.trim(p, [], (0, 5))), [((20, 0), (0, 10), False)])
        self.assertTrue(TR.ends_on(p.contours[0], p.contours[1].segments))

    def test_free_or_half_free_line_kept(self):
        line = Path([Contour([Line((0, 0), (30, 0))], False)])
        self.assertIsNone(TR.trim(line, [], (15, 0)), 'un trait isolé : rien, comme avant')
        post = [Line((30, -5), (30, 5))]                 # posé d'un seul bout
        self.assertFalse(TR.ends_on(line.contours[0], post))
        self.assertIsNone(TR.trim(line, post, (15, 0)), 'un seul bout posé : rien, comme avant')
        both = post + [Line((0, -5), (0, 5))]            # posé des deux bouts, sur d'autres objets
        self.assertEqual(TR.trim(line, both, (15, 0)).contours, [])
        self.assertFalse(TR.ends_on(geom.circle((0, 0), 5), both), 'un contour fermé n\'a pas de bouts')

    def test_inner_crossings_unchanged(self):
        h = Path([Contour([Line((0, 0), (30, 0))], False)])
        cut = [Line((0, -5), (0, 5)), Line((10, -5), (10, 5)), Line((30, -5), (30, 5))]
        self.assertEqual(ends(TR.trim(h, cut, (20, 0))), [((0, 0), (10, 0), False)])
        self.assertEqual(ends(TR.trim(h, cut, (3, 0))), [((10, 0), (30, 0), False)])


class Window(r1204.Base):
    """Le dessin : un carré, coupé en deux points ; Maj+T (le raccourci TypeEdit de Tronquer) au clavier."""

    def setUp(self):
        super().setUp()
        from vectordrive.ui.shortcuts import TE_ACTIONS
        self.assertEqual(TE_ACTIONS['ID_COMPO_TRIM'], 'tool_trim')
        self.w.A['tool_trim'].setShortcut(QKeySequence('Shift+T'))       # Maj+T : le jeu TypeEdit (TeTurboKey.ini)
        self.sq = Shape(path=Path([geom.rect(0, 0, 20, 10)]))
        self.w._add_items([self.sq])
        self.w.canvas.fit((-5, -5, 30, 20))
        self.w.canvas.select([self.sq])
        pump()

    def node_mode(self):
        self.w.set_tool('node')
        tool = self.w.canvas.tool_obj
        self.assertEqual(type(tool).__name__, 'NodeTool')
        self.assertIs(tool.shape(), self.sq)
        return tool

    def cut_two_points(self):
        """Mode Point, deux points sélectionnés, « Couper » : deux morceaux ouverts bout à bout."""
        tool = self.node_mode()
        tool.sel = {(0, 0), (0, 2)}
        self.w.node_break()
        self.assertEqual(len(self.sq.path.contours), 2)
        self.assertTrue(all(not c.closed for c in self.sq.path.contours))
        return tool

    def shift_t(self):
        self.w.activateWindow()
        self.w.canvas.setFocus()
        pump()
        QTest.keyClick(self.w.canvas, Qt.Key.Key_T, Qt.KeyboardModifier.ShiftModifier)
        pump()

    def click(self, x, y):
        tool = self.w.canvas.tool_obj
        tool.press(self.w.canvas.to_screen(x, y), (x, y), None)
        pump()

    def test_shift_t_removes_selected_piece_in_node_mode(self):
        """Mode Point, un point du 1er morceau sélectionné, Maj+T : ce morceau retiré, l'autre gardé, le Mode Point
        aussi (sa coche) ; un Ctrl+Z : les deux morceaux."""
        tool = self.cut_two_points()
        cut = ends(self.sq.path)
        first = self.sq.path.contours[0]
        tool.sel = {(0, 1)}                              # le point du milieu du 1er morceau
        self.shift_t()
        self.assertEqual(len(self.sq.path.contours), 1, BEFORE)
        self.assertIsNot(self.sq.path.contours[0], first)
        self.assertEqual(ends(self.sq.path), [e for e in cut if e != ends(Path([first]))[0]])
        self.assertEqual(self.w.canvas.tool, 'node', 'le Mode Point reste')
        self.assertIs(self.w.canvas.tool_obj, tool)
        self.assertTrue(self.w.A['tool_node'].isChecked())
        self.assertFalse(self.w.A['tool_trim'].isChecked())
        self.assertFalse(tool.sel)
        self.w.undo()
        pump()
        live = next(s for s in self.w.canvas.doc.iter_items() if isinstance(s, Shape))
        self.assertEqual(ends(live.path), cut, 'un seul Ctrl+Z : les deux morceaux')

    def test_trim_tool_click_removes_piece(self):
        """Maj+T sans point sélectionné : l'outil Tronquer (comme avant) ; un clic sur un morceau le retire, un
        Ctrl+Z le rend."""
        tool = self.cut_two_points()
        cut = ends(self.sq.path)
        tool.sel.clear()
        self.shift_t()
        self.assertEqual(self.w.canvas.tool, 'trim')
        self.assertEqual(len(self.sq.path.contours), 2)
        self.click(20, 5)
        self.assertEqual(len(self.sq.path.contours), 1, BEFORE)
        self.assertEqual(ends(self.sq.path), [((0, 10), (20, 0), False)])
        self.w.undo()
        pump()
        live = next(s for s in self.w.canvas.doc.iter_items() if isinstance(s, Shape))
        self.assertEqual(ends(live.path), cut)

    def test_knife_cut_then_trim(self):
        """Couper un contour (le trait de part en part) puis l'outil Tronquer : le morceau cliqué retiré."""
        self.w.canvas.select([])
        self.assertGreaterEqual(self.w.knife_line((10, -5), (10, 15)), 2)
        self.assertEqual(len(self.sq.path.contours), 2)
        self.w.set_tool('trim')
        self.click(20, 5)
        self.assertEqual(len(self.sq.path.contours), 1, BEFORE)
        xs = [x for c in self.sq.path.contours for x, _y in c.flatten(0.01)]
        self.assertLessEqual(max(xs), 10 + 1e-6, 'la moitié droite retirée')

    def test_closed_contour_unchanged(self):
        """Mode Point sur le carré fermé, un point sélectionné, Maj+T : l'outil Tronquer, rien retiré (comme avant)."""
        tool = self.node_mode()
        tool.sel = {(0, 1)}
        self.shift_t()
        self.assertEqual(self.w.canvas.tool, 'trim')
        self.assertTrue(self.w.A['tool_trim'].isChecked())
        self.assertEqual(len(self.sq.path.contours), 1)
        self.assertTrue(self.sq.path.contours[0].closed)

    def test_free_open_line_unchanged(self):
        """Mode Point sur un trait isolé, un point sélectionné, Maj+T : l'outil Tronquer, le trait gardé."""
        line = Shape(path=Path([Contour([Line((40, 0), (60, 0)), Line((60, 0), (60, 10))], False),
                                Contour([Line((80, 0), (90, 0))], False)]))
        self.w._add_items([line])
        self.w.canvas.select([line])
        self.w.set_tool('node')
        tool = self.w.canvas.tool_obj
        self.assertIs(tool.shape(), line)
        tool.sel = {(0, 1)}
        self.shift_t()
        self.assertEqual(self.w.canvas.tool, 'trim')
        self.assertEqual(len(line.path.contours), 2)


if __name__ == '__main__':
    unittest.main()
