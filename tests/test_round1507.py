"""Round dfen (26/12 : « invest debug improve ») — fenêtres : ce qu'un filtre cache n'est jamais visé par une commande,
une fiche d'outil modifiée ne se perd pas en silence, une recherche tapée survit au tri, un fichier gardé n'est pas
remplacé sans question. Les gestes passent par les vraies fenêtres et le vrai clavier (QTest)."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dfen.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QInputDialog, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, toollib  # noqa: E402

ENTER = Qt.Key.Key_Return
B = QMessageBox.StandardButton


def flush():
    for _ in range(3):
        app.processEvents()


def cam_tool(name, d, **kw):
    t = model.CamTool(name=name, diameter=d, cut_length=3.0, feed=800.0, **kw)
    t.id = 'id_' + name.lower().replace(' ', '_')
    return t


class Asked(unittest.TestCase):
    """`self.asked` : les questions et avertissements posés ; `self.answer` : la réponse donnée. Aucune vraie fenêtre
    modale."""

    def setUp(self):
        self.asked, self.answer = [], B.Yes
        self.dir = pathlib.Path(tempfile.mkdtemp())

        def said(_parent, title, text, *_a, **_k):
            self.asked.append((title, text))
            return self.answer
        for name in ('question', 'warning'):
            p = mock.patch.object(QMessageBox, name, staticmethod(said))
            p.start()
            self.addCleanup(p.stop)

    def show(self, dlg):
        dlg.setWindowState(Qt.WindowState.WindowNoState)
        dlg.show()
        self.addCleanup(self.drop, dlg)
        flush()
        return dlg

    @staticmethod
    def drop(dlg):
        from shiboken6 import isValid
        if isValid(dlg):                                 # (certaines se détruisent en se fermant)
            dlg.hide()
            dlg.deleteLater()
        flush()


class WindowCase(Asked):
    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()

    @classmethod
    def tearDownClass(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()


# --- « Choisir un outil » ---------------------------------------------------------------------------------
class TestPicker(Asked):
    def picker(self, current='lib:id_fraise_3', machine=('', ''), **kw):
        from vectordrive.ui.tool_picker import ToolPickerDialog
        lib = {t.id: t for t in (cam_tool('Fraise 3', 3.0), cam_tool('Boule 6', 6.0), cam_tool('Fraise 8', 8.0))}
        for name, keys in kw.items():
            lib[name].machines = keys
        st = QSettings(str(self.dir / 'choix.ini'), QSettings.Format.IniFormat)
        d = self.show(ToolPickerDialog(None, [], lib, current, st, machine=machine))
        self.ok = d.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        return d

    def test_hidden_tool_is_not_taken(self):
        """Ø minimal 5 : l'outil de l'opération (Ø 3) n'est plus dans la liste ; OK ne le rend pas, et le dit."""
        d = self.picker()
        self.assertEqual(d.tree.currentItem().text(0).split(' — ')[0], 'Fraise 3')
        d.filters.dmin.setText('5')
        flush()
        QTest.mouseClick(self.ok, Qt.MouseButton.LeftButton)
        self.assertIsNone(d.choice)
        self.assertTrue(d.isVisible())
        self.assertIn('Fraise 3', d.none.text())
        row = next(it for it in d._items() if it.text(0).startswith('Boule 6'))
        d.tree.setCurrentItem(row)                                       # un outil montré : pris
        self.assertEqual(d.none.text(), '')
        QTest.mouseClick(self.ok, Qt.MouseButton.LeftButton)
        self.assertEqual(d.choice, 'lib:id_boule_6')

    def test_search_without_result(self):
        """Une recherche sans résultat puis Entrée : la fenêtre reste, la liste vide s'explique ; recherche effacée :
        l'outil d'avant est toujours choisi."""
        d = self.picker()
        QTest.keyClicks(d.search, 'zzz')
        QTest.keyClick(d.search, ENTER)
        self.assertIsNone(d.choice)
        self.assertTrue(d.isVisible() and d.none.isVisible())
        d.search.clear()
        self.assertFalse(d.none.isVisible())
        QTest.keyClick(d.search, ENTER)
        self.assertEqual(d.choice, 'lib:id_fraise_3')

    def test_search_still_picks_the_first(self):
        d = self.picker()
        QTest.keyClicks(d.search, 'boule')
        QTest.keyClick(d.search, ENTER)
        self.assertEqual(d.choice, 'lib:id_boule_6')

    def test_untouched_list_keeps_the_tool(self):
        """L'outil de l'opération, réservé à une autre machine, est caché dès l'ouverture : OK sans rien toucher le
        garde (comme avant)."""
        d = self.picker(machine=('fanuc', 'Fanuc'), id_fraise_3=['datron'])
        self.assertTrue(d.tree.currentItem().isHidden())
        QTest.mouseClick(self.ok, Qt.MouseButton.LeftButton)
        self.assertEqual(d.choice, 'lib:id_fraise_3')

    def test_list_redone_keeps_the_tool(self):
        """Le même outil caché dès l'ouverture : une étoile, un tri retiré, sa fiche enregistrée, une recherche effacée
        n'en font pas un outil caché par l'utilisateur, OK le garde ; un autre outil que le filtre remis cache : non."""
        def star(d):
            d.toggle_favorite('lib:id_boule_6')

        def sort(d):
            for c in (1, -1):
                d.tree.header().setSortIndicator(c, Qt.SortOrder.AscendingOrder)

        def sheet(d):
            with mock.patch.object(toollib, 'default_path', lambda: self.dir / 'tools.json'):
                toollib.save(list(d.library.values()), toollib.default_path(), [])
                d.sheet.show_tool(d.library['id_fraise_3'], 'mine')
                d.sheet.w['feed'].setValue(555)
                self.assertTrue(d.sheet.save())

        def search(d):
            d.search.setText('zzz')
            d.search.clear()
        for do in (star, sort, sheet, search):
            with self.subTest(do.__name__):
                d = self.picker(machine=('fanuc', 'Fanuc'), id_fraise_3=['datron'])
                do(d)
                flush()
                self.assertTrue(d.tree.currentItem().isHidden())
                QTest.mouseClick(self.ok, Qt.MouseButton.LeftButton)
                self.assertEqual(d.choice, 'lib:id_fraise_3')
        d = self.picker('lib:id_boule_6', machine=('fanuc', 'Fanuc'), id_fraise_3=['datron'])
        d.filters.mach.setChecked(False)
        d.tree.setCurrentItem(next(it for it in d._items() if it.text(0).startswith('Fraise 3')))
        d.filters.mach.setChecked(True)
        QTest.mouseClick(self.ok, Qt.MouseButton.LeftButton)
        self.assertIsNone(d.choice)

    def test_name_column_takes_the_free_width(self):
        """Fenêtre étroite, large, rouverte avec la disposition retenue (celle d'avant comprise : 100 px partout) : le
        nom garde de quoi se lire et prend toute la place libre."""
        for k, width in enumerate((760, 1280, 760, 1280)):
            d = self.picker()
            d.resize(width, 600)
            flush()
            with self.subTest(k):
                h, fm = d.tree.header(), d.tree.fontMetrics()
                if k == 1:
                    h.resizeSection(1, h.sectionSize(1) + 9)             # à la main : le nom suit, et c'est retenu
                others = sum(h.sectionSize(c) for c in range(1, h.count()) if not h.isSectionHidden(c))
                self.assertGreaterEqual(h.sectionSize(0), fm.horizontalAdvance('0' * 28))
                self.assertGreaterEqual(h.sectionSize(0), h.viewport().width() - others)
            d.reject()


