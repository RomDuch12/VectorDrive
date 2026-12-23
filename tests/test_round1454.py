"""Round « dundo » (réponse du 23/12, question 9 : « Ctrl+Z annule aussi la création et les réglages d'une opération ? »
→ « Oui ») : chaque création et chaque OK du formulaire est un pas de Défaire et de Refaire, un OK sans changement n'en
fait pas, rien ne disparaît par ricochet, les parcours calculés reviennent avec leur opération sans recalcul."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dundo.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402


class Base(unittest.TestCase):

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        self.addCleanup(self._close)
        self.cp = w.cam_panel
        self.shapes = [Shape(path=geom.Path([geom.rect(40.0 * k, 0, 30, 20)])) for k in range(3)]
        w.canvas.doc.active_layer.items.extend(self.shapes)
        s = self.cp.setup()
        s.tools = [model.CamTool(name='F2', diameter=2.0, number=1), model.CamTool(name='F4', diameter=4.0, number=2)]
        model.store(w.canvas.doc, s)
        self.cp.refresh()

    def _close(self):
        self.w.modified = False
        self.w.close()
        app.processEvents()

    def new(self, k=0, key='gravure'):
        """Une opération de la palette sur la forme `k`, calculée."""
        self.w.canvas.select([self.shapes[k]])
        op = self.cp.new_operation(key, exec_dialog=False)
        self.w.canvas.select([])
        return op

    def ids(self):
        return [o.id for o in self.cp.setup().operations]

    def path(self, op):
        return next((t for t in self.cp.toolpaths if t.op_id == op.id), None)

    def form(self, r, **values):
        """Le formulaire de l'opération `r`, validé avec ces valeurs."""
        self.cp._select_row(self.cp.ops, r)
        dlg = self.cp.edit_op(exec_dialog=False, take_selection=False)
        if values:
            apply = dlg.apply

            def changed():
                apply()
                for k, v in values.items():
                    setattr(dlg.obj, k, v)
            dlg.apply = changed
        dlg.accept()
        app.processEvents()

    def command(self, label, **kw):
        """Le pas d'une commande finie (écrite ailleurs que dans cet essai, qui n'a pas rendu la main)."""
        exec(compile('w.push_undo(label, **kw)', 'commande', 'exec'), {'w': self.w, 'label': label, 'kw': kw})

    def quiet(self):
        """Aucun calcul permis."""
        return mock.patch.object(strategies, 'compute', side_effect=AssertionError('recalcul'))


