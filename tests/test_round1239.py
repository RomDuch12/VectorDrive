"""Round rfont3 (suite des rounds 1236-1237 des polices, relecture) : nom propre d'une TrueType avant l'alias d'une
Type 1 lue avant, face d'un .pfm alias faible (famille sans style droit trouvable), codage standard complété (Euro),
clés du système sans l'alias évincé, .pfm seul selon les dossiers de `type1.companion`, fichiers absents une fois,
%…% seulement pour REG_EXPAND_SZ, inventaire refait (cache 7). Polices fabriquées ici seulement, dossiers temporaires,
registre simulé."""
import os
import pathlib
import struct
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.core import fonts  # noqa: E402

BEFORE = 'avant : défaut relevé à la relecture du round 1237'

T1_GLYPHS = {
    '.notdef': (500, []),
    'H': (600, [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']),
    'AE': (900, [0, 0, 'rmoveto', 800, 0, 'rlineto', 0, 700, 'rlineto', 'closepath']),
    'Euro': (700, [0, 0, 'rmoveto', 600, 0, 'rlineto', 0, 700, 'rlineto', 'closepath']),
}


def make_type1(path, full, psname, family='Univers', encoding=None):
    """Une petite police Type 1 (.pfb), chiffrée comme les vraies ; `encoding` : StandardEncoding d'office."""
    from fontTools.encodings.StandardEncoding import StandardEncoding
    from fontTools.misc.psCharStrings import T1CharString
    from fontTools.t1Lib import ND_values, PD_values, RD_value, T1Font, std_subrs, write
    cs = {g: T1CharString(program=[0, adv, 'hsbw', *prog, 'endchar']) for g, (adv, prog) in T1_GLYPHS.items()}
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


def make_pfm(path, face, weight=500, italic=0):
    b = bytearray(200)
    struct.pack_into('<HI', b, 0, 0x100, 200)
    struct.pack_into('<H', b, 66, 0x81)
    b[80] = italic
    struct.pack_into('<H', b, 83, weight)
    struct.pack_into('<I', b, 105, 160)
    b[160:160 + len(face) + 1] = face.encode('cp1252') + b'\0'
    pathlib.Path(path).write_bytes(bytes(b))
    return path


def make_ttf(path, family):
    """Une petite TrueType (famille `family`, style Regular), un « H »."""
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
    fb.setupNameTable({'familyName': family, 'styleName': 'Regular'})
    fb.setupOS2()
    fb.setupPost()
    fb.save(str(path))
    return path


class Folder(unittest.TestCase):
    """WINDIR\\Fonts fabriqué (dossier du système) et un dossier de VectorDrive à part ; cache d'essai ; registre
    simulé."""

    def setUp(self):
        win = pathlib.Path(tempfile.mkdtemp())
        self.dir = win / 'Fonts'
        self.dir.mkdir()
        self.mine = pathlib.Path(tempfile.mkdtemp())
        self.reg = []
        for p in (mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': tempfile.mkdtemp(), 'WINDIR': str(win)}),
                  mock.patch.object(fonts, 'FONT_DIRS', [self.dir, self.mine]),
                  mock.patch.object(fonts, '_SIG', None),         # `rescan` : jamais d'un dossier d'essai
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


class Names(Folder):
    def test_truetype_own_name_beats_type1_alias(self):
        make_type1(self.dir / 'UNC_____.pfb', full='Univers Condensed Essai3', psname='Univers-CondEssai3')
        make_ttf(self.dir / 'univers.ttf', 'Univers')                         # parcourue après le .pfb
        fonts.font_changed()
        self.assertEqual(self.file_of('Univers'), 'univers.ttf', BEFORE)       # « Univers » : FamilyName du .pfb
        self.assertEqual(self.file_of('Univers Condensed Essai3'), 'UNC_____.pfb')

    def test_family_without_regular_found_by_face(self):
        make_type1(self.dir / 'GRAS____.pfb', full='Essai Gras Seul Bold', psname='EssaiGrasSeul-Bold')
        make_pfm(self.dir / 'GRAS____.pfm', 'Essai Gras Seul', weight=700)
        fonts.font_changed()
        self.assertTrue(fonts.is_available('Essai Gras Seul'), BEFORE)
        self.assertEqual(self.file_of('Essai Gras Seul Bold'), 'GRAS____.pfb')

    def test_system_key_of_evicted_alias_dropped(self):
        make_type1(self.dir / 'ALIAS___.pfb', full='Essai Alias Systeme', psname='Essai-AliasSys',
                   family='Commun Essai')                                     # alias « Commun Essai », du système
        make_ttf(self.mine / 'commun.ttf', 'Commun Essai')                     # nom propre, dossier de VectorDrive
        fonts.font_changed()
        self.assertEqual(self.file_of('Commun Essai'), 'commun.ttf')
        self.assertFalse(fonts.installed('Commun Essai'), BEFORE)             # TypeEdit ne la trouverait pas
        self.assertTrue(fonts.installed('Essai Alias Systeme'))

    def test_cache_version(self):
        self.assertGreaterEqual(fonts.CACHE_VERSION, 7, BEFORE)


class Encoding(Folder):
    def test_augmented_standard_encoding(self):
        from fontTools.encodings.StandardEncoding import StandardEncoding
        enc = list(StandardEncoding)
        enc[0x80] = 'Euro'                                                    # StandardEncoding complété
        pfb = make_type1(self.dir / 'euro.pfb', full='Essai Euro', psname='Essai-Euro', encoding=enc)
        fonts.font_changed()
        chars = fonts.characters('Essai Euro')
        self.assertNotIn('á', chars, BEFORE)                                  # 0xE1 : « AE », pas « á »
        self.assertIn('€', chars)                                             # par son nom Adobe
        self.assertIn('Æ', chars)
        self.assertEqual(fonts.glyph(str(pfb), 0, '€')[1], 700.0)


class RegistryAndDiag(Folder):
    def test_expand_only_for_reg_expand_sz(self):
        with mock.patch.dict(os.environ, {'RFONT3_ESSAI': 'C:/rfont3'}):
            self.reg[:] = [('Essai Brut (TrueType)', '%RFONT3_ESSAI%.ttf', 1),         # REG_SZ : tel quel
                           ('Essai Expand (TrueType)', '%RFONT3_ESSAI%\\x.ttf', 2)]    # REG_EXPAND_SZ
            got = fonts.registry_fonts()
        self.assertEqual(pathlib.Path(got[0][1][0]).name, '%RFONT3_ESSAI%.ttf', BEFORE)
        self.assertEqual(pathlib.Path(got[1][1][0]), pathlib.Path('C:/rfont3/x.ttf'))

    def test_absent_once(self):
        self.reg[:] = [('Essai Absente (TrueType)', 'absente3.ttf'),
                       ('Essai Absente (TrueType)', 'absente3.ttf')]                    # HKLM et HKCU
        fonts.font_changed()
        got = [pathlib.Path(p).name for p, why, _d in fonts.unread() if why == 'absent']
        self.assertEqual(got, ['absente3.ttf'], BEFORE)

    def test_metrics_alone_like_companion(self):
        (self.dir / 'pfb').mkdir()
        (self.dir / 'autre').mkdir()
        make_type1(self.dir / 'pfb' / 'LOIN.pfb', full='Essai Loin', psname='Essai-Loin')
        make_pfm(self.dir / 'autre' / 'LOIN.pfm', 'Essai Loin Windows')           # ni à côté, ni dans « pfm »
        fonts.font_changed()
        self.assertFalse(fonts.is_available('Essai Loin Windows'))                 # `companion` ne le voit pas
        got = [pathlib.Path(p).name for p, why, _d in fonts.unread() if why == 'metriques']
        self.assertEqual(got, ['LOIN.pfm'], BEFORE)                                 # il est donc « seul »


if __name__ == '__main__':
    unittest.main()
