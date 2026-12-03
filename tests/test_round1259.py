"""Round rgrav2 : relecture du round 1253 (finition au cône liée, cas réel ; formes fabriquées, sans fichier du
client). Le fond repris de la finition liée rétabli (zone large creusée moins profond par l'outil d'avant), sans
vider le fond jamais touché ; « nombre de passes limité » sans effet sur la Finition, dit ; corps d'un cône sans D2 :
profondeur automatique comme avant 1253, l'estimation seulement montrée, avis justes (longueur ou angle manquant, D2
pas plus grand que la pointe) ; avis de la fiche de l'outil à part et suivi pendant la saisie."""
import math
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgrav2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import simulate as SIM  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
TAN = math.tan(math.radians(15))
RES = 0.02


def cone02(**kw):
    return M.CamTool(name='Con 30° 0.2', kind='conique', diameter=0.2, tip=0.2, angle=30.0, cut_length=15.0, **kw)


def doc_of(*contours):
    d = Document()
    d.plate = None
    ids = []
    for c in contours:
        sh = Shape(path=geom.Path([c]))
        d.add(sh)
        ids.append(sh.id)
    return d, ids


def height(sim, x, y):
    ny, nx = sim.H.shape
    col = int(round((x - sim.x0) / RES))
    row = int(round((y - sim.y0) / RES))
    return float(sim.H[min(max(row, 0), ny - 1), min(max(col, 0), nx - 1)])


class FondRepris(unittest.TestCase):
    def test_zone_large_plus_profonde_videe(self):
        # A : vidé à 0,5 par une fraise Ø 2 ; B : jamais touché. La finition au cône 0,2 liée, à 1 mm, bords seuls :
        # le fond de A repris à 1 mm (avant : la Finition seule, le milieu de A restait à 0,5) ; B pas vidé
        d, (a, b) = doc_of(geom.rect(-10, -3, 6, 6), geom.rect(4, -3, 6, 6))
        s = M.CamSetup()
        mill = M.CamTool(name='F2', diameter=2.0, number=1)
        fine = cone02(number=124, geometry={'D2': 6.0})
        s.tools = [mill, fine]
        s.operations = [
            M.Operation(name='Poche', kind='poche', tool_id=mill.id, items=[a], depth=0.5, step_down=0.5),
            M.Operation(name='Finition', kind='vcarve', tool_id=fine.id, items=[a, b], depth=1.0, step_down=1.0,
                        vcarve_edges_only=True, link_previous=True, resolution=0.1)]
        M.store(d, s)
        tps = S.compute_all(d, s)
        self.assertTrue(tps[0].moves and tps[1].moves)
        sim = SIM.simulate([tp for tp in tps if tp.moves], s, res=RES, margin=1.0)
        self.assertLess(height(sim, -7.0, 0.0), -0.95, 'le fond repris de la finition liée')
        self.assertLess(height(sim, -8.5, 1.5), -0.95)
        self.assertGreater(height(sim, 7.0, 0.0), -0.01)                 # B : jamais touché, pas vidé
        self.assertGreater(height(sim, -10.3, 0.0), -0.01)               # rien hors de A
        self.assertGreaterEqual(min(m.z for m in tps[1].moves), -1.0 - 1e-6)


class LimiteSansEffet(unittest.TestCase):
    def test_finition_le_dit(self):
        d, ids = doc_of(geom.rect(0, 0, 10, 6))
        s = M.CamSetup()
        t = cone02(geometry={'D2': 6.0})
        s.tools = [t]
        op = M.Operation(kind='vcarve', tool_id=t.id, items=ids, depth=0.5, vcarve_edges_only=True,
                         vcarve_max_steps=1, resolution=0.1)
        s.operations = [op]
        M.store(d, s)
        tp = S.compute(d, s, op)
        self.assertTrue(tp.moves)
        self.assertTrue(any('nombre de passes limité sans effet' in w and 'Finition' in w for w in tp.warnings),
                        tp.warnings)


