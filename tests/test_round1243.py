"""Round rfont5 (suite du round 1241 des polices, relecture) : dossiers des Type 1 listés une fois par inventaire et
noms lus une fois ; lecteur Type 1 « cœur type1 2 » (formes de la reconnaissance refaites) ; Type 1 latine au .pfm
ANSI et codage MacRoman lue par noms de glyphes ; codage presque standard ; poids d'avant l'échelle 100-900 ; rang
d'un « Bold » sans .pfm. Polices fabriquées ici seulement, dossiers temporaires, registre simulé."""
import collections
import os
import pathlib
import struct
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont5.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.core import fontformats, fonts, type1  # noqa: E402

BEFORE = 'avant : défaut relevé à la relecture du round 1241'

SQUARE = [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']
#: glyphes Type 1 : (avance hsbw, programme après hsbw)
T1_GLYPHS = {'.notdef': (500, []), 'H': (600, SQUARE), 'AE': (900, SQUARE), 'alpha': (650, SQUARE),
             'adieresis': (480, SQUARE)}


def make_type1(path, full, psname, family='Essai Rfont5', encoding=None, glyphs=('.notdef', 'H')):
    """Une petite police Type 1 (.pfb), chiffrée comme les vraies ; `encoding` : StandardEncoding d'office."""
    from fontTools.encodings.StandardEncoding import StandardEncoding
    from fontTools.misc.psCharStrings import T1CharString
    from fontTools.t1Lib import ND_values, PD_values, RD_value, T1Font, std_subrs, write
    cs = {g: T1CharString(program=[0, T1_GLYPHS[g][0], 'hsbw', *T1_GLYPHS[g][1], 'endchar']) for g in glyphs}
    font = {'FontName': psname,
            'FontInfo': {'FamilyName': family, 'FullName': full, 'Weight': 'Medium', 'version': '001.000'},
            'PaintType': 0, 'FontType': 1, 'FontMatrix': [0.001, 0, 0, 0.001, 0, 0], 'FontBBox': [-20, -250, 1000, 900],
            'Encoding': encoding or StandardEncoding,
            'Private': {'RD': RD_value, 'ND': ND_values[0], 'NP': PD_values[0], 'BlueValues': [-15, 0, 700, 715],
                        'lenIV': 4, 'Subrs': [T1CharString(bytecode=b) for b in std_subrs]},
            'CharStrings': cs}
    t1 = T1Font.__new__(T1Font)
    t1.font, t1.encoding = font, 'ascii'
    write(str(path), t1.createData(), 'PFB')
    return path


def make_pfm(path, face, weight=500, italic=0, charset=0):
    """Un .pfm réduit à ce que Windows en lit ici : pente (80), poids (83), jeu de caractères (85), face (105)."""
    b = bytearray(200)
    struct.pack_into('<HI', b, 0, 0x100, 200)
    struct.pack_into('<H', b, 66, 0x81)
    b[80] = italic
    struct.pack_into('<H', b, 83, weight)
    b[85] = charset
    struct.pack_into('<I', b, 105, 160)
    b[160:160 + len(face) + 1] = face.encode('cp1252') + b'\0'
    pathlib.Path(path).write_bytes(bytes(b))
    return path


def make_ttf(path, family, style='Regular', weight=400, selection=0x40):
    """Une petite TrueType (famille `family`, style `style`, poids et fsSelection de sa table OS/2), un « H »."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(['.notdef', 'H'])
    fb.setupCharacterMap({ord('H'): 'H'})
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((500, 0))
    pen.lineTo((500, 700))
    pen.closePath()
    fb.setupGlyf({'.notdef': TTGlyphPen(None).glyph(), 'H': pen.glyph()})
    fb.setupHorizontalMetrics({'.notdef': (500, 0), 'H': (600, 0)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    ps = (family + '-' + style).replace(' ', '')
    fb.setupNameTable({'familyName': family, 'styleName': style, 'fullName': f'{family} {style}', 'psName': ps,
                       'uniqueFontIdentifier': ps})
    fb.setupOS2(usWeightClass=weight, fsSelection=selection)
    fb.setupPost()
    fb.save(str(path))
    return path


class Folder(unittest.TestCase):
    """WINDIR\\Fonts fabriqué (dossier du système) ; cache d'essai ; registre simulé ; point de départ de `rescan`
    remis."""

    def setUp(self):
        win = pathlib.Path(tempfile.mkdtemp())
        self.dir = win / 'Fonts'
        self.dir.mkdir()
        self.reg = []
        for p in (mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': tempfile.mkdtemp(), 'WINDIR': str(win)}),
                  mock.patch.object(fonts, 'FONT_DIRS', [self.dir]),
                  mock.patch.object(fonts, '_SIG', None),
                  mock.patch.object(fonts, '_KNOWN', set()),
                  mock.patch.object(fonts, '_QUICK', None),
                  mock.patch.object(fonts, 'SYSTEM_FONT_DIRS', (self.dir,)),
                  mock.patch.object(fonts, 'REGISTRY_READER', lambda: list(self.reg))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(fonts.font_changed)
        fonts.font_changed()

    def file_of(self, name):
        return pathlib.Path(fonts.find_font(name)[0]).name


class Listings(Folder):
    N = 5

    def test_each_folder_listed_once_per_scan(self):
        for i in range(self.N):
            make_type1(self.dir / f'LIST{i}___.pfb', full=f'Essai Liste {i}', psname=f'Essai-Liste{i}')
            make_pfm(self.dir / f'LIST{i}___.pfm', f'Essai Liste {i}')
        fonts.font_changed()
        seen = collections.Counter()

        def listdir(d):
            seen[os.path.normcase(str(d))] += 1
            return os.listdir(d)
        heads = mock.Mock(wraps=type1.header_names)
        with mock.patch.object(type1, 'LISTDIR', listdir), \
                mock.patch.object(type1, 'header_names', heads):
            fam = fonts.families()
        self.assertIn('essailiste4', fam)
        self.assertEqual(seen[os.path.normcase(str(self.dir))], 1, BEFORE)        # pas 10 fois par police
        self.assertEqual(max(seen.values()), 1)                                     # le dossier parent : une fois
        self.assertEqual(heads.call_count, self.N)                                  # noms lus une fois par police
        self.assertFalse(type1.scanning())                                          # rien de gardé après


class Reader(unittest.TestCase):
    def test_type1_reader_changed(self):
        fmt = fontformats.of(pathlib.Path('essai.pfb'))
        self.assertNotEqual(fmt.reader, 'cœur type1 1', BEFORE)                 # formes des polices de symboles


class Encoding(Folder):
    def test_ansi_pfm_macroman_by_glyph_names(self):
        from fontTools.encodings.MacRoman import MacRoman
        glyphs = ('.notdef', 'H', 'adieresis')                                  # ni « Scaron », ni « A »…
        make_type1(self.dir / 'MACR____.pfb', full='Essai MacRoman', psname='Essai-MacRoman',
                   encoding=list(MacRoman), glyphs=glyphs)
        make_pfm(self.dir / 'MACR____.pfm', 'Essai MacRoman', charset=0)      # .pfm ANSI
        make_type1(self.dir / 'macseul.pfb', full='Essai MacRoman Seul', psname='Essai-MacRomanSeul',
                   encoding=list(MacRoman), glyphs=glyphs)                    # sans .pfm
        fonts.font_changed()
        for name in ('Essai MacRoman', 'Essai MacRoman Seul'):
            chars = fonts.characters(name)
            self.assertNotIn('Š', chars, BEFORE)                              # 0x8A : « ä » en MacRoman
            self.assertIn('ä', chars)
            self.assertIn('H', chars)

    def test_almost_standard_encoding(self):
        from fontTools.encodings.StandardEncoding import StandardEncoding
        enc = list(StandardEncoding)
        enc[0x41] = 'alpha'                                                   # une seule case remplacée
        make_type1(self.dir / 'presque.pfb', full='Essai Presque Standard', psname='Essai-PresqueStd',
                   encoding=enc, glyphs=('.notdef', 'H', 'AE', 'alpha'))
        enc2 = ['.notdef'] * 256
        enc2[0x48], enc2[0x49], enc2[0x61], enc2[0x62] = 'alpha', 'H', 'alpha', 'AE'   # symboles, « H » ailleurs
        sym = make_type1(self.dir / 'ailleurs.pfb', full='Essai H Ailleurs', psname='Essai-HAilleurs',
                         encoding=enc2, glyphs=('.notdef', 'H', 'AE', 'alpha'))
        fonts.font_changed()
        chars = fonts.characters('Essai Presque Standard')
        self.assertNotIn('á', chars, BEFORE)                                  # 0xE1 : « AE », pas « á »
        self.assertIn('Æ', chars)
        self.assertEqual(fonts.glyph(str(sym), 0, 'H')[1], 600.0)             # son nom Adobe, pas la case 0x48
        self.assertEqual(fonts.glyph(str(sym), 0, 'a')[1], 650.0)             # police de symboles : la table


class Ranks(Folder):
    def test_old_weight_scale(self):
        make_ttf(self.dir / 'a_fett.ttf', 'Essai Vieux', 'Fett', 7, 0x20)          # échelle 1-9 : 700
        make_ttf(self.dir / 'b_kursiv.ttf', 'Essai Vieux', 'Italic', 4, 0x01)
        make_ttf(self.dir / 'c_fett.ttf', 'Essai Nul', 'Fett', 0, 0x20)            # poids nul : le bit « gras »
        make_ttf(self.dir / 'd_kursiv.ttf', 'Essai Nul', 'Italic', 400, 0x01)
        fonts.font_changed()
        self.assertEqual(self.file_of('Essai Vieux'), 'b_kursiv.ttf', BEFORE)     # italique avant gras
        self.assertEqual(self.file_of('Essai Nul'), 'd_kursiv.ttf')

    def test_bold_by_name_same_gap(self):                                     # sans dépendre de l'ordre du parcours
        from fontTools.ttLib import TTFont
        ft = TTFont(str(make_ttf(self.dir / 'ecart.ttf', 'Essai Ecart', 'Bold', 700, 0x20)), lazy=True)
        self.addCleanup(ft.close)
        measured = fonts._tt_rank(ft, 'Bold')                                     # rang mesuré : gras, écart 300
        self.assertEqual(measured, (2, 300))
        self.assertEqual(fonts._style_rank('Essai Ecart T1 Bold'), measured, BEFORE)   # « Bold » du nom : le même

    def test_tie_first_stays(self):                                           # `_claim` appelé seul : sans parcours
        out, weak = {}, {}
        fonts._claim(out, weak, 'essaiegal', ('premier.pfb', 0), False, False, (2, 300))
        fonts._claim(out, weak, 'essaiegal', ('second.ttf', 0), False, False, (2, 300))
        self.assertEqual(out['essaiegal'][0], 'premier.pfb')                  # à égalité : le premier reste
        fonts._claim(out, weak, 'essaiegal', ('droit.ttf', 0), False, False, (1, 0))
        self.assertEqual(out['essaiegal'][0], 'droit.ttf')                    # meilleur rang : il prend la place
        fonts._claim(out, weak, 'essaiegal', ('gras.ttf', 0), False, False, (2, 0))
        self.assertEqual(out['essaiegal'][0], 'droit.ttf')


if __name__ == '__main__':
    unittest.main()
