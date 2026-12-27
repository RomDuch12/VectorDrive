"""Round rpetits (points ouverts du 14/12) : Faces → calques 2D « un calque par face » choisi dans l'interface (clic
droit du bouton, F10 › Général) ; la barre des prises de la vue 3D (Placer, Bridage, Brut, Automatisme, + Prise) en
icônes ; points minimaux (demande du 27/11) branchés sur les hachures, l'ombre et le tampon."""
import os
import pathlib
import tempfile
import unittest
import unittest.mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpetits.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtCore import QPoint, QSize, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QToolButton  # noqa: E402

from vectordrive.core import curvefit, geom  # noqa: E402
from vectordrive.core import hatch as HT  # noqa: E402
from vectordrive.core import shadow as SH  # noqa: E402
from vectordrive.core import stamp as SP  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402
from vectordrive.ui import icons  # noqa: E402

app = QApplication.instance() or QApplication([])
TOL = 0.01


def made(g):
    """Les enfants calculés d'un groupe (pas ses objets d'origine)."""
    return [ch for ch in g.children if not any(k.endswith('_source') for k in ch.extra)]


def nodes(g) -> int:
    return sum(curvefit.node_count(ch.path) for ch in made(g))


def area(path) -> float:
    """Aire pair-impair (shapely), contours aplatis fin."""
    from vectordrive.core.pathops import _to_shapely
    return float(_to_shapely(path).area)


def ring():
    return geom.Path([geom.circle((0, 0), 10), geom.circle((0, 0), 5)])


def rounded():
    return geom.Path([geom.rect(0, 0, 40, 20, 3)])


class Minimal(unittest.TestCase):
    """Le groupe calculé (hachures, ombre, tampon) : ses tracés avec le moins de nœuds, ses objets d'origine intacts."""

    def setUp(self):
        self.assertTrue(hasattr(curvefit, 'minimal_group'),
                        'avant : hachures, ombre et tampon non branchés sur les points minimaux')

    def check(self, make, gain):
        ref, g = make(), make()
        src = [ch.path for ch in g.children if any(k.endswith('_source') for k in ch.extra)]
        self.assertTrue(src)
        self.assertIs(curvefit.minimal_group(g, TOL), g)
        kept = [ch.path for ch in g.children if any(k.endswith('_source') for k in ch.extra)]
        self.assertTrue(all(a is b for a, b in zip(src, kept)))                   # origine : les mêmes objets
        self.assertLessEqual(nodes(g) * gain, nodes(ref), (nodes(ref), nodes(g)))
        for a, b in zip(made(ref), made(g)):
            closed = geom.Path([c for c in a.path.contours if c.closed])
            if closed.contours:                                                   # même zone, à l'écart toléré
                per = sum(c.length() for c in closed.contours)
                self.assertAlmostEqual(area(geom.Path([c for c in b.path.contours if c.closed])), area(closed),
                                       delta=per * TOL)
            self.assertLess(max(abs(u - v) for u, v in zip(a.path.bbox(), b.path.bbox())), TOL)
        return g

    def test_shadow(self):
        self.check(lambda: SH.build([Shape(path=ring())], SH.ShadowSpec(kind='eclairage', distance=1, gap=0.3)), 5)
        self.check(lambda: SH.build([Shape(path=rounded())], SH.ShadowSpec(kind='portee', distance=2, gap=0.5)), 4)

    def test_stamp(self):
        self.check(lambda: SP.build([Shape(path=ring())], SP.StampSpec(shoulder=0.5)), 4)

    def test_wavy_hatch_keeps_its_strokes(self):
        g = self.check(lambda: HT.build([Shape(path=rounded())], HT.HatchSpec(spacing=1.0, pattern='ondules')), 4)
        ref = HT.build([Shape(path=rounded())], HT.HatchSpec(spacing=1.0, pattern='ondules'))
        a, b = made(ref)[0].path.contours, made(g)[0].path.contours
        self.assertEqual(len(a), len(b))                                          # mêmes traits, même ordre, même sens
        for c, d in zip(a, b):
            self.assertLess(geom.dist(c.segments[0].start, d.segments[0].start), 1e-9)
            self.assertLess(geom.dist(c.segments[-1].end, d.segments[-1].end), 1e-9)

    def test_off_or_straight_lines_unchanged(self):
        g = HT.build([Shape(path=ring())], HT.HatchSpec(spacing=0.2))
        before = [ch.path for ch in g.children]
        curvefit.minimal_group(g, TOL)
        self.assertEqual([ch.path for ch in g.children], before)                   # des droites : rien à gagner
        g = SP.build([Shape(path=ring())], SP.StampSpec(shoulder=0.5))
        before = [ch.path for ch in g.children]
        self.assertIs(curvefit.minimal_group(g, 0.0), g)                           # interrupteur coupé
        self.assertTrue(all(a is ch.path for a, ch in zip(before, g.children)))
        self.assertIsNone(curvefit.minimal_group(None, TOL))


