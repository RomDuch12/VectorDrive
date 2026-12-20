"""Round rgeldem (demande du 15/12 : « invest debug improve en autonomy jusqu'à 18h, en ciblant les lags de certaines
fonctions qui donnent l'impression que vd ne répond pas et windows propose de kill or wait ») : démarrage et premiers
affichages. L'inventaire des polices refait (police installée pendant la séance, plugin mis à jour) ne relit que les
polices TrueType / OpenType nouvelles ou changées, au même résultat ; F10 › Performances s'ouvre sans attendre la
lecture des cartes graphiques. Polices fabriquées ici seulement, dossiers temporaires, registre simulé, PowerShell
simulé."""
import os
import pathlib
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgeldem.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from vectordrive.core import fontformats, fonts  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : chaque inventaire refait relisait toutes les polices (2 s et plus, fenêtre figée)'
BEFORE_GPU = 'avant : F10 attendait PowerShell (cartes graphiques), jusqu’à 8 s, et le relançait pendant sa lecture'
STYLES = ('Regular', 'Bold', 'Italic', 'Bold Italic')


def make_ttf(path, family, style='Regular', weight=None):
    """Une petite police TrueType (A à E, un carré), famille et style donnés."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    def square(size):
        pen = TTGlyphPen(None)
        pen.moveTo((50, 0))
        pen.lineTo((50, size))
        pen.lineTo((size, size))
        pen.lineTo((size, 0))
        pen.closePath()
        return pen.glyph()
    names = ['.notdef', 'space', 'A', 'B', 'C', 'D', 'E']
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({32: 'space', **{ord(n): n for n in names[2:]}})
    glyphs = {n: square(300 + 20 * i) for i, n in enumerate(names)}
    glyphs['space'] = TTGlyphPen(None).glyph()
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({n: (600, 50) for n in names})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({'familyName': family, 'styleName': style})
    fb.setupOS2(usWeightClass=weight or (700 if 'Bold' in style else 400), fsSelection=1 if 'Italic' in style else 0x40)
    fb.setupPost()
    fb.save(str(path))
    return path


class Opens:
    """Compte les polices TrueType ouvertes (fontTools) : les fichiers lus par l'inventaire."""

    def __init__(self):
        from fontTools.ttLib import TTFont
        self.n, self.files, real = 0, [], TTFont.__init__

        def init(ft, file=None, *a, **k):
            self.n += 1
            self.files.append(os.path.basename(str(file)))
            return real(ft, file, *a, **k)
        self.patch = mock.patch.object(TTFont, '__init__', init)

    def __enter__(self):
        self.patch.start()
        return self

    def __exit__(self, *exc):
        self.patch.stop()


class Folder(unittest.TestCase):
    """WINDIR\\Fonts fabriqué (dossier du système, 24 TrueType : 6 familles × 4 styles) ; cache d'essai ; registre
    simulé ; point de départ de `rescan` remis."""

    def setUp(self):
        win = pathlib.Path(tempfile.mkdtemp())
        self.dir = win / 'Fonts'
        self.dir.mkdir()
        for p in (mock.patch.dict(os.environ, {'VECTORDRIVE_CACHE': tempfile.mkdtemp(), 'WINDIR': str(win)}),
                  mock.patch.object(fonts, 'FONT_DIRS', [self.dir]),
                  mock.patch.object(fonts, '_SIG', None),
                  mock.patch.object(fonts, '_KNOWN', set()),
                  mock.patch.object(fonts, '_QUICK', None),
                  mock.patch.object(fonts, '_HISTORY', []),
                  mock.patch.object(fonts, 'SYSTEM_FONT_DIRS', (self.dir,)),
                  mock.patch.object(fonts, 'REGISTRY_READER', lambda: [])):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(fonts.font_changed)
        for i in range(24):
            make_ttf(self.dir / f'geldem{i:02d}.ttf', f'Essai Geldem {i // 4}', STYLES[i % 4])
        fonts.font_changed()

    def state(self) -> tuple:
        """Tout ce que l'inventaire rend et note."""
        fam = fonts.families()
        return (dict(fam), dict(fonts.NAMES), sorted(fonts.SYSTEM_KEYS), dict(fonts.PLUGIN_FONTS),
                dict(fonts.SVG_FONTS), sorted(map(tuple, fonts.UNREAD)))

    def fresh(self) -> tuple:
        """L'inventaire refait de zéro (polices.json effacé, rien de gardé) : la référence."""
        fonts.font_changed()
        with Opens() as o:
            got = self.state()
        self.assertGreaterEqual(o.n, len(list(self.dir.glob('*.ttf'))))    # tout relu
        return got


