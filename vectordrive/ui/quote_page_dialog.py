"""Fenêtre « Page PDF du devis » (demande du 28/11) : toute la mise en page de la page du devis, avec son aperçu ;
modèles de mise en page enregistrés et repris ; le PDF d'une page. La mise en page réglée ici est aussi celle de la
page 2 du BAT (« Joindre le devis en page 2 »).

08/12 : onglet « Délais » (les trois délais à cocher, cases remplissables dans le PDF) ; avec une boîte noire du devis
(`io.blackbox`), la mise en page et les délais sont figés hors mode direction (bouton « Direction… ») et se scellent
dans la boîte noire en mode direction.

09/12 : sous boîte noire, chaque ligne de réglage suit l'état que la direction donne à son champ
(`quote_page.PAGE_FIELDS`) : masquée, affichée grisée (figée) ou réglable par le technicien (gardée sur son poste)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
                               QPushButton, QSpinBox, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr
from ..io import blackbox as BB
from ..io import quote_page as QP

PREVIEW_W, PREVIEW_H = 340, 470


class QuotePageDialog(QDialog):
    """Réglages de la page du devis (`io.quote_page.QuoteLayout`) et données propres à ce devis (numéro, date,
    client…) ; aperçu en direct. `data` : le devis (sans devis : un exemple, pour régler la mise en page). `doc` : le
    dessin, qui garde numéro, date, référence et client du devis (`quote_page.doc_fields`) : la page 2 du BAT les
    relit ; `doc_changed` est vrai quand la fenêtre les y a changés."""

    def __init__(self, parent=None, data=None, settings=None, doc=None, info=None):
        super().__init__(parent)
        import datetime as dt
        self.setWindowTitle(tr('Page PDF du devis'))
        self.setSizeGripEnabled(True)
        if settings is None:
            settings = getattr(parent, 'settings', None)
        self.settings = QP._settings(settings)
        self.example = not (isinstance(data, dict) and QP.normalized(data)['lignes'])
        self.base = QP.normalized(QP.sample() if self.example else data)
        self.hints = {}                                  # exemple : numéro et client en texte d'aide, jamais en valeur
        if self.example:
            for k in ('numero', 'client'):
                self.hints[k], self.base[k] = self.base[k], ''
        self.doc, self.doc_changed = doc, False
        self._doc_saved = QP.kept_fields(doc, info) if doc is not None else {k: '' for k in QP.DOC_FIELDS}
        got = self.base['client']
        self.base.update({k: v for k, v in self._doc_saved.items() if v.strip()})   # ce que le dessin garde prime
        if got.strip() and not QP.same_client(got, self.base['client']):
            self.base['client_info'] = self.base['client_logo'] = ''     # l'adresse et le logo de l'autre client
        if not self.base['date'].strip():
            self.base['date'] = dt.date.today().strftime('%d/%m/%Y')
        self._doc_first = {k: self.base[k] for k in QP.DOC_FIELDS}   # les valeurs d'ouverture
        self._addr_from_book = False                     # l'adresse montrée vient-elle du carnet ?
        self.last_path = ''
        self.box_error = ''                              # boîte noire du devis inutilisable : sa raison (08/12)
        try:
            L = self._layout_now()
        except BB.BlackBoxError as ex:
            self.box_error, L = str(ex), QP.QuoteLayout()
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        lay.addLayout(left, 1)
        self.tabs = QTabWidget()
        left.addWidget(self.tabs, 1)
        # --- le devis : titre, numéro, date, client ---
        f = self._tab(tr('Devis'))
        self.title = QLineEdit(L.title)
        self.title.setPlaceholderText(tr('Devis'))
        f.addRow(tr('Titre'), self.title)
        self.number = QLineEdit(self.base['numero'])
        self.number.setPlaceholderText(self.hints.get('numero', ''))
        f.addRow(tr('Numéro'), self.number)
        self.date = QLineEdit(self.base['date'])
        f.addRow(tr('Date'), self.date)
        self.reference = QLineEdit(self.base['reference'])
        f.addRow(tr('Référence'), self.reference)
        self.client = QComboBox()
        self.client.setEditable(True)
        self.client.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)   # Entrée : valide, sans ligne de plus
        self.client.setToolTip(tr('Un client du carnet de clients (ses coordonnées et son logo), ou un nom tapé'))
        self._fill_clients(self.base['client'])
        self.client.lineEdit().setPlaceholderText(self.hints.get('client', ''))
        self.client.activated.connect(lambda _i: self._client_chosen())
        self.client.editTextChanged.connect(lambda _t: self._client_typed())
        f.addRow(tr('Client'), self.client)
        self.client_info = QPlainTextEdit(self.base['client_info'])
        self.client_info.setFixedHeight(64)
        self.client_info.setPlaceholderText(tr('Adresse du client (prise dans le carnet s’il y est)'))
        self.client_info.textChanged.connect(self._later)
        f.addRow(tr('Coordonnées'), self.client_info)
        self.keep_btn = QPushButton(tr('Garder au carnet'))
        self.keep_btn.setToolTip(tr('Le client et ses coordonnées gardés dans le carnet de clients (celui du BAT)'))
        self.keep_btn.clicked.connect(lambda _=False: self.keep_client())
        f.addRow(self.keep_btn)
        self.checks = {}
        for key, label in (('show_number', 'Numéro'), ('show_date', 'Date'), ('show_reference', 'Référence'),
                           ('show_client', 'Client et ses coordonnées'), ('client_logo', 'Logo du client (carnet)')):
            self.checks[key] = self._check(tr(label), getattr(L, key), f)
        self.title.textChanged.connect(self._later)
        for e in (self.number, self.date, self.reference):          # gardés dans le dessin à chaque changement
            e.textChanged.connect(lambda _t: self._field_changed())
        # --- l'en-tête : logo, entreprise ---
        f = self._tab(tr('En-tête'))
        row = QHBoxLayout()
        self.logo = QLineEdit(L.logo)
        self.logo.setPlaceholderText(tr('Sans logo'))
        self.logo.textChanged.connect(self._later)
        b = QPushButton(tr('Choisir…'))
        b.clicked.connect(lambda _=False: self.pick_logo())
        row.addWidget(self.logo, 1)
        row.addWidget(b)
        f.addRow(tr('Logo'), row)
        self.logo_h = self._spin(L.logo_h, *QP.LOGO, ' mm', 1, f, tr('Hauteur du logo'))
        self.company = QPlainTextEdit(L.company)
        self.company.setFixedHeight(90)
        self.company.setPlaceholderText(tr('Nom de l’entreprise\nAdresse\nTéléphone, courriel, SIRET…'))
        self.company.textChanged.connect(self._later)
        f.addRow(tr('Entreprise'), self.company)
        self.company_side = self._combo([('gauche', tr('À gauche, à côté du logo')), ('droite', tr('À droite'))],
                                        L.company_side)
        f.addRow(tr('Place de l’entreprise'), self.company_side)
        # --- le tableau : colonnes, leur ordre et leurs intitulés ---
        f = self._tab(tr('Tableau'))
        self.cols = QListWidget()
        self.cols.setToolTip(tr('Cocher les colonnes montrées ; ↑ / ↓ les rangent ; double clic : renommer '
                                'l’intitulé'))
        self.cols.itemChanged.connect(lambda it: self._column_checked(it))
        f.addRow(self.cols)
        row = QHBoxLayout()
        self.col_moves = []                              # ↑ / ↓ (09/12 : leur ligne suit le champ « tableau »)
        for label, step in (('↑', -1), ('↓', 1)):
            b = QPushButton(label)
            self.col_moves.append(b)
            b.clicked.connect(lambda _=False, s=step: self.move_column(s))
            row.addWidget(b)
        row.addStretch(1)
        f.addRow(row)
        self.checks['grid'] = self._check(tr('Traits du tableau'), L.grid, f)
        self.checks['zebra'] = self._check(tr('Une ligne sur deux sur fond clair'), L.zebra, f)
        # --- les totaux ---
        f = self._tab(tr('Totaux'))
        self.checks['show_ht'] = self._check(tr('Total HT'), L.show_ht, f)
        self.discount = self._spin(L.discount, *QP.RATE, ' %', 2, f, tr('Remise sur le total'))
        self.checks['show_tva'] = self._check(tr('TVA'), L.show_tva, f)
        self.tva = self._spin(L.tva, *QP.RATE, ' %', 2, f, tr('Taux de TVA'))
        self.checks['show_ttc'] = self._check(tr('Total TTC'), L.show_ttc, f)
        self.currency = QLineEdit(L.currency)
        self.currency.textChanged.connect(self._later)
        f.addRow(tr('Devise'), self.currency)
        self.decimals = QSpinBox()
        self.decimals.setRange(*QP.DECIMALS)
        self.decimals.setValue(int(L.decimals))
        self.decimals.valueChanged.connect(self._later)
        f.addRow(tr('Décimales des prix'), self.decimals)
        # --- conditions et pied de page ---
        f = self._tab(tr('Textes'))
        self.conditions = QPlainTextEdit(L.conditions)
        self.conditions.setPlaceholderText(tr('Conditions de paiement, validité du devis, mentions…'))
        self.conditions.textChanged.connect(self._later)
        f.addRow(tr('Conditions'), self.conditions)
        self.footer = QPlainTextEdit(L.footer)
        self.footer.setFixedHeight(64)
        self.footer.textChanged.connect(self._later)
        f.addRow(tr('Pied de page'), self.footer)
        # --- les délais à cocher (08/12 : devis à choix multiple, PDF remplissable) ---
        f = self._tab(tr('Délais'))
        self.checks['show_delays'] = self._check(tr('Délais à cocher (devis à choix multiple)'), L.show_delays, f)
        self.checks['fillable'] = self._check(tr('Cases remplissables dans le PDF (le client les coche à l’écran)'),
                                              L.fillable, f)
        self.delays_title = QLineEdit(L.delays_title)
        self.delays_title.setPlaceholderText(tr('Délai : cochez votre choix'))
        self.delays_title.textChanged.connect(self._later)
        f.addRow(tr('Titre'), self.delays_title)
        self.delay_edits = {}
        for x in QP.clean_delays(L.delays):
            k = x['cle']
            row = QHBoxLayout()
            lab, dur = QLineEdit(x['libelle']), QLineEdit(x['duree'])
            lab.setPlaceholderText(tr(QP.DELAY_LABELS[k]))
            lab.setToolTip(tr('Libellé du délai (vide : celui d’office)'))
            dur.setPlaceholderText(tr(QP.DELAY_DURATIONS[k]))
            dur.setToolTip(tr('Durée annoncée (vide : celle d’office)'))
            maj = QDoubleSpinBox()
            maj.setRange(*QP.MAJORATION)
            maj.setDecimals(1)
            maj.setSuffix(' %')
            maj.setValue(float(x['majoration']))
            maj.setToolTip(tr('Majoration (positif) ou remise (négatif) de ce délai'))
            for e in (lab, dur):
                e.textChanged.connect(self._later)
            maj.valueChanged.connect(self._later)
            row.addWidget(lab, 2)
            row.addWidget(dur, 2)
            row.addWidget(maj, 1)
            f.addRow(tr(QP.DELAY_LABELS[k]), row)
            self.delay_edits[k] = (lab, dur, maj)
        hint = QLabel(tr('La majoration s’applique au total de la page quand le calcul du devis ne donne pas lui-même '
                         'le prix de ce délai.'))
        hint.setWordWrap(True)
        f.addRow(hint)
        self.delays_hint = hint                          # sa ligne suit le champ « délais » (09/12)
        # --- police, tailles, couleurs, marges, format ---
        f = self._tab(tr('Style'))
        self.font_box = QComboBox()
        self.font_box.setEditable(True)
        self.font_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.font_box.addItems(QFontDatabase.families())
        self.font_box.setEditText(L.font)
        self.font_box.editTextChanged.connect(self._later)
        f.addRow(tr('Police'), self.font_box)
        self.sizes = {}
        for key, label in (('size_title', 'Taille du titre'), ('size_company', 'Taille du nom de l’entreprise'),
                           ('size_text', 'Taille du texte'), ('size_small', 'Taille des conditions et du pied')):
            self.sizes[key] = self._spin(getattr(L, key), *QP.SIZE, ' mm', 1, f, tr(label))
        self.colors = {}
        for key, label in (('color_text', 'Couleur du texte'), ('color_accent', 'Couleur du titre et des totaux'),
                           ('color_header', 'Fond des intitulés (vide : aucun)'),
                           ('color_lines', 'Couleur des traits')):
            row = QHBoxLayout()
            e = QLineEdit(getattr(L, key))
            e.setPlaceholderText('#rrvvbb')
            e.textChanged.connect(self._later)
            b = QPushButton('…')
            b.clicked.connect(lambda _=False, k=key: self.pick_color(k))
            row.addWidget(e, 1)
            row.addWidget(b)
            f.addRow(tr(label), row)
            self.colors[key] = e
        self.margins = {}
        for key, label in (('margin_top', 'Marge du haut'), ('margin_bottom', 'Marge du bas'),
                           ('margin_left', 'Marge de gauche'), ('margin_right', 'Marge de droite')):
            self.margins[key] = self._spin(getattr(L, key), *QP.MARGIN, ' mm', 1, f, tr(label))
        from ..io import proof
        self.page = self._combo([(k, k) for k in proof.PAGES], L.page)
        f.addRow(tr('Format'), self.page)
        self.orient = self._combo([('portrait', tr('Portrait')), ('paysage', tr('Paysage'))], L.orientation)
        f.addRow(tr('Orientation'), self.orient)
        # --- à droite : modèles, aperçu, boutons ---
        right = QVBoxLayout()
        lay.addLayout(right)
        row = QHBoxLayout()
        self.template = QComboBox()
        self.template.setToolTip(tr('Mises en page gardées sous un nom (sans le numéro, la date ni le client)'))
        self.template.activated.connect(lambda i: self.load_template(self.template.itemData(i)))
        self.template_save = b = QPushButton(tr('Enregistrer…'))
        b.clicked.connect(lambda _=False: self.save_template())
        self.template_del = QPushButton(tr('Supprimer'))
        self.template_del.clicked.connect(lambda _=False: self.delete_template())
        self.template_label = QLabel(tr('Modèle'))
        row.addWidget(self.template_label)
        row.addWidget(self.template, 1)
        row.addWidget(b)
        row.addWidget(self.template_del)
        right.addLayout(row)
        self.preview = QLabel()
        self.preview.setFixedSize(PREVIEW_W, PREVIEW_H)
        right.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)
        self.turn = QWidget()                            # 23/12 : les pages d'un long devis, une à la fois
        row = QHBoxLayout(self.turn)
        row.setContentsMargins(0, 0, 0, 0)
        self.page_label, self._page_at = QLabel(), 0
        self.page_prev, self.page_next = QToolButton(), QToolButton()
        for b, arrow, d, tip in ((self.page_prev, Qt.ArrowType.LeftArrow, -1, tr('Page précédente')),
                                 (self.page_next, Qt.ArrowType.RightArrow, 1, tr('Page suivante'))):
            b.setArrowType(arrow)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, d=d: self.turn_page(d))
        row.addStretch(1)
        for b in (self.page_prev, self.page_label, self.page_next):
            row.addWidget(b)
        row.addStretch(1)
        self.turn.hide()
        right.addWidget(self.turn)
        self.note = QLabel(tr('Exemple : aucun devis calculé — la mise en page réglée ici sert aux prochains devis et '
                              'à la page 2 du BAT') if self.example else '')
        self.note.setWordWrap(True)
        self.note.setVisible(self.example)
        right.addWidget(self.note)
        self.missing = QLabel()                          # ce qui ne tient pas sur la page
        self.missing.setWordWrap(True)
        self.missing.setStyleSheet('color: #e8590c;')
        self.missing.hide()
        right.addWidget(self.missing)
        self.lock_note = QLabel()                        # boîte noire du devis (08/12)
        self.lock_note.setWordWrap(True)
        right.addWidget(self.lock_note)
        row = QHBoxLayout()
        self.direction_btn = QPushButton(tr('Direction…'))
        self.direction_btn.setToolTip(tr('Boîte noire du devis : paramètres figés pour les postes, programmés par la '
                                         'direction (mot de passe)'))
        self.direction_btn.clicked.connect(lambda _=False: self.open_direction())
        self.seal_btn = QPushButton(tr('Sceller dans la boîte noire'))
        self.seal_btn.setToolTip(tr('La mise en page et les délais réglés ici deviennent ceux de tous les postes'))
        self.seal_btn.clicked.connect(lambda _=False: self.seal())
        row.addWidget(self.direction_btn)
        row.addWidget(self.seal_btn)
        row.addStretch(1)
        right.addLayout(row)
        row = QHBoxLayout()
        self.pdf_btn = QPushButton(tr('Enregistrer le PDF…'))
        self.pdf_btn.clicked.connect(lambda _=False: self.write_pdf())
        self.close_btn = close = QPushButton(tr('Fermer'))
        close.clicked.connect(lambda _=False: self.accept())
        row.addStretch(1)
        row.addWidget(self.pdf_btn)
        row.addWidget(close)
        right.addLayout(row)
        # Entrée valide la fenêtre (Fermer, qui accepte) ; aucun autre bouton n'est appuyé par Entrée — « Garder au
        # carnet », premier de la fenêtre, l'était (demande du 29/11) ; Échap annule
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        close.setDefault(True)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)
        self._fill_columns(L)
        self._fill_templates()
        self.refresh()
        self._apply_box()

    def accept(self) -> None:
        """Validée (Entrée ou Fermer) : la mise en page tapée à l'instant est gardée sans attendre l'aperçu
        différé ; en mode direction, scellée dans la boîte noire si elle a changé (08/12)."""
        if self._timer.isActive():
            self._timer.stop()
            self.refresh()
        if BB.active(self.settings) and BB.is_direction(self.settings) and not self.box_error:
            try:
                sealed = QP.sealed_layout(self.settings).to_dict()
            except (BB.BlackBoxError, AttributeError):
                sealed = None
            if sealed != self.layout_values().to_dict():
                self.seal()
        super().accept()

    # --- boîte noire du devis (08/12) --------------------------------------------------------------------------------
    def _apply_box(self) -> None:
        """Hors mode direction, une boîte noire fige la mise en page et les délais (numéro, date, référence et client
        se tapent toujours) ; une boîte noire inutilisable refuse aussi le PDF. En mode direction, tout se règle et se
        scelle."""
        boxed, direction = BB.active(self.settings), BB.is_direction(self.settings)
        locked = bool(self.box_error) or (boxed and not direction)
        states = {}                                      # 09/12 : l'état de chaque champ donné par la direction
        if locked and not self.box_error:
            try:
                states = BB.policy(BB.PAGE_SECTION, self.settings) or {}
            except BB.BlackBoxError as ex:
                self.box_error = str(ex)
        for key, widgets in self.policy_widgets().items():
            st = states.get(key, BB.HIDDEN) if locked else BB.FREE
            for w in widgets:                            # masqué : ligne cachée ; affiché : grisée ; libre : réglable
                self._set_row(w, st != BB.HIDDEN, st == BB.FREE)
        for i in range(1, self.tabs.count()):            # un onglet sans ligne montrée est masqué
            f = self.tabs.widget(i).layout()
            shown = any(f.isRowVisible(r) for r in range(f.rowCount()))
            self.tabs.widget(i).setEnabled(shown)
            self.tabs.setTabVisible(i, shown)
        if locked and not self.tabs.isTabVisible(self.tabs.currentIndex()):
            self.tabs.setCurrentIndex(0)
        free = locked and BB.FREE in states.values()
        for w in (self.template, self.template_save):
            w.setEnabled(not locked)
        for w in (self.template_label, self.template, self.template_save, self.template_del):
            w.setVisible(not locked)
        self.template_del.setEnabled(not locked and bool(self.template.currentData()))
        self.seal_btn.setVisible(boxed and direction and not self.box_error)
        self.pdf_btn.setEnabled(not self.box_error)
        if self.box_error:
            text = self.box_error
        elif locked:
            text = tr('Mise en page et délais figés par la direction (boîte noire du devis).')
            if free:
                text += '\n' + tr('Les réglages laissés au technicien se règlent ici et restent sur ce poste.')
        elif boxed:
            text = tr('Mode direction : la mise en page et les délais se scellent dans la boîte noire (« Sceller », ou '
                      'en fermant par Fermer).')
        else:
            text = ''
        self.lock_note.setText(text)
        self.lock_note.setStyleSheet('color: #c92a2a;' if self.box_error else '')
        self.lock_note.setVisible(bool(text))

    def policy_widgets(self) -> dict:
        """{champ de `quote_page.PAGE_FIELDS` : les réglages de la fenêtre qui le montrent} (09/12)."""
        c = self.checks
        return {'title': [self.title],
                'show_fields': [c[k] for k in ('show_number', 'show_date', 'show_reference', 'show_client',
                                               'client_logo')],
                'entete': [self.logo, self.logo_h, self.company, self.company_side],
                'tableau': [self.cols, *self.col_moves, c['grid'], c['zebra']],
                'totaux': [c['show_ht'], c['show_ttc'], self.currency, self.decimals],
                'remise': [self.discount], 'tva': [c['show_tva'], self.tva],
                'conditions': [self.conditions], 'footer': [self.footer],
                'delais': [c['show_delays'], c['fillable'], self.delays_title, self.delays_hint,
                           *[w for edits in self.delay_edits.values() for w in edits]],
                'style': [self.font_box, *self.sizes.values(), *self.colors.values(), *self.margins.values(),
                          self.page, self.orient]}

    def _set_row(self, w, visible: bool, enabled: bool) -> None:
        """La ligne du formulaire qui porte `w` (seul, ou dans une rangée) : montrée ou non ; ses réglages et son
        libellé réglables ou grisés."""
        for i in range(self.tabs.count()):
            f = self.tabs.widget(i).layout()
            row = f.getWidgetPosition(w)[0]
            for r in range(f.rowCount()) if row < 0 else ():
                it = f.itemAt(r, QFormLayout.ItemRole.FieldRole)
                if it is not None and it.layout() is not None and it.layout().indexOf(w) >= 0:
                    row = r
                    break
            if row < 0:
                continue
            f.setRowVisible(row, visible)
            for role in (QFormLayout.ItemRole.LabelRole, QFormLayout.ItemRole.FieldRole,
                         QFormLayout.ItemRole.SpanningRole):
                it = f.itemAt(row, role)
                if it is None:
                    continue
                if it.widget() is not None:
                    it.widget().setEnabled(enabled)
                elif it.layout() is not None:
                    for k in range(it.layout().count()):
                        sub = it.layout().itemAt(k).widget()
                        if sub is not None:
                            sub.setEnabled(enabled)
            return

    def _layout_now(self) -> QP.QuoteLayout:
        """La mise en page montrée : en mode direction, celle scellée (sans les champs du technicien) ; sinon celle
        en vigueur (09/12). Lève `BlackBoxError`."""
        if BB.active(self.settings) and BB.is_direction(self.settings):
            sealed = QP.sealed_layout(self.settings)
            if sealed is not None:
                return sealed
        return QP.saved_layout(self.settings)

    def box_changed(self) -> None:
        """La boîte noire a peut-être changé (programmée, mode direction ouvert ou fermé) : la mise en page en vigueur
        reprise, la fenêtre figée ou non."""
        self.box_error = ''
        try:
            L = self._layout_now()
        except BB.BlackBoxError as ex:
            self.box_error, L = str(ex), QP.QuoteLayout()
        self.load_layout(L)
        self._apply_box()

    def open_direction(self, exec_dialog: bool = True, ask=None, pick=None):
        """La fenêtre « Boîte noire du devis » (la mise en page tapée gardée d'abord : la première programmation la
        reprend) ; au retour, `box_changed`. Rend la fenêtre."""
        from .blackbox_dialog import open_blackbox
        if self._timer.isActive():
            self._timer.stop()
            self.refresh()
        dlg = open_blackbox(self, self.settings, exec_dialog=exec_dialog, ask=ask, pick=pick)
        if exec_dialog:
            self.box_changed()
        return dlg

    def seal(self) -> bool:
        """En mode direction : la mise en page et les délais réglés ici scellés dans la boîte noire."""
        try:
            note = BB.program({BB.PAGE_SECTION: self.layout_values().to_dict()}, self.settings)
        except BB.BlackBoxError as ex:
            self.lock_note.setText(str(ex))
            self.lock_note.setStyleSheet('color: #c92a2a;')
            self.lock_note.setVisible(True)
            return False
        done = tr('Mise en page et délais scellés dans la boîte noire.')
        self.lock_note.setText(done + ('\n' + note if note else ''))
        self.lock_note.setStyleSheet('color: #c92a2a;' if note else '')   # fichier altéré : autres réglages oubliés
        self.lock_note.setVisible(True)
        return True

    # --- petits outils ---------------------------------------------------------------------------------------------
    def _tab(self, title: str):
        w = QWidget()
        f = QFormLayout(w)
        self.tabs.addTab(w, title)
        return f

    def _check(self, label: str, on: bool, form) -> QCheckBox:
        c = QCheckBox(label)
        c.setChecked(bool(on))
        c.toggled.connect(self._later)
        form.addRow(c)
        return c

    def _spin(self, value, lo, hi, suffix, dec, form, label) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(dec)
        s.setSuffix(suffix)
        s.setValue(float(value))
        s.valueChanged.connect(self._later)
        form.addRow(label, s)
        return s

    def _combo(self, items, current) -> QComboBox:
        c = QComboBox()
        for value, label in items:
            c.addItem(label, value)
        c.setCurrentIndex(max(0, c.findData(current)))
        c.currentIndexChanged.connect(self._later)
        return c

    def _later(self, *_a) -> None:
        self._timer.start(150)

    # --- colonnes --------------------------------------------------------------------------------------------------
    def _fill_columns(self, L) -> None:
        self.cols.blockSignals(True)
        self.cols.clear()
        order = [k for k in L.columns if k in QP.COLUMNS] + [k for k in QP.COLUMNS if k not in L.columns]
        for k in order:
            it = QListWidgetItem(QP.column_label(k, L))
            it.setData(Qt.ItemDataRole.UserRole, k)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable)
            it.setCheckState(Qt.CheckState.Checked if k in L.columns else Qt.CheckState.Unchecked)
            self.cols.addItem(it)
        self.cols.blockSignals(False)

    def _column_checked(self, it) -> None:
        """Au moins une colonne reste cochée : la dernière décochée est recochée, et c'est dit."""
        on = any(self.cols.item(i).checkState() == Qt.CheckState.Checked for i in range(self.cols.count()))
        if not on and it is not None:
            self.cols.blockSignals(True)
            it.setCheckState(Qt.CheckState.Checked)
            self.cols.blockSignals(False)
            self.note.setText(tr('Le tableau garde au moins une colonne.'))
            self.note.setVisible(True)
        self._later()

    def move_column(self, step: int) -> None:
        """La colonne choisie montée (−1) ou descendue (+1) d'un rang."""
        r = self.cols.currentRow()
        if r < 0 or not 0 <= r + step < self.cols.count():
            return
        self.cols.blockSignals(True)
        it = self.cols.takeItem(r)
        self.cols.insertItem(r + step, it)
        self.cols.setCurrentRow(r + step)
        self.cols.blockSignals(False)
        self._later()

    # --- réglages ↔ fenêtre ----------------------------------------------------------------------------------------
    def layout_values(self) -> QP.QuoteLayout:
        """La mise en page réglée dans la fenêtre."""
        L = QP.QuoteLayout()
        L.title = self.title.text().strip()
        L.logo, L.logo_h = self.logo.text().strip(), self.logo_h.value()
        L.company, L.company_side = self.company.toPlainText(), self.company_side.currentData()
        for key, c in self.checks.items():
            setattr(L, key, c.isChecked())
        cols, labels = [], {}
        for i in range(self.cols.count()):
            it = self.cols.item(i)
            k = it.data(Qt.ItemDataRole.UserRole)
            if it.checkState() == Qt.CheckState.Checked:
                cols.append(k)
            lab = it.text().strip()
            if lab and lab != tr(QP.COLUMNS[k][0]):
                labels[k] = lab
        L.columns, L.labels = cols, labels
        L.discount, L.tva = self.discount.value(), self.tva.value()
        L.currency, L.decimals = self.currency.text().strip(), self.decimals.value()
        L.conditions, L.footer = self.conditions.toPlainText(), self.footer.toPlainText()
        L.font = self.font_box.currentText().strip()
        for key, s in list(self.sizes.items()) + list(self.margins.items()):
            setattr(L, key, s.value())
        for key, e in self.colors.items():
            v = e.text().strip()
            setattr(L, key, v if (not v and key == 'color_header') or QP.is_color(v) else getattr(L, key))
        L.page, L.orientation = self.page.currentData(), self.orient.currentData()
        L.delays_title = self.delays_title.text().strip()
        L.delays = [{'cle': k, 'libelle': lab.text().strip(), 'duree': dur.text().strip(), 'majoration': maj.value()}
                    for k, (lab, dur, maj) in self.delay_edits.items()]
        return L.bounded()

    def load_layout(self, L: QP.QuoteLayout) -> None:
        """La mise en page `L` posée dans la fenêtre (modèle repris)."""
        self.title.setText(L.title)
        self.logo.setText(L.logo)
        self.logo_h.setValue(L.logo_h)
        self.company.setPlainText(L.company)
        self.company_side.setCurrentIndex(max(0, self.company_side.findData(L.company_side)))
        for key, c in self.checks.items():
            c.setChecked(bool(getattr(L, key)))
        self._fill_columns(L)
        self.discount.setValue(L.discount)
        self.tva.setValue(L.tva)
        self.currency.setText(L.currency)
        self.decimals.setValue(int(L.decimals))
        self.conditions.setPlainText(L.conditions)
        self.footer.setPlainText(L.footer)
        self.font_box.setEditText(L.font)
        for key, s in list(self.sizes.items()) + list(self.margins.items()):
            s.setValue(float(getattr(L, key)))
        for key, e in self.colors.items():
            e.setText(getattr(L, key))
        self.page.setCurrentIndex(max(0, self.page.findData(L.page)))
        self.orient.setCurrentIndex(max(0, self.orient.findData(L.orientation)))
        self.delays_title.setText(L.delays_title)
        for x in QP.clean_delays(L.delays):
            lab, dur, maj = self.delay_edits[x['cle']]
            lab.setText(x['libelle'])
            dur.setText(x['duree'])
            maj.setValue(float(x['majoration']))
        self.refresh()

    def fields(self) -> dict:
        """Numéro, date, référence et client tels que tapés dans la fenêtre (sans les textes d'aide de l'exemple)."""
        return {'numero': self.number.text().strip(), 'date': self.date.text().strip(),
                'reference': self.reference.text().strip(), 'client': self.client.currentText().strip()}

    def data(self) -> dict:
        """Le devis montré : celui reçu, avec le numéro, la date, la référence et le client de la fenêtre (ses
        coordonnées et son logo complétés par le carnet) ; l'exemple montre ses textes d'aide là où rien n'est
        tapé."""
        d = dict(self.base)
        d.update(self.fields(), client_info=self.client_info.toPlainText().strip())
        for k, hint in self.hints.items():
            d[k] = d[k] or hint
        if d['client'] != (self.base['client'] or self.hints.get('client', '')):
            d['client_logo'] = ''                        # un autre client : son logo, pas celui du devis reçu
        return QP.with_client(d, self.settings)

    def page_now(self) -> QP.QuotePage:
        return QP.build(self.data(), self.layout_values())

    def turn_page(self, d: int) -> None:
        """L'aperçu montre la page suivante (`d` = 1) ou précédente (-1) du devis."""
        self._page_at += d
        self.show_page(self.page_now())

    def show_page(self, pg) -> None:
        """Peint le devis `pg` dans l'aperçu : la page où l'on en est, et les flèches s'il y en a plusieurs."""
        from .batdialog import paint_page
        pages = [pg, *pg.suite]
        self._page_at = k = max(0, min(self._page_at, len(pages) - 1))
        self.preview.setPixmap(paint_page(pages[k].prims, pages[k].width, pages[k].height, PREVIEW_W, PREVIEW_H))
        self.page_label.setText(tr('Page {0} / {1}').format(k + 1, len(pages)))
        self.page_prev.setEnabled(k > 0)
        self.page_next.setEnabled(k < len(pages) - 1)
        self.turn.setVisible(len(pages) > 1)

    def refresh(self) -> None:
        """L'aperçu refait ; la mise en page gardée (celle des prochains devis et du BAT)."""
        L = self.layout_values()
        if not BB.active(self.settings):                 # boîte noire : rien dans les réglages du poste (08/12)
            QP.save_layout(L, self.settings)
        elif not self.box_error and not BB.is_direction(self.settings):
            try:                                         # 09/12 : seuls les champs laissés au technicien, sur le poste
                QP.save_choices(L, self.settings)
            except BB.BlackBoxError:
                pass
        try:
            pg = QP.build(self.data(), L)
            self.show_page(pg)
            self.preview.setToolTip(tr('{0} ligne(s) ne tiennent pas sur la page').format(pg.hidden) if pg.hidden
                                    else '')
            self.missing.setText('\n'.join(pg.rappels))
            self.missing.setMinimumHeight(self.missing.heightForWidth(PREVIEW_W))   # la fenêtre lui fait la place
            self.missing.setVisible(bool(pg.rappels))
        except Exception as ex:                          # aperçu seulement : jamais bloquant
            self.preview.setText(str(ex))

    def _field_changed(self) -> None:
        self.keep_in_doc()
        self._later()

    def keep_in_doc(self) -> bool:
        """Numéro, date, référence et client gardés dans le dessin (pour la page 2 du BAT) : seuls ceux que
        l'utilisateur a changés (différents de leur valeur d'ouverture) ; les autres restent ce que le dessin en
        gardait ('' sinon : le devis et le cartouche du BAT décident). Rend vrai s'ils y ont changé."""
        if self.doc is None:
            return False
        now, first = self.fields(), self._doc_first
        vals = {k: now[k] if now[k] != first[k] else self._doc_saved[k] for k in QP.DOC_FIELDS}
        if not any(vals.values()) and QP.DOC_KEY not in (getattr(self.doc, 'extra', None) or {}):
            return False
        changed = QP.keep_doc_fields(self.doc, vals)
        self.doc_changed = self.doc_changed or changed
        return changed

    # --- client ----------------------------------------------------------------------------------------------------
    def _fill_clients(self, current: str) -> None:
        from ..io import clients as CL
        self.client.blockSignals(True)
        self.client.clear()
        try:
            book = CL.load_quick(CL.folder(self.settings))      # un partage muet : sans gel (15/12)
        except Exception:                                # noqa: BLE001 — carnet hors d'atteinte : sans sa liste
            book = []
        for c in book:
            self.client.addItem(str(c.get('nom') or ''))
        self.client.setEditText(current)
        self.client.blockSignals(False)

    def _client_chosen(self) -> None:
        """Un client choisi : ses coordonnées du carnet dans la case ; absent du carnet, la case vidée."""
        c = QP.client_entry(self.client.currentText(), self.settings)
        self.client_info.setPlainText(str(c.get('adresse') or '') if c is not None else '')
        self._addr_from_book = c is not None
        self._field_changed()

    def _client_typed(self) -> None:
        """Le nom tapé : celui d'un client du carnet pose ses coordonnées ; un autre nom vide la case si elle venait du
        carnet (une adresse tapée reste)."""
        c = QP.client_entry(self.client.currentText(), self.settings)
        if c is not None:
            self.client_info.setPlainText(str(c.get('adresse') or ''))
            self._addr_from_book = True
        elif self._addr_from_book or self._addr_received():
            self.client_info.setPlainText('')
            self._addr_from_book = False
        elif not self.client_info.toPlainText().strip() and \
                QP.same_client(self.client.currentText(), self.base['client']):
            self.client_info.setPlainText(self.base['client_info'])      # son nom de nouveau : son adresse aussi
        self._field_changed()

    def _addr_received(self) -> bool:
        """L'adresse montrée est celle reçue avec le devis, pas tapée ici, et le client nommé n'est plus le sien."""
        got = self.base['client_info'].strip()
        return bool(got) and bool(self.base['client'].strip()) and self.client_info.toPlainText().strip() == got \
            and not QP.same_client(self.client.currentText(), self.base['client'])

    def keep_client(self) -> str:
        """Le client et ses coordonnées gardés dans le carnet (son logo et son dos de gravure restent). Rend son
        nom, '' sans nom."""
        from ..io import clients as CL
        from .client_book import follow
        name = self.client.currentText().strip()
        if not name:
            return ''
        try:
            job = CL.enqueue(CL.add, CL.folder(self.settings), name,
                             adresse=self.client_info.toPlainText().strip())
        except RuntimeError:                             # (l'application se ferme)
            return ''
        if follow(job, self, lambda t: (self.note.setText(t), self.note.setVisible(bool(t)))) is False:
            return ''
        self._fill_clients(name)
        return name

    # --- logo, couleurs (fenêtres de choix) --------------------------------------------------------------------------
    def pick_logo(self) -> None:
        from ..io.proof import logo_filter
        path, _ = QFileDialog.getOpenFileName(self, tr('Logo'), self.logo.text(), logo_filter())
        if path:
            self.logo.setText(path)

    def pick_color(self, key: str) -> None:
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog
        e = self.colors[key]
        c = QColorDialog.getColor(QColor(e.text() or '#000000'), self, tr('Couleur'))
        if c.isValid():
            e.setText(c.name())

    # --- modèles ---------------------------------------------------------------------------------------------------
    def templates(self) -> dict:
        return QP.templates(self.settings)

    def _fill_templates(self, current: str = '') -> None:
        self.template.blockSignals(True)
        self.template.clear()
        self.template.addItem(tr('— choisir —'), '')
        for name in sorted(self.templates(), key=str.lower):
            self.template.addItem(name, name)
        self.template.setCurrentIndex(max(0, self.template.findData(current)) if current else 0)
        self.template.blockSignals(False)
        self.template_del.setEnabled(bool(self.template.currentData()))

    def save_template(self, name: str | None = None) -> str:
        """La mise en page du moment gardée sous `name` (demandé s'il n'est pas donné). Rend le nom, '' sinon."""
        if name is None:
            name, ok = QInputDialog.getText(self, tr('Modèle de page du devis'), tr('Nom du modèle :'),
                                            text=str(self.template.currentData() or ''))
            if not ok:
                return ''
        name = QP.save_template(name, self.layout_values(), self.settings)
        if name:
            self._fill_templates(name)
        return name

    def load_template(self, name) -> bool:
        t = self.templates().get(str(name or ''))
        self.template_del.setEnabled(bool(name))
        if t is None:
            return False
        self.load_layout(QP.QuoteLayout.from_dict(t))
        self._fill_templates(str(name))
        return True

    def delete_template(self, name: str | None = None, ask=None) -> bool:
        """Supprime le modèle `name` (d'office : celui choisi) après confirmation : `ask(question)` → vrai pour
        supprimer (essais) ; sinon une question à l'écran. Rend vrai s'il est supprimé."""
        from PySide6.QtWidgets import QMessageBox
        name = name if name is not None else str(self.template.currentData() or '')
        if name not in self.templates():
            return False
        q = tr('Supprimer le modèle « {0} » ?').format(name)
        ok = ask(q) if ask is not None else QMessageBox.question(
            self, tr('Modèle de page du devis'), q) == QMessageBox.StandardButton.Yes
        if not ok:
            return False
        done = QP.delete_template(name, self.settings)
        if done:
            self._fill_templates()
        return done

    # --- le PDF ----------------------------------------------------------------------------------------------------
    def _write_free(self, path, ask=None) -> str:
        """Le PDF écrit en `path` ; pris par le lecteur de PDF (il s'ouvre d'office, 15/12) : proposé sous un autre nom
        (« (2) »), comme le BAT. `ask(question, nouveau_nom)` → vrai : accepté (essais). Rend le chemin, '' : refusé."""
        import pathlib
        from PySide6.QtWidgets import QMessageBox
        from ..io.proof import free_name
        data, layout = self.data(), self.layout_values()
        for n in range(3):
            try:
                QP.write(path, data, layout)
                return str(path)
            except PermissionError:
                p = pathlib.Path(path)
                if n == 2 or not p.exists():             # (le dossier est protégé, pas ce fichier)
                    raise
                alt = free_name(p)
                q = tr('« {0} » ne peut pas être remplacé (ouvert dans un autre programme ?).\n\n'
                       'Enregistrer le devis sous « {1} » ?').format(p.name, alt.name)
                if not (ask(q, alt) if ask is not None else QMessageBox.question(
                        self, tr('Devis'), q) == QMessageBox.StandardButton.Yes):
                    return ''
                path = alt
        return ''

    def write_pdf(self, path: str | None = None, *, ask=None) -> str:
        """Le PDF d'une page écrit (chemin demandé s'il n'est pas donné). Rend le chemin, '' si abandonné ou refusé
        (boîte noire du devis inutilisable)."""
        if self.box_error:
            self.note.setText(self.box_error)
            self.note.setVisible(True)
            return ''
        if not path:
            number = QP.file_word(self.number.text())
            start = tr('Devis {0}.pdf').format(number) if number else tr('Devis.pdf')
            path, _ = QFileDialog.getSaveFileName(self, tr('Page PDF du devis'), start, tr('PDF (*.pdf)'))
            if not path:
                return ''
        try:
            path = self._write_free(path, ask)
            if not path:
                return ''
        except OSError as ex:
            self.note.setText(tr('PDF non écrit : {0}').format(ex))
            self.note.setVisible(True)
            return ''
        self.last_path = str(path)
        self.note.setText(tr('PDF écrit : {0}').format(path))
        self.note.setVisible(True)
        from .reveal import after_pdf
        if after_pdf(path, self.settings) == 'echec':    # ouvert, ou son dossier, ou rien : F10 › BAT (15/12)
            self.note.setText(tr('PDF écrit, mais pas ouvert : {0}').format(path))
        return str(path)


def open_quote_page(parent=None, data=None, settings=None, exec_dialog: bool = True, params: dict | None = None,
                    doc=None, info=None):
    """La fenêtre de la page du devis pour `data` (sans devis : un exemple) ; `doc` : le dessin qui garde numéro,
    date, référence et client du devis. `params` : des réglages de mise en page posés d'office (essais) ;
    `exec_dialog=False` : la fenêtre rendue sans être montrée (essais). `info` : le cartouche du BAT en cours."""
    dlg = QuotePageDialog(parent, data, settings, doc, info)
    if params:
        cur = dlg.layout_values().to_dict()
        cur.update(params)
        dlg.load_layout(QP.QuoteLayout.from_dict(cur))
    if exec_dialog:
        dlg.exec()
    return dlg
