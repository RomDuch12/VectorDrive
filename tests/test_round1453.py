"""Round « dfen » (demande du 23/12 : « assistant doit pouvoir utiliser un outil qui ouvre une fenetre, comme transformer
un filaire en contour fermé d'épaisseur donnée »).
Une commande qui ouvre une fenêtre de réglages rend ses champs à l'assistant, qui la relance avec ses valeurs ; valeurs
vérifiées ; questions, fichiers, clés et chemins laissés à l'utilisateur ; un seul pas de Défaire. Modèle simulé : aucun
réseau, aucune clé."""
import json
import unittest

from tests.test_round1409 import YES, Base, app, call, question, reply, shown
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QPushButton, QRadioButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from vectordrive.agent.protocol import ToolError
from vectordrive.agent.tools import ToolSet

SECRET = 'sk-ant-secret'
FOLDER = 'C:\\Users\\Jean\\Clients\\Dupont'


class Forms(Base):
    def setUp(self):
        super().setUp()
        self.w.switch_tab(self.w.docs.index(self.a))
        self.ts = ToolSet(self.w, extended=True)

    def tool(self, name, **args):
        """Ce que rend l'outil (le premier contenu, lu) ; une erreur : son texte dans `err`."""
        try:
            out = self.ts.call(name, args)
        except ToolError as ex:
            got = {'err': str(ex)}
        else:
            got = json.loads(out[0]['text'])
            got['more'] = ' '.join(c['text'] for c in out[1:])
        self.assertEqual((self.forced, shown()), ([], []), 'une fenêtre est restée ouverte')
        return got

    def line(self):
        """Un filaire en L, seul dessiné et choisi."""
        for L in self.w.canvas.doc.layers:
            L.items.clear()
        got = self.tool('add_polyline', points=[[0, 0], [40, 0], [40, 20]])
        self.tool('select_objects', ids=got['ids'])
        return got['ids'][0]

    def pushes(self):
        return getattr(self.w, '_undo_pushes', 0)

    def items(self):
        return [x for L in self.w.canvas.doc.layers for x in L.items]

    def dialog(self, build, done):
        """Une fenêtre à champs, OK et Annuler ; `done(fenêtre, résultat)` après."""
        def slot():
            d = QDialog(self.w)
            d.setWindowTitle('Essai')
            form = QFormLayout(d)
            build(d, form)
            box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            box.accepted.connect(d.accept)
            box.rejected.connect(d.reject)
            form.addRow(box)
            done(d, d.exec())
        return slot