class Installed(Folder):
    def test_font_installed_during_the_session_reads_only_it(self):
        """Une police installée pendant la séance (liste des polices dépliée, retour dans la fenêtre : `rescan`) :
        seul son fichier est lu ; l'inventaire est celui d'un inventaire refait de zéro."""
        fonts.rebase()                                                      # le lancement
        make_ttf(self.dir / 'neuve.ttf', 'Essai Neuve')
        with Opens() as o:
            new = fonts.rescan()
            got = self.state()
        self.assertEqual(new, {'essaineuve': 'Essai Neuve'})
        self.assertEqual(o.files, ['neuve.ttf'], BEFORE)                    # avant : les 25 fichiers relus
        self.assertEqual(got, self.fresh())

    def test_plugin_updated_reads_no_truetype(self):
        """Un plugin mis à jour (la version de son lecteur de polices change la signature) : l'inventaire est refait
        au lancement suivant sans relire une seule TrueType, au même résultat."""
        fonts.families()
        fmt = fontformats.FontFormat(label='Essai', extensions=('.zzz',), font_name=lambda f: None,
                                     glyph=lambda *a: None, metrics=lambda *a: None, reader='essai 1')
        with mock.patch.dict(fontformats.FORMATS, {'.zzz': fmt}):
            fonts.families.cache_clear()
            with Opens() as o:
                got = self.state()
            self.assertEqual(o.n, 0, BEFORE)                                # avant : 24
            self.assertEqual(got, self.fresh())

    def test_changed_file_read_again(self):
        """Un fichier réécrit (autre taille ou autre date) est relu : son nouveau nom est vu."""
        fonts.rebase()
        p = self.dir / 'geldem00.ttf'
        make_ttf(p, 'Essai Renommee Longue')
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        make_ttf(self.dir / 'autre.ttf', 'Essai Autre')                     # le dossier change : inventaire refait
        with Opens() as o:
            fonts.rescan()
            got = self.state()
        self.assertEqual(sorted(o.files), ['autre.ttf', 'geldem00.ttf'])
        self.assertIn('essairenommeelongue', got[0])
        self.assertEqual(got, self.fresh())

    def test_unreadable_file_read_each_time(self):
        """Un fichier illisible n'est pas gardé : relu à chaque inventaire (tenu un instant par un autre programme),
        toujours au diagnostic."""
        (self.dir / 'abime.ttf').write_bytes(b'pas une police')
        fonts.families()
        self.assertIn('abime', [u[1] for u in fonts.UNREAD if u[0].endswith('abime.ttf')])
        make_ttf(self.dir / 'neuve.ttf', 'Essai Neuve')
        with Opens() as o:
            fonts.families.cache_clear()
            fonts.families()
        self.assertEqual(sorted(o.files), ['abime.ttf', 'neuve.ttf'])
        self.assertIn('abime', [u[1] for u in fonts.UNREAD if u[0].endswith('abime.ttf')])

    def test_damaged_cache_entries_read_again(self):
        """polices.json abîmé à la main (une face mal formée) : le fichier est relu, l'inventaire n'échoue pas."""
        import json
        fonts.families()
        cf = fonts.cache_file()
        data = json.loads(cf.read_text(encoding='utf-8'))
        key = next(k for k in data['fichiers'] if k.endswith('geldem01.ttf'))
        data['fichiers'][key][2]['faces'] = [['seul']]
        data['sig'] = []                                                    # signature périmée : inventaire refait
        cf.write_text(json.dumps(data), encoding='utf-8')
        fonts.families.cache_clear()
        with Opens() as o:
            got = self.state()
        self.assertEqual(o.files, ['geldem01.ttf'])
        self.assertEqual(got, self.fresh())

    def test_damaged_rank_read_again(self):
        """Le rang d'une face retouché à la main dans polices.json (["x", null]) : le fichier est relu, l'inventaire ne
        plante pas dans `_claim` (à chaque lancement sinon)."""
        import json
        fonts.families()
        cf = fonts.cache_file()
        data = json.loads(cf.read_text(encoding='utf-8'))
        key = next(k for k in data['fichiers'] if k.endswith('geldem01.ttf'))     # Bold : face avec un rang
        self.assertIsNotNone(data['fichiers'][key][2]['faces'][0][3])
        data['fichiers'][key][2]['faces'][0][3] = ['x', None]
        data['sig'] = []
        cf.write_text(json.dumps(data), encoding='utf-8')
        fonts.families.cache_clear()
        with Opens() as o:
            got = self.state()
        self.assertEqual(o.files, ['geldem01.ttf'])
        self.assertEqual(got, self.fresh())

    def test_same_size_same_date_not_read_again(self):
        """Limite (dite dans les notes) : un fichier réécrit sous le même nom avec la même taille et la même date (en
        ns) n'est pas relu quand l'inventaire est refait pour une autre police ; il garde son ancien nom. Seul, ce
        changement ne refaisait pas l'inventaire avant non plus (signature des dossiers inchangée)."""
        fonts.rebase()
        p = self.dir / 'geldem00.ttf'
        st = p.stat()
        make_ttf(p, 'Essai Geldxm 0')                                       # même longueur de nom : même taille
        self.assertEqual(p.stat().st_size, st.st_size)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertIsNone(fonts.rescan())                                   # seul : rien de refait (comme avant)
        make_ttf(self.dir / 'neuve.ttf', 'Essai Neuve')
        with Opens() as o:
            fonts.rescan()
            got = self.state()
        self.assertEqual(o.files, ['neuve.ttf'], BEFORE)
        self.assertIn('essaigeldem0', got[0])                               # l'ancien nom, gardé
        self.assertNotIn('essaigeldxm0', got[0])

    def test_deleted_font_reads_nothing(self):
        """Une police supprimée (le style droit d'une famille) : l'inventaire refait ne relit aucune autre police ; elle
        n'y est plus, sa famille passe à un autre style."""
        fonts.rebase()
        (self.dir / 'geldem12.ttf').unlink()
        with Opens() as o:
            new = fonts.rescan()
            got = self.state()
        self.assertEqual(new, {})
        self.assertEqual(o.n, 0, BEFORE)                                    # avant : les 23 restantes relues
        self.assertFalse(any(str(v[0]).endswith('geldem12.ttf') for v in got[0].values()))
        self.assertEqual(got, self.fresh())

    def test_renamed_font_reads_only_it(self):
        """Une police renommée (le style droit d'une famille) : seul son nouveau fichier est lu ; sa famille pointe sur
        lui."""
        fonts.rebase()
        (self.dir / 'geldem08.ttf').rename(self.dir / 'renommee.ttf')
        st = os.stat(self.dir)
        os.utime(self.dir, ns=(st.st_atime_ns, st.st_mtime_ns + 3_000_000_000))
        with Opens() as o:
            fonts.rescan()
            got = self.state()
        self.assertEqual(o.files, ['renommee.ttf'], BEFORE)
        self.assertTrue(any(str(v[0]).endswith('renommee.ttf') for v in got[0].values()))
        self.assertFalse(any(str(v[0]).endswith('geldem08.ttf') for v in got[0].values()))
        self.assertEqual(got, self.fresh())

    def test_collection_and_styles_as_before(self):
        """Une collection .ttc (deux polices) et les rangs des styles (famille commune au plus près du droit) : repris
        de polices.json, même inventaire que relus."""
        from fontTools.ttLib import TTCollection, TTFont
        a, b = (make_ttf(pathlib.Path(tempfile.mkdtemp()) / f'{n}.ttf', 'Essai Paire', n) for n in ('Bold', 'Italic'))
        col = TTCollection()
        col.fonts = [TTFont(str(a)), TTFont(str(b))]
        col.save(str(self.dir / 'paire.ttc'))
        before = self.fresh()
        self.assertEqual(before[0]['essaipaire'][0], str(self.dir / 'paire.ttc'))
        st = os.stat(self.dir)                                              # le dossier a changé, pas les polices :
        os.utime(self.dir, ns=(st.st_atime_ns, st.st_mtime_ns + 3_000_000_000))     # inventaire refait
        fonts.families.cache_clear()
        with Opens() as o:
            got = self.state()
        self.assertEqual(o.n, 0)
        self.assertEqual(got, before)


