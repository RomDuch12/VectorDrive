"""Round rtaup (demande du 01/12) : « Process laser : uniquement couple F-T, vitesses, + form laser déjà en place
retirer le reste » — un process de TauDrive importé est un outil laser seul : T, puissance, couple F-T (fréquence et
durée d'impulsion, champ neuf de l'outil), vitesse ; plus de modèle d'opération ni de liste « sans équivalent ».

Fichiers `.process.json` fabriqués d'après le format de TauDrive (`engrave/echange.py`), jamais de vrais fichiers."""
import json
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtaup.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, toollib  # noqa: E402
from vectordrive.cam import templates as TPL  # noqa: E402

BEFORE = 'avant : pas de durée d’impulsion sur l’outil laser'
LAITON = {'name': 'Laiton poli', 'power_percent': 80.0, 'frequency_khz': 200.0, 'pulse_width_ns': 60,
          'speed_mm_min': 120000.0, 'passes': 3, 'hatch_mm': 0.02, 'hatch_angle_deg': 45.0, 'wobble': 'circle',
          'wobble_amp_mm': 0.1, 'depth_mode': 'step', 'depth_step_mm': 0.005, 'link_paths': True,
          'treatment': {'name': 'Relief', 'frame': 'rect', 'margin_mm': 1.0, 'line_width_mm': 0.0},
          'tool_number': 2, 'folder': 'Laiton', 'comment': 'coupon du 14/03', 'futur': 7}
NAME = 'TauDrive/Laiton / Laiton poli'
KEYS = ('VECTORDRIVE_CAM_TEMPLATES', 'VECTORDRIVE_TOOLS')


def write(folder, name, data) -> pathlib.Path:
    p = pathlib.Path(folder) / name
    p.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return p


class Env(unittest.TestCase):
    """Modèles FAO et Mes outils dans des dossiers jetables."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._env = {k: os.environ.get(k) for k in KEYS}
        os.environ['VECTORDRIVE_CAM_TEMPLATES'] = os.path.join(self.dir, 'modeles_fao')
        os.environ['VECTORDRIVE_TOOLS'] = os.path.join(self.dir, 'outils', 'tools.json')
        self.addCleanup(self.restore)

    def restore(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def dialog(self, *args):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(*(args or (None,)), path=os.environ['VECTORDRIVE_TOOLS'])
        self.addCleanup(dlg.deleteLater)
        return dlg

    def process(self, *recipes, name='atelier.process.json'):
        return write(self.dir, name, {'ecrit': '2026-12-01 07:00', 'poste': 'POSTE-ESSAI',
                                      'recipes': [dict(r) for r in recipes or (LAITON,)]})


class Pulse(Env):
    """La durée d'impulsion : un champ de l'outil, enregistré et relu ; un fichier d'avant se relit sans erreur."""

    def test_pulse_saved_and_read_back(self):
        t = model.CamTool(name='Laser', kind='laser', diameter=0.03, power=80.0, frequency=200.0, pulse=60)
        self.assertEqual(model.CamTool.from_dict(t.to_dict()).pulse, 60)
        path = os.environ['VECTORDRIVE_TOOLS']
        toollib.save([t], path)
        (back,) = toollib.load(path)
        self.assertEqual((back.pulse, back.frequency), (60, 200.0))

    def test_old_file_without_pulse(self):
        path = pathlib.Path(self.dir) / 'ancien.json'
        old = model.CamTool(name='Laser', kind='laser', diameter=0.05, power=50.0, frequency=20.0)
        d = old.to_dict()
        d.pop('pulse', None)                                     # outil enregistré avant ce round
        path.write_text(json.dumps([d], ensure_ascii=False), encoding='utf-8')
        (back,) = toollib.load(path)
        self.assertEqual((back.kind, back.power), ('laser', 50.0))
        self.assertEqual(back.pulse, 0, BEFORE)
        self.assertEqual(model.couple(back), '')                 # non réglée : pas de couple


