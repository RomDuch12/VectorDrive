"""Round rtaup2 : relecture du round 1230 (demande du 01/12 : « Process laser : uniquement couple F-T, vitesses,
+ form laser déjà en place retirer le reste ») — modèles de la 1.86.0 et lasers réimportés, outil de la 1.86.0 sans
modèle, impulsion écrite en chaîne, borne unique de l'impulsion, outils de l'utilisateur dans le formulaire
d'opération, outil importé normalisé comme la fiche l'écrirait.

Fichiers `.process.json` fabriqués d'après le format de TauDrive (`engrave/echange.py`), jamais de vrais fichiers."""
import json
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtaup2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, toollib  # noqa: E402
from vectordrive.cam import templates as TPL  # noqa: E402

LAITON = {'name': 'Laiton poli', 'power_percent': 80.0, 'frequency_khz': 200.0, 'pulse_width_ns': 60,
          'speed_mm_min': 120000.0, 'tool_number': 2, 'folder': 'Laiton', 'comment': 'coupon'}
NAME = 'TauDrive/Laiton / Laiton poli'
KEYS = ('VECTORDRIVE_CAM_TEMPLATES', 'VECTORDRIVE_TOOLS')


def write(folder, name, data) -> pathlib.Path:
    p = pathlib.Path(folder) / name
    p.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return p


def legacy_tool(**kw) -> model.CamTool:
    """Un outil tel que la 1.86.0 l'importait : sans impulsion, lié à son modèle."""
    d = dict(name='Laser — Laiton poli', kind='laser', diameter=0.03, number=2, power=80.0, frequency=200.0,
             feed=120000.0, spindle=0.0, cut_length=0.0, notes='coupon', folder='atelier',
             catalog={'origine': 'TauDrive', 'modele_fao': NAME})
    d.update(kw)
    return model.CamTool(**d)


def legacy_template(tool) -> dict:
    tpl = TPL.single(model.Operation(kind='laser_gravure', tool_id=tool.id, resolution=0.02), tool, NAME,
                     preset='laser_gravure')
    tpl.update({'origine': 'TauDrive', 'dossier': 'TauDrive/Laiton'})
    return tpl


class Env(unittest.TestCase):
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

    def dialog(self):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(None, path=os.environ['VECTORDRIVE_TOOLS'])
        self.addCleanup(dlg.deleteLater)
        return dlg

    def process(self, **kw):
        return write(self.dir, 'atelier.process.json', {'recipes': [dict(LAITON, **kw)]})


class Point1(Env):
    """Un modèle de la 1.86.0 (son laser sans impulsion) retrouve le laser réimporté du même process."""

    def test_186_template_takes_the_reimported_laser(self):
        from vectordrive.cam import preflight, strategies
        from vectordrive.core import geom
        from vectordrive.core.document import Document, Shape
        tools, _n = toollib.import_file(self.process())
        s = model.CamSetup(tools=list(tools))
        s, _r = TPL.apply(s, legacy_template(legacy_tool()))
        self.assertEqual(len(s.tools), 1, 'avant : un second laser T2 ajouté (impulsion 0 contre 60)')
        self.assertEqual(s.operations[0].tool_id, tools[0].id)
        doc = Document()
        doc.plate = None
        doc.add(Shape(path=geom.Path([geom.rect(0, 0, 4, 2)]), tool=0))
        s.operations.insert(0, model.Operation(kind='laser', tool_id=tools[0].id))
        r = preflight.inspect(doc, s, [strategies.compute(doc, s, o) for o in s.operations])
        self.assertFalse([t for _lv, t in r.notes if 'T2 est appelé' in t])
        other = model.CamTool.from_dict(dict(tools[0].to_dict(), id=model.new_id(), pulse=30))
        self.assertFalse(TPL._same_laser(tools[0], other))              # deux impulsions : comparées


class Point2(Env):
    """Un outil de la 1.86.0 dont le modèle a été supprimé."""

    def reimport(self, old):
        toollib.save([old], os.environ['VECTORDRIVE_TOOLS'])            # Mes modèles vide : modèle supprimé
        dlg = self.dialog()
        dlg.import_file(str(self.process(power_percent=55.0)))
        return dlg, [t for t in dlg.mine if t.kind == 'laser']

    def test_unchanged_tool_is_replaced_retouched_kept(self):
        dlg, lasers = self.reimport(legacy_tool())                      # rtaup3 : jamais remplacé, gardé et dit
        self.assertEqual(sorted((t.power, t.pulse) for t in lasers), [(55.0, 60), (80.0, 0)])
        self.assertIn('dont le modèle n’existe plus : gardé à côté', dlg.info.text())
        self.assertNotIn('retouché ou copié', dlg.info.text())
        old = legacy_tool(catalog={'origine': 'TauDrive', 'modele_fao': NAME, 'prix': 12.5})   # prix saisi
        dlg, lasers = self.reimport(old)                                # (Mes outils réécrit : l'outil seul)
        self.assertEqual(sorted(t.power for t in lasers), [55.0, 80.0])
        self.assertIn('dont le modèle n’existe plus : gardé à côté', dlg.info.text())
        dlg, lasers = self.reimport(legacy_tool(machines=['datron_neo']))
        self.assertEqual(len(lasers), 2)


