"""Round « dcalque » (25/12, « invest debug improve ») : un objet posé sur un calque actif masqué ou verrouillé est dit,
grouper n'y fait plus disparaître ce qu'on voyait ; OBJ coupé entre deux lignes."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

import numpy as np
from PySide6.QtWidgets import QApplication

from vectordrive.agent.tools import ToolError, ToolSet
from vectordrive.core.document import Group, Layer, Shape
from vectordrive.core.geom import Path, rect
from vectordrive.io import mesh_exchange
from vectordrive.io.file_check import UnfitFile


def setUpModule():
    global APP
    APP = QApplication.instance() or QApplication([])


def box(x, y, w=10, h=10, **k) -> Shape:
    return Shape(path=Path([rect(x, y, w, h)]), **k)


class Fenetre(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()

        def ferme():
            self.w.modified = False
            self.w.close()
        self.addCleanup(ferme)
        self.doc = self.w.canvas.doc
        self.vu = self.doc.layers[0]
        self.vu.name = 'Gravure'
        self.a, self.b = box(0, 0), box(20, 0)
        self.vu.items += [self.a, self.b]
        self.actif = Layer(name='Repères')
        self.doc.layers.append(self.actif)
        self.doc.active = self.actif.id
        self.w.canvas.invalidate()

    def etat(self, masque=False, verrouille=False):
        self.actif.visible, self.actif.locked = not masque, verrouille

    def dit(self) -> str:
        """Le message de la barre d'état, une fois la commande finie."""
        QApplication.processEvents()
        return self.w.statusBar().currentMessage()

    def ou(self, it):
        return self.doc.layer_of(it).name


class Dit(Fenetre):
    def poses(self):
        w = self.w
        w.canvas.select([self.a])
        w.copy()
        w.canvas.select([])
        yield 'dessiner', lambda: w.canvas.commit_shape(Path([rect(0, 0, 5, 5)]))
        yield 'coller', w.paste
        yield 'coller au point', lambda: w.paste_at((3, 3))
        yield 'poser', lambda: w._add_items([box(1, 1)])
        yield 'date', w.add_date
        yield 'pinceau', lambda: w.canvas.blob_paint([(200, 200), (220, 200)], 2.0)

    def essaie(self, mot, **etat):
        for nom, pose in self.poses():
            with self.subTest(nom):
                self.etat()
                self.w.statusBar().clearMessage()
                pose()
                self.assertNotIn('Repères', self.dit())  # montré et libre : rien à dire
                self.etat(**etat)
                w0 = len(self.actif.items)
                self.w.statusBar().clearMessage()
                pose()
                self.assertEqual(len(self.actif.items), w0 + 1)
                said = self.dit()
                self.assertIn('1 objet(s) posé(s) sur le calque actif « Repères »', said)
                self.assertIn(mot, said)

    def test_masque(self):
        self.essaie('masqué', masque=True)

    def test_verrouille(self):
        self.essaie('verrouillé', verrouille=True)

    def test_le_message_de_la_commande_reste(self):
        self.etat(masque=True)

        def commande():
            self.w._add_items([box(1, 1), box(2, 2)])
            self.w.statusBar().showMessage('SVG collé : 2 objet(s)', 5000)
        commande()
        said = self.dit()
        self.assertTrue(said.startswith('SVG collé : 2 objet(s) — 2 objet(s) posé(s)'), said)

    def test_une_fois_et_pas_au_defaire(self):
        self.w._add_items([box(1, 1)])
        self.etat(masque=True)
        self.w._add_items([box(2, 2)])
        self.assertIn('masqué', self.dit())
        self.w.statusBar().clearMessage()
        for geste in (self.w._on_doc_changed, self.w.undo, self.w._on_doc_changed, self.w.redo, self.w._on_doc_changed):
            geste()
            self.assertNotIn('Repères', self.dit())
        self.w.canvas.select([self.a])
        self.w.move_by(1, 0)
        self.assertNotIn('Repères', self.dit())          # un objet d'un autre calque déplacé