# --- bibliothèque d'outils --------------------------------------------------------------------------------
class TestLibrary(Asked):
    def library(self, **kw):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        self.path = self.dir / 'tools.json'
        a = cam_tool('Fraise 3', 3.0, vendor='V', ref='R3')
        a.catalog = {'url': 'http://exemple.test/fiche', 'prix': 12.5, 'devise': 'EUR'}
        toollib.save([a, cam_tool('Boule 6', 6.0), cam_tool('Foret 2', 2.0)], self.path, [])
        d = self.show(ToolLibraryDialog(None, None, self.path, **kw))
        d.tree.expandAll()
        self.pick(d, 'Fraise 3')
        return d

    @staticmethod
    def row(d, name):
        return next(it for it in d._items() if it.text(0).startswith(name))

    def pick(self, d, name):
        d.tree.setCurrentItem(self.row(d, name))
        flush()

    def stored(self, name) -> dict:
        """L'outil tel que le fichier le garde, relu sans la fenêtre."""
        return next(t for t in self.all_stored() if t['name'] == name)

    def all_stored(self) -> list:
        data = json.loads(self.path.read_text(encoding='utf-8'))
        return next(v for v in data.values() if isinstance(v, list) and v) if isinstance(data, dict) else data

    def test_other_tool_shown_keeps_the_sheet(self):
        d = self.library()
        d.w['feed'].setValue(400)
        self.pick(d, 'Boule 6')
        self.assertEqual(self.stored('Fraise 3')['feed'], 400)
        self.assertIn('Fraise 3', d.info.text())                         # et c'est dit
        self.assertEqual((d.current.name, d.w['name'].text(), d.w['feed'].value()), ('Boule 6', 'Boule 6', 800))
        d.w['name'].setText('Boule 6 longue')                            # sa ligne suit
        self.pick(d, 'Foret 2')
        self.assertTrue(self.row(d, 'Boule 6 longue'))
        self.assertEqual(d.tree.currentItem().text(0).split(' — ')[0], 'Foret 2')

    def test_nothing_changed_nothing_written(self):
        d = self.library()
        before = self.path.read_bytes()
        for name in ('Boule 6', 'Foret 2', 'Fraise 3'):
            self.pick(d, name)
        self.assertEqual(self.path.read_bytes(), before)

    def test_escape_still_gives_up(self):
        d = self.library()
        d.w['feed'].setFocus()
        d.w['feed'].setValue(400)
        QTest.keyClick(d.w['feed'], Qt.Key.Key_Escape)
        self.assertEqual(d.w['feed'].value(), 800)
        self.pick(d, 'Boule 6')
        self.assertEqual(self.stored('Fraise 3')['feed'], 800)

    def test_filter_keeps_the_sheet(self):
        """Un filtre tapé pendant la saisie : la fiche reste celle de son outil, « Enregistrer la fiche » l'enregistre,
        que sa ligne se voie encore ou non."""
        for typed in ('fraise', 'boule'):
            with self.subTest(typed):
                d = self.library()
                d.w['feed'].setValue(400)
                QTest.keyClicks(d.filter, typed)
                flush()
                self.assertEqual((d.w['name'].text(), d.w['feed'].value()), ('Fraise 3', 400))
                QTest.mouseClick(d.save_button, Qt.MouseButton.LeftButton)
                self.assertEqual(self.stored('Fraise 3')['feed'], 400)
                self.assertEqual(self.stored('Boule 6')['feed'], 800)

    def test_command_sees_the_sheet(self):
        """« Dupliquer » copie l'outil tel que sa fiche le montre, et rien n'est perdu de l'original."""
        d = self.library()
        d.w['feed'].setValue(400)
        d.acts['dup'].trigger()
        flush()
        self.assertEqual([t['feed'] for t in self.all_stored() if t['name'].startswith('Fraise 3')], [400, 400])

    def test_hidden_tool_is_not_deleted(self):
        d = self.library()
        QTest.keyClicks(d.filter, 'boule')
        flush()
        d.acts['del'].trigger()
        self.assertEqual(self.stored('Fraise 3')['feed'], 800)
        self.assertEqual(self.stored('Boule 6')['feed'], 800)

    def test_rename_after_typing(self):
        """F2 pendant une saisie : le nouveau nom l'emporte, les cotes tapées restent."""
        d = self.library()
        d.w['feed'].setValue(400)
        with mock.patch.object(QInputDialog, 'getText', staticmethod(lambda *a, **k: ('Neuve', True))):
            d.acts['ren'].trigger()
        flush()
        self.assertEqual(self.stored('Neuve')['feed'], 400)

    def test_close_asks(self):
        for answer, open_, feed in ((B.Cancel, True, 800), (B.Discard, False, 800), (B.Save, False, 400)):
            with self.subTest(answer):
                d = self.library()
                self.asked.clear()
                self.answer = answer
                d.w['feed'].setValue(400)
                d.reject()
                self.assertEqual(len(self.asked), 1)
                self.assertEqual((d.isVisible(), self.stored('Fraise 3')['feed']), (open_, feed))
        d = self.library()                                               # rien de modifié : pas de question
        self.asked.clear()
        d.reject()
        self.assertEqual((self.asked, d.isVisible()), ([], False))

    def test_commands_follow_the_shown_tool(self):
        """La ligne d'une bibliothèque choisie (celle d'un plugin), un filtre tapé, puis un outil d'une autre cliqué :
        sa fiche se montre, et « Nouvel outil » l'ajoute (avant : fiche vide, et rien d'ajouté ni de dit)."""
        from vectordrive.plugins import REGISTRY
        plugin = {'Essai dfen': lambda: [cam_tool('Plugin 1', 1.0)]}
        for typed in ('e', 'ou'):
            with self.subTest(typed), mock.patch.dict(REGISTRY.tool_libraries, plugin, clear=True):
                d = self.library()
                d.tree.collapseAll()
                self.assertIn('Essai dfen', d.tree.topLevelItem(0).text(0))
                d.tree.setCurrentItem(d.tree.topLevelItem(0))            # (ligne jamais tenue par l'essai : sinon Qt
                flush()                                                  # ne passe pas par la suivante en vidant)
                QTest.keyClicks(d.filter, typed)
                flush()
                self.assertEqual((d.source_key(), [t.name for t in d.tools]), ('Essai dfen', ['Plugin 1']))
                self.pick(d, 'Boule 6')
                self.assertEqual((d.w['name'].text(), d.current and d.current.name), ('Boule 6', 'Boule 6'))
                d.acts['new'].trigger()
                self.assertEqual(len(self.all_stored()), 4)

    def test_deleted_tool_leaves_the_sheet(self):
        """L'outil supprimé, sa fiche encore à l'écran : « Enregistrer la fiche » dit qu'il n'y a plus d'outil choisi,
        la fermeture ne demande rien."""
        d = self.library()
        d.acts['del'].trigger()
        flush()
        self.assertNotIn('Fraise 3', [t['name'] for t in self.all_stored()])
        self.assertIsNone(d.current)
        self.asked.clear()
        d.w['feed'].setValue(400)
        d.apply()
        self.assertIn('non enregistrée', d.info.text())
        d.reject()
        self.assertEqual((self.asked, d.isVisible(), len(self.all_stored())), ([], False, 2))

    def test_refused_write_is_told(self):
        """Fichier tenu, partage coupé : c'est dit, un autre outil se montre quand même, sans exception ; à la
        fermeture, « Enregistrer » refusé garde la fenêtre ouverte. L'écriture de nouveau possible : rien de perdu."""
        d = self.library()
        d.w['feed'].setValue(400)
        with mock.patch('vectordrive.io.registry.write_whole_text', side_effect=PermissionError(13, 'tenu')):
            self.pick(d, 'Boule 6')
            self.assertEqual((d.current.name, d.w['name'].text()), ('Boule 6', 'Boule 6'))
            self.assertIn('tenu', d.info.text())
            d.w['feed'].setValue(500)
            self.answer = B.Save
            d.reject()
            self.assertTrue(d.isVisible())
            self.assertEqual(d.w['feed'].value(), 500)
        d.reject()
        self.assertFalse(d.isVisible())
        self.assertEqual([self.stored(n)['feed'] for n in ('Fraise 3', 'Boule 6')], [400, 500])

    def test_price_and_address_can_be_cleared(self):
        d = self.library()
        d.w['c_url'].clear()
        d.w['c_prix'].setValue(0)
        d.apply()
        cat = self.stored('Fraise 3')['catalog']
        self.assertEqual({k: cat[k] for k in ('url', 'prix', 'devise') if k in cat}, {})
        self.assertEqual(cat['reference'], 'R3')

    def test_names_are_readable_on_a_small_screen(self):
        """Colonnes d'office : le nom de l'outil a la place de se lire, fenêtre de 1 280 px (écran à 150 %) comme
        plus étroite ; les autres colonnes montrent leurs valeurs."""
        d = self.library()
        for width in (1280, 1000):
            d.resize(width, 600)
            flush()
            with self.subTest(width):
                h, fm = d.tree.header(), d.tree.fontMetrics()
                self.assertGreaterEqual(h.sectionSize(0), fm.horizontalAdvance('0' * 28))
                for c in range(1, h.count()):
                    if not h.isSectionHidden(c):
                        for it in d._items():
                            self.assertGreaterEqual(h.sectionSize(c), fm.horizontalAdvance(it.text(c)))


