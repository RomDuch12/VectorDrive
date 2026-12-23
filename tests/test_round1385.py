"""Round « rf10 » (15/12) : F10 en grille — pages en boutons à icône, réglages en cartes sur plusieurs colonnes, fenêtre
grande, plein écran et taille gardée, pages bâties à la demande — et un onglet de réglages par plugin, avec son
interrupteur et les réglages qu'il déclare par `Api.add_options_page`."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rf10.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QFont, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive import plugins as PL  # noqa: E402
from vectordrive.ui import options as O  # noqa: E402

#: les réglages de F10 avant le round, par page : aucun ne doit se perdre (un réglage ajouté depuis n'y est pas)
BEFORE = {
    'Général': (
        'options/langue', 'options/annulations', 'options/annulations_liste', 'options/autosave_min',
        'fichiers/max_recents', 'options/session', 'options/garder_onglets', 'options/ouvrir_dernier',
        'options/decimales', 'vue3d/faces2d_par_face',
    ),
    'Apparence': (
        'vue/theme', 'vue/theme_clair', 'vue/theme_sombre', 'vue/accent', 'vue/police_ui_perso', 'vue/police_ui',
        'vue/taille_police_ui', 'vue/densite', 'vue/arrondi', 'vue/ruban_icones', 'vue/ruban_libelles',
        'vue/legendes', 'vue/ruban_reduit', 'vue/ruban_mode_point', 'vue/disposition', 'vue/c_fond', 'vue/c_page',
        'vue/c_plaque', 'vue/c_grille', 'vue/c_selection', 'vue/c_apercu', 'vue/c_accrochage',
    ),
    'Dessin': (
        'options/proportions', 'meme_taille/proportions', 'options/deplacement', 'options/ecart_pas',
        'options/delai_deplacement', 'options/grille', 'options/tolerance', 'options/surbrillance',
        'options/accrochage', 'accrochage/retenir', 'texte/police', 'texte/hauteur', 'polices/propositions',
        'options/cote_texte', 'marqueur/taille', 'plaque/largeur', 'plaque/hauteur', 'plaque/epaisseur',
        'plaque/rayon', 'plaque/origine', 'proprietes/outil', 'proprietes/plein', 'proprietes/calque',
        'proprietes/texte', 'axe/debord', 'axe/tirets', 'axe/echelle', 'dessin/points_minimaux',
        'dessin/points_tolerance',
    ),
    'Affichage': (
        'vue/regles', 'vue/grille_visible', 'vue/sens', 'vue/fleches_sens', 'vue/remplissage', 'vue/onglets_calques',
        'vue/panneau_fao', 'vue/zoom_pas', 'vue/poignees',
    ),
    'Fichiers': (
        'import/raccord_dxf', 'raccord/tolerance', 'import/couleurs', 'import/articles', 'export/dxf_noir',
        'export/dxf_courbes', 'polices/dossiers', 'symboles/dossiers_extra', 'symboles/poser_au_clic',
        'fichiers/format_enregistrement', 'vnd/compagnon', 'ouvrir/navigateur', 'ouvrir/police_absente',
        'navigateur/caches', 'navigateur/vue', 'navigateur/tri', 'navigateur/taille', 'vnd/copie_bak',
        'vnd/textes_vivants', 'vnd/premier_plan_montre', 'symboles/textes_vivants', 'symboles/couleurs',
        'symboles/format', 'image/dpi', 'import/convertisseur_cao', 'texte/langue_orthographe', 'import/inkscape',
        'import/oda', 'import/solidcraft', 'export/dwg_version',
    ),
    'Dossiers de travail': (
        'dossiers_travail/ouvrir', 'dossiers_travail/enregistrer', 'dossiers_travail/importer',
        'dossiers_travail/exporter', 'dossiers_travail/programmes', 'dossiers_travail/bat', 'dossiers_travail/image',
        'dossiers_travail/modele3d', 'dossiers_travail/stl', 'dossiers_travail/police', 'dossiers_travail/iso',
        'dossiers_travail/parametres', 'dossiers_travail/import_outils', 'dossiers_travail/autres',
    ),
    'FAO': (
        'fao/post', 'fao/opacite', 'fao/bibliotheque', 'fao/machines', 'fao/outils_sans_numero', 'fao/z_degagement',
        'fao/z_surface', 'fao/z_approche', 'fao/depart', 'fao/rampe', 'fao/gravure3d_flancs', 'fao/gravure3d_fond',
        'fao/outil_propose', 'fao/rapides', 'fao/rapides_bloquer', 'fao/rapides_seuil', 'fao/formes_parcours',
        'fao/panneaux_onglet', 'fao/programme_texte_colonne', 'fao/simulation_pas', 'fao/vitesse_rapide',
        'fao/acceleration', 'fao/changement_outil', 'fao/reglages_libelles', 'fao/liens_marge', 'fao/liens_partout',
        'fao/outils_inconnus', 'fao/chemins_programmes',
    ),
    'BAT': (
        'bat/page', 'bat/orientation', 'bat/scale_mode', 'bat/scale', 'bat/title_block', 'bat/dims', 'bat/legend',
        'bat/enlarge_below', 'bat/enlarge', 'bat/margin', 'bat/author', 'bat/company', 'bat/logo', 'bat/clients',
        'bat/mail_suivi', 'bat/mail_dossier', 'bat/mailcraft_cli', 'bat/mailcraft_port', 'bat/thunderbird',
        'bat/outlook', 'bat/outlook_mode', 'bat/mail_journal', 'bat/mono', 'bat/fill_mode', 'bat/title_color',
        'bat/theme_all', 'bat/decimals', 'bat/keep_zeros', 'bat/show_bruts',
    ),
    'Impression': (
        'impression/quoi', 'impression/format', 'impression/orientation', 'impression/echelle', 'impression/reduire',
        'impression/mosaique', 'impression/position', 'impression/marge', 'impression/plaque', 'impression/couleurs',
        'impression/selection', 'impression/apercu',
    ),
    'Mises à jour': (
        'maj/source', 'maj/auto', 'maj/dossier_source', 'maj/dossier_vd', 'maj/raccourcis',
    ),
    'Plugins': (
        'plugins/dossiers',
    ),
    'Performances': (
        'perf/fils', 'perf/processus', 'perf/priorite_basse', 'affichage/gpu', 'perf/cache_vignettes',
        'perf/cache_simulations', 'perf/sonde_gels', 'vue3d/anticrenelage', 'vue3d/souris',
    ),
    'Assistant': (
        'assistant/mode', 'assistant/valider', 'assistant/fournisseur', 'assistant/modele_anthropic',
        'assistant/modele_openai', 'assistant/modele_mistral', 'assistant/adresse_mistral', 'assistant/modele_local',
        'assistant/adresse_local', 'assistant/contexte_local', 'assistant/demarrage_local', 'assistant/tours_max',
        'assistant/budget_demande', 'assistant/delai_demande', 'assistant/resultat_max', 'assistant/historique_max',
        'assistant/avertir_jetons', 'assistant/cadrer', 'assistant/outils_selon_demande',
        'assistant/conversations_document', 'assistant/devise', 'assistant/plafond_session',
        'assistant/outils_memoire', 'assistant/outils_scripts', 'assistant/outils_fao', 'assistant/outils_copies',
        'assistant/outils_step', 'assistant/outils_dossiers', 'assistant/outils_commandes',
        'assistant/dossier_copies', 'assistant/dossier_modeles', 'assistant/taille_texte', 'assistant/couleur_vous',
        'assistant/couleur_assistant', 'assistant/couleur_valeurs', 'assistant/couleur_outils',
        'assistant/valeurs_couleur', 'assistant/montrer_outils',
    ),
    'Raccourcis': (

    ),
}


def settings():
    return QSettings(os.path.join(tempfile.mkdtemp(), 'o.ini'), QSettings.Format.IniFormat)


class Box(unittest.TestCase):
    """Une fenêtre d'options sans l'application, et un registre de plugins à soi."""

    def setUp(self):
        self.reg = PL.Registry()
        p = mock.patch.object(PL, 'REGISTRY', self.reg)
        p.start()
        self.addCleanup(p.stop)
        self.s = settings()

    def open(self, page=None, parent=None):
        d = O.OptionsDialog(self.s, parent, page=page)
        self.addCleanup(lambda: shiboken6.isValid(d) and d.deleteLater())
        return d

    def plugin(self, module, **kw):
        info = PL.PluginInfo(module=module, name=kw.pop('name', module.title()), version='1.2', licence='MIT', **kw)
        self.reg.plugins.append(info)
        return PL.Api(self.reg, info)

    @staticmethod
    def texts(w):
        return ' | '.join(x.text() for x in w.findChildren(QLabel))


class Nothing(Box):

    def test_every_setting_is_still_there_once(self):
        now = {t: [o.key for o in opts] for t, opts in O.SPEC}
        for page, keys in BEFORE.items():
            self.assertEqual([k for k in keys if k not in now[page]], [], page)
        d = self.open()
        d.build_all()
        self.assertEqual(sorted(d.widgets), sorted(k for keys in now.values() for k in keys))
        for i, (title, opts) in enumerate(O.SPEC):
            page = d.tabs.widget(i).widget()
            in_cards = [k for c in page.cards for k in c.keys]
            self.assertEqual(sorted(in_cards), sorted(o.key for o in opts), title)
            for o in opts:
                w = d.widgets[o.key]
                self.assertTrue(page.isAncestorOf(w), o.key)
                if o.tip:
                    self.assertTrue(w.toolTip(), o.key)

    def test_the_cards_name_only_real_settings_and_icons(self):
        from vectordrive.ui import option_icons as OI
        from vectordrive.ui.icons import ICONS
        from vectordrive.ui.option_cards import CARDS
        for page, cards in CARDS.items():
            keys = {o.key for o in dict(O.SPEC)[page]}
            for title, icon, names in cards:
                self.assertIn(icon, ICONS, title)
                self.assertLessEqual(set(names) - {'bat/after_pdf'}, keys, title)      # (livrée par un autre round)
        for key, pics in OI.CHOICE_ICONS.items():
            self.assertLessEqual(set(pics), {v for v, _l in O.BY_KEY[key].choices}, key)
            self.assertLessEqual(set(pics.values()), set(ICONS))

    def test_a_setting_unknown_to_the_cards_joins_its_neighbour(self):
        from vectordrive.ui.option_cards import cards_of
        keys = [o.key for o in dict(O.SPEC)['BAT']]
        keys.insert(keys.index('bat/margin') + 1, 'bat/neuf')
        cards = cards_of('BAT', keys)
        self.assertEqual(sorted(k for _t, _i, row in cards for k in row), sorted(keys))
        row = next(row for _t, _i, row in cards if 'bat/neuf' in row)
        self.assertEqual(row[row.index('bat/neuf') - 1], 'bat/margin')
        self.assertEqual(cards_of('Page inconnue', ['a/b']), [('', '', ['a/b'])])

    def test_ok_writes_every_value_unchanged(self):
        d = self.open()
        before = {o.key: O.value(self.s, o.key) for o in O.BY_KEY.values()
                  if o.kind not in ('workdir', 'font')}          # (polices du poste : absentes en offscreen)
        d.accept()
        for k, v in before.items():
            self.assertEqual(O.value(self.s, k), v, k)
            self.assertTrue(self.s.contains(k), k)

    def test_values_go_through_ok_and_not_through_cancel(self):
        d = self.open()
        d.widgets['options/session'].setChecked(False)
        w = d.widgets['bat/orientation']
        w.setCurrentIndex(w.findData(O.BY_KEY['bat/orientation'].choices[1][0]))
        d.widgets['options/annulations'].setValue(77)
        d.reject()
        self.assertEqual(O.value(self.s, 'options/annulations'), 200)
        d.accept()
        self.assertIs(O.value(self.s, 'options/session'), False)
        self.assertEqual(O.value(self.s, 'bat/orientation'), O.BY_KEY['bat/orientation'].choices[1][0])
        self.assertEqual(O.value(self.s, 'options/annulations'), 77)

    def test_restore_defaults_reaches_the_pages_not_shown(self):
        self.s.setValue('bat/margin', 33.0)
        self.s.setValue('options/session', False)
        d = self.open('FAO')
        d.restore_defaults()
        self.assertEqual(d.read('bat/margin'), O.BY_KEY['bat/margin'].default)
        self.assertTrue(d.read('options/session'))


class Pages(Box):

    def test_a_page_is_built_when_it_is_needed(self):
        d = self.open()
        self.assertIsNotNone(d.tabs.widget(0).widget())
        titles = [t for t, _o in O.SPEC]
        fao, bat = titles.index('FAO'), titles.index('BAT')
        self.assertIsNone(d.tabs.widget(fao).widget())
        self.assertIn('fao/rampe', d.widgets)
        self.assertIsNone(d.tabs.widget(fao).widget())
        self.assertTrue(d.show_page('FAO'))
        self.assertIsNotNone(d.tabs.widget(fao).widget())
        self.assertTrue(d.nav.tiles[fao].isChecked())
        self.assertIsNotNone(d.widgets.get('bat/margin'))        # lire un champ bâtit sa page
        self.assertIsNotNone(d.tabs.widget(bat).widget())
        with self.assertRaises(KeyError):
            d.widgets['rien/du_tout']
        self.assertIsNone(d.widgets.get('rien/du_tout'))
        self.assertIsNotNone(d.plugin_status)                    # ce que la page pose sur la fenêtre aussi
        with self.assertRaises(AttributeError):
            d.n_existe_pas

    def test_the_tiles_choose_the_pages(self):
        d = self.open()
        self.assertEqual(len(d.nav.tiles), d.tabs.count())
        self.assertTrue(d.tabs.tabBar().isHidden())
        for i, t in enumerate(d.nav.tiles):
            self.assertFalse(t.icon().isNull())
            t.click()
            self.assertEqual(d.tabs.currentIndex(), i)
        self.assertFalse(d.show_page('plugin:inconnu'))

    def test_search_sees_all_pages_and_hides_empty_cards(self):
        d = self.open()
        self.assertGreater(d.filter_options('Mailcraft'), 0)
        bat = [t for t, _o in O.SPEC].index('BAT')
        self.assertEqual(d.tabs.currentIndex(), bat)
        self.assertFalse(d.nav.tiles[0].isEnabled())
        page = d.tabs.widget(bat).widget()
        hidden = [c for c in page.cards if c.isHidden()]
        self.assertTrue(hidden and len(hidden) < len(page.cards))
        d.filter_options('')
        self.assertFalse([c for c in page.cards if c.isHidden()])
        self.assertTrue(all(t.isEnabled() for t in d.nav.tiles))

    def test_a_label_above_its_field_hides_with_it(self):
        d = self.open()
        d.build_all()
        above = [(c.form, w, lab) for i in range(len(O.SPEC)) for c in d.tabs.widget(i).widget().cards
                 for w, lab in c.form.above.items()]
        self.assertTrue(above)
        d.filter_options('zzzz introuvable')
        for form, w, lab in above:
            self.assertFalse(form.isRowVisible(w))
            self.assertFalse(form.isRowVisible(lab))

    def test_a_row_added_by_a_plugin_keeps_its_card(self):
        d = self.open()                                  # (comme le font les plugins d'avant `add_options_page`)
        form = d.plugin_status.parentWidget().layout()
        mine = QLabel('à moi')
        form.addRow(mine)
        tab = [t for t, _o in O.SPEC].index('Plugins')
        d._rows.append((tab, form, mine, 'ligne venue d ailleurs'))
        self.assertEqual(d.filter_options('venue d ailleurs'), 1)
        self.assertEqual(d.tabs.currentIndex(), tab)
        self.assertTrue(mine.isVisibleTo(d.tabs.widget(tab)))

    def test_the_beginner_mode_hides_the_advanced_settings(self):
        d = self.open('Assistant')
        w = d.widgets['assistant/mode']
        key = next(iter(O.ASSISTANT_ADVANCED))
        field = d.widgets[key]
        form = next(f for _t, f, x, _h in d._rows if x is field)
        w.setCurrentIndex(w.findData('debutant'))
        self.assertFalse(form.isRowVisible(field))
        w.setCurrentIndex(w.findData('avance'))
        self.assertTrue(form.isRowVisible(field))

    def test_more_columns_on_a_wider_screen_and_nothing_cut_at_1366(self):
        font = app.font()                                # (celle de l'offscreen est deux fois trop large)
        self.addCleanup(app.setFont, font)
        app.setFont(QFont(font.family(), 5))
        d = self.open('Fichiers')
        d.setWindowState(Qt.WindowState.WindowNoState)
        d.show()
        seen = []
        for w, h in ((1366, 728), (1920, 1040)):
            d.resize(w, h)
            for i in range(len(O.SPEC)):
                d.tabs.setCurrentIndex(i)
                for _ in range(3):
                    app.processEvents()
                sc = d.tabs.currentWidget()
                self.assertEqual(sc.horizontalScrollBar().maximum(), 0, (w, O.SPEC[i][0]))
                cards = [c.geometry() for c in sc.widget().cards if not c.isHidden()]
                for a, g in enumerate(cards):
                    self.assertFalse([x for x in cards[a + 1:] if g.intersects(x)], O.SPEC[i][0])
            d.show_page('Fichiers')
            app.processEvents()
            seen.append(d.tabs.currentWidget().widget().area.columns)
        d.reject()
        self.assertEqual(seen, [2, 3])


class Window(Box):

    def test_big_at_first_then_as_it_was_left(self):
        d = self.open()
        self.assertTrue(d.isMaximized())
        d.show()
        d.setWindowState(Qt.WindowState.WindowNoState)
        d.resize(700, 500)
        app.processEvents()
        size = d.size()
        d.reject()
        e = self.open()
        self.assertFalse(e.isMaximized())
        e.show()
        app.processEvents()                              # (sa largeur au moins, d'après ses boutons : 1434)
        self.assertEqual(e.size(), size)
        self.assertTrue(e.toggle_full_screen())
        e.reject()
        f = self.open()
        self.assertTrue(f.isFullScreen())
        self.assertTrue(f.full_button.isChecked())
        self.assertFalse(f.toggle_full_screen())
        self.assertFalse(f.isFullScreen())

    def test_an_unreadable_state_gives_the_usual_size(self):
        for raw in ('', 'n’importe quoi', '[]', '3', '{"version": 9, "etat": "normale"}',
                    '{"version": 1, "etat": "ailleurs"}', '{"version": 1}', '[' * 200000,
                    '{"version": 1, "etat": "max", "taille": [Infinity, 5]}'):
            self.assertEqual(O.window_state(raw), {}, raw)
            self.s.setValue(O.OptionsDialog.KEY_WINDOW, raw)
            self.assertTrue(self.open().isMaximized(), raw)
        self.assertEqual(O.window_state(json.dumps({'version': 1, 'etat': 'max', 'taille': [5, 5]})),
                         {'etat': 'max', 'taille': None})

    def test_never_bigger_than_the_screen(self):
        self.s.setValue(O.OptionsDialog.KEY_WINDOW, json.dumps(
            {'version': 1, 'etat': 'normale', 'taille': [9000, 9000]}))
        d = self.open()
        area = d.screen().availableGeometry()
        self.assertLess(d.width(), area.width())
        self.assertLess(d.height(), area.height())


class Review(Box):
    """Les corrections de la relecture du 16/12."""

    def show(self, page=None):
        d = self.open(page)
        d.setWindowState(Qt.WindowState.WindowNoState)
        d.resize(1366, 728)
        d.show()
        d.activateWindow()
        QTest.qWaitForWindowActive(d, 2000)
        self.addCleanup(lambda: shiboken6.isValid(d) and d.hide())
        return d

    @staticmethod
    def wait(done, ms=5000):
        while ms > 0 and not done():
            QTest.qWait(20)
            ms -= 20

    def test_tab_goes_through_the_page(self):
        d = self.show('FAO')
        d._idle.stop()
        d.nav.tiles[-1].setFocus()
        seen = []
        for _ in range(8):
            QTest.keyClick(app.focusWidget() or d, Qt.Key.Key_Tab)
            seen.append(app.focusWidget())
        self.assertEqual(len({id(w) for w in seen}), 8)          # avant : toujours le même bouton de page
        self.assertTrue([w for w in seen if d.tabs.isAncestorOf(w)])

    def test_no_small_window_appears_and_the_keyboard_stays(self):
        seen = []

        class Spy(QObject):
            def eventFilter(self, o, ev):                # noqa: N802
                if ev.type() == QEvent.Type.Show and isinstance(o, QWidget) and o.isWindow():
                    seen.append(type(o).__name__)
                return False
        spy = Spy()
        app.installEventFilter(spy)
        self.addCleanup(app.removeEventFilter, spy)
        self.plugin('demo_a').add_options_page('Une', ({'key': 'demo_a/c', 'label': 'C', 'kind': 'color'},))
        d = self.show()
        d.search.setFocus()
        d.build_all()
        app.processEvents()
        self.assertEqual(seen, ['OptionsDialog'])                # avant : douze QToolButton « × »
        self.assertIs(app.focusWidget(), d.search)

    def test_the_colors_follow_the_theme_while_open(self):
        from vectordrive.ui import theme
        palette, current = app.palette(), theme._current
        self.addCleanup(app.setPalette, palette)
        self.addCleanup(setattr, theme, '_current', current)
        theme.apply_light(app)
        d = self.show()
        before, icon = d.styleSheet(), d.nav.tiles[1].icon().cacheKey()
        theme.apply_dark(app)
        self.wait(lambda: d.styleSheet() != before)
        self.assertNotEqual(d.styleSheet(), before)
        self.assertNotEqual(d.nav.tiles[1].icon().cacheKey(), icon)
        from vectordrive.ui.option_cards import sheet
        self.assertEqual(d.styleSheet(), sheet())
        theme.apply_light(app)
        self.wait(lambda: d.styleSheet() == before)
        self.assertEqual(d.styleSheet(), before)

    def test_a_click_beside_the_switch_does_nothing(self):
        self.plugin('demo_a')
        d = self.show('plugin:demo_a')
        sw = d.tabs.currentWidget().widget().findChild(QCheckBox, 'pluginSwitch')
        self.assertGreater(sw.width(), 300)
        y = sw.height() // 2
        left = Qt.MouseButton.LeftButton
        QTest.mouseClick(sw, left, pos=QPoint(sw.width() - 10, y))
        self.assertTrue(sw.isChecked())                          # avant : le plugin était coupé
        QTest.mouseClick(sw, left, pos=QPoint(sw.track.width() + sw.SPACE + 6, y))
        self.assertFalse(sw.isChecked())                         # le texte répond
        QTest.mouseClick(sw, left, pos=QPoint(10, y))
        self.assertTrue(sw.isChecked())                          # l'interrupteur aussi

    def test_choices_of_any_type_survive_a_restart(self):
        choices = {'entier': ((1, 'Un'), (2, 'Deux'), (10, 'Dix')), 'reel': ((0.5, 'Demi'), (2.0, 'Deux')),
                   'vrai': ((True, 'Oui'), (False, 'Non')), 'rien': ((None, 'Aucun'), (3, 'Trois')),
                   'liste': tuple((i, f'Valeur numéro {i}') for i in range(9))}
        api = self.plugin('demo_a')
        seen = []
        api.add_options_page('Choix', tuple(
            {'key': 'demo_a/' + k, 'label': k, 'kind': 'choice', 'choices': c, 'default': c[0][0]}
            for k, c in choices.items()), changed=lambda win, v: seen.append(v))
        for k, c in choices.items():
            for kept, _label in reversed(c):
                key, last = 'demo_a/' + k, kept
                self.s.setValue(key, '' if kept is None else kept)
                self.s.sync()                                    # le démarrage suivant : le fichier relu, en texte
                self.s = QSettings(self.s.fileName(), QSettings.Format.IniFormat)
                got = O.value(self.s, key)
                self.assertEqual((got, type(got)), (last, type(last)), key)
                d = self.open('plugin:demo_a')
                self.assertEqual(d.read(key), last)
                d.accept()
                self.assertEqual(O.value(self.s, key), last)
        self.assertEqual(seen, [])                               # rien de changé : rien n'est dit changé
        d = self.open('plugin:demo_a')
        w = d.plugin_fields['demo_a/entier'][1]
        w.setCurrentIndex(2)
        d.accept()
        self.assertEqual((seen, O.value(self.s, 'demo_a/entier')), ([{'demo_a/entier': 10}], 10))
        self.s.setValue('demo_a/entier', 'illisible')
        self.assertEqual(O.value(self.s, 'demo_a/entier'), 1)
        with self.assertRaises(ValueError):                      # 2 et « 2 » : la même chose une fois écrits
            O.plugin_opt({'key': 'demo_a/z', 'label': 'Z', 'kind': 'choice', 'choices': ((2, 'a'), ('2', 'b'))})

    def test_text_and_font_options_of_a_plugin(self):
        api = self.plugin('demo_a')
        api.add_options_page('Divers', (
            {'key': 'demo_a/t', 'label': 'T', 'kind': 'text', 'default': 12},
            {'key': 'demo_a/d', 'label': 'D', 'kind': 'folder', 'default': 7},
            {'key': 'demo_a/p', 'label': 'P', 'kind': 'font'},
            {'key': 'demo_a/i', 'label': 'I', 'kind': 'int', 'default': 'abc'}))
        d = self.open('plugin:demo_a')
        self.assertEqual(sorted(d.plugin_fields), ['demo_a/d', 'demo_a/p', 'demo_a/t'])   # le dernier est dit, en rouge
        self.assertEqual([d.read('demo_a/' + k) for k in 'tdp'], ['12', '7', ''])
        d.plugin_fields['demo_a/t'][1].setText('x')
        d.restore_defaults()                                     # avant : TypeError
        self.assertEqual([d.read('demo_a/' + k) for k in 'tdp'], ['12', '7', ''])
        d.accept()
        self.assertFalse([k for k in self.s.allKeys() if k.startswith('demo_a/')])        # rien touché : rien d'écrit

    def test_a_widget_destroyed_by_its_plugin(self):
        mine = []

        def build(win, s):
            mine.append(QLabel('éphémère'))
            return mine[-1]
        api = self.plugin('demo_a')
        api.add_options_page('Une', ({'key': 'demo_a/x', 'label': 'Réglage', 'kind': 'int', 'default': 3},), build=build)
        d = self.open('plugin:demo_a')
        shiboken6.delete(mine[0])
        self.assertEqual(d.filter_options('reglage demo'), 0)    # avant : RuntimeError
        d.filter_options('')
        shiboken6.delete(d.plugin_fields['demo_a/x'][1])
        d.filter_options('fils')
        d.restore_defaults()
        d.accept()
        self.assertEqual(d.result(), 1)

    def test_a_long_plugin_name_is_read_in_full(self):
        from PySide6.QtGui import QFontMetrics
        from vectordrive.ui.option_cards import tile_text
        font = app.font()
        self.addCleanup(app.setFont, font)
        app.setFont(QFont(font.family(), 5))
        fm = QFontMetrics(app.font())
        for name in ('Plugin de la machine à graver', 'ConnecteurMachineAutomatique', 'machine-automatique-numero-deux'):
            said = tile_text(name, fm, fm.horizontalAdvance('n' * 13))
            self.assertNotIn('…', said)
            self.assertLessEqual(said.count('\n'), 2)
            self.assertEqual(said.replace('\n', '').replace(' ', ''), name.replace(' ', ''))
        self.plugin('demo_a', name='ConnecteurDeMachineAutomatiqueNumeroDeuxDeLAtelier')
        d = self.show('plugin:demo_a')
        self.assertEqual(d.tabs.currentWidget().horizontalScrollBar().maximum(), 0)
        self.assertIn('ConnecteurDeMachine', d.nav.tiles[-1].toolTip())

    def test_escape_leaves_the_full_screen_first(self):
        d = self.show()
        asked = []
        d.ask_discard = lambda: asked.append(1) or bool(len(asked) > 1)
        d.toggle_full_screen()
        d.widgets['options/annulations'].setValue(77)
        QTest.keyClick(d, Qt.Key.Key_Escape)
        self.assertTrue(d.isVisible())
        self.assertFalse(d.isFullScreen() or d.full_button.isChecked())
        self.assertEqual(asked, [])
        QTest.keyClick(d, Qt.Key.Key_Escape)                     # des changements : demandé ; non
        self.assertEqual((asked, d.isVisible()), ([1], True))
        d.close()                                                # la croix aussi ; oui
        self.assertEqual((asked, d.isVisible()), ([1, 1], False))
        self.assertEqual(O.value(self.s, 'options/annulations'), 200)

    def test_nothing_changed_nothing_asked(self):
        self.plugin('demo_a').add_options_page('Une', Plugins.OPTIONS)
        for touch in (lambda d: None, lambda d: d.filter_options('fils'),
                      lambda d: (d.widgets['options/annulations'].setValue(77),
                                 d.widgets['options/annulations'].setValue(200))):
            d = self.show()
            d.ask_discard = lambda: self.fail('rien à confirmer')
            d.build_all()
            d.show_page('plugin:demo_a')
            touch(d)
            QTest.keyClick(d, Qt.Key.Key_Escape)
            self.assertFalse(d.isVisible())
        for change in (lambda d: d.plugin_boxes['demo_a'].setChecked(False),
                       lambda d: d.plugin_fields['demo_a/ligne'][1].setText('abc'),
                       lambda d: d.widgets['vue/c_page'].setValue('#123456'),
                       lambda d: d.widgets['bat/orientation'].setCurrentIndex(1)):
            d = self.open('plugin:demo_a')
            d.build_all()
            self.assertFalse(d.has_changes())
            change(d)
            self.assertTrue(d.has_changes())

    def test_the_wheel_leaves_numbers_and_lists_alone(self):
        from vectordrive.ui import fields, wheelguard             # posés par la fenêtre principale, pour toute l'application
        fields.install(app)
        wheelguard.install(app)
        d = self.show('Général')
        for key in ('options/annulations', 'bat/margin', 'vue/theme', 'bat/scale_mode'):
            w = d.widgets[key]
            d.show_page(next(t for t, opts in O.SPEC if key in [o.key for o in opts]))
            d.search.setFocus()
            before = d.read(key)
            for target in (w, w.findChild(QWidget, 'qt_spinbox_lineedit') or w):
                at = QPointF(target.rect().center())
                ev = QWheelEvent(at, QPointF(target.mapToGlobal(at.toPoint())), QPoint(0, 0), QPoint(0, -120),
                                 Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                 Qt.ScrollPhase.NoScrollPhase, False)
                app.sendEvent(target, ev)
            self.assertEqual(d.read(key), before, key)
            self.assertIs(app.focusWidget(), d.search, key)


class Widgets(unittest.TestCase):

    def test_segments_answer_like_a_combo(self):
        from vectordrive.ui.option_cards import Segments, short_choice
        w, seen = Segments(), []
        for v in ('a', 'b', 'c'):
            w.addItem(v.upper() + ' & co', v)
        w.currentIndexChanged.connect(seen.append)
        self.assertEqual((w.count(), w.currentData(), w.findData('c'), w.findData('z')), (3, 'a', 2, -1))
        w.setCurrentIndex(2)
        w.setCurrentIndex(-1)
        self.assertEqual((w.currentData(), w.currentText(), seen), ('c', 'C & co', [2]))
        self.assertTrue(short_choice(['Oui', 'Non']))
        self.assertFalse(short_choice(['Oui']))
        self.assertFalse(short_choice([str(i) for i in range(6)]))
        self.assertFalse(short_choice(['Un libellé très long pour un bouton'] * 3))

    def test_the_switch_is_a_check_box_that_wraps(self):
        from vectordrive.ui.option_cards import Switch
        w = Switch('Un texte assez long pour passer à la ligne dans une carte étroite de la fenêtre des options')
        self.assertIsInstance(w, QCheckBox)
        self.assertGreater(w.heightForWidth(200), w.heightForWidth(900))
        w.resize(300, 60)
        w.click()
        self.assertTrue(w.isChecked())
        self.assertFalse(w.grab().isNull())

    def test_columns_keep_the_order(self):
        from vectordrive.ui.option_cards import split_columns
        self.assertEqual(split_columns([100, 100, 100, 100], 2), [(0, 2), (2, 4)])
        self.assertEqual(split_columns([], 3), [])
        self.assertEqual(split_columns([50], 3), [(0, 1)])
        parts = split_columns([300, 20, 20, 20, 280], 3)
        self.assertEqual([i for a, b in parts for i in range(a, b)], [0, 1, 2, 3, 4])


class Plugins(Box):

    OPTIONS = ({'key': 'demo_a/vitesse', 'label': 'Vitesse au plus', 'kind': 'int', 'default': 600, 'hi': 9000,
                'tip': 'bulle d’essai'},
               {'key': 'demo_a/mode', 'label': 'Mode', 'kind': 'choice', 'choices': (('x', 'Un'), ('y', 'Deux'))},
               {'key': 'demo_a/ligne', 'label': 'Ligne', 'kind': 'text'},
               O.Opt('demo_a/on', 'Servir', 'bool', True))

    def test_each_plugin_has_its_tab_and_its_switch(self):
        self.plugin('demo_a')
        self.plugin('demo_b', disabled=True)
        self.plugin('demo_c', error='ImportError : essai')
        self.s.setValue('plugins/desactives', 'demo_b')
        d = self.open('plugin:demo_a')
        self.assertEqual(d.tabs.count(), len(O.SPEC) + 3)
        self.assertEqual(d.tabs.currentIndex(), d.plugin_tabs['demo_a'])
        state = {}
        for m in ('demo_a', 'demo_b', 'demo_c'):
            self.assertTrue(d.show_page('plugin:' + m))
            page = d.tabs.currentWidget().widget()
            sw = page.findChild(QCheckBox, 'pluginSwitch')
            state[m] = sw.isChecked()
            self.assertEqual(sw.isChecked(), d.plugin_boxes[m].isChecked())
            self.assertIn('prochain démarrage', self.texts(page))
        self.assertEqual(state, {'demo_a': True, 'demo_b': False, 'demo_c': True})
        self.assertIn('ImportError : essai', self.texts(d.tabs.widget(d.plugin_tabs['demo_c']).widget()))
        self.assertIn('1.2', self.texts(d.tabs.widget(d.plugin_tabs['demo_a']).widget()))

    def test_an_error_or_a_refusal_is_seen_with_its_reason(self):
        self.plugin('demo_a')
        self.plugin('demo_b', error='VectorDrive 9.0 ou plus demandé')
        d = self.open()
        self.assertIn('VectorDrive 9.0 ou plus demandé', d.nav.tiles[d.plugin_tabs['demo_b']].toolTip())
        tiles = [d.nav.tiles[d.plugin_tabs[m]].icon().pixmap(26, 26).toImage() for m in ('demo_a', 'demo_b')]
        self.assertNotEqual(*tiles)
        for name in ('Plugins', 'plugin:demo_b'):
            d.show_page(name)
            page = d.tabs.currentWidget().widget()
            red = ' '.join(x.text() for x in page.findChildren(QLabel, 'optWarn'))
            self.assertIn('Demo_B' if name == 'Plugins' else 'VectorDrive 9.0 ou plus demandé', red)
        self.assertEqual({m: b.alert for m, b in d.plugin_boxes.items()}, {'demo_a': False, 'demo_b': True})
        self.assertIn('9.0 ou plus demandé', d.plugin_boxes['demo_b'].text())

    def test_one_switched_off_leaves_the_others_alone(self):
        folder = tempfile.mkdtemp()
        for m in ('demo_tout_rf10', 'demo_part_rf10'):
            os.mkdir(os.path.join(folder, m))
            with open(os.path.join(folder, m, '__init__.py'), 'w', encoding='utf-8') as f:
                f.write("PLUGIN = {'nom': '%s', 'version': '1', 'api': 1}\n\n\ndef register(api):\n"
                        "    api.add_about('%s')\n    api.add_options_page('Page de %s')\n" % (m, m, m))
        self.plugin('demo_tout_rf10')
        self.plugin('demo_part_rf10')
        d = self.open('plugin:demo_part_rf10')
        d.tabs.currentWidget().widget().findChild(QCheckBox, 'pluginSwitch').setChecked(False)
        d.accept()
        off = PL.disabled_names(self.s)
        self.assertEqual(set(off), {'demo_part_rf10'})
        self.reg.plugins.clear()                         # le démarrage suivant
        with mock.patch.object(PL, '_off_for_load', lambda: off), mock.patch.object(PL, '_loaded', False), \
                mock.patch.object(sys, 'path', list(sys.path)), mock.patch.dict(os.environ):
            os.environ.pop(PL.ENV_OFF, None)
            PL.load([folder], force=True)
        self.assertEqual({p.module: (p.ok, p.disabled) for p in self.reg.plugins},
                         {'demo_tout_rf10': (True, False), 'demo_part_rf10': (False, True)})
        self.assertEqual([s.title for s in self.reg.options_pages], ['Page de demo_tout_rf10'])
        self.assertEqual(self.reg.about, ['demo_tout_rf10'])
        e = self.open('plugin:demo_part_rf10')           # son onglet reste, pour le rallumer
        self.assertFalse(e.plugin_boxes['demo_part_rf10'].isChecked())

    def test_the_two_switches_are_one_and_ok_keeps_it(self):
        self.plugin('demo_a')
        d = self.open('plugin:demo_a')
        sw = d.tabs.currentWidget().widget().findChild(QCheckBox, 'pluginSwitch')
        sw.setChecked(False)
        self.assertFalse(d.plugin_boxes['demo_a'].isChecked())
        self.assertIn('reste en service', self.texts(d.tabs.currentWidget().widget()))
        d.plugin_boxes['demo_a'].setChecked(True)
        self.assertTrue(sw.isChecked())
        sw.setChecked(False)
        d.reject()
        self.assertEqual(PL.disabled_names(self.s), set())
        d.accept()
        self.assertEqual(set(PL.disabled_names(self.s)), {'demo_a'})

    def test_the_dependents_are_named(self):
        self.plugin('demo_a')
        self.plugin('demo_b', depends=('demo_a',))
        d = self.open('plugin:demo_a')
        page = d.tabs.currentWidget().widget()
        self.assertNotIn('Attention', self.texts(page))
        page.findChild(QCheckBox, 'pluginSwitch').setChecked(False)
        self.assertIn('Attention : Demo_B en dépend', self.texts(page))
        d.show_page('plugin:demo_b')
        self.assertIn('il dépend de Demo_A, désactivé', self.texts(d.tabs.currentWidget().widget()))

    def test_declared_options_are_shown_found_restored_and_kept(self):
        api = self.plugin('demo_a')
        seen = []
        api.add_options_page('Broche', self.OPTIONS, changed=lambda win, v: seen.append(v))
        self.assertEqual(O.value(self.s, 'demo_a/vitesse'), 600)
        self.assertEqual(O.value(self.s, 'demo_a/mode'), 'x')
        self.assertIs(O.value(self.s, 'demo_a/on'), True)
        d = self.open()
        self.assertEqual(d.filter_options('vitesse au plus'), 1)
        self.assertEqual(d.tabs.currentIndex(), d.plugin_tabs['demo_a'])
        d.filter_options('')
        _o, w = d.plugin_fields['demo_a/vitesse']
        self.assertIn('bulle d’essai', w.toolTip())
        w.setValue(1200)
        d.plugin_fields['demo_a/ligne'][1].setText('abc')
        d.accept()
        self.assertEqual(seen, [{'demo_a/vitesse': 1200, 'demo_a/ligne': 'abc'}])
        self.assertEqual(O.value(self.s, 'demo_a/vitesse'), 1200)
        e = self.open('plugin:demo_a')
        self.assertEqual(e.read('demo_a/vitesse'), 1200)
        e.restore_defaults()
        self.assertEqual(e.read('demo_a/vitesse'), 600)
        self.assertEqual(e.read('demo_a/ligne'), '')
        with self.assertRaises(KeyError):
            O.value(self.s, 'demo_a/inconnu')

    def test_a_widget_of_the_plugin(self):
        calls = []

        class Mine(QLabel):
            def apply(self):
                calls.append('apply')

            def restore_defaults(self):
                calls.append('restore')
        api = self.plugin('demo_a')
        api.add_options_page('À moi', build=lambda win, s: Mine('contenu'), tip='infobulle', icon='cam')
        d = self.open()
        self.assertEqual(calls, [])
        d.show_page('plugin:demo_a')
        self.assertIn('contenu', self.texts(d.tabs.currentWidget().widget()))
        d.restore_defaults()
        d.accept()
        self.assertEqual(calls, ['restore', 'apply'])

    def test_a_broken_plugin_does_not_stop_the_options(self):
        api = self.plugin('demo_a')

        def boom(*_a):
            raise RuntimeError('cassé exprès')
        api.add_options_page('Mauvais', (
            {'key': 'vue/theme', 'label': 'Interdit', 'kind': 'bool'}, {'key': 'demo_a/x', 'label': 'X', 'kind': 'zz'},
            {'label': 'sans clé', 'kind': 'bool'}, 12, {'key': 'demo_a/bon', 'label': 'Bon', 'kind': 'bool'}),
            build=boom, changed=boom)
        api.add_options_page('Pas un widget', build=lambda win, s: 3)
        api.add_options_page('Du futur', self.OPTIONS, version=PL.OPTIONS_VERSION + 1)
        bad = QLabel('apply cassé')
        bad.apply = boom
        api.add_options_page('À OK', build=lambda win, s: bad)
        d = self.open('plugin:demo_a')
        page = d.tabs.currentWidget().widget()
        said = self.texts(page)
        for what in ('c’est un réglage de VectorDrive', 'nature inconnue', 'sans key', 'pas int', 'cassé exprès',
                     'doit rendre un QWidget', 'il demande la version 2'):
            self.assertIn(what, said)
        self.assertEqual(list(d.plugin_fields), ['demo_a/bon'])
        d.plugin_fields['demo_a/bon'][1].setChecked(True)
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()) as err:
            d.accept()
        self.assertIn('cassé exprès', err.getvalue())
        self.assertIs(O.value(self.s, 'demo_a/bon'), True)
        self.assertEqual(d.result(), 1)

    def test_the_api_point(self):
        api = self.plugin('demo_a')
        self.assertEqual((api.version, api.options_version), (PL.API_VERSION, 1))
        api.add_options_page('Une', self.OPTIONS)
        api.add_options_page('Une', ())
        self.assertEqual([(s.title, s.options, s.module) for s in self.reg.options_pages], [('Une', (), 'demo_a')])

    def test_a_plugin_that_fails_to_register_leaves_no_settings(self):
        folder = tempfile.mkdtemp()
        os.mkdir(os.path.join(folder, 'demo_casse_rf10'))
        with open(os.path.join(folder, 'demo_casse_rf10', '__init__.py'), 'w', encoding='utf-8') as f:
            f.write("PLUGIN = {'nom': 'Casse', 'version': '1', 'api': 1}\n\n\n"
                    "def register(api):\n    api.add_options_page('Reste')\n    raise ValueError('essai')\n")
        with mock.patch.object(sys, 'path', list(sys.path)):
            info = PL.load_module('demo_casse_rf10', folder)
        self.assertIn('essai', info.error)
        self.assertEqual(self.reg.options_pages, [])

    def test_the_documentation_tells_it(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs', 'plugins_api.md')
        with open(path, encoding='utf-8') as f:
            text = f.read()
        told = text.split('## 10.')[0]
        for word in ('api.add_options_page(', 'options_version', 'plugin:demo_cnc', *O.PLUGIN_KINDS):
            self.assertIn(word, told)


class App(unittest.TestCase):

    def test_from_the_application(self):
        from vectordrive.ui import main_window
        w = main_window.MainWindow()
        self.addCleanup(w.close)
        d = w.options_dialog(exec_dialog=False)
        self.assertTrue(d.show_page('Raccourcis'))
        self.assertIsNotNone(d.shortcuts_editor)
        self.assertIsNotNone(d.app_update_button)
        self.assertIsNotNone(d.freeze_button)
        d.show()
        d.build_all()
        QTest.qWait(400)                                 # (ce qui se remplit après coup n'est pas un changement)
        self.assertFalse(d.has_changes())
        d.shortcuts_editor.custom['essai_rf10'] = 'F9'
        self.assertTrue(d.has_changes())
        del d.shortcuts_editor.custom['essai_rf10']
        d.show_page('Apparence')
        self.assertIsInstance(d.widgets['vue/theme'], QComboBox)
        self.assertIsInstance(d.tabs.currentWidget().widget(), QWidget)
        for key in ('options/fenetre_f10',):
            w.settings.remove(key)
        d.reject()
        w.modified = False


if __name__ == '__main__':
    unittest.main()
