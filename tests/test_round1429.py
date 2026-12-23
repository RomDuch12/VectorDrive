"""Round rdevbat (demande du 20/12) : « BaT Désignation déborde sur le champ à coté : choix user fit case, retour à la
ligne auto, taille police ; BaT représentation : Dos gravure prend plus de place que les logos eux-mêmes, sa place doit
étre à coté du logo 1:1 ; ajout possible vue iso (avec info user épaisseur totale, profondeur gravure) »."""
import tests  # noqa: F401  (dossiers du poste redirigés)
import dataclasses
import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdevbat.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402
from vectordrive.io import proof  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : textes qui débordent, dos aussi grand que la face, pas de vue isométrique'
LONG = 'Plaque signalétique gravée en creux, finition brossée satinée, quatre taraudages au dos, angles rabattus'
WORD = 'REFERENCE-SANS-AUCUNE-ESPACE-0123456789-0123456789-0123456789-0123456789'
BACK = {'on': True, 'w': 60.0, 'h': 30.0, 'ep': 3.0, 'trous': '4', 'filetage': 'M4', 'pos': 'entraxe', 'x': 42.0,
        'y': 18.0, 'dx': 0.0, 'dy': 0.0}
ISO = {'on': True, 'ep': 3.0, 'prof': 0.5, 'sens': 'creux'}
TEXTS = dict(client=LONG, reference=WORD, designation=LONG, material=LONG, bat_number=WORD, date=LONG, author=LONG,
             notes='')


def info(**kw):
    try:
        return proof.ProofInfo(**kw)
    except TypeError:
        raise AssertionError(BEFORE)


def doc_of(w=40.0, h=14.0, plate=None):
    d = Document()
    if plate:
        d.plate = Plate(width=plate[0], height=plate[1], thickness=3.0)
    d.add(Shape(path=geom.Path([geom.rect(0, 0, w, h)]), tool=1))
    return d


def cells(d, i):
    """[(texte, boîte)] des textes du cartouche, sa géométrie."""
    if not hasattr(proof, 'title_cells'):
        raise AssertionError(BEFORE)
    g = proof._geometry(d, i)
    seen = []
    real = proof._label

    def spy(s, *a, **k):
        p = real(s, *a, **k)
        seen.append((s, p.path.bbox()))
        return p
    with mock.patch.object(proof, '_label', spy):
        _prims, short = proof.title_cells(d, i, g)
    return seen, short, g


