"""Round rtraj2 (réponse du 09/12 : « Opération liée à toutes celles utilisées ») — un ensemble lié réunit une opération
liée et toutes celles dont son calcul utilise les parcours ou l'outil (`cam.linked_sets.used`, composantes connexes) :
membres pas forcément à la suite, ensembles entrelacés, instruction et opération intermédiaire non membres qui ne
basculent pas, une opération désactivée qui reste membre ; marques par ensemble dans la marge (`ui.linked_frames`) ;
vue 3D, assistant IA, Défaire et vérification avant l'écriture suivent."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtraj2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem  # noqa: E402

from tests import _posts  # noqa: E402

app = QApplication.instance() or QApplication([])

#: deux pièces (ébauche puis finition ↳ chacune), entrelacées, et un repère ailleurs entre elles
NAMES = ('Ébauche', 'Ébauche 2', 'Repère', 'Finition', 'Finition 2')
#: S1 et S2 : les deux pièces, loin l'une de l'autre ; S3 : le repère (au-delà de la marge de 5 mm et de deux Ø)
RECTS = ((0, 0, 20, 14), (100, 0, 20, 14), (0, 60, 10, 10))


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


def drawing(*rects):
    """Un dessin d'essai : un rectangle par forme ; rend (dessin, formes)."""
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Shape
    doc = Document()
    shapes = [doc.add(Shape(path=geom.Path([geom.rect(*r)]), tool=0)) for r in rects]
    return doc, shapes


def tools():
    from vectordrive.cam import model
    return [model.CamTool(name='Cyl 2', diameter=2.0, number=1), model.CamTool(name='Cyl 1', diameter=1.0, number=2),
            model.CamTool(name='Laser', kind='laser', diameter=0.1, number=3)]


def setup_of(specs, tls=None):
    """Un réglage d'essai : (nom, genre, réglages) par opération."""
    from vectordrive.cam import model
    s = model.CamSetup()
    s.tools = tls if tls is not None else tools()
    s.operations = [model.Operation(name=n, kind=k, **kw) for n, k, kw in specs]
    return s


class Bare:
    def __init__(self, ops):
        self.operations = ops


