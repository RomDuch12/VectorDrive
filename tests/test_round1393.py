"""Round « raistroke » (demande du 17/12 : « à l'import des ai d'avoir le filaire + les contours fermés de l'épaisseur
indiquée dans l'ai comme dans vectorcraft »). PDF FABRIQUÉS ici : traits d'épaisseurs variées, bouts plats, ronds et
carrés, jointures en angle, arrondies et en biseau, limite d'angle, tirets et décalage, formes ouvertes et fermées,
trait + remplissage, matrices uniformes et non uniformes, état graphique nommé (gs), q/Q ; réglage F10 et repli sans
module natif."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'raistroke.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.core import pathops  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.io import pdf as pdf_io  # noqa: E402

PT = 25.4 / 72                                           # mm par point
A = PT * PT                                              # mm² par point²


def pdf(content: bytes, resources: bytes = b'<< >>', extra=()) -> bytes:
    """PDF d'une page de 600 × 600 pt au contenu donné (en points) ; `extra` : objets de plus, à partir du n° 5."""
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 600] /Contents 4 0 R /Resources ' + resources + b' >>',
            b'<< /Length %d >>\nstream\n' % len(content) + content + b'\nendstream', *extra]
    out, at = b'%PDF-1.6\n%\xe2\xe3\xcf\xd3\n', []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += b'%d 0 obj\n' % i + o + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1) + b''.join(b'%010d 00000 n \n' % a for a in at)
    return out + b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, xref)


class Base(unittest.TestCase):
    def setUp(self):
        from vectordrive.io import pdf_stroke
        self.ps = pdf_stroke
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix='raistroke_'))
        self.addCleanup(setattr, pdf_stroke, 'MODE', pdf_stroke.MODE)

    def read(self, content: bytes, mode: str, resources: bytes = b'<< >>', name='t.pdf', extra=()):
        self.ps.MODE = mode
        p = self.dir / name
        p.write_bytes(pdf(content, resources, extra))
        return pdf_io.read(p)

    def outlines(self, content: bytes, **kw):
        """Les formes du calque des contours (mode « les_deux »)."""
        doc = self.read(content, 'les_deux', **kw)
        lay = [L for L in doc.layers if L.name.endswith('contours des traits')]
        return lay[0].items if lay else []

    def area(self, items) -> float:
        return sum(pathops.area(it.path) for it in items)

    def bbox(self, items):
        bb = [it.path.bbox() for it in items]
        return (min(b[0] for b in bb), min(b[1] for b in bb), max(b[2] for b in bb), max(b[3] for b in bb))


class Modes(Base):
    LINE = b'10 w 100 100 m 200 100 l S\n'

    def test_filaire_d_office_rien_ne_change(self):
        """Réglage absent : le tracé seul, ouvert, sans remplissage, aucun extra resté, aucune remarque neuve."""
        self.assertEqual(self.ps.MODE, 'filaire')
        doc = self.read(self.LINE, 'filaire')
        self.assertEqual(len(doc.layers), 1)
        (sh,) = doc.layers[0].items
        self.assertFalse(sh.filled)
        self.assertFalse(sh.path.contours[0].closed)
        self.assertNotIn(self.ps.KEY, sh.extra)
        self.assertEqual(doc.report, [])

    def test_les_deux_calque_a_part(self):
        doc = self.read(self.LINE, 'les_deux')
        self.assertEqual([len(L.items) for L in doc.layers], [1, 1])
        self.assertTrue(doc.layers[1].name.endswith(' · contours des traits'))
        wire, (out,) = doc.layers[0].items[0], doc.layers[1].items
        self.assertFalse(wire.filled)
        self.assertTrue(out.filled and all(c.closed for c in out.path.contours))
        self.assertEqual(out.tool, wire.tool)
        self.assertAlmostEqual(pathops.area(out.path), 100 * 10 * A, delta=1e-3)
        self.assertIn('1 trait(s) repris en contours fermés', doc.report)

    def test_contours_seuls_et_trait_rempli(self):
        """« contours » : le tracé à trait seul est remplacé ; un tracé rempli et tracé garde sa surface."""
        doc = self.read(self.LINE + b'0 0 1 rg 4 w 300 300 50 50 re B\n', 'contours')
        (L,) = doc.layers
        filled = [it for it in L.items if it.filled]
        self.assertEqual(len(L.items), 3)                # trait → contours ; carré : surface + contours du trait
        self.assertTrue(all(isinstance(it, Shape) and it.filled for it in L.items))
        rings = [it for it in filled if len(it.path.contours) == 2]
        self.assertEqual(len(rings), 1)                  # le trait d'une forme fermée : extérieur + intérieur
        self.assertAlmostEqual(pathops.area(rings[0].path), (54 * 54 - 46 * 46) * A, delta=1e-3)

    def test_sans_trait_rien(self):
        """Trait nul (0 w), aplat seul, trait blanc : pas de contour, pas de calque en plus."""
        doc = self.read(b'0 w 10 10 m 90 10 l S\n10 10 40 40 re f\n1 1 1 RG 3 w 100 100 m 150 100 l S\n',
                        'les_deux')
        self.assertEqual(len(doc.layers), 1)


