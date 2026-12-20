"""Round « rimport1 » (12/12 vers 21 h 50, « tout oui » à « Ctrl+I = un seul article ») : un fichier importé par
Ctrl+I ou glissé-déposé est pris comme UN article (un groupe), comme l'import d'un mail, un groupe par calque normal
du fichier, jamais de calques fusionnés ; masqués, verrouillés et montrés seulement laissés tels quels ; F10 ›
Fichiers : un objet par contour comme avant. Fichiers FABRIQUÉS ici (SVG, DXF, PDF, VDZ), aucun vrai dessin."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rimport1.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401

BEFORE = 'avant : un objet de premier niveau (une gravure du BAT et du devis) par contour importé'
KEY = 'import/articles'


def svg(folder, n: int) -> str:
    """Un SVG fabriqué de `n` contours fermés séparés (comme des lettres vectorisées)."""
    rects = ''.join(f'<rect x="{12 * i}" y="0" width="8" height="12" fill="none" stroke="black"/>' for i in range(n))
    p = pathlib.Path(folder) / f'logo{n}.svg'
    p.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="60mm" height="20mm" viewBox="0 0 60 20">'
                 f'{rects}</svg>', encoding='utf-8')
    return str(p)


def square(layer: str, x: float) -> str:
    return (f'0\nLWPOLYLINE\n8\n{layer}\n90\n4\n70\n1\n10\n{x}\n20\n0\n10\n{x + 5}\n20\n0\n10\n{x + 5}\n20\n5\n'
            f'10\n{x}\n20\n5\n')


def dxf(folder) -> str:
    """Un DXF fabriqué : deux calques (« Gravure », « Découpe ») de deux carrés chacun."""
    body = ''.join(square('Gravure', 10 * i) for i in range(2)) + ''.join(square('Decoupe', 50 + 10 * i)
                                                                           for i in range(2))
    p = pathlib.Path(folder) / 'plaque.dxf'
    p.write_text('0\nSECTION\n2\nENTITIES\n' + body + '0\nENDSEC\n0\nEOF\n', encoding='ascii')
    return str(p)


def sq(x: float, tool: int = 1, s: float = 5.0):
    """Un carré fabriqué de côté `s`, à l'outil `tool`."""
    from vectordrive.core import geom
    from vectordrive.core.document import Shape
    return Shape(path=geom.Path([geom.polyline([(x, 0), (x + s, 0), (x + s, s), (x, s)], closed=True)]), tool=tool)


def pdf(path, pages) -> None:
    """Un PDF fabriqué d'une page par contenu de `pages` (opérateurs PDF bruts)."""
    objs = ['<< /Type /Catalog /Pages 2 0 R >>', None]
    kids = []
    for content in pages:
        objs.append(f'<< /Length {len(content)} >>\nstream\n{content}\nendstream')
        objs.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents {len(objs)} 0 R >>')
        kids.append(len(objs))
    objs[1] = f'<< /Type /Pages /Kids [{" ".join(f"{k} 0 R" for k in kids)}] /Count {len(kids)} >>'
    out, offs = b'%PDF-1.4\n', []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f'{i} 0 obj\n{o}\nendobj\n'.encode('ascii')
    x = len(out)
    out += f'xref\n0 {len(objs) + 1}\n0000000000 65535 f \n'.encode('ascii')
    out += b''.join(f'{o:010d} 00000 n \n'.encode('ascii') for o in offs)
    out += f'trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n'.encode('ascii')
    pathlib.Path(path).write_bytes(out)


