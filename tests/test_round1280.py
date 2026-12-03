"""Round rplaque (demande du 02/12) : la fiche d'une plaque de reprise (filet d'après le Ø dessiné, trou du zéro,
espace de travail) et le taraudage des bruts à la demande — les vis sous chaque pièce posée sur les bruts, regroupées
par brut, un programme par motif de trous au repère du brut (retourné, couché d'un quart de tour s'il est posé en
hauteur), la profondeur bornée par l'épaisseur des bruts, la fiche de l'opérateur.

Une plaque synthétique aux valeurs inventées (`plate_items`), des bruts et des pièces inventés aussi. Les fenêtres ne sont jamais montrées (`exec`) ; les menus jamais
ouverts."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rplaque.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Group, Layer, Shape  # noqa: E402

BEFORE = 'avant : pas de fiche de plaque ni de taraudage des bruts'


def rect(cx, cy, w, h):
    return Shape(path=geom.Path([geom.rect(cx - w / 2, cy - h / 2, w, h)]), tool=1)


def circle(x, y, d):
    return Shape(path=geom.Path([geom.circle((x, y), d / 2)]), tool=0)


def plate_items(dx=0.0, dy=0.0):
    """La plaque synthétique (valeurs inventées) : contour 260 × 340, 12 trous Ø 12 au pas de 90 (le zéro en haut à
    gauche, en (dx, dy)), des rangées de trous Ø 3,2 au pas de 24 pour les vis, quelques Ø 5."""
    items = [rect(90 + dx, -135 + dy, 260.0, 340.0)]
    items += [circle(x + dx, y + dy, 12.0) for x in (0, 90, 180) for y in (0, -90, -180, -270)]
    items += [circle(x + dx, y + dy, 3.2) for x in range(-24, 193, 24) for y in (-22.0, -58.0)]
    items += [circle(-12 + 24 * k + dx, y + dy, 3.2) for k in range(10) for y in (-36, -54, -126, -144, -216, -234)]
    items += [circle(x + dx, y + dy, 5.0) for x in (-36, 210) for y in (-90, -300)]
    return [Group(children=items)]


def blanks_and_pieces():
    """Deux barrettes 240 × 22 à 10 pièces 18 × 20 ; un brut 100 × 44 à trois pièces non symétriques ; trois bruts
    posés en hauteur, de tailles différentes, une pièce chacun."""
    blanks = [rect(84.0, -22.0, 240.0, 22.0), rect(84.0, -58.0, 240.0, 22.0), rect(30.0, -135.0, 100.0, 44.0),
              rect(-12.0, -225.0, 36.0, 64.0), rect(60.0, -225.0, 44.0, 80.0), rect(156.0, -135.0, 60.0, 84.0)]
    pieces = [rect(float(x), y, 18.0, 20.0) for y in (-22.0, -58.0) for x in range(-24, 193, 24)]
    pieces += [rect(-11.0, -135.0, 16.0, 40.0), rect(12.0, -135.0, 16.0, 40.0), rect(60.0, -135.0, 30.0, 40.0)]
    pieces += [rect(-12.0, -225.0, 34.0, 62.0), rect(60.0, -225.0, 44.0, 80.0), rect(156.0, -135.0, 60.0, 84.0)]
    return blanks, pieces


PROFILE = {'nom': 'grille', 'filets': 'plages', 'zero': {'diametre': 12.0, 'coin': 'haut-gauche'},
           'espace': {'x0': -40.0, 'y0': -315.0, 'largeur': 270.0, 'hauteur': 370.0, 'epaisseur': 20.0}}


def plate_file(folder, with_profile=True, dx=300.0, dy=200.0):
    """La plaque écrite en DXF (décalée : le zéro n'est pas à l'origine du fichier), et sa fiche à côté."""
    from vectordrive.io import dxf
    folder = pathlib.Path(folder)
    leaves = plate_items(dx, dy)[0].children
    path = folder / 'grille.dxf'
    dxf.write(Document(layers=[Layer(name='grille', items=leaves)]), path)
    if with_profile:
        (folder / 'grille.plaque.json').write_text(json.dumps(PROFILE), encoding='utf-8')
    return path


class Profile(unittest.TestCase):
    """La fiche d'une plaque : Ø dessiné → filet, zéro, espace de travail."""

    def test_drawn_diameter_gives_the_thread(self):
        from vectordrive.cam import fixture as FX
        prof = FX.PlateProfile.from_dict(PROFILE)
        self.assertEqual(FX.thread_for(3.2, prof), 'M4', BEFORE)
        self.assertEqual(FX.thread_for(3.2), 'M3')                           # sans fiche : la vis passe dans le trou
        self.assertEqual(FX.thread_for(4.05, prof), 'M4')                    # hors des plages : la vis passe
        r = FX.drawn_ranges()
        self.assertEqual((r['M3'], r['M4'], r['M5'], r['M6']), ((2.5, 3.0), (3.2, 4.0), (4.1, 5.0), (5.0, 6.0)))
        given = {'M4': [3.0, 4.0], 'X9': [1, 2], 'M5': 'mal'}               # données par un module
        with mock.patch('vectordrive.plugins.default', lambda f, k, v=None: given if k == 'plages_filets' else v):
            self.assertEqual(FX.drawn_ranges(), {'M4': (3.0, 4.0)})
            self.assertEqual(FX.thread_for(3.0, prof), 'M4')
        own = FX.PlateProfile(ranges=[(3.1, 3.3, 'M5')])                    # des plages propres à la plaque
        self.assertEqual(FX.thread_for(3.2, own), 'M5')

    def test_dict_zero_and_box(self):
        from vectordrive.cam import fixture as FX
        prof = FX.PlateProfile.from_dict(PROFILE)
        self.assertEqual(FX.PlateProfile.from_dict(prof.to_dict()), prof)
        self.assertEqual(prof.box(), (-40.0, -315.0, 270.0, 370.0, 20.0))
        items = plate_items(10.0, 20.0)
        self.assertEqual(prof.zero_of(items), (10.0, 20.0))
        for corner, want in (('haut-droite', (190.0, 20.0)), ('bas-gauche', (10.0, -250.0)),
                             ('bas-droite', (190.0, -250.0))):
            prof.zero_corner = corner
            self.assertEqual(prof.zero_of(items), want, corner)
        self.assertIsNone(FX.PlateProfile(zero_diameter=20.0).zero_of(items))
        bad = FX.PlateProfile.from_dict({'filets': 'x', 'zero': {'diametre': 'a', 'coin': '?'},
                                         'espace': {'largeur': -1}, 'plages': [[1, 2, 'M99'], 'z']})
        self.assertTrue(bad.empty())
        self.assertEqual(bad.zero_corner, 'haut-gauche')

    def test_file_beside_and_settings_of_the_station(self):
        from PySide6.QtCore import QSettings
        from vectordrive.cam import fixture as FX
        tmp = pathlib.Path(tempfile.mkdtemp())
        path = plate_file(tmp)
        self.assertEqual(FX.profile_file(path), tmp / 'grille.plaque.json')
        self.assertEqual(FX.profile_of(path).threads, 'plages')
        st = QSettings(str(tmp / 's.ini'), QSettings.Format.IniFormat)
        FX.save_profile(st, path, FX.PlateProfile(name='grille', zero_diameter=5.0))
        self.assertEqual((FX.profile_of(path, st).threads, FX.profile_of(path, st).zero_diameter), ('', 5.0))
        FX.save_profile(st, path, None)
        self.assertEqual(FX.profile_of(path, st).threads, 'plages')         # celle du fichier revient
        (tmp / 'grille.plaque.json').write_text('{mal', encoding='utf-8')
        self.assertIsNone(FX.profile_of(path))
        self.assertIsNone(FX.profile_of(tmp / 'autre.dxf'))

    def test_layout_follows_the_profile(self):
        from vectordrive.cam import fixture as FX
        blanks, _pieces = blanks_and_pieces()
        prof = FX.PlateProfile.from_dict(PROFILE)
        self.assertEqual(FX.layout(blanks[:1], plate_items(), FX.Spec(), profile=prof).thread, 'M4', BEFORE)
        self.assertEqual(FX.layout(blanks[:1], plate_items(), FX.Spec()).thread, 'M3')
        L = Layer(name='p', items=plate_items())
        self.assertIsNone(FX.layer_profile(L))
        L.extra[FX.PROFILE_KEY] = PROFILE
        self.assertEqual(FX.layer_profile(L).name, 'grille')


