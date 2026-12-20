"""Round tau3 : relecture du round 1215 (process de TauDrive importés en process laser, demande du 01/12) — réimport
qui ne remplace que l'outil laissé tel que l'import l'a enregistré (retouchés et copies gardés, dit au bilan), aussi
par l'aperçu de l'import ; outils des modèles essayés dans le formulaire (outil passé avant, listes) ; numéro T de
0 à 999 ; message du T appelé pour plusieurs réglages ; textes.

Fichiers `.process.json` fabriqués d'après le format de TauDrive (`engrave/echange.py`), jamais de vrais fichiers."""
import json
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtau3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, toollib  # noqa: E402
from vectordrive.cam import templates as TPL  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
LAITON = {'name': 'Laiton poli', 'power_percent': 80.0, 'frequency_khz': 30.0, 'pulse_width_ns': 200,
          'speed_mm_min': 120000.0, 'passes': 1, 'hatch_mm': 0.5, 'tool_number': 2, 'folder': 'Laiton'}
NAME = 'TauDrive/Laiton / Laiton poli'


def write(folder, name, data) -> pathlib.Path:
    p = pathlib.Path(folder) / name
    p.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return p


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


class Reimport(Env):
    """Points 1 et 4 : un réimport ne remplace que l'outil auquel le modèle est lié, tel que l'import l'a enregistré."""

    def dialog(self):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(None, path=os.environ['VECTORDRIVE_TOOLS'])
        self.addCleanup(dlg.deleteLater)
        return dlg

    def first_import(self):
        dlg = self.dialog()
        self.path = write(self.dir, 'atelier.process.json', {'recipes': [LAITON]})
        dlg.import_file(str(self.path))
        return dlg

    def again(self, dlg, power=55.0):
        write(self.dir, 'atelier.process.json', {'recipes': [dict(LAITON, power_percent=power)]})
        dlg.import_file(str(self.path))
        return sorted((t for t in dlg.mine if t.kind == 'laser'), key=lambda t: t.power)

    def retouched_is_kept_and_said(self, retouch):
        dlg = self.first_import()
        mine = next(t for t in dlg.mine if t.kind == 'laser')
        retouch(mine)
        dlg.persist()
        lasers = self.again(dlg)
        self.assertIn(mine, lasers, 'avant : l’outil retouché supprimé sans le demander')
        self.assertEqual(len(lasers), 2)
        self.assertIn('retouché ou copié depuis l’import, gardé', dlg.info.text())
        self.assertIn(55.0, [t.power for t in lasers])                          # l'outil importé suit le fichier

    def test_retouched_power_is_kept_and_said(self):                    # (un essai par retouche : chacun son
        self.retouched_is_kept_and_said(lambda t: setattr(t, 'power', 70.0))   # setUp, l'environnement rétabli)

    def test_retouched_machines_is_kept_and_said(self):
        self.retouched_is_kept_and_said(lambda t: setattr(t, 'machines', ['datron_neo']))

    def test_copy_is_kept_and_the_unchanged_one_replaced(self):
        dlg = self.first_import()
        mine = next(t for t in dlg.mine if t.kind == 'laser')
        dlg.select(mine)
        dlg.duplicate()
        copy = next(t for t in dlg.mine if t.kind == 'laser' and t is not mine)
        self.assertEqual(copy.catalog.get('process_taudrive'), NAME)               # la copie garde la clé
        lasers = self.again(dlg)
        self.assertNotIn(mine, lasers)                                             # inchangé : remplacé
        self.assertIn(copy, lasers, 'avant : la copie supprimée')
        self.assertEqual(sorted(t.power for t in lasers), [55.0, 80.0])
        self.assertIn('1 outil(s) laser d’un import d’avant remplacé(s)', dlg.info.text())

    def test_unchanged_tool_moved_and_read_back_is_replaced_in_its_folder(self):
        dlg = self.first_import()
        mine = next(t for t in dlg.mine if t.kind == 'laser')
        toollib.set_folder([mine], 'Rangés')                                       # rangé ailleurs : pas un réglage
        dlg.persist()
        dlg = self.dialog()                                                        # Mes outils relu du disque
        lasers = self.again(dlg)
        self.assertEqual([(t.folder, t.power) for t in lasers], [('Rangés', 55.0)], 'avant : l’ancien gardé')
        self.assertNotIn('gardé', dlg.info.text())

    def test_preview_replaces_the_unchanged_tool(self):                        # point 4
        dlg = self.first_import()
        old = next(t for t in dlg.mine if t.kind == 'laser')
        write(self.dir, 'atelier.process.json', {'recipes': [dict(LAITON, power_percent=55.0)]})
        imp = dlg.import_preview(*toollib.import_files([str(self.path)]), exec_dialog=False)
        self.addCleanup(imp.deleteLater)
        new = next(iter(imp.tools.values()))
        self.assertNotIn(new.id, imp.dups, 'avant : vu comme un doublon, décoché')
        self.assertIn('Puissance 80 → 55 %', imp.updates[new.id])      # 17/12 : réglé autrement, proposé
        self.assertIn(new.id, imp.checked_ids())
        imp.replace_box.setChecked(True)
        dlg.add_chosen(imp.chosen(), imp.replacing(), imp.beside())
        lasers = [t for t in dlg.mine if t.kind == 'laser']
        self.assertEqual([t.power for t in lasers], [55.0], 'avant : les deux gardés')
        self.assertEqual([t for t in dlg.mine if t.kind == 'laser'], [old])   # 17/12 : il a pris les réglages
        self.assertEqual(TPL.user_templates(), {})                              # rtaup : plus de modèle

    def test_preview_keeps_a_retouched_tool(self):
        dlg = self.first_import()
        mine = next(t for t in dlg.mine if t.kind == 'laser')
        mine.power = 70.0
        dlg.persist()
        imp = dlg.import_preview(*toollib.import_files([str(self.path)]), exec_dialog=False)
        self.addCleanup(imp.deleteLater)
        self.assertIn('Puissance 70 → ', ''.join(imp.updates.values()))     # 15/12 : la différence est dite
        self.assertFalse(imp.replace_box.isChecked(), 'garder les deux, sauf choix')
        imp.set_checked(list(imp.tools), True)
        dlg.add_chosen(imp.chosen())
        self.assertIn(mine, dlg.mine)
        self.assertIn('retouché ou copié depuis l’import, gardé', dlg.info.text())


