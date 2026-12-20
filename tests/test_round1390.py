"""Round rdecal (demande du 16/12) : « Décaler : possibilité de chaîner plusieurs décalages et d'en faire un bouton (par ex
1x+8 puis 1x-5) accessible dans cette boite de dialogue uniquement) ». Chaque étape part du résultat de la précédente ;
les suites gardées sont des boutons de la fenêtre Décaler ; le décalage simple reste ce qu'il était."""
import json
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdecal.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox  # noqa: E402

from vectordrive.core import geom, pathops  # noqa: E402
from vectordrive.core.document import Layer, Plate, Shape  # noqa: E402
from vectordrive.core.geom import Path  # noqa: E402
from vectordrive.ui.dialogs import OffsetDialog  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests                                                # importé pour l'isolement seulement
KEYS = ('decalage/suites', 'decalage/suite', 'decalage/distance', 'decalage/jonction', 'decalage/garder',
        'decalage/dernier', 'decalage/reunir')


def OC():
    from vectordrive.core import offsetchain             # absent de l'arbre d'avant : l'essai échoue
    return offsetchain


def square(x, y, w, h=None, **kw) -> Shape:
    return Shape(path=Path([geom.rect(x, y, w, h or w)]), **kw)


def box(p, nd=4) -> tuple:
    return tuple(round(v, nd) for v in p.bbox())


def one(p: Path, steps, join='round', **kw) -> Path:
    (e,) = OC().chain([('k', p)], steps, join, **kw)['out']
    return e[1]


