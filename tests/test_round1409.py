"""Round « rassist » (demande du 19/12 : « Assistant IA : ne doit pas être bloqué par des fenetres ou popup comme c'est
le cas avec BaT ouvert dans d'autres onglets »).
Une fenêtre ouverte dans un autre onglet (BAT, options, question, fichier à ouvrir) n'arrête plus l'assistant, et le
travail de l'utilisateur revient tel quel ; sur son propre dessin, elle ne retient que ce qui le change ; une fenêtre
ouverte par une commande de l'assistant est refermée sans réponse (jamais Oui) et dite ; un calcul en cours est attendu.

Les fenêtres sont ici vraiment attendues (`exec`), c'est le sujet : un gardien les ferme toutes au bout de quelques
secondes, pour qu'un échec ne bloque jamais les essais. Aucun réseau : un modèle simulé."""
import json
import os
import tempfile
import threading
import time
import unittest
import weakref
from unittest import mock

import tests  # noqa: F401 — réglages, données et clés des essais, jamais ceux du poste

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rassist.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QInputDialog, QLabel, QLineEdit,  # noqa: E402
                               QMenu, QMessageBox, QPushButton, QVBoxLayout)

app = QApplication.instance() or QApplication([])

from vectordrive.agent.protocol import ToolError  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

YES = QMessageBox.StandardButton.Yes
GUARD_S = 12


def reply(text):
    return {'choices': [{'message': {'role': 'assistant', 'content': text}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 5}}


def call(name, args, k='k1'):
    return {'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': k, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]},
        'finish_reason': 'tool_calls'}], 'usage': {'prompt_tokens': 10, 'completion_tokens': 5}}


def square(x, y, side=10):
    return Shape(path=geom.Path([geom.rect(x, y, side, side)]), tool=1)


def question(parent, title, text, buttons=YES | QMessageBox.StandardButton.No, default=None):
    """`QMessageBox.question`, que `tests` remplace par une erreur pour que rien n'attende : la même, attendue."""
    m = QMessageBox(QMessageBox.Icon.Question, title, text, buttons, parent)
    if default is not None:
        m.setDefaultButton(default)
    m.exec()
    return m.standardButton(m.clickedButton()) if m.clickedButton() is not None else None


def shown():
    return [x for x in app.topLevelWidgets() if x.isVisible() and (x.isModal() or isinstance(x, QMenu))]


class Hand(QObject):
    """La main de l'utilisateur : une action toutes les `ms`, même pendant un calcul (pas un `QTimer` : ceux de
    l'application attendent la fin de l'outil)."""

    def __init__(self, acts, ms=40):
        super().__init__()
        self.acts = list(acts)
        self.startTimer(ms)

    def timerEvent(self, ev):                                               # noqa: N802 — API Qt
        if self.acts:
            self.acts.pop(0)()
        else:
            self.killTimer(ev.timerId())


def spin(seconds=0.15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)