class Import(Env):
    def test_one_laser_tool_per_process_and_no_template(self):
        tools, notes = toollib.import_file(self.process())
        (t,) = tools
        self.assertEqual((t.kind, t.number, t.power, t.frequency, t.feed, t.notes),
                         ('laser', 2, 80.0, 200.0, 120000.0, 'coupon du 14/03'))
        self.assertEqual(t.pulse, 60, BEFORE)
        self.assertEqual(notes, ['1 process laser TauDrive (poste POSTE-ESSAI, écrit le 2026-12-01 07:00) : 1 '
                                 'outil(s) laser (T, puissance, couple F-T, vitesse) ; l’opération se règle dans le '
                                 'formulaire laser', 'champs que VectorDrive n’emploie pas, rendus tels quels à '
                                 'l’export : futur'],
                         'avant : « sans équivalent » et un modèle d’opération par process')
        dlg = self.dialog()
        self.assertEqual(dlg.import_file(str(self.process())), 1)
        self.assertEqual(TPL.user_templates(), {}, 'avant : Mes modèles › TauDrive')
        (mine,) = dlg.mine
        self.assertEqual((mine.pulse, mine.catalog.get('process_taudrive')), (60, NAME))
        self.assertNotIn('modele_fao', mine.catalog)
        text = dlg.info.text()
        self.assertNotIn('sans équivalent', text)
        self.assertNotIn('modèle', text)

    def test_three_file_forms_still_read(self):
        from vectordrive.cam import tauprocess
        old = write(self.dir, 'anciens.json', [dict(LAITON, name='Liste')])          # liste sans en-tête
        recettes = write(self.dir, 'recettes.json', {'recipes': [dict(LAITON, name='Poste')]})
        got = [toollib.import_file(p)[0][0] for p in (self.process(), old, recettes)]
        self.assertEqual([t.pulse for t in got], [60, 60, 60], BEFORE)
        with self.assertRaises(tauprocess.ProcessError):
            toollib.import_file(write(self.dir, 'x.process.json', {'presets': []}))

    def test_reimport_keeps_the_card_and_replaces_the_unchanged_tool(self):
        dlg = self.dialog()
        p = self.process()
        dlg.import_file(str(p))
        (first,) = dlg.mine
        write(self.dir, p.name, {'recipes': [dict(LAITON, pulse_width_ns=30)]})
        dlg.import_file(str(p))
        (again,) = dlg.mine
        self.assertIsNot(again, first)
        self.assertEqual((again.pulse, again.folder), (30, 'atelier/Laiton'), BEFORE)
        again.catalog['prix'] = '12,50 €'                        # fiche remplie depuis : gardée au réimport
        dlg.persist()
        dlg.import_file(str(p))
        self.assertIn(again, dlg.mine)
        self.assertEqual(again.catalog['prix'], '12,50 €')
        self.assertIn('retouché ou copié depuis l’import, gardé', dlg.info.text())


class Legacy(Env):
    """Les modèles et les outils qu'a enregistrés la 1.86.0 : lisibles, pas effacés, l'outil resté tel quel mis à
    jour par un réimport."""

    def test_186_template_kept_and_its_unchanged_tool_replaced(self):
        old = model.CamTool(name='Laser — Laiton poli', kind='laser', diameter=0.03, number=2, power=80.0,
                            frequency=200.0, feed=120000.0, spindle=0.0, cut_length=0.0, folder='atelier',
                            catalog={'origine': 'TauDrive', 'modele_fao': NAME})
        tpl = TPL.single(model.Operation(kind='laser_gravure', tool_id=old.id, resolution=0.02), old, NAME,
                         preset='laser_gravure')
        tpl.update({'origine': 'TauDrive', 'dossier': 'TauDrive/Laiton'})
        TPL.save_user(tpl)
        toollib.save([old], os.environ['VECTORDRIVE_TOOLS'])
        dlg = self.dialog()
        dlg.import_file(str(self.process()))
        lasers = [t for t in dlg.mine if t.kind == 'laser']
        self.assertEqual([(t.pulse, t.folder) for t in lasers], [(60, 'atelier/Laiton')], BEFORE)
        self.assertNotIn('gardé', dlg.info.text())
        self.assertEqual(sorted(TPL.user_templates()), [NAME])   # le modèle de la 1.86.0 reste, lisible
        self.assertIn(NAME, TPL.all_templates())


