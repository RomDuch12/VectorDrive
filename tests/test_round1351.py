"""Round rdebug (14/12 : « invest debug improve ») — défauts ouverts de l'enquête du 12/12 :
- Espace lance (et arrête) la lecture des parcours depuis la vue 3D (le parent de la vue est un QSplitter) ;
- une bascule de thème ne refait plus le style Fusion (il repolissait chaque widget) ; palette juste ;
- journal des demandes : les demandes mises de côté réinscrites par un bouton, dans l'ordre, jamais deux fois ;
- une boîte .mbox / .mailcraft (ou une boîte Thunderbird sans extension) glissée sur le plan de travail : la liste
  de ses messages, comme « Demande depuis MailCraft… » ;
- essais instables : 1163 laissait le bouton gauche appuyé pour Qt (l'alarme FAO de 1122 attendait qu'il soit
  relâché) ; 1180 comptait sur une minuterie de 0,3 s, perdue sous charge.
Tout dans des dossiers temporaires ; aucune fenêtre modale réelle (fonctions remplacées)."""
import json
import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdebug.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyleFactory  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.io import mail_log as MLG  # noqa: E402


def entry(n: int) -> dict:
    """Une demande du journal, fabriquée."""
    return {'v': 1, 'id': f'mid:essai-{n}@exemple-essai.test', 'traite': f'2026-12-14 09:0{n}', 'technicien': 'essai',
            'poste': 'POSTE-ESSAI', 'client': f'Client essai {n}', 'objet': f'Plaque {n}'}


def aside(spool: str, n: int = 3) -> list:
    """`n` lignes mises de côté (journal changé dans F10), comme les laisse `retry`."""
    rows = [{'journal': 'X:/ancien/' + MLG.FILE, 'entree': entry(i), 'quand': time.time(), 'cle': f'k{i}'}
            for i in range(1, n + 1)]
    pathlib.Path(MLG.dropped_path(spool)).write_text(''.join(json.dumps(r) + '\n' for r in rows), 'utf-8')
    return rows


def cut_file(spool: str) -> bytes:
    """Le fichier des mises de côté après une panne : la demande 1, la 2 coupée en pleine écriture puis la 3 collée
    derrière elle (une ligne illisible), une ligne sans demande, la demande 4. Rend les octets des deux lignes
    illisibles, ceux qu'un rejeu doit garder."""
    rec = [json.dumps({'journal': 'X:/ancien/' + MLG.FILE, 'entree': entry(i), 'quand': time.time(), 'cle': f'k{i}'})
           for i in range(1, 5)]
    bad = (rec[1][:40] + rec[2] + '\n' + json.dumps({'journal': 'X', 'cle': 'k9'}) + '\n').encode('utf-8')
    pathlib.Path(MLG.dropped_path(spool)).write_bytes((rec[0] + '\n').encode('utf-8') + bad +
                                                       (rec[3] + '\n').encode('utf-8'))
    return bad


