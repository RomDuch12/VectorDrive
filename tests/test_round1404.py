"""Round « rdegroup » (demande du 19/12 : « certains dégroupages S font disparaître des contours »). Propriété : S
(« Éclater pas à pas »), Dégrouper et Décombiner ne perdent ni n'ajoutent jamais un contour, quels que soient les
objets choisis ensemble. Dessins FABRIQUÉS ici : lettres à trou, îlots, tracés ouverts, contours confondus ou qui se
touchent, groupes emboîtés, images, textes ; AI fabriqué à tracés composés, importé dans les trois modes."""
import os
import pathlib
import random
import tempfile
import unittest
from collections import Counter

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdegroup.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.core import combine as C  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Group, Image, Shape, Text, own_color, set_own_color  # noqa: E402
from vectordrive.core.geom import Affine, Path  # noqa: E402


def contours(doc) -> Counter:
    """Tous les contours du dessin (longueur et boîte au micron) ; le sens et le départ n'y comptent pas."""
    out = Counter()
    for leaf in doc.iter_leaves():
        p = leaf.path if isinstance(leaf, Shape) else getattr(leaf, 'outline', None)
        for c in p.contours if p else ():
            out[(round(c.length(), 3),) + tuple(round(v, 3) + 0.0 for v in c.bbox())] += 1
    return out


def others(doc) -> int:
    """Objets sans contour (images, textes sans tracé)."""
    return sum(1 for leaf in doc.iter_leaves() if isinstance(leaf, Image)
               or isinstance(leaf, Text) and not leaf.outline)


def ring(x=0.0, y=0.0, s=10.0, **kw) -> Shape:
    """Un « O » carré : un extérieur et son trou, une seule pièce."""
    return Shape(path=Path([geom.rect(x, y, s, s), geom.rect(x + s / 4, y + s / 4, s / 2, s / 2)]), **kw)


def colon(x=0.0, y=0.0, **kw) -> Shape:
    """Un « : » : deux extérieurs, deux pièces."""
    return Shape(path=Path([geom.rect(x, y, 2, 2), geom.rect(x, y + 5, 2, 2)]), **kw)


def picture(x=0.0, y=0.0) -> Image:
    return Image(data=b'', fmt='png', matrix=Affine(5, 0, 0, 5, x, y))