class Base(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {})
        env.start()
        self.addCleanup(env.stop)
        for v in ('MISTRAL_API_KEY', 'ANTHROPIC_API_KEY', 'OPENAI_API_KEY'):
            os.environ.pop(v, None)
        from vectordrive.agent import keys
        from vectordrive.ui.main_window import MainWindow
        self.keys = keys
        self.w = w = MainWindow()
        if not w.docs:
            w.new_document()
        w.settings.remove('assistant/mode')
        self.p = w.show_assistant_panel()
        self.p.provider.setCurrentIndex(self.p.provider.findData('mistral'))
        self.p.mode.setCurrentIndex(self.p.mode.findData('avance'))
        self.forced = []                                                    # fermées par le gardien : un échec
        self.late = None
        self.guard = QTimer()
        self.guard.setInterval(50)
        self.guard.timeout.connect(self.watch)
        self.guard.start()
        self.addCleanup(self.clean)
        w.canvas.doc.add(square(0, 0))
        w.canvas.invalidate()
        self.a = w.docs[w.doc_index]                                        # l'onglet de l'assistant
        w.new_document()
        self.b = w.docs[w.doc_index]                                        # celui de l'utilisateur
        self.mine = square(50, 50, 5)
        w.canvas.doc.add(self.mine)
        w.canvas.invalidate()
        w.canvas.select([self.mine])
        self.bodies = []

    def watch(self):
        """Le gardien : une fenêtre encore là après `GUARD_S` secondes est fermée et notée."""
        if not shown():
            self.late = None
            return
        self.late = self.late or time.monotonic() + GUARD_S
        if time.monotonic() > self.late:
            for x in reversed(shown()):
                self.forced.append(x.windowTitle() or type(x).__name__)
                x.hide()

    def clean(self):
        self.p.wait(10)
        self.p.shutdown()
        self.guard.stop()
        self.keys.forget('mistral')
        self.w.agent_lock(None)
        self.w.settings.remove('assistant/mode')
        for t in self.w.docs:
            t.modified = False
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)              # ici, pas au milieu du calcul du suivant

    def count(self, tab):
        doc = self.w.canvas.doc if self.w.docs[self.w.doc_index] is tab else tab.doc
        return sum(len(L.items) for L in doc.layers)

    def during(self, opening, inside, close=True):
        """`opening()` ouvre une fenêtre et l'attend (comme un bouton de l'application, dans la boucle de celle-ci) ;
        `inside()` pendant ce temps ; puis la fenêtre est annulée (`close`). Rend ce que rend `opening`."""
        box, outer = {}, QEventLoop()

        def scene():
            if 'out' in box or 'error' in box:                              # rien ne s'est ouvert : fini
                return
            if not shown():                                                 # pas encore montrée
                QTimer.singleShot(20, scene)
                return
            try:
                box['windows'] = shown()
                box['inside'] = inside()
            except BaseException as ex:                                     # noqa: BLE001 — rendue à l'essai
                box['error'] = ex
            if close:
                for x in reversed(shown()):
                    x.close() if isinstance(x, (QMenu, QMessageBox)) else x.reject()

        def start():
            try:
                box['out'] = opening()
            except BaseException as ex:                                     # noqa: BLE001
                box['error'] = ex
            outer.quit()
        QTimer.singleShot(0, start)
        QTimer.singleShot(50, scene)
        outer.exec()
        self.assertEqual(self.forced, [], 'une fenêtre est restée : fermée par le gardien')
        if 'error' in box:
            raise box['error']
        return box.get('out')

    def threaded(self, tool, args, tab=None, wait=20):
        """Un outil appelé du fil de travail, sur l'onglet de l'assistant ; rend (textes, erreur)."""
        from vectordrive.agent.tools import ToolSet
        ts = ToolSet(self.w, run=self.p._runner([weakref.ref(tab or self.a)]), extended=True)
        got = {}

        def work():
            try:
                got['out'] = [c.get('text', '') for c in ts.call(tool, args)]
            except ToolError as ex:
                got['err'] = str(ex)
        th = threading.Thread(target=work, daemon=True)
        th.start()
        end = time.monotonic() + wait
        while th.is_alive() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        self.assertFalse(th.is_alive(), 'l’outil attend encore')
        return got.get('out'), got.get('err', '')

    def ask(self, text, answers, gate=None):
        self.keys.save('mistral', 'sk-essai')

        def send(body):
            if gate is not None:                                            # le modèle répond une fois la porte ouverte
                gate.wait(10)
            self.bodies.append(json.loads(json.dumps(body)))
            return answers.pop(0)
        self.p.client_for = lambda _p: send
        self.p.conv = None
        self.assertTrue(self.p.send(text))

    def command(self, key, slot):
        act = QAction(key, self.w)
        act.triggered.connect(lambda _=False: slot())
        self.w.A[key] = act
        self.addCleanup(self.w.A.pop, key, None)
        return act


