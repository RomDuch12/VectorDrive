"""Round dui : un programme, un BAT ou un devis ne s'écrit jamais à moitié à la place de celui d'avant ; un compagnon
.vdz manqué est dit ; une opération en double aussi ; le formulaire d'une opération montre ses champs sur un petit écran."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

import builtins  # noqa: E402
import contextlib  # noqa: E402
import errno  # noqa: E402
import io  # noqa: E402
import pathlib  # noqa: E402
import tempfile  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import tests  # noqa: E402,F401
from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, post  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape, Text  # noqa: E402
from vectordrive.io import companion, proof, quote_page, registry  # noqa: E402

REAL = io.open


class Full:
    """Un fichier ouvert en écriture sur un disque qui n'a plus que `room[0]` octets."""

    def __init__(self, f, room):
        self.f, self.room = f, room

    def write(self, data):
        if len(data) > self.room[0]:
            self.f.write(data[:self.room[0]])
            self.room[0] = 0
            raise OSError(errno.ENOSPC, 'No space left on device')
        self.room[0] -= len(data)
        return self.f.write(data)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.f.close()

    def __getattr__(self, name):
        return getattr(self.f, name)


@contextlib.contextmanager
def full_disk(folder, room):
    left, root = [room], str(folder).lower()

    def opened(file, mode='r', *a, **k):
        f = REAL(file, mode, *a, **k)
        return Full(f, left) if set(mode) & set('wax') and str(file).lower().startswith(root) else f
    with mock.patch.object(io, 'open', opened), mock.patch.object(builtins, 'open', opened):
        yield