class Plan(unittest.TestCase):
    """Les vis sous chaque pièce, regroupées par brut ; un programme par motif de trous."""

    def plan(self, **kw):
        from vectordrive.cam import blank_tapping as BT
        from vectordrive.cam import fixture as FX
        blanks, pieces = blanks_and_pieces()
        return BT.plan(blanks, pieces, plate_items(), BT.TapSpec(**kw), FX.PlateProfile.from_dict(PROFILE))

    def test_programs_per_blank_format(self):
        from vectordrive.cam import fixture as FX
        p = self.plan()
        self.assertEqual([(j.name, j.count()) for j in p.jobs], [('240x22', 2), ('100x44', 1), ('M4e18', 3)])
        self.assertEqual(p.thread, 'M4')
        self.assertEqual(p.screws(), 20 + 6 + 6)
        holes = {(round(h.x, 3), round(h.y, 3)) for h in FX.common(FX.plate_holes(plate_items()))}
        self.assertTrue(all((round(h.x, 3), round(h.y, 3)) in holes for _j, i in p.instances() for h in i.screws))
        bar, odd, pair = p.jobs
        self.assertEqual(bar.holes, [(float(x), 0.0) for x in range(-108, 109, 24)])   # une vis par pièce
        self.assertEqual(odd.holes, [(-42.0, -9.0), (-18.0, -9.0), (30.0, -9.0),
                                     (-42.0, 9.0), (-18.0, 9.0), (30.0, 9.0)])          # 2 vis par pièce, au centre
        self.assertEqual(pair.holes, [(-9.0, 0.0), (9.0, 0.0)])              # posés en hauteur : couchés, entraxe en X
        self.assertTrue(all(i.turned for i in pair.instances))
        self.assertFalse(any(i.turned for i in bar.instances + odd.instances))
        self.assertEqual(pair.sizes(), [(64.0, 36.0), (80.0, 44.0), (84.0, 60.0)])
        self.assertEqual(pair.size(), (84.0, 60.0))
        self.assertEqual(p.orphans + p.bare + p.short, [])

    def test_mirror_rotation_and_entraxe(self):
        p = self.plan(mirror='x')                                            # retourné de gauche à droite
        self.assertEqual(p.jobs[1].holes[:3], [(-30.0, -9.0), (18.0, -9.0), (42.0, -9.0)])
        p = self.plan(rotate=False)
        self.assertEqual(p.jobs[2].holes, [(0.0, -9.0), (0.0, 9.0)])         # tel que posé : l'entraxe en Y
        p = self.plan(entraxe=0.0)                                           # les plus écartées
        self.assertEqual(p.jobs[-1].holes, [(9.0, -24.0), (-9.0, 24.0)])     # 60 × 84 : en diagonale, couché
        self.assertEqual(len(p.jobs), 4)
        p = self.plan(two_from=100.0)                                        # une vis par pièce
        self.assertEqual(p.screws(), 20 + 3 + 3)

    def test_without_profile_and_warnings(self):
        from vectordrive.cam import blank_tapping as BT
        blanks, pieces = blanks_and_pieces()
        p = BT.plan(blanks, pieces, plate_items(), BT.TapSpec())
        self.assertEqual((p.thread, p.jobs[2].name), ('M3', 'M3e18'))
        lone = rect(500.0, 500.0, 20.0, 20.0)                               # hors de tout brut
        tiny = rect(108.0, -135.0, 6.0, 6.0)
        extra = rect(108.0, -135.0, 30.0, 30.0)                            # un brut sans trou : sa pièce non plus
        p = BT.plan([extra], [lone, tiny], plate_items(), BT.TapSpec())
        self.assertEqual((p.orphans, p.bare, p.jobs), ([lone], [tiny], []))
        self.assertEqual(len(BT.warnings(p)), 2)
        p = BT.plan([blanks[0]], [], plate_items(), BT.TapSpec())           # sans pièce : vissé comme une pièce
        self.assertEqual((p.jobs[0].count(), p.jobs[0].instances[0].alone, p.screws()), (1, True, 2))
        spec = BT.TapSpec.from_dict({'mirror': 'z', 'margin': -1, 'rotate': 'non', 'thread': 'M99', 'x': 1})
        self.assertEqual((spec.mirror, spec.margin, spec.rotate, spec.thread), ('y', 0.0, False, ''))

    def test_depth_bounded_by_the_blanks(self):
        from vectordrive.cam import blank_tapping as BT
        p = self.plan()
        self.assertEqual((p.depth, p.reduced), (6.0, False))                 # épaisseur inconnue : la réglée,
        self.assertTrue(any('inconnue' in w for w in BT.warnings(p)))        # et c'est dit
        p = self.plan(thickness=5.0, auto_depth=False, depth=6.0, machined=0.0)
        self.assertEqual((p.depth, p.reduced, p.too_thin()), (4.5, True, False), BEFORE)   # 0,5 mm gardés
        self.assertEqual({j.depth for j in p.jobs}, {4.5})
        self.assertTrue(any('réduite' in w for w in BT.warnings(p)))
        self.assertFalse(any('inconnue' in w for w in BT.warnings(p)))
        p = self.plan(thickness=8.0, auto_depth=False, depth=6.0, machined=3.0)   # la face usinée compte aussi
        self.assertEqual((p.depth, p.reduced), (4.5, True))
        self.assertEqual(self.plan(thickness=5.0, auto_depth=False, machined=3.0).depth, 1.5)
        self.assertEqual((self.plan(thickness=10.0, auto_depth=False).depth, self.plan(thickness=10.0).depth),
                         (6.0, 6.0))
        self.assertEqual(self.plan(thickness=7.0).depth, 3.5)               # d'après l'épaisseur : usiné 3 mm
        self.assertEqual(self.plan(thickness=7.0, machined=1.0).depth, 5.5)
        for p in (self.plan(thickness=3.0), self.plan(thickness=1.2, auto_depth=False)):
            self.assertTrue(p.too_thin())
            self.assertTrue(any('trop minces' in w for w in BT.warnings(p)))

    def test_screws_stay_inside_their_blank(self):
        from vectordrive.cam import blank_tapping as BT
        from vectordrive.cam import fixture as FX
        left, right = rect(36.0, -135.0, 48.0, 48.0), rect(102.0, -135.0, 60.0, 48.0)
        over = rect(54.0, -135.0, 48.0, 30.0)                               # à cheval : plus sur celui de gauche
        p = BT.plan([left, right], [over], plate_items(), BT.TapSpec(), FX.PlateProfile.from_dict(PROFILE))
        self.assertEqual(p.overflow, [over], BEFORE)
        inst = next(i for _j, i in p.instances() if i.blank is left)
        self.assertEqual(inst.pieces, 1)
        self.assertTrue(next(i for _j, i in p.instances() if i.blank is right).alone)   # à droite : sans pièce
        self.assertTrue(inst.screws)
        self.assertTrue(all(h.x <= 60.0 - 1.5 - h.diameter / 2 for h in inst.screws))   # dans le brut, à la marge
        self.assertTrue(any('débordent' in w for w in BT.warnings(p)))
        inside = rect(36.0, -135.0, 18.0, 30.0)
        p = BT.plan([right, left], [inside], plate_items(), BT.TapSpec())  # celui qui la contient, pas le premier
        self.assertEqual(p.overflow, [])
        self.assertIs(next(i for _j, i in p.instances() if i.pieces).blank, left)

    def test_round_pieces_taken_for_holes(self):
        from vectordrive.cam import blank_tapping as BT
        blanks, pieces = blanks_and_pieces()
        plate = Layer(name='Plaque', items=plate_items())
        odd = pieces[20:23]
        p = BT.plan_layers(plate, Layer(name='Bruts', items=[blanks[2]]),
                           Layer(name='Pièces', items=odd + [circle(32.0, -135.0, 8.0)]), BT.TapSpec())
        self.assertEqual((p.round_small, p.round_limit), (1, 9.0), BEFORE)  # seule, hors des pièces : dite
        self.assertTrue(any('rondes' in w for w in BT.warnings(p)))
        self.assertEqual(p.screws(), 6)
        p = BT.plan_layers(plate, Layer(name='Bruts', items=[blanks[2]]), Layer(name='Pièces', items=odd),
                           BT.TapSpec())
        self.assertEqual(p.round_small, 0)
        # un trou de fixation d'une pièce dessiné en cercle à part : pas une pièce ronde, et aucune vis dessous
        p = BT.plan_layers(plate, Layer(name='Bruts', items=[blanks[2]]),
                           Layer(name='Pièces', items=odd + [circle(60.0, -126.0, 4.0), circle(12.0, -135.0, 3.0)]),
                           BT.TapSpec())
        self.assertEqual(p.round_small, 0, BEFORE)
        screws = {(round(h.x, 3), round(h.y, 3)) for _j, i in p.instances() for h in i.screws}
        self.assertNotIn((60.0, -126.0), screws)
        self.assertIn((60.0, -144.0), screws)
        self.assertEqual((len(p.short), p.screws()), (1, 5))

    def test_piece_hole_clear_of_the_thread(self):
        """La zone sans vis autour d'un trou de pièce suit le filet taraudé (Ø 3,2 dessiné → M4 avec la fiche), plus la
        marge — pas le Ø dessiné sur la plaque."""
        from vectordrive.cam import blank_tapping as BT
        from vectordrive.cam import fixture as FX
        blanks, pieces = blanks_and_pieces()
        plate = Layer(name='Plaque', items=plate_items())
        plate.extra[FX.PROFILE_KEY] = PROFILE
        near = circle(60.0, -129.7, 4.0)                                     # Ø 4, à 3,7 mm de la vis (60 ; -126)
        p = BT.plan_layers(plate, Layer(name='Bruts', items=[blanks[2]]),
                           Layer(name='Pièces', items=pieces[20:23] + [near]), BT.TapSpec())
        self.assertEqual(p.thread, 'M4')
        screws = {(round(h.x, 3), round(h.y, 3)) for _j, i in p.instances() for h in i.screws}
        self.assertNotIn((60.0, -126.0), screws, BEFORE)                     # 2 + 2 (M4) + 1,5 > 3,7
        self.assertIn((60.0, -144.0), screws)
        far = circle(60.0, -135.0, 2.0)                                      # Ø 2 à 9 mm : 1 + 2 + 1,5 ≤ 9
        p = BT.plan_layers(plate, Layer(name='Bruts', items=[blanks[2]]),
                           Layer(name='Pièces', items=pieces[20:23] + [far]), BT.TapSpec())
        self.assertEqual(p.screws(), 6)
        p = BT.plan_layers(plate, Layer(name='Bruts', items=[blanks[2]]),        # marge réduite : la vis revient
                           Layer(name='Pièces', items=pieces[20:23] + [circle(60.0, -131.0, 4.0)]),
                           BT.TapSpec(margin=0.5))
        self.assertEqual(p.screws(), 6)                                      # 2 + 2 + 0,5 ≤ 5

    def test_operator_sheet(self):
        from vectordrive.cam import blank_tapping as BT
        p = self.plan()
        rows = BT.sheet_rows(p)
        self.assertEqual(len(rows), 6)
        self.assertEqual((rows[0]['program'], rows[0]['blank'], rows[0]['row'], rows[0]['screws']),
                         ('240x22', '240 × 22', 'Y -22', 10))
        self.assertEqual(rows[2]['row'], 'Y -126 / -144')
        self.assertEqual(rows[3]['row'], 'X -12, Y -216 / -234')
        self.assertIn('quart de tour', rows[3]['orientation'])
        self.assertIn('haut en bas', rows[0]['orientation'])
        text = BT.sheet_text(p)
        self.assertIn('3 programmes, 6 bruts, 32 vis M4', text)
        self.assertIn('Programme 100x44 : 100 × 44 ; 1 fois', text)
        page = BT.sheet_html(p, title='Essai')
        self.assertTrue(page.startswith('<!DOCTYPE html>'))
        self.assertEqual(page.count('<tr>'), 2 + 3 + 6)

    def test_kept_in_the_drawing_for_a_production_routing(self):
        from vectordrive.cam import blank_tapping as BT
        from vectordrive.cam import fixture as FX
        blanks, pieces = blanks_and_pieces()
        plate = Layer(name='Plaque', items=plate_items())
        plate.extra[FX.PROFILE_KEY] = PROFILE
        doc = Document(layers=[plate, Layer(name='Bruts', items=blanks), Layer(name='Pièces', items=pieces)])
        self.assertIsNone(BT.plan_for_doc(doc))
        BT.store(doc, *doc.layers, BT.TapSpec(depth=5.0))
        p = BT.plan_for_doc(doc)
        self.assertEqual([j.name for j in p.jobs], ['240x22', '100x44', 'M4e18'])
        self.assertEqual(p.jobs[0].depth, 5.0)                               # épaisseur inconnue : la réglée
        self.assertEqual(p.profile, 'grille')
        # l'épaisseur gardée dans le dessin ne l'emporte jamais sur celle des bruts du dessin
        from vectordrive.core.document import Plate
        BT.store(doc, *doc.layers, BT.TapSpec(depth=6.0, auto_depth=False, machined=0.0, thickness=20.0))
        self.assertEqual(BT.plan_for_doc(doc).depth, 6.0)                   # inconnue : celle gardée
        doc.plate = Plate(thickness=5.0)
        self.assertEqual(BT.blank_thickness(doc), 5.0)
        p = BT.plan_for_doc(doc)
        self.assertEqual((p.depth, p.reduced, p.thickness), (4.5, True, 5.0), BEFORE)
        self.assertEqual(BT.plan_for_doc(doc, thickness=8.0).depth, 6.0)


