"""Round dusage (24/12 : « invest debug improve ») — défauts d'usage trouvés par des suites de gestes tirées au sort dans
une vraie fenêtre : rechargement qui échoue, deux onglets d'un même fichier, calque masqué, copie sans sélection,
journal des gels."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dusage.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.core import geom as G  # noqa: E402
from vectordrive.core.document import Group, Layer, Shape  # noqa: E402
from vectordrive.io import native  # noqa: E402
from vectordrive.ui import closed_store  # noqa: E402


def rect(x, y, a=20.0, b=10.0):
    p = [(x, y), (x + a, y), (x + a, y + b), (x, y + b)]
    return Shape(path=G.Path([G.Contour([G.Line(p[i], p[(i + 1) % 4]) for i in range(4)], True)]))


def count(path) -> int:
    return len(list(native.read(path).iter_items()))


class WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.asked = []
        self.answer = None
        case = self

        def execute(box):                                # jamais une vraie fenêtre : retenue, réponse donnée d'avance
            case.asked.append((box.windowTitle(), box.text()))
            b = next((x for x in box.buttons() if case.answer and case.answer == x.text()), None)
            if b is not None:
                b.click()
            return 0
        p = mock.patch.object(QMessageBox, 'exec', execute)
        p.start()
        self.addCleanup(p.stop)
        self.w.new_document()

    def put(self, *items):
        w = self.w
        w.push_undo('ajout')
        for it in items:
            w.canvas.doc.add(it)
        w.canvas.invalidate()
        w._on_doc_changed()

    def saved(self, name, *items):
        """Un onglet au dessin enregistré sous `name` ; rend (chemin, onglet)."""
        w, p = self.w, str(self.dir / name)
        self.put(*items)
        self.assertTrue(w._write(p))
        w.path = p
        w._title()
        w._store_current()
        return p, w.docs[w.doc_index]

    def items(self):
        return list(self.w.canvas.doc.iter_items())


class TestReload(WindowCase):
    def test_failed_reload_keeps_the_star(self):
        """Fichier devenu illisible (partage coupé, copie en cours) : les modifications, toujours là, restent
        marquées ; l'onglet fermé est gardé avec elles."""
        w = self.w
        p, tab = self.saved('a.vdz', rect(0, 0))
        self.put(rect(50, 0))
        pathlib.Path(p).write_bytes(b'illisible')
        with mock.patch.object(QMessageBox, 'critical') as said:
            self.assertFalse(w.reload_tab(confirm=False))
        said.assert_called_once()
        self.assertEqual(len(self.items()), 2)
        self.assertTrue(w.modified)
        self.assertTrue(tab.modified)
        self.assertTrue(w.doc_bar.tabs.tabText(w.doc_index).endswith('*') if hasattr(w.doc_bar, 'tabs') else True)
        w.close_tab(w.doc_index)
        self.addCleanup(closed_store.forget, tab.uid)
        self.assertIn(tab.uid, [k.uid for k in closed_store.entries()])      # avant : fermé, modifications perdues

    def test_reload_done(self):
        w = self.w
        p, tab = self.saved('b.vdz', rect(0, 0))
        self.put(rect(50, 0))
        self.assertTrue(w.reload_tab(confirm=False))
        self.assertEqual((len(self.items()), w.modified, w.path), (1, False, p))
        self.assertFalse(any(t is tab for t in w.docs))


