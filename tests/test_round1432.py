"""Round rbat22 (demande du 22/12) : « La plaque du dessin n'influe pas "dos de la gravure" et ses dim sont conservés au
sein du même fichier. BaT vue iso evider autour de la gravure et prendre en compte les coins rayonnés du brut, voire le
dessin du brut (sélectionnable dans le dessin) cartouche devis pas de case remarque, champ Etabli par (pas dans case
signature), suppr champs matiere & echelle & dimensions, Mentions BaT - à valider avant fab et logo taille +60%. Vue iso
par gravure »."""
import tests  # noqa: F401  (dossiers du poste redirigés)
import json
import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rbat22.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from vectordrive.core import brut as BR  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Group, Plate, Shape  # noqa: E402
from vectordrive.io import proof  # noqa: E402
from vectordrive.io import proof_iso as IS  # noqa: E402

app = QApplication.instance() or QApplication([])
ISO = {'on': True, 'ep': 6.0, 'prof': 1.0, 'sens': 'relief'}
BACK = {'on': True, 'w': 70.0, 'h': 40.0, 'ep': 6.0, 'trous': '2h', 'filetage': 'M4', 'pos': 'entraxe', 'x': 42.0}
BEFORE = 'avant le 22/12'


def rect(x, y, w, h, r=0.0):
    return Shape(path=geom.Path([geom.rect(x, y, w, h, r)]), tool=1)


def group(x, y, w=40.0, h=16.0):
    return Group(children=[rect(x, y, 10, h), rect(x + 14, y, w - 14, h)])


def doc_of(*items, plate=None):
    d = Document()
    if plate:
        d.plate = Plate(width=plate[0], height=plate[1], thickness=3.0, corner_radius=plate[2] if len(plate) > 2 else 0.0)
    for it in items:
        d.add(it)
    return d


def info(**kw):
    return proof.ProofInfo(**kw)


def pieces(d, **kw):
    if not hasattr(IS, 'pieces'):
        raise AssertionError(BEFORE)
    g = proof._geometry(d, info(**kw))
    return g['pieces'], g['iso_notes']


def said(d, i):
    seen = []
    real = proof._label
    with mock.patch.object(proof, '_label', lambda s, *a, **k: seen.append((s, real(s, *a, **k))) or seen[-1][1]):
        proof.build(d, i)
    return seen


def box(paths):
    return tuple(round(v, 3) for v in geom.bbox_union([p.bbox() for p in paths]))


def logo(w=200, h=100):
    f = os.path.join(tempfile.mkdtemp(), 'logo.png')
    q = QImage(w, h, QImage.Format.Format_RGB32)
    q.fill(QColor('#204080'))
    q.save(f)
    return f


def ref_of(d, it, n=0):
    return next(r for r, _c in IS.outlines(d) if r[0] == it.id and r[1] == n)


