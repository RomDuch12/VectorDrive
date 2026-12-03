"""Round « rcote3 » : suite des rounds 1248 et 1251 (demande du 02/12 : « Cotation et cotations rapides totalement
parametrables (fleches textes et décalages unités) user (click droit bouton) »), après relecture : cotes automatiques
gardées seulement si changées (modèle prérempli), texte d'un côté posé sur une hauteur fixe, préfixe et suffixe
appliqués s'ils sont changés (vides compris) et plus repris d'une cote posée, côtés sans effet sur un rayon, rien
d'écrit sans changement."""
import json
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcote3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import dims as D  # noqa: E402
from vectordrive.core import geom  # noqa: E402

app = QApplication.instance() or QApplication([])
KEYS = ('cotes/style', 'cad/quick_dims', 'cad/cotes_auto', 'cotes_auto/modeles')
H, GAP = 3.5, 1.0                                        # hauteur et écart du texte d'origine


def placed(dim, off, ang):
    """Encombrement attendu du texte : posé au milieu de la ligne de cote, à `off` le long de sa normale, tourné de
    `ang` (ligne de base fixe)."""
    from vectordrive.core import text as T
    st = dim.style
    t = T.layout(dim.label(), st.font, st.text_height, align='center')
    u = D._direction(dim)
    n = (-u[1], u[0])
    p1, p2 = dim.points[0], dim.points[1]
    o1 = dim.offset
    a = (p1[0] + n[0] * o1, p1[1] + n[1] * o1)
    o2 = (a[0] - p2[0]) * n[0] + (a[1] - p2[1]) * n[1]
    b = (p2[0] + n[0] * o2, p2[1] + n[1] * o2)
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    m = geom.Affine.translation(mid[0] + n[0] * off, mid[1] + n[1] * off) @ geom.Affine.rotation(ang)
    return t.transformed(m).bbox(), t.bbox()


def got(dim):
    return D.build(dim)[2].bbox()