# --- modèles, catalogue, raccourcis, ruban, espace de travail, Ouvrir -------------------------------------
class TestTemplates(WindowCase):
    def test_hidden_model_is_not_deleted(self):
        from vectordrive.cam import templates as TPL
        from vectordrive.ui.templates_panel import TemplatesPanel
        s = model.CamSetup()
        s.tools = [cam_tool('F1', 1.0)]
        s.operations = [model.Operation(name='poche', kind='pocket', tool_id=s.tools[0].id)]
        for n in ('Alpha dfen', 'Beta dfen'):
            TPL.save_user(TPL.from_setup(s, n, ''))
            self.addCleanup(TPL.delete_user, n)
        p = TemplatesPanel(self.w)
        self.addCleanup(p.deleteLater)
        p.select('m:Alpha dfen')
        self.assertTrue(p.buttons['delete'].isEnabled())
        p.filter.setText('beta')
        self.assertTrue(p.find('m:Alpha dfen').isHidden())
        self.assertFalse(p.buttons['delete'].isEnabled())
        self.assertFalse(p.buttons['apply'].isEnabled())
        self.assertEqual(p.delete(), 0)
        self.assertIn('Alpha dfen', TPL.user_templates())
        p.filter.clear()                                                 # le filtre effacé : toujours choisi
        self.assertEqual(p.selected_keys(), ['m:Alpha dfen'])
        self.assertTrue(p.buttons['delete'].isEnabled())
        self.assertEqual(p.delete(), 1)
        self.assertNotIn('Alpha dfen', TPL.user_templates())


