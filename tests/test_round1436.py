"""Round rmiroir (demande du 22/12 au soir) : « BaT-3dview option miroir activée par défaut (stamping) »."""
import tests  # noqa: F401  (dossiers du poste redirigés)
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmiroir.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam.strategies import region  # noqa: E402
from vectordrive.core import geom, text  # noqa: E402
from vectordrive.core.document import Document, Group, Shape, Text  # noqa: E402
from vectordrive.core.geom import Affine  # noqa: E402
from vectordrive.io import proof  # noqa: E402
from vectordrive.io import proof_iso as IS  # noqa: E402

app = QApplication.instance() or QApplication([])
ISO = {'on': True, 'ep': 6.0, 'prof': 1.0, 'sens': 'relief'}
MIRROR = dict(ISO, miroir=True)
BACK = {'on': True, 'w': 70.0, 'h': 40.0, 'ep': 6.0, 'trous': '2h', 'filetage': 'M4', 'pos': 'entraxe', 'x': 42.0}
BEFORE = 'avant le 22/12 au soir'


def ell(x, y):
    """Un « L » : rien de symétrique."""
    pts = [(0, 0), (20, 0), (20, 5), (5, 5), (5, 30), (0, 30)]
    return Shape(path=geom.Path([geom.polyline([(x + u, y + v) for u, v in pts], True)]), tool=1)


def wedge():
    """Un brut dont le coin bas-droit est coupé."""
    return Shape(path=geom.Path([geom.polyline([(-5, -5), (30, -5), (45, 10), (45, 40), (-5, 40)], True)]), tool=2)


def word(s='RF', x=0.0, y=0.0):
    m = Affine.translation(x, y)
    return Text(text=s, font='Arial', size=8.0, matrix=m, outline=text.layout(s, 'Arial', 8.0).transformed(m))


def doc_of(*items):
    d = Document()
    for it in items:
        d.add(it)
    return d


def geo(d, iso, **kw):
    return proof._geometry(d, proof.ProofInfo(iso=dict(iso), **kw))


def drawn(paths):
    return region(list(paths), 0.01)


def flat(prims):
    return [(tuple(round(v, 4) for v in p.path.bbox()), p.color, p.fill) for p in prims if p.path.contours]


def labels(d, iso):
    said = []
    true = proof._label
    with mock.patch.object(proof, '_label', lambda s, *a, **k: said.append(s) or true(s, *a, **k)):
        proof.build(d, proof.ProofInfo(iso=dict(iso)))
    return said


