"""Round rfont8 (suite du round 1247 des polices, relecture) : un autre fil ne prend jamais un inventaire périmé
gardé un instant ; polices.json écrit pendant un changement effacé ; trois inventaires tous changés : le dernier
rendu sans être gardé. Polices fabriquées ici seulement, dossiers temporaires, registre simulé."""
import json
import os
import pathlib
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont8.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.core import fonts  # noqa: E402

BEFORE = 'avant : défaut relevé à la relecture du round 1247'

SQUARE = [0, 0, 'rmoveto', 500, 0, 'rlineto', 0, 700, 'rlineto', -500, 0, 'rlineto', 'closepath']


def make_type1(path, full, psname, family='Essai Rfont8'):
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


class Generations(Folder):
    def test_other_thread_never_takes_stale_kept(self):
        real_scan, real_clear = fonts._scan, fonts._families_kept.cache_clear
        first, seen = [True], {}

        def scan():
            out = real_scan()
            if first[0]:                                     # pendant l'inventaire du fil A : une police ajoutée,
                first[0] = False                             # signalée quand rien n'était encore gardé
                make_type1(self.dir / 'APRES___.pfb', full='Essai Apres', psname='Essai-Apres')
                fonts._CHANGES[0] += 1
            return out

        def clear():                                         # le fil A va oublier l'inventaire périmé gardé : un
            if 'c' not in seen:                              # fil C demande les polices juste avant
                seen['c'] = None
                t = threading.Thread(target=lambda: seen.__setitem__('c', fonts.families()), daemon=True)
                t.start()
                t.join(10)
                self.assertFalse(t.is_alive(), 'le fil C n’a pas fini en 10 s')
            real_clear()
        with mock.patch.object(fonts, '_scan', scan), mock.patch.object(fonts._families_kept, 'cache_clear', clear):
            fam = fonts.families()
        self.assertIn('essaiapres', seen.get('c') or {}, BEFORE)            # C : jamais l'inventaire d'avant
        self.assertIn('essaiapres', fam)

    def test_json_written_during_change_erased(self):
        real_write, first = pathlib.Path.write_text, [True]

        def write_text(p, *a, **k):
            n = real_write(p, *a, **k)
            if first[0] and p.parent == fonts.cache_file().parent:   # police réécrite sur place pendant l'écriture
                first[0] = False                                 # (même signature des dossiers)
                make_type1(self.dir / 'AVANT___.pfb', full='Essai Renommee', psname='Essai-Renommee')
                fonts._CHANGES[0] += 1
            return n
        with mock.patch.object(pathlib.Path, 'write_text', write_text), \
                mock.patch.object(fonts, '_signature', lambda: ['dossiers inchangés']):   # réécrite sans que
            fam = fonts.families()                                                       # les dossiers bougent
        self.assertIn('essairenommee', fam, BEFORE)                          # pas relu de polices.json périmé
        data = json.loads(fonts.cache_file().read_text(encoding='utf-8'))
        self.assertIn('essairenommee', data['familles'])


if __name__ == '__main__':
    unittest.main()