class TestCatalogue(WindowCase):
    def dialog(self):
        from vectordrive.cam.catalog import Entry
        from vectordrive.ui.instruction_catalog import RECENT_KEY, CatalogDialog
        st = QSettings(str(self.dir / 'cat.ini'), QSettings.Format.IniFormat)
        st.setValue(RECENT_KEY, ['Machine|Palpage|Palpage Z'])
        cats = [('Machine', [Entry(name='Palpage Z', text='G31', path='Palpage', catalog='Machine'),
                             Entry(name='Arrêt broche', text='M5', path='Broche', catalog='Machine')], '')]
        return self.show(CatalogDialog(self.w, cats, st))

    def test_hidden_operation_is_not_added(self):
        d = self.dialog()
        rows = [it for it, e in d.entries() if e.name == 'Palpage Z']
        self.assertEqual(len(rows), 2)                                   # « Récents » et son catalogue
        d.tree.setCurrentItem(rows[1])
        d.search.setFocus()
        QTest.keyClicks(d.search, 'broche')
        QTest.keyClick(d.search, ENTER)
        self.assertEqual((d.chosen, d.isVisible()), ([], True))
        self.assertTrue(d.note.text())
        row = next(it for it, e in d.entries() if e.name == 'Arrêt broche')
        d.tree.setCurrentItem(row)
        QTest.keyClick(d.search, ENTER)
        self.assertEqual([e.name for e in d.chosen], ['Arrêt broche'])

    def test_document_of_the_shown_sheet(self):
        """L'opération montrée à droite, sa ligne cachée par la recherche : « Documentation » ouvre encore son document
        (pas « Document introuvable »)."""
        from vectordrive.ui import instruction_catalog as IC
        d = self.dialog()
        doc = self.dir / 'palpage.pdf'
        doc.write_bytes(b'%PDF-1.4')
        it, e = next((it, e) for it, e in d.entries() if e.name == 'Palpage Z')
        e.doc, e.page = str(doc), 3
        d.tree.setCurrentItem(it)
        d.search.setText('broche')
        self.assertTrue(d.doc_button.isVisible())
        seen = []
        with mock.patch.object(IC.DocWindow, 'show_page', lambda _s, path, page=0: seen.append((path, page))):
            QTest.mouseClick(d.doc_button, Qt.MouseButton.LeftButton)
        self.assertEqual(seen, [(str(doc), 3)])

    def test_same_operation_once(self):
        d = self.dialog()
        d.tree.expandAll()
        for it, e in d.entries():
            it.setSelected(e.name == 'Palpage Z')
        d.accept()
        self.assertEqual([e.name for e in d.chosen], ['Palpage Z'])


