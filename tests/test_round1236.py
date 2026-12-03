"""Round rfont (demande du 01/12) : « Fonts il m'en manque est_ce qu'on va chercher celles de windows\\fonts ? » —
« Univers condensed medium et Univers ultracondensed », dans Windows\\Fonts, vues par TypeEdit, pas par VectorDrive ;
« Faire tout » ; « la police ultra condensed ne se retrouve pas barre de recherche police alors qu'elle est utilisée
dans le dessin ». Polices fabriquées ici seulement (jamais celles du poste), registre simulé, dossiers temporaires."""
import os
import pathlib
import struct
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.core import fontformats, fonts, geom  # noqa: E402
from vectordrive.core.document import Text  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : VectorDrive ne lisait ni les polices Type 1, ni le registre, ni les .fon à traits'

# --- polices fabriquées ----------------------------------------------------------------------------------------------

#: glyphes Type 1 : (avance hsbw, programme après hsbw)
T1_GLYPHS = {
    '.notdef': (500, []),
    'space': (250, []),
    'H': (600, [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']),
    'A': (640, [0, 0, 'rmoveto', 300, 700, 'rlineto', 300, -700, 'rlineto', 'closepath']),
    'V': (620, [0, 700, 'rmoveto', 300, -700, 'rlineto', 300, 700, 'rlineto', 'closepath']),
    'o': (520, [250, 0, 'rmoveto', 100, 0, 150, 50, 0, 150, 'rrcurveto', 0, 100, -150, 50, -100, 0, 'rrcurveto',
                -100, 0, -150, -50, 0, -100, 'rrcurveto', 0, -100, 150, -50, 100, -50, 'rrcurveto', 'closepath']),
    'eacute': (500, [0, 0, 'rmoveto', 400, 0, 'rlineto', 0, 500, 'rlineto', 'closepath']),
}


def make_type1(path, family='Univers', full='Univers Condensed Medium', psname='Univers-CondensedMedium',
               kind='PFB'):
    """Une petite police Type 1 (.pfb binaire ou .pfa ASCII), chiffrée comme les vraies (eexec, charstrings)."""
    from fontTools.encodings.StandardEncoding import StandardEncoding
    from fontTools.misc.psCharStrings import T1CharString
    from fontTools.t1Lib import ND_values, PD_values, RD_value, T1Font, std_subrs, write
    cs = {g: T1CharString(program=[0, adv, 'hsbw', *prog, 'endchar']) for g, (adv, prog) in T1_GLYPHS.items()}
    font = {'FontName': psname,
            'FontInfo': {'FamilyName': family, 'FullName': full, 'Weight': 'Medium', 'version': '001.000'},
            'PaintType': 0, 'FontType': 1, 'FontMatrix': [0.001, 0, 0, 0.001, 0, 0], 'FontBBox': [-20, -250, 1000, 900],
            'Encoding': StandardEncoding,
            'Private': {'RD': RD_value, 'ND': ND_values[0], 'NP': PD_values[0], 'BlueValues': [-15, 0, 700, 715],
                        'lenIV': 4, 'Subrs': [T1CharString(bytecode=b) for b in std_subrs]},
            'CharStrings': cs}
    t1 = T1Font.__new__(T1Font)
    t1.font, t1.encoding = font, 'ascii'
    write(str(path), t1.createData(), kind, dohex=(kind == 'OTHER'))
    return path


def make_pfm(path, face, weight=500, italic=0):
    """Un .pfm (métriques Windows) réduit à ce que Windows en tire pour le nom : face, poids, pente."""
    b = bytearray(200)
    struct.pack_into('<HI', b, 0, 0x100, 200)
    struct.pack_into('<H', b, 66, 0x81)
    b[80] = italic
    struct.pack_into('<H', b, 83, weight)
    struct.pack_into('<I', b, 105, 160)
    b[160:160 + len(face) + 1] = face.encode('cp1252') + b'\0'
    pathlib.Path(path).write_bytes(bytes(b))
    return path


def make_fon(path, face='Essai Trait', vector=True):
    """Un .fon minimal : exécutable NE, une ressource RT_FONT, police FNT 1.0 (vectorielle ou bitmap) de deux
    caractères, « A » (deux traits) et « B » (vide)."""
    a = [-128, 2, 20, 4, -16, 4, 16, -128, -7, -6, 6, 0]            # (2,20)→(6,4)→(10,20) ; (3,14)→(9,14)
    strokes = struct.pack(f'<{len(a)}b', *a)
    first, last = ord('A'), ord('B')
    table = struct.pack('<HHHHHH', 0, 12, len(strokes), 10, len(strokes), 0)   # (décalage, largeur) × 3
    bits = 117 + len(table)
    name_at = bits + len(strokes)
    fnt = bytearray(name_at + len(face) + 1)
    struct.pack_into('<HI', fnt, 0, 0x100, len(fnt))
    struct.pack_into('<H', fnt, 66, 1 if vector else 0)
    struct.pack_into('<HHHHHH', fnt, 68, 18, 2, 3, 20, 2, 0)                  # points, rés., ascendante 20, interligne
    struct.pack_into('<H', fnt, 83, 400)
    fnt[85] = 255
    struct.pack_into('<HH', fnt, 86, 0, 24)                                   # chasse variable, grille de 24
    struct.pack_into('<HH', fnt, 91, 11, 12)
    fnt[95], fnt[96] = first, last
    struct.pack_into('<III', fnt, 105, name_at, 0, bits)
    fnt[117:117 + len(table)] = table
    fnt[bits:bits + len(strokes)] = strokes
    fnt[name_at:name_at + len(face)] = face.encode('cp1252')
    exe = bytearray(0x100)
    exe[0:2] = b'MZ'
    struct.pack_into('<I', exe, 0x3C, 0x40)
    exe[0x40:0x42] = b'NE'
    struct.pack_into('<H', exe, 0x40 + 0x24, 0x40)                           # table des ressources : NE + 0x40
    struct.pack_into('<HHHI6HH', exe, 0x80, 0, 0x8008, 1, 0, 0x100, len(fnt), 0x30, 0x8001, 0, 0, 0)
    pathlib.Path(path).write_bytes(bytes(exe) + bytes(fnt))
    return path


class Folder(unittest.TestCase):
    """Un dossier de polices du système fabriqué, l'inventaire dans un cache d'essai, le registre simulé (vide)."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.reg = []
        for p in (mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': tempfile.mkdtemp(),
                                               'WINDIR': tempfile.mkdtemp()}),
                  mock.patch.object(fonts, 'FONT_DIRS', [self.dir]),
                  mock.patch.object(fonts, '_SIG', None),         # `rescan` : jamais d'un dossier d'essai
                  mock.patch.object(fonts, '_KNOWN', set()),
                  mock.patch.object(fonts, '_QUICK', None),
                  mock.patch.object(fonts, 'SYSTEM_FONT_DIRS', (self.dir,))):
            p.start()
            self.addCleanup(p.stop)
        try:
            p = mock.patch.object(fonts, 'REGISTRY_READER', lambda: list(self.reg))
            p.start()
            self.addCleanup(p.stop)
        except AttributeError:
            pass
        self.addCleanup(self.forget)
        self.forget()

    def forget(self):
        fonts.font_changed()


class Type1(Folder):
    def setUp(self):
        super().setUp()
        self.pfb = make_type1(self.dir / 'UVCM____.pfb')
        make_pfm(self.dir / 'UVCM____.PFM', 'Univers Condensed Medium')

    def test_found_by_windows_name_and_aliases(self):
        for n in ('Univers Condensed Medium', 'Univers-CondensedMedium', 'UniversCondensedMedium',
                  'univers condensed medium'):
            self.assertTrue(fonts.is_available(n), f'{BEFORE} ({n})')
            self.assertEqual(pathlib.Path(fonts.find_font(n)[0]), self.pfb)
        self.assertIn('Univers Condensed Medium', fonts.plugin_families())       # le nom du .pfm, comme Windows
        self.assertTrue(fonts.installed('Univers Condensed Medium'))             # dossier du système : TypeEdit la lit
        fmt = fontformats.of(self.pfb)
        self.assertEqual(fmt.filter_label, 'PostScript')
        self.assertNotIn('uvcm', {fonts._key(n) for n in fonts.plugin_families()})   # le .pfm n'est pas listé à part
        self.assertEqual(fonts.unread(), [])                                     # son .pfm : pas « non lu »

    def test_exact_outlines_and_advances(self):
        ff = fonts.find_font('Univers Condensed Medium')
        g, adv = fonts.glyph(*ff, 'H')
        self.assertEqual(adv, 600.0)                                              # hsbw
        self.assertEqual(g.bbox(), (0.0, 0.0, 500.0, 700.0))
        o, _ = fonts.glyph(*ff, 'o')
        self.assertTrue(all(isinstance(s, geom.Cubic) for s in o.contours[0].segments),   # cubiques exactes
                        [(type(s).__name__, s.start, s.end) for s in o.contours[0].segments])
        self.assertTrue(o.contours[0].closed)
        self.assertEqual(len(o.contours[0].segments), 4)
        e, adv_e = fonts.glyph(*ff, 'é')                                          # « eacute » : nom de glyphe Adobe
        self.assertEqual(adv_e, 500.0)
        self.assertTrue(e)
        m = fonts.metrics(*ff)
        self.assertEqual((m['upem'], m['cap']), (1000.0, 700.0))
        self.assertIn('H', fonts.characters('Univers Condensed Medium'))

    def test_text_outline_drawn(self):
        from vectordrive.core import text as TX
        t = Text(text='HA', font='Univers Condensed Medium', size=7.0)
        bb = TX.outline_for(t).bbox()
        self.assertAlmostEqual(bb[3] - bb[1], 7.0, places=3)                     # hauteur des capitales : 7 mm

    def test_afm_kerning_and_pfa(self):
        (self.dir / 'UVCM____.afm').write_text('StartFontMetrics 2.0\nFontName Univers-CondensedMedium\n'
                                                 'StartKernPairs 1\nKPX A V -80\nEndKernPairs\n', encoding='latin-1')
        fonts.font_changed()
        ff = fonts.find_font('Univers Condensed Medium')
        fmt = fontformats.of(ff[0])
        self.assertEqual(fontformats.read_kerning(fmt, ff[0], 'A', 'V'), -80.0)
        pfa = make_type1(self.dir / 'essai.pfa', family='Essai', full='Essai Ascii', psname='Essai-Ascii',
                         kind='OTHER')
        fonts.font_changed()
        self.assertEqual(pathlib.Path(fonts.find_font('Essai Ascii')[0]), pfa)
        self.assertEqual(fonts.glyph(str(pfa), 0, 'H')[1], 600.0)

    def test_bold_italic_from_pfm(self):
        make_type1(self.dir / 'UVB_____.pfb', full='Univers Condensed Bold Oblique', psname='Univers-CondBoldObl')
        make_pfm(self.dir / 'UVB_____.pfm', 'Univers Condensed', weight=700, italic=1)
        fonts.font_changed()
        self.assertIn('Univers Condensed Bold Italic', fonts.plugin_families())
        self.assertTrue(fonts.is_available('Univers-CondBoldObl'))

    def test_vnd_keeps_installed_type1_as_text(self):
        from vectordrive.io import vnd_write
        t = Text(text='HA', font='Univers Condensed Medium', size=5.0)
        self.assertIsNone(vnd_write.curves_reason(t))                            # installée : TypeEdit la relit
        with mock.patch.object(fonts, 'SYSTEM_FONT_DIRS', ()):
            fonts.font_changed()
            self.assertEqual(vnd_write.curves_reason(t), vnd_write.WHY_FONT)     # dossier de VectorDrive seul


class Registry(Folder):
    def setUp(self):
        super().setUp()
        self.out = pathlib.Path(tempfile.mkdtemp())                              # hors des dossiers de polices
        self.pfb = make_type1(self.out / 'UVUC____.PFB', full='Univers 39 Thin Ultra Condensed',
                              psname='Univers-ThinUltraCondensed')
        make_pfm(self.out / 'UVUC____.PFM', 'Univers 39 Thin Ultra Condensed')
        self.reg[:] = [('Univers UltraCondensed (Type 1)', ['T', str(self.out / 'UVUC____.PFM'),
                                                            str(self.out / 'UVUC____.PFB')]),
                       ('Essai Absente & Essai Absente Bis (TrueType)', 'absente_essai.ttf')]
        fonts.font_changed()

    def test_registry_parsed(self):
        got = fonts.registry_fonts()
        self.assertEqual(got[0][0], ['Univers UltraCondensed'])
        self.assertEqual([pathlib.Path(p).suffix.lower() for p in got[0][1]], ['.pfm', '.pfb'])   # « T » laissé
        self.assertEqual(got[1][0], ['Essai Absente', 'Essai Absente Bis'])
        self.assertEqual(pathlib.Path(got[1][1][0]), pathlib.Path(os.environ['WINDIR']) / 'Fonts' / 'absente_essai.ttf')

    def test_outside_file_with_windows_name(self):
        for n in ('Univers UltraCondensed', 'Univers Ultra Condensed', 'UniversUltraCondensed',
                  'Univers 39 Thin Ultra Condensed', 'Univers-ThinUltraCondensed'):
            self.assertTrue(fonts.is_available(n), f'{BEFORE} ({n})')
            self.assertEqual(pathlib.Path(fonts.find_font(n)[0]), self.pfb)
        self.assertIn('Univers UltraCondensed', fonts.plugin_families())         # le nom déclaré à Windows
        self.assertTrue(fonts.installed('Univers UltraCondensed'))
        absent = [e for e in fonts.unread() if e[1] == 'absent']
        self.assertEqual([pathlib.Path(e[0]).name for e in absent], ['absente_essai.ttf'])

    def test_registry_change_redoes_inventory(self):
        fonts.families()
        sig = fonts._signature()
        self.reg.pop(0)
        self.assertNotEqual(fonts._signature(), sig)                              # l'inventaire en cache est refait
        fonts.refresh()
        self.assertFalse(fonts.is_available('Univers UltraCondensed'))

    def test_registry_never_read_in_tests(self):
        with mock.patch.object(fonts, 'REGISTRY_READER', None), \
                mock.patch.object(fonts, '_read_registry', side_effect=AssertionError('registre lu')):
            self.assertEqual(fonts.registry_fonts(), [])                         # VECTORDRIVE_FONT_REGISTRY=0
        self.assertGreaterEqual(fonts.CACHE_VERSION, 6)                       # 9 depuis le round rfont5


class VectorFon(Folder):
    def test_stroke_font_read(self):
        fon = make_fon(self.dir / 'essai.fon')
        make_fon(self.dir / 'ecran.fon', face='Ecran', vector=False)
        fonts.font_changed()
        self.assertTrue(fonts.is_available('Essai Trait'), BEFORE)
        self.assertFalse(fonts.is_available('Ecran'))                            # bitmap : pas une police à graver
        self.assertFalse(fonts.is_available('ecran'))                            # ni sous le nom de son fichier
        g, adv = fonts.glyph(str(fon), 0, 'A')
        self.assertEqual(adv, 12.0)
        self.assertEqual(len(g.contours), 2)
        self.assertFalse(any(c.closed for c in g.contours))                      # traits ouverts, un passage
        pts = [[s.start for s in c.segments] + [c.segments[-1].end] for c in g.contours]
        self.assertEqual(pts, [[(2.0, 0.0), (6.0, 16.0), (10.0, 0.0)], [(3.0, 6.0), (9.0, 6.0)]])
        m = fonts.metrics(str(fon), 0)
        self.assertEqual((m['upem'], m['ascent'], m['descent'], m['cap']), (24.0, 20.0, 4.0, 18.0))   # sans « H »
        self.assertEqual(fonts.glyph(str(fon), 0, 'Z')[0].contours, [])
        self.assertIn('A', fonts.characters('Essai Trait'))
        self.assertEqual(fontformats.of(fon).filter_label, '.fon')


class Unread(Folder):
    def test_unread_files_listed(self):
        make_fon(self.dir / 'ecran.fon', face='Ecran', vector=False)
        (self.dir / 'abimee.ttf').write_bytes(b'pas une police')
        (self.dir / 'inconnue.xyz').write_bytes(b'?')
        (self.dir / 'desktop.ini').write_text('[.ShellClassInfo]', encoding='utf-8')
        make_pfm(self.dir / 'SEUL____.PFM', 'Seule')
        fonts.font_changed()
        got = {pathlib.Path(p).name: why for p, why, _d in fonts.unread()}
        self.assertEqual(got, {'ecran.fon': 'bitmap', 'abimee.ttf': 'abime', 'inconnue.xyz': 'inconnu',
                               'SEUL____.PFM': 'metriques'}, BEFORE)
        fonts.refresh()                                                          # relu du cache disque
        self.assertEqual(len(fonts.unread()), 4)
        from vectordrive.ui import font_diag
        text = font_diag.report(fonts.unread())
        self.assertIn('Polices bitmap .fon', text)
        self.assertIn('ecran.fon', text)
        dlg = font_diag.show_unread(entries=fonts.unread(), show=False)
        self.addCleanup(dlg.deleteLater)
        self.assertIn('abimee.ttf', dlg.text.toPlainText())

    def test_popup_shows_unread_button(self):
        make_fon(self.dir / 'ecran.fon', face='Ecran', vector=False)
        fonts.font_changed()
        from vectordrive.ui import fontlist
        from vectordrive.ui.dialogs import FontBox
        b = FontBox()
        self.addCleanup(b.deleteLater)
        p = fontlist.FontPopup(b)
        self.addCleanup(p.deleteLater)
        p.open_for()
        self.addCleanup(p.hide)
        self.assertFalse(p.unread_button.isHidden(), BEFORE)
        self.assertIn('1', p.unread_button.text())
        dlg = p.show_unread(show=False)
        self.addCleanup(dlg.deleteLater)
        self.assertIn('ecran.fon', dlg.text.toPlainText())


class Search(unittest.TestCase):
    def test_tolerant_search(self):
        from vectordrive.ui.fontlist import matches
        self.assertTrue(matches('Univers Ultra Condensed', 'ultracondensed'), BEFORE)
        self.assertTrue(matches('UniversUltraCondensed', 'ultra condensed'))
        self.assertTrue(matches('Univers-CondensedMedium', 'condensed medium'))
        self.assertTrue(matches('Univers Condensed Medium', 'univers-condensed'))
        self.assertFalse(matches('Arial', 'ultracondensed'))


class DrawingFonts(unittest.TestCase):
    """Une police employée par le dessin (collée depuis TypeEdit), non installée : dans la liste et la recherche."""

    NAME = 'Univers UltraCondensed Essai Rfont'

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        if not w.docs:
            w.new_document()
        self.addCleanup(self.clean)
        w.canvas.doc.add(Text(text='ABC', font=self.NAME, size=5.0))
        w.canvas.invalidate()

    def clean(self):
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def test_used_fonts(self):
        from vectordrive.core import missing_fonts
        self.assertIn(self.NAME, missing_fonts.used(self.w.canvas.doc), BEFORE)

    def test_listed_searchable_and_chosen(self):
        from vectordrive.ui.fontlist import KIND_ROLE
        box = self.w.textbar.font
        box.showPopup()
        p = box._popup
        self.addCleanup(lambda: p is not None and p.hide())
        i = box.findText(self.NAME)
        self.assertGreaterEqual(i, 0, BEFORE)
        self.assertEqual(box.itemData(i, KIND_ROLE), 'dessin')
        p.search.setText('ultracondensed essai')
        self.assertIn(self.NAME, p.shown())
        box._picked(self.NAME)
        self.assertEqual(box.currentText(), self.NAME)                          # le texte garde ce nom
        self.assertEqual(box.add_drawing_fonts([self.NAME, self.NAME.upper()]), [])   # une fois, sans casse


if __name__ == '__main__':
    unittest.main()
