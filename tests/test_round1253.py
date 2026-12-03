"""Round rgrav (cas réel, 02/12) : « la finition 30°0.2 est insuffisante dans [le programme d'ensemble] voir photos
où le S n'est pas dessiné (il devrait l'etre est l'est avec TE) … Pourquoi [la reprise] n'a pas suffisamment
creusé ? ». Une finition au
cône 30° pointe 0,2, liée à la gravure au cône 30° pointe 0,6 (bords seuls, nombre de passes limité à 1), dégage les
gorges trop étroites pour la 0,6 jusqu'à la profondeur que leur largeur permet (formes fabriquées, sans le fichier
du client) ; garde-fou des fiches coniques incohérentes."""
import math
import os
import re
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgrav.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import simulate as SIM  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : la 0,2 liée ne faisait que son premier flanc (0,373 mm) et pas l’axe des creux étroits'
TAN = math.tan(math.radians(15))
RES = 0.02


def relief(gap):
    """Poche (cadre) et deux « lettres » en relief séparées par une gorge de largeur `gap` (x de -gap/2 à gap/2)."""
    d = Document()
    d.plate = None
    shapes = [Shape(path=geom.Path([geom.rect(-8, -6, 16, 12)])),
              Shape(path=geom.Path([geom.rect(-3 - gap / 2, -3, 3, 6)])),
              Shape(path=geom.Path([geom.rect(gap / 2, -3, 3, 6)]))]
    for sh in shapes:
        d.add(sh)
    return d, [sh.id for sh in shapes]


def setup_of(ids, depth, steps=1):
    """Les opérations 2 et 3 du cas : gravure 3D au cône 0,6 (bords seuls, relief limité au passage, cadre sauté,
    paliers de 0,25), puis la finition au cône 0,2 liée au parcours précédent (nombre de passes limité à `steps`)."""
    s = M.CamSetup()
    c06 = M.CamTool(name='30° 0.6', kind='conique', diameter=6.0, tip=0.6, angle=30.0, number=46, cut_length=3.0)
    c02 = M.CamTool(name='Con 30° 0.2', kind='conique', diameter=0.2, tip=0.2, angle=30.0, number=124,
                    cut_length=15.0, geometry={'D1': 0.2, 'D2': 6.0, 'L1': 50.0, 'L2': 1.0, 'angle': 30.0})
    s.tools = [c06, c02]
    rough = M.Operation(name='Gravure 0.6', kind='vcarve', tool_id=c06.id, items=list(ids), depth=2.0, step_down=1.0,
                        vcarve_edges_only=True, relief_band=True, finish_skip_frame=True, vcarve_step=0.25,
                        vcarve_finish=True, resolution=0.1)
    fine = M.Operation(name='Finition 0.2', kind='vcarve', tool_id=c02.id, items=list(ids), depth=depth,
                       step_down=depth, vcarve_edges_only=True, finish_skip_frame=True, link_previous=True,
                       vcarve_max_steps=steps, resolution=0.1)
    s.operations = [rough, fine]
    return s


def floor_in_gap(gap, depth, steps=1):
    d, ids = relief(gap)
    s = setup_of(ids, depth, steps)
    M.store(d, s)
    tps = S.compute_all(d, s)
    sim = SIM.simulate([tp for tp in tps if tp.moves], s, res=RES, margin=1.0)
    ny, nx = sim.H.shape
    xs = sim.x0 + np.arange(nx) * RES
    ys = sim.y0 + np.arange(ny) * RES
    col = int(np.argmin(np.abs(xs)))                                      # le milieu de la gorge
    rows = (ys > -2.0) & (ys < 2.0)                                       # loin des bouts des lettres
    inside = (np.abs(xs) > gap / 2 + 0.05) & (np.abs(xs) < gap / 2 + 2.9)  # dans les lettres
    return tps, float(np.median(sim.H[rows, col])), float(sim.H[np.ix_(rows, inside)].min())


def cut_length(moves):
    return sum(math.dist((a.x, a.y, a.z), (b.x, b.y, b.z)) for a, b in zip(moves, moves[1:]) if b.kind != 'rapid')