class Sides(unittest.TestCase):
    def check(self, dim, off, ang):
        want, _ = placed(dim, off, ang)
        have = got(dim)
        for x, y in zip(have, want):
            self.assertAlmostEqual(x, y, 6, (dim.kind, dim.offset, dim.style.text_pos, have, want))

    def test_chain_baselines_aligned(self):
        st = dict(decimals=1, zeros=False)
        for pos, off in (('dessus', GAP), ('dessous', -GAP - H)):
            ten = D.Dim('horizontale', [(0.0, 0.0), (10.0, 0.0)], 8.0, D.DimStyle(text_pos=pos, **st))
            odd = D.Dim('horizontale', [(10.0, 0.0), (22.5, 0.0)], 8.0, D.DimStyle(text_pos=pos, **st))
            self.assertEqual((ten.label(), odd.label()), ('10', '12,5'))
            self.check(ten, off, 0.0)
            self.check(odd, off, 0.0)                                                   # avant : la virgule le poussait

    def test_horizontal_under_the_object(self):
        for pos, off in (('dessus', -GAP - H), ('dessous', GAP)):                       # côté extérieur : dessous
            self.check(D.Dim('horizontale', [(0.0, 0.0), (12.5, 0.0)], -10.0, D.DimStyle(text_pos=pos)), off, 0.0)

    def test_vertical_dims_both_sides(self):
        for offset, pos, off in ((10.0, 'dessus', GAP), (10.0, 'dessous', -GAP - H),
                                 (-10.0, 'dessus', -GAP - H), (-10.0, 'dessous', GAP)):
            d = D.Dim('verticale', [(0.0, 0.0), (0.0, 12.5)], offset, D.DimStyle(text_pos=pos))
            self.check(d, off, 90.0)
            b = got(d)
            line = -offset                                                               # n = (-1, 0)
            far = (b[2] < line) if offset > 0 else (b[0] > line)
            self.assertEqual(far, pos == 'dessus', (offset, pos, b))

    def test_reversed_negative_offset(self):
        d = D.Dim('libre', [(12.5, 0.0), (0.0, 0.0)], -10.0, D.DimStyle(text_pos='dessus'))   # n = (0, -1) : y = 10
        self.check(d, -GAP, 0.0)                                                         # texte retourné, au-dessus
        self.assertGreater(got(d)[1], 10.0)
        d.style.text_pos = 'dessous'
        self.check(d, GAP + H, 0.0)
        self.assertLess(got(d)[3], 10.0)

    def test_horizontal_text_on_a_vertical_dim(self):
        for pos in ('dessus', 'dessous'):
            d = D.Dim('verticale', [(0.0, 0.0), (0.0, 12.5)], 30.0,
                      D.DimStyle(text_pos=pos, orientation='horizontale'))
            _w, tb = placed(d, 0.0, 0.0)
            off = GAP + tb[2] if pos == 'dessus' else -GAP + tb[0]                       # largeur réelle, à plat
            self.check(d, off, 0.0)
            b = got(d)
            if pos == 'dessus':
                self.assertAlmostEqual(b[2], -30.0 - GAP, 6)
            else:
                self.assertAlmostEqual(b[0], -30.0 + GAP, 6)
        d.style.text_pos = 'dessous'                                                     # et la virgule ne joue pas
        d.points = [(0.0, 0.0), (0.0, 10.0)]
        d.style.decimals, d.style.zeros = 1, False
        _w, tb = placed(d, 0.0, 0.0)
        self.check(d, -GAP + tb[0], 0.0)
        self.check(D.Dim('verticale', [(0.0, 0.0), (0.0, 12.5)], -10.0, D.DimStyle(text_pos='dessous')), GAP, 90.0)

    def test_radial_ignores_the_sides(self):
        r = D.Dim('radiale', [(0.0, 0.0), (10.0, 0.0)], 5.0)
        base = got(r)
        for pos in ('dessus', 'dessous'):
            r.style.text_pos = pos
            self.assertEqual(got(r), base, pos)                                          # la règle d'avant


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

    def dialog(self):
        dlg = self.w.dims_settings(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_frame_group_kept_only_when_changed(self):
        s = self.w.settings
        s.setValue('cotes_auto/modeles', {'Plaque': {'gap': 15.0, 'h_side': 'dessus', 'width': True,
                                                     'height': False, 'v_side': 'droite', 'each': True,
                                                     'circles': False}})
        s.setValue('cad/cotes_auto', {'template': 'Plaque', 'gap': 3.0})
        dlg = self.dialog()
        self.assertEqual(dlg.frame['gap'].value(), 15.0, 'avant : pas les valeurs du modèle choisi')
        self.assertEqual(dlg.frame['h_side'].currentData(), 'dessus')
        self.assertFalse(dlg.frame['height'].isChecked())
        self.assertEqual((dlg.frame['gap'].minimum(), dlg.frame['gap'].decimals()), (-1e7, 4))
        dlg.set_field('decimals', 1)
        dlg.accept()
        self.assertEqual(s.value('cad/cotes_auto'), {'template': 'Plaque', 'gap': 3.0}, 'avant : modèle vidé')
        dlg = self.dialog()
        dlg.frame['gap'].setValue(-2.5)
        dlg.accept()
        raw = s.value('cad/cotes_auto')
        self.assertEqual((raw['template'], raw['gap'], raw['h_side']), ('', -2.5, 'dessus'))

    def test_prefix_applied_only_when_changed_even_empty(self):
        a = D.group(D.Dim('horizontale', [(0.0, 0.0), (20.0, 0.0)], 8.0, D.DimStyle(prefix='L=')))
        self.w.canvas.doc.add(a)
        self.w.settings.setValue('cotes/style', json.dumps({'prefix': 'P '}))
        self.w.canvas.select([a])
        dlg = self.dialog()
        self.assertEqual(dlg.style().prefix, 'P ')
        dlg.set_field('zeros', False)
        dlg.apply_sel.setChecked(True)
        dlg.accept()
        self.assertEqual(D.dim_of(a).label(), 'L=20', 'avant : « P 20 »')            # préfixe affiché, pas changé
        dlg = self.dialog()
        dlg.set_field('prefix', '')
        dlg.apply_sel.setChecked(True)
        dlg.accept()
        self.assertEqual(D.dim_of(a).label(), '20')                                       # effacé exprès

    def test_edit_leader_does_not_keep_its_text(self):
        from vectordrive.ui import dim_dialog as DD
        g = D.group(D.Dim('repere', [(0.0, 0.0), (10.0, 10.0)], 0.0, D.DimStyle(prefix='Note')))
        self.w.canvas.doc.add(g)
        self.w.settings.setValue('cotes/style', json.dumps({'suffix': ' env.'}))
        dlg = self.w.edit_dim(g, exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        dlg.set_field('text_height', 5.0)
        dlg.accept()
        st = DD.default_style(self.w.settings)
        self.assertEqual((st.prefix, st.suffix, st.text_height), ('', ' env.', 5.0), 'avant : « Note » repris')

    def test_radial_dialog_without_sides(self):
        from vectordrive.ui import dim_dialog as DD
        r = D.Dim('radiale', [(0.0, 0.0), (10.0, 0.0)], 5.0, D.DimStyle(text_pos='dessus'))
        dlg = DD.DimDialog(self.w, r.style, dim=r)
        self.addCleanup(dlg.deleteLater)
        w = dlg.widgets['text_pos']
        keys = [w.itemData(i) for i in range(w.count())]
        self.assertNotIn('dessus', keys, 'avant : choix sans objet pour un rayon')
        self.assertNotIn('dessous', keys)
        self.assertEqual(w.currentData(), '')
        lin = DD.DimDialog(self.w, D.DimStyle(), dim=D.Dim('horizontale', [(0, 0), (5, 0)], 5.0))
        self.addCleanup(lin.deleteLater)
        self.assertGreaterEqual(lin.widgets['text_pos'].findData('dessous'), 0)

    def test_nothing_written_without_change(self):
        from vectordrive.ui import dim_dialog as DD
        DD.save_changes(self.w.settings, {})
        DD.save_changes(self.w.settings, {'inspect': 'ronde'})                            # propre à une cote
        self.assertIsNone(self.w.settings.value('cotes/style'), 'avant : « {} » écrit')
        dlg = self.dialog()
        dlg.accept()
        self.assertIsNone(self.w.settings.value('cotes/style'))
        self.assertIsNone(self.w.settings.value('cad/cotes_auto'))
        self.assertIsNone(self.w.settings.value('cad/quick_dims'))                       # (round rcote4)


if __name__ == '__main__':
    unittest.main()
