"""Round rtnum : demande du 14/12 — « tools ne pas afficher le T127 Txxx dans les listes tool (pour datron tau, pour
cielles 13-13 25-13 quand on les fiabilisera on en aura besoin) ». Réglage par machine (F10 › FAO, une case par
machine ; un plugin en donne la valeur par défaut) : les listes d'outils de ces machines taisent le numéro ; il reste
dans la fiche de l'outil, ses bulles et les programmes. Sans machine cochée : tout comme avant."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtnum.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, toollib  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

BEFORE = 'avant : le numéro « T… » dans toutes les listes d’outils, sans réglage par machine'
KEY = 'fao/outils_sans_numero'


def fresh_settings():
    return QSettings(os.path.join(tempfile.mkdtemp(), 'rtnum_essai.ini'), QSettings.Format.IniFormat)


def add_machine(case, key='essai_dat', label='Machine essai', posts=('essai_post',)):
    """Une machine déclarée comme par un plugin, retirée à la fin de l'essai."""
    from vectordrive.plugins import REGISTRY, MachineSpec
    m = MachineSpec(key, label, 'fraiseuse', tuple(posts), (), 'bulle essai')
    REGISTRY.machines.append(m)
    case.addCleanup(lambda: REGISTRY.machines.remove(m) if m in REGISTRY.machines else None)
    return m


def plugin_default(case, value):
    """La valeur par défaut qu'un plugin donne (`api.set_defaults('options', …)`), retirée à la fin."""
    from vectordrive.plugins import REGISTRY
    opts = REGISTRY.defaults.setdefault('options', {})
    had, old = KEY in opts, opts.get(KEY)
    opts[KEY] = value
    case.addCleanup(lambda: opts.__setitem__(KEY, old) if had else opts.pop(KEY, None))


def close(w):
    w.modified = False
    for t in getattr(w, 'docs', []):
        t.modified = False
    w.close()
    app.processEvents()


class Labels(unittest.TestCase):

    def test_short_label_with_or_without_the_number(self):
        t = model.CamTool(name='Fraise 2', kind='fraise', diameter=2.0, number=127, cut_length=4, flutes=2)
        self.assertEqual(toollib.short_label(t), 'T127 Fraise 2 — Ø2 L4 Z2')               # comme avant
        self.assertEqual(toollib.short_label(t, False), 'Fraise 2 — Ø2 L4 Z2', BEFORE)
        self.assertTrue(toollib.summary(t).startswith('T127'))                              # la fiche le garde

    def test_setting_by_machine_key_post_key_and_plugin_default(self):
        self.assertTrue(hasattr(toollib, 'shows_number'), BEFORE)
        add_machine(self, 'essai_dat', posts=('essai_post', 'mah:*/essai/*.mah'))
        add_machine(self, 'essai_suda', 'Suda essai', posts=('essai_iso',))
        st = fresh_settings()
        for k in ('essai_dat', 'essai_post', 'mah:C:/m/Essai/x.MAH', 'essai_suda', 'tau', ''):
            self.assertTrue(toollib.shows_number(k, st), k)                                # rien de coché : comme avant
        st.setValue(KEY, 'essai_dat, Tau')
        self.assertEqual(toollib.no_number_machines(st), {'essai_dat', 'tau'})
        self.assertFalse(toollib.shows_number('essai_dat', st))                            # clé de machine
        self.assertFalse(toollib.shows_number('essai_post', st))                           # clé de son post
        self.assertFalse(toollib.shows_number('mah:C:/m/Essai/x.MAH', st))                  # sa fiche machine
        self.assertFalse(toollib.shows_number('TAU', st))                                   # sans la casse
        self.assertTrue(toollib.shows_number('essai_iso', st))                              # Suda : le garde
        self.assertTrue(toollib.shows_number('gcode', st))                                  # autre post
        self.assertTrue(toollib.shows_number('', st))                                       # pas de machine
        st2 = fresh_settings()
        plugin_default(self, 'essai_dat')
        self.assertFalse(toollib.shows_number('essai_post', st2))                          # défaut du plugin
        st2.setValue(KEY, '')
        self.assertTrue(toollib.shows_number('essai_post', st2))                           # choix enregistré : gagne
        st2.setValue(KEY, ['essai_suda', 'essai_dat'])                                      # liste relue d'un .ini
        self.assertEqual(toollib.no_number_machines(st2), {'essai_suda', 'essai_dat'})


def homonyms(ref_a='', ref_b=''):
    """Deux « Fraise 2 » Ø2 L4 Z2 (T3, T7) et une « Fraise 3 » (T9)."""
    mk = lambda n, ref, name='Fraise 2', d=2.0: model.CamTool(  # noqa: E731
        name=name, kind='fraise', diameter=d, number=n, cut_length=4, flutes=2, ref=ref)
    return [mk(3, ref_a), mk(7, ref_b), mk(9, '', 'Fraise 3', 3.0)]


