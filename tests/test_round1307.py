"""Round rtraj (demande du 08/12 soir) : « queue VD trajectoires_calculées : Afficher boutons on/off et oeil pour
selection multiple. Encadrer les ensembles liés et ils ne peuvent etre activés/désactivés uniquement en même temps pour
éviter mes erreurs de production aujourd'hui. » — panneau FAO : la barre et le menu des lignes choisies (marche/arrêt,
œil, états mixtes), les ensembles liés (`cam.linked_sets`) encadrés et basculés en entier, un ensemble à moitié actif
d'un dessin d'avant signalé sans être corrigé ; le programme suit."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtraj.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem  # noqa: E402

from tests import _posts  # noqa: E402

app = QApplication.instance() or QApplication([])

NAMES = ('Ébauche', 'Finition', 'Repère', 'Marquage')


def named(toolpaths, setup, *, title: str = '', machine=None, stem: str = 'programme', box_mm=None):
    """Post-processeur d'essai : le nom de chaque parcours en commentaire, puis ses mouvements."""
    from vectordrive.cam.post import PostResult
    lines = ['%']
    for k, tp in enumerate(toolpaths):
        lines.append(f'N{10 * (k + 1)} ({tp.name})')
        for m in tp.moves:
            lines.append(f'{"G0" if m.kind == "rapid" else "G1"} X{m.x:.3f} Y{m.y:.3f} Z{m.z:.3f}')
    lines.append('M30')
    return PostResult('\n'.join(lines) + '\n', [], '.nc', 'utf-8')


def option(view, index):
    opt = QStyleOptionViewItem()
    view.initViewItemOption(opt)
    opt.rect = view.visualRect(index)
    return opt


def release(view, pt):
    return QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(pt), QPointF(view.viewport().mapToGlobal(pt)),
                       Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)


def ops_of(*specs):
    """Des opérations d'essai : (nom, genre, réglages)."""
    from vectordrive.cam import model
    out = []
    for name, kind, kw in specs:
        out.append(model.Operation(name=name, kind=kind, **kw))
    return out


class Setup:
    def __init__(self, ops):
        self.operations = ops