# --- le calcul seul -------------------------------------------------------------------------------------------------
class Chain(unittest.TestCase):

    def test_square_plus_8_minus_5(self):
        p = Path([geom.rect(0, 0, 20, 20)])
        r = one(p, [(1, 8), (1, -5)])
        self.assertEqual(box(r), (-3, -3, 23, 23))
        # arrondi : coins de rayon 3 (8 − 5)
        self.assertAlmostEqual(abs(pathops.area(r)), 26 * 26 - (4 - math.pi) * 9, delta=0.01)
        r = one(p, [(1, 8), (1, -5)], 'miter')           # coins vifs : un carré de 26
        self.assertEqual(box(r), (-3, -3, 23, 23))
        self.assertAlmostEqual(abs(pathops.area(r)), 26 * 26, delta=1e-6)

    def test_circle_plus_8_minus_5(self):
        c = Path([geom.circle((5, 5), 10)])
        for join, tol in (('round', 1e-4), ('miter', 0.02)):
            r = one(c, [(1, 8), (1, -5)], join)
            for q in r.contours[0].flatten(0.001):
                self.assertAlmostEqual(math.dist(q, (5, 5)), 13.0, delta=tol + 0.001)

    def test_each_step_starts_from_the_previous(self):
        # un creux de 4 mm : bouché par +3, il ne se rouvre pas à −3 (ce n'est pas un décalage nul)
        u = Path([geom.polyline([(0, 0), (30, 0), (30, 20), (17, 20), (17, 10), (13, 10), (13, 20), (0, 20)], closed=True)])
        r = one(u, [(1, 3), (1, -3)], 'miter')
        self.assertAlmostEqual(abs(pathops.area(r)), 600, delta=0.5)
        a, b = one(u, [(3, 2)]), one(u, [(1, 6)])        # « 3x+2 » : trois décalages de 2
        self.assertEqual(box(a, 3), box(b, 3))

    def test_holes_nested_and_open(self):
        ring = Path([geom.rect(0, 0, 40, 40), geom.rect(10, 10, 20, 20)])
        r = one(ring, [(1, 4), (1, -2)], 'miter')
        self.assertEqual(sorted(box(Path([c])) for c in r.contours), [(-2, -2, 42, 42), (12, 12, 28, 28)])
        line = Path([geom.polyline([(0, 0), (10, 0), (10, 10)])])
        r = one(line, [(1, 3), (1, -1)], 'miter')        # ouvert : + à droite du sens, qui reste celui du dessin
        self.assertEqual([tuple(round(v, 6) for v in q) for q in (r.contours[0].start, r.contours[0].end)],
                         [(0, -2), (12, 10)])
        self.assertFalse(r.contours[0].closed)

    def test_vanished_step_is_named(self):
        with self.assertRaises(OC().Vanished) as cm:
            OC().chain([('k', Path([geom.rect(0, 0, 10, 10)]))], [(1, 2), (3, -3), (1, 5)])
        ex = cm.exception                                 # 14 mm → 8 → 2 → rien
        self.assertEqual((ex.step, ex.turn, ex.times, ex.count), (2, 3, 3, 1))

    def test_lost_pieces_are_counted(self):
        p = Path([geom.rect(0, 0, 20, 20), geom.rect(30, 0, 2, 2), geom.rect(0, 30, 20, 20), geom.rect(1, 31, 18, 18)])
        res = OC().chain([('k', p)], [(1, 0.5), (1, -2)], union=False)
        self.assertEqual(res['lost'], {2: 2})            # la petite pièce et l'anneau fin, à la 2e étape
        self.assertEqual(OC().chain([('k', p)], [(1, 0.5), (1, -0.5)], union=False)['lost'], {})

    def test_neighbours_united_before_the_next_step(self):
        es = [('a', Path([geom.rect(0, 0, 10, 10)]), 0), ('a', Path([geom.rect(12, 0, 10, 10)]), 1),
              ('b', Path([geom.rect(24, 0, 10, 10)]), 2)]
        res = OC().chain(es, [(1, 2), (1, -2)], 'miter')
        self.assertEqual([(e[0], box(e[1]), e[2]) for e in res['out']],
                         [('a', (0, 0, 22, 10), 0), ('b', (24, 0, 34, 10), 2)])
        self.assertEqual(len(OC().chain(es, [(1, 2), (1, -2)], 'miter', union=False)['out']), 3)

    def test_between(self):
        out = OC().chain([('k', Path([geom.rect(0, 0, 10, 10)]))], [(2, 1), (1, -0.5)], 'miter', between=True)['out']
        self.assertEqual([box(e[1]) for e in out], [(-1, -1, 11, 11), (-2, -2, 12, 12), (-1.5, -1.5, 11.5, 11.5)])

    def test_lightened_like_simple_offsets_chained_by_hand(self):
        """Relecture du 17/12 : allégé à chaque passage comme Décaler ; le même résultat que des décalages simples
        enchaînés à la main, et vite (carré à trou, 2x+2 arrondi : 17 s avant)."""
        import time

        from vectordrive.core import curvefit, parallel
        p = Path([geom.rect(0, 0, 40, 40), geom.rect(5, 5, 30, 30), geom.rect(10, 10, 20, 20),
                  geom.circle((20, 20), 4)])
        t0 = time.perf_counter()
        got = one(p, [(2, 2)], fit=0.01)
        took = time.perf_counter() - t0
        hand = p
        for _i in range(2):
            (q,), _x, _y = parallel.offset_job(hand, [2], 'round')
            (_k, q), = OC().unite([('k', q)])[0]
            hand = curvefit.minimal_paths([q], 0.01)[0]
        self.assertEqual(got, hand)
        self.assertLess(took, 8, 'quelques secondes au plus (avant : 17 s)')
        self.assertLess(sum(len(c.segments) for c in got.contours), 400, 'pas des milliers de petits segments')

    def test_cancel(self):
        from vectordrive.core import progress as P
        task = P.Task('essai')
        task.cancel()
        token = P.attach(task)
        try:
            with self.assertRaises(P.Cancelled):
                OC().chain([('k', Path([geom.rect(0, 0, 10, 10)]))], [(1, 1)])
        finally:
            P.detach(token)


