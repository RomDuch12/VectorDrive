"""Round « rcrans » (réponses du 24/12) : usinage trochoïdal — les crans d'agressivité par matière dans un tableau que
l'utilisateur modifie, gardés par l'opération ; l'avance automatique relevée jusqu'à 2 fois celle de la fiche, au
prochain calcul seulement, son calcul montré dans le formulaire."""
import copy
import json
import math
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: F401,E402

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model as M, strategies as S, trochoidal as T  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape  # noqa: E402

BEFORE = 'avant : les mêmes crans pour toutes les matières, avance au plus 1,5 fois la fiche'
#: des valeurs de l'utilisateur (inventées pour l'essai)
MINE = {'pct': (4.0, 6.0, 9.0), 'down': (0.25, 0.5, 0.75)}
D0 = {'pct': (5.0, 10.0, 15.0), 'down': (0.5, 1.0, 1.0)}


def fraise(D=4.0, **k):
    return M.CamTool(**{**dict(name='F', kind='fraise', diameter=D, cut_length=12.0, number=1, feed=1000.0,
                               plunge=200.0, spindle=12000.0, step_down=1.0, flutes=3), **k})


def dessin(material='', tool=None, **k):
    """(dessin, réglage, opération « poche »)."""
    doc = Document()
    doc.plate = Plate(x=-30, y=-30, width=120, height=120, thickness=20, material=material)
    sh = Shape(path=geom.Path([geom.rect(0, 0, 30, 20)]))
    doc.add(sh)
    s = M.CamSetup()
    s.tools = [tool or fraise()]
    s.operations = [M.Operation(name='T', kind='trochoidal', troch_geom='poche', tool_id=s.tools[0].id, depth=4.0,
                                items=[sh.id], **k)]
    return doc, s, s.operations[0]


def avant(op):
    """L'opération telle qu'une version d'avant l'a enregistrée."""
    d = op.to_dict()
    d.pop('troch_rule', None)
    d.pop('troch_table', None)
    return d


def reglages():
    return QSettings(os.path.join(tempfile.mkdtemp(), 'r.ini'), QSettings.Format.IniFormat)


class Base(unittest.TestCase):

    def setUp(self):
        self.assertTrue(hasattr(T, 'load_table'), BEFORE)


class Table(Base):

    def test_origine(self):
        """Toutes les matières partent des valeurs d'aujourd'hui ; rien n'est inventé."""
        table = T.load_table(reglages())
        self.assertIn('Laiton', table)
        self.assertIn('Inox', table)
        self.assertEqual(list(table)[-1], '')
        for name, row in table.items():
            self.assertEqual(row, D0, name)
        t = fraise()
        for push in range(0, 101, 5):
            a = M.Operation(kind='trochoidal', depth=4.0, troch_push=push)
            b = copy.copy(a)
            b.troch_table = T.taken('Laiton', table)
            x, y = vars(T.settings(a, t)), vars(T.settings(b, t))
            x, y = ({k: vars(v) if k == 'push' else v for k, v in d.items()} for d in (x, y))
            self.assertEqual(x, y)

    def test_garde(self):
        """Gardé dans les réglages, seulement ce qui change ; relu par une autre session, illisible : l'origine."""
        st = reglages()
        table = T.load_table(st)
        table['Laiton'] = dict(MINE)
        table['Corian'] = T.plain_row()
        T.save_table(st, table)
        st.sync()
        self.assertEqual(set(json.loads(st.value(T.TABLE_KEY))), {'Laiton', 'Corian'})
        again = T.load_table(QSettings(st.fileName(), QSettings.Format.IniFormat))
        self.assertEqual(again['Laiton'], MINE)
        self.assertEqual(again['Corian'], D0)
        self.assertEqual(again['Acier'], D0)
        for bad in ('{', '[]', '3', '{"Laiton": 3}', '{"Laiton": {"pct": [1, 2]}}',
                    '{"Laiton": {"pct": ["x", null, NaN], "down": [Infinity, 1, 1]}}'):
            st.setValue(T.TABLE_KEY, bad)
            self.assertEqual(T.load_table(st)['Laiton'], D0, bad)
        st.setValue(T.TABLE_KEY, '{"Laiton": {"pct": [0, -3, 900], "down": [0, 0.5, 7]}}')
        row = T.load_table(st)['Laiton']
        self.assertEqual(row, {'pct': (0.2, 0.2, 75.0), 'down': (0.05, 0.5, 1.0)})

    def test_matiere(self):
        table = T.load_table(None)
        table['Laiton CuZn39'] = T.plain_row()
        for text, want in (('Laiton', 'Laiton'), (' LAITON ', 'Laiton'), ('laiton poli 3 mm', 'Laiton'),
                           ('laiton cuzn39 pb3', 'Laiton CuZn39'), ('acier inoxydable 304', 'Inox'),
                           ('Acier', 'Acier'), ('Dibond', 'Composite aluminium'),
                           ('composite alu', 'Composite aluminium'),
                           ('alu 5083', 'Aluminium'), ('stratifié', 'Stratifié'), ('STRATIFIE', 'Stratifié'),
                           ('', ''), ('Corian', ''), ('laiton et acier', ''), ('boisson', '')):
            self.assertEqual(T.material_row(text, table), want, text)
        doc = dessin('')[0]
        self.assertEqual(T.drawing_material(doc), '')
        doc.extra['fao'] = {'stock3d': {'material': 'Inox'}, 'stock2d': None}
        self.assertEqual(T.drawing_material(doc), 'Inox')
        doc.plate.material = 'Laiton'
        self.assertEqual(T.drawing_material(doc), 'Laiton')

    def test_crans_dans_le_calcul(self):
        """ae et ap suivent les crans pris, et entre eux ; ap au plus la longueur utile."""
        t = fraise(cut_length=10.0)
        op = M.Operation(kind='trochoidal', depth=20.0, troch_table={'mat': 'Laiton', **MINE})
        for push, pct, down in ((0, 4, 2.5), (50, 6, 5), (75, 7.5, 6.25), (100, 9, 7.5)):
            op.troch_push = push
            q = T.settings(op, t)
            self.assertAlmostEqual(q.step, pct / 100 * 4, 9)
            self.assertAlmostEqual(q.down, down, 9)
        op.troch_table = {'pct': [900] * 3, 'down': [9, 9, 9]}
        q = T.settings(op, t)
        self.assertLessEqual(q.angle, T.ANGLE_MAX + 1e-6)
        self.assertEqual(q.down, 10.0)