# --- les ensembles : la règle seule --------------------------------------------------------------------------------
class Sets(unittest.TestCase):

    def test_linked_to_the_previous_one(self):
        from vectordrive.cam import linked_sets as L
        s = Setup(ops_of(('A', 'gravure', {}), ('B', 'gravure', {'link_previous': True}), ('C', 'gravure', {}),
                         ('D', 'gravure', {'link_previous': True}), ('E', 'gravure', {'link_previous': True}),
                         ('F', 'gravure', {})))
        self.assertEqual(L.groups(s), [[0, 1, 2, 3, 4]])                 # 09/12 : toutes celles utilisées
        self.assertEqual(L.attached(s, 1), 'lien')
        self.assertEqual(L.group_rows(s, 3), [0, 1, 2, 3, 4])
        self.assertEqual(L.group_rows(s, 5), [5])                           # seule : elle-même
        self.assertEqual(L.group_rows(s, 9), [9])                           # hors de la liste
        alone = Setup(ops_of(('A', 'gravure', {'link_previous': True})))
        self.assertEqual(L.groups(alone), [])                               # rien avant elle

    def test_an_instruction_is_skipped_not_a_member(self):
        from vectordrive.cam import linked_sets as L
        s = Setup(ops_of(('Ébauche', 'gravure', {}), ('Arrêt', 'instruction', {}),
                         ('Finition', 'gravure', {'link_previous': True})))
        self.assertEqual(L.groups(s), [[0, 2]], 'relecture : l’arrêt coupait l’ensemble')
        self.assertEqual(L.attached(s, 2), 'lien')
        self.assertEqual(L.previous(s.operations, 2), 0)
        self.assertEqual(L.group_rows(s, 1), [1])                           # l'arrêt : pas membre
        self.assertEqual(L.group_rows(s, 2), [0, 2])
        lone = Setup(ops_of(('Arrêt', 'instruction', {}), ('B', 'gravure', {'link_previous': True})))
        self.assertEqual(L.groups(lone), [])                                # rien au-dessus que l'arrêt

    def test_an_active_member_without_toolpath_is_incomplete(self):
        import types
        from vectordrive.cam import linked_sets as L
        s = Setup(ops_of(('A', 'gravure', {}), ('B', 'gravure', {'link_previous': True})))
        tp = types.SimpleNamespace(op_id=s.operations[1].id, on=True)
        self.assertTrue(L.is_half(s.operations, [tp]))                      # A active, jamais calculée
        self.assertFalse(L.is_half(s.operations, []))                       # rien de calculé : rien à dire
        s.operations[0].enabled = s.operations[1].enabled = False
        self.assertFalse(L.is_half(s.operations, [tp]))                     # tout hors du programme

    def test_rest_gamme_and_prismatic(self):
        from vectordrive.cam import linked_sets as L
        s = Setup(ops_of(('Poche', 'poche', {'tool_id': 't1'}), ('Reste', 'poche', {'rest_previous': True}),
                         ('Perçage', 'percage', {}), ('Reste 2', 'poche', {'rest_previous': True})))
        self.assertEqual(L.groups(s), [[0, 1, 3]])                          # les poches, pas le perçage
        self.assertEqual(L.attached(s, 1), 'reste')
        g = Setup(ops_of(('Ébauche', 'poche', {'tool_id': 't1'}),
                         ('Reprise', 'reste', {'tool_id': 't2', 'ref_tool_id': 't1', 'gamme_rule': 885})))
        self.assertEqual(L.attached(g, 1), 'gamme')
        self.assertEqual(L.groups(g), [[0, 1]])
        p = Setup(ops_of(('Lettres', 'prismatique', {}), ('Lettres fines', 'prismatique', {'prism_rest': True})))
        self.assertEqual(L.attached(p, 1), 'prisme')

    def test_a_model_or_the_same_tool_does_not_link(self):
        from vectordrive.cam import linked_sets as L
        s = Setup(ops_of(('A', 'gravure', {'tool_id': 't1'}), ('B', 'gravure', {'tool_id': 't1'}),
                         ('C', 'detourage', {'tool_id': 't1'})))
        self.assertEqual(L.groups(s), [])

    def test_half_active(self):
        import types
        from vectordrive.cam import linked_sets as L
        s = Setup(ops_of(('A', 'gravure', {}), ('B', 'gravure', {'link_previous': True})))
        self.assertEqual(L.half_active(s), [])
        s.operations[0].enabled = False
        half = L.half_active(s)
        self.assertEqual([[o.name for o in g] for g in half], [['A', 'B']])
        self.assertIn('« A », « B »', L.half_text(half[0]))
        s.operations[0].enabled = True
        tp = types.SimpleNamespace(op_id=s.operations[1].id, on=False)
        self.assertEqual(L.member_state(s.operations[1], [tp]), 'off')      # ses parcours tous à l'arrêt
        self.assertEqual(len(L.half_active(s, [tp])), 1)
        s.operations[0].enabled = False
        self.assertEqual(L.half_active(s, [tp]), [])                        # tout l'ensemble hors du programme


