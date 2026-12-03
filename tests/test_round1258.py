"""Round « rcote4 » : suite des rounds 1248, 1251 et 1255 (demande du 02/12 : « Cotation et cotations rapides
totalement parametrables (fleches textes et décalages unités) user (click droit bouton) »), après relecture : une cote
radiale garde son côté de texte au double-clic (même dessin, même à écart 0) sans changer le côté ni le diamètre des
prochaines cotes ; un rayon ne prend pas de côté des cotes sélectionnées ; cotation rapide écrite seulement si elle
change."""
import json
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcote4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import dims as D  # noqa: E402

app = QApplication.instance() or QApplication([])
KEYS = ('cotes/style', 'cad/quick_dims', 'cad/cotes_auto', 'cotes_auto/modeles')


def radial(**kw):
    return D.Dim('radiale', [(0.0, 0.0), (10.0, 0.0)], 5.0, D.DimStyle(**kw))


def text_box(dim):
    """Encombrement du texte de la cote, dans la police d'origine (hors écran, le choix de police de la fenêtre rend
    « Sans Serif », sans contours ici)."""
    import copy
    d = copy.deepcopy(dim)
    d.style.font = D.DimStyle().font
    return D.build(d)[2].bbox()


class Restyled(unittest.TestCase):
    def test_empty_prefix_clears_and_radial_keeps_its_side(self):
        from vectordrive.ui import dim_dialog as DD
        own = D.DimStyle(prefix='L=', suffix=' env.')
        got = DD.restyled(own, D.DimStyle(prefix=''), 'horizontale', ('prefix',))
        self.assertEqual((got.prefix, got.suffix), ('', ' env.'))                       # vidé exprès : effacé
        got = DD.restyled(D.DimStyle(text_offset=0.0), D.DimStyle(text_pos='dessus', text_offset=0.0), 'radiale')
        self.assertEqual(got.text_pos, 'dessus')                                       # appliqué, sans effet (rcote5)
        r = radial(text_offset=0.0)
        before = text_box(r)
        r.style = got
        self.assertEqual(text_box(r), before)                                            # même dessin
        got = DD.restyled(D.DimStyle(), D.DimStyle(text_pos='centre'), 'radiale')
        self.assertEqual(got.text_pos, 'centre')                                         # une position qui compte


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
            self.w.settings.remove(k)
            self.addCleanup(self.w.settings.remove, k)
        self.w.canvas.select([])

    def test_radial_dialog_value_keeps_its_side(self):
        from vectordrive.ui import dim_dialog as DD
        for gap in (0.0, 1.0):
            r = radial(text_pos='dessus', text_offset=gap)
            dlg = DD.DimDialog(self.w, r.style, dim=r)
            self.addCleanup(dlg.deleteLater)
            v = dlg.value()
            self.assertEqual(v.style.text_pos, 'dessus', 'avant : rendu à « »')
            self.assertEqual(text_box(v), text_box(r), gap)                              # même dessin, écart 0 compris
            self.assertEqual(dlg.changed(), {})

    def test_radial_double_click_leaves_next_dims_alone(self):
        from vectordrive.ui import dim_dialog as DD
        s = self.w.settings
        s.setValue('cotes/style', json.dumps({'text_pos': 'dessous', 'diameter': False}))
        g = D.group(radial(text_pos='dessus', text_offset=0.0, diameter=True))
        self.w.canvas.doc.add(g)
        before = text_box(D.dim_of(g))
        dlg = self.w.edit_dim(g, exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        dlg.set_field('symbol', 3.0)
        dlg.accept()
        d = D.dim_of(g)
        self.assertEqual((d.style.text_pos, d.style.symbol), ('dessus', 3.0))
        self.assertEqual(text_box(d), before, 'avant : le texte passait dans la ligne')
        st = DD.default_style(s)
        self.assertEqual(st.text_pos, 'dessous', 'avant : le côté des prochaines cotes effacé')
        self.assertFalse(st.diameter, 'avant : les prochaines radiales en diamètre')
        self.assertEqual(st.symbol, 3.0)                                                 # le reste : comme avant

    def test_quick_dims_written_only_when_changed(self):
        from vectordrive.ui import dim_dialog as DD
        dlg = self.w.dims_settings(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        dlg.accept()
        self.assertIsNone(self.w.settings.value('cad/quick_dims'), 'avant : écrite à chaque OK')
        dlg = self.w.dims_settings(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        dlg.quick['step'].setValue(4.0)
        dlg.accept()
        self.assertEqual(DD.quick_settings(self.w.settings)['step'], 4.0)


if __name__ == '__main__':
    unittest.main()