class TestSameFileTwice(WindowCase):
    def two_tabs(self):
        """L'onglet A (2 objets, modifié) et une copie fraîche B à côté (4 objets, enregistrée)."""
        w = self.w
        p, a = self.saved('deux.vdz', rect(0, 0))
        self.put(rect(50, 0))
        self.assertTrue(w.open_path(p))
        b = w.docs[w.doc_index]
        self.assertIsNot(a, b)
        self.put(rect(0, 50), rect(50, 50), rect(90, 50))
        w.save()
        self.assertEqual((count(p), self.asked), (4, []))
        return p, a, b

    def test_other_tab_not_overwritten_silently(self):
        w = self.w
        p, a, b = self.two_tabs()
        w.switch_tab(w.docs.index(a))
        w.save()                                         # fenêtre fermée sans répondre : rien n'est écrit
        self.assertEqual(len(self.asked), 1)
        self.assertIn('autre onglet', self.asked[0][1])
        self.assertEqual(count(p), 4)
        self.assertTrue(w.modified)
        self.answer = 'Écraser'
        w.save()
        self.assertEqual((count(p), w.modified), (2, False))
        self.asked.clear()
        w.save()                                         # le sien, désormais : plus de question
        self.assertEqual(self.asked, [])
        w.switch_tab(w.docs.index(b))                    # et l'autre le saura à son tour
        self.answer = None
        w.save()
        self.assertEqual((len(self.asked), count(p)), (1, 2))

    def test_kept_tab_remembers_its_own_file(self):
        """A fermé (gardé) puis rouvert : son fichier est toujours celui que B a remplacé."""
        w = self.w
        p, a, b = self.two_tabs()
        w.close_tab(w.docs.index(a))
        w.close_tab(w.docs.index(b))
        kept = next(k for k in closed_store.entries() if k.uid == a.uid)
        self.addCleanup(closed_store.forget, a.uid)
        self.assertTrue(w.reopen_tab(kept))
        w.save()
        self.assertEqual((len(self.asked), count(p)), (1, 4))

    def test_session_remembers_each_tab(self):
        from vectordrive.ui import session
        w = self.w
        p, a, b = self.two_tabs()
        snap = session.snapshot(w)
        seen = {e['uid']: e.get('seen') for e, _d, _t in snap['docs']}
        key = os.path.normcase(os.path.abspath(p))
        self.assertEqual(seen[a.uid], list(a.seen[key]))
        self.assertNotEqual(tuple(seen[a.uid]), w._file_stamps[key])

    def test_save_as_over_an_open_file(self):
        w = self.w
        p, a = self.saved('sous.vdz', rect(0, 0))
        w.new_document()
        self.put(rect(0, 50), rect(50, 50), rect(90, 50))
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(p, '')):
            w.save_as()
        self.assertEqual((count(p), w.modified), (3, False))
        w.save()
        self.assertEqual(self.asked, [])                 # dans l'onglet qui vient de l'écrire : rien à demander
        w.switch_tab(w.docs.index(a))
        self.put(rect(9, 9))
        w.save()
        self.assertEqual((len(self.asked), count(p)), (1, 3))


class TestCancelledSave(WindowCase):
    def cancelled(self):
        """Un enregistrement annulé, qui se finit après coup ; rend (chemin, de quoi le finir)."""
        from vectordrive.ui import progress
        w = self.w
        p, tab = self.saved('annule.vdz', rect(0, 0))
        self.put(rect(50, 0))
        jobs = []

        def run(_parent, _title, fn, *a, **k):
            jobs.append(fn)
            raise progress.Cancelled
        with mock.patch.object(progress, 'run', run):
            self.assertFalse(w._write(p))
        self.assertTrue(w.modified)
        self.assertEqual(count(p), 1)
        return p, jobs[0]

    def test_our_own_late_write_is_ours(self):
        w = self.w
        p, finish = self.cancelled()
        finish()
        self.assertEqual(count(p), 2)
        w.save()
        self.assertEqual((self.asked, w.modified), ([], False))      # avant : « modifié par un autre programme »

    def test_another_program_after_it_is_still_seen(self):
        w = self.w
        p, finish = self.cancelled()
        finish()
        data = pathlib.Path(p).read_bytes()
        pathlib.Path(p).write_bytes(data + b' ')         # un autre poste, après
        w.save()
        self.assertEqual(len(self.asked), 1)
        self.assertIn('autre programme', self.asked[0][0])
        self.assertTrue(w.modified)


class TestHiddenLayer(WindowCase):
    def hide(self, how):
        w = self.w
        lp = w.layers_panel
        shown = Layer(name='Montré')
        r = rect(0, 0)
        self.put(r)
        w.canvas.doc.layers.append(shown)
        w.canvas.doc.active = shown.id
        lp.refresh()
        stays = rect(80, 0)
        shown.items.append(stays)
        w.canvas.select([r, stays])
        if how == 'case':
            lp.tree.topLevelItem(0).setCheckState(lp.COL_VIS, Qt.CheckState.Unchecked)
        elif how == 'seul':
            lp.solo(shown.id)
        else:
            w.set_all_layers_visible(False)
        self.assertFalse(w.canvas.doc.layers[0].visible)
        return r, stays

    def test_delete_spares_what_is_hidden(self):
        for how in ('case', 'seul', 'tous'):
            with self.subTest(how):
                self.w.new_document()
                r, stays = self.hide(how)
                self.assertEqual([id(x) for x in self.w.canvas.selection], [id(stays)])
                self.w.delete()
                self.assertEqual([id(x) for x in self.items()], [id(r)])      # avant : l'objet masqué effacé aussi

    def test_layer_button_spares_locked_and_hidden(self):
        """▣ « Sélectionner les objets du calque » : ni d'un calque verrouillé, ni d'un calque masqué."""
        w = self.w
        self.put(rect(0, 0))
        L, lp = w.canvas.doc.layers[0], w.layers_panel
        lp.tree.setCurrentItem(lp.tree.topLevelItem(0))
        for locked, visible, n in ((True, True, 0), (False, False, 0), (False, True, 1)):
            L.locked, L.visible = locked, visible
            w.canvas.select([])
            lp.select_layer()
            self.assertEqual(len(w.canvas.selection), n, (locked, visible))

    def test_group_child_leaves_too(self):
        w = self.w
        g = Group(children=[rect(0, 0), rect(30, 0)])
        self.put(g)
        w.canvas.select([g.children[0]])
        w.canvas.doc.layers[0].visible = False
        w.drop_hidden_selection()
        self.assertEqual(w.canvas.selection, [])


