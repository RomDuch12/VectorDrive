"""Round rform2 (demande du 28/11) : « recherche de forme devient un élément affichable en colonne; »

« Dessins semblables » (la recherche de formes, round 1184) : un panneau de colonne comme les autres — déclaré, titre,
icône et libellé court d'onglet, masqué d'office, montré par Fichier › Formes (Dessins semblables, Dossiers indexés sur
l'onglet Index), dans « Tous les panneaux », clic droit commun et « Disposition › » sur ses listes, détachable, remis
par la session ; une mise en page qui se replie dans une colonne étroite, sans taille mini qui l'élargisse ; la mise à
jour de l'index continue panneau masqué ; le contenu fait une seule fois.

Les menus ne sont jamais ouverts (`QMenu.exec`) : ils sont construits, leurs actions déclenchées."""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rform2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QBoxLayout, QDockWidget, QMenu  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : « Dessins semblables » était une fenêtre, pas un panneau de colonne'
BEFORE_NARROW = 'avant : une fenêtre (aperçu, colonnes, cadres) : elle aurait élargi sa colonne'
PREFIX = 'panneaux_colonnes/'
#: la largeur mini du panneau, au plus, en caractères moyens de sa police (≈ 200 px à l'écran sous Windows)
NARROW_CHARS = 30


def pump(n=6):
    for _ in range(n):
        app.processEvents()


def tmp(case) -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, d, True)
    return d