class RealCommands(Forms):
    def test_line_to_closed_outline(self):
        """Le premier cas, de bout en bout : trouvée par ses mots, lue, remplie, faite ; un seul Ctrl+Z la défait."""
        self.line()
        found = self.tool('list_commands', query='filaire contour ferme epaisseur')['commands']
        self.assertEqual(found[0]['key'], 'stroke')
        pushes = self.pushes()
        got = self.tool('run_command', key='stroke')
        self.assertIs(got['ran'], False)
        self.assertEqual(got['window'], 'Contour du trait')
        fields = {f['name']: f for f in got['fields']}
        self.assertEqual(fields['Coins']['choices'], ['Aigus', 'Chanfreinés', 'Arrondis'])
        self.assertEqual(fields["Rayon (la moitié de l'épaisseur, mm)"]['type'], 'number')
        self.assertEqual(self.pushes(), pushes, 'rien n’est fait')
        self.assertFalse(self.items()[0].path.contours[0].closed)
        got = self.tool('run_command', key='stroke', values={'Rayon': 1.25, 'coins': 'aigus', 'Début et fin': 'Plats'})
        self.assertEqual(got['ran'], 'stroke')
        self.assertEqual(got['windows'][0]['values']['Coins'], 'Aigus')
        (it,), box = self.items(), self.items()[0].bbox()
        self.assertTrue(all(c.closed for c in it.path.contours))
        for a, b in zip(box, (0, -1.25, 41.25, 20)):                        # 2,5 mm d'épaisseur, bouts plats
            self.assertAlmostEqual(a, b, places=6)
        self.assertEqual(self.pushes(), pushes + 1)
        self.w.undo()
        self.assertEqual([c.closed for x in self.items() for c in x.path.contours], [False])

    def test_other_commands(self):
        """Décalage, congé, largeur variable, texture, perforer, dupliquer, multicopie : la même voie."""
        cases = [('offset', {'Distance': 2.0}), ('fillet', {'Rayon': 3.0}), ('perforate', {'Pas entre axes': 6.0}),
                 ('texture', {}),
                 ('duplicate', {'tab': 'Grille', 'Colonnes': 2, 'Lignes': 2}),
                 ('fill_plate', {'Nombre total': 2, 'Position des éléments': 'Au milieu'})]
        for key, values in cases:
            with self.subTest(key):
                for L in self.w.canvas.doc.layers:
                    L.items.clear()
                one = self.tool('add_rectangle', x=0, y=0, width=40, height=30)['ids'][0]
                self.tool('select_objects', ids=[one])
                was = [(x.id, x.bbox(), sum(len(c.segments) for c in getattr(x.path, 'contours', ())))
                       for x in self.items()]
                pushes = self.pushes()
                self.assertTrue(self.tool('run_command', key=key)['fields'])
                self.assertEqual(self.pushes(), pushes)
                done = self.tool('run_command', key=key, values=values)
                self.assertEqual((done.get('ran'), done.get('undo_step')), (key, True), done)
                self.assertEqual(self.pushes(), pushes + 1)
                self.w.undo()
                self.assertEqual([(x.id, x.bbox(), sum(len(c.segments) for c in x.path.contours))
                                  for x in self.items()], was)
        self.line()
        self.assertTrue(self.tool('run_command', key='var_stroke')['fields'])
        self.assertEqual(self.tool('run_command', key='var_stroke', values={}).get('ran'), 'var_stroke')
        self.assertTrue(all(c.closed for x in self.items() for c in x.path.contours))

    def test_tool_settings(self):
        """`settings` : les réglages d'un outil (clic droit) ; ceux de F10 et des commandes refusées, jamais."""
        got = self.tool('run_command', key='tool_rect', settings=True)
        self.assertIn('Largeur (mm)', [f['name'] for f in got['fields']])
        self.assertEqual(self.tool('run_command', key='tool_rect', settings=True, values={'Largeur': 33.0}).get('ran'),
                         'tool_rect')
        from vectordrive.ui import form_dialog as FD
        self.assertEqual(FD.defaults(self.w.settings, 'rect').width, 33.0)
        for key in ('tool_text', 'punch'):
            self.assertIn('left to the user', self.tool('run_command', key=key, settings=True)['err'])
        self.assertIn('no settings', self.tool('run_command', key='rot90', settings=True)['err'])

    def test_refused_commands_stay_refused(self):
        for key in ('save', 'saveas', 'export', 'print', 'open', 'doc_close', 'options', 'clear_history', 'proof'):
            with self.subTest(key):
                self.assertIn('is refused', self.tool('run_command', key=key, values={})['err'])
                self.assertIn('is refused', self.tool('run_command', key=key, settings=True)['err'])

    def test_same_tools_by_mcp_and_documentation(self):
        names = ToolSet(self.w).names()
        self.assertIn('run_command', names)
        self.assertIn('list_commands', names)
        self.assertNotIn('memory_write', names)
        self.assertIn('"then"', self.tool('read_documentation', topic='commands', query='zzz')['text'])


