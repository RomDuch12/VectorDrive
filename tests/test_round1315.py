"""Round rpt2 (campagne du 09/12 : « invest debug improve ») — Mode Point, invariants des opérations sur les points :
1. congé / chanfrein (`geom.corner_contour`) : les courbes du contour restent des courbes (l'arc d'un congé déjà posé
   ne devient plus un chanfrein) ; une droite de longueur nulle ne lève plus ZeroDivisionError ;
2. les points choisis ne survivent pas à un tracé changé hors de l'outil (Inverser le sens, Ouvrir, Défaire puis
   forme re-choisie, Transformer en segment, Ajouter un point, Point de départ) ;
3. un clic qui choisit un point ne pose pas de pas d'annulation et ne vide pas Refaire ;
4. Couper, congé, Point de départ, Simplifier sans effet : aucun pas d'annulation vide ;
5. un banc : suites aléatoires à graine fixe d'opérations, invariants après chacune."""
import math
import os
import random
import sys
import tempfile
import traceback
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpt2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from vectordrive.core import geom, nodes as N  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.core.geom import Conic, Contour, Cubic, Line  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests                                                # importé pour l'isolement seulement


def blob() -> Contour:
    """Fermé, quatre cubiques."""
    return Contour([Cubic((0, 0), (5, -4), (15, -4), (20, 0)), Cubic((20, 0), (26, 5), (26, 10), (20, 15)),
                    Cubic((20, 15), (15, 19), (5, 19), (0, 15)), Cubic((0, 15), (-6, 10), (-6, 5), (0, 0))], True)


def mixed() -> Contour:
    """Fermé : deux droites, une cubique, un arc."""
    return Contour([Line((0, 0), (20, 0)), Line((20, 0), (20, 10)), Cubic((20, 10), (20, 20), (0, 20), (0, 10)),
                    Conic((0, 10), (-5, 5), (0, 0), 0.7)], True)


def mouse(kind, sp, mods=Qt.KeyboardModifier.NoModifier):
    return QMouseEvent(kind, sp, sp, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, mods)


def key(k, mods=Qt.KeyboardModifier.NoModifier):
    return QKeyEvent(QEvent.Type.KeyPress, k, mods)


# --- 1. congés et chanfreins ----------------------------------------------------------------------------------------
class Corners(unittest.TestCase):

    def test_fillet_keeps_the_curves_of_the_contour(self):
        c = mixed()
        out = geom.corner_contour(c, 2.0, 'fillet', {0})
        self.assertIn(c.segments[2], out.segments, 'avant : la cubique devenait une droite')
        self.assertIn(c.segments[3], out.segments, 'avant : l’arc devenait une droite')
        self.assertEqual([type(s) for s in out.segments], [Line, Conic, Line, Cubic, Conic])
        # un deuxième congé garde l'arc du premier
        r = geom.corner_contour(geom.rect(0, 0, 30, 20), 3.0, 'fillet', {0})
        arc = next(s for s in r.segments if isinstance(s, Conic))
        r2 = geom.corner_contour(r, 3.0, 'fillet', {2})
        self.assertIn(arc, r2.segments, 'avant : l’arc du premier congé devenait un chanfrein')
        self.assertEqual(sum(isinstance(s, Conic) for s in r2.segments), 2)
        ch = geom.corner_contour(r, 3.0, 'chamfer', {2})
        self.assertIn(arc, ch.segments)

    def test_zero_length_line_is_not_a_corner(self):
        z = Contour([Line((0, 0), (10, 0)), Line((10, 0), (10, 0)), Line((10, 0), (10, 10)), Line((10, 10), (0, 10))],
                    False)
        out = geom.corner_contour(z, 2.0, 'fillet')      # avant : ZeroDivisionError
        self.assertEqual(sum(isinstance(s, Conic) for s in out.segments), 1, 'le vrai coin est arrondi')
        self.assertTrue(all(math.isfinite(v) for s in out.segments for q in s.controls() for v in q))
        self.assertEqual(geom.corner_contour(z, 2.0, 'chamfer', {0}).segments, z.segments)


