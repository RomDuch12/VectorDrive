"""Round rtronq2 (relecture du round 1274, Tronquer le morceau entre deux coupes) : en Mode Point, Maj+T ne retire
tout de suite qu'un morceau sans croisement intérieur (traversé par un autre trait : l'outil Tronquer, qui n'en ôte
qu'un bout) ; un contour ouvert dont les deux bouts sont au même point (polyligne DXF non marquée fermée) n'est pas
« un morceau entre deux coupes » : jamais supprimé tout entier. Aussi : un cercle coupé en deux points (morceaux
courbes), deux morceaux choisis à la fois, et le 2e Ctrl+Z qui s'arrête à la coupe.

Les menus ne sont jamais ouverts (`QMenu.exec`)."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtronq2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from tests import test_round1204 as r1204  # noqa: E402  (le banc d'essai du round 1204, sans ses essais)
from vectordrive.core import geom  # noqa: E402
from vectordrive.core import nodes as N  # noqa: E402
from vectordrive.core import trim as TR  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.core.geom import Contour, Line, Path  # noqa: E402

pump = r1204.pump
CROSSED = 'avant : un morceau croisé à l\'intérieur partait en entier (Tronquer n\'en ôte qu\'un bout)'
LOOP = 'avant : une polyligne ouverte bouclée, posée par son point de départ, était supprimée tout entière'


def ends(path):
    return sorted((tuple(round(v, 6) for v in c.segments[0].start[:2]), tuple(round(v, 6) for v in c.segments[-1].end[:2]),
                   c.closed) for c in path.contours)


def loop():
    """Une polyligne ouverte qui revient à son départ (0, 0) — comme un DXF sans le drapeau « fermée »."""
    return Contour([Line((0, 0), (10, 0)), Line((10, 0), (10, 10)), Line((10, 10), (0, 0))], False)


POST = Line((-5, 5), (5, -5))                            # un trait qui la touche en (0, 0) seulement


class Core(unittest.TestCase):

    def test_loop_not_a_piece(self):
        c = loop()
        self.assertFalse(TR.ends_on(c, [POST]), LOOP)
        self.assertIsNone(TR.trim(Path([c]), [POST], (10, 5)), LOOP)

    def test_curved_halves(self):
        """Un cercle ouvert en deux points : chaque demi-cercle (coniques) retiré en entier, l'autre gardé."""
        circ = geom.circle((0, 0), 10)
        n = N.node_count(circ)
        a, b = N.break_many(circ, [0, n // 2])
        self.assertTrue(TR.ends_on(a, b.segments) and TR.ends_on(b, a.segments))
        mid = a.segments[0].point(0.5)
        res = TR.trim(Path([a, b]), [], mid)
        self.assertEqual(len(res.contours), 1)
        self.assertAlmostEqual(res.contours[0].length(), b.length(), places=9)


class Window(r1204.Base):
    """Maj+T (le raccourci TypeEdit de Tronquer) au clavier, en Mode Point."""

    def setUp(self):
        super().setUp()
        self.w.A['tool_trim'].setShortcut(QKeySequence('Shift+T'))
        self.w.canvas.fit((-15, -15, 45, 30))
        pump()

    def add(self, contour):
        sh = Shape(path=Path([contour]))
        self.w._add_items([sh])
        pump()
        return sh

    def node_mode(self, sh):
        self.w.canvas.select([sh])
        self.w.set_tool('node')
        tool = self.w.canvas.tool_obj
        self.assertEqual(type(tool).__name__, 'NodeTool')
        self.assertIs(tool.shape(), sh)
        return tool

    def cut(self, sh, ks):
        tool = self.node_mode(sh)
        tool.sel = {(0, k) for k in ks}
        self.w.node_break()
        self.assertEqual(len(sh.path.contours), len(ks))
        return tool

    def shift_t(self):
        self.w.activateWindow()
        self.w.canvas.setFocus()
        pump()
        QTest.keyClick(self.w.canvas, Qt.Key.Key_T, Qt.KeyboardModifier.ShiftModifier)
        pump()

    def click(self, x, y):
        self.w.canvas.tool_obj.press(self.w.canvas.to_screen(x, y), (x, y), None)
        pump()

    def live(self):
        return [s for s in self.w.canvas.doc.iter_items() if isinstance(s, Shape)]

    def test_crossed_piece_not_removed_whole(self):
        """Le carré coupé en deux points, le 1er morceau traversé par un trait ; Maj+T en Mode Point : rien retiré,
        l'outil Tronquer ; un clic n'en ôte que le bout cliqué."""
        sq = self.add(geom.rect(0, 0, 20, 10))
        bar = self.add(Contour([Line((15, 5), (25, 5))], False))
        tool = self.cut(sq, (0, 2))
        first = sq.path.contours[0]
        self.assertEqual(ends(Path([first])), [((20, 0), (0, 10), False)])
        tool.sel = {(0, 1)}
        self.shift_t()
        self.assertEqual(len(sq.path.contours), 2, CROSSED)
        self.assertEqual(self.w.canvas.tool, 'trim')
        self.click(20, 8)                                # le bout de (20, 5) à (0, 10)
        self.assertEqual(ends(sq.path), [((0, 10), (20, 0), False), ((20, 0), (20, 5), False)])
        self.assertEqual(len(bar.path.contours), 1)

    def test_loop_kept(self):
        """Une polyligne ouverte bouclée touchée en son départ : Maj+T en Mode Point puis un clic, rien retiré."""
        sh = self.add(loop())
        self.add(Contour([POST], False))
        tool = self.node_mode(sh)
        tool.sel = {(0, 1)}
        self.shift_t()
        self.assertEqual(self.w.canvas.tool, 'trim')
        self.click(10, 5)
        self.assertIn(sh, self.live(), LOOP)
        self.assertEqual(len(sh.path.contours), 1, LOOP)
        self.assertAlmostEqual(sh.path.contours[0].length(), loop().length(), places=9)

    def test_circle_cut_two_points(self):
        """Un cercle coupé en deux points (morceaux courbes) : Maj+T retire le morceau choisi, l'autre gardé."""
        circ = geom.circle((5, 5), 8)
        n = N.node_count(circ)
        self.assertGreaterEqual(n, 4)
        sh = self.add(circ)
        tool = self.cut(sh, (0, n // 2))
        keep = sh.path.contours[1]
        tool.sel = {(0, 1)}
        self.shift_t()
        self.assertEqual(self.w.canvas.tool, 'node')
        self.assertEqual(len(sh.path.contours), 1)
        self.assertAlmostEqual(sh.path.contours[0].length(), keep.length(), places=9)
        self.assertAlmostEqual(keep.length(), circ.length() / 2, places=6)

    def test_two_pieces_at_once(self):
        """Le carré coupé à ses quatre coins, les deux côtés horizontaux choisis : tous deux retirés d'un coup, un
        Ctrl+Z les rend."""
        sq = self.add(geom.rect(0, 0, 20, 10))
        tool = self.cut(sq, (0, 1, 2, 3))
        four = ends(sq.path)
        flat = [ci for ci, c in enumerate(sq.path.contours) if abs(c.segments[0].start[1] - c.segments[-1].end[1]) < 1e-9]
        self.assertEqual(len(flat), 2)
        tool.sel = {(ci, 0) for ci in flat}
        self.shift_t()
        self.assertEqual(self.w.canvas.tool, 'node')
        self.assertEqual(len(sq.path.contours), 2)
        self.assertTrue(all(abs(c.segments[0].start[0] - c.segments[-1].end[0]) < 1e-9 for c in sq.path.contours),
                        'les côtés verticaux restent')
        self.w.undo()
        pump()
        self.assertEqual(ends(self.live()[0].path), four)

    def test_second_undo_stops_at_cut(self):
        """Couper, Maj+T, Ctrl+Z : les deux morceaux ; 2e Ctrl+Z : le carré fermé, toujours là (pas au-delà)."""
        sq = self.add(geom.rect(0, 0, 20, 10))
        tool = self.cut(sq, (0, 2))
        cut = ends(sq.path)
        tool.sel = {(0, 1)}
        self.shift_t()
        self.assertEqual(len(sq.path.contours), 1)
        self.w.undo()
        pump()
        self.assertEqual(ends(self.live()[0].path), cut)
        self.w.undo()
        pump()
        shapes = self.live()
        self.assertEqual(len(shapes), 1, 'le carré est toujours là')
        self.assertEqual(len(shapes[0].path.contours), 1)
        self.assertTrue(shapes[0].path.contours[0].closed, 'le 2e Ctrl+Z rend le carré d\'avant la coupe')


if __name__ == '__main__':
    unittest.main()
