"""Round « rcombine » (relecture du 19/12) : Combiner, Englobants, Décombiner et Dégrouper ne retirent rien du dessin,
chaque pièce garde ce qui lui est propre (calque, outil, couleur, nom, état masqué ou verrouillé, pontets), et une
opération FAO faite par objets suit les objets qui remplacent les siens, sans jamais usiner plus que ce qu'elle visait.
Dessins fabriqués ici."""
import copy
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcombine.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import (Document, Group, Image, Layer, Shape, Text, own_color,  # noqa: E402
                                       set_own_color)
from vectordrive.core.geom import Affine, Path  # noqa: E402

RED, BLUE = '#c01010', '#1010c0'


def box(x=0.0, y=0.0, s=10.0, color='', **kw) -> Shape:
    sh = Shape(path=Path([geom.rect(x, y, s, s)]), **kw)
    if color:
        set_own_color([sh], color)
    return sh


def two(x=0.0, y=0.0, **kw) -> Shape:
    """Deux carrés séparés dans une forme."""
    return Shape(path=Path([geom.rect(x, y, 4, 4), geom.rect(x + 8, y, 4, 4)]), **kw)


def line(*points, **kw) -> Shape:
    return Shape(path=Path([geom.polyline(list(points), False)]), **kw)


def picture() -> Image:
    return Image(data=b'', fmt='png', matrix=Affine(5, 0, 0, 5, 60, 60))