class TitleBlock(unittest.TestCase):

    def test_only_the_wanted_cells(self):
        d = doc_of(rect(0, 0, 40, 14), plate=(60, 30))
        d.plate.material = 'Laiton'
        i = info(client='Client', reference='R', designation='D', material='Matiere', author='Auteur', notes='Remarque')
        seen = said(d, i)
        words = [s for s, _p in seen]
        for gone in ('Remarques', 'Remarque', 'Matière', 'Matiere', 'Laiton', 'Dimensions', 'Échelle', '60 × 30 mm × ép. 3'):
            self.assertNotIn(gone, words, BEFORE)
        for name in ('Client', 'Référence', 'Désignation', 'Date', 'BAT n°', 'Établi par', 'BON POUR ACCORD', 'Auteur'):
            self.assertIn(name, words)

    def test_author_out_of_the_signature_cell(self):
        seen = {s: p.path.bbox() for s, p in said(doc_of(rect(0, 0, 40, 14)), info(author='Auteur'))}
        self.assertLess(seen['Auteur'][2], seen['BON POUR ACCORD'][0], BEFORE)
        self.assertLess(seen['Établi par'][2], seen['BON POUR ACCORD'][0])

    def test_the_scale_stays_on_the_drawing(self):
        for mode, want in (('vues', 'Taille réelle 1:1'), ('reelle', 'Échelle 1:1'), ('imposee', 'Échelle 2:1')):
            seen = {s: p.path.bbox() for s, p in said(doc_of(rect(0, 0, 40, 14)), info(scale_mode=mode, scale=2.0))}
            self.assertIn(want, seen, BEFORE)
            self.assertGreater(seen[want][1], 60)                               # au-dessus du dessin, pas au cartouche

    def test_logo_and_mention_60_percent_larger(self):
        self.assertAlmostEqual(proof.LOGO_H, 16.0, msg=BEFORE)
        self.assertAlmostEqual(proof.LOGO_W, 72.0)
        ref = proof._label('BAT — à valider avant fabrication', 2.2, 0, 0).path.bbox()
        for kw in ({}, {'logo': logo()}, {'logo': logo(), 'logo2': logo(100, 100), 'company': 'Entreprise'}):
            b = next(p.path.bbox() for s, p in said(doc_of(rect(0, 0, 40, 14)), info(**kw)) if s.startswith('BAT —'))
            self.assertAlmostEqual((b[2] - b[0]) / (ref[2] - ref[0]), 1.6, 2)

    def test_header_never_overlaps(self):
        """Logos très larges, tous formats : la mention entre eux, le dessin et son échelle dessous."""
        for page in proof.PAGES:
            for orientation in ('portrait', 'paysage'):
                for a, b in ((logo(900, 100), logo(900, 100)), (logo(900, 100), ''), ('', logo(100, 100))):
                    i = info(page=page, orientation=orientation, logo=a, logo2=b, company='Entreprise très longue ' * 4)
                    seen = []
                    real = proof._label
                    with mock.patch.object(proof, '_label', lambda s, *x, **k: seen.append((s, real(s, *x, **k)))
                                           or seen[-1][1]):
                        prims, PW, PH = proof.build(doc_of(rect(0, 0, 400, 300)), i)
                    logos = [proof._prims_box([p]) for p in prims if p.image is not None]
                    head = [p.path.bbox() for s, p in seen if s.startswith(('Entreprise', 'BAT —', 'avant'))]
                    view = next(p.path.bbox() for s, p in seen if s.startswith('Réduction'))
                    where = (page, orientation, bool(a), bool(b))
                    self.assertGreaterEqual(len(head), 2, where)
                    for t in head + logos:
                        self.assertGreater(t[1], view[3], where)
                        self.assertGreaterEqual(t[0], i.margin, where)
                        self.assertLessEqual(t[2], PW - i.margin, where)
                    for t in head:
                        for g in logos:
                            self.assertTrue(t[2] <= g[0] or t[0] >= g[2], (where, t, g))

    def test_old_settings_and_presets_read(self):
        from vectordrive.ui.batdialog import BatDialog
        dlg = BatDialog(None, doc_of(rect(0, 0, 40, 14)), info(material='Laiton', notes='vieille'))
        self.addCleanup(dlg.deleteLater)
        self.assertFalse(hasattr(dlg, 'notes'), BEFORE)
        self.assertNotIn('material', dlg.edits)
        dlg.load_layout({'page': 'A3', 'notes': 'x', 'material': 'y', 'cell_text': 'lignes', 'title_block': True})
        got = dlg.result_info()
        self.assertEqual((got.page, got.cell_text, got.material), ('A3', 'lignes', 'Laiton'))      # rien de perdu