class Saved(unittest.TestCase):

    def test_labels_and_damaged_settings(self):
        o = OC()
        self.assertEqual(o.label([(1, 8.0), (1, -5.0), (3, 0.5)]), '1x+8 puis 1x−5 puis 3x+0.5')
        self.assertEqual(o.label([(1, 8.0), (3, -0.5)], 'puis', ','), '1x+8 puis 3x−0,5', 'la virgule des champs')
        dup = json.dumps([{'nom': 'd', 'etapes': [[1, 8]]}, {'nom': ' d ', 'etapes': [[1, 9]]}])
        self.assertEqual([s['etapes'] for s in o.load(dup)], [[(1, 8.0)]], 'un nom déjà pris : le premier reste')
        good = {'nom': '  Mes  coins ', 'etapes': [[1, 8], [1, -5]], 'jonction': 'miter', 'reunir': False}
        bad = [3, None, {'nom': 'x'}, {'nom': 5, 'etapes': [[1, 1]]}, {'nom': '', 'etapes': [[1, 1]]},
               {'nom': 'z', 'etapes': [[1, 1], [0, 2]]}, {'nom': 'z', 'etapes': [[1, 'a']]}, {'nom': 'z', 'etapes': []},
               {'nom': 'z', 'etapes': [[1.5, 2]]}, {'nom': 'z', 'etapes': [[1, float('nan')]]},
               {'nom': 'z', 'etapes': [[1, 1e9]]}, {'nom': 'z', 'etapes': [[True, 1]]}, {'nom': 'z', 'etapes': {'a': 1}}]
        want = [{'nom': 'Mes coins', 'etapes': [(1, 8.0), (1, -5.0)], 'jonction': 'miter', 'intermediaires': False,
                 'reunir': False}]
        self.assertEqual(o.load(json.dumps(bad + [good])), want)
        self.assertEqual(o.load(o.dump(want)), want)
        for text in (None, '', '{', '[' * 5000, '{"a": 1}', '12', 'null'):
            self.assertEqual(o.load(text), [])


