"""Round rmodele (demande du 14/12) : « Parcours_modele : click droit modifier, dupliquer ».

Clic droit sur un modèle de parcours — colonne « FAO : parcours » comme panneau « Modèles FAO » — : « Modifier… »
(le formulaire du parcours rempli du modèle, rien d'ajouté au dessin ; plusieurs opérations : la fenêtre « Modifier
le modèle » ; un modèle d'un plugin : « Modifier une copie… »), « Dupliquer » (« … (copie) » à côté de l'original).

Aucun menu n'est ouvert (menus construits sans `exec`, actions déclenchées par `trigger` quand elles n'ouvrent pas
de fenêtre) ; un formulaire n'est jamais montré : construit sans `exec`, ou `exec` remplacé."""
import json
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmodele14.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import model, templates as TPL  # noqa: E402

app = QApplication.instance() or QApplication([])
OPS_KEY = 'fao/modeles_panneau/operations'


def tool(name='Fraise 2', number=3, diameter=2.0):
    return model.CamTool(name=name, diameter=diameter, number=number, cut_length=7, step_down=1.0)


def single(name, depth=0.3, folder=''):
    """Un modèle de parcours « Gravure » (une opération, un outil), rangé dans `folder`."""
    from vectordrive.ui.cam_panel import presets
    _label, kind, _kw, _tk = presets()['gravure']
    t = tool()
    o = model.Operation(name='Gravure fine', kind=kind, tool_id=t.id, depth=depth)
    tpl = TPL.single(o, t, name, 'gravure', 'Ma gravure')
    if folder:
        tpl['dossier'] = folder
    return tpl


def process(name):
    """Un process de deux opérations, deux outils."""
    a, b = tool('Fraise 2', 3), tool('Cône 30', 5, 0.2)
    s = model.CamSetup()
    s.tools = [a, b]
    s.operations = [model.Operation(name='Ébauche', kind='poche', tool_id=a.id, depth=0.5),
                    model.Operation(name='Finition', kind='gravure', tool_id=b.id, depth=0.2)]
    return TPL.from_setup(s, name, 'Deux passes')


class Base(unittest.TestCase):

    def setUp(self):
        self._old = os.environ.get('VECTORDRIVE_CAM_TEMPLATES')
        os.environ['VECTORDRIVE_CAM_TEMPLATES'] = tempfile.mkdtemp()     # vos modèles : un dossier d'essai
        self._saved = {k: dict(v) for k, v in plugins.REGISTRY.templates.items()}
        self.addCleanup(self._restore)

    def _restore(self):
        plugins.REGISTRY.templates.clear()
        plugins.REGISTRY.templates.update(self._saved)
        if self._old is None:
            os.environ.pop('VECTORDRIVE_CAM_TEMPLATES', None)
        else:
            os.environ['VECTORDRIVE_CAM_TEMPLATES'] = self._old

    def plugin(self, name='Recette fournie'):
        plugins.REGISTRY.templates['fao'] = {name: dict(single(name), dossier='Fournisseur')}
        return name