class Cartouche(unittest.TestCase):

    def test_nothing_leaves_its_cell(self):
        d = doc_of()
        for page in proof.PAGES:
            for orientation in ('portrait', 'paysage'):
                for mode in ({}, {'cell_text': 'lignes'}, {'cell_text': 'taille', 'cell_size': 5.0},
                             {'cell_text': 'taille', 'cell_size': 30.0, 'cell_unit': 'pt'}):
                    i = info(page=page, orientation=orientation, **TEXTS, **mode)
                    seen, _short, g = cells(d, i)
                    m, tw = g['margin'], g['PW'] - 2 * g['margin']
                    edges = [m + tw * k for k in (0, 0.42, 0.68, 1)]
                    top = m + g['title_h']
                    rows = [top]
                    for h in g['rows']:
                        rows.append(rows[-1] - h)
                    self.assertAlmostEqual(rows[-1], m)
                    for s, b in seen:
                        if not b:
                            continue
                        where = (page, orientation, mode, s)
                        col = [k for k in range(3) if edges[k] - 1e-6 <= b[0] < edges[k + 1]]
                        self.assertEqual(len(col), 1, where)
                        self.assertLessEqual(b[2], edges[col[0] + 1], where)        # jamais chez le voisin de droite
                        if col[0] < 2:                                              # ni dans la rangée d'à côté
                            self.assertTrue(any(lo - 0.01 <= b[1] and b[3] <= hi + 0.01
                                                for hi, lo in zip(rows, rows[1:])), (where, b, rows))
                    self.assertLess(g['title_h'], 0.6 * g['PH'])

    def test_short_texts_do_not_change(self):
        d = doc_of()
        seen, short, g = cells(d, info(client='Exemple', designation='Plaque', author='Auteur'))
        self.assertEqual((short, g['title_h'], g['rows']), ([], 31.5, [10.5] * 3))
        for s in ('Exemple', 'Plaque', 'Auteur'):
            self.assertAlmostEqual(dict(seen)[s][3] - dict(seen)[s][1],
                                   (lambda b: b[3] - b[1])(proof._label(s, 3.2, 0, 0).path.bbox()), 4)

    def test_fit_says_everything(self):
        seen, short, _g = cells(doc_of(), info(designation=LONG))
        words = ' '.join(s for s, _b in seen)
        self.assertNotIn('…', words)
        self.assertIn('angles rabattus', words)
        self.assertEqual(short, [])

    def test_wrapping_keeps_the_size_and_grows_the_cell(self):
        seen, short, g = cells(doc_of(), info(designation=LONG, cell_text='lignes'))
        self.assertGreater(g['rows'][2], 10.5)
        self.assertEqual([g['rows'][k] for k in (0, 1)], [10.5] * 2)
        self.assertEqual(short, [])
        self.assertEqual(g['area'][1], 10 + g['title_h'] + 14)                      # le dessin reste au-dessus
        line, first = next((s, b) for s, b in seen if s.startswith('Plaque'))
        ref = proof._label(line, 3.2, 0, 0).path.bbox()
        self.assertAlmostEqual(first[3] - first[1], ref[3] - ref[1], 1)

    def test_fixed_size_cuts_and_says_so(self):
        from vectordrive.io import proof_cells as CE
        i = info(designation=LONG, client='Exemple', cell_text='taille', cell_size=3.0)
        seen, short, _g = cells(doc_of(), i)
        self.assertEqual(short, ['Désignation'])
        self.assertTrue(any(s.startswith('Plaque') and s.endswith('…') for s, _b in seen))
        self.assertEqual(CE.warning(doc_of(), i), 'Cartouche, texte coupé : Désignation')
        self.assertEqual(CE.warning(doc_of(), dataclasses.replace(i, title_block=False)), '')
        with tempfile.TemporaryDirectory() as t:
            got = proof.write(doc_of(), pathlib.Path(t) / 'b.pdf', i)
        self.assertEqual(got.get('rappels'), ['Cartouche, texte coupé : Désignation'])
        big = proof._label('E', CE.points_to_mm(72, proof.FONT), 0, 0).path.bbox()          # 72 points : un pouce de corps
        self.assertTrue(17 < big[3] - big[1] < 19, big)

    def test_long_company_stays_off_the_second_logo(self):
        i = info(company='Entreprise ' * 20)
        seen = []
        real = proof._label
        with mock.patch.object(proof, '_label', lambda s, *a, **k: seen.append(real(s, *a, **k)) or seen[-1]):
            _p, PW, _PH = proof.build(doc_of(), i)
        self.assertLessEqual(max(p.path.bbox()[2] for p in seen if p.path.contours), PW - 10, BEFORE)