class TestShortcuts(WindowCase):
    def dialog(self):
        from vectordrive.ui import shortcuts as SC
        d = self.show(SC.dialog_class()(self.w, self.w.A, self.w._default_shortcuts, '', None, {}))
        self.assertTrue(d.select_key('open'))
        return d

    def test_hidden_command_keeps_its_keys(self):
        d = self.dialog()
        before = d.mapping()['open']
        self.assertTrue(before)
        QTest.keyClicks(d.filter, 'cercle')
        self.assertTrue(d.table.isRowHidden(d.table.currentRow()))
        d.edit.setKeySequence(QKeySequence('Ctrl+Alt+Y'))
        d.assign()
        d.clear_row()
        d.add_other()
        d.reset_row()
        self.assertEqual((d.custom, d.mapping()['open']), ({}, before))
        self.assertTrue(d.info.text())
        d.filter.clear()
        d.assign()                                                       # montrée de nouveau : réglée
        self.assertEqual(d.mapping()['open'][0], 'Ctrl+Alt+Y')

    def test_enter_in_the_filter_chooses(self):
        d = self.dialog()
        d.filter.setFocus()
        QTest.keyClicks(d.filter, 'cercle')
        QTest.keyClick(d.filter, ENTER)
        self.assertTrue(d.isVisible())
        r = d.table.currentRow()
        self.assertFalse(d.table.isRowHidden(r))
        self.assertIn('cercle', d.table.item(r, 0).text().lower())