class TestTemplates(Base):
    """`cam.templates` : copie, copie enregistrée, opération remplacée."""

    def test_duplicate_next_to_the_original_in_its_folder(self):
        TPL.save_user(single('Laiton / Plaque', folder='Laiton'))
        TPL.save_user(single('Autre'))
        TPL.set_order(['m:Laiton / Plaque', 'm:Autre'])
        new = TPL.duplicate('Laiton / Plaque', 'Plaque (copie)')
        self.assertEqual(new, 'Laiton / Plaque (copie)')
        users = TPL.user_templates()
        self.assertEqual(users[new]['dossier'], 'Laiton')
        self.assertEqual(users[new]['operations'], users['Laiton / Plaque']['operations'])
        self.assertEqual(TPL.order(), ['m:Laiton / Plaque', 'm:' + new, 'm:Autre'])     # juste après l'original
        again = TPL.duplicate('Laiton / Plaque', 'Plaque (copie)')                     # nom pris : numéroté
        self.assertEqual(again, 'Laiton / Plaque (copie) (2)')
        self.assertEqual(len(TPL.user_templates()), 4)
        self.assertIsNone(TPL.duplicate('Inconnu', 'x'))

    def test_never_takes_a_plugin_name_or_a_taken_file(self):
        self.plugin('Fournie')
        TPL.save_user(single('Plaque_laiton'))
        self.assertEqual(TPL.free_name('', 'Fournie'), 'Fournie (2)')                  # le nom d'un plugin : pris
        self.assertEqual(TPL.free_name('', 'Plaque / laiton'), 'Plaque - laiton')      # « / » : pas un dossier
        self.assertEqual(TPL.free_name('', 'Plaque laiton'), 'Plaque laiton (2)')      # même fichier que l'autre

    def test_plugin_copy_is_yours_at_the_root(self):
        name = self.plugin()
        new = TPL.duplicate(name, 'Recette fournie (copie)')
        self.assertEqual(new, 'Recette fournie (copie)')
        tpl = TPL.user_templates()[new]
        self.assertEqual(tpl['dossier'], '')
        self.assertEqual(TPL.all_templates()[new][0], 'utilisateur')
        self.assertIn(name, TPL.plugin_templates())                                    # l'original : intact

    def test_typeedit_copy_survives_a_new_import(self):
        t = dict(single('TypeEdit 13 — Meca3 / Gravure', folder='TypeEdit 13 — Meca3'), origine='typeedit')
        TPL.save_user(t)
        new = TPL.duplicate(t['name'], 'Gravure (copie)')
        copy = TPL.user_templates()[new]
        self.assertTrue(TPL.imported(copy))                                            # toujours dans « TypeEdit »
        self.assertEqual(TPL.import_root(copy), 'TypeEdit 13 — Meca3')
        self.assertEqual(TPL.delete_imported('TypeEdit 13 — Meca3'), 1)                # l'import refait : l'original
        self.assertEqual(list(TPL.user_templates()), [new])                            # la copie reste

    def test_with_operation_replaces_the_tool_and_drops_the_unused(self):
        tpl = dict(single('Plaque', folder='Laiton'), ordre=4)
        tpl['operations'][0]['items'] = ['x']
        other = tool('Cône 60', 9, 0.1)
        op = model.Operation.from_dict(tpl['operations'][0])
        op.depth, op.tool_id = 1.25, other.id
        out = TPL.with_operation(tpl, 0, op, [other])
        self.assertEqual(out['operations'][0]['depth'], 1.25)
        self.assertEqual(out['operations'][0]['items'], ['x'])                         # gardés tels quels
        self.assertEqual([t['id'] for t in out['tools']], [other.id])                  # l'ancien outil : retiré
        self.assertEqual(out['tools'][0]['folder'], '')
        for k in ('name', 'dossier', 'description', 'preset', 'ordre', 'format', 'version'):
            self.assertEqual(out[k], tpl[k], k)
        self.assertEqual(tpl['operations'][0]['depth'], 0.3)                           # l'original : intact
        p = process('P')
        out = TPL.without_operation(p, 0)
        self.assertEqual([t['name'] for t in out['tools']], ['Cône 30'])               # l'outil de l'ébauche seul
        self.assertEqual(len(p['operations']), 2)

    def test_only_tools_left_unused_by_the_change_go(self):
        tpl = single('Plaque')
        spare = tool('Outil hors gamme', 8, 6.0).to_dict()                             # employé par aucune opération
        tpl['tools'].append(spare)
        tpl['operations'][0]['cle_plugin'] = 'x'                                       # clés d'une version plus récente
        tpl['tools'][0]['cle_outil'] = 'y'
        op = model.Operation.from_dict(tpl['operations'][0])
        out = TPL.with_operation(tpl, 0, op, [model.CamTool.from_dict(tpl['tools'][0])])   # OK sans rien changer
        self.assertEqual([t['name'] for t in out['tools']], ['Fraise 2', 'Outil hors gamme'])
        self.assertEqual(out['operations'][0]['cle_plugin'], 'x')
        self.assertEqual(out['tools'][0]['cle_outil'], 'y')
        other = tool('Cône 60', 9, 0.1)
        op.tool_id = other.id
        out = TPL.with_operation(tpl, 0, op, [other])                                  # l'outil changé
        self.assertEqual([t['name'] for t in out['tools']], ['Outil hors gamme', 'Cône 60'])

    def test_reimport_erases_only_the_imported_one(self):
        t = dict(single('TypeEdit 13 — Meca3 / Gravure', folder='TypeEdit 13 — Meca3'), origine='typeedit')
        TPL.save_user(t)
        self.assertTrue(TPL.reimport_erases(t))
        copy = TPL.copy_of(t['name'], 'Gravure (copie)')
        self.assertFalse(TPL.reimport_erases(copy))
        self.assertFalse(TPL.reimport_erases(dict(t, dossier='Ailleurs')))             # rangé ailleurs : gardé
        self.assertFalse(TPL.reimport_erases(single('Plaque')))