class Back(unittest.TestCase):
    """Le dos à côté du logo, à son échelle ; les logos gardent la plus grande place."""

    def zones(self, d, i):
        g = proof._geometry(d, i)
        prims = proof.back_prims(g['back'], g['back_area'], g.get('back_k', g['views'][0]['k']), proof.number_format(i))
        b = next(p for p in prims if p.fill_color == proof.BACK_COLOR).path.bbox()
        boxes = []
        for v in g['views']:
            x0, y0, x1, y1 = v['area']
            w, h = g['FW'] * v['k'] / 2, g['FH'] * v['k'] / 2
            boxes.append(((x0 + x1) / 2 - w, (y0 + y1) / 2 - h, (x0 + x1) / 2 + w, (y0 + y1) / 2 + h))
        whole = geom.bbox_union([p.path.bbox() for p in prims if p.path.contours])
        return g, b, boxes, whole

    def test_beside_the_real_size_view_at_its_scale(self):
        for page, orientation in (('A4', 'portrait'), ('A4', 'paysage'), ('A3', 'portrait'), ('Letter', 'portrait')):
            g, b, faces, _w = self.zones(doc_of(), info(page=page, orientation=orientation, back=dict(BACK)))
            self.assertEqual(g['views'][0]['k'], 1.0)
            self.assertAlmostEqual(b[2] - b[0], 60.0, 3)                            # 1:1, comme lui
            self.assertGreater(b[0], faces[0][2], BEFORE)                           # à sa droite
            self.assertAlmostEqual((b[1] + b[3]) / 2, (faces[0][1] + faces[0][3]) / 2, 3, BEFORE)
            self.assertEqual(len(faces), 2, BEFORE)                                 # et un agrandissement du logo
            big = faces[1]
            self.assertGreater((big[2] - big[0]) * (big[3] - big[1]), (b[2] - b[0]) * (b[3] - b[1]), BEFORE)

    def test_wide_logo_back_below(self):
        g, b, faces, _w = self.zones(doc_of(150, 20), info(orientation='portrait', back=dict(BACK, w=160.0)))
        self.assertEqual(g['views'][0]['k'], 1.0)
        self.assertLess(b[3], faces[0][1])
        g, b, faces, _w = self.zones(doc_of(20, 160), info(orientation='portrait', back=dict(BACK, w=30.0, h=170.0)))
        self.assertGreater(b[0], faces[0][2])                                       # très haut : à côté

    def test_the_back_yields_before_the_logo(self):
        d = doc_of(100, 60, plate=(160, 110))
        g, b, _f, _w = self.zones(d, info(orientation='portrait', back=dict(BACK, w=160.0, h=110.0)))
        self.assertEqual(g['views'][0]['k'], 1.0, BEFORE)                           # avant : les deux à 1:2
        self.assertAlmostEqual(b[2] - b[0], 80.0, 3)

    def test_never_enlarged_with_the_logo(self):
        for kw in ({'scale_mode': 'ajuster'}, {'scale_mode': 'normalisee'}, {'scale_mode': 'imposee', 'scale': 2.0}):
            g, b, faces, _w = self.zones(doc_of(), info(page='A3', back=dict(BACK), **kw))
            self.assertAlmostEqual(b[2] - b[0], 60.0, 3, (kw, BEFORE))
            self.assertGreater(faces[0][2] - faces[0][0], 79.0, kw)

    def test_views_never_overlap_nor_leave_the_page(self):
        shapes = ((40, 14), (12, 8), (150, 20), (20, 150), (100, 100), (260, 180), (500, 30), (5, 400))
        for page in proof.PAGES:
            for w, h in shapes:
                for kw in ({'scale_mode': 'vues'}, {'scale_mode': 'ajuster'}, {'scale_mode': 'reelle'},
                           {'scale_mode': 'normalisee'}):
                    for iso in ({}, dict(ISO)):
                        i = info(page=page, orientation='auto', iso=iso, back=dict(BACK, w=w + 10.0, h=h + 8.0,
                                                                                   x=w * 0.5, y=h * 0.5), **kw)
                        g, b, faces, whole = self.zones(doc_of(w, h), i)
                        where = (page, w, h, kw, iso)
                        boxes = faces + [b] + ([g['iso_area']] if iso else [])
                        for n, p in enumerate(boxes):
                            self.assertGreaterEqual(p[0], g['margin'], where)
                            self.assertLessEqual(p[2], g['PW'] - g['margin'], where)
                            self.assertGreaterEqual(p[1], g['margin'] + g['title_h'], where)
                            for q in boxes[n + 1:]:
                                self.assertFalse(p[0] < q[2] - 1e-6 and q[0] < p[2] - 1e-6 and p[1] < q[3] - 1e-6
                                                 and q[1] < p[3] - 1e-6, (where, p, q))
                        for f in faces:
                            self.assertFalse(whole[0] < f[2] and f[0] < whole[2] and whole[1] < f[3]
                                             and f[1] < whole[3], (where, whole, f))


