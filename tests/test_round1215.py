"""Round tau2 : relecture du round 1213 (demande du 01/12, « Tau import possible des process exportés de TauDrive qui
ne sont plus considérés comme des fraises mais des process Laser ») — numéro T et règle des lasers réservés aux
modèles de TauDrive, outils des modèles essayés dans le formulaire, pas de hachure, écart du trait, valeurs géantes,
listes nommées .process.json, réimport, textes.

Fichiers `.process.json` fabriqués d'après le format de TauDrive (`engrave/echange.py`), jamais de vrais fichiers."""
import json
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtau2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, toollib  # noqa: E402
from vectordrive.cam import templates as TPL  # noqa: E402

LAITON = {'name': 'Laiton poli', 'power_percent': 80.0, 'frequency_khz': 30.0, 'pulse_width_ns': 200,
          'speed_mm_min': 120000.0, 'passes': 1, 'hatch_mm': 0.5, 'tool_number': 2, 'folder': 'Laiton'}


def write(folder, name, data) -> pathlib.Path:
    p = pathlib.Path(folder) / name
    p.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return p


def laser(power, number=1, **kw) -> model.CamTool:
    return model.CamTool(name='Laser', kind='laser', diameter=0.03, number=number, power=power, frequency=80.0, **kw)


def square_doc():
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Shape
    d = Document()
    d.plate = None
    d.add(Shape(path=geom.Path([geom.rect(0, 0, 4, 2)]), tool=0))
    return d


class Env(unittest.TestCase):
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

    def notes(self, data, name='x.process.json'):
        return toollib.import_file(write(self.dir, name, data))


class Numbers(Env):
    """Point 1 : la règle des lasers et le numéro T, pour les seuls modèles de TauDrive."""

    def apply(self, tpl, *drawing):
        s = model.CamSetup(tools=list(drawing))
        s, _r = TPL.apply(s, tpl)
        return s, {t.id: t for t in s.tools}

    def test_user_laser_template_takes_the_drawing_laser_of_its_settings(self):
        mine = laser(60.0)
        tpl = TPL.single(model.Operation(kind='laser', tool_id=mine.id), mine, 'Mon laser', preset='laser')
        s, tools = self.apply(tpl, laser(50.0))
        self.assertEqual(len(s.tools), 2, '15/12 : jamais l’homonyme réglé autrement')
        self.assertEqual(tools[s.operations[0].tool_id].power, 60.0)        # la puissance du modèle
        s, tools = self.apply(tpl, laser(60.0))
        self.assertEqual(len(s.tools), 1, 'mêmes réglages : le laser du dessin')

    def test_taudrive_template_keeps_its_number_and_preflight_accepts_it(self):
        from vectordrive.cam import preflight, strategies
        for origin in ('TauDrive', 'taudrive'):                                   # 'taudrive' : écrit par 1.70.0
            t = laser(80.0, number=2)
            tpl = TPL.single(model.Operation(kind='laser', tool_id=t.id), t, 'Laiton', preset='laser')
            tpl['origine'] = origin
            s, tools = self.apply(tpl, laser(50.0, number=2))
            got = tools[s.operations[0].tool_id]
            self.assertEqual((len(s.tools), got.number, got.power), (2, 2, 80.0), 'avant : renuméroté T3')
        doc = square_doc()
        s.operations.insert(0, model.Operation(kind='laser', tool_id=s.tools[0].id))
        tps = [strategies.compute(doc, s, o) for o in s.operations]
        r = preflight.inspect(doc, s, tps)
        levels = {lv for lv, text in r.notes if 'n° 2 du magasin laser est appelée' in text}
        self.assertEqual(levels, {preflight.ATTENTION})                          # dit, sans bloquer
        self.assertFalse(r.blocking())

    def test_origin_constant(self):
        tools, _n = self.notes({'recipes': [LAITON]})                 # rtaup : plus de modèle, l'outil seul
        self.assertEqual(tools[0].catalog['origine'], TPL.TAUDRIVE, 'avant : « taudrive » et « TauDrive »')
        self.assertTrue(model.from_taudrive(tools[0]))