class Measure(Folder):
    def test_rescan_after_install_stays_short(self):
        """160 polices de plus (un dossier Fonts bien garni) : une police installée ne relit qu'elle ; le temps du
        `rescan` (fil de l'interface) n'est pas celui d'un inventaire complet."""
        for i in range(160):
            make_ttf(self.dir / f'garnie{i:03d}.ttf', f'Essai Garnie {i // 4}', STYLES[i % 4])
        fonts.font_changed()
        t0 = time.perf_counter()
        fonts.rebase()
        full = time.perf_counter() - t0
        make_ttf(self.dir / 'neuve.ttf', 'Essai Neuve')
        t0 = time.perf_counter()
        with Opens() as o:
            fonts.rescan()
        quick = time.perf_counter() - t0
        self.assertEqual(o.n, 1, BEFORE)
        self.assertLess(quick, max(0.5, full), (quick, full))               # seuil large : machine chargée


class GpuCards(unittest.TestCase):
    """F10 › Performances : les cartes graphiques lues par PowerShell (simulé ici : bloqué jusqu'au signal)."""

    def setUp(self):
        from vectordrive import gpu
        from vectordrive.ui.main_window import MainWindow
        self.gpu = gpu
        old = gpu._ADAPTERS
        self.addCleanup(lambda: setattr(gpu, '_ADAPTERS', old))
        gpu._ADAPTERS = None
        self.go = threading.Event()
        self.calls = []
        self.fail = None                                                    # erreur imprévue de la lecture

        class Done:
            stdout = 'Carte A\r\nCarte B\r\n'.encode('utf-8')

        def run(args, *a, **k):                                             # PowerShell lent (poste chargé)
            self.calls.append(args)
            self.go.wait(6)
            if self.fail is not None:
                raise self.fail
            return Done()
        p = mock.patch('subprocess.run', run)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.join)
        self.w = MainWindow()
        self.addCleanup(self.close)

    def join(self):
        self.go.set()
        for t in threading.enumerate():
            if t.name == 'cartes' and t is not threading.current_thread():
                t.join(10)

    def close(self):
        self.w.modified = False
        for t in self.w.docs:
            t.modified = False
        self.w.close()

    def label(self, dlg):
        return next(lb for lb in dlg.findChildren(QLabel) if 'cœurs logiques' in lb.text())

    def test_f10_opens_without_waiting_for_powershell(self):
        t0 = time.perf_counter()
        dlg = self.w.options_dialog(exec_dialog=False, page='Performances')
        took = time.perf_counter() - t0
        self.addCleanup(dlg.deleteLater)
        self.assertFalse(self.go.is_set())
        self.assertLess(took, 5.0, BEFORE_GPU)                              # avant : attendait PowerShell (6 s ici)
        self.assertIn('lecture en cours', self.label(dlg).text())
        end = time.perf_counter() + 3
        while not self.calls and time.perf_counter() < end:
            time.sleep(0.01)
        self.assertEqual(len(self.calls), 1)                                # une lecture, en fond
        dlg.show()
        end = time.perf_counter() + 3
        worst, last = 0.0, time.perf_counter()
        while time.perf_counter() < end:                                    # l'interface vit pendant la lecture
            app.processEvents()
            now = time.perf_counter()
            worst, last = max(worst, now - last), now
            time.sleep(0.01)
            if now > end - 2.5:
                self.go.set()                                               # PowerShell répond
            if 'Carte A' in self.label(dlg).text():
                break
        self.assertLess(worst, 1.5)
        self.assertIn('Carte A, Carte B', self.label(dlg).text())           # complété dès la lecture finie
        self.assertNotIn('lecture en cours', self.label(dlg).text())
        dlg.close()

    def test_launch_reading_not_doubled(self):
        """F10 ouvert pendant la lecture lancée au démarrage (fil « cartes ») : pas de seconde lecture."""
        t = threading.Thread(target=self.gpu.adapters, name='cartes', daemon=True)
        t.start()
        end = time.perf_counter() + 3
        while not self.calls and time.perf_counter() < end:
            time.sleep(0.01)
        dlg = self.w.options_dialog(exec_dialog=False, page='Performances')
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(len(self.calls), 1, BEFORE_GPU)                    # pas de seconde lecture de PowerShell
        self.go.set()
        t.join(5)
        end = time.perf_counter() + 3
        while 'Carte A' not in self.label(dlg).text() and time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.01)
        self.assertIn('Carte A', self.label(dlg).text())

    def wait_unknown(self, dlg):
        end = time.perf_counter() + 4
        while 'inconnues' not in self.label(dlg).text() and time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.01)
        self.assertIn('inconnues', self.label(dlg).text())
        self.assertNotIn('lecture en cours', self.label(dlg).text())
        self.assertFalse(dlg._gpu_timer.isActive())                         # le minuteur ne tourne plus

    def test_failed_reading_says_unknown(self):
        """La lecture lancée par F10 échoue sur une erreur imprévue (pas OSError) : « inconnues », minuteur arrêté —
        pas « lecture en cours… » sans fin."""
        self.fail = RuntimeError('panne imprévue')
        self.go.set()
        dlg = self.w.options_dialog(exec_dialog=False, page='Performances')                      # avant : l'erreur sortait de F10
        self.addCleanup(dlg.deleteLater)
        self.wait_unknown(dlg)

    def test_launch_reading_failed_says_unknown(self):
        """Le fil « cartes » du lancement meurt sur une erreur imprévue pendant que F10 est ouvert : même chose."""
        self.fail = RuntimeError('panne imprévue')
        hook = mock.patch.object(threading, 'excepthook', lambda *a: None)  # sa trace : pas dans la sortie des essais
        hook.start()
        self.addCleanup(hook.stop)
        t = threading.Thread(target=self.gpu.adapters, name='cartes', daemon=True)
        t.start()
        end = time.perf_counter() + 3
        while not self.calls and time.perf_counter() < end:
            time.sleep(0.01)
        dlg = self.w.options_dialog(exec_dialog=False, page='Performances')
        self.addCleanup(dlg.deleteLater)
        self.assertIn('lecture en cours', self.label(dlg).text())
        self.go.set()
        t.join(5)
        self.wait_unknown(dlg)
        self.assertEqual(len(self.calls), 1)                                # pas relancée


if __name__ == '__main__':
    unittest.main()
