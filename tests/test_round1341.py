"""Round rlies3 (demande du 08/12 soir : « Encadrer les ensembles liés et ils ne peuvent etre activés/désactivés
uniquement en même temps pour éviter mes erreurs de production ») — « jamais à moitié actif » partout : la vérification
coupée (`preflight.safety`), les programmes en série (`cam.series`) et la gamme de production (`cam.production`)
voient aussi un ensemble lié à moitié actif, comme la vérification avant l'écriture (`preflight.inspect`)."""
import os
import pathlib
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rlies3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import _posts  # noqa: E402
from vectordrive.cam import model  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])

HALF = 'Ensemble lié à moitié actif : « Ébauche », « Finition »'
GAMME = 'Ensemble lié en partie dans la gamme : « Ébauche », « Finition »'


def linked_setup(rough_on=True, finish_on=True, far=False):
    """« Ébauche » (couleur 0) puis « Finition » liée au parcours précédent (↳ ; couleur 1 si `far` : une forme
    loin de la première, sinon la même couleur)."""
    s = model.CamSetup()
    t = model.CamTool(name='Cyl rlies3', diameter=1.0, number=1, cut_length=5, step_down=0.5)
    s.tools = [t]
    s.operations = [
        model.Operation(name='Ébauche', kind='gravure', tool_id=t.id, sources=[0], depth=0.2, enabled=rough_on),
        model.Operation(name='Finition', kind='gravure', tool_id=t.id, sources=[1 if far else 0], depth=0.2,
                        link_previous=True, enabled=finish_on)]
    return s


def drawing(far=False) -> Document:
    """Une plaque 300 × 50, un rectangle de couleur 0 ; `far` : un autre de couleur 1, à 200 mm."""
    doc = Document()
    doc.plate = Plate(width=300.0, height=50.0, thickness=3.0)
    doc.add(Shape(path=geom.Path([geom.rect(20.0, 10.0, 30.0, 20.0)]), tool=0))
    if far:
        doc.add(Shape(path=geom.Path([geom.rect(250.0, 10.0, 30.0, 20.0)]), tool=1))
    return doc


def path_of(op, on=True):
    return types.SimpleNamespace(op_id=op.id, on=on, moves=[], cycles=[], name=op.name, tool_id=op.tool_id,
                                 warnings=[])


# --- la vérification coupée ----------------------------------------------------------------------------------------
class Safety(unittest.TestCase):

    def test_half_active_is_said_even_when_the_check_is_off(self):
        from vectordrive.cam import preflight as PF
        doc = drawing()
        s = linked_setup(rough_on=False)
        got = PF.safety(doc, s, [path_of(s.operations[1])])
        self.assertTrue(any(t.startswith(HALF) for t in got), 'avant : rien, la finition seule était écrite')
        s.operations[0].enabled = True                                      # l'ensemble entier
        self.assertEqual(PF.safety(doc, s, [path_of(o) for o in s.operations]), [])
        s.operations[0].enabled = s.operations[1].enabled = False           # l'ensemble entier hors du programme
        self.assertEqual(PF.safety(doc, s, []), [])

    def test_the_whole_list_and_the_place_as_inspect(self):
        from vectordrive.cam import preflight as PF
        doc = drawing(far=True)
        s = linked_setup(rough_on=False, far=True)                          # loin : pas d'ensemble (place comptée)
        self.assertEqual(PF.safety(doc, s, [path_of(s.operations[1])]), [])
        got = PF.safety(doc, s, [path_of(s.operations[1])], linked={'anywhere': True})
        self.assertTrue(any(t.startswith(HALF) for t in got))              # place ignorée (F10) : un ensemble
        s = linked_setup()
        a, b = s.operations
        written = [path_of(a), path_of(b)]
        self.assertEqual(PF.safety(doc, s, written, all_paths=written), [])
        listed = [path_of(a), path_of(b, on=False)]                         # la finition à l'arrêt dans la liste
        self.assertTrue(any(t.startswith(HALF) for t in PF.safety(doc, s, written[:1], all_paths=listed)))
        rep = PF.inspect(doc, s, written[:1], all_paths=listed)
        self.assertIn(next(t for t in PF.safety(doc, s, written[:1], all_paths=listed) if t.startswith(HALF)),
                      [t for _lv, t in rep.notes])                          # même message que la vérification
        got = PF.safety(doc, s, written[:1], ['BLOQUANT : a', 'BLOQUANT : b'], all_paths=listed)
        self.assertTrue(got[0].startswith(HALF))                            # en tête
        self.assertEqual(PF.safety(doc, s, written[:1], all_paths=listed, half=False), [])

    def test_the_text_is_translated(self):
        from vectordrive.cam import linked_sets
        s = linked_setup()
        with mock.patch('vectordrive.i18n.tr', side_effect=lambda t: '[en] ' + t):
            text = linked_sets.half_text(s.operations)
        self.assertTrue(text.startswith('[en] Ensemble lié à moitié actif : « Ébauche », « Finition »'), text)


