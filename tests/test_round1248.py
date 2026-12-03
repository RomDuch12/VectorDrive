"""Round « rcote » (demande du 02/12) : « Cotation et cotations rapides totalement parametrables (fleches textes et
décalages unités) user (click droit bouton) ». Réglages des prochaines cotes (flèches, textes, décalages, unités,
cotation rapide) dans une fenêtre ouverte par le clic droit sur Cote, Coter ou Cotation rapide ; cotes d'avant
inchangées dans les fichiers."""
import os
import tempfile
import unittest
from dataclasses import asdict
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcote.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QContextMenuEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QToolButton  # noqa: E402

from vectordrive.core import dims as D  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : ce réglage des cotes n’existait pas'


def lin(style=None, b=(40.0, 0.0), offset=10.0):
    return D.Dim('horizontale', [(0.0, 0.0), b], offset, style or D.DimStyle())


def bbox(path):
    return path.bbox()


def flat_at(path, y):
    """Les traits horizontaux de `path` à la hauteur `y` (morceaux de la ligne de cote)."""
    out = []
    for c in path.contours:
        b = geom.Path([c]).bbox()
        if b and abs(b[1] - y) < 1e-6 and abs(b[3] - y) < 1e-6 and b[2] - b[0] > 1.0:
            out.append(b)
    return out


class Labels(unittest.TestCase):
    def test_units_decimals_zeros_separator(self):
        self.assertTrue(hasattr(D, 'number'), BEFORE)
        self.assertEqual(lin(b=(12.5, 0)).label(), '12,50')                               # d'origine : inchangé
        self.assertEqual(lin(D.DimStyle(decimals=3, zeros=False), (12.5, 0)).label(), '12,5')
        self.assertEqual(lin(D.DimStyle(zeros=False), (12.0, 0)).label(), '12')
        self.assertEqual(lin(D.DimStyle(sep='.'), (12.5, 0)).label(), '12.50')
        self.assertEqual(lin(D.DimStyle(unit='cm'), (12.5, 0)).label(), '1,25 cm')
        self.assertEqual(lin(D.DimStyle(unit='cm', unit_show=False), (12.5, 0)).label(), '1,25')
        self.assertEqual(lin(D.DimStyle(unit='in', zeros=False), (38.1, 0)).label(), '1,5″')
        self.assertEqual(lin(D.DimStyle(prefix='L=', suffix=' env.', sep='.', zeros=False), (12.5, 0)).label(),
                         'L=12.5 env.')
        ang = D.Dim('angulaire', [(10, 0), (0, 0), (0, 10)], 5, D.DimStyle(zeros=False))
        self.assertEqual(ang.label(), '90°')
        self.assertEqual(D.number(-0.001, 2, zeros=False), '0')
        self.assertEqual(D.number(3.14159, 2, sep='?'), '3,14')                          # séparateur inconnu : virgule