class Reading(Env):
    def test_hatch_pitch_finer_than_vd_or_the_form(self):                  # point 3
        _t, notes = self.notes({'recipes': [dict(LAITON, name='Fin', hatch_mm=0.002),
                                            dict(LAITON, name='Arrondi', hatch_mm=0.0125)]})
        text = '\n'.join(notes)
        self.assertNotIn('pas de hachure', text)                        # rtaup : les hachures sont ignorées

    def test_line_step_zero_takes_taudrive_default(self):                  # point 4
        from vectordrive.cam import tauprocess
        r = tauprocess.normalize(dict(LAITON, hatch_mm=0.0, treatment={'frame': 'none', 'line_width_mm': 0.2,
                                                                     'line_step_mm': 0.0}))
        self.assertNotIn('treatment', r)                                # rtaup : le traitement est ignoré
        self.assertEqual(r['inconnus'], [])

    def test_giant_integer_is_an_unreadable_value(self):                   # point 5
        tools, notes = self.notes('{"recipes": [{"name": "G", "power_percent": 1%s}]}' % ('0' * 400))
        self.assertEqual([t.power for t in tools], [100.0], 'avant : OverflowError')
        self.assertTrue(any('valeur illisible' in n and 'power_percent' in n for n in notes))

    def test_named_list_without_signs_and_non_dict_entries(self):          # point 6
        tools, notes = self.notes([{'name': 'X', 'passes': 2}, 3, 'texte'])
        self.assertEqual([(t.kind, t.name, t.power) for t in tools], [('laser', 'Laser — X', 100.0)],
                         'avant : refusé (« ne contient pas de process »)')
        text = '\n'.join(notes)
        self.assertIn('entrée n° 2', text)
        self.assertIn('entrée n° 3', text)
        self.assertIn('pas un process, ignorée', text)
        tools2, _n = self.notes({'recipes': [{'name': 'Y'}, None]})
        self.assertEqual(len(tools2), 1)
        plain = toollib.import_file(write(self.dir, 'liste.json', [{'name': 'F1', 'diameter': 1.0}]))[0]
        self.assertEqual([t.kind for t in plain], ['fraise'])                      # sans le nom : des outils

    def test_texts(self):                                                  # point 8
        from vectordrive.cam import tauprocess
        self.assertFalse(hasattr(tauprocess, 'import_file'))
        self.assertFalse(hasattr(tauprocess, 'describe'))               # rtaup : plus de description de modèle
        _t, notes = self.notes({'recipes': [LAITON, 'x']})
        self.assertNotIn('une process', '\n'.join(notes))


class Library(Env):
    def dialog(self):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(None, path=os.environ['VECTORDRIVE_TOOLS'])
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_giant_integer_does_not_break_the_dialog(self):                # point 5
        from unittest import mock
        dlg = self.dialog()
        p = write(self.dir, 'g.process.json', '{"recipes": [{"name": "G", "tool_number": 9%s}]}' % ('9' * 400))
        with mock.patch('vectordrive.ui.toollib_dialog.QMessageBox.warning') as warn:
            self.assertEqual(dlg.import_file(str(p)), 1)
        warn.assert_not_called()

    def test_direct_reimport_updates_instead_of_duplicating(self):        # point 7
        dlg = self.dialog()
        p = write(self.dir, 'atelier.process.json', {'recipes': [LAITON]})
        dlg.import_file(str(p))
        dlg.mine.append(model.CamTool(name='Fraise à moi', diameter=2.0, folder='atelier'))
        write(self.dir, 'atelier.process.json', {'recipes': [dict(LAITON, power_percent=55.0)]})
        dlg.import_file(str(p))
        lasers = [t for t in dlg.mine if t.kind == 'laser']
        self.assertEqual([(t.folder, t.power) for t in lasers], [('atelier/Laiton', 55.0)], 'avant : « atelier (2) »')
        self.assertIn('Fraise à moi', [t.name for t in dlg.mine])                   # les autres outils restent
        self.assertEqual(TPL.user_templates(), {})                      # rtaup : plus de modèle d'opération


class Form(Env):
    """Point 2 : les modèles essayés dans « Modèle » n'ajoutent que l'outil du modèle retenu."""

    def test_only_the_kept_template_tool_goes_to_the_drawing(self):
        from vectordrive.cam import tauprocess
        from vectordrive.ui.cam_panel import FieldsDialog
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            names = []
            for power in (30.0, 60.0, 90.0):
                r = tauprocess.normalize(dict(LAITON, name=f'P{power:g}', power_percent=power, folder=''))
                t = tauprocess.tool_of(r)                               # rtaup : un modèle comme ceux de la 1.86.0
                tpl = TPL.single(model.Operation(kind='laser_gravure', tool_id=t.id, resolution=0.5), t,
                                 tauprocess.process_key(r), preset='laser_gravure')
                tpl['origine'] = TPL.TAUDRIVE
                TPL.save_user(tpl)
                names.append(tpl['name'])
            p = w.cam_panel
            dlg = FieldsDialog(p, 'essai', model.Operation(kind='laser_gravure'), w.canvas.doc, [],
                               templates=names, preset='laser_gravure')
            self.addCleanup(dlg.deleteLater)
            for n in names:
                self.assertTrue(dlg.load_template(n))
            box = dlg.widgets['tool_id']
            listed = [box.itemData(i) for i in range(box.count())]
            self.assertEqual(len(dlg.new_tools), 1, 'avant : un laser par modèle essayé')
            self.assertEqual(dlg.new_tools[0].power, 90.0)
            self.assertEqual(sum(1 for t in dlg.new_tools if t.id in listed), 1)
            dlg.load_template(names[0])
            box.setCurrentIndex(box.findData(dlg.new_tools[0].id))
            dlg.apply()
            self.assertEqual([t.power for t in dlg.new_tools], [30.0])
            self.assertEqual(dlg.obj.tool_id, dlg.new_tools[0].id)
        finally:
            for t in w.docs:
                t.modified = False
            w.modified = False
            w.close()


if __name__ == '__main__':
    unittest.main()
