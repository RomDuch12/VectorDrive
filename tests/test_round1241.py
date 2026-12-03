"""Round rfont4 (suite du round 1239 des polices, relecture) : police Type 1 de symboles (« alpha » en 0x61), famille
commune aux styles au plus proche du droit (Type 1 et TrueType de même), clé du système de l'alias d'une Type 1 du
système battu par celui d'un autre dossier, dossier « PFM » en capitales, point de départ de `rescan` dans les essais
des rounds 1236, 1237, 1239. Polices fabriquées ici seulement, dossiers temporaires, registre simulé."""
import importlib
import os
import pathlib
import struct
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.core import fonts  # noqa: E402

BEFORE = 'avant : défaut relevé à la relecture du round 1239'

SQUARE = [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']
#: glyphes Type 1 : (avance hsbw, programme après hsbw)
T1_GLYPHS = {'.notdef': (500, []), 'H': (600, SQUARE), 'a': (450, SQUARE), 'alpha': (650, SQUARE)}


def make_type1(path, full, psname, family='Essai Rfont4', encoding=None, glyphs=('.notdef', 'H')):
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


def make_ttf(path, family, style='Regular', weight=400, italic=False):
    """Une petite TrueType (famille `family`, style `style`), un « H »."""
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
    fb.setupOS2(usWeightClass=weight, fsSelection=0x01 if italic else (0x20 if weight >= 700 else 0x40))
    fb.setupPost()
    fb.save(str(path))
    return path


def symbol_encoding():
    enc = ['.notdef'] * 256
    enc[0x48] = 'H'
    enc[0x61] = 'alpha'                                                       # Symbol : « a » rend α
    return enc


class Folder(unittest.TestCase):
    """WINDIR\\Fonts fabriqué (dossier du système) et un dossier de VectorDrive à part (`MINE_FIRST` : parcouru
    avant lui) ; cache d'essai ; registre simulé ; point de départ de `rescan` remis."""
    MINE_FIRST = False

    def setUp(self):
        win = pathlib.Path(tempfile.mkdtemp())
        self.dir = win / 'Fonts'
        self.dir.mkdir()
        self.mine = pathlib.Path(tempfile.mkdtemp())
        self.reg = []
        order = [self.mine, self.dir] if self.MINE_FIRST else [self.dir, self.mine]
        for p in (mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': tempfile.mkdtemp(), 'WINDIR': str(win)}),
                  mock.patch.object(fonts, 'FONT_DIRS', order),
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


class Symbol(Folder):
    GLYPHS = ('.notdef', 'H', 'alpha')

    def test_symbol_pfm_keeps_whole_table(self):
        pfb = make_type1(self.dir / 'SYMB____.pfb', full='Essai Symbole', psname='Essai-Symbole',
                         encoding=symbol_encoding(), glyphs=self.GLYPHS)
        make_pfm(self.dir / 'SYMB____.pfm', 'Essai Symbole', charset=2)
        fonts.font_changed()
        self.assertIn('a', fonts.characters('Essai Symbole'), BEFORE)          # comme sous Windows et TypeEdit
        self.assertEqual(fonts.glyph(str(pfb), 0, 'a')[1], 650.0)
        self.assertIn('α', fonts.characters('Essai Symbole'))                  # par son nom Adobe aussi

    def test_own_encoding_without_pfm(self):
        pfb = make_type1(self.dir / 'symbseul.pfb', full='Essai Symbole Seul', psname='Essai-SymboleSeul',
                         encoding=symbol_encoding(), glyphs=self.GLYPHS)
        fonts.font_changed()
        self.assertIn('a', fonts.characters('Essai Symbole Seul'), BEFORE)     # codage qui n'est pas le standard
        self.assertEqual(fonts.glyph(str(pfb), 0, 'a')[1], 650.0)

    def test_symbol_charset_table_beats_adobe_name(self):
        both = ('.notdef', 'H', 'a', 'alpha')
        sym = make_type1(self.dir / 'SYMA____.pfb', full='Essai Symbole A', psname='Essai-SymboleA',
                         encoding=symbol_encoding(), glyphs=both)
        make_pfm(self.dir / 'SYMA____.pfm', 'Essai Symbole A', charset=2)
        other = make_type1(self.dir / 'propre.pfb', full='Essai Codage Propre', psname='Essai-CodagePropre',
                           encoding=symbol_encoding(), glyphs=both)            # sans .pfm : le nom Adobe d'abord
        fonts.font_changed()
        self.assertEqual(fonts.glyph(str(sym), 0, 'a')[1], 650.0, BEFORE)      # 0x61 : alpha
        self.assertEqual(fonts.glyph(str(other), 0, 'a')[1], 450.0)


class Ranks(Folder):
    def test_face_goes_to_closest_style(self):
        for fn, face, weight, italic in (('a_gras.pfb', 'Essai Sans Droit', 700, 0),
                                         ('b_ital.pfb', 'Essai Sans Droit', 500, 1),
                                         ('c_grasit.pfb', 'Essai Gras Seuls', 700, 1),
                                         ('d_gras.pfb', 'Essai Gras Seuls', 700, 0)):
            make_type1(self.dir / fn, full=f'{face} {fn}', psname=fn[:-4])
            make_pfm(self.dir / fn.replace('.pfb', '.pfm'), face, weight, italic)
        fonts.font_changed()
        self.assertEqual(self.file_of('Essai Sans Droit'), 'b_ital.pfb', BEFORE)   # italique avant gras
        self.assertEqual(self.file_of('Essai Gras Seuls'), 'd_gras.pfb')           # gras avant gras italique
        self.assertEqual(self.file_of('Essai Sans Droit Bold'), 'a_gras.pfb')

    def test_truetype_family_of_styles(self):
        make_ttf(self.dir / 'a_bold.ttf', 'Essai TT Rang', 'Bold', 700)
        make_ttf(self.dir / 'b_italic.ttf', 'Essai TT Rang', 'Italic', 400, italic=True)
        fonts.font_changed()
        self.assertEqual(self.file_of('Essai TT Rang'), 'b_italic.ttf', BEFORE)
        self.assertEqual(self.file_of('Essai TT Rang Bold'), 'a_bold.ttf')

    def test_truetype_bold_family_like_type1_face(self):
        make_type1(self.dir / 'a_mixte.pfb', full='Mixte Essai Italic T1', psname='MixteEssai-Italic')
        make_pfm(self.dir / 'a_mixte.pfm', 'Mixte Essai', 500, 1)                # face : alias de l'italique
        make_ttf(self.dir / 'b_mixte.ttf', 'Mixte Essai', 'Bold', 700)           # famille du gras : de même
        fonts.font_changed()
        self.assertEqual(self.file_of('Mixte Essai'), 'a_mixte.pfb', BEFORE)    # l'italique, pas le gras lu après
        self.assertEqual(self.file_of('Mixte Essai Bold'), 'b_mixte.ttf')


class SystemAlias(Folder):
    MINE_FIRST = True

    def test_system_alias_beaten_by_other_alias_stays_system(self):
        make_type1(self.mine / 'COMMUN.pfb', full='Essai Commun Moi', psname='Essai-CommunMoi',
                   family='Partage Essai')                                    # alias, parcouru le premier
        make_type1(self.dir / 'SYSCOM.pfb', full='Essai Commun Sys', psname='Essai-CommunSys',
                   family='Partage Essai')                                    # même alias, du système
        fonts.font_changed()
        self.assertEqual(self.file_of('Partage Essai'), 'COMMUN.pfb')
        self.assertTrue(fonts.installed('Partage Essai'), BEFORE)              # TypeEdit la trouve (round 1237)
        self.assertEqual(fonts.group_of('Partage Essai'), '')
        self.assertFalse(fonts.installed('Essai Commun Moi'))


class Companion(unittest.TestCase):
    def test_metrics_folder_any_case(self):
        from vectordrive.core import type1
        root = pathlib.Path(tempfile.mkdtemp()) / 'psfonts'                   # disque sensible à la casse simulé
        tree = {str(root): ['pfb', 'PFM'], str(root / 'pfb'): ['LOIN.pfb'], str(root / 'PFM'): ['loin.pfm']}

        def listdir(d):
            if str(d) not in tree:
                raise FileNotFoundError(str(d))
            return list(tree[str(d)])
        with mock.patch.object(type1, 'LISTDIR', listdir):                    # le lecteur de `type1` seulement
            got = type1.companion(root / 'pfb' / 'LOIN.pfb', '.pfm')
        self.assertEqual(got, root / 'PFM' / 'loin.pfm', BEFORE)               # comme `fonts._metrics_alone`


class RescanStart(unittest.TestCase):
    def test_previous_rounds_leave_rescan_alone(self):
        for mod, cls in (('tests.test_round1236', 'Folder'), ('tests.test_round1237', 'Folder'),
                         ('tests.test_round1237', 'Lists'), ('tests.test_round1239', 'Folder')):
            case = getattr(importlib.import_module(mod), cls)('setUp')
            with self.subTest(mod + '.' + cls), mock.patch.object(fonts, '_SIG', ['avant']), \
                    mock.patch.object(fonts, '_KNOWN', {'avant'}):
                case.setUp()
                try:
                    self.assertIsNone(fonts._SIG, BEFORE)                     # `rescan` : son point de départ
                    fonts.families()
                finally:
                    case.doCleanups()
                self.assertEqual(fonts._SIG, ['avant'])
                self.assertEqual(fonts._KNOWN, {'avant'})


if __name__ == '__main__':
    unittest.main()
