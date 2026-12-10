"""Round rrobo2 (demande du 07/12 : « Tracé Fanuc Robocut dans ma session actuelle : Fanuc Robocut ne produit pas de
U01 mais le MAH si. Fanuc Robocut doit créer le même u01 (ou .nc à l'extension renommée je ne sais pas) et celui ci
doit etre directement exploitable sans avoir besoin de l'enregistrer au préalable puis de l'ouvrir. Le bouton réglage
est alors dispo pour dessiner, modifier, visualiser etc. »).

Le cas de l'utilisateur reproduit avec des dessins, une session et des réglages fabriqués (données inventées) :
- un dessin, une session ou le réglage F10 d'avant la 1.152.0 réglés sur l'ancien post ISO `robocut` : la machine
  montrée est « Fanuc Robocut », mais le programme est un ISO .nc sans calque → ils passent au post U01 ;
- un tracé (parcours qui n'est pas de l'électroérosion à fil), que la fiche machine TypeEdit FANUC TAPE CUT écrit :
  le post U01 n'écrivait rien → le fil passe sur son tracé (tracés et contours d'office, le reste sur demande) ;
- le calque n'était posé qu'à l'écriture du fichier → dès le calcul, sans rien enregistrer (document neuf compris),
  avec ses avertissements ; une pose identique ne change rien ;
- une extension .NC réglée : pas de calque → l'extension du post ;
- la fenêtre « Réglages du programme U01… » : poser, écrire (le texte retouché du calque), garder l'ISO, et les
  commandes de la machine (éditeur…), l'état du calque."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rrobo2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.cam.model import Move, Toolpath  # noqa: E402
from vectordrive.cam.post import PostResult  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Plate, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = ('avant : la Robocut réglée sur l’ancien post ISO gardait un .nc sans calque ; un tracé ne donnait aucun '
          'U01 ; le calque n’était posé qu’à l’écriture du fichier')
SQUARE = [(40, 15), (60, 15), (60, 35), (40, 35)]


def posts():
    from vectordrive.cam.post import robocut as R
    try:
        from vectordrive.cam.post import robocut_u01 as U
    except ImportError:
        raise AssertionError(BEFORE)
    return R, U


def fu():
    from vectordrive.cam import fanuc_u01
    return fanuc_u01


def robocut_machine(test, iso_only=False):
    """La machine Fanuc Robocut déclarée comme par le plugin à jour (U01 d'abord, puis l'ISO) le temps de l'essai."""
    R, U = posts()
    r = plugins.REGISTRY
    p = mock.patch.dict(r.posts, {R.KEY: (R.LABEL, R.write), **({} if iso_only else {U.KEY: (U.LABEL, U.write)})})
    p.start()
    test.addCleanup(p.stop)
    spec = plugins.MachineSpec('robocut', 'Fanuc Robocut', 'fraiseuse', (U.KEY, R.KEY), (), '', 'essai')
    m = mock.patch.object(r, 'machines', [spec])
    m.start()
    test.addCleanup(m.stop)
    return R, U


def trace(name='Tracé', passes=2, arc=False, back=False, op_id='t1'):
    """Un tracé (gravure qui suit le contour) : un carré, `passes` profondeurs au même endroit ; `arc` : un côté en
    demi-cercle ; `back` : une passe sur deux dans l'autre sens."""
    moves = [Move('rapid', 10, 10, 5)]
    for k in range(passes):
        z = -0.1 * (k + 1)
        if back and k % 2:
            moves += [Move('plunge', 10, 10, z), Move('feed', 10, 20, z), Move('feed', 30, 20, z),
                      Move('feed', 30, 10, z), Move('feed', 10, 10, z), Move('rapid', 10, 10, 5)]
            continue
        moves += [Move('plunge', 10, 10, z), Move('feed', 30, 10, z)]
        moves += ([Move('arc_ccw', 30, 20, z, 30, 15)] if arc else [Move('feed', 30, 20, z)])
        moves += [Move('feed', 10, 20, z), Move('feed', 10, 10, z), Move('rapid', 10, 10, 5)]
    return Toolpath(op_id=op_id, tool_id='x', moves=moves, name=name)


def traced_setup(kind='gravure', **kw):
    """Un réglage FAO dont l'opération du tracé (« t1 ») est de la nature `kind`."""
    return model.CamSetup(operations=[model.Operation(id='t1', name='Tracé', kind=kind)], **kw)


TRACE_U01 = """%
O0001 (ESSAI)
G10 P9998 R0
G92 X10. Y10.
M60
G90 G40 G50 G1 X30. S1
Y20.
X10.
Y10.
M50
M30
%
"""