class Homonyms(unittest.TestCase):
    """Relecture B1 : sans le numéro, deux outils de même nom ne se confondent jamais."""

    def test_list_labels(self):
        self.assertTrue(hasattr(toollib, 'list_labels'), BEFORE)
        tools = homonyms()
        self.assertEqual(toollib.list_labels(tools), ['T3 Fraise 2 — Ø2 L4 Z2', 'T7 Fraise 2 — Ø2 L4 Z2',
                                                      'T9 Fraise 3 — Ø3 L4 Z2'])               # numéro montré
        self.assertEqual(toollib.list_labels(tools, False), ['T3 Fraise 2 — Ø2 L4 Z2', 'T7 Fraise 2 — Ø2 L4 Z2',
                                                             'Fraise 3 — Ø3 L4 Z2'])         # sans référence : T
        self.assertEqual(toollib.list_labels(homonyms('REF-A', 'REF-B'), False),
                         ['Fraise 2 — Ø2 L4 Z2 [REF-A]', 'Fraise 2 — Ø2 L4 Z2 [REF-B]', 'Fraise 3 — Ø3 L4 Z2'])
        self.assertEqual(toollib.list_labels(homonyms('REF-A', 'REF-A'), False)[:2],
                         ['T3 Fraise 2 — Ø2 L4 Z2', 'T7 Fraise 2 — Ø2 L4 Z2'])              # même référence : T
        self.assertEqual(toollib.list_labels(homonyms('REF-A', ''), False)[:2],
                         ['T3 Fraise 2 — Ø2 L4 Z2', 'T7 Fraise 2 — Ø2 L4 Z2'])              # une seule : T
        self.assertEqual(toollib.list_labels([], False), [])
        for labels in (toollib.list_labels(homonyms(), False), toollib.list_labels(homonyms('A', 'B'), False)):
            self.assertEqual(len(set(labels)), 3)                                             # jamais deux pareils


class Options(unittest.TestCase):

    def test_one_box_per_machine_in_f10_fao(self):
        from vectordrive.ui import options as O
        self.assertIn(KEY, O.BY_KEY, BEFORE)
        self.assertIn(KEY, [o.key for o in dict(O.SPEC)['FAO']])
        add_machine(self, 'essai_dat', 'Datron essai')
        add_machine(self, 'essai_suda', 'Suda essai', posts=('essai_iso',))
        st = fresh_settings()
        st.setValue(KEY, 'essai_dat,ancienne')                              # « ancienne » : plugin retiré
        dlg = O.OptionsDialog(st)
        self.addCleanup(dlg.deleteLater)
        w = dlg.widgets[KEY]
        self.assertIsInstance(w, O.MachineChecks)
        self.assertTrue(w.boxes['essai_dat'].isChecked())
        self.assertFalse(w.boxes['essai_suda'].isChecked())
        self.assertEqual(w.boxes['essai_dat'].text(), 'Datron essai')
        self.assertEqual(w.boxes['essai_dat'].toolTip(), 'bulle essai')
        w.boxes['essai_suda'].setChecked(True)
        w.boxes['essai_dat'].setChecked(False)
        self.assertEqual(dlg.read(KEY), 'ancienne,essai_suda')                              # la clé absente gardée
        plugin_default(self, 'essai_dat')
        dlg.restore_defaults()
        self.assertEqual(dlg.read(KEY), 'essai_dat')                                       # défaut du plugin
        self.assertEqual(dlg.filter_options('numéro'), dlg.filter_options('numero'))        # cherché comme les autres
        self.assertGreaterEqual(dlg.filter_options('sans le numero'), 1)

    def test_no_machine_declared(self):
        from vectordrive.ui import options as O
        if not hasattr(O, 'MachineChecks'):
            self.fail(BEFORE)
        from vectordrive.plugins import REGISTRY
        kept = list(REGISTRY.machines)
        REGISTRY.machines[:] = []
        self.addCleanup(lambda: REGISTRY.machines.__setitem__(slice(None), kept))
        w = O.MachineChecks('essai_dat')
        self.addCleanup(w.deleteLater)
        self.assertEqual(w.boxes, {})
        self.assertEqual(w.value(), 'essai_dat')                                            # rien de perdu