# --- la règle seule ------------------------------------------------------------------------------------------------
class Rule(unittest.TestCase):

    def test_linked_to_every_used_operation(self):
        from vectordrive.cam import linked_sets as L
        from vectordrive.cam import model
        s = Bare([model.Operation(name='A', kind='poche'), model.Operation(name='B', kind='detourage'),
                  model.Operation(name='C', kind='gravure', link_previous=True)])
        self.assertEqual(L.groups(s), [[0, 1, 2]], 'avant : la seule voisine du dessus')
        self.assertEqual(L.used(s, 2), {0: 'lien', 1: 'lien'})
        self.assertEqual(L.attached(s, 2), 'lien')
        self.assertEqual(L.used(s, 1), {})

    def test_not_contiguous_where_it_cuts(self):
        from vectordrive.cam import linked_sets as L
        doc, (s1, s2) = drawing(*RECTS[:2])
        t = tools()
        s = setup_of((('Ébauche', 'poche', {'items': [s1.id], 'tool_id': t[0].id}),
                      ('Contour', 'detourage', {'items': [s2.id], 'tool_id': t[0].id}),
                      ('Finition', 'gravure', {'items': [s1.id], 'tool_id': t[1].id, 'link_previous': True})), t)
        self.assertEqual(L.groups(s, doc), [[0, 2]])                        # le contour, ailleurs : pas membre
        self.assertEqual(L.used(s, 2, doc), {0: 'lien'})
        self.assertEqual(L.group_rows(s, 1, doc=doc), [1])
        self.assertEqual(L.group_rows(s, 2, doc=doc), [0, 2])
        self.assertEqual(L.groups(s), [[0, 1, 2]])                          # sans le dessin : partout (prudence)

    def test_interleaved(self):
        from vectordrive.cam import linked_sets as L
        doc, (s1, s2) = drawing(*RECTS[:2])
        s = setup_of((('A1', 'poche', {'items': [s1.id]}), ('B1', 'poche', {'items': [s2.id]}),
                      ('A2', 'gravure', {'items': [s1.id], 'link_previous': True}),
                      ('B2', 'gravure', {'items': [s2.id], 'link_previous': True})))
        self.assertEqual(L.groups(s, doc), [[0, 2], [1, 3]])

    def test_an_instruction_or_a_laser_in_between(self):
        from vectordrive.cam import linked_sets as L
        doc, (s1,) = drawing(RECTS[0])
        t = tools()
        s = setup_of((('Ébauche', 'poche', {'items': [s1.id], 'tool_id': t[0].id}),
                      ('Arrêt', 'instruction', {}),
                      ('Marquage', 'gravure', {'items': [s1.id], 'tool_id': t[2].id}),     # laser : ne creuse pas
                      ('Finition', 'gravure', {'items': [s1.id], 'tool_id': t[1].id, 'link_previous': True})), t)
        self.assertEqual(L.groups(s, doc), [[0, 3]])

    def test_a_pocket_rest_reads_the_pockets_only(self):
        from vectordrive.cam import linked_sets as L
        doc, (s1,) = drawing(RECTS[0])
        t = tools()
        on = {'items': [s1.id], 'tool_id': t[0].id}
        s = setup_of((('Poche', 'poche', dict(on, depth=1.0)), ('Poche haute', 'poche', dict(on, depth=0.3)),
                      ('Contour', 'detourage', dict(on, depth=1.0)), ('Perçage', 'percage', dict(on, depth=1.0)),
                      ('Reste', 'poche', {'items': [s1.id], 'tool_id': t[1].id, 'depth': 1.0,
                                          'rest_previous': True})), t)
        self.assertEqual(L.groups(s, doc), [[0, 4]])                        # ni moins profonde, ni contour, ni perçage
        self.assertEqual(L.used(s, 4, doc), {0: 'reste'})

    def test_the_earlier_tool(self):
        from vectordrive.cam import linked_sets as L
        doc, (s1,) = drawing(RECTS[0])
        t = tools()
        s = setup_of((('Ébauche', 'poche', {'items': [s1.id], 'tool_id': t[0].id}),
                      ('Contour', 'detourage', {'items': [s1.id], 'tool_id': t[1].id}),
                      ('Reprise', 'reste', {'items': [s1.id], 'tool_id': t[1].id, 'ref_tool_id': t[0].id})), t)
        self.assertEqual(L.groups(s, doc), [[0, 2]])                        # l'outil Ø2 repris, pas le contour Ø1
        self.assertEqual(L.attached(s, 2, doc), 'outil')

    def test_linked_but_elsewhere_uses_nothing(self):
        from vectordrive.cam import linked_sets as L
        doc, (s1, s2) = drawing(*RECTS[:2])
        s = setup_of((('Ébauche', 'poche', {'items': [s1.id]}),
                      ('Finition', 'gravure', {'items': [s2.id], 'link_previous': True})))
        self.assertEqual(L.groups(s, doc), [])

    def test_a_disabled_operation_stays_a_member(self):
        """Règle du 09/12 : ni `enabled`, ni un calque caché ne changent les ensembles (pas de boucle : désactiver une
        opération utilisée ne la sort pas de l'ensemble qu'elle doit suivre)."""
        import itertools
        from vectordrive.cam import linked_sets as L
        doc, (s1, s2) = drawing(*RECTS[:2])
        s = setup_of((('A1', 'poche', {'items': [s1.id]}), ('B1', 'poche', {'items': [s2.id]}),
                      ('A2', 'gravure', {'items': [s1.id], 'link_previous': True}),
                      ('B2', 'gravure', {'items': [s2.id], 'link_previous': True})))
        for states in itertools.product((True, False), repeat=4):
            for o, on in zip(s.operations, states):
                o.enabled = on
            self.assertEqual(L.groups(s, doc), [[0, 2], [1, 3]], states)
        for o in s.operations:
            o.enabled = True
        doc.layers[0].visible = False
        self.assertEqual(L.groups(s, doc), [[0, 2], [1, 3]])                # calque caché : rien ne change
        doc.layers[0].visible = True
        s.operations[0].enabled = False                                    # A1 désactivée, A2 active
        half = L.half_active(s, doc=doc)
        self.assertEqual([[o.name for o in g] for g in half], [['A1', 'A2']])


