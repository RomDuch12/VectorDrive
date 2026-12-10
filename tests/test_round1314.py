"""Round rspeed2 (campagne du 09/12 : « invest debug improve until 4.30am ») — lenteurs mesurées sur un grand dessin,
gardées par des essais de comptage (nombre d'appels) ou de rapport (deux mesures de la même machine), jamais par une
durée absolue :
- les ensembles liés (`cam.linked_sets`) lisent les encombrements du dessin une fois par lecture, pas une fois par
  opération ;
- un clic sur un œil ou sur un bouton marche/arrêt du panneau FAO ne reparcourt plus les mouvements des parcours
  restés les mêmes (temps estimé, longueurs) ; un parcours, une avance, un réglage du temps changés : refaits ;
- le filtre de sélection (F9) absent ne coûte plus la lecture d'un attribut absent d'un objet Qt par objet du dessin."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rspeed2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

NAMES = ('Ébauche', 'Finition', 'Repère', 'Marquage')
RECTS = ((0, 0, 20, 14), (22, 0, 12, 8), (0, 30, 10, 10), (30, 30, 8, 8))


def drawing(rects):
    """Un dessin de rectangles et le réglage de leurs gravures (une par rectangle, même fraise de 2 mm)."""
    from vectordrive.cam import model
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Shape
    doc = Document()
    tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
    ops = []
    for k, r in enumerate(rects):
        sh = doc.add(Shape(path=geom.Path([geom.rect(*r)]), tool=0))
        ops.append(model.Operation(name=f'Gravure {k}', kind='gravure', tool_id=tool.id, items=[sh.id], depth=0.2))
    return doc, model.CamSetup(tools=[tool], operations=ops)


# --- les ensembles liés : les encombrements du dessin lus une fois ---------------------------------------------
class Zones(unittest.TestCase):

    def setUp(self):
        near = [(12.0 * k, 0, 10, 8) for k in range(6)]                     # six gravures côte à côte…
        self.doc, self.s = drawing(near + [(500, 500, 10, 8)])              # … et une septième, ailleurs
        for o in self.s.operations[1:]:
            o.link_previous = True

    def test_the_drawing_is_read_once_for_all_the_operations(self):
        from vectordrive.cam import linked_sets as L
        with mock.patch.object(L, 'zones_index', wraps=L.zones_index) as read:
            sets = L.groups(self.s, self.doc)
        self.assertEqual(sets, [[0, 1, 2, 3, 4, 5]])                        # la septième, ailleurs : seule
        self.assertEqual(read.call_count, 1, 'avant : les encombrements de tout le dessin relus pour chaque '
                                             'opération (son empreinte parcourt tous les objets)')

    def test_one_operation_alone_reads_it_once_too(self):
        from vectordrive.cam import linked_sets as L
        with mock.patch.object(L, 'zones_index', wraps=L.zones_index) as read:
            found = L.used(self.s, 5, self.doc)
        self.assertEqual(sorted(found), [3, 4])                             # celles qui passent près d'elle
        self.assertEqual(read.call_count, 1, 'avant : une lecture par opération en jeu')

    def test_each_reading_sees_the_drawing_of_the_moment(self):
        """La lecture gardée ne vaut que pour un appel : un objet déplacé entre deux appels est vu."""
        from vectordrive.cam import linked_sets as L
        from vectordrive.core.geom import Affine
        self.assertEqual(L.groups(self.s, self.doc), [[0, 1, 2, 3, 4, 5]])
        layer = self.doc.layers[0]
        layer.items[6] = layer.items[6].transformed(Affine.translation(-430.0, -500.0))   # à côté des autres
        self.assertEqual(L.groups(self.s, self.doc), [[0, 1, 2, 3, 4, 5, 6]])
        zones = L._Zones(self.doc, self.s)
        self.assertIsNone(zones.index, 'avant : pas de lecture gardée')
        zones.of(self.s.operations[0])
        self.assertIs(zones.index, L.zones_index(self.doc))


# --- le panneau FAO : le temps et les longueurs des parcours restés les mêmes -------------------------------
class Panel(unittest.TestCase):
    """Une fenêtre montrée, quatre rectangles, quatre gravures calculées (la deuxième liée au parcours précédent)."""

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
        self.p = self.w.cam_panel
        self.addCleanup(self.w.settings.remove, self.p.LAST_KEY)
        doc = self.w.canvas.doc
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
        self.p._report()

    def close(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def fresh(self) -> dict:
        """Le temps estimé recalculé en entier, sans rien de gardé : la référence."""
        from vectordrive.cam import timing as TM
        p = self.p
        s = p.setup()
        known = {o.id: o for o in s.operations}
        run = [tp for tp in p.toolpaths if p.path_state(tp, known) is True]
        return TM.estimate(run, s, TM.spec_from_settings(self.w.settings))

    def same_as_fresh(self):
        est, ref = self.p.last_estimate, self.fresh()
        self.assertEqual([id(tp) for tp, _s in est['paths']], [id(tp) for tp, _s in ref['paths']])
        self.assertEqual([sec for _tp, sec in est['paths']], [sec for _tp, sec in ref['paths']])
        self.assertEqual((est['total'], est['changes'], est['change_s']),
                         (ref['total'], ref['changes'], ref['change_s']))

    def counted(self):
        """Le nombre de parcours dont tous les mouvements sont reparcourus : (temps, longueurs)."""
        from vectordrive.cam import model
        from vectordrive.cam import timing as TM
        lengths = model.Toolpath.lengths
        a = mock.patch.object(TM, 'path_seconds', wraps=TM.path_seconds)
        b = mock.patch.object(model.Toolpath, 'lengths', autospec=True, side_effect=lengths)
        return a, b

    def test_an_eye_walks_no_toolpath_again(self):
        p = self.p
        text = p.info.text()
        self.assertIn(NAMES[0], text)
        a, b = self.counted()
        with a as secs, b as lens:
            self.assertFalse(p.toggle_op_paths(0, False))
            self.assertTrue(p.toggle_op_paths(0, True))
            app.processEvents()
        self.assertEqual(secs.call_count, 0, 'avant : le temps de chaque parcours recalculé à chaque œil cliqué')
        self.assertEqual(lens.call_count, 0, 'avant : les longueurs de chaque parcours remesurées à chaque œil')
        self.same_as_fresh()
        self.assertEqual(p.info.text(), text)                               # le compte rendu : le même

    def test_the_power_button_walks_no_toolpath_again(self):
        p = self.p
        a, b = self.counted()
        with a as secs, b as lens:
            p.set_rows_on([2], False)
        self.assertEqual((secs.call_count, lens.call_count), (0, 0), 'avant : le temps et les longueurs des '
                                                                    'parcours restés les mêmes refaits')
        self.assertEqual([o.enabled for o in p.setup().operations], [True, True, False, True])
        self.assertEqual(len(p.last_estimate['paths']), 3)                  # le temps : ce qui est écrit
        self.same_as_fresh()
        with a as secs, b as lens:
            p.set_rows_on([2], True)
            app.processEvents()
        self.assertEqual((secs.call_count, lens.call_count), (0, 0))
        self.assertEqual(len(p.last_estimate['paths']), 4)
        self.same_as_fresh()

    def kept(self):
        """Rien de changé : le compte rendu refait ne reparcourt aucun parcours (avant : tous)."""
        a, b = self.counted()
        with a as secs, b as lens:
            self.p._report()
        self.assertEqual((secs.call_count, lens.call_count), (0, 0), 'avant : 4 et 4')

    def test_a_changed_feed_is_timed_again(self):
        p = self.p
        self.kept()
        before = dict((tp.name, sec) for tp, sec in p.last_estimate['paths'])
        s = p.setup()
        s.operations[0].feed = 123.0                                        # son avance : son temps change
        p.save(s)
        a, _b = self.counted()
        with a as secs:
            p._report()
            self.assertEqual(secs.call_count, 1)                            # le sien, pas les trois autres (avant : 4)
        after = dict((tp.name, sec) for tp, sec in p.last_estimate['paths'])
        self.assertNotEqual(after[NAMES[0]], before[NAMES[0]])
        self.assertEqual({n: after[n] for n in NAMES[1:]}, {n: before[n] for n in NAMES[1:]})
        self.same_as_fresh()
        s = p.setup()
        s.tools[0].plunge = 77.0                                            # l'outil de toutes : toutes refaites
        p.save(s)
        with a as secs:
            p._report()
            self.assertEqual(secs.call_count, 4)
        self.same_as_fresh()

    def test_a_changed_setting_is_timed_again(self):
        p = self.p
        self.kept()
        key = 'fao/vitesse_rapide'
        self.addCleanup(self.w.settings.remove, key)
        before = p.last_estimate['total']
        self.w.settings.setValue(key, 1200.0)                               # F10 : la vitesse des rapides
        a, _b = self.counted()
        with a as secs:
            p._report()
            self.assertEqual(secs.call_count, 4)
        self.assertGreater(p.last_estimate['total'], before)
        self.same_as_fresh()

    def test_replaced_moves_are_walked_again(self):
        """Les mouvements d'un parcours remplacés (`tp.moves = …` : reprise, liaisons refaites) : lui seul est
        reparcouru, temps et longueurs."""
        p = self.p
        self.kept()
        tp = p.toolpaths[3]
        total = p.last_estimate['total']
        tp.moves = tp.moves[:len(tp.moves) // 2]
        a, b = self.counted()
        with a as secs, b as lens:
            p._report()
            self.assertEqual(secs.call_count, 1, 'avant : 4')
            self.assertEqual(lens.call_count, 1, 'avant : 4')
        self.assertLess(p.last_estimate['total'], total)
        self.same_as_fresh()
        tp.moves = list(tp.moves)                                           # une autre liste, même contenu : refait
        with a as secs:
            p._report()
            self.assertEqual(secs.call_count, 1)
        self.same_as_fresh()

    def test_the_memory_follows_the_list(self):
        """Rien n'est gardé pour un parcours sorti de la liste (recalcul : d'autres parcours)."""
        p = self.p
        old = {id(tp) for tp in p.toolpaths}
        self.assertEqual({k[0] for k in p._moves_memo}, old)
        self.assertEqual({k[1] for k in p._moves_memo}, {'temps', 'longueurs'})
        keep = list(p.toolpaths)                                            # (leurs identités restent prises)
        p.compute()
        p._report()
        new = {id(tp) for tp in p.toolpaths}
        self.assertFalse(old & new, keep and 'un recalcul donne d’autres parcours')
        self.assertEqual({k[0] for k in p._moves_memo}, new)
        self.same_as_fresh()

    def test_estimate_takes_the_function_of_the_panel(self):
        from vectordrive.cam import timing as TM
        p = self.p
        s = p.setup()
        got = TM.estimate(p.toolpaths, s, TM.TimingSpec(), seconds=lambda tp, _s, _spec: 2.0)
        self.assertEqual([sec for _tp, sec in got['paths']], [2.0] * 4)
        self.assertEqual(got['total'], 8.0 + got['change_s'])
        self.assertEqual(TM.estimate(p.toolpaths, s, TM.TimingSpec()),      # sans elle : comme avant
                         TM.estimate(p.toolpaths, s, TM.TimingSpec(), seconds=TM.path_seconds))


# --- le canevas : le filtre de sélection absent ne coûte rien --------------------------------------------------
class Filter(unittest.TestCase):

    def setUp(self):
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.resize(1000, 700)
        self.w.show()
        app.processEvents()
        self.addCleanup(self.close)
        self.c = self.w.canvas
        self.items = [self.c.doc.add(Shape(path=geom.Path([geom.rect(3.0 * (k % 40), 3.0 * (k // 40), 2, 2)]), tool=0))
                      for k in range(1200)]
        self.c.invalidate()
        self.c.fit()
        app.processEvents()

    def close(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def test_no_filter_by_default(self):
        from vectordrive.ui.canvas import Canvas
        self.assertIn('pick_filter', vars(Canvas), 'avant : un attribut absent, lu pour chaque objet du dessin')
        self.assertIsNone(Canvas.pick_filter)
        self.assertNotIn('pick_filter', vars(self.c))

    def test_a_filter_still_filters(self):
        from vectordrive.ui.canvas import Canvas
        self.assertIn('pick_filter', vars(Canvas), 'avant : un attribut absent')
        c = self.c
        r = c.rect()
        everything = c.band_items(QPointF(1, 1), QPointF(r.width() - 1, r.height() - 1))
        self.assertEqual(len(everything), len(self.items))
        c.pick_filter = {'text'}                                            # F9 : les textes seulement
        self.addCleanup(setattr, c, 'pick_filter', None)
        self.assertEqual(c.band_items(QPointF(1, 1), QPointF(r.width() - 1, r.height() - 1)), [])
        c.pick_filter = None
        c.select_all()
        self.assertEqual(len(c.selection), len(self.items))


if __name__ == '__main__':
    unittest.main()