class Lists(unittest.TestCase):
    """Le panneau FAO, le formulaire d'opération, la gamme, l'aperçu du reste : sans « T127 » pour la machine
    cochée, avec pour les autres."""

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(close, self.w)
        self.p = p = self.w.cam_panel
        doc = self.w.canvas.doc
        sh = Shape(path=geom.Path([geom.rect(0, 0, 10, 8)]), tool=0)
        doc.add(sh)
        s = p.setup()
        self.post = s.post or 'gcode'
        add_machine(self, 'essai_dat', posts=(self.post,))
        self.t = model.CamTool(name='Cyl 2', diameter=2.0, number=127, cut_length=7, step_down=1.0)
        s.tools = [self.t]
        s.operations = [model.Operation(name='Op 1', kind='gravure', tool_id=self.t.id, items=[sh.id], depth=0.2)]
        p.save(s)
        self.addCleanup(self.w.settings.remove, KEY)

    def texts(self):
        p = self.p
        return [p.ops.item(0, c).text() for c in range(p.ops.columnCount()) if p.ops.item(0, c) is not None]

    def form_texts(self):
        p = self.p
        p._select_row(p.ops, 0)
        dlg = p.edit_op(exec_dialog=False, take_selection=False)
        self.addCleanup(dlg.deleteLater)
        c = dlg.widgets['tool_id']
        return [c.itemText(i) for i in range(c.count())], dlg

    def test_panel_and_form_follow_the_machine_setting(self):
        p = self.p
        self.w.settings.setValue(KEY, '')
        p.refresh()
        self.assertFalse(p.tools.isColumnHidden(0))                                         # comme avant
        self.assertIn('T127 Cyl 2', ' | '.join(self.texts()))
        self.assertIn('T127 Cyl 2', ' | '.join(self.form_texts()[0]))
        self.w.settings.setValue(KEY, 'essai_dat')
        p.refresh()
        self.assertTrue(p.tools.isColumnHidden(0), BEFORE)                                  # la colonne T
        self.assertEqual(p.tools.item(0, 0).text(), '127')                                  # la donnée reste
        joined = ' | '.join(self.texts())
        self.assertIn('Cyl 2 — Ø2', joined)
        self.assertNotIn('T127', joined, BEFORE)
        texts, dlg = self.form_texts()
        self.assertTrue(any(x.startswith('Cyl 2 — Ø2') for x in texts), texts)
        self.assertNotIn('T127', ' | '.join(texts), BEFORE)
        c = dlg.widgets['tool_id']
        self.assertIn('T127', c.itemData(c.currentIndex(), 3) or '')                         # la bulle : la fiche
        self.assertEqual(p.setup().tools[0].number, 127)                                     # jamais renuméroté
        c.refresh_labels()                                                                  # fiche modifiée : idem
        self.assertNotIn('T127', ' | '.join(c.itemText(i) for i in range(c.count())))

    def test_homonyms_never_look_alike(self):
        p = self.p
        s = p.setup()
        a, b, c = homonyms()
        s.tools = [a, b, c]
        s.operations[0].tool_id = b.id
        p.save(s)
        self.w.settings.setValue(KEY, 'essai_dat')
        p.refresh()
        names = sorted(p.tools.item(r, 1).text() for r in range(p.tools.rowCount()))
        self.assertEqual(names, ['Fraise 3', 'T3 Fraise 2', 'T7 Fraise 2'], BEFORE)        # tableau : départagés
        self.assertIn('T7 Fraise 2 — Ø2', ' | '.join(self.texts()))                        # l'outil de l'opération
        texts, dlg = self.form_texts()
        self.assertIn('T3 Fraise 2 — Ø2 L4 Z2', texts)
        self.assertIn('T7 Fraise 2 — Ø2 L4 Z2', texts)
        self.assertIn('Fraise 3 — Ø3 L4 Z2', texts)                                         # les autres : sans T
        a.ref, b.ref = 'REF-A', 'REF-B'                                                     # références : elles
        p.save(s)
        p.refresh()
        self.assertIn('Fraise 2 — Ø2 L4 Z2 [REF-B]', ' | '.join(self.texts()))
        texts, _dlg = self.form_texts()
        self.assertIn('Fraise 2 — Ø2 L4 Z2 [REF-A]', texts)
        self.assertNotIn('T3', ' | '.join(texts))
        from vectordrive.ui.gamme_dialog import tool_combo
        from vectordrive.ui.rest_preview_dialog import RestPreviewDialog
        from shapely.geometry import box
        a.ref = b.ref = ''
        g = tool_combo([a, b, c], {}, self.w.settings, machine=(self.post, ''))
        self.addCleanup(g.deleteLater)
        self.assertEqual([g.itemText(g.findData(t.id)) for t in (a, b, c)],
                         ['T3 Fraise 2 — Ø2 L4 Z2', 'T7 Fraise 2 — Ø2 L4 Z2', 'Fraise 3 — Ø3 L4 Z2'])
        d = RestPreviewDialog(None, box(0, 0, 10, 8), [a, b, c], numbers=False)
        self.addCleanup(d.deleteLater)
        self.assertEqual([d.tool_list.item(i).text() for i in range(3)],
                         ['T3 Fraise 2 (Ø2)', 'T7 Fraise 2 (Ø2)', 'Fraise 3 (Ø3)'])

    def test_hidden_sort_column_falls_back_to_the_name(self):
        from PySide6.QtCore import Qt
        p = self.p
        s = p.setup()
        s.tools = homonyms()[::-1]                                                          # T9, T7, T3
        p.save(s)
        p.tools.horizontalHeader().setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        self.addCleanup(self.w.settings.remove, p.TOOLS_SORT_KEY)
        self.w.settings.setValue(KEY, 'essai_dat')
        p.refresh()
        self.assertEqual(p.tools.horizontalHeader().sortIndicatorSection(), 1, BEFORE)      # trié par le nom
        rows = [p.tools.item(r, 1).text() for r in range(3)]
        self.assertEqual((sorted(rows[:2]), rows[2]), (['T3 Fraise 2', 'T7 Fraise 2'], 'Fraise 3'))   # clé : le nom

    def test_gamme_and_rest_preview(self):
        from vectordrive.ui.gamme_dialog import tool_combo
        from vectordrive.ui.rest_preview_dialog import RestPreviewDialog
        from shapely.geometry import box
        st = self.w.settings
        st.setValue(KEY, 'essai_dat')
        c = tool_combo([self.t], {}, st, machine=(self.post, 'Machine essai'))
        self.addCleanup(c.deleteLater)
        self.assertEqual(c.itemText(c.findData(self.t.id)), toollib.short_label(self.t, False))
        other = tool_combo([self.t], {}, st, machine=('autre_post', ''))
        self.addCleanup(other.deleteLater)
        self.assertEqual(other.itemText(other.findData(self.t.id)), toollib.short_label(self.t))
        d = RestPreviewDialog(None, box(0, 0, 10, 8), [self.t], numbers=False)
        self.addCleanup(d.deleteLater)
        self.assertEqual(d.tool_list.item(0).text(), 'Cyl 2 (Ø2)')
        d2 = RestPreviewDialog(None, box(0, 0, 10, 8), [self.t])
        self.addCleanup(d2.deleteLater)
        self.assertEqual(d2.tool_list.item(0).text(), 'T127 Cyl 2 (Ø2)')                    # comme avant