class WindowBase(Base):

    def setUp(self):
        super().setUp()
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.p = self.w.cam_panel
        self.pal = self.w.cam_palette
        self.doc_tool = tool('Fraise 4 du dessin', 7, 4.0)
        s = self.p.setup()
        s.tools = [self.doc_tool]
        s.operations = []
        self.p.save(s)
        self.addCleanup(self._close)

    def _close(self):
        self.w.settings.remove(OPS_KEY)
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()

    def row(self, name):
        from vectordrive.ui.cam_palette import ROLE_TPL
        from vectordrive.ui.tree_memory import items
        self.pal.refresh()
        return next(it for it in items(self.pal.tree) if it.data(0, ROLE_TPL) == name)

    def menu_of(self, name):
        with mock.patch.object(self.pal.tree, 'itemAt', return_value=self.row(name)):
            return self.pal._menu(QPoint(5, 5), exec_menu=False)

    @staticmethod
    def action(m, text):
        return next((a for a in m.actions() if a.text().split('\t')[0] == text), None)


class TestPalette(WindowBase):
    """Colonne « FAO : parcours » : clic droit sur un modèle."""

    def test_right_click_offers_modify_and_duplicate(self):
        TPL.save_user(single('Plaque'))
        TPL.save_user(process('Gravure complète'))
        name = self.plugin()
        for which in ('Plaque', 'Gravure complète'):
            m = self.menu_of(which)
            self.assertIsNotNone(self.action(m, 'Modifier…'), which)
            self.assertIsNotNone(self.action(m, 'Dupliquer'), which)
            self.assertIsNotNone(self.action(m, 'Renommer le modèle…'), which)               # d'avant : gardé
        m = self.menu_of(name)                                                              # celui d'un plugin
        self.assertIsNotNone(self.action(m, 'Modifier une copie…'))
        self.assertIsNone(self.action(m, 'Modifier…'))
        self.assertIsNotNone(self.action(m, 'Dupliquer'))

    def test_duplicate_from_the_menu(self):
        TPL.save_user(single('Laiton / Plaque', folder='Laiton'))
        self.action(self.menu_of('Laiton / Plaque'), 'Dupliquer').trigger()
        self.assertIn('Laiton / Plaque (copie)', TPL.user_templates())
        self.assertEqual(self.pal.tree.currentItem().data(0, self.role()), 'Laiton / Plaque (copie)')   # choisie
        self.assertEqual(len(self.p.setup().operations), 0)                                 # rien au dessin

    def role(self):
        from vectordrive.ui.cam_palette import ROLE_TPL
        return ROLE_TPL

    def test_modify_rewrites_the_same_model(self):
        TPL.save_user(single('Laiton / Plaque', folder='Laiton'))
        TPL.set_order(['m:Laiton / Plaque'])
        before = set(os.listdir(TPL.user_dir()))
        self.assertEqual(self.pal.edit_template('Laiton / Plaque', exec_dialog=False,
                                                values={'depth': 0.8, 'tool_id': self.doc_tool.id}),
                         'Laiton / Plaque')
        self.assertEqual(set(os.listdir(TPL.user_dir())), before)                          # même fichier
        tpl = TPL.user_templates()['Laiton / Plaque']
        self.assertEqual(tpl['operations'][0]['depth'], 0.8)
        self.assertEqual([t['name'] for t in tpl['tools']], ['Fraise 4 du dessin'])         # l'outil choisi
        self.assertEqual(tpl['dossier'], 'Laiton')
        self.assertEqual(TPL.order(), ['m:Laiton / Plaque'])                                # même place
        self.assertEqual(len(self.p.setup().operations), 0)                                 # rien au dessin
        self.assertEqual([t.name for t in self.p.setup().tools], ['Fraise 4 du dessin'])

    def test_modify_a_plugin_model_writes_your_copy(self):
        name = self.plugin()
        new = self.pal.edit_template(name, exec_dialog=False, values={'depth': 0.9})
        self.assertEqual(new, 'Recette fournie (copie)')
        self.assertEqual(TPL.user_templates()[new]['operations'][0]['depth'], 0.9)
        self.assertEqual(TPL.plugin_templates()[name]['operations'][0]['depth'], 0.3)       # intact

    def test_the_form_opens_filled_and_ok_saves(self):
        from vectordrive.ui import template_edit as TE
        from vectordrive.ui.cam_panel import FieldsDialog
        tpl = single('Plaque')
        TPL.save_user(tpl)
        dlg, op, tools = TE.op_form(self.w, TPL.user_templates()['Plaque'])
        try:
            self.assertIsInstance(dlg, FieldsDialog)
            self.assertNotIn('items', dlg.widgets)                                          # objets d'un dessin
            self.assertAlmostEqual(dlg.widgets['depth'].value(), 0.3)
            box = dlg.widgets['tool_id']
            self.assertEqual(box.currentData(), tpl['tools'][0]['id'])                      # l'outil du modèle
            self.assertGreaterEqual(box.findData(self.doc_tool.id), 0)                      # ceux du dessin aussi
            self.assertIn('Plaque', dlg.windowTitle())
        finally:
            dlg.deleteLater()
        calls = []

        def ok(form):                                                                       # OK après un changement
            calls.append(form)
            form.widgets['depth'].setValue(1.25)
            return 1
        with mock.patch.object(FieldsDialog, "exec", new=ok):
            self.assertEqual(self.pal.edit_template('Plaque'), 'Plaque')
        self.assertEqual(len(calls), 1)
        self.assertEqual(TPL.user_templates()['Plaque']['operations'][0]['depth'], 1.25)
        self.assertEqual(len(self.p.setup().operations), 0)

    def test_cancel_writes_nothing(self):
        from vectordrive.ui.cam_panel import FieldsDialog
        TPL.save_user(single('Plaque'))
        f = TPL.user_dir() / os.listdir(TPL.user_dir())[0]
        text = f.read_text(encoding='utf-8')
        with mock.patch.object(FieldsDialog, 'exec', return_value=0):
            self.assertIsNone(self.pal.edit_template('Plaque'))
        name = self.plugin()
        with mock.patch.object(FieldsDialog, 'exec', return_value=0):
            self.assertIsNone(self.pal.edit_template(name))                                 # pas de copie laissée
        self.assertEqual(f.read_text(encoding='utf-8'), text)
        self.assertEqual(list(TPL.user_templates()), ['Plaque'])

    def test_write_failure_is_said_and_loses_nothing(self):
        TPL.save_user(single('Plaque'))
        with mock.patch.object(TPL, 'save_user', side_effect=OSError('disque plein')):
            self.assertIsNone(self.pal.edit_template('Plaque', exec_dialog=False, values={'depth': 2.0}))
            self.assertIsNone(self.pal.duplicate_template('Plaque', exec_dialog=False))
        self.assertIn('disque plein', self.w.statusBar().currentMessage())
        self.assertEqual(TPL.user_templates()['Plaque']['operations'][0]['depth'], 0.3)


