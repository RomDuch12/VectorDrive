"""Round « rimports » (demande du 16/12 : « Imports impossibles (sur la version 1.235) eps-ai-pdf »). Fichiers
FABRIQUÉS ici : fiche de Mac dite, remplacée par le vrai fichier voisin, absente des listes et des imports multiples ;
dessin importé hors de la vue montré ; fichier copié dans l'explorateur collé ; fichier lâché sur le ruban ouvert ;
fichier vide, coupé, en téléchargement, page web, PDF protégé, Illustrator sans PDF, extension fausse : dits."""
import os
import pathlib
import pickle
import struct
import tempfile
import unittest
import zlib
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rimports.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Image, Path, Shape  # noqa: E402
from vectordrive.io import registry  # noqa: E402

#: une fiche de Mac : AppleDouble, « Mac OS X », le reste à zéro, 4 096 octets
MAC = b'\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        \x00\x02'.ljust(4096, b'\x00')
MM = 72 / 25.4
YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


FONT = b'<< /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>'


def pdf(content: bytes, resources: bytes = FONT, extra=()) -> bytes:
    """PDF d'une page de 300 × 300 mm au contenu donné ; `extra` : objets de plus, à partir du n° 5."""
    side = b'%.3f' % (300 * MM)
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ' + side + b' ' + side + b'] /Contents 4 0 R /Resources '
            + resources + b' >>', b'<< /Length %d >>\nstream\n' % len(content) + content + b'\nendstream', *extra]
    out, at = b'%PDF-1.6\n%\xe2\xe3\xcf\xd3\n', []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += b'%d 0 obj\n' % i + o + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1) + b''.join(b'%010d 00000 n \n' % a for a in at)
    return out + b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, xref)


def box(x, y, w, h, color=b'0 0 0') -> bytes:
    """Rectangle plein, en mm."""
    return color + b' rg %.3f %.3f %.3f %.3f re f\n' % (x * MM, y * MM, w * MM, h * MM)


def png(w=8, h=6) -> bytes:
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) \
        + chunk(b'IDAT', zlib.compress((b'\0' + b'\x20\x60\xa0' * w) * h)) + chunk(b'IEND', b'')


SQUARE = pdf(box(5, 5, 30, 30))
SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="9mm" height="9mm" viewBox="0 0 9 9">'
       b'<path d="M0 0H9V9H0z"/></svg>')


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix='rimports_'))
        self.asked, self.answer = [], YES
        for kind in ('critical', 'warning', 'information', 'question'):
            p = mock.patch.object(QMessageBox, kind, self._box(kind))
            p.start()
            self.addCleanup(p.stop)

    def _box(self, kind):
        def f(_parent, title, text, *a, **k):
            self.asked.append((kind, title, text))
            return self.answer
        return f

    def put(self, name: str, data: bytes) -> str:
        p = self.dir / name
        p.write_bytes(data)
        return str(p)

    def refused(self, name: str, data: bytes, *words) -> Exception:
        """La lecture est refusée, avec un message qui contient `words` et rien de l'anglais des bibliothèques."""
        with self.assertRaises(ValueError) as cm:
            registry.open_document(self.put(name, data))
        text = str(cm.exception)
        for w in words:
            self.assertIn(w, text)
        self.assertNotIn('Error', text)
        return cm.exception


