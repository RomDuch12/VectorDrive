"""Round rliees (demande du 14/12 : « opé_liées_affichages : plusieurs groupes liés plusieurs cadres différenciés
couleurs ») — ensembles liés faits à la main (`Operation.link_group`, `cam.linked_sets.link/join/unlink/dissolve`),
réunis à ceux que le calcul lie ; plusieurs à la fois, chacun dans un cadre de sa couleur (`linked_sets.colors` :
distincte, stable, gardée dans le .vdz ; `ui.linked_frames` : cadre, fond sombre) ; clic droit › Ensemble lié ;
un ancien .vdz relu sans perte ; parcours calculés pas « à refaire » pour un ensemble ou une couleur."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rliees.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

#: quatre pièces loin les unes des autres : aucun lien par le calcul entre elles
RECTS = ((0, 0, 10, 10), (100, 0, 10, 10), (0, 100, 10, 10), (100, 100, 10, 10))


class Bare:
    def __init__(self, ops):
        self.operations = ops


def ops(*specs):
    from vectordrive.cam import model
    return [model.Operation(name=n, kind=k, **kw) for n, k, kw in specs]


def luminance(hex_color: str) -> float:
    """Luminance relative (WCAG 2)."""
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def lab(h: str) -> tuple:
    """CIE Lab (D65) d'une couleur '#rrggbb'."""
    def lin(v):
        v /= 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(int(h[i:i + 2], 16)) for i in (1, 3, 5))
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def delta_e(a: str, b: str) -> float:
    """Écart ΔE76 entre deux couleurs."""
    return sum((u - v) ** 2 for u, v in zip(lab(a), lab(b))) ** 0.5