class Plume(Base):
    def test_bouts(self):
        """Bout plat, carré (dépasse d'une demi-épaisseur), rond (demi-cercles)."""
        flat = self.outlines(b'0 J 20 w 100 100 m 200 100 l S\n')
        square = self.outlines(b'2 J 20 w 100 100 m 200 100 l S\n')
        rnd = self.outlines(b'1 J 20 w 100 100 m 200 100 l S\n')
        self.assertAlmostEqual(self.area(flat), 2000 * A, delta=1e-3)
        self.assertAlmostEqual(self.area(square), 2400 * A, delta=1e-3)
        self.assertAlmostEqual(self.area(rnd), (2000 + 3.14159265 * 100) * A, delta=0.03)   # arcs en cubiques
        x0, y0, x1, y1 = self.bbox(square)
        self.assertAlmostEqual(x0, 90 * PT, places=4)
        self.assertAlmostEqual(x1, 210 * PT, places=4)
        self.assertAlmostEqual(y1 - y0, 20 * PT, places=4)

    def test_jointures(self):
        """Angle droit : en angle, le coin plein ; en biseau, un triangle de moins ; arrondi entre les deux."""
        path = b'20 w 100 100 m 200 100 l 200 200 l S\n'
        miter = self.area(self.outlines(b'0 j ' + path))
        bevel = self.area(self.outlines(b'2 j ' + path))
        rnd = self.area(self.outlines(b'1 j ' + path))
        self.assertAlmostEqual(miter - bevel, 50 * A, delta=1e-3)           # triangle de 10 × 10 / 2
        self.assertTrue(bevel < rnd < miter)
        self.assertAlmostEqual(miter - rnd, (100 - 3.14159265 * 25) * A, delta=6e-3)

    def test_limite_d_angle(self):
        """Angle très fermé : au-delà de la limite (M), biseau ; une limite haute laisse partir la pointe."""
        path = b'4 w 100 100 m 300 100 l 100 120 l S\n'                  # environ 5,7° entre les deux traits
        cut = self.bbox(self.outlines(b'10 M ' + path))
        spike = self.bbox(self.outlines(b'100 M ' + path))
        self.assertLess(cut[2], 303 * PT)
        self.assertGreater(spike[2], 330 * PT)

    def test_tirets(self):
        on = self.outlines(b'[10 10] 0 d 6 w 100 100 m 200 100 l S\n')
        self.assertEqual(sum(len(it.path.contours) for it in on), 5)
        self.assertAlmostEqual(self.area(on), 50 * 6 * A, delta=1e-3)
        shifted = self.outlines(b'[10 10] 5 d 6 w 100 100 m 200 100 l S\n')
        self.assertEqual(sum(len(it.path.contours) for it in shifted), 6)   # 5, 10, 10, 10, 10, 5
        self.assertAlmostEqual(self.area(shifted), 50 * 6 * A, delta=1e-3)

    def test_matrices(self):
        """Épaisseur réelle après la matrice : × 2 uniforme ; × 3 en x seulement (trait vertical épaissi, horizontal
        non)."""
        two = self.outlines(b'2 0 0 2 0 0 cm 5 w 50 50 m 100 50 l S\n')
        self.assertAlmostEqual(self.bbox(two)[3] - self.bbox(two)[1], 10 * PT, places=4)
        vert = self.outlines(b'3 0 0 1 0 0 cm 4 w 50 50 m 50 150 l S\n')
        hori = self.outlines(b'3 0 0 1 0 0 cm 4 w 50 50 m 100 50 l S\n')
        self.assertAlmostEqual(self.bbox(vert)[2] - self.bbox(vert)[0], 12 * PT, places=4)
        self.assertAlmostEqual(self.bbox(hori)[3] - self.bbox(hori)[1], 4 * PT, places=4)

    def test_etat_graphique_et_qQ(self):
        """« /GS0 gs » donne l'épaisseur ; q … Q rend la plume d'avant."""
        res = b'<< /ExtGState << /GS0 << /LW 8 /LC 2 >> >> >>'
        out = self.outlines(b'/GS0 gs 100 100 m 200 100 l S\n', resources=res)
        self.assertAlmostEqual(self.area(out), 108 * 8 * A, delta=1e-3)     # bout carré : 4 de chaque côté
        both = self.outlines(b'2 w q 10 w 100 100 m 200 100 l S Q 100 300 m 200 300 l S\n')
        self.assertEqual(sorted(round(self.area([it]) / A) for it in both), [200, 1000])

    def test_formulaire_herite_de_la_plume(self):
        """Un formulaire (Do, ce qu'Illustrator écrit souvent) peint avec la plume de la page qui l'appelle."""
        form = b'100 100 m 200 100 l S'
        obj = b'<< /Type /XObject /Subtype /Form /BBox [0 0 600 600] /Length %d >>\nstream\n' % len(form) + form \
            + b'\nendstream'
        out = self.outlines(b'6 w /Fm0 Do\n', resources=b'<< /XObject << /Fm0 5 0 R >> >>', extra=(obj,))
        self.assertAlmostEqual(self.area(out), 100 * 6 * A, delta=1e-3)

    def test_traits_qui_se_touchent_restent_a_part(self):
        """Comme VectorCraft : un tracé = une forme ; deux traits qui se croisent ne sont pas réunis, mais un tracé
        qui se recoupe l'est."""
        out = self.outlines(b'10 w 100 100 m 200 100 l S 150 50 m 150 150 l S\n')
        self.assertEqual(len(out), 2)
        (cross,) = self.outlines(b'10 w 100 100 m 200 100 l 150 50 m 150 150 l S\n')
        self.assertEqual(len(cross.path.contours), 1)
        self.assertAlmostEqual(pathops.area(cross.path), (1000 + 1000 - 100) * A, delta=1e-3)

    def test_repli_sans_module_natif(self):
        content = b'1 J 1 j 12 w 100 100 m 200 100 l 200 200 l S\n'
        native = self.area(self.outlines(content))
        with mock.patch.object(pathops, '_native', None):
            fallback = self.outlines(content)
        self.assertAlmostEqual(self.area(fallback), native, delta=native * 2e-3)