class TestRibbon(WindowCase):
    def dialog(self):
        from vectordrive.ui import ribbon_editor as RE
        self.addCleanup(RE.set_hidden, self.w.settings, RE.hidden(self.w.settings))
        self.addCleanup(self.w.settings.remove, RE.KEY)
        return self.show(RE.RibbonEditor(self.w))

    def test_enter_in_the_filter(self):
        d = self.dialog()
        d.filter.setFocus()
        QTest.keyClicks(d.filter, 'cercle')
        QTest.keyClick(d.filter, ENTER)
        self.assertTrue(d.isVisible())
        self.assertEqual(d.commands.currentRow(), 0)

    def test_filter_without_accents(self):
        d = self.dialog()

        def found(text):
            d.filter.setText(text)
            return sorted(d.commands.item(i).data(Qt.ItemDataRole.UserRole) for i in range(d.commands.count()))
        self.assertTrue(found('épaisseur'))
        self.assertEqual(found('epaisseur'), found('épaisseur'))

    def test_export_refused_is_told(self):
        d = self.dialog()
        self.assertIsNone(d.export_file(str(self.dir / 'disparu' / 'ruban.json')))
        self.assertEqual(len(self.asked), 1)
        p = d.export_file(str(self.dir / 'ruban.json'))
        self.assertEqual(json.loads(pathlib.Path(p).read_text(encoding='utf-8'))['vectordrive_ruban'], 1)

    def test_hidden_tab_of_an_absent_plugin(self):
        """Un onglet masqué dont le plugin n'est pas chargé aujourd'hui : encore masqué après OK."""
        from vectordrive.ui import ribbon_editor as RE
        view = self.w.ribbon.tabText(2)
        self.addCleanup(RE.set_hidden, self.w.settings, [])
        RE.set_hidden(self.w.settings, ['Onglet absent', view])
        d = self.show(RE.RibbonEditor(self.w))
        d.tab_checks[view].setChecked(True)
        d.accept()
        self.addCleanup(self.w.settings.remove, RE.KEY)
        self.assertEqual(RE.hidden(self.w.settings), ['Onglet absent'])


