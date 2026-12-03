"""Round « rcote2 » : suite du round 1248 (demande du 02/12 : « Cotation et cotations rapides totalement
parametrables (fleches textes et décalages unités) user (click droit bouton) »), après relecture : texte des repères et
préfixes propres gardés, côté du texte juste sous l'objet, cotes automatiques de Coter dans la même fenêtre, pas
d'annulation vide, « -0,00 » à zéro, hauteur de texte des options non figée."""
import json
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcote2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QContextMenuEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QToolButton  # noqa: E402

from vectordrive.core import dims as D  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Group, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
KEYS = ('cotes/style', 'cad/quick_dims', 'cad/cotes_auto')


class Numbers(unittest.TestCase):
    def test_negative_zero(self):
        self.assertEqual(D.number(-0.001, 2), '0,00', 'avant : « -0,00 »')
        self.assertEqual(D.number(-0.001, 2, zeros=False), '0')
        self.assertEqual(D.number(-0.4, 0), '0')
        self.assertEqual(D.number(-1.5, 1), '-1,5')                                     # un vrai négatif reste
        o = D.Dim('ordonnee', [(0.0, 0.0), (-0.001, 0.0), (-0.001, 10.0)], 0.0)
        self.assertEqual(o.label(), 'X 0,00')


class Sides(unittest.TestCase):
    @staticmethod
    def text_box(dim):
        return D.build(dim)[2].bbox()

    def test_labels_say_the_side(self):
        self.assertEqual(D.TEXT_POS['dessus'], 'Côté extérieur (loin de l’objet)', 'avant : « Au-dessus »')
        self.assertEqual(D.TEXT_POS['dessous'], 'Côté objet')

    def test_dimension_under_the_object(self):
        self.assertTrue(D.TEXT_POS['dessus'].startswith('Côté extérieur'), 'avant : « Au-dessus » mis dessous')
        st = D.DimStyle
        line = -10.0                                                                     # objet à y = 0, cote dessous
        far = self.text_box(D.Dim('horizontale', [(0, 0), (40, 0)], line, st(text_pos='dessus')))
        self.assertLess(far[3], line)                                                    # loin de l'objet : dessous
        near = self.text_box(D.Dim('horizontale', [(0, 0), (40, 0)], line, st(text_pos='dessous')))
        self.assertGreater(near[1], line)                                                # entre la ligne et l'objet
        self.assertLess(near[3], 0.0)

    def test_reversed_aligned_dimension(self):
        d = D.Dim('libre', [(40.0, 0.0), (0.0, 0.0)], 10.0, D.DimStyle(text_pos='dessus'))   # ligne à y = -10
        self.assertLess(self.text_box(d)[3], -10.0, 'avant : le texte chevauchait la ligne')
        d.style.text_pos = 'dessous'
        b = self.text_box(d)
        self.assertGreater(b[1], -10.0)
        self.assertLess(b[3], 0.0)

    def test_quick_x_dims_far_side(self):
        self.assertIn('loin de l’objet', D.TEXT_POS['dessus'], 'avant : « Au-dessus » mis dessous')
        pts = [(0.0, 0.0), (10.0, 0.0), (30.0, 0.0)]
        got = [d for d in D.quick(pts, (0, 0, 30, 5), D.DimStyle(text_pos='dessus'), 'chaine', 6.0)
               if d.kind == 'horizontale']
        self.assertEqual(len(got), 2)
        for d in got:
            self.assertLess(self.text_box(d)[3], -6.0)                                   # sous la ligne, à y = -6


