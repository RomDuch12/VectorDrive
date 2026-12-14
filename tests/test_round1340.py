"""Round reye2 (nuit du 12 au 13/12) — l'œil de plusieurs lignes du panneau FAO en une seule mise à jour
(`CamPanel.eyes_held`) : l'œil des lignes choisies, l'œil d'une ligne choisie parmi plusieurs, l'œil d'une opération.
Essais de comptage (combien de fois le dessin, le compte rendu, les yeux et la vue 3D sont remis à jour) et
d'équivalence (l'état final est celui de l'ancien chemin, ligne par ligne, parcours par parcours), jamais de durée."""
import contextlib
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'reye2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

N = 12                                                   # douze gravures, une par rectangle
TEN = list(range(2, 12))                                 # dix lignes choisies, dont un membre seul d'un ensemble lié


class Eyes(unittest.TestCase):
    """Une fenêtre montrée, douze rectangles, douze gravures calculées (la 2e liée à la 1re, la 7e à la 6e) : un
    parcours par opération."""

    def setUp(self):
        from vectordrive.cam import model
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.resize(1400, 900)
        self.w.show()
        app.processEvents()
        self.addCleanup(self.close)
        self.p, self.c = self.w.cam_panel, self.w.canvas
        self.addCleanup(self.w.settings.remove, self.p.LAST_KEY)
        doc = self.c.doc
        shapes = [doc.add(Shape(path=geom.Path([geom.rect((k % 4) * 14.0, (k // 4) * 12.0, 10, 8)]), tool=0))
                  for k in range(N)]
        s = self.p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.operations = [model.Operation(name=f'Gravure {k}', kind='gravure', tool_id=tool.id, items=[sh.id],
                                        depth=0.2) for k, sh in enumerate(shapes)]
        s.operations[1].link_previous = True
        s.operations[7].link_previous = True
        self.p.save(s)
        self.p.compute()
        self.assertEqual(len(self.p.toolpaths), N)
        self.assertEqual([len(self.p.op_paths(r)) for r in range(N)], [1] * N)
        self.assertGreater(len(self.p._set_rows(1)), 1, 'un ensemble lié')
        app.processEvents()

    def close(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    # --- outils ----------------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def counted(self):
        """`with self.counted() as n:` — n['dessin'], n['compte rendu'], n['yeux'] : les remises à jour faites."""
        p, c = self.p, self.c
        with mock.patch.object(c, 'set_toolpaths', wraps=c.set_toolpaths) as draw, \
                mock.patch.object(p, '_report', wraps=p._report) as report, \
                mock.patch.object(p, '_sync_eyes', wraps=p._sync_eyes) as eyes:
            n: dict = {}
            yield n
            n.update({'dessin': draw.call_count, 'compte rendu': report.call_count, 'yeux': eyes.call_count})

    def state(self) -> dict:
        """Tout ce que l'œil change à l'écran : l'œil et le bouton de chaque ligne (donnée, bulle), la case de chaque
        parcours, marche/arrêt, les parcours du canevas avec leur couleur, les lignes sous Trajectoires, le compte
        rendu, la barre des lignes choisies."""
        p, role = self.p, Qt.ItemDataRole.UserRole
        out = {'yeux': [(p.ops.item(r, p.EYE_COL).data(role), p.ops.item(r, p.EYE_COL).toolTip())
                        for r in range(p.ops.rowCount())],
               'boutons': [p.ops.item(r, 0).checkState() for r in range(p.ops.rowCount())],
               'cases': [p.paths.item(i).checkState() == Qt.CheckState.Checked for i in range(p.paths.count())],
               'montrés': [bool(tp.shown) for tp in p.toolpaths],
               'marche': [bool(getattr(tp, 'on', True)) for tp in p.toolpaths],
               'canevas': [(id(tp), col) for tp, col in self.c.toolpaths],
               'compte rendu': p.info.text(),
               'barre': (p.multi_bar.isVisibleTo(p), p.multi_label.text())}
        lp = getattr(self.w, 'layers_panel', None)
        row = lp.traj_row() if lp is not None else None
        out['trajectoires'] = [row.child(k).checkState(lp.COL_VIS) for k in range(row.childCount())] \
            if row is not None else None
        return out

    def old_way(self, rows, on) -> None:
        """L'ancien chemin (round 1337), mot pour mot : ligne par ligne, parcours par parcours, chacun remis à jour."""
        p = self.p
        for r in rows:
            for i in p.op_paths(r):
                p.set_path_shown(i, bool(on))
            p._sync_eyes()
        p._sync_multi()

    def reference(self, rows, on) -> dict:
        """L'état que l'ancien chemin donne depuis l'état présent, qui est ensuite rendu tel quel."""
        p = self.p
        before, shown = self.state(), [bool(tp.shown) for tp in p.toolpaths]
        self.old_way(rows, on)
        want = self.state()
        for i, v in enumerate(shown):
            p.set_path_shown(i, v)
        p._sync_eyes()
        p._sync_multi()
        self.assertEqual(self.state(), before, 'état de départ rendu')
        return want

    # --- essais ----------------------------------------------------------------------------------------------
    def test_ten_chosen_rows_hidden_in_one_update(self):
        p = self.p
        p._reselect(TEN)
        want = self.reference(TEN, False)
        with self.counted() as n:
            self.assertIs(p.eye_chosen(), False)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1}, 'avant : 10, 10 et 20')
        self.assertEqual(self.state(), want)
        self.assertEqual([tp.shown for tp in p.toolpaths], [True, True] + [False] * 10)

    def test_ten_chosen_rows_shown_again_in_one_update(self):
        p = self.p
        p._reselect(TEN)
        self.old_way(TEN, False)
        want = self.reference(TEN, True)
        with self.counted() as n:
            self.assertIs(p.eye_chosen(), True)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1})
        self.assertEqual(self.state(), want)
        self.assertTrue(all(tp.shown for tp in p.toolpaths))

    def test_some_rows_already_hidden(self):
        """En partie cachées : « montrer » ne change que celles qui étaient cachées, une remise à jour quand même."""
        p = self.p
        p._reselect(TEN)
        self.old_way([3, 5, 9], False)
        want = self.reference(TEN, True)
        with self.counted() as n:
            self.assertIs(p.eye_chosen(True), True)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1})
        self.assertEqual(self.state(), want)

    def test_eye_of_one_chosen_row_takes_them_all_in_one_update(self):
        p = self.p
        p._reselect(TEN)
        want = self.reference(TEN, False)
        p._pressed_rows = list(TEN)                       # l'appui de la souris a noté les lignes choisies
        p._reselect([4])                                  # le clic les a ramenées à sa ligne
        with self.counted() as n:
            p._eye_clicked(4, p.EYE_COL)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1}, 'avant : 10, 10 et 20')
        self.assertEqual(p._chosen_rows(), TEN, 'les lignes de nouveau choisies')
        self.assertEqual(self.state(), want)

    def test_linked_set_eye_per_line_power_whole(self):
        """Un membre seul d'un ensemble lié choisi : son œil seul (voir une finition seule ne change rien au
        programme), comme avant ; le bouton marche/arrêt, lui, bascule toujours l'ensemble entier."""
        p = self.p
        rows = [1, 4, 6]                                  # 1 : lié à 0 ; 6 : 7 lui est lié
        p._reselect(rows)
        want = self.reference(rows, False)
        with self.counted() as n:
            self.assertIs(p.eye_chosen(), False)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1})
        self.assertEqual(self.state(), want)
        self.assertEqual([tp.shown for tp in p.toolpaths][:8], [True, False, True, True, False, True, False, True])
        self.assertTrue(all(getattr(tp, 'on', True) for tp in p.toolpaths), 'l’œil ne touche pas au programme')
        whole = set(p._set_rows(1))
        self.assertTrue({0, 1} <= whole)
        p._reselect([1])
        self.assertIs(p.switch_chosen(), False)
        self.assertEqual([o.enabled for o in p.setup().operations], [k not in whole for k in range(N)],
                         'marche/arrêt : l’ensemble entier')
        self.assertEqual([tp.shown for tp in p.toolpaths][:3], [True, False, True], 'les yeux, eux, inchangés')

    def test_one_eye_one_update(self):
        """L'œil d'une seule ligne : les yeux des opérations remis à jour une fois (avant : deux)."""
        p = self.p
        want = self.reference([5], False)
        p._pressed_rows = []
        with self.counted() as n:
            p._eye_clicked(5, p.EYE_COL)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1}, 'avant : 1, 1 et 2')
        self.assertEqual(self.state(), want)
        # la case d'un parcours cochée seule (liste des parcours, calque Trajectoires) : tout suit tout de suite
        with self.counted() as n:
            p.set_path_shown(8, False)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1})
        self.assertFalse(p.toolpaths[8].shown)
        self.assertNotIn(id(p.toolpaths[8]), [k for k, _c in self.state()['canevas']])
        self.assertIs(p.ops.item(8, p.EYE_COL).data(Qt.ItemDataRole.UserRole), False)

    def test_nested_holds_update_at_the_last_exit(self):
        p = self.p
        with self.counted() as n:
            with p.eyes_held():
                p.toggle_op_paths(0, False)
                with p.eyes_held():
                    p.toggle_op_paths(3, False)
                self.assertEqual(self.c.set_toolpaths.call_count, 0, 'rien avant la dernière sortie')
                self.assertTrue(p.toolpaths[0].shown is False and p.toolpaths[3].shown is False)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1})
        self.assertEqual(p._eye_hold, 0)
        shown = [id(tp) for tp in p.toolpaths if tp.shown]
        self.assertEqual([id(tp) for tp, _c in self.c.toolpaths], shown)

    def test_hold_with_nothing_changed(self):
        """Tenus sans rien changer : rien refait ; avec `sync` : les yeux seuls, comme l'ancien `toggle_op_paths`."""
        p = self.p
        with self.counted() as n:
            with p.eyes_held():
                pass
        self.assertEqual(n, {'dessin': 0, 'compte rendu': 0, 'yeux': 0})
        with self.counted() as n:
            self.assertIs(p.toggle_op_paths(2, True), True)    # déjà montré : aucune case ne change
        self.assertEqual(n, {'dessin': 0, 'compte rendu': 0, 'yeux': 1})

    def test_update_done_even_after_an_error(self):
        """Une erreur au milieu : la mise à jour est faite quand même (`finally`), l'erreur n'est pas cachée, et
        l'œil suivant remet tout à jour tout de suite."""
        p = self.p
        p._reselect(TEN)
        real, calls = p.set_path_shown, []

        def boom(i, on):
            calls.append(i)
            if len(calls) == 3:
                raise RuntimeError('panne d’essai')
            real(i, on)
        with mock.patch.object(p, 'set_path_shown', boom), self.counted() as n:
            with self.assertRaises(RuntimeError):
                p.eye_chosen(False)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1})
        self.assertEqual(getattr(p, '_eye_hold', None), 0, 'plus rien de tenu')
        self.assertEqual([tp.shown for tp in p.toolpaths][:5], [True, True, False, False, True])
        self.assertEqual([id(tp) for tp, _c in self.c.toolpaths], [id(tp) for tp in p.toolpaths if tp.shown])
        with self.counted() as n:
            p.set_path_shown(0, False)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1})

    def test_eyes_failing_at_the_exit_drawing_follows(self):
        """Les yeux des opérations en échec à la sortie : le dessin et le compte rendu suivent quand même, et l'erreur
        des yeux remonte telle quelle."""
        p = self.p
        p._reselect(TEN)
        with mock.patch.object(p, '_sync_eyes', side_effect=RuntimeError('yeux en panne')), \
                mock.patch.object(self.c, 'set_toolpaths', wraps=self.c.set_toolpaths) as draw, \
                mock.patch.object(p, '_report', wraps=p._report) as report:
            with self.assertRaisesRegex(RuntimeError, 'yeux en panne'):
                p.eye_chosen(False)
        self.assertEqual((draw.call_count, report.call_count), (1, 1))
        self.assertEqual(p._eye_hold, 0)
        self.assertEqual([id(tp) for tp, _c in self.c.toolpaths], [id(tp) for tp in p.toolpaths if tp.shown])
        self.assertEqual([tp.shown for tp in p.toolpaths], [True, True] + [False] * 10)

    def test_operation_with_several_paths_and_a_loose_row(self):
        """L'opération 0 a trois parcours ; un parcours sans opération (programme relu) fait une ligne de plus. Choisis
        avec d'autres lignes : une mise à jour, l'état de l'ancien chemin (scénario de la relecture, cmp_oeil.py)."""
        import copy
        p = self.p
        tps = list(p.toolpaths)

        def bare(tp):
            t = copy.deepcopy(tp)
            for a in ('shown', 'on'):
                if hasattr(t, a):
                    delattr(t, a)
            return t
        loose = bare(tps[3])
        loose.op_id, loose.name = None, 'relu'
        p.display([tps[0], bare(tps[0]), bare(tps[0])] + tps[1:] + [loose])
        app.processEvents()
        self.assertEqual(p.op_paths(0), [0, 1, 2])
        self.assertEqual(p.ops.rowCount(), N + 1)
        self.assertEqual(p.op_paths(N), [len(p.toolpaths) - 1], 'la ligne sans opération')
        rows = [0, 2, 5, N]
        p._reselect(rows)
        want = self.reference(rows, False)
        with self.counted() as n:
            self.assertIs(p.eye_chosen(), False)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1}, 'avant : 6, 6 et 10')
        self.assertEqual(self.state(), want)
        self.assertFalse(any(p.toolpaths[i].shown for r in rows for i in p.op_paths(r)))
        # l'œil d'une des lignes choisies (l'opération à trois parcours) : toutes remontrées
        want = self.reference(rows, True)
        p._pressed_rows = list(rows)
        p._reselect([0])
        with self.counted() as n:
            p._eye_clicked(0, p.EYE_COL)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1})
        self.assertEqual(p._chosen_rows(), rows)
        self.assertEqual(self.state(), want)
        self.assertTrue(all(tp.shown for tp in p.toolpaths))
        # l'œil de cette seule opération : ses trois parcours, une mise à jour
        want = self.reference([0], False)
        p._pressed_rows = []
        with self.counted() as n:
            self.assertIs(p.toggle_op_paths(0), False)
        self.assertEqual(n, {'dessin': 1, 'compte rendu': 1, 'yeux': 1}, 'avant : 3, 3 et 4')
        self.assertEqual(self.state(), want)

    def test_3d_view_follows_once(self):
        """La vue 3D (remplacée ici : elle ne s'affiche pas hors écran) suit une fois, avec tous les parcours
        montrés ; si elle ne peut pas suivre seule, elle est refaite après une pause, une fois."""
        p = self.p
        p._reselect(TEN)
        p3 = mock.MagicMock()
        p3.eye_changed.return_value = True
        with mock.patch.object(self.w, 'panel3d', p3), mock.patch.object(p, '_schedule_3d') as later:
            self.assertIs(p.eye_chosen(), False)
            self.assertEqual(p3.eye_changed.call_count, 1, 'avant : une fois par parcours (10)')
            self.assertEqual(later.call_count, 0)
            p3.eye_changed.return_value = False
            self.assertIs(p.eye_chosen(), True)
            self.assertEqual(p3.eye_changed.call_count, 2)
            self.assertEqual(later.call_count, 1)


if __name__ == '__main__':
    unittest.main()
