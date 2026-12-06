"""Round rrobo (demande du 06/12 : « Fanuc Robocut ne produit toujours pas de code U01 : doit le faire comme avec le
fanuc tape cut w0, et le fichier doit être visualisé modifiable et exploitable dans un calque créé pour l'occasion,
avec les réglages hauteurs, u et v (user décide si le forcage u et v dure jusqu'à la prochaine déclaration) »).
Le post U01 (forme d'un U01 de TAPE CUT, données inventées), U V forcés modaux ou ponctuels, le calque du programme
(créé, rempli à neuf, points déplacés relus), les réglages gardés dans le dessin (.vdz)."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrobo.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : le post Robocut n’écrivait pas de U01 (format TAPE CUT) ni de calque du programme'


def u01():
    try:
        from vectordrive.cam.post import robocut_u01
    except ImportError:
        raise AssertionError(BEFORE)
    return robocut_u01


def fu():
    try:
        from vectordrive.cam import fanuc_u01
    except ImportError:
        raise AssertionError(BEFORE)
    return fanuc_u01


def drawing(pts=((40, 15), (60, 15), (60, 35), (40, 35))):
    d = Document()
    d.plate = Plate(width=100.0, height=50.0, thickness=10.0)
    d.layers[0].items.append(Shape(path=geom.Path([geom.polyline(list(pts), closed=True)])))
    return d


def paths(d, taper=True, **extra):
    """Deux opérations sur le même carré : fil droit, puis dépouille de 1,5° à droite ; parcours décalés ici (G40,
    comme TAPE CUT W0)."""
    ops = [model.Operation(name='Droit', kind='fil_edm', side='interieur', params={'compensation': 'calcul', **extra})]
    if taper:
        ops.append(model.Operation(name='Dépouille', kind='fil_edm', side='interieur',
                                   params={'compensation': 'calcul', 'inclinaison': 'constante', 'angle': -1.5,
                                           **extra}))
    s = model.CamSetup(operations=ops)
    return [strategies.compute(d, s, op) for op in ops], s


EXPECTED = """%
O0001 (ESSAI)
G10 P9998 R0
G92 X42.121 Y17.121
M60
G90 G40 G50 G1 X40.145 Y15.145 S1
X59.855
Y34.855
X40.145
Y15.145
X42.121 Y17.121
M50
G92 X42.121 Y17.121
M60
G90 G40 G52 T1.5 G1 X40.145 Y15.145 S1
X59.855
Y34.855
X40.145
Y15.145
G50 X42.121 Y17.121
M50
M30
%
"""


class Post(unittest.TestCase):

    def test_tapecut_w0_structure(self):
        U = u01()
        tps, s = paths(drawing())
        res = U.write(tps, s, title='Essai', stem='piece')
        self.assertEqual(res.text, EXPECTED)
        self.assertEqual(res.files, [('piece.U01', EXPECTED)])
        self.assertEqual(res.extension, '.U01')
        self.assertNotIn('(', ''.join(EXPECTED.splitlines()[2:]))                # un seul commentaire : le titre
        self.assertTrue(any('TAPE CUT' in w for w in res.warnings))
        self.assertTrue(U.write.wire_edm)

    def test_program_number_from_the_file_name(self):
        U = u01()
        tps, s = paths(drawing(), taper=False)
        res = U.write(tps, s, title='Essai', stem='O4321')
        self.assertEqual(res.files[0][0], 'O4321.U01')
        self.assertEqual(res.text.splitlines()[1], 'O4321 (ESSAI)')
        s.post_options = {'robocut_u01': {'numero': 42, 'titre': False}}
        self.assertEqual(U.write(tps, s, title='Essai', stem='piece').text.splitlines()[1], 'O0042')

    def test_arcs_and_modal_words(self):
        import math
        U = u01()
        circle = [(50 + 8 * math.cos(math.radians(a)), 25 + 8 * math.sin(math.radians(a))) for a in range(0, 360, 3)]
        tps, s = paths(drawing(circle), taper=False)
        lines = U.write(tps, s).text.splitlines()
        arcs = [ln for ln in lines if ln.split()[0] in ('G2', 'G3')]
        self.assertTrue(arcs, lines)
        self.assertTrue(all(' I' in ln and ' J' in ln and ln.split()[1].startswith('X') for ln in arcs))
        self.assertFalse(any('G17' in ln or 'G02' in ln or 'G01' in ln or 'G00' in ln for ln in lines))
        codes = [ln.split()[0] for ln in lines if ln[:1] in 'GXY']
        for a, b in zip(codes, codes[1:]):                                        # code répété : jamais
            self.assertFalse(a == b and a in ('G1', 'G2', 'G3', 'G0'), (a, b))

    def test_settings_condition_return_heights(self):
        U = u01()
        tps, s = paths(drawing())
        s.post_options = {'robocut_u01': {'condition': 3, 'condition_depouille': 5, 'retour': 'zero',
                                          'ligne_g10': '', 'epaisseur': 12.0, 'guides': 40,
                                          'ligne_hauteurs': 'G10 P9999 R{epaisseur} Q{plan} K{guides}'}}
        lines = U.write(tps, s).text.splitlines()
        self.assertIn('G10 P9999 R12. Q0. K40.', lines)                          # réglage, plan de l'opération
        self.assertNotIn('G10 P9998 R0', lines)
        self.assertTrue(lines[5].endswith(' S3') and 'G52 T1.5' in lines[14] and lines[14].endswith(' S5'), lines)
        self.assertEqual(lines[-3:], ['G0 X0. Y0.', 'M30', '%'])
        for bad in ('G10 R{epaisseur.x}', 'G10 R{0}', 'G10 R{plan:q}', 'G10 R{epaisseur'):
            s.post_options['robocut_u01']['ligne_hauteurs'] = bad
            res = U.write(tps, s)                                                 # jamais d'exception
            self.assertTrue(res.files, bad)
            self.assertTrue(any('ligne des hauteurs illisible' in w for w in res.warnings), (bad, res.warnings))
            self.assertNotIn('G10 R', res.text)
        h = U.heights(s, tps)
        self.assertEqual((h['epaisseur'], h['plan'], h['guides'], h['uv_mode']), (12.0, 0.0, 40.0, 'modal'))
        s.post_options = {}
        h = U.heights(s, tps)                                                     # celles de l'opération
        self.assertEqual((h['epaisseur'], h['guides']), (10.0, 30.0))

    def test_forced_uv_modal_or_ponctual(self):
        U = u01()
        tps, s = paths(drawing(), taper=False)
        s.post_options = {'robocut_u01': {'forcages': [{'ligne': 8, 'u': 5, 'v': -5}]}}
        lines = U.write(tps, s).text.splitlines()
        self.assertEqual(lines[7], 'Y34.855 U5. V-5.')                           # modal : rien d'autre
        self.assertEqual(lines[8], 'X40.145')
        s.post_options = {'robocut_u01': {'uv_mode': 'ponctuel', 'forcages': [{'ligne': 8, 'u': 5, 'v': -5}]}}
        lines = U.write(tps, s).text.splitlines()
        self.assertEqual(lines[7], 'Y34.855 U5. V-5.')
        self.assertEqual(lines[8], 'X40.145 U0. V0.')                            # ponctuel : redéclaré au suivant
        s.post_options = {'robocut_u01': {'uv_mode': 'ponctuel', 'forcages': [
            {'ligne': 7, 'u': 1, 'v': 1, 'mode': 'modal'}, {'ligne': 8, 'u': 5, 'v': -5}]}}
        lines = U.write(tps, s).text.splitlines()
        self.assertEqual(lines[6:9], ['X59.855 U1. V1.', 'Y34.855 U5. V-5.', 'X40.145 U1. V1.'])   # ceux d'avant
        s.post_options['robocut_u01']['uv_retour'] = 'zero'
        self.assertEqual(U.write(tps, s).text.splitlines()[8], 'X40.145 U0. V0.')

    def test_forcing_checked_by_its_point(self):
        U = u01()
        tps, s = paths(drawing(), taper=False)
        s.post_options = {'robocut_u01': {'forcages': [{'ligne': 8, 'u': 5, 'v': -5, 'x': 59.855, 'y': 34.855}]}}
        res = U.write(tps, s)
        self.assertEqual(res.text.splitlines()[7], 'Y34.855 U5. V-5.')           # le point est le bon : écrit
        self.assertFalse(any('non vérifié' in w or 'ignorés' in w for w in res.warnings), res.warnings)
        s.post_options = {'robocut_u01': {'forcages': [{'ligne': 8, 'u': 5, 'v': -5, 'x': 40.145, 'y': 34.855}]}}
        res = U.write(tps, s)                                                     # programme refait autrement
        self.assertNotIn('U5.', res.text)
        self.assertTrue(any('ligne 8 ignorés' in w and 'X40.145 Y34.855' in w for w in res.warnings), res.warnings)
        s.post_options = {'robocut_u01': {'forcages': [{'ligne': 8, 'u': 5, 'v': -5}]}}
        res = U.write(tps, s)                                                     # sans point : écrit, signalé
        self.assertIn('U5.', res.text)
        self.assertTrue(any('non vérifié' in w for w in res.warnings), res.warnings)

    def test_program_number_four_digits(self):
        U = u01()
        tps, s = paths(drawing(), taper=False)
        res = U.write(tps, s, title='Essai', stem='O12345')
        self.assertEqual(res.text.splitlines()[1], 'O0001 (ESSAI)')              # refusé : le réglage
        self.assertTrue(any('12345' in w for w in res.warnings), res.warnings)
        self.assertEqual(U.number_of('77', {'numero': 1}), (77, ''))
        n, warn = U.number_of('piece', {'numero': 123456})
        self.assertEqual(n, 1)
        self.assertIn('123456', warn)

    def test_machine_settings_from_the_iso_post(self):
        U = u01()
        tps, s = paths(drawing(), taper=False)
        s.post_options = {'robocut': {'decimales': 4, 'inverser_uv': True, 'fin': 'M02'}}
        o = U.options_of(s)
        self.assertEqual((o['decimales'], o['inverser_uv'], o['fin']), (4, True, 'M30'))   # fin : pas reprise
        s.post_options['robocut_u01'] = {'decimales': 2}
        self.assertEqual(U.options_of(s)['decimales'], 2)                        # le sien d'abord

    def test_iso_post_points_to_the_u01(self):
        from vectordrive.cam.post import robocut
        from vectordrive.plugins import REGISTRY
        U = u01()
        tps, s = paths(drawing(), taper=False)
        with mock.patch.dict(REGISTRY.posts, {U.KEY: (U.LABEL, U.write)}):
            res = robocut.write(tps, s)
        self.assertTrue(any('TAPE CUT' in w and 'U01' in w for w in res.warnings[:2]), res.warnings)
        with mock.patch.dict(REGISTRY.posts, {}, clear=True):                    # plugin d'avant : pas déclaré
            res = robocut.write(tps, s)
        self.assertFalse(any('TAPE CUT' in w for w in res.warnings), res.warnings)

    def test_ponctual_forcings_in_a_row(self):
        U = u01()
        tps, s = paths(drawing(), taper=False)
        s.post_options = {'robocut_u01': {'uv_mode': 'ponctuel', 'forcages': [
            {'ligne': 7, 'u': 1, 'v': 1, 'mode': 'modal'}, {'ligne': 8, 'u': 5, 'v': 5}, {'ligne': 9, 'u': 3, 'v': 3}]}}
        lines = U.write(tps, s).text.splitlines()
        self.assertEqual(lines[6:10], ['X59.855 U1. V1.', 'Y34.855 U5. V5.', 'X40.145 U3. V3.',
                                       'Y15.145 U1. V1.'])                        # ceux d'avant les deux forçages
        s.post_options = {'robocut_u01': {'forcages': [                           # retour propre au forçage ;
            {'ligne': 7, 'u': 1, 'v': 1}, {'ligne': 8, 'u': 9, 'v': 9},           # même ligne deux fois : la
            {'ligne': 8, 'u': 5, 'v': 5, 'mode': 'ponctuel', 'retour': 'zero'}]}}   # dernière
        lines = U.write(tps, s).text.splitlines()
        self.assertEqual(lines[6:9], ['X59.855 U1. V1.', 'Y34.855 U5. V5.', 'X40.145 U0. V0.'])

    def test_forcing_on_a_line_without_motion_is_ignored(self):
        U = u01()
        tps, s = paths(drawing(), taper=False)
        s.post_options = {'robocut_u01': {'forcages': [{'ligne': 3, 'u': 5, 'v': 5}]}}
        res = U.write(tps, s)
        self.assertNotIn('U5.', res.text)
        self.assertTrue(any('ligne 3' in w for w in res.warnings), res.warnings)

    def test_blocked_and_machine_compensation(self):
        U = u01()
        tps, s = paths(drawing(), taper=False)
        s.output_orient = 'miroir_y'
        res = U.write(tps, s)
        self.assertEqual((res.text, res.files), ('', []))
        self.assertTrue(any(w.startswith('BLOQUANT') for w in res.warnings))
        d = drawing()
        op = model.Operation(name='G41', kind='fil_edm', side='interieur')
        s2 = model.CamSetup(operations=[op])
        res = U.write([strategies.compute(d, s2, op)], s2)
        self.assertIn('G90 G41 D1 G50 G1', res.text)
        self.assertTrue(any('registres D1' in w for w in res.warnings), res.warnings)

    def test_read_back_matches_the_paths(self):
        from vectordrive.cam import postcheck
        U = u01()
        tps, s = paths(drawing())
        res = U.write(tps, s)
        self.assertTrue(postcheck.is_program(res.files[0][0]))
        self.assertEqual(postcheck.verify(res.files, tps, s), [])

    def test_registered_with_the_robocut_machine(self):
        from vectordrive.cam.post import robocut
        U = u01()
        api = mock.Mock()
        robocut.register(api)
        api.add_post.assert_any_call('robocut_u01', U.LABEL, U.write)
        args = api.add_machine.call_args
        self.assertEqual(args.kwargs['posts'][0], 'robocut_u01')                 # U01 d'abord
        self.assertIn('robocut', args.kwargs['posts'])
        self.assertIn('robocut_u01_reglages', [c.args[0] for c in api.add_action.call_args_list])


class Program(unittest.TestCase):

    def test_read(self):
        F = fu()
        prog = F.read('%\nO12 (T)\nG10 P9998 R0\nG92 X1. Y2.\nM60\nG90 G40 G52 T2.5 G1 Y5. S1\nX4. U2. V-1.\n'
                      'G3 X6. Y7. I0. J2.\nM50\nG50 G0 X0. Y0.\nM30\n%\n')
        self.assertEqual(prog.number, 'O12')
        kinds = [(m.line, m.kind) for m in prog.moves]
        self.assertEqual(kinds, [(6, 'coupe'), (7, 'coupe'), (8, 'arc'), (10, 'rapide')])
        a, b, c, r = prog.moves
        self.assertEqual((a.start, a.end, a.taper, a.threaded), ((1.0, 2.0), (1.0, 5.0), ('droite', 2.5), True))
        self.assertIsNone(a.uv)                                                   # aucun U V déclaré : la dépouille
        self.assertIsNone(prog.uv_before(7))
        self.assertEqual((b.uv, b.forced, c.uv, c.forced), ((2.0, -1.0), True, (2.0, -1.0), False))   # modaux
        self.assertEqual((c.center, c.cw), ((4.0, 7.0), False))
        self.assertEqual((r.taper, r.threaded), (('', 0.0), False))
        self.assertEqual(prog.uv_before(8), (2.0, -1.0))
        g92 = F.read('G92 X0 Y0\nG1 X5.\nG92 X0. Y0.\nG1 X1.\n')                # zéro déplacé : tracé continu
        self.assertEqual(g92.moves[1].end, (6.0, 0.0))
        self.assertTrue(g92.moves[1].shifted)

    def test_force_uv(self):
        F = fu()
        text = 'G92 X0. Y0.\nG1 X5.\nY5.\nX0. (COIN)\n'
        out, back, _note = F.force_uv(text, 3, 1.5, -2, 'modal')
        self.assertEqual((out.splitlines()[2], back), ('Y5. U1.5 V-2.', None))
        out, back, _note = F.force_uv(text, 3, 1.5, -2, 'ponctuel')
        self.assertEqual(out.splitlines()[2:4], ['Y5. U1.5 V-2.', 'X0. U0. V0. (COIN)'])
        self.assertEqual(back, 4)
        out2, _b, _n = F.force_uv(out, 3, 3, 3, 'modal')                         # remplacés, pas ajoutés
        self.assertEqual(out2.splitlines()[2], 'Y5. U3. V3.')
        with self.assertRaises(ValueError):
            F.force_uv(text, 1, 1, 1)                                             # G92 : pas un mouvement
        dat = '%\nG92X0Y0\nG1X5.\nY5.\nX0.\n%'
        out, _b, _n = F.force_uv(dat, 4, 5, -5, 'ponctuel')                      # DAT : sans espaces
        self.assertEqual(out.splitlines()[3:5], ['Y5.U5.V-5.', 'X0.U0.V0.'])
        self.assertEqual(F.fnum(12), '12.')
        self.assertEqual(F.fnum(-0.0004), '0.')
        self.assertEqual(F.fnum(-2.7500), '-2.75')
        with self.assertRaises(ValueError):
            F.force_uv('G92 X0. Y0.\nG91 G1 X5.\nY5.\n', 2, 1, 1)               # relatif : refusé

    def test_ponctual_u_and_v_apart(self):
        F = fu()
        text = 'G92 X0. Y0.\nG1 X5. U1. V1.\nY5.\nX0. U2.\n'                     # 4 axes : la suivante a U seul
        out, back, _note = F.force_uv(text, 3, 3, 3, 'ponctuel')
        self.assertEqual(out.splitlines()[2:4], ['Y5. U3. V3.', 'X0. U2. V1.'])   # son U gardé, V d'avant remis
        self.assertEqual(back, 4)
        out, _b, note = F.force_uv(text.replace('U2.', 'U2. V2.'), 3, 3, 3, 'ponctuel')
        self.assertEqual(out.splitlines()[3], 'X0. U2. V2.')
        self.assertIn('U et V', note)

    def test_u0_v0_is_a_straight_wire(self):
        F = fu()
        taper = 'G92 X0. Y0.\nM60\nG90 G52 T2. G1 X5.\nY5.\nX0.\nM50\n'
        with self.assertRaises(ValueError) as cm:                                 # rien de déclaré avant, dépouille
            F.force_uv(taper, 4, 1, 1, 'ponctuel', 'precedent')
        self.assertIn('U0 V0', str(cm.exception))
        out, back, note = F.force_uv(taper, 4, 1, 1, 'ponctuel', 'zero')
        self.assertEqual((out.splitlines()[4], back), ('X0. U0. V0.', 5))
        self.assertIn('fil droit', note)
        straight = 'G92 X0. Y0.\nM60\nG90 G50 G1 X5.\nY5.\nX0.\nM50\n'
        out, _b, _n = F.force_uv(straight, 4, 1, 1, 'ponctuel', 'precedent')     # hors dépouille : U0 V0
        self.assertEqual(out.splitlines()[4], 'X0. U0. V0.')
        h = {'epaisseur': 10.0, 'plan': 0.0, 'guides': 30.0}
        roles = [s.extra[F.ITEM_KEY]['role'] for s in F.shapes(taper, reglages=h)]
        self.assertIn('dessus', roles)                                            # la dépouille penche le fil
        declared = taper.replace('G1 X5.', 'G1 X5. U0. V0.')
        roles = [s.extra[F.ITEM_KEY]['role'] for s in F.shapes(declared, reglages=h)]
        self.assertNotIn('dessus', roles)                                         # U0 V0 déclarés : fil droit
        renamed = taper.replace('G92 X0. Y0.', 'G92 X0. Y0. U0. V0.')             # 4 axes : les axes renommés,
        self.assertIsNone(F.read(renamed).moves[0].uv)                            # pas une déclaration
        roles = [s.extra[F.ITEM_KEY]['role'] for s in F.shapes(renamed, reglages=h)]
        self.assertIn('dessus', roles)                                            # la dépouille reste dessinée

    def test_same_line_forced_twice(self):
        F = fu()
        text = 'G92 X0. Y0.\nG1 X5. U1. V1.\nY5.\nX0.\n'
        out, _b, _n = F.force_uv(text, 3, 2, 2, 'modal')
        before = F.uv_at(text, 3)                                                 # retenus au premier forçage
        self.assertEqual(before, (1.0, 1.0))
        again, _b, _n = F.force_uv(out, 3, 5, 5, 'ponctuel', before=before)
        self.assertEqual(again.splitlines()[2:4], ['Y5. U5. V5.', 'X0. U1. V1.'])   # pas U2 V2 du 1er forçage
        none, _b, _n = F.force_uv(out, 3, 5, 5, 'ponctuel', before=None)
        self.assertEqual(none.splitlines()[3], 'X0. U0. V0.')

    def test_two_ponctual_forcings_in_a_row(self):
        F = fu()
        text = 'G92 X0. Y0.\nG1 X5. U1. V1.\nY5.\nX0.\nY0.\n'
        out, _b, _n = F.force_uv(text, 3, 5, 5, 'ponctuel')
        out, _b, _n = F.force_uv(out, 4, 3, 3, 'ponctuel')
        self.assertEqual(out.splitlines()[2:5], ['Y5. U5. V5.', 'X0. U3. V3.', 'Y0. U1. V1.'])   # pas U5 V5

    def test_modal_forcing_across_a_wire_cut_is_reported(self):
        F = fu()
        text = 'G92 X0. Y0.\nM60\nG1 X5.\nY5.\nM50\nG0 X0. Y0.\n'
        _out, _b, note = F.force_uv(text, 4, 1, 1, 'modal')
        self.assertIn('M50', note)
        self.assertIn('ligne 5', note)
        _out, _b, note = F.force_uv(text + 'G1 X1. U0. V0.\n', 3, 1, 1, 'modal')
        self.assertIn('M50', note)
        _out, _b, note = F.force_uv('G92 X0. Y0.\nG1 X5.\nY5. U0. V0.\nM50\n', 2, 1, 1, 'modal')
        self.assertEqual(note, '')                                                # redéclarés avant M50


class Layer(unittest.TestCase):

    def program(self, **opts):
        U = u01()
        d = drawing()
        tps, s = paths(d)
        s.post_options = {'robocut_u01': opts} if opts else {}
        res = U.write(tps, s, title='Essai', stem='O4321')
        return d, res.text, U.heights(s, tps)

    def test_layer_created_then_replaced(self):
        F = fu()
        d, text, h = self.program()
        active = d.active_layer.id
        L, created = F.put_layer(d, 'O4321.U01', text, path='C:/x/O4321.U01', origin=(0, 0), reglages=h,
                                 post='robocut_u01')
        self.assertTrue(created)
        self.assertEqual((len(d.layers), d.layers[-1], L.name), (2, L, 'Programme U01 : O4321.U01'))
        self.assertEqual(d.active_layer.id, active)                              # le calque actif ne change pas
        rec = F.record(L)
        self.assertEqual((rec['nom'], rec['texte'], rec['chemin'], rec['reglages']['epaisseur']),
                         ('O4321.U01', text, 'C:/x/O4321.U01', 10.0))
        roles = [it.extra[F.ITEM_KEY]['role'] for it in L.items]
        self.assertEqual(roles.count('coupe'), 2)
        self.assertIn('dessus', roles)                                           # le fil penche : le dessus
        self.assertTrue(all(it.extra[strategies.DRAWN_PATH] for it in L.items))
        op = model.Operation(name='Gravure', kind='gravure', sources=[it.tool for it in L.items])
        self.assertFalse(set(map(id, strategies.source_items(d, op))) & set(map(id, L.items)))   # jamais usiné
        old_ids = [it.id for it in L.items]
        L.visible = False
        _d, text2, h2 = self.program(forcages=[{'ligne': 8, 'u': 5, 'v': -5}])
        L2, created = F.put_layer(d, 'o4321.u01', text2, origin=(0, 0), reglages=h2)
        self.assertFalse(created)
        self.assertIs(L2, L)                                                     # le même calque, rempli à neuf
        self.assertEqual(len(d.layers), 2)
        self.assertFalse(L.visible)
        self.assertFalse(set(old_ids) & {it.id for it in L.items})
        self.assertIn('force', [it.extra[F.ITEM_KEY]['role'] for it in L.items])
        L3, created = F.put_layer(d, 'O4322.U01', text, origin=(0, 0))
        self.assertTrue(created)
        self.assertEqual(F.layers(d), [L, L3])                                   # un calque par programme

    def test_points_moved_in_the_layer_rewrite_their_line(self):
        F = fu()
        d, text, h = self.program()
        L, _c = F.put_layer(d, 'O4321.U01', text, origin=(10, 5), reglages=h)
        cut = next(it for it in L.items if it.extra[F.ITEM_KEY]['role'] == 'coupe')
        lines = cut.extra[F.ITEM_KEY]['lignes']
        k = lines.index(8)                                                       # « Y34.855 » : (59.855, 34.855)
        c = cut.path.contours[0]
        pts = F.nodes(cut)
        self.assertAlmostEqual(pts[k][0], 69.855, 6)                             # le zéro du programme en (10, 5)
        pts[k] = (pts[k][0] + 1.0, pts[k][1] + 0.5)
        cut.path = geom.Path([geom.polyline(pts, closed=c.closed)])
        new, done, warns = F.text_from_layer(L)
        self.assertEqual(done, [8, 9])
        self.assertEqual(new.splitlines()[7], 'X60.855 Y35.355')
        self.assertEqual(new.splitlines()[8], 'X40.145 Y34.855')                 # la suivante omettait Y : écrit,
        self.assertEqual(new.splitlines()[6], text.splitlines()[6])               # son point ne bouge pas
        before = [m.end for m in F.read(text).moves]
        after = [m.end for m in F.read(new).moves]
        self.assertEqual([k for k, (a, b) in enumerate(zip(before, after)) if a != b], [2])   # seul le point déplacé
        F.set_text(d, L, new)
        self.assertEqual(F.record(L)['texte'], new)
        cut = next(it for it in L.items if it.extra[F.ITEM_KEY]['role'] == 'coupe')
        cut.path = geom.Path([geom.polyline(F.nodes(cut)[:-1])])                # un point retiré : pas relu
        _t, done, warns = F.text_from_layer(L)
        self.assertEqual(done, [])
        self.assertTrue(any('pas relu' in w for w in warns))

    def test_hole_moved_with_its_g92(self):
        F = fu()
        text = ('%\nO0001\nG92 X0. Y0.\nM60\nG90 G40 G50 G1 X5. S1\nY5.\nM50\nG0 X20. Y0.\nG92 X20. Y0.\nM60\n'
                'G90 G40 G50 G1 X25. S1\nM50\nM30\n%')
        d = drawing()
        L, _c = F.put_layer(d, 'T.U01', text)
        rapid = next(it for it in L.items if it.extra[F.ITEM_KEY]['role'] == 'rapide')
        self.assertEqual(rapid.extra[F.ITEM_KEY]['lignes'], [None, 8])
        pts = F.nodes(rapid)
        rapid.path = geom.Path([geom.polyline([pts[0], (20.0, 3.0)])])
        new, done, warns = F.text_from_layer(L)
        lines = new.splitlines()
        self.assertEqual(done, [8, 9, 11])
        self.assertEqual(lines[7:9], ['G0 X20. Y3.', 'G92 X20. Y3.'])             # le G92 suit son trou
        self.assertEqual(lines[10], 'G90 G40 G50 G1 X25. Y0. S1')                 # Y omis : celui d'avant
        self.assertEqual(F.read(new).moves[-1].end, (25.0, 0.0))
        other = text.replace('G92 X20. Y0.', 'G92 X0. Y0.')                       # zéro renommé ailleurs : refusé
        L2, _c = F.put_layer(d, 'T2.U01', other)
        rapid = next(it for it in L2.items if it.extra[F.ITEM_KEY]['role'] == 'rapide')
        pts = F.nodes(rapid)
        rapid.path = geom.Path([geom.polyline([pts[0], (20.0, 3.0)])])
        new, done, warns = F.text_from_layer(L2)
        self.assertEqual((new, done), (other, []))
        self.assertTrue(any('G92' in w and 'refusé' in w for w in warns), warns)

    def test_program_layer_is_not_read_by_the_computation(self):
        F = fu()
        d, text, h = self.program()
        sig = strategies._doc_signature(d)
        L, _c = F.put_layer(d, 'O4321.U01', text, origin=(0, 0), reglages=h)
        self.assertEqual(strategies._doc_signature(d), sig)                      # posé : rien à recalculer
        F.set_text(d, L, text + '\nG0 X1. Y1.')
        self.assertEqual(strategies._doc_signature(d), sig)                      # retouché : non plus
        op = model.Operation(name='Choisis', kind='gravure', items=[it.id for it in L.items])
        self.assertEqual(strategies.source_items(d, op), [])                     # jamais usiné, même choisi
        d.layers[0].items.append(Shape(path=geom.Path([geom.polyline([(1, 1), (2, 2)])])))
        self.assertNotEqual(strategies._doc_signature(d), sig)                   # le dessin, lui, compte

    def test_saved_in_the_vdz(self):
        from vectordrive.io import native
        F = fu()
        d, text, h = self.program()
        s = model.CamSetup(post_options={'robocut_u01': {'uv_mode': 'ponctuel', 'epaisseur': 8.0,
                                                         'forcages': [{'ligne': 8, 'u': 5, 'v': -5, 'mode': ''}]}})
        model.store(d, s)
        L, _c = F.put_layer(d, 'O4321.U01', text, origin=(0, 0), reglages=h)
        path = os.path.join(tempfile.mkdtemp(), 'fil.vdz')
        native.write(d, path)
        back = native.read(path)
        L2 = F.layer_of(back, 'O4321.U01')
        self.assertIsNotNone(L2)
        self.assertEqual(F.record(L2)['texte'], text)
        self.assertEqual(len(L2.items), len(L.items))
        self.assertTrue(L2.extra.get(strategies.NOT_COMPUTED))                   # toujours hors du calcul
        sig = strategies._doc_signature(back)
        back.layers.remove(L2)
        self.assertEqual(strategies._doc_signature(back), sig)                   # relu : l'empreinte sans lui
        back.layers.append(L2)
        o = u01().options_of(model.setup_of(back))
        self.assertEqual((o['uv_mode'], o['epaisseur'], o['forcages'][0]['ligne']), ('ponctuel', 8.0, 8))


class OnlyInTheVdz(unittest.TestCase):
    """Le calque du programme, comme une plaque de reprise : seul le VDZ le reçoit."""

    def setUp(self):
        F = fu()
        U = u01()
        self.d = drawing()
        tps, s = paths(self.d, taper=False)
        self.text = U.write(tps, s).text
        self.L, _c = F.put_layer(self.d, 'O4321.U01', self.text)
        self.mine = {id(it) for it in self.L.items}
        self.dir = tempfile.mkdtemp()

    def count(self, doc):
        return sum(1 for _ in doc.iter_leaves())

    def test_not_drawn_printed_nor_engraved(self):
        from vectordrive.cam import fixture as FX
        from vectordrive.ui import print_dialog
        self.assertTrue(FX.is_view_layer(self.L))
        self.assertFalse(FX.is_plate_layer(self.L))                              # pas pris pour une plaque
        self.assertNotIn(self.L, FX.without_plates(self.d).layers)               # tracé, relief, autres formats
        self.assertNotIn(self.L, FX.shown(self.d)[0].layers)                     # BAT, impression
        self.assertFalse({id(it) for it in FX.engraving_items(self.d)} & self.mine)
        self.assertEqual(print_dialog.items_for(self.d, [], {'quoi': 'calques', 'calques': [self.L.id]}), [])
        self.assertIn(self.L, self.d.layers)                                     # le dessin, lui, le garde

    def test_vnd_without_it_the_companion_brings_it_back(self):
        from vectordrive.io import companion, registry
        F = fu()
        f = os.path.join(self.dir, 'piece.vnd')
        registry.save_document(self.d, f)
        cp, why = companion.sync(self.d, f)
        self.assertIsNotNone(cp)
        self.assertIn('programme U01 posé (calque)', why)
        back = registry.open_document(f)
        self.assertEqual(self.count(back), 1)                                    # le VND : le dessin seul
        companion.apply(back, f)
        L2 = F.layer_of(back, 'O4321.U01')
        self.assertIsNotNone(L2)                                                  # remis par le compagnon, entier
        self.assertEqual(F.record(L2)['texte'], self.text)
        self.assertTrue(all(F.ITEM_KEY in it.extra for it in L2.items))
        self.assertTrue(L2.extra.get(strategies.NOT_COMPUTED))

    def test_dxf_and_svg_without_it(self):
        from vectordrive.io import registry
        for ext in ('.dxf', '.svg'):
            with self.subTest(format=ext):
                f = os.path.join(self.dir, 'piece' + ext)
                registry.save_document(self.d, f)
                self.assertEqual(self.count(registry.open_document(f)), 1)

    def test_not_indexed_checked_nor_posed_as_a_symbol(self):
        from vectordrive.core import check, shape_index
        from vectordrive.io import companion, registry
        F = fu()
        self.assertFalse({id(it) for it in shape_index.doc_items(self.d, hidden=True)} & self.mine)   # formes
        plain = drawing()
        self.assertEqual([i.text() for i in check.check(self.d)], [i.text() for i in check.check(plain)])
        f = os.path.join(self.dir, 'logo.vdz')
        registry.save_document(self.d, f)
        self.assertIsNotNone(F.layer_of(companion.open_document(f), 'O4321.U01'))   # ouvert : là
        posed = companion.open_document(f, plates=False)                          # symbole, logo du BAT, index
        self.assertIsNone(F.layer_of(posed, 'O4321.U01'))
        self.assertEqual(self.count(posed), 1)

    def test_layer_read_from_elsewhere_says_so(self):
        F = fu()
        for it in self.L.items:
            it.extra.pop(F.ITEM_KEY, None)                                        # ses lignes perdues
        _t, done, warns = F.text_from_layer(self.L)
        self.assertEqual(done, [])
        self.assertTrue(any('perdu leurs lignes' in w for w in warns), warns)


class Window(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        if not cls.w.docs:
            cls.w.new_document()

    @classmethod
    def tearDownClass(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def test_program_written_goes_to_its_layer(self):
        from vectordrive.plugins import REGISTRY
        U = u01()
        F = fu()
        w = self.w
        doc = self.square_doc()
        tps, s = paths(doc)
        res = U.write(tps, s, title='Essai', stem='O4321')
        folder = tempfile.mkdtemp()
        before = len(doc.layers)
        with mock.patch.dict(REGISTRY.posts, {U.KEY: (U.LABEL, U.write)}):
            made = w.cam_panel.program_layers(U.KEY, [(tps, res)], folder, (0.0, 0.0))
            self.assertEqual(len(made), 1)
            self.assertEqual(len(doc.layers), before + 1)
            self.assertEqual(F.record(made[0])['chemin'], os.path.join(folder, 'O4321.U01'))
            again = w.cam_panel.program_layers(U.KEY, [(tps, res)], folder, (0.0, 0.0))
            self.assertIs(again[0], made[0])                                     # régénéré : remplacé
            self.assertEqual(len(doc.layers), before + 1)
            self.assertEqual(w.cam_panel.program_layers('gcode', [(tps, res)], folder), [])
            self.assertTrue(F.is_main(made[0]))
            res.files.append(('O4321_attaches.U01', res.text))                  # attaches coupées à part
            both = w.cam_panel.program_layers(U.KEY, [(tps, res)], folder, (0.0, 0.0))
            self.assertEqual([F.is_main(L) for L in both], [True, False])
            self.assertEqual(F.main_layers(doc), [made[0]])
        w.undo()
        w.undo()
        w.undo()
        self.assertEqual(len(w.canvas.doc.layers), before)                       # annulable

    def test_settings_window_kept_in_the_drawing(self):
        u01()
        from vectordrive.ui import u01_dialog
        w = self.w
        got = u01_dialog.edit(w, params={'epaisseur': 7.5, 'uv_mode': 'ponctuel', 'u': 2.0, 'v': -2.0})
        self.assertEqual((got['epaisseur'], got['uv_mode'], got['u']), (7.5, 'ponctuel', 2.0))
        o = u01().options_of(model.setup_of(w.canvas.doc))
        self.assertEqual((o['epaisseur'], o['uv_mode'], o['v']), (7.5, 'ponctuel', -2.0))
        u01_dialog.add_forcing(w, 9, 1.0, 1.0, 'modal')
        u01_dialog.add_forcing(w, 9, 2.0, 2.0)                                   # même ligne : remplacée
        o = u01().options_of(model.setup_of(w.canvas.doc))
        self.assertEqual(o['forcages'], [{'ligne': 9, 'u': 2.0, 'v': 2.0, 'mode': ''}])
        dlg = u01_dialog.edit(w, exec_dialog=False)
        self.assertEqual(dlg.table.rowCount(), 1)
        self.assertEqual(dlg.cb_mode.currentData(), 'ponctuel')
        dlg.cb_mode.setCurrentIndex(dlg.cb_mode.findData('modal'))
        dlg.sp_g.setValue(33.0)
        dlg.add_row({'ligne': 4, 'u': 0.5, 'v': 0.25, 'mode': 'ponctuel'})
        dlg.accept()
        o = u01().options_of(model.setup_of(w.canvas.doc))
        self.assertEqual((o['uv_mode'], o['guides']), ('modal', 33.0))
        self.assertEqual([f['ligne'] for f in o['forcages']], [4, 9])
        dlg.deleteLater()

    def test_dialog_merges_rows_of_one_line(self):
        u01()
        from vectordrive.ui import u01_dialog
        w = self.w
        self.square_doc()
        u01_dialog.add_forcing(w, 6, 1.0, 1.0, 'modal', retour='zero', avant=(0.5, 0.5))
        dlg = u01_dialog.edit(w, exec_dialog=False)
        dlg.add_row({'ligne': 6, 'u': 3.0, 'v': 3.0, 'mode': 'ponctuel'})       # même ligne : la dernière gagne
        dlg.add_row({'ligne': 2, 'u': 1.0, 'v': 2.0})
        f = dlg.values()['forcages']
        self.assertEqual([(g['ligne'], g['u'], g['mode']) for g in f], [(2, 1.0, ''), (6, 3.0, 'ponctuel')])
        dlg.deleteLater()
        dlg = u01_dialog.edit(w, exec_dialog=False)
        kept = dlg.values()['forcages'][0]                                        # retour, U V d'avant : gardés
        self.assertEqual((kept['retour'], kept['avant']), ('zero', [0.5, 0.5]))
        dlg.deleteLater()

    def square_doc(self):
        w = self.w
        w.new_document()
        doc = w.canvas.doc
        doc.plate = Plate(width=100.0, height=50.0, thickness=10.0)
        doc.layers[0].items.append(Shape(path=geom.Path([geom.polyline([(40, 15), (60, 15), (60, 35), (40, 35)],
                                                                      closed=True)])))
        return doc

    def test_post_process_puts_the_program_in_its_layer(self):
        from vectordrive.plugins import REGISTRY
        from vectordrive.ui import progress, reveal
        U = u01()
        F = fu()
        w = self.w
        doc = self.square_doc()
        tps, _s = paths(doc, taper=False)
        folder = tempfile.mkdtemp()
        target = os.path.join(folder, 'O4321.U01')
        cp = w.cam_panel
        old = w.settings.value('dossier/programmes')                              # écrit par post_process
        self.addCleanup(lambda: w.settings.remove('dossier/programmes') if old is None
                        else w.settings.setValue('dossier/programmes', old))
        with mock.patch.dict(REGISTRY.posts, {U.KEY: (U.LABEL, U.write)}):
            cp.set_post(U.KEY)
            with mock.patch.object(cp, 'current_paths', lambda: tps), \
                    mock.patch.object(cp, 'checked_paths', lambda: tps), \
                    mock.patch.object(cp, 'refresh_dates', lambda: 0), \
                    mock.patch.object(cp, 'preflight', lambda *a, **k: True), \
                    mock.patch('PySide6.QtWidgets.QFileDialog.getSaveFileName', return_value=(target, '')), \
                    mock.patch.object(progress, 'run', lambda win, label, fn, *a, **k: fn(*a, **k)), \
                    mock.patch.object(reveal, 'done_message') as done:
                cp.post_process()
        self.assertTrue(os.path.exists(target))
        L = F.layer_of(doc, 'O4321.U01')
        self.assertIsNotNone(L)                                                  # le calque, par le panneau FAO
        self.assertEqual(F.record(L)['chemin'], target)
        with open(target, newline='') as fh:
            self.assertEqual(F.record(L)['texte'].replace('\n', '\r\n'), fh.read())
        self.assertIn(L.name, done.call_args.args[2])                              # dit dans le message de fin

    def test_settings_keep_the_post_of_the_options(self):
        u01()
        from vectordrive.ui import u01_dialog
        w = self.w
        self.square_doc()
        w.settings.setValue('fao/post', 'robocut_u01')
        self.addCleanup(lambda: w.settings.remove('fao/post'))
        self.assertNotIn('fao', w.canvas.doc.extra)                              # dessin sans réglage FAO
        u01_dialog.edit(w, params={'epaisseur': 5.0})
        s = model.setup_of(w.canvas.doc)
        self.assertEqual((s.post, s.post_options['robocut_u01']['epaisseur']), ('robocut_u01', 5.0))

    def test_dialog_takes_the_point_of_the_line(self):
        from vectordrive.ui import u01_dialog
        U = u01()
        F = fu()
        w = self.w
        self.square_doc()
        tps, s = paths(drawing(), taper=False)
        F.put_layer(w.canvas.doc, 'O4321.U01', U.write(tps, s).text)
        F.put_layer(w.canvas.doc, 'O4321_attaches.U01', '%\nO0002\nG92 X0. Y0.\nM60\nG1 X1.\nM50\nM30\nY1.\n%',
                    main=False)                                                   # le dernier : celui des attaches
        dlg = u01_dialog.edit(w, exec_dialog=False)
        dlg.add_row({'ligne': 8, 'u': 1.0, 'v': 1.0, 'mode': ''})
        f = dlg.values()['forcages'][0]
        self.assertEqual((f['ligne'], f['x'], f['y']), (8, 59.855, 34.855))     # le point qui vérifiera la ligne
        dlg.deleteLater()
        with mock.patch.object(u01_dialog.U01Dialog, 'exec', return_value=0), \
                mock.patch.object(u01_dialog.U01Dialog, 'deleteLater') as gone:
            self.assertFalse(u01_dialog.edit(w))
        gone.assert_called_once_with()                                           # fenêtre détruite après


if __name__ == '__main__':
    unittest.main()