# --- la fenêtre -----------------------------------------------------------------------------------------------------
class Win(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.win = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.win.modified = False
        cls.win.close()
        cls.win.deleteLater()

    def setUp(self):
        self.doc, self.s = self.win.canvas.doc, self.win.settings
        self.l1, self.l2 = Layer(name='Plan 1'), Layer(name='Plan 2')
        self.doc.layers[:] = [self.l1, self.l2]
        self.doc.active = self.l1.id
        self.doc.plate = Plate(width=300.0, height=200.0)
        self.win._undo.clear()
        self.addCleanup(lambda: [self.s.remove(k) for k in KEYS])

    def dialog(self, **kw) -> OffsetDialog:
        d = OffsetDialog(self.win, 1.0, 'round', True, False, settings=self.s, **kw)
        self.addCleanup(d.close)
        return d

    def apply(self, steps, **more) -> bool:
        v = {'distance': 1.0, 'join': 'miter', 'count': 1, 'keep': False, 'last_only': False, 'union': True,
             'steps': steps, 'between': False}
        v.update(more)
        return self.win.offset_chain(v)


class Simple(Win):
    """Le décalage simple : mêmes champs, mêmes valeurs d'office, Entrée valide."""

    def test_type_and_enter(self):
        self.s.setValue('decalage/suites', json.dumps([{'nom': 'A', 'etapes': [[1, 8]]}]))
        d = self.dialog()
        self.assertFalse(d.chain.check.isChecked())
        d.show()
        app.processEvents()
        self.assertTrue(d.dist.lineEdit().hasSelectedText())
        QTest.keyClicks(d.dist, '5')
        QTest.keyClick(d.dist, Qt.Key.Key_Return)
        self.assertEqual(d.result(), 1, 'Entrée valide, sans passer par un bouton de suite')
        self.assertEqual(d.values(), {'distance': 5.0, 'join': 'round', 'count': 1, 'keep': True, 'last_only': False,
                                      'union': True})
        self.assertTrue(d.chain.panel.isHidden())

    def test_same_result_as_before(self):
        self.l1.items[:] = [square(0, 0, 10), square(11, 0, 10)]
        self.win.canvas.select(list(self.l1.items))
        self.win.offset_selection({'distance': 1.0, 'join': 'miter', 'count': 1, 'keep': False, 'last_only': False,
                                   'union': True})
        self.assertEqual([box(it.path) for it in self.l1.items], [(-1, -1, 22, 11)])


class Steps(Win):

    def test_list_of_steps(self):
        d = self.dialog()
        d.show()
        d.dist.setValue(8)
        c = d.chain
        c.check.setChecked(True)
        self.assertEqual(c.steps(), [(1, 8.0)], 'la première étape reprend le décalage simple')
        self.assertFalse(d.dist.isEnabled() or d.count.isEnabled() or d.last_only.isEnabled())
        c.b_add.click()
        for _ in range(3):
            app.processEvents()
        for n, dist in c.rows:                           # chaque étape se voit en entier, sans défiler
            self.assertTrue(n.isVisible() and dist.isVisible())
            self.assertEqual(dist.visibleRegion().boundingRect().height(), dist.height())
        c.set_steps([(1, 8), (1, -8)])
        c.rows[1][1].setValue(-5)
        self.assertEqual(c.summary.text(), '1x+8 puis 1x−5')
        c.b_add.click()
        c.rows[2][0].setValue(3)
        c.rows[2][1].setValue(2)
        c.move_step(2, -1)
        self.assertEqual(c.steps(), [(1, 8.0), (3, 2.0), (1, -5.0)])
        c.move_step(0, -1)                               # déjà en haut : rien
        c.move_step(0, 1)
        self.assertEqual(c.steps(), [(3, 2.0), (1, 8.0), (1, -5.0)])
        c.remove_step(0)
        self.assertEqual(c.steps(), [(1, 8.0), (1, -5.0)])
        self.assertFalse(c.between.isChecked(), 'd’office : seul le dernier contour')
        QTest.keyClick(c.rows[1][1], Qt.Key.Key_Return)
        self.assertEqual(d.result(), 1)
        v = d.values()
        self.assertEqual((v['steps'], v['between'], v['distance']), ([(1, 8.0), (1, -5.0)], False, 8.0))
        again = self.dialog()                            # la fois d'après : décoché, la suite revient en cochant
        self.assertFalse(again.chain.check.isChecked())
        self.assertNotIn('steps', again.values())
        again.chain.check.setChecked(True)
        self.assertEqual(again.chain.steps(), [(1, 8.0), (1, -5.0)])

    def test_ok_needs_a_distance(self):
        d = self.dialog()
        ok = d.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        d.chain.check.setChecked(True)
        self.assertTrue(ok.isEnabled())
        d.chain.rows[0][1].setValue(0)
        self.assertFalse(ok.isEnabled() or d.chain.b_save.isEnabled())
        d.chain.check.setChecked(False)
        self.assertTrue(ok.isEnabled())


class Buttons(Win):

    def suites(self):
        return OC().load(self.s.value('decalage/suites', ''))

    def test_name_field_stops_at_the_limit(self):
        """Relecture du 17/12 : le champ du nom s'arrête à la longueur permise (avant : coupé sans le dire)."""
        from PySide6.QtWidgets import QInputDialog, QLineEdit
        c = self.dialog().chain
        seen = {}

        def typed(dlg):
            edit = dlg.findChild(QLineEdit)
            seen['max'], seen['label'] = edit.maxLength(), dlg.labelText()
            QTest.keyClicks(edit, 'x' * 200)
            return 1
        with mock.patch.object(QInputDialog, 'exec', new=typed):     # (méthode : reçoit la fenêtre)
            name = c._ask_name('')
        top = OC().MAX_NAME - 5
        self.assertEqual((seen['max'], len(name)), (top, top))
        self.assertIn(str(top), seen['label'])

    def test_saved_renamed_changed_moved_deleted(self):
        d = self.dialog()
        c = d.chain
        self.assertTrue(c.mine.isHidden(), 'aucun bouton d’office')
        c.check.setChecked(True)
        c.set_steps([(1, 8), (1, -5)])
        d.join.setCurrentIndex(d.join.findData('miter'))
        with mock.patch.object(type(c), '_ask_name', return_value='Coins') as ask:
            c.b_save.click()
        self.assertEqual(ask.call_args[0][0], '1x+8 puis 1x−5', 'le nom proposé dit la suite')
        c.set_steps([(3, 2)])
        self.assertTrue(c.save_suite('Coins'))
        with mock.patch.object(type(c), '_ask_name', return_value=None):
            c.b_save.click()                             # Annuler : rien
        self.assertEqual([(s['nom'], s['etapes'], s['jonction']) for s in self.suites()],
                         [('Coins', [(1, 8.0), (1, -5.0)], 'miter'), ('Coins (2)', [(3, 2.0)], 'miter')])
        names = [a.text() for a in c.suite_menu(0).actions() if a.text()]
        self.assertEqual(names, ['Renommer…', 'Modifier', 'Monter', 'Descendre', 'Supprimer'])
        self.assertEqual([a.isEnabled() for a in c.suite_menu(0).actions() if a.text()], [True, True, False, True, True])

        d = self.dialog()                                # une autre séance : les boutons sont là
        c = d.chain
        self.assertEqual([b.text() for b in c.buttons], ['Coins', 'Coins (2)'])
        c.rename_suite(1, 'Triple')
        c.move_suite(1, -1)
        self.assertEqual([s['nom'] for s in self.suites()], ['Triple', 'Coins'])
        c.edit_suite(1)
        self.assertEqual((c.steps(), d.join.currentData()), ([(1, 8.0), (1, -5.0)], 'miter'))
        self.assertIn('Coins', c.b_save.text())
        c.rows[1][1].setValue(-6)
        c.b_save.click()                                 # sans redemander le nom
        self.assertEqual([(s['nom'], s['etapes']) for s in self.suites()],
                         [('Triple', [(3, 2.0)]), ('Coins', [(1, 8.0), (1, -6.0)])])
        c.delete_suite(0)
        self.assertEqual([b.text() for b in c.buttons], ['Coins'])
        c.delete_suite(0)
        self.assertTrue(c.mine.isHidden())

    def test_one_click_applies(self):
        self.s.setValue('decalage/suites', json.dumps([{'nom': 'Coins', 'etapes': [[1, 8], [1, -5]], 'jonction': 'miter'}]))
        self.l1.items[:] = [square(0, 0, 20)]
        self.win.canvas.select(list(self.l1.items))

        def click(dlg):
            dlg.keep.setChecked(False)
            dlg.chain.buttons[0].click()
            return dlg.result()
        with mock.patch.object(OffsetDialog, 'exec', click):
            self.win.offset_dialog()
        self.assertEqual([box(it.path) for it in self.l1.items], [(-3, -3, 23, 23)])
        self.assertEqual(len(self.win._undo), 1)
        self.assertNotIn('miter', str(self.s.value('decalage/jonction', 'round')), 'la jonction de la fenêtre ne change pas')
        d = self.dialog()
        self.assertEqual(d.chain.buttons[0].toolTip().split('\n')[:2], ['Coins', '1x+8 puis 1x−5'])

    def test_only_in_this_window(self):
        before = set(self.win.A)
        acts = len(self.win.findChildren(QAction))
        d = self.dialog()
        d.chain.check.setChecked(True)
        d.chain.save_suite('Ma suite à moi')
        d.close()
        self.assertEqual(set(self.win.A), before)
        self.assertEqual(len(self.win.findChildren(QAction)), acts)
        self.assertFalse([a for a in self.win.findChildren(QAction) if 'Ma suite' in a.text()])

    def test_damaged_setting(self):
        for text in ('{', '[1, {"nom": "x"}]', '[' * 5000):
            self.s.setValue('decalage/suites', text)
            self.s.setValue('decalage/suite', text)
            d = self.dialog()
            self.assertEqual(d.chain.buttons, [])
            d.chain.check.setChecked(True)
            self.assertEqual(d.chain.steps(), [(1, 1.0)])


class Drawing(Win):

    def test_attributes_layers_and_one_undo_step(self):
        a = square(0, 0, 20, tool=2, filled=True)
        a.extra = {'couleur': '#12ab34', 'autre': 1}
        b, rest = square(50, 0, 20, tool=3), square(100, 0, 5)
        self.l1.items[:] = [rest, a]
        self.l2.items[:] = [b]
        self.win.canvas.select([a, b])
        before = [list(self.l1.items), list(self.l2.items)]
        self.assertTrue(self.apply([(1, 8), (1, -5)]))
        self.assertEqual([box(it.path) for it in self.l1.items], [(100, 0, 105, 5), (-3, -3, 23, 23)])
        self.assertEqual([box(it.path) for it in self.l2.items], [(47, -3, 73, 23)])
        n = self.l1.items[1]
        self.assertEqual((n.tool, n.filled, n.extra), (2, True, {'couleur': '#12ab34'}))
        self.assertEqual(self.l2.items[0].tool, 3)
        self.assertEqual(len(self.win._undo), 1)
        self.assertEqual(len(self.win.canvas.selection), 2)
        self.assertIn('1x+8 puis 1x−5', self.win.statusBar().currentMessage())
        self.win.undo()
        layers = self.win.canvas.doc.layers
        self.assertEqual([[box(i.path) for i in L.items] for L in layers], [[box(i.path) for i in L] for L in before])

    def test_keep_and_between(self):
        a = square(0, 0, 10)
        self.l1.items[:] = [a]
        self.win.canvas.select([a])
        self.assertTrue(self.apply([(2, 1), (1, -0.5)], keep=True, between=True))
        self.assertEqual([box(i.path) for i in self.l1.items],
                         [(-1, -1, 11, 11), (-2, -2, 12, 12), (-1.5, -1.5, 11.5, 11.5), (0, 0, 10, 10)])
        self.assertIs(self.l1.items[-1], a)

    def test_nothing_changes_when_a_shape_vanishes(self):
        a, b = square(0, 0, 40), square(100, 0, 4)
        self.l1.items[:] = [a, b]
        self.win.canvas.select([a, b])
        with mock.patch.object(QMessageBox, 'warning') as box_:
            self.assertFalse(self.apply([(1, 1), (2, -2)]))
        text = box_.call_args[0][2]
        self.assertIn('Étape 2 (2x−2), passage 2 sur 2', text)
        self.assertIn('Rien n’a été modifié', text)
        self.assertEqual((self.l1.items, len(self.win._undo)), ([a, b], 0))
        self.assertEqual(list(self.win.canvas.selection), [a, b])

    def test_cancel_changes_nothing(self):
        from vectordrive.ui import progress
        a = square(0, 0, 40)
        self.l1.items[:] = [a]
        self.win.canvas.select([a])
        with mock.patch.object(progress, 'run', side_effect=progress.Cancelled):
            self.assertFalse(self.apply([(1, 1)]))
        self.assertEqual((self.l1.items, len(self.win._undo)), ([a], 0))

    def test_computed_out_of_the_interface_thread(self):
        import threading
        a = square(0, 0, 40)
        self.l1.items[:] = [a]
        self.win.canvas.select([a])
        real, seen = OC().chain, []

        def spy(*args, **kw):
            seen.append(threading.current_thread())
            return real(*args, **kw)
        with mock.patch.object(OC(), 'chain', spy):
            self.assertTrue(self.apply([(1, 1)]))
        self.assertIsNot(seen[0], threading.main_thread())


if __name__ == '__main__':
    unittest.main()