class Window(unittest.TestCase):
    """Les commandes de la fenêtre : nouvelles et modifiées, selon F10 › Dessin › Points minimaux."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()

    def setUp(self):
        self.assertTrue(hasattr(self.w, '_minimal_group'), 'avant : hachures, ombre et tampon tels que calculés')

    def place(self, path):
        w = self.w
        s = Shape(path=path)
        w.canvas.doc.active_layer.items.append(s)
        w._on_doc_changed()
        w.canvas.select([s])
        return s

    def minimal(self, on):
        w = self.w
        w.settings.setValue('dessin/points_minimaux', on)
        self.addCleanup(w.settings.remove, 'dessin/points_minimaux')

    def test_new_and_edit_shadow(self):
        w = self.w
        spec = SH.ShadowSpec(kind='eclairage', distance=1, gap=0.3)
        ref = nodes(SH.build([Shape(path=ring())], spec))
        for on in (True, False):
            self.minimal(on)
            self.place(ring())
            with unittest.mock.patch.object(w, '_shadow_dialog', return_value=spec):
                w.new_shadow()
            g = w.canvas.selection[0]
            self.assertIn('shadow', g.extra)
            self.assertEqual(nodes(g) * 5 <= ref, on, (on, nodes(g), ref))
        self.minimal(True)
        with unittest.mock.patch.object(w, '_shadow_dialog', return_value=spec):
            w.edit_shadow(g)                                                     # modifié : refait, minimal aussi
        self.assertLessEqual(nodes(w.canvas.selection[0]) * 5, ref)

    def test_new_and_edit_stamp_and_hatch(self):
        w = self.w
        self.minimal(True)
        spec = SP.StampSpec(shoulder=0.5)
        ref = nodes(SP.build([Shape(path=ring())], spec))
        self.place(ring())
        with unittest.mock.patch.object(w, '_stamp_dialog', return_value=spec):
            w.new_stamp()
            g = w.canvas.selection[0]
            self.assertLessEqual(nodes(g) * 4, ref)
            w.edit_stamp(g)
        self.assertLessEqual(nodes(w.canvas.selection[0]) * 4, ref)
        spec = HT.HatchSpec(spacing=1.0, pattern='ondules')
        ref = nodes(HT.build([Shape(path=rounded())], spec))
        self.place(rounded())
        with unittest.mock.patch.object(w, '_hatch_dialog', return_value=spec):
            for k in ('pas', 'angle', 'croisees', 'retrait', 'contour', 'motif', 'echelle', 'point'):
                self.addCleanup(w.settings.remove, f'hachures/{k}')
            w.new_hatch()
            g = w.canvas.selection[0]
            self.assertLessEqual(nodes(g) * 4, ref)
            w.edit_hatch(g)
        self.assertLessEqual(nodes(w.canvas.selection[0]) * 4, ref)

    def hatch_on(self, path, spec):
        """Hachures neuves par la fenêtre sur `path` : le groupe, son tracé de traits."""
        w = self.w
        self.place(path)
        for k in ('pas', 'angle', 'croisees', 'retrait', 'contour', 'motif', 'echelle', 'point'):
            self.addCleanup(w.settings.remove, f'hachures/{k}')
        with unittest.mock.patch.object(w, '_hatch_dialog', return_value=spec):
            w.new_hatch()
        g = w.canvas.selection[0]
        return g, next(ch for ch in g.children if not ch.extra.get('hatch_source'))

    def test_cancel_leaves_the_drawing_alone(self):
        """Annuler pendant l'allègement : le groupe tel que calculé, et le calcul qui finit ensuite n'y touche pas."""
        import threading
        import time
        from vectordrive.ui import progress
        w = self.w
        self.assertTrue(hasattr(curvefit, 'group_paths'), 'avant : le calcul réécrivait le groupe dans son fil')
        self.minimal(True)
        plate = geom.Path([geom.rect(0, 0, 60, 30, 2), geom.circle((15, 15), 5), geom.circle((45, 15), 5)])
        spec = HT.HatchSpec(spacing=0.8, pattern='ondules')
        raw = curvefit.group_nodes(HT.build([Shape(path=plate)], spec))
        self.assertLess(raw, curvefit.GROUP_MAX_NODES)                            # allégé s'il n'est pas annulé
        self.assertGreater(raw, 5 * curvefit.GROUP_BATCH_NODES)                   # plusieurs paquets : plusieurs secondes
        real = curvefit.group_paths

        def lighten(*args, **kw):                        # annulé dès que l'allègement commence, pas à une heure fixe
            progress.AUTO_CANCEL_AFTER_MS = 0
            return real(*args, **kw)
        try:
            with unittest.mock.patch.object(curvefit, 'group_paths', lighten):
                g, lines = self.hatch_on(plate, spec)
        finally:
            progress.AUTO_CANCEL_AFTER_MS = None
        p0 = lines.path
        self.assertEqual(curvefit.group_nodes(g), raw)                            # annulé : tel que calculé
        t = time.perf_counter()
        while any(th.name.startswith('vd-calcul') for th in threading.enumerate()) and time.perf_counter() - t < 60:
            time.sleep(0.05)
        self.assertLess(time.perf_counter() - t, 10)                              # le fil s'arrête au paquet suivant
        self.assertIs(lines.path, p0)                                             # et ne touche à rien
        self.assertIs(w.canvas.selection[0], g)

    def test_big_pattern_left_as_is_quickly(self):
        """Hachures ondulées serrées (73 000 nœuds) : pas d'allègement de plusieurs dizaines de secondes, dit."""
        import time
        w = self.w
        self.minimal(True)
        plate = geom.Path([geom.rect(0, 0, 60, 30, 2), geom.circle((15, 15), 5), geom.circle((45, 15), 5)])
        spec = HT.HatchSpec(spacing=0.3, pattern='ondules')
        t = time.perf_counter()
        ref = HT.build([Shape(path=plate)], spec)
        build = time.perf_counter() - t
        self.assertGreater(curvefit.group_nodes(ref), curvefit.GROUP_MAX_NODES)
        self.assertIsNone(curvefit.group_paths(ref, TOL))
        t = time.perf_counter()
        with unittest.mock.patch.object(w.statusBar(), 'showMessage') as say:
            g, _lines = self.hatch_on(plate, spec)
        self.assertLess(time.perf_counter() - t, 3 * build + 3)                   # au lieu de 25 s
        self.assertEqual(curvefit.group_nodes(g), curvefit.group_nodes(ref))
        self.assertTrue(any('tracés laissés tels quels' in str(c.args[0]) for c in say.call_args_list))

    def test_option_says_it(self):
        from vectordrive.ui.options import SPEC
        label = next(o.label for _t, opts in SPEC for o in opts if o.key == 'dessin/points_minimaux')
        self.assertIn('hachures, ombre et tampon', label)