class Back(unittest.TestCase):

    def dialog(self, d, **kw):
        from vectordrive.ui.batdialog import BatDialog
        dlg = BatDialog(None, d, info(**kw))
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_the_plate_has_no_say(self):
        d = doc_of(rect(0, 0, 40, 14), plate=(300, 200))
        self.assertEqual(proof.back_defaults(d), {}, BEFORE)
        self.assertEqual(proof.back_warnings(info(back=dict(BACK)), d), [])
        dlg = self.dialog(d, back=dict(BACK))
        self.assertEqual((dlg.back_w.value(), dlg.back_h.value(), dlg.back_ep.value()), (70.0, 40.0, 6.0))
        self.assertEqual(self.dialog(d).back_w.value(), 0.0)
        self.assertEqual(self.dialog(d).iso_ep.value(), 3.0)                    # (l'épaisseur de la vue iso, si)

    def test_dimensions_stay_in_the_file(self):
        from vectordrive.io import registry
        d = doc_of(rect(0, 0, 40, 14), plate=(300, 200))
        self.assertTrue(proof.keep_doc_fields(d, info(client='C', back=dict(BACK, on=False, rayon=4.0))), BEFORE)
        self.assertEqual({k: proof.doc_back(d).get(k) for k in ('on', 'w', 'h', 'rayon')},
                         {'on': False, 'w': 70.0, 'h': 40.0, 'rayon': 4.0}, BEFORE)
        f = pathlib.Path(tempfile.mkdtemp()) / 'a.vdz'
        writer = next(x for x in registry.all_formats() if '.vdz' in x.extensions)
        writer.writer(d, f)
        again = writer.reader(f)
        dlg = self.dialog(again, back=proof.doc_back(again))
        self.assertEqual((dlg.back_box.isChecked(), dlg.back_w.value(), dlg.back_r.value()), (False, 70.0, 4.0))

    def test_a_client_does_not_change_them(self):
        from vectordrive.io import clients as CL
        with mock.patch.dict(os.environ, {'VECTORDRIVE_CLIENTS': tempfile.mkdtemp()}):
            CL.add(CL.folder(), 'A', dos=dict(BACK, w=100.0, h=50.0))
            CL.add(CL.folder(), 'B', dos=dict(BACK, w=80.0, h=30.0))
            CL.add(CL.folder(), 'C')
            dlg = self.dialog(doc_of(rect(0, 0, 40, 14)))
            size = lambda: (dlg.back_w.value(), dlg.back_h.value())             # noqa: E731
            pick = lambda n: dlg._client_chosen(dlg.client_book.findData(n))    # noqa: E731
            pick('A')
            self.assertEqual(size(), (100.0, 50.0))                             # rien de donné : celles du client
            pick('B')
            self.assertEqual(size(), (80.0, 30.0))
            pick('C')
            self.assertEqual(size(), (0.0, 0.0))
            dlg.back_w.setValue(61)                                             # tapées : elles restent
            dlg.back_h.setValue(31)
            pick('A')
            self.assertEqual(size(), (61.0, 31.0))
            self.assertEqual(dlg.back_holes.currentData(), '2h')

    def test_rounded_corners(self):
        i = info(back=dict(BACK, rayon=6.0))
        prims = proof.build(doc_of(rect(0, 0, 40, 14)), i)[0]
        b = next(p for p in prims if p.fill_color == proof.BACK_COLOR)
        self.assertGreater(len(b.path.contours[0].segments), 4, BEFORE)