class Window(unittest.TestCase):
    """Une fenêtre principale jamais montrée, partagée."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        if not cls.w.docs:
            cls.w.new_document()

    @classmethod
    def tearDownClass(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix='rdebug_'))

    # --- Espace dans la vue 3D --------------------------------------------------------------------------------------
    def test_space_plays_from_the_3d_view(self):
        from vectordrive.ui.view3d import Panel3D
        p = Panel3D(self.w)
        try:
            p.show()
            p.player.setVisible(True)                                         # des parcours chargés
            app.processEvents()
            self.assertIsNot(p.view.parent(), p)                              # la vue est dans le QSplitter
            NO, CTRL = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier
            with mock.patch.object(p.player, 'command') as cmd:
                p.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, NO))
                cmd.assert_called_once_with('lecture')                        # avant : jamais (parent sans lecteur)
                p.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, NO, ' ', True))
                p.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, CTRL))
                p.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space,
                                               Qt.KeyboardModifier.ShiftModifier))
            cmd.assert_called_once_with('lecture')                            # gardée appuyée, Ctrl, Maj : rien
            p.player.setVisible(False)                                        # rien à lire : Espace ne lance rien
            with mock.patch.object(p.player, 'command') as cmd:
                p.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space,
                                               Qt.KeyboardModifier.NoModifier))
            cmd.assert_not_called()
        finally:
            p.close()
            p.deleteLater()
            app.processEvents()

    # --- thème --------------------------------------------------------------------------------------------------
    def test_theme_switch_keeps_the_fusion_style(self):
        w = self.w
        self.addCleanup(w.settings.remove, 'vue/theme')
        self.addCleanup(w.set_dark, False)
        if str(app.style().name()).lower() != 'fusion':
            app.setStyle('Fusion')
        style = app.style()
        from PySide6.QtWidgets import QLabel
        top = QLabel('sans parent')                                           # un panneau détaché, une note FAO :
        top.setStyleSheet('background: palette(window); color: palette(text);')   # feuille à palette(…)
        top.resize(120, 30)
        top.show()
        self.addCleanup(top.deleteLater)
        self.addCleanup(top.close)
        app.processEvents()

        def shade():
            app.processEvents()
            return top.grab().toImage().pixelColor(3, 3).lightness()
        with mock.patch.object(QApplication, 'setStyle') as made:
            w.set_dark(True)
            dark = app.palette().color(QPalette.ColorRole.Window).lightness()
            self.assertLess(shade(), 128, 'relecture : la fenêtre sans parent suit le thème sombre')
            w.set_dark(False)
            light = app.palette().color(QPalette.ColorRole.Window).lightness()
            self.assertGreater(shade(), 128)
        self.assertEqual(made.call_count, 0, 'avant : le style Fusion refait à chaque bascule (chaque widget repoli)')
        self.assertIs(app.style(), style)
        self.assertLess(dark, 128)                                            # la palette suit toujours le thème
        self.assertGreater(light, 128)
        other = [k for k in QStyleFactory.keys() if k.lower() != 'fusion']
        if other:                                                             # un autre style : Fusion remis
            app.setStyle(other[0])
            w.set_dark(False)
            self.assertEqual(str(app.style().name()).lower(), 'fusion')

    # --- journal des demandes : rejouer les lignes mises de côté --------------------------------------------------
    def test_journal_window_replays_the_set_aside_requests(self):
        from vectordrive.ui.mail_import import show_journal
        spool = str(self.dir / 'donnees' / MLG.SPOOL)
        os.makedirs(os.path.dirname(spool))
        aside(spool, 3)
        self.w.settings.setValue(MLG.SETTING, str(self.dir / 'partage'))
        self.addCleanup(self.w.settings.remove, MLG.SETTING)
        journal = MLG.path_for(self.w.settings)
        self.assertTrue(MLG.append(journal, entry(9)))                        # déjà une demande au journal
        with mock.patch.object(MLG, 'spool_path', return_value=spool):
            dlg = show_journal(self.w, self.w.settings, exec_dialog=False)
            try:
                self.assertEqual(dlg.table.rowCount(), 1)
                self.assertIsNotNone(getattr(dlg, 'replay_button', None), 'avant : aucun bouton, jamais rejouées')
                self.assertFalse(dlg.replay_button.isHidden())
                dlg.replay_button.click()
                app.processEvents()
                self.assertEqual(dlg.table.rowCount(), 4)
                self.assertTrue(dlg.replay_button.isHidden())
                self.assertTrue(dlg.dropped.isHidden())
                self.assertIn('4 demande(s)', dlg.where.text())
            finally:
                dlg.deleteLater()
            self.assertEqual([e['id'] for e in MLG.read(journal)],
                             [entry(i)['id'] for i in (9, 1, 2, 3)])           # à la suite, dans leur ordre
            self.assertEqual(MLG.dropped(), [])
            dlg = show_journal(self.w, self.w.settings, exec_dialog=False)    # plus rien de côté : ni avis ni bouton
            try:
                self.assertIsNone(dlg.replay_button)
            finally:
                dlg.deleteLater()

    def test_journal_window_unreadable_lines_kept_and_said(self):
        """Relecture : une ligne coupée (panne) et une ligne sans demande ne sont jamais perdues ; l'avis le dit
        (pas « journal occupé ») et le bouton part quand il n'y a plus rien à réinscrire."""
        from vectordrive.ui.mail_import import show_journal
        spool = str(self.dir / 'donnees' / MLG.SPOOL)
        os.makedirs(os.path.dirname(spool))
        cut = cut_file(spool)
        self.w.settings.setValue(MLG.SETTING, str(self.dir / 'partage'))
        self.addCleanup(self.w.settings.remove, MLG.SETTING)
        journal = MLG.path_for(self.w.settings)
        with mock.patch.object(MLG, 'spool_path', return_value=spool):
            dlg = show_journal(self.w, self.w.settings, exec_dialog=False)
            try:
                self.assertIn('4 demande(s)', dlg.dropped.text())                # les lignes brutes, toutes
                self.assertFalse(dlg.replay_button.isHidden())
                self.assertEqual(dlg.replay(), (2, 0, 2))
                self.assertTrue(dlg.replay_button.isHidden())                    # rien de plus à réinscrire
                self.assertFalse(dlg.dropped.isHidden())
                self.assertIn('2 ligne(s) illisible(s)', dlg.dropped.text())
                self.assertNotIn('occupé', dlg.dropped.text())
            finally:
                dlg.deleteLater()
        self.assertEqual([e['id'] for e in MLG.read(journal)], [entry(i)['id'] for i in (1, 4)])
        self.assertEqual(pathlib.Path(MLG.dropped_path(spool)).read_bytes(), cut)   # gardées octet pour octet

    # --- une boîte aux lettres glissée sur le plan de travail ------------------------------------------------------
    def test_a_dropped_mailbox_lists_its_messages(self):
        mbox = self.dir / 'export.mbox'
        mbox.write_bytes(b'From essai@exemple-essai.test Mon Dec 14 09:00:00 2026\nSubject: essai\n\nBonjour\n')
        mc = self.dir / 'boite.mailcraft'
        mc.write_bytes(b'\0' * 16)
        inbox = self.dir / 'Inbox'                                            # Thunderbird : sans extension
        inbox.write_bytes(mbox.read_bytes())
        dotted = self.dir / 'Clients.2024'                                    # Thunderbird : nom à point
        dotted.write_bytes(mbox.read_bytes())
        empty = self.dir / 'Vide'                                             # Thunderbird : boîte vide, son index
        empty.write_bytes(b'')
        (self.dir / 'Vide.msf').write_bytes(b'// <!-- <mdb:mork:z v="1.4"/> -->')
        other = self.dir / 'notes'                                            # sans extension, pas une boîte
        other.write_bytes(b'rien')
        lone = self.dir / 'seul'                                              # vide, sans index : pas une boîte
        lone.write_bytes(b'')
        svg = self.dir / 'From.svg'                                           # un format lu : jamais une boîte
        svg.write_bytes(b'From <svg xmlns="http://www.w3.org/2000/svg"/>')
        with mock.patch('vectordrive.ui.mailcraft_dialog.import_from_mailcraft', return_value=None) as imp, \
                mock.patch('PySide6.QtWidgets.QMessageBox.critical') as crit, \
                mock.patch.object(self.w, '_offer_oda', return_value=False):
            for p in (mbox, mc, inbox, dotted, empty):
                imp.reset_mock()
                self.w._file_dropped(str(p), 0.0, 0.0)
                imp.assert_not_called()                                       # après le dépôt : la fenêtre qui
                app.processEvents()                                           # glisse n'attend pas
                self.assertEqual(imp.call_count, 1, f'avant : {p.name} lu comme un dessin (« Import impossible »)')
                self.assertEqual(imp.call_args.kwargs['params']['boite'], str(p))
            crit.assert_not_called()
            imp.reset_mock()
            for p in (other, lone, svg):
                self.w._file_dropped(str(p), 0.0, 0.0)                        # le reste : l'import d'avant
                app.processEvents()
            imp.assert_not_called()