# --- la place : chaque réglage qui porte la coupe hors des objets ---------------------------------------------------
class Place(unittest.TestCase):
    """« Ébauche » (poche, Ø2, S1 de 0 à 20 en X) et « Finition » ↳ (Ø1, de 50 à 60) : zones de 9 et 7 mm (marge de
    5 mm + 2 Ø) — 29 contre 43, rien ne se touche. Chaque cas porte une coupe plus loin et les lie."""

    FAR = (50, 0, 10, 10)

    def pair(self, rough=None, fin=None, rough_kind='poche', fin_kind='gravure', tool=None, **place):
        from vectordrive.cam import linked_sets as L
        from vectordrive.cam import model
        doc, (s1, s2) = drawing(RECTS[0], self.FAR)
        t = tools() + [model.CamTool(name='Cyl 10', diameter=10.0, number=4)]
        a = dict({'items': [s1.id], 'tool_id': t[3].id if tool == 10 else t[0].id}, **(rough or {}))
        b = dict({'items': [s2.id], 'tool_id': t[1].id, 'link_previous': True}, **(fin or {}))
        s = setup_of((('Ébauche', rough_kind, a), ('Finition', fin_kind, b)), t)
        return L.groups(s, doc, **place) == [[0, 1]]

    def test_apart_by_default(self):
        self.assertFalse(self.pair())

    def test_multicopy(self):
        self.assertTrue(self.pair({'copies_x': 3, 'copies_dx': 25.0}))
        self.assertTrue(self.pair({'copies_x': 3}))                         # pas calculé : 20 + 5 d'écart
        self.assertFalse(self.pair({'copies_y': 2, 'copies_dy': -30.0}))   # vers −Y : toujours ailleurs

    def test_two_diameters_of_the_tool(self):
        self.assertTrue(self.pair(tool=10))                                 # 5 + 2 × 10 = 25 : jusqu'à 45

    def test_the_cutting_body_of_a_cone_or_a_profile(self):
        """Un cône de fiche NeoDrive (Ø 1 mm, D2 = 16) coupe jusqu'à 16 mm de large : finition ↳ à 15 mm, liée
        (5 + 2 × 16 = 37) ; au Ø de la fiche, 7 + 7 = 14 < 15. De même un profil dessiné de rayon 8."""
        from vectordrive.cam import linked_sets as L
        from vectordrive.cam import model
        doc, (s1, s2) = drawing(RECTS[0], (35, 0, 10, 10))
        cone = model.CamTool(name='Cône', kind='conique', diameter=1.0, tip=0.1, angle=30.0, number=4,
                             geometry={'D2': 16.0})
        prof = model.CamTool(name='Profil', kind='profil', diameter=1.0, number=5, profile=[[0.5, 0.0], [8.0, 6.0]])
        flat = model.CamTool(name='Cyl 1 bis', diameter=1.0, number=6)
        t = tools() + [cone, prof, flat]
        for rough, linked in ((cone, True), (prof, True), (flat, False)):
            s = setup_of((('Contour', 'contour', {'items': [s1.id], 'tool_id': rough.id}),
                          ('Finition', 'gravure', {'items': [s2.id], 'tool_id': t[1].id, 'link_previous': True})), t)
            self.assertEqual(L.groups(s, doc) == [[0, 1]], linked, rough.name)

    def test_prismatic_rest_counts_the_earlier_tools(self):
        from vectordrive.cam import linked_sets as L
        from vectordrive.cam import model
        doc, (s0, s1, s2) = drawing((-300, 0, 10, 10), RECTS[0], self.FAR)
        t = tools() + [model.CamTool(name='Cyl 10', diameter=10.0, number=4)]
        lettres = {'items': [s2.id], 'tool_id': t[1].id, 'prism_rest': True}
        s = setup_of((('Gros', 'poche', {'items': [s0.id], 'tool_id': t[3].id}),
                      ('Ébauche', 'poche', {'items': [s1.id], 'tool_id': t[0].id}),
                      ('Lettres', 'prismatique', lettres)), t)
        self.assertEqual(L.groups(s, doc), [[1, 2]])                        # fermées au Ø10 : 25 mm ; « Gros » loin
        s.operations.pop(0)
        self.assertEqual(L.groups(s, doc), [])                              # Ø2 seul : 9 mm

    def test_negative_stock_or_offset(self):
        self.assertTrue(self.pair(fin={'stock': -15.0}))
        self.assertTrue(self.pair({'offset_add': -15.0}))
        self.assertTrue(self.pair(fin={'stock_xy': -15.0}))

    def test_leads(self):
        self.assertTrue(self.pair(fin={'lead_in': 8.0}))
        self.assertTrue(self.pair({'lead_transition': 8.0}))

    def test_surfacing_overhang(self):
        self.assertTrue(self.pair({'extension': 20.0}, rough_kind='surfacage'))

    def test_milled_hole(self):
        self.assertTrue(self.pair({'hole_diameter': 20.0}, rough_kind='percage_fraise'))

    def test_contour_2d_offset(self):
        self.assertTrue(self.pair(fin={'vcarve_offset': -15.0}))

    def test_emboss_around(self):
        self.assertTrue(self.pair({'emboss_side': 'autour', 'emboss_width': 20.0}, rough_kind='fer_dorer'))
        self.assertFalse(self.pair({'emboss_side': 'dedans', 'emboss_width': 20.0}, rough_kind='fer_dorer'))

    def test_corner_loops(self):
        self.assertTrue(self.pair({'corner_loops': True, 'loop_length': 12.0, 'loop_radius': 5.0}))
        self.assertFalse(self.pair({'corner_loops': False, 'loop_length': 12.0, 'loop_radius': 5.0}))

    def test_trochoidal(self):
        self.assertTrue(self.pair({'trochoidal': True, 'troch_width': 20.0}))

    def test_margin_setting_and_place_ignored(self):
        self.assertTrue(self.pair(margin=20.0))
        self.assertFalse(self.pair(margin=0.0))
        self.assertTrue(self.pair(anywhere=True))                           # la règle stricte de l'utilisateur

    def test_a_text_without_outline_is_everywhere(self):
        from vectordrive.cam import linked_sets as L
        from vectordrive.core import geom
        from vectordrive.core.document import Text
        doc, (s1,) = drawing(RECTS[0])
        txt = doc.add(Text(text='AB', size=5.0, matrix=geom.Affine.translation(300.0, 0.0),
                           outline=geom.Path([geom.rect(300, 0, 10, 5)])))
        s = setup_of((('Ébauche', 'poche', {'items': [s1.id]}),
                      ('Finition', 'gravure', {'items': [txt.id], 'link_previous': True})))
        self.assertEqual(L.groups(s, doc), [])                              # son contour, loin
        txt.outline = None                                                  # jamais affiché : partout
        self.assertEqual(L.groups(s, doc), [[0, 1]])

    def test_another_setup_or_a_posed_surface_is_everywhere(self):
        self.assertTrue(self.pair(fin={'setup_face': 'dessous'}))
        self.assertTrue(self.pair(fin={'body3d': 0}))
        self.assertTrue(self.pair({'surface2d': {'layer': 'calque-surface'}}))

    def test_zones_kept_while_the_drawing_does_not_change(self):
        from vectordrive.cam import linked_sets as L
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        doc, (s1,) = drawing(RECTS[0])
        first = L.zones_index(doc)
        self.assertIs(L.zones_index(doc), first)                            # rien de changé : rien de relu
        sh = doc.add(Shape(path=geom.Path([geom.rect(200, 0, 5, 5)]), tool=0))
        again = L.zones_index(doc)
        self.assertIsNot(again, first)
        self.assertIn(sh.id, again[0])


