"""Round rfont10 (suite du round 1252 des polices, relecture) : temporaires orphelins de polices.json effacés après
une heure, ni comptés ni recopiés à la reprise d'une version portable ; remplacement de polices.json refusé un
instant puis retenté. Polices fabriquées ici seulement, dossiers temporaires, registre simulé."""
import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont10.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.core import fonts  # noqa: E402

BEFORE = 'avant : défaut relevé à la relecture du round 1252'

SQUARE = [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']


def make_type1(path, full, psname, family='Essai Rfont10'):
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
    remis."""

    def setUp(self):
        win = pathlib.Path(tempfile.mkdtemp())
        self.dir = win / 'Fonts'
        self.dir.mkdir()
        for p in (mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': tempfile.mkdtemp(), 'WINDIR': str(win)}),
                  mock.patch.object(fonts, 'FONT_DIRS', [self.dir]),
                  mock.patch.object(fonts, '_SIG', None),
                  mock.patch.object(fonts, '_KNOWN', set()),
                  mock.patch.object(fonts, '_QUICK', None),
                  mock.patch.object(fonts, 'SYSTEM_FONT_DIRS', (self.dir,)),
                  mock.patch.object(fonts, 'REGISTRY_READER', lambda: [])):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(fonts.font_changed)
        fonts.font_changed()
        make_type1(self.dir / 'AVANT___.pfb', full='Essai Avant', psname='Essai-Avant')
        fonts.font_changed()
        self.cf = fonts.cache_file()
        self.cf.parent.mkdir(parents=True, exist_ok=True)


class Temps(Folder):
    def test_old_temps_swept(self):
        old = self.cf.parent / f'{self.cf.name}.111-222.tmp'                # processus arrêté en pleine écriture
        new = self.cf.parent / f'{self.cf.name}.333-444.tmp'                # un autre processus en train d'écrire
        for p in (old, new):
            p.write_text('{', encoding='utf-8')
        two_hours = time.time() - 7200
        os.utime(old, (two_hours, two_hours))
        self.assertIn('essaiavant', fonts.families())                       # polices.json écrit
        self.assertTrue(self.cf.exists())
        self.assertFalse(old.exists(), BEFORE)                              # plus d'une heure : effacé
        self.assertTrue(new.exists())

    def test_replace_retried(self):
        real, calls = os.replace, []

        def replace(a, b):
            calls.append(b)
            if len(calls) <= 2:                                             # refusé un instant (antivirus)
                raise PermissionError('ouvert par un autre programme')
            return real(a, b)
        with mock.patch.object(fonts.os, 'replace', replace):
            self.assertIn('essaiavant', fonts.families())
        self.assertTrue(self.cf.exists(), BEFORE)                           # retenté : écrit
        self.assertEqual(len(calls), 3)


class Portable(unittest.TestCase):
    def test_temps_not_counted_nor_carried(self):
        from vectordrive import app_update as AU
        from vectordrive.portable import DATA, INI
        old = pathlib.Path(tempfile.mkdtemp()) / 'VectorDrive-1.0.0'
        new = pathlib.Path(tempfile.mkdtemp()) / 'VectorDrive-1.1.0'
        for app in (old, new):
            (app / DATA).mkdir(parents=True)
        (old / INI).write_text('[General]\nessai=1\n', encoding='utf-8')      # une version portable
        for name in ('polices.json', 'polices.json.12-34.tmp', 'polices.json.56-78.tmp', 'mes_notes.txt'):
            (old / DATA / name).write_text('x', encoding='utf-8')
        self.assertEqual(AU.describe(old).files, 1, BEFORE)                  # seul mes_notes.txt dit l'usage
        AU.carry_settings(old, new, ini=False)
        self.assertTrue((new / DATA / 'mes_notes.txt').exists())
        self.assertEqual(sorted(p.name for p in (new / DATA).glob('*.tmp')), [])   # jamais recopiés


if __name__ == '__main__':
    unittest.main()