class TestWorkspace(Asked):
    def setUp(self):
        super().setUp()
        from vectordrive.core import workspace as WS
        from vectordrive.ui.workspace_dialog import WorkspaceDialog
        self.WS = WS
        p = mock.patch.object(WS, 'user_dir', lambda: self.dir)
        p.start()
        self.addCleanup(p.stop)
        self.d = self.show(WorkspaceDialog(None, WS.Workspace()))

    def save_as(self, name):
        with mock.patch.object(QInputDialog, 'getText', staticmethod(lambda *a, **k: (name, True))) as got:
            self.named = got
            return self.d.save_library()

    def test_replace_and_delete_are_asked(self):
        d, WS = self.d, self.WS
        self.assertTrue(d.load_library('Étau de 125 mm'))
        self.assertEqual(self.save_as('Essai dfen'), 'Essai dfen')
        self.assertEqual(self.asked, [])                                 # un nom neuf : sans question
        kept = next(self.dir.glob('*.json')).read_bytes()
        d.ws.elements.append(WS.Element(kind='bloc', name='Bloc'))
        self.answer = B.No
        self.assertEqual(self.save_as('Essai dfen'), '')
        self.assertEqual(len(self.asked), 1)
        d.fill_library('Essai dfen')
        self.assertFalse(d.delete_library())
        self.assertEqual(len(self.asked), 2)
        self.assertEqual(next(self.dir.glob('*.json')).read_bytes(), kept)
        self.answer = B.Yes
        self.assertEqual(self.save_as('Essai dfen'), 'Essai dfen')
        self.assertNotEqual(next(self.dir.glob('*.json')).read_bytes(), kept)
        self.assertTrue(d.delete_library())
        self.assertEqual(list(self.dir.glob('*.json')), [])

    def test_empty_workspace_is_told(self):
        self.d.info.clear()
        self.assertEqual(self.save_as('Essai vide'), '')
        self.assertTrue(self.d.info.text())