class Form(Env):
    """Point 2 : les outils des modèles essayés — l'outil passé avant choisi gardé, les listes nettoyées."""

    def run_form(self, check):
        from vectordrive.cam import tauprocess
        from vectordrive.ui.cam_panel import FieldsDialog
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            names = []
            for power in (30.0, 60.0):
                r = tauprocess.normalize(dict(LAITON, name=f'P{power:g}', power_percent=power, folder=''))
                t = tauprocess.tool_of(r)                               # rtaup : un modèle comme ceux de la 1.86.0
                tpl = TPL.single(model.Operation(kind='laser_gravure', tool_id=t.id, resolution=0.5), t,
                                 tauprocess.process_key(r), preset='laser_gravure')
                tpl['origine'] = TPL.TAUDRIVE
                TPL.save_user(tpl)
                names.append(tpl['name'])
            dlg = FieldsDialog(w.cam_panel, 'essai', model.Operation(kind='laser_gravure'), w.canvas.doc, [],
                               templates=names, preset='laser_gravure')
            self.addCleanup(dlg.deleteLater)
            check(dlg, names)
        finally:
            for t in w.docs:
                t.modified = False
            w.modified = False
            w.close()

    @staticmethod
    def refill(dlg):
        """Les listes « Outil » et « Outil passé avant » refaites (`_changed`, comme à un changement de parcours)."""
        for name in ('tool_id', 'ref_tool_id'):
            dlg.widgets[name].op_kind = ''
        dlg._changed()

    def test_tried_tool_chosen_as_previous_tool_is_kept(self):
        def check(dlg, names):
            dlg.load_template(names[0])
            first = dlg.new_tools[0]
            self.refill(dlg)
            ref = dlg.widgets['ref_tool_id']
            ref.setCurrentIndex(ref.findData(first.id))
            dlg.load_template(names[1])
            self.assertIn(first, dlg.new_tools, 'avant : retiré alors qu’il est l’outil passé avant')
            dlg.apply()
            self.assertEqual(dlg.obj.ref_tool_id, first.id)
            ids = {t.id for t in dlg.new_tools}
            self.assertIn(first.id, ids, 'avant : l’outil passé avant n’allait pas au dessin')
            self.assertIn(dlg.obj.tool_id, ids)
        self.run_form(check)

    def test_dropped_tool_leaves_both_lists(self):
        def check(dlg, names):
            dlg.load_template(names[0])
            first = dlg.new_tools[0]
            self.refill(dlg)
            self.assertIn(first, dlg.widgets['tool_id'].doc_tools)
            dlg.load_template(names[1])
            self.assertNotIn(first, dlg.new_tools)
            for name in ('tool_id', 'ref_tool_id'):
                w = dlg.widgets[name]
                self.assertNotIn(first.id, [t.id for t in w.doc_tools], f'avant : resté dans {name}.doc_tools')
                self.assertLess(w.findData(first.id), 0, name)
        self.run_form(check)