class Auto3D(unittest.TestCase):
    """Relecture C1 : l'automatisme d'usinage 3D lit la machine du panneau FAO."""

    def test_step_tools_and_preview_without_the_number(self):
        from vectordrive.core import solids as SO
        if not SO.available():
            self.skipTest('manifold3d absent')
        from tests.test_round596 import two_boxes_stl
        from vectordrive.ui import auto3d_dialog as AD
        from vectordrive.ui.main_window import MainWindow
        self.assertEqual(AD._tool_text(homonyms()[2]), 'T9 Fraise 3')                      # comme avant
        w = MainWindow()
        self.addCleanup(close, w)
        w.open_path(two_boxes_stl())
        s = w.cam_panel.setup()
        add_machine(self, 'essai_dat', posts=(s.post or 'gcode',))
        s.tools = homonyms() + [model.CamTool(name='Boule 2', kind='boule', diameter=2.0, number=127)]
        w.cam_panel.save(s)
        self.addCleanup(w.settings.remove, KEY)
        w.settings.setValue(KEY, 'essai_dat')
        w._ensure_panel3d()
        self.assertTrue(w.panel3d.refresh())
        dlg = w.panel3d.auto3d(exec_dialog=False, sequence='Ébauche seule')
        self.addCleanup(dlg.deleteLater)
        self.assertFalse(getattr(dlg, 'numbers', True), BEFORE)
        texts = []
        for r in range(dlg.table.rowCount()):
            c = dlg.table.cellWidget(r, AD.COL_TOOL)
            texts += [c.itemText(i) for i in range(c.count())] if c is not None else []
        joined = ' | '.join(texts)
        self.assertIn('Fraise 3', joined)
        self.assertNotIn('T9', joined, BEFORE)
        self.assertNotIn('T127', joined)
        self.assertIn('T3 Fraise 2', joined)                                               # homonymes : départagés
        self.assertIn('T7 Fraise 2', joined)
        for i in range(dlg.preview.topLevelItemCount()):
            self.assertNotRegex(dlg.preview.topLevelItem(i).text(1), r'^T(9|127) ')


if __name__ == '__main__':
    unittest.main()