# --- la règle et le modèle ------------------------------------------------------------------------------------------
class Rule(unittest.TestCase):

    def test_old_file_read_without_loss_and_kept_in_vdz(self):
        from vectordrive.cam import model
        from vectordrive.core.document import Document
        from vectordrive.io import native
        o = model.Operation.from_dict({'name': 'Ancienne', 'kind': 'gravure', 'link_previous': True})
        self.assertEqual((o.link_group, o.link_color, o.link_previous), ('', '', True))   # ancien : rien de perdu
        s = model.CamSetup(operations=ops(('A', 'gravure', {'link_group': 'g1', 'link_color': '#2f9e44'}),
                                          ('B', 'gravure', {'link_group': 'g1', 'link_color': '#2f9e44'})))
        doc = Document()
        model.store(doc, s)
        path = os.path.join(tempfile.mkdtemp(), 'essai.vdz')
        native.write(doc, path)
        back = model.setup_of(native.read(path))
        self.assertEqual([(x.link_group, x.link_color) for x in back.operations], [('g1', '#2f9e44')] * 2)

    def test_several_hand_made_sets_at_once(self):
        from vectordrive.cam import linked_sets as L
        s = Bare(ops(('A', 'gravure', {'link_group': 'a'}), ('B', 'gravure', {'link_group': 'b'}),
                     ('C', 'gravure', {'link_group': 'a'}), ('D', 'gravure', {'link_group': 'b'}),
                     ('E', 'gravure', {})))
        self.assertEqual(L.groups(s), [[0, 2], [1, 3]], 'avant : aucun ensemble')
        self.assertEqual(L.group_rows(s, 3), [1, 3])
        self.assertEqual(L.group_rows(s, 4), [4])

    def test_hand_made_set_joined_to_calculated_links_never_instructions(self):
        from vectordrive.cam import linked_sets as L
        s = Bare(ops(('Ébauche', 'poche', {}), ('Finition', 'gravure', {'link_previous': True, 'link_group': 'm'}),
                     ('Arrêt', 'instruction', {'link_group': 'm'}), ('Marquage', 'gravure', {'link_group': 'm'})))
        self.assertEqual(L.groups(s), [[0, 1, 3]])                  # la finition garde son ébauche ; l'arrêt : jamais
        s2 = Bare(ops(('A', 'gravure', {'link_group': 'x'}), ('Arrêt', 'instruction', {'link_group': 'x'})))
        self.assertEqual(L.groups(s2), [])

    def test_colours_distinct_stable_kept(self):
        from vectordrive.cam import linked_sets as L
        P = L.PALETTE
        s = Bare(ops(*[(n, 'gravure', {}) for n in 'ABCDEF']))
        memo: dict = {}
        self.assertEqual(L.colors(s, [[0, 1], [2, 3]], memo), [P[0], P[1]])
        self.assertEqual(L.colors(s, [[2, 3]], memo), [P[1]], 'un ensemble ne change pas de couleur quand un autre '
                                                               'disparaît')
        self.assertEqual(L.colors(s, [[2, 3]]), [P[0]])            # (sans mémoire : la première libre)
        self.assertEqual(L.colors(s, [[0, 1], [2, 3], [4, 5]], memo), [P[0], P[1], P[2]])
        s.operations[4].link_color = P[5]                            # gardée dans le dessin : elle prime
        self.assertEqual(L.colors(s, [[0, 1], [2, 3], [4, 5]]), [P[0], P[1], P[5]])
        s.operations[0].link_color = s.operations[2].link_color = P[3].upper()   # la même deux fois : l'une cède
        got = L.colors(s, [[0, 1], [2, 3], [4, 5]])
        self.assertEqual(got[0], P[3])
        self.assertEqual(len(set(got)), 3)
        many = [[k] for k in range(len(P) + 2)]                       # plus d'ensembles que de couleurs : sans erreur
        s3 = Bare(ops(*[(str(k), 'gravure', {}) for k in range(len(P) + 2)]))
        self.assertEqual(len(L.colors(s3, many)), len(P) + 2)

    def test_link_join_unlink_dissolve_paint(self):
        from vectordrive.cam import linked_sets as L
        s = Bare(ops(*[(n, 'gravure', {}) for n in 'ABCDE'] + [('Arrêt', 'instruction', {})]))
        self.assertEqual(L.link(s, [0, 5]), '', 'une opération et une instruction : pas un ensemble')
        g = L.link(s, [0, 2], taken=[L.PALETTE[0]])
        self.assertTrue(g)
        self.assertEqual(L.groups(s), [[0, 2]])
        self.assertEqual([o.link_color for o in s.operations[:3]], [L.PALETTE[1], '', L.PALETTE[1]])
        self.assertTrue(L.link(s, [1, 3]))
        self.assertEqual(L.groups(s), [[0, 2], [1, 3]])
        self.assertEqual(L.join(s, [4], 0, color=L.PALETTE[1]), g)
        self.assertEqual(L.groups(s), [[0, 2, 4], [1, 3]])
        self.assertEqual(s.operations[4].link_color, L.PALETTE[1])
        self.assertEqual(L.paint(s, 1, '#C2255C'), [1, 3])
        self.assertEqual(s.operations[3].link_color, '#c2255c')
        self.assertEqual(L.paint(s, 1, 'rouge'), [])
        self.assertEqual([o.name for o in L.unlink(s, [4])], ['E'])
        self.assertEqual(L.groups(s), [[0, 2], [1, 3]])
        self.assertEqual(len(L.unlink(s, [1])), 1)
        self.assertEqual(L.groups(s), [[0, 2]], 'resté seul : plus un ensemble')
        self.assertEqual((s.operations[3].link_group, s.operations[3].link_color), ('', ''), 'ni couleur orpheline')
        self.assertEqual(len(L.dissolve(s, 2)), 2)
        self.assertEqual(L.groups(s), [])

    def test_dissolve_keeps_calculated_links(self):
        from vectordrive.cam import linked_sets as L
        s = Bare(ops(('Ébauche', 'poche', {}), ('Finition', 'gravure', {'link_previous': True}), ('C', 'gravure', {})))
        L.link(s, [1, 2])
        self.assertEqual(L.groups(s), [[0, 1, 2]])
        L.dissolve(s, 0)
        self.assertEqual(L.groups(s), [[0, 1]])

    def test_palette_readable_and_distinct_on_light_and_dark(self):
        import itertools
        from vectordrive.cam import linked_sets as L
        from vectordrive.ui import themes
        from vectordrive.ui.linked_frames import COLORS, HALF, shade
        self.assertEqual(COLORS, L.PALETTE)
        self.assertGreaterEqual(len(L.PALETTE), 8)
        self.assertEqual(len(L.PALETTE_DARK), len(L.PALETTE))
        self.assertNotIn(HALF, L.PALETTE)
        light = [t.colors['base'] for t in themes.BUILTIN.values() if not t.dark and t.colors.get('base')]
        dark = [t.colors['base'] for t in themes.BUILTIN.values() if t.dark and t.colors.get('base')]
        self.assertTrue(light and dark)
        for c, d in zip(L.PALETTE, L.PALETTE_DARK):
            self.assertEqual((shade(c, False), shade(c, True)), (c, d))
        for c in L.PALETTE + (HALF,):
            self.assertGreaterEqual(min(contrast(c, b.split(';')[0]) for b in light), 3.0, c)
            self.assertGreaterEqual(min(contrast(shade(c, True), b.split(';')[0]) for b in dark), 3.0, c)
        for dk in (False, True):                                     # assez d'écart pour un trait de 2 px
            pal = [shade(c, dk) for c in L.PALETTE]
            self.assertGreaterEqual(min(delta_e(a, b) for a, b in itertools.combinations(pal, 2)), 29.0,
                                    'avant : 16,6 (violet / prune, fond sombre)')
            self.assertGreaterEqual(min(delta_e(c, shade(HALF, dk)) for c in pal), 39.0)
        self.assertEqual(shade('#123456', False), '#123456')
        self.assertNotEqual(shade('#123456', True), '#123456')     # (une autre couleur : éclaircie)

    def test_template_applied_twice_gives_two_sets(self):
        from vectordrive.cam import linked_sets as L
        from vectordrive.cam import model
        from vectordrive.cam import templates as TPL
        s = model.CamSetup(tools=[model.CamTool(name='Cyl 1', diameter=1.0, number=1)])
        s.operations = ops(('A', 'gravure', {'link_group': 'g', 'link_color': L.PALETTE[2]}),
                           ('B', 'gravure', {'link_group': 'g', 'link_color': L.PALETTE[2]}))
        tpl = TPL.from_setup(s, 'deux')
        s1, _r = TPL.apply(s, tpl, items=['x'])
        s2, _r = TPL.apply(s1, tpl, items=['y'])
        self.assertEqual(L.groups(s2), [[0, 1], [2, 3], [4, 5]], 'avant : [[0, 1, 2, 3, 4, 5]]')
        self.assertEqual(len({o.link_group for o in s2.operations}), 3)

    def test_assistant_cannot_set_the_sets(self):
        from vectordrive.agent import tools
        self.assertLessEqual({'link_group', 'link_color'}, tools.CAM_FIXED)


