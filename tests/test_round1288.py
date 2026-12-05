"""Round « rkeys » (demande du 05/12 : « queue les raccourcis clavier peuvent etre dans le freeware; ») : le jeu de
raccourcis à la manière de TypeEdit est intégré au cœur (« typeedit_classique », « Façon TypeEdit (jeu intégré) ») —
mêmes touches que la liste d'origine, aucune commande inconnue, aucun conflit avec le jeu VectorDrive, offert dans F10
sans être le jeu d'office ; un plugin le reprend sous sa clé (alias) par `Api.add_shortcut_scheme`."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rkeys.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.ui import shortcuts as SC  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
KEY = 'typeedit_classique'
LABEL = 'Façon TypeEdit (jeu intégré)'
BEFORE = 'avant : ce jeu de touches n’existait que dans un plugin'

#: la liste d'origine (98 accélérateurs, dont 4 sans commande VectorDrive : mosaïque de fenêtres, volets)
ORIGINE = [
    ('ID_FILE_NEW', 'Ctrl+N'), ('ID_FILE_OPEN', 'Ctrl+O'), ('ID_FILE_VIEWER', 'Ctrl+Shift+O'),
    ('ID_FILE_SAVE', 'Ctrl+S'), ('ID_FILE_SAVE_AS', 'Alt+S'), ('ID_FICHIER_IMPORTER', 'Ctrl+I'),
    ('ID_FICHIER_EXPORTER', 'Shift+E'), ('ID_FILE_PRINT', 'Ctrl+P'), ('ID_FILE_OPENMODEL', 'Ctrl+M'),
    ('ID_EDIT_UNDO', 'Ctrl+Z'), ('ID_EDIT_UNDO', 'Alt+Backspace'), ('ID_EDIT_REDO', 'Ctrl+E'),
    ('ID_EDIT_CUT', 'Ctrl+X'), ('ID_EDIT_CUT', 'Shift+Del'), ('ID_EDIT_COPY', 'Ctrl+C'), ('ID_EDIT_COPY', 'Ctrl+Ins'),
    ('ID_EDIT_PASTE', 'Ctrl+V'), ('ID_EDIT_PASTE', 'Shift+Ins'), ('ID_EDITION_SUPPRIMER', 'Del'),
    ('ID_EDIT_SELECTALL', 'Ctrl+A'), ('ID_EDIT_INVERT_SELECTION', 'Ctrl+K'), ('ID_SEARCH_CMD', 'Ctrl+F'),
    ('ID_HELP', 'F1'), ('ID_EDIT_OPTIONS', 'F10'), ('ID_WINDOW_TILE_HORZ', 'Shift+F3'),
    ('ID_WINDOW_TILE_VERT', 'Shift+F4'), ('ID_NEXT_PANE', 'F6'), ('ID_PREV_PANE', 'Shift+F6'),
    ('ID_DRAW_FILTER', 'F9'), ('ID_AFFICHAGE_REDESSIN', 'F5'),
    ('ID_AFFICHAGE_VUE2DXY', 'Ctrl+1'), ('ID_AFFICHAGE_VUE2DYZ', 'Ctrl+2'), ('ID_AFFICHAGE_VUE2DZX', 'Ctrl+3'),
    ('ID_AFFICHAGE_VUE3DGRAVEUR', 'Ctrl+4'), ('ID_AFFICHAGE_VUE3DISOMETRIQUE', 'Ctrl+5'),
    ('ID_AFFICHAGE_DYNAMIC', 'Ctrl+6'), ('ID_VIEW_WIRESENS', 'Ctrl+7'), ('ID_VIEW_WIRECOLOR', 'Ctrl+8'),
    ('ID_VIEW_FILLCOLOR', 'Ctrl+9'), ('ID_VIEW_DIRECTIONARROW', 'Ctrl+T'), ('ID_GRID', 'Ctrl+G'),
    ('ID_SNAP_MOINS', 'Ctrl+H'), ('ID_SNAP_PLUS', 'Ctrl+J'),
    ('ID_ZONE_GROUP', 'Ctrl+Q'), ('ID_ZONE_UNGROUP', 'Shift+S'), ('ID_MANIPULER_ZONE_COMBINER', 'Q'),
    ('ID_MANIPULER_ZONE_ECLATER', 'S'), ('ID_COMPO_SHOWPALPOINT', 'P'), ('ID_PALETTE_VECTO', 'N'),
    ('ID_PALETTE_LOGO', 'B'), ('ID_RETOUCHE_STARTPOINT', 'O'), ('ID_RETOUCHE_ALIGNEVERTICAL', 'Alt+V'),
    ('ID_RETOUCHE_ALIGNEHORIZONTAL', 'Alt+H'), ('ID_RETOUCHE_CONGE', 'K'), ('ID_RETOUCHE_CHANFRAIN', 'Alt+K'),
    ('ID_RETOUCHE_JOINPOINT', 'Alt+C'), ('ID_RETOUCHE_UNJOINPOINT', 'Alt+D'), ('ID_PALETTE_RECTANGLE', 'R'),
    ('ID_PALETTE_RECTARR', 'Alt+R'), ('ID_PALETTE_POLYGONE', 'Alt+P'), ('ID_PALETTE_FLECHE', 'Alt+F'),
    ('ID_PALETTE_DIGIT', 'Alt+B'), ('ID_PALETTE_DIGITDROITESINGLE', 'Ctrl+L'), ('ID_PALETTE_CERCLE', 'Ctrl+R'),
    ('ID_RETOUCHE_AUTOCONNECT', 'L'), ('ID_COMPO_TRIM', 'Shift+T'), ('ID_MANIPULER_ZONE_CONVENCOURBE', 'Alt+L'),
    ('ID_MANIPULER_ZONE_ALIGNERCENTREHORIZ', 'V'), ('ID_MANIPULER_ZONE_ALIGNERCENTREVERTI', 'H'),
    ('ID_MANIPULER_ZONE_ALIGNER', 'C'), ('ID_MANIPULER_ZONE_ALIGNER_POINT', 'Alt+A'),
    ('ID_COMPO_ALIGNER_ESPACEVERTI', 'Shift+V'), ('ID_COMPO_ALIGNER_ESPACEHORIZ', 'Shift+H'),
    ('ID_PALETTE_MESUREDISTANCE2PT', 'D'), ('ID_PALETTE_MESURE_BOXING', 'E'),
    ('ID_PALETTE_MESURE_COTATION', 'Shift+C'), ('ID_PALETTE_MESURELONGCONTOUR', 'Shift+P'),
    ('ID_PALETTE_MESUREDISTANCERECT', 'Shift+D'), ('ID_PALETTE_MESUREANGLE', 'Shift+A'),
    ('ID_MANIPULER_ZONE_ROTATION', 'Shift+R'), ('ID_COMPO_MIROIRVERT', 'M'), ('ID_COMPO_MIROIRHORZ', 'Shift+M'),
    ('ID_COMPO_BOOLUNION', 'U'), ('ID_COMPO_BOOLOFFSET', 'A'), ('ID_COMPO_CURVE_SELF_INTERSECTION', 'I'),
    ('ID_REMOVE_DUPLICATE_CONTOUR_POINT', '0'), ('ID_BACKTO', 'Alt+X'), ('ID_COMPO_BOOLSUBSTRACT', 'Alt+M'),
    ('ID_COMPO_BOOLINTER', 'Alt+I'), ('ID_COMPO_BOOLXOR', 'Alt+O'), ('ID_TYPE3_MACHINING', 'Ctrl+U'),
    ('ID_COMPO_SPLITTER', 'Shift+X'), ('ID_COMPO_TEXTLIBRE', 'Alt+T'), ('ID_MANIPULER_ZONE_CENTRER', 'Alt+W'),
    ('ID_OPEN_PAL_TEXT', 'T'), ('ID_COMPO_SHOWPALSHAPE', 'Y'), ('ID_CMD_MODIFYCOMPUTE', 'Shift+Q'),
    ('ID_MACHINING_MACHINING', '1'),
]
SANS_EQUIVALENT = [('ID_WINDOW_TILE_HORZ', 'Shift+F3'), ('ID_WINDOW_TILE_VERT', 'Shift+F4'), ('ID_NEXT_PANE', 'F6'),
                   ('ID_PREV_PANE', 'Shift+F6')]


def builtin() -> list:
    return list(getattr(SC, 'BUILTIN', {}).get(KEY, []))


class Window(unittest.TestCase):
    """Une fenêtre offscreen, sans plugin chargé (le jeu du cœur seul)."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        plugins.reset()
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        cls.w.close()
        plugins.reset()