# --- le panneau FAO ------------------------------------------------------------------------------------------------
class Base(unittest.TestCase):
    """Une fenêtre montrée, quatre formes, quatre gravures : « Ébauche » et « Finition » (liée au parcours précédent)
    forment un ensemble ; « Repère » et « Marquage » sont seules. Le post d'essai écrit le nom des parcours."""

    def setUp(self):
        from vectordrive.cam import model
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui.main_window import MainWindow
        self.posts = _posts.registered('essai', named)
        self.posts.__enter__()
        self.addCleanup(self.posts.__exit__, None, None, None)
        self.w = MainWindow()
        self.w.resize(1400, 900)
        self.w.show()
        app.processEvents()
        self.addCleanup(self.close)
        self.p = self.w.cam_panel
        self.addCleanup(self.w.settings.remove, self.p.LAST_KEY)
        doc = self.w.canvas.doc
        shapes = []
        for r in ((0, 0, 20, 14), (22, 0, 12, 8), (0, 30, 10, 10), (30, 30, 8, 8)):   # finition : près (09/12)
            sh = Shape(path=geom.Path([geom.rect(*r)]), tool=0)
            doc.add(sh)
            shapes.append(sh)
        s = self.p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.post = 'essai'
        s.operations = [model.Operation(name=n, kind='gravure', tool_id=tool.id, items=[sh.id], depth=0.2)
                        for n, sh in zip(NAMES, shapes)]
        s.operations[1].link_previous = True
        self.p._fill_posts()
        self.p.save(s)

    def close(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def program(self) -> str:
        return ''.join(text for _n, text in self.p.program_preview()['files'])

    def written(self) -> list:
        text = self.program()
        return [n for n in NAMES if f'({n})' in text]

    def enabled(self) -> list:
        return [o.enabled for o in self.p.setup().operations]

    def click_power(self, r):
        t = self.p.ops
        d = t.itemDelegateForColumn(0)
        idx = t.model().index(r, 0)
        opt = option(t, idx)
        self.assertTrue(d.editorEvent(release(t, d.check_rect(opt, idx).center()), t.model(), opt, idx))


class Computed(Base):

    def setUp(self):
        super().setUp()
        self.p.compute()
        self.assertEqual([tp.name for tp in self.p.toolpaths], list(NAMES))
        self.assertEqual(self.written(), list(NAMES))


class MultiBar(Computed):

    def test_shown_for_several_lines_only(self):
        p = self.p
        self.assertEqual(p.ops.selectionMode(), p.ops.SelectionMode.ExtendedSelection)
        p._select_row(p.ops, 2)
        app.processEvents()
        self.assertFalse(p.multi_bar.isVisibleTo(p), 'une ligne : pas de barre')
        p._reselect([2, 3])
        app.processEvents()
        self.assertTrue(p.multi_bar.isVisibleTo(p), 'avant : rien pour plusieurs lignes à la fois')
        self.assertEqual(p.multi_label.text(), '2 lignes choisies :')
        self.assertIn('dans le programme', p.multi_power.toolTip())
        self.assertIn('affichés', p.multi_eye.toolTip())

    def test_the_power_button_switches_them_all(self):
        p = self.p
        p._reselect([2, 3])
        self.assertTrue(p.rows_power([2, 3]))
        self.assertFalse(p.switch_chosen())                                 # toutes en marche : toutes à l'arrêt
        self.assertEqual(self.enabled(), [True, True, False, False])
        self.assertEqual(self.written(), ['Ébauche', 'Finition'])
        self.assertEqual(p._chosen_rows(), [2, 3])                          # la sélection gardée
        self.assertIs(p.rows_power([2, 3]), False)
        self.assertIn('Aucune des 2 lignes', p.multi_power.toolTip())
        self.assertTrue(p.switch_chosen())
        self.assertEqual(self.written(), list(NAMES))

    def test_mixed_state(self):
        p = self.p
        self.click_power(3)                                                 # « Marquage » seule à l'arrêt
        self.assertEqual(self.enabled(), [True, True, True, False])
        p._reselect([2, 3])
        app.processEvents()
        self.assertIsNone(p.rows_power([2, 3]))                             # en partie : orangé
        self.assertIn('en partie', p.multi_power.toolTip())
        self.assertTrue(p.switch_chosen())                                  # un clic : toutes en marche
        self.assertEqual(self.enabled(), [True, True, True, True])

    def test_the_eye_shows_or_hides_them_all_on_screen_only(self):
        p = self.p
        p._reselect([0, 2])
        self.assertFalse(p.eye_chosen())
        self.assertEqual([tp.shown for tp in p.toolpaths], [False, True, False, True])   # l'œil reste individuel
        self.assertEqual(self.written(), list(NAMES))                       # le programme n'y est pour rien
        self.assertIs(p.rows_eye([0, 2]), False)
        p.toggle_op_paths(0, True)
        self.assertIsNone(p.rows_eye([0, 2]))
        self.assertIn('en partie', p.multi_eye.toolTip())
        self.assertTrue(p.eye_chosen())
        self.assertEqual([tp.shown for tp in p.toolpaths], [True, True, True, True])

    def test_a_click_on_one_of_the_chosen_lines(self):
        p = self.p
        p._reselect([2, 3])
        self.click_power(3)                                                 # son bouton : les deux lignes
        self.assertEqual(self.enabled(), [True, True, False, False], 'avant : la ligne cliquée seule')
        app.processEvents()
        self.assertEqual(p._chosen_rows(), [2, 3])

    def test_a_click_on_the_eye_of_one_of_the_chosen_lines(self):
        p = self.p
        p._reselect([2, 3])
        p._note_pressed()                                                   # l'appui : deux lignes choisies
        p._select_row(p.ops, 3)                                             # le relâché la ramène à la sienne
        p._eye_clicked(3, p.EYE_COL)
        self.assertEqual([tp.shown for tp in p.toolpaths], [True, True, False, False])
        self.assertEqual(p._chosen_rows(), [2, 3])
        p._select_row(p.ops, 2)
        p._note_pressed()
        p._eye_clicked(2, p.EYE_COL)                                        # une seule : elle seule
        self.assertEqual([tp.shown for tp in p.toolpaths], [True, True, True, False])

    def test_the_menu_of_several_lines(self):
        p = self.p
        p._reselect([2, 3])
        pos = p.ops.visualRect(p.ops.model().index(3, 1)).center()
        m = p.op_menu(pos, exec_menu=False)
        acts = {a.text(): a for a in m.actions()}
        self.assertEqual(p._chosen_rows(), [2, 3], 'avant : le clic droit ne gardait que sa ligne')
        self.assertFalse(acts['Dans le programme : les 2 lignes choisies'].isEnabled())
        self.assertFalse(acts['Afficher leurs parcours'].isEnabled())
        acts['Hors du programme : les 2 lignes choisies'].trigger()
        self.assertEqual(self.enabled(), [True, True, False, False])
        acts['Cacher leurs parcours'].trigger()
        self.assertEqual([tp.shown for tp in p.toolpaths], [True, True, False, False])
        m.deleteLater()
        p._reselect([1, 2])                                                 # un ensemble choisi en partie
        m = p.op_menu(p.ops.visualRect(p.ops.model().index(1, 1)).center(), exec_menu=False)
        part = [a for a in m.actions() if 'choisi qu’en partie' in a.text()]
        self.assertEqual(len(part), 1)
        self.assertFalse(part[0].isEnabled())
        m.deleteLater()

    def test_ctrl_or_shift_held_only_its_line(self):
        from unittest import mock
        p = self.p
        p._reselect([2, 3])
        for mods in (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier):
            with mock.patch.object(QApplication, 'keyboardModifiers', return_value=mods):
                self.click_power(3)                                         # on compose la sélection : sa ligne
                self.assertEqual(self.enabled(), [True, True, True, False], 'relecture : toutes les lignes')
                self.click_power(3)
                p._reselect([2, 3])
                p._note_pressed()
                p._eye_clicked(3, p.EYE_COL)
                self.assertEqual([tp.shown for tp in p.toolpaths], [True, True, True, False])
                p.toggle_op_paths(3, True)
        self.assertEqual(self.enabled(), [True, True, True, True])

    def test_one_line_keeps_its_menu(self):
        p = self.p
        p._reselect([2, 3])
        m = p.op_menu(p.ops.visualRect(p.ops.model().index(0, 1)).center(), exec_menu=False)   # hors sélection
        self.assertIn('Modifier…', [a.text() for a in m.actions()])
        self.assertEqual(p._chosen_rows(), [0])
        m.deleteLater()


class LinkedSets(Computed):

    def test_framed(self):
        from vectordrive.ui.linked_frames import COLORS
        p = self.p
        app.processEvents()
        self.assertEqual(p._op_marks, [([0, 1], False)], 'avant : aucun cadre')
        rects = p.ops_frames.rects()
        self.assertEqual(len(rects), 1)
        r, color = rects[0]
        self.assertEqual(color, COLORS[0])
        top = p.ops.visualRect(p.ops.model().index(0, 0)).top()
        bottom = p.ops.visualRect(p.ops.model().index(1, 0)).bottom()
        self.assertLessEqual(abs(r.top() - top), 2)
        self.assertLessEqual(abs(r.bottom() - bottom), 2)
        self.assertEqual(p.ops_frames.geometry(), p.ops.viewport().geometry())
        self.assertTrue(p.ops_frames.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertIn('Ensemble lié (barre de couleur', p.ops.item(0, 0).toolTip())
        self.assertIn('Ensemble lié (barre de couleur', p.ops.item(1, 0).toolTip())
        self.assertNotIn('Ensemble lié', p.ops.item(2, 0).toolTip())
        self.assertEqual(p._path_marks, [([0, 1], False)])                    # la liste des parcours aussi
        img = p.ops.grab()                                                  # peint : le violet du cadre
        x = p.ops.viewport().geometry().left() + r.left()
        y = p.ops.viewport().geometry().top() + (r.top() + r.bottom()) // 2
        c = img.toImage().pixelColor(x, y)
        self.assertGreater(c.blue(), c.green() + 40)

    def test_a_member_switches_the_whole_set(self):
        self.click_power(1)                                                 # « Finition » seule cliquée
        self.assertEqual(self.enabled(), [False, False, True, True], 'avant : la finition seule à l’arrêt')
        self.assertEqual(self.written(), ['Repère', 'Marquage'])
        self.assertIn('2 opérations mises à l’arrêt ensemble', self.p.link_note)
        self.click_power(0)
        self.assertEqual(self.enabled(), [True, True, True, True])
        self.assertEqual(self.written(), list(NAMES))

    def test_a_selection_with_part_of_a_set(self):
        p = self.p
        p._reselect([1, 2])
        self.assertFalse(p.switch_chosen())
        self.assertEqual(self.enabled(), [False, False, False, True])       # l'ébauche suit sa finition
        self.assertEqual(self.written(), ['Marquage'])
        self.assertIn('3 opérations', p.link_note)

    def test_stopped_paths_come_back_with_the_set(self):
        p = self.p
        p.set_path_on(1, False)                                             # la finition à l'arrêt (d'avant)
        self.assertEqual(p.ops.item(1, 0).checkState(), Qt.CheckState.PartiallyChecked)
        self.click_power(0)                                                 # l'ébauche, en marche : tout s'arrête
        self.assertEqual(self.enabled(), [False, False, True, True])
        self.click_power(1)                                                 # la finition : tout repart
        self.assertEqual(self.enabled(), [True, True, True, True])
        self.assertTrue(all(tp.on for tp in p.toolpaths))
        self.assertEqual(self.written(), list(NAMES))

    def test_the_power_button_of_the_toolpath_list(self):
        p = self.p
        p._path_on_clicked(p.paths.model().index(0, 0))                     # le parcours de l'ébauche
        self.assertEqual(self.enabled(), [False, False, True, True], 'avant : son parcours seul à l’arrêt')
        self.assertEqual(self.written(), ['Repère', 'Marquage'])
        p._path_on_clicked(p.paths.model().index(1, 0))                     # celui de la finition : tout repart
        self.assertEqual(self.enabled(), [True, True, True, True])
        self.assertEqual(self.written(), list(NAMES))
        p._path_on_clicked(p.paths.model().index(3, 0))                     # hors ensemble : comme avant
        self.assertFalse(p.toolpaths[3].on)
        self.assertEqual(self.enabled(), [True, True, True, True])

    def test_one_undo_step_for_the_set(self):
        w = self.w
        steps = len(w._undo)
        self.click_power(1)
        self.assertEqual(self.enabled(), [False, False, True, True])
        self.assertEqual(len(w._undo), steps + 1, 'relecture : pas de pas d’annulation')
        w.undo()                                                            # Ctrl+Z : tout l'ensemble revient
        self.assertEqual(self.enabled(), [True, True, True, True])
        self.assertEqual(self.written(), list(NAMES))

    def test_the_3d_view_list_switches_the_set(self):
        p3 = self.w._ensure_panel3d()
        lst = p3.ops_list
        lst.fill()
        fin = self.p.setup().operations[1]
        row = next(lst.tree.topLevelItem(i) for i in range(lst.tree.topLevelItemCount())
                   if lst.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == fin.id)
        row.setCheckState(0, Qt.CheckState.Unchecked)                      # la finition décochée là-bas
        self.assertEqual(self.enabled(), [False, False, True, True], 'relecture : la finition seule')
        self.assertEqual(self.written(), ['Repère', 'Marquage'])
        app.processEvents()                                                 # liste refaite : les cases suivent
        checks = [lst.tree.topLevelItem(i).checkState(0) for i in range(lst.tree.topLevelItemCount())]
        self.assertEqual(checks, [Qt.CheckState.Unchecked] * 2 + [Qt.CheckState.Checked] * 2)

    def test_the_assistant_switches_the_set(self):
        import json
        from vectordrive.agent.tools import ToolSet
        tools = ToolSet(self.w, extended=True)
        ops = self.p.setup().operations
        steps = len(self.w._undo)
        got = json.loads(tools.call('cam_edit_operation', {'id': ops[1].id, 'enabled': False})[0]['text'])
        self.assertEqual(self.enabled(), [False, False, True, True], 'relecture : la finition seule')
        self.assertEqual(got['linked_set']['switched'], [{'id': ops[0].id, 'name': 'Ébauche'}])
        self.assertEqual(len(self.w._undo), steps + 1)                      # un seul pas, celui de l'assistant
        self.assertEqual(self.written(), ['Repère', 'Marquage'])
        tools = ToolSet(self.w, extended=True)
        got = json.loads(tools.call('cam_edit_operation', {'id': ops[0].id, 'enabled': True})[0]['text'])
        self.assertEqual(self.enabled(), [True, True, True, True])
        self.assertEqual(got['linked_set']['switched'], [{'id': ops[1].id, 'name': 'Finition'}])
        self.assertEqual(self.written(), list(NAMES))
        got = json.loads(ToolSet(self.w, extended=True).call(
            'cam_edit_operation', {'id': ops[3].id, 'enabled': False})[0]['text'])
        self.assertNotIn('linked_set', got)                                 # seule : comme avant
        self.assertEqual(self.enabled(), [True, True, True, False])

    def test_the_eye_stays_individual(self):
        self.p.toggle_op_paths(1, False)
        self.assertEqual([tp.shown for tp in self.p.toolpaths], [True, False, True, True])
        self.assertEqual(self.enabled(), [True, True, True, True])
        self.assertIn('l’œil reste celui de la ligne', self.p.ops.item(1, 0).toolTip())   # dit dans sa bulle


class OldFile(Base):
    """Un dessin d'avant la règle : l'ébauche désactivée, sa finition active."""

    def setUp(self):
        super().setUp()
        s = self.p.setup()
        s.operations[0].enabled = False
        self.p.save(s)
        self.p.compute()

    def test_said_never_changed(self):
        from vectordrive.cam import preflight as PF
        p = self.p
        self.assertEqual(self.enabled(), [False, True, True, True])         # pas corrigé en silence
        self.assertEqual(self.written(), ['Finition', 'Repère', 'Marquage'])   # le programme suit les états
        self.assertIn('⚠ Ensemble lié à moitié actif : « Ébauche », « Finition »', p.info.text(),
                      'avant : rien ne le disait')
        warn = p.program_preview()['warnings']
        self.assertTrue(any('Ensemble lié à moitié actif' in w for w in warn))
        rep = PF.inspect(self.w.canvas.doc, p.setup(), p._writable(p.checked_paths()), all_paths=p.toolpaths)
        self.assertIn((PF.ATTENTION,
                       'Ensemble lié à moitié actif : « Ébauche », « Finition » — une partie seulement ira au '
                       'programme (une finition sans son ébauche, une reprise sans ce qu’elle reprend). Activez ou '
                       'désactivez tout l’ensemble.'), rep.notes)
        self.assertEqual(p._op_marks, [([0, 1], True)])                       # cadre orangé
        from vectordrive.ui.linked_frames import HALF
        self.assertEqual(p.ops_frames.rects()[0][1], HALF)

    def test_a_cancelled_recompute_says_incomplete(self):
        from unittest import mock
        p = self.p
        with mock.patch.object(p, 'compute_op', return_value=None) as calc:   # « Annuler » pendant le calcul
            self.click_power(0)
        calc.assert_called_once()
        self.assertEqual(self.enabled(), [True, True, True, True])
        self.assertIn('Calcul annulé : ensemble lié incomplet', p.link_note, 'relecture : rien ne le disait')
        self.assertIn('⚠ Ensemble lié à moitié actif : « Ébauche », « Finition »', p.info.text())
        self.assertEqual(p._op_marks, [([0, 1], True)])                       # cadre orangé

    def test_one_click_makes_it_whole(self):
        self.click_power(1)                                                 # la finition cliquée : tout à l'arrêt
        self.assertEqual(self.enabled(), [False, False, True, True])
        self.assertNotIn('Ensemble lié à moitié actif', self.p.info.text())
        self.click_power(0)
        self.assertEqual(self.enabled(), [True, True, True, True])
        self.assertEqual(self.written(), list(NAMES))


class FromScratch(Base):
    """Rien de calculé encore."""

    def test_the_assistant_computes_every_member_once(self):
        import json
        from unittest import mock
        from vectordrive.agent.tools import ToolSet
        p = self.p
        self.assertEqual(p.toolpaths, [])
        ops = p.setup().operations
        ToolSet(self.w, extended=True).call('cam_edit_operation', {'id': ops[1].id, 'enabled': False})
        self.assertEqual(self.enabled(), [False, False, True, True])
        with mock.patch.object(p, 'compute_op', wraps=p.compute_op) as calc:
            got = json.loads(ToolSet(self.w, extended=True).call(
                'cam_edit_operation', {'id': ops[1].id, 'enabled': True})[0]['text'])
        self.assertEqual(self.enabled(), [True, True, True, True])
        self.assertEqual([c.args[0].name for c in calc.call_args_list], ['Ébauche', 'Finition'],
                         '2e relecture : la finition seule calculée')
        self.assertEqual(sorted({tp.op_id for tp in p.toolpaths}), sorted([ops[0].id, ops[1].id]))
        self.assertEqual(self.written(), ['Ébauche', 'Finition'])           # l'ensemble entier au programme
        self.assertEqual(got['linked_set']['switched'], [{'id': ops[0].id, 'name': 'Ébauche'}])
        self.assertNotIn('Ensemble lié', p.info.text())

    def test_a_member_computed_empty_is_not_incomplete(self):
        import types
        from vectordrive.cam import linked_sets as L
        p = self.p
        s = p.setup()
        s.operations[1].items = ['objet-absent']                           # la finition n'a rien à usiner
        p.save(s)
        p.compute()
        fin = [tp for tp in p.toolpaths if tp.op_id == s.operations[1].id]
        self.assertEqual(len(fin), 1)
        self.assertFalse(fin[0].moves)                                      # calculée, vide : pas « jamais calculée »
        self.assertEqual(p._op_marks, [([0, 1], False)])                      # pas orangé
        self.assertNotIn('Ensemble lié', p.info.text())
        ops = s.operations[:2]
        empty = types.SimpleNamespace(op_id=ops[1].id, on=True, moves=[], cycles=[])
        full = types.SimpleNamespace(op_id=ops[0].id, on=True, moves=[1], cycles=[])
        self.assertFalse(L.is_half(ops, [full, empty]))
        self.assertTrue(L.is_half(ops, [full]))                             # jamais calculée : incomplet


class Instruction(Base):
    """« Ébauche / Arrêt / Finition ↳ / Repère / Marquage » : l'arrêt est sauté, il n'est pas de l'ensemble."""

    def setUp(self):
        super().setUp()
        from vectordrive.cam import model
        s = self.p.setup()
        s.operations.insert(1, model.Operation(name='Arrêt', kind='instruction', instruction='message',
                                               params={'message': 'Contrôle'}))
        self.p.save(s)
        self.p.compute()

    def test_the_set_jumps_over_the_stop(self):
        p = self.p
        self.assertEqual(p._op_marks, [([0, 2], False)], 'relecture : l’arrêt coupait l’ensemble')
        self.click_power(2)                                                 # la finition
        self.assertEqual(self.enabled(), [False, True, False, True, True])  # l'arrêt ne bascule pas
        self.assertEqual([n for n in self.written() if n != 'Arrêt'], ['Repère', 'Marquage'])
        self.assertNotIn('Ensemble lié', p.ops.item(1, 0).toolTip())
        self.assertIn('toutes celles dont son calcul utilise', p.ops.item(2, 0).toolTip())
        self.click_power(0)
        self.assertEqual(self.enabled(), [True] * 5)


if __name__ == '__main__':
    unittest.main()
