"""Round rspeed3 (campagne du 10/12 : « invest debug improve until 17pm ») — l'œil d'une opération du panneau FAO sur
un grand dessin : un œil cliqué ne refait plus les tracés de tous les parcours montrés, seulement ceux qui ont changé.
Essais de comptage (quels parcours sont retracés) et d'équivalence (le tracé gardé est celui qu'on referait de zéro ;
mêmes lignes, mêmes parcours montrés, même demande de peinture), jamais de durée."""
import contextlib
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rspeed3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

NAMES = ('Ébauche', 'Finition', 'Repère', 'Marquage')
RECTS = ((0, 0, 20, 14), (22, 0, 12, 8), (0, 30, 10, 10), (30, 30, 8, 8))


def elements(path) -> list:
    """Un QPainterPath en clair : [(nature, x, y)]."""
    out = []
    for i in range(path.elementCount()):
        e = path.elementAt(i)
        out.append((int(e.type.value) if hasattr(e.type, 'value') else int(e.type), e.x, e.y))
    return out


class Eye(unittest.TestCase):
    """Une fenêtre montrée, quatre rectangles, quatre gravures calculées et dessinées (la deuxième liée au parcours
    précédent)."""

    def setUp(self):
        from vectordrive.cam import model
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.resize(1400, 900)
        self.w.show()
        app.processEvents()
        self.addCleanup(self.close)
        self.p, self.c = self.w.cam_panel, self.w.canvas
        self.addCleanup(self.w.settings.remove, self.p.LAST_KEY)
        doc = self.c.doc
        shapes = [doc.add(Shape(path=geom.Path([geom.rect(*r)]), tool=0)) for r in RECTS]
        s = self.p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.operations = [model.Operation(name=n, kind='gravure', tool_id=tool.id, items=[sh.id], depth=0.2)
                        for n, sh in zip(NAMES, shapes)]
        s.operations[1].link_previous = True
        self.p.save(s)
        self.p.compute()
        self.assertEqual([tp.name for tp in self.p.toolpaths], list(NAMES))
        self.c.fit()
        self.c.grab()                                    # tous les tracés faits
        self.tps = list(self.p.toolpaths)

    def close(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    # --- outils ----------------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def traced(self):
        """`with self.traced() as seen:` — les parcours dont le tracé est refait (`Toolpath.polylines`), en ordre."""
        from vectordrive.cam import model
        real, seen = model.Toolpath.polylines, []

        def spy(tp, *a, **k):
            seen.append(tp.name)
            return real(tp, *a, **k)
        with mock.patch.object(model.Toolpath, 'polylines', spy):
            yield seen

    def drawn(self, tp) -> tuple:
        """Le tracé que le canevas peint pour ce parcours, en clair."""
        bands, rapid = self.c._toolpath_bands(tp)
        return [elements(b) for b in bands], elements(rapid)

    def fresh(self, tp) -> tuple:
        """Le même, refait de zéro (rien de gardé, rien de mis de côté) : la référence."""
        c = self.c
        kept, aside = c._tp_cache, getattr(c, '_tp_old', None)
        c._tp_cache, c._tp_old = {}, {}
        try:
            return self.drawn(tp)
        finally:
            c._tp_cache = kept
            if aside is not None:
                c._tp_old = aside

    def lines(self) -> dict:
        """L'état visible : l'œil de chaque ligne d'opération, la case de chaque parcours, les parcours montrés."""
        p = self.p
        role = Qt.ItemDataRole.UserRole
        return {'yeux': [p.ops.item(r, p.EYE_COL).data(role) for r in range(len(NAMES))],
                'cases': [p.paths.item(i).checkState() == Qt.CheckState.Checked for i in range(p.paths.count())],
                'montrés': [tp.name for tp in p.toolpaths if tp.shown],
                'canevas': [tp.name for tp, _c in self.c.toolpaths]}

    def assert_as_fresh(self, names):
        """Le canevas montre ces parcours, à leur couleur, et le tracé de chacun est celui qu'on referait de zéro."""
        from vectordrive.ui.cam_panel import path_colors
        col = path_colors()
        want = [(tp, col[i % len(col)]) for i, tp in enumerate(self.p.toolpaths) if tp.name in names]
        self.assertEqual([(id(tp), c) for tp, c in self.c.toolpaths], [(id(tp), c) for tp, c in want])
        for tp, _c in want:
            self.assertEqual(self.drawn(tp), self.fresh(tp), tp.name)

    def click_eye(self, r: int) -> None:
        self.p._pressed_rows = []
        self.p._eye_clicked(r, self.p.EYE_COL)

    # --- essais ----------------------------------------------------------------------------------------------
    def test_hiding_one_path_retraces_no_other(self):
        before = {tp.name: self.drawn(tp) for tp in self.tps}
        with self.traced() as seen:
            self.click_eye(2)
            app.processEvents()
            self.c.grab()
        self.assertEqual(seen, [], 'avant : les tracés des trois parcours restés montrés refaits')
        self.assertEqual(self.lines(), {'yeux': [True, True, False, True], 'cases': [True, True, False, True],
                                        'montrés': ['Ébauche', 'Finition', 'Marquage'],
                                        'canevas': ['Ébauche', 'Finition', 'Marquage']})
        self.assert_as_fresh(('Ébauche', 'Finition', 'Marquage'))
        for tp in self.tps:
            if tp.name != 'Repère':
                self.assertEqual(self.drawn(tp), before[tp.name], tp.name)
        # le tracé du parcours caché n'est pas gardé (mémoire : rien de plus que les parcours montrés)
        self.assertNotIn(id(self.tps[2]), self.c._tp_cache)
        self.assertNotIn(id(self.tps[2]), self.c._tp_old)

    def test_showing_it_again_retraces_this_one_only_and_asks_for_a_repaint(self):
        before = {tp.name: self.drawn(tp) for tp in self.tps}
        self.click_eye(2)
        app.processEvents()
        with self.traced() as seen:
            self.click_eye(2)
            app.processEvents()                          # la peinture demandée par `set_toolpaths` (invalidate)
        self.assertEqual(seen, ['Repère'], 'avant : les quatre tracés refaits ; la peinture est toujours demandée')
        self.assertEqual(self.lines(), {'yeux': [True] * 4, 'cases': [True] * 4, 'montrés': list(NAMES),
                                        'canevas': list(NAMES)})
        self.assert_as_fresh(NAMES)
        self.assertEqual({tp.name: self.drawn(tp) for tp in self.tps}, before)

    def test_several_eyes_at_once_retrace_only_the_paths_shown_again(self):
        """Plusieurs lignes choisies : autant de `set_toolpaths` de suite, sans peinture entre eux."""
        p = self.p
        p._reselect([0, 1])
        self.assertIs(p.eye_chosen(False), False)
        self.c.grab()
        self.assertEqual(self.lines()['canevas'], ['Repère', 'Marquage'])
        with self.traced() as seen:
            self.assertIs(p.eye_chosen(True), True)
            self.c.grab()
        self.assertEqual(sorted(seen), ['Finition', 'Ébauche'], 'avant : les quatre tracés refaits')
        self.assertEqual(self.lines(), {'yeux': [True] * 4, 'cases': [True] * 4, 'montrés': list(NAMES),
                                        'canevas': list(NAMES)})
        self.assert_as_fresh(NAMES)

    def test_new_moves_are_retraced(self):
        """Des mouvements remplacés (calcul, reprise, liaisons refaites : `tp.moves = …`) : ce tracé-là est refait."""
        from vectordrive.cam.model import Move
        tp = self.tps[1]
        old = self.drawn(tp)
        tp.moves = [Move(m.kind, m.x + 1.5, m.y, m.z, m.cx + 1.5, m.cy) for m in tp.moves]
        with self.traced() as seen:
            self.p._repaint_paths()
            self.c.grab()
        self.assertEqual(seen, ['Finition'], 'avant : les quatre tracés refaits')
        self.assertNotEqual(self.drawn(tp), old)
        self.assert_as_fresh(NAMES)

    def test_moves_added_to_the_same_list_are_retraced(self):
        from vectordrive.cam.model import Move
        tp = self.tps[3]
        old = self.drawn(tp)
        last = tp.moves[-1]
        tp.moves.append(Move('rapid', last.x + 7.0, last.y + 3.0, last.z))
        with self.traced() as seen:
            self.p._repaint_paths()
            self.c.grab()
        self.assertEqual(seen, ['Marquage'], 'avant : les quatre tracés refaits')
        self.assertNotEqual(self.drawn(tp), old)
        self.assert_as_fresh(NAMES)

    def test_another_zoom_retraces_the_arcs_as_before(self):
        """La finesse des arcs suit le zoom du moment où le tracé est fait : un tracé gardé à une autre finesse est
        refait, comme avant — même si le zoom change entre l'œil cliqué et la peinture."""
        from vectordrive.cam import model
        c = self.c
        arc = model.Toolpath(op_id='', tool_id='', name='Arc', moves=[
            model.Move('rapid', 0.0, 0.0, 5.0), model.Move('plunge', 0.0, 0.0, -1.0),
            model.Move('arc_cw', 30.0, 0.0, -1.0, 15.0, 0.0), model.Move('rapid', 30.0, 0.0, 5.0)])
        both = [(arc, '#ff0000'), (self.tps[0], '#00ff00')]
        c.set_toolpaths(both)
        c.grab()
        coarse = self.drawn(arc)
        with self.traced() as seen:
            c.set_toolpaths(both)                        # les mêmes, au même zoom : rien à refaire
            c.grab()
        self.assertEqual(seen, [], 'avant : les deux tracés refaits')
        with self.traced() as seen:
            c.set_toolpaths(both)                        # l'œil cliqué…
            c.zoom_at(4.0, QPointF(c.width() / 2, c.height() / 2))        # … puis le zoom, avant la peinture
            c.grab()
        self.assertEqual(sorted(seen), ['Arc', 'Ébauche'])
        fine = self.drawn(arc)
        self.assertGreater(len(fine[0][-1]), len(coarse[0][-1]), 'l’arc est aplati plus finement, vu de plus près')
        self.assertEqual(fine, self.fresh(arc))
        self.assertEqual(self.drawn(self.tps[0]), self.fresh(self.tps[0]))


if __name__ == '__main__':
    unittest.main()