class Iso(unittest.TestCase):

    def prims(self, d, **kw):
        from vectordrive.io import proof_iso as IS
        i = info(iso=dict(ISO, **kw))
        seen = []
        real = IS.prims

        def spy(*a, **k):
            seen.append(real(*a, **k))
            return seen[-1]
        with mock.patch.object(IS, 'prims', spy):
            proof.build(d, i)
        return seen[0] if seen else []

    def test_off_by_default(self):
        self.assertEqual(info().iso, {}, BEFORE)
        with mock.patch('vectordrive.io.proof_iso.prims', side_effect=AssertionError):
            proof.build(doc_of(), info(iso=dict(ISO, on=False)))

    def test_bad_values_drawn_nowhere_and_said(self):
        from vectordrive.io import proof_iso as IS
        for kw in (dict(prof=0.0), dict(ep=0.0), dict(prof=3.0)):
            self.assertEqual(IS.spec(info(iso=dict(ISO, **kw))), {})
            self.assertEqual(len(IS.warnings(info(iso=dict(ISO, **kw)))), 1)
        self.assertEqual(IS.warnings(info(iso=dict(ISO))), [])

    def test_both_numbers_are_written(self):
        for sens, word in (('creux', 'Gravure en creux : 0,5 mm'), ('relief', 'Gravure en relief : 0,5 mm')):
            seen = []
            real = proof._label
            with mock.patch.object(proof, '_label', lambda s, *a, **k: seen.append(s) or real(s, *a, **k)):
                proof.build(doc_of(), info(iso=dict(ISO, sens=sens)))
            self.assertIn('Épaisseur totale : 3 mm', seen)
            self.assertIn(word, seen)

    def painted(self, prims):
        """La couleur vue en un point de la page : la dernière primitive pleine qui le couvre."""
        def inside(path, x, y):
            n = 0
            for c in path.contours:
                pts = c.flatten()
                for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
                    if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                        n += 1
            return n % 2

        def at(x, y):
            got = [p.color for p in prims if p.fill and len(p.path.contours) and inside(p.path, x, y)]
            return got[-1] if got else None
        return at

    def test_hollow_shows_its_far_walls_only(self):
        from vectordrive.io import proof_iso as IS
        d = Document()
        d.plate = Plate(width=100, height=100, thickness=10.0)
        d.add(Shape(path=geom.Path([geom.rect(30, 30, 40, 40)]), tool=1))
        fmt = proof.number_format(info())
        stock = IS.stocks(d.plate, [], {}, (0, 0, 100, 100))
        shapes = [it.path for it in d.layers[0].items]
        for sens in ('creux', 'relief'):
            got = IS.prims({'on': True, 'ep': 10.0, 'prof': 5.0, 'sens': sens}, (0, 0, 200, 200), stock, shapes, fmt)
            s = 200 / (200 * IS.COS)
            u0, v1 = 100.0, max(p.path.bbox()[3] for p in got if p.fill and p.color != (0.25,) * 3)

            v1 += 5.0 * s if sens == 'relief' else 0.0                              # (le fond est le plus haut tracé)

            def page(x, y, z=0.0):
                return u0 + (x - y) * IS.COS * s, v1 - (200 - x - y) * IS.SIN * s + z * s
            at = self.painted(got)
            top, floor = IS._tone(1.0, False), IS._tone(IS.FLOOR if sens == 'creux' else 0.9, False)
            dz = 2.5
            if sens == 'creux':
                self.assertEqual(at(*page(15, 15)), top)
                self.assertEqual(at(*page(45, 45, -5)), floor)
                wall = at(*page(50, 70, -dz))                                       # la paroi du fond, vue de face
                self.assertNotIn(wall, (top, floor, None))
                self.assertEqual(at(*page(50, 29.0)), top)                          # celle de devant est cachée
            else:
                self.assertEqual(at(*page(50, 50)), top)
                self.assertEqual(at(*page(15, 15, -5)), floor)
                wall = at(*page(50, 30, -dz))                                       # la paroi de devant du relief
                self.assertNotIn(wall, (top, floor, None))
                self.assertEqual(at(*page(50, 69.0)), top)                          # celle du fond est cachée
            self.assertNotIn(at(*page(50, 0, -8)), (top, floor, None))              # le côté de la pièce

    def test_engraving_past_the_edge_stays_on_the_part(self):
        d = doc_of(40, 14, plate=(30, 30))
        got = self.prims(d)
        self.assertTrue(got)
        boxes = [p.path.bbox() for p in got if p.fill and p.width == 0 and p.color != (0.25,) * 3]
        self.assertTrue(boxes)
        w = max(b[2] for b in boxes) - min(b[0] for b in boxes)
        alone = [p.path.bbox() for p in self.prims(doc_of(10, 10, plate=(30, 30)))
                 if p.fill and p.width == 0 and p.color != (0.25,) * 3]
        self.assertAlmostEqual(w, max(b[2] for b in alone) - min(b[0] for b in alone), 3)

    def test_300_contours_quickly(self):
        d = Document()
        d.plate = Plate(width=200, height=150, thickness=3.0)
        cs = []
        for k in range(150):
            x, y = 8 + 12.5 * (k % 15), 8 + 13.5 * (k // 15)
            cs += [geom.circle((x, y), 5.0), geom.circle((x, y), 3.0)]
        d.add(Shape(path=geom.Path(cs), tool=1))
        self.prims(doc_of())                                                        # (modules chargés)
        t = time.perf_counter()
        got = self.prims(d)
        t = time.perf_counter() - t
        self.assertLess(t, 3.0)
        self.assertLess(len(got), 12000)

    def test_black_and_white_keeps_its_shades(self):
        from vectordrive.io import proof_iso as IS
        prims, _PW, _PH = proof.build(doc_of(), info(iso=dict(ISO), mono=True))
        greys = {p.color for p in prims if p.fill and p.width == 0.04}
        self.assertTrue(greys)
        self.assertTrue(all(r == g == b and 0 < r < 1 for r, g, b in greys))
        self.assertIn(IS._tone(1.0, True), {p.color for p in prims})


class Window(unittest.TestCase):

    def dialog(self, d, i):
        from vectordrive.ui.batdialog import BatDialog
        dlg = BatDialog(None, d, i)
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_choices_and_the_cut_note(self):
        dlg = self.dialog(doc_of(), info(designation=LONG, client='Exemple'))
        self.assertTrue(hasattr(dlg, 'cell_text'), BEFORE)
        self.assertTrue(dlg.cell_note.isHidden())
        self.assertFalse(dlg.cell_size.isEnabled())
        dlg.cell_text.setCurrentIndex(dlg.cell_text.findData('taille'))
        dlg.refresh()
        self.assertTrue(dlg.cell_size.isEnabled())
        self.assertIn('Désignation', dlg.cell_note.text())
        dlg.board.fold('cartouche', True)                                          # replié : dit sous l'aperçu
        self.assertIn('Désignation', dlg.alerts.text())
        was = proof.ProofInfo(cell_size=dlg.cell_size.value(), cell_unit='mm')
        dlg.cell_unit.setCurrentIndex(1)
        got = dlg.result_info()
        from vectordrive.io import proof_cells as CE
        self.assertEqual(got.cell_unit, 'pt')
        self.assertAlmostEqual(CE.fixed_size(got, proof.FONT), CE.fixed_size(was, proof.FONT), 1)
        preset = proof.preset_of(got)
        other = self.dialog(doc_of(), info())
        other.load_layout(preset)
        again = other.result_info()
        self.assertEqual((again.cell_text, again.cell_unit, again.cell_size), ('taille', 'pt', got.cell_size))

    def test_iso_values_stay_with_the_bat_not_on_the_computer(self):
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.deleteLater)
        w.canvas.doc.add(Shape(path=geom.Path([geom.rect(0, 0, 40, 14)]), tool=1))
        dlg = w._bat_window()
        self.assertFalse(dlg.iso_box.isChecked())
        self.assertTrue(dlg.iso_ep.isHidden() or not dlg.iso_ep.isVisibleTo(dlg.iso_box))     # repliée
        dlg.iso_box.setChecked(True)
        dlg.refresh()
        self.assertFalse(dlg.iso_note.isHidden())                                   # rien de renseigné : dit
        dlg.iso_ep.setValue(6)
        dlg.iso_prof.setValue(1.5)
        dlg.iso_sens.setCurrentIndex(dlg.iso_sens.findData('relief'))
        dlg.refresh()
        self.assertTrue(dlg.iso_note.isHidden())
        for k in w.settings.allKeys():                  # (laissés par un autre essai du même lot)
            if k.startswith('bat/cell'):
                w.settings.remove(k)
        self.addCleanup(lambda: [w.settings.remove(k) for k in w.settings.allKeys() if k.startswith('bat/')])
        w._bat_taken(dlg)
        self.assertEqual(w.canvas.doc.extra['bat']['iso'], {'on': True, 'ep': 6.0, 'prof': 1.5, 'sens': 'relief',
                                                              'miroir': True})      # (cochée d'office : 22/12)
        self.assertFalse([k for k in w.settings.allKeys() if k.startswith('bat/iso')])
        self.assertEqual(w.settings.value('bat/cell_text'), 'ajuster')              # la mise en page, elle, est retenue
        again = w._bat_window()
        self.assertTrue(again.iso_box.isChecked())
        self.assertEqual((again.iso_ep.value(), again.iso_sens.currentData()), (6.0, 'relief'))
        dlg.deleteLater()
        w.modified = False


if __name__ == '__main__':
    unittest.main()