class Base(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.new()

    def tearDown(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()

    def new(self, *items):
        self.w.canvas.set_document(Document())
        self.w._undo.clear()
        for it in items:
            self.w.canvas.doc.add(it)
        return self.w.canvas.doc

    def top(self) -> list:
        return [it for L in self.w.canvas.doc.layers for it in L.items]

    def check(self, ref, n_others, what):
        doc = self.w.canvas.doc
        now = contours(doc)
        self.assertEqual((sum((ref - now).values()), sum((now - ref).values())), (0, 0), f'{what} : (perdus, en trop)')
        self.assertEqual(others(doc), n_others, what)
        top = {id(it) for it in self.top()}
        self.assertTrue(all(id(s) in top for s in self.w.canvas.selection), f'{what} : choisi mais hors du dessin')


class Cause(Base):
    """Le défaut : une forme d'une seule pièce choisie avec une forme de plusieurs pièces."""

    def test_lettre_a_trou_et_forme_en_pieces(self):
        o, two = ring(), colon(20)
        doc = self.new(o, two)
        ref = contours(doc)
        self.w.canvas.select([o, two])
        self.assertEqual(self.w.explode_step(), 'pieces')
        self.check(ref, 0, 'pièces')
        self.assertTrue(any(it is o for it in self.top()))             # le O, à une pièce : le même objet, en place
        self.assertEqual(len(self.w.canvas.selection), 3)
        self.assertEqual(self.w.explode_step(), 'contours')            # appui suivant : son trou à part
        self.check(ref, 0, 'contours')
        self.assertEqual(len(self.top()), 4)
        self.assertEqual(self.w.explode_step(), '')

    def test_annuler_rend_la_forme(self):
        o, two = ring(), colon(20)
        ref = contours(self.new(o, two))
        self.w.canvas.select([o, two])
        self.w.explode_step()
        self.w.undo()
        self.check(ref, 0, 'annuler')
        self.assertEqual(len(self.top()), 2)

    def test_rang_dans_le_calque(self):
        """Les objets restent au même rang : rien ne passe devant ou derrière."""
        a, two, b = ring(), colon(20), ring(40)
        self.new(a, two, b)
        self.w.canvas.select([two, b, a])
        self.w.explode_step()
        self.assertEqual([round(it.bbox()[0]) for it in self.top()], [0, 20, 20, 40])


class Propriete(Base):
    """Aucun dégroupage ne perd ni n'ajoute un contour."""

    @staticmethod
    def shape(r) -> Shape:
        x, y, s = r.uniform(0, 80), r.uniform(0, 80), r.uniform(2, 20)
        box = geom.rect(x, y, s, s)
        kinds = [
            [box],
            [box, geom.rect(x + s / 4, y + s / 4, s / 2, s / 2)],
            [box, geom.rect(x + s + 1, y, s, s)],
            [box, geom.rect(x + s / 8, y + s / 8, s * .75, s * .75), geom.rect(x + s / 4, y + s / 4, s / 2, s / 2)],
            [box, geom.rect(x, y, s, s)],                              # confondus
            [box, geom.rect(x, y, s, s).reversed()],                   # confondus, sens contraire
            [box, geom.rect(x, y, s / 2, s / 2)],                      # deux côtés communs
            [box, geom.rect(x + s, y, s, s)],                          # un côté commun
            [geom.circle((x, y), s), geom.circle((x, y), s / 2), geom.circle((x + s / 2, y), s)],
            [geom.polyline([(x, y), (x + s, y), (x + s, y + s)], closed=False), box],
            [geom.polyline([(x, y), (x + s, y)], closed=False), geom.polyline([(x, y + 1), (x + s, y + 1)], closed=False)],
        ]
        sh = Shape(path=Path(r.choice(kinds)), filled=r.random() < .5, tool=r.randrange(4), visible=r.random() < .9)
        if r.random() < .3:
            set_own_color([sh], '#12ab34')
        return sh

    def item(self, r, depth=0):
        k = r.random()
        if k < .3 and depth < 4:
            return Group(children=[self.item(r, depth + 1) for _ in range(r.randint(1, 5))])
        if k < .36:
            return picture(r.uniform(0, 80), r.uniform(0, 80))
        if k < .4:
            return Text(text='A', outline=Path([geom.rect(r.uniform(0, 80), 0, 5, 8)]))
        if k < .43:
            return Text(text='')                                       # sans tracé (vide)
        return self.shape(r)

    def test_s_jusqu_au_bout(self):
        for seed in range(40):
            r = random.Random(seed)
            doc = self.new(*[self.item(r) for _ in range(r.randint(2, 9))])
            ref, n = contours(doc), others(doc)
            for step in range(60):
                top = self.top()
                everything = step % 2 == 1
                sel = top if everything else r.sample(top, r.randint(1, len(top)))
                self.w.canvas.select(sel)
                done = self.w.explode_step()
                self.check(ref, n, f'graine {seed}, appui {step + 1} ({done})')
                if everything and not done:
                    break
            else:
                self.fail(f'graine {seed} : S ne finit pas')
            self.assertFalse(any(isinstance(it, Group) or isinstance(it, Shape) and len(it.path.contours) > 1
                                 for it in self.top()))

    def test_decombiner_et_degrouper(self):
        for seed in range(40):
            for command in ('uncombine_items', 'ungroup'):
                r = random.Random(1000 + seed)
                doc = self.new(*[self.item(r) for _ in range(r.randint(2, 9))])
                ref, n = contours(doc), others(doc)
                self.w.canvas.select(r.sample(self.top(), r.randint(1, len(self.top()))))
                getattr(self.w, command)()
                self.check(ref, n, f'graine {seed}, {command}')

    def test_decombiner_garde_images_et_textes(self):
        im, live, two = picture(), Text(text=''), colon(20)
        doc = self.new(im, live, two, Group(children=[ring(40), picture(60)]))
        self.w.canvas.select(self.top())
        self.w.uncombine_items()
        self.assertEqual(others(doc), 3)
        self.assertTrue(any(it is im for it in self.top()) and any(it is live for it in self.top()))
        self.assertEqual(len(self.top()), 7)             # image, texte, 2 pièces, 2 contours du O, image du groupe

    def test_morceaux_gardent_couleur_visibilite_verrou(self):
        sh = colon(tool=2, visible=False, locked=True, filled=True)
        set_own_color([sh], '#12ab34')
        for parts in (C.pieces(sh), C.uncombine(sh)):
            self.assertEqual([(p.tool, p.visible, p.locked, p.filled, own_color(p)) for p in parts],
                             [(2, False, True, True, '#12ab34')] * 2)
            self.assertIsNot(parts[0].extra, parts[1].extra)
        o = ring()
        self.assertIs(C.pieces(o)[0], o)


class Dessine(Base):
    def undrawn(self, doc, ref) -> list:
        """Les points des contours `ref` où aucun trait foncé ne se voit, à un pixel près."""
        c = self.w.canvas
        c.select([])
        c.grab()                                         # la taille d'abord, le cadrage ensuite
        c.fit((-5, -5, 45, 30))
        im = c.grab().toImage()
        k, out = im.width() / c.width(), []              # (écran à l'échelle)
        for x, y in ref:
            q = c.to_screen(x, y)
            near = [im.pixelColor(round(q.x() * k) + i, round(q.y() * k) + j).lightness()
                    for i in (-1, 0, 1) for j in (-1, 0, 1)]
            if min(near) > 95:                           # plus foncé que deux remplissages superposés (102)
                out.append((x, y, min(near)))
        return out

    def test_chaque_contour_reste_dessine(self):
        """Présent ET dessiné : le trait de chaque contour se voit encore après chaque appui, trous compris."""
        doc = self.new(Group(children=[ring(filled=True), colon(15, filled=True), ring(25, filled=True)]))
        ref = [seg.point(t) for leaf in doc.iter_leaves() for c in leaf.path.contours
               for seg in c.segments for t in (.3, .5, .7)]
        self.assertEqual(self.undrawn(doc, ref), [])
        for step in ('groupes', 'pieces', 'contours'):
            self.w.canvas.select(self.top())
            self.assertEqual(self.w.explode_step(), step)
            self.assertEqual(self.undrawn(doc, ref), [], step)


def ai(content: bytes) -> bytes:
    """Un .ai fabriqué (un PDF d'une page au contenu donné, en points)."""
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 400] /Contents 4 0 R /Resources << >> >>',
            b'<< /Length %d >>\nstream\n' % len(content) + content + b'\nendstream']
    out, at = b'%PDF-1.6\n%\xe2\xe3\xcf\xd3\n', []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += b'%d 0 obj\n' % i + o + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 5\n0000000000 65535 f \n' + b''.join(b'%010d 00000 n \n' % a for a in at)
    return out + b'trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % xref


