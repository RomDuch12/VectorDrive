"""Round « rsouder » (relecture du 19/12) : booléennes, Joindre, Réunir les textes, et les commandes qui remplacent la
sélection : une opération FAO n'usine jamais plus que ce qu'elle visait, et elle est nommée sinon ; seuls les objets
vraiment remplacés partent. Dessins fabriqués ici."""
import copy
import os
import random
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsouder.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from shapely.geometry import LineString, Point  # noqa: E402
from shapely.ops import unary_union  # noqa: E402
from vectordrive.cam import model, strategies  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Group, Image, Shape, Text  # noqa: E402
from vectordrive.core.geom import Affine, Path  # noqa: E402

LOST = '{} : contours à rechoisir'


def box(x=0.0, y=0.0, s=10.0, **kw) -> Shape:
    return Shape(path=Path([geom.rect(x, y, s, s)]), **kw)


def line(*points) -> Shape:
    return Shape(path=Path([geom.polyline(list(points), False)]))


def swept(tp, r: float):
    """La matière balayée par un outil de rayon `r`."""
    out, last = [], None
    for m in tp.moves:
        p = (m.x, m.y)
        if m.kind != 'rapid':
            out.append(LineString([last, p]) if last and last != p else Point(p))
        last = p
    return unary_union([g.buffer(r, 8) for g in out]) if out else Point(0, 0).buffer(0)


