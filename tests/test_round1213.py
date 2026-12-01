"""Round tau (demande du 01/12) : « Tau import possible des process exportés de TauDrive qui ne sont plus considérés
comme des fraises mais des process Laser : ils contiennent tout ce que doit contenir le formulaire de calcul de
trajectoire; ».

Fichiers `.process.json` fabriqués d'après le format de TauDrive (`engrave/echange.py` : en-tête et `recipes`, ou
liste seule), jamais de vrais fichiers du poste."""
import json
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtau.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, toollib  # noqa: E402

BEFORE = 'avant : un process de TauDrive était lu comme une fraise, ou pas du tout'
#: une process complète, comme TauDrive l'écrit (`recipe_to_dict`) ; plus un champ d'une version future
LAITON = {'name': 'Laiton poli', 'power_percent': 80.0, 'frequency_khz': 30.0, 'pulse_width_ns': 200,
          'speed_mm_min': 120000.0, 'passes': 3, 'hatch_mm': 0.02, 'hatch_angle_deg': 45.0,
          'hatch_angle_step_deg': 90.0, 'hatch_cross': True, 'hatch_inset_mm': 0.015, 'link_paths': True,
          'fill_style': 'hatch', 'wobble': 'circle', 'wobble_amp_mm': 0.1, 'wobble_pitch_mm': 0.05,
          'tool_number': 2, 'depth_mode': 'step', 'depth_step_mm': 0.005, 'depth_total_mm': 0.0,
          'treatment': {'name': 'Relief simple', 'frame': 'rect', 'margin_mm': 1.0, 'offset_mm': 0.0,
                        'line_width_mm': 0.0, 'line_step_mm': 0.05},
          'folder': 'Laiton', 'comment': '2 mm de laiton poli, coupon du 14/03', 'futur': 7}
#: une process de marquage (sans hachure), champs manquants : ceux de TauDrive d'office
REPERAGE = {'name': 'Repérage', 'power_percent': 20.0, 'frequency_khz': 170.0, 'pulse_width_ns': 20,
            'speed_mm_min': 60000.0, 'tool_number': 5,
            'treatment': {'name': 'Trait', 'frame': 'none', 'margin_mm': 0.0, 'offset_mm': 0.0,
                          'line_width_mm': 0.2, 'line_step_mm': 0.04}}


def process_file(folder, name='atelier.process.json', recipes=(LAITON, REPERAGE), head=True) -> pathlib.Path:
    p = pathlib.Path(folder) / name
    data = {'ecrit': '2026-12-01 09:30', 'poste': 'POSTE-ESSAI', 'programme': 'TauDrive',
            'recipes': [dict(r) for r in recipes]} if head else [dict(r) for r in recipes]
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    return p