class Reste(Fenetre):
    """Ce qu'on voyait ne disparaît pas dans le calque actif masqué, et n'est pas enfermé dans un calque verrouillé."""

    def deux(self, commande):
        for etat in ({'masque': True}, {'verrouille': True}):
            with self.subTest(etat):
                self.etat(**etat)
                self.w.canvas.select([self.a, self.b])
                commande()
                g = self.w.canvas.selection[0]
                self.assertIsInstance(g, Group)
                self.assertEqual(self.ou(g), 'Gravure')
                self.assertEqual(self.actif.items, [])
                self.assertNotIn('Repères', self.dit())
                self.w.undo()
                self.a, self.b = self.doc.layers[0].items
                self.vu, self.actif = self.doc.layers
        self.etat()
        self.w.canvas.select([self.a, self.b])
        commande()
        self.assertEqual(self.ou(self.w.canvas.selection[0]), 'Repères')         # comme avant

    def test_grouper(self):
        self.deux(self.w.group)

    def test_brut_de_l_ensemble(self):
        self.deux(lambda: self.w.set_brut({'width': 60.0, 'height': 30.0, 'dx': 0.0, 'dy': 0.0, 'thickness': 0.0,
                                                'cotes': 'aucune', 'name': '', 'remove': False}))

    def test_pinceau(self):
        self.a.filled = True
        self.etat(masque=True)
        self.w.canvas.current_tool_index = self.a.tool
        self.assertEqual(self.w.canvas.blob_paint([(5, 5), (5, 15)], 2.0), 1)
        self.assertEqual(self.ou(self.w.canvas.selection[0]), 'Gravure')

    def test_pinceau_calque_verrouille(self):
        """Une forme d'un calque verrouillé était fondue dans la peinture."""
        self.vu.locked = True
        self.w.canvas.current_tool_index = self.a.tool
        self.assertEqual(self.w.canvas.blob_paint([(5, 5), (5, 15)], 2.0), 0)
        self.assertIn(self.a, self.vu.items)

    def test_choisi_dans_un_groupe(self):
        g = Group(children=[self.a, self.b])
        self.vu.items[:] = [g]
        self.assertIs(self.doc.home_for([self.a]), self.actif)
        self.etat(masque=True)
        self.assertIs(self.doc.home_for([self.a]), self.vu)
        self.vu.locked = True
        self.assertIs(self.doc.home_for([self.a]), self.actif)                   # nulle part ailleurs : dit


class Assistant(Fenetre):
    def test_calque_masque(self):
        outils = ToolSet(self.w, extended=True)

        def dessine(nom, args):
            return outils.call(nom, args)[0]['text']
        carre = ('add_rectangle', {'x': 0, 'y': 0, 'width': 5, 'height': 5})
        script = ('run_script', {'code': 'If NewCurve Then\nMoveTo 0, 0\nLineTo 0.005, 0\nEnd If'})
        for demande in (carre, script):
            with self.subTest(demande[0]):
                self.etat()
                self.assertNotIn('hidden', dessine(*demande))
                self.etat(masque=True)
                self.assertIn('is hidden', dessine(*demande))
                self.etat(verrouille=True)
                n = len(self.actif.items)
                with self.assertRaises(ToolError):
                    dessine(*demande)
                self.assertEqual(len(self.actif.items), n)


def cuboid(o=0.0, s=(10, 20, 5)):
    P = np.array([[x, y, z] for x in (0, 1.) for y in (0, 1.) for z in (0, 1.)])
    F = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    T = np.array([P[[a, b, c]] for q in F for a, b, c in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))])
    return T * np.array(s) + o


def coupe(text: str) -> bool:
    try:
        return 'coupé' in ' '.join(mesh_exchange.read_obj(text.encode()).warnings)
    except UnfitFile:
        return True


class Obj(unittest.TestCase):
    def test_les_notres_a_chaque_ligne(self):
        text = mesh_exchange.obj_text([('A', cuboid(), None), ('B', cuboid(50.0), None)])
        lines = text.splitlines(True)
        self.assertFalse(coupe(text))
        for n in range(3, len(lines)):
            self.assertTrue(coupe(''.join(lines[:n])), n)
        self.assertEqual(len(mesh_exchange.read_obj(text.encode()).bodies), 2)

    def test_les_autres(self):
        text = mesh_exchange.obj_text([('A', cuboid(), None), ('B', cuboid(50.0), None)])
        lines = [x for x in text.splitlines(True) if not x.startswith('#')]      # sans compte annoncé
        self.assertFalse(coupe(''.join(lines)))
        self.assertFalse(coupe(''.join(lines[:21])))                             # le corps A entier : rien ne le dit
        for n in range(23, 30):                                                  # dans les sommets de B
            self.assertTrue(coupe(''.join(lines[:n])), n)

    def test_entiers(self):
        square = 'v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n'
        self.assertFalse(coupe(square + 'f 1 2 3 4\n'))
        self.assertFalse(coupe('# Vertices: 4\n# Faces: 2\n' + square + 'f 1 2 3 4\n'))      # comptées en triangles
        self.assertTrue(coupe('# Vertices: 4\n# Faces: 2\n' + square + 'f 1 2 3\n'))
        self.assertFalse(coupe(square + 'v 5 5 5\nf 1 2 3 4\n'))                 # un sommet perdu
        self.assertTrue(coupe(square + 'v 5 0 0\nv 6 0 0\nv 6 1 0\nf 1 2 3 4\n'))
        self.assertFalse(coupe(square + 'v 5 0 0\nv 6 0 0\nv 6 1 0\nf 1 2 3 4\nl 5 6 7\n'))


if __name__ == '__main__':
    unittest.main()