class Reading(Base):
    def test_mac_card_is_named_and_gives_the_real_file(self):
        real = self.put('logo.ai', SQUARE)
        for name in ('_logo.ai', '._logo.ai', '_logo (1).ai'):
            ex = self.refused(name, MAC, 'fiche créée par un Mac', 'aucun dessin', 'logo.ai')
            self.assertEqual(ex.neighbour, real)
        ex = self.refused('_seul.pdf', MAC, 'fiche créée par un Mac', '« seul.pdf »', 'expéditeur')
        self.assertEqual(ex.neighbour, '')
        ex = self.refused('copie.eps', MAC, 'fiche créée par un Mac')
        self.put('vide.pdf', b'')                        # le voisin doit être un vrai fichier
        self.assertEqual(self.refused('_vide.pdf', MAC, 'fiche').neighbour, '')

    def test_online_file_is_never_read(self):
        """Un fichier resté en ligne (OneDrive) : jamais lu pour savoir si c'est une fiche ; son nom en décide."""
        from vectordrive.io import file_check as F
        self.put('logo.ai', SQUARE)
        files = [self.put('._x.ai', MAC), self.put('_logo.ai', MAC), self.put('_seul.ai', MAC),
                 self.put('_gros.ai', SQUARE * 100)]
        with mock.patch.object(F, 'online', lambda p: True), \
                mock.patch.object(F, 'is_mac_file', side_effect=AssertionError('lu')):
            self.assertEqual(F.mac_files(files), files[:2])
        self.assertEqual(F.mac_files(files), files[:3])
        (self.dir / 'x.pdf').mkdir()
        with self.assertRaises(ValueError) as cm:
            registry.open_document(str(self.dir / 'x.pdf'))
        self.assertIn('dossier', str(cm.exception))

    def test_the_error_crosses_processes(self):
        """Plusieurs fichiers sont lus en processus : le message et le voisin en reviennent."""
        self.put('logo.pdf', SQUARE)
        ex = pickle.loads(pickle.dumps(registry.read_for_open(self.put('_logo.pdf', MAC))))
        self.assertIn('Mac', str(ex))
        self.assertTrue(ex.neighbour.endswith('logo.pdf'))

    def test_unfinished_files(self):
        self.refused('a.pdf', b'', 'vide (0 octet)', 'télécharger')
        for ext in ('ai', 'svg', 'dxf'):
            self.refused(f'a.{ext}', b'', 'vide (0 octet)')
        self.put('b.pdf.part', SQUARE[:200])
        self.refused('b.pdf', b'', 'incomplet')          # Firefox : le nom final vide, à côté de « .part »
        self.refused('c.pdf.crdownload', SQUARE, 'incomplet')
        self.refused('d.ai', b'\x00' * 9000, 'incomplet')
        big = pdf(zlib.compress(b''), extra=[b'<< /Length 9000 >>\nstream\n' + b'x' * 9000 + b'\nendstream'])
        self.refused('e.pdf', big[:120], 'incomplet')

    def test_web_page_instead_of_the_drawing(self):
        self.refused('a.pdf', b'\n<!DOCTYPE html>\n<html><body>Connexion</body></html>', 'page web')
        self.refused('a.ai', b'<html lang="fr">', 'page web')

    def test_protected_pdf(self):
        import io
        from pypdf import PdfReader, PdfWriter
        w = PdfWriter(clone_from=PdfReader(io.BytesIO(SQUARE)))
        w.encrypt(user_password='fermé', owner_password='atelier', algorithm='RC4-128')
        out = io.BytesIO()
        w.write(out)
        self.refused('a.pdf', out.getvalue(), 'protégé', 'mot de passe')
        self.refused('a.ai', out.getvalue(), 'protégé')
        w = PdfWriter(clone_from=PdfReader(io.BytesIO(SQUARE)))           # limité à l'impression : s'ouvre
        w.encrypt(user_password='', owner_password='atelier', algorithm='RC4-128')
        out = io.BytesIO()
        w.write(out)
        self.assertEqual(len(list(registry.open_document(self.put('b.pdf', out.getvalue())).iter_leaves())), 1)

    def test_illustrator_without_pdf(self):
        words = (b'BT /F1 12 Tf 60 700 Td (This is an Adobe Illustrator File that was saved) Tj 0 -14 Td '
                 b'(without PDF Content. To Place or open this file) Tj ET')
        self.refused('a.ai', pdf(words), 'sans PDF compatible', 'Enregistrer sous', 'SVG')

    def test_content_wins_over_extension(self):
        for name, data, kind in (('a.eps', SQUARE, Shape), ('b.pdf', png(), Image), ('c.ai', png(), Image),
                                 ('d.ai', SVG, Shape), ('e.png', SQUARE, Shape), ('sans_extension', SQUARE, Shape)):
            with self.subTest(name):
                d = registry.open_document(self.put(name, data))
                leaves = list(d.iter_leaves())
                self.assertEqual([type(t) for t in leaves], [kind])
                self.assertIn('malgré son extension', d.report[0])
        self.refused('f.dxf', b'AC1032' + b'\x01' * 200, 'DWG', 'renommer en .dwg')
        self.refused('g.ai', b'\x07\x08' * 400, '.ai', 'ni PDF ni dessin Illustrator', 'expéditeur')

    def test_right_content_says_nothing(self):
        d = registry.open_document(self.put('a.ai', SQUARE))
        self.assertEqual(d.report, [])
        self.assertEqual(d.source_format, 'ai')
        with self.assertRaises(ValueError) as cm:        # message d'avant, pour une extension inconnue
            registry.open_document(self.put('a.xyz', b'texte'))
        self.assertIn('.xyz', str(cm.exception))
        self.refused('_a.dxf', MAC, 'fiche')             # (échoue avant : le reste de l'essai est un témoin)

    def test_only_an_image(self):
        raw = zlib.compress(b'\x20\x60\xa0' * 48)
        im = (b'<< /Type /XObject /Subtype /Image /Width 8 /Height 6 /ColorSpace /DeviceRGB /BitsPerComponent 8 '
              b'/Filter /FlateDecode /Length %d >>\nstream\n' % len(raw)) + raw + b'\nendstream'
        res = b'<< /XObject << /I0 5 0 R >> >>'
        d = registry.open_document(self.put('a.pdf', pdf(b'q 80 0 0 60 50 50 cm /I0 Do Q', res, [im])))
        self.assertEqual([type(t) for t in d.iter_leaves()], [Image])
        self.assertIn('Vectoriser', d.report[0])
        d = registry.open_document(self.put('b.pdf', pdf(b'q 80 0 0 60 50 50 cm /I0 Do Q ' + box(1, 1, 5, 5), res,
                                                         [im])))
        self.assertFalse(any('Vectoriser' in r for r in d.report))

    def test_white_logo_is_shown(self):
        d = registry.open_document(self.put('a.pdf', pdf(box(5, 5, 30, 30, b'1 1 1'))))
        self.assertEqual(len(list(d.iter_leaves(visible_only=True))), 1)
        self.assertIn('blanc', d.report[0])
        d = registry.open_document(self.put('b.pdf', pdf(box(5, 5, 30, 30, b'1 1 1') + box(50, 50, 5, 5))))
        self.assertEqual([L.visible for L in d.layers if L.name.endswith('(blanc)')], [False])     # comme avant


    def test_dxf_fill_and_outline_are_one_contour(self):
        """Illustrator écrit chaque forme pleine deux fois (remplissage et contour) : elle s'usinait deux fois."""
        import ezdxf
        d = ezdxf.new()
        ms = d.modelspace()
        square = [(0, 0), (20, 0), (20, 10), (0, 10)]
        curve = [(50, 0), (70, 0), (70, 25), (50, 0)]
        for pts in (square, curve):
            ms.add_hatch(color=1).paths.add_polyline_path(pts, is_closed=True)
        ms.add_lwpolyline(square, close=True, dxfattribs={'color': 1})
        ms.add_lwpolyline(curve, close=True, dxfattribs={'color': 1})
        ms.add_hatch(color=1).paths.add_polyline_path([(100, 0), (110, 0), (110, 9), (100, 9)], is_closed=True)   # seul
        ms.add_hatch(color=3).paths.add_polyline_path(square, is_closed=True)                # d'une autre couleur
        ms.add_lwpolyline([(0, 0), (20, 0), (0, 10), (20, 10)], close=True, dxfattribs={'color': 1})    # autre tracé
        p = self.dir / 'a.dxf'
        d.saveas(p)
        got = registry.open_document(str(p))
        self.assertEqual(len(list(got.iter_leaves())), 5)
        self.assertEqual(sum(1 for t in got.iter_leaves() if t.bbox()[0] == 100), 1)
        self.assertIn('2 contour(s)', ' '.join(got.report))

    def dxf(self, name, fill, outline, units=4, **kw):
        """Un DXF : un remplissage `fill` et un contour `outline` (points, ou (x, y, renflement)), de la même
        couleur."""
        import ezdxf
        d = ezdxf.new()
        d.header['$INSUNITS'] = units
        ms = d.modelspace()
        ms.add_hatch(color=1).paths.add_polyline_path(fill, is_closed=True)
        ms.add_lwpolyline(outline, close=True, format=kw.get('format', 'xy'), dxfattribs={'color': 1})
        p = self.dir / f'{name}.dxf'
        d.saveas(p)
        got = registry.open_document(str(p))
        return len(list(got.iter_leaves())), ' '.join(got.report)

    def test_dxf_fill_and_outline_of_other_shapes_both_stay(self):
        """Relecture du 17/12 : même cadre et même longueur à 0,2 % près ne font pas le même tracé."""
        b = 0.41421356                                   # renflement d'un quart de cercle
        rounded = [(0.5, 0, 0), (199.5, 0, b), (200, 0.5, 0), (200, 99.5, b), (199.5, 100, 0), (0.5, 100, b),
                   (0, 99.5, 0), (0, 0.5, b)]
        cases = {
            'triangles': ([(0, 0), (50, 0), (0, 50)], [(50, 0), (50, 50), (0, 50)]),
            'equerres': ([(0, 0), (60, 0), (60, 10), (10, 10), (10, 60), (0, 60)],
                         [(60, 60), (0, 60), (0, 50), (50, 50), (50, 0), (60, 0)]),
            'encoche': ([(0, 0), (500, 0), (500, 2), (510, 2), (510, 0), (1000, 0), (1000, 500), (0, 500)],
                        [(0, 0), (1000, 0), (1000, 500), (0, 500)]),
            'chanfrein': ([(0, 0), (600, 0), (600, 399), (599, 400), (0, 400)],
                          [(0, 0), (600, 0), (600, 400), (0, 400)]),
            'miroir': ([(0, 0), (30, 0), (0, 40)], [(30, 0), (30, 40), (0, 40)]),
            'decale': ([(0.011, 0), (100.011, 0), (100.011, 50), (0.011, 50)], [(0, 0), (100, 0), (100, 50), (0, 50)]),
        }
        for name, (fill, outline) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.dxf(name, fill, outline)[0], 2)
        with self.subTest('congés'):
            n, said = self.dxf('conges', [(0, 0), (200, 0), (200, 100), (0, 100)], rounded, format='xyb')
            self.assertEqual(n, 2)
            self.assertNotIn('deux fois', said)

    def test_dxf_true_twins_still_one(self):
        """Le même tracé, d'un autre point de départ, dans l'autre sens, à moins de 0,01 mm : lu une fois ; aussi
        quand le fichier déclare des mètres mais écrit des mm."""
        sq = [(0, 0), (100, 0), (100, 50), (0, 50)]
        turned = [(100.005, 50), (100.005, 0), (0.005, 0), (0.005, 50)]
        for units in (4, 0, 6):
            with self.subTest(units=units):
                n, said = self.dxf(f'u{units}', sq, turned, units)
                self.assertEqual(n, 1)
                self.assertIn('1 contour(s)', said)

    def test_dxf_many_fills_are_not_compared_pairwise(self):
        """Une colonne de carrés pleins : chaque remplissage n'est comparé qu'à son voisin de grille, pas à tous."""
        import ezdxf
        from vectordrive.io import dxf as D
        d = ezdxf.new()
        ms = d.modelspace()
        for i in range(300):
            sq = [(0, 6 * i), (5, 6 * i), (5, 6 * i + 5), (0, 6 * i + 5)]
            ms.add_lwpolyline(sq, close=True, dxfattribs={'color': 1})
            ms.add_hatch(color=1).paths.add_polyline_path(sq, is_closed=True)
        p = self.dir / 'colonne.dxf'
        d.saveas(p)
        with mock.patch.object(D, '_far', side_effect=D._far) as far:
            got = registry.open_document(str(p))
        self.assertEqual(len(list(got.iter_leaves())), 300)
        self.assertLessEqual(far.call_count, 600)