class WindowsOfTheUser(Base):
    """Une fenêtre de l'utilisateur est ouverte."""

    def rect(self, x=30):
        return self.threaded('add_rectangle', {'x': x, 'y': 0, 'width': 10, 'height': 10})

    def test_bat_open_in_another_tab(self):
        """Le cas de la demande : le BAT ouvert dans un autre onglet pendant que l'assistant travaille dans le sien."""
        w, p = self.w, self.p
        w.switch_tab(w.docs.index(self.a))
        gate = threading.Event()

        def inside():
            from vectordrive.ui.batdialog import BatDialog
            bat = next(x for x in shown() if isinstance(x, BatDialog))
            gate.set()
            self.assertTrue(p.wait(20), 'la demande ne finit pas')
            app.processEvents()
            self.assertIs(bat.doc, self.b.doc)
            self.assertTrue(bat.isVisible(), 'la fenêtre de l’utilisateur reste ouverte')
            bat.edits['client'].setText('Client d’essai')
            bat.accept()
        before = self.count(self.a)
        self.ask('Ajoute un carré', [call('add_rectangle', {'x': 30, 'y': 0, 'width': 10, 'height': 10}),
                                     call('list_objects', {}, 'k2'), reply('Fait.')], gate)
        w.switch_tab(w.docs.index(self.b))
        w.canvas.select([self.mine])
        undo = len(w._undo)
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=('', '')):
            self.during(lambda: w.export_proof(wait=True), inside, close=False)
        told = [m['content'] for m in self.bodies[-1]['messages'] if m.get('role') == 'tool']
        self.assertEqual(len(told), 2)
        self.assertNotIn('Error', ' '.join(told), 'avant : « a dialog is open », l’assistant s’arrêtait')
        self.assertEqual(self.count(self.a), before + 1, 'son carré, dans son onglet')
        self.assertEqual((self.count(self.b), len(w._undo)), (1, undo), 'rien dans celui de l’utilisateur')
        self.assertIs(w.docs[w.doc_index], self.b)
        self.assertEqual(w.canvas.selection, [self.mine])
        from vectordrive.io import proof
        self.assertEqual(proof.doc_fields(self.b.doc).get('client'), 'Client d’essai', 'le BAT validé : son dessin')
        self.assertFalse(proof.doc_fields(self.a.doc).get('client'))

    def test_other_windows_in_another_tab(self):
        """Les options, une question, une fenêtre née d'une autre : rien de tout cela n'arrête l'assistant."""
        w = self.w

        def nested():
            first = QDialog(w)
            first.setWindowTitle('Devis')
            QTimer.singleShot(0, lambda: question(first, 'Devis', 'Remplacer ?'))
            return first.exec()
        cases = (lambda: w.options_dialog(), nested,
                 lambda: question(w, 'Essai', 'Continuer ?'),
                 lambda: QInputDialog.getText(w, 'Essai', 'Nom'))
        for k, opening in enumerate(cases):
            with self.subTest(k):
                before = self.count(self.a)
                seen = {}
                self.during(opening, lambda: seen.update(zip(('out', 'err'), self.rect())))
                self.assertEqual(seen['err'], '')
                self.assertEqual(self.count(self.a), before + 1)
                self.assertEqual(self.count(self.b), 1)
                self.assertEqual(w.canvas.selection, [self.mine])

    def test_window_on_its_own_drawing_holds_only_changes(self):
        """Sur le dessin de l'assistant : lire passe, changer est refusé avec le nom de la fenêtre ; F10 ne retient
        rien ; la fenêtre fermée, le changement passe."""
        from vectordrive.ui import assistant_panel as AP
        w = self.w
        w.switch_tab(w.docs.index(self.a))

        def form():
            d = QDialog(w)
            d.setWindowTitle('Décalage')
            return d.exec()

        def inside():
            out, err = self.threaded('list_objects', {})
            self.assertEqual(err, '')
            self.assertIn('bbox', out[0])
            _out, err = self.rect()
            self.assertIn('« Décalage »', err)
            self.assertIn('Reading tools still work', err)
        with mock.patch.object(AP, 'BUSY_WAIT_S', 0.3):
            self.during(form, inside)
            self.assertEqual(self.count(self.a), 1, 'rien de changé sous la fenêtre')
            self.during(w.options_dialog, lambda: self.assertEqual(self.rect()[1], ''))
        self.assertEqual(self.count(self.a), 2)
        self.assertEqual(self.rect(60)[1], '')

    def test_mcp_server_reads_under_a_window(self):
        """L'assistant branché par le serveur MCP agit sur le dessin affiché : même règle."""
        from vectordrive.agent.server import UiBridge

        def form():
            d = QDialog(self.w)
            d.setWindowTitle('Décalage')
            return d.exec()

        def inside():
            self.assertEqual(UiBridge.busy(changes=False), '')
            self.assertIn('« Décalage »', UiBridge.busy())
        self.during(form, inside)
        self.assertEqual(UiBridge.busy(), '')

    def test_a_calculation_is_waited_for(self):
        """Un calcul de l'utilisateur plus long que l'attente d'un geste : l'outil passe après, au lieu d'échouer."""
        from vectordrive.ui import assistant_panel as AP
        from vectordrive.ui import progress
        got, said = {}, []
        self.p.relay.status.connect(said.append)

        def work():
            from vectordrive.agent.tools import ToolSet
            ts = ToolSet(self.w, run=self.p._runner([weakref.ref(self.a)]))
            try:
                got['out'] = ts.call('add_rectangle', {'x': 30, 'y': 0, 'width': 10, 'height': 10})
                got['after'] = not progress.busy()
            except ToolError as ex:
                got['err'] = str(ex)
        th = threading.Thread(target=work, daemon=True)
        with mock.patch.object(AP, 'BUSY_WAIT_S', 0.2):
            progress.run(self.w, 'Essai', lambda: (th.start(), time.sleep(1.2)))
            self.assertEqual(self.count(self.a), 1, 'pas au milieu du calcul')
            end = time.monotonic() + 10
            while th.is_alive() and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.005)
        app.processEvents()
        self.assertEqual(got.get('err', ''), '')
        self.assertTrue(got['after'])
        self.assertEqual(self.count(self.a), 2)
        self.assertEqual(said, ['attend-calcul', 'repris'])

    def test_stop_while_waiting(self):
        """« Arrêter » pendant l'attente d'un calcul : l'outil renonce tout de suite."""
        from vectordrive.agent import windows
        with mock.patch.object(windows, 'check', side_effect=windows.Busy('occupé', 'calcul')):
            QTimer.singleShot(300, lambda: setattr(self.p, '_released', True))
            t0 = time.monotonic()
            self.assertEqual(self.rect()[1], 'occupé')
            self.assertLess(time.monotonic() - t0, 5)
        self.p._released = False

    def test_window_inside_one_undo_and_its_timers(self):
        """La fenêtre de l'utilisateur est ouverte au milieu d'un pas d'annulation groupé : l'assistant a quand même le
        sien ; un minuteur de cette fenêtre ne sonne pas pendant que l'assistant est dans son onglet."""
        w, rings = self.w, []

        def form():
            with w.one_undo('groupé'):
                d = QDialog(w)
                t = QTimer(d)
                t.timeout.connect(lambda: rings.append(w.docs[w.doc_index]))
                t.start(10)
                return d.exec()

        def long_tool():
            w.push_undo('assistant')
            w.canvas.doc.add(square(30, 0))
            from vectordrive.agent import windows
            with windows.no_window(w):
                end = time.monotonic() + 0.3                                # la boucle d'un calcul de l'assistant
                while time.monotonic() < end:
                    app.processEvents()
                    time.sleep(0.005)

        def inside():
            self.p._runner([weakref.ref(self.a)])(long_tool)
            self.assertNotIn(self.a, rings, 'un aperçu aurait lu le dessin de l’assistant')
            rings.clear()
            end = time.monotonic() + 0.3
            while time.monotonic() < end:
                app.processEvents()
            self.assertIn(self.b, rings, 'le minuteur a repris')
        self.during(form, inside)
        self.assertEqual([len(self.a.undo), len(w._undo)], [1, 1])


