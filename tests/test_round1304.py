"""Round rfanuc3 (demande du 08/12 : « queue comprend les docs Fanuc pour improve robocut plugin libre et robocut
plugin BFM, avec si nécessaire mise à jour et réedition complète questions pour techniciens electro-érosion »).
Ce que le manuel de la Robocut dit des programmes, appliqué aux posts Fanuc Robocut et au calque U01 : relecture
d'après les règles d'écriture (`fanuc_u01.check` / `review`), numéros gardés par la commande, résolution 0,0001 mm,
contours haut et bas en mode de dépouille 11 (U V sur l'épaisseur, G92 I J), I J sur les G92, U V déclarés comptés
sur l'épaisseur dans le calque. Programmes et cotes inventés."""
import importlib
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfanuc3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : les posts Robocut ne relisaient pas le programme d’après le manuel de la Robocut'


def fu():
    from vectordrive.cam import fanuc_u01
    if not hasattr(fanuc_u01, 'check'):
        raise AssertionError(BEFORE)
    return fanuc_u01


def u01():
    from vectordrive.cam.post import robocut_u01
    if 'uv_sur' not in robocut_u01.OPTIONS:
        raise AssertionError(BEFORE)
    return robocut_u01


def iso():
    fu()
    from vectordrive.cam.post import robocut
    return robocut


def rules(text):
    return [r for _n, _m, _g, r in fu().check(text)]


def drawing(*contours, thickness=10.0):
    d = Document()
    d.plate = Plate(width=100.0, height=50.0, thickness=thickness)
    for pts in contours:
        d.layers[0].items.append(Shape(path=geom.Path([geom.polyline(pts, closed=True)])))
    return d


