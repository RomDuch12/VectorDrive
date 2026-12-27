"""Round 1201 (demande du 29/11) : « Nature Outil in {Cylindrique Conique Boule ExtRad(congé, parametrable et
dxf-step) Thread Tslot(dxf step) Tourteau Foret ..}. Dans Fiche Outil, Entrée valide le form (pas fiche en ligne) »."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'routil.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from vectordrive.cam import model, toollib, tooldraw  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : ni ExtRad, ni Thread, ni Tslot, ni Tourteau ; Entrée dans la fiche ouvrait « la fiche en ligne »'

#: un outil comme ceux de Mes outils (une fraise DATRON à fileter, rangée « fraise » avec sa famille dans ses cotes)
THREAD = {'name': 'Thr M4-M5', 'kind': 'fraise', 'diameter': 1.0, 'tip': 0.0, 'angle': 0.0, 'flutes': 1,
          'cut_length': 10.0, 'number': 1, 'ref': '0068420A', 'vendor': 'DATRON', 'spindle': 38000.0,
          'feed': 600.0, 'plunge': 200.0, 'folder': 'Datron/Thr',
          'geometry': {'D1': 3.0, 'D2': 3.0, 'D3': 2.2, 'L1': 40.0, 'L2': 1.0, 'L3': 10.0, 'angle': 60.0,
                       'famille': 'filetage'},
          'catalog': {'fournisseur': 'DATRON', 'reference': '0068420A'}, 'drawings': {}, 'history': [],
          'profile': [], 'machines': [], 'id': 'a1b2c3d4e5f6'}


def tslot():
    return model.CamTool(name='T-slot 10', kind='tslot', diameter=10.0,
                         geometry={'D2': 6.0, 'D3': 4.0, 'L1': 40.0, 'L3': 12.0, 'hauteur': 2.0})


class Natures(unittest.TestCase):

    def test_natures_of_the_request(self):
        for k in ('fraise', 'conique', 'boule', 'foret', 'laser', 'couteau', 'profil'):    # rien de retiré
            self.assertIn(k, model.TOOL_KINDS)
        firsts = [model.TOOL_KINDS[k].split(' (')[0] for k in
                  ('fraise', 'conique', 'boule', 'rayon', 'filetage', 'tslot', 'surfacage', 'foret')]
        self.assertEqual(firsts, ['Cylindrique', 'Conique', 'Boule', 'ExtRad', 'Thread', 'Tslot', 'Tourteau',
                                  'Foret'], BEFORE)
        self.assertEqual(model.kind_fields('filetage') >= {'pas', 'filets', 'angle'}, True)
        self.assertNotIn('tip', model.kind_fields('fraise'))
        self.assertIn('profile', model.kind_fields('rayon'))
        self.assertIsNone(model.kind_fields('nature_de_plugin'))                   # inconnue : tous ses champs

    def test_files_reread_without_loss(self):
        data = {'format': 'vectordrive-outils', 'version': 1,
                'outils': [THREAD, dict(THREAD, name='Cyl 3', kind='fraise', id='f00000000001', geometry={}),
                           dict(THREAD, name='Vieux', kind='Torique', id='f00000000002', geometry={'R': 0.5}),
                           dict(THREAD, name='Plugin', kind='nature_de_plugin', id='f00000000003')]}
        tools = toollib.from_json(json.dumps(data))
        self.assertEqual([t.kind for t in tools], ['fraise', 'fraise', 'fraise', 'nature_de_plugin'])
        again = toollib.from_json(toollib.to_json(tools))
        self.assertEqual([t.to_dict() for t in again], [t.to_dict() for t in tools])
        self.assertEqual(tools[0].to_dict(), dict(model.CamTool().to_dict(), **THREAD))    # tout gardé
        self.assertEqual([model.nature_of(t) for t in tools], ['filetage', 'fraise', 'fraise', 'nature_de_plugin'])

    def test_drawing_follows_the_nature(self):
        b = model.CamTool(kind='boule', diameter=4.0, geometry={'famille': 'fraise'})   # nature changée dans la fiche
        self.assertEqual(tooldraw.profile_of(b)['cotes']['famille'], 'boule')
        t = tslot()
        pts = tooldraw.profile_of(t)['points']
        self.assertEqual(pts[:3], [(5.0, 0.0), (5.0, 2.0), (2.0, 2.0)])          # tête 2 mm, col D3 = 4
        ch = model.CamTool(kind='conique', diameter=6.0, angle=90.0, geometry={'famille': 'chanfrein'})
        self.assertEqual(tooldraw.profile_of(ch)['cotes']['famille'], 'chanfrein')

    def test_own_profile_drawn(self):
        r = model.CamTool(kind='rayon', diameter=6.0, profile=[[2.0, 0.0], [2.5, 0.5], [3.0, 1.0]],
                          geometry={'D2': 6.0, 'L1': 30.0})
        pts = tooldraw.profile_of(r)['points']
        self.assertEqual(pts[0], (2.0, 0.0))
        self.assertEqual(pts[-1], (3.0, 30.0))                                    # la queue jusqu'à L1
        self.assertNotIn((2.5, 0.5), pts)                                        # (aligné : nettoyé)
        self.assertIn((3.0, 1.0), pts)
        f = model.CamTool(kind='fraise', diameter=6.0, profile=r.profile)      # passée en Cylindrique : ses cotes
        self.assertEqual(tooldraw.profile_of(f)['points'][0], (3.0, 0.0))

    def test_drill_point_simulated_and_prefs(self):
        from vectordrive.cam import simulate, toolprefs
        s = model.CamSetup(tools=[model.CamTool(id='d', kind='foret', diameter=3.0, angle=118.0)])
        tp = model.Toolpath(op_id='o', tool_id='d')
        got = simulate.sim_tool(s, tp, 0.05)
        self.assertEqual((got.kind, got.angle, got.diameter), ('conique', 118.0, 3.0))
        self.assertEqual(toolprefs.default_for('taraudage')['rules'][0]['value'], 'filetage')
        self.assertEqual(toolprefs.default_for('surfacage')['rules'][0]['value'], 'surfacage')

    def test_threading_and_surfacing_take_their_tools(self):
        """Taraudage et surfaçage d'office (palette, plaque de reprise) : la fraise à fileter (Thread, ou fraise de
        famille filetage) et le tourteau du document sont pris, pas une fraise de plus."""
        from types import SimpleNamespace
        from vectordrive.ui import cam_panel as CP
        P = CP.CamPanel
        self.assertEqual((CP.presets()['taraudage'][3], CP.presets()['surfacage'][3]), ('filetage', 'surfacage'))
        settings = SimpleNamespace(value=lambda _k, d=None: d)
        fake = SimpleNamespace(win=SimpleNamespace(settings=settings), library_tools=lambda: [])
        fake._copy_tool = P._copy_tool
        fake._tool_for = lambda *a, **k: P._tool_for(fake, *a, **k)
        cyl = model.CamTool(name='Cyl 3,2', kind='fraise', diameter=3.2)
        thr = model.CamTool(name='Thr', kind='filetage', diameter=3.0)
        face = model.CamTool(name='Tourteau 40', kind='surfacage', diameter=40.0)
        s = model.CamSetup(tools=[cyl, thr, face])
        self.assertIs(P._thread_mill(fake, s, 'M4'), thr, BEFORE)
        self.assertIs(P._tool_for(fake, s, 'filetage', smallest=True, op_kind='taraudage', create=False), thr)
        self.assertIs(P._tool_for(fake, s, 'surfacage', op_kind='surfacage', create=False), face)
        dat = model.CamTool.from_dict(dict(THREAD, diameter=3.0))              # fraise de famille « filetage »
        s = model.CamSetup(tools=[cyl, dat])
        self.assertIs(P._thread_mill(fake, s, 'M4'), dat)
        self.assertIs(P._tool_for(fake, s, 'fraise', create=False), cyl)        # une poche : pas la fraise à fileter
        s = model.CamSetup(tools=[cyl])                                         # aucune : une fraise, comme avant
        self.assertIs(P._tool_for(fake, s, 'filetage', smallest=True, create=False), cyl)
        self.assertEqual(len(s.tools), 1)


class Profiles(unittest.TestCase):

    def test_dxf_and_step_profiles(self):
        from vectordrive.cam import toolprofile
        d = tempfile.mkdtemp()
        for t in (tslot(), model.CamTool(name='R1', kind='rayon', diameter=6.0,
                                         geometry={'D1': 4.0, 'D2': 6.0, 'L1': 50.0, 'L2': 1.0, 'L3': 1.0, 'R': 1.0})):
            ref = tooldraw.profile_of(t)['points']
            out = tooldraw.write_drawings(t, d, t.name.replace(' ', '_'))
            for kind in ('dxf', 'step'):
                got = toolprofile.read(out[kind])
                self.assertEqual(len(got), len(ref), (t.name, kind, got))
                for (r0, h0), (r1, h1) in zip(ref, got):
                    self.assertAlmostEqual(r0, r1, delta=2e-3)
                    self.assertAlmostEqual(h0, h1, delta=2e-3)
        half = toolprofile.from_polylines([[(0, 0), (4, 0), (4, 1.3), (1.8, 1.3), (1.8, 6), (0, 6)]])
        self.assertEqual(half[:3], [[4.0, 0.0], [4.0, 1.3], [1.8, 1.3]])         # demi-profil, axe à gauche
        with self.assertRaises(toolprofile.ProfileError):
            toolprofile.read(os.path.join(d, 'outil.svg'))

    def test_constant_half_profile_and_axis_line(self):
        """Demi-profil à rayon constant (D1 = D2) : l'axe n'est pas mis au milieu (le rayon divisé par 2)."""
        import ezdxf
        from vectordrive.cam import toolprofile
        self.assertEqual(toolprofile.from_polylines([[(0, 0), (3, 0), (3, 40), (0, 40)]]), [[3.0, 0.0], [3.0, 40.0]])
        d = tempfile.mkdtemp()
        doc = ezdxf.new('R2010')
        doc.layers.add('AXE')
        msp = doc.modelspace()
        msp.add_lwpolyline([(10, 0), (13, 0), (13, 40), (10, 40)], close=True)    # loin de l'origine
        msp.add_line((10, -2), (10, 42), dxfattribs={'layer': 'AXE'})
        path = os.path.join(d, 'demi.dxf')
        doc.saveas(path)
        self.assertEqual(toolprofile.read(path), [[3.0, 0.0], [3.0, 40.0]])

    def test_step_centre_on_the_shank(self):
        """Partie coupante à dents impaires (encombrement décentré) : le centre est celui de la queue."""
        import numpy as np
        from vectordrive.cam import toolprofile
        from vectordrive.io import model3d
        out = tooldraw.write_drawings(tslot(), tempfile.mkdtemp(), 'tslot')
        T = model3d.from_step(out['step']).triangles
        tooth = np.array([[[5.0, 0.0, 0.2], [6.5, 0.0, 1.0], [5.0, 0.4, 1.8]]], dtype=float)   # une dent, d'un côté
        got = toolprofile.from_triangles(np.concatenate([T, tooth]))
        self.assertAlmostEqual(got[-1][0], 3.0, delta=2e-3)                       # la queue Ø6, pas décalée
        self.assertAlmostEqual(max(r for r, _h in got), 6.5, delta=2e-3)


class Sheet(unittest.TestCase):
    """La fiche de l'outil (Bibliothèque d'outils)."""

    def dialog(self, tools):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        p = pathlib.Path(tempfile.mkdtemp()) / 'tools.json'
        toollib.save(tools, p)
        dlg = ToolLibraryDialog(None, None, p)
        self.addCleanup(dlg.deleteLater)
        dlg.show()
        self.addCleanup(dlg.close)
        self.addCleanup(dlg.revert_form)                 # (une fiche laissée modifiée : la fermeture demanderait)
        return dlg, p

    def pick(self, dlg, name):
        t = next(x for x in dlg.mine if x.name == name)
        dlg.select(t)
        self.assertIs(dlg.current, t)
        return t

    def test_enter_saves_the_sheet_not_the_web_page(self):
        from vectordrive.ui import toollib_dialog as TD
        dlg, p = self.dialog([model.CamTool(name='F2', diameter=2.0, ref='R-2', vendor='DATRON')])
        self.pick(dlg, 'F2')
        name = dlg.w['name']
        name.setFocus()
        name.setText('F2 bis')
        with mock.patch.object(TD, 'QDesktopServices') as web:
            QTest.keyClick(name, Qt.Key.Key_Return)
            web.openUrl.assert_not_called()
        self.assertEqual([t.name for t in toollib.load(p)], ['F2 bis'], BEFORE)
        self.assertTrue(dlg.isVisible())

    def test_escape_reverts_then_closes(self):
        dlg, p = self.dialog([model.CamTool(name='F3', diameter=3.0)])
        self.pick(dlg, 'F3')
        dia = dlg.w['diameter']
        dia.setFocus()
        dia.setValue(4.5)
        QTest.keyClick(dia, Qt.Key.Key_Escape)
        self.assertTrue(dlg.isVisible())                                         # la saisie annulée, pas la fenêtre
        self.assertEqual(dia.value(), 3.0)
        self.assertEqual(toollib.load(p)[0].diameter, 3.0)
        QTest.keyClick(dia, Qt.Key.Key_Escape)
        self.assertFalse(dlg.isVisible())
        self.assertEqual(dlg.result(), QDialog.DialogCode.Rejected)

    def test_nature_fields_profile_and_correspondence(self):
        from vectordrive.cam import toolprofile
        thr = model.CamTool.from_dict(THREAD)
        dlg, p = self.dialog([thr, model.CamTool(name='T8', diameter=8.0)])
        self.pick(dlg, 'Thr M4-M5')
        self.assertEqual(dlg.w['kind'].currentData(), 'filetage')               # la famille : sa nature
        form, cotes = dlg.form_w.layout(), dlg.cotes_form
        self.assertTrue(cotes.isRowVisible(dlg.w['g_pas']))
        self.assertFalse(form.isRowVisible(dlg.w['tip']))
        self.assertTrue(form.isRowVisible(dlg.w['angle']))
        self.assertEqual(form.labelForField(dlg.w['angle']).text(), 'Angle du filet (°)')
        dlg.w['g_pas'].setValue(0.7)
        dlg.apply()
        got = next(t for t in toollib.load(p) if t.ref == '0068420A')
        self.assertEqual((got.kind, got.geometry['pas'], got.geometry['famille']), ('fraise', 0.7, 'filetage'))
        self.assertEqual(model.nature_of(got), 'filetage')                      # nature montrée, pas réécrite
        self.pick(dlg, 'T8')
        dlg.w['kind'].setCurrentIndex(dlg.w['kind'].findData('tslot'))
        self.assertTrue(cotes.isRowVisible(dlg.w['g_hauteur']))
        self.assertTrue(cotes.isRowVisible(dlg.w['profile']))
        self.assertFalse(cotes.isRowVisible(dlg.w['g_pas']))
        out = tooldraw.write_drawings(tslot(), tempfile.mkdtemp(), 'tslot')
        self.assertTrue(dlg.import_profile(out['step']))
        self.assertIn('Profil lu', dlg.info.text())
        self.assertFalse(dlg.import_profile(os.path.join(tempfile.mkdtemp(), 'rien.dxf')))
        self.assertIn('Profil illisible', dlg.info.text())
        dlg.apply()
        got = next(t for t in toollib.load(p) if t.name == 'T8')
        self.assertEqual(got.kind, 'tslot')
        self.assertEqual(got.profile, toolprofile.read(out['step']))
        dlg.w['kind'].setCurrentIndex(dlg.w['kind'].findData('foret'))
        self.assertEqual(dlg.w['angle'].value(), 118.0)                         # l'angle d'un foret proposé

    def test_tool_form_fields(self):
        from vectordrive.ui import cam_panel as CP
        d = CP.FieldsDialog(None, 'Outil', model.CamTool(name='Cyl', diameter=2.0))
        self.addCleanup(d.deleteLater)
        self.assertTrue(d.rows['tip'][1].isHidden())                            # cylindrique : ni pointe ni angle
        self.assertTrue(d.rows['angle'][1].isHidden())
        d.widgets['kind'].setCurrentIndex(d.widgets['kind'].findData('foret'))
        self.assertFalse(d.rows['angle'][1].isHidden())
        self.assertEqual(d.rows['angle'][0].text(), 'Angle de pointe (°)')
        self.assertEqual(d.widgets['angle'].value(), 118.0)                      # l'angle d'un foret proposé
        tool = model.CamTool.from_dict(THREAD)
        thr = CP.FieldsDialog(None, 'Outil', tool)
        self.addCleanup(thr.deleteLater)
        self.assertEqual(thr.widgets['kind'].currentData(), 'filetage')
        thr.apply()                                                              # OK sans rien changer
        self.assertEqual(tool.kind, 'fraise')                                    # (rapprochement des outils DATRON)
        thr.widgets['kind'].setCurrentIndex(thr.widgets['kind'].findData('tslot'))
        thr.apply()
        self.assertEqual(tool.kind, 'tslot')


if __name__ == '__main__':
    unittest.main()
