"""Round rfont6 (suite du round 1243 des polices, relecture) : cache de l'inventaire des Type 1 propre au fil qui le
fait (un fil d'aperçu qui lit une police pendant l'inventaire), .pfm lu une fois par inventaire, .pfm illisible
d'une police de symboles, règle « latin » à peu de lettres. Polices fabriquées ici seulement, dossiers temporaires,
registre simulé."""
import collections
import os
import pathlib
import struct
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont6.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.core import fonts, type1  # noqa: E402

BEFORE = 'avant : défaut relevé à la relecture du round 1243'

SQUARE = [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']
#: glyphes Type 1 : (avance hsbw, programme après hsbw)
T1_GLYPHS = {'.notdef': (500, []), 'H': (600, SQUARE), 'alpha': (650, SQUARE)}


def make_type1(path, full, psname, family='Essai Rfont6', encoding=None, glyphs=('.notdef', 'H')):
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


def encoding(**at):
    """Un codage vide, `at` : {glyphe : code}."""
    enc = ['.notdef'] * 256
    for g, code in at.items():
        enc[code] = g
    return enc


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


class Threads(Folder):
    def test_preview_thread_during_scan(self):
        pfb = make_type1(self.dir / 'APER____.pfb', full='Essai Apercu', psname='Essai-Apercu')
        main = threading.get_ident()
        entered, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)                              # un essai en échec ne laisse pas le fil attendre
        real = os.listdir

        def listdir(d):
            if threading.get_ident() != main:                # le fil d'aperçu : attend la fin de l'inventaire
                entered.set()
                go.wait(10)
            return real(d)
        got = {}

        def preview():
            try:
                got['font'] = type1.load(str(pfb))
            except Exception as ex:                          # noqa: BLE001 — ce que l'aperçu aurait rattrapé
                got['erreur'] = ex
        type1.load.cache_clear()
        self.addCleanup(type1.load.cache_clear)
        self.addCleanup(type1.listings, False)
        with mock.patch.object(type1, 'LISTDIR', listdir):
            type1.listings(True)                             # l'inventaire commence (ce fil)
            t = threading.Thread(target=preview, daemon=True)
            t.start()
            self.assertTrue(entered.wait(10))
            type1.listings(False)                            # il finit pendant que l'aperçu lit le dossier
            go.set()
            t.join(10)
            self.assertFalse(t.is_alive(), 'le fil d’aperçu n’a pas fini en 10 s')
        self.assertNotIn('erreur', got, BEFORE)
        self.assertIn(ord('H'), got['font'].cmap)
        self.assertFalse(type1.scanning())
        # une police réécrite (`clear`, depuis un autre fil) pendant l'inventaire : il relit
        pfb = make_type1(self.dir / 'TARD____.pfb', full='Essai Tard', psname='Essai-Tard')
        type1.listings(True)
        self.assertIsNone(type1.companion(pfb, '.pfm'))
        pfm = make_pfm(self.dir / 'TARD____.pfm', 'Essai Tard Windows')
        t = threading.Thread(target=type1.clear, daemon=True)  # une police réécrite, depuis un autre fil
        t.start()
        t.join(10)
        self.assertFalse(t.is_alive(), 'le fil de `clear` n’a pas fini en 10 s')
        self.assertEqual(type1.companion(pfb, '.pfm'), pfm)  # l'inventaire en cours relit
        type1.listings(False)


class Pfm(Folder):
    def test_pfm_read_once_per_scan(self):
        for i in range(4):
            make_type1(self.dir / f'UNE{i}____.pfb', full=f'Essai Une {i}', psname=f'Essai-Une{i}')
            make_pfm(self.dir / f'UNE{i}____.pfm', f'Essai Une Fois {i}', weight=700)
        fonts.font_changed()
        reads = collections.Counter()
        real = pathlib.Path.read_bytes

        def read_bytes(p):
            if p.suffix.lower() == '.pfm':
                reads[p.name] += 1
            return real(p)
        with mock.patch.object(pathlib.Path, 'read_bytes', read_bytes):
            fam = fonts.families()
        self.assertIn('essaiunefois3bold', fam)
        self.assertEqual(sorted(reads.values()), [1, 1, 1, 1], BEFORE)       # nom, face et style : une lecture

    def test_unreadable_pfm_like_none(self):
        make_type1(self.dir / 'TRONQ___.pfb', full='Essai Tronque', psname='Essai-Tronque',
                   encoding=encoding(H=0x48, alpha=0x61), glyphs=('.notdef', 'H', 'alpha'))
        (self.dir / 'TRONQ___.pfm').write_bytes(b'\0\1' + b'\0' * 40)        # .pfm tronqué : jeu illisible
        fonts.font_changed()
        self.assertIn('a', fonts.characters('Essai Tronque'), BEFORE)         # comme sans .pfm : la table


class Latin(Folder):
    def test_few_letters_not_latin(self):
        self.assertFalse(type1.standard_like(encoding(B=0x42, H=0x48, alpha=0x61)), BEFORE)   # 2 lettres, 1 symbole
        self.assertTrue(type1.standard_like(encoding(B=0x42, C=0x43, H=0x48, alpha=0x61)))     # 3 contre 1
        self.assertFalse(type1.standard_like(encoding(B=0x42, C=0x43, H=0x48, alpha=0x61, beta=0x62)))
        self.assertTrue(type1.standard_like(encoding(B=0x42, H=0x48, Euro=0x80)))              # rien d'autre
        make_type1(self.dir / 'peu.pfb', full='Essai Peu De Lettres', psname='Essai-PeuDeLettres',
                   encoding=encoding(B=0x42, H=0x48, alpha=0x61), glyphs=('.notdef', 'H', 'alpha'))
        fonts.font_changed()
        self.assertIn('a', fonts.characters('Essai Peu De Lettres'))           # police de symboles : la table


if __name__ == '__main__':
    unittest.main()