class Window(unittest.TestCase):
    """La plaque posée par son zéro ; la fiche dans la fenêtre des trous de fixation ; la fenêtre du taraudage."""

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()

        def close():
            self.w.modified = False
            for t in getattr(self.w, 'docs', []):
                t.modified = False
            for k in ('fao/plaque_reprise', 'fao/plaques_fiches', 'fao/taraudage_bruts', 'fao/taraudage_bruts_dossier'):
                self.w.settings.remove(k)
            self.w.close()
            app.processEvents()
        self.addCleanup(close)
        self.tmp = pathlib.Path(tempfile.mkdtemp())

    def test_plate_placed_by_its_zero(self):
        from vectordrive.cam import fixture as FX
        p = self.w.cam_panel
        thick = p.doc.plate.thickness if p.doc.plate is not None else None
        thick_blank = p.blank_thickness()
        layer = p.place_fixture_plate(str(plate_file(self.tmp)))
        self.assertTrue(FX.is_plate_layer(layer))
        zx, zy = FX.layer_profile(layer).zero_of(layer.items)
        self.assertAlmostEqual(zx, 0.0, places=6, msg=BEFORE)               # le trou de zéro sur l'origine
        self.assertAlmostEqual(zy, 0.0, places=6)
        plate = p.doc.plate
        self.assertEqual((plate.x, plate.y, plate.width, plate.height),
                         (-40.0, -315.0, 270.0, 370.0))                      # l'espace de travail, en X/Y
        if thick is not None:
            self.assertEqual(plate.thickness, thick)                         # pas celle de la plaque de reprise
        self.assertEqual(p.blank_thickness(), thick_blank)                   # les trous de fixation la lisent
        self.assertIn('270 × 370 mm', p.info.text())
        self.assertNotIn('× 20 mm', p.info.text())
        self.assertIn('zéro', p.info.text())
        other = self.tmp / 'sans'
        other.mkdir()
        layer = p.place_fixture_plate(str(plate_file(other, with_profile=False)))   # sans fiche : comme avant
        self.assertIsNone(FX.layer_profile(layer))
        bb = layer.items[0].bbox()
        self.assertAlmostEqual((bb[0] + bb[2]) / 2, plate.x + plate.width / 2, places=3)   # centrée sur la plaque

    def test_fixture_holes_follow_the_profile(self):
        from vectordrive.cam import fixture as FX
        from vectordrive.ui.fixture_dialog import FixtureDialog
        p = self.w.cam_panel
        plate = p.place_fixture_plate(str(plate_file(self.tmp)))
        blanks, _pieces = blanks_and_pieces()
        p.doc.layers.append(Layer(name='Bruts', items=blanks[:1]))
        pl = p.fixture_holes(exec_dialog=False, spec=FX.Spec(depth=5.0, auto_depth=False), plate_layer=plate,
                             blanks=blanks[:1])
        self.assertEqual(pl.thread, 'M4', BEFORE)
        self.assertEqual(p.doc.layers[-1].name, 'Fixation des bruts M4')
        dlg = FixtureDialog(p, p.doc, FX.Spec(), settings=self.w.settings)
        self.addCleanup(dlg.deleteLater)
        self.assertIs(dlg.plate_layer(), plate)
        dlg.blank_src.setCurrentIndex(dlg.blank_src.findData(p.doc.layers[-2].id))      # le calque « Bruts »
        self.assertIn('M4', dlg.info.text())
        self.assertIn('M4', dlg.profile_info.text())
        self.assertIn('270', dlg.profile_info.text())
        self.w.modified = False
        got = dlg.edit_profile(exec_dialog=False, profile=FX.PlateProfile(name='grille'))   # « Régler… »
        self.assertEqual(got.threads, '')
        self.assertEqual(FX.layer_profile(plate).threads, '')
        self.assertTrue(self.w.modified)                                     # le dessin est modifié
        self.assertFalse(self.w.settings.value(FX.PROFILES_KEY))             # le poste : pas encore
        self.assertIn('M3', dlg.info.text())
        dlg.accept()                                                         # OK : gardée sur le poste
        self.assertIn('grille', json.loads(self.w.settings.value(FX.PROFILES_KEY)))
        self.w.undo()                                                        # Ctrl+Z : la fiche d'avant (le dessin)
        back = next(L for L in p.doc.layers if L.id == plate.id)
        self.assertEqual(FX.layer_profile(back).threads, 'plages')
        dlg = FixtureDialog(p, p.doc, FX.Spec(), settings=self.w.settings)
        self.addCleanup(dlg.deleteLater)
        dlg.edit_profile(exec_dialog=False, profile=FX.PlateProfile(name='grille', zero_diameter=5.0))
        dlg.reject()                                                         # Annuler : le poste n'est pas touché
        kept = json.loads(self.w.settings.value(FX.PROFILES_KEY))
        self.assertNotIn('5.0', json.dumps(kept))
        from vectordrive.ui.fixture_dialog import PlateProfileDialog
        blank = PlateProfileDialog(None, FX.PlateProfile(name='neuve'))      # valeurs neutres : rien d'un atelier
        self.addCleanup(blank.deleteLater)
        self.assertEqual([sp.value() for sp in blank.ws], [0.0] * 5)
        dlg = FixtureDialog(p, p.doc, FX.Spec(), settings=self.w.settings)
        self.addCleanup(dlg.deleteLater)
        prof = dlg.edit_profile(exec_dialog=False)                           # la fenêtre de la fiche, sans la montrer
        self.assertIsNotNone(prof)

    def test_blank_tapping_window(self):
        from vectordrive.cam import blank_tapping as BT
        p = self.w.cam_panel
        plate = p.place_fixture_plate(str(plate_file(self.tmp)))
        blanks, pieces = blanks_and_pieces()
        p.doc.layers += [Layer(name='Bruts', items=blanks), Layer(name='Pièces', items=pieces)]
        p.doc.plate.thickness = 10.0                                         # les bruts du dessin : 10 mm
        written, asked = [], []

        def writer(plan, folder, spec, confirm=None):
            target = [os.path.join(folder, j.name + '.txt') for j in plan.jobs]
            if os.path.exists(target[0]):                                    # déjà là, différent : la question
                asked.append(len(target))
                if not confirm(target):
                    return []
            written.append((len(plan.jobs), str(folder), plan.depth))
            for t in target:
                pathlib.Path(t).write_text('essai', encoding='utf-8')
            return target
        with mock.patch.dict(BT._WRITERS, {'essai': ('Essai', writer)}, clear=True):
            dlg = p.blank_tapping(exec_dialog=False)
            self.addCleanup(dlg.deleteLater)
            self.assertEqual([L.name for L in dlg.layers()], [plate.name, 'Bruts', 'Pièces'])
            self.assertEqual((dlg.jobs.rowCount(), dlg.sheet.rowCount()), (3, 6))
            self.assertEqual(dlg.jobs.item(2, 0).text(), 'M4e18')
            self.assertEqual(dlg.thickness.value(), 10.0)                    # l'épaisseur des bruts, proposée
            self.assertTrue(dlg.write_btn.isEnabled())
            self.w.modified = False
            undo = len(self.w._undo)
            paths = dlg.write_programs(str(self.tmp))
            self.assertEqual(len(paths), 3)
            self.assertEqual(written, [(3, str(self.tmp), dlg.current.depth)])
            self.assertTrue(self.w.modified)                                 # gardé dans le dessin : modifié,
            self.assertEqual(len(self.w._undo), undo + 1)                    # et Ctrl+Z le retire
            self.assertEqual(dlg.write_programs(str(self.tmp), confirm=lambda _p: False), [])   # déjà là : gardés
            self.assertIn('Rien', dlg.info.text())
            self.assertEqual((asked, len(written)), ([3], 1))
            self.assertEqual(len(dlg.write_programs(str(self.tmp), confirm=lambda _p: True)), 3)
            self.assertEqual(len(written), 2)
            dlg.auto_depth.setChecked(False)                                 # trop profond pour le brut : réduit
            dlg.thickness.setValue(5.0)
            dlg.depth.setValue(6.0)
            dlg.machined.setValue(0.0)
            self.assertTrue(dlg.machined.isEnabled())                        # la face usinée borne aussi la réglée
            self.assertEqual(dlg.current.depth, 4.5, BEFORE)
            self.assertIn('réduite', dlg.info.text())
            dlg.machined.setValue(2.0)
            self.assertEqual(dlg.current.depth, 2.5)
            dlg.machined.setValue(3.0)
            dlg.thickness.setValue(1.2)                                      # trop mince : rien n'est écrit
            self.assertFalse(dlg.write_btn.isEnabled())
            self.assertEqual(dlg.write_programs(str(self.tmp)), [])
            dlg.auto_depth.setChecked(True)
            dlg.thickness.setValue(10.0)
            self.assertEqual(dlg.current.depth, 6.0)
            self.assertIn('6 mm', dlg.info.text())
            self.assertFalse(dlg.depth.isEnabled())                          # calculée
            dlg.thickness.setValue(7.0)
            self.assertEqual(dlg.current.depth, 3.5)
        self.assertEqual(BT.stored(p.doc)['bruts'], p.doc.layers[-2].id)     # gardé pour une gamme
        self.assertTrue(dlg.stored)
        self.assertTrue(dlg.sheet_path().startswith(str(self.tmp)))         # la fiche : dans le dossier des programmes
        html = dlg.save_sheet(str(self.tmp / 'fiche.html'))                 # 7 tapés : le dessin les prend
        self.assertIn('M4e18', pathlib.Path(html).read_text(encoding='utf-8'))
        self.assertIn('mise à 7 mm', dlg.info.text(), BEFORE)
        self.assertEqual(p.doc.plate.thickness, 7.0)
        txt = dlg.save_sheet(str(self.tmp / 'fiche.txt'))
        self.assertIn('quart de tour', pathlib.Path(txt).read_text(encoding='utf-8'))
        self.assertEqual(dlg.save_sheet(str(self.tmp)), '')                 # un dossier : pas de fichier, c'est dit
        self.assertIn('non enregistrée', dlg.info.text())
        kept = BT.plan_for_doc(p.doc)                                        # relu du dessin : le même plan,
        self.assertEqual([(j.name, j.holes, j.count()) for j in kept.jobs],
                         [(j.name, j.holes, j.count()) for j in dlg.current.jobs])
        self.assertEqual((kept.thickness, kept.depth), (7.0, 3.5))           # l'épaisseur tapée, gardée au dessin
        dlg.rotate.setChecked(False)
        self.assertEqual(dlg.jobs.rowCount(), 3)
        self.assertEqual(dlg.current.jobs[2].holes, [(0.0, -9.0), (0.0, 9.0)])
        with mock.patch.dict(BT._WRITERS, {}, clear=True):
            bare = p.blank_tapping(exec_dialog=False)
            self.addCleanup(bare.deleteLater)
            self.assertFalse(bare.write_btn.isEnabled())                     # sans module de machine : la fiche
            self.assertTrue(bare.save_btn.isEnabled())
            self.assertTrue(bare.rotate.isChecked())                         # le réglage gardé dans le dessin
            self.assertEqual((bare.thickness.value(), bare.auto_depth.isChecked()), (7.0, True))    # celle du dessin
            self.assertEqual([L.id for L in bare.layers()], [BT.stored(p.doc)[k] for k in ('plaque', 'bruts', 'pieces')])
            self.assertEqual([(j.name, j.holes) for j in bare.current.jobs], [(j.name, j.holes) for j in kept.jobs])
        while len(self.w._undo) > undo:                                      # Ctrl+Z : le choix retiré du dessin
            self.w.undo()
        self.assertEqual(BT.stored(p.doc), {})
        self.assertEqual(p.doc.plate.thickness, 10.0)                        # et l'épaisseur du dessin rendue

    def test_typed_thickness_goes_to_the_drawing(self):
        """Le dessin dit 10 mm, les vrais bruts en font 5 : les 5 tapés vont dans le dessin (plaque ou brut 2D), même
        pas d'annulation ; une gamme relancée plus tard taraude d'après 5 mm, pas 10."""
        from vectordrive.cam import blank_tapping as BT
        from vectordrive.cam import model
        p = self.w.cam_panel
        p.place_fixture_plate(str(plate_file(self.tmp)))
        blanks, pieces = blanks_and_pieces()
        p.doc.layers += [Layer(name='Bruts', items=blanks), Layer(name='Pièces', items=pieces)]
        p.doc.plate.thickness = 10.0
        with mock.patch.dict(BT._WRITERS, {}, clear=True):
            dlg = p.blank_tapping(exec_dialog=False)
            self.addCleanup(dlg.deleteLater)
            self.assertEqual(dlg.thickness.value(), 10.0)
            dlg.thickness.setValue(5.0)
            undo = len(self.w._undo)
            self.assertTrue(dlg.save_sheet(str(self.tmp / 'f.html')))
            self.assertEqual(len(self.w._undo), undo + 1)                    # un seul pas
            self.assertEqual((p.doc.plate.thickness, p.blank_thickness()), (5.0, 5.0), BEFORE)
            self.assertIn('Épaisseur des bruts du dessin mise à 5 mm', dlg.info.text())
            self.assertEqual(BT.plan_for_doc(p.doc).depth, 1.5)             # d'après 5 mm (usiné 3) : pas 6
            again = p.blank_tapping(exec_dialog=False)
            self.addCleanup(again.deleteLater)
            self.assertEqual(again.thickness.value(), 5.0)
            self.assertTrue(again.save_sheet(str(self.tmp / 'g.html')))     # rien de neuf : pas de pas, pas d'avis
            self.assertEqual(len(self.w._undo), undo + 1)
            self.assertNotIn('mise à', again.info.text())
            self.w.undo()
            self.assertEqual((p.doc.plate.thickness, BT.stored(p.doc)), (10.0, {}))
            s = model.setup_of(p.doc)                                        # un brut 2D donne l'épaisseur : lui
            s.stock2d = {'kind': 'plaque', 'thickness': 12.0}
            model.store(p.doc, s)
            self.assertEqual(p.blank_thickness(), 12.0)
            dlg = p.blank_tapping(exec_dialog=False)
            self.addCleanup(dlg.deleteLater)
            dlg.thickness.setValue(6.0)
            dlg.save_sheet(str(self.tmp / 'h.html'))
            self.assertEqual((p.blank_thickness(), p.doc.plate.thickness), (6.0, 10.0))
            self.w.undo()                                                    # le réglage FAO revient aussi
            self.assertEqual(p.blank_thickness(), 12.0)

    def test_thickness_of_another_job_never_wins(self):
        """Travail A aux bruts de 10 mm, puis travail B aux bruts de 4 mm : jamais 6 mm taraudés dans 4 mm."""
        from vectordrive.cam import blank_tapping as BT
        p = self.w.cam_panel
        p.place_fixture_plate(str(plate_file(self.tmp)))
        blanks, pieces = blanks_and_pieces()
        p.doc.layers += [Layer(name='Bruts', items=blanks), Layer(name='Pièces', items=pieces)]
        p.doc.plate.thickness = 10.0                                         # travail A
        with mock.patch.dict(BT._WRITERS, {}, clear=True):
            a = p.blank_tapping(exec_dialog=False)
            self.addCleanup(a.deleteLater)
            a.auto_depth.setChecked(False)
            a.machined.setValue(0.0)
            a.depth.setValue(6.0)
            self.assertEqual((a.thickness.value(), a.current.depth), (10.0, 6.0))
            self.assertTrue(a.save_sheet(str(self.tmp / 'a.html')))         # gardé : dessin et poste
            station = json.loads(self.w.settings.value(a.SPEC_KEY))
            self.assertNotIn('thickness', station, BEFORE)                   # le poste ne garde pas l'épaisseur
            self.assertEqual(BT.stored(p.doc)['spec']['thickness'], 10.0)
            p.doc.plate.thickness = 4.0                                      # les bruts du dessin changent
            b = p.blank_tapping(exec_dialog=False)
            self.addCleanup(b.deleteLater)
            self.assertEqual((b.thickness.value(), b.current.depth, b.current.reduced), (4.0, 3.5, True), BEFORE)
            self.assertEqual(BT.plan_for_doc(p.doc).depth, 3.5)             # la gamme aussi
            p.doc.extra.pop(BT.STORE_KEY)                                    # travail B : le réglage du poste seul
            self.w.settings.setValue(a.SPEC_KEY, json.dumps(dict(station, thickness=10.0)))   # ancien réglage
            c = p.blank_tapping(exec_dialog=False)
            self.addCleanup(c.deleteLater)
            self.assertEqual((c.thickness.value(), c.current.depth, c.auto_depth.isChecked()), (4.0, 3.5, False))
            p.doc.plate.thickness = 0.0                                      # épaisseur inconnue : pas celle du poste
            d = p.blank_tapping(exec_dialog=False)
            self.addCleanup(d.deleteLater)
            self.assertEqual((d.thickness.value(), d.current.depth), (0.0, 6.0))
            self.assertIn('inconnue', d.info.text())


if __name__ == '__main__':
    unittest.main()