class TestRelecture(WindowBase):
    """Relecture du 14/12 : couleurs du modèle gardées, modèle de TypeEdit prévenu, Dupliquer du panneau."""

    def test_colors_absent_from_the_drawing_are_kept(self):
        from vectordrive.ui import template_edit as TE
        n = len(self.w.canvas.doc.tools)
        for sources, want in (([n + 1], [n + 1]), ([0, n + 1], [0, n + 1]), ([0], [0]), ([], [])):
            tpl = single('Plaque')
            tpl['operations'][0]['sources'] = sources
            dlg, op, tools = TE.op_form(self.w, tpl)
            try:
                out = TE.form_result(tpl, 0, dlg, op, tools)                            # OK sans rien toucher
            finally:
                dlg.deleteLater()
            self.assertEqual(out['operations'][0]['sources'], want, sources)

    def imported(self):
        t = dict(single('TypeEdit 13 — Meca3 / Gravure', folder='TypeEdit 13 — Meca3'), origine='typeedit')
        TPL.save_user(t)
        return t['name']

    def test_typeedit_model_asks_and_offers_a_copy(self):
        from vectordrive.ui import template_edit as TE
        from vectordrive.ui.cam_panel import FieldsDialog
        name = self.imported()

        def ok(form):
            form.widgets['depth'].setValue(0.7)
            return 1
        with mock.patch.object(TE, 'ask_imported', return_value=None):                  # Annuler
            self.assertIsNone(self.pal.edit_template(name))
        with mock.patch.object(TE, 'ask_imported', return_value=TE.IMPORT_COPY), \
                mock.patch.object(FieldsDialog, 'exec', new=ok):
            new = self.pal.edit_template(name)
        self.assertEqual(new, 'TypeEdit 13 — Meca3 / Gravure (copie)')
        self.assertEqual(TPL.user_templates()[new]['operations'][0]['depth'], 0.7)
        self.assertEqual(TPL.user_templates()[name]['operations'][0]['depth'], 0.3)      # l'importé : intact
        with mock.patch.object(TE, 'ask_imported', side_effect=AssertionError('une copie : rien à demander')), \
                mock.patch.object(FieldsDialog, 'exec', new=ok):
            self.assertEqual(self.pal.edit_template(new), new)
        with mock.patch.object(TE, 'ask_imported', return_value=TE.IMPORT_SELF), \
                mock.patch.object(FieldsDialog, 'exec', new=ok):
            self.assertEqual(self.pal.edit_template(name), name)
        self.assertEqual(TPL.user_templates()[name]['operations'][0]['depth'], 0.7)
        self.assertIn('nouvel import', self.w.statusBar().currentMessage())              # rappelé

    def test_panel_duplicate_follows_the_column_rule(self):
        from vectordrive.ui import templates_panel as TP
        name = self.imported()
        fourni = self.plugin('Plaque (copie)')                                          # le nom d'un plugin : pris
        TPL.save_user(single('Plaque'))
        p = TP.show_panel(self.w, exec_dialog=False)
        out = p.duplicate(['m:' + name, 'm:Plaque'])
        self.assertEqual(out, ['TypeEdit 13 — Meca3 / Gravure (copie)', 'Plaque (copie) (2)'])
        self.assertIn(fourni, TPL.plugin_templates())
        self.assertEqual(TPL.delete_imported('TypeEdit 13 — Meca3'), 1)                  # un réimport : l'original
        self.assertIn(out[0], TPL.user_templates())                                     # la copie reste