# --- fenêtre d'essai ------------------------------------------------------------------------------------------------
class Win(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.c = self.w.canvas

    def tearDown(self):
        self.w.modified = False
        self.w.close()

    def put(self, *contours) -> Shape:
        sh = Shape(path=geom.Path(list(contours)))
        self.c.doc.add(sh)
        self.c.select([sh])
        self.w.set_tool('node')
        return sh

    @property
    def t(self):
        return self.c.tool_obj

    def pick(self, sel=(), hsel=()):
        self.t.shape()                                   # (comme à l'écran : l'outil a vu la forme avant le choix)
        self.t.sel, self.t.hsel = set(sel), set(hsel)
        self.c.selectionChanged.emit()

    def shape(self) -> Shape:
        return next(it for it in self.c.doc.iter_leaves() if isinstance(it, Shape))

    def click(self, p, q=None):
        sp = self.c.to_screen(*p)
        self.t.press(sp, p, mouse(QEvent.Type.MouseButtonPress, sp))
        if q is not None:
            sq = self.c.to_screen(*q)
            self.t.move(sq, q, mouse(QEvent.Type.MouseMove, sq))
            sp, p = sq, q
        self.t.release(sp, p, mouse(QEvent.Type.MouseButtonRelease, sp))


# --- 2. les points choisis et le tracé changé hors de l'outil ---------------------------------------------------------
class ChosenPoints(Win):

    def test_reverse_forgets_the_chosen_points(self):
        c = Contour(list(blob().segments[:3]), False)
        self.put(c)
        self.pick({(0, 0)})                              # le départ
        self.w.reverse_contours()
        after = self.shape().path
        self.assertIsNotNone(self.t.shape())
        self.assertEqual((self.t.sel, self.t.hsel), (set(), set()), 'avant : (0, 0) restait — devenu l’autre bout')
        self.t.key(key(Qt.Key.Key_Delete))
        self.assertEqual(self.shape().path, after, 'avant : Suppr retirait un point jamais choisi')

    def test_open_forgets_the_chosen_points(self):
        self.put(geom.rect(0, 0, 30, 20))
        self.pick({(0, 3)})
        self.w.open_contours()
        self.assertFalse(self.shape().path.contours[0].closed)
        self.assertEqual(self.t.sel, set(), 'avant : (0, 3) restait — un autre point du contour ouvert')

    def test_undo_then_shape_picked_again(self):
        self.put(blob())
        self.pick(hsel={(0, 1, 1)})
        self.t.key(key(Qt.Key.Key_Right))                # la poignée avance d'un pas
        self.w.undo()
        self.assertIsNone(self.t.shape())
        self.c.select([self.shape()])                    # l'utilisateur re-choisit la forme
        self.assertIsNotNone(self.t.shape())
        self.assertEqual(self.t.hsel, set(), 'avant : la poignée restait choisie sans avoir été re-cliquée')

    def test_portion_then_line_does_not_crash(self):
        self.put(blob())
        self.pick({(0, 0), (0, 2)}, {(0, 3, 1)})
        self.w.node_portion('segment')
        self.assertEqual(len(self.shape().path.contours[0].segments), 3)
        with mock.patch.object(QMessageBox, 'information', return_value=0) as box:
            self.w.node_edit('node_line')                # avant : IndexError (poignée d'un segment qui n'existe plus)
        self.assertEqual((self.t.sel, self.t.hsel), (set(), set()))
        self.assertTrue(box.called)
        # les mêmes points, déplacés : ils restent choisis
        self.pick({(0, 0), (0, 1)})
        self.w.node_edit('node_align_h')
        self.assertEqual(self.t.sel, {(0, 0), (0, 1)})

    def test_added_point_forgets_the_handles(self):
        self.put(blob())
        self.pick(hsel={(0, 1, 1), (0, 3, 2)})
        self.t.mark = (0, 0, 0.5)
        self.assertTrue(self.w.node_add())
        self.assertEqual(self.t.sel, {(0, 0)})
        self.assertEqual(self.t.hsel, set(), 'avant : les indices restaient — les poignées d’autres segments')

    def test_start_point_forgets_the_handles_and_no_empty_step(self):
        self.put(blob())
        self.pick({(0, 1)}, {(0, 2, 1)})
        self.w.node_start()
        self.assertEqual(self.t.sel, {(0, 3)})
        self.assertEqual(self.t.hsel, set(), 'avant : (0, 2, 1) restait — la poignée d’un autre segment')
        steps = len(self.w._undo)
        self.w.node_start()                              # déjà le départ
        self.assertEqual(len(self.w._undo), steps, 'avant : un pas d’annulation vide')
        self.assertEqual(self.t.sel, {(0, 3)})


# --- 3. et 4. pas d'annulation ----------------------------------------------------------------------------------------
class UndoSteps(Win):

    def test_click_on_a_point_is_not_an_undo_step(self):
        self.put(geom.rect(0, 0, 30, 20))
        self.pick({(0, 0)})
        self.t.key(key(Qt.Key.Key_Right))
        self.w.undo()
        self.assertEqual((len(self.w._undo), len(self.w._redo)), (0, 1))
        self.c.select([self.shape()])
        before = self.shape().path
        self.click((30, 20))                             # choisir un point : rien ne change
        self.assertEqual(self.t.sel, {(0, 1)})
        self.assertEqual((len(self.w._undo), len(self.w._redo)), (0, 1), 'avant : un pas vide, Refaire perdu')
        self.click((30, 20), (33, 22))                   # le glisser : un seul pas
        self.assertEqual(len(self.w._undo), 1)
        self.assertEqual(N.node_point(self.shape().path.contours[0], 1), (33, 22))
        self.w.undo()
        self.assertEqual(self.shape().path, before)

    def test_break_at_an_open_end_is_not_an_undo_step(self):
        self.put(geom.polyline([(0, 0), (10, 0), (15, 8)]))
        self.pick({(0, 0)})
        self.w.node_break()
        self.assertEqual(len(self.w._undo), 0, 'avant : un pas d’annulation vide')
        self.pick({(0, 1)})
        self.w.node_break()
        self.assertEqual((len(self.w._undo), len(self.shape().path.contours)), (1, 2))

    def test_corner_without_corner_is_not_an_undo_step(self):
        from vectordrive.ui import dialogs
        self.put(blob())
        self.pick({(0, 0)})
        self.addCleanup(self.w.settings.remove, 'coins/fillet')
        with mock.patch.object(dialogs.CornerDialog, 'exec', lambda d: 1), \
                mock.patch.object(dialogs.CornerDialog, 'value', lambda d: 2.0):
            self.w.corner_dialog('fillet')               # aucun coin entre deux droites
        self.assertEqual(len(self.w._undo), 0, 'avant : un pas d’annulation vide')

    def test_simplify_nothing_is_not_an_undo_step(self):
        self.put(geom.polyline([(0, 0), (10, 0), (15, 8), (25, 8), (30, 0)]))
        before = self.shape().path
        self.assertTrue(self.w.simplify_curves())
        self.assertEqual(self.shape().path, before)
        self.assertEqual(len(self.w._undo), 0, 'avant : un pas d’annulation vide')


# --- 5. le banc -------------------------------------------------------------------------------------------------------
def snap(doc):
    return tuple((it.id, tuple((c.closed, tuple(c.segments)) for c in it.path.contours),
                  repr(sorted((it.extra or {}).items())))
                 for it in doc.iter_leaves() if isinstance(it, Shape))


def faults(tool) -> list:
    """Géométrie et points choisis de la forme active : ce qui ne va pas."""
    sh = tool.shape()
    if sh is None:
        return []
    out = []
    cs = sh.path.contours
    for ci, c in enumerate(cs):
        segs = list(c.segments)
        if not segs:
            out.append(f'contour {ci} vide')
        if not all(math.isfinite(v) for s in segs for q in s.controls() for v in q):
            out.append(f'contour {ci} : nan ou inf')
        if any(geom.dist(a.end, b.start) > 1e-9 for a, b in zip(segs, segs[1:])):
            out.append(f'contour {ci} : segments qui ne se suivent pas')
        if c.closed and segs and geom.dist(segs[-1].end, segs[0].start) > 1e-9:
            out.append(f'contour {ci} fermé : écart de fermeture')
    for ci, k in tool.sel:
        if not (0 <= ci < len(cs) and 0 <= k < N.node_count(cs[ci])):
            out.append(f'point choisi hors bornes {(ci, k)}')
    for ci, si, w in tool.hsel:
        if not (0 <= ci < len(cs) and (si, w) in {(s, ww) for s, ww, _h in N.handles(cs[ci])}):
            out.append(f'poignée choisie inexistante {(ci, si, w)}')
    return out


class Bench(Win):
    """Suites aléatoires à graine fixe des opérations du Mode Point ; après chacune : aucune exception, géométrie
    valide, points choisis valides, un pas d'annulation par modification (aucun sans modification), Défaire et
    Refaire exacts."""
    QUIET = {'ouvrir', 'fermer', 'inverser'}             # commandes générales : un pas même sans effet (non corrigé)

    def some(self, rng, count=None, same=False):
        sh = self.t.shape()
        ns = [(ci, k) for ci, c in enumerate(sh.path.contours) for k in range(N.node_count(c))]
        hs = [(ci, si, w) for ci, c in enumerate(sh.path.contours) for si, w, _h in N.handles(c)]
        if same:
            ci = rng.choice(ns)[0]
            ns, hs = [x for x in ns if x[0] == ci], [x for x in hs if x[0] == ci]
        sel = set(rng.sample(ns, min(len(ns), count or rng.choice((1, 1, 2, 3, len(ns))))))
        hsel = set(rng.sample(hs, min(len(hs), rng.choice((0, 1, 2, len(hs))))))
        self.t.sel, self.t.hsel = sel, hsel
        self.t.first_node = min(sel)
        self.c.selectionChanged.emit()
        return sorted(sel)

    def ops(self) -> dict:
        w = self.w

        def glisser(rng):
            ci, k = self.some(rng)[0]
            p = N.node_point(self.t.shape().path.contours[ci], k)
            self.click(p, (p[0] + rng.choice((-3, 2)), p[1] + rng.choice((-2, 3))))

        def inserer(rng):
            self.some(rng)
            cs = self.t.shape().path.contours
            ci = rng.randrange(len(cs))
            self.t.mark = (ci, rng.randrange(len(cs[ci].segments)), 0.5)
            w.node_add()

        def attributs(rng):
            ci, k = self.some(rng)[0]
            p = N.node_point(self.t.shape().path.contours[ci], k)
            ox, oy = self.c.origin
            w.point_attrs(('node', ci, k), p[0] - ox + 1.5, p[1] - oy, rng.random() < 0.6)

        def edit(kind):
            return lambda rng: (self.some(rng), w.node_edit(kind))

        def portion(kind):
            return lambda rng: (self.some(rng, count=2, same=True), w.node_portion(kind))
        return {'glisser': glisser, 'inserer': inserer, 'attributs': attributs,
                'fleche': lambda rng: (self.some(rng), self.t.key(key(rng.choice((Qt.Key.Key_Left, Qt.Key.Key_Up))))),
                'suivant': lambda rng: self.t.key(key(Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)),
                'supprimer': lambda rng: (self.some(rng), w.node_delete()),
                'couper': lambda rng: (self.some(rng), w.node_break()),
                'droite': edit('node_line'), 'courbe': edit('node_curve'), 'lisse': edit('node_smooth'),
                'symetrique': edit('node_symmetric'), 'aligner_h': edit('node_align_h'),
                'moyenne': edit('node_average'),
                'hors_courbe': lambda rng: (self.some(rng), w.node_attr('off')),
                'en_courbe': lambda rng: (self.some(rng), w.node_attr('on')),
                'depart': lambda rng: (self.some(rng, count=1), w.node_start()),
                'affiner': lambda rng: (self.some(rng), w.refine_curves()),
                'segment': portion('segment'), 'arc': portion('arc'), 'angle': portion('angle'),
                'inverser': lambda rng: (self.some(rng), w.reverse_contours()),
                'ouvrir': lambda rng: (self.some(rng), w.open_contours()),
                'fermer': lambda rng: (self.some(rng), w.close_contours()),
                'defaire': lambda rng: w.undo(), 'refaire': lambda rng: w.redo()}

    def again(self):
        """Comme l'utilisateur après Défaire ou Refaire : la forme re-choisie."""
        if self.t.shape() is None:
            self.c.select([self.shape()])
        return self.t.shape()

    def run_sequence(self, contours, seed: int, steps: int = 30) -> list:
        self.put(*contours)
        ops = self.ops()
        names = sorted(ops)
        rng = random.Random(seed)
        found, hooked = [], []
        hook, sys.excepthook = sys.excepthook, lambda tp, v, tb: hooked.append(f'{tp.__name__}: {v}')
        try:
            with mock.patch.object(QMessageBox, 'information', return_value=0):
                for step in range(steps):
                    name = rng.choice(names)
                    self.again()
                    before, n_undo = snap(self.c.doc), len(self.w._undo)
                    try:
                        ops[name](rng)
                    except Exception:                    # noqa: BLE001 — l'écart cherché
                        found.append(f'graine {seed} pas {step} {name} : ' + traceback.format_exc().splitlines()[-1])
                        break
                    app.processEvents()
                    after, d = snap(self.c.doc), len(self.w._undo) - n_undo
                    bad = list(hooked) + faults(self.t)
                    del hooked[:]
                    if name not in ('defaire', 'refaire'):
                        if after != before and d != 1:
                            bad.append(f'{d} pas d’annulation pour une modification')
                        if after == before and d != 0 and name not in self.QUIET:
                            bad.append('un pas d’annulation sans modification')
                        if after != before and d == 1:
                            self.w.undo()
                            if snap(self.c.doc) != before:
                                bad.append('Défaire ne rend pas l’état d’avant')
                            self.again()
                            bad += ['après Défaire : ' + f for f in faults(self.t)]
                            self.w.redo()
                            if snap(self.c.doc) != after:
                                bad.append('Refaire ne rend pas l’état d’après')
                            self.again()
                            bad += ['après Refaire : ' + f for f in faults(self.t)]
                    found += [f'graine {seed} pas {step} {name} : {b}' for b in bad]
        finally:
            sys.excepthook = hook
        return found

    def test_random_sequences_keep_the_invariants(self):
        fixtures = {'droites': [geom.rect(0, 0, 30, 20), geom.polyline([(40, 0), (50, 0), (55, 8), (65, 8)])],
                    'courbes': [blob()],
                    'melange': [mixed(), geom.circle((40, 10), 8)],
                    'arrondi': [geom.rect(0, 0, 30, 20, 4)]}
        found = []
        for name, contours in fixtures.items():
            for seed in (1, 2):
                for L in self.c.doc.layers:
                    L.items = []
                self.c.selection = []
                self.w._undo.clear()
                self.w._redo.clear()
                self.w.set_tool('select')
                found += [f'{name} {f}' for f in self.run_sequence(contours, seed)]
        self.assertEqual(found, [], 'avant : poignées choisies inexistantes, points hors bornes, pas vides')


if __name__ == '__main__':
    unittest.main()