class TestOpen(WindowCase):
    def browser(self):
        from vectordrive.ui.file_browser import FILTER_KEY, SORT_KEY, FileBrowser
        (self.dir / 'sous').mkdir()
        for i, n in enumerate(('aaa.dxf', 'bbb.dxf', 'sous/bbb2.dxf', 'bbb3.dxf', 'plaque.vnd')):
            p = self.dir / n
            p.write_text('0\nEOF\n' * (1 + (i * 3) % 4))
            os.utime(p, (1.7e9 + i * 1000, 1.7e9 + i * 1000))
        self.addCleanup(self.w.settings.remove, SORT_KEY)
        self.w.settings.setValue(SORT_KEY, 'nom')
        self.w.settings.setValue(FILTER_KEY, 0)                          # filtre retenu d'un essai à l'autre
        d = self.show(FileBrowser(self.w, str(self.dir)))
        self.addCleanup(d.panel._timer.stop)
        return d

    @staticmethod
    def names(d):
        L = d.panel.list
        return [pathlib.Path(L.item(i).data(Qt.ItemDataRole.UserRole)).name for i in range(L.count())
                if not L.item(i).isHidden() and L.item(i).text() != '..']

    def pick(self, d, name):
        L = d.panel.list
        it = next(L.item(i) for i in range(L.count()) if L.item(i).text() == name)
        L.setCurrentItem(it)
        it.setSelected(True)

    @staticmethod
    def type(d, text):
        d.panel.search.setFocus()
        QTest.keyClicks(d.panel.search, text)
        QTest.qWait(260)

    def test_hidden_file_is_not_opened(self):
        d = self.browser()
        self.pick(d, 'aaa.dxf')
        self.assertTrue(d.b_open.isEnabled())
        self.type(d, 'bbb')
        self.assertEqual(self.names(d), ['bbb.dxf', 'bbb3.dxf'])
        self.assertEqual((d._selected_files(), d.b_open.isEnabled(), d.b_insert.isEnabled()), ([], False, False))
        self.assertEqual(d.panel.selected_paths(d.panel.list), [])       # Suppr, glisser, menu : rien non plus
        self.pick(d, 'bbb.dxf')
        self.assertTrue(d.b_open.isEnabled())

    def test_typed_filter_survives_sort_view_and_formats(self):
        d = self.browser()
        self.type(d, 'bbb')
        for change in (lambda: d.panel.set_sort('date'), lambda: d.panel.set_view('vignettes'),
                       lambda: d.panel.set_view('details'), lambda: d.panel.set_exts(['.dxf', '.vnd']),
                       d.panel.refresh):
            change()
            self.assertEqual(d.panel.search.text(), 'bbb')
            self.assertEqual(self.names(d), ['bbb3.dxf', 'bbb.dxf'])     # le plus récent d'abord
        d.panel.show_folder(self.dir / 'sous')                           # ailleurs : la recherche ne suit pas
        self.assertEqual((d.panel.search.text(), self.names(d)), ('', ['bbb2.dxf']))

    def test_new_folder_is_shown(self):
        """Un dossier créé pendant qu'un texte filtre la liste, ou dans des résultats : il se voit."""
        d = self.browser()
        for n, name in enumerate(('Clients', 'Clients 2')):
            self.type(d, 'bbb')
            if n:
                QTest.keyClick(d.panel.search, ENTER)
            self.assertTrue(d.panel.new_folder(name=name))
            QTest.qWait(260)
            self.assertIn(name, self.names(d))

    def test_results_follow_the_sort(self):
        """Entrée cherche dans les sous-dossiers ; un clic sur « Modifié le » trie les résultats (avant : seule la
        flèche de l'en-tête changeait)."""
        d = self.browser()
        self.type(d, 'bbb')
        QTest.keyClick(d.panel.search, ENTER)
        self.assertEqual(sorted(self.names(d)), ['bbb.dxf', 'bbb2.dxf', 'bbb3.dxf'])
        from vectordrive.ui.file_browser import COLUMN_SORT
        d.panel._column_clicked(COLUMN_SORT.index('date'))
        self.assertEqual(self.names(d), ['bbb3.dxf', 'bbb2.dxf', 'bbb.dxf'])
        d.panel._column_clicked(COLUMN_SORT.index('taille'))
        size = [os.path.getsize(p) for n in self.names(d) for p in self.dir.rglob(n)]
        self.assertEqual((len(size), size), (3, sorted(size, reverse=True)))
        self.assertIn('3 fichier(s)', d.panel.where.text())
        self.type(d, '3')                                                # un autre texte : filtré parmi les trouvés
        self.assertEqual(self.names(d), ['bbb3.dxf'])
        self.assertNotIn('3 fichier(s)', d.panel.where.text())
        self.assertIn('« bbb3 »', d.panel.where.text())
        d.panel.search.clear()                                           # recherche effacée : le dossier revient
        QTest.qWait(260)
        self.assertEqual(sorted(self.names(d)), ['aaa.dxf', 'bbb.dxf', 'bbb3.dxf', 'plaque.vnd', 'sous'])

    def test_file_found_by_its_text_is_shown(self):
        """« Dans les textes » : un fichier trouvé par un de ses textes, pas par son nom, est dans la liste."""
        from vectordrive.ui import file_browser as FB
        d = self.browser()
        d.panel.in_texts.setChecked(True)
        self.addCleanup(self.w.settings.remove, FB.TEXTS_KEY)

        class Index:                                                     # (les textes des fichiers, sans les lire)
            def fill(self, files):
                self.files = files

            def texts(self, f):
                return ['GRAVURE 42'] if f.name == 'plaque.vnd' else []

            def save(self):
                pass
        with mock.patch.object(FB.FileBrowserPanel, '_index', lambda _s: Index()):
            self.type(d, 'gravure')
            QTest.keyClick(d.panel.search, ENTER)
        QTest.qWait(260)
        self.assertEqual(self.names(d), ['plaque.vnd'])


if __name__ == '__main__':
    unittest.main()
