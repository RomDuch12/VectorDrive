"""Round dreste2 (24/12 : « invest debug improve ») — mise à jour portable qui échoue, multicopie sur plusieurs calques,
avertissement d'une opération liée, plafonds dits, onglet fermé juste avant un arrêt brutal."""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dreste2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive import portable  # noqa: E402
from vectordrive.cam import model as M, strategies as S  # noqa: E402
from vectordrive.core import geom, hatch as HT, intersect as I, multicopy as MC  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402
from vectordrive.ui import closed_store, session  # noqa: E402


def rect(x, y, a=10.0, b=10.0):
    return Shape(path=geom.Path([geom.rect(x, y, a, b)]))


@unittest.skipUnless(sys.platform == 'win32', 'script Windows')
class PortableUpdate(unittest.TestCase):
    """Le script lancé pour de vrai, sur des dossiers d'essai, sauf la ligne qui démarre l'application."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.app = self.dir / 'Clé à l’essai'
        for name, text in (('VectorDrive.exe', 'v1'), ('_internal/a.dll', 'v1 a'), ('_internal/z.dll', 'v1 z'),
                           ('VectorDrive.ini', 'mes réglages'), ('donnees/carnet.json', 'mes clients')):
            f = self.app / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, 'utf-8')

    def update(self, held=None, share=0, top='VectorDrive/'):
        """Une mise à jour ; `held` : fichier de l'application tenu pendant ce temps par un autre programme (`share` : 1,
        encore lisible)."""
        arc = self.dir / 'p.zip'
        with zipfile.ZipFile(arc, 'w') as z:
            for name in ('VectorDrive.exe', '_internal/a.dll', '_internal/z.dll', '_internal/neuf.dll',
                         '_internal/été.txt', 'VectorDrive.ini'):
                z.writestr(top + name, f'v2, plus long : {name}')
        script = portable.launch_portable_update(arc, pid=999999, target=self.app, start=False)
        self.addCleanup(shutil.rmtree, script.parent, True)
        lines = [x for x in script.read_bytes().split(b'\r\n') if not x.startswith(b'start ')]
        script.write_bytes(b'\r\n'.join(lines).replace(b'/R:3', b'/R:0'))
        h = self.hold(self.app / held, share) if held else None
        try:
            subprocess.run(['cmd', '/c', str(script)], timeout=60, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        finally:
            if h is not None:
                import ctypes
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(h))
        self.work = script.parent
        return {f.relative_to(self.app).as_posix(): f.read_text('utf-8') for f in self.app.rglob('*') if f.is_file()}

    @staticmethod
    def hold(path, share):
        import ctypes
        f = ctypes.windll.kernel32.CreateFileW
        f.restype = ctypes.c_void_p
        return f(str(path), 0x80000000, share, None, 3, 0, None)

    def why(self):
        return portable.failed_update(self.app / 'donnees')

    def test_reussie(self):
        for top in ('VectorDrive/', ''):
            got = self.update(top=top)
            self.assertTrue(got['_internal/z.dll'].startswith('v2'))
            self.assertIn('_internal/neuf.dll', got)
            self.assertEqual(got['VectorDrive.ini'], 'mes réglages')
            self.assertEqual(sorted(got), sorted(['VectorDrive.exe', 'VectorDrive.ini', '_internal/a.dll',
                                                  '_internal/neuf.dll', '_internal/z.dll', '_internal/été.txt',
                                                  'donnees/carnet.json']))
            self.assertEqual(self.why(), '')
            self.assertFalse((self.work / 'avant').exists())

    def test_fichier_tenu(self):
        """La moitié des fichiers d'une version, l'autre moitié de l'autre, et rien ne le disait."""
        was = {f.relative_to(self.app).as_posix(): f.read_text('utf-8') for f in self.app.rglob('*') if f.is_file()}
        got = self.update('_internal/z.dll', share=1)
        got.pop('donnees/' + getattr(portable, 'FAILED_UPDATE', '?'), None)
        self.assertEqual(got, was)
        self.assertIn('remise', self.why())
        self.assertEqual(self.why(), '')                 # dit une fois

    def test_pas_de_copie_a_l_abri(self):
        got = self.update('_internal/z.dll', share=0)    # même pas lisible : on ne commence pas
        self.assertEqual((got['VectorDrive.exe'], got['_internal/a.dll']), ('v1', 'v1 a'))
        self.assertNotIn('_internal/neuf.dll', got)
        self.assertIn('Rien n’a été changé', self.why())

    def test_coupee_en_route(self):
        """Courant coupé pendant la copie : la marque posée avant dit où est la version d'avant."""
        d = self.app / 'donnees'
        (d / portable.FAILED_UPDATE).write_text('{"etat": "incomplete", "avant": "X:/avant"}', 'utf-8')
        self.assertIn('X:/avant', self.why())
        (d / portable.FAILED_UPDATE).write_text('', 'utf-8')
        self.assertTrue(self.why())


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
        self.w.new_document()

    def said(self):
        return self.w.statusBar().currentMessage()