class WindowsOfTheAssistant(Base):
    """Une commande lancée par l'assistant ouvre une fenêtre."""

    def setUp(self):
        super().setUp()
        self.w.switch_tab(self.w.docs.index(self.a))

    def run_command(self, key):
        t0 = time.monotonic()
        got = self.threaded('run_command', {'key': key}, wait=GUARD_S + 8)
        self.assertEqual(self.forced, [], 'avant : la commande attendait l’utilisateur')
        self.assertLess(time.monotonic() - t0, GUARD_S)
        self.assertEqual(shown(), [])
        return got

    def test_question_is_never_answered_yes(self):
        """Une confirmation : jamais Oui ; l'assistant sait ce qui était demandé, et que rien n'est fait."""
        w = self.w
        buttons = [YES | QMessageBox.StandardButton.No, YES | QMessageBox.StandardButton.Cancel]
        for k, b in enumerate(buttons):
            got = []

            def erase(b=b, got=got):
                got.append(question(w, 'Tout effacer', 'Effacer <b>tout</b> le dessin ?', b, YES))
                if got[-1] == YES:
                    w.canvas.doc.layers[0].items.clear()
            self.command(f'essai_question{k}', erase)
            _out, err = self.run_command(f'essai_question{k}')
            self.assertIn('« Tout effacer »: Effacer tout le dessin ?', err)
            self.assertIn('never answer for the user', err)
            self.assertNotEqual(got, [YES])
            self.assertEqual(self.count(self.a), 1)

    def test_custom_buttons(self):
        """Des boutons propres (Écraser, Renommer, Annuler) : Annuler ; sans refus possible : aucun bouton."""
        w = self.w
        role = QMessageBox.ButtonRole
        for cancel in (True, False):
            hit = []

            def box(cancel=cancel, hit=hit):
                m = QMessageBox(QMessageBox.Icon.Question, 'Fichier', 'Il existe déjà.', parent=w)
                over, other = m.addButton('Écraser', role.DestructiveRole), m.addButton('Renommer', role.AcceptRole)
                no = m.addButton('Annuler', role.RejectRole) if cancel else None
                m.setDefaultButton(over)
                m.exec()
                hit.append({over: 'écraser', other: 'renommer', no: 'annuler', None: ''}[m.clickedButton()])
            self.command('essai_boutons', box)
            _out, err = self.run_command('essai_boutons')
            self.assertIn('Écraser', err)
            self.assertIn(hit[0], ('annuler', '') if not cancel else ('annuler',))

    def test_forms_menus_and_files(self):
        """Un formulaire, une saisie, un menu, un fichier à choisir, une fenêtre qui retient sa fermeture."""
        w, got = self.w, {}

        class Stubborn(QDialog):
            def reject(self):
                if question(self, 'Abandon', 'Abandonner ?') == YES:
                    super().reject()

        def form():
            d = QDialog(w)
            d.setWindowTitle('Formulaire')
            QVBoxLayout(d).addWidget(QLabel('Distance (mm)', d))
            got['form'] = d.exec()

        def menu():
            m = QMenu(w)
            m.addAction('Supprimer')
            got['menu'] = m.exec(w.mapToGlobal(w.rect().center()))

        def popup():                                                        # montré sans être attendu
            got['popup'] = None
            got['kept'] = QMenu(w)
            got['kept'].addAction('Corps')
            got['kept'].popup(w.mapToGlobal(w.rect().center()))
        cases = {'form': form, 'menu': menu, 'popup': popup,
                 'text': lambda: got.update(text=QInputDialog.getText(w, 'Nom', 'Nom du calque')[1]),
                 'file': lambda: got.update(file=QFileDialog.getSaveFileName(w, 'Enregistrer', '', '*.txt')[0]),
                 'stubborn': lambda: got.update(stubborn=Stubborn(w).exec())}
        for name, slot in cases.items():
            with self.subTest(name):
                self.command('essai_' + name, slot)
                out, err = self.run_command('essai_' + name)
                self.assertIn('closed without', err or ' '.join(out))       # une saisie : ses champs rendus (23/12)
                self.assertIn(name, got)
                self.assertFalse(got[name])
        self.assertIn('Distance (mm)', self.run_command('essai_form')[1])
        self.assertFalse(app.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs), 'rendu après l’outil')

    def test_notice_is_acknowledged_and_told(self):
        """Un simple avis (OK) n'est pas une question : acquitté, son texte rendu avec le résultat."""
        self.command('essai_avis', lambda: question(self.w, 'Info', 'Rien à décaler.',
                                                        QMessageBox.StandardButton.Ok))
        out, err = self.run_command('essai_avis')
        self.assertEqual(err, '')
        self.assertIn('Rien à décaler.', ' '.join(out))

    def test_kept_window_still_opens_for_the_user(self):
        """Une fenêtre gardée par l'application et refermée devant l'assistant se rouvre visible pour l'utilisateur."""
        d = QDialog(self.w)
        self.command('essai_gardee', d.exec)
        self.run_command('essai_gardee')
        app.processEvents()
        self.assertEqual(d.windowOpacity(), 1.0)
        self.during(d.exec, lambda: self.assertTrue(d.isVisible()))

    def test_a_real_command_and_the_request_goes_on(self):
        """Une vraie commande à formulaire, dans une vraie demande : refusée, dite, l'assistant prend une autre voie ;
        l'utilisateur regarde un autre onglet."""
        w, p = self.w, self.p
        answers = [call('run_command', {'key': 'form_ring'}),
                   call('add_rectangle', {'x': 30, 'y': 0, 'width': 10, 'height': 10}, 'k2'), reply('Fait autrement.')]
        self.ask('Ajoute un anneau', answers)
        w.switch_tab(w.docs.index(self.b))
        self.assertTrue(p.wait(GUARD_S + 8))
        app.processEvents()
        self.assertEqual((self.forced, shown()), ([], []))
        told = [m['content'] for m in self.bodies[-1]['messages'] if m.get('role') == 'tool']
        self.assertIn('Nothing is done yet', told[0])                       # ses champs, pour la relancer (23/12)
        self.assertIn('Anneau', told[0])
        self.assertNotIn('Error', told[1])
        self.assertIn('Fait autrement.', p._target().toPlainText() + self.said())
        self.assertIs(w.docs[w.doc_index], self.b)
        self.assertEqual(self.count(self.b), 1)

    def said(self):
        return ' '.join(e[1].toPlainText() for e in self.p._tabs.values())

    def test_instructions(self):
        """Les consignes ne disent plus d'arrêter sur une fenêtre ouverte ; confirmer reste à l'utilisateur."""
        from vectordrive.agent.chat import SYSTEM
        self.assertNotIn('tell the user why and stop', SYSTEM)
        self.assertNotIn('waits until the user closes it', SYSTEM)
        self.assertIn('Confirmations belong to the user', SYSTEM)