class Numbers(Env):
    def test_tool_number_up_to_999(self):                                       # point 3
        tools, notes = toollib.import_file(write(self.dir, 'n.process.json', {'recipes': [
            dict(LAITON, name='Mille', tool_number=1000), dict(LAITON, name='Max', tool_number=999)]}))
        self.assertEqual([t.number for t in tools], [1, 999], 'avant : T1000 gardé')
        self.assertTrue(any('valeur illisible' in n and 'tool_number' in n for n in notes))

    def test_shared_number_message_is_true_for_both_machines(self):           # point 5
        from vectordrive.cam import preflight, strategies
        from vectordrive.core import geom
        from vectordrive.core.document import Document, Shape
        doc = Document()
        doc.plate = None
        doc.add(Shape(path=geom.Path([geom.rect(0, 0, 4, 2)]), tool=0))
        a = model.CamTool(name='A', kind='laser', diameter=0.03, number=2, power=50.0, frequency=80.0)
        b = model.CamTool(name='B', kind='laser', diameter=0.03, number=2, power=80.0, frequency=80.0)
        s = model.CamSetup(tools=[a, b], operations=[model.Operation(kind='laser', tool_id=a.id),
                                                     model.Operation(kind='laser', tool_id=b.id)])
        r = preflight.inspect(doc, s, [strategies.compute(doc, s, o) for o in s.operations])
        text = next(t for _lv, t in r.notes if 'L’entrée n° 2 du magasin laser est appelée pour 2' in t)
        self.assertNotIn('appliquera ce que porte son magasin', text, 'avant : vrai d’une seule sorte de machine')
        self.assertIn('viennent de cette entrée ou du programme', text)        # 15/12 : le texte d'un laser


class Texts(unittest.TestCase):
    def test_sources(self):                                                     # point 6
        lib = (ROOT / 'vectordrive' / 'ui' / 'toollib_dialog.py').read_text(encoding='utf-8')
        panel = (ROOT / 'vectordrive' / 'ui' / 'cam_panel.py').read_text(encoding='utf-8')
        self.assertNotIn('dbt =pathlib', lib)
        for text in (lib, panel):
            self.assertNotIn('(02/12)', text)


if __name__ == '__main__':
    unittest.main()
