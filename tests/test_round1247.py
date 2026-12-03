"""Round rfont7 (suite du round 1245 des polices, relecture) : une valeur calculée pendant un `type1.clear` n'est pas
gardée par le cache de l'inventaire ; une police changée pendant l'inventaire (`font_changed` d'un autre fil) :
l'inventaire est refait, ni gardé ni écrit dans polices.json. Polices fabriquées ici seulement, dossiers temporaires,
registre simulé."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont7.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.core import fonts, type1  # noqa: E402

BEFORE = 'avant : défaut relevé à la relecture du round 1245'

SQUARE = [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']


def make_type1(path, full, psname, family='Essai Rfont7'):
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


class MemoGeneration(Folder):
    def test_clear_during_computation_not_kept(self):
        pfb = self.dir / 'GEN_____.pfb'
        pfb.write_bytes(b'x')                                # `companion` ne lit que les dossiers
        pfm = self.dir / 'GEN_____.pfm'
        real, first = os.listdir, [True]

        def listdir(d):
            names = real(d)
            if first[0] and pathlib.Path(d) == self.dir:     # le dossier lu, puis le .pfm arrive et `clear` le dit
                first[0] = False
                pfm.write_bytes(b'x')
                type1.clear()
            return names
        self.addCleanup(type1.listings, False)
        with mock.patch.object(type1, 'LISTDIR', listdir):
            type1.listings(True)
            self.assertIsNone(type1.companion(pfb, '.pfm'))                  # calculé avec le dossier d'avant
            self.assertEqual(type1.companion(pfb, '.pfm'), pfm, BEFORE)       # pas gardé : relu
            type1.listings(False)


class FamiliesChange(Folder):
    def test_font_changed_during_scan(self):
        make_type1(self.dir / 'AVANT___.pfb', full='Essai Avant', psname='Essai-Avant')
        fonts.font_changed()
        real, calls = fonts._scan, []

        def scan():
            out = real()
            calls.append(len(out))
            if len(calls) == 1:                              # pendant l'inventaire : une police ajoutée et signalée
                make_type1(self.dir / 'APRES___.pfb', full='Essai Apres', psname='Essai-Apres')
                fonts.font_changed()
            return out
        with mock.patch.object(fonts, '_scan', scan):
            fam = fonts.families()
            self.assertIs(fonts.families(), fam)             # gardé ensuite
        self.assertIn('essaiapres', fam, BEFORE)
        self.assertEqual(len(calls), 2)                      # refait une fois
        data = json.loads(fonts.cache_file().read_text(encoding='utf-8'))
        self.assertIn('essaiapres', data['familles'])         # polices.json : l'inventaire refait seulement

    def test_three_changed_scans_not_kept(self):                            # la borne des trois inventaires
        make_type1(self.dir / 'AVANT___.pfb', full='Essai Avant', psname='Essai-Avant')
        fonts.font_changed()
        real, calls = fonts._scan, []

        def scan():                                          # chaque inventaire : une police changée pendant
            calls.append(1)
            out = real()
            fonts._CHANGES[0] += 1
            return out
        with mock.patch.object(fonts, '_scan', scan):
            fam = fonts.families()
        self.assertEqual(len(calls), 3)                      # trois fois au plus
        self.assertIn('essaiavant', fam)                     # le dernier est rendu…
        self.assertEqual(fonts._families_kept.cache_info().currsize, 0)   # … sans être gardé
        self.assertFalse(fonts.cache_file().exists())        # ni écrit


if __name__ == '__main__':
    unittest.main()
