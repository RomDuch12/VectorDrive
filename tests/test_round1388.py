"""Round rsuperpos (demande du 17/12) : « contours superposés popup rapport nb contours effacés choix ok (suppr)
déplace dans new calque ». « Superposés » (à) ne supprime plus d'emblée : il cherche, surligne, et une fenêtre dit
combien (par calque, les cas à vérifier à part) ; OK (supprimer, Entrée), Déplacer dans un nouveau calque (masqué,
formes intactes), Annuler (Échap). Un seul pas d'annulation ; rien trouvé : un message. 20 000 formes : la recherche
hors du fil de l'interface."""
import inspect
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsuperpos.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest as QTestType  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialogButtonBox as QDialogButtonBoxType, QLabel as QLabelType  # noqa: E402

from vectordrive.core import cleanup, geom  # noqa: E402
from vectordrive.core.document import Group, Layer, Shape  # noqa: E402
from vectordrive.core.geom import Path  # noqa: E402

app = QApplication.instance() or QApplication([])
KeyType = Qt.Key
BEFORE = 'avant : « Superposés » supprimait tout de suite, sans rapport ni choix'


def sq(x, y=0.0, s=10.0):
    return geom.rect(x, y, s, s)


class Core(unittest.TestCase):
    def test_find_without_change_and_doubts(self):
        self.assertTrue(hasattr(cleanup, 'find_overlaps'), BEFORE)
        a = Shape(path=Path([sq(0), sq(20)]), tool=0)
        b = Shape(path=Path([sq(0).reversed()]), tool=0)               # double entier de a (1er contour)
        c = Shape(path=Path([sq(20)]), tool=1)                         # double de a, sur un autre outil
        d = Shape(path=Path([sq(40), sq(40.008)]), tool=0)              # presque : écart proche de la tolérance
        found = cleanup.find_overlaps([a, b, c, d], 0.01)
        self.assertEqual([(o.shape, o.index) for o in found], [(b, 0), (c, 0), (d, 1)])
        self.assertEqual([o.doubt for o in found], ['', 'outil', 'ecart'])
        self.assertIs(found[0].kept, a)
        self.assertEqual(len(a.path.contours), 2)                     # rien n'a changé
        self.assertEqual(cleanup.dedupe([a, b, c, d], 0.01)[1], 3)    # le même compte que l'ancien nettoyage

    def test_split_out_keeps_whole_objects_intact(self):
        self.assertTrue(hasattr(cleanup, 'split_out'), BEFORE)
        c = sq(0)
        twice = Shape(path=Path([c, c, sq(20)]), tool=2)               # le même contour deux fois (même objet)
        whole = Shape(path=Path([sq(20)]), tool=2, name='entier')
        g = Group(children=[Shape(path=Path([sq(0)])), Shape(path=Path([sq(20)]))], name='groupe')
        items = [twice, whole, g]
        found = cleanup.find_overlaps(items, 0.01)
        self.assertEqual(len(found), 4)
        res, gone = cleanup.split_out(items, found)
        self.assertEqual(len(res[0].path.contours), 2)                 # un seul des deux exemplaires part
        self.assertIsNone(res[1])
        self.assertIsNone(res[2])
        self.assertIs(gone[1], whole)                                  # parti entier : l'objet même
        self.assertIs(gone[2], g)                                      # le groupe entier, intact
        part = gone[0]
        self.assertNotEqual(part.id, twice.id)                         # une copie : nouvel identifiant
        self.assertEqual((part.tool, len(part.path.contours)), (2, 1))
        self.assertEqual(len(twice.path.contours), 3)                  # l'original n'est pas touché


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()

    def setUp(self):
        self.w.modified = False
        self.w.new_document()
        self.doc = self.w.canvas.doc
        self.doc.layers = [Layer('A', tool=0), Layer('B', tool=1)]
        self.doc.active = self.doc.layers[0].id
        A, B = self.doc.layers
        self.keep = Shape(path=Path([sq(0)]), tool=0)
        self.dup = Shape(path=Path([sq(0)]), tool=0, name='double')
        self.part = Shape(path=Path([sq(30), sq(60)]), tool=1)
        A.items += [self.keep, self.dup]
        B.items += [Shape(path=Path([sq(30)]), tool=1), self.part]

    def test_delete_one_undo(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        steps = len(self.w._undo)
        self.assertEqual(self.w.dedupe_report(0.01, choice='delete'), 2)
        A, B = self.doc.layers
        self.assertEqual(len(A.items), 1)
        self.assertEqual(len(B.items[1].path.contours), 1)
        self.assertEqual(len(self.w._undo), steps + 1)                 # un seul pas
        self.assertIn('2', self.w.statusBar().currentMessage())
        self.w.undo()
        self.assertEqual([len(L.items) for L in self.w.canvas.doc.layers], [2, 2])

    def test_move_to_a_new_hidden_layer(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        self.doc.layers.append(Layer('Contours superposés'))           # le nom est pris : numéroté
        steps = len(self.w._undo)
        self.assertEqual(self.w.dedupe_report(0.01, choice='layer'), 2)
        new = self.doc.layers[-1]
        self.assertEqual(new.name, 'Contours superposés 2')
        self.assertFalse(new.visible)                                  # masqué : rien n'est gravé deux fois
        self.assertIs(new.items[0], self.dup)                          # la forme entière, intacte
        self.assertEqual(new.items[0].name, 'double')
        self.assertEqual((new.items[1].tool, len(new.items[1].path.contours)), (1, 1))
        self.assertEqual(len(self.w._undo), steps + 1)
        self.assertIn('Contours superposés 2', self.w.statusBar().currentMessage())
        self.w.undo()
        self.assertEqual([L.name for L in self.w.canvas.doc.layers], ['A', 'B', 'Contours superposés'])
        self.assertEqual([len(L.items) for L in self.w.canvas.doc.layers], [2, 2, 0])

    def test_cancel_changes_nothing(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        steps = len(self.w._undo)
        self.assertEqual(self.w.dedupe_report(0.01, choice='cancel'), 0)
        self.assertEqual([len(L.items) for L in self.doc.layers], [2, 2])
        self.assertEqual(len(self.w._undo), steps)

    def test_nothing_found_a_message_no_window(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        from vectordrive.ui import superposes_dialog as SD
        self.doc.layers = [Layer('A', items=[Shape(path=Path([sq(0)]))])]
        with mock.patch.object(SD, 'SuperposesDialog', side_effect=AssertionError('pas de fenêtre')):
            self.assertEqual(self.w.dedupe_report(0.01), 0)
        self.assertIn('Aucun contour superposé', self.w.statusBar().currentMessage())

    def test_the_assistant_gets_no_window(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        from vectordrive.ui import superposes_dialog as SD
        self.w._agent_visit = 1                                        # l'assistant passe dans l'onglet
        try:
            with mock.patch.object(SD, 'SuperposesDialog', side_effect=AssertionError('pas de fenêtre')):
                self.assertEqual(self.w.dedupe_report(0.01), 2)
        finally:
            self.w._agent_visit = 0

    def test_real_window_enter_is_ok_and_drawing_is_highlighted(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        from vectordrive.ui import superposes_dialog as SD
        seen = {}
        timer = QTimer()
        timer.setInterval(20)

        def answer():
            dlg = getattr(self.w, 'last_superposes_dialog', None)
            if dlg is None or not dlg.isVisible():
                return
            timer.stop()
            seen['overlay'] = SD.OVERLAY_KEY in self.w.canvas.overlays
            seen['total'] = dlg.findChild(QLabelType, 'superposes_total').text()
            seen['layers'] = dlg.findChild(QLabelType, 'superposes_layers').text()
            seen['doubts'] = dlg.findChild(QLabelType, 'superposes_doubts')
            ok = dlg.findChild(QDialogButtonBoxType).button(QDialogButtonBoxType.StandardButton.Ok)
            seen['default'] = ok.isDefault()
            seen['move'] = dlg.b_move.text()
            QTestType.keyClick(dlg, KeyType.Key_Return)                # Entrée : OK (supprimer)
        timer.timeout.connect(answer)
        timer.start()
        self.w.last_superposes_dialog = None
        n = self.w.dedupe_report(0.01)
        timer.stop()
        self.assertEqual(n, 2)
        self.assertEqual(seen.get('total'), '2 contour(s) superposé(s) trouvé(s)')
        self.assertIn('Calque « A » : 1', seen['layers'])
        self.assertIn('Calque « B » : 1', seen['layers'])
        self.assertIsNone(seen['doubts'])
        self.assertTrue(seen['overlay'])
        self.assertTrue(seen['default'])
        self.assertEqual(seen['move'], 'Déplacer dans un nouveau calque')
        self.assertNotIn(SD.OVERLAY_KEY, self.w.canvas.overlays)       # aperçu retiré après la fenêtre
        self.assertEqual(len(self.doc.layers), 2)

    def test_escape_cancels(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        timer = QTimer()
        timer.setInterval(20)

        def answer():
            dlg = getattr(self.w, 'last_superposes_dialog', None)
            if dlg is not None and dlg.isVisible():
                timer.stop()
                QTestType.keyClick(dlg, KeyType.Key_Escape)
        timer.timeout.connect(answer)
        timer.start()
        self.w.last_superposes_dialog = None
        steps = len(self.w._undo)
        self.assertEqual(self.w.dedupe_report(0.01), 0)
        timer.stop()
        self.assertEqual([len(L.items) for L in self.doc.layers], [2, 2])
        self.assertEqual(len(self.w._undo), steps)

    def test_doubtful_cases_apart_and_kept_on_demand(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        from vectordrive.ui import superposes_dialog as SD
        self.doc.layers[1].items[0].tool = 3                           # le double de B sur un autre outil
        found = cleanup.find_overlaps(self.doc.layers[1].items, 0.01)
        dlg = SD.SuperposesDialog(self.w, SD.summary(found, {}), tol=0.01)
        self.assertIn('1 sur un autre outil que son double', dlg.findChild(QLabelType, 'superposes_doubts').text())
        self.assertIsNotNone(dlg.w_keep)
        dlg.deleteLater()
        self.assertEqual(self.w.dedupe_report(0.01, choice='delete', keep_doubtful=True), 1)
        self.assertEqual(len(self.doc.layers[1].items[1].path.contours), 2)   # le cas à vérifier : en place
        steps = len(self.w._undo)
        self.assertEqual(self.w.dedupe_report(0.01, choice='delete', keep_doubtful=True), 0)   # seuls restent
        self.assertIn('seulement des cas à vérifier', self.w.statusBar().currentMessage())     # … et c'est dit
        self.assertEqual(len(self.w._undo), steps)

    def test_new_layer_takes_the_tool_of_most_moved_shapes(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        B = self.doc.layers[1]
        B.items += [Shape(path=Path([sq(90 + 20 * k)]), tool=1) for k in range(2)]
        B.items += [Shape(path=Path([sq(90 + 20 * k)]), tool=1) for k in range(2)]
        self.assertEqual(self.w.dedupe_report(0.01, choice='layer'), 4)
        self.assertEqual(self.doc.layers[-1].tool, 1)                  # 3 formes de l'outil 1 contre 1 de l'outil 0

    def test_shortcut_and_check_window_use_the_report(self):
        from vectordrive.ui import checkdlg
        from vectordrive.ui.mainwin import plate
        self.assertIn('dedupe_report', inspect.getsource(checkdlg), BEFORE)
        self.assertIn('self.dedupe_report(', inspect.getsource(plate.PlateMixin.dedupe_dialog), BEFORE)

    def test_large_drawing_searched_off_the_interface_thread(self):
        self.assertTrue(hasattr(self.w, 'dedupe_report'), BEFORE)
        from vectordrive.ui import progress
        items = []
        for i in range(20000):
            c = sq((i % 200) * 3.0, (i // 200) * 3.0, 2.0)
            items.append(Shape(path=Path([c])))
            if i % 10 == 0:
                items.append(Shape(path=Path([c.reversed()])))
        self.doc.layers = [Layer('A', items=items)]
        inside = []
        real = progress.run

        def timed(*a, **k):
            t = time.perf_counter()
            try:
                return real(*a, **k)
            finally:
                inside.append(time.perf_counter() - t)
        t = time.perf_counter()
        with mock.patch.object(progress, 'run', timed):
            n = self.w.dedupe_report(0.01, choice='layer')
        total = time.perf_counter() - t
        self.assertEqual(n, 2000)
        self.assertEqual(len(self.doc.layers[-1].items), 2000)
        self.assertTrue(inside)                                        # la recherche : dans le fil de calcul
        self.assertLess(total - sum(inside), 1.0)                      # le reste, dans le fil de l'interface


if __name__ == '__main__':
    unittest.main()