class Env(unittest.TestCase):
    """Modèles FAO et Mes outils dans des dossiers jetables."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._env = {k: os.environ.get(k) for k in ('VECTORDRIVE_CAM_TEMPLATES', 'VECTORDRIVE_TOOLS')}
        os.environ['VECTORDRIVE_CAM_TEMPLATES'] = os.path.join(self.dir, 'modeles_fao')
        os.environ['VECTORDRIVE_TOOLS'] = os.path.join(self.dir, 'outils', 'tools.json')
        self.addCleanup(self.restore)

    def restore(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def user_templates(self):
        from vectordrive.cam import templates as TPL
        return TPL.user_templates()


class Reading(Env):
    def test_process_file_gives_laser_tools_not_cutters(self):
        tools, notes = toollib.import_file(process_file(self.dir))
        self.assertEqual([t.kind for t in tools], ['laser', 'laser'], BEFORE)               # aucune fraise
        a, b = tools
        self.assertEqual((a.name, a.power, a.frequency, a.feed, a.number, a.diameter, a.spindle),
                         ('Laser — Laiton poli', 80.0, 30.0, 120000.0, 2, 0.03, 0.0))
        self.assertEqual(a.notes, '2 mm de laiton poli, coupon du 14/03')
        self.assertEqual((b.power, b.frequency, b.feed, b.number), (20.0, 170.0, 60000.0, 5))
        text = '\n'.join(notes)
        self.assertIn('2 process laser TauDrive (poste POSTE-ESSAI, écrit le 2026-12-01 09:30)', text)
        self.assertIn('durée d’impulsion 200 ns', text)                                     # sans équivalent : dits
        self.assertIn('descente entre passes (5 µm par passe)', text)
        self.assertIn('tracés enchaînés', text)
        self.assertIn('cadre rect, marge 1 mm', text)
        self.assertIn('champ inconnu « futur »', text)
        mark = next(x for x in notes if x.startswith('« Repérage »'))
        self.assertIn('durée d’impulsion 20 ns', mark)
        self.assertNotIn('descente', mark)                                                  # un passage : sans effet
        self.assertNotIn('épaisseur', mark)                                                 # reprise au marquage
        self.assertEqual(self.user_templates(), {})                     # rien d'enregistré à la lecture (aperçu)

    def test_list_without_header_and_bad_values(self):
        bad = dict(REPERAGE, name='Abîmée', power_percent='fort', passes=2.5, wobble='spirale')
        tools, notes = toollib.import_file(process_file(self.dir, 'anciens.json', (bad,), head=False))
        self.assertEqual([(t.kind, t.power) for t in tools], [('laser', 100.0)], BEFORE)   # défaut de TauDrive
        text = '\n'.join(notes)
        for k in ('power_percent', 'passes', 'wobble'):
            self.assertIn(f'valeur illisible remplacée par celle d’origine : {k}', text)

    def test_wrong_content_and_ordinary_libraries(self):
        p = pathlib.Path(self.dir) / 'codes.process.json'
        p.write_text(json.dumps({'ecrit': '', 'presets': [{'name': 'DM'}]}), encoding='utf-8')
        with self.assertRaises(ValueError) as cm:
            toollib.import_file(p)
        self.assertIn('préréglages de code', str(cm.exception), BEFORE)
        self.assertIn('Process laser TauDrive (*.process.json)', toollib.IMPORT_FILTER)
        lib = pathlib.Path(self.dir) / 'mes_outils.json'                                      # bibliothèque ordinaire
        toollib.save([model.CamTool(name='Fraise Ø2', diameter=2.0, number=4),
                      model.CamTool(name='Con 30', kind='conique', diameter=3.0, angle=30.0, tip=0.1)], lib)
        tools, notes = toollib.import_file(lib)
        self.assertEqual([(t.name, t.kind) for t in tools], [('Fraise Ø2', 'fraise'), ('Con 30', 'conique')])
        self.assertEqual(notes, [])
        plain = pathlib.Path(self.dir) / 'liste.json'                                         # liste d'outils simple
        plain.write_text(json.dumps([{'name': 'F1', 'diameter': 1.0}]), encoding='utf-8')
        self.assertEqual([t.kind for t in toollib.import_file(plain)[0]], ['fraise'])

    def test_laser_template_does_not_take_another_laser_of_same_number(self):
        from vectordrive.cam import templates as TPL
        s = model.CamSetup()
        tpls = []
        for power in (30.0, 90.0):
            t = model.CamTool(name='Laser', kind='laser', diameter=0.03, number=1, power=power, frequency=80.0)
            tpls.append(TPL.single(model.Operation(kind='laser', tool_id=t.id), t, f'P{power:g}', preset='laser'))
            tpls[-1]['origine'] = 'TauDrive'                                 # tau2 : modèles de TauDrive seulement
        for tpl in tpls:
            s, _r = TPL.apply(s, tpl)
        got = {t.id: t.power for t in s.tools}
        self.assertEqual([got[o.tool_id] for o in s.operations], [30.0, 90.0],
                         'avant : le second modèle reprenait le laser T1 du premier (puissance 30 %)')


class Library(Env):
    def dialog(self):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(None, path=os.environ['VECTORDRIVE_TOOLS'])
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_import_creates_laser_tool_and_linked_operation_template(self):
        dlg = self.dialog()
        self.assertEqual(dlg.import_file(str(process_file(self.dir))), 2)
        self.assertEqual(sorted(t.kind for t in dlg.mine), ['laser', 'laser'], BEFORE)
        tpls = self.user_templates()
        self.assertEqual(sorted(tpls), ['TauDrive / Repérage', 'TauDrive/Laiton / Laiton poli'])
        tpl = tpls['TauDrive/Laiton / Laiton poli']
        self.assertEqual((tpl['preset'], tpl['dossier'], tpl['origine']), ('laser_gravure', 'TauDrive/Laiton',
                                                                            'TauDrive'))
        op = model.Operation.from_dict(tpl['operations'][0])
        self.assertEqual((op.kind, op.name, op.laser_passes, op.resolution, op.hatch_angle, op.hatch_step,
                          op.hatch_cross, op.hatch_inset, op.finish, op.wobble, op.wobble_amplitude,
                          op.wobble_pitch),
                         ('laser_gravure', 'Laiton poli', 3, 0.02, 45.0, 90.0, True, 0.015, True, 'circle', 0.1, 0.05))
        (td,) = tpl['tools']
        mine = next(t for t in dlg.mine if t.name == 'Laser — Laiton poli')
        self.assertEqual((td['kind'], td['power'], td['frequency'], td['feed'], td['number']),
                         ('laser', 80.0, 30.0, 120000.0, 2))
        self.assertEqual((op.tool_id, td['id']), (mine.id, mine.id))                      # lié à son outil
        self.assertEqual(mine.catalog.get('modele_fao'), 'TauDrive/Laiton / Laiton poli')
        self.assertNotIn('process_taudrive', mine.catalog)
        self.assertEqual(tpl['process_taudrive'], LAITON)                                  # gardé tel quel
        self.assertIn('2 mm de laiton poli', tpl['description'])
        self.assertIn('durée d’impulsion 200 ns', tpl['description'])
        self.assertTrue(any('descente entre passes' in x for x in tpl['sans_equivalent']))
        mark = self.user_templates()['TauDrive / Repérage']
        self.assertEqual(mark['preset'], 'laser')
        op2 = model.Operation.from_dict(mark['operations'][0])
        self.assertEqual((op2.kind, op2.laser_passes, op2.line_width, op2.line_step), ('laser', 1, 0.2, 0.04))
        on_disk = {t.name: t for t in toollib.load(os.environ['VECTORDRIVE_TOOLS'])}
        self.assertEqual(on_disk['Laser — Repérage'].kind, 'laser')
        self.assertIn('modèle(s) d’opération laser', dlg.info.text())

    def test_folder_named_without_compound_suffix(self):
        src = pathlib.Path(self.dir) / 'source'
        src.mkdir()
        f = process_file(src)
        toollib.save([model.CamTool(name='Fraise Ø2', diameter=2.0)], src / 'mes_outils.json')
        self.assertEqual(sorted(toollib.import_files([f, src / 'mes_outils.json'])[0]), ['atelier', 'mes_outils'],
                         'avant : « atelier.process »')
        self.assertEqual(sorted(toollib.import_tree(src)[0]), ['atelier', 'mes_outils'])
        dlg = self.dialog()
        dlg.import_file(str(f))
        self.assertEqual({t.folder for t in dlg.mine}, {'atelier'})

    def test_preview_then_import_and_ordinary_file_without_template(self):
        dlg = self.dialog()
        lib = pathlib.Path(self.dir) / 'mes_outils.json'
        toollib.save([model.CamTool(name='Fraise Ø2', diameter=2.0, number=4)], lib)
        self.assertEqual(dlg.import_file(str(lib)), 1)
        self.assertEqual(self.user_templates(), {})                                          # comme avant
        box = dlg.import_preview(*toollib.import_files([process_file(self.dir)]), exec_dialog=False)
        self.addCleanup(box.deleteLater)
        self.assertEqual(dlg.add_chosen(box.chosen()), 2)
        self.assertEqual(len(self.user_templates()), 2, BEFORE)
        self.assertIn('sans équivalent : durée d’impulsion 200 ns', dlg.info.text())


class Form(Env):
    def setUp(self):
        super().setUp()
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        self.addCleanup(self.close)

    def close(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()

    def test_process_chosen_in_the_laser_operation_form(self):
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        w, p = self.w, self.w.cam_panel
        light = dict(LAITON, hatch_mm=0.5, wobble_pitch_mm=0.5)    # calculé à la création : pas et wobble larges
        other = dict(light, name='Laiton mat', power_percent=40.0, folder='')     # même T2, autre réglage
        dlg = ToolLibraryDialog(w, p, path=os.environ['VECTORDRIVE_TOOLS'])
        self.addCleanup(dlg.deleteLater)
        dlg.import_file(str(process_file(self.dir, recipes=(light, other))))
        names = p.templates_for('laser_gravure')
        self.assertIn('TauDrive/Laiton / Laiton poli', names, BEFORE)
        self.assertIn('TauDrive / Laiton mat', names)
        sh = Shape(path=geom.Path([geom.rect(0, 0, 20, 10)]), tool=0)
        w.canvas.doc.add(sh)
        w.canvas.select([sh])
        ops = [p.new_operation('laser_gravure', exec_dialog=False, template=n)
               for n in ('TauDrive/Laiton / Laiton poli', 'TauDrive / Laiton mat')]
        tools = {t.id: t for t in p.setup().tools}
        self.assertEqual([(o.kind, o.resolution, o.hatch_angle, o.laser_passes, o.wobble) for o in ops],
                         [('laser_gravure', 0.5, 45.0, 3, 'circle')] * 2)
        self.assertEqual([(tools[o.tool_id].kind, tools[o.tool_id].power) for o in ops],
                         [('laser', 80.0), ('laser', 40.0)])                               # chacun son laser


if __name__ == '__main__':
    unittest.main()