class Feed(Base):

    def test_plafond(self):
        """Au plus 2 fois la fiche ; le copeau de la fiche jamais dépassé."""
        t = fraise()
        op = M.Operation(kind='trochoidal', troch_geom='poche', depth=4.0)
        for pct in (0.5, 1, 2, 4, 5, 7, 10, 20, 40):
            op.troch_pct = pct
            op.troch_rule = 1
            q = T.settings(op, t)
            want = min(2.0, 1 / math.sin(math.radians(min(90.0, q.angle))))
            self.assertAlmostEqual(q.feed, 1000 * want, delta=1.0)
            self.assertLessEqual(q.thick, t.feed / t.flutes / t.spindle + 1e-9)
            op.troch_rule = 0
            self.assertAlmostEqual(T.settings(op, t).feed, 1000 * min(1.5, want), delta=1.0)
        op.troch_rule, op.feed = 1, 700.0                            # donnée à la main : jamais relevée
        self.assertEqual(T.settings(op, t).feed, 700.0)

    def test_enregistree(self):
        """D'avant : même avance, même empreinte, tant qu'elle n'est pas recalculée ; les autres natures inchangées."""
        op = M.Operation(kind='trochoidal', troch_pct=2.0)
        d = avant(op)
        old = M.Operation.from_dict(copy.deepcopy(d))
        self.assertEqual((old.troch_rule, old.troch_table), (0, {}))
        self.assertEqual(old.to_dict(), d)
        self.assertEqual(M.op_feed(old, fraise()), 1500.0)
        self.assertEqual(M.op_feed(op, fraise()), 2000.0)
        self.assertEqual(M.Operation.from_dict(op.to_dict()), op)
        self.assertFalse({'troch_rule', 'troch_table'} & set(M.Operation(kind='poche').to_dict()))
        op = M.Operation(kind='poche')
        self.assertEqual(M.Operation.from_dict(op.to_dict()), op)         # relue telle quelle
        self.assertEqual(M.Operation.from_dict({**d, 'troch_table': 3}).troch_table, {})