def drawings(root):
    """Deux carrés et un rond (vdz), lus par l'index."""
    from vectordrive.io import registry
    for name, path in (('carre.vdz', geom.rect(0, 0, 20, 20)), ('carre2.vdz', geom.rect(5, 5, 40, 40)),
                       ('rond.vdz', geom.circle((0, 0), 15))):
        doc = Document()
        doc.add(Shape(path=geom.Path([path]), tool=1))
        registry.save_document(doc, str(root / name))
    return root


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        cls.w.resize(1400, 900)
        cls.w.show()
        pump()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        for t in cls.w.docs:
            t.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def setUp(self):
        self.dock = getattr(self.w, 'dock_shapes', None)
        self.assertIsNotNone(self.dock, BEFORE)
        from vectordrive.core import shape_index as SI
        from vectordrive.ui import shape_search as SS
        self.SI, self.SS = SI, SS
        self.idx = SI.ShapeIndex(tmp(self) / 'formes_index.json')
        p = mock.patch.object(SS, 'index', lambda: self.idx)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.forget)

    def forget(self):
        w = self.w
        if not self.dock.isHidden():
            w.columns.close(self.dock)                   # (masqué : ses réglages écrits, retirés juste après)
        pump()
        job = getattr(w, '_shape_job', None)
        if job is not None:
            job.cancel()
            job.wait(10)
            w._shape_job = None
        st = w.settings
        for k in list(st.allKeys()):                     # ses réglages, et ceux des autres panneaux qui le citent
            v = str(st.value(k, '') or '') if k.startswith(PREFIX) else ''
            if k.startswith('formes/') or (k.startswith(PREFIX) and (
                    k.endswith('/formes') or v == 'formes' or v.startswith('formes|'))):
                st.remove(k)
        p = getattr(w, '_shape_panel', None)             # le panneau gardé : rien à écrire, les réglages relus
        if p is not None:
            p._dirty_keys.clear()
            p._load()
        pump()

    def panel(self, page='recherche'):
        p = self.w.shape_search_dialog(page)
        pump()
        return p

    # --- un panneau de colonne comme les autres -----------------------------------------------------------------
    def test_declared_like_the_others(self):
        from vectordrive.ui import columns as C
        d, w = self.dock, self.w
        self.assertIsInstance(d, QDockWidget)
        self.assertEqual(d.objectName(), 'formes', 'son nom : celui de ses réglages')
        self.assertTrue(any(x is d for x in w.columns.docks()), 'pris en charge par les colonnes')
        self.assertEqual(C.full_title(d), 'Dessins semblables')
        self.assertEqual(C.short_title(d), 'Formes', 'le libellé court de son onglet')
        self.assertEqual(C.TAB_ICONS.get('formes'), 'command_search', 'l’icône de son onglet : la loupe')
        self.assertIn('formes', C.ON_DEMAND, 'une colonne rouverte ne le fait pas paraître')
        self.assertEqual(list(d.titleBarWidget().buttons), ['plein', 'detacher', 'fermer'], 'la barre commune')
        self.assertTrue(d.features() & QDockWidget.DockWidgetFeature.DockWidgetFloatable, 'détachable')

    def test_commands_show_the_panel_once(self):
        from vectordrive.ui.fit import VScroll
        w, d = self.w, self.dock
        if w.columns.side(d) != 'droite':                # (un essai d'avant l'a mis à gauche) : à droite, comme neuf
            w.columns.move(d, 'droite', remember=False, show=False)
        w.A['shape_index'].trigger()
        pump()
        p = w._shape_panel
        self.assertTrue(d.isVisible(), 'montré par Fichier › Formes › Dossiers indexés')
        self.assertEqual(w.columns.state(d), ('droite', None), 'la première fois : son onglet à droite')
        self.assertEqual(w.settings.value(PREFIX + 'place/formes'), 'droite', 'sa colonne retenue')
        self.assertIsInstance(d.widget(), VScroll, 'il défile en hauteur')
        self.assertIs(d.widget().widget(), p)
        self.assertEqual(p.tabs.currentIndex(), 2, 'Dossiers indexés : l’onglet Index')
        w.A['shape_search'].trigger()
        pump()
        self.assertIs(w._shape_panel, p, 'jamais fait deux fois')
        self.assertEqual(p.tabs.currentIndex(), 0, 'Dessins semblables : l’onglet Recherche')
        self.assertEqual(len(w.findChildren(self.SS.ShapeSearchPanel)), 1)
        w.columns.close(d)
        pump()
        self.assertTrue(d.isHidden())
        w.columns.move(d, 'gauche')                      # ailleurs : remontré là
        pump()
        w.columns.close(d)
        self.assertIs(self.panel('index'), p)
        self.assertEqual(w.columns.side(d), 'gauche', 'remontré à la place qu’on lui a donnée')

    def test_all_panels_table_and_common_menu(self):
        from vectordrive.ui.columns import PanelRows
        w, d = self.w, self.dock
        rows = PanelRows(w.columns)
        self.addCleanup(rows.deleteLater)
        self.assertIn('formes', rows.choices, 'dans « Tous les panneaux »')
        rows.choose(d, 'gauche')
        pump()
        self.assertFalse(d.isHidden())
        self.assertEqual(w.columns.side(d), 'gauche')
        self.assertIsNotNone(w._shape_panel, 'son contenu fait à sa première apparition')
        m = w.columns.menu(d)
        self.addCleanup(m.deleteLater)
        texts = [a.text() for a in m.actions()]
        for t in ('Seul à gauche', 'Seul à droite', 'Masquer'):
            self.assertIn(t, texts)
        self.assertIn('Tous les panneaux', texts)
        rows2 = PanelRows(w.columns)
        self.addCleanup(rows2.deleteLater)
        rows2.choose(d, 'masque')
        pump()
        self.assertTrue(d.isHidden())

    def test_right_click_on_its_lists(self):
        w = self.w
        p = self.panel()
        f = tmp(self) / 'carre.vdz'
        f.write_bytes(b'')
        rec = {'path': str(f), 'w': 20.0, 'h': 20.0, 'contours': 1, 'sketch': [[0, 0, 255, 0, 255, 255, 0, 0]]}
        p.results.clear()
        p._add_row(97.0, rec)
        pump()
        it = p.results.topLevelItem(0)
        at = p.results.visualItemRect(it).center()
        m = p.results_menu(at, exec_menu=False)
        self.addCleanup(m.deleteLater)
        texts = [a.text() for a in m.actions()]
        self.assertIn('Ouvrir', texts)
        sub = m.findChild(QMenu, 'disposition')
        self.assertIsNotNone(sub, '« Disposition › » au bas de son menu')
        self.assertIn('Seul à droite', [a.text() for a in sub.actions()])
        with mock.patch.object(w, 'open_path', return_value=True) as op:
            next(a for a in m.actions() if a.text() == 'Ouvrir').trigger()
        op.assert_called_once_with(str(f))
        empty = QPoint(5, p.results.viewport().height() - 3)
        self.assertIsNone(p.results.itemAt(empty))
        m2 = p.results_menu(empty, exec_menu=False)
        self.assertIsNotNone(m2, 'zone vide : le menu du panneau')
        self.addCleanup(m2.deleteLater)
        self.assertIn('Seul à gauche', [a.text() for a in m2.actions()])
        root = tmp(self)
        p.show_page('index')
        self.assertTrue(p.add_folder(str(root)))
        pump()
        item = p.folder_list.item(0)
        m3 = p.folders_menu(p.folder_list.visualItemRect(item).center(), exec_menu=False)
        self.addCleanup(m3.deleteLater)
        texts = [a.text() for a in m3.actions()]
        self.assertIn('Ajouter des dossiers…', texts)          # (round form3 : plusieurs d'un coup)
        self.assertIsNotNone(m3.findChild(QMenu, 'disposition'))
        next(a for a in m3.actions() if a.text() == 'Retirer').trigger()
        self.assertEqual(p.current_folders(), [], 'retiré par son menu')
        self.assertEqual(self.SS.folders(w.settings), [])
        alone = self.SS.ShapeSearchPanel(w)              # hors d'une colonne : pas de « Disposition »
        alone.setParent(None)                            # (plus enfant de la fenêtre)
        self.addCleanup(alone.deleteLater)
        alone._add_row(97.0, rec)
        alone.resize(600, 500)
        alone.show()
        pump()
        m4 = alone.results_menu(alone.results.visualItemRect(alone.results.topLevelItem(0)).center(),
                                exec_menu=False)
        self.addCleanup(m4.deleteLater)
        self.assertIsNone(m4.findChild(QMenu, 'disposition'))
        self.assertIsNone(alone.results_menu(QPoint(5, alone.results.viewport().height() - 3), exec_menu=False))
        alone.hide()

    # --- une colonne étroite ------------------------------------------------------------------------------------
    def test_narrow_layout_folds_and_never_widens(self):
        try:
            Panel_ = self.SS.ShapeSearchPanel
        except AttributeError as ex:
            raise AssertionError(BEFORE_NARROW) from ex
        p = Panel_(self.w)
        self.addCleanup(p.deleteLater)
        limit = NARROW_CHARS * p.fontMetrics().averageCharWidth()
        self.assertTrue(p.narrow, 'replié d’office : jamais plus large que sa colonne à sa première apparition')
        long = 'C:/serveur/' + 'dossier_au_nom_sans_espace_' * 12
        p.details.setText(long)
        p.status.setText(long)
        p.index_status.setText(long)
        p.folder_list.addItem(long)
        for src in ('selection', 'fichier', 'criteres'):
            p.source.setCurrentIndex(p.source.findData(src))
            self.assertLessEqual(p.minimumSizeHint().width(), limit, (BEFORE_NARROW, src))
        p.source.setCurrentIndex(p.source.findData('selection'))
        p.setParent(None)
        p.resize(limit, 700)
        p.show()
        pump()
        self.assertTrue(p.narrow)
        self.assertEqual(p.body.direction(), QBoxLayout.Direction.TopToBottom, 'l’aperçu sous les résultats')
        self.assertTrue(all(p.results.isColumnHidden(c) for c in self.SS.WIDE_COLUMNS), 'Dimensions, Contours, Dossier')
        self.assertFalse(p.results.isColumnHidden(1), 'le nom reste')
        self.assertLessEqual(p.preview.width(), p.width() // 3 + 1, 'l’aperçu : au plus le tiers de la largeur')
        p.resize(3 * self.SS.FOLD_PX, 700)
        pump()
        self.assertFalse(p.narrow, 'large : comme l’était la fenêtre')
        self.assertEqual(p.body.direction(), QBoxLayout.Direction.LeftToRight)
        self.assertFalse(any(p.results.isColumnHidden(c) for c in self.SS.WIDE_COLUMNS))
        self.assertEqual(p.preview.width(), self.SS.PREVIEW_PX)
        p.resize(limit, 700)
        pump()
        self.assertTrue(p.narrow, 'replié de nouveau')
        p.hide()
        rec = {'path': str(tmp(self) / 'carre.vdz'), 'w': 20.0, 'h': 10.5, 'contours': 3, 'sketch': []}
        p._add_row(80.0, rec)
        p._preview(p.results.topLevelItem(0))
        text = p.details.text()
        self.assertIn('3 contours', text, 'les colonnes retirées : dites sous l’aperçu')
        self.assertIn(str(pathlib.Path(rec['path']).parent), text)
        self.panel()
        dock_min = self.dock.widget().minimumSizeHint().width()   # (le VScroll : le panneau et sa barre de défilement)
        self.assertLessEqual(dock_min, limit + 40, 'dans sa colonne non plus')

    # --- la mise à jour de l'index, panneau masqué ----------------------------------------------------------------
    def test_update_goes_on_while_hidden(self):
        w, d = self.w, self.dock
        root = drawings(tmp(self))
        self.SS.set_folders(w.settings, [str(root)])
        p = self.panel('index')
        self.assertEqual(p.current_folders(), [str(root)], 'remontré : ses réglages relus')
        gate, entered = threading.Event(), threading.Event()

        def reader(path):
            entered.set()
            gate.wait(20)
            return self.SI.read_drawing(path)
        self.assertTrue(p.start_update(reader=reader))
        self.assertTrue(entered.wait(20))
        job = w._shape_job
        w.columns.close(d)
        pump()
        self.assertTrue(d.isHidden())
        self.assertTrue(job.running, 'la mise à jour continue, panneau masqué')
        self.assertTrue(p.timer.isActive(), 'son avancement suivi')
        gate.set()
        self.assertTrue(job.wait(60))
        p._poll()
        self.assertFalse(job.result['annule'])
        self.assertIn('Index à jour', p.index_status.text())
        self.assertEqual(self.idx.summary()['files'], 3)
        self.assertIs(self.panel('index'), p, 'remontré : le même')
        self.assertTrue(p.update_b.isEnabled())

    # --- retenu ------------------------------------------------------------------------------------------------
    def test_settings_kept_when_hidden_and_read_again(self):
        w, d = self.w, self.dock
        p = self.panel('ressemblance')
        p.threshold.setValue(42)
        p.inv['mirror'].setChecked(False)
        w.columns.close(d)                               # masqué : retenu
        pump()
        m = self.SS.match(w.settings)
        self.assertEqual((m.threshold, m.mirror), (42.0, False))
        other = tmp(self)
        self.SS.set_folders(w.settings, [str(other)])    # changé ailleurs (une autre fenêtre) pendant qu'il est masqué
        self.assertIs(self.panel('index'), p)
        self.assertEqual(p.current_folders(), [str(other)])
        p.show_page('ressemblance')
        pump()
        p.inv['mirror']._vd_label.mouseReleaseEvent(       # un clic sur le libellé d'une case : cochée
            _release(p.inv['mirror']._vd_label))
        self.assertTrue(p.inv['mirror'].isChecked())

    def test_session_layout_brings_it_back(self):
        w, d = self.w, self.dock
        p = self.panel()
        state = w.saveState()
        w.columns.close(d)
        pump()
        self.assertTrue(d.isHidden())
        w.restoreState(state)                            # la disposition d'une session
        pump()
        self.assertFalse(d.isHidden(), 'remis par la session')
        self.assertIs(w.shape_panel(), p)
        self.assertIs(d.widget().widget(), p)

    # --- relecture du 28/11 : réglages d'une autre fenêtre jamais écrasés, Entrée, poste neuf ----------------------
    def test_enter_searches_from_any_field(self):
        from PySide6.QtTest import QTest
        p = self.panel()
        p.source.setCurrentIndex(p.source.findData('criteres'))
        pump()
        for field in (p.c_wmin, p.c_nmax, p.c_text, p.file):
            with mock.patch.object(p, 'search') as go:
                QTest.keyClick(field, Qt.Key.Key_Return)
            self.assertEqual(go.call_count, 1, ('avant : Entrée dans un nombre des critères ne cherchait pas',
                                                type(field).__name__))
        p.show_page('index')
        with mock.patch.object(p, 'search') as go:
            QTest.keyClick(p.formats, Qt.Key.Key_Return)
        go.assert_not_called()

    def test_enter_on_a_button_clicks_it(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton
        p = self.panel()
        p.source.setCurrentIndex(p.source.findData('fichier'))
        pump()
        browse = p.file_row.findChild(QPushButton)
        open_b = next(b for b in p.findChildren(QPushButton) if b.text() == 'Ouvrir')
        with mock.patch.object(p, 'search') as go, mock.patch.object(p, 'browse_file') as br, \
                mock.patch.object(p, 'open_result') as op:
            QTest.keyClick(browse, Qt.Key.Key_Return)
            QTest.keyClick(open_b, Qt.Key.Key_Return)
            go.assert_not_called()
            QTest.keyClick(p.go, Qt.Key.Key_Return)
        br.assert_called_once_with()
        op.assert_called_once()
        self.assertEqual(go.call_count, 1, 'Chercher : cliqué une fois')

    def test_only_the_settings_changed_here_are_written(self):
        w, d = self.w, self.dock
        p = self.panel()
        p.source.setCurrentIndex(p.source.findData('criteres'))     # seule la source changée ici
        w.settings.setValue(self.SS.KEY_PARAMS, '{"points": 40}')   # une autre fenêtre : l'indexation
        w.settings.setValue(self.SS.KEY_EXTS, '.dxf')
        w.columns.close(d)
        pump()
        self.assertEqual(w.settings.value(self.SS.KEY_SOURCE), 'criteres')
        self.assertEqual(self.SS.params(w.settings).points, 40, 'avant : tous les réglages réécrits')
        self.assertEqual(self.SS.exts(w.settings), ('.dxf',))
        self.assertIsNone(w.settings.value(self.SS.KEY_MATCH), 'jamais changée ici : jamais écrite')

    def test_folders_from_the_settings(self):
        w = self.w
        a, b, c = tmp(self), tmp(self), tmp(self)
        self.SS.set_folders(w.settings, [str(a)])
        p = self.panel('index')
        self.assertEqual(p.current_folders(), [str(a)])
        self.SS.set_folders(w.settings, [str(b)])        # une autre fenêtre : A retiré, B ajouté
        self.assertTrue(p.add_folder(str(c)))
        self.assertEqual(self.SS.folders(w.settings), [str(b), str(c)], 'A ne revient pas')
        self.assertEqual(p.current_folders(), [str(b), str(c)])
        self.SS.set_folders(w.settings, [str(a), str(b), str(c)])
        p.folder_list.setCurrentRow(1)                   # (C, montré à la 2e ligne)
        self.assertTrue(p.remove_folder())
        self.assertEqual(self.SS.folders(w.settings), [str(a), str(b)])
        self.assertTrue(p.isVisible())
        w.columns.close(self.dock)
        pump()
        self.SS.set_folders(w.settings, [str(b)])        # masqué : changé ailleurs
        self.dock.setVisible(True)                       # remontré autrement que par Fichier › Formes : relu
        pump()
        self.assertEqual(p.current_folders(), [str(b)])
        w.columns.close(self.dock)                       # masqué sans rien de changé ici : rien d'écrit
        pump()
        self.SS.set_folders(w.settings, [str(c)])
        p._dock_shown(False)
        self.assertEqual(self.SS.folders(w.settings), [str(c)], 'avant : des réglages périmés réécrits')

    def test_new_window_hidden_and_close_keeps_other_windows_settings(self):
        from vectordrive.ui.columns import USED_KEYS
        from vectordrive.ui.main_window import MainWindow
        st = self.w.settings
        fresh = [k for k in USED_KEYS if not st.contains(k)]    # (écrits à la fermeture : retirés ensuite)
        self.addCleanup(lambda: [st.remove(k) for k in fresh])
        w2 = MainWindow()
        try:
            d2 = w2.dock_shapes
            self.assertTrue(d2.isHidden(), 'masqué d’office sur un poste neuf')
            self.assertIsNone(getattr(w2, '_shape_panel', None), 'son contenu pas encore fait')
            w2.show()
            pump()
            self.assertTrue(d2.isHidden())
            p2 = w2.shape_search_dialog('ressemblance')
            pump()
            p2.threshold.setValue(33)
            w2.columns.close(d2)                         # masqué : retenu
            pump()
            self.assertEqual(self.SS.match(w2.settings).threshold, 33.0)
            other = tmp(self)
            self.SS.set_folders(w2.settings, [str(other)])   # une autre fenêtre, ensuite
            w2.settings.setValue(self.SS.KEY_MATCH, '{"threshold": 77.0}')
            w2.modified = False
            for t in w2.docs:
                t.modified = False
            w2.close()                                   # masqué : rien d'écrit à la fermeture
            pump()
            self.assertEqual(self.SS.folders(w2.settings), [str(other)], 'avant : les dossiers d’avant revenaient')
            self.assertEqual(self.SS.match(w2.settings).threshold, 77.0)
            self.assertTrue(p2._closed, 'plus rien d’écrit ensuite')
        finally:
            w2.modified = False
            if w2.isVisible():
                w2.close()
            w2.deleteLater()
            pump()


def child():
    """Dans un processus à part : le panneau montré et changé, la fenêtre fermée sans être détruite, puis la fin —
    Qt masque alors ses panneaux (round 1185)."""
    import json
    from vectordrive.ui import shape_search as SS
    from vectordrive.ui.main_window import MainWindow
    w = MainWindow()
    w.show()
    pump()
    p = w.shape_search_dialog('ressemblance')
    pump()
    p.threshold.setValue(33)
    w.modified = False
    w.close()
    pump()
    print('seuil', SS.match(w.settings).threshold, flush=True)
    p.threshold.setValue(44)                             # changé après la fermeture : jamais écrit (`_closed`)
    w.settings.setValue(SS.KEY_MATCH, json.dumps({'threshold': 77.0}))   # une autre fenêtre, après la fermeture
    w.settings.sync()
    KEEP.append(w)                                       # détruite par l'interpréteur à sa fin
    print('fin', flush=True)


KEEP = []


class EndOfApplication(unittest.TestCase):
    def test_closed_window_writes_nothing_at_the_end(self):
        from PySide6.QtCore import QSettings
        root = str(pathlib.Path(__file__).resolve().parents[1])
        work = tmp(self)
        env = dict(os.environ)
        for k, v in (('VECTORDRIVE_SETTINGS', 'reglages.ini'), ('VECTORDRIVE_CACHE', ''),
                     ('VECTORDRIVE_SESSION', 'session'), ('VECTORDRIVE_TOOLS', 'outils/tools.json'),
                     ('VECTORDRIVE_SESSION_TEMP', 'sessions'), ('VECTORDRIVE_CAM_TEMPLATES', 'modeles_fao'),
                     ('VECTORDRIVE_BIBLIOTHEQUE', 'bibliotheque'), ('LOCALAPPDATA', 'lad')):
            env[k] = str(work / v) if v else str(work)
        env.update(QT_QPA_PLATFORM='offscreen', VECTORDRIVE_NO_PLUGINS='1', VECTORDRIVE_NO_TYPEEDIT='1',
                   PYTHONIOENCODING='utf-8')
        r = subprocess.run([sys.executable, '-X', 'faulthandler', '-m', 'tests.test_round1190', 'enfant'], cwd=root,
                           env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=600)
        self.assertIn('fin', r.stdout, r.stderr[-2000:])
        self.assertIn('seuil 33.0', r.stdout, 'montré : ses changements retenus à la fermeture')
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertNotIn('Traceback', r.stderr)
        self.assertNotIn('RuntimeError', r.stderr)
        got = QSettings(str(work / 'reglages.ini'), QSettings.Format.IniFormat).value('formes/ressemblance')
        self.assertIn('77', str(got), 'avant : réécrit pendant la destruction de la fenêtre')


def _release(label):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    pos = QPointF(2, 2)
    return QMouseEvent(QEvent.Type.MouseButtonRelease, pos, label.mapToGlobal(pos), Qt.MouseButton.LeftButton,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)


if __name__ == '__main__' and sys.argv[1:] == ['enfant']:
    child()
elif __name__ == '__main__':
    unittest.main()