class Steps(Base):

    def test_creation(self):
        n = len(self.w._undo)
        a, b = self.new(0), self.new(1)
        self.assertEqual(len(self.w._undo) - n, 2)
        self.assertIn(self.cp.op_label(b).split(' (')[0], self.w.undo_labels()[0])
        pa, pb = self.path(a), self.path(b)
        with self.quiet():
            self.w.undo()
            self.assertEqual(self.ids(), [a.id])
            self.assertEqual(self.cp.toolpaths, [pa])        # pas de parcours orphelin
            self.w.undo()
            self.assertEqual((self.ids(), self.cp.toolpaths), ([], []))
            self.w.redo()
            self.w.redo()
            self.assertEqual(self.ids(), [a.id, b.id])
            self.assertIs(self.path(a), pa)
            self.assertIs(self.path(b), pb)
            self.assertTrue(self.cp.inputs_current())
            self.assertFalse(self.cp.outdated())
            self.assertEqual(self.cp.current_paths(), [pa, pb])

    def test_rename_then_create(self):
        """Le défaut mesuré par « dfich » : défaire le renommage de A emportait B."""
        a = self.new(0)
        self.cp._select_row(self.cp.ops, 0)
        self.assertTrue(self.cp.rename_op('Fond'))
        b = self.new(1)
        self.w.undo()
        self.assertEqual([(o.id, o.name) for o in self.cp.setup().operations], [(a.id, 'Fond')])
        self.w.undo()
        self.assertEqual(self.ids(), [a.id])
        self.assertNotEqual(self.cp.setup().operations[0].name, 'Fond')
        self.assertNotEqual(self.path(a).name, 'Fond')       # le nom écrit dans le programme aussi
        self.w.redo()
        self.w.redo()
        self.assertEqual(self.ids(), [a.id, b.id])
        self.assertEqual(self.path(a).name, 'Fond')

    def test_form(self):
        a = self.new(0)
        old, depth, n = self.path(a), a.depth, len(self.w._undo)
        self.form(0, depth=depth + 1)
        new = self.path(a)
        self.assertIsNot(new, old)
        self.assertEqual(len(self.w._undo), n + 1)
        with self.quiet():
            for _ in range(2):
                self.w.undo()
                self.assertEqual(self.cp.setup().operations[0].depth, depth)
                self.assertIs(self.path(a), old)
                self.assertFalse(self.cp.outdated())
                self.w.redo()
                self.assertEqual(self.cp.setup().operations[0].depth, depth + 1)
                self.assertIs(self.path(a), new)
                self.assertFalse(self.cp.outdated())

    def test_ok_without_change(self):
        for k, key in enumerate(('gravure', 'decoupe', 'gravure3d')):
            self.new(k, key)
        n = len(self.w._undo)
        for r in range(3):
            self.form(r)
        self.assertEqual(self.w.undo_labels()[:-n or None], [])
        self.assertEqual(len(self.w._undo), n)

    def test_cancelled_form(self):
        self.new(0)
        n = len(self.w._undo)
        self.cp._select_row(self.cp.ops, 0)
        self.cp.edit_op(exec_dialog=False).reject()
        self.assertEqual(len(self.w._undo), n)

    def test_one_step_per_command(self):
        """Une commande qui pose déjà son pas n'en fait pas deux."""
        a, b = self.new(0), self.new(1)
        for run in (lambda: self.cp.rename_op('Fond'), lambda: self.cp.move_op(-1), lambda: self.cp.duplicate_op(),
                    lambda: self.cp.set_rows_on([0], False), lambda: self.cp.toggle_link(),
                    lambda: self.cp.remove_op()):
            self.cp._select_row(self.cp.ops, 1)
            was, n = self.cp.setup().to_dict(), len(self.w._undo)
            run()
            now = self.cp.setup().to_dict()
            self.assertNotEqual(was, now)
            self.assertEqual(len(self.w._undo), n + 1)
            self.w.undo()
            self.assertEqual(self.cp.setup().to_dict(), was)
            self.w.redo()
            self.assertEqual(self.cp.setup().to_dict(), now)

    def test_step_of_an_earlier_command(self):
        """Un pas posé avec la FAO par une commande finie n'avale pas la création d'après."""
        self.command('Avant', with_cam=True)
        a = self.new(0)
        self.assertEqual(len([x for x in self.w.undo_labels() if x == 'Avant']), 1)
        self.w.undo()
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.w.undo_labels()[0], 'Avant')
        self.assertTrue(a.id)

    def test_drawing_step_takes_the_setup(self):
        """Une commande du dessin qui règle aussi la FAO : un seul pas, qui rend les deux."""
        n = len(self.w._undo)
        self.w.push_undo('Les deux')
        self.w.canvas.doc.active_layer.items.pop()
        s = self.cp.setup()
        s.operations.append(model.Operation(kind='poche', tool_id=s.tools[0].id))
        self.cp.save(s)
        self.assertEqual(len(self.w._undo), n + 1)
        self.w.undo()
        self.assertEqual((self.ids(), len(self.w.canvas.doc.active_layer.items)), ([], 3))

    def test_laser_field(self):
        """Les crans d'un même champ : un seul pas."""
        n, was = len(self.w._undo), self.cp.setup().laser_field
        for v in (120.0, 121.0, 122.0):
            self.cp.laser_field.setValue(v)
        self.assertEqual(len(self.w._undo), n + 1)
        self.w.undo()
        self.assertEqual(self.cp.setup().laser_field, was)

    def test_plugin_operation_switched(self):
        """La marche/arrêt d'une opération de plugin, gardée chez lui : Défaire la rend."""
        from vectordrive import plugins
        from vectordrive.cam import external
        doc = self.w.canvas.doc

        class Provider:
            label, posts, undo_keys = 'Essai', (), ('essai_dundo',)

            def rows(self, doc):
                return [{'ref': o['id'], 'label': 'Op', 'enabled': o['on']} for o in doc.extra.get('essai_dundo', [])]

            def set_enabled(self, doc, ref, on):
                doc.extra['essai_dundo'][0]['on'] = on
        plugins.Api(plugins.REGISTRY, None).add_operation_provider('essai_dundo', Provider())
        self.addCleanup(lambda: plugins.REGISTRY.op_providers.pop('essai_dundo', None))
        doc.extra['essai_dundo'] = [{'id': 'a', 'on': True}]
        self.cp.refresh()
        self.assertTrue(external.is_external(self.cp.setup().operations[0]))
        n = len(self.w._undo)
        for run in (lambda: self.cp.ops.item(0, 0).setCheckState(Qt.CheckState.Unchecked),
                    lambda: self.cp.set_rows_on([0], False)):
            run()
            self.assertEqual((doc.extra['essai_dundo'][0]['on'], len(self.w._undo)), (False, n + 1))
            self.w.undo()
            self.assertTrue(doc.extra['essai_dundo'][0]['on'])
            self.assertTrue(self.cp.setup().operations[0].enabled)

    def test_read_program_made_an_operation(self):
        """Un programme lu dont on fait une opération : Défaire le rend, Refaire remet l'opération et son parcours."""
        self.new(0)
        tool = self.cp.setup().tools[0]
        tp = model.Toolpath('', tool.id, [model.Move('rapid', 0, 0, 5), model.Move('plunge', 0, 0, -1),
                                          model.Move('feed', 9, 0, -1), model.Move('feed', 9, 9, -1)], name='LU')
        self.cp.display(self.cp.toolpaths + [tp])
        was, n = list(self.cp.toolpaths), len(self.w._undo)
        with mock.patch.object(type(self.cp), 'program_tool', return_value=(tool, False)):
            self.cp.program_form(tp, exec_dialog=False).accept()
        app.processEvents()
        now = list(self.cp.toolpaths)
        self.assertNotIn(tp, now)
        self.assertEqual((len(self.ids()), len(self.w._undo)), (2, n + 1))
        with self.quiet():
            for _ in range(2):
                self.w.undo()
                self.assertEqual((len(self.ids()), self.cp.toolpaths), (1, was))
                self.w.redo()
                self.assertEqual((len(self.ids()), self.cp.toolpaths), (2, now))