class Lists(Base):
    def test_mac_cards_are_not_listed(self):
        from vectordrive.ui.symbols import list_dir, walk_files
        sub = self.dir / 'lot'
        sub.mkdir()
        self.put('logo.ai', SQUARE)
        self.put('_logo.ai', MAC)
        self.put('_seule.pdf', MAC)
        self.put('_vrai.pdf', SQUARE)                    # un vrai dessin dont le nom commence par « _ »
        (sub / '._x.dxf').write_bytes(MAC)
        (sub / 'x.dxf').write_bytes(b'0\nEOF\n')
        exts = ('.ai', '.pdf', '.dxf')
        files, dirs, stats = list_dir(self.dir, exts)
        self.assertEqual(sorted(f.name for f in files), ['_vrai.pdf', 'logo.ai'])
        self.assertEqual([d.name for d in dirs], ['lot'])
        self.assertEqual(sorted(f.name for f in walk_files(self.dir, exts)), ['_vrai.pdf', 'logo.ai', 'x.dxf'])

    def test_a_share_is_read_as_little_as_possible(self):
        """Sur un partage, seules les fiches dont le vrai fichier est dans la liste sont lues."""
        from vectordrive.io import file_check
        for n, data in (('a.pdf', SQUARE), ('_a.pdf', MAC), ('_b.pdf', MAC), ('c.pdf', SQUARE)):
            self.put(n, data)
        read = []

        def head(p, n=0, real=file_check._head):
            read.append(pathlib.Path(p).name)
            return real(p, n)
        with mock.patch.object(file_check, '_head', head), os.scandir(self.dir) as sc:
            self.assertEqual(file_check.mac_names(list(sc), remote=True), {'_a.pdf'})
        self.assertEqual(read, ['_a.pdf'])