class BuiltinSet(Window):
    def test_present_and_offered_but_not_default(self):
        """Le jeu est dans le cœur, ses commandes sont toutes connues ; le jeu d'office sans plugin ne change pas."""
        self.assertIn(KEY, SC.schemes(), BEFORE)
        self.assertEqual(SC.schemes()[KEY], LABEL)
        self.assertEqual(SC.scheme_entries(KEY), builtin())
        self.assertEqual(SC.unmapped(builtin()), [], 'commande sans action dans le cœur')
        self.assertEqual(builtin(), [e for e in ORIGINE if e not in SANS_EQUIVALENT])
        self.assertEqual(SC.unmapped(ORIGINE), SANS_EQUIVALENT)           # les seules retirées : sans effet
        self.assertFalse(plugins.REGISTRY.shortcut_schemes)
        with mock.patch.object(SC, 'candidate_files', return_value=[]):
            self.assertEqual(SC.default_scheme(), 'vectordrive')
        with mock.patch.object(SC, 'candidate_files', return_value=['TeTurboKey.ini']):
            self.assertEqual(SC.default_scheme(), 'typeedit')

    def test_same_keys_as_origin(self):
        """Les touches de chaque commande : exactement celles de la liste d'origine (aux 4 sans équivalent près,
        qui ne posaient aucune touche)."""
        self.assertTrue(builtin(), BEFORE)
        d = self.w._default_shortcuts
        self.assertEqual(SC.te_mapping(builtin()), SC.te_mapping(ORIGINE))
        self.assertEqual(SC.effective(d, KEY), SC.effective(d, 'typeedit', ORIGINE))
        m = SC.effective(d, KEY)
        for act, seq in (('tool_rect', 'R'), ('redo', 'Ctrl+E'), ('select_all', 'Ctrl+A'), ('undo', 'Alt+Backspace'),
                         ('smart_dims', 'Shift+C'), ('tool_align_points', 'Alt+A')):
            self.assertIn(seq, m[act], act)

    def test_no_conflict_with_vectordrive_set(self):
        """Aucune touche à deux commandes (alias AZERTY compris) ; aucune touche fixe du plan de travail prise à une
        autre commande que la sienne dans VectorDrive."""
        self.assertTrue(builtin(), BEFORE)
        d = self.w._default_shortcuts
        m = SC.effective(d, KEY)
        self.assertEqual(SC.conflicts(m), {})
        more = SC.azerty_aliases(m)
        both = {k: list(m.get(k, [])) + more.get(k, []) for k in m}
        self.assertEqual(SC.conflicts(both), {})
        for act, seqs in SC.te_mapping(builtin()).items():
            self.assertIn(act, d, act)                                       # une action de la fenêtre
            for s in seqs:
                if SC.fixed_keys_in(s):
                    self.assertIn(SC._norm(s), [SC._norm(x) for x in d[act]], (act, s))

    def test_label_in_f10_and_applied(self):
        """F10 › Raccourcis : le jeu dans la liste, sa source dite ; choisi et retenu, ses touches sur les commandes."""
        w = self.w
        dlg = w.shortcuts_dialog(embedded=True)
        try:
            i = dlg.combo.findData(KEY)
            self.assertGreaterEqual(i, 0, BEFORE)
            self.assertEqual(dlg.combo.itemText(i), LABEL)
            dlg.combo.setCurrentIndex(i)
            self.assertEqual(dlg.scheme, KEY)
            self.assertIn('Jeu intégré à VectorDrive', dlg.source.text())
            self.assertIn(str(len(builtin())), dlg.source.text())
            self.assertEqual(dlg.mapping()['tool_rect'][0], 'R')
        finally:
            dlg.deleteLater()
        # nettoyages joués à rebours : le réglage retiré d'abord, puis les touches d'office reposées
        self.addCleanup(w._apply_shortcuts)
        self.addCleanup(w.settings.remove, 'raccourcis')
        SC.save(w.settings, KEY, None, {})
        w._apply_shortcuts()
        self.assertEqual(SC.load(w.settings)[0], KEY)
        self.assertEqual(w.A['tool_rect'].shortcuts()[0].toString(), 'R')
        self.assertEqual(w.A['redo'].shortcuts()[0].toString(), 'Ctrl+E')