class Geometry(unittest.TestCase):
    def test_arrow_opening(self):
        _l, plain = D._symbol('pleine', (0.0, 0.0), (1.0, 0.0), 2.5)
        self.assertAlmostEqual(bbox(geom.Path(plain))[3] - bbox(geom.Path(plain))[1], 0.9, 6)   # d'origine
        try:
            _l, wide = D._symbol('pleine', (0.0, 0.0), (1.0, 0.0), 2.5, 90.0)
        except TypeError:
            self.fail(BEFORE)
        b = bbox(geom.Path(wide))
        self.assertAlmostEqual(b[3] - b[1], 5.0, 6)
        filled = D.build(lin(D.DimStyle(arrow_angle=60.0)))[1]
        b = bbox(filled)
        self.assertAlmostEqual(b[3] - b[1], 2 * 2.5 * 0.5773502692, 4)                  # flèches de la cote
        _l, dot = D._symbol('point', (0.0, 0.0), (1.0, 0.0), 2.5, 90.0)               # sans effet sur un point
        self.assertAlmostEqual(bbox(geom.Path(dot))[2], 2.5 * 0.25, 4)

    def test_text_position(self):
        self.assertTrue(hasattr(D, 'TEXT_POS'), BEFORE)
        lines, _f, txt = D.build(lin())                                                 # ligne de cote à y = 10
        self.assertGreater(bbox(txt)[1], 10.0)                                          # d'origine : au-dessus
        self.assertEqual(len(flat_at(lines, 10.0)), 1)
        _l, _f, txt = D.build(lin(D.DimStyle(text_pos='dessous')))
        self.assertLess(bbox(txt)[3], 10.0)
        lines, _f, txt = D.build(lin(D.DimStyle(text_pos='centre')))
        self.assertLess(bbox(txt)[1], 10.0)
        self.assertGreater(bbox(txt)[3], 10.0)
        self.assertEqual(len(flat_at(lines, 10.0)), 1, 'centré sur la ligne entière')
        lines, _f, _t = D.build(lin(D.DimStyle(text_pos='ligne')))
        self.assertEqual(len(flat_at(lines, 10.0)), 2, 'dans la ligne : coupée')
        lines, _f, _t = D.build(lin(D.DimStyle(text_offset=0.0)))                      # d'origine : écart 0
        self.assertEqual(len(flat_at(lines, 10.0)), 2)

    def test_quick_step(self):
        pts = [(0.0, 0.0), (10.0, 0.0), (30.0, 0.0)]
        try:
            got = D.quick(pts, (0, 0, 30, 5), D.DimStyle(), 'base', 6.0, 5.0)
        except TypeError:
            self.fail(BEFORE)
        lines = sorted(d.points[0][1] + d.offset for d in got)
        self.assertEqual([round(v, 6) for v in lines], [-11.0, -6.0])
        auto = sorted(d.points[0][1] + d.offset for d in D.quick(pts, (0, 0, 30, 5), D.DimStyle(), 'base', 6.0))
        self.assertAlmostEqual(auto[1] - auto[0], 2.2 * 3.5, 6)                          # 0 : comme avant


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def old_dict(self):
        """Une cote telle qu'écrite avant : sans les réglages neufs."""
        self.assertTrue(hasattr(D, 'NEW'), BEFORE)
        st = {k: v for k, v in asdict(D.DimStyle()).items() if k not in D.NEW}
        return {'kind': 'horizontale', 'points': [[0.0, 0.0], [30.0, 0.0]], 'offset': 8.0, 'style': st}

    def drawing(self):
        doc = Document()
        old = self.old_dict()
        doc.add(D.group(D.from_dict(old)))
        st = D.DimStyle(arrow_angle=45.0, text_pos='dessous', zeros=False, sep='.', unit='cm', unit_show=False,
                        prefix='L ')
        doc.add(D.group(lin(st, (12.5, 0.0), 6.0)))
        return doc, old, st

    @staticmethod
    def found(doc):
        return [it for L in doc.layers for it in L.items if D.dim_of(it) is not None]

    def test_vdz_round_trip_and_old_dims_identical(self):
        from vectordrive.io import native
        doc, old, st = self.drawing()
        self.assertEqual(self.found(doc)[0].extra[D.KEY], old)                           # rien d'ajouté à l'ancienne
        f = os.path.join(self.dir, 'cotes.vdz')
        native.write(doc, f)
        back = self.found(native.read(f))
        self.assertEqual(back[0].extra[D.KEY], old)
        new = D.dim_of(back[1])
        for k in D.NEW:
            self.assertEqual(getattr(new.style, k), getattr(st, k), k)
        self.assertEqual(new.label(), 'L 1.25')
        g = back[0]
        D.rebuild(g, D.dim_of(g))                                                         # recalculée : la même
        self.assertEqual(g.extra[D.KEY], old)

    def test_vnd_with_its_companion(self):
        from vectordrive.io import companion, registry
        doc, old, st = self.drawing()
        f = os.path.join(self.dir, 'cotes.vnd')
        registry.save_document(doc, f)
        companion.sync(doc, f)
        back = self.found(companion.open_document(f))
        self.assertEqual(len(back), 2)
        self.assertEqual(back[0].extra[D.KEY], old)
        self.assertEqual(D.dim_of(back[1]).style, st)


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
        for k in ('cotes/style', 'cad/quick_dims', 'cad/cotes_auto'):      # au début aussi (round rcote3)
            self.w.settings.remove(k)
            self.addCleanup(self.w.settings.remove, k)
        self.w.canvas.select([])

    def button(self, key):
        return next((b for b in self.w.ribbon.findChildren(QToolButton) if b.defaultAction() is self.w.A.get(key)),
                    None)

    def right_click(self, btn):
        """Le vrai menu du bouton (celui du ruban), construit sans l'attendre."""
        menus = []
        real = type(self.w)._ribbon_button_menu

        def no_wait(w, *a, **k):
            k['exec_menu'] = False
            menus.append(real(w, *a, **k))
            return menus[-1]
        with mock.patch.object(type(self.w), '_ribbon_button_menu', autospec=True, side_effect=no_wait):
            QApplication.sendEvent(btn, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(2, 2),
                                                          btn.mapToGlobal(QPoint(2, 2))))
        self.assertEqual(len(menus), 1)
        self.addCleanup(menus[0].deleteLater)
        return menus[0]

    def test_right_click_quick_and_smart_dims(self):
        from vectordrive.ui import dim_dialog as DD
        for key in ('quick_dims', 'smart_dims', 'tool_dim'):
            btn = self.button(key)
            self.assertIsNotNone(btn, key)
            m = self.right_click(btn)
            first = m.defaultAction()
            self.assertIsNotNone(first, BEFORE + ' : ' + key)
            self.assertTrue(first.text().startswith('Réglages de'), first.text())
            seen = []

            def fake_exec(d):
                seen.append(d)
                d.set_field('sep', '.')
                d.set_field('arrow_angle', 40.0)
                d.set_field('text_pos', 'dessous')
                d.quick['step'].setValue(5.0)
                d.quick['gap'].setValue(4.0)
                return QDialog.DialogCode.Accepted
            with mock.patch.object(DD.DimDialog, 'exec', fake_exec):
                first.trigger()
            self.assertEqual(len(seen), 1, key)
            self.assertEqual(seen[0].windowTitle(), 'Options de cotation')
            st = DD.default_style(self.w.settings)
            self.assertEqual((st.sep, st.arrow_angle, st.text_pos), ('.', 40.0, 'dessous'), key)
            q = DD.quick_settings(self.w.settings)
            self.assertEqual((q['step'], q['gap']), (5.0, 4.0), key)
            self.w.settings.remove('cotes/style')
            self.w.settings.remove('cad/quick_dims')

    def test_settings_reach_new_and_selected_dims(self):
        from vectordrive.ui import dim_dialog as DD
        c = self.w.canvas
        a = D.group(lin(b=(20.0, 0.0)))
        r = D.group(D.Dim('radiale', [(50.0, 0.0), (55.0, 0.0)], 4.0, D.DimStyle(diameter=True)))
        for g in (a, r):
            c.doc.add(g)
        c.select([a, r])
        dlg = self.w.dims_settings(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        self.assertIsNotNone(dlg.apply_sel, BEFORE)
        self.assertIn('2', dlg.apply_sel.text())
        dlg.set_field('zeros', False)
        dlg.set_field('suffix', ' mm')
        dlg.apply_sel.setChecked(True)
        dlg.accept()
        self.assertEqual(D.dim_of(a).label(), '20 mm')
        self.assertEqual(D.dim_of(r).label(), 'Ø10 mm')                                    # le diamètre gardé
        self.assertFalse(DD.default_style(self.w.settings).zeros)                          # et les prochaines
        self.w.undo()
        self.assertEqual(D.dim_of(self.found_like(a)).label(), '20,00')

    def found_like(self, g):
        """La cote à la place de `g` après l'annulation (le dessin est rendu tel qu'avant)."""
        items = [it for L in self.w.canvas.doc.layers for it in L.items if D.dim_of(it) is not None]
        want = D.dim_of(g)
        return next(it for it in items if D.dim_of(it).kind == want.kind
                    and [tuple(p) for p in D.dim_of(it).points] == [tuple(p) for p in want.points])

    def test_quick_dims_uses_its_step(self):
        c = self.w.canvas
        items = [Shape(path=geom.Path([geom.circle((x, 10.0), 1.0)])) for x in (0.0, 10.0, 30.0)]
        for it in items:
            c.doc.add(it)
        c.select(items)
        groups = self.w.quick_dims({'mode': 'base', 'gap': 6.0, 'step': 5.0})
        lines = sorted(round(D.dim_of(g).points[0][1] + D.dim_of(g).offset, 6) for g in groups
                       if D.dim_of(g).kind == 'horizontale')
        self.assertEqual(lines, [-2.0, 3.0], BEFORE)                                       # boîte à y0 = 9


if __name__ == '__main__':
    unittest.main()