class Folder(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = pathlib.Path(d.name)

    def kept(self, name, write):
        """`write` écrit deux fois `name`, la deuxième sur un disque plein à mi-chemin : le premier reste."""
        f = self.dir / name
        write(f)
        good = f.read_bytes()
        with full_disk(self.dir, len(good) // 2), self.assertRaises(OSError) as got:
            write(f)
        self.assertEqual(f.read_bytes(), good)
        self.assertEqual([p.name for p in self.dir.iterdir()], [name])
        return got.exception


def drawing():
    doc = Document()
    doc.add(Shape(path=geom.Path([geom.rect(0, 0, 40, 20)]), tool=1))
    doc.add(Shape(path=geom.Path([geom.circle((20, 10), 5)]), tool=2))
    doc.add(Text(text='Essai', size=5.0, tool=2))
    return doc


class Whole(Folder):
    def test_program_bytes_as_before(self):
        a, b = self.dir / 'a.nc', self.dir / 'b.nc'
        for enc in ('ascii', 'utf-8', 'cp1252', 'utf-8-sig'):
            text = 'O0001 (ÉTÉ €)\nG0 X1\nM30\n%\n'
            a.write_text(text, encoding=enc, errors='replace', newline='\r\n')
            post.write_text(b, text, enc)
            self.assertEqual(a.read_bytes(), b.read_bytes(), enc)

    def test_program_cut_keeps_the_old_one(self):
        ex = self.kept('p.nc', lambda f: post.write_text(f, 'G1 X1 Y1\n' * 200))
        self.assertIn('disque plein', str(ex))

    def test_proof_and_quote(self):
        self.kept('bat.pdf', lambda f: proof.write(drawing(), f, proof.ProofInfo(reference='R')))
        data = {'client': 'Client', 'lignes': [{'designation': 'G', 'quantite': 1, 'prix_unitaire': 10, 'total': 10}]}
        (self.dir / 'bat.pdf').unlink()
        self.kept('devis.pdf', lambda f: quote_page.write(f, data))

    def test_no_new_file_allowed_written_straight(self):
        f = self.dir / 'p.nc'
        f.write_bytes(b'avant')

        def opened(file, mode='r', *a, **k):
            if 'x' in mode:
                raise PermissionError(errno.EACCES, 'refusé', str(file))
            return REAL(file, mode, *a, **k)
        with mock.patch.object(builtins, 'open', opened):
            registry.write_whole(f, b'apres')
        self.assertEqual(f.read_bytes(), b'apres')

    def test_missing_folder_said(self):
        with self.assertRaises(OSError) as got:
            post.write_text(self.dir / 'parti' / 'p.nc', 'M30\n')
        self.assertIn('dossier introuvable', str(got.exception))


class Twice(unittest.TestCase):
    """Un parcours créé deux fois : dit au contrôle avant l'écriture (« Rien de particulier à signaler » avant)."""

    def notes(self, *depths, kind='contour', tool='fraise'):
        from vectordrive.cam import preflight, strategies
        doc = Document()
        doc.add(Shape(path=geom.Path([geom.rect(0, 0, 40, 20)]), tool=1))
        t = model.CamTool(name='Outil', kind=tool, diameter=2.0)
        s = model.CamSetup(tools=[t], operations=[
            model.Operation(kind=kind, name=f'Op {i}', tool_id=t.id, depth=d) for i, d in enumerate(depths)])
        tps = strategies.compute_all(doc, s)
        self.assertEqual(len(tps), len(depths))
        return [text for _lv, text in preflight.inspect(doc, s, tps).notes if 'en double' in text]

    def test_said_once_per_copy(self):
        self.assertEqual(len(self.notes(1.0, 1.0)), 1)
        self.assertIn('« Op 1 » (n° 2)', self.notes(1.0, 1.0)[0])
        self.assertEqual(len(self.notes(1.0, 1.0, 1.0)), 2)

    def test_not_for_another_depth_or_a_laser(self):
        self.assertEqual(self.notes(1.0, 2.0), [])
        self.assertEqual(self.notes(1.0, 1.0, kind='laser_gravure', tool='laser'), [])


class Window(Folder):
    def setUp(self):
        super().setUp()
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.close)

    def close(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()

    def test_companion_missed(self):
        w, f = self.w, self.dir / 'p.vnd'
        for L in drawing().layers:
            for it in L.items:
                w.canvas.doc.add(it)
        self.assertTrue(w._write(str(f)))
        before = companion.companion_path(f).read_bytes()
        w.modified = True
        with full_disk(self.dir, f.stat().st_size + 400), mock.patch.object(QMessageBox, 'critical') as said:
            self.assertFalse(w._write(str(f)))
        self.assertIn('p.vnd est écrit, mais pas le fichier .vdz', said.call_args.args[2])
        self.assertIn('disque plein', said.call_args.args[2])
        self.assertTrue(w.modified)
        self.assertEqual(companion.companion_path(f).read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir() if p.suffix == '.tmp'), [])
        self.assertFalse(w.changed_on_disk(str(f)))                      # Ctrl+S : pas « un autre poste »

    def form(self, width):
        from vectordrive.ui.cam_panel import FieldsDialog
        screen = types.SimpleNamespace(availableGeometry=lambda: QRect(0, 0, width, 720))
        with mock.patch.object(FieldsDialog, 'screen', lambda _s: screen):
            d = FieldsDialog(self.w.cam_panel, None, model.Operation(kind='poche'), self.w.canvas.doc,
                             tools=[model.CamTool(name='Fraise 3', diameter=3.0)])
        self.addCleanup(d.deleteLater)
        return d

    def test_form_on_a_small_screen(self):
        def labels(d):
            return {n: lab.wordWrap() for n, (lab, w) in d.rows.items() if isinstance(lab, QLabel) and lab is not w}
        small, large = self.form(1280), self.form(1920)
        self.assertEqual(small.width(), 1240)
        for n in ('depth', 'rest_previous', 'finish_feed'):
            self.assertTrue(labels(small)[n], n)
            self.assertFalse(labels(large)[n], n)
        lab = small.rows['rest_previous'][0]
        self.assertLess(lab.minimumWidth(), lab.fontMetrics().horizontalAdvance(lab.text()) * 0.7)
        self.assertGreaterEqual(lab.minimumHeight(), lab.heightForWidth(lab.minimumWidth()))


if __name__ == '__main__':
    unittest.main()