class PluginAlias(unittest.TestCase):
    def api(self):
        reg = plugins.Registry()
        return reg, plugins.Api(reg, plugins.PluginInfo(module='essai_rkeys', name='Essai'))

    def test_alias_same_keys(self):
        """`add_shortcut_scheme(clé, libellé, 'typeedit_classique')` : le jeu du plugin a les touches du jeu intégré."""
        reg, api = self.api()
        api.add_shortcut_scheme('poste', 'Mon poste', KEY, default=True)
        self.assertEqual(reg.shortcut_schemes['poste'], ('Mon poste', builtin()), BEFORE)
        self.assertTrue(builtin())
        self.assertEqual(reg.default_scheme, 'poste')

    def test_unknown_builtin_refused(self):
        reg, api = self.api()
        with self.assertRaises(ValueError, msg=BEFORE):
            api.add_shortcut_scheme('poste', 'Mon poste', 'jeu_qui_n_existe_pas')
        self.assertEqual(reg.shortcut_schemes, {})
        api.add_shortcut_scheme('liste', 'Liste', [('ID_FILE_NEW', 'Ctrl+N')])   # une liste : comme avant
        self.assertEqual(reg.shortcut_schemes['liste'][1], [('ID_FILE_NEW', 'Ctrl+N')])

    def test_documented(self):
        doc = (ROOT / 'docs' / 'plugins_api.md').read_text(encoding='utf-8')
        i = doc.index('#### `api.add_shortcut_scheme(')
        section = doc[i:doc.index('#### ', i + 5)]
        self.assertIn(KEY, section, BEFORE)
        self.assertIn('alias', section)
        self.assertIn('vectordrive.ui.shortcuts.BUILTIN', section)


if __name__ == '__main__':
    unittest.main()