class Multicopy(WindowCase):
    def fill(self, **k):
        doc = self.w.canvas.doc
        doc.plate = Plate(x=0, y=0, width=50, height=50, thickness=2)
        doc.layers[0].name = 'Découpe'
        doc.layers.append(Layer(name='Gravure', tool=doc.layers[0].tool))
        a, b = rect(0, 0), rect(2, 2, 4, 3)
        doc.layers[0].items.append(a)
        doc.layers[1].items.append(b)
        self.w.canvas.select([a, b])
        self.res = self.w.fill_plate(MC.MultiSpec(**k))
        return {L.name: sorted({round(it.bbox()[2] - it.bbox()[0]) for it in L.items}) for L in doc.layers if L.items}, \
            {L.name: len(L.items) for L in doc.layers if L.items}

    def test_chaque_copie_dans_son_calque(self):
        widths, n = self.fill()
        self.assertEqual(widths, {'Découpe': [10], 'Gravure': [4]})
        self.assertEqual(n, {'Découpe': self.res.count, 'Gravure': self.res.count})

    def test_plusieurs_plans(self):
        widths, n = self.fill(planes=2)
        self.assertEqual(len(widths), 4)
        self.assertEqual([v for k, v in widths.items() if 'Gravure' in k], [[4], [4]])
        self.assertEqual([v for k, v in widths.items() if 'Découpe' in k], [[10], [10]])
        self.assertEqual(sum(n.values()), 2 * self.res.count)

    def test_original_garde(self):
        widths, n = self.fill(keep_original=True)
        self.assertEqual((widths['Découpe'], widths['Gravure'], n['Gravure']), ([10], [4], 1))
        self.assertEqual(len(widths), 4)

    def test_un_seul_calque_comme_avant(self):
        doc = self.w.canvas.doc
        doc.plate = Plate(x=0, y=0, width=50, height=50, thickness=2)
        a = rect(0, 0)
        doc.layers[0].items.append(a)
        self.w.canvas.select([a])
        self.w.fill_plate(MC.MultiSpec(planes=2))
        self.assertEqual(len([L for L in doc.layers if L.items]), 2)
        self.assertFalse([L for L in doc.layers if ' — ' in L.name])

    def test_plafond_dit(self):
        with mock.patch.object(MC, 'MAX_COPIES', 5):
            self.fill(total=12)
        self.assertEqual(self.res.count, 5)
        self.assertIn('12', self.said())


class LinkedWarning(WindowCase):
    def ops(self):
        doc = self.w.canvas.doc
        sh = rect(0, 0, 40, 30)
        doc.add(sh)
        s = self.w.cam_panel.setup()
        s.tools = [M.CamTool(name=n, kind='fraise', diameter=d, number=i, feed=500.0, plunge=100.0, spindle=9000.0,
                             step_down=1.0) for i, (n, d) in enumerate((('A', 2.0), ('B', 3.0), ('C', 6.0)), 1)]
        s.operations = [M.Operation(name=n, kind='poche', tool_id=s.tools[t].id, items=[sh.id], depth=1.0,
                                    link_previous=link)
                        for n, t, link in (('Début', 0, False), ('Liée', 0, True), ('Grosse', 2, False))]
        s.operations[0].depth = 0.5
        return doc, s

    @staticmethod
    def later(tp):
        return [w for w in tp.warnings if 'est usiné après' in w]

    def test_eteinte_puis_rallumee(self):
        doc, s = self.ops()
        self.assertEqual(len(self.later(S.compute_all(doc, s)[1])), 1)
        s.operations[2].enabled = False
        tp = S.compute_all(doc, s)[1]
        self.assertTrue(tp.moves)
        self.assertEqual(self.later(tp), [])
        s.operations[2].enabled = True
        self.assertEqual(len(self.later(S.compute_all(doc, s)[1])), 1)

    def test_dans_la_liste(self):
        _doc, s = self.ops()
        cp = self.w.cam_panel
        cp.save(s)
        cp.compute()
        self.assertEqual(len(self.later(cp.toolpaths[1])), 1)
        cp.set_rows_on([2], False)
        self.assertEqual(self.later(cp.toolpaths[1]), [])


