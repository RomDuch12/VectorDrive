"""Round dreste (24/12 : « invest debug improve ») — les restes notés par les vagues d'avant : trou d'entrée trochoïdal
jamais percé, opérations liées fusionnées, inversion d'un parcours défaite, cote en ordonnée tournée, texte en miroir,
code-barres tourné, pas de Défaire vides, enregistrement arrêté, variables, partage muet au lancement."""
import copy
import math
import os
import pathlib
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dreste.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model as M, preflight, strategies as S  # noqa: E402
from vectordrive.core import codeplate, codes, dims, fitcurve, geom, netguard, text as T, variables as V  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape, Text  # noqa: E402
from vectordrive.core.geom import Affine  # noqa: E402
from vectordrive.io import native, registry  # noqa: E402
from vectordrive.ui import session  # noqa: E402

MIRROR = Affine(-1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def rect(x, y, a=20.0, b=10.0):
    return Shape(path=geom.Path([geom.rect(x, y, a, b)]))


def quarter(deg=90.0, c=(0.0, 0.0)):
    return Affine.rotation(math.radians(deg), c)


def curved():
    return geom.Path([geom.Contour([geom.Cubic((0, 0), (10, 15), (25, 15), (40, 0))], False)])


def near(case, a, b, tol=1e-3):
    case.assertIsNotNone(a)
    for u, v in zip(a, b):
        case.assertAlmostEqual(u, v, delta=tol)


class Pierced(unittest.TestCase):
    """L'usinage trochoïdal qui descend dans un trou « déjà percé »."""

    def notes(self, drill=None, before=True, entry='trou', thickness=20.0, **k):
        doc = Document()
        doc.plate = Plate(x=-10, y=-10, width=90, height=70, thickness=thickness)
        doc.add(Shape(path=geom.Path([geom.rect(0, 0, 40, 30)])))
        doc.add(Shape(path=geom.Path([geom.circle((20, 15), 3)])))
        ids = [it.id for it in doc.layers[0].items]
        s = M.CamSetup()
        s.tools = [M.CamTool(name='F', kind='fraise', diameter=4.0, cut_length=12.0, number=1, feed=1000.0,
                             plunge=200.0, spindle=12000.0, step_down=1.0, flutes=3)]
        s.operations = [M.Operation(name='Vidage', kind='trochoidal', tool_id=s.tools[0].id, items=ids[:1], depth=4.0,
                                    troch_mode='manuel', troch_geom='poche', troch_entry=entry)]
        if drill:
            kind, dia, depth = drill
            s.tools.append(M.CamTool(name='P', kind='foret' if kind == 'percage' else 'fraise', diameter=dia,
                                     number=2, feed=300.0, plunge=100.0, spindle=3000.0, step_down=1.0,
                                     cut_length=20.0))
            s.operations.insert(0 if before else 1, M.Operation(
                name='Trou', kind=kind, tool_id=s.tools[1].id, items=ids[1:], depth=depth, **k))
        tps = [S.compute(doc, s, o) for o in s.operations]
        self.tps = tps
        return [t for _lvl, t in preflight.inspect(doc, s, tps).notes if 'descend droit' in t]

    def test_rien_perce(self):
        got = self.notes()
        self.assertEqual(len(got), 1)
        self.assertIn('« Vidage »', got[0])
        self.assertIn('à 4 mm', got[0])
        self.assertIn('n’y perce de trou', got[0])

    def test_pas_assez_profond_plus_petit_ou_apres(self):
        z = [m for m in self.trou() if m.kind == 'plunge']
        self.assertTrue(z)                               # l'essai descend bien au trou percé
        self.assertIn('n’y va qu’à 2 mm', self.notes(('percage', 6.0, 2.0))[0])
        self.assertIn('plus petit que l’outil', self.notes(('percage', 3.0, 5.0))[0])
        self.assertIn('n’y perce de trou', self.notes(('percage', 6.0, 5.0), before=False)[0])

    def trou(self):
        self.notes(('percage', 6.0, 5.0))
        return self.tps[1].moves

    def test_perce_avant(self):
        self.assertEqual(self.notes(('percage', 6.0, 5.0)), [])
        self.assertEqual(self.notes(('percage', 6.0, 4.0)), [])
        self.assertEqual(self.notes(('percage_fraise', 2.0, 5.0)), [])

    def test_autre_entree(self):
        for e in ('helice', 'rampe', 'dehors'):
            self.assertEqual(self.notes(entry=e), [], e)


class Merged(unittest.TestCase):
    def ops(self, *spec):
        return [M.Operation(name=n, kind='poche', tool_id=t, link_previous=k == 'liee', rest_previous=k == 'reste')
                for n, t, k in spec]

    def names(self, *a, **k):
        return ''.join(o.name for o in M.group_by_tool(*a, **k))

    def test_la_liee_reste_apres(self):
        """A (fin), B (gros), C (fin) reprend la matière de B : A C B ferait tout prendre par l'outil fin."""
        for how in ('liee', 'reste'):
            ops = self.ops(('A', 'fin', ''), ('B', 'gros', ''), ('C', 'fin', how))
            self.assertEqual(self.names(ops), 'ABC', how)
            self.assertEqual(self.names(ops, 0), 'ABC', how)

    def test_les_autres_se_regroupent(self):
        ops = self.ops(('A', 'fin', ''), ('B', 'gros', ''), ('C', 'fin', ''), ('D', 'fin', 'liee'))
        self.assertEqual(self.names(ops), 'ACBD')
        self.assertEqual(self.names(self.ops(('A', 'x', ''), ('B', 'y', ''), ('C', 'x', ''))), 'ACB')


class Ordinate(unittest.TestCase):
    def cote(self):
        return dims.Dim('ordonnee', [(0, 0), (30, 12), (30, 40)], 10.0)

    def test_la_valeur_reste(self):
        d = self.cote()
        self.assertAlmostEqual(d.value(), 30.0)
        for m in (quarter(90), quarter(37, (5, 8)), MIRROR, quarter(180), quarter(90) @ MIRROR):
            got = dims.from_dict(dims.transformed(dims.to_dict(d), m))
            self.assertAlmostEqual(got.value(), 30.0, places=6)
            self.assertEqual(got.label(), d.label())

    def test_aller_retour(self):
        d = dims.to_dict(self.cote())
        self.assertNotIn('axes', d)
        back = dims.transformed(dims.transformed(d, quarter(90)), quarter(-90))
        self.assertNotIn('axes', back)
        big = dims.from_dict(dims.transformed(d, Affine.scaling(2.0)))
        self.assertAlmostEqual(big.value(), 60.0)

    def test_les_traits_tournent_avec_la_piece(self):
        d, m = self.cote(), quarter(90)
        a = dims.build(d)[0]
        b = dims.build(dims.from_dict(dims.transformed(dims.to_dict(d), m)))[0]
        near(self, b.bbox(), a.transformed(m).bbox())


class Remade(unittest.TestCase):
    """Ce qui est refait depuis ses réglages garde son orientation."""

    def test_texte_sur_courbe_en_miroir(self):
        t = Text(text='LOGO', font='Arial', size=6.0)
        t.extra['on_path'] = curved().contours[0]
        t.outline = T.outline_for(t)
        c = t.transformed(MIRROR)
        want = c.outline.bbox()
        first = c.outline.contours[0].segments[0].start
        c.outline = T.outline_for(c)
        near(self, c.outline.bbox(), want, 0.02)
        near(self, c.outline.contours[0].segments[0].start, first, 0.02)
        back = c.transformed(MIRROR)
        self.assertFalse(back.extra.get('path_mirror'))

    def test_texte_sur_arc_en_miroir(self):
        t = Text(text='ABC', font='Arial', size=6.0)
        t.extra['arc_warp'] = {'center': (10.0, 0.0), 'radius': 30.0, 'angle': 70.0, 'clockwise': True}
        t.outline = T.outline_for(t)
        c = t.transformed(MIRROR)
        want = c.outline.bbox()
        near(self, T.outline_for(c).bbox(), want, 0.02)

    def test_plaque_codee_tournee(self):
        g = codeplate.build(codeplate.PlateSpec(data='A1', code_frame=[0, 0, 12, 12], text_frame=[14, 0, 40, 12]))
        for m in (quarter(90), MIRROR):
            t = g.transformed(m)
            near(self, codeplate.rebuild(t).bbox(), t.bbox(), 0.02)


class WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.w.new_document()

    def put(self, *items):
        w = self.w
        for it in items:
            w.canvas.doc.add(it)
        w.canvas.selection = list(items)
        w._on_doc_changed()

    def said(self):
        return self.w.statusBar().currentMessage()


class Turned(WindowCase):
    def paths(self):
        w = self.w
        sh = Shape(path=geom.Path([geom.polyline([(0, 0), (30, 0), (30, 20)], False)]))
        self.put(sh)
        cp = w.cam_panel
        s = cp.setup()
        s.tools = [M.CamTool(name='F', kind='fraise', diameter=2.0, number=1, feed=500.0, plunge=100.0,
                             spindle=9000.0, step_down=1.0)]
        s.operations = [M.Operation(name='G', kind='gravure', tool_id=s.tools[0].id, items=[sh.id], depth=0.5)]
        cp.save(s)
        cp.compute()
        self.assertEqual(len(cp.toolpaths), 1)
        cp.paths.setCurrentRow(0)
        return cp

    @staticmethod
    def cut(tp):
        return [(round(m.x, 6), round(m.y, 6)) for m in tp.moves if m.kind == 'feed']

    def test_defaire_et_refaire(self):
        cp = self.paths()
        a, n = self.cut(cp.toolpaths[0]), len(self.w._undo)
        cp.reverse_path()
        b = self.cut(cp.toolpaths[0])
        self.assertNotEqual(a, b)
        self.assertEqual(len(self.w._undo), n + 1)
        self.w.undo()
        self.assertEqual(self.cut(cp.toolpaths[0]), a)
        self.assertFalse(getattr(cp.toolpaths[0], 'reversed', False))
        self.w.redo()
        self.assertEqual(self.cut(cp.toolpaths[0]), b)
        self.assertTrue(cp.toolpaths[0].reversed)

    def test_recalcule_entre_deux(self):
        cp = self.paths()
        cp.reverse_path()
        b = self.cut(cp.toolpaths[0])
        tp = copy.deepcopy(cp.toolpaths[0])              # un autre parcours, le sens gardé
        cp.display([tp])
        self.w.undo()
        self.assertNotEqual(self.cut(cp.toolpaths[0]), b)
        self.assertFalse(cp.toolpaths[0].reversed)

    def test_recalcule_a_l_endroit(self):
        cp = self.paths()
        a = self.cut(cp.toolpaths[0])
        cp.reverse_path()
        cp.compute()                                     # remis à l'endroit par le calcul : Défaire ne le retourne pas
        self.assertEqual(self.cut(cp.toolpaths[0]), a)
        self.w.undo()
        self.assertEqual(self.cut(cp.toolpaths[0]), a)

    def test_dessin_intact(self):
        cp = self.paths()
        self.w.modified = False
        cp.reverse_path()
        self.w.undo()
        self.assertNotIn('fao_sens', self.w.canvas.doc.extra)
        self.assertEqual(len(self.w.canvas.doc.layers[0].items), 1)


class Barcode(WindowCase):
    def edit(self, g):
        w = self.w
        with mock.patch.object(QDialog, 'exec', lambda _d: QDialog.DialogCode.Accepted):
            w.edit_barcode(g)
        return w.canvas.doc.layers[0].items[0]

    def test_tourne_il_le_reste(self):
        g = codes.build(codes.BarcodeSpec(kind='code128', text='AB12', height=12.0, human=False))
        for m in (quarter(90, (3, 4)), MIRROR, quarter(30)):
            self.w.new_document()
            t = g.transformed(m)
            self.put(t)
            near(self, self.edit(t).bbox(), t.bbox(), 0.02)

    def test_agrandi_il_le_reste(self):
        g = codes.build(codes.BarcodeSpec(kind='code128', text='AB12', height=12.0, human=False))
        t = g.transformed(Affine.scaling(2.0))
        self.put(t)
        near(self, self.edit(t).bbox(), t.bbox(), 0.05)


class NoStep(WindowCase):
    def steps(self, *items, run):
        self.put(*items)
        n = len(self.w._undo)
        run()
        return len(self.w._undo) - n

    def line(self, x=0.0):
        return Shape(path=geom.Path([geom.polyline([(x, 0), (x + 10, 5)], False)]))

    def test_decomposer_un_trait(self):
        self.assertEqual(self.steps(self.line(), run=self.w.explode_items), 0)
        self.assertEqual(self.said(), 'Rien à changer.')
        self.assertEqual(self.steps(rect(0, 0), run=self.w.explode_items), 1)
        self.assertEqual(len(self.w.canvas.doc.layers[0].items), 5)

    def test_combiner(self):
        self.w.new_document()
        self.assertEqual(self.steps(rect(0, 0), run=self.w.combine_nested_items), 0)
        self.w.new_document()
        self.assertEqual(self.steps(rect(0, 0), rect(5, 2, 4, 4), run=self.w.combine_nested_items), 1)


class Approximate(unittest.TestCase):
    def test_jamais_plus_de_segments(self):
        c = curved().contours[0]
        self.assertLessEqual(len(fitcurve.approximate_contour(c, 0.0005).segments), len(c.segments))

    def test_des_droites_toujours_approchees(self):
        c = geom.polyline([(20 * math.cos(a / 50), 20 * math.sin(a / 50)) for a in range(100)], False)
        self.assertLess(len(fitcurve.approximate_contour(c, 0.05).segments), 20)


class Interrupted(WindowCase):
    """Un enregistrement arrêté en route : la copie entière est à côté."""

    def setUp(self):
        super().setUp()
        self.f = self.dir / 'plaque.vdz'
        self.asked = []
        self.answer = QMessageBox.StandardButton.Yes
        for name in ('question', 'critical'):
            p = mock.patch.object(QMessageBox, name, self.box(name))
            p.start()
            self.addCleanup(p.stop)

    def box(self, name):
        def show(_parent, title, text, *_a, **_k):
            self.asked.append((name, title, text))
            return self.answer
        return show

    def left(self, n=2, body=None):
        d = self.dir / '.~vd0a1b2c3d'
        d.mkdir()
        doc = Document()
        for k in range(n):
            doc.add(rect(30 * k, 0))
        native.write(doc, d / 'plaque.vdz')
        if body is not None:
            (d / 'plaque.vdz').write_bytes(body)
        return d

    def count(self):
        return len(self.w.canvas.doc.layers[0].items)

    def test_fichier_abime(self):
        self.f.write_bytes(b'PK\x03\x04 coupe')
        d = self.left()
        self.assertTrue(self.w.open_path(str(self.f)))
        self.assertEqual([a[0] for a in self.asked], ['question'])
        self.assertEqual(self.count(), 2)
        self.assertEqual(pathlib.Path(self.w.path), self.f)
        self.assertTrue(self.w.modified)
        self.assertTrue(d.exists())                      # tant que rien n'est enregistré
        self.w.save()
        self.assertFalse(d.exists())
        self.assertEqual(len(list(native.read(self.f).iter_items())), 2)

    def test_copie_abimee_aussi(self):
        self.f.write_bytes(b'PK\x03\x04 coupe')
        d = self.left(body=b'PK\x03\x04')
        self.assertFalse(self.w.open_path(str(self.f)))
        self.assertEqual([a[0] for a in self.asked], ['critical'])
        self.assertTrue(d.exists())

    def test_fichier_lisible_mais_plus_ancien(self):
        doc = Document()
        doc.add(rect(0, 0))
        native.write(doc, self.f)
        os.utime(self.f, (1_700_000_000, 1_700_000_000))
        d = self.left()
        self.answer = QMessageBox.StandardButton.No
        self.assertTrue(self.w.open_path(str(self.f)))
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.count(), 1)                # refusée : le fichier, et la copie reste
        self.assertTrue(d.exists())

    def test_copie_plus_ancienne_tue(self):
        d = self.left()
        os.utime(d / 'plaque.vdz', (1_700_000_000, 1_700_000_000))
        doc = Document()
        doc.add(rect(0, 0))
        native.write(doc, self.f)
        self.assertTrue(self.w.open_path(str(self.f)))
        self.assertEqual(self.asked, [])

    def test_un_enregistrement_ordinaire_n_efface_rien(self):
        d = self.left()
        doc = Document()
        doc.add(rect(0, 0))
        registry.save(doc, str(self.f)) if hasattr(registry, 'save') else registry.save_document(doc, str(self.f))
        self.assertTrue(d.exists())


