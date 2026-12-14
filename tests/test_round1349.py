"""Round rassoc (demande du 13/12) : ouvrir dans VectorDrive les pièces jointes d'un mail depuis MailCraft, qui lance
le programme associé par Windows — « Ouvrir avec » posé par l'installateur sans prendre l'application par défaut,
plusieurs fichiers en arguments, une seule fenêtre, pièce jointe d'un dossier temporaire copiée avant l'ouverture.
Aucune installation, aucune écriture dans le registre : l'installateur se vérifie en texte."""
import importlib.util
import os
import pathlib
import re
import shutil
import stat
import struct
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rassoc.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
BEFORE = 'avant : seul .vdz associé, un seul fichier en argument, la pièce jointe ouverte dans le dossier temporaire'
#: demandés par l'utilisateur (13/12)
ASKED = ('dxf', 'dwg', 'ai', 'eps', 'svg', 'pdf', 'step', 'stp')


def launcher():
    """VectorDrive.py chargé sous un nom à lui (le module peut l'être déjà sous un autre : chargé deux fois sans
    conflit)."""
    spec = importlib.util.spec_from_file_location('vd_lanceur_rassoc', ROOT / 'VectorDrive.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def cube_stl(path, size=10.0):
    v = [(x, y, z) for x in (0, size) for y in (0, size) for z in (0, size)]
    faces = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
             (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    with open(path, 'wb') as fh:
        fh.write(b'\0' * 80 + struct.pack('<I', len(faces)))
        for f in faces:
            fh.write(struct.pack('<3f', 0, 0, 0) + b''.join(struct.pack('<3f', *v[i]) for i in f) + b'\0\0')


def vdz(path):
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Layer, Shape
    from vectordrive.core.geom import Path
    from vectordrive.io import registry
    doc = Document(layers=[Layer(name='pièce', items=[Shape(path=Path([geom.rect(0, 0, 20, 10)]))])])
    registry.save_document(doc, str(path))


def read_only(path):
    os.chmod(path, stat.S_IREAD)


def writable_tree(folder):
    for dp, _dn, fn in os.walk(folder):
        for f in fn:
            os.chmod(os.path.join(dp, f), stat.S_IREAD | stat.S_IWRITE)


class Installer(unittest.TestCase):
    """installeur/VectorDrive.iss, lu en texte."""

    @classmethod
    def setUpClass(cls):
        cls.iss = (ROOT / 'installeur' / 'VectorDrive.iss').read_text(encoding='utf-8')
        cls.lines = [ln for ln in cls.iss.splitlines() if not ln.lstrip().startswith(';')]

    def exts(self):
        m = re.search(r'^#dim OpenWith\[(\d+)\] \{([^}]*)\}', self.iss, re.M)
        self.assertIsNotNone(m, BEFORE)
        got = re.findall(r'"([a-z0-9]+)"', m.group(2))
        self.assertEqual(int(m.group(1)), len(got))                       # taille du tableau = la liste
        return got

    def test_task_checked_by_default(self):
        task = [ln for ln in self.lines if ln.startswith('Name: "openwith"')]
        self.assertEqual(len(task), 1, BEFORE)
        self.assertNotIn('unchecked', task[0])
        self.assertIn('fr.OpenWith=', self.iss)
        self.assertIn('en.OpenWith=', self.iss)
        for ln in self.iss.splitlines():                                  # messages en ASCII (fichier sans BOM)
            if re.match(r'^(fr|en)\.(OpenWith|DocOpenWith)=', ln):
                self.assertTrue(ln.isascii(), ln)

    def test_asked_formats_listed_and_readable(self):
        from vectordrive.io import registry
        got = self.exts()
        for e in ASKED:
            self.assertIn(e, got)
        self.assertEqual(len(got), len(set(got)))
        for e in got:                                                     # VectorDrive les ouvre vraiment
            fmt = registry.by_extension('x.' + e)
            self.assertIsNotNone(fmt, e)
            self.assertIsNotNone(fmt.reader, e)
        for e in ('vnd', 'vnl', 'vnm', 'gvt', 'smb', 'png', 'jpg'):      # TypeEdit garde les siens ; pas les images
            self.assertNotIn(e, got)

    def test_never_the_default_application(self):
        body = self.iss[self.iss.index('#sub OpenWithKeys'):self.iss.index('#endsub')]
        allkeys = [ln for ln in body.splitlines() if ln.startswith('Root:')]
        keys = [ln for ln in allkeys if ln.endswith('Tasks: openwith')]
        undo = [ln for ln in allkeys if ln.endswith('Tasks: not openwith')]
        self.assertEqual((len(keys), len(undo), len(allkeys)), (5, 2, 7))
        for ln in allkeys:
            self.assertTrue(ln.startswith('Root: HKA;'), ln)
        prog = next(ln for ln in keys if 'OpenWithProgids' in ln)
        self.assertIn(r'Subkey: "Software\Classes\.{#OpenWith[I]}\OpenWithProgids"', prog)
        self.assertIn('ValueName: "VectorDrive.{#OpenWith[I]}"', prog)
        self.assertIn('Flags: uninsdeletevalue uninsdeletekeyifempty', prog)
        # case décochée à une réinstallation : la valeur et le ProgID retirés, rien créé
        gone = next(ln for ln in undo if 'OpenWithProgids' in ln)
        self.assertIn('ValueType: none; ValueName: "VectorDrive.{#OpenWith[I]}"; Flags: deletevalue dontcreatekey', gone)
        self.assertIn(r'Subkey: "Software\Classes\VectorDrive.{#OpenWith[I]}"; ValueType: none; '
                      'Flags: deletekey dontcreatekey', next(ln for ln in undo if 'OpenWithProgids' not in ln))
        for ln in self.lines:                                             # la valeur par défaut d'une extension :
            m = re.search(r'Subkey: "Software\\Classes\\(\.[^"\\]+)"; ValueType: string; ValueName: ""', ln)
            if m:                                                         # .vdz seulement (tâche assoc)
                self.assertEqual(m.group(1), '.vdz', ln)
        cmd = next(ln for ln in keys if r'shell\open\command' in ln)
        self.assertIn('ValueData: """{app}\\VectorDrive.exe"" ""%1"""', cmd)
        self.assertRegex(self.iss, r'#for \{I = 0; I < DimOf\(OpenWith\); I\+\+\} OpenWithKeys')

    def test_application_key(self):
        app_keys = [ln for ln in self.lines if r'Software\Classes\Applications\VectorDrive.exe' in ln]
        self.assertTrue(app_keys, BEFORE)
        for ln in app_keys:
            self.assertTrue(ln.startswith('Root: HKA;'), ln)
            self.assertTrue(ln.endswith('Tasks: openwith') or ln.endswith(
                'ValueType: none; Flags: deletekey dontcreatekey; Tasks: not openwith'), ln)
        self.assertEqual(sum(ln.endswith('Tasks: not openwith') for ln in app_keys), 1)
        self.assertTrue(any('FriendlyAppName' in ln and 'uninsdeletekey' in ln for ln in app_keys))
        self.assertTrue(any(r'VectorDrive.exe\shell\open\command' in ln and '""%1""' in ln for ln in app_keys))
        self.assertTrue(any(r'\SupportedTypes' in ln and 'ValueName: ".{#OpenWith[I]}"' in ln for ln in app_keys))
        self.assertTrue(any(r'\SupportedTypes' in ln and 'ValueName: ".vdz"' in ln for ln in app_keys))
        self.assertNotIn('.vnd', re.sub(r';.*', '', self.iss))           # comme test_round6
        self.assertIn('OutputBaseFilename=VectorDrive{#Edition}-', self.iss)   # l'édition : même exe, même AppId
        self.assertEqual(self.iss.count('AppId='), 1)


class Arguments(unittest.TestCase):
    def test_several_files_spaces_and_accents(self):
        ap = launcher().make_parser()
        a = ap.parse_args([r'C:\Temp\dossier à espaces\plaque n°1.dxf', r'C:\Temp\é\logo.svg', 'b.pdf'])
        self.assertEqual(a.fichier, r'C:\Temp\dossier à espaces\plaque n°1.dxf')
        self.assertEqual(a.autres, [r'C:\Temp\é\logo.svg', 'b.pdf'])
        one = ap.parse_args(['dessin.vnd'])
        self.assertEqual((one.fichier, one.autres), ('dessin.vnd', []))
        none = ap.parse_args([])
        self.assertEqual((none.fichier, none.autres), (None, []))
        self.assertEqual(ap.parse_args(['--lots', 'a.vdz', 'b.vdz']).lots, ['a.vdz', 'b.vdz'])

    def test_main_passes_every_file_and_waits_for_a_starting_window(self):
        src = (ROOT / 'VectorDrive.py').read_text(encoding='utf-8')
        main = src[src.index('\ndef main('):]
        m = re.search(r"instance\.forward\(args\.fichier or '',\s+more=args\.autres\)", main)
        self.assertIsNotNone(m)
        self.assertIn('w.open_received([args.fichier, *args.autres])', main)
        self.assertNotIn('w.open_path(args.fichier)', main)
        i = m.start()
        self.assertIn('instance.starting_lock()', main[i:i + 600])        # lancements simultanés : une fenêtre

    def test_after_offer_names_every_file(self):
        from unittest import mock
        from vectordrive import portable as P
        from vectordrive.ui import instance
        vd = launcher()
        args = vd.make_parser().parse_args(['a.dxf', 'b.svg'])
        seen = {}
        old = P.BUSY, P.FORCED
        self.addCleanup(lambda: (setattr(P, 'BUSY', old[0]), setattr(P, 'FORCED', old[1])))
        P.BUSY = True
        with mock.patch.object(instance, 'forward', return_value=False) as fw, \
                mock.patch.object(P, 'tell_busy', lambda names: seen.setdefault('n', names) and False):
            self.assertEqual(vd.after_offer(args, False, instance, P), 0)
        fw.assert_called_once_with('a.dxf', more=['b.svg'])
        self.assertEqual(seen['n'], ['a.dxf', 'b.svg'])


class Sock:
    def __init__(self, data, log):
        self.data, self.props, self.log = data, {}, log

    def readAll(self):  # noqa: N802 (API Qt)
        out, self.data = self.data, b''
        return out

    def property(self, k):
        return self.props.get(k)

    def setProperty(self, k, v):  # noqa: N802 (API Qt)
        self.props[k] = v

    def write(self, b):
        self.log.append(('accusé', b))

    def flush(self):
        pass


class Win:
    def __init__(self, log):
        self.log = log

    def open_received(self, paths):
        self.log.append(('ouvert', list(paths)))
        return len(paths)

    def batch_add(self, paths):
        self.log.append(('lots', list(paths)))

    def isMinimized(self):  # noqa: N802
        return False

    def raise_(self):
        pass

    def activateWindow(self):  # noqa: N802
        pass


class Channel(unittest.TestCase):
    def test_ack_after_the_file_is_opened(self):
        from vectordrive.ui import instance
        log = []
        instance._read(Win(log), Sock(b'C:\\T\\a b.dxf\n\n' + (instance.LOTS + 'c.vdz\n').encode('utf-8'), log))
        self.assertEqual(log, [('ouvert', ['C:\\T\\a b.dxf']), ('accusé', b'ok\n'),   # le fichier lu, puis l'accusé
                               ('accusé', b'ok\n'),                                    # ligne vide : montrer
                               ('accusé', b'ok\n'), ('lots', ['c.vdz'])], BEFORE)

    def test_ack_even_when_opening_fails(self):
        from vectordrive.ui import instance
        log = []
        win = Win(log)

        def boom(paths):
            raise RuntimeError('lecture')
        win.open_received = boom
        with self.assertRaises(RuntimeError):
            instance._read(win, Sock(b'x.dxf\n', log))
        self.assertEqual(log, [('accusé', b'ok\n')])                       # le lanceur n'attend pas pour rien

    def test_forward_accepts_more(self):
        import inspect
        from vectordrive.ui import instance
        self.assertIn('more', inspect.signature(instance.forward).parameters)
        self.assertIn('more', inspect.signature(instance.forward_waiting).parameters)
        from unittest import mock
        with mock.patch.dict(os.environ, {'VECTORDRIVE_INSTANCE': 'vd-rassoc-personne-%d' % os.getpid()}):
            self.assertFalse(instance.forward('a.dxf', timeout_ms=50, more=['b.dxf']))   # aucune fenêtre


class Received(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix='vd_rassoc_'))
        self.addCleanup(lambda: (writable_tree(self.tmp), shutil.rmtree(self.tmp, ignore_errors=True)))
        self.temp = self.tmp / 'Temp'
        self.keep = self.tmp / 'donnees' / 'pieces_recues'
        self.home = self.tmp / 'Documents'
        for d in (self.temp, self.home):
            d.mkdir(parents=True)

    def test_transient(self):
        from vectordrive.io import received as R
        roots = [str(self.temp)]
        self.assertTrue(R.is_transient(self.temp / 'mc' / 'plaque.dxf', roots, self.keep))
        self.assertFalse(R.is_transient(self.home / 'plaque.dxf', roots, self.keep))
        self.assertFalse(R.is_transient(str(self.temp) + 'x\\plaque.dxf', roots, self.keep))  # « Temp » ≠ « Tempx »
        self.assertTrue(R.is_transient(self.home / 'opened_files' / 'a.dxf', roots, self.keep))   # MailCraft
        self.assertTrue(R.is_transient(self.home / 'Content.Outlook' / 'K2' / 'a.dxf', roots, self.keep))
        inside = pathlib.Path(self.temp) / 'VectorDrive' / 'pieces_recues' / 'a.dxf'   # données sous le Temp
        self.assertFalse(R.is_transient(inside, roots, inside.parent))
        self.assertFalse(R.is_transient('', roots, self.keep))
        self.assertTrue(R.is_transient(pathlib.Path(tempfile.gettempdir()) / 'x.dxf', keep=self.keep))   # le Temp

    def test_drive_root_or_short_folder_never_a_temp_root(self):
        from vectordrive.io import received as R
        drive = pathlib.Path(self.tmp.anchor)                             # TEMP=C:\ : tout le disque sinon
        self.assertFalse(R.is_transient(self.home / 'plaque.dxf', [str(drive)], self.keep))
        self.assertFalse(R.is_transient(drive / 'T' / 'plaque.dxf', [str(drive / 'T')], self.keep))   # trop court
        self.assertTrue(R.is_transient(drive / 'Tmp' / 'plaque.dxf', [str(drive / 'Tmp')], self.keep))
        env = {'TEMP': str(drive), 'TMP': str(drive / 'T'), 'LOCALAPPDATA': str(self.home)}
        roots = R.temp_roots(env)
        self.assertNotIn(R._norm(drive), roots)
        self.assertNotIn(R._norm(drive / 'T'), roots)
        self.assertIn(R._norm(self.home / 'Temp'), roots)

    def test_secure_read_only_then_deleted(self):
        from vectordrive.io import received as R
        att = self.temp / 'mc 1' / 'plaque n°1 é.dxf'
        att.parent.mkdir()
        att.write_bytes(b'0\nSECTION\n0\nEOF\n')
        read_only(att)
        got = R.secure(att, self.keep, day='2026-12-13')
        self.assertEqual(got, self.keep / '2026-12-13' / 'plaque n°1 é.dxf')
        self.assertTrue(os.access(got, os.W_OK))                          # la copie : jamais en lecture seule
        self.assertEqual(R.secure(att, self.keep, day='2026-12-13'), got)  # la même pièce : pas de doublon
        other = self.temp / 'mc 2' / att.name
        other.parent.mkdir()
        other.write_bytes(b'autre')
        self.assertEqual(R.secure(other, self.keep, day='2026-12-13').name, 'plaque n°1 é (2).dxf')
        writable_tree(self.temp)
        shutil.rmtree(self.temp)                                          # la messagerie efface sa pièce jointe
        self.assertEqual(got.read_bytes(), b'0\nSECTION\n0\nEOF\n')
        self.assertIsNone(R.secure(att, self.keep))                       # absent : rien


class Window(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.mail = pathlib.Path(tempfile.mkdtemp(prefix='vd_rassoc_mail_')) / 'pièces jointes'
        self.mail.mkdir()
        self.out = pathlib.Path(tempfile.mkdtemp(prefix='vd_rassoc_out_'))

        def done():
            self.w.modified = False
            for t in self.w.docs:
                t.modified = False
            self.w.close()
            writable_tree(self.mail.parent)
            shutil.rmtree(self.mail.parent, ignore_errors=True)
            shutil.rmtree(self.out, ignore_errors=True)
        self.addCleanup(done)

    def test_attachment_vdz_opens_detached(self):
        from vectordrive import portable
        from vectordrive.io import received as R
        f = self.mail / 'plaque reçue.vdz'
        vdz(f)
        read_only(f)
        self.assertEqual(self.w.open_received([str(f)]), 1, BEFORE)
        self.assertIsNone(self.w.path)                                    # Ctrl+S : « Enregistrer sous »
        src = pathlib.Path(self.w.canvas.doc.source_path)
        self.assertTrue(R.is_transient(f))
        self.assertFalse(R.is_transient(src))
        self.assertTrue(str(src).startswith(str(portable.data_dir() / R.KEEP)))
        self.assertIn('pièce jointe', self.w.statusBar().currentMessage())
        self.assertIsNone(self.w.docs[self.w.doc_index].path)
        self.assertTrue(self.w.canvas.doc.layers[0].items)

    def save_as_offer(self):
        from unittest import mock
        from PySide6.QtWidgets import QFileDialog
        seen = {}

        def fake(parent, title, start, filters, current):
            seen.update(start=start, current=current, filters=filters)
            return '', ''
        with mock.patch.object(QFileDialog, 'getSaveFileName', fake):
            self.w.save_as()
        return seen

    def test_save_as_offers_name_and_format_of_received_file(self):
        f = self.mail / 'plaque reçue.vdz'
        vdz(f)
        self.assertEqual(self.w.open_received([str(f)]), 1, BEFORE)
        got = self.save_as_offer()
        self.assertEqual(pathlib.Path(got['start']).name, 'plaque reçue.vdz')
        self.assertNotIn(str(self.mail), got['start'])                    # jamais le dossier temporaire
        self.assertIn('*.vdz', got['current'])
        d = self.mail / 'logo client.dxf'
        d.write_text('0\nSECTION\n2\nENTITIES\n0\nLINE\n8\n0\n10\n0\n20\n0\n11\n10\n21\n0\n0\nENDSEC\n0\nEOF\n',
                     encoding='ascii')
        self.assertEqual(self.w.open_received([str(d)]), 1)
        got = self.save_as_offer()                                        # autre format : son nom, le format
        ext = self.w.save_default_ext()                                   # d'office (comme Ctrl+O)
        self.assertEqual(pathlib.Path(got['start']).name, 'logo client' + ext)
        self.assertIn('*' + ext, got['current'])
        self.assertNotIn('*.dxf', got['current'])

    def test_files_received_during_restoration_open_after_it(self):
        from vectordrive import portable
        from vectordrive.io import received as R
        f = self.mail / 'pendant.vdz'
        vdz(f)
        n = len(self.w.docs)
        self.w.hold_received(True)
        self.assertEqual(self.w.open_received([str(f)]), 0, BEFORE)      # en attente
        self.assertEqual(len(self.w.docs), n)
        copies = list((portable.data_dir() / R.KEEP).rglob('pendant.vdz'))
        self.assertTrue(copies)                                           # copiée tout de suite
        writable_tree(self.mail)
        shutil.rmtree(self.mail)                                          # la messagerie efface sa pièce jointe
        self.assertEqual(self.w.hold_received(False), 1)                 # ouverte après la restauration
        self.assertIsNone(self.w.path)
        self.assertEqual(self.w.hold_received(False), 0)
        self.assertEqual(self.w.open_received([str(copies[0])]), 1)      # plus d'attente
        src = (ROOT / 'VectorDrive.py').read_text(encoding='utf-8')
        main = src[src.index('\ndef main('):]
        self.assertLess(main.index('w.hold_received(True)'), main.index('w.restore_session()'))
        self.assertLess(main.index('w.reopen_kept()'), main.index('w.hold_received(False)'))
        self.assertLess(main.index('w.hold_received(False)'), main.index('w.open_received('))

    def test_attachment_3d_saved_vdz_never_aims_at_temp(self):
        f = self.mail / 'cube client.stl'
        cube_stl(f)
        read_only(f)
        self.assertEqual(self.w.open_received([str(f)]), 1, BEFORE)
        writable_tree(self.mail)
        shutil.rmtree(self.mail)                                          # la messagerie efface sa pièce jointe
        out = self.out / 'rangé.vdz'
        self.assertTrue(self.w._write(str(out)))
        from vectordrive.io import native
        kept = native.read(str(out)).extra.get('source3d')
        self.assertTrue(kept and os.path.isfile(kept), kept)              # la pièce 3D reste lisible
        self.assertNotIn(str(self.mail), kept)
        self.assertNotIn('dossier temporaire', self.w.statusBar().currentMessage())

    def test_save_warns_when_3d_part_is_in_temp(self):
        f = self.mail / 'cube.stl'
        cube_stl(f)
        self.assertTrue(self.w.open_path(str(f)))                         # Ctrl+O dans le Temp : pas copié
        out = self.out / 'dessin.vdz'
        self.assertTrue(self.w._write(str(out)))
        self.assertIn('dossier temporaire', self.w.statusBar().currentMessage(), BEFORE)

    def test_several_and_plain_files(self):
        from unittest import mock
        from vectordrive.io import received as R
        a, b = self.out / 'à garder.vdz', self.mail / 'b.vdz'
        vdz(a)
        vdz(b)
        n = len(self.w.docs)
        with mock.patch.object(R, 'temp_roots', lambda env=None: [str(self.mail.parent)]):   # seul le dossier de
            self.assertEqual(self.w.open_received([str(a), str(b)]), 2, BEFORE)            # la messagerie
        paths = [t.path for t in self.w.docs]
        self.assertIn(str(a), paths)                                      # fichier ordinaire : son onglet le garde
        self.assertGreaterEqual(len(self.w.docs), n + 1)
        self.assertIsNone(self.w.path)                                    # la pièce jointe : sans fichier


if __name__ == '__main__':
    unittest.main()