class WhatTheUserTypes(Base):
    """Relecture du 19/12 : rien de ce que l'utilisateur tape ou clique pendant un calcul de l'assistant n'est perdu."""

    def form(self, box):
        """Un devis : deux champs, OK (ferme), un raccourci ; attendu."""
        d = box['d'] = QDialog(self.w)
        d.setWindowTitle('Devis')
        lay = QVBoxLayout(d)
        box['a'], box['b'], box['ok'] = QLineEdit(d), QLineEdit(d), QPushButton('OK', d)
        for x in (box['a'], box['b'], box['ok']):
            lay.addWidget(x)
        box['ok'].setAutoDefault(False)
        act = QAction('Copie', d)
        act.setShortcut('Ctrl+K')
        act.triggered.connect(lambda: box.setdefault('hits', []).append(box['a'].text()))
        d.addAction(act)

        def ok():
            from vectordrive.ui import progress
            box['closed'] = (progress.busy(), self.w.docs[self.w.doc_index] is self.b, box['a'].text(), box['b'].text())
            d.accept()
        box['ok'].clicked.connect(ok)
        QTimer.singleShot(0, lambda: (d.activateWindow(), box['a'].setFocus()))
        return d.exec()

    def calc(self, acts, seconds=1.4):
        """Une commande de l'assistant qui calcule, l'utilisateur au travail pendant ce temps."""
        from vectordrive.ui import progress

        def cmd():
            self.hand = Hand(acts)
            progress.run(self.w, 'Essai', lambda: time.sleep(seconds))
            self.assertEqual(self.hand.acts, [], 'tout a été tapé pendant le calcul')
        self.command('essai_calcul', cmd)
        out, err = self.threaded('run_command', {'key': 'essai_calcul'})
        self.assertEqual(err, '')
        return out

    def test_typed_in_a_window_during_a_calculation(self):
        """« 1200 » tapé dans un devis pendant un calcul (sa barre comprise), un clic dans le champ suivant, « 35 », un
        raccourci, puis OK : tout y est, dans l'ordre, et OK n'agit que l'outil fini, dans l'onglet de
        l'utilisateur."""
        from vectordrive.ui import progress
        box, seen = {}, {}
        ctrl, none = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.NoModifier
        left = Qt.MouseButton.LeftButton

        def inside():
            h = box['d'].windowHandle()

            def key(k, mods=none):                                          # Windows la donne à la fenêtre active
                return lambda: QTest.keyClick((app.activeWindow() or box['d']).windowHandle(), k, mods)

            def click(name):
                return lambda: QTest.mouseClick(h, left, none, box[name].geometry().center())
            acts = [key('1'), key('2')] + [lambda: None] * 9 + [             # la barre de progression est là
                lambda: seen.update(bar=len(progress._DIALOGS)), key('0'), key('0'), key(Qt.Key.Key_K, ctrl),
                click('b'), key('3'), key('5'), click('ok')]
            self.calc(acts)
            spin()
        self.during(lambda: self.form(box), inside, close=False)
        self.assertEqual(seen, {'bar': 1})
        self.assertEqual(box.get('closed'), (False, True, '1200', '35'))
        self.assertEqual(box.get('hits'), ['1200'])

    def test_cross_of_a_window_during_a_calculation(self):
        """La croix de sa fenêtre cliquée pendant le calcul : fermée l'outil fini, pas dans l'onglet de l'assistant."""
        box, where = {}, []

        def inside():
            d = box['d']
            d.finished.connect(lambda _r: where.append(self.w.docs[self.w.doc_index] is self.b))
            self.calc([d.windowHandle().close], 0.3)                        # l'événement de la croix
            self.assertEqual(where, [])
            spin()
        self.during(lambda: self.form(box), inside, close=False)
        self.assertEqual(where, [True])

    def test_typed_in_the_main_window(self):
        """L'utilisateur regarde son onglet : un champ de la fenêtre principale, puis Suppr sur sa sélection."""
        w = self.w
        w.show()
        field = QLineEdit(w)
        field.setGeometry(5, 5, 120, 24)
        field.show()
        w.activateWindow()
        field.setFocus()
        spin(0.05)
        self.assertIs(app.focusWidget(), field)
        self.calc([lambda k=k: QTest.keyClick(w.windowHandle(), k) for k in '12e'], 0.4)
        spin()
        self.assertEqual(field.text(), '12e')
        w.canvas.setFocus()
        self.calc([lambda: QTest.keyClick(w.windowHandle(), Qt.Key.Key_Delete)], 0.3)
        self.assertEqual(self.count(self.a), 1)
        spin()
        self.assertEqual((self.count(self.a), self.count(self.b)), (1, 0), 'la sienne, pas celle de l’assistant')
        w.undo()
        w.switch_tab(w.docs.index(self.a))                                  # le dessin de l'assistant affiché
        w.canvas.setFocus()
        w.canvas.select(list(w.canvas.doc.layers[0].items))
        self.calc([lambda: QTest.keyClick(w.windowHandle(), Qt.Key.Key_Delete)], 0.3)
        spin()
        self.assertEqual(self.count(self.a), 1, 'une touche du dessin ne porte pas après coup sur le travail fait')

    def test_a_calculation_waits_for_a_pause(self):
        """Il tape dans sa fenêtre : un outil qui calcule attend une pause, les autres passent."""
        from vectordrive.agent import windows
        from vectordrive.ui import assistant_panel as AP
        box, said, ran = {}, [], []
        self.p.relay.status.connect(said.append)
        self.command('essai_court', lambda: ran.append(time.monotonic()))
        t0 = time.monotonic()

        def inside():
            with mock.patch.object(windows, 'idle_s', lambda: 0.2 if time.monotonic() < t0 + 2 else 9.0), \
                    mock.patch.object(AP, 'BUSY_WAIT_S', 0.3):
                self.assertEqual(self.threaded('add_rectangle', {'x': 30, 'y': 0, 'width': 1, 'height': 1})[1], '')
                self.assertLess(time.monotonic(), t0 + 1.9)
                self.assertEqual(self.threaded('run_command', {'key': 'essai_court'})[1], '')
        self.during(lambda: self.form(box), inside)
        self.assertGreaterEqual(ran[0], t0 + 2)
        self.assertIn('attend-saisie', said)

    def test_the_keyboard_comes_back(self):
        """L'assistant fait ouvrir (et refermer) un formulaire : la fenêtre et le champ de l'utilisateur gardent le
        clavier."""
        box = {}
        self.command('essai_form', lambda: QDialog(self.w).exec())

        def inside():
            spin(0.05)
            self.assertIs(app.focusWidget(), box['a'])
            self.assertIn('closed without', self.threaded('run_command', {'key': 'essai_form'})[1])
            spin(0.05)
            self.assertIs(app.activeWindow(), box['d'])
            self.assertIs(app.focusWidget(), box['a'])
        self.during(lambda: self.form(box), inside)