# --- les cadres dans la liste --------------------------------------------------------------------------------------
class Frames(unittest.TestCase):

    def table(self):
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
        t = QTableWidget(6, 2)
        for r in range(6):
            t.setItem(r, 1, QTableWidgetItem(f'ligne {r}'))
        t.verticalHeader().hide()
        t.resize(300, 300)
        t.show()
        self.addCleanup(t.deleteLater)
        return t

    def test_one_frame_per_run_in_its_given_colour(self):
        from vectordrive.ui.linked_frames import COLORS, LANE, LinkFrames
        t = self.table()
        marks = [([0, 1, 3], False), ([2, 4], False)]
        f = LinkFrames(t, lambda: marks, lambda: ['#5c940d', ''])
        app.processEvents()
        self.assertEqual([c for _r, c, _l in f.sets()], ['#5c940d', COLORS[1]])   # donnée ; vide : celle du rang
        frames = f.frames()
        self.assertEqual(len(frames), 4, 'avant : pas de cadre')    # 0-1, 3 ; 2, 4
        row = {r: t.visualRect(t.model().index(r, 0)) for r in range(6)}
        first = frames[0][0]
        self.assertEqual((first.left(), first.top(), first.bottom()), (0, row[0].top(), row[1].bottom()))
        self.assertEqual(first.right(), f.width() - 1)
        self.assertEqual(sorted((r.left(), c) for r, c in frames),
                         sorted([(0, '#5c940d'), (0, '#5c940d'), (LANE, COLORS[1]), (LANE, COLORS[1])]))
        img = f.grab().toImage()                                     # le cadre peint, à sa couleur
        self.assertEqual(img.pixelColor(f.width() // 2, row[0].top()).name(), '#5c940d')

    def test_lighter_on_a_dark_list(self):
        from PySide6.QtGui import QColor, QPalette
        from vectordrive.cam.linked_sets import PALETTE, PALETTE_DARK
        from vectordrive.ui.linked_frames import LinkFrames
        t = self.table()
        pal = t.palette()
        pal.setColor(QPalette.ColorRole.Base, QColor('#1d1f22'))
        t.setPalette(pal)
        f = LinkFrames(t, lambda: [([0, 1], False)], lambda: [PALETTE[0]])
        app.processEvents()
        self.assertTrue(f.dark())
        top = t.visualRect(t.model().index(0, 0)).top()
        img = f.grab().toImage()
        self.assertEqual(img.pixelColor(f.width() // 2, top).name(), PALETTE_DARK[0])


# --- le panneau FAO ------------------------------------------------------------------------------------------------
class Panel(unittest.TestCase):
    """Quatre gravures, sur quatre pièces loin l'une de l'autre : aucun lien par le calcul."""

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
        self.p = self.w.cam_panel
        doc = self.w.canvas.doc
        sh = [doc.add(Shape(path=geom.Path([geom.rect(*r)]), tool=0)) for r in RECTS]
        s = self.p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.operations = [model.Operation(name=n, kind='gravure', tool_id=tool.id, items=[x.id], depth=0.2)
                        for n, x in zip('ABCD', sh)]
        self.p.save(s)
        app.processEvents()

    def close(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def ops(self):
        return self.p.setup().operations

    def test_two_sets_two_frames_two_colours(self):
        from vectordrive.cam.linked_sets import PALETTE
        p = self.p
        self.assertEqual(p._op_marks, [])
        before = p._inputs_state()[2]
        self.assertTrue(p.link_chosen([0, 2]))
        self.assertTrue(p.link_chosen([1, 3]))
        self.assertEqual(p._op_marks, [([0, 2], False), ([1, 3], False)])
        self.assertEqual(p._set_colors, [PALETTE[0], PALETTE[1]])
        self.assertEqual([o.link_color for o in self.ops()], [PALETTE[0], PALETTE[1], PALETTE[0], PALETTE[1]])
        self.assertEqual(sorted({c for _r, c in p.ops_frames.frames()}), sorted(PALETTE[:2]))
        self.assertEqual(len(p.ops_frames.frames()), 4)
        self.assertEqual(p._inputs_state()[2], before, 'un ensemble ne rend pas les parcours « à refaire »')
        self.assertIn('Ensemble fait à la main', p.ops.item(0, 0).toolTip())
        p.set_rows_on([0], False)                                    # un ensemble bascule en entier
        self.assertEqual([o.enabled for o in self.ops()], [False, True, False, True])
        p.set_rows_on([3], False)
        self.assertEqual([o.enabled for o in self.ops()], [False] * 4)

    def test_colour_dissolve_undo(self):
        from vectordrive.cam.linked_sets import PALETTE
        p = self.p
        p.link_chosen([0, 2])
        p.link_chosen([1, 3])
        self.assertTrue(p.set_color(1, PALETTE[6]))
        self.assertEqual(p._set_colors, [PALETTE[0], PALETTE[6]])
        self.assertEqual(self.ops()[3].link_color, PALETTE[6])        # gardée dans le dessin
        self.assertEqual(p.dissolve_set(2), 2)
        self.assertEqual(p._op_marks, [([1, 3], False)])
        self.assertEqual(p._set_colors, [PALETTE[6]], 'l’autre garde sa couleur')
        self.w.undo()
        app.processEvents()
        self.assertEqual(p._op_marks, [([0, 2], False), ([1, 3], False)])
        self.assertEqual(p.unlink_chosen([3]), 1)
        self.assertEqual(p._op_marks, [([0, 2], False)], 'resté seul : plus un ensemble')
        self.assertTrue(p.join_set(0, [1]))
        self.assertEqual(p._op_marks, [([0, 1, 2], False)])
        self.assertEqual(self.ops()[1].link_color, PALETTE[0])

    def test_linking_an_active_and_a_disabled_one_aligns_them(self):
        p = self.p
        p.set_rows_on([1], False)
        self.assertEqual([o.enabled for o in self.ops()], [True, False, True, True])
        depth = len(self.w._undo)
        self.assertTrue(p.link_chosen([0, 1]))
        self.assertEqual([o.enabled for o in self.ops()], [True, True, True, True], 'avant : à moitié actif')
        self.assertEqual(p._op_marks, [([0, 1], False)])                    # pas orangé
        msg = self.w.statusBar().currentMessage()
        self.assertIn('mises en marche comme « A »', msg)
        self.assertIn('« B »', msg)
        self.assertEqual(len(self.w._undo), depth + 1, 'un seul pas d’annulation')
        self.w.undo()
        app.processEvents()
        self.assertEqual([o.enabled for o in self.ops()], [True, False, True, True])
        self.assertEqual(p._op_marks, [])
        p.set_rows_on([2], False)                                          # ajouter une désactivée : à l'arrêt
        p.link_chosen([2, 3])                                              # comme la 1re choisie
        self.assertEqual([o.enabled for o in self.ops()], [True, False, False, False])
        self.assertIn('mises à l’arrêt comme « C »', self.w.statusBar().currentMessage())
        p.join_set(0, [1])                                                 # rejoint l'ensemble de A (en marche)
        self.assertEqual([o.enabled for o in self.ops()][:2], [True, True])

    def test_linking_part_of_a_set_says_who_stays_out(self):
        p = self.p
        p.link_chosen([0, 1, 2])
        p.link_chosen([0, 1])
        self.assertEqual(p._op_marks, [([0, 1], False)])
        self.assertIn('restées hors du nouvel ensemble : « C »', self.w.statusBar().currentMessage())
        self.assertEqual(self.ops()[2].link_color, '', 'C seule : ni ensemble, ni couleur')

    def test_a_copy_is_not_in_the_set(self):
        p = self.p
        p.link_chosen([0, 2])
        p._select_row(p.ops, 0)
        c = p.duplicate_op()
        self.assertEqual((c.link_group, c.link_color), ('', ''))
        self.assertEqual(len(p._op_marks), 1)
        self.assertEqual(len(p._op_marks[0][0]), 2, 'avant : la copie rejoignait l’ensemble')

    def test_right_click_menu(self):
        from vectordrive.cam.linked_sets import PALETTE
        p = self.p
        p.link_chosen([0, 2])
        p._reselect([1, 3])
        m = p.op_menu(None, exec_menu=False)
        self.addCleanup(m.deleteLater)
        sub = next(a.menu() for a in m.actions() if a.menu() is not None and a.text() == 'Ensemble lié')
        acts = {a.text(): a for a in sub.actions()}
        self.assertTrue(acts['Lier les lignes choisies (nouvel ensemble)'].isEnabled())
        self.assertFalse(acts['Retirer de son ensemble'].isEnabled())
        self.assertFalse(acts['Dissoudre l’ensemble'].isEnabled())
        joins = [a.text() for a in acts['Ajouter à l’ensemble'].menu().actions()]
        self.assertEqual(joins, ['« A », « C »'])
        acts['Lier les lignes choisies (nouvel ensemble)'].trigger()
        self.assertEqual(p._op_marks, [([0, 2], False), ([1, 3], False)])
        p._reselect([0])
        p._select_row(p.ops, 0)
        m2 = p.op_menu(None, exec_menu=False)
        self.addCleanup(m2.deleteLater)
        sub = next(a.menu() for a in m2.actions() if a.menu() is not None and a.text() == 'Ensemble lié')
        acts = {a.text(): a for a in sub.actions()}
        self.assertFalse(acts['Lier les lignes choisies (nouvel ensemble)'].isEnabled())
        self.assertTrue(acts['Dissoudre l’ensemble'].isEnabled())
        colours = acts['Couleur du cadre'].menu().actions()
        self.assertEqual(len(colours), len(PALETTE))
        self.assertTrue(colours[0].isChecked())
        self.assertFalse(colours[1].isEnabled(), 'celle de l’autre ensemble')
        colours[4].trigger()
        self.assertEqual(p._set_colors, [PALETTE[4], PALETTE[1]])


if __name__ == '__main__':
    unittest.main()