def square(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def run(doc, **params):
    importlib.import_module('vectordrive.cam.wire_edm')                       # déclare la nature fil_edm
    op = model.Operation(name='Fil', kind='fil_edm', side='interieur', params=params)
    s = model.CamSetup(operations=[op])
    return strategies.compute(doc, s, op), op, s


def upper_lower():
    d = drawing(square(40, 15, 20, 20), square(41, 16, 18, 18))
    bas, haut = d.layers[0].items
    return d, dict(inclinaison='haut_bas', bas=bas.id, haut=haut.id, guides=30)


CLEAN = """%
O0012 (ESSAI)
G92 X5. Y5.
M60
G90 G41 D1 G1 X0. Y5. S1
Y0.
X10.
G3 X20. Y0. I5. J0.
G1 X5. Y5.
G40 G1 X5.5 Y5.5
M50
G0 X30. Y30.
M30
%
"""


class Check(unittest.TestCase):
    """Le programme comparé aux règles d'écriture du manuel (`check`) : chaque règle sur un exemple inventé."""

    def test_clean_program_has_nothing_to_say(self):
        self.assertEqual(fu().check(CLEAN), [])

    def test_threading_and_g92_outside_offset_and_taper(self):
        text = 'G92 X0. Y0.\nG90 G41 D1 G1 X1.\nM60\nG92 X1. Y0.\nG40 G1 X2.\nM30\n'
        got = fu().check(text)
        self.assertIn((3, True, 'enfilage_decale'), [(n, g, r) for n, _m, g, r in got])
        self.assertIn((4, True, 'g92_decale'), [(n, g, r) for n, _m, g, r in got])
        self.assertNotIn('enfilage_decale', rules('G92 X0. Y0.\nG90 G52 T2. G1 X1.\nG50 G1 X2.\nM60\nM30\n'))
        self.assertIn('enfilage_decale', rules('G92 X0. Y0.\nG90 G52 T2. G1 X1.\nM60\nM30\n'))   # dépouille

    def test_only_rapids_between_wire_cut_and_threading(self):
        text = 'G92 X0. Y0.\nM60\nG90 G1 X5.\nM50\nG1 X9.\nG0 X12.\nM60\nG1 X13.\nM30\n'
        got = [(n, r) for n, _m, _g, r in fu().check(text)]
        self.assertEqual([n for n, r in got if r == 'coupe_sans_fil'], [5])        # G01 sans fil ; G00 permis
        self.assertIn('M50, ligne 4', fu().check(text)[0][1])

    def test_one_m_code_per_block_and_end_of_program(self):
        self.assertIn('m_multiples', rules('G90 G1 X1.\nM50 M30\n'))
        self.assertIn('sans_fin', rules('G90 G1 X1.\nY2.\n'))
        self.assertIn('fin_decalee', rules('G90 G42 D2 G1 X1.\nM30\n'))
        self.assertNotIn('sans_fin', rules('G90 G1 X1.\nM99\n'))                 # sous-programme

    def test_numbers_without_decimal_point(self):
        got = fu().check('G90 G1 X10 Y0 U2.5 V3\nM30\n')
        msg = next(m for _n, m, _g, r in got if r == 'sans_point')
        self.assertIn('X10 V3', msg)                                            # 0 n'est pas signalé
        self.assertIn('dix-millièmes', msg)
        self.assertNotIn('sans_point', rules('G04 X5\nG90 G1 X1.\nM30\n'))       # temporisation : pas une cote

    def test_program_numbers_kept_or_rewritten_by_the_control(self):
        self.assertIn(('numero_reserve', True), [(r, g) for _n, _m, g, r in fu().check('O9100\nG90 G1 X1.\nM30\n')])
        self.assertIn(('numero_depouille', False),
                      [(r, g) for _n, _m, g, r in fu().check('N10 O8100\nG90 G1 X1.\nM30\n')])
        self.assertEqual(rules('O0100\nG90 G1 X1.\nM30\n'), [])

    def test_taper_rules(self):
        self.assertIn('angle', rules('G90 G51 T46. G1 X1.\nG50 G1 X2.\nM30\n'))
        self.assertNotIn('angle', rules('G90 G51 T45. G1 X1.\nG50 G1 X2.\nM30\n'))
        self.assertIn('m15_apres_g92', rules('G92 X0. Y0.\nM15 P1\nG90 G1 X1.\nM30\n'))
        self.assertNotIn('m15_apres_g92', rules('M15 P1\nG92 X0. Y0.\nG90 G1 X1.\nM30\n'))
        self.assertIn('mode11', rules('M15 P11\nG92 X0. Y0. I10. J0.\nG90 G50 G1 X1. U0.5 V0.\nM30\n'))
        self.assertNotIn('mode11', rules('M15 P11\nG92 X0. Y0. I10. J0.\nG90 G1 X1. U0.5 V0.\nM30\n'))

    def test_absolute_mode_and_global_overcut(self):
        self.assertIn('sans_g90', rules('G92 X0. Y0.\nG1 X1.\nM30\n'))
        self.assertIn('g10_relatif', rules('G10 P9998 R0.01\nG90 G1 X1.\nM30\n'))   # G91 au démarrage : ajouté
        self.assertNotIn('g10_relatif', rules('G10 P9998 R0\nG90 G1 X1.\nM30\n'))   # R0 : rien ne change
        self.assertNotIn('g10_relatif', rules('G90\nG10 P9998 R0.01\nG1 X1.\nM30\n'))

    def test_offset_cancelled_after_wire_cut_and_idle_blocks(self):
        self.assertIn('annule_apres_coupe', rules('G90 G41 D1 G1 X1.\nM50\nG40\nM30\n'))
        self.assertNotIn('annule_apres_coupe', rules('G90 G41 D1 G1 X1.\nG40 G1 X2.\nM50\nM30\n'))
        self.assertIn('blocs_sans_mouvement', rules('G90 G41 D1 G1 X1.\nM01\nM04\nM00\nG40 G1 X2.\nM30\n'))
        self.assertNotIn('blocs_sans_mouvement', rules('G90 G41 D1 G1 X1.\nM01\nM04\nG1 X2.\nG40 G1 X3.\nM30\n'))

    def test_arc_radius_mismatch(self):
        self.assertIn('rayon_arc', rules('G90 G0 X0. Y0.\nG3 X10. Y0.3 I5. J0.\nM30\n'))
        self.assertNotIn('rayon_arc', rules('G90 G0 X0. Y0.\nG3 X10. Y0. I5. J0.\nM30\n'))

    def test_m15_before_the_g92_of_the_next_hole_is_valid(self):
        ok = 'G92 X0. Y0.\nM60\nG90 G1 X1.\nM50\nM15 P1\nG92 X1. Y0.\nM60\nG1 X2.\nM50\nM30\n'
        self.assertNotIn('m15_apres_g92', rules(ok))
        got = fu().check('G92 X0. Y0.\nM15 P1\nG90 G1 X1.\nM30\n')
        self.assertEqual([n for n, _m, _g, r in got if r == 'm15_apres_g92'], [2])

    def test_two_empty_blocks_after_the_wire_cut(self):
        self.assertNotIn('annule_apres_coupe', rules('G90 G41 D1 G1 X1.\nM50\n\n\nG40\nM30\n'))
        self.assertIn('annule_apres_coupe', rules('G90 G41 D1 G1 X1.\nM50\n\nG40\nM30\n'))
        self.assertNotIn('annule_apres_coupe', rules('G90 G41 D1 G1 X1.\nM50\n\n\nG40 G0 X2.\nM30\n'))

    def test_empty_blocks_count_only_right_after_the_wire_cut(self):
        self.assertIn('annule_apres_coupe', rules('G90 G41 D1 G1 X1.\nM50\n\n\nG0 X2.\nG40 G0 X3.\nM30\n'))

    def test_mode_11_corner_radius_and_arc_centre_words(self):
        head = 'M15 P11\nG92 X0. Y0. I10. J0.\n'
        self.assertIn('mode11', rules(head + 'G90 G1 X1. U0.5 V0. R2.\nM30\n'))
        self.assertIn('mode11', rules(head + 'G90 G48 G1 X1. U0.5 V0.\nM30\n'))
        self.assertNotIn('mode11', rules(head + 'G10 P9998 R0.\nG90 G1 X1. U0.5 V0.\nM30\n'))
        msg = next(m for _n, m, _g, r in fu().check('G90 G2 X1. Y0. I0.5 J0. K5\nM30\n') if r == 'sans_point')
        self.assertIn('K5', msg)
        self.assertNotIn('sans_point', rules('G90 G1 X1.\nM98 P12 L3\nM30\n'))   # L d'un M98 : des répétitions

    def test_huge_numbers_do_not_break_the_check(self):
        self.assertIsInstance(fu().check('O' + '9' * 400 + '\nG10 P' + '9' * 400 + ' R1.\nG90 G1 X1.\nM30\n'), list)

    def test_review_lines_for_the_posts(self):
        out = fu().review('G90 G41 D1 G1 X1.\nM60\nM30\n', 'Robocut essai')
        self.assertTrue(all(w.startswith('Robocut essai : ') for w in out), out)
        self.assertTrue(any('ligne 2' in w and 'à corriger avant l’usinage' in w for w in out), out)
        self.assertFalse(any(w.startswith('BLOQUANT') for w in out))


class PostU01(unittest.TestCase):

    def test_settings_written_program_reviewed(self):
        U = u01()
        tp, _op, s = run(drawing(square(40, 15, 20, 20)), compensation='calcul')
        res = U.write([tp], s, title='Essai')
        self.assertFalse(any(w.startswith('Fanuc Robocut U01 : ligne') for w in res.warnings), res.warnings)
        self.assertEqual(fu().check(res.text), [])

    def test_program_numbers(self):
        U = u01()
        n, warn = U.number_of('O9100', {'numero': 7})
        self.assertEqual(n, 7)
        self.assertIn('gardé par la commande', warn)
        n, warn = U.number_of('8100', {'numero': 7})
        self.assertEqual(n, 8100)
        self.assertIn('récrire', warn)
        self.assertEqual(U.number_of('piece', {'numero': 9500})[0], 1)
        self.assertEqual((U.next_number(8999), U.next_number(41), U.next_number(9999)), (1, 42, 1))
        self.assertEqual(U.number_of('77', {'numero': 1}), (77, ''))

    def test_decimals_at_most_the_resolution(self):
        U = u01()
        s = model.CamSetup(post_options={U.KEY: {'decimales': 6}, 'robocut': {'decimales': 6}})
        self.assertEqual(U.options_of(s)['decimales'], 4)
        self.assertEqual(iso().options_of(s)['decimales'], 4)
        self.assertEqual(fu()._decimals({'decimales': 6}), 4)

    def test_upper_and_lower_contours_in_taper_mode_11(self):
        U = u01()
        d, params = upper_lower()
        tp, _op, s = run(d, **params)
        before = U.write([tp], s).text                                         # d'office : comme avant
        self.assertIn('U3.', before)
        self.assertTrue(any(ln.startswith('G92 ') and 'U0. V0.' in ln for ln in before.splitlines()), before)
        self.assertNotIn('M15', before)
        s.post_options = {U.KEY: {'uv_sur': 'epaisseur'}}
        res = U.write([tp], s)
        lines = res.text.splitlines()
        g92 = [i for i, ln in enumerate(lines) if ln.startswith('G92 ')]
        self.assertEqual(lines[g92[0] - 1], 'M15 P11')                          # avant le premier G92
        self.assertTrue(all(lines[i].endswith(' I10. J0.') and ' U' not in lines[i] for i in g92), lines)
        self.assertTrue(any(' U1. V1.' in ln for ln in lines), lines)          # 3 × 10 ÷ 30
        self.assertFalse(any(g in res.text for g in ('G50', 'G51', 'G52')), res.text)
        self.assertNotIn('mode11', rules(res.text))
        self.assertTrue(any('mode de dépouille 11' in w for w in res.warnings), res.warnings)
        self.assertTrue(any('mode de dépouille 11' in w and 'guides' in w for w in U.write([tp], model.CamSetup(
            operations=s.operations)).warnings))                               # d'office : signalé

    def test_mode_11_g92_of_a_trace_carries_the_heights(self):
        from vectordrive.cam.model import Move, Toolpath
        U = u01()
        d, params = upper_lower()
        tp, _op, s = run(d, **params)
        s.operations.append(model.Operation(id='t1', name='Tracé', kind='gravure'))
        z = -0.1
        trace = Toolpath(op_id='t1', tool_id='x', name='Tracé', moves=[
            Move('rapid', 5, 5, 5), Move('plunge', 5, 5, z), Move('feed', 15, 5, z), Move('feed', 15, 10, z),
            Move('feed', 5, 5, z), Move('rapid', 5, 5, 5)])
        s.post_options = {U.KEY: {'uv_sur': 'epaisseur'}}
        res = U.write([trace, tp], s, stem='piece')
        lines = res.files[0][1].splitlines()
        g92 = [ln for ln in lines if ln.startswith('G92 ')]
        self.assertTrue(g92[0].startswith('G92 X5. Y5.'), lines)                # le tracé d'abord
        self.assertTrue(all(ln.endswith(' I10. J0.') for ln in g92), g92)       # I exigé sur chaque G92 (mode 11)
        self.assertEqual([r for r in rules(res.files[0][1]) if r == 'mode11'], [], lines)

    def test_mode_11_writes_no_arc_without_its_centre_offset(self):
        import math
        U = u01()
        circle = [(50 + 8 * math.cos(math.radians(a)), 25 + 8 * math.sin(math.radians(a))) for a in range(0, 360, 3)]
        d = drawing(circle, [(x + 1, y + 1) for x, y in circle])               # le haut décalé : U V constants
        bas, haut = d.layers[0].items
        tp, _op, s = run(d, inclinaison='haut_bas', bas=bas.id, haut=haut.id, guides=30)
        s.arc_fit = 0.01

        def arcs(text):
            return [ln for ln in text.splitlines() if ln.split() and ln.split()[0] in ('G2', 'G3')]
        self.assertTrue(arcs(U.write([tp], s).text))                            # d'office : des arcs, comme avant
        s.post_options = {U.KEY: {'uv_sur': 'epaisseur'}}
        res = U.write([tp], s)
        self.assertTrue(res.text)
        self.assertEqual(arcs(res.text), [])                                    # mode 11 : droites seules
        self.assertTrue(any('K L' in w for w in res.warnings), res.warnings)

    def test_mode_11_with_an_angle_taper_is_blocked(self):
        U = u01()
        d, params = upper_lower()
        d.layers[0].items.append(Shape(path=geom.Path([geom.polyline(square(10, 10, 10, 10), closed=True)])))
        cone = d.layers[0].items[-1]
        ops = [model.Operation(name='Haut bas', kind='fil_edm', side='interieur', params=params,
                               items=[it.id for it in d.layers[0].items[:2]]),
               model.Operation(name='Dépouille', kind='fil_edm', side='interieur', items=[cone.id],
                               params={'inclinaison': 'constante', 'angle': 2.0})]
        importlib.import_module('vectordrive.cam.wire_edm')
        s = model.CamSetup(operations=ops, post_options={U.KEY: {'uv_sur': 'epaisseur'}})
        tps = [strategies.compute(d, s, op) for op in ops]
        res = U.write(tps, s)
        self.assertEqual((res.text, res.files), ('', []))
        self.assertTrue(any(w.startswith('BLOQUANT') and 'G51 / G52' in w for w in res.warnings), res.warnings)
        s.post_options = {}
        self.assertIn('G51 T2.', U.write(tps, s).text)                          # d'office : écrit comme avant

    def test_mode_11_heights_from_the_u01_settings(self):
        U = u01()
        d, params = upper_lower()
        tp, _op, s = run(d, **params)
        s.post_options = {U.KEY: {'uv_sur': 'epaisseur', 'epaisseur': 12.0}}
        lines = U.write([tp], s).text.splitlines()
        self.assertTrue(all(ln.endswith(' I12. J0.') for ln in lines if ln.startswith('G92 ')), lines)
        self.assertTrue(any(' U1.2 V1.2' in ln for ln in lines), lines)        # 3 × 12 ÷ 30

    def test_tab_cut_in_g41_reported_in_the_u01_too(self):
        U = u01()
        from vectordrive.cam import wire_edm
        d = drawing(square(40, 15, 20, 20))
        tp, op, s = run(d)                                                      # compensation d'office : G41 D
        cy = next(c for c in tp.cycles if c.get('kind') == 'fil_edm')
        wire_edm.apply_tab(op, cy['chutes'][0]['attache_proposee'])
        res = U.write([strategies.compute(d, s, op)], s)
        self.assertTrue(any(w.startswith('Fanuc Robocut U01 : ligne ') and 'après la coupe du fil' in w
                            for w in res.warnings), res.warnings)

    def test_program_plane_on_top_gives_a_negative_thickness(self):
        U = u01()
        self.assertEqual(U.program_heights({'epaisseur': 12.0, 'plan': 0.0}), (12.0, 0.0))
        self.assertEqual(U.program_heights({'epaisseur': 12.0, 'plan': 12.0}), (-12.0, 12.0))
        self.assertEqual(U.program_heights({'epaisseur': 12.0, 'plan': 4.0}), (8.0, 4.0))
        self.assertIsNone(U.program_heights({'epaisseur': 0.0}))

    def test_heights_on_each_g92_for_an_angle_taper(self):
        U = u01()
        tp, _op, s = run(drawing(square(40, 15, 20, 20)), compensation='calcul', inclinaison='constante', angle=-1.5)
        self.assertFalse(any(' I' in ln for ln in U.write([tp], s).text.splitlines() if ln.startswith('G92')))
        s.post_options = {U.KEY: {'hauteurs_g92': True}}
        text = U.write([tp], s).text
        self.assertTrue(any(ln.startswith('G92 ') and ln.endswith(' I10. J0.') for ln in text.splitlines()), text)
        self.assertIn('G52 T1.5', text)                                         # dépouille par angle : gardée
        self.assertNotIn('M15', text)

    def test_layer_heights_carry_the_uv_basis(self):
        U = u01()
        s = model.CamSetup(post_options={U.KEY: {'uv_sur': 'epaisseur'}})
        self.assertEqual(U.heights(s, [])['uv_sur'], 'epaisseur')
        self.assertEqual(U.heights(model.CamSetup(), [])['uv_sur'], 'guides')


class Layer(unittest.TestCase):
    """Le dessus de la pièce dans le calque : U V déclarés = écart du fil sur l'épaisseur (le manuel)."""

    TEXT = 'G92 X0. Y0.\nM60\nG90 G1 X5. U1. V0.\nY5.\nM50\nM30\n'

    def tops(self, reglages):
        F = fu()
        return [F.nodes(sh) for sh in F.shapes(self.TEXT, reglages=reglages)
                if sh.extra[F.ITEM_KEY]['role'] == 'dessus']

    def test_declared_uv_over_the_thickness(self):
        top = self.tops({'epaisseur': 10.0, 'plan': 0.0, 'guides': 30.0})[0]
        self.assertAlmostEqual(top[1][0], 6.0)                                   # 5 + 1, pas 5 + 1 × 10 ÷ 30
        top = self.tops({'epaisseur': 10.0, 'plan': 0.0})[0]                     # sans distance entre guides
        self.assertAlmostEqual(top[1][0], 6.0)

    def test_guides_basis_for_a_program_written_so(self):
        top = self.tops({'epaisseur': 10.0, 'plan': 0.0, 'guides': 30.0, 'uv_sur': 'guides'})[0]
        self.assertAlmostEqual(top[1][0], 5.0 + 10.0 / 30.0)
        self.assertEqual(self.tops({'epaisseur': 10.0, 'plan': 10.0}), [])       # plan = dessus : rien au-dessus

    def test_layer_settings_from_before_this_round_read_on_the_guides(self):
        top = self.tops({'epaisseur': 10.0, 'plan': 0.0, 'guides': 30.0, 'uv_mode': 'modal'})[0]
        self.assertAlmostEqual(top[1][0], 5.0 + 10.0 / 30.0)                    # calque d'avant : son écriture


class PostIso(unittest.TestCase):

    def test_tab_cut_offset_cancelled_after_the_wire_cut_is_reported(self):
        R = iso()
        from vectordrive.cam import wire_edm
        d = drawing(square(40, 15, 20, 20))
        tp, op, s = run(d)
        cy = next(c for c in tp.cycles if c.get('kind') == 'fil_edm')
        wire_edm.apply_tab(op, cy['chutes'][0]['attache_proposee'])
        res = R.write([strategies.compute(d, s, op)], s)
        self.assertIn('M50\nG40 G50\n', res.text)                               # comme avant (question posée)
        self.assertTrue(any(w.startswith('Fanuc Robocut : ligne ') and 'après la coupe du fil' in w
                            for w in res.warnings), res.warnings)

    def test_upper_and_lower_uv_basis_reported(self):
        R = iso()
        d, params = upper_lower()
        tp, _op, s = run(d, **params)
        res = R.write([tp], s)
        self.assertTrue(any('mode de dépouille 11' in w for w in res.warnings), res.warnings)


class Dialog(unittest.TestCase):

    def test_settings_window_has_the_two_new_settings(self):
        u01()
        from vectordrive.ui import u01_dialog
        vals = u01_dialog.current(model.CamSetup())
        self.assertEqual((vals['uv_sur'], vals['hauteurs_g92']), ('guides', False))
        dlg = u01_dialog.U01Dialog(None, vals)
        dlg.cb_sur.setCurrentIndex(dlg.cb_sur.findData('epaisseur'))
        dlg.ck_g92.setChecked(True)
        got = dlg.values()
        self.assertEqual((got['uv_sur'], got['hauteurs_g92']), ('epaisseur', True))
        dlg.deleteLater()


if __name__ == '__main__':
    unittest.main()