class Restyled(unittest.TestCase):
    def test_own_texts_kept(self):
        from vectordrive.ui import dim_dialog as DD
        old = D.DimStyle(prefix='Note', suffix='')
        new = D.DimStyle(prefix='X ', suffix=' mm', decimals=1)
        self.assertEqual(DD.restyled(old, new, 'repere').prefix, 'Note')               # le texte du repère
        self.assertEqual(DD.restyled(old, new, 'repere').suffix, '')
        self.assertEqual(DD.restyled(old, new, 'repere').decimals, 1)
        own = D.DimStyle(prefix='L=', suffix=' env.')
        got = DD.restyled(own, D.DimStyle(decimals=1), 'horizontale')
        self.assertEqual((got.prefix, got.suffix, got.decimals), ('L=', ' env.', 1))   # le vide n'efface rien
        got = DD.restyled(own, D.DimStyle(prefix='Ø'), 'horizontale', ('prefix',))
        self.assertEqual((got.prefix, got.suffix), ('Ø', ' env.'))                      # changé : appliqué
        got = DD.restyled(own, D.DimStyle(prefix='Ø'), 'horizontale')
        self.assertEqual(got.prefix, 'L=')                                               # montré, pas changé (rcote3)


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.canvas.doc.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def setUp(self):
        for k in KEYS:
            self.w.settings.remove(k)                                                    # au début aussi
            self.addCleanup(self.w.settings.remove, k)
        self.w.canvas.select([])

    def add(self, *groups):
        for g in groups:
            self.w.canvas.doc.add(g)
        return groups

    def settings_dialog(self):
        dlg = self.w.dims_settings(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_leader_text_and_own_prefix_kept(self):
        rep, lin = self.add(D.group(D.Dim('repere', [(0.0, 0.0), (10.0, 10.0)], 0.0, D.DimStyle(prefix='Note'))),
                            D.group(D.Dim('horizontale', [(0.0, 50.0), (20.0, 50.0)], 8.0,
                                          D.DimStyle(prefix='L='))))
        self.w.canvas.select([rep, lin])
        dlg = self.settings_dialog()
        dlg.set_field('zeros', False)
        dlg.apply_sel.setChecked(True)
        dlg.accept()
        self.assertEqual(D.dim_of(rep).label(), 'Note', 'avant : « ? »')
        self.assertEqual(D.dim_of(lin).label(), 'L=20')
        dlg = self.settings_dialog()
        dlg.set_field('suffix', ' mm')
        dlg.apply_sel.setChecked(True)
        dlg.accept()
        self.assertEqual(D.dim_of(rep).label(), 'Note')
        self.assertEqual(D.dim_of(lin).label(), 'L=20 mm')

    def test_no_empty_undo(self):
        z = D.Dim('horizontale', [(0.0, 0.0), (0.0, 0.0)], 5.0)                          # cote nulle (lue telle)
        g = Group(children=[Shape(path=geom.Path([])), Shape(path=geom.Path([]), filled=True),
                            Shape(path=geom.Path([]), filled=True)], name='Cote')
        g.extra[D.KEY] = D.to_dict(z)
        self.add(g)
        self.w.canvas.select([g])
        dlg = self.settings_dialog()
        dlg.apply_sel.setChecked(True)
        with mock.patch.object(self.w, 'push_undo') as pu:
            dlg.accept()
        pu.assert_not_called()

    def test_text_height_of_the_options_not_frozen(self):
        from vectordrive.ui import dim_dialog as DD
        c = self.w.canvas
        old = c.dim_text
        self.addCleanup(setattr, c, 'dim_text', old)
        c.dim_text = 5.0
        dlg = self.settings_dialog()
        self.assertEqual(dlg.style().text_height, 5.0)
        dlg.set_field('decimals', 1)
        dlg.accept()
        saved = json.loads(self.w.settings.value('cotes/style'))
        self.assertNotIn('text_height', saved, 'avant : la hauteur des options figée')
        self.assertEqual(saved['decimals'], 1)
        self.assertEqual(DD.default_style(self.w.settings, 7.0).text_height, 7.0)
        dlg = self.settings_dialog()
        dlg.set_field('text_height', 2.0)                                                # changée : gardée
        dlg.accept()
        self.assertEqual(DD.default_style(self.w.settings, 7.0).text_height, 2.0)
        self.assertEqual(DD.default_style(self.w.settings, 7.0).decimals, 1)

    def test_frame_dims_settings_from_the_coter_button(self):
        from vectordrive.ui import dim_dialog as DD
        self.w.settings.setValue('cad/cotes_auto', {'template': 'ancien', 'gap': 3.0})
        btn = next((b for b in self.w.ribbon.findChildren(QToolButton) if b.defaultAction() is self.w.A['smart_dims']),
                   None)
        self.assertIsNotNone(btn)
        menus = []
        real = type(self.w)._ribbon_button_menu

        def no_wait(w, *a, **k):                                                         # le vrai menu, sans l'attendre
            k['exec_menu'] = False
            menus.append(real(w, *a, **k))
            return menus[-1]
        with mock.patch.object(type(self.w), '_ribbon_button_menu', autospec=True, side_effect=no_wait):
            QApplication.sendEvent(btn, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(2, 2),
                                                          btn.mapToGlobal(QPoint(2, 2))))
        self.assertEqual(len(menus), 1)
        self.addCleanup(menus[0].deleteLater)
        seen = []

        def fake_exec(d):
            seen.append(d)
            self.assertIsNotNone(getattr(d, 'frame', None), 'avant : pas les cotes automatiques')
            self.assertEqual(d.frame['gap'].value(), 3.0)                                # le réglage retenu
            d.frame['gap'].setValue(12.0)
            d.frame['h_side'].setCurrentIndex(d.frame['h_side'].findData('dessus'))
            d.frame['circles'].setChecked(True)
            return QDialog.DialogCode.Accepted
        with mock.patch.object(DD.DimDialog, 'exec', fake_exec):
            menus[0].defaultAction().trigger()
        self.assertEqual(len(seen), 1)
        f = DD.frame_settings(self.w.settings)
        self.assertEqual((f['gap'], f['h_side'], f['circles'], f['v_side']), (12.0, 'dessus', True, 'gauche'))
        raw = self.w.settings.value('cad/cotes_auto')
        self.assertEqual(raw.get('template'), '')                                        # plus de modèle imposé


if __name__ == '__main__':
    unittest.main()
