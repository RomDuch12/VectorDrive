"""Round rfont9 (suite du round 1249 des polices, relecture) : polices.json qu'on ne peut effacer (tenu par un autre
programme) jamais relu périmé, à l'écriture comme dans `font_changed` ; remplacement qui échoue ; fils lancés
ensemble : un seul inventaire. Polices fabriquées ici seulement, dossiers temporaires, registre simulé."""
import os
import pathlib
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont9.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.core import fonts  # noqa: E402

BEFORE = 'avant : défaut relevé à la relecture du round 1249'

SQUARE = [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']


def make_type1(path, full, psname, family='Essai Rfont9'):
    """Une petite police Type 1 (.pfb, StandardEncoding, un « H »), chiffrée comme les vraies."""
    from fontTools.encodings.StandardEncoding import StandardEncoding
    from fontTools.misc.psCharStrings import T1CharString
    from fontTools.t1Lib import ND_values, PD_values, RD_value, T1Font, std_subrs, write
    cs = {'.notdef': T1CharString(program=[0, 500, 'hsbw', 'endchar']),
          'H': T1CharString(program=[0, 600, 'hsbw', *SQUARE, 'endchar'])}
    font = {'FontName': psname,
            'FontInfo': {'FamilyName': family, 'FullName': full, 'Weight': 'Medium', 'version': '001.000'},
            'PaintType': 0, 'FontType': 1, 'FontMatrix': [0.001, 0, 0, 0.001, 0, 0], 'FontBBox': [-20, -250, 1000, 900],
            'Encoding': StandardEncoding,
            'Private': {'RD': RD_value, 'ND': ND_values[0], 'NP': PD_values[0], 'BlueValues': [-15, 0, 700, 715],
                        'lenIV': 4, 'Subrs': [T1CharString(bytecode=b) for b in std_subrs]},
            'CharStrings': cs}
    t1 = T1Font.__new__(T1Font)
    t1.font, t1.encoding = font, 'ascii'
    write(str(path), t1.createData(), 'PFB')
    return path


class Folder(unittest.TestCase):
    """WINDIR\\Fonts fabriqué (dossier du système) ; cache d'essai ; registre simulé ; point de départ de `rescan`
    remis ; signature des dossiers fixée (une police réécrite sur place sans que les dossiers bougent)."""

    def setUp(self):
        win = pathlib.Path(tempfile.mkdtemp())
        self.dir = win / 'Fonts'
        self.dir.mkdir()
        for p in (mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': tempfile.mkdtemp(), 'WINDIR': str(win)}),
                  mock.patch.object(fonts, 'FONT_DIRS', [self.dir]),
                  mock.patch.object(fonts, '_SIG', None),
                  mock.patch.object(fonts, '_KNOWN', set()),
                  mock.patch.object(fonts, '_QUICK', None),
                  mock.patch.object(fonts, '_DISTRUST', set()),
                  mock.patch.object(fonts, 'SYSTEM_FONT_DIRS', (self.dir,)),
                  mock.patch.object(fonts, 'REGISTRY_READER', lambda: []),
                  mock.patch.object(fonts, '_signature', lambda: ['dossiers inchangés'])):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(fonts.font_changed)
        fonts.font_changed()
        self.pfb = make_type1(self.dir / 'AVANT___.pfb', full='Essai Avant', psname='Essai-Avant')
        fonts.font_changed()
        self.cf = fonts.cache_file()

    def rename(self, full):
        make_type1(self.pfb, full=full, psname=full.replace(' ', '-'))     # réécrite sur place

    def held(self):
        """Effacer dans le dossier du cache : refusé (fichier tenu par un antivirus ou l'indexeur)."""
        real, folder = pathlib.Path.unlink, self.cf.parent

        def unlink(p, *a, **k):
            if p.parent == folder:
                raise PermissionError('tenu par un autre programme')
            return real(p, *a, **k)
        return mock.patch.object(pathlib.Path, 'unlink', unlink)


class HeldCache(Folder):
    def test_change_during_write_unlink_refused(self):
        real_write, first = pathlib.Path.write_text, [True]

        def write_text(p, *a, **k):
            n = real_write(p, *a, **k)
            if first[0] and p.parent == self.cf.parent and a and a[0]:   # pendant l'écriture : police réécrite
                first[0] = False
                self.rename('Essai Renommee')
                fonts._CHANGES[0] += 1
            return n
        with self.held(), mock.patch.object(pathlib.Path, 'write_text', write_text):
            fam = fonts.families()
            self.assertIn('essairenommee', fam, BEFORE)                     # jamais relu périmé
            fonts.families.cache_clear()
            self.assertIn('essairenommee', fonts.families())                # polices.json : à jour

    def test_font_changed_unlink_refused(self):
        fonts.families()                                                    # polices.json écrit
        self.rename('Essai Renommee')
        with self.held():
            fonts.font_changed()                                            # ne peut l'effacer : vidé
        self.assertIn('essairenommee', fonts.families(), BEFORE)
        self.rename('Essai Troisieme')
        real_write = pathlib.Path.write_text

        def write_text(p, *a, **k):
            if p == self.cf:
                raise PermissionError('tenu par un autre programme')
            return real_write(p, *a, **k)
        with self.held(), mock.patch.object(pathlib.Path, 'write_text', write_text):
            fonts.font_changed()                                            # ni effacé ni vidé : pas relu
        self.assertIn('essaitroisieme', fonts.families())
        self.assertNotIn(fonts._norm(self.cf), fonts._DISTRUST)             # remplacé : de nouveau lu
        self.rename('Essai Quatrieme')
        fonts.font_changed()
        with mock.patch.object(fonts.os, 'replace', side_effect=PermissionError('tenu')):
            self.assertIn('essaiquatrieme', fonts.families())               # remplacement refusé
        self.assertEqual([p.name for p in self.cf.parent.iterdir() if p.suffix == '.tmp'], [])   # temporaire effacé
        self.assertFalse(self.cf.exists())


class Distrusted(Folder):
    def test_change_after_replace_distrusted(self):
        """Changé entre le remplacement et la vérification, polices.json ni effaçable ni vidable : tenu pour périmé
        (`_DISTRUST`), l'inventaire refait ne le relit pas."""
        added = []

        class Watch(set):
            def add(self, k):
                added.append(k)
                super().add(k)
        real_replace, real_write, first = os.replace, pathlib.Path.write_text, [True]

        def replace(a, b):
            real_replace(a, b)
            if first[0] and pathlib.Path(b) == self.cf:      # remplacé, puis une police réécrite avant la vérification
                first[0] = False
                self.rename('Essai Renommee')
                fonts._CHANGES[0] += 1

        def write_text(p, *a, **k):
            if p == self.cf:
                raise PermissionError('tenu par un autre programme')
            return real_write(p, *a, **k)
        with self.held(), mock.patch.object(fonts, '_DISTRUST', Watch()), \
                mock.patch.object(fonts.os, 'replace', replace), \
                mock.patch.object(pathlib.Path, 'write_text', write_text):
            fam = fonts.families()
            self.assertEqual(added, [fonts._norm(self.cf)])                 # passé par `_DISTRUST`
            self.assertIn('essairenommee', fam)                             # polices.json périmé pas relu
            self.assertNotIn(fonts._norm(self.cf), fonts._DISTRUST)         # remplacé ensuite : de nouveau lu


class OneScan(Folder):
    def test_threads_together_one_scan(self):
        real_scan, real_families, calls = fonts._scan, fonts._families, []
        b_ident, b_waiting, got = [None], threading.Event(), {}
        real_lock = threading.RLock()

        class Spy:                                           # le verrou de l'inventaire : dit quand B l'attend
            def __enter__(self):
                if threading.get_ident() == b_ident[0]:
                    b_waiting.set()
                real_lock.acquire()

            def __exit__(self, *exc):
                real_lock.release()

        def b():
            b_ident[0] = threading.get_ident()
            got['b'] = fonts.families()
        t = threading.Thread(target=b, daemon=True)

        def scan():                                          # le fil A inventorie ; B arrive et attend le verrou
            t.start()
            self.assertTrue(b_waiting.wait(10), 'le fil B n’a pas demandé les polices')
            return real_scan()

        def families(gen):                                   # inventaire fait (disque ou parcours), par fil
            calls.append(threading.get_ident())
            return real_families(gen)
        with mock.patch.object(fonts, '_scan', scan), mock.patch.object(fonts, '_families', families), \
                mock.patch.object(fonts, '_LOCK', Spy()):
            fam = fonts.families()
            t.join(10)
        self.assertFalse(t.is_alive(), 'le fil B n’a pas fini en 10 s')
        self.assertEqual(len(calls), 1, BEFORE)                             # B prend l'inventaire de A
        self.assertIs(got['b'], fam)


if __name__ == '__main__':
    unittest.main()