# --- programmes en série -------------------------------------------------------------------------------------------
class Series(unittest.TestCase):

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.posts = _posts.registered('essai')
        self.posts.__enter__()
        self.addCleanup(self.posts.__exit__, None, None, None)

    def save(self, name, setup, far=False) -> pathlib.Path:
        from vectordrive.io import registry
        doc = drawing(far)
        model.store(doc, setup)
        path = self.tmp / name
        registry.save_document(doc, path)
        return path

    def test_a_half_active_drawing_is_refused(self):
        from vectordrive.cam import series
        half = self.save('moitie.vdz', linked_setup(rough_on=False))
        whole = self.save('entier.vdz', linked_setup())
        res = series.programs([half, whole], self.tmp / 'o', None, 'essai')
        self.assertEqual([pathlib.Path(p).name for p, _f in res.done], ['entier.vdz'])
        self.assertEqual([pathlib.Path(p).name for p, _m in res.errors], ['moitie.vdz'], 'avant : la finition seule')
        self.assertIn(HALF, res.errors[0][1])
        self.assertFalse((self.tmp / 'o' / 'moitie.nc').exists())          # rien d'écrit
        self.assertTrue((self.tmp / 'o' / 'entier.nc').exists())

    def test_the_set_is_named_before_other_blocking_texts(self):
        from vectordrive.cam import series

        def four(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None):
            r = _posts.write(toolpaths, setup, title=title, stem=stem)
            r.warnings = [f'BLOQUANT : essai {k}' for k in range(4)]
            return r
        half = self.save('moitie.vdz', linked_setup(rough_on=False))
        with _posts.registered('quatre', four):
            res = series.programs([half], self.tmp / 'q', None, 'quatre')
        self.assertTrue(res.errors[0][1].startswith(HALF), 'relecture : perdu derrière trois autres textes')
        self.assertIn('BLOQUANT : essai 2', res.errors[0][1])
        self.assertNotIn('BLOQUANT : essai 3', res.errors[0][1])          # les autres : trois, comme avant

    def test_the_place_setting_is_followed(self):
        from vectordrive.cam import series
        far = self.save('loin.vdz', linked_setup(rough_on=False, far=True), far=True)
        res = series.programs([far], self.tmp / 'a', None, 'essai')
        self.assertEqual(len(res.done), 1)                                  # loin l'une de l'autre : pas liées
        res = series.programs([far], self.tmp / 'b', None, 'essai', linked={'anywhere': True})
        self.assertEqual(len(res.errors), 1)                                # F10 « sans tenir compte de la place »
        self.assertIn(HALF, res.errors[0][1])


# --- gamme de production -------------------------------------------------------------------------------------------
class Gamme(unittest.TestCase):

    BOX = (0.0, 0.0, -3.0, 300.0, 50.0, 0.0)

    def issues(self, s, ops_in_steps, doc=None, linked=None):
        from vectordrive.cam import production as G
        g = G.normalized({'steps': [{'kind': 'operations', 'ops': [o.id for o in ops_in_steps]}]})
        tps = [path_of(o) for o in s.operations if o.enabled]
        return G.check(doc or drawing(), s, g, tps, 'essai', tempfile.mkdtemp(), self.BOX, linked=linked)

    def mine(self, issues):
        return [(lv, t) for lv, t in issues if t.startswith(GAMME)]

    def test_a_set_partly_in_the_gamme_blocks(self):
        from vectordrive.cam.preflight import BLOQUANT
        s = linked_setup()
        a, b = s.operations
        got = self.mine(self.issues(s, [b]))                                # l'ébauche dans aucune étape
        self.assertEqual(len(got), 1, 'avant : seulement « active dans aucune étape », à surveiller')
        self.assertEqual(got[0][0], BLOQUANT)
        self.assertIn('pas écrite(s) : « Ébauche »', got[0][1])
        self.assertIn('Pour écrire la gamme : activez « Ébauche » et mettez-la(les) dans une étape', got[0][1])
        self.assertIn('ou désactivez tout l’ensemble', got[0][1])            # comment s'en sortir
        self.assertEqual(self.mine(self.issues(s, [a, b])), [])             # l'ensemble entier
        a.enabled = False                                                   # désactivée dans son étape
        self.assertEqual(len(self.mine(self.issues(s, [a, b]))), 1)
        b.enabled = False                                                   # tout l'ensemble désactivé
        self.assertEqual(self.mine(self.issues(s, [a, b])), [])

    def test_the_place_setting_and_generate(self):
        from vectordrive.cam import production as G
        s = linked_setup(far=True)
        doc = drawing(far=True)
        self.assertEqual(self.mine(self.issues(s, s.operations[1:], doc)), [])   # loin : pas liées
        self.assertEqual(len(self.mine(self.issues(s, s.operations[1:], doc, {'anywhere': True}))), 1)
        g = G.normalized({'steps': [{'kind': 'operations', 'ops': [s.operations[1].id]}]})
        plan = G.generate(doc, s, g, 'essai', [path_of(s.operations[1])], tempfile.mkdtemp(), box_mm=self.BOX,
                          linked={'anywhere': True}, run=lambda *a, **k: self.fail('rien ne s’écrit'))
        self.assertTrue(any(t.startswith(GAMME) for t in plan.blocking()))