class Iso(unittest.TestCase):

    def test_raised_and_hollowed_around_by_default(self):
        self.assertEqual(IS.read(info(iso={'on': True, 'ep': 5, 'prof': 1}))['sens'], 'relief', BEFORE)
        self.assertEqual(IS.read(info(iso=dict(ISO, sens='creux')))['sens'], 'creux')        # un ancien fichier
        d = doc_of(rect(10, 10, 20, 10))
        got = IS.prims(dict(ISO), (0, 0, 100, 100), [geom.Path([geom.rect(0, 0, 40, 30)])],
                       [it.path for it in d.layers[0].items], proof.number_format(info()))
        top = [p for p in got if p.color == IS._tone(1.0, False) and p.fill]
        self.assertEqual(len(top), 1)
        w = top[0].path.bbox()[2] - top[0].path.bbox()[0]
        whole = max(p.path.bbox()[2] for p in got if p.fill) - min(p.path.bbox()[0] for p in got if p.fill and p.width)
        self.assertAlmostEqual(w / whole, 30 / 70, 1)                           # seule la gravure est restée en haut

    def test_which_stock_and_its_corners(self):
        lone = rect(10, 10, 40, 14)
        d = doc_of(lone, plate=(100, 60, 5.0))
        got, _n = pieces(d, iso=dict(ISO))
        self.assertEqual(box(got[0]['stock']), (0, 0, 100, 60))
        self.assertGreater(len(got[0]['stock'][0].contours[0].segments), 4)     # coins de la plaque
        got, _n = pieces(d, iso=dict(ISO), back=dict(BACK, rayon=3.0))          # le brut du dos prime sur la plaque
        self.assertEqual(box(got[0]['stock']), (-5, -3, 65, 37))
        self.assertGreater(len(got[0]['stock'][0].contours[0].segments), 4)
        BR.make(lone, 50, 20)
        got, _n = pieces(d, iso=dict(ISO))
        self.assertEqual(box(got[0]['stock']), (5, 7, 55, 27))
        self.assertLessEqual(len(got[0]['stock'][0].contours[0].segments), 4)
        got, _n = pieces(d, iso=dict(ISO, rayon=4.0))
        self.assertGreater(len(got[0]['stock'][0].contours[0].segments), 4)     # le rayon donné
        got, _n = pieces(d, iso=dict(ISO, rayon=500.0))                         # trop grand : borné
        self.assertEqual(box(got[0]['stock']), (5, 7, 55, 27))

    def test_turned_stock_keeps_its_place(self):
        it = rect(0, 0, 40, 14)
        BR.make(it, 60, 30)
        it = it.transformed(geom.Affine.rotation(30))
        b = BR.of(it)
        self.assertEqual([round(v, 1) for v in IS.rounded(b['corners'], 0).bbox()], [round(v, 1) for v in BR.bbox(b)])
        r, sq = IS.rounded(b['corners'], 5.0).bbox(), BR.bbox(b)
        self.assertTrue(sq[0] < r[0] and r[2] < sq[2])

    def test_contour_chosen_in_the_drawing(self):
        outer, letter = rect(0, 0, 60, 30, 5.0), rect(20, 10, 20, 10)
        d = doc_of(outer, letter)
        got, _n = pieces(d, iso=dict(ISO))
        self.assertEqual(len(got[0]['paths']), 2)                               # d'office : gravé comme le reste
        ref = ref_of(d, outer)
        got, notes = pieces(d, iso=dict(ISO, contours=[ref]))
        self.assertEqual((box(got[0]['stock']), box(got[0]['paths']), notes), ((0, 0, 60, 30), (20, 10, 40, 20), []))
        outer.id = 'un-autre'                                                   # identifiant perdu : retrouvé à sa place
        got, notes = pieces(d, iso=dict(ISO, contours=[ref]))
        self.assertEqual((box(got[0]['stock']), notes), ((0, 0, 60, 30), []))
        d.layers[0].items.remove(outer)
        got, notes = pieces(d, iso=dict(ISO, contours=[ref]))
        self.assertEqual((len(got), len(notes)), (1, 1))                        # disparu : dit

    def test_contour_inside_a_single_path(self):
        both = Shape(path=geom.Path([geom.rect(20, 10, 20, 10), geom.rect(0, 0, 60, 30)]), tool=1)
        d = doc_of(both)
        got, _n = pieces(d, iso=dict(ISO, contours=[ref_of(d, both, 1)]))
        self.assertEqual((box(got[0]['stock']), box(got[0]['paths'])), ((0, 0, 60, 30), (20, 10, 40, 20)))
        self.assertEqual(len(both.path.contours), 2)                            # le dessin n'a pas changé

    def test_stock_edge_drawn_is_not_engraved(self):
        d = doc_of(rect(0, 0, 60, 30), rect(20, 10, 20, 10), plate=(60, 30))
        got, _n = pieces(d, iso=dict(ISO))
        self.assertEqual(box(got[0]['paths']), (20, 10, 40, 20))

    def test_bad_values_never_raise(self):
        self.assertEqual(IS.read(info(iso=dict(ISO, rayon='4,5'))).get('rayon'), 4.5, BEFORE)
        for bad in ('x', [1], [[1, 2]], [['a', 'b', 1, 2, 3, 4]], [['a', 0, float('nan'), 0, 1, 1]], {'a': 1}, None):
            self.assertNotIn('contours', IS.read(info(iso=dict(ISO, contours=bad))))
        self.assertNotIn('rayon', IS.read(info(iso=dict(ISO, rayon='abc'))))

    def test_one_view_per_engraving(self):
        d = doc_of(group(0, 0), group(60, 0), group(0, 40), rect(50, 41, 3, 3), plate=(300, 200))
        got, notes = pieces(d, iso=dict(ISO))
        self.assertEqual(([p['nom'] for p in got], notes), (['Gravure 1', 'Gravure 2', 'Gravure 3'], []))
        self.assertEqual(len(got[2]['paths']), 3)                               # l'objet seul, avec le groupe voisin
        self.assertLess(box(got[0]['stock'])[2], 60)                            # jamais la plaque de toutes
        words = [s for s, _p in said(d, info(iso=dict(ISO)))]
        for w in ('Gravure 1', 'Gravure 2', 'Gravure 3'):
            self.assertEqual(words.count(w), 1, BEFORE)
        self.assertEqual(words.count('Épaisseur totale : 6 mm'), 1)
        got, _n = pieces(d, iso=dict(ISO, seule=True))
        self.assertEqual(len(got), 1)
        got, _n = pieces(doc_of(rect(0, 0, 5, 5), rect(9, 0, 5, 5)), iso=dict(ISO))
        self.assertEqual(len(got), 1)                                           # des objets seuls : une gravure

    def test_groups_in_the_same_chosen_contour_are_one_part(self):
        a, b = rect(-5, -5, 110, 26), rect(-5, 35, 50, 26)
        d = doc_of(group(0, 0), group(60, 0), group(0, 40), a, b)
        got, notes = pieces(d, iso=dict(ISO, contours=[ref_of(d, a), ref_of(d, b)]))
        self.assertEqual(([p['nom'] for p in got], notes), (['Gravure 1 + 2', 'Gravure 3'], []))
        self.assertEqual([box(p['stock']) for p in got], [(-5, -5, 105, 21), (-5, 35, 45, 61)])

    def test_a_frame_around_several_is_said(self):
        d = doc_of(group(0, 0), group(60, 0), rect(-10, -10, 200, 60))
        got, notes = pieces(d, iso=dict(ISO))
        self.assertEqual((len(got), len(notes)), (2, 1))
        self.assertLess(box(got[0]['stock'])[2], 60)

    def test_the_selection_only(self):
        a, b = group(0, 0), group(60, 0)
        d = doc_of(a, b)
        self.assertEqual(len(proof._geometry(d, info(iso=dict(ISO)), [a])['pieces']), 1)

    def test_views_stay_on_the_page(self):
        for page in proof.PAGES:
            for n in (2, 5, 12, 15):
                for back in ({}, dict(BACK)):
                    d = doc_of(*(group(60 * (k % 4), 30 * (k // 4)) for k in range(n)))
                    i = info(page=page, iso=dict(ISO), back=back)
                    t = time.perf_counter()
                    g = proof._geometry(d, i)
                    self.assertLess(time.perf_counter() - t, 2.0)
                    where = (page, n, bool(back))
                    self.assertEqual(len(g['pieces']), min(n, IS.MOST), where)
                    self.assertEqual(len(g['iso_notes']), int(n > IS.MOST), where)
                    got = IS.sheet(g['iso'], g['iso_area'], g['iso_cols'], g['pieces'], proof.number_format(i))
                    b = geom.bbox_union([p.path.bbox() for p in got if p.path.contours])
                    self.assertGreaterEqual(b[1], g['margin'] + g['title_h'], where)
                    self.assertLessEqual(b[3], g['PH'] - g['margin'] - 14, where)
                    self.assertGreaterEqual(b[0], g['margin'], where)
                    self.assertLessEqual(b[2], g['PW'] - g['margin'], where)
                    v = g['views'][0]
                    m = proof.view_matrix(g, v)
                    f = g['frame']
                    x0, y0 = m.apply((f[0], f[1]))
                    x1, y1 = m.apply((f[2], f[3]))
                    self.assertFalse(b[0] < x1 and x0 < b[2] and b[1] < y1 and y0 < b[3], (where, b, (x0, y0, x1, y1)))


class Window(unittest.TestCase):

    def dialog(self, d, **kw):
        from vectordrive.ui.batdialog import BatDialog
        dlg = BatDialog(None, d, info(**kw))
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_choose_on_the_preview_then_in_the_menu(self):
        outer, letter = rect(0, 0, 60, 30, 5.0), rect(20, 10, 20, 10)
        d = doc_of(outer, letter)
        dlg = self.dialog(d, iso=dict(ISO))
        self.assertTrue(hasattr(dlg, 'iso_pick'), BEFORE)
        dlg.refresh()
        self.assertIsNone(dlg.preview.pick)
        dlg.iso_pick.setChecked(True)
        self.assertIsNotNone(dlg.preview.pick)
        _p, PW, PH = dlg._page
        w, h = dlg._preview_size()
        k = min((w - 16) / PW, (h - 16) / PH)
        g = proof._geometry(d, dlg.result_info())
        X, Y = proof.view_matrix(g, g['views'][0]).apply((10, 15))              # entre le bord et la lettre
        dlg.preview.pick((w - PW * k) / 2 + X * k, (h + PH * k) / 2 - Y * k)
        self.assertEqual([r[0] for r in dlg.iso_refs], [outer.id])
        self.assertIn('60 × 30', dlg.iso_brut.text())
        self.assertFalse(dlg.iso_r.isEnabled())
        menu = QMenu()
        dlg.fill_brut_menu(menu)
        acts = [a for a in menu.actions() if not a.isSeparator()]
        self.assertEqual([a.isChecked() for a in acts], [False, True])          # la lettre n'entoure rien : pas proposée
        kept = dlg.result_info()
        self.assertTrue(proof.keep_doc_fields(d, kept))
        json.dumps(d.extra['bat'])                                              # s'enregistre
        again = self.dialog(d, iso=proof.doc_back(d, proof.ISO_KEY))
        self.assertEqual([r[0] for r in again.iso_refs], [outer.id])
        acts[1].trigger()                                                       # un second choix l'enlève
        self.assertEqual(dlg.iso_refs, [])
        dlg.iso_box.setChecked(False)
        self.assertIsNone(dlg.preview.pick)                                     # vue décochée : plus de choix en cours

    def test_what_is_missing_is_said(self):
        d = doc_of(group(0, 0), group(60, 0), rect(-10, -10, 200, 60))
        dlg = self.dialog(d, iso=dict(ISO))
        dlg.refresh()
        self.assertFalse(dlg.iso_note.isHidden())
        dlg.iso_each.setChecked(False)
        dlg.refresh()
        self.assertTrue(dlg.iso_note.isHidden())
        self.assertTrue(dlg.result_info().iso['seule'])

    def test_pdf_written(self):
        d = doc_of(group(0, 0), group(60, 0))
        f = pathlib.Path(tempfile.mkdtemp()) / 'b.pdf'
        got = proof.write(d, f, info(iso=dict(ISO), back=dict(BACK), logo=logo(), author='Auteur'))
        self.assertNotIn('rappels', {k for k, v in got.items() if v})
        self.assertGreater(f.stat().st_size, 2000)
        self.assertEqual(len(proof._geometry(d, info(iso=dict(ISO))).get('pieces', ())), 2, BEFORE)


if __name__ == '__main__':
    unittest.main()