class Paths(Base):

    def test_removed_operation_comes_back_calculated(self):
        a, b = self.new(0), self.new(1)
        paths = list(self.cp.toolpaths)
        self.cp._select_row(self.cp.ops, 0)
        self.cp.remove_op()
        self.assertEqual(self.ids(), [b.id])
        with self.quiet():
            self.w.undo()
            self.assertEqual(self.cp.toolpaths, paths)
            self.assertFalse(self.cp.outdated())
        self.assertTrue(a.id)

    def test_later_calculation_kept(self):
        """« Calculer » n'est pas un pas : défaire un pas d'avant garde ce qu'il a calculé."""
        a, b = self.new(0), self.new(1)
        self.cp._select_row(self.cp.ops, 0)
        self.cp.rename_op('Fond')
        tps = self.cp.compute()
        with self.quiet():
            self.w.undo()
            self.assertEqual([t.uid for t in self.cp.toolpaths], [t.uid for t in tps])
            self.assertFalse(self.cp.outdated())
        self.assertEqual(self.ids(), [a.id, b.id])

    def test_wrong_path_is_done_again(self):
        """Un parcours qui n'est plus celui du réglage remis est refait avant l'écriture."""
        a = self.new(0)
        depth = a.depth
        self.cp.remove_op_paths(a)
        self.form(0, depth=depth + 1)
        self.cp.compute()
        self.w.undo()
        self.assertTrue(self.cp.outdated())
        tps = self.cp.current_paths()
        self.assertAlmostEqual(min(m.z for m in tps[0].moves), -depth, 6)

    def test_linked_operation(self):
        """L'opération liée suit celle d'avant : les deux parcours d'alors reviennent."""
        a, b = self.new(0), self.new(0)
        self.cp._select_row(self.cp.ops, 1)
        self.cp.toggle_link(True)
        was = list(self.cp.toolpaths)
        self.form(0, depth=a.depth + 1)
        now = list(self.cp.toolpaths)
        self.assertTrue(all(x is not y for x, y in zip(was, now)))
        with self.quiet():
            self.w.undo()
            self.assertTrue(all(x is y for x, y in zip(was, self.cp.toolpaths)))
            self.assertFalse(self.cp.outdated())
            self.w.redo()
            self.assertTrue(all(x is y for x, y in zip(now, self.cp.toolpaths)))
            self.assertFalse(self.cp.outdated())
        self.assertTrue(b.id)

    def test_moved_shape(self):
        """Le dessin changé entre deux pas : chacun rend le parcours qui allait avec le dessin d'alors."""
        a = self.new(0)
        first = self.path(a)
        self.w.canvas.select([self.shapes[0]])
        self.command('Déplacer')
        items = self.w.canvas.doc.active_layer.items
        items[0] = items[0].transformed(geom.Affine.translation(0.0, 50.0))
        self.w._on_doc_changed()
        self.form(0, depth=a.depth + 1)
        self.w.undo()                                        # le formulaire : dessin déplacé, parcours d'avant lui
        self.assertTrue(self.cp.outdated())
        self.w.undo()
        self.assertIs(self.path(a), first)

    def test_read_program_stays(self):
        """Un parcours lu d'un programme, et son outil, ne disparaissent pas avec un pas de la FAO."""
        a = self.new(0)
        tp = model.Toolpath('', '', [model.Move('rapid', 0, 0, 5), model.Move('feed', 5, 0, -1)], name='LU')
        s = self.cp.setup()
        s.tools.append(model.CamTool(name='Lu', number=9))
        tp.tool_id = s.tools[-1].id
        self.cp.save(s, step=False)
        self.cp.display(self.cp.toolpaths + [tp])
        self.w.undo()
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.cp.toolpaths, [tp])
        self.assertIn(tp.tool_id, [t.id for t in self.cp.setup().tools])
        self.w.redo()
        self.assertEqual([t.op_id for t in self.cp.toolpaths].count(a.id), 1)
        self.assertIn(tp, self.cp.toolpaths)

    def test_old_steps_let_their_paths_go(self):
        from vectordrive.ui.mainwin import undo
        a = self.new(0)
        with mock.patch.object(undo, 'PATHS_MOVES', 1):
            for k in range(3):
                self.form(0, depth=a.depth + 1 + k)
        self.assertIsNone(self.w._undo[-3][7][undo.PATHS])
        for _ in range(3):
            self.w.undo()
        self.assertEqual(self.cp.setup().operations[0].depth, a.depth)
        self.assertTrue(self.cp.outdated())                  # à refaire, et c'est su
        self.assertAlmostEqual(min(m.z for m in self.cp.current_paths()[0].moves), -a.depth, 6)

    def test_long_random_walk(self):
        """Une longue suite : chaque état revient tel quel, dans les deux sens, et les parcours vont avec."""
        import random
        rnd = random.Random(23)
        self.new(0)
        states, start = [], len(self.w._undo)

        def state():
            return (self.cp.setup().to_dict(), [(t.op_id, t.uid) for t in self.cp.toolpaths])
        states.append(state())
        for _ in range(25):
            n, c = len(self.w._undo), rnd.randrange(6)
            r = rnd.randrange(max(1, len(self.ids())))
            self.cp._select_row(self.cp.ops, r)
            if c == 0 or not self.ids():
                self.new(rnd.randrange(3), rnd.choice(('gravure', 'decoupe')))
            elif c == 1:
                self.form(r, depth=round(rnd.uniform(0.2, 3), 2))
            elif c == 2:
                self.cp.duplicate_op()
            elif c == 3:
                self.cp.move_op(rnd.choice((-1, 1)))
            elif c == 4:
                self.cp.rename_op(f'N{rnd.random():.4f}')
            else:
                self.cp.remove_op()
            got = len(self.w._undo) - n
            self.assertIn(got, (0, 1))
            if got:
                states.append(state())
            else:
                self.assertEqual(states[-1][0], state()[0])
        self.assertEqual(len(states) - 1, len(self.w._undo) - start)
        with self.quiet():
            for want in reversed(states[:-1]):
                self.w.undo()
                self.assertEqual(state(), want)
            for want in states[1:]:
                self.w.redo()
                self.assertEqual(state(), want)


if __name__ == '__main__':
    unittest.main()