# --- l'interface : la place (F10) passée partout ------------------------------------------------------------------
class Window(unittest.TestCase):

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.posts = _posts.registered('essai')
        self.posts.__enter__()
        self.addCleanup(self.posts.__exit__, None, None, None)
        self.w = MainWindow()
        self.addCleanup(self.close)
        self.p = self.w.cam_panel
        doc = self.w.canvas.doc
        for r in ((0, 0, 20, 14), (22, 0, 12, 8)):
            doc.add(Shape(path=geom.Path([geom.rect(*r)]), tool=0))
        s = self.p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.post = 'essai'
        s.operations = [model.Operation(name=n, kind='gravure', tool_id=tool.id, items=[sh.id], depth=0.2)
                        for n, sh in zip(('Ébauche', 'Finition'), doc.layers[0].items)]
        s.operations[1].link_previous = True
        s.operations[0].enabled = False                                     # un dessin d'avant la règle
        self.p._fill_posts()
        self.p.save(s)
        self.p.compute()

    def close(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def test_the_guard_when_the_check_is_off(self):
        from vectordrive.cam import linked_sets
        p = self.p
        self.w.settings.setValue('fao/verifier', False)
        self.addCleanup(self.w.settings.remove, 'fao/verifier')
        p.last_guard = None
        place = {'margin': 2.5, 'anywhere': True}
        with mock.patch.object(p, '_place', return_value=place), \
                mock.patch.object(linked_sets, 'half_active', wraps=linked_sets.half_active) as half:
            self.assertTrue(p.preflight(p.current_paths(), [], exec_dialog=False))
        self.assertIsNotNone(p.last_guard, 'avant : rien, la finition seule était écrite')
        self.assertIn(HALF, p.last_guard.text())
        self.assertEqual({k: half.call_args.kwargs.get(k) for k in place}, place)   # le réglage F10, comme inspect

    def test_the_gamme_window_passes_the_place(self):
        from vectordrive.cam import production as G
        d = self.p.production_dialog(exec_dialog=False)
        self.addCleanup(d.deleteLater)
        place = {'margin': 2.5, 'anywhere': True}
        with mock.patch.object(self.p, '_place', return_value=place), \
                mock.patch.object(G, 'generate', wraps=G.generate) as gen:
            d.run(write=False)
        self.assertEqual(gen.call_args.kwargs.get('linked'), place)

    def test_the_batch_window_passes_the_place(self):
        from vectordrive.cam import series
        from vectordrive.io import registry
        tmp = pathlib.Path(tempfile.mkdtemp())
        doc = drawing()
        registry.save_document(doc, tmp / 'a.vdz')
        self.w.settings.setValue('fao/liens_partout', True)
        self.addCleanup(self.w.settings.remove, 'fao/liens_partout')
        for k in ('lots/modele', 'lots/post', 'lots/remplacer', 'lots/dossier'):
            self.addCleanup(self.w.settings.remove, k)
        dlg = self.w.batch_dialog(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        dlg.add_paths([str(tmp / 'a.vdz')])
        dlg.out.setText(str(tmp / 'sortie'))
        with mock.patch.object(series, 'programs', return_value=series.SeriesResult()) as run:
            dlg.programs()
        self.assertEqual(run.call_args.kwargs.get('linked'), {'margin': 5.0, 'anywhere': True})


if __name__ == '__main__':
    unittest.main()