class AnyWindow(Forms):
    def build(self, d, form):
        d.n = QDoubleSpinBox()
        d.n.setRange(0, 50)
        d.n.setSuffix(' mm')
        d.n.setValue(4)
        d.k = QSpinBox()
        d.k.setRange(1, 9)
        d.c = QComboBox()
        d.c.addItems(['Un', 'Deux', 'Deux et demi'])
        d.b = QCheckBox('Garder l’original')
        d.t = QLineEdit('abc')
        d.t.setMaxLength(8)
        row = QHBoxLayout()
        d.x, d.y = QSpinBox(), QSpinBox()
        for lab, s in (('X', d.x), ('Y', d.y)):
            row.addWidget(QLabel(lab))
            row.addWidget(s)
        g = QGroupBox('Sens')
        lay = QVBoxLayout(g)
        d.r = [QRadioButton('Horaire'), QRadioButton('Inverse')]
        d.r[0].setChecked(True)
        for r in d.r:
            lay.addWidget(r)
        d.off = QSpinBox()
        d.off.setEnabled(False)
        d.b.toggled.connect(d.off.setEnabled)
        d.li = QListWidget()
        d.li.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        d.li.addItems(['A', 'B', 'C'])
        for lab, x in (('Longueur', d.n), ('Nombre :', d.k), ('Choix', d.c), ('', d.b), ('Texte', d.t),
                       ('Position', row), (g, None), ('Suite', d.off), ('Lettres', d.li)):
            form.addRow(lab, x) if x is not None else form.addRow(lab)

    def values(self, d):
        return [d.n.value(), d.k.value(), d.c.currentText(), d.b.isChecked(), d.t.text(), d.x.value(), d.y.value(),
                d.r[1].isChecked(), d.off.value(), [i.text() for i in d.li.selectedItems()]]

    def setUp(self):
        super().setUp()
        self.got = []
        self.command('essai_champs', self.dialog(self.build, lambda d, r: self.got.append((r, self.values(d)))))

    def test_every_kind_of_field(self):
        f = {x['name']: x for x in self.tool('run_command', key='essai_champs')['fields']}
        self.assertEqual(f['Longueur'], {'name': 'Longueur', 'type': 'number', 'value': 4.0, 'unit': 'mm', 'min': 0.0,
                                         'max': 50.0})
        self.assertEqual({k: x['type'] for k, x in f.items()},
                         {'Longueur': 'number', 'Nombre': 'integer', 'Choix': 'choice', 'Garder l’original': 'boolean',
                          'Texte': 'text', 'Position X': 'integer', 'Position Y': 'integer', 'Sens': 'choice',
                          'Suite': 'integer', 'Lettres': 'choices'})
        self.assertTrue(f['Suite']['inactive'])
        got = self.tool('run_command', key='essai_champs', values={
            'Suite': 7, 'longueur': 12.5, 'Nombre': 3, 'Choix': 'deux', "garder l'original": True, 'Texte': 'xyz',
            'Position X': 5, 'Position Y': 6, 'Sens': 'Inverse', 'Lettres': ['A', 'C']})
        self.assertEqual(got['ran'], 'essai_champs', got)
        self.assertEqual([r for r, _v in self.got], [0, 1])
        self.assertEqual(self.got[-1][1], [12.5, 3, 'Deux', True, 'xyz', 5, 6, True, 7, ['A', 'C']])

    def test_wrong_values_do_nothing(self):
        for values, why in (({'Longueur': 51}, 'out of range (0 to 50)'), ({'Longueur': '4'}, 'expects a number'),
                            ({'Longueur': True}, 'expects a number'), ({'Longueur': 0.001}, 'too small'),
                            ({'Longueur': float('nan')}, 'expects a number'),
                            ({'Nombre': 2.5}, 'whole number'), ({'Choix': 'Trois'}, 'Un | Deux'),
                            ({'Choix': 2}, 'as text'), ({'Garder': 1}, 'true or false'),
                            ({'Texte': 'beaucoup trop long'}, 'at most 8'), ({'Suite': 2}, 'inactive'),
                            ({'Lettres': ['Z']}, 'A | B | C'), ({'Largeur': 2}, 'no field'),
                            ({'Position': 1}, 'several fields'), ({'Nombre': 2, 'Longueur': 99}, 'out of range')):
            with self.subTest(values):
                self.got.clear()
                err = self.tool('run_command', key='essai_champs', values=values)['err']
                self.assertIn(why, err)
                self.assertIn('was not done', err)
                self.assertEqual(self.got[0][0], 0, 'refermée comme Annuler')
        self.assertIn('"values" is', self.tool('run_command', key='essai_champs', values=[1])['err'])

    def test_private_fields(self):
        """Clé, mot de passe, chemin, adresse : ni lus ni remplis, leur contenu ne sort pas."""
        def build(d, form):
            for lab, text in (('Clé', SECRET), ('Dossier', 'x'), ('Source', FOLDER), ('Adresse', 'rue'),
                              ('Contact', 'jean@dupont.fr')):
                form.addRow(lab, QLineEdit(text))
            p = QLineEdit(SECRET)
            p.setEchoMode(QLineEdit.EchoMode.Password)
            c = QComboBox()
            c.addItems(['Bureau', FOLDER])
            form.addRow('Code', p)
            form.addRow('Où', c)
            form.addRow(QLabel(f'Écrit dans {FOLDER}'))
            form.addRow('Nom', QLineEdit('Plaque'))
        self.command('essai_prive', self.dialog(build, lambda d, r: None))
        got = self.tool('run_command', key='essai_prive')
        self.assertEqual([f['name'] for f in got['fields']], ['Nom'])
        self.assertEqual(got['left_to_the_user'], ['Clé', 'Dossier', 'Source', 'Adresse', 'Contact', 'Code', 'Où'])
        bad = self.tool('run_command', key='essai_prive', values={'Clé': 'x'})['err']
        path = self.tool('run_command', key='essai_prive', values={'Nom': 'D:\\x.dxf'})['err']
        self.assertIn('no field', bad)
        self.assertIn('never typed', path)
        self.command('essai_dit', lambda: question(self.w, 'Info', f'Écraser {FOLDER} ?'))
        for text in (json.dumps(got), bad, path, self.tool('run_command', key='essai_dit')['err']):
            for word in (SECRET, 'Jean', 'Dupont', 'dupont'):
                self.assertNotIn(word, text)

    def test_questions_and_files_stay_for_the_user(self):
        """Oui/Non, Supprimer, un fichier à choisir : refermés sans réponse, même avec des valeurs."""
        got = []

        def delete():                                                       # une case, mais un bouton qui efface
            d = QDialog(self.w)
            d.setWindowTitle('Calque')
            lay = QVBoxLayout(d)
            lay.addWidget(QCheckBox('Et ses parcours'))
            b = QPushButton('Supprimer')
            b.setDefault(True)
            b.clicked.connect(d.accept)
            lay.addWidget(b)
            got.append(d.exec())
        cases = {'question': lambda: got.append(question(self.w, 'Vider', 'Tout effacer ?') == YES), 'delete': delete,
                 'file': lambda: got.append(bool(QFileDialog.getSaveFileName(self.w, 'Enregistrer')[0]))}
        for name, slot in cases.items():
            with self.subTest(name):
                self.command('essai_' + name, slot)
                self.assertIn('needs the user', self.tool('run_command', key='essai_' + name, values={})['err'])
                self.assertFalse(got.pop())

    def test_question_after_the_form(self):
        """Une confirmation derrière la fenêtre remplie : jamais Oui."""
        got = []
        self.command('essai_suite', self.dialog(self.build, lambda d, r: got.append(
            r and question(self.w, 'Remplacer', 'Remplacer ?', default=YES) == YES)))
        self.assertIn('needs the user', self.tool('run_command', key='essai_suite', values={'Nombre': 2})['err'])
        self.assertEqual(got, [False])

    def test_second_window(self):
        """Une fenêtre puis une autre : la seconde est dite, ce qui était déjà changé est défait ; `then` la remplit."""
        w, got = self.w, []

        def slot():
            a, ok = QInputDialog.getDouble(w, 'Largeur', 'Largeur (mm)', 5, 0, 100, 2)
            if ok:
                w.push_undo('un')
                w.canvas.doc.layers[0].items.clear()
                b, ok = QInputDialog.getInt(w, 'Nombre', 'Copies', 1, 1, 10)
                if ok:
                    w.push_undo('deux')
                    got.append((a, b))
        self.command('essai_deux', slot)
        n, pushes = len(self.items()), self.pushes()
        out = self.tool('run_command', key='essai_deux', values={'Largeur': 8.5})
        self.assertEqual((out['ran'], out['window']), (False, 'Nombre'))
        self.assertIn('then', out['next'])
        self.assertEqual((got, len(self.items()), self.pushes(), w._redo), ([], n, pushes, []))
        out = self.tool('run_command', key='essai_deux', values={'Largeur': 8.5}, then=[{'Copies': 3}])
        self.assertEqual((out['ran'], got), ('essai_deux', [(8.5, 3)]))
        self.assertEqual(self.pushes(), pushes + 1, 'un seul pas pour la commande')
        w.undo()
        self.assertEqual(len(self.items()), n)
        self.assertIn('out of range',
                      self.tool('run_command', key='essai_deux', values={}, then=[{'Copies': 99}])['err'])
        self.assertEqual(len(self.items()), n)

    def test_endless_windows(self):
        """Des fenêtres sans fin : trois au plus, puis Annuler."""
        got = []

        def slot():
            while QInputDialog.getInt(self.w, 'Encore', 'Nombre', 1)[1]:
                got.append(1)
        self.command('essai_sans_fin', slot)
        self.assertIs(self.tool('run_command', key='essai_sans_fin', values={}, then=[{}] * 50)['ran'], False)
        self.assertEqual(len(got), 3)

    def test_tabs(self):
        """Des champs d'un seul onglet : il passe devant."""
        def build(d, form):
            d.tabs = QTabWidget()
            for t in ('Ligne', 'Cercle'):
                page = QWidget()
                QFormLayout(page).addRow('Nombre', QSpinBox())
                d.tabs.addTab(page, t)
            form.addRow(d.tabs)
        got = []
        self.command('essai_onglets', self.dialog(build, lambda d, r: got.append((r, d.tabs.currentIndex()))))
        f = self.tool('run_command', key='essai_onglets')['fields']
        self.assertEqual([x['name'] for x in f], ['tab', 'Ligne › Nombre', 'Cercle › Nombre'])
        self.tool('run_command', key='essai_onglets', values={'Cercle › Nombre': 4})
        self.assertEqual(got[-1], (1, 1))

    def test_preview_is_waited_for_and_refused_ok(self):
        """OK attend l'aperçu différé ; une fenêtre qui refuse les valeurs est refermée et son avis dit."""
        got = []

        def build(d, form):
            self.build(d, form)
            t = QTimer(d)
            t.setSingleShot(True)
            t.timeout.connect(lambda: got.append('apercu'))
            d.n.valueChanged.connect(lambda _v: t.start(60))

        self.command('essai_apercu', self.dialog(build, lambda d, r: got.append(r)))
        self.tool('run_command', key='essai_apercu', values={'Longueur': 9})
        self.assertEqual(got, ['apercu', 1])

        class Picky(QDialog):
            def accept(self):
                from PySide6.QtWidgets import QMessageBox
                question(self, 'Essai', 'Trop grand.', QMessageBox.StandardButton.Ok)

        def picky():
            d = Picky(self.w)
            form = QFormLayout(d)
            form.addRow('Nombre', QSpinBox())
            box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
            box.accepted.connect(d.accept)
            form.addRow(box)
            got.append(d.exec())
        self.command('essai_picky', picky)
        self.assertIn('Trop grand.', self.tool('run_command', key='essai_picky', values={'Nombre': 9})['err'])
        self.assertEqual(got[-1], 0)

    def test_values_without_window(self):
        """Rien de choisi : la fenêtre ne s'ouvre pas, l'assistant apprend pourquoi ; un outil à la souris est dit."""
        self.w.canvas.select([])
        got = self.tool('run_command', key='stroke', values={'Rayon': 1})
        self.assertIn('Rayon', got['note'])
        self.assertIn('sélectionné', got['status_bar'])
        self.assertIs(got['undo_step'], False)
        self.assertIn('clicks of the user', self.tool('run_command', key='tool_line')['mouse_tool'])

    def test_no_palette_stays_open(self):
        """Une fenêtre non modale à utiliser (filtre, bibliothèque) ne reste pas ; un avis, si (essais du 19/12)."""
        for key in ('select_filter', 'selection_modes'):
            self.assertIn('needs the user', self.tool('run_command', key=key)['err'])
            self.assertEqual([x for x in app.topLevelWidgets() if isinstance(x, QDialog) and x.isVisible()], [])
        got = self.tool('run_command', key='check')                          # un compte rendu, sa liste comprise
        self.assertIn('left open for the user', got['more'])
        for x in app.topLevelWidgets():
            if isinstance(x, QDialog) and x.isVisible():
                x.close()