class FichierAI(Base):
    #: tracés composés comme ceux d'un logo vectorisé : un O, un deux-points, un B, un cadre tracé d'un trait épais,
    #: un trait ouvert ; un détourage autour du tout
    CONTENT = (b'q 0 0 400 400 re W n\n0 0 0 rg 0 0 0 RG\n'
               b'20 20 60 60 re 35 35 30 30 re f*\n'
               b'100 20 10 10 re 100 50 10 10 re f\n'
               b'130 20 40 80 re 140 30 20 20 re 140 65 20 20 re f*\n'
               b'4 w 200 20 80 80 re S\n2 w 20 200 m 120 260 l 220 200 l S\nQ\n')

    def test_import_puis_s_dans_chaque_mode(self):
        from vectordrive.io import pdf_stroke
        self.addCleanup(setattr, pdf_stroke, 'MODE', pdf_stroke.MODE)
        f = pathlib.Path(tempfile.mkdtemp()) / 'logo.ai'
        f.write_bytes(ai(self.CONTENT))
        for mode, n in (('filaire', 9), ('les_deux', 12), ('contours', 10)):
            pdf_stroke.MODE = mode
            doc = self.new()
            self.w._import_file(str(f))
            ref = contours(doc)
            self.assertEqual(sum(ref.values()), n, mode)
            for step in range(8):
                self.w.canvas.select(self.top())
                done = self.w.explode_step()
                self.check(ref, 0, f'{mode}, appui {step + 1} ({done})')
                if not done:
                    break
            self.assertEqual(len(self.top()), n, mode)                 # au bout : un objet par contour


if __name__ == '__main__':
    unittest.main()