class Base(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.cam = self.w.cam_panel

    def tearDown(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()

    def new(self, *layers) -> list:
        """Un dessin neuf : une liste d'objets par calque."""
        doc = Document()
        self.w.canvas.set_document(doc)
        self.w._undo.clear()
        self.w._redo.clear()
        while len(doc.layers) < len(layers):
            doc.layers.append(Layer(name=f'calque {len(doc.layers)}'))
        for L, items in zip(doc.layers, layers):
            L.items = list(items)
        return doc.layers

    def top(self) -> list:
        return [it for L in self.w.canvas.doc.layers for it in L.items]

    def run_on(self, name: str, *items) -> list:
        self.w.canvas.select(list(items))
        getattr(self.w, name)()
        return self.top()

    def state(self):
        """Tout ce qu'annuler doit rendre : objets de chaque calque, réglages FAO."""
        def one(it):
            kids = [one(ch) for ch in it.children] if isinstance(it, Group) else repr(getattr(it, 'path', ''))
            return it.id, it.name, it.tool, it.visible, it.locked, repr(sorted(it.extra.items())), kids
        doc = self.w.canvas.doc
        return [[one(it) for it in L.items] for L in doc.layers], copy.deepcopy(doc.extra.get('fao'))

    def operation(self, *items, kind='gravure', **kw) -> None:
        doc = self.w.canvas.doc
        s = self.cam.setup()
        s.operations[:] = [model.Operation(name='à la main', kind=kind, items=[it.id for it in items], **kw)]
        model.store(doc, s)

    def items(self, rank: int = 0) -> list:
        return list(self.cam.setup().operations[rank].items)

    def cuts(self, rank: int = 0) -> set:
        """Contours usinés par l'opération : leurs boîtes."""
        doc = self.w.canvas.doc
        return {tuple(round(v, 3) + 0.0 for v in c.bbox())
                for it in strategies.source_items(doc, self.cam.setup().operations[rank])
                if getattr(it, 'path', None) for c in it.path.contours}

    def said(self) -> str:
        return self.w.statusBar().currentMessage()


class RienNePart(Base):
    """1. Images et textes sans tracé."""

    def test_combiner_et_englobants(self):
        for name in ('combine_items', 'combine_nested_items'):
            a, b, img, txt = box(), box(20), picture(), Text(text='')
            g = Group(children=[box(40), picture()], visible=True)
            self.new([a, img], [txt, b, g])
            now = self.run_on(name, a, img, txt, b, g)
            self.assertEqual(sum(isinstance(it, Image) for it in now), 2, name)
            self.assertIn(txt.id, [it.id for it in now], name)
            first, second = (L.items for L in self.w.canvas.doc.layers[:2])
            self.assertIn(img.id, [it.id for it in first], name)        # chacun dans son calque
            self.assertIn(txt.id, [it.id for it in second], name)
            self.assertEqual({id(s) for s in self.w.canvas.selection}, {id(it) for it in now}, name)
            self.w.undo()
            self.assertEqual(len(self.top()), 5, name)

    def test_image_masquee_d_un_groupe_masque(self):
        g = Group(children=[box(20), picture()], visible=False, locked=True)
        a, top = box(), Group(children=[box(40), g])     # (un objet verrouillé n'est choisi qu'avec son groupe)
        self.new([a, top])
        img = next(it for it in self.run_on('combine_items', a, top) if isinstance(it, Image))
        self.assertEqual((img.visible, img.locked), (False, True))
        self.assertTrue(g.children[1].visible)           # l'objet d'avant, tenu par l'annulation, n'est pas touché


class CeQuiEstPropre(Base):
    """2. Couleur, calque, outil, nom."""

    def test_combiner_garde_la_couleur(self):
        a, b = box(color=RED, tool=2, name='fond'), box(20, color=BLUE)
        self.new([a, b])
        sh, = self.run_on('combine_items', a, b)
        self.assertEqual((own_color(sh), sh.tool, sh.name, len(sh.path.contours)), (RED, 2, 'fond', 2))

    def test_englobants_chaque_piece_la_sienne(self):
        a, hole = box(0, 0, 10, RED, tool=1, name='un'), box(2, 2, 3, BLUE, tool=5)
        b = box(20, 0, 10, BLUE, tool=3, name='deux')
        self.new([a, hole], [b])
        self.run_on('combine_nested_items', a, hole, b)
        (one,), (other,) = (L.items for L in self.w.canvas.doc.layers[:2])
        self.assertEqual((own_color(one), one.tool, one.name, len(one.path.contours)), (RED, 1, 'un', 2))
        self.assertEqual((own_color(other), other.tool, other.name, len(other.path.contours)), (BLUE, 3, 'deux', 1))

    def test_le_trou_d_un_autre_calque_va_dans_son_contour(self):
        hole, a = box(2, 2, 3, BLUE, tool=5), box(0, 0, 10, RED, tool=1)
        self.new([hole], [a])
        self.run_on('combine_nested_items', hole, a)
        first, second = (L.items for L in self.w.canvas.doc.layers[:2])
        self.assertEqual((first, len(second)), ([], 1))
        self.assertEqual((own_color(second[0]), second[0].tool, len(second[0].path.contours)), (RED, 1, 2))

    def test_pontets_avec_leur_contour(self):
        """Décombiner, Englobants : chaque pontet va au contour qui le porte ; Combiner les garde tous."""
        def marked():
            sh = two()
            sh.extra['tabs_xy'] = [[2.0, 0.0], [10.0, 4.0]]
            sh.extra['start_xy'] = [[12.0, 2.0]]
            return sh
        for name in ('uncombine_items', 'combine_nested_items', 'explode_step'):
            sh = marked()
            self.new([sh])
            left, right = sorted(self.run_on(name, sh), key=lambda s: s.path.bbox()[0])
            self.assertEqual((left.extra.get('tabs_xy'), left.extra.get('start_xy')), ([[2.0, 0.0]], None), name)
            self.assertEqual((right.extra.get('tabs_xy'), right.extra.get('start_xy')),
                             ([[10.0, 4.0]], [[12.0, 2.0]]), name)
        sh, other = marked(), box(40)
        other.extra['tabs_xy'] = [[45.0, 0.0]]
        self.new([sh, other])
        now, = self.run_on('combine_items', sh, other)
        self.assertEqual(now.extra['tabs_xy'], [[2.0, 0.0], [10.0, 4.0], [45.0, 0.0]])
        self.assertEqual(sh.extra['tabs_xy'], [[2.0, 0.0], [10.0, 4.0]])


class OperationSuit(Base):
    """3. Une opération « par objets » suit les nouveaux objets."""

    def follows(self, name, chosen, before, after):
        """`name` sur `chosen`, l'opération portant sur `before` : elle porte ensuite sur `after(objets)` ; annuler et
        refaire rendent exactement l'un et l'autre."""
        self.operation(*before)
        was = self.state()
        n = len(self.w._undo)
        now = self.run_on(name, *chosen)
        self.assertEqual(len(self.w._undo), n + 1, name)                # un seul pas
        self.assertEqual(sorted(self.items()), sorted(it.id for it in after(now)), name)
        done = self.state()
        for _ in range(2):
            self.w.undo()
            self.assertEqual(self.state(), was, name)
            self.w.redo()
            self.assertEqual(self.state(), done, name)

    def test_decombiner_et_eclater(self):
        for name in ('uncombine_items', 'explode_step'):
            a, b = two(), box(40)
            self.new([a, b])
            self.follows(name, [a], [a], lambda now: [it for it in now if it.id != b.id])

    def test_degrouper(self):
        g, b = Group(children=[box(), Group(children=[box(20)])]), box(40)
        self.new([g, b])
        self.follows('ungroup', [g], [g, b], lambda now: now)

    def test_combiner_et_englobants_tout_vise(self):
        for name in ('combine_items', 'combine_nested_items'):
            a, b, c = box(), box(2, 2, 3), box(40)
            self.new([c, a, b])
            self.follows(name, [a, b], [a, b], lambda now: [it for it in now if it.id != c.id])
            self.assertNotIn('rechoisir', self.said())

    def test_l_objet_choisi_dans_un_groupe(self):
        inner = two()
        g, b = Group(children=[inner, box(60)]), box(40)
        self.new([g, b])
        self.follows('uncombine_items', [g], [inner],
                     lambda now: [it for it in now if it.id != b.id and it.path.bbox()[0] < 20])

    def test_operation_sans_rapport_et_pas_allege(self):
        """Une opération sur un autre objet ne bouge pas, et le pas d'annulation ne porte pas la FAO."""
        a, b = two(), box(40)
        self.new([a, b])
        self.operation(b)
        self.run_on('uncombine_items', a)
        self.assertEqual(self.items(), [b.id])
        self.assertNotIn('fao', self.w._undo[-1][7])

    def test_parcours_a_recalculer(self):
        a, b = two(), box(40)
        self.new([a, b])
        self.w.canvas.select([a])
        op = self.cam.new_operation('decoupe', exec_dialog=False)
        self.assertEqual(op.items or [a.id], [a.id])
        s = self.cam.setup()
        s.operations[0].items = [a.id]
        self.cam.save(s)
        self.cam.compute()
        self.assertTrue(any(t.moves for t in self.cam.toolpaths))
        self.assertFalse(self.cam.outdated())
        self.run_on('uncombine_items', a)
        self.assertTrue(self.cam.outdated())
        self.cam.compute()                               # les mêmes contours, portés par deux objets : toujours usinés
        self.assertEqual(sorted(self.items()), sorted(it.id for it in self.top() if it.id != b.id))
        self.assertTrue(any(t.moves for t in self.cam.toolpaths))


class JamaisPlus(Base):
    """Seconde relecture : une opération n'usine jamais plus que ce qu'elle visait."""

    def alone(self, name, a, b, aimed, other=None, kind='gravure'):
        """`name` sur a et b, l'opération ne visant que `aimed` (et `other`, à part)."""
        self.new([x for x in (a, b, other) if x is not None])
        self.operation(*[x for x in (aimed, other) if x is not None], kind=kind)
        was = self.state()
        self.run_on(name, a, b)
        self.assertIn('à la main : contours à rechoisir', self.said(), name)
        self.assertTrue(self.items(), name)              # jamais vide : ce serait tout le dessin
        got = self.cuts()
        self.w.undo()
        self.assertEqual(self.state(), was, name)
        return got

    def test_une_partie_seulement(self):
        for name in ('combine_items', 'combine_nested_items'):
            a, b = box(), box(2, 2, 3)
            self.assertEqual(self.alone(name, a, b, b), set(), name)
            self.assertEqual(self.alone(name, a, b, a), set(), name)
            rest = {(40.0, 0.0, 50.0, 10.0)}             # gravure : le reste s'usine toujours
            self.assertEqual(self.alone(name, a, b, b, other=box(40)), rest, name)

    def test_decoupe_et_gravure(self):
        """Combiner la forme découpée et la forme gravée : ni l'une ni l'autre n'est ensuite découpée ET gravée."""
        a, b = box(), box(20)
        self.new([a, b])
        s = self.cam.setup()
        s.operations[:] = [model.Operation(name='Découpe', kind='decoupe', items=[a.id]),
                           model.Operation(name='Gravure', kind='gravure', items=[b.id])]
        model.store(self.w.canvas.doc, s)
        self.run_on('combine_items', a, b)
        self.assertEqual((self.cuts(0), self.cuts(1)), (set(), set()))
        self.assertIn('Découpe, Gravure : contours à rechoisir', self.said())

    def test_objet_masque(self):
        hidden = box(60, visible=False)
        g, b = Group(children=[box(), hidden]), box(20)
        self.new([g, b])
        self.operation(g, b)
        self.run_on('combine_items', g, b)
        self.assertEqual(self.cuts(), set())
        self.assertIn('contours à rechoisir', self.said())

    def test_poche_dont_l_ilot_part(self):
        """Poche sur un cadre et son îlot ; l'îlot fondu ailleurs, elle ne doit pas vider l'îlot."""
        frame, island, other = box(0, 0, 40), box(10, 10, 20), box(60)
        self.assertEqual(self.alone('combine_items', island, other, island, other=frame, kind='poche'), set())

    def test_un_morceau_refuse_refuse_tout(self):
        """Cadre à trou visé par une poche, un contour étranger entre les deux : Englobants en fait deux formes, et la
        poche ne doit pas passer dans le trou."""
        frame = Shape(path=Path([geom.rect(0, 0, 40, 40), geom.rect(10, 10, 10, 10)]))
        self.assertEqual(self.alone('combine_nested_items', frame, box(5, 5, 20), frame, kind='poche'), set())

    def test_groupe_vide(self):
        g, b = Group(children=[]), box(40)
        self.new([g, b])
        self.operation(g)
        self.run_on('ungroup', g)
        self.assertEqual((self.items(), self.cuts()), ([g.id], set()))
        g = Group(children=[])
        a = box()
        self.new([a, g, b])
        self.operation(g)
        self.run_on('combine_items', a, g, b)
        self.assertEqual((self.items(), self.cuts()), ([g.id], set()))

    def test_annuler_garde_le_travail_fait_apres(self):
        for name, a in (('uncombine_items', two()), ('ungroup', Group(children=[box(), box(20)]))):
            b = box(40)
            self.new([a, b])
            self.operation(a, depth=.2)
            self.run_on(name, a)
            s = self.cam.setup()
            s.operations[0].depth = .7
            s.operations.append(model.Operation(name='après', kind='gravure', items=[b.id]))
            self.cam.save(s)
            followed = self.items()
            self.w.undo()                                # (23/12 : ce travail est un pas à lui, défait d'abord)
            got = self.cam.setup().operations
            self.assertEqual([(o.name, o.depth) for o in got], [('à la main', .2)], name)
            self.assertEqual(got[0].items, followed, name)
            self.w.undo()
            got = self.cam.setup().operations
            self.assertEqual([(o.name, o.depth, o.items) for o in got], [('à la main', .2, [a.id])], name)
            self.w.redo()
            self.w.redo()
            got = self.cam.setup().operations
            self.assertEqual(([o.name for o in got], got[0].depth, got[0].items),
                             (['à la main', 'après'], .7, followed), name)

    def test_choisi_dans_un_groupe(self):
        """Un objet choisi à l'intérieur d'un groupe n'est pas remplacé : l'opération non plus, et rien ne se perd."""
        x, b = two(), box(40)
        g = Group(children=[x, box(60)])
        for name in ('uncombine_items', 'explode_step', 'combine_items', 'combine_nested_items'):
            self.new([g, b])
            self.operation(x)
            self.run_on(name, x)
            self.assertEqual(self.items(), [x.id], name)
            self.new([g, b, box(80)])
            self.run_on(name, x, b, self.top()[2])
            n = sum(len(leaf.path.contours) for leaf in self.w.canvas.doc.iter_leaves())
            self.assertEqual(n, 5, name)

    def test_meme_identifiant(self):
        """Décomposer fait quatre traits, tous visés : deux combinés, les deux autres restent usinés."""
        a = box()
        self.new([a])
        self.operation(a)
        self.run_on('explode_items', a)
        before = self.cuts()
        t = self.top()
        self.run_on('combine_items', t[0], t[2])
        self.assertEqual((len(before), self.cuts()), (4, before))
        self.assertEqual(set(self.items()), {x.id for x in self.top()})

    def test_raccordements(self):
        a, b = line((0, 0), (10, 0)), line((15, 5), (15, 20))
        for aimed, follows in (([a], False), ([b], False), ([a, b], True)):
            for curve in (False, True):
                self.new([a, b])
                self.operation(*aimed)
                self.w.canvas.select([a, b])
                if curve:
                    self.w.blend_curve_dialog({'smooth': False, 'join': True})
                else:
                    with mock.patch('vectordrive.ui.dialogs.ParamsDialog') as D:
                        D.return_value.exec.return_value = 1
                        D.return_value.result_params.return_value = mock.Mock(radius=2.0)
                        self.w.blend_dialog()
                now, = self.top()
                case = (len(aimed), aimed[0] is a, curve)
                self.assertEqual(self.items() == [now.id], follows, case)
                self.assertEqual(len(self.cuts()), int(follows), case)
                self.assertEqual('rechoisir' in self.said(), not follows, case)
                self.w.undo()
                self.assertEqual(self.items(), [it.id for it in aimed], case)
                self.assertNotIn('rechoisir', self.said())                   # annulé : plus rien à rechoisir

    def test_enveloppe_par_courbes(self):
        a, b, frame = box(), box(20), box(0, 0, 40)
        for aimed in ([a], [a, b]):
            self.new([a, b, frame])
            self.operation(*aimed)
            self.w.canvas.select([a, b, frame])
            g, = self.w.envelope_curves(turn=0, keep=True)
            self.assertEqual(self.items(), [g.id] if len(aimed) == 2 else [a.id])
            self.assertEqual('rechoisir' in self.said(), len(aimed) == 1)
            self.assertEqual(bool(self.cuts()), len(aimed) == 2)

    def test_surfacage_sans_ses_objets(self):
        """Les objets choisis ne sont plus là : la plaque entière n'est pas surfacée à leur place."""
        from vectordrive.core.document import Plate
        a, b = box(), box(20)
        self.new([a, b])
        self.w.canvas.doc.plate = Plate(width=200, height=100)
        self.operation(a, kind='surfacage')
        self.assertEqual(self.facing(), 10.0)
        self.run_on('combine_items', a, b)
        self.assertEqual(self.facing(), 0.0)

    def faced(self) -> set:
        """Rectangles surfacés : (x, y, largeur, hauteur)."""
        s = self.cam.setup()
        if not s.tools:
            s.tools.append(model.CamTool(name='f1', diameter=1.0))
        op = s.operations[0]
        op.tool_id, op.extension = s.tools[0].id, 0.0
        tp = strategies.compute(self.w.canvas.doc, s, op)
        self.warned = tp.warnings
        return {tuple(round(c[k], 3) for k in ('x', 'y', 'width', 'height')) for c in tp.cycles}

    def test_surfacage_de_deux_plaques(self):
        """Deux plaques espacées fondues en une forme : l'espace entre elles n'est pas surfacé."""
        a, b = box(0, 0, 20), box(80, 0, 20)
        self.new([a, b])
        self.operation(a, b, kind='surfacage')
        self.assertEqual(self.faced(), {(10, 10, 20, 20), (90, 10, 20, 20)})
        was = self.state()
        self.run_on('combine_items', a, b)
        self.assertEqual(self.faced(), set())
        self.assertEqual(self.warned, ['surfaçage : aucun objet choisi à surfacer (absent, masqué ou sans contour)'])
        self.assertIn('à la main : contours à rechoisir', self.said())
        self.w.undo()
        self.assertEqual(self.state(), was)
        self.run_on('combine_nested_items', *self.top())         # chacune reste une forme : suivies
        self.assertEqual(len(self.faced()), 2)
        self.assertNotIn('rechoisir', self.said())

    def test_surfacage_et_raccord(self):
        """Deux traits joints : même règle, la forme jointe n'étend pas le surfaçage."""
        from PySide6.QtWidgets import QDialog
        a, b = line((0, 0), (10, 0)), line((40, 30), (40, 60))
        self.new([a, b])
        self.operation(a, b, kind='surfacage')
        self.w.canvas.select([a, b])
        with mock.patch.object(QDialog, 'exec', return_value=1):
            self.assertTrue(self.w.blend_curve_dialog({'smooth': False, 'join': True}))
        self.assertEqual(self.faced(), set())
        self.assertIn('à la main : contours à rechoisir', self.said())

    def test_trous_changes(self):
        """Perçages et taraudage : nommés dès que leurs trous changent, en moins ou en plus ; jamais sinon."""
        def hole(x, r=1.5):
            return Shape(path=Path([geom.circle((x, 10), r)]))
        for kind in ('percage', 'percage_fraise', 'taraudage', 'chanfrein'):
            a, b = hole(10), hole(40)
            self.new([a, b])
            self.operation(a, b, kind=kind)
            self.run_on('combine_items', a, b)           # une forme à deux cercles n'est plus un trou
            self.assertIn('à la main : trous changés, à vérifier', self.said(), kind)
            self.w.undo()
            self.assertNotIn('trous changés', self.said(), kind)
            self.run_on('combine_nested_items', *self.top())     # chacun reste un cercle
            self.assertNotIn('trous changés', self.said(), kind)
            ring = Shape(path=Path([geom.circle((10, 10), 8), geom.circle((10, 10), 3)]))
            self.new([ring])
            self.operation(ring, kind=kind)
            self.run_on('uncombine_items', ring)
            self.assertIn('à la main : trous changés, à vérifier', self.said(), kind)
            self.assertNotIn('rechoisir', self.said(), kind)

    # --- avant l'usinage ---------------------------------------------------------------------------------------------
    def checked(self) -> tuple:
        """(avis de la vérification qui nomment l'opération et ses objets disparus, les mêmes de la sûreté)."""
        from vectordrive.cam import preflight as PF
        s, doc = self.cam.setup(), self.w.canvas.doc
        if not s.tools:
            s.tools.append(model.CamTool(name='f1', diameter=1.0))
        for op in s.operations:
            op.tool_id = s.tools[0].id
        tps = strategies.compute_all(doc, s)
        return ([n for n in PF.inspect(doc, s, tps, all_paths=tps).notes if '« à la main »' in n[1]],
                [t for t in PF.safety(doc, s, tps, all_paths=tps) if '« à la main »' in t])

    def test_dit_avant_l_usinage(self):
        """Le message de la barre d'état passe : la vérification le redit, une seule fois ; bloquant si l'opération
        n'usine plus rien. (Vrai aussi avec l'avis « opération sans contour » d'un autre round.)"""
        a, b, c = box(), box(20), box(50)
        self.new([a, b, c])
        self.operation(a, c)
        self.assertEqual(self.checked(), ([], []))
        self.run_on('combine_items', a, b)               # reste c
        notes, safe = self.checked()
        self.assertEqual([n[0] for n in notes], ['attention'])
        self.assertIn('contours à rechoisir, 1 objet(s) choisi(s) sur 2 ne sont plus dans le dessin', notes[0][1])
        self.assertEqual(safe, [])
        a, b, c = box(), box(20), box(50)
        self.new([a, b, c])
        self.operation(a, c, kind='poche')
        self.run_on('combine_items', a, b)               # une poche n'usine plus rien
        for _ in range(2):
            notes, safe = self.checked()
            self.assertEqual([n[0] for n in notes], ['bloquant'])
            self.assertIn('ne sont plus dans le dessin', notes[0][1])
            self.assertEqual(len(safe), 1)
            self.assertIn('ne sont plus dans le dessin', safe[0])
            s = self.cam.setup()                         # ensuite : il en reste un, masqué
            c.visible = False
            s.operations[0].items = [a.id, c.id]
            self.cam.save(s)
        s.operations[0].enabled = False                  # arrêtée : rien à dire
        self.cam.save(s)
        self.assertEqual(self.checked(), ([], []))

    def facing(self) -> float:
        """Largeur surfacée."""
        s = self.cam.setup()
        if not s.tools:
            s.tools.append(model.CamTool(name='f1', diameter=1.0))
        op = s.operations[0]
        op.tool_id, op.extension = s.tools[0].id, 0.0
        tp = strategies.compute(self.w.canvas.doc, s, op)
        return round(sum(c['width'] for c in tp.cycles), 3)

    # --- propriété ---------------------------------------------------------------------------------------------------
    def drawing(self, r) -> list:
        """Rectangles (coordonnées uniques), formes à plusieurs contours, images, groupes, objets masqués."""
        spot = iter(r.sample(range(400), 200))

        def rect():
            k = next(spot)
            return geom.rect(k % 20 * 3, k // 20 * 3, 1 + k % 7 * 4, 2 + k % 5 * 5)

        def item(depth=0):
            kind = r.random()
            if kind < .3 and depth < 2:
                return Group(children=[item(depth + 1) for _ in range(r.randint(0, 3))], visible=r.random() < .85)
            if kind < .36:
                return picture()
            return Shape(path=Path([rect() for _ in range(r.choice((1, 1, 2, 3)))]), filled=r.random() < .5,
                         tool=r.randrange(3), visible=r.random() < .85, locked=depth > 0 and r.random() < .1)
        return [[item() for _ in range(r.randint(1, 5))] for _ in range(2)]

    def region(self, rank) -> set:
        """Points vidés par une poche sur les contours de l'opération (pair-impair)."""
        boxes = self.cuts(rank)
        return {(x, y) for x in range(0, 90, 2) for y in range(0, 90, 2)
                if sum(b[0] < x + .5 < b[2] and b[1] < y + .5 < b[3] for b in boxes) % 2}

    def test_propriete(self):
        names = ('combine_items', 'combine_nested_items', 'uncombine_items', 'explode_step', 'ungroup')
        followed = refused = 0
        for seed in range(40):
            r = random.Random(seed)
            self.new(*self.drawing(r))
            every = []

            def walk(it):
                every.append(it)
                for ch in getattr(it, 'children', ()):
                    walk(ch)
            for it in self.top():
                walk(it)
            s = self.cam.setup()
            s.operations[:] = [model.Operation(name=f'op {i}', kind=k,
                                               items=[x.id for x in r.sample(every, r.randint(1, min(6, len(every))))])
                               for i, k in enumerate(('gravure', 'poche', 'contour', 'poche'))]
            model.store(self.w.canvas.doc, s)
            for step in range(3):
                name = r.choice(names)
                top = self.top()
                was, cuts = self.state(), [self.cuts(i) for i in range(4)]
                regions = [self.region(i) for i in range(4)]
                n = len(self.w._undo)
                self.run_on(name, *r.sample(top, r.randint(1, len(top))))
                case = (seed, step, name)
                for i in range(4):
                    self.assertTrue(self.items(i), case)
                    self.assertLessEqual(self.cuts(i), cuts[i], case)
                    if i:
                        self.assertLessEqual(self.region(i), regions[i], case)
                    followed += self.cuts(i) == cuts[i] != set()
                    refused += self.cuts(i) != cuts[i]
                    if self.cuts(i) != cuts[i]:
                        self.assertIn(f'op {i}', self.said(), case)
                if len(self.w._undo) > n:
                    done = self.state()
                    self.w.undo()
                    self.assertEqual(self.state(), was, case)
                    self.w.redo()
                    self.assertEqual(self.state(), done, case)
        self.assertGreater(followed, 100)                # l'essai voit bien les deux cas
        self.assertGreater(refused, 20)


class Etat(Base):
    """4. Masqué, verrouillé."""

    def test_degrouper_un_groupe_masque(self):
        kids = [box(), box(20, locked=True)]
        g = Group(children=kids, visible=False)
        self.new([g])
        now = self.run_on('ungroup', g)
        self.assertEqual([(it.id, it.visible, it.locked) for it in now],
                         [(kids[0].id, False, False), (kids[1].id, False, True)])
        self.assertTrue(all(k.visible for k in kids))
        self.w.undo()
        self.assertEqual([(it.visible, [k.visible for k in it.children]) for it in self.top()], [(False, [True, True])])

    def test_degrouper_un_groupe_montre_garde_les_objets(self):
        kids = [box(), box(20, visible=False)]
        g = Group(children=kids)
        self.new([g])
        self.assertEqual([id(it) for it in self.run_on('ungroup', g)], [id(k) for k in kids])

    def test_decombiner_garde_verrou_et_masque(self):
        frozen = Group(children=[two(30, visible=False), box(60)], locked=True)
        g = Group(children=[two(locked=True), frozen, two(80)])
        self.new([g])
        now = self.run_on('uncombine_items', g)
        self.assertEqual([it.locked for it in now], [True] * 5 + [False] * 2)
        self.assertEqual([it.visible for it in now], [True, True, False, False, True, True, True])

    def test_un_trou_montre_reste_montre(self):
        a, hole = box(visible=False), box(2, 2, 3)
        self.new([a, hole])
        sh, = self.run_on('combine_nested_items', a, hole)
        self.assertTrue(sh.visible)


if __name__ == '__main__':
    unittest.main()
