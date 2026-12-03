"""Round « rcote5 » : suite des rounds 1248, 1251, 1255 et 1258 (demande du 02/12 : « Cotation et cotations rapides
totalement parametrables (fleches textes et décalages unités) user (click droit bouton) »), après relecture : les
côtés sans effet sur une cote radiale, à écart 0 aussi ; mêmes réglages, même dessin pour une radiale des cotes
sélectionnées ; position choisie exprès au double-clic d'une radiale gardée pour les prochaines cotes."""
import copy
import json
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcote5.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import dims as D  # noqa: E402
from vectordrive.core.document import Document  # noqa: E402

app = QApplication.instance() or QApplication([])
KEYS = ('cotes/style', 'cad/quick_dims', 'cad/cotes_auto', 'cotes_auto/modeles')


def radial(**kw):
    return D.Dim('radiale', [(0.0, 0.0), (10.0, 0.0)], 5.0, D.DimStyle(**kw))


def text_box(dim):
    """Encombrement du texte dans la police d'origine (hors écran, la fenêtre rend « Sans Serif », sans contours)."""
    d = copy.deepcopy(dim)
    d.style.font = D.DimStyle().font
    return D.build(d)[2].bbox()


def shapes(g):
    return [(len(ch.path.contours), ch.path.bbox()) for ch in g.children]


class RadialSides(unittest.TestCase):
    def test_no_side_on_a_radial_even_at_gap_zero(self):
        for gap in (0.0, 1.0, 2.5):
            plain = text_box(radial(text_offset=gap))
            for pos in ('dessus', 'dessous'):
                self.assertEqual(text_box(radial(text_pos=pos, text_offset=gap)), plain,
                                 f'avant : « {pos} » à écart {gap} déplaçait le texte')
        self.assertEqual(D.text_place(D.DimStyle(text_pos='dessus', text_offset=0.0), 'radiale'), 'ligne')
        self.assertEqual(D.text_place(D.DimStyle(text_pos='dessus', text_offset=0.0)), 'dessus')   # les autres

    def test_existing_vdz_keeps_its_drawing(self):
        from vectordrive.io import native
        self.assertEqual(D.text_place(D.DimStyle(text_pos='dessous', text_offset=0.0), 'radiale'), 'ligne')
        g = D.group(radial(text_offset=1.0))                       # dessin écrit, définition d'un autre réglage
        g.extra[D.KEY] = D.to_dict(radial(text_pos='dessus', text_offset=0.0))
        doc = Document()
        doc.add(g)
        f = os.path.join(tempfile.mkdtemp(), 'rayon.vdz')
        native.write(doc, f)
        back = next(it for L in native.read(f).layers for it in L.items if D.dim_of(it) is not None)
        self.assertEqual(shapes(back), shapes(g))                  # relu tel quel : rien n'est recalculé
        self.assertEqual(back.extra[D.KEY], g.extra[D.KEY])

    def test_restyled_radial_draws_like_a_new_one(self):
        from vectordrive.ui import dim_dialog as DD
        for old, new in ((D.DimStyle(text_offset=1.0), D.DimStyle(text_pos='dessus', text_offset=0.0)),
                         (D.DimStyle(text_pos='ligne'), D.DimStyle(text_pos='dessus', text_offset=1.0)),
                         (D.DimStyle(text_pos='centre'), D.DimStyle(text_pos='dessous', text_offset=2.0))):
            st = DD.restyled(old, new, 'radiale')
            self.assertEqual(st.text_pos, new.text_pos, 'avant : l’ancienne position gardée')
            got = radial()
            got.style = st
            self.assertEqual(text_box(got), text_box(radial(**{k: getattr(new, k) for k in
                                                               ('text_pos', 'text_offset')})))
        st = DD.restyled(D.DimStyle(text_pos='dessous'), D.DimStyle(text_pos='dessus'), 'radiale')
        self.assertEqual(st.text_pos, 'dessous')                   # un côté pour un côté : le sien, même dessin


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

    def test_position_chosen_on_a_radial_reaches_next_dims(self):
        from vectordrive.ui import dim_dialog as DD
        s = self.w.settings
        for pos in ('centre', 'ligne'):
            s.setValue('cotes/style', json.dumps({'text_pos': 'dessous'}))
            g = D.group(radial(text_pos='dessus'))
            self.w.canvas.doc.add(g)
            dlg = self.w.edit_dim(g, exec_dialog=False)
            self.addCleanup(dlg.deleteLater)
            dlg.set_field('text_pos', pos)
            dlg.accept()
            self.assertEqual(D.dim_of(g).style.text_pos, pos)
            self.assertEqual(DD.default_style(s).text_pos, pos, 'avant : le choix exprès perdu')
        s.setValue('cotes/style', json.dumps({'text_pos': 'dessous'}))
        g = D.group(radial(text_pos='dessus'))
        self.w.canvas.doc.add(g)
        dlg = self.w.edit_dim(g, exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        dlg.set_field('symbol', 3.0)                               # sans choix de position : celle d'avant gardée
        dlg.accept()
        self.assertEqual(DD.default_style(s).text_pos, 'dessous')


if __name__ == '__main__':
    unittest.main()