class Window(Base):
    def setUp(self):
        super().setUp()
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.resize(1600, 900)
        self.w.show()
        app.processEvents()
        self.addCleanup(self._close)

    def _close(self):
        app.clipboard().clear()
        self.w.modified = False
        for d in self.w.docs:
            d.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def busy(self):
        """Un dessin en cours, regardé de près : une plaque de 60 × 40."""
        self.w.canvas.doc.add(Shape(path=Path([geom.rect(0, 0, 60, 40)])))
        self.w.canvas.fit((0, 0, 60, 40))
        return self.w.canvas

    def view(self):
        c = self.w.canvas
        return (*c.to_doc(QPointF(0, c.height())), *c.to_doc(QPointF(c.width(), 0)))

    def assertSeen(self, b):
        v = self.view()
        self.assertTrue(v[0] <= b[0] and v[1] <= b[1] and b[2] <= v[2] and b[3] <= v[3], (b, v))
        self.assertGreaterEqual(max(b[2] - b[0], b[3] - b[1]) * self.w.canvas.scale, 24)

    def import_(self, path):
        with mock.patch.object(QFileDialog, 'getOpenFileName', lambda *a, **k: (path, '')):
            self.w.import_dialog()

    def drop(self, target, files):
        m = QMimeData()
        m.setUrls([QUrl.fromLocalFile(str(f)) for f in files])
        ev = QDropEvent(QPointF(400, 300), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, m,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        target.dropEvent(ev)
        app.processEvents()
        return ev

    def msg(self):
        return self.w.statusBar().currentMessage()

    def leaves(self):
        return list(self.w.canvas.doc.iter_leaves())

    # --- fiches de Mac ---
    def test_opening_a_card_gives_the_real_drawing(self):
        real, card = self.put('logo.ai', SQUARE), self.put('_logo.ai', MAC)
        self.assertTrue(self.w.open_path(card))
        self.assertEqual([a[0] for a in self.asked], ['question'])
        self.assertIn('« logo.ai »', self.asked[0][2])
        self.assertEqual(pathlib.Path(self.w.canvas.doc.source_path), pathlib.Path(real))
        self.assertEqual(len(self.leaves()), 1)

    def test_declined_or_alone(self):
        self.put('logo.ai', SQUARE)
        self.answer = NO
        self.assertFalse(self.w.open_path(self.put('_logo.ai', MAC)))
        self.assertFalse(self.w.open_path(self.put('_autre.pdf', MAC)))
        self.assertEqual([a[0] for a in self.asked], ['question', 'critical'])
        self.assertIn('fiche créée par un Mac', self.asked[1][2])
        self.assertEqual(self.leaves(), [])

    def test_import_drop_and_library_take_the_real_one_too(self):
        self.put('logo.ai', SQUARE)
        card = self.put('_logo.ai', MAC)
        for n, do in enumerate((self.import_, lambda p: self.drop(self.w.canvas, [p]), self.w.insert_symbol), 1):
            do(card)
            self.assertEqual(len(self.leaves()), n)
        self.assertEqual([a[0] for a in self.asked], ['question'] * 3)

    def test_several_files_open_without_the_cards(self):
        files = [self.put('_a.ai', MAC), self.put('a.ai', SQUARE), self.put('_b.pdf', MAC), self.put('b.pdf', SQUARE)]
        self.assertEqual(self.w.open_paths(files), 2)
        self.assertEqual(self.asked, [])
        self.assertIn('2 fiche(s) de Mac', self.msg())

    def test_several_files_dropped_without_the_cards(self):
        files = [self.put('_a.ai', MAC), self.put('a.ai', SQUARE), self.put('b.pdf', SQUARE), self.put('._b.pdf', MAC)]
        self.drop(self.w.canvas, files)
        self.assertEqual(self.asked, [])
        self.assertEqual(len(self.leaves()), 2)
        self.assertIn('2 fiche(s) de Mac', self.msg())

    def test_only_cards(self):
        self.put('a.ai', SQUARE)
        self.put('b.pdf', SQUARE)
        cards = [self.put('_a.ai', MAC), self.put('_b.pdf', MAC)]
        self.assertEqual(self.w.open_paths(cards), 2)
        self.assertEqual([a[0] for a in self.asked], ['question'])           # une seule question
        self.asked.clear()
        self.assertEqual(self.w.open_paths([self.put('_c.ai', MAC), self.put('_d.ai', MAC)]), 0)
        self.assertEqual([a[0] for a in self.asked], ['critical'])

    # --- un import qui se voit ---
    def test_import_out_of_view_is_shown(self):
        c = self.busy()
        far = self.put('loin.pdf', pdf(box(200, 200, 30, 30)))
        for do in (self.import_, lambda p: self.drop(c, [p])):
            c.fit((0, 0, 60, 40))
            do(far)
            self.assertSeen((200, 200, 230, 230))
            self.assertSeen((0, 0, 60, 40))              # le dessin en cours reste en vue aussi
            self.assertIn('vue est portée', self.msg())
            self.assertTrue(c.previous_view())           # « Vue précédente » : celle d'avant
            v = self.view()
            self.assertTrue(v[0] <= 0 and v[2] < 80, v)

    def test_ctrl_z_gives_the_view_back(self):
        """Relecture du 17/12 : Ctrl+Z retire l'import et rend la vue d'avant."""
        c = self.busy()
        before, n = self.view(), len(self.leaves())
        self.import_(self.put('loin.pdf', pdf(box(250, 250, 30, 30))))
        self.assertNotEqual(self.view(), before)
        self.w.undo()
        self.assertEqual(len(self.leaves()), n)
        for a, b in zip(self.view(), before):
            self.assertAlmostEqual(a, b, 6)
        self.assertGreater(c.scale, 0)

    def far_import_then(self, do, undos):
        """Un import hors de la vue, `do()`, puis `undos` Ctrl+Z ; rend (vue d'avant l'import, vue après `do`)."""
        c = self.busy()
        before = self.view()
        self.import_(self.put('loin.pdf', pdf(box(250, 250, 30, 30))))
        do(c)
        after = self.view()
        for _ in range(undos):
            self.w.undo()
        return before, after

    def assertView(self, v):
        for a, b in zip(self.view(), v):
            self.assertAlmostEqual(a, b, 6)

    def test_ctrl_z_leaves_a_view_changed_since(self):
        """Contre-vérification du 17/12 : la vue changée par l'utilisateur après l'import n'est pas reprise."""
        _before, after = self.far_import_then(lambda c: c.zoom_at(4.0, QPointF(300, 200)), 1)
        self.assertView(after)                           # zoom sur un détail, Ctrl+Z : la vue ne saute pas

    def test_ctrl_z_twice_after_moving_and_drawing(self):
        def move_and_draw(c):
            c.ox += 80
            c.update()
            self.w.push_undo()
            c.doc.add(Shape(path=Path([geom.rect(1, 1, 3, 3)])))
        _before, after = self.far_import_then(move_and_draw, 2)
        self.assertView(after)

    def test_ctrl_z_twice_without_moving_still_gives_the_view_back(self):
        def draw(c):
            self.w.push_undo()
            c.doc.add(Shape(path=Path([geom.rect(1, 1, 3, 3)])))
        before, _after = self.far_import_then(draw, 2)
        self.assertView(before)

    def test_import_already_in_view_does_not_move_it(self):
        self.busy()
        before = self.view()
        self.import_(self.put('la.pdf', SQUARE))
        self.assertEqual(self.view(), before)
        self.assertNotIn('vue est portée', self.msg())
        self.import_(self.put('loin.pdf', pdf(box(250, 250, 9, 9))))         # (échoue avant)
        self.assertNotEqual(self.view(), before)

    def test_import_touching_the_view_does_not_move_it(self):
        """Relecture du 17/12 : un import qui déborde de la vue, ou vu de près en son milieu, laisse la vue."""
        c = self.busy()
        v = self.view()
        edge = v[2] - 1                                  # commence 1 mm avant le bord droit
        for name, data in (('deborde.pdf', pdf(box(edge, 20, 200, 30))),
                           ('autour.pdf', pdf(box(10, 10, 280, 280)))):
            before = self.view()
            self.import_(self.put(name, data))
            self.assertEqual(self.view(), before, name)
        self.assertGreater(c.scale, 0)

    def test_tiny_or_very_far_import(self):
        c = self.busy()
        svg = (b'<svg xmlns="http://www.w3.org/2000/svg" width="100000mm" height="9mm" viewBox="0 0 100000 9">'
               b'<path d="M99990 0h9v9h-9z"/></svg>')
        self.import_(self.put('tres_loin.svg', svg))
        new = self.leaves()[-1].bbox()
        self.assertGreater(new[0], 90000)
        self.assertSeen(new)                             # l'import seul : tout le dessin le rendrait invisible
        c.fit((0, 0, 60000, 40000))
        self.import_(self.put('petit.pdf', SQUARE))
        self.assertGreaterEqual(30 * c.scale, 24)

    def test_masked_import_is_told(self):
        self.busy()
        ocg = [b'<< /Type /OCG /Name (Cotes) >>']
        data = pdf(b'/OC /M0 BDC ' + box(5, 5, 30, 30) + b'EMC', b'<< /Properties << /M0 5 0 R >> >>', ocg)
        data = data.replace(b'/Type /Catalog /Pages 2 0 R', b'/Type /Catalog /Pages 2 0 R /OCProperties << /OCGs '
                                                            b'[5 0 R] /D << /OFF [5 0 R] /Order [5 0 R] >> >>')
        self.import_(self.put('masque.pdf', data))
        self.assertIn('« Cotes »', self.msg())
        self.assertIn('masqués', self.msg())

    def test_nothing_to_import(self):
        self.busy()
        n_layers, undo = len(self.w.canvas.doc.layers), len(self.w._undo)
        self.import_(self.put('rien.pdf', pdf(b'q Q')))
        self.assertEqual([a[:2] for a in self.asked], [('warning', 'Rien à importer')])
        self.assertIn('rien.pdf', self.asked[0][2])
        self.assertEqual((len(self.w.canvas.doc.layers), len(self.w._undo)), (n_layers, undo))

    def test_guides_only_is_not_contradictory(self):
        import ezdxf
        d = ezdxf.new()
        d.modelspace().add_xline((0, 10), (1, 0))
        d.saveas(self.dir / 'guides.dxf')
        self.import_(str(self.dir / 'guides.dxf'))
        self.assertEqual([a[:2] for a in self.asked], [('warning', 'Rien à importer')])
        self.assertIn('lignes de construction', self.asked[0][2])
        self.assertNotIn('reprises en guides', self.asked[0][2])

    def test_remark_of_the_reading_is_told(self):
        self.busy()
        self.import_(self.put('photo.pdf', png()))
        self.assertIn('malgré son extension', self.msg())

    # --- coller, lâcher hors du plan de travail ---
    def test_paste_files_copied_in_the_explorer(self):
        m = QMimeData()
        m.setUrls([QUrl.fromLocalFile(self.put(n, d)) for n, d in
                   (('_a.ai', MAC), ('a.ai', SQUARE), ('b.pdf', SQUARE), ('notes.xlsx', b'PK'))])
        app.clipboard().setMimeData(m)
        self.w.paste()
        self.assertEqual(len(self.leaves()), 2)
        self.assertEqual(self.asked, [])
        self.w.canvas.select(self.leaves()[:1])          # une copie faite ici passe toujours avant
        self.w.copy()
        self.w.paste()
        self.assertEqual(len(self.leaves()), 3)

    def test_paste_many_files_reads_aside_one_step_one_message(self):
        """Relecture du 17/12 : Ctrl+V de nombreux fichiers : lus hors du fil de l'interface (avec Annuler), UN pas
        d'annulation, un seul message pour les refusés."""
        from vectordrive.ui import progress
        self.busy()
        (self.dir / 'x.pdf').mkdir()
        good = [self.put(f'p{i}.pdf', pdf(box(5 + 40 * i, 5, 30, 30))) for i in range(12)]
        bad = [self.put('m1.pdf', b'rien de lisible ici' * 10), str(self.dir / 'x.pdf')]
        m = QMimeData()
        m.setUrls([QUrl.fromLocalFile(p) for p in good + bad])
        app.clipboard().setMimeData(m)
        n, steps = len(self.leaves()), len(self.w._undo)
        with mock.patch.object(progress, 'run', wraps=progress.run) as run:
            self.w.paste()
        self.assertEqual(len(self.leaves()), n + 12)
        self.assertEqual(len(self.w._undo), steps + 1)
        self.assertIn('Import de 14 fichiers', [c.args[1] for c in run.call_args_list])
        self.assertEqual([a[0] for a in self.asked], ['critical'])
        self.assertIn('m1.pdf', self.asked[0][2])
        self.assertIn('x.pdf', self.asked[0][2])
        self.w.undo()
        self.assertEqual(len(self.leaves()), n)

    def test_drag_from_vectordrive_never_opens(self):
        """Relecture du 17/12 : un glisser parti de VectorDrive (ev.source() non nul) n'ouvre rien ; seuls les
        fichiers lus sont pris ; les autres d'un lot : un message."""
        self.busy()
        self.w._on_doc_changed()                         # (un onglet vide serait remplacé)
        n = len(self.w.docs)
        with mock.patch.object(QDropEvent, 'source', lambda _ev: self.w):
            ev = self.drop(self.w, [self.put('a.ai', SQUARE)])
        self.assertFalse(ev.isAccepted())
        self.assertEqual(len(self.w.docs), n)
        (self.dir / 'dossier').mkdir()
        self.drop(self.w, [self.put('x.exe', b'MZ'), str(self.dir / 'dossier'), self.put('n.txt', b'x')])
        self.assertEqual((len(self.w.docs), self.asked), (n, []))
        self.drop(self.w, [self.put('x.exe', b'MZ'), self.put('n.txt', b'x'), self.put('m.pdf', b'rien' * 9),
                           self.put('b.pdf', SQUARE)])
        self.assertEqual(len(self.w.docs), n + 1)
        self.assertEqual([a[0] for a in self.asked], ['critical'])
        for name in ('x.exe', 'n.txt', 'm.pdf'):
            self.assertIn(name, self.asked[0][2])

    def test_drop_outside_the_drawing_opens(self):
        self.busy()
        self.w._on_doc_changed()
        n = len(self.w.docs)
        self.assertTrue(self.w.acceptDrops())
        ev = self.drop(self.w, [self.put('_a.ai', MAC), self.put('a.ai', SQUARE), self.put('b.pdf', SQUARE)])
        self.assertTrue(ev.isAccepted())
        self.assertEqual(ev.dropAction(), Qt.DropAction.CopyAction)          # l'explorateur garde son fichier
        self.assertEqual(len(self.w.docs), n + 2)
        self.assertEqual(self.asked, [])


if __name__ == '__main__':
    unittest.main()