class TestEditor(WindowBase):
    """« Modifier le modèle » : un modèle de plusieurs opérations."""

    def test_linked_operation_moved_first_is_noted(self):
        from vectordrive.ui import template_edit as TE
        tpl = process('P')
        tpl['operations'][1]['link_previous'] = True
        ed = TE.TemplateEditor(self.w, tpl)
        try:
            self.assertTrue(ed.note.isHidden())
            ed.move(1, -1)                                                                  # la reprise en tête
            self.assertFalse(ed.note.isHidden())
            self.assertIn('Finition', ed.note.text())
            ed.move(0, 1)
            self.assertTrue(ed.note.isHidden())
        finally:
            ed.deleteLater()

    def test_process_opens_the_editor(self):
        from vectordrive.ui import template_edit as TE
        TPL.save_user(process('Gravure complète'))
        seen = []

        def ok(ed):
            seen.append([ed.ops.item(i).text() for i in range(ed.ops.count())])
            ed.edit_op(1, exec_dialog=False, values={'depth': 0.35})
            ed.description.setText('Deux passes, finition plus profonde')
            return 1
        with mock.patch.object(TE.TemplateEditor, "exec", new=ok):
            self.assertEqual(self.pal.edit_template('Gravure complète'), 'Gravure complète')
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0][0].startswith('Ébauche — T3 Fraise 2'), seen)
        tpl = TPL.user_templates()['Gravure complète']
        self.assertEqual([d['depth'] for d in tpl['operations']], [0.5, 0.35])
        self.assertEqual(tpl['description'], 'Deux passes, finition plus profonde')

    def test_move_remove_and_cancel(self):
        from vectordrive.ui import template_edit as TE
        tpl = process('P')
        ed = TE.TemplateEditor(self.w, tpl)
        try:
            self.assertTrue(ed.move(1, -1))
            self.assertEqual([d['name'] for d in ed.template()['operations']], ['Finition', 'Ébauche'])
            self.assertFalse(ed.move(0, -1))
            self.assertTrue(ed.remove(1))                                                   # l'ébauche, son outil
            out = ed.template()
            self.assertEqual([d['name'] for d in out['operations']], ['Finition'])
            self.assertEqual([t['name'] for t in out['tools']], ['Cône 30'])
            self.assertFalse(ed.remove(0))                                                  # jamais vide
            self.assertFalse(ed.buttons['remove'].isEnabled())
            self.assertEqual(len(tpl['operations']), 2)                                     # rien d'écrit
        finally:
            ed.deleteLater()
        TPL.save_user(process('Q'))
        with mock.patch.object(TE.TemplateEditor, 'exec', return_value=0):
            self.assertIsNone(TE.edit_template(self.w, 'Q'))
        self.assertEqual(len(TPL.user_templates()['Q']['operations']), 2)