class Gorge(unittest.TestCase):
    def test_gorge_du_cas_degagee_a_la_profondeur(self):
        # 0,8 mm : la 0,6 n'y descend qu'à 0,37 mm ; la 0,2 tient à 1 mm (il lui faut 0,2 + 2 × 1 × tan 15° = 0,74)
        tps, floor, letters = floor_in_gap(0.8, 1.0)
        self.assertLess(floor, -0.95, BEFORE)
        self.assertGreater(letters, -0.01)                               # rien dans les lettres
        self.assertGreaterEqual(min(m.z for m in tps[1].moves), -1.0 - 1e-6)   # pas plus bas que demandé
        kept = [int(m) for w in tps[1].warnings for m in re.findall(r'(\d+) % du parcours gardé', w)]
        self.assertTrue(kept and kept[0] < 100, tps[1].warnings)          # la liaison a retiré des morceaux
        d, ids = relief(0.8)
        s = setup_of(ids, 1.0)
        s.operations[1].link_previous = False
        M.store(d, s)
        raw = S.compute(d, s, s.operations[1])                           # le même trajet, sans liaison
        self.assertLess(cut_length(tps[1].moves), 0.9 * cut_length(raw.moves))

    def test_creux_entre_deux_retraits(self):
        # 0,5 mm : plus large que deux premiers retraits (0,4), trop étroit pour le second ; l'axe à
        # (0,25 − 0,1) / tan 15° = 0,56 mm, même sans limite du nombre de passes
        _tps, floor, letters = floor_in_gap(0.5, 1.0, steps=0)
        self.assertLess(floor, -0.5, BEFORE)
        self.assertGreater(letters, -0.01)


class Limite(unittest.TestCase):
    def test_profondeur_atteinte_dite(self):
        d = Document()
        d.plate = None
        d.add(Shape(path=geom.Path([geom.rect(0, 0, 20, 10)]), tool=1))
        s = M.setup_of(d)
        t = M.CamTool(name='V', kind='conique', diameter=6, angle=30, tip=0.2)
        s.tools = [t]
        op = M.Operation(kind='vcarve', depth=1.5, tool_id=t.id, resolution=0.1, vcarve_max_steps=1)
        tp = S.compute(d, s, op)
        self.assertTrue(any('profondeur atteinte 0.373 mm sur 1.5' in w for w in tp.warnings), tp.warnings)


class GardeFou(unittest.TestCase):
    def cone(self, **kw):
        return M.CamTool(name='Con 30° 0.2', kind='conique', diameter=0.2, tip=0.2, angle=30.0, cut_length=15.0, **kw)

    def test_corps_deduit(self):
        t = self.cone()                                  # estimé pour l'avis seulement (relecture : corps inchangé)
        self.assertAlmostEqual(M.cone_body_guess(t), 0.2 + 30 * TAN, places=6)
        self.assertEqual(t.body_diameter(), 0.2)
        self.assertAlmostEqual(M.cone_body_note(t)[2], 0.2 + 30 * TAN, places=6)
        self.assertEqual(M.cone_body_note(t)[:2], (0.2, 0.2))

    def test_fiche_coherente_inchangee(self):
        t = self.cone(geometry={'D2': 6.0})
        self.assertEqual(t.body_diameter(), 6.0)
        self.assertIsNone(M.cone_body_note(t))
        self.assertEqual(M.CamTool(kind='conique', diameter=1.0, tip=0.2, angle=30.0).body_diameter(), 1.0)
        self.assertEqual(M.CamTool(diameter=0.2, cut_length=15.0).body_diameter(), 0.2)    # fraise : son Ø

    def test_controle_avant_sortie(self):
        from vectordrive.cam import preflight
        d = Document()
        d.plate = None
        s = M.CamSetup()
        t = self.cone()
        s.tools = [t]
        tp = M.Toolpath(op_id='x', tool_id=t.id, name='Finition',
                        moves=[M.Move('rapid', 0, 0, 1), M.Move('plunge', 0, 0, -0.3), M.Move('feed', 5, 0, -0.3)])
        notes = [n for _lv, n in preflight.inspect(d, s, [tp]).notes]
        self.assertTrue(any('D2' in n and '8.24 mm' in n for n in notes), notes)

    def test_fiche_de_l_outil(self):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(None, None, pathlib.Path(tempfile.mkdtemp()) / 'tools.json')
        try:
            dlg._load_form(self.cone())
            self.assertIn('D2', dlg.body_note.text())
            self.assertIn('8.24', dlg.body_note.text())
            dlg._load_form(self.cone(geometry={'D2': 6.0}))
            self.assertTrue(dlg.body_note.isHidden())
        finally:
            dlg.deleteLater()


if __name__ == '__main__':
    unittest.main()