class Point3(Env):
    """Une impulsion écrite en chaîne dans tools.json ne vide pas les listes."""

    def test_pulse_written_as_text(self):
        path = os.environ['VECTORDRIVE_TOOLS']
        pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
        good = dict(model.CamTool(name='L1', kind='laser', diameter=0.03, frequency=200.0).to_dict(), pulse='60')
        bad = dict(model.CamTool(name='L2', kind='laser', diameter=0.03).to_dict(), pulse='beaucoup')
        pathlib.Path(path).write_text(json.dumps([good, bad], ensure_ascii=False), encoding='utf-8')
        a, b = toollib.load(path)
        self.assertEqual((a.pulse, b.pulse), (60, 0))
        self.assertEqual(model.couple(a), '200-60')
        for t in (a, b):
            toollib.specs(t)
            toollib.summary(t)
        odd = model.CamTool(name='L3', kind='laser', diameter=0.03, power='80', frequency='200', pulse='60')
        self.assertEqual(model.couple(odd), '200-60', 'avant : TypeError, la liste des outils vide')
        self.assertIn('80 %', toollib.summary(odd))


class Point4(Env):
    def test_one_bound_for_the_pulse(self):
        from vectordrive.ui import tool_sheet as TS
        from vectordrive.ui.cam_panel import FieldsDialog
        from vectordrive.ui.main_window import MainWindow
        self.assertEqual(model.PULSE_MAX_NS, 65535)                     # rtaup3 : la borne des process
        sheet = TS.ToolSheet(None)
        self.addCleanup(sheet.deleteLater)
        w = MainWindow()
        try:
            dlg = FieldsDialog(w.cam_panel, 'Outil', model.CamTool(name='L', kind='laser', diameter=0.03))
            self.addCleanup(dlg.deleteLater)
            self.assertEqual((dlg.widgets['pulse'].maximum(), sheet.w['pulse'].maximum()), (65535, 65535),
                             'avant : 9999 et 99999')
        finally:
            for d in w.docs:
                d.modified = False
            w.modified = False
            w.close()
        tools, notes = toollib.import_file(self.process(pulse_width_ns=70000))
        self.assertEqual(tools[0].pulse, 65535)                                 # rtaup3 : rognée, et dit
        self.assertTrue(any('rognée à 65535 ns' in n for n in notes))


class Point5(Env):
    """Formulaire d'opération : un laser choisi à nouveau reprend sa copie du dessin, seulement aux mêmes réglages (son
    T gardé sinon) : le formulaire montre ce que le programme écrira (15/12)."""

    def test_from_library(self):
        from vectordrive.ui.cam_panel import FieldsDialog
        from vectordrive.ui.main_window import MainWindow
        mine = model.CamTool(name='Mon laser', kind='laser', diameter=0.05, number=1, power=50.0, frequency=20.0)
        copy = model.CamTool.from_dict(dict(mine.to_dict(), id=model.new_id(), power=70.0))   # retouché au dessin
        tools, _n = toollib.import_file(self.process())
        tau = tools[0]
        in_doc = model.CamTool.from_dict(dict(tau.to_dict(), id=model.new_id(), power=40.0))  # autre process, T2
        w = MainWindow()
        try:
            dlg = FieldsDialog(w.cam_panel, None, model.Operation(kind='laser'), w.canvas.doc, [copy, in_doc],
                               library=[mine, tau], preset='laser')
            self.addCleanup(dlg.deleteLater)
            fresh = dlg._from_library('lib:' + mine.id)                     # 70 % au dessin, 50 % choisis : 50 %
            self.assertEqual([t.power for t in dlg.new_tools if t.id == fresh], [50.0])
            self.assertEqual(dlg._from_library('lib:' + mine.id), fresh, 'une seule copie à ces réglages')
            copy.power = 50.0
            dlg.new_tools.clear()
            self.assertEqual(dlg._from_library('lib:' + mine.id), copy.id)
            got = dlg._from_library('lib:' + tau.id)
            self.assertNotEqual(got, in_doc.id)
            added = next(t for t in dlg.new_tools if t.id == got)
            self.assertEqual((added.number, added.power), (2, 80.0))
        finally:
            for d in w.docs:
                d.modified = False
            w.modified = False
            w.close()


class Normalized(Env):
    """L'outil importé est écrit comme la fiche l'écrirait : enregistrée sans changement, elle ne le rend pas
    « retouché »."""

    def test_saved_card_is_still_unchanged(self):
        from vectordrive.cam import tauprocess
        p = self.process(name=' Poli ', comment='ligne 1\r\nligne 2', speed_mm_min=1234.56789, folder='')
        tools, _n = toollib.import_file(p)
        t = tools[0]
        self.assertEqual((t.name, t.notes, t.feed), ('Laser — Poli', 'ligne 1\nligne 2', 1234.568))
        dlg = self.dialog()
        dlg.import_file(str(p))
        (mine,) = dlg.mine
        dlg.select(mine)
        dlg.apply()                                                     # « Enregistrer la fiche », rien de changé
        self.assertTrue(tauprocess.unchanged(mine), 'avant : vu retouché (commentaire, vitesse arrondie)')
        dlg.import_file(str(p))
        self.assertNotIn('gardé', dlg.info.text())
        self.assertEqual(len([x for x in dlg.mine if x.kind == 'laser']), 1)


if __name__ == '__main__':
    unittest.main()