class Variables(WindowCase):
    def dialog(self, table):
        from vectordrive.ui.variables_dialog import VariablesDialog
        d = VariablesDialog(self.w, table)
        self.addCleanup(d.deleteLater)
        return d

    def test_serie_plus_courte(self):
        d = self.dialog(V.VarTable(['N'], [['1'], ['2'], ['3'], ['4'], ['5']], 0))
        d.fill_column('N', ['10', '11'])
        self.assertEqual([r[0] for r in d.table().rows], ['10', '11'])

    def test_l_autre_colonne_garde_ses_lignes(self):
        d = self.dialog(V.VarTable(['N', 'NOM'], [['1', 'a'], ['2', 'b'], ['3', 'c']], 0))
        d.fill_column('N', ['10'])
        self.assertEqual(d.table().rows, [['10', 'a'], ['', 'b'], ['', 'c']])

    def test_renommer(self):
        t = Text(text='N° |VAR1|', font='Arial', size=5.0)
        self.put(t)
        d = self.dialog(V.VarTable(['VAR1'], [['7']], 0))
        d.grid.setCurrentCell(0, 0)
        self.assertTrue(d.rename_variable('Serie'))
        self.w.apply_variables(d.table(), d.renames)
        got = self.w.canvas.doc.layers[0].items[0]
        self.assertEqual(got.text, 'N° 7')
        self.assertEqual(got.extra['template'], 'N° |Serie|')


