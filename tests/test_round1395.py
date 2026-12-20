"""Round rfraise (décision du 17/12 : « pour les fraises outil à part et affiche la valeur d'usinage, idem laser »).
Avant : « Fraise A » Ø 2 de Mes outils à 200 mm/min, 24 000 tr/min, passe 0,1, choisie dans un dessin qui a déjà une
« Fraise A » Ø 2 à 1000 / 10 000 / 0,5 — le formulaire montrait 200 / 24 000 / 0,1, le parcours prenait l'outil du
dessin. Maintenant : un outil à part du dessin, sous un numéro libre dit avant OK ; le programme écrit ce que montre
le formulaire. Même chose pour la fraise d'un modèle d'opération.

Outils et dessins fabriqués par l'essai."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfraise.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, strategies as S, templates as TPL  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

BEFORE = 'avant : le formulaire montrait les réglages de Mes outils, le parcours prenait ceux du dessin'


def mill(**kw):
    d = dict(name='Fraise A', kind='fraise', diameter=2.0, number=1, feed=1000.0, spindle=10000.0, step_down=0.5,
             plunge=300.0, cut_length=10.0)
    d.update(kw)
    return model.CamTool(**d)


def program(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None):
    """Post d'essai : outil, broche et avance de chaque parcours, puis les profondeurs atteintes."""
    from vectordrive.cam.post import PostResult
    lines = []
    for tp in toolpaths:
        tool = next(t for t in setup.tools if t.id == tp.tool_id)
        op = next(o for o in setup.operations if o.id == tp.op_id)
        lines.append(f'T{tool.number} S{(op.spindle or tool.spindle):g} F{model.op_feed(op, tool):g}')
        lines.append('Z ' + ' '.join(sorted({f'{m.z:.3f}' for m in tp.moves if m.kind != 'rapid' and m.z < 0})))
    return PostResult('\n'.join(lines) + '\n', [], '.nc')


def plain(text: str) -> str:
    return text.replace(' ', '').replace('\xa0', '').replace(' ', '').replace(',', '.')


class Env(unittest.TestCase):
    """Modèles FAO et Mes outils dans des dossiers jetables."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        old = {k: os.environ.get(k) for k in ('VECTORDRIVE_CAM_TEMPLATES', 'VECTORDRIVE_TOOLS')}
        os.environ['VECTORDRIVE_CAM_TEMPLATES'] = os.path.join(self.dir, 'modeles_fao')
        os.environ['VECTORDRIVE_TOOLS'] = os.path.join(self.dir, 'outils', 'tools.json')
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in old.items()])


class Templates(Env):
    """Modèles d'opération : la fraise du modèle réglée autrement qu'un homonyme du dessin y est ajoutée à part."""

    def tpl(self, tool):
        op = model.Operation(name='Détourage', kind='contour', tool_id=tool.id, depth=0.5)
        return TPL.single(op, tool, 'Modèle F')

    def test_namesake_set_otherwise_is_added_apart(self):
        s = model.CamSetup(tools=[mill()])
        got, report = TPL.apply(s, self.tpl(mill(feed=200.0, spindle=24000.0, step_down=0.1)))
        self.assertEqual(len(got.tools), 2, BEFORE)
        new = got.tools[1]
        self.assertEqual((new.number, new.feed, new.spindle, new.step_down), (2, 200.0, 24000.0, 0.1))
        self.assertEqual(got.operations[0].tool_id, new.id)
        self.assertIn('outil ajouté : T2 Fraise A', report)

    def test_each_setting_counts(self):
        for k, v in (('feed', 200.0), ('spindle', 24000.0), ('step_down', 0.1), ('plunge', 50.0), ('ramp_feed', 80.0),
                     ('finish_feed', 400.0), ('stepover', 0.6)):
            s = model.CamSetup(tools=[mill()])
            got, _r = TPL.apply(s, self.tpl(mill(**{k: v})))
            self.assertEqual([getattr(t, k) for t in got.tools], [getattr(mill(), k), v], k)

    def test_same_settings_or_same_tool_reused(self):
        doc = mill()
        for want in (mill(), mill(notes='autre note', number=1),
                     model.CamTool.from_dict(dict(doc.to_dict(), feed=200.0))):    # même identifiant : le même outil
            s = model.CamSetup(tools=[doc])
            got, _r = TPL.apply(s, self.tpl(want))
            self.assertEqual([t.id for t in got.tools], [doc.id])
            self.assertEqual(got.operations[0].tool_id, doc.id)

    def test_differences_without_effect_make_no_copy(self):
        """Relecture : rampe à 0 = plongée, finition à 0 = avance, pointe et angle d'une fraise droite : sans effet."""
        for doc, want in ((mill(), mill(ramp_feed=300.0)), (mill(), mill(finish_feed=1000.0)),
                          (mill(), mill(tip=0.2, angle=60.0)), (mill(kind='boule'), mill(kind='boule', angle=30.0))):
            s = model.CamSetup(tools=[doc])
            got, _r = TPL.apply(s, self.tpl(want))
            self.assertEqual([t.id for t in got.tools], [doc.id], want)
        cone = dict(kind='conique', angle=60.0, tip=0.2)
        for k, v in (('angle', 30.0), ('tip', 0.1), ('ramp_feed', 80.0), ('finish_feed', 400.0)):
            s = model.CamSetup(tools=[mill(**cone)])
            got, _r = TPL.apply(s, self.tpl(mill(**dict(cone, **{k: v}))))
            self.assertEqual(len(got.tools), 2, k)

    def test_other_name_and_lasers_unchanged(self):
        s = model.CamSetup(tools=[mill(name='Fraise B')])         # même T, autre nom : comme avant
        got, _r = TPL.apply(s, self.tpl(mill(feed=200.0)))
        self.assertEqual(len(got.tools), 1)
        laser = model.CamTool(name='Laser A', kind='laser', diameter=0.05, number=4, power=80.0, frequency=200.0,
                              pulse=60, feed=12000.0)
        self.assertTrue(TPL.same_settings(laser, model.CamTool.from_dict(dict(laser.to_dict(), feed=1.0))))
        self.assertEqual(TPL.setting_changes(laser, mill()), [])