class ProfondeurAuto(unittest.TestCase):
    def deepest(self, tool, **kw):
        d, ids = doc_of(geom.rect(0, 0, 10, 6))
        s = M.CamSetup()
        s.tools = [tool]
        op = M.Operation(kind='vcarve', tool_id=tool.id, items=ids, depth=0.0, resolution=0.1, **kw)
        s.operations = [op]
        M.store(d, s)
        return S.compute(d, s, op)

    def test_cone_sans_d2_comme_avant(self):
        t = cone02()                                     # fiche incohérente : Ø = pointe, sans D2
        self.assertEqual(t.body_diameter(), 0.2)         # avant 1253 ; 1253 : 8,24 (toute la longueur de coupe)
        self.assertAlmostEqual(t.radius_at(1.5), 0.1, places=9)
        tp = self.deepest(cone02())                      # gravure 2,5D : des mouvements, en surface (1253 : 15 mm)
        self.assertTrue(tp.moves)
        self.assertGreater(min(m.z for m in tp.moves), -0.01)
        fin = self.deepest(cone02(), vcarve_edges_only=True)    # Finition : rien (relecture de 1259 : c'est dit)
        self.assertFalse([m for m in fin.moves if m.z < -0.01])
        for x in (tp, fin):
            self.assertTrue(any('profondeur automatique nulle' in w for w in x.warnings), x.warnings)
        ok = M.CamTool(name='V', kind='conique', diameter=1.0, tip=0.2, angle=30.0, cut_length=15.0)
        tp = self.deepest(ok)                            # fiche juste : inchangée
        self.assertTrue(tp.moves)
        self.assertAlmostEqual(min(m.z for m in tp.moves), -(0.5 - 0.1) / TAN, places=2)


class Avis(unittest.TestCase):
    def notes(self, t):
        from vectordrive.cam import preflight
        d = Document()
        d.plate = None
        s = M.CamSetup()
        s.tools = [t]
        tp = M.Toolpath(op_id='x', tool_id=t.id, name='Finition',
                        moves=[M.Move('rapid', 0, 0, 1), M.Move('plunge', 0, 0, -0.3), M.Move('feed', 5, 0, -0.3)])
        return [n for _lv, n in preflight.inspect(d, s, [tp]).notes if t.name in n]

    def test_longueur_ou_angle_absent(self):
        t = M.CamTool(name='Con sans longueur', kind='conique', diameter=0.2, tip=0.2, angle=30.0, cut_length=0.0)
        self.assertEqual(M.cone_body_note(t), (0.2, 0.2, 0.0))
        n = self.notes(t)
        self.assertTrue(n and 'ne peut pas être déduit' in n[0], n)
        self.assertFalse(any('corps pris' in x for x in n), n)            # 1253 : « corps pris à 0.20 mm »

    def test_d2_pas_plus_que_la_pointe(self):
        t = cone02(geometry={'D2': 0.2})
        self.assertIsNotNone(M.cone_body_note(t))        # 1253 : muet dès que D2 > 0
        n = self.notes(t)
        self.assertTrue(n and '8.24 mm' in n[0] and 'D2' in n[0], n)
        self.assertIsNone(M.cone_body_note(cone02(geometry={'D2': 6.0})))


class Fiche(unittest.TestCase):
    def test_avis_a_part_et_suivi(self):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(None, None, pathlib.Path(tempfile.mkdtemp()) / 'tools.json')
        try:
            t = cone02()
            dlg.current = t
            dlg._loading = True
            dlg._load_form(t)
            dlg._loading = False
            dlg.info.setText('3 outil(s) importé(s)')
            self.assertFalse(dlg.body_note.isHidden())
            self.assertIn('8.24', dlg.body_note.text())
            dlg.w['diameter'].setValue(6.0)                  # Ø réel saisi : l'avis s'en va
            self.assertTrue(dlg.body_note.isHidden())
            dlg.w['diameter'].setValue(0.2)
            self.assertFalse(dlg.body_note.isHidden())
            dlg.w['g_D2'].setValue(6.0)                      # ou D2
            self.assertTrue(dlg.body_note.isHidden())
            dlg.w['g_D2'].setValue(0.0)
            dlg.w['cut_length'].setValue(0.0)                # sans longueur : rien de déduit
            self.assertIn('manquant', dlg.body_note.text())
            self.assertEqual(dlg.info.text(), '3 outil(s) importé(s)')     # les messages de la fenêtre gardés
        finally:
            dlg.deleteLater()


if __name__ == '__main__':
    unittest.main()