class SetAside(unittest.TestCase):
    """`mail_log.replay_dropped` seul : ordre, journal occupé, doublons, passage de `retry` en cours."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix='rdebug_'))
        self.spool = str(self.dir / MLG.SPOOL)
        self.journal = str(self.dir / 'partage' / MLG.FILE)

    def ids(self):
        return [e['id'] for e in MLG.read(self.journal)]

    def test_busy_journal_keeps_everything_in_order(self):
        aside(self.spool, 3)
        lock = pathlib.Path(self.journal + MLG.LOCK)
        lock.parent.mkdir(parents=True)
        lock.write_text('autre poste')
        before = pathlib.Path(MLG.dropped_path(self.spool)).read_bytes()
        self.assertEqual(MLG.replay_dropped(self.journal, self.spool, wait=0.1), (0, 3, 0))
        self.assertEqual(pathlib.Path(MLG.dropped_path(self.spool)).read_bytes(), before)   # pas touché
        lock.unlink()
        self.assertEqual(MLG.replay_dropped(self.journal, self.spool), (3, 0, 0))
        self.assertEqual(self.ids(), [entry(i)['id'] for i in (1, 2, 3)])
        self.assertFalse(os.path.exists(MLG.dropped_path(self.spool)))
        self.assertEqual(MLG.replay_dropped(self.journal, self.spool), (0, 0, 0))

    def test_never_written_twice(self):
        aside(self.spool, 2)
        self.assertTrue(MLG.append(self.journal, entry(1)))                   # un passage coupé l'avait écrite
        self.assertEqual(MLG.replay_dropped(self.journal, self.spool), (2, 0, 0))
        self.assertEqual(self.ids(), [entry(i)['id'] for i in (1, 2)])

    def test_a_retry_pass_running_does_nothing(self):
        aside(self.spool, 2)
        turn = MLG._lock(self.spool + MLG.RETRY, 0)
        self.assertIsNotNone(turn)
        try:
            self.assertEqual(MLG.replay_dropped(self.journal, self.spool), (0, 2, 0))
        finally:
            MLG._release(turn)
        self.assertEqual(self.ids(), [])

    def test_unreadable_lines_never_lost(self):
        """Relecture : ligne coupée par une panne (la suivante collée derrière) et ligne sans demande gardées."""
        bad = cut_file(self.spool)
        self.assertEqual(MLG.dropped_counts(self.spool), (2, 2))
        self.assertEqual(MLG.replay_dropped(self.journal, self.spool), (2, 0, 2))
        self.assertEqual(self.ids(), [entry(i)['id'] for i in (1, 4)])
        self.assertEqual(pathlib.Path(MLG.dropped_path(self.spool)).read_bytes(), bad)   # avant : effacées
        self.assertEqual(MLG.replay_dropped(self.journal, self.spool), (0, 0, 2))   # rien à faire, rien d'effacé
        self.assertEqual(pathlib.Path(MLG.dropped_path(self.spool)).read_bytes(), bad)

    def test_lines_added_by_retry_during_the_replay_kept(self):
        """Relecture : `retry` (verrou repris au bout de `STALE`) ajoute une ligne pendant le rejeu : gardée."""
        aside(self.spool, 2)
        late = {'journal': 'X:/autre/' + MLG.FILE, 'entree': entry(7), 'quand': time.time(), 'cle': 'k7'}
        real = MLG.append

        def append_then_retry_adds(path, e, **k):
            if e['id'] == entry(2)['id']:
                MLG._add_lines(MLG.dropped_path(self.spool), [late])
            return real(path, e, **k)
        with mock.patch.object(MLG, 'append', append_then_retry_adds):
            self.assertEqual(MLG.replay_dropped(self.journal, self.spool), (2, 0, 0))
        self.assertEqual([e['entree']['id'] for e in MLG.dropped(self.spool)], [entry(7)['id']])


class Flaky(unittest.TestCase):
    """Les deux essais instables, rejoués dans ce processus."""

    def run_one(self, name: str) -> unittest.TestResult:
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
        res = unittest.TestResult()
        suite.run(res)
        return res

    def test_1163_double_click_leaves_no_button_pressed(self):
        res = self.run_one('tests.test_round1163.Palette.test_a_folder_opens_once_on_a_double_click')
        self.assertEqual(res.testsRun, 1)
        self.assertTrue(res.wasSuccessful(), res.failures + res.errors)
        self.assertEqual(QApplication.mouseButtons(), Qt.MouseButton.NoButton,
                         'avant : le bouton gauche restait appuyé pour Qt ; l’alarme FAO (essai 1122) attendait')

    def test_1180_wait_survives_a_slow_start(self):
        from vectordrive import portable as P
        real, calls = P._adoption_lock, []

        def slow(*a, **k):                                                    # un poste chargé : 0,5 s avant le
            if not calls:                                                     # premier essai du verrou
                time.sleep(0.5)
            calls.append(1)
            return real(*a, **k)
        with mock.patch.object(P, '_adoption_lock', slow), \
                mock.patch.multiple(P, WAITED=P.WAITED, BUSY=P.BUSY, FORCED=P.FORCED):   # rendus (essai 889)
            res = self.run_one('tests.test_round1180.Forward.test_after_waiting_never_asks_again_even_after_later')
        self.assertEqual(res.testsRun, 1)
        self.assertTrue(res.wasSuccessful(), 'avant : la minuterie de 0,3 s rendait le verrou avant le 1er essai')


if __name__ == '__main__':
    unittest.main()