class Form(Env):
    """Le formulaire d'opération : Mes outils et modèles."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.saved()
        cls.w.close()

    @classmethod
    def saved(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False

    def setUp(self):
        super().setUp()
        self.w.new_document()
        self.addCleanup(self.close)
        self.p = self.w.cam_panel
        self.doc_tool = mill()
        self.setup = self.p.setup()
        self.setup.tools.append(self.doc_tool)
        self.shape = Shape(path=geom.Path([geom.rect(0, 0, 20, 10)]), tool=0)
        self.p.doc.add(self.shape)
        self.lib = mill(feed=200.0, spindle=24000.0, step_down=0.1)

    def close(self):
        self.saved()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)

    def form(self, op, **kw):
        from vectordrive.ui.cam_panel import FieldsDialog
        dlg = FieldsDialog(self.p, 'Opération', op, doc=self.p.doc, tools=self.setup.tools, **kw)
        import shiboken6
        self.addCleanup(lambda: dlg.deleteLater() if shiboken6.isValid(dlg) else None)
        return dlg

    def op(self):
        o = model.Operation(name='Détourage', kind='contour', tool_id=self.doc_tool.id, depth=0.5,
                            items=[self.shape.id])
        self.setup.operations.append(o)
        return o

    def choose(self, dlg, tool, lib=False):
        box = dlg.widgets['tool_id']
        box.setCurrentIndex(box.findData(('lib:' if lib else '') + tool.id))

    def shown(self, dlg) -> dict:
        return {k: plain(dlg.widgets[k].specialValueText()) for k in ('feed', 'spindle', 'step_down')}

    def written(self, dlg, o) -> str:
        """OK, puis le programme de l'opération."""
        from tests import _posts
        from vectordrive.cam import post
        dlg.apply()
        self.setup.tools.extend(dlg.new_tools)
        with _posts.registered('essai_rfraise', program):
            return post.run('essai_rfraise', [S.compute(self.p.doc, self.setup, o)], self.setup).text

    def test_library_mill_set_otherwise_is_apart_and_written_as_shown(self):
        o = self.op()
        dlg = self.form(o, library=[self.lib])
        self.choose(dlg, self.lib, lib=True)
        self.assertEqual(self.shown(dlg), {'feed': '200', 'spindle': '24000', 'step_down': '0.1mm'})
        note = plain(dlg.twin_note.text())                       # dit avant OK : à part, sous un numéro libre
        self.assertFalse(dlg.twin_note.isHidden())
        for part in ('àpart', 'enT2', 'avance1000→200mm/min', 'broche10000→24000tr/min', 'passeenZ0.5→0.1mm'):
            self.assertIn(part, note)
        text = self.written(dlg, o)
        self.assertNotEqual(o.tool_id, self.doc_tool.id, BEFORE)
        (got,) = [t for t in self.setup.tools if t.id == o.tool_id]
        self.assertEqual((got.number, got.feed, got.spindle, got.step_down), (2, 200.0, 24000.0, 0.1))
        self.assertEqual((self.doc_tool.feed, self.doc_tool.spindle, self.doc_tool.number), (1000.0, 10000.0, 1))
        self.assertIn('T2 S24000 F200\n', text)
        self.assertIn('Z -0.100 -0.200 -0.300 -0.400 -0.500', text)        # passe de 0,1 : cinq niveaux

    def test_sketch_counts_the_passes_of_the_chosen_tool(self):
        """Le schéma de la coupe : passe à 0, celle de l'outil choisi — cinq passes de 0,1, une de 0,5."""
        from unittest import mock
        from vectordrive.ui import cam_panel as CP
        seen = []

        class Said(str):
            def format(self, *a):
                seen.append((str(self), a))
                return str.format(self, *a)

        o = self.op()
        dlg = self.form(o, library=[self.lib])
        dlg.illustration.resize(300, 400)
        for tool, lib, n in ((self.lib, True, 5), (self.doc_tool, False, 1)):
            self.choose(dlg, tool, lib)
            seen.clear()
            with mock.patch.object(CP, 'tr', lambda s, *a: Said(s)):
                dlg.illustration.grab()
            self.assertIn(('Profondeur {0} mm — {1} passe(s)', ('0.5', n)), seen, 'avant : une passe montrée')

    def test_sketch_passes_as_the_computation_for_each_kind(self):
        """Relecture : la passe de l'outil seulement pour les natures qui descendent par passes égales."""
        from unittest import mock
        from vectordrive.ui import cam_panel as CP
        seen = []

        class Said(str):
            def format(self, *a):
                seen.append(a)
                return str.format(self, *a)

        for kind, tk, n in (('contour', 'fraise', 5), ('gravure', 'conique', 5), ('poche', 'fraise', 5),
                            ('percage', 'foret', 1), ('vinyle', 'couteau', 1), ('chanfrein', 'conique', 1),
                            ('percage_fraise', 'fraise', 1), ('taraudage', 'filetage', 1),
                            ('texte_machine', 'fraise', 1)):
            t = model.CamTool(name='T ' + kind, kind=tk, diameter=2.0, tip=0.2, angle=60.0, number=1, step_down=0.2)
            o = model.Operation(name=kind, kind=kind, tool_id=t.id, depth=1.0, items=[self.shape.id])
            from vectordrive.ui.cam_panel import FieldsDialog
            dlg = FieldsDialog(self.p, None, o, self.p.doc, [t])
            self.addCleanup(dlg.deleteLater)
            dlg.illustration.resize(300, 400)
            seen.clear()
            with mock.patch.object(CP, 'tr', lambda s, *a: Said(s)):
                dlg.illustration.grab()
            self.assertIn(('1', n), seen, kind)

    def last_values_from_another_drawing(self):
        """Les dernières valeurs du parcours « decoupe », d'un autre dessin dont la Fraise A est à 200 / 24 000 / 0,1."""
        other = mill(feed=200.0, spindle=24000.0, step_down=0.1)
        self.p.remember('decoupe', model.Operation(name='Détourage', kind='contour', tool_id=other.id, depth=0.5),
                        model.CamSetup(tools=[other]))
        self.p.save(self.setup)

    def new_op(self, pick, answer=1):
        from unittest import mock
        from vectordrive.ui import cam_panel as CP
        notes = []

        def run(dlg):
            notes.append(plain(dlg.twin_note.text()) if hasattr(dlg, 'twin_note') else '')
            pick(dlg)
            return answer
        self.w.canvas.selection = [self.shape]                   # la forme à usiner (sans elle : rien d'ajouté)
        with mock.patch.object(CP.FieldsDialog, 'exec', run):
            return self.p.new_operation('decoupe'), notes

    def tools_of_the_drawing(self):
        return [(t.number, t.feed) for t in self.p.setup().tools]

    def test_last_values_copy_is_said_and_only_kept_if_chosen(self):
        self.last_values_from_another_drawing()
        o, notes = self.new_op(lambda dlg: None)                 # la copie gardée : dite avant OK
        self.assertEqual(self.tools_of_the_drawing(), [(1, 1000.0), (2, 200.0)])
        self.assertIn('celledumodèlerejointledessinàpart.enT2', notes[0])
        self.w.new_document()                                    # un autre dessin : son outil choisi au formulaire
        self.shape = Shape(path=geom.Path([geom.rect(0, 0, 20, 10)]), tool=0)
        self.p.doc.add(self.shape)
        self.setup = self.p.setup()
        self.setup.tools.append(self.doc_tool)
        self.p.save(self.setup)
        o, _n = self.new_op(lambda dlg: self.choose(dlg, self.doc_tool))
        self.assertEqual((o.tool_id, self.tools_of_the_drawing()), (self.doc_tool.id, [(1, 1000.0)]),
                         'la copie des dernières valeurs restait au dessin sans servir')
        o, _n = self.new_op(lambda dlg: None, answer=0)          # annulé : rien
        self.assertEqual((o, self.tools_of_the_drawing()), (None, [(1, 1000.0)]))

    def test_same_settings_take_the_drawing_tool(self):
        o = self.op()
        twin = mill(notes='de Mes outils')
        dlg = self.form(o, library=[twin])
        self.choose(dlg, twin, lib=True)
        self.assertTrue(getattr(dlg, 'twin_note', None) is None or dlg.twin_note.isHidden())    # (rien à dire)
        text = self.written(dlg, o)
        self.assertEqual((o.tool_id, dlg.new_tools), (self.doc_tool.id, []))   # pas de doublon
        self.assertIn('T1 S10000 F1000\n', text)

    def test_drawing_tool_unchanged_program(self):
        """Un dessin existant : l'outil du dessin, rien d'ajouté, le même programme."""
        o = self.op()
        dlg = self.form(o)
        self.assertEqual(self.shown(dlg), {'feed': '1000', 'spindle': '10000', 'step_down': '0.5mm'})
        self.assertTrue(getattr(dlg, 'twin_note', None) is None or dlg.twin_note.isHidden())    # (rien à dire)
        text = self.written(dlg, o)
        self.assertEqual((o.tool_id, len(self.setup.tools)), (self.doc_tool.id, 1))
        self.assertEqual(text, 'T1 S10000 F1000\nZ -0.500\n')

    def test_template_mill_set_otherwise_is_apart(self):
        tpl = TPL.single(model.Operation(name='Détourage', kind='contour', depth=0.5), self.lib, 'Modèle F')
        TPL.save_user(tpl)
        o = self.op()
        dlg = self.form(o)
        self.assertTrue(dlg.load_template('Modèle F'))
        got = dlg.current_tool()
        self.assertIsNot(got, self.doc_tool, BEFORE)
        self.assertEqual((got.number, got.feed), (2, 200.0))
        self.assertEqual(self.shown(dlg), {'feed': '200', 'spindle': '24000', 'step_down': '0.1mm'})
        self.assertIn('T2 S24000 F200\n', self.written(dlg, o))

    def test_menu_of_my_tools_adds_apart(self):
        self.p.save(self.setup)
        got = self.p.add_library_tool(self.lib)
        self.assertIsNot(got, self.doc_tool)
        self.assertEqual((got.number, got.feed, got.spindle), (2, 200.0, 24000.0))
        self.assertEqual([(t.number, t.feed) for t in self.p.setup().tools], [(1, 1000.0), (2, 200.0)])


if __name__ == '__main__':
    unittest.main()