class Base(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.cam = self.w.cam_panel
        self.addCleanup(self.close)

    def close(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()

    def new(self, *items) -> None:
        doc = Document()
        self.w.canvas.set_document(doc)
        self.w._undo.clear()
        self.w._redo.clear()
        doc.layers[0].items = list(items)

    def top(self) -> list:
        return [it for L in self.w.canvas.doc.layers for it in L.items]

    def operations(self, *ops) -> None:
        """(nature, objets) de chacune, nommées par leur nature."""
        s = self.cam.setup()
        s.tools[:] = [model.CamTool(name='f', diameter=2.0, stepover=.6)]
        s.operations[:] = [model.Operation(name=k, kind=k, depth=.5, tool_id=s.tools[0].id, items=[i.id for i in its])
                           for k, its in ops]
        self.cam.save(s)

    def matter(self) -> list:
        s = self.cam.setup()
        return [swept(strategies.compute(self.w.canvas.doc, s, o), 1.0) for o in s.operations]

    def said(self) -> str:
        app.processEvents()                              # le message de la commande est passé
        return self.w.statusBar().currentMessage()

    def state(self):
        doc = self.w.canvas.doc
        return [[(it.id, repr(getattr(it, 'path', ''))) for it in L.items] for L in doc.layers], \
            copy.deepcopy(doc.extra.get('fao'))

    def run_on(self, items, fn, *args) -> None:
        self.w.canvas.select(list(items))
        getattr(self.w, fn)(*args)

    def never_more(self, items, fn, *args, named=(), quiet=()) -> list:
        """La commande, puis : jamais plus de matière ; `named` nommées, `quiet` non ; annuler et refaire exacts."""
        was, before = self.state(), self.matter()
        self.run_on(items, fn, *args)
        case, after = (fn, args), self.matter()
        for o, a, b in zip(self.cam.setup().operations, before, after):
            self.assertLess(b.difference(a.buffer(.05)).area, .5, (case, o.name))
            self.assertTrue(o.items, (case, o.name))     # jamais vide : ce serait tout le dessin
        said = self.said()
        for k in named:
            self.assertIn(k, said.split(' : contours à rechoisir')[0] if 'rechoisir' in said else '', case)
        for k in quiet:
            self.assertNotIn(k, said, case)
        done = self.state()
        self.w.undo()
        self.assertEqual(self.state(), was, case)
        self.assertNotIn('rechoisir', self.said())
        self.w.redo()
        self.assertEqual(self.state(), done, case)
        return after


class Booleennes(Base):
    def test_souder_l_ilot_d_une_poche(self):
        """La poche épargnait l'îlot ; soudé à une autre forme, il était vidé sans un mot."""
        a, b, c = box(0, 0, 40), box(10, 10, 20), box(60, 0, 10)
        self.new(a, b, c)
        self.operations(('poche', [a, b]))
        poche, = self.never_more([b, c], 'boolean', 'union', named=['poche'])
        self.assertEqual(poche.area, 0)

    def test_souder_le_cadre_et_son_ilot(self):
        """Tout était visé, mais la forme soudée n'a plus d'îlot : la poche le viderait."""
        a, b = box(0, 0, 40), box(10, 10, 20)
        self.new(a, b)
        self.operations(('poche', [a, b]), ('gravure', [a, b]))
        self.never_more([a, b], 'boolean', 'union', named=['poche'], quiet=['gravure'])

    def test_gravure_suit_le_trait(self):
        for op in ('union', 'difference', 'intersect', 'xor'):
            a, b, c = box(), box(5, 5), box(30)
            self.new(a, b, c)
            self.operations(('gravure', [a, b]), ('gravure', [a, c]))
            both, part = self.never_more([a, b], 'boolean', op, named=['gravure'])
            self.assertGreater(both.area, 1, op)         # elle visait les deux : elle suit
            self.assertGreater(part.area, 1, op)         # l'autre garde son dernier contour

    def test_garder_les_originaux(self):
        a, b = box(), box(5, 5)
        self.new(a, b)
        self.operations(('poche', [a, b]))
        self.w._held_on = lambda *_a: True
        was = self.matter()[0].area
        self.assertEqual(self.never_more([a, b], 'boolean', 'union', quiet=['poche'])[0].area, was)

    def test_rien_ne_reste(self):
        a, b = box(), box(30)
        self.new(a, b)
        self.operations(('contour', [a, b]))
        self.never_more([a, b], 'boolean', 'intersect', named=['contour'])


class Joindre(Base):
    def test_tout_vise_ou_pas(self):
        a, b, c = line((0, 0), (10, 0)), line((10, 0), (10, 10)), line((30, 0), (40, 0))
        self.new(a, b, c)
        self.operations(('gravure', [a, b]), ('vinyle', [a, c]))
        both, part = self.never_more([a, b], 'join_contours', named=['vinyle'], quiet=['gravure'])
        self.assertGreater(both.area, 30)
        self.assertGreater(part.area, 15)                # c reste usiné


class Textes(Base):
    def test_tout_vise_ou_pas(self):
        from vectordrive.core.text import ensure_outlines
        a = Text(text='AB', matrix=Affine(1, 0, 0, 1, 0, 0))
        b = Text(text='CD', matrix=Affine(1, 0, 0, 1, 0, -20))
        self.new(a, b)
        ensure_outlines(self.w.canvas.doc)
        self.operations(('gravure', [a, b]), ('vinyle', [a]), ('poche', [b]))
        self.w.canvas.select([a, b])
        was = self.state()
        out = self.w.merge_texts()
        s = self.cam.setup()
        self.assertEqual(s.operations[0].items, [out.id])
        self.assertTrue(all(out.id not in o.items and o.items for o in s.operations[1:]))
        self.assertTrue(self.said().startswith(LOST.format('vinyle, poche')), self.said())
        self.assertIn('textes réunis', self.said())
        self.w.undo()
        self.assertEqual(self.state()[1], was[1])


def offset(**kw) -> dict:
    return {'distance': -1.0, 'count': 1, 'join': 'round', 'keep': False, **kw}


class Suivent(Base):
    """Rien n'est fondu, une forme en donne une : l'opération la suit, sans message ; l'îlot reste un îlot."""

    def follow(self, fn, *args):
        a, b, c = box(0, 0, 40), box(10, 10, 20), box(60, 0, 10)
        self.new(a, b, c)
        self.operations(('poche', [a, b]), ('gravure', [b, c]), ('contour', [c]))
        was = self.state()
        self.run_on([b], fn, *args)
        self.assertNotIn('rechoisir', self.said(), fn)
        self.assertNotIn('vérifier', self.said(), fn)
        top = self.top()
        self.assertEqual(len(top), 3, fn)
        new = next(x for x in top if x.id not in (a.id, c.id))
        ops = self.cam.setup().operations
        self.assertEqual([set(o.items) for o in ops], [{a.id, new.id}, {new.id, c.id}, {c.id}], fn)
        pocket, line, _out = self.matter()
        self.assertGreater(pocket.area, 500, fn)
        self.assertGreater(pocket.distance(Point(20, 20)), 5, fn)     # l'îlot n'est pas usiné
        self.assertGreater(line.area, 60, fn)
        done = self.state()
        self.w.undo()
        self.assertEqual(self.state(), was, fn)
        self.w.redo()
        self.assertEqual(self.state(), done, fn)

    def test_une_forme_une_forme(self):
        for fn, *args in (('remove_intersections',), ('offset_selection', offset()),
                          ('offset_chain', {'steps': [(1, -1.0)], 'keep': False, 'join': 'round'}),
                          ('distort', 'zigzag', {'amplitude': 1.0, 'wavelength': 4.0, 'smooth': False}),
                          ('distort', 'pucker', {'amount': 10.0}),
                          ('_fit_selection', 'x', lambda p: p.transformed(Affine.translation(1, 1)))):
            with self.subTest(fn, args=args):
                self.follow(fn, *args)

    def test_coins(self):
        with mock.patch('vectordrive.ui.dialogs.CornerDialog') as dlg:
            dlg.return_value.value.return_value = 2.0
            for kind in ('fillet', 'chamfer'):
                with self.subTest(kind):
                    self.follow('corner_dialog', kind)

    def test_texte_en_courbes(self):
        """Toutes les lettres suivent le texte ; dans un groupe, elles prennent sa place (il restait, en double)."""
        from vectordrive.core.text import ensure_outlines
        a, b = Text(text='AB'), Text(text='CD', matrix=Affine(1, 0, 0, 1, 0, -20))
        c = box(40)
        g = Group(children=[b, c])
        self.new(a, g)
        ensure_outlines(self.w.canvas.doc)
        self.operations(('gravure', [a]), ('vinyle', [g]), ('poche', [b, c]))
        was = self.matter()
        self.run_on([a, g], 'text_to_curves')
        self.assertNotIn('rechoisir', self.said())
        leaves = list(self.w.canvas.doc.iter_leaves())
        self.assertEqual([type(x) for x in leaves], [Shape] * 3)
        self.assertEqual(len(self.w.canvas.selection), 2)
        for x, y in zip(was, self.matter()):
            self.assertLess(x.symmetric_difference(y).area, .5)

    def test_croisements_d_un_trait_ouvert(self):
        """Un U ouvert était refermé et gravé, un trait droit vidé : ils restent ouverts, tels quels."""
        from vectordrive.core import intersect
        u, i = line((0, 0), (0, 10), (10, 10), (10, 0)), line((20, 0), (30, 0))
        eight = geom.polyline([(40, 0), (50, 10), (50, 0), (40, 10)], True)
        both = Shape(path=Path([*line((60, 0), (70, 0)).path.contours, eight]))
        self.new(u, i, both)
        self.operations(('gravure', [u, i]), ('vinyle', [both]))
        was, state = self.matter()[0], self.state()
        self.run_on([u, i, both], 'remove_intersections')
        self.assertEqual(self.said(), '')
        one, two, three = self.top()
        self.assertEqual([one.path, two.path], [u.path, i.path])
        self.assertEqual(sorted(c.closed for c in three.path.contours)[0], False)
        self.assertGreater(sum(c.closed for c in three.path.contours), 1)        # le huit : deux triangles
        self.assertLess(was.symmetric_difference(self.matter()[0]).area, .01)
        self.w.undo()
        self.assertEqual(self.state(), state)
        for method in ('normalize', 'nonzero'):
            new, = intersect.apply(method, [u])
            self.assertEqual(new.path, u.path)

    def test_decouper_au_couteau(self):
        """Les morceaux d'un îlot restent des îlots."""
        a, b = box(0, 0, 40), box(10, 10, 20)
        self.new(a, b)
        self.operations(('poche', [a, b]))
        cut = self.w._knife_cut([b], Path([geom.polyline([(20, 0), (20, 40)], False)]))
        self.assertEqual(cut, 2)
        self.assertNotIn('rechoisir', self.said())
        pocket, = self.matter()
        self.assertGreater(pocket.area, 500)
        self.assertGreater(pocket.distance(Point(15, 20)), 2)


class Gardes(Base):
    """Ce qui retire ou fond des objets sans `_replace_selection` : l'îlot n'est jamais vidé sans un mot."""

    def island(self, do, *, word='rechoisir', stops=True, more=()):
        a, b = box(0, 0, 40), box(10, 10, 20)
        self.new(a, b, *more)
        self.operations(('poche', [a, b]), ('contour', [a]))
        was = self.state()
        self.w.canvas.select([b])
        do(a, b)
        said = self.said()
        self.assertIn('poche : contour', said)
        self.assertIn(word, said)
        self.assertNotIn('contour :', said)
        if stops:
            self.assertEqual(self.matter()[0].area, 0)
        self.assertGreater(self.matter()[1].area, 100)
        done = self.state()
        self.w.undo()
        self.assertEqual(self.state(), was)
        self.assertNotIn('poche', self.said())
        self.w.redo()
        self.assertEqual(self.state(), done)

    def test_decalages_enchaines(self):
        self.island(lambda a, b: self.w.offset_chain({'steps': [(2, -1.0)], 'keep': False, 'join': 'round'}))

    def test_decalages_reunis(self):
        """Deux décalages qui se croisent, réunis : fondus, donc à rechoisir (Décaler et décalages enchaînés)."""
        for chain in (False, True):
            c = box(32, 10, 20)

            def do(a, b, c=c):
                self.w.canvas.select([b, c])
                v = offset(distance=2.0)
                self.w.offset_chain({**v, 'steps': [(1, 2.0)]}) if chain else self.w.offset_selection(v)
            self.island(do, more=[c])

    def test_chaine_une_image_reste(self):
        img, a = Image(matrix=Affine(5, 0, 0, 5, 100, 0)), box()
        self.new(Group(children=[img, a]))
        self.run_on(self.top(), 'offset_chain', {'steps': [(1, -1.0)], 'keep': False, 'join': 'round'})
        self.assertIn(img.id, [x.id for x in self.top()])
        self.assertNotIn(a.id, [x.id for x in self.w.canvas.doc.iter_leaves()])

    def test_pinceau(self):
        def do(a, b):
            a.tool = 1                                   # le pinceau ne réunit que les formes de son outil
            self.w.canvas.current_tool_index = 0
            self.assertEqual(self.w.canvas.blob_paint([(15, 20), (35, 20)], 2.0), 1)
        self.island(do)

    def test_supprimer(self):
        """Effacé exprès : la poche reste, nommée."""
        self.island(lambda a, b: self.w.delete(), word='contour changé, à vérifier', stops=False)

    def test_supprimer_tout(self):
        a, b = box(), box(30)
        self.new(a, b)
        self.operations(('poche', [a]), ('gravure', [a, b]))
        self.run_on([a], 'delete')
        self.assertEqual(self.said(), LOST.format('poche'))      # la gravure garde son autre contour, inchangé
        self.assertEqual(self.cam.setup().operations[0].items, [a.id])
        self.w.oops()
        self.assertGreater(self.matter()[0].area, 10)

    def test_gomme(self):
        self.island(lambda a, b: self.w.canvas.erase([(8, 20), (32, 20)], 14.0), word='contour changé, à vérifier',
                    stops=False)

    def test_rogner(self):
        """L'îlot hors du cadre de rognage disparaît."""
        frame = box(50, 50, 10)

        def do(a, b):
            self.w._region_cut([b], frame, keep_inside=True, mode='standard', keep_frame=True)
        self.island(do, more=[frame])

    def test_trait_double(self):
        """Elle suit, mais son contour est devenu une bande : à vérifier. Trous retirés : de même."""
        from vectordrive.core import combine, parallel
        for fn in (lambda p: parallel.double_line(p, 2.0, 'none'), lambda p: combine.remove_contours(p, 'holes', 0.0)):
            a = Shape(path=Path([geom.rect(0, 0, 40, 40), geom.rect(10, 10, 20, 20)]))
            self.new(a, box(60))
            self.operations(('poche', [a]), ('gravure', self.top()[1:]))
            self.run_on([a], '_fit_selection', 'Essai', fn)
            self.assertTrue(self.said().startswith('poche : contour changé, à vérifier — Essai'), self.said())

    def test_superposes(self):
        """Le double d'un îlot : celui qui reste est visé, rien à dire ; sinon l'opération est nommée."""
        for fn, args in (('remove_duplicates', ()), ('dedupe_report', (.01,))):
            for aimed in (True, False):
                a, b, twin = box(0, 0, 40), box(10, 10, 20), box(10, 10, 20)
                self.new(a, b, twin)                     # le dernier part
                self.operations(('poche', [a, b, twin] if aimed else [a, twin]))
                was = self.matter()[0]
                self.w.canvas.select([])
                state = self.state()
                getattr(self.w, fn)(*args, **({'choice': 'delete'} if args else {}))
                self.assertEqual(len(self.top()), 2, fn)
                if aimed:
                    self.assertNotIn('rechoisir', self.said(), fn)
                    self.assertLess(was.symmetric_difference(self.matter()[0]).area, .5)
                else:
                    self.assertIn('poche : contours à rechoisir', self.said(), fn)
                    self.assertEqual(self.matter()[0].area, 0)
                self.back(state)

    def back(self, was) -> None:
        """Annuler rend le dessin et les objets de chaque opération ; refaire les reprend."""
        done = self.state()
        self.w.undo()
        self.assertEqual(self.state(), was)
        self.w.redo()
        self.assertEqual(self.state(), done)

    def test_raccorder(self):
        a, b, c = line((0, 0), (10, 0)), line((10, 0), (10, 10)), box(30)
        d, e = line((0, 50), (10, 50)), line((10, 50), (10, 60))
        self.new(a, b, c, d, e)
        self.operations(('gravure', [a, b, c, d, e]), ('vinyle', [a]), ('laser', [d, e]), ('contour', [c]))
        was, state = self.matter(), self.state()
        self.w.canvas.select([])
        self.w.chain_contours()
        self.assertEqual(len(self.top()), 3)
        self.assertEqual(self.said().split(' : contours à rechoisir')[0], 'vinyle, laser')
        every, part, other, out = self.matter()
        self.assertLess(every.symmetric_difference(was[0]).area, .5)
        self.assertEqual((part.area, other.area), (0, 0))
        self.assertGreater(out.area, 0)
        self.back(state)
        steps = len(self.w._undo)
        self.assertEqual(self.w.chain_contours(), (0, 0))        # rien à raccorder : pas de pas d'annulation
        self.assertEqual(self.w.remove_duplicates(), 0)
        self.assertEqual(len(self.w._undo), steps)

    def test_meme_lecture_que_le_calcul(self):
        """Les objets de chaque opération, relevés en une lecture du dessin : ceux du calcul, dans le même ordre."""
        r = random.Random(7)
        for _ in range(30):
            def some(deep):
                return [Group(children=some(deep - 1), visible=r.random() < .8) if deep and r.random() < .3 else
                        box(r.randrange(90), visible=r.random() < .8) for _ in range(r.randint(0, 4))]
            items = some(3) + [box()]
            self.new(*items)
            every, todo = [], list(items)
            while todo:
                it = todo.pop()
                every.append(it)
                todo += getattr(it, 'children', ())
            machined = self.w._machined()
            for _ in range(6):
                op = model.Operation(kind='poche', items=[x.id for x in r.sample(every, r.randint(1, len(every)))])
                self.assertEqual([id(x) for x in strategies.source_items(self.w.canvas.doc, op)],
                                 list(machined(op.to_dict())))

    def test_texte_sur_courbe(self):
        t = Text(text='AB')

        def do(a, b):
            b.path = Path([geom.circle((20, 20), 8)])
            self.w._put_on_curve(t, b)
        a, b = box(0, 0, 40), Shape(path=Path([geom.circle((20, 20), 8)]))
        self.new(a, b, t)
        self.operations(('poche', [a, b]))
        self.w._put_on_curve(t, b)
        self.assertIn('poche : contours à rechoisir', self.said())
        self.assertEqual(self.matter()[0].area, 0)

    def test_purger(self):
        a, void = box(), Shape(path=Path([]))
        self.new(a, void)
        self.operations(('poche', [a, void]))
        self.w.purge()
        self.assertEqual(self.cam.setup().operations[0].items, [a.id])
        self.assertNotIn('rechoisir', self.said())

    def test_choisi_dans_un_groupe(self):
        """Uni à une forme choisie dans un groupe : l'opération ne visait pas celle-ci, elle ne suit pas."""
        a, b = box(), box(5, 5)
        self.new(a, Group(children=[b, box(40)]))
        self.operations(('gravure', [a]))
        self.run_on([a, b], 'boolean', 'union')
        self.assertIn('gravure : contours à rechoisir', self.said())

    def test_assistant(self):
        from vectordrive.agent.tools import ToolSet

        def do(a, b):
            ToolSet(self.w).call('boolean', {'operation': 'union', 'ids': [b.id, self.top()[2].id]})
        self.island(do, more=[box(50)])


class Autres(Base):
    """Les autres commandes qui remplacent la sélection."""

    def test_nommees_apres_le_message_de_la_commande(self):
        a, b, c = box(0, 0, 40), box(10, 10, 20), box(60, 0, 10)
        self.new(a, b, c)
        self.operations(('poche', [a, b]), ('gravure', [c]))
        self.never_more([b], 'dash_selection', [2.0, 1.0], named=['poche'], quiet=['gravure'])
        self.w.undo()
        self.run_on([self.top()[1]], 'dash_selection', [2.0, 1.0])
        self.assertTrue(self.said().startswith(LOST.format('poche') + ' — Pointillés'), self.said())

    def test_groupe_et_identifiant_garde(self):
        """Un objet remplacé par lui-même (même identifiant) : rien à redire ; sorti de son groupe : à rechoisir."""
        a, g = box(), Group(children=[box(20), box(40)])
        self.new(a, g)
        self.operations(('gravure', [a]), ('vinyle', [g]))
        was = self.matter()
        self.w.canvas.select([a, g])
        self.w._replace_selection([copy.copy(a)] + [copy.copy(x) for x in g.children])
        said = self.said()
        self.assertTrue(said.startswith(LOST.format('vinyle')), said)
        self.assertEqual(self.matter()[0].area, was[0].area)
        self.assertEqual(self.matter()[1].area, 0)


class Restent(Base):
    """Seuls les objets vraiment remplacés partent : une image, un texte choisis avec eux restent à leur place."""

    def check(self, shapes, fn, *args, text_stays=False, others=(), follows=False, **kw) -> list:
        from vectordrive.core.text import ensure_outlines
        img = Image(matrix=Affine(5, 0, 0, 5, 100, 0))
        inside = Image(matrix=Affine(5, 0, 0, 5, 110, 0))
        bare, text = Text(text=' '), Text(text='AB', matrix=Affine(1, 0, 0, 1, 0, -30))
        deep = box(60, 60)
        group = Group(children=[inside, deep])
        pool = [img, bare, text, *others, *shapes, group]
        self.new(*pool)
        ensure_outlines(self.w.canvas.doc)
        self.assertFalse(bare.outline)
        stay = [img.id, bare.id, inside.id] + [x.id for x in others] + ([text.id] if text_stays else [])
        self.operations(('gravure', [text]), ('vinyle', [img, deep]))
        if fn == 'join_contours':                        # deux contours ouverts, rien d'autre de fermé à fondre
            pool.remove(group)
            stay.remove(inside.id)
        was = self.state()
        self.w.canvas.select(pool)
        self.w.__getattribute__(fn)(*args, **kw)
        left = {x.id for x in self.w.canvas.doc.iter_leaves()}
        self.assertNotEqual(self.state(), was, fn)
        self.assertLessEqual(set(stay), left, (fn, args))
        self.assertTrue(all(x.id not in left for x in shapes), (fn, args))
        self.assertEqual(text.id in left, text_stays, (fn, args))
        self.assertEqual('gravure' in self.said().split(' : contours à rechoisir')[0]
                         if 'rechoisir' in self.said() else False, not text_stays and not follows, (fn, self.said()))
        ids = [x.id for x in self.w.canvas.doc.iter_leaves()]
        self.assertEqual(len(ids), len(set(ids)), fn)    # rien en double
        self.w.undo()
        self.assertEqual(self.state(), was, fn)
        return ids

    def test_joindre(self):
        self.check([line((0, 0), (10, 0)), line((10, 0), (10, 10))], 'join_contours', text_stays=True)

    def test_coins(self):
        with mock.patch('vectordrive.ui.dialogs.CornerDialog') as dlg:
            dlg.return_value.value.return_value = 2.0
            self.check([box(), box(20)], 'corner_dialog', 'fillet', text_stays=True)

    def test_formes(self):
        for fn, *args in (('boolean', 'union'), ('boolean', 'xor'), ('pathfinder', 'divide'), ('remove_intersections',),
                          ('distort', 'twist', {'angle': 10.0}), ('dash_selection', [2.0, 1.0])):
            with self.subTest(fn, args=args):
                self.check([box(), box(5, 5)], fn, *args, follows=fn in ('remove_intersections', 'distort'))

    def test_simplifier(self):
        """Les formes rendues gardent leur identifiant."""
        a, text, img = box(), Text(text=' '), Image(matrix=Affine(5, 0, 0, 5, 100, 0))
        g = Group(children=[box(20), img])
        self.new(a, text, g)
        self.operations(('poche', [a]))
        self.run_on([a, text, g], '_fit_selection', 'x', lambda p: p)
        self.assertNotIn('rechoisir', self.said())
        left = sorted(x.id for x in self.w.canvas.doc.iter_leaves())
        self.assertEqual(left, sorted([a.id, text.id, g.children[0].id, img.id]))

    def test_en_courbes(self):
        """Un texte sans tracé (espaces) n'est pas mis en courbes : il reste."""
        a, b = Text(text='AB'), Text(text=' ')
        self.new(a, b)
        self.run_on([a, b], 'text_to_curves')
        self.assertIn(b, self.top())
        self.assertNotIn(a, self.top())
        self.assertEqual(len(self.top()), 2)

    def test_hachures_tampon_ombrage(self):
        """Un trait ouvert choisi avec les formes fermées n'y entre pas : il reste."""
        for fn, ask in (('new_hatch', '_hatch_dialog'), ('new_stamp', '_stamp_dialog'), ('new_shadow', '_shadow_dialog')):
            with self.subTest(fn), mock.patch.object(self.w, ask, side_effect=lambda spec: spec):
                self.check([box(), box(20)], fn, others=[line((0, 50), (10, 50))])

    def test_enveloppe_et_courber(self):
        """Un objet masqué n'y entre pas : il reste."""
        with mock.patch.object(self.w, '_envelope_dialog', side_effect=lambda spec: spec):
            self.check([box(), box(20)], 'new_envelope', others=[box(40, visible=False)])

        from vectordrive.core import pathbend as PB
        a, img, hidden, guide = box(), Image(matrix=Affine(5, 0, 0, 5, 100, 0)), box(40, visible=False), \
            line((0, 100), (60, 100), (90, 130))
        self.new(a, img, hidden, guide)
        self.w.canvas.select([a, img, hidden, guide])
        self.w.bend_along_path(PB.BendSpec())
        left = [x.id for x in self.top()]
        self.assertIn(img.id, left)
        self.assertIn(hidden.id, left)
        self.assertNotIn(a.id, left)
        self.assertNotIn(guide.id, left)

    def test_decaler(self):
        """Une forme trop petite pour le retrait restait ; avec une image dans la sélection, elle partait."""
        small = box(80, 80, 1)
        v = {'distance': -2.0, 'count': 1, 'join': 'round', 'keep': False}
        self.check([box(), box(20)], 'offset_selection', v, others=[small], text_stays=True)

    def test_sans_resultat(self):
        """Une forme dont il ne reste aucun tracé n'est pas remplacée."""
        from vectordrive.core import linetypes as LT
        from vectordrive.core import varstroke as VS
        for fn, args, core, name in (('dash_selection', ([2.0, 1.0],), LT, 'dash_path'),
                                     ('nib_stroke', ({'width': 2.0, 'angle': 45.0, 'ratio': 10.0},), VS, 'nib_stroke')):
            a, b = line((0, 0), (10, 0)), line((0, 5), (10, 5))
            self.new(a, b)
            true = getattr(core, name)
            with mock.patch.object(core, name, side_effect=lambda p, *k: Path([]) if p is b.path else true(p, *k)):
                self.run_on([a, b], fn, *args)
            self.assertNotIn(a, self.top(), fn)
            self.assertIn(b, self.top(), fn)
            self.assertEqual(len(self.top()), 2, fn)


class FauxAvis(Base):
    def test_consigne_et_texte_machine(self):
        """Elles n'usinent pas les objets qu'elles gardent : jamais « à rechoisir »."""
        from vectordrive.cam import preflight
        a, b, c = box(), box(5, 5), box(30)
        self.new(a, b, c)
        self.operations(('instruction', [a, c]), ('texte_machine', [a]), ('poche', [a]))
        was = [list(o.items) for o in self.cam.setup().operations]
        self.run_on([a, b], 'boolean', 'union')
        self.assertTrue(self.said().startswith(LOST.format('poche')), self.said())
        doc, s = self.w.canvas.doc, self.cam.setup()
        self.assertEqual([o.items for o in s.operations][:2], was[:2])
        named = [text for _lv, _start, text in preflight.to_pick_again(doc, s, strategies.compute_all(doc, s))]
        self.assertEqual([t.split(' : ')[0] for t in named], ['« poche »'])
        if hasattr(preflight, 'lost_ops'):
            for o in s.operations:
                o.items = ['parti']
            self.assertEqual([o.kind for o in preflight.lost_ops(doc, s)], ['poche'])

    def test_groupe_vide(self):
        """Un groupe vide dégroupé n'est plus cherché, si l'opération garde un autre objet."""
        from vectordrive.cam import preflight
        a, g = box(), Group(children=[])
        self.new(a, g)
        self.operations(('gravure', [a, g]), ('poche', [g]))
        self.run_on([g], 'ungroup')
        doc, s = self.w.canvas.doc, self.cam.setup()
        self.assertEqual(s.operations[0].items, [a.id])
        self.assertEqual(s.operations[1].items, [g.id])  # jamais vide : ce serait tout le dessin
        named = [text for _lv, _start, text in preflight.to_pick_again(doc, s, strategies.compute_all(doc, s))]
        self.assertFalse([t for t in named if 'gravure' in t], named)
        self.assertNotIn('gravure', self.said())
        self.w.undo()
        self.assertEqual(self.cam.setup().operations[0].items, [a.id, g.id])

    def test_groupe_vide_combine(self):
        """Pris dans Combiner, seul ou au fond d'un groupe : de même ; l'opération qui visait tout suit."""
        a, b, void = box(), box(20), Group(children=[])
        deep = Group(children=[b, void])
        self.new(a, deep)
        self.operations(('gravure', [a, deep, void]), ('poche', [a, b, void]))
        self.run_on([a, deep], 'combine_items')
        new, = self.top()
        self.assertEqual([o.items for o in self.cam.setup().operations], [[new.id]] * 2)
        self.assertNotIn('rechoisir', self.said())


class Hasard(Base):
    def test_propriete(self):
        followed = named = 0
        for seed in range(25):
            r = random.Random(seed)
            items = [box(r.randrange(40), r.randrange(40), r.choice((6, 12, 24)), visible=r.random() < .9)
                     for _ in range(5)]
            self.new(*items)
            kinds = ('poche', 'gravure', 'contour', 'vinyle', 'surfacage')
            self.operations(*[(k, r.sample(items, r.randint(1, 4))) for k in kinds])
            for _ in range(2):
                top = self.top()
                if len(top) < 2:
                    break
                was, before = self.state(), self.matter()
                op = r.choice(('union', 'difference', 'intersect', 'xor'))
                self.run_on(r.sample(top, r.randint(2, min(3, len(top)))), 'boolean', op)
                said = self.said().split(' : contours à rechoisir')[0] if 'rechoisir' in self.said() else ''
                for k, a, b in zip(kinds, before, self.matter()):
                    case = (seed, op, k)
                    self.assertLess(b.difference(a.buffer(.05)).area, .5, case)
                    less = a.difference(b.buffer(.05)).area > .5
                    if less and k not in ('gravure', 'vinyle'):
                        self.assertIn(k, said, case)
                    named += k in said
                    followed += k not in said and b.area > 0
                self.w.undo()
                self.assertEqual(self.state(), was, (seed, op))
                self.w.redo()
        self.assertGreater(named, 30)
        self.assertGreater(followed, 30)


if __name__ == '__main__':
    unittest.main()