class Asked(QObject):
    sig = Signal()


class WindowsOfTheApplication(Base):
    """Relecture du 19/12 : ni les avis pour l'utilisateur, ni les questions de l'application ne sont fermés."""

    def test_notices_are_left_to_the_user(self):
        """« À vérifier avant de lancer la machine » (programme U01), montré après un calcul de l'assistant, dans son
        onglet affiché ou non : il reste, et l'assistant a son texte."""
        w = self.w
        cp = w.cam_panel
        self.command('essai_avis_machine', lambda: cp._traced_notice(['Découpe : passage tracé']))
        for tab in (self.b, self.a):
            w.switch_tab(w.docs.index(tab))
            out, err = self.threaded('run_command', {'key': 'essai_avis_machine'})
            self.assertEqual(err, '')
            spin(0.05)
            box = cp.u01_trace_box
            self.assertTrue(box.isVisible(), 'un avis de sécurité n’est jamais fermé à la place de l’utilisateur')
            self.assertEqual(box.windowOpacity(), 1.0)
            self.assertIn('Découpe : passage tracé', ' '.join(out))
            self.assertIn('left open for the user', ' '.join(out))
            box.close()
            app.processEvents()

    def test_a_window_of_the_user_shown_again(self):
        """Sa fenêtre non modale (filtre de sélection…) remontrée par une commande : elle reste."""
        w, ended = self.w, []
        d = QDialog(w)
        d.finished.connect(ended.append)
        d.show()
        self.command('essai_remontre', lambda: (d.hide(), d.show()))
        out, err = self.threaded('run_command', {'key': 'essai_remontre'})
        spin(0.05)
        self.assertEqual((d.isVisible(), ended, err), (True, [], ''))
        d.close()

    def test_question_of_the_application(self):
        """La question d'un minuteur de l'application (mise à jour, double clic) pendant un calcul de l'assistant :
        posée l'outil fini, dans l'onglet de l'utilisateur ; jamais « Non » à sa place."""
        from vectordrive.ui import progress
        w = self.w
        for parent in (w, None):
            self.threaded('list_objects', {})
            got, when = [], []

            def ask(got=got, when=when):
                when.append((progress.busy(), w.docs[w.doc_index] is self.b))
                got.append(question(w, 'Mises à jour', 'Installer ?'))

            def cmd(parent=parent, ask=ask):
                progress.run(w, 'Essai', lambda: time.sleep(0.4))
            t = QTimer(parent)
            t.setSingleShot(True)
            t.timeout.connect(ask)
            self.command('essai_calcul', cmd)
            t.start(100)
            hand = Hand([lambda: None] * 16 + [
                lambda: [b.click() for m in shown() for b in m.buttons() if m.standardButton(b) == YES]], 50)
            _out, err = self.threaded('run_command', {'key': 'essai_calcul'})
            end = time.monotonic() + 3
            while not got and time.monotonic() < end:
                app.processEvents()
            self.assertEqual((err, got, when), ('', [YES], [(False, True)]))
            del hand

    def test_question_that_could_not_be_put_off(self):
        """La même, arrivée d'un fil (signal) au milieu du calcul : l'utilisateur y répond lui-même."""
        from vectordrive.ui import progress
        w, got, asked = self.w, [], Asked()
        asked.sig.connect(lambda: got.append(question(w, 'Mises à jour', 'Installer ?')))

        def yes():
            m = next(x for x in shown() if isinstance(x, QMessageBox))
            self.assertEqual(m.windowOpacity(), 1.0)
            b = m.button(YES)
            QTest.mouseClick(m.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             b.mapTo(m, b.rect().center()))

        def cmd():
            self.hand = Hand([asked.sig.emit], 100)
            self.other = Hand([lambda: None] * 4 + [yes], 100)
            progress.run(w, 'Essai', lambda: time.sleep(0.2))
        self.command('essai_calcul', cmd)
        out, err = self.threaded('run_command', {'key': 'essai_calcul'})
        self.assertEqual((got, err, self.forced), ([YES], '', []))
        self.assertNotIn('Installer', ' '.join(out))

    def test_closing_question(self):
        """Fermer sans session : pendant la question d'un onglet, l'assistant ne change plus un onglet déjà passé."""
        from vectordrive.ui import assistant_panel as AP
        w, got = self.w, []
        keep, w.session_dir = w.session_dir, None
        self.addCleanup(setattr, w, 'session_dir', keep)
        self.a.modified = False
        self.b.modified = w.modified = True

        def ask_save(_w, tab, answer=None):
            self.during(lambda: question(w, 'VectorDrive', 'Enregistrer ?', YES, YES),
                        lambda: got.append(self.threaded('add_rectangle', {'x': 1, 'y': 1, 'width': 2, 'height': 2})))
            return 'cancel'
        with mock.patch.object(type(w), '_ask_save', ask_save), mock.patch.object(AP, 'BUSY_WAIT_S', 0.3), \
                mock.patch.object(type(w), '_keeps_closed', lambda _s: False):
            self.assertFalse(w._confirm_discard())
        self.assertEqual(len(got), 1)
        self.assertIn('VectorDrive is closing', got[0][1])
        self.assertEqual((self.count(self.a), self.a.modified), (1, False))
        self.assertEqual(self.threaded('add_rectangle', {'x': 1, 'y': 1, 'width': 2, 'height': 2})[1], '',
                         'renoncé : l’assistant reprend')

    def test_notice_inside_one_undo(self):
        """Un avis à un bouton au milieu d'un pas groupé, sur le même dessin : changer attend (le pas de l'assistant
        s'y perdrait), par le panneau comme par le serveur MCP."""
        from vectordrive.agent.server import UiBridge
        from vectordrive.ui import assistant_panel as AP
        w, res = self.w, {}
        w.switch_tab(w.docs.index(self.a))
        bridge = UiBridge(w)

        def notice():
            with w.one_undo('commande'):
                question(w, 'Info', 'Deux contours ignorés.', QMessageBox.StandardButton.Ok)

        def inside():
            res['panel'] = self.threaded('add_rectangle', {'x': 1, 'y': 1, 'width': 2, 'height': 2})[1]
            with mock.patch.object(self.p, '_runner', lambda _h: bridge.run):
                res['mcp'] = self.threaded('add_rectangle', {'x': 1, 'y': 1, 'width': 2, 'height': 2})[1]
                res['read'] = self.threaded('list_objects', {})[1]
        with mock.patch.object(AP, 'BUSY_WAIT_S', 0.3):
            self.during(notice, inside)
        self.assertIn('« Info »', res['panel'])
        self.assertIn('« Info »', res['mcp'])
        self.assertEqual((res['read'], self.count(self.a)), ('', 1))
        self.during(lambda: question(w, 'Info', 'Fini.', QMessageBox.StandardButton.Ok),
                    lambda: self.assertEqual(self.threaded('add_rectangle', {'x': 1, 'y': 1, 'width': 2,
                                                                             'height': 2})[1], ''))

    def test_each_reason_has_its_own_wait(self):
        """Un calcul attendu plus longtemps qu'un geste, puis un geste : celui-ci est attendu aussi."""
        from vectordrive.agent import windows
        from vectordrive.ui import assistant_panel as AP
        t0 = time.monotonic()

        def check(*_a, **_k):
            t = time.monotonic() - t0
            if t < 1.6:
                raise windows.Busy('try again in a moment', 'calcul' if t < 1.2 else 'geste')
        with mock.patch.object(windows, 'check', check), mock.patch.object(AP, 'BUSY_WAIT_S', 1.0):
            self.assertEqual(self.threaded('add_rectangle', {'x': 1, 'y': 1, 'width': 2, 'height': 2})[1], '')

    def test_stubborn_window_shown_without_being_waited_for(self):
        """Une fenêtre modale montrée par `open()`, dont la fermeture demande : tout est refermé l'outil fini."""
        w = self.w
        w.switch_tab(w.docs.index(self.a))

        class Stubborn(QDialog):
            def reject(self):
                if question(self, 'Abandon', 'Abandonner ?') == YES:
                    super().reject()

        def cmd():
            w._stubborn = Stubborn(w)
            w._stubborn.open()
        self.command('essai_open', cmd)
        t0 = time.monotonic()
        self.threaded('run_command', {'key': 'essai_open'})
        self.assertLess(time.monotonic() - t0, 5)
        spin(0.05)
        self.assertEqual((self.forced, shown()), ([], []))


if __name__ == '__main__':
    unittest.main()