class TestCopy(WindowCase):
    def test_copy_nothing_keeps_the_copy(self):
        w = self.w
        r = rect(0, 0)
        r.extra['essai'] = {'a': 1}
        self.put(r)
        w.canvas.select([r])
        w.copy()
        w.canvas.select([])
        w.copy()
        w.paste()
        self.assertEqual(len(self.items()), 2)
        self.assertEqual(w.canvas.selection[0].extra, {'essai': {'a': 1}})    # la copie elle-même, pas sa version TE
        w.canvas.select([])
        w.cut()                                          # Couper sans sélection non plus
        w.paste()
        self.assertEqual(w.canvas.selection[0].extra, {'essai': {'a': 1}})


class TestCutWithBase(WindowCase):
    def test_only_what_was_copied_is_cut(self):
        w = self.w
        a, b = rect(0, 0), rect(50, 0)
        self.put(a, b)
        w.canvas.select([a])
        w.copy_base(cut=True)
        w.canvas.select_all()                            # la sélection change avant le clic du point de base
        w.canvas.tool_obj.callback((0.0, 0.0))
        self.assertEqual([x.id for x in self.items()], [b.id])       # avant : b effacé aussi, sans être copié
        self.assertEqual(len(w._clipboard), 1)
        w.set_tool('select')


class TestFreezeProfile(unittest.TestCase):
    def test_function_counted_once_whatever_its_line(self):
        from vectordrive.ui import freeze_probe as FP
        run = ['vectordrive/ui/mainwin/commands.py', 10, '_run_command']
        piles = [{'pile': [run, ['vectordrive/core/combine.py', line, 'combine']]} for line in (30, 31, 31, 32)]
        self.assertEqual(sorted(FP.profile(piles)), [(1.0, ['vectordrive/core/combine.py', 31, 'combine']), (1.0, run)])
        deep = ['vectordrive/core/combine.py', 5, 'walk']                      # récursive : une fois par pile
        self.assertEqual(FP.profile([{'pile': [deep, [deep[0], 6, 'walk'], deep]}]), [(1.0, deep)])


class TestExplode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()

    def setUp(self):
        self.w.new_document()
        p = [(0.0, 0.0), (20.0, 0.0), (20.0, 10.0), (0.0, 10.0)]
        self.s = Shape(path=G.Path([G.Contour([G.Line(p[i], p[(i + 1) % 4]) for i in range(4)], True)]))
        self.w.canvas.doc.add(self.s)
        self.w.canvas.select([self.s])

    def test_one_line_is_machined_alone(self):
        w = self.w
        w.explode_items()
        got = list(w.canvas.doc.iter_items())
        self.assertEqual(len(got), 4)
        self.assertEqual(len({x.id for x in got}), 4)
        op = model.Operation(kind='gravure', items=[got[0].id])
        self.assertEqual([id(x) for x in strategies.source_items(w.canvas.doc, op)], [id(got[0])])    # avant : les 4
        self.assertEqual(len({id(x.extra) for x in got}), 4)

    def test_operation_of_the_shape_follows_every_line(self):
        w = self.w
        cam = w.cam_panel
        op = model.Operation(kind='gravure', items=[self.s.id])
        st = cam.setup()
        st.operations.append(op)
        cam.store(st) if hasattr(cam, 'store') else w.canvas.doc.extra.__setitem__('fao', st.to_dict())
        w.explode_items()
        ids = {x.id for x in w.canvas.doc.iter_items()}
        self.assertEqual(set(cam.setup().operations[0].items), ids)
        w.undo()
        self.assertEqual(cam.setup().operations[0].items, [self.s.id])


if __name__ == '__main__':
    unittest.main()