class Window(Base):

    def setUp(self):
        super().setUp()
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.clean)
        self.cam = self.w.cam_panel

    def clean(self):
        self.w.settings.remove(T.TABLE_KEY)
        self.w.settings.remove(self.cam.LAST_KEY)
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def table(self, **rows):
        t = T.load_table(self.w.settings)
        t.update(rows)
        T.save_table(self.w.settings, t)

    def draw(self, material='Laiton', **k):
        """Un dessin dans la fenêtre, ses opérations posées (enregistrées)."""
        doc, s, op = dessin(material, **k)
        self.w.canvas.doc.plate = doc.plate
        for it in doc.layers[0].items:
            self.w.canvas.doc.add(it)
        self.w.canvas.select([])
        M.store(self.w.canvas.doc, s)
        return self.w.canvas.doc, s, op

    def ops(self):
        return self.cam.setup().operations

    def form(self, op, preset=''):
        from vectordrive.ui import cam_panel
        d = cam_panel.FieldsDialog(self.cam, None, op, doc=self.w.canvas.doc, tools=self.cam.setup().tools,
                                   preset=preset)
        self.addCleanup(d.deleteLater)
        d.show()
        app.processEvents()
        return d

    def new(self):
        self.w.canvas.select(list(self.w.canvas.doc.layers[0].items))
        op = self.cam.new_operation('trochoidal', exec_dialog=False)
        self.assertIsNotNone(op)
        return next(o for o in self.ops() if o.id == op.id)

    # --- la matière
    def test_neuve_puis_tableau_change(self):
        """Une opération neuve prend la ligne de la matière du dessin ; ensuite, ni le tableau ni cette matière ne
        la changent d'eux-mêmes."""
        self.table(Laiton=MINE)
        self.draw('laiton poli')
        op = self.new()
        self.assertEqual(op.troch_table, {'mat': 'Laiton', 'pct': [4.0, 6.0, 9.0], 'down': [0.25, 0.5, 0.75]})
        before = self.cam.setup().to_dict()
        moves = list(next(tp for tp in self.cam.toolpaths if tp.op_id == op.id).moves)
        self.assertTrue(moves)
        self.table(Laiton={'pct': (20.0, 20.0, 20.0), 'down': (1.0, 1.0, 1.0)})
        self.w.canvas.doc.plate.material = 'Inox'
        self.assertEqual(self.cam.setup().to_dict(), before)
        self.cam.compute_op(op)
        self.assertEqual(list(next(tp for tp in self.cam.toolpaths if tp.op_id == op.id).moves), moves)
        self.assertEqual(self.new().troch_table['mat'], 'Inox')

    def test_modele(self):
        """Un modèle fait dans une matière, servi dans une autre : les crans du dessin où il sert."""
        from vectordrive.cam import templates as TPL
        self.table(Laiton=MINE)
        doc, s, op = self.draw('Inox')
        op.troch_table = T.taken('Laiton', T.load_table(self.w.settings))
        op.troch_push = 80
        tpl = TPL.single(op, s.tools[0], 'essai rcrans', 'trochoidal')
        tpl['operations'][0].pop('troch_rule', None)                 # modèle d'avant
        with mock.patch.object(TPL, 'all_templates', return_value={'essai rcrans': ('', tpl)}):
            self.cam.apply_template('essai rcrans', exec_dialog=False, items=op.items)
            got = self.ops()[-1]
            self.assertEqual((got.troch_push, got.troch_rule, got.troch_table['mat']), (80, 1, 'Inox'))
            self.w.canvas.select(list(doc.layers[0].items))
            got = self.cam.new_operation('trochoidal', exec_dialog=False, template='essai rcrans')
            self.assertEqual((got.troch_push, got.troch_rule, got.troch_table['mat']), (80, 1, 'Inox'))

    def test_assistant(self):
        from vectordrive.agent.protocol import ToolError
        from vectordrive.agent.tools import ToolSet
        _doc, _s, op = self.draw()
        tools = ToolSet(self.w, extended=True)
        for k, v in (('troch_rule', 0), ('troch_table', {})):
            with self.assertRaises(ToolError):
                tools.call('cam_edit_operation', {'id': op.id, 'settings': {k: v}})

    # --- le formulaire
    def test_formulaire_neuf(self):
        """La matière du dessin est dite et prise ; le tableau changé est suivi ; une autre matière au choix."""
        self.draw('Laiton')
        op = M.Operation(kind='trochoidal', troch_geom='poche', depth=4.0, tool_id=self.cam.setup().tools[0].id)
        d = self.form(op, 'trochoidal')
        ui = d.troch
        self.assertTrue(ui.material_box.isVisible())
        self.assertEqual(ui.material.currentData(), 'Laiton')
        self.assertIn('Laiton', ui.material_note.text())
        self.assertFalse(ui.retake.isVisible())
        seen = ui.info.text()
        from vectordrive.ui import trochoidal_form as F
        w = F.open_table(d, exec_dialog=False)
        w.set_value('Laiton', 'pct', 1, 6.0)
        w.accept()
        app.processEvents()
        self.assertNotEqual(ui.info.text(), seen)
        self.assertAlmostEqual(ui.settings.step, 0.24, 9)
        F.use_material(d, 'Acier')
        self.assertAlmostEqual(ui.settings.step, 0.4, 9)
        self.assertIn('Laiton', ui.material_note.text())             # l'écart avec le dessin est dit
        self.assertIn('Acier', ui.material_note.text())
        d.apply()
        self.assertEqual((op.troch_table['mat'], op.troch_rule), ('Acier', 1))

    def test_formulaire_enregistree(self):
        """Une opération enregistrée garde ses crans, le dit, et reprend le tableau si on le demande ; Annuler ne change
        rien."""
        self.draw('Laiton', troch_table=T.taken('Laiton', T.load_table(None)))
        op = self.ops()[0]
        self.table(Laiton=MINE)
        d = self.form(op)
        ui = d.troch
        self.assertAlmostEqual(ui.settings.step, 0.4, 9)
        self.assertTrue(ui.retake.isVisible())
        ui.retake.click()
        self.assertFalse(ui.retake.isVisible())
        self.assertAlmostEqual(ui.settings.step, 0.24, 9)
        self.assertEqual(op.troch_table['pct'], [5.0, 10.0, 15.0])   # pas avant OK
        d.apply()
        self.assertEqual(op.troch_table['pct'], [4.0, 6.0, 9.0])

    def test_hors_du_dessin(self):
        """Une opération qui a ses crans sans être dans le dessin (modèle, étape 3D) les garde au OK."""
        self.draw('Laiton')
        self.table(Laiton=MINE)
        mine = T.taken('Inox', T.load_table(None))
        op = M.Operation(kind='trochoidal', depth=4.0, tool_id=self.cam.setup().tools[0].id, troch_table=dict(mine))
        self.form(op, 'trochoidal').apply()
        self.assertEqual(op.troch_table, mine)

    def test_sans_matiere(self):
        self.draw('')
        d = self.form(M.Operation(kind='trochoidal', depth=4.0, tool_id=self.cam.setup().tools[0].id), 'trochoidal')
        self.assertEqual(d.troch.material.currentData(), '')
        self.assertIn('ne dit pas', d.troch.material_note.text())

    def test_autre_parcours(self):
        self.draw()
        op = M.Operation(kind='poche', depth=2.0, tool_id=self.cam.setup().tools[0].id)
        d = self.form(op, 'poche')
        self.assertFalse(d.troch.material_box.isVisible())
        d.apply()
        self.assertEqual(op.troch_table, {})

    def test_calcul_montre(self):
        """Le formulaire montre d'où vient l'avance : la fiche, l'amincissement, le plafond, le curseur."""
        from vectordrive.ui import trochoidal_form as F
        self.draw()
        op = M.Operation(kind='trochoidal', troch_geom='poche', depth=4.0, tool_id=self.cam.setup().tools[0].id)
        d = self.form(op, 'trochoidal')
        good = F.results(d)[0]
        line = next(t for t in good if t.startswith('Avance = '))
        s = d.troch.settings
        self.assertIn('1000 ×', line)
        self.assertTrue(line.endswith(f'= {s.feed:g}'), line)
        self.assertNotIn('plafond', line)
        d.widgets['troch_pct'].setValue(2.0)
        line = next(t for t in F.results(d)[0] if t.startswith('Avance = '))
        self.assertIn('plafond', line)
        self.assertIn('= 2000', line)
        d.widgets['troch_push'].setValue(0)
        self.assertIn('curseur', next(t for t in F.results(d)[0] if t.startswith('Avance = ')))
        d.widgets['feed'].setValue(800)
        self.assertFalse([t for t in F.results(d)[0] if t.startswith('Avance = ')])

    # --- le plafond, au prochain calcul seulement
    def old_drawing(self, n=1):
        """Un dessin d'avant, ses parcours calculés à l'ancien plafond."""
        doc, s, op = self.draw(troch_pct=2.0)
        s.operations += [copy.copy(op) for _k in range(n - 1)]
        for k, o in enumerate(s.operations):
            o.id = f'vieille{k}'
        doc.extra['fao'] = {**s.to_dict(), 'operations': [avant(o) for o in s.operations]}
        self.cam.display([S.compute(doc, self.cam.setup(), o) for o in self.ops()])
        self.cam._remember('_inputs_states', self.cam._inputs_state())
        return doc

    def feeds(self, k=0):
        s = self.cam.setup()
        o = s.operations[k]
        tp = next(t for t in self.cam.toolpaths if t.op_id == o.id)
        return max(M.move_feed(m, o, s.tool(o.tool_id)) for m in tp.moves
                   if m.is_arc and not isinstance(m.fin, M.Rate)), max(float(m.fin) for m in tp.moves
                                                                     if isinstance(m.fin, M.Rate))

    def test_au_prochain_calcul(self):
        """Le parcours enregistré s'écrit à son avance ; recalculé, coupe et retour montent ensemble."""
        doc = self.old_drawing(2)
        self.assertEqual(self.feeds(), (1500.0, 2250.0))
        self.cam.save(self.cam.setup())                              # enregistrer ne rend pas le parcours périmé
        self.assertTrue(self.cam.inputs_current())
        self.assertEqual(self.feeds(), (1500.0, 2250.0))
        self.cam.compute_op(self.ops()[0])
        self.assertEqual(self.feeds(0), (2000.0, 3000.0))
        self.assertEqual(self.feeds(1), (1500.0, 2250.0))            # l'autre n'a pas été recalculée
        self.assertEqual([o.get('troch_rule', 0) for o in doc.extra['fao']['operations']], [1, 0])
        self.assertTrue(self.cam.inputs_current())
        self.cam.compute()
        self.assertEqual(self.feeds(1), (2000.0, 3000.0))
        self.assertTrue(self.cam.inputs_current())

    def test_calcul_annule(self):
        """Annulé : le parcours d'avant reste, et son avance avec lui."""
        from vectordrive.ui import progress
        doc = self.old_drawing()
        was = copy.deepcopy(doc.extra['fao'])
        with mock.patch.object(progress, 'run', side_effect=progress.Cancelled()):
            self.cam.compute_op(self.ops()[0])
            self.cam.compute()
        self.assertEqual(doc.extra['fao'], was)
        self.assertEqual(self.feeds(), (1500.0, 2250.0))

    def test_formulaire_d_avant(self):
        from vectordrive.ui import trochoidal_form as F
        self.old_drawing()
        d = self.form(self.ops()[0])
        self.assertTrue([t for t in F.results(d)[0] if '1500' in t and 'prochain calcul' in t])

    # --- la fenêtre du tableau
    def test_fenetre(self):
        from vectordrive.ui.trochoidal_notches import NotchTable
        st = self.w.settings
        w = NotchTable(None, st, 'Inox')
        self.addCleanup(w.deleteLater)
        self.assertEqual(w.current(), 'Inox')
        self.assertFalse(w.buttons['remove'].isEnabled())
        r = w.names().index('Inox')
        w.grid.item(r, 3).setData(2, 7.5)                            # ae du cran Courant, saisi
        w.grid.item(r, 4).setData(2, 80.0)                           # ap : 80 % de la longueur utile
        self.assertEqual(w.table['Inox'], {'pct': (5.0, 7.5, 15.0), 'down': (0.5, 0.8, 1.0)})
        self.assertTrue(w.grid.item(r, 3).font().bold())
        w.grid.item(r, 3).setData(2, 'abc')
        self.assertEqual(w.table['Inox']['pct'][1], 7.5)
        w.set_value('Inox', 'pct', 0, 9.0)
        self.assertIn('Inox', w.note.text())                         # Prudent prend plus que Courant : dit
        self.assertTrue(w.add_row('  Corian  blanc '))
        self.assertEqual(w.current(), 'Corian blanc')
        self.assertFalse(w.add_row('corian BLANC'))
        self.assertFalse(w.add_row('inox'))
        self.assertFalse(w.add_row('  '))
        self.assertIsNone(st.value(T.TABLE_KEY))                     # rien avant OK
        w.accept()
        got = T.load_table(st)
        self.assertEqual(got['Inox']['pct'], (9.0, 7.5, 15.0))
        self.assertIn('Corian blanc', got)
        w = NotchTable(None, st, 'Corian blanc')
        self.addCleanup(w.deleteLater)
        w.remove_row()
        self.assertNotIn('Corian blanc', w.table)
        w._rows('Inox')
        w.reset_row()
        self.assertEqual(w.table['Inox'], D0)
        w.set_value('', 'down', 0, 0.2)
        w.reset_all()
        self.assertTrue(all(v == D0 for v in w.table.values()))
        w.accept()
        self.assertEqual(st.value(T.TABLE_KEY), '{}')

    def test_tutoriel(self):
        from vectordrive.ui import trochoidal_guide as G
        text = ' '.join(b for _t, rows in G.chapters() for _a, b, _p, _l in rows)
        self.assertIn('Tableau…', text)
        self.assertNotIn('1,5 fois son avance', text)


if __name__ == '__main__':
    unittest.main()
