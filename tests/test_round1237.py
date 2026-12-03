"""Round rfont2 (suite du round des polices du 01/12, relecture) : nom affiché d'une police Type 1 prioritaire sur les
alias d'un autre fichier (quatre styles d'une même face), .fon à traits en courbes dans un VND, StandardEncoding,
mesures de l'.afm, registre (REG_EXPAND_SZ, fichier absent de Windows\\Fonts), .pfm d'un dossier frère, .fon PE,
polices du dessin retirées, pas de doublon avec les polices du système. Polices fabriquées ici seulement : les listes
de polices sur un dossier temporaire (round rfont3), jamais Windows\\Fonts."""
import os
import pathlib
import struct
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import fontformats, fonts  # noqa: E402
from vectordrive.core.document import Text  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : défaut relevé à la relecture du round des polices'

#: glyphes Type 1 : (avance hsbw, programme après hsbw)
T1_GLYPHS = {
    '.notdef': (500, []),
    'space': (250, []),
    'H': (600, [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']),
    'AE': (900, [0, 0, 'rmoveto', 800, 0, 'rlineto', 0, 700, 'rlineto', 'closepath']),
}


def make_type1(path, full, psname, family='Univers', encoding=None, glyphs=None):
    """Une petite police Type 1 (.pfb), chiffrée comme les vraies ; `encoding` : StandardEncoding d'office."""
    from fontTools.encodings.StandardEncoding import StandardEncoding
    from fontTools.misc.psCharStrings import T1CharString
    from fontTools.t1Lib import ND_values, PD_values, RD_value, T1Font, std_subrs, write
    cs = {g: T1CharString(program=[0, adv, 'hsbw', *prog, 'endchar'])
          for g, (adv, prog) in (glyphs or T1_GLYPHS).items()}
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
    """Un .pfm réduit à ce que Windows en tire pour le nom : face, poids, pente."""
    b = bytearray(200)
    struct.pack_into('<HI', b, 0, 0x100, 200)
    struct.pack_into('<H', b, 66, 0x81)
    b[80] = italic
    struct.pack_into('<H', b, 83, weight)
    struct.pack_into('<I', b, 105, 160)
    b[160:160 + len(face) + 1] = face.encode('cp1252') + b'\0'
    pathlib.Path(path).write_bytes(bytes(b))
    return path


class Folder(unittest.TestCase):
    """Le dossier des polices de Windows fabriqué (WINDIR\\Fonts), l'inventaire en cache d'essai, registre simulé."""

    def setUp(self):
        win = pathlib.Path(tempfile.mkdtemp())
        self.dir = win / 'Fonts'
        self.dir.mkdir()
        self.reg = []
        for p in (mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': tempfile.mkdtemp(), 'WINDIR': str(win)}),
                  mock.patch.object(fonts, 'FONT_DIRS', [self.dir]),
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


class FourStyles(Folder):
    """Quatre styles d'une même face de .pfm ; le gras parcouru le premier."""
    STYLES = (('a_gras.pfb', 700, 0, 'Bold'), ('b_grasit.pfb', 700, 1, 'Bold Italic'), ('c_ital.pfb', 500, 1, 'Italic'),
              ('z_droit.pfb', 500, 0, ''))
    FACE = 'Univers Condensed Medium'

    def setUp(self):
        super().setUp()
        for fn, weight, italic, style in self.STYLES:
            make_type1(self.dir / fn, full=f'UCM Essai {style or "Regular"}', psname=f'UCM-{style or "Regular"}')
            make_pfm(self.dir / fn.replace('.pfb', '.pfm'), self.FACE, weight, italic)
        fonts.font_changed()

    def test_each_style_by_its_name(self):
        self.assertEqual(self.file_of(self.FACE), 'z_droit.pfb', BEFORE)
        self.assertEqual(self.file_of(self.FACE + ' Bold'), 'a_gras.pfb')
        self.assertEqual(self.file_of(self.FACE + ' Italic'), 'c_ital.pfb')
        self.assertEqual(self.file_of(self.FACE + ' Bold Italic'), 'b_grasit.pfb')

    def test_face_not_an_alias_of_bold(self):
        from vectordrive.core import type1
        self.assertEqual(type1.font_name(self.dir / 'a_gras.pfb'), self.FACE + ' Bold', BEFORE)
        self.assertIn(self.FACE, type1.aliases(self.dir / 'a_gras.pfb'))         # alias faible (round rfont3)
        self.assertEqual(type1.font_name(self.dir / 'z_droit.pfb'), self.FACE)

    def test_own_name_beats_other_file_alias(self):
        fmt = fontformats.of(self.dir / 'a_gras.pfb')
        out, weak = {}, {}
        with mock.patch.object(fmt, 'aliases', lambda p: ['Famille Commune']):
            for fn in ('a_gras.pfb', 'z_droit.pfb'):                       # ordre défavorable
                name = 'Famille Commune' if fn == 'z_droit.pfb' else None
                with mock.patch.object(fmt, 'font_name', lambda p, n=name, f=fn: n or f'Nom {f}'):
                    try:
                        fonts._scan_named(self.dir / fn, fmt, True, False, [], out, weak)
                    except TypeError:
                        self.fail(BEFORE)
        self.assertEqual(pathlib.Path(out['famillecommune'][0]).name, 'z_droit.pfb')


class Encoding(Folder):
    def test_standard_encoding_not_read_as_windows_codes(self):
        pfb = make_type1(self.dir / 'std.pfb', full='Essai Standard', psname='Essai-Standard')
        fonts.font_changed()
        self.assertNotIn('á', fonts.characters('Essai Standard'), BEFORE)    # 0xE1 de StandardEncoding : « AE »
        self.assertIn('Æ', fonts.characters('Essai Standard'))
        self.assertEqual(fonts.glyph(str(pfb), 0, 'á')[1], 0.0)
        enc = ['.notdef'] * 256                                              # une police de symboles : son codage
        enc[0x41] = 'sym1'
        glyphs = {'.notdef': (500, []), 'sym1': (700, [0, 0, 'rmoveto', 600, 0, 'rlineto', 0, 600, 'rlineto',
                                                         'closepath'])}
        pfb = make_type1(self.dir / 'sym.pfb', full='Essai Symboles', psname='Essai-Symboles', encoding=enc,
                         glyphs=glyphs)
        fonts.font_changed()
        self.assertEqual(fonts.glyph(str(pfb), 0, 'A')[1], 700.0)

    def test_afm_ascender_descender(self):
        pfb = make_type1(self.dir / 'asc.pfb', full='Essai Asc', psname='Essai-Asc')
        (self.dir / 'asc.afm').write_text('StartFontMetrics 2.0\nAscender 720\nDescender -210\n', encoding='latin-1')
        fonts.font_changed()
        m = fonts.metrics(str(pfb), 0)
        self.assertEqual((m['ascent'], m['descent']), (720.0, 210.0), BEFORE)


class RegistryAndDiag(Folder):
    def test_expand_sz(self):
        out = pathlib.Path(tempfile.mkdtemp())
        make_type1(out / 'EXP.pfb', full='Essai Expand', psname='Essai-Expand')
        with mock.patch.dict(os.environ, {'RFONT2_ESSAI': str(out)}):
            self.reg[:] = [('Essai Expand (Type 1)', ['T', '%RFONT2_ESSAI%\\EXP.pfb'], 2)]   # REG_EXPAND_SZ
            self.assertEqual(pathlib.Path(fonts.registry_fonts()[0][1][0]), out / 'EXP.pfb', BEFORE)
            fonts.font_changed()
            self.assertTrue(fonts.is_available('Essai Expand'))

    def test_missing_file_in_windows_fonts_reported(self):
        self.reg[:] = [('Essai Absente (TrueType)', 'absente_rfont2.ttf')]
        fonts.font_changed()
        got = [(pathlib.Path(p).name, why) for p, why, _d in fonts.unread()]
        self.assertIn(('absente_rfont2.ttf', 'absent'), got, BEFORE)

    def test_pfm_in_sibling_folder_not_alone(self):
        (self.dir / 'pfb').mkdir()
        (self.dir / 'pfm').mkdir()
        make_type1(self.dir / 'pfb' / 'SIB.pfb', full='Essai Frere', psname='Essai-Frere')
        make_pfm(self.dir / 'pfm' / 'SIB.pfm', 'Essai Frere Windows')
        fonts.font_changed()
        self.assertTrue(fonts.is_available('Essai Frere Windows'))           # le .pfm frère est lu
        self.assertEqual([e for e in fonts.unread() if e[1] == 'metriques'], [], BEFORE)

    def test_pe_fon_is_unknown_format(self):
        exe = bytearray(0x100)
        exe[0:2] = b'MZ'
        struct.pack_into('<I', exe, 0x3C, 0x80)
        exe[0x80:0x84] = b'PE\0\0'
        (self.dir / 'pe32.fon').write_bytes(bytes(exe))
        fonts.font_changed()
        got = {pathlib.Path(p).name: (why, d) for p, why, d in fonts.unread()}
        self.assertEqual(got.get('pe32.fon'), ('inconnu', '.fon'), BEFORE)


class Vnd(Folder):
    def test_stroke_fon_written_as_curves(self):
        from vectordrive.core import winfnt
        from vectordrive.io import vnd_write
        fon = self.dir / 'trait.fon'
        fon.write_bytes(b'MZ')
        with mock.patch.object(fonts, 'find_font', return_value=(str(fon), 0)), \
                mock.patch.object(fonts, 'is_available', return_value=True):
            self.assertIs(fontformats.of(fon).font_name, winfnt.font_name)
            t = Text(text='AB', font='Essai Trait Vnd', size=5.0)
            self.assertEqual(vnd_write.curves_reason(t), vnd_write.WHY_FONT, BEFORE)


class Lists(unittest.TestCase):
    def setUp(self):                                 # un dossier de polices vide : jamais Windows\Fonts
        d = tempfile.mkdtemp()
        for p in (mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': tempfile.mkdtemp()}),
                  mock.patch.object(fonts, 'FONT_DIRS', [pathlib.Path(d)]),
                  mock.patch.object(fonts, '_SIG', None),         # `rescan` : jamais d'un dossier d'essai
                  mock.patch.object(fonts, '_KNOWN', set()),
                  mock.patch.object(fonts, '_QUICK', None),
                  mock.patch.object(fonts, 'SYSTEM_FONT_DIRS', (pathlib.Path(d),)),
                  mock.patch.object(fonts, 'REGISTRY_READER', lambda: [])):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(fonts.font_changed)
        fonts.font_changed()

    def box(self):
        from vectordrive.ui.dialogs import FontBox
        b = FontBox()
        self.addCleanup(b.deleteLater)
        return b

    def test_drawing_fonts_removed_when_unused(self):
        from vectordrive.ui.fontlist import KIND_ROLE
        b = self.box()
        b.add_drawing_fonts(['Essai Dessin Rfont2', 'Essai Autre Rfont2'])
        b.setCurrentFont('Essai Dessin Rfont2')
        b.add_drawing_fonts(['Essai Autre Rfont2'])                          # le texte effacé, un autre dessin
        names = [b.itemText(i) for i in range(b.count()) if b.itemData(i, KIND_ROLE) == 'dessin']
        self.assertEqual(names, ['Essai Autre Rfont2'], BEFORE)
        self.assertEqual(b.currentText(), 'Essai Dessin Rfont2')             # le texte tapé gardé

    def test_type1_not_twice_with_system(self):
        from PySide6.QtGui import QFontDatabase
        name = 'Essai Type1 Rfont2'
        fake = str(pathlib.Path(tempfile.mkdtemp()) / 'x.pfb')
        with mock.patch.dict(fonts.PLUGIN_FONTS, {name: fake}, clear=True), \
                mock.patch.object(fonts, 'families', return_value={}), \
                mock.patch.object(fonts, 'plugin_families', return_value=[name]), \
                mock.patch.object(QFontDatabase, 'families', return_value=[name, 'Essai Autre Systeme']):
            b = self.box()
            items = [b.itemText(i) for i in range(b.count())]
        self.assertEqual(items.count(name), 1, BEFORE)
        self.assertIn('Essai Autre Systeme', items)


if __name__ == '__main__':
    unittest.main()