class View(unittest.TestCase):
    def test_engraving_and_stock_turned_together(self):
        d = doc_of(ell(0, 0), wedge())
        b = d.layers[0].items[1].path.contours[0].bbox()
        ref = [d.layers[0].items[1].id, 0, *b]
        for sens in IS.SENSES:
            iso = dict(ISO, contours=[ref], sens=sens)
            right, turned = geo(d, iso)['pieces'][0], geo(d, dict(iso, miroir=True))['pieces'][0]
            m = Affine.mirror_y((b[0] + b[2]) / 2)
            self.assertTrue(turned.get('miroir'), BEFORE)
            for key in ('stock', 'paths'):
                want, got = drawn(p.transformed(m) for p in right[key]), drawn(turned[key])
                self.assertLess(want.symmetric_difference(got).area, 1e-6, key)
                self.assertGreater(drawn(right[key]).symmetric_difference(got).area, 20, key)

    def test_logo_and_back_do_not_change(self):
        d = doc_of(ell(0, 0))
        seen = {}
        for name, iso in (('droit', ISO), ('miroir', MIRROR)):
            with mock.patch.object(IS, 'sheet', lambda *a, **k: []):
                pages = proof.build(d, proof.ProofInfo(iso=dict(iso), back=dict(BACK)))
            seen[name] = flat(pages.prims if hasattr(pages, 'prims') else pages[0])
        self.assertTrue(seen['droit'])
        self.assertEqual(seen['droit'], seen['miroir'])
        self.assertTrue(geo(d, MIRROR, back=dict(BACK))['pieces'][0].get('miroir'), BEFORE)

    def test_the_page_does_not_say_it(self):                # « bat pas legende en miroir » (22/12)
        d = doc_of(ell(0, 0))
        for iso in (ISO, MIRROR, dict(ISO, miroir=False)):
            self.assertFalse([s for s in labels(d, iso) if 'miroir' in s])
            self.assertIn('Vue isométrique, sans échelle', labels(d, iso))

    def test_each_part_stays_in_its_place(self):
        d = doc_of(Group(children=[ell(0, 0)]), Group(children=[ell(60, 0)]))
        got = geo(d, MIRROR)['pieces']
        self.assertTrue(all(p.get('miroir') for p in got), BEFORE)
        self.assertEqual([p['nom'] for p in got], [p['nom'] for p in geo(d, ISO)['pieces']])
        for p, q in zip(got, geo(d, ISO)['pieces']):
            for u, v in zip(p['stock'][0].bbox(), q['stock'][0].bbox()):
                self.assertAlmostEqual(u, v, 6)

    def test_a_drawing_already_reversed_is_not_turned_twice(self):
        back = Affine.mirror_y(10.0)
        d = doc_of(word().transformed(back), ell(0, 20).transformed(back))
        g = geo(d, MIRROR)
        self.assertTrue(any('déjà en miroir' in n for n in g['iso_notes']), BEFORE)
        self.assertEqual([p.bbox() for p in g['pieces'][0]['paths']], [p.bbox() for p in geo(d, ISO)['pieces'][0]['paths']])
        self.assertFalse(geo(d, ISO)['iso_notes'])                                  # pas demandé : rien à dire
        half = doc_of(word().transformed(Affine.rotation(180)))                     # tourné n'est pas retourné
        self.assertTrue(geo(half, MIRROR)['pieces'][0].get('miroir'))
        two = doc_of(Group(children=[word()]), Group(children=[word(x=60).transformed(Affine.mirror_y(70))]))
        g = geo(two, MIRROR)
        self.assertEqual([bool(p.get('miroir')) for p in g['pieces']], [True, False])
        self.assertIn('Gravure 2', g['iso_notes'][0])


class Kept(unittest.TestCase):
    def dialog(self, d, iso):
        from vectordrive.ui.batdialog import BatDialog
        dlg = BatDialog(None, d, proof.ProofInfo(iso=dict(iso)))
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_checked_for_a_new_proof(self):
        dlg = self.dialog(doc_of(ell(0, 0)), {})
        self.assertTrue(hasattr(dlg, 'iso_mirror'), BEFORE)
        self.assertTrue(dlg.iso_mirror.isChecked())
        self.assertEqual(dlg.result_info().iso, {})                                 # sans vue, rien n'est gardé
        dlg.iso_box.setChecked(True)
        dlg.iso_ep.setValue(6)
        dlg.iso_prof.setValue(1)
        self.assertIs(dlg.result_info().iso['miroir'], True)

    def test_an_old_proof_stays_as_it_was(self):
        d = doc_of(ell(0, 0))
        dlg = self.dialog(d, ISO)
        self.assertTrue(hasattr(dlg, 'iso_mirror'), BEFORE)
        self.assertFalse(dlg.iso_mirror.isChecked())
        page = [flat(IS.sheet(g['iso'], g['iso_area'], g['iso_cols'], g['pieces'], str)) for g in (
            geo(d, ISO), geo(d, dlg.result_info().iso))]
        self.assertTrue(page[0])
        self.assertEqual(*page)

    def test_the_choice_is_kept_with_the_drawing(self):
        d = doc_of(ell(0, 0))
        for on in (True, False):
            dlg = self.dialog(d, ISO)
            self.assertTrue(hasattr(dlg, 'iso_mirror'), BEFORE)
            dlg.iso_mirror.setChecked(on)
            proof.keep_doc_fields(d, dlg.result_info())
            self.assertIs(proof.doc_back(d, proof.ISO_KEY)['miroir'], on)
            self.assertEqual(self.dialog(d, proof.doc_back(d, proof.ISO_KEY)).iso_mirror.isChecked(), on)
            off = dict(proof.doc_back(d, proof.ISO_KEY), on=False)                  # vue décochée : le choix reste
            self.assertEqual(self.dialog(d, off).iso_mirror.isChecked(), on)


if __name__ == '__main__':
    unittest.main()