class DeadShare(unittest.TestCase):
    def test_garde_dans_la_session(self):
        """Onglet non modifié d'un partage muet au lancement : il sortait de la session avec ses parcours."""
        path = '\\\\serveur-absent\\travaux\\a.vdz'
        folder = pathlib.Path(tempfile.mkdtemp()) / 'session'
        folder.mkdir()
        win = SimpleNamespace()
        r = session.Reopen(win, folder, {'docs': [{'path': path, 'paths': 'p0.bin'}]})
        netguard.mark_down(path)
        self.addCleanup(netguard.mark_up, path)
        r._spare(0, r.index['docs'][0])
        self.assertEqual([u['e']['path'] for u in win.__dict__.get('_session_unread', [])], [path])
        netguard.mark_up(path)
        r._spare(0, r.index['docs'][0])                  # le partage répond : fichier effacé, rien à garder
        self.assertEqual(len(win._session_unread), 1)


class Small(unittest.TestCase):
    def test_photo_sans_image(self):
        from vectordrive.ui.dialogs import HalftoneDialog
        d = HalftoneDialog()
        self.addCleanup(d.deleteLater)
        ok = d.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        self.assertFalse(ok.isEnabled())
        d.source.setText(str(pathlib.Path(tempfile.mkdtemp()) / 'absente.png'))
        self.assertFalse(ok.isEnabled())

    def test_marge_du_negatif(self):
        from vectordrive.ui.dialogs import BarcodeDialog
        d = BarcodeDialog(None, codes.BarcodeSpec(kind='code128', text='AB12', invert=True, quiet=1.0))
        self.addCleanup(d.deleteLater)
        self.assertIn('10', d.info.text().split('\n')[-1])
        self.assertIn('\n', d.info.text())
        d.quiet.setValue(10.0)
        self.assertNotIn('\n', d.info.text())

    def test_reponse_illisible(self):
        from vectordrive.agent import chat

        class R:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def read(self):
                return b'<html>proxy</html>'
        with mock.patch.object(chat.urllib.request, 'build_opener',
                               lambda *_a: SimpleNamespace(open=lambda *_b, **_k: R())):
            with self.assertRaises(chat.BadAnswer):
                chat._post('https://exemple.test/v1', 'x', {})


if __name__ == '__main__':
    unittest.main()