class Relecture(Base):
    """Relecture du 17/12."""
    BODY = b'2 w /G1 gs 0 0 1 RG 20 20 m 380 20 l S 1 0 0 rg 50 50 100 100 re f'

    def test_etats_graphiques_abimes_lus_comme_avant(self):
        """/ExtGState absent, en tableau, entrées fausses ; « d » faux : lu, sans remarque neuve, dans les 3 modes."""
        cases = [(self.BODY, b'<< /ExtGState 99 0 R >>'), (self.BODY, b'<< /ExtGState [1 2] >>'),
                 (self.BODY, b'<< /ExtGState << /G1 << /D 5 /LW (x) >> >> >>'),
                 (b'2 w 5 0 d 20 20 m 380 20 l S 1 0 0 rg 50 50 100 100 re f', b'<< >>')]
        for body, res in cases:
            for mode in self.ps.MODES:
                with self.subTest(res=res, mode=mode):
                    doc = self.read(body, mode, resources=res)
                    self.assertFalse([r for r in doc.report if 'opérateur' in r or 'ignoré' in r], doc.report)
                    self.assertEqual(sum(len(L.items) for L in doc.layers), 3 if mode == 'les_deux' else 2)
                    if mode == 'contours':
                        self.assertTrue(all(it.filled for L in doc.layers for it in L.items))

    def test_panique_du_moteur_repli_shapely(self):
        class Panic(BaseException):                      # comme pyo3_runtime.PanicException
            pass

        class Fake:
            def outline_stroke(self, *a):
                raise Panic('unwrap')
        with mock.patch.object(pathops, '_native', Fake()):
            out = self.outlines(b'10 w 100 100 m 200 100 l S\n')
        self.assertAlmostEqual(self.area(out), 1000 * A, delta=1e-3)

    def test_moteur_bloque_repli_sans_attendre(self):
        import threading
        gate = threading.Event()
        self.addCleanup(gate.set)

        class Stuck:
            def outline_stroke(self, *a):
                gate.wait(30)
                raise RuntimeError('trop tard')
        with mock.patch.object(pathops, '_native', Stuck()), mock.patch.object(pathops, 'NATIVE_TIMEOUT', 0.2):
            out = self.outlines(b'10 w 100 100 m 200 100 l S 10 w 100 300 m 200 300 l S\n')
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(self.area(out), 2000 * A, delta=1e-3)
        self.assertTrue(all(t.daemon for t in threading.enumerate() if t.name == 'traits'))

    def test_detourage_coupe_les_contours(self):
        """Un trait à moitié sous un détourage : seule la partie visible devient contour ; tout dehors : rien."""
        out = self.outlines(b'q 0 0 150 600 re W n 10 w 100 100 m 200 100 l S Q\n')
        self.assertAlmostEqual(self.area(out), 500 * A, delta=1e-3)
        self.assertLess(self.bbox(out)[2], 150 * PT + 1e-6)
        doc = self.read(b'q 0 0 50 50 re W n 10 w 100 100 m 200 100 l S Q\n', 'contours')
        self.assertTrue(all(not it.filled for L in doc.layers for it in L.items))

    def test_points(self):
        """Pointillés [0 n] : bout rond, des disques ; carré, des carrés ; plat, rien, sans remarque d'échec."""
        dots = self.outlines(b'[0 20] 0 d 1 J 6 w 100 100 m 210 100 l S\n')
        self.assertEqual(sum(len(it.path.contours) for it in dots), 6)       # 0, 20, 40, 60, 80, 100
        self.assertAlmostEqual(self.area(dots), 6 * 3.14159265 * 9 * A, delta=0.01)
        squares = self.outlines(b'[0 50] 0 d 2 J 8 w 100 100 m 210 100 l S\n')
        self.assertEqual(sum(len(it.path.contours) for it in squares), 3)    # 0, 50, 100
        self.assertAlmostEqual(self.area(squares), 3 * 64 * A, delta=1e-3)
        with mock.patch.object(pathops, '_native', None):                   # repli : les mêmes points
            self.assertAlmostEqual(self.area(self.outlines(b'[0 20] 0 d 1 J 6 w 100 100 m 210 100 l S\n')),
                                   self.area(dots), delta=1e-6)
        doc = self.read(b'[0 20] 0 d 0 J 8 w 100 100 m 210 100 l S\n', 'les_deux')
        self.assertEqual(len(doc.layers), 1)
        self.assertFalse([r for r in doc.report if 'sans contour' in r])

    def test_aplat_blanc_pose_dessus_recoupe_les_contours(self):
        out = self.outlines(b'10 w 100 100 m 200 100 l S 1 1 1 rg 150 80 100 40 re f\n')
        self.assertAlmostEqual(self.area(out), 500 * A, delta=1e-3)

    def test_resultat_natif_vide_recalcule(self):
        class Empty:
            def outline_stroke(self, *a):
                return []
        with mock.patch.object(pathops, '_native', Empty()):
            out = self.outlines(b'10 w 100 100 m 200 100 l S\n')
        self.assertAlmostEqual(self.area(out), 1000 * A, delta=1e-3)


class Reglage(Base):
    def test_option_f10(self):
        from vectordrive.ui import option_cards
        from vectordrive.ui.options import option_of
        o = option_of('import/traits')
        self.assertEqual(o.default, 'demander')          # 19/12 : le demander d'office (test du round « raipop »)
        self.assertEqual([c[0] for c in o.choices], ['demander', 'filaire', 'les_deux', 'contours'])
        keys = [k for cards in option_cards.CARDS.values() for _t, _i, ks in cards for k in ks]
        self.assertIn('import/traits', keys)

    def test_options_posent_le_mode(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            w.settings.setValue('import/traits', 'contours')
            w.apply_options()
            self.assertEqual(self.ps.MODE, 'contours')
        finally:
            w.settings.remove('import/traits')
            w.apply_options()
            w.close()
        self.assertEqual(self.ps.MODE, 'filaire')


if __name__ == '__main__':
    unittest.main()