class Post(unittest.TestCase):

    def test_trace_written_like_the_typeedit_fiche(self):
        _R, U = posts()
        res = U.write([trace()], traced_setup(), title='Essai', stem='piece')
        self.assertEqual(res.files, [('piece.U01', TRACE_U01)], BEFORE)              # deux passes : une coupe
        self.assertTrue(any('passages du fil sur leur tracé' in w and '« Tracé »' in w for w in res.warnings))
        self.assertTrue(any('1 passe(s)' in w for w in res.warnings))
        self.assertEqual(res.traced, ['Tracé'])
        res = U.write([trace(passes=2, back=True)], traced_setup(), title='Essai', stem='piece')
        self.assertEqual(res.files, [('piece.U01', TRACE_U01)])                      # repassée à l'envers : une fois
        s = traced_setup(post_options={U.KEY: {'autres_parcours': 'ignorer'}})
        res = U.write([trace()], s, stem='piece')                                    # au choix : comme avant
        self.assertEqual(res.files, [])
        self.assertTrue(any('pas écrits' in w for w in res.warnings))

    def test_only_traces_and_contours_by_default(self):
        _R, U = posts()
        self.assertEqual(U.write([trace()], traced_setup('contour'), title='Essai', stem='p').files[0][1],
                         TRACE_U01, BEFORE)
        res = U.write([trace()], traced_setup('poche'), stem='p')                     # une poche : pas d'office
        self.assertEqual(res.files, [])
        self.assertTrue(any('« tous »' in w for w in res.warnings))
        s = traced_setup('poche', post_options={U.KEY: {'autres_parcours': 'tous'}})
        self.assertEqual(len(U.write([trace()], s, stem='p').files), 1)              # demandée : écrite

    def test_link_above_the_part_is_never_a_cut(self):
        _R, U = posts()
        moves = [Move('rapid', 0, 0, 5), Move('plunge', 0, 0, -0.1), Move('feed', 10, 0, -0.1),
                 Move('feed', 10, 0, 2), Move('feed', 20, 0, 2), Move('feed', 20, 0, -0.1), Move('feed', 30, 0, -0.1)]
        res = U.write([Toolpath(op_id='t1', tool_id='x', moves=moves, name='Tracé')], traced_setup(), stem='p')
        text = res.files[0][1]
        self.assertEqual(text.count('M60'), 2, BEFORE)                               # deux coupes, deux enfilages
        self.assertIn('G1 X10. S1\nM50\nG0 X20.\nG92 X20. Y0.', text)                # la liaison : fil coupé, rapide

    def test_trace_arc_and_wire_contour_in_order(self):
        _R, U = posts()
        from vectordrive.core.document import Document
        d = Document()
        d.plate = Plate(width=100.0, height=50.0, thickness=10.0)
        d.layers[0].items.append(Shape(path=geom.Path([geom.polyline(SQUARE, closed=True)])))
        op = model.Operation(name='Fil', kind='fil_edm', side='interieur', params={'compensation': 'calcul'})
        s = model.CamSetup(operations=[op, model.Operation(id='t1', name='Tracé', kind='gravure')])
        wire = strategies.compute(d, s, op)
        res = U.write([trace(passes=1, arc=True), wire], s, stem='piece')
        text = res.files[0][1]
        self.assertIn('G3 X30. Y20. I0. J5.', text, BEFORE)                          # le demi-cercle refait en arc
        self.assertLess(text.index('G92 X10. Y10.'), text.index('G92 X42.121 Y17.121'))   # l'ordre des parcours
        self.assertEqual(text.count('M60'), 2)
        s.arc_fit = 0.0                                                              # pas d'arcs : des droites
        self.assertNotIn('G3', U.write([trace(passes=1, arc=True)], s, stem='piece').files[0][1])

    def test_extension_setting(self):
        _R, U = posts()
        self.assertEqual(U.EXTENSIONS[:2], ('.U01', '.NC'))
        s = traced_setup(post_options={U.KEY: {'extension': '.NC'}})
        self.assertEqual(U.write([trace()], s, stem='piece').files[0][0], 'piece.NC')
        for bad in ('NC', '', '.n c'):                                               # illisible : celle d'office
            s = model.CamSetup(post_options={U.KEY: {'extension': bad}})
            self.assertEqual(U.options_of(s)['extension'], '.U01')

    def test_passes_linked_by_a_descent(self):
        _R, U = posts()
        moves = [Move('rapid', 10, 10, 5)]
        for z in (-0.1, -0.2):                                                       # descente sans rapide
            moves += [Move('feed', 10, 10, z), Move('feed', 30, 10, z), Move('feed', 30, 20, z),
                      Move('feed', 10, 20, z), Move('feed', 10, 10, z)]
        res = U.write([Toolpath(op_id='t1', tool_id='x', moves=moves, name='Tracé')], traced_setup(), title='Essai',
                      stem='piece')
        self.assertEqual(res.files, [('piece.U01', TRACE_U01)], BEFORE)              # une passe, une seule fois

    def test_migration_rule(self):
        R, U = robocut_machine(self)
        from vectordrive.cam import post
        available = post.posts('')
        self.assertEqual(U.migrated(R.KEY, available), U.KEY)
        self.assertEqual(U.migrated(U.KEY, available), '')
        self.assertEqual(U.migrated('gcode', available), '')
        self.assertFalse(U.iso_kept(model.CamSetup()))
        self.assertTrue(U.iso_kept(model.CamSetup(post_options={R.KEY: {U.ISO_KEPT: True}})))
        with mock.patch.object(plugins.REGISTRY, 'machines', []):                   # sans machine : l'ISO est
            self.assertEqual(U.migrated(R.KEY, available), '')                       # proposé, peut-être choisi
        with mock.patch.dict(plugins.REGISTRY.posts, clear=True):
            plugins.REGISTRY.posts[R.KEY] = (R.LABEL, R.write)                       # plugin d'avant : pas de U01
            self.assertEqual(U.migrated(R.KEY, post.posts('')), '')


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

    def setUp(self):
        from vectordrive.ui import progress
        st = self.w.settings
        for key in ('fao/post', 'fao/avis_robocut_u01', 'dossier/programmes'):
            old = st.value(key)
            self.addCleanup(lambda k=key, v=old: st.remove(k) if v is None else st.setValue(k, v))
            st.remove(key)
        p = mock.patch.object(progress, 'run', lambda win, label, fn, *a, **k: fn(*a, **k))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.close_boxes)

    def close_boxes(self):
        cp = self.w.cam_panel
        for name in ('u01_box', 'u01_trace_box'):
            box = getattr(cp, name, None)
            if box is not None:
                try:
                    box.close()
                except RuntimeError:                     # déjà détruit
                    pass
                setattr(cp, name, None)

    def wire_doc(self, post_key=None, traced=False):
        """Un document neuf, jamais enregistré : un carré, une opération de fil ; `post_key` : son post enregistré ;
        `traced` : une opération de gravure « t1 » aussi."""
        w = self.w
        w.modified = False
        w.new_document()
        doc = w.canvas.doc
        doc.plate = Plate(width=100.0, height=50.0, thickness=10.0)
        doc.layers[0].items.append(Shape(path=geom.Path([geom.polyline(SQUARE, closed=True)])))
        op = model.Operation(name='Fil', kind='fil_edm', side='interieur', params={'compensation': 'calcul'})
        ops = [op] + ([model.Operation(id='t1', name='Tracé', kind='gravure')] if traced else [])
        if post_key is not None:
            model.store(doc, model.CamSetup(post=post_key, operations=ops))
        w.modified = False
        return doc, op

    def test_old_session_on_the_iso_post_writes_the_u01_in_its_layer(self):
        """Le cas de l'utilisateur : une session d'avant (dessin jamais enregistré, réglé sur l'ancien post ISO), la
        machine montrée « Fanuc Robocut » ; calculé : le U01 est dans son calque, sans rien enregistrer."""
        from vectordrive.ui import session
        R, U = robocut_machine(self)
        F = fu()
        w = self.w
        self.wire_doc(R.KEY)
        folder = tempfile.mkdtemp()
        session.save(w, folder)
        before = len(w.docs)
        self.assertGreaterEqual(session.restore(w, folder), 1)
        self.assertGreater(len(w.docs), before)
        cp = w.cam_panel
        w.modified = False
        cp.refresh()
        self.assertEqual(cp.post_label.text(), 'Machine : Fanuc Robocut')
        self.assertEqual(cp.setup().post, U.KEY, BEFORE)                             # plus l'ISO .nc
        self.assertFalse(w.modified)                                                 # rien que l'utilisateur ait fait
        self.assertTrue(U.migrated_here(cp.setup()))
        self.assertIsNone(w.path)
        cp.compute()
        self.assertEqual(cp.program_preview()['extension'], '.U01')                  # la fenêtre Programme aussi
        found = F.main_layers(w.canvas.doc)
        self.assertEqual(len(found), 1)                                              # posé dès le calcul
        rec = F.record(found[0])
        self.assertEqual((rec['nom'], rec['chemin']), ('VectorDrive.U01', ''))       # pas écrit, pas enregistré
        self.assertTrue(rec['texte'].startswith('%\nO0001'))
        self.assertTrue(found[0].visible)
        self.assertEqual(found[0].name, 'Programme U01 : VectorDrive.U01')
        box = getattr(cp, 'u01_box', None)                                           # l'avis, une seule fois
        self.assertIsNotNone(box)
        self.assertEqual(len(box.buttons()), 2)                                      # « Garder le programme ISO »
        self.assertEqual(w.settings.value(cp.U01_NOTICE_KEY), True)
        cp.u01_box = None
        self.wire_doc(R.KEY)
        cp.refresh()
        self.assertEqual(cp.setup().post, U.KEY)
        self.assertIsNone(cp.u01_box)
        box.close()

    def test_options_of_before_go_to_the_u01(self):
        R, U = robocut_machine(self)
        w = self.w
        w.settings.setValue('fao/post', R.KEY)                                       # réglage F10 d'avant
        self.wire_doc()
        cp = w.cam_panel
        cp.refresh()
        self.assertEqual(str(w.settings.value('fao/post')), U.KEY, BEFORE)
        self.assertEqual(cp.setup().post, U.KEY)
        self.assertEqual(len(cp.u01_box.buttons()), 1)                               # le dessin n'avait rien : pas
        self.assertFalse(cp.keep_iso(object()))                                      # d'ISO à garder
        w.apply_options()                                                            # les Options appliquées :
        self.assertEqual(cp.setup().post, U.KEY)                                     # plus jamais l'ISO remis

    def test_iso_kept_on_purpose(self):
        R, U = robocut_machine(self)
        w = self.w
        self.wire_doc(R.KEY)
        cp = w.cam_panel
        cp.refresh()
        self.assertEqual(cp.setup().post, U.KEY, BEFORE)
        self.assertTrue(cp.keep_iso())                                               # « Garder le programme ISO »
        self.assertEqual(cp.setup().post, R.KEY)
        self.assertFalse(cp.keep_iso())                                              # déjà l'ISO : rien
        cp.refresh()
        self.assertEqual(cp.setup().post, R.KEY)                                     # choisi : jamais repassé
        self.assertEqual(cp.post_label.text(), 'Machine : Fanuc Robocut — ISO (.nc)')
        with mock.patch.object(plugins.REGISTRY, 'machines', []):                    # sans machine déclarée : rien
            self.wire_doc(R.KEY)
            cp.refresh()
            self.assertEqual(cp.setup().post, R.KEY)

    def test_iso_only_plugin_keeps_the_iso(self):
        R, _U = robocut_machine(self, iso_only=True)
        self.wire_doc(R.KEY)
        cp = self.w.cam_panel
        cp.refresh()
        self.assertEqual(cp.setup().post, R.KEY)
        self.assertEqual(cp.u01_now(), [])                                           # pas de calque pour l'ISO

    def test_other_machine_gets_no_layer(self):
        F = fu()
        robocut_machine(self)
        p = mock.patch.dict(plugins.REGISTRY.posts, {'essai_iso': ('Essai', lambda tps, s, **k: PostResult(
            'G0\n', [], '.nc', files=[('p.nc', 'G0\n')]))})
        p.start()
        self.addCleanup(p.stop)
        doc, _op = self.wire_doc('essai_iso')
        cp = self.w.cam_panel
        cp.refresh()
        self.assertTrue(hasattr(cp, 'u01_now'), BEFORE)
        cp.compute()
        self.assertEqual(F.layers(doc), [])

    def test_extension_nc_still_gets_its_layer(self):
        _R, U = robocut_machine(self)
        F = fu()
        doc, op = self.wire_doc()
        s = model.CamSetup(post=U.KEY, operations=[op], post_options={U.KEY: {'extension': '.NC'}})
        tps = [strategies.compute(doc, s, op)]
        res = U.write(tps, s, title='Essai', stem='O4321')
        self.assertEqual(res.files[0][0], 'O4321.NC')
        made = self.w.cam_panel.program_layers(U.KEY, [(tps, res)], tempfile.mkdtemp(), (0.0, 0.0))
        self.assertEqual([F.record(L)['nom'] for L in made], ['O4321.NC'], BEFORE)

    def test_extension_change_replaces_the_layer(self):
        _R, U = robocut_machine(self)
        F = fu()
        doc, _op = self.wire_doc(U.KEY)
        cp = self.w.cam_panel
        cp.refresh()
        cp.compute()
        self.assertEqual([F.record(L)['nom'] for L in F.main_layers(doc)], ['VectorDrive.U01'], BEFORE)
        s = cp.setup()
        s.post_options = {**s.post_options, U.KEY: {**(s.post_options or {}).get(U.KEY, {}), 'extension': '.NC'}}
        model.store(doc, s)
        cp.u01_now()
        self.assertEqual([F.record(L)['nom'] for L in F.main_layers(doc)], ['VectorDrive.NC'])

    def test_warnings_kept_and_traced_notice(self):
        from vectordrive.ui import u01_dialog
        _R, U = robocut_machine(self)
        F = fu()
        doc, op = self.wire_doc(U.KEY, traced=True)
        cp = self.w.cam_panel
        cp.refresh()
        cp.display([strategies.compute(doc, cp.setup(), op), trace()])
        made = cp.u01_now()
        self.assertTrue(made, BEFORE)
        rec = F.record(made[0])
        self.assertTrue(any('passages du fil' in w for w in rec['avertissements']))   # gardés avec le programme
        self.assertEqual(rec['traces'], ['Tracé'])
        self.assertIsNotNone(getattr(cp, 'u01_trace_box', None))                     # l'avis, non modal
        self.assertFalse(cp.u01_trace_box.isModal())
        status = u01_dialog.layer_status(self.w)
        self.assertIn('avertissement(s)', status)
        self.assertIn('pas encore écrit', status)
        cp.u01_trace_box.close()
        cp.u01_trace_box = None
        cp.u01_now()                                                                 # les mêmes tracés : pas d'avis
        self.assertIsNone(cp.u01_trace_box)

    def test_identical_pose_changes_nothing(self):
        _R, U = robocut_machine(self)
        F = fu()
        w = self.w
        doc, _op = self.wire_doc(U.KEY)
        cp = w.cam_panel
        cp.refresh()
        cp.compute()
        self.assertTrue(F.main_layers(doc), BEFORE)
        for L in F.main_layers(doc):                                                 # déjà montré (sinon le montrer
            L.visible = True                                                         # change le dessin)
        w.modified = False
        with mock.patch.object(w, 'push_undo') as undo:
            cp.u01_auto()
            cp.u01_now()
        undo.assert_not_called()                                                     # ni pas d'annulation
        self.assertFalse(w.modified)                                                 # ni dessin modifié

    def test_pose_hooks_for_a_linked_editor(self):
        _R, U = robocut_machine(self)
        F = fu()
        calls = []
        F.POSE_HOOKS.append(lambda win, phase: calls.append(phase))
        self.addCleanup(F.POSE_HOOKS.pop)
        doc, _op = self.wire_doc(U.KEY)
        cp = self.w.cam_panel
        cp.refresh()
        cp.compute()
        self.assertEqual(calls, ['avant', 'apres'])
        cp.u01_now()                                                                 # identique : la frappe
        self.assertEqual(calls, ['avant', 'apres', 'avant'])                         # reportée, rien à reprendre

    def test_retouched_layer_kept_by_a_new_calculation_then_written(self):
        from vectordrive.ui import progress, reveal
        _R, U = robocut_machine(self)
        F = fu()
        w = self.w
        doc, op = self.wire_doc(U.KEY)
        cp = w.cam_panel
        cp.refresh()
        cp.compute()
        self.assertTrue(F.main_layers(doc), BEFORE)
        L = F.main_layers(doc)[-1]
        self.assertFalse(F.retouched(L))
        F.set_text(doc, L, F.record(L)['texte'].replace('S1', 'S2'))                 # retouché à la main
        self.assertTrue(F.retouched(L))
        cp.compute()
        self.assertIn('S2', F.record(F.main_layers(doc)[-1])['texte'])               # le calcul ne l'écrase pas
        made = cp.u01_now()                                                          # demandé : refait à neuf
        self.assertEqual(made, [F.main_layers(doc)[-1]])
        self.assertNotIn('S2', F.record(made[0])['texte'])
        made[0].items = made[0].items[:-1]                                           # un objet retiré du dessin
        self.assertTrue(F.retouched(made[0]))
        cp.compute()
        self.assertEqual(len(F.main_layers(doc)[-1].items), len(made[0].items))      # gardé aussi
        cp.u01_now()
        folder = tempfile.mkdtemp()
        target = os.path.join(folder, 'O4321.U01')
        with mock.patch('PySide6.QtWidgets.QFileDialog.getSaveFileName', return_value=(target, '')), \
                mock.patch.object(cp, 'preflight', lambda *a, **k: True), \
                mock.patch.object(progress, 'run', lambda win, label, fn, *a, **k: fn(*a, **k)), \
                mock.patch.object(reveal, 'done_message'):
            cp.post_process()
        self.assertTrue(os.path.exists(target))
        found = F.main_layers(doc)
        self.assertEqual(len(found), 1)                                              # le même calque, adopté
        rec = F.record(found[0])
        self.assertEqual((rec['nom'], rec['chemin']), ('O4321.U01', target))
        self.assertEqual(rec['ecrit'], rec['texte'])
        cp.compute()                                                                 # recalcul : même fichier
        self.assertEqual(F.record(F.main_layers(doc)[-1])['chemin'], target)

    def test_write_the_retouched_text_of_the_layer(self):
        from vectordrive.ui import u01_dialog
        _R, U = robocut_machine(self)
        F = fu()
        w = self.w
        doc, _op = self.wire_doc(U.KEY)
        cp = w.cam_panel
        cp.refresh()
        cp.compute()
        self.assertTrue(F.main_layers(doc), BEFORE)
        L = F.main_layers(doc)[-1]
        text = F.record(L)['texte'].replace('S1', 'S2')
        F.set_text(doc, L, text)
        target = os.path.join(tempfile.mkdtemp(), 'O55.U01')
        with mock.patch.object(cp, 'post_process') as redone:
            self.assertEqual(u01_dialog.run_command(w, 'ecrire', choice='calque', path=target), target)
        redone.assert_not_called()                                                   # le texte du calque, tel quel
        with open(target, 'rb') as fh:
            self.assertEqual(fh.read(), text.replace('\n', '\r\n').encode('ascii'))
        rec = F.record(L)
        self.assertEqual((rec['nom'], rec['chemin'], rec['ecrit']), ('O55.U01', target, text))
        self.assertNotIn('modifié depuis', u01_dialog.layer_status(w))
        F.set_text(doc, L, text.replace('S2', 'S3'))
        self.assertIn('modifié depuis l’écriture', u01_dialog.layer_status(w))      # le chemin ne ment plus
        with mock.patch.object(cp, 'post_process') as redone:
            u01_dialog.run_command(w, 'ecrire', choice='refaire')
        redone.assert_called_once_with(choice='refaire')                            # pas deux fois la question

    def test_post_process_of_a_retouched_layer_asks_too(self):
        _R, U = robocut_machine(self)
        F = fu()
        w = self.w
        doc, _op = self.wire_doc(U.KEY)
        cp = w.cam_panel
        cp.refresh()
        cp.compute()
        self.assertTrue(F.main_layers(doc), BEFORE)
        L = F.main_layers(doc)[-1]
        text = F.record(L)['texte'].replace('S1', 'S4')
        F.set_text(doc, L, text)
        target = os.path.join(tempfile.mkdtemp(), 'O66.U01')
        with mock.patch('PySide6.QtWidgets.QFileDialog.getSaveFileName', return_value=(target, '')), \
                mock.patch.object(cp, 'preflight', side_effect=AssertionError('post-traitement')):
            cp.post_process(choice='calque')                                         # le texte du calque, tel quel
        with open(target, 'rb') as fh:
            self.assertEqual(fh.read(), text.replace('\n', '\r\n').encode('ascii'))
        with mock.patch.object(cp, 'preflight', side_effect=AssertionError('post-traitement')):
            F.set_text(doc, L, text.replace('S4', 'S5'))
            cp.post_process(choice='')                                               # annulé : rien

    def two_ops_watched(self):
        """Deux opérations de fil sur le même carré, suivies par l'alarme des formes ; le calcul passe par une boucle
        d'attente imbriquée (comme `progress.run` : ses minuteurs passent avant le calcul). Rend (doc, forme, pendant)
        — `pendant` : le nombre de calques du programme vus à chaque calcul, avant lui."""
        from vectordrive.ui import progress
        _R, U = robocut_machine(self)
        F = fu()
        w = self.w
        doc, op = self.wire_doc()
        op2 = model.Operation(name='Fil 2', kind='fil_edm', side='exterieur', params={'compensation': 'calcul'})
        model.store(doc, model.CamSetup(post=U.KEY, operations=[op, op2]))
        w.cam_panel.refresh()
        shape = doc.layers[0].items[0]
        guard = w.fao_guard
        during = []

        def nested(win, label, fn, *a, **k):
            progress.RUNNING += 1
            try:
                app.processEvents()                                                  # la boucle imbriquée
                during.append(len(F.main_layers(w.canvas.doc)))
                return fn(*a, **k)
            finally:
                progress.RUNNING -= 1
        for p in (mock.patch.object(guard, '_watch', lambda: set()), mock.patch.object(progress, 'run', nested)):
            p.start()
            self.addCleanup(p.stop)
        guard.watched = {op.id: ((), [shape.id]), op2.id: ((), [shape.id])}
        return doc, shape, during

    def undo_labels(self):
        return [next((x for x in reversed(sn) if isinstance(x, str)), '') for sn in self.w._undo]

    def test_one_pose_for_a_loop_of_calculations(self):
        """« Mettre à jour les parcours » de deux opérations : jamais de pose pendant un calcul (boucle imbriquée),
        une seule pose, un seul pas d'annulation, après celui de l'action de l'utilisateur ; Ctrl+Z défait la pose,
        puis l'action."""
        from PySide6.QtTest import QTest
        F = fu()
        w = self.w
        _doc, shape, during = self.two_ops_watched()
        w.push_undo('Essai : formes déplacées')                                      # l'action de l'utilisateur
        start = len(w._undo)
        self.assertEqual(w.fao_guard.update_paths([shape.id]), 2)
        self.assertEqual(during, [0, 0], BEFORE)                                     # rien posé pendant un calcul
        QTest.qWait(200)
        self.assertEqual(self.undo_labels()[start - 1:], ['Essai : formes déplacées', 'Calque du programme U01'])
        self.assertEqual(len(F.main_layers(w.canvas.doc)), 1)
        w.undo()                                                                     # la pose d'abord
        self.assertEqual(F.main_layers(w.canvas.doc), [])
        self.assertEqual(self.undo_labels()[-1], 'Essai : formes déplacées')
        w.undo()                                                                     # puis l'action
        self.assertEqual(len(w._undo), start - 1)

    def test_undo_before_the_pose_cancels_it(self):
        from PySide6.QtTest import QTest
        F = fu()
        w = self.w
        _doc, shape, _during = self.two_ops_watched()
        w.push_undo('Essai : formes déplacées')
        start = len(w._undo)
        w.fao_guard.update_paths([shape.id])
        self.assertIsNotNone(getattr(w.cam_panel, '_u01_pending', None), BEFORE)      # en attente
        w.undo()                                                                     # Ctrl+Z avant la pose
        QTest.qWait(200)
        self.assertEqual(len(w._undo), start - 1)
        self.assertEqual(F.main_layers(w.canvas.doc), [])

    def test_no_automatic_pose_over_groups(self):
        _R, U = robocut_machine(self)
        F = fu()
        doc, _op = self.wire_doc(U.KEY)
        cp = self.w.cam_panel
        cp.refresh()
        cp.compute()
        self.assertTrue(F.main_layers(doc), BEFORE)
        rec = F.record(F.main_layers(doc)[0])                                        # deux groupes écrits
        F.put_layer(doc, 'O2.U01', rec['texte'], path='', reglages=rec['reglages'])
        before = [F.record(L)['texte'] for L in F.main_layers(doc)]
        self.assertEqual(cp.u01_auto(), [])
        self.assertEqual([F.record(L)['texte'] for L in F.main_layers(doc)], before)

    def test_old_layer_of_the_6th(self):
        """Un calque du 06/12 (sans texte posé ni texte écrit) : pas « modifié depuis l'écriture » à tort ; gardé par
        le calcul, dit une fois, avec son message."""
        from vectordrive.ui import u01_dialog
        _R, U = robocut_machine(self)
        F = fu()
        w = self.w
        doc, _op = self.wire_doc(U.KEY)
        cp = w.cam_panel
        cp.refresh()
        cp.compute()
        self.assertTrue(F.main_layers(doc), BEFORE)
        L = F.main_layers(doc)[-1]
        rec = {k: v for k, v in F.record(L).items() if k not in ('genere', 'empreinte', 'ecrit')}
        F._mark(L, {**rec, 'chemin': os.path.join(tempfile.mkdtemp(), 'O1.U01'), 'nom': 'O1.U01'})
        self.assertNotIn('modifié depuis', u01_dialog.layer_status(w))
        bar = w.statusBar()
        cp.u01_auto()
        self.assertIn('version d’avant', bar.currentMessage())
        bar.clearMessage()
        cp.u01_auto()                                                                # pas à chaque calcul
        self.assertEqual(bar.currentMessage(), '')

    def test_refused_automatic_pose_said(self):
        R, U = robocut_machine(self)

        def refused(tps, s, **k):
            return PostResult('', ['BLOQUANT : essai'], '.U01')
        refused.u01_layer = U.write.u01_layer
        p = mock.patch.dict(plugins.REGISTRY.posts, {U.KEY: (U.LABEL, refused)})
        p.start()
        self.addCleanup(p.stop)
        doc, op = self.wire_doc(U.KEY)
        cp = self.w.cam_panel
        cp.refresh()
        cp.display([strategies.compute(doc, cp.setup(), op)])
        self.assertTrue(hasattr(cp, 'u01_auto'), BEFORE)
        cp.u01_auto()
        self.assertIn('BLOQUANT : essai', self.w.statusBar().currentMessage())

    def test_set_post_converts_the_old_key(self):
        R, U = robocut_machine(self)
        w = self.w
        doc, _op = self.wire_doc()
        cp = w.cam_panel
        cp.set_post(R.KEY)                                                           # Options d'avant au démarrage
        self.assertEqual(cp.setup().post, U.KEY, BEFORE)
        self.assertFalse(U.migrated_here(cp.setup()))

    def test_same_settings_change_nothing(self):
        from vectordrive.ui import u01_dialog
        _R, U = robocut_machine(self)
        w = self.w
        doc, _op = self.wire_doc(U.KEY)
        cp = w.cam_panel
        cp.refresh()
        w.modified = False
        with mock.patch.object(w, 'push_undo') as undo:
            u01_dialog.store(w, u01_dialog.current(cp.setup()))
        undo.assert_not_called()
        self.assertFalse(w.modified, BEFORE)

    def test_stale_layer_said(self):
        from vectordrive.ui import u01_dialog
        _R, U = robocut_machine(self)
        doc, op = self.wire_doc(U.KEY)
        cp = self.w.cam_panel
        cp.refresh()
        cp.compute()
        self.assertNotIn('périmé', u01_dialog.layer_status(self.w), BEFORE)
        with mock.patch.object(cp, 'u01_auto'):                                      # recalculé, pas reposé
            cp.display([strategies.compute(doc, cp.setup(), op)])
        self.assertIn('périmé', u01_dialog.layer_status(self.w))

    def test_settings_window_commands(self):
        from PySide6.QtGui import QAction
        from vectordrive.ui import u01_dialog
        R, U = robocut_machine(self)
        F = fu()
        w = self.w
        doc, op = self.wire_doc(R.KEY)
        cp = w.cam_panel
        cp.refresh()
        cp.display([strategies.compute(doc, cp.setup(), op)])                        # parcours calculés
        hit = []
        act = QAction('Éditeur d’essai', w)
        act.triggered.connect(lambda _=False: hit.append(1))
        w.A['essai_editeur'] = act
        self.addCleanup(lambda: w.A.pop('essai_editeur', None))
        spec = plugins.ActionSpec('essai_editeur', 'Éditeur d’essai', lambda win: None, posts=('robocut',))
        p = mock.patch.object(plugins.REGISTRY, 'actions', list(plugins.REGISTRY.actions) + [spec])
        p.start()
        self.addCleanup(p.stop)
        for L in F.main_layers(doc):
            doc.layers.remove(L)
        dlg = u01_dialog.edit(w, exec_dialog=False)
        self.assertIn('poser', getattr(dlg, 'commands', {}), BEFORE)
        self.assertEqual(list(dlg.commands)[:4], ['poser', 'ecrire', 'iso', 'essai_editeur'])
        dlg.cb_ext.setCurrentText('NC')
        dlg.commands['poser'].click()                                                # réglages retenus, puis posé
        self.assertEqual(U.options_of(cp.setup())['extension'], '.NC')
        found = F.main_layers(doc)
        self.assertEqual([F.record(L)['nom'] for L in found], ['VectorDrive.NC'])
        dlg.deleteLater()
        dlg = u01_dialog.edit(w, exec_dialog=False)
        self.assertEqual(dlg.cb_ext.currentText(), '.NC')
        dlg.commands['essai_editeur'].click()                                        # la commande du plugin
        self.assertEqual(hit, [1])
        dlg.deleteLater()
        with mock.patch.object(cp, 'post_process') as written:
            u01_dialog.run_command(w, 'ecrire')
        written.assert_called_once_with()
        dlg = u01_dialog.edit(w, exec_dialog=False)
        dlg.commands['iso'].click()                                                  # « Garder le programme ISO »
        self.assertEqual(cp.setup().post, R.KEY)
        dlg.deleteLater()
        self.assertNotIn('iso', [k for k, _l, _t in u01_dialog.commands(w)])


if __name__ == '__main__':
    unittest.main()
