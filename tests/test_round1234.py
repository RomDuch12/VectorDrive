"""Round rtaup3 : relecture du round 1233 (demande du 01/12 : « Process laser : uniquement couple F-T, vitesses,
+ form laser déjà en place retirer le reste ») — outil de la 1.86.0 sans modèle jamais remplacé, borne de
l'impulsion des process (65535 ns), puissance et fréquence importées sans arrondi, avance d'un modèle de la 1.86.0,
notes comme la zone de texte les écrit.

Fichiers `.process.json` fabriqués d'après le format de TauDrive (`engrave/echange.py`), jamais de vrais fichiers."""
import json
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtaup3.ini'))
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
ORPHAN = ('outil d’un import d’avant dont le modèle n’existe plus : gardé à côté, à supprimer à la main s’il ne '
          'sert plus')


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


class Orphan(Env):
    """Point 1 : un outil de la 1.86.0 dont le modèle n'existe plus n'est jamais remplacé."""

    def reimport(self):
        toollib.save([legacy_tool()], os.environ['VECTORDRIVE_TOOLS'])
        dlg = self.dialog()
        dlg.import_file(str(self.process(power_percent=55.0)))
        return dlg, [t for t in dlg.mine if t.kind == 'laser']

    def test_deleted_template_keeps_the_tool(self):
        from vectordrive.cam import tauprocess
        dlg, lasers = self.reimport()                                   # Mes modèles vide : modèle supprimé
        self.assertEqual(sorted(t.power for t in lasers), [55.0, 80.0], 'avant : remplacé (« resté tel quel »)')
        self.assertIn(f'« Laser — Laiton poli » (atelier) : {ORPHAN}', dlg.info.text())
        self.assertNotIn('retouché ou copié', dlg.info.text())
        old = next(t for t in lasers if t.power == 80.0)
        self.assertTrue(tauprocess.orphan(old, {}))
        self.assertFalse(tauprocess.unchanged(old, {}))

    def test_unreadable_template_keeps_the_tool(self):
        folder = pathlib.Path(os.environ['VECTORDRIVE_CAM_TEMPLATES'])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'Laiton poli.json').write_text('{ illisible', encoding='utf-8')   # sauté par Mes modèles
        dlg, lasers = self.reimport()
        self.assertEqual(len(lasers), 2, 'avant : remplacé')
        self.assertIn(ORPHAN, dlg.info.text())


class Pulse(Env):
    """Point 2 : la borne des process de TauDrive, 65535 ns."""

    def test_long_pulse_trimmed_and_said(self):
        tools, notes = toollib.import_file(self.process(pulse_width_ns=70000))
        self.assertEqual(tools[0].pulse, 65535, 'avant : remplacée par 100 ns')
        self.assertIn('« Laiton poli » : impulsion de 70000 ns rognée à 65535 ns', '\n'.join(notes))
        self.assertEqual(toollib.import_file(self.process(pulse_width_ns=3000))[0][0].pulse, 3000)

    def test_huge_pulse_read_back_does_not_break_the_sheet(self):
        from vectordrive.ui import tool_sheet as TS
        t = model.CamTool.from_dict({'name': 'L', 'kind': 'laser', 'diameter': 0.03, 'pulse': 10 ** 12})
        self.assertEqual(t.pulse, 65535, 'avant : 10¹² gardé, QSpinBox.setValue lève')
        sheet = TS.ToolSheet(None)
        self.addCleanup(sheet.deleteLater)
        sheet.show_tool(t, TS.DOC)
        self.assertEqual(sheet.w['pulse'].value(), 65535)


class Rounding(Env):
    """Point 3 : puissance et fréquence telles quelles ; l'avance brute d'un modèle de la 1.86.0 vaut l'avance
    arrondie du laser réimporté."""

    def test_values_and_186_template(self):
        tools, _n = toollib.import_file(self.process(power_percent=33.33333, frequency_khz=123.45678,
                                                     speed_mm_min=1666.6666667))
        t = tools[0]
        self.assertEqual((t.power, t.frequency), (33.33333, 123.45678), 'avant : arrondies à 3 décimales')
        self.assertEqual(t.feed, 1666.667)
        old = legacy_tool(power=33.33333, frequency=123.45678, feed=1666.6666667)
        tpl = TPL.single(model.Operation(kind='laser_gravure', tool_id=old.id, resolution=0.02), old, NAME,
                         preset='laser_gravure')
        tpl['origine'] = 'TauDrive'
        s, _r = TPL.apply(model.CamSetup(tools=[t]), tpl)
        self.assertEqual(len(s.tools), 1, 'avant : un second laser T2 (avance 1666.66667 contre 1666.667)')
        far = model.CamTool.from_dict(dict(t.to_dict(), id=model.new_id(), feed=1666.7))
        self.assertFalse(TPL._same_laser(t, far))


class Notes(Env):
    """Point 4 : les notes comme `QPlainTextEdit.toPlainText()` les rend."""

    def test_notes_like_the_text_box(self):
        from vectordrive.cam import tauprocess
        p = self.process(comment='coupon A ligne 2 ligne 3\r\nfin')
        tools, _n = toollib.import_file(p)
        self.assertEqual(tools[0].notes, 'coupon A\nligne 2\nligne 3\nfin', 'avant : espace insécable, U+2028')
        dlg = self.dialog()
        dlg.import_file(str(p))
        (mine,) = dlg.mine
        dlg.select(mine)
        dlg.apply()                                                     # « Enregistrer la fiche », rien de changé
        self.assertEqual(mine.notes, 'coupon A\nligne 2\nligne 3\nfin')
        self.assertTrue(tauprocess.unchanged(mine))


if __name__ == '__main__':
    unittest.main()