class TestPanel(WindowBase):
    """Panneau « Modèles FAO » : Modifier… à côté de Renommer et Dupliquer."""

    def panel(self):
        from vectordrive.ui import templates_panel as TP
        return TP.show_panel(self.w, exec_dialog=False)

    def test_menu_and_edit(self):
        from PySide6.QtWidgets import QMenu
        TPL.save_user(single('Plaque'))
        name = self.plugin()
        p = self.panel()
        p.select('m:Plaque')
        m = p.fill_menu(QMenu(p))
        a = self.action(m, 'Modifier…')
        self.assertIsNotNone(a)
        self.assertTrue(a.isEnabled())
        self.assertIsNotNone(self.action(m, 'Dupliquer'))
        p.select('m:' + name)
        self.assertIsNotNone(self.action(p.fill_menu(QMenu(p)), 'Modifier une copie…'))
        self.assertEqual(p.edit('m:Plaque', exec_dialog=False, values={'depth': 0.6}), 'Plaque')
        self.assertEqual(TPL.user_templates()['Plaque']['operations'][0]['depth'], 0.6)
        self.assertEqual(p.selected_keys(), ['m:Plaque'])

    def test_operation_row_edits_that_operation(self):
        from vectordrive.ui import template_edit as TE
        from vectordrive.ui.cam_panel import FieldsDialog
        from vectordrive.ui.templates_panel import ROLE_KEY
        TPL.save_user(process('Gravure complète'))
        self.w.settings.setValue(OPS_KEY, True)                                             # opérations montrées
        p = self.panel()
        p.refresh()
        model_row = p.find('m:Gravure complète')
        self.assertEqual(model_row.childCount(), 2)
        second = model_row.child(1)
        self.assertEqual(second.data(0, ROLE_KEY), 'o:Gravure complète')
        p.tree.clearSelection()
        second.setSelected(True)
        p.tree.setCurrentItem(second)

        def ok(form):
            self.assertEqual(form.widgets['name'].text(), 'Finition')                       # celle de la ligne
            form.widgets['depth'].setValue(0.45)
            return 1
        with mock.patch.object(FieldsDialog, "exec", new=ok), \
                mock.patch.object(TE.TemplateEditor, 'exec', side_effect=AssertionError('pas la fenêtre')):
            self.assertEqual(p.edit(), 'Gravure complète')
        self.assertEqual([d['depth'] for d in TPL.user_templates()['Gravure complète']['operations']], [0.5, 0.45])
        saved = json.loads((TPL.user_dir() / 'Gravure_complète.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['name'], 'Gravure complète')                                 # le même fichier


if __name__ == '__main__':
    unittest.main()
