"""Round « dfich » (nuit du 22/12 : « invest debug ») : ce que l'enregistrement et Défaire perdaient en silence — objets
masqués et textes d'un VND, courbe d'un texte, pontets, onglets de la session mélangés par un arrêt."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dfich.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import geom  # noqa: E402
from vectordrive.core import text as TX  # noqa: E402
from vectordrive.core.document import Document, Group, Layer, Shape, Text  # noqa: E402
from vectordrive.io import companion, native, registry  # noqa: E402


def rect(x=0.0, tool=0, **kw):
    return Shape(path=geom.Path([geom.rect(x, 0, 10, 5)]), tool=tool, **kw)


def text(s='Essai'):
    t = Text(text=s, size=5.0, matrix=geom.Affine.translation(0.0, 20.0))
    t.outline = TX.outline_for(t)
    return t


class VndCompanion(unittest.TestCase):
    """Enregistrer en VND (format d'office), rouvrir."""

    def setUp(self):
        self.path = str(pathlib.Path(tempfile.mkdtemp()) / 'plaque.vnd')

    def back(self, *items, retouched=False, layers=None):
        doc = Document(layers=layers or [Layer(items=list(items))])
        registry.save_document(doc, self.path)
        companion.sync(doc, self.path)
        if retouched:                                    # réécrit ailleurs : une autre empreinte
            other = Document(layers=[Layer(id=L.id, name=L.name, items=[i for i in L.items if i.visible] + [rect(50)])
                                     for L in doc.layers])
            registry.save_document(other, self.path)
        return companion.open_document(self.path).layers

    def test_hidden_object_kept(self):
        for k in (0, 1):
            items = [rect(), rect(20)]
            items[k].visible = False
            got = self.back(*items)[0].items
            self.assertEqual([it.visible for it in got], [k != 0, k != 1])
            self.assertEqual([it.id for it in got], [it.id for it in items])
            self.assertEqual([round(it.bbox()[0]) for it in got], [0, 20])

    def test_hidden_beside_text(self):
        got = self.back(rect(visible=False), rect(20, tool=2), text())[0].items
        self.assertEqual([type(it) for it in got], [Shape, Shape, Text])
        self.assertEqual([it.visible for it in got], [False, True, True])

    def test_hidden_child_of_a_group(self):
        got = self.back(Group(children=[rect(), rect(20, visible=False), rect(40, tool=1)]))[0].items
        self.assertEqual([c.visible for c in got[0].children], [True, False, True])

    def test_hidden_layer_content(self):
        layers = [Layer(name='A', items=[rect()]), Layer(name='B', items=[rect(20, visible=False)])]
        self.assertEqual([len(L.items) for L in self.back(layers=layers)], [1, 1])

    def test_retouched_elsewhere(self):
        """Retouché dans TypeEdit : le VND fait foi, les objets masqués qu'il n'a jamais eus reviennent."""
        got = self.back(rect(), rect(20, visible=False), retouched=True)[0].items
        self.assertEqual([(round(it.bbox()[0]), it.visible) for it in got], [(0, True), (50, True), (20, False)])

    def test_empty_text_keeps_the_layer(self):
        """Un champ vide : les autres textes restent des textes, les objets leur outil et leur identifiant."""
        for empty in (text(''), Shape(), Group()):
            items = [rect(), empty, rect(20, tool=2), text()]
            got = self.back(*items)[0].items
            self.assertEqual([type(it) for it in got], [type(it) for it in items])
            self.assertEqual([it.id for it in got], [it.id for it in items])
            self.assertEqual(got[2].tool, 2)

    def test_locked_object(self):
        got = self.back(rect(locked=True), rect(20))[0].items
        self.assertEqual([it.locked for it in got], [True, False])

    def test_filled_with_a_companion(self):
        got = self.back(rect(filled=True), text())[0].items
        self.assertTrue(got[0].filled)

    def test_no_companion_for_nothing(self):
        self.back(rect(), rect(20))
        self.assertFalse(companion.companion_path(self.path).exists())


class TextOnCurve(unittest.TestCase):
    def reopened(self, doc):
        p = os.path.join(tempfile.mkdtemp(), 'a.vdz')
        native.write(doc, p)
        return native.read(p)

    def test_curve_kept(self):
        t = Text(text='Bonjour', size=5.0)
        t.extra['on_path'] = geom.circle((0, 0), 30)
        t.outline = TX.outline_for(t)
        want = t.outline.bbox()
        doc = Document(layers=[Layer(items=[t])])
        back = self.reopened(self.reopened(doc)).layers[0].items[0]
        for a, b in zip(TX.outline_for(back).bbox(), want):
            self.assertAlmostEqual(a, b, places=6)
        moved = back.transformed(geom.Affine.translation(5.0, 0.0))
        self.assertAlmostEqual(TX.outline_for(moved).bbox()[0], want[0] + 5.0, places=6)
        self.assertIsNotNone(t.extra['on_path'])         # le dessin ouvert n'a pas changé

    def test_older_file_says_so(self):
        d = native.to_dict(Document(layers=[Layer(items=[text()])]))
        d['layers'][0]['items'][0]['extra'] = {'on_path': None}
        doc = native.from_dict(d)
        self.assertEqual(len(doc.report), 1)
        self.assertNotIn('on_path', doc.layers[0].items[0].extra)


class Window(unittest.TestCase):
    def window(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(self.close, w)
        return w

    @staticmethod
    def close(w):
        w.modified = False
        for t in w.docs:
            t.modified = False
        w.close()
        w.deleteLater()
        app.processEvents()

    def test_tabs_undone_one_by_one(self):
        w = self.window()
        w.canvas.doc.add(rect())
        w.canvas.scale = 20.0

        def marks():
            return len(w.canvas.doc.layers[0].items[0].extra.get('tabs_xy') or [])
        for x in (2.0, 8.0):
            self.assertTrue(w.canvas.toggle_tab((x, 0.0)))
        self.assertIs(w.canvas.toggle_tab((2.0, 0.0)), False)
        self.assertEqual(marks(), 1)
        seen = []
        for _ in range(3):
            w.undo()
            seen.append(marks())
        self.assertEqual(seen, [2, 1, 0])
        w.redo()
        w.redo()
        self.assertEqual(marks(), 2)

    def test_leads_undone(self):
        w = self.window()
        w.canvas.doc.add(rect())
        w.canvas.scale = 20.0

        def leads():
            return [m[2] for m in w.canvas.doc.layers[0].items[0].extra.get('lead_xy') or []]
        w.contour_lead((2.0, 0.0), params={'lead_in': 1.0})
        w.contour_lead((8.0, 0.0), params={'lead_in': 2.0})
        w.contour_lead((2.0, 0.0), params={'lead_in': 3.0})
        w.contour_lead((8.0, 0.0), params={'remove': True})
        seen = [leads()]
        for _ in range(4):
            w.undo()
            seen.append(leads())
        self.assertEqual(seen, [[3.0], [3.0, 2.0], [1.0, 2.0], [1.0], []])

    def test_session_stopped_while_writing(self):
        """Premier onglet fermé, puis arrêt entre deux dessins et l'index : aucun onglet n'a le dessin d'un autre."""
        from vectordrive.ui import session as S
        folder = pathlib.Path(tempfile.mkdtemp())
        w = self.window()
        for name in 'ABC':
            w._open_in_tab(Document(layers=[Layer(name=name, items=[rect()])]), str(folder / f'{name}.vdz'),
                           modified=True)
        S.save(w, folder / 's')
        w.close_tab(next(i for i, t in enumerate(w.docs) if (t.path or '').endswith('A.vdz')), answer='discard')
        real, calls = native.write_atomic, []

        def stop(*a, **kw):
            if calls:
                raise OSError(28, 'disque plein')
            calls.append(1)
            return real(*a, **kw)
        with mock.patch.object(native, 'write_atomic', stop), self.assertRaises(OSError):
            S.save(w, folder / 's')
        w2 = self.window()
        S.restore(w2, folder / 's')
        w2._store_current()
        got = sorted((pathlib.Path(t.path).stem, t.doc.layers[0].name) for t in w2.docs if t.path)
        self.assertEqual(got, [('A', 'A'), ('B', 'B'), ('C', 'C')])
        S.save(w, folder / 's')                          # sauvegarde suivante : rien de trop dans le dossier
        self.assertEqual(len(list((folder / 's').glob('dessin_*.vdz'))), 2)


if __name__ == '__main__':
    unittest.main()