def tris_of(path, thick=10.0):
    from vectordrive.core import brep as B, stepdraw
    return np.concatenate([B.mesh(b, n_arc=32) for b in stepdraw.bodies(path, thick)])


def face_with(m, normal, where):
    from vectordrive.core import faces3d
    t = np.asarray(m.triangles, dtype=np.float64)
    ok = (faces3d.normals(t) @ np.asarray(normal, dtype=float) > 0.999) & where(t.mean(axis=1))
    return sorted(set(m.face_ids()[ok].tolist()))


class Part3D(unittest.TestCase):
    """Deux plaques séparées de même épaisseur (deux dessus dans le même plan), ouvertes dans la vue 3D."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.io import stl_write
        from vectordrive.ui.main_window import MainWindow
        f = pathlib.Path(tempfile.mkdtemp()) / 'deux.stl'
        stl_write.write_stl(str(f), tris_of(geom.Path([geom.rect(0, 0, 20, 10), geom.rect(30, 0, 20, 10)])))
        cls.w = MainWindow()
        cls.w.open_path(str(f))
        cls.w._ensure_panel3d()
        cls.p = cls.w.panel3d
        assert cls.p.refresh()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()

    def tearDown(self):
        self.w.settings.remove('vue3d/faces2d_par_face')

    # --- 1. un calque par face ----------------------------------------------------------------------------------------
    def button(self):
        r = self.w.ribbon
        return next(b for t in range(r.count()) if r.page(t) is not None for g in r.page(t).groups()
                    for b in g.buttons() if b.defaultAction() is self.w.A['cam3d_faces2d'])

    def test_one_layer_per_face_from_the_interface(self):
        w, p = self.w, self.p
        self.assertIn('cam3d_faces2d_each', w.A, 'avant : un calque par plan toujours (by_plane=True)')
        act = w.A['cam3d_faces2d_each']
        self.assertTrue(act.isCheckable())
        self.assertFalse(act.isChecked())                                         # d'office : un par plan, comme avant
        self.assertEqual(act.property('vd_icon'), 'cam3d_faces2d_each')          # son icône à elle
        m = p.view.model
        top = float(m.bounds()[5])
        p.view.sel_faces = set(face_with(m, (0, 0, 1), lambda c: np.abs(c[:, 2] - top) < 1e-4))
        self.assertEqual(len(p.view.sel_faces), 2)
        doc = w.canvas.doc
        self.assertEqual(len(w._faces2d()), 1)                                    # deux dessus, un plan : un calque
        menu = w._ribbon_button_menu(self.button(), QPoint(0, 0), exec_menu=False)     # clic droit du bouton
        self.addCleanup(menu.deleteLater)
        self.assertIn(act, menu.actions())
        act.trigger()                                                             # coché : retenu
        self.assertTrue(w._faces2d_by_face())
        from vectordrive.ui.options import value
        self.assertTrue(value(w.settings, 'vue3d/faces2d_par_face'))
        p.view.sel_faces = set(face_with(m, (0, 0, 1), lambda c: np.abs(c[:, 2] - top) < 1e-4))
        n = len(doc.layers)
        w.A['cam3d_faces2d'].trigger()                                            # le bouton : un par face
        self.assertEqual(len(doc.layers), n + 2)
        self.assertIn('2 calques 2D', w.statusBar().currentMessage())
        act.trigger()
        self.assertFalse(w._faces2d_by_face())
        w.settings.setValue('vue3d/faces2d_par_face', True)                       # changé dans F10 : le menu suit
        menu = w._ribbon_button_menu(self.button(), QPoint(0, 0), exec_menu=False)
        self.addCleanup(menu.deleteLater)
        self.assertTrue(act.isChecked())
        self.assertEqual(len(w._faces2d(by_plane=True)), 1)                       # l'appel explicite l'emporte

    def test_option_in_f10(self):
        from vectordrive.ui.options import SPEC
        keys = [o.key for _t, opts in SPEC for o in opts]
        self.assertIn('vue3d/faces2d_par_face', keys, 'avant : aucun réglage « un calque par face »')
        page = next(t for t, opts in SPEC for o in opts if o.key == 'vue3d/faces2d_par_face')
        self.assertEqual(page, 'Général')                                        # là où les textes le disent
        w = self.w
        dlg = w.options_dialog(exec_dialog=False, page='Général')
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.tabs.tabText(dlg.tabs.currentIndex()), 'Général')
        self.assertIn('Faces → calques 2D : un calque par face (sinon un par plan commun)',
                      [b.text() for b in dlg.tabs.currentWidget().findChildren(QCheckBox)])

    def test_f10_then_command_search_toggles(self):
        """Coché dans F10 puis Appliquer : l'action suit ; lancée ensuite (recherche de commande) : elle bascule."""
        w = self.w
        self.assertIn('cam3d_faces2d_each', w.A, 'avant : pas de commande « Un calque par face »')
        act = w.A['cam3d_faces2d_each']
        self.assertFalse(act.isChecked())
        w.settings.setValue('vue3d/faces2d_par_face', True)                       # F10 › Général, Appliquer
        w.apply_options()
        self.assertTrue(act.isChecked(), 'avant : la coche ne suivait F10 qu’au clic droit du bouton')
        act.trigger()                                                             # comme la recherche de commande
        self.assertFalse(w._faces2d_by_face())
        self.assertIn('un calque par plan commun', w.statusBar().currentMessage())

    # --- 2. barre des prises en icônes --------------------------------------------------------------------------------
    NAMES = ('v3d_setup_add', 'v3d_place', 'cam3d_clamping', 'cam3d_stock', 'cam3d_auto')

    def test_setup_bar_has_icons(self):
        p = self.p
        self.assertTrue(hasattr(p, 'setup_buttons'), 'avant : Placer, Bridage, Brut, Automatisme, + Prise en texte')
        self.assertEqual(tuple(p.setup_buttons), self.NAMES)
        self.assertEqual([p.setup_buttons[n] for n in ('v3d_setup_add', 'v3d_place', 'cam3d_clamping', 'cam3d_auto')],
                         [p.add_btn, p.place, p.clamp_btn, p.auto_btn])           # les mêmes boutons, à icône
        imgs = []
        for name, b in p.setup_buttons.items():
            self.assertIsInstance(b, QToolButton)
            self.assertIn(name, icons.ICONS)
            self.assertFalse(b.icon().isNull(), name)
            self.assertTrue(b.toolTip().startswith(b.text()), name)              # la bulle : le libellé d'abord
            imgs.append(b.icon().pixmap(QSize(32, 32)).toImage())
        for i in range(len(imgs)):                                                # toutes différentes
            for j in range(i + 1, len(imgs)):
                self.assertNotEqual(imgs[i], imgs[j], (self.NAMES[i], self.NAMES[j]))
        bar = [b.icon().pixmap(QSize(32, 32)).toImage() for b in p.icon_buttons.values()]
        for name, img in zip(self.NAMES, imgs):                                   # et pas celles de la barre du haut
            self.assertNotIn(img, bar, name)
        self.assertEqual(p.add_btn.text(), '+ Prise')
        self.assertIsNotNone(p.add_btn.menu())                                    # son menu, comme avant

    def test_setup_bar_follows_ribbon_labels(self):
        w, p = self.w, self.p
        self.assertTrue(hasattr(p, 'setup_buttons'), 'avant : la barre des prises en texte')
        w.settings.setValue('vue/ruban_libelles', False)
        self.addCleanup(w.settings.remove, 'vue/ruban_libelles')
        p.restyle()
        for b in p.setup_buttons.values():
            self.assertEqual(b.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)
        w.settings.setValue('vue/ruban_libelles', True)
        p.restyle()
        for b in p.setup_buttons.values():
            self.assertEqual(b.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def test_setup_bar_keeps_its_commands(self):
        p = self.p
        self.assertTrue(hasattr(p, 'setup_buttons'), 'avant : la barre des prises en texte')
        for attr, b in (('place_part', p.place), ('clamping', p.clamp_btn), ('stock', p.setup_buttons['cam3d_stock']),
                        ('auto3d', p.auto_btn)):
            with unittest.mock.patch.object(p, attr) as f:
                b.click()
            f.assert_called_once_with()
        self.assertTrue(p.place.toolTip().startswith(p.place.text()))            # bulle refaite : le libellé d'abord


if __name__ == '__main__':
    unittest.main()