class Numbers(Env):
    """Le T d'un laser importé est gardé quand on l'emploie (l'entrée du magasin de la machine)."""

    def test_copied_laser_keeps_its_number(self):
        from vectordrive.ui.cam_panel import CamPanel
        tools, _n = toollib.import_file(self.process())
        s = model.CamSetup(tools=[model.CamTool(name='Fraise', diameter=2.0, number=2)])
        c = CamPanel._copy_tool(s, tools[0])
        self.assertEqual((c.number, c.pulse), (2, 60), BEFORE)
        plain = model.CamTool(name='Laser à moi', kind='laser', diameter=0.05, number=2, power=50.0, pulse=60)
        got = CamPanel._copy_tool(s, plain)                # 15/12 : tout laser garde son entrée du magasin
        self.assertEqual((got.number, model.auto_entry(got)), (2, False))
        other = model.CamTool.from_dict(dict(plain.to_dict(), pulse=100))   # 17/12 : même entrée, autre durée
        got = CamPanel._copy_tool(s, other)
        self.assertEqual((got.number, model.auto_entry(got)), (3, True))
        plain.number = 0                                   # pas d'entrée : un numéro d'office, et c'est dit
        got = CamPanel._copy_tool(s, plain)
        self.assertEqual((got.number, model.auto_entry(got)), (4, True))
        self.assertTrue(model.keeps_number(c))
        self.assertFalse(model.keeps_number(plain))

    def test_template_from_an_imported_laser_keeps_its_number(self):
        tools, _n = toollib.import_file(self.process())
        t = tools[0]
        tpl = TPL.single(model.Operation(kind='laser', tool_id=t.id), t, 'Mon marquage', preset='laser')
        other = model.CamTool(name='Laser — Inox', kind='laser', diameter=0.03, number=2, power=30.0,
                              frequency=200.0, pulse=60, catalog={'origine': 'TauDrive'})
        s, _r = TPL.apply(model.CamSetup(tools=[other]), tpl)
        got = next(x for x in s.tools if x.id == s.operations[0].tool_id)
        self.assertEqual((len(s.tools), got.number, got.power, got.pulse), (2, 2, 80.0, 60), BEFORE)


class Display(Env):
    """Le couple F-T dans la liste et la bulle de l'outil, l'impulsion dans le formulaire et la fiche."""

    def laser(self):
        return model.CamTool(name='Laser — Laiton poli', kind='laser', diameter=0.03, number=2, power=80.0,
                             frequency=200.0, pulse=60, feed=120000.0)

    def test_couple_in_list_and_tooltip(self):
        t = self.laser()
        self.assertEqual(model.couple(t), '200-60', BEFORE)
        self.assertIn('F-T 200-60', toollib.specs(t))
        tip = toollib.summary(t)
        self.assertIn('impulsion 60 ns (couple F-T 200-60)', tip)
        self.assertIn('L’impulsion n’est pas écrite dans le programme', tip)
        self.assertNotIn('F-T', toollib.specs(model.CamTool(name='Fraise', diameter=2.0)))

    def test_pulse_in_the_tool_sheet(self):
        from vectordrive.ui import tool_sheet as TS
        sheet = TS.ToolSheet(None)
        self.addCleanup(sheet.deleteLater)
        self.assertIn('pulse', sheet.w, BEFORE)
        self.assertIn('magasin', sheet.w['pulse'].toolTip())
        t = self.laser()
        sheet.show_tool(t, TS.DOC)
        self.assertEqual(sheet.w['pulse'].value(), 60)
        sheet.w['pulse'].setValue(30)
        self.assertEqual(sheet.read_into(t), ['pulse'])
        self.assertEqual(t.pulse, 30)

    def test_pulse_in_the_tool_form(self):
        from vectordrive.ui.cam_panel import FieldsDialog
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            t = self.laser()
            dlg = FieldsDialog(w.cam_panel, 'Outil', t)
            self.addCleanup(dlg.deleteLater)
            box = dlg.widgets.get('pulse')
            self.assertIsNotNone(box, BEFORE)
            self.assertEqual(box.value(), 60)
            self.assertIn('pas écrite dans les programmes', box.toolTip())
            self.assertFalse(box.isHidden())                     # un laser : montré
            box.setValue(45)
            dlg.apply()
            self.assertEqual(t.pulse, 45)
            fraise = FieldsDialog(w.cam_panel, 'Outil', model.CamTool(name='Fraise', diameter=2.0))
            self.addCleanup(fraise.deleteLater)
            self.assertTrue(fraise.widgets['pulse'].isHidden())  # une fraise : masqué
        finally:
            for d in w.docs:
                d.modified = False
            w.modified = False
            w.close()


if __name__ == '__main__':
    unittest.main()
