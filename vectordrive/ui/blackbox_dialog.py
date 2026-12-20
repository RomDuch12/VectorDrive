"""Fenêtre « Boîte noire du devis » (demande du 08/12 : « Création d'une boite noire à parametres figés pour le
devisage, devis totalement programmable pour la direction, non pour users ») : son état sur ce poste, la première
programmation (emplacement, mot de passe choisi par la direction, anciens réglages du poste repris), le mode
direction (ouvrir, fermer), le changement de mot de passe, l'emplacement (rejoindre une boîte noire, ou la déplacer)
et le retrait de ce poste (aussi sans le fichier, s'il est perdu ou abîmé : mot de passe vérifié sur l'empreinte
gardée par le poste). Les paramètres eux-mêmes se règlent dans les fenêtres du devis, en mode direction
(`io.blackbox`).

09/12 : « Champs des techniciens… » (mode direction) : pour chaque champ déclaré (page du devis, plugins), masqué,
affiché figé ou laissé au technicien ; scellé dans la boîte (`blackbox.set_policy`)."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..i18n import tr
from ..io import blackbox as BB


class BlackBoxDialog(QDialog):
    """`ask(titre, question)` → mot de passe tapé ou None (essais : jamais de vraie fenêtre de saisie) ;
    `pick(titre)` → dossier ou fichier choisi, '' pour abandonner (essais) ; `confirm(titre, question)` → vrai pour
    oui (essais : jamais de vraie fenêtre de question)."""

    def __init__(self, parent=None, settings=None, ask=None, pick=None, confirm=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Boîte noire du devis'))
        if settings is None:
            settings = getattr(parent, 'settings', None)
        self.settings = BB._settings(settings)
        self._ask, self._pick, self._confirm = ask, pick, confirm
        lay = QVBoxLayout(self)
        intro = QLabel(tr('Les paramètres du devis (taux, marges, coefficients, textes, délais…) sont scellés dans un '
                          'fichier, d’ordinaire dans un dossier partagé : les postes calculent les devis sans les voir '
                          'ni les changer. Seule la direction, par son mot de passe, les programme.'))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.state = QLabel()
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setVisible(False)
        lay.addWidget(self.message)
        self.program_btn = QPushButton(tr('Programmer la boîte noire…'))
        self.program_btn.setToolTip(tr('Première programmation : emplacement du fichier et mot de passe de la '
                                       'direction ; les réglages actuels de ce poste y sont repris'))
        self.program_btn.clicked.connect(lambda _=False: self.create_box())
        self.direction_btn = QPushButton()
        self.direction_btn.clicked.connect(lambda _=False: self.toggle_direction())
        self.password_btn = QPushButton(tr('Changer le mot de passe…'))
        self.password_btn.clicked.connect(lambda _=False: self.change_password())
        self.join_btn = QPushButton(tr('Emplacement…'))
        self.join_btn.setToolTip(tr('Rejoindre une boîte noire existante (dossier partagé) ; en mode direction, '
                                    'aussi la déplacer'))
        self.join_btn.clicked.connect(lambda _=False: self.move_box())
        self.forget_btn = QPushButton(tr('Retirer de ce poste'))
        self.forget_btn.setToolTip(tr('Ce poste n’utilise plus la boîte noire (le fichier reste à sa place)'))
        self.forget_btn.clicked.connect(lambda _=False: self.forget_box())
        self.policy_btn = QPushButton(tr('Champs des techniciens…'))    # 09/12
        self.policy_btn.setToolTip(tr('Pour chaque paramètre du devis : masqué, affiché mais figé, ou laissé au '
                                      'technicien'))
        self.policy_btn.clicked.connect(lambda _=False: self.open_policy())
        for b in (self.program_btn, self.direction_btn, self.policy_btn, self.password_btn, self.join_btn,
                  self.forget_btn):
            lay.addWidget(b)
        row = QHBoxLayout()
        row.addStretch(1)
        self.close_btn = QPushButton(tr('Fermer'))
        self.close_btn.clicked.connect(lambda _=False: self.accept())
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.close_btn.setDefault(True)
        self.refresh()

    # --- état ------------------------------------------------------------------------------------------------------
    def refresh(self) -> dict:
        got = BB.info(self.settings)
        direction = BB.is_direction(self.settings)
        if got['etat'] == 'aucune':
            text = tr('Aucune boîte noire sur ce poste : les paramètres du devis se règlent librement.')
        elif got['etat'] == 'ok':
            text = tr('Boîte noire : {0}\nProgrammée le {1} — clé {2}\nSections : {3}').format(
                got['chemin'], got['date'].replace('T', ' '), got['cle'][:16],
                ', '.join(BB.label_of(n) for n in got['sections']) or '—')
        else:
            text = got['message']
        if direction:
            text += '\n' + tr('Mode direction ouvert : les paramètres du devis sont réglables et se scellent dans la '
                              'boîte noire.')
        self.state.setText(text)
        self.state.setStyleSheet('color: #c92a2a;' if got['etat'] == 'erreur' else '')
        boxed = got['etat'] != 'aucune'
        self.program_btn.setVisible(not boxed)
        self.direction_btn.setVisible(boxed and BB.location(self.settings) is not None)
        self.direction_btn.setText(tr('Fermer le mode direction') if direction else tr('Mode direction…'))
        self.password_btn.setVisible(direction)
        self.policy_btn.setVisible(direction and got['etat'] == 'ok')
        self.forget_btn.setVisible(direction or got['etat'] == 'erreur')   # secours : fichier perdu ou abîmé
        self.join_btn.setEnabled(not boxed or direction or BB.location(self.settings) is None
                                 or got['etat'] == 'erreur')
        return got

    def _say(self, text: str, error: bool = True) -> None:
        self.message.setText(text)
        self.message.setStyleSheet('color: #c92a2a;' if error else 'color: #2f9e44;')
        self.message.setVisible(bool(text))

    def _password(self, title: str, label: str) -> str | None:
        if self._ask is not None:
            return self._ask(title, label)
        text, ok = QInputDialog.getText(self, title, label, QLineEdit.EchoMode.Password)
        return text if ok else None

    def _choose(self, title: str) -> str:
        """Un dossier (la boîte noire y est `blackbox.FILE_NAME`)."""
        if self._pick is not None:
            return self._pick(title) or ''
        start = BB.location(self.settings)
        return QFileDialog.getExistingDirectory(self, title, str(start.parent) if start else '')

    # --- actions ---------------------------------------------------------------------------------------------------
    def create_box(self, path: str | None = None, password: str | None = None) -> bool:
        """Première programmation : le dossier (demandé), le mot de passe (demandé deux fois) ; les réglages actuels
        du poste (page du devis, plugins de devis) y sont repris. Rend vrai si elle est faite."""
        path = path or self._choose(tr('Dossier de la boîte noire (dossier partagé de préférence)'))
        if not path:
            return False
        if password is None:
            password = self._password(tr('Mot de passe de la direction'),
                                      tr('Mot de passe choisi par la direction ({0} caractères au moins) :')
                                      .format(BB.MIN_PASSWORD))
            if password is None:
                return False
            again = self._password(tr('Mot de passe de la direction'), tr('Le même mot de passe, encore :'))
            if again != password:
                self._say(tr('Les deux mots de passe diffèrent : rien n’est fait.'))
                return False
        try:
            done = BB.create(path, password, BB.collect(self.settings), self.settings)
        except BB.BlackBoxError as ex:
            self._say(str(ex))
            return False
        self._say(tr('Boîte noire programmée : {0}. Mode direction ouvert.').format(done), error=False)
        self.refresh()
        return True

    def toggle_direction(self, password: str | None = None, previous: str | None = None) -> bool:
        """Ouvre le mode direction (mot de passe demandé ; une boîte remplacée demande aussi l'ancien) ou le ferme.
        Rend vrai si le mode direction est ouvert à la fin."""
        if BB.is_direction(self.settings):
            BB.lock()
            self._say(tr('Mode direction fermé.'), error=False)
            self.refresh()
            return False
        if password is None:
            password = self._password(tr('Mode direction'), tr('Mot de passe de la direction :'))
            if password is None:
                return False
        if previous is None and BB.replaced(self.settings):
            previous = self._password(tr('Mode direction'), tr('Cette boîte noire n’est pas celle connue de ce poste. '
                                                               'Ancien mot de passe de la direction :'))
            if previous is None:
                return False
        try:
            BB.unlock(password, self.settings, previous)
        except BB.BlackBoxError as ex:
            self._say(str(ex))
            self.refresh()
            return False
        self._say(tr('Mode direction ouvert.'), error=False)
        self.refresh()
        return True

    def change_password(self, new: str | None = None) -> bool:
        if new is None:
            new = self._password(tr('Changer le mot de passe'), tr('Nouveau mot de passe ({0} caractères au moins) :')
                                 .format(BB.MIN_PASSWORD))
            if new is None:
                return False
            again = self._password(tr('Changer le mot de passe'), tr('Le même mot de passe, encore :'))
            if again != new:
                self._say(tr('Les deux mots de passe diffèrent : rien n’est fait.'))
                return False
        try:
            BB.change_password(new, self.settings)
        except BB.BlackBoxError as ex:
            self._say(str(ex))
            return False
        self._say(tr('Mot de passe changé.'), error=False)
        self.refresh()
        return True

    def _confirmed(self, title: str, question: str) -> bool:
        if self._confirm is not None:
            return bool(self._confirm(title, question))
        answer = QMessageBox.question(self, title, question,
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def move_box(self, path: str | None = None) -> bool:
        """Rejoindre une boîte noire existante (son fichier ou son dossier) ; en mode direction, la déplacer (dossier
        sans boîte noire : elle y est copiée, après confirmation, et l'ancien fichier renommé en `….vdbn.ancien`)."""
        path = path or self._choose(tr('Dossier de la boîte noire du devis'))
        if not path:
            return False
        if BB.is_move(path, self.settings):
            if not self._confirmed(tr('Déplacer la boîte noire'),
                                   tr('Déplacer la boîte noire vers {0} ?\nL’ancien fichier ({1}) sera renommé en '
                                      '« .ancien » : les postes qui le lisaient devront rejoindre le nouveau.')
                                   .format(BB.target(path), BB.location(self.settings))):
                return False
        notes = []
        try:
            done = BB.join(path, self.settings, notes)
        except BB.BlackBoxError as ex:
            self._say(str(ex))
            return False
        if notes:
            self._say(tr('Boîte noire de ce poste : {0}').format(done) + '\n' + '\n'.join(notes))
        else:
            self._say(tr('Boîte noire de ce poste : {0}').format(done), error=False)
        self.refresh()
        return True

    def open_policy(self, exec_dialog: bool = True, inform=None):
        """La fenêtre « Champs des techniciens » (mode direction) ; rend la fenêtre. `inform(texte)` : l'avis montré
        avant de fermer (d'office une boîte de message)."""
        dlg = PolicyDialog(self, self.settings, inform)
        if exec_dialog:
            dlg.exec()
            self.refresh()
        return dlg

    def forget_box(self, password: str | None = None) -> bool:
        """Retire la boîte noire de ce poste : en mode direction, ou (boîte perdue ou abîmée) sur le mot de passe de
        la direction vérifié contre l'empreinte gardée par le poste ; la direction peut ensuite en programmer une
        nouvelle."""
        if password is None and not BB.is_direction(self.settings):
            password = self._password(tr('Retirer de ce poste'),
                                      tr('Boîte noire perdue ou abîmée : mot de passe de la direction (vérifié sur '
                                         'l’empreinte gardée par ce poste) :'))
            if password is None:
                return False
        try:
            BB.forget(self.settings, password)
        except BB.BlackBoxError as ex:
            self._say(str(ex))
            return False
        self._say(tr('Ce poste n’utilise plus la boîte noire.'), error=False)
        self.refresh()
        return True


class PolicyDialog(QDialog):
    """« Champs des techniciens » (09/12) : un tableau des champs déclarés de chaque section de la boîte noire, avec
    leur état (masqué, affiché figé, laissé au technicien) ; OK les scelle (mode direction)."""

    def __init__(self, parent=None, settings=None, inform=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Champs des techniciens'))
        self.setSizeGripEnabled(True)
        self.settings = BB._settings(settings)
        self.inform = inform or (lambda text: QMessageBox.information(self, tr('Champs des techniciens'), text))
        self.note = ''                                   # l'avis du scellement (fichier altéré : réglages oubliés)
        lay = QVBoxLayout(self)
        intro = QLabel(tr('Masqué : le technicien ne le voit pas, la valeur scellée s’applique. Affiché, figé : il le '
                          'voit sans pouvoir le changer. Laissé au technicien : il le règle lui-même, sa valeur reste '
                          'sur son poste (la valeur scellée n’est que celle d’office).'))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr('Paramètre'), tr('Pour le technicien')])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        lay.addWidget(self.table, 1)
        self.combos = {}                                 # (section, champ) → liste des états
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setVisible(False)
        lay.addWidget(self.message)
        for name in BB.sources():
            fields = BB.fields_of(name)
            if not fields:
                continue
            try:
                cur = BB.policy(name, self.settings) or {}
            except BB.BlackBoxError as ex:
                self._say(str(ex))
                cur = {}
            r = self.table.rowCount()
            self.table.insertRow(r)
            head = QTableWidgetItem(BB.label_of(name))
            f = head.font()
            f.setBold(True)
            head.setFont(f)
            self.table.setItem(r, 0, head)
            self.table.setSpan(r, 0, 1, 2)
            for key, label, default in fields:
                r = self.table.rowCount()
                self.table.insertRow(r)
                self.table.setItem(r, 0, QTableWidgetItem(tr(label)))
                c = QComboBox()
                for st in BB.STATES:
                    c.addItem(tr(BB.STATE_LABELS[st]), st)
                c.setCurrentIndex(max(0, c.findData(cur.get(key, default))))
                self.table.setCellWidget(r, 1, c)
                self.combos[(name, key)] = c
        self.table.resizeColumnToContents(0)
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok_btn = QPushButton(tr('Sceller'))
        self.ok_btn.clicked.connect(lambda _=False: self.accept())
        cancel = QPushButton(tr('Annuler'))
        cancel.clicked.connect(lambda _=False: self.reject())
        row.addWidget(self.ok_btn)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.resize(560, 520)

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setStyleSheet('color: #c92a2a;')
        self.message.setVisible(bool(text))

    def set_state(self, name: str, key: str, state: str) -> None:
        c = self.combos[(name, key)]
        c.setCurrentIndex(c.findData(state))

    def states(self) -> dict:
        """{section : {champ : état}} choisis dans la fenêtre."""
        out = {}
        for (name, key), c in self.combos.items():
            out.setdefault(name, {})[key] = c.currentData()
        return out

    def apply(self) -> bool:
        """Les états choisis scellés dans la boîte noire ; rend vrai si c'est fait (refus dit dans la fenêtre)."""
        try:
            note = BB.set_policy(self.states(), self.settings)
        except (BB.BlackBoxError, ValueError) as ex:
            self._say(str(ex))
            return False
        self.note = note or ''
        if note:
            self._say(note)
        return True

    def accept(self) -> None:
        if self.apply():
            if self.note:                                # sinon perdu à la fermeture
                self.inform(self.note)
            super().accept()


def open_blackbox(parent=None, settings=None, exec_dialog: bool = True, ask=None, pick=None,
                  confirm=None) -> BlackBoxDialog | None:
    """La fenêtre de la boîte noire du devis ; `exec_dialog=False` : rendue sans être montrée (essais). Depuis un BAT
    ouvert : refusée, avec où aller (None)."""
    if BB.from_bat(settings):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(parent, tr('Boîte noire du devis'), BB.bat_refusal())
        return None
    dlg = BlackBoxDialog(parent, settings, ask, pick, confirm)
    if exec_dialog:
        dlg.exec()
    return dlg
