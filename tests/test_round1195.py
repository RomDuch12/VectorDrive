"""Round « icônes » (demande du 28/11) : « Icones boutons : différencier celles qui sont semblables (formes ou couleurs
ou indication supp); » — aucune paire d'icônes trop semblables, aucune icône partagée par deux commandes (hors
exceptions justifiées), les variantes de la même famille que leur base."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'ricone.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
from PySide6.QtGui import QAction, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.ui import icons  # noqa: E402
from vectordrive.ui import theme as TH  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : des commandes voisines avec la même icône, et des icônes presque pareilles (zoom avant / arrière…)'
#: écart minimal entre deux icônes : la part des pixels nettement différents (couleur, plus de 0,2 sur 1), en moyenne
#: sur quatre rendus (16 et 32 px, thèmes clair et sombre). Avant : 0,018 entre zoom avant et zoom arrière, 0,04 entre
#: « tout devant » et « une marche devant » ; une variante (marque dans un coin) s'écarte de sa base de 0,1 et plus
SEUIL = 0.065
#: icônes partagées admises : icône → commandes (« onglet:x » : l'onglet de colonne du panneau x), et pourquoi
PARTAGES_ADMIS = {
    'library': {'symbols', 'library_big'},              # la même bibliothèque, en panneau ou dans sa fenêtre (1096)
    'view_2d': {'view_2d', 'view_toggle'},              # le va-et-vient 2D / 3D montre la vue où il mène (852)
    'view_3d': {'view_3d', 'view_toggle'},
    'command_search': {'command_search', 'onglet:formes'},  # l'onglet Formes garde la loupe (1190), à part du ruban
    'guide': {'guide', 'onglet:guide'},                  # F1 et l'onglet de son panneau : la même chose (1434)
    'contour_color': {'contour_color', 'onglet:couleur'},  # le panneau Couleur et « Couleur… » : la même chose
}
#: paires de dessins semblables admises : le même dessin sous deux noms pour la même chose
SEMBLABLES_ADMIS = {('assistant_ia', 'tab_assistant')}   # le bouton de l'assistant et l'onglet de son panneau


def rendu(img, bg):
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = img.width(), img.height()
    a = np.frombuffer(img.constBits(), np.uint8, count=img.bytesPerLine() * h).reshape(h, img.bytesPerLine())
    a = a[:, :w * 4].reshape(h, w, 4).astype(np.float32) / 255.0
    return (a[..., :3] * a[..., 3:4] + np.array(bg, np.float32) * (1 - a[..., 3:4])).reshape(-1, 3)


def ecarts(names):
    """Matrice des écarts entre les icônes `names` (voir `SEUIL`)."""
    tot = np.zeros((len(names), len(names)), np.float32)
    try:
        for key in ('clair', 'sombre'):
            TH.apply_theme(app, key)
            bgc = icons._palette()[2]
            bg = [int(bgc[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
            for s in (16, 32):
                m = np.stack([rendu(icons.icon(n).pixmap(s, s).toImage(), bg) for n in names])
                for i in range(len(names)):
                    tot[i] += (np.linalg.norm(m[i][None] - m, axis=2) > 0.2 * np.sqrt(3)).mean(1)
    finally:
        TH.apply_theme(app, 'clair')
    return tot / 4


class Commands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TH.apply_theme(app, 'clair')
        from vectordrive.ui.columns import TAB_ICONS
        from vectordrive.ui.main_window import MainWindow
        with mock.patch.dict(os.environ, {'VECTORDRIVE_NO_PLUGINS': '1'}):       # les commandes du cœur
            cls.w = MainWindow()
        cls.cmds = {}
        for a in cls.w.findChildren(QAction):
            k, n = a.property('vd_key'), a.property('vd_icon')
            if k and n:
                cls.cmds.setdefault(str(k), str(n))
        for dock, n in TAB_ICONS.items():
            cls.cmds['onglet:' + dock] = n

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def test_no_icon_shared_by_two_commands(self):
        used = {}
        for k, n in self.cmds.items():
            used.setdefault(n, set()).add(k)
        self.assertGreater(len(self.cmds), 600)
        shared = {n: ks for n, ks in used.items() if len(ks) > 1 and not ks <= PARTAGES_ADMIS.get(n, set())}
        self.assertEqual(shared, {}, BEFORE)
        for k in ('saveas', 'print_selection', 'undo_list', 'zoom_prev', 'zoom_sel', 'refresh', 'copy_base'):
            self.assertEqual(self.cmds[k], k)                     # leur variante, à leur nom
        self.assertEqual(self.cmds['save'], 'save')               # la commande d'origine garde la sienne
        for n in self.cmds.values():
            self.assertIn(n, icons.ICONS, n)

    def test_no_two_lookalike_icons(self):
        names = sorted(n for n in icons.ICONS if n not in icons._A_LA_VOLEE)   # celles du cœur, pas celles
        e = ecarts(names)                                  # faites à la volée (boutons IA d'un essai d'avant)
        near = [(round(float(e[i, j]), 3), names[i], names[j]) for i in range(len(names))
                for j in range(i + 1, len(names)) if e[i, j] < SEUIL and (names[i], names[j]) not in SEMBLABLES_ADMIS]
        self.assertEqual(near, [], BEFORE)
        i = names.index('zoom_in')
        self.assertGreater(e[i, names.index('zoom_out')], SEUIL)

    def test_ribbon_neighbours_differ(self):
        """Sur un même onglet du ruban : jamais deux commandes à la même icône (hors partages admis)."""
        r = self.w.ribbon
        for t in range(r.count()):
            page = r.page(t)
            if page is None:
                continue
            seen = {}
            for g in page.groups():
                for b in g.buttons():
                    a = b.defaultAction()
                    k, n = a.property('vd_key'), a.property('vd_icon')
                    if not (k and n):
                        continue
                    other = seen.setdefault(n, k)
                    if other != k:
                        self.assertLessEqual({k, other}, PARTAGES_ADMIS.get(n, set()), (r.tabText(t), n, k, other))


class Variants(unittest.TestCase):
    def setUp(self):
        TH.apply_theme(app, 'clair')

    def test_variants_keep_their_family(self):
        self.assertTrue(hasattr(icons, 'VARIANTES'), BEFORE)
        for name in ('save', 'zoom_in', 'snap_node', 'order_front', 'blend', 'shadow', 'cam', 'tab_assistant'):
            self.assertIn(name, icons.ICONS)                      # les noms d'avant, gardés
        bases = set()
        for name, spec in icons.VARIANTES.items():
            base = spec[0]
            self.assertIn(base, icons.ICONS, name)
            self.assertNotIn(base, icons.VARIANTES, name)         # une base est une icône dessinée
            self.assertIn(spec[2], icons.TEINTES + ('accent', 'ink'), name)
            self.assertIn(spec[3], ('br', 'tl', 'tr', 'bl', 'r', 'b', 'l', 't'), name)
            self.assertEqual(len(spec), 4, name)
            bases.add(base)
        # même famille : hors du coin de la marque, la variante est sa base, pixel pour pixel
        cases = {'br': (0, 0), 'tl': (34, 34), 'tr': (0, 34), 'bl': (34, 0), 'r': (0, 17), 'l': (34, 17),
                 'b': (17, 0), 't': (17, 34)}                    # 30 × 30 px loin de la marque et de sa réserve
        for name in ('saveas', 'print_selection', 'zoom_sel', 'relief_sphere', 'options_fao', 'script_3'):
            base, _g, _c, coin = icons.VARIANTES[name][:4]
            a, b = icons.icon(name).pixmap(64, 64).toImage(), icons.icon(base).pixmap(64, 64).toImage()
            x0, y0 = cases[coin]
            same = sum(1 for y in range(y0, y0 + 30) for x in range(x0, x0 + 30) if a.pixel(x, y) == b.pixel(x, y))
            self.assertEqual(same, 30 * 30, name)                 # le côté opposé : intact
            self.assertNotEqual(a, b, name)
        self.assertEqual(icons.command_icon('save', 'save'), 'save')
        self.assertEqual(icons.command_icon('saveas', 'save'), 'saveas')
        self.assertEqual(icons.command_icon('commande_inconnue', 'open'), 'open')
        self.assertIsNone(icons.command_icon('saveas', None))      # une commande sans icône reste sans icône

    def test_marks_readable_at_16_px_light_and_dark(self):
        """La marque se voit à 16 px : sa puce de couleur couvre au moins 10 % de l'icône dans les deux thèmes."""
        self.assertTrue(hasattr(icons, 'VARIANTES'), BEFORE)
        for key in ('clair', 'sombre'):
            TH.apply_theme(app, key)
            bgc = icons._palette()[2]
            bg = [int(bgc[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
        try:
            for key in ('clair', 'sombre'):
                TH.apply_theme(app, key)
                bgc = icons._palette()[2]
                bg = [int(bgc[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
                for name in ('saveas', 'undo_list', 'refresh', 'typeart_mode_ajouter', 'cam_new_percage', 'recent_2'):
                    a = rendu(icons.icon(name).pixmap(16, 16).toImage(), bg)
                    b = rendu(icons.icon(icons.VARIANTES[name][0]).pixmap(16, 16).toImage(), bg)
                    self.assertGreater((np.linalg.norm(a - b, axis=1) > 0.2 * np.sqrt(3)).mean(), 0.1, (key, name))
        finally:
            TH.apply_theme(app, 'clair')

    def test_signs_keep_their_colour(self):
        """+ et ✓ en vert (ajout), − et × en rouge (retrait) : seul le coin change d'une variante à l'autre."""
        self.assertTrue(hasattr(icons, 'VARIANTES'), BEFORE)
        for name, spec in icons.VARIANTES.items():
            want = {'+': 'green', 'ok': 'green', '-': 'red', 'x': 'red'}.get(spec[1])
            if want:
                self.assertEqual(spec[2], want, name)
        self.assertNotEqual(icons.VARIANTES['theme_editor'][1:4], icons.VARIANTES['options_apparence'][1:4])
        for base in {v[0] for v in icons.VARIANTES.values()}:        # deux variantes d'une base : jamais la même
            seen = set()                                            # couleur (le rouge comme l'accent) à la même
            for name, v in icons.VARIANTES.items():                 # place, ni la même marque
                if v[0] == base:
                    for k in (({'red': 'accent'}.get(v[2], v[2]), v[3], 'couleur'), (v[1], v[3])):
                        self.assertNotIn(k, seen, (base, name))
                        seen.add(k)


PLUGIN = '''
PLUGIN = {'nom': 'Essai icônes', 'version': '0.1', 'api': 1, 'licence': 'MIT'}


def register(api):
    api.add_action('essai_dossiers', 'Dossiers essai', lambda win: None, tab='Fichier', group='Document',
                   icon='open')
    api.add_action('essai_datron', 'Datron essai', lambda win: None, icon='cam')
    api.add_action('essai_relief', 'Relief essai', lambda win: None, icon='saveas')
    for key, label in (('essai_m1', 'Alpha'), ('essai_m2', 'Alpine'), ('essai_m3', 'Beta')):
        api.add_machine(key, label, kind='fraiseuse', posts=('essai*',))
'''


class PluginCommands(unittest.TestCase):
    """Les commandes d'un plugin et les boutons des machines (tous sur l'icône du post-processeur) : une variante faite
    à la volée quand leur icône est déjà celle d'une autre commande."""

    def test_plugin_and_machine_commands_get_their_own_icon(self):
        import pathlib
        from vectordrive import plugins
        from vectordrive.ui.main_window import MainWindow
        tmp = pathlib.Path(tempfile.mkdtemp())
        (tmp / 'essai_icones').mkdir()
        (tmp / 'essai_icones' / '__init__.py').write_text(PLUGIN, encoding='utf-8')
        plugins.reset()
        self.addCleanup(plugins.reset)
        with mock.patch.dict(os.environ, {}):
            os.environ.pop(plugins.ENV_OFF, None)
            errors = {i.name: i.error for i in plugins.load([tmp], force=True)}
            self.assertEqual(errors, {'Essai icônes': ''})                    # chargé, sans erreur
            w = MainWindow()
        try:
            cmds = {}
            for a in w.findChildren(QAction):
                k, n = a.property('vd_key'), a.property('vd_icon')
                if k and n:
                    cmds.setdefault(str(k), str(n))
            for k in ('essai_dossiers', 'essai_datron', 'essai_relief', 'machine_essai_m1', 'machine_essai_m2',
                      'machine_essai_m3'):
                self.assertIn(k, cmds)
            used = {}
            for k, n in cmds.items():
                used.setdefault(n, set()).add(k)
            shared = {n: ks for n, ks in used.items() if len(ks) > 1 and not ks <= PARTAGES_ADMIS.get(n, set())}
            self.assertEqual(shared, {}, 'avant : les commandes du plugin et les machines gardaient l’icône prise')
            self.assertEqual(cmds['open'], 'open')                              # celle du cœur, inchangée
            self.assertEqual(cmds['essai_dossiers'], 'essai_dossiers')          # le dossier et sa marque
            spec = icons._A_LA_VOLEE['essai_dossiers']
            self.assertEqual(spec[:2], ('open', 'D'))
            self.assertEqual(icons._A_LA_VOLEE['essai_relief'][0], 'save')       # une variante demandée : sa base
            marks = {icons._A_LA_VOLEE['machine_essai_m%d' % i][1:] for i in (1, 2, 3)}
            self.assertEqual(len(marks), 3)                                     # trois machines, trois marques
            names = sorted({cmds[k] for k in ('open', 'essai_dossiers', 'cam_panel', 'essai_datron', 'cam_post',
                                              'machine_essai_m1', 'machine_essai_m2', 'machine_essai_m3')})
            e = ecarts(names)
            for i in range(len(names)):
                for j in range(i + 1, len(names)):
                    self.assertGreater(e[i, j], SEUIL, (names[i], names[j]))
        finally:
            w.modified = False
            w.close()
            w.deleteLater()
            app.processEvents()


if __name__ == '__main__':
    unittest.main()