class InTheConversation(Forms):
    def test_the_user_reads_what_was_done(self):
        """Une vraie demande (modèle simulé), l'utilisateur dans un autre onglet : la commande et ses valeurs dites."""
        w, p = self.w, self.p
        line = self.line()
        w.switch_tab(w.docs.index(self.b))
        answers = [call('select_objects', {'ids': [line]}, 'k0'), call('run_command', {'key': 'stroke'}),
                   call('run_command', {'key': 'stroke', 'values': {'Rayon': 1.0, 'Coins': 'Aigus'}}, 'k2'),
                   reply('Contour fermé de 2 mm.')]
        w.switch_tab(w.docs.index(self.a))
        self.ask('Transforme ce filaire en contour fermé de 2 mm', answers)
        w.switch_tab(w.docs.index(self.b))
        self.assertTrue(p.wait(20))
        app.processEvents()
        self.assertEqual((self.forced, shown()), ([], []))
        self.assertIs(w.docs[w.doc_index], self.b)
        said = ' '.join(e[1].toPlainText() for e in p._tabs.values()) + p.view.toPlainText()
        self.assertIn('Contour du trait : ', said)
        self.assertIn('Coins = Aigus', said)
        self.assertIn(' = 1', said)
        w.switch_tab(w.docs.index(self.a))
        self.assertTrue(all(c.closed for x in self.items() for c in x.path.contours))

    def test_cost_and_instructions(self):
        """Consignes et outils du panneau : pas plus de 300 jetons (4 caractères) au-dessus du round 1448."""
        from vectordrive.agent.chat import SYSTEM
        self.assertIn('"values"', SYSTEM)
        self.assertIn('Confirmations belong to the user', SYSTEM)
        size = len(SYSTEM) + sum(len(json.dumps(s)) for s in self.ts.specs() if s['name'] in ('list_commands',
                                                                                             'run_command'))
        self.assertLess(size, BEFORE_CHARS + 4 * 300)


BEFORE_CHARS = 3915

if __name__ == '__main__':
    unittest.main()