class ImportOneArticle(unittest.TestCase):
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
        self.dir = tempfile.mkdtemp()
        self.w.modified = False                          # sinon « continuer sans enregistrer ? » (fenêtre)
        self.w.new_document()
        self.addCleanup(self.w.settings.remove, KEY)

    def tops(self):
        return [it for L in self.w.canvas.doc.layers for it in L.items]

    def imported(self, path):
        with mock.patch.object(QFileDialog, 'getOpenFileName', return_value=(path, '')):
            self.w.import_dialog()

    def test_option_in_f10_files_page(self):
        from vectordrive.ui import options as O
        self.assertIn(KEY, [o.key for o in dict(O.SPEC)['Fichiers']], BEFORE)
        self.assertEqual(O.value(self.w.settings, KEY), 'un')               # d'office : un article
        self.assertEqual([c for c, _t in O.BY_KEY[KEY].choices], ['un', 'objet'])

    def test_ctrl_i_four_outlines_make_one_group(self):
        from vectordrive.core.document import Group
        self.imported(svg(self.dir, 4))
        tops = self.tops()
        self.assertEqual(len(tops), 1, BEFORE)
        self.assertIsInstance(tops[0], Group)
        self.assertEqual(len(tops[0].children), 4)
        self.assertEqual(tops[0].name, 'logo4')                              # nommé comme le fichier
        self.assertEqual(list(self.w.canvas.selection), tops)               # l'article choisi
        from vectordrive.io import proof
        self.assertEqual(len(proof.engravings(self.w.canvas.doc, proof.ProofInfo())), 1)   # une gravure

    def test_undo_takes_all_in_one_step(self):
        n = len(self.w._undo)
        self.imported(svg(self.dir, 4))
        self.assertEqual(len(self.w._undo), n + 1)                           # un seul pas : import et groupe
        self.assertEqual(len(self.tops()), 1, BEFORE)
        self.w.undo()
        self.assertEqual(self.tops(), [])

    def test_one_object_per_outline_as_before(self):
        self.w.settings.setValue(KEY, 'objet')
        self.imported(svg(self.dir, 4))
        self.assertEqual(len(self.tops()), 4)
        self.w.settings.setValue(KEY, 'un')
        self.w.modified = False
        self.w.new_document()
        self.imported(svg(self.dir, 4))
        self.assertEqual(len(self.tops()), 1, BEFORE)

    def test_single_shape_not_grouped(self):
        from vectordrive.core.document import Group
        self.imported(svg(self.dir, 2))
        self.assertEqual(len(self.tops()), 1, BEFORE)                        # deux : un groupe
        self.w.modified = False
        self.w.new_document()
        self.imported(svg(self.dir, 1))                                      # un seul : pas de groupe
        tops = self.tops()
        self.assertEqual(len(tops), 1)
        self.assertNotIsInstance(tops[0], Group)

    def test_drag_and_drop_same_rule(self):
        from vectordrive.core.document import Group
        self.w._file_dropped(svg(self.dir, 3), 0.0, 0.0)
        tops = self.tops()
        self.assertEqual(len(tops), 1, BEFORE)
        self.assertIsInstance(tops[0], Group)
        self.assertEqual(len(tops[0].children), 3)

    def test_layers_never_merged_one_group_per_named_layer(self):
        from vectordrive.core.document import Group
        self.w.settings.setValue(KEY, 'calque')                              # ancien choix : relu comme « un »
        self.imported(dxf(self.dir))
        full = [L for L in self.w.canvas.doc.layers if L.items]
        self.assertEqual(sorted(L.name for L in full), ['Decoupe', 'Gravure'])   # calques et noms gardés
        for L in full:
            self.assertEqual(len(L.items), 1, BEFORE)
            self.assertIsInstance(L.items[0], Group)
            self.assertEqual(L.items[0].name, L.name)
            self.assertEqual(len(L.items[0].children), 2)

    def test_hidden_and_locked_layers_left_as_they_are(self):
        from vectordrive.core.document import Document, Group, Layer
        src = Document(layers=[Layer(name='Gravure', items=[sq(0), sq(10)]),
                               Layer(name='Cache', items=[sq(20, 2), sq(30, 2)], visible=False),
                               Layer(name='Verrou', items=[sq(40, 3), sq(50, 3)], locked=True)])
        f = os.path.join(self.dir, 'masque.vdz')
        from vectordrive.io import registry
        registry.save_document(src, f)
        self.imported(f)
        got = {L.name: L for L in self.w.canvas.doc.layers if L.items}
        self.assertEqual(sorted(got), ['Cache', 'Gravure', 'Verrou'])
        self.assertEqual(len(got['Gravure'].items), 1, BEFORE)
        self.assertIsInstance(got['Gravure'].items[0], Group)
        self.assertEqual(got['Gravure'].items[0].name, 'masque')             # un seul calque normal : le fichier
        self.assertFalse(got['Cache'].visible)
        self.assertTrue(got['Verrou'].locked)
        for k in ('Cache', 'Verrou'):                                        # jamais vidés ni regroupés
            self.assertEqual(len(got[k].items), 2)
            self.assertFalse(any(isinstance(it, Group) for it in got[k].items))
        self.assertEqual(sum(1 for _ in self.w.canvas.doc.iter_leaves(visible_only=True)), 4)   # « Cache » caché

    def test_pdf_white_fill_layer_stays_hidden(self):
        from vectordrive.core.document import Group
        self.w.settings.setValue('import/traits', 'filaire')     # 19/12 : deux pages, la fenêtre les demanderait
        self.addCleanup(self.w.settings.remove, 'import/traits')
        f = os.path.join(self.dir, 'deux_pages.pdf')
        pdf(f, ['0 g 10 10 100 100 re f 1 g 30 30 20 20 re f 0 G 120 10 m 190 10 l 190 80 l h S',
                '0 g 20 20 50 50 re f 0 G 100 100 m 150 150 l S'])
        self.imported(f)
        layers = [L for L in self.w.canvas.doc.layers if L.items]
        self.assertEqual([(L.name, L.visible, len(L.items)) for L in layers],
                         [('Page 1', True, 1), ('Page 1 (blanc)', False, 1), ('Page 2', True, 1)], BEFORE)
        self.assertTrue(all(isinstance(L.items[0], Group) for L in layers if L.visible))
        self.assertEqual(sum(1 for _ in self.w.canvas.doc.iter_leaves(visible_only=True)), 4)   # l'aplat reste caché

    def test_fixture_plate_layer_left_before_or_after(self):
        from vectordrive.cam.fixture import PLATE_LAYER, is_view_layer
        from vectordrive.core.document import Document, Group, Layer
        from vectordrive.io import proof, registry
        for order in ('apres', 'avant'):
            with self.subTest(plaque=order):
                plate = Layer(name='Plaque de reprise', items=[sq(-50, 1, 200), sq(-40, 1, 3)],
                              extra={PLATE_LAYER: {'fichier': 'p.dxf'}})
                draw = Layer(name='Gravure', items=[sq(0), sq(10)])
                f = os.path.join(self.dir, f'plaque_{order}.vdz')
                registry.save_document(Document(layers=[draw, plate] if order == 'apres' else [plate, draw]), f)
                self.w.modified = False
                self.w.new_document()
                self.imported(f)
                d = self.w.canvas.doc
                got = {L.name: L for L in d.layers if L.items}
                self.assertTrue(is_view_layer(got['Plaque de reprise']))
                self.assertEqual(len(got['Plaque de reprise'].items), 2)    # jamais vidée ni regroupée
                self.assertFalse(any(isinstance(it, Group) for it in got['Plaque de reprise'].items))
                self.assertEqual(len(got['Gravure'].items), 1, BEFORE)
                self.assertIsInstance(got['Gravure'].items[0], Group)
                self.assertEqual(len(proof.engravings(d, proof.ProofInfo())), 1)

    def test_companion_text_in_default_mode(self):
        from vectordrive.core.document import Group, Text
        from vectordrive.io import companion, registry
        from tests.test_round946 import drawing
        f = os.path.join(self.dir, 'piece.svg')
        d = drawing()
        registry.save_document(d, f)
        companion.sync(d, f)
        self.imported(f)
        self.assertEqual([type(it) for it in self.tops()], [Group], BEFORE)
        leaves = list(self.w.canvas.doc.iter_leaves(visible_only=True))
        self.assertEqual([t.text for t in leaves if isinstance(t, Text)], [d.layers[0].items[1].text])
        self.assertEqual(len(leaves), 2)                                     # aucun doublon visible


if __name__ == '__main__':
    unittest.main()