class Limits(WindowCase):
    def test_festons(self):
        from vectordrive.core import distort as D
        sh = rect(0, 0, 100, 50)
        self.w.canvas.doc.add(sh)
        self.w.canvas.select([sh])
        with mock.patch.object(D, 'MAX_ARCS', 100):
            self.w.distort('scallop', {'step': 1.0, 'bulge': 0.5, 'inward': False})
        self.assertIn('3,000 mm', self.said())

    def test_hachures(self):
        p = geom.Path([geom.rect(0, 0, 100, 100)])
        spec = HT.HatchSpec(pattern='pat:ANSI31', scale=0.0001)
        self.assertFalse(HT.hatch_path(p, spec).contours)     # rien de tracé…
        self.assertEqual(HT.skipped_lines(p, spec), 1)        # … et dit
        self.assertEqual(HT.skipped_lines(p, HT.HatchSpec(pattern='pat:ANSI31', scale=1.0)), 0)
        self.assertEqual(HT.skipped_lines(p, HT.HatchSpec()), 0)

    def test_intersections(self):
        pts = [(0, 0), (10, 10), (10, 0), (0, 10)]
        sh = Shape(path=geom.Path([geom.polyline(pts, True)]))
        self.w.canvas.doc.add(sh)
        self.assertEqual(I.find([sh]).count(), 1)
        with mock.patch.object(I, 'MAX_SEGMENTS', 3):
            self.assertEqual(I.find([sh]).count(), 0)
            self.w.intersections(exec_dialog=False)
            self.assertIn('n’ont pas été cherchées', self.said())


class ClosedThenKilled(unittest.TestCase):
    """Un onglet modifié fermé, puis un arrêt brutal avant la sauvegarde de la session."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.folder = self.dir / 'session'
        env = mock.patch.dict(os.environ, {'VECTORDRIVE_CLOSED_TABS': str(self.dir / 'fermes')})
        env.start()
        self.addCleanup(env.stop)

    def window(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(self.shut, w)
        return w

    @staticmethod
    def shut(w):
        w.modified = False
        for t in w.docs:
            t.modified = False
        w.close()
        w.deleteLater()
        app.processEvents()

    def killed(self, damage=False, again=False):
        """La fenêtre relancée après : (calques des onglets ouverts, nombre d'onglets à rouvrir)."""
        w = self.window()
        for x in 'AB':
            d = Document()
            d.layers[0].name = x
            d.add(rect(0, 0))
            w._open_in_tab(d, None, modified=True)
        session.save(w, self.folder)
        i = next(i for i, t in enumerate(w.docs) if t.doc.layers[0].name == 'A')
        w._store_current()
        k = w._keep_closed(w.docs[i])
        self.assertIsNotNone(k)
        if damage:
            (k.where / k.file).write_bytes(b'')
        if again:                                        # la session enregistrée après : l'onglet encore ouvert
            session.save(w, self.folder)
        w2 = self.window()
        session.restore(w2, self.folder)
        w2._store_current()
        return sorted(t.doc.layers[0].name for t in w2.docs if t.doc.layers[0].items), len(closed_store.entries())

    def test_pas_en_double(self):
        self.assertEqual(self.killed(), (['B'], 1))

    def test_copie_abimee(self):
        self.assertEqual(self.killed(damage=True)[0], ['A', 'B'])

    def test_encore_ouvert_ensuite(self):
        self.assertEqual(self.killed(again=True)[0], ['A', 'B'])


if __name__ == '__main__':
    unittest.main()