# --- les marques dans la marge -------------------------------------------------------------------------------------
class Marks(unittest.TestCase):

    def test_members_only_one_lane_per_overlapping_set(self):
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
        from vectordrive.ui.linked_frames import BAR, COLORS, HALF, LANE, LinkFrames
        t = QTableWidget(8, 2)
        for r in range(8):
            t.setItem(r, 1, QTableWidgetItem(f'ligne {r}'))
        t.verticalHeader().hide()
        t.resize(300, 400)
        t.show()
        marks = [([0, 3], False), ([1, 4], False), ([5, 6], True)]
        f = LinkFrames(t, lambda: marks)
        app.processEvents()
        self.assertEqual([(rows, lane) for rows, _c, lane in f.sets()], [([0, 3], 0), ([1, 4], 1), ([5, 6], 0)])
        self.assertEqual([c for _r, c, _l in f.sets()], [COLORS[0], COLORS[1], HALF])
        bars = f.rects()
        self.assertEqual(len(bars), 5)                                      # 0, 3 ; 1, 4 ; 5-6 d'un tenant
        row = {r: t.visualRect(t.model().index(r, 0)) for r in range(8)}
        tops = sorted((b.left(), b.top()) for b, _c in bars)
        self.assertEqual(tops, sorted([(0, row[0].top()), (0, row[3].top()), (LANE, row[1].top()),
                                       (LANE, row[4].top()), (0, row[5].top())]))
        self.assertTrue(all(b.width() == BAR for b, _c in bars))
        dashes = f.dashes()                                                 # par-dessus les lignes non membres
        self.assertEqual(sorted((x, a, b) for x, a, b, _c in dashes),
                         sorted([(BAR // 2, row[0].bottom() + 1, row[3].top() - 1),
                                 (LANE + BAR // 2, row[1].bottom() + 1, row[4].top() - 1)]))
        tinted = {r for r in range(8) for q, _c in f.tints() if q.top() <= row[r].center().y() <= q.bottom()}
        self.assertEqual(tinted, {0, 1, 3, 4, 5, 6})                       # 2 et 7 : pas de fond
        img = t.grab().toImage()
        vp = t.viewport().geometry()
        c0 = img.pixelColor(vp.left(), vp.top() + row[3].center().y())      # la barre de la 1re, ligne 3
        self.assertGreater(c0.blue(), c0.green() + 40)
        c2 = img.pixelColor(vp.left(), vp.top() + row[2].center().y())      # ligne 2 : rien (le pointillé est au
        self.assertLess(abs(c2.blue() - c2.green()), 40)                   # milieu de la voie)
        t.close()
        t.deleteLater()


# --- le panneau FAO ------------------------------------------------------------------------------------------------
def option(view, index):
    opt = QStyleOptionViewItem()
    view.initViewItemOption(opt)
    opt.rect = view.visualRect(index)
    return opt


def release(view, pt):
    return QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(pt), QPointF(view.viewport().mapToGlobal(pt)),
                       Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)


class Base(unittest.TestCase):
    """Deux pièces entrelacées et un repère entre elles : « Ébauche » (S1), « Ébauche 2 » (S2), « Repère » (S3),
    « Finition » ↳ (S1), « Finition 2 » ↳ (S2). Ensembles : [0, 3] et [1, 4] ; le repère n'en est pas."""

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
        sh = [doc.add(Shape(path=geom.Path([geom.rect(*r)]), tool=0)) for r in RECTS]
        s = self.p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.post = 'essai'
        where = (sh[0], sh[1], sh[2], sh[0], sh[1])
        s.operations = [model.Operation(name=n, kind='gravure', tool_id=tool.id, items=[x.id],
                                        depth=0.4 if n.startswith('Finition') else 0.2,
                                        link_previous=n.startswith('Finition'))
                        for n, x in zip(NAMES, where)]
        self.p._fill_posts()
        self.p.save(s)

    def close(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def written(self) -> list:
        text = ''.join(t for _n, t in self.p.program_preview()['files'])
        return [n for n in self.names() if f'({n})' in text]

    def names(self) -> list:
        return [o.name for o in self.p.setup().operations]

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
        self.assertTrue(all(tp.moves for tp in self.p.toolpaths))
        self.assertEqual(self.written(), list(NAMES))


class Panel(Computed):

    def test_members_marked_named_in_the_tip(self):
        from vectordrive.ui.linked_frames import COLORS, LANE
        p = self.p
        app.processEvents()
        self.assertEqual(p._op_marks, [([0, 3], False), ([1, 4], False)], 'avant : un seul ensemble [2, 3, 4]')
        self.assertEqual([(rows, lane) for rows, _c, lane in p.ops_frames.sets()], [([0, 3], 0), ([1, 4], 1)])
        bars = p.ops_frames.rects()
        self.assertEqual(sorted((b.left(), c) for b, c in bars),
                         sorted([(0, COLORS[0]), (0, COLORS[0]), (LANE, COLORS[1]), (LANE, COLORS[1])]))
        self.assertEqual(len(p.ops_frames.dashes()), 2)
        tip = p.ops.item(0, 0).toolTip()
        self.assertIn('Ensemble lié (barre de couleur à gauche) : « Ébauche », « Finition »', tip)
        self.assertIn('n’en est pas et ne bascule pas', tip)
        self.assertIn('« Ébauche 2 », « Finition 2 »', p.ops.item(4, 0).toolTip())
        self.assertNotIn('Ensemble lié', p.ops.item(2, 0).toolTip())       # le repère : pas membre
        self.assertEqual(p._path_marks, [([0, 3], False), ([1, 4], False)])  # la liste des parcours aussi
        p._sync_sets()                                                      # refait : la bulle n'est pas doublée
        self.assertEqual(p.ops.item(0, 0).toolTip().count('Ensemble lié'), 1)
        self.assertIn('là où elles passent', tip)

    def test_same_colour_in_both_lists(self):
        from vectordrive.ui.linked_frames import COLORS
        p = self.p
        ops = p.setup().operations
        p.remove_op_paths(ops[0])                                           # le 1er ensemble sans parcours
        p.remove_op_paths(ops[3])
        p._sync_sets()
        self.assertEqual(p._path_marks, [([], False), ([0, 2], False)], 'relecture : rang décalé')
        self.assertEqual([c for _r, c, _l in p.paths_frames.sets()], [COLORS[1]])   # celle de la liste des opérations
        self.assertEqual(dict((tuple(r), c) for r, c, _l in p.ops_frames.sets())[(1, 4)], COLORS[1])

    def test_the_operation_in_between_does_not_switch(self):
        self.click_power(3)                                                 # « Finition »
        self.assertEqual(self.enabled(), [False, True, True, False, True], 'avant : le repère basculait')
        self.assertEqual(self.written(), ['Ébauche 2', 'Repère', 'Finition 2'])
        self.assertIn('2 opérations mises à l’arrêt ensemble', self.p.link_note)
        self.click_power(0)
        self.assertEqual(self.enabled(), [True] * 5)
        self.assertEqual(self.written(), list(NAMES))

    def test_interleaved_sets_switch_apart(self):
        p = self.p
        self.click_power(1)                                                 # « Ébauche 2 »
        self.assertEqual(self.enabled(), [True, False, True, True, False])
        p._reselect([2, 3])                                                 # le repère et la finition choisis
        self.assertFalse(p.switch_chosen())
        self.assertEqual(self.enabled(), [False, False, False, False, False])
        m = p._multi_menu(exec_menu=False)                                  # l'ébauche suit : dit dans le menu
        self.assertTrue(any('choisi qu’en partie' in a.text() for a in m.actions()))
        m.deleteLater()

    def test_a_disabled_member_keeps_the_link(self):
        from vectordrive.cam import linked_sets as L
        p = self.p
        self.click_power(0)                                                 # l'ébauche (utilisée) désactivée
        self.assertEqual(self.enabled(), [False, True, True, False, True])
        self.assertEqual(L.groups(p.setup(), p.doc), [[0, 3], [1, 4]])      # toujours membre
        self.assertEqual(p._op_marks, [([0, 3], False), ([1, 4], False)])
        self.click_power(3)                                                 # la finition : l'ébauche revient
        self.assertEqual(self.enabled(), [True] * 5)
        self.assertEqual(self.written(), list(NAMES))

    def test_one_undo_step(self):
        w = self.w
        steps = len(w._undo)
        self.click_power(4)
        self.assertEqual(self.enabled(), [True, False, True, True, False])
        self.assertEqual(len(w._undo), steps + 1)
        w.undo()
        self.assertEqual(self.enabled(), [True] * 5)
        self.assertEqual(self.written(), list(NAMES))

    def test_the_3d_view_list(self):
        p3 = self.w._ensure_panel3d()
        lst = p3.ops_list
        lst.fill()
        fin = self.p.setup().operations[3]
        row = next(lst.tree.topLevelItem(i) for i in range(lst.tree.topLevelItemCount())
                   if lst.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == fin.id)
        row.setCheckState(0, Qt.CheckState.Unchecked)                      # la finition décochée là-bas
        self.assertEqual(self.enabled(), [False, True, True, False, True], 'avant : le repère suivait')
        app.processEvents()
        checks = [lst.tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked
                  for i in range(lst.tree.topLevelItemCount())]
        self.assertEqual(checks, [False, True, True, False, True])

    def test_the_assistant(self):
        import json
        from vectordrive.agent.tools import ToolSet
        ops = self.p.setup().operations
        steps = len(self.w._undo)
        got = json.loads(ToolSet(self.w, extended=True).call(
            'cam_edit_operation', {'id': ops[3].id, 'enabled': False})[0]['text'])
        self.assertEqual(self.enabled(), [False, True, True, False, True])
        self.assertEqual(got['linked_set']['switched'], [{'id': ops[0].id, 'name': 'Ébauche'}],
                         'avant : le repère et la finition 2 aussi')
        self.assertEqual(len(self.w._undo), steps + 1)
        self.assertEqual(self.written(), ['Ébauche 2', 'Repère', 'Finition 2'])


class Instruction(Computed):
    """Un arrêt entre l'ébauche 2 et le repère : ni membre, ni basculé."""

    def setUp(self):
        super().setUp()
        from vectordrive.cam import model
        s = self.p.setup()
        s.operations.insert(2, model.Operation(name='Arrêt', kind='instruction', instruction='message',
                                               params={'message': 'Contrôle'}))
        self.p.save(s)
        self.p.compute()

    def test_neither_member_nor_switched(self):
        p = self.p
        self.assertEqual(p._op_marks, [([0, 4], False), ([1, 5], False)])
        self.click_power(4)                                                 # « Finition »
        self.assertEqual(self.enabled(), [False, True, True, True, False, True])
        self.assertNotIn('Ensemble lié', p.ops.item(2, 0).toolTip())


class OldFile(Base):
    """Un dessin d'avant : l'ébauche désactivée, sa finition active ; l'autre pièce entière."""

    def setUp(self):
        super().setUp()
        s = self.p.setup()
        s.operations[0].enabled = False
        self.p.save(s)
        self.p.compute()

    def test_said_with_its_members_only(self):
        from vectordrive.cam import preflight as PF
        p = self.p
        self.assertEqual(self.enabled(), [False, True, True, True, True])   # pas corrigé en silence
        self.assertEqual(p._op_marks, [([0, 3], True), ([1, 4], False)])    # orangé : celui-ci seul
        self.assertIn('⚠ Ensemble lié à moitié actif : « Ébauche », « Finition » —', p.info.text(),
                      'avant : « Repère » dedans')
        rep = PF.inspect(self.w.canvas.doc, p.setup(), p._writable(p.checked_paths()), all_paths=p.toolpaths)
        half = [t for lv, t in rep.notes if lv == PF.ATTENTION and 'Ensemble lié à moitié actif' in t]
        self.assertEqual(len(half), 1)
        self.assertIn('« Ébauche », « Finition » —', half[0])
        self.assertIn('marquées d’une barre de couleur', p.info.text())       # plus de « lignes encadrées »
        rep = PF.inspect(self.w.canvas.doc, p.setup(), p._writable(p.checked_paths()), all_paths=p.toolpaths,
                         linked={'anywhere': True})                         # place ignorée : un seul ensemble
        half = [t for lv, t in rep.notes if lv == PF.ATTENTION and 'Ensemble lié à moitié actif' in t]
        self.assertEqual(len(half), 1)
        self.assertIn('« Repère »', half[0])


class Options(Base):
    """F10 › FAO : la marge et « Lier sans tenir compte de la place »."""

    def test_margin_and_place_ignored(self):
        from vectordrive.ui.options import BY_KEY, value
        p, st = self.p, self.w.settings
        self.assertIn('fao/liens_marge', BY_KEY)
        self.assertEqual(value(st, 'fao/liens_marge'), 5.0)
        self.assertFalse(value(st, 'fao/liens_partout'))
        p._sync_sets()
        self.assertEqual(p._op_marks, [([0, 3], False), ([1, 4], False)])
        self.addCleanup(st.remove, 'fao/liens_partout')
        st.setValue('fao/liens_partout', True)
        p._sync_sets()
        self.assertEqual(p._op_marks, [([0, 1, 2, 3, 4], False)])           # toutes les opérations utilisées
        self.click_power(2)                                                 # le repère : utilisé, il suit
        self.assertEqual(self.enabled(), [False] * 5)
        st.remove('fao/liens_partout')
        self.addCleanup(st.remove, 'fao/liens_marge')
        st.setValue('fao/liens_marge', 200.0)
        p._sync_sets()
        self.assertEqual(p._op_marks, [([0, 1, 2, 3, 4], False)])
        st.setValue('fao/liens_marge', 5.0)
        p._sync_sets()
        self.assertEqual(p._op_marks, [([0, 3], False), ([1, 4], False)])

    def test_marks_follow_the_setting_and_the_drawing(self):
        """F10 › OK (`apply_options`) ou une forme déplacée (`documentChanged`) : les marques sont refaites tout de
        suite, comme la bascule qui relit la règle (sans attendre un autre remplissage du panneau)."""
        from vectordrive.core import geom
        p, st, w = self.p, self.w.settings, self.w
        p._sync_sets()
        self.assertEqual(p._op_marks, [([0, 3], False), ([1, 4], False)])
        self.addCleanup(st.remove, 'fao/liens_partout')
        st.setValue('fao/liens_partout', True)
        w.apply_options()
        self.assertEqual(p._op_marks, [([0, 1, 2, 3, 4], False)])
        st.remove('fao/liens_partout')
        w.apply_options()
        self.assertEqual(p._op_marks, [([0, 3], False), ([1, 4], False)])
        s2 = w.canvas.doc.find(p.setup().operations[1].items[0])
        s2.path = geom.Path([geom.rect(30, 0, 20, 14)])                    # S2 à 10 mm de S1 : les pièces se lient
        w.canvas.documentChanged.emit()
        self.assertEqual(p._op_marks, [([0, 1, 3, 4], False)])             # le repère, à 46 mm, reste à part


class FromScratch(Base):
    """Rien de calculé : l'assistant calcule les membres sans parcours, et eux seuls."""

    def test_the_assistant_computes_the_members_only(self):
        import json
        from unittest import mock
        from vectordrive.agent.tools import ToolSet
        p = self.p
        ops = p.setup().operations
        ToolSet(self.w, extended=True).call('cam_edit_operation', {'id': ops[3].id, 'enabled': False})
        self.assertEqual(self.enabled(), [False, True, True, False, True])
        with mock.patch.object(p, 'compute_op', wraps=p.compute_op) as calc:
            got = json.loads(ToolSet(self.w, extended=True).call(
                'cam_edit_operation', {'id': ops[3].id, 'enabled': True})[0]['text'])
        self.assertEqual(self.enabled(), [True] * 5)
        self.assertEqual([c.args[0].name for c in calc.call_args_list], ['Ébauche', 'Finition'])
        self.assertEqual(got['linked_set']['switched'], [{'id': ops[0].id, 'name': 'Ébauche'}])
        self.assertEqual(self.written(), ['Ébauche', 'Finition'])


if __name__ == '__main__':
    unittest.main()
