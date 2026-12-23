"""Round rabrev (22/12) : « dans F10 on peut cocher le mode abréviation (désactivé par défaut) sinon en toute lettre
(sauf pour onglets_panel, qui doivent pouvoir être renommés ou defaut-settings) »."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rabrev.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QToolButton  # noqa: E402

app = QApplication.instance() or QApplication([])
KEY, NAMES = 'vue/mots_abreges', 'panneaux_colonnes/noms'


def spin(n=6):
    for _ in range(n):
        app.processEvents()


class Base(unittest.TestCase):

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self._close)
        self.w.resize(1500, 900)
        self.w.show()
        spin()

    def _close(self):
        self.w.settings.remove(NAMES)
        self.short(False)
        self.w.settings.remove(KEY)
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()

    def short(self, on):
        self.w.settings.setValue(KEY, on)
        self.w._apply_ribbon_options()
        spin()


class Words(Base):

    def headers(self):
        t = self.w.cam_panel.ops
        return [t.horizontalHeaderItem(c).text() for c in (0, 3)]

    def operations(self):
        from vectordrive.cam import model
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        a, b = (Shape(path=geom.Path([geom.rect(x, 0.0, 20.0, 14.0)]), tool=0) for x in (0.0, 30.0))
        self.w.canvas.doc.add(a)
        self.w.canvas.doc.add(b)
        p = self.w.cam_panel
        s = p.setup()
        t = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0)
        s.tools = [t]
        s.operations = [model.Operation(name='Opération 1', kind='poche', tool_id=t.id, items=[a.id], depth=1),
                        model.Operation(name='Fond', kind='poche', tool_id=t.id, items=[a.id, b.id], depth=1)]
        p.save(s)
        p.refresh()
        return p

    def captions(self, action):
        return {b.text().replace('\n', ' ') for b in self.w.ribbon.findChildren(QToolButton)
                if b.defaultAction() is self.w.A[action]}

    def test_whole_words_by_default_then_short_ones_at_once(self):
        p = self.operations()
        self.assertEqual(self.headers(), ['Opération', 'Profondeur'], 'avant : « Prof. »')
        self.assertTrue(p.ops.item(1, 0).text().endswith('Fond (2 objets)'), 'avant : « (2 obj.) »')
        self.assertEqual(self.captions('cam_post'), {'Post-traiter…'})
        self.short(True)
        self.assertEqual(self.headers(), ['Opé', 'Prof.'])
        self.assertTrue(p.ops.item(1, 0).text().endswith('Fond (2 obj.)'))
        self.assertEqual(self.captions('cam_post'), {'Post…'})
        self.assertEqual(self.w.A['cam_post'].text().replace('&', ''), 'Post-traiter…', 'menus et recherche : entier')
        self.short(False)
        self.assertEqual(self.headers(), ['Opération', 'Profondeur'])
        self.assertEqual(self.captions('cam_post'), {'Post-traiter…'})

    def test_names_given_by_the_user_are_never_shortened(self):
        p = self.operations()
        self.short(True)
        self.assertIn('Opération 1 (1 obj.)', p.ops.item(0, 0).text())
        self.assertEqual(p.setup().operations[0].name, 'Opération 1')

    def test_the_form_of_an_operation(self):
        from vectordrive.ui.cam_panel import FieldsDialog
        p = self.operations()
        for on, want in ((False, 'Profondeur (mm)'), (True, 'Prof. (mm)')):
            self.short(on)
            s = p.setup()
            d = FieldsDialog(p, None, s.operations[1], p.doc, s.tools)
            self.assertEqual(d.rows['depth'][0].text(), want)
            self.assertTrue(any(lab.text().startswith('Z sûr' if on else 'Z de sécurité')
                                for lab in d.findChildren(QLabel)))
            d.deleteLater()

    def test_nothing_cut_in_a_narrow_list(self):
        p = self.operations()
        self.w.dock_paths.setVisible(True)
        self.w.dock_paths.raise_()
        self.w.resizeDocks([self.w.dock_paths], [250], Qt.Orientation.Horizontal)
        spin(20)
        h = p.ops.horizontalHeader()
        for on in (False, True):
            self.short(on)
            for c in range(4):
                self.assertGreaterEqual(h.sectionSize(c), h.sectionSizeHint(c), (on, c, 'avant : « pérati »'))

    def test_the_setting(self):
        from vectordrive.ui.options import BY_KEY, value
        self.w.settings.remove(KEY)
        self.assertIn(KEY, BY_KEY)
        self.assertFalse(value(self.w.settings, KEY))

    def test_whole_words_only_and_english(self):
        from vectordrive import i18n
        from vectordrive.ui import words
        self.short(True)
        self.assertEqual(words.label('Programmer une opération de programme'), 'Programmer une opé de prog')
        self.assertEqual(words.label('Surépaisseur Z : au fond (mm)'), 'Surép. Z : au fond (mm)')
        with mock.patch.object(i18n, '_lang', 'en'):
            self.assertEqual(words.label('Operation'), 'Op')
        self.short(False)
        self.assertEqual(words.label('Opération'), 'Opération')


class TabNames(Base):

    def dock(self, name):
        return self.w.findChild(QDockWidget, name)

    def test_rename_a_tab_kept_then_back(self):
        from vectordrive.ui import columns as C
        cols, d = self.w.columns, self.dock('symbols')
        full = C.full_title(d)
        self.assertTrue(cols.rename_tab(d, '  Mes   logos '))
        self.assertEqual((d.windowTitle(), C.full_title(d), d._vd_bar.title.text()), ('Mes logos', full, full))
        self.assertEqual(self.w.settings.value(NAMES + '/symbols'), 'Mes logos')
        cols.set_tab_mode('entier')
        self.addCleanup(self.w.settings.remove, 'panneaux_colonnes/onglets')
        self.assertEqual(d.windowTitle(), 'Mes logos')
        cols.set_tab_mode('court')
        cols.rename_tab(d, '')                           # vide : le nom d'office
        self.assertEqual(d.windowTitle(), 'Biblio')
        self.assertIsNone(self.w.settings.value(NAMES + '/symbols'))

    def test_read_again_by_a_new_window_plugin_panels_too(self):
        self.w.settings.setValue(NAMES + '/panneau_plugin', 'Devis')
        d = QDockWidget('Machine — Panneau du plugin', self.w)
        d.setObjectName('panneau_plugin')
        self.w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
        self.w.columns.adopt(d)
        self.assertEqual(d.windowTitle(), 'Devis')
        self.w.columns.reset_tab_names()
        self.assertNotEqual(d.windowTitle(), 'Devis')
        self.assertIsNone(self.w.settings.value(NAMES + '/panneau_plugin'))

    def test_the_menu_of_the_tab(self):
        cols, d = self.w.columns, self.dock('layers')

        def entries():
            m = cols.menu(d)
            self.addCleanup(m.deleteLater)
            return {a.text(): a for a in m.actions()}
        self.assertFalse(entries()['Noms d’office'].isEnabled())
        with mock.patch('PySide6.QtWidgets.QInputDialog.getText', return_value=('Couches', True)):
            entries()['Renommer l’onglet…'].trigger()
        self.assertEqual(d.windowTitle(), 'Couches')
        entries()['Noms d’office'].trigger()
        self.assertEqual(d.windowTitle(), 'Calques')

    def test_short_mode_leaves_the_tabs(self):
        before = [d.windowTitle() for d in self.w.columns.docks()]
        self.short(True)
        self.assertEqual([d.windowTitle() for d in self.w.columns.docks()], before)


if __name__ == '__main__':
    unittest.main()
