"""La fenêtre de relecture d'une demande reçue par mail (« BAT depuis un mail… », « Demande depuis MailCraft… »).
Demande du 15/12 : « agrandir fenetre voire plein écran, disposition full réglable + mémoire. Outils pour faciliter la
vue d'ensemble ».

* Grande d'office, agrandir, plein écran (F11 ; Échap en sort sans fermer).
* Des blocs (`ui.block_area`) : message, vue d'ensemble, aperçu, pièces jointes, client, article, commentaires,
  création du brouillon ; redimensionnés, déplacés, repliés, masqués ; taille, plein écran, séparateurs, colonnes et
  blocs retenus (`mail/fenetre`), « Disposition d'office » les remet.
* Vue d'ensemble : chaque champ trouvé, douteux (d'autres valeurs citées), manquant ou corrigé, et le passage du mail
  d'où il vient, surligné (`io.mail_spans`) ; un clic sur la ligne, la marque du champ ou le champ lui-même y mène ;
  recherche dans le mail (Ctrl+F, F3) ; un passage choisi à la souris se met dans un champ (clic droit) ; pièce jointe
  vue à côté du mail (`ui.mail_preview`).

Le contenu du message est une donnée non fiable : texte brut partout, jamais du HTML, aucun lien suivi, aucune pièce
exécutée. Rien n'est créé ni écrit avant « Créer le brouillon » (`ui.mail_bat_dialog.apply_draft`).
"""
from __future__ import annotations

import html
import json
import pathlib
import re

from PySide6.QtCore import QByteArray, QEvent, QRect, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QTextEdit,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..i18n import tr
from ..io import mail_request as MR
from ..io import mail_spans as MS
from . import words
from .block_area import BlockArea
from .mail_preview import PreviewPane
from .mail_render import has_preview

#: colonnes de la liste des pièces jointes
COL_NAME, COL_KIND, COL_SIZE, COL_IMPORT = range(4)
#: disposition retenue (JSON) et sa version
KEY, VERSION = 'mail/fenetre', 1
EDITED = 'corrige'
#: bloc où se trouve chaque champ (sinon « article »)
BLOCK_OF = {'client': 'client', 'others': 'notes'}
#: teinte de chaque champ : celle de son passage dans le mail et de sa marque
HUES = {'client': '#7950f2', 'reference': '#1c7ed6', 'products': '#0ca678', 'designation': '#868e96',
        'material': '#e8590c', 'quantity': '#e03131', 'dims': '#2f9e44', 'thickness': '#ae3ec9',
        'delay': '#d6336c', 'others': '#a07500'}
#: (clé, libellé) des champs, dans l'ordre de la vue d'ensemble
LABELS = (('client', 'Client'), ('reference', 'Référence'), ('products', 'Références produit'),
          ('designation', 'Désignation'), ('material', 'Matière'), ('quantity', 'Quantité'), ('dims', 'Dimensions'),
          ('thickness', 'Épaisseur'), ('delay', 'Délai demandé'), ('others', 'Autres infos'))


def kind_label(kind: str) -> str:
    return {'dessin': tr('Dessin'), 'pdf': tr('PDF'), 'image': tr('Image'), 'document': tr('Document')}.get(kind, kind)


def _size(n: int) -> str:
    return f'{n / 1048576:.1f} Mo'.replace('.', ',') if n >= 1048576 else f'{max(1, round(n / 1024))} ko'


def first_rect(avail: QRect) -> QRect:
    """La fenêtre d'office sur un écran de place libre `avail` : une large part, centrée, sa barre de titre dedans."""
    w, h = min(2300, round(avail.width() * 0.94)), min(1400, round(avail.height() * 0.90))
    return QRect(avail.left() + (avail.width() - w) // 2, avail.top() + (avail.height() - h) * 2 // 3, w, h)


def default_columns(height: int) -> list:
    """Les blocs d'office d'une fenêtre haute de `height` : les formulaires à leur hauteur, le mail, l'aperçu et les
    commentaires prennent le reste (1366 × 768 comme 1920 × 1080)."""
    room = max(480, height - 92)                         # sans la barre du haut ni celle des boutons
    low = min(330, max(222, round(room * 0.37)))
    pieces = min(230, max(176, round(room * 0.26)))
    return [(520, [('mail', room - low), ('resume', low)]),
            (712, [('apercu', room - pieces - 100), ('pieces', pieces), ('creation', 100)]),
            (480, [('client', 114), ('article', 252), ('notes', max(120, room - 366))])]


def _state_look(state: str) -> tuple:
    """(signe, couleur lisible dans le thème, libellé) d'un état."""
    from . import theme
    dark = theme.current().dark
    return {MS.FOUND: ('✓', '#69db7c' if dark else '#2b8a3e', tr('trouvé')),
            MS.DOUBTFUL: ('?', '#ffa94d' if dark else '#c2410c', tr('douteux')),
            MS.MISSING: ('–', '#ced4da' if dark else '#5c636a', tr('manquant')),
            EDITED: ('✎', '#74c0fc' if dark else '#1864ab', tr('corrigé'))}[state]


def plain_tip(text: str) -> str:
    """Un texte venu d'un message, pour une infobulle ou un avertissement : montré tel quel. Qt y lit du HTML dès qu'il
    en voit, et ouvrirait alors le chemin d'une image citée."""
    text = str(text or '')
    if '<' not in text and '&' not in text:              # (Qt n'y voit jamais du HTML)
        return text
    return '<span>' + html.escape(text).replace('\n', '<br>') + '</span>'


def _scroll(w: QWidget) -> QScrollArea:
    """`w` dans une zone qui défile : un bloc trop petit ne coupe rien."""
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setFrameShape(QFrame.Shape.NoFrame)
    s.setWidget(w)
    return s


def _plain(text: str = '', select: bool = False) -> QLabel:
    """Un texte du message : jamais lu comme du HTML."""
    q = QLabel(text)
    q.setTextFormat(Qt.TextFormat.PlainText)
    q.setWordWrap(True)
    if select:
        q.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return q


class MailBody(QPlainTextEdit):
    """Le corps du message (texte brut) : `picked` : position du texte cliquée ; `asked` : menu demandé."""

    picked = Signal(int)
    asked = Signal(object)

    def mouseReleaseEvent(self, ev) -> None:             # noqa: N802 (API Qt)
        super().mouseReleaseEvent(ev)
        if ev.button() == Qt.MouseButton.LeftButton and not self.textCursor().hasSelection():
            self.picked.emit(self.cursorForPosition(ev.position().toPoint()).position())

    def contextMenuEvent(self, ev) -> None:              # noqa: N802
        self.asked.emit(ev)


class MailBatDialog(QDialog):
    """La demande relue avant toute création : rien n'est écrit tant qu'elle n'est pas validée."""

    def __init__(self, parent, req: MR.MailRequest, hints: MR.Hints, clients: list, client: str, folder: str,
                 suggestion: str = '', seen=(), journal: str = ''):
        super().__init__(parent)
        self.setWindowTitle(tr('BAT depuis un mail'))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setSizeGripEnabled(True)
        self.req, self.hints = req, hints
        self.settings = getattr(parent, 'settings', None)
        self.suggestion = suggestion if suggestion and not client else ''
        self.fields: dict = {}                           # clé → [widgets] (le premier prend le clavier)
        self.marks: dict = {}                            # clé → marque (état, couleur) à côté du champ
        self._initial: dict = {}
        self._auto: dict = {}                            # clé → sa ligne écrite par le relevé dans les commentaires
        self._followed: dict = {}
        self._turn: dict = {}                            # clé → rang du passage montré
        self._current = None                             # passage montré : (clé, Span)
        self._hits: list = []
        self._hit = -1
        self._folded = None
        self._u16 = MS.Utf16(req.text)
        self._shown_once = False
        self._before_full = False
        self.spans = MS.locate(req.subject, req.text, hints)
        self._states0 = {k: MS.state_of(k, hints, v) for k, v in self.spans.items()}
        self._first_client(client)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        lay.addLayout(self._top_bar())
        self.area = BlockArea(self)
        self.area.setStyleSheet(
            '#vd_block { border: 1px solid palette(mid); border-radius: 4px; }'
            '#vd_block_title { background: palette(button); border: none; border-bottom: 1px solid palette(mid); }'
            '#vd_block_name { font-weight: 600; background: transparent; }')
        for key, title, widget in (
                ('mail', tr('Message'), self._mail(seen)),
                ('resume', tr('Vue d’ensemble'), self._overview()),
                ('apercu', tr('Aperçu de la pièce'), self._preview()),
                ('pieces', tr('Pièces jointes (jamais exécutées)'), self._pieces(folder)),
                ('client', tr('Client'), self._client(clients, client)),
                ('article', tr('Article'), self._article()),
                ('notes', tr('Commentaires et autres infos'), self._notes()),
                ('creation', tr('Création du brouillon'), self._creation(journal))):
            self.area.add_block(key, title, widget)
        self.area.blocks['resume'].setProperty('vd_name', tr('Vue d’ensemble'))
        self.area.blocks['article'].title.setToolTip(tr('À relire : indices relevés par des règles simples'))
        self.area.set_default(default_columns(self._screen_rect().height()))
        lay.addWidget(self.area, 1)
        row = QHBoxLayout()
        note = QLabel(tr('Rien n’est créé ni écrit avant « Créer le brouillon ».'))
        note.setWordWrap(True)
        row.addWidget(note, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr('Créer le brouillon'))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)
        self._comments_auto = self.comments.toPlainText()
        for key in ('quantity', 'dims', 'thickness', 'material', 'delay', 'products'):
            self._followed[key] = self.value_of(key)
            line = MR.summary_line(key, getattr(hints, key)) or (
                MR.summary_line('diameter', hints.diameter) if key == 'dims' else '')
            self._auto[key] = line or None               # rien de relevé : aucune ligne à suivre
        self._folder0 = self.folder.text()
        for key, _label in LABELS:
            self._initial[key] = self.value_of(key)
            for w in self.fields[key]:
                w.installEventFilter(self)
        for key, _label in LABELS:
            self.refresh(key)
        self._paint()
        for seq, slot in (('F11', self.toggle_full_screen), ('Ctrl+F', self.focus_search),
                          ('F3', lambda: self.search_step(1)), ('Shift+F3', lambda: self.search_step(-1))):
            sc = QShortcut(QKeySequence(seq), self)      # où que soit le curseur dans la fenêtre
            sc.activated.connect(slot)
        self.setMinimumSize(640, 420)
        self._load()
        self.area.changed.connect(lambda: self._count())
        self._count()

    # --- construction ---------------------------------------------------------------------------------------------
    def _tool(self, text: str, tip: str, slot=None) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setAutoRaise(True)
        if slot is not None:
            b.clicked.connect(lambda _=False: slot())
        return b

    def _top_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.blocks_button = self._tool(tr('Blocs'), tr('Montrer ou masquer chaque bloc'))
        self.blocks_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.blocks_button)
        menu.aboutToShow.connect(lambda: self.area.blocks_menu(menu))
        self.blocks_button.setMenu(menu)
        self.office = self._tool(tr('Disposition d’office'), tr('Blocs, colonnes, séparateurs et taille de la fenêtre '
                                                                'remis comme au premier jour'), self.reset_layout)
        row.addWidget(self.blocks_button)
        row.addWidget(self.office)
        self.counts = QLabel()
        self.counts.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.counts.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.counts, 1)
        self.max_button = self._tool('▢', '', self.toggle_maximized)
        self.full_button = self._tool('⛶', tr('Plein écran (F11) ; Échap pour en sortir'), self.toggle_full_screen)
        for b in (self.max_button, self.full_button):
            b.setFixedSize(34, 24)
            row.addWidget(b)
        return row

    def _mail(self, seen) -> QWidget:
        req, box = self.req, QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(4, 4, 4, 4)
        f = QFormLayout()
        f.setVerticalSpacing(2)
        who = f'{req.sender_name} <{req.sender}>' if req.sender_name else req.sender
        self.sender_label, self.subject_label = _plain(who, True), _plain(req.subject, True)
        for label, q in ((tr('De'), self.sender_label), (tr('Reçu le'), _plain(req.date or '?', True)),
                         (tr('Objet'), self.subject_label)):
            f.addRow(label, q)
        self.seen = None
        if seen:                                         # déjà au journal des demandes traitées
            last = seen[-1]
            self.seen = _plain(tr('Déjà traitée le {0} par {1} (inscrite {2} fois au journal)').format(
                last.get('traite') or '?', last.get('technicien') or '?', len(seen)))
            from . import theme
            self.seen.setStyleSheet(f'color: {"#ff8787" if theme.current().dark else "#c0392b"}; font-weight: bold')
            f.addRow('', self.seen)
        lay.addLayout(f)
        self.body = MailBody(req.text)                   # le corps du message (12/12) : du texte, jamais du HTML
        self.body.setReadOnly(True)
        self.body.setPlaceholderText(tr('(message sans texte)'))
        self.body.picked.connect(self._body_clicked)
        self.body.asked.connect(lambda ev: self.body_menu().exec(ev.globalPos()))
        lay.addWidget(self.body, 1)
        row = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setPlaceholderText(tr('Chercher dans le mail (Ctrl+F)'))
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda _t='': self.search())
        self.found = QLabel()
        row.addWidget(self.find, 1)
        row.addWidget(self.found)
        row.addWidget(self._tool('▲', tr('Passage précédent (Maj+F3)'), lambda: self.search_step(-1)))
        row.addWidget(self._tool('▼', tr('Passage suivant (F3)'), lambda: self.search_step(1)))
        lay.addLayout(row)
        self.hint = _plain(tr('Un passage choisi à la souris se met dans un champ par clic droit.'))
        if len(req.subject) + 1 + len(req.text) > MR.MAX_SCAN:
            self.hint.setText(tr('Message très long : indices cherchés dans ses {0} premiers caractères seulement')
                              .format(MR.MAX_SCAN))
        lay.addWidget(self.hint)
        return box

    def _overview(self) -> QWidget:
        self.resume = QTreeWidget()
        self.resume.setHeaderLabels([tr('Champ'), tr('État'), tr('Valeur'), tr('Passage du mail')])
        self.resume.setRootIsDecorated(False)
        self.resume.setUniformRowHeights(True)
        self.resume.setFrameShape(QFrame.Shape.NoFrame)
        self.rows: dict = {}
        for key, label in LABELS:
            it = QTreeWidgetItem([words.label(tr(label))])
            it.setData(0, Qt.ItemDataRole.UserRole, key)
            self.resume.addTopLevelItem(it)
            self.rows[key] = it
        for i, w in enumerate((96, 74, 104)):
            self.resume.setColumnWidth(i, w)
        self.resume.itemClicked.connect(lambda it, _c=0: self.show_source(it.data(0, Qt.ItemDataRole.UserRole)))
        self.resume.itemActivated.connect(lambda it, _c=0: self.focus_field(it.data(0, Qt.ItemDataRole.UserRole)))
        self.resume.setToolTip(tr('Un clic : le passage du mail d’où vient le champ ; double clic : aller au champ'))
        return self.resume

    def _preview(self) -> QWidget:
        self.preview = PreviewPane()
        self.preview.step.connect(self._step_piece)
        self.preview.take.connect(self._take_drawing)
        self.preview.sized.connect(lambda _s=(): self._compare())
        return self.preview

    def _pieces(self, folder: str) -> QWidget:
        req, box = self.req, QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(4, 4, 4, 4)
        self.pieces = QTreeWidget()
        self.pieces.setHeaderLabels([tr('Pièce jointe'), tr('Type'), tr('Taille'), tr('Importer')])
        self.pieces.setRootIsDecorated(False)
        self.pieces.setToolTip(tr('La pièce choisie est montrée dans l’aperçu ; double clic : aperçu agrandi'))
        for a in req.attachments:
            it = QTreeWidgetItem([a.name, kind_label(a.kind) if a.ok else a.reason,
                                  _size(a.size) if a.size else ''])
            it.setData(COL_NAME, Qt.ItemDataRole.UserRole, a.name)
            it.setToolTip(COL_NAME, plain_tip(a.original))
            if a.ok:
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(COL_NAME, Qt.CheckState.Unchecked if a.inline else Qt.CheckState.Checked)
                if a.importable:
                    first = pathlib.PurePath(a.name).suffix.lower() in MR.IMPORT_FIRST and not a.inline
                    it.setCheckState(COL_IMPORT, Qt.CheckState.Checked if first else Qt.CheckState.Unchecked)
            else:
                it.setDisabled(True)
                it.setToolTip(COL_KIND, plain_tip(a.reason))
            self.pieces.addTopLevelItem(it)
        for i, w in enumerate((210, 80, 60, 60)):
            self.pieces.setColumnWidth(i, w)
        self.pieces.currentItemChanged.connect(lambda it, _old=None: self._show_item(it))
        self.pieces.itemDoubleClicked.connect(lambda _it, _c=0: self._enlarge_preview())
        if not req.attachments:
            v.addWidget(QLabel(tr('Aucune pièce jointe')))
            v.addStretch(1)
        else:
            v.addWidget(self.pieces, 1)
        if req.skipped:
            v.addWidget(QLabel(tr('{0} pièce(s) de plus non relevée(s) (au plus {1})').format(req.skipped,
                                                                                         MR.MAX_PARTS)))
        row = QHBoxLayout()
        row.addWidget(QLabel(tr('Extraire dans')))
        self.folder = QLineEdit(folder)
        row.addWidget(self.folder, 1)
        pick = QPushButton(tr('Choisir…'))
        pick.setAutoDefault(False)
        pick.clicked.connect(lambda _=False: self._pick_folder())
        row.addWidget(pick)
        v.addLayout(row)
        from .mail_import import ARTICLES                # l'import = un article d'office (12/12)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr('Dessins importés')))
        self.articles = QComboBox()
        for key, label in ARTICLES:
            self.articles.addItem(tr(label), key)
        self.articles.setToolTip(tr('Chaque article est une gravure du BAT et du devis. D’office, tout l’import en '
                                    'fait un : Dégrouper ou Grouper ensuite selon la demande'))
        self.articles.setMinimumContentsLength(12)
        self.articles.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.articles, 1)
        v.addLayout(row)
        return box

    def _field(self, form: QFormLayout, key: str, label: str, *widgets) -> None:
        """Une ligne du formulaire : le libellé, le champ (`widgets` : zones de saisie et textes) et sa marque."""
        row = QHBoxLayout()
        row.setSpacing(4)
        for w in widgets:
            row.addWidget(w, 0 if isinstance(w, QLabel) else 1)
        mark = QToolButton()
        mark.setAutoRaise(True)
        mark.setFixedSize(24, 22)
        mark.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        mark.clicked.connect(lambda _=False: self.show_source(key))
        row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        form.addRow(label, row)
        self.marks[key] = mark
        self.fields[key] = [w for w in widgets if not isinstance(w, QLabel)]

    def _form(self) -> tuple:
        box = QWidget()
        f = QFormLayout(box)
        f.setContentsMargins(6, 4, 6, 4)
        f.setVerticalSpacing(4)
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        f.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        return box, f

    def _client(self, clients, client: str) -> QWidget:
        box, f = self._form()
        self.client = QComboBox()
        self.client.setEditable(True)
        self.client.addItem('')
        for c in clients:
            self.client.addItem(str(c.get('nom') or ''))
        self.client.setCurrentText(client)
        self.client.setToolTip(tr('Reconnu par l’adresse ou le domaine de l’expéditeur dans le carnet de clients du '
                                  'BAT ; vide : aucun client sûr, à choisir'))
        self.client.setMinimumContentsLength(10)
        self.client.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.client.currentTextChanged.connect(lambda _t='': self.refresh('client'))
        self._field(f, 'client', tr('Client'), self.client)
        if self.suggestion:                              # une piste (nom dans le domaine ou le nom affiché) : jamais
            row = QHBoxLayout()                          # choisie d'office
            hint = _plain(tr('Suggestion : {0} (à confirmer)').format(self.suggestion))
            hint.setMinimumHeight(2 * hint.fontMetrics().lineSpacing() + 2)    # deux lignes dans une colonne étroite
            row.addWidget(hint, 1)
            self.take = QPushButton(tr('Prendre'))
            self.take.setAutoDefault(False)
            self.take.clicked.connect(lambda _=False: self.client.setCurrentText(self.suggestion))
            row.addWidget(self.take)
            f.addRow('', row)
        return _scroll(box)

    def _article(self) -> QWidget:
        h = self.hints
        box, f = self._form()
        self.reference = QLineEdit(h.reference)
        self.products = QLineEdit(', '.join(getattr(h, 'products', None) or []))
        self.products.setToolTip(tr('Références produit relevées dans le message, séparées par des virgules ; vide : '
                                    'aucune trouvée'))
        self.designation = QLineEdit(MR.clean_subject(self.req.subject))
        self.material = QLineEdit(h.material)
        for key, label, w in (('reference', tr('Référence'), self.reference),
                              ('products', words.label(tr('Références produit')), self.products),
                              ('designation', tr('Désignation'), self.designation),
                              ('material', tr('Matière'), self.material)):
            self._field(f, key, label, w)
            w.setCursorPosition(0)
            w.textChanged.connect(lambda _t='', k=key: self.refresh(k))
        self.quantity = QSpinBox()
        self.quantity.setRange(0, 1_000_000)
        self.quantity.setValue(int(h.quantity or 0))
        self.quantity.setSpecialValueText(tr('non relevée'))
        self.quantity.valueChanged.connect(lambda _v=0: self.refresh('quantity'))
        self._field(f, 'quantity', tr('Quantité'), self.quantity)
        w, ht = (h.dims[0] if h.dims else (h.diameter, h.diameter))
        self.mm_w, self.mm_h = self._mm(w), self._mm(ht)     # (jamais « width » : la méthode de la fenêtre)
        for s in (self.mm_w, self.mm_h):
            s.valueChanged.connect(lambda _v=0.0: self.refresh('dims'))
        self._field(f, 'dims', tr('Dimensions'), self.mm_w, QLabel('×'), self.mm_h)
        if len(h.dims) > 1:
            q = QLabel(tr('Autres dimensions citées : {0}').format(MR.dims_text(h.dims[1:])))
            q.setWordWrap(True)
            f.addRow('', q)
        self.thickness = self._mm(h.thickness)
        self.thickness.valueChanged.connect(lambda _v=0.0: self.refresh('thickness'))
        self._field(f, 'thickness', tr('Épaisseur'), self.thickness)
        self.delay = QLineEdit(h.delay)
        self.delay.textChanged.connect(lambda _t='': self.refresh('delay'))
        self._field(f, 'delay', tr('Délai demandé'), self.delay)
        return _scroll(box)

    def _notes(self) -> QWidget:
        box = QWidget()
        g = QGridLayout(box)
        g.setContentsMargins(6, 4, 6, 4)
        self.comments = QPlainTextEdit(MR.summary(self.req, self.hints))
        self.comments.setMinimumHeight(40)
        g.addWidget(QLabel(tr('Commentaires')), 0, 0, 1, 2)
        g.addWidget(self.comments, 1, 0, 1, 2)
        self.others = QPlainTextEdit(getattr(self.hints, 'others', '') or '')
        self.others.setMinimumHeight(40)
        self.others.setPlaceholderText(tr('Téléphone, couleur, finition, fixation, police… (vide : rien trouvé)'))
        self.others.textChanged.connect(lambda: self.refresh('others'))
        g.addWidget(QLabel(tr('Autres infos')), 2, 0)
        mark = self._tool('', '', lambda: self.show_source('others'))
        mark.setFixedSize(24, 22)
        g.addWidget(mark, 2, 1, Qt.AlignmentFlag.AlignRight)
        g.addWidget(self.others, 3, 0, 1, 2)
        g.setRowStretch(1, 3)
        g.setRowStretch(3, 2)
        self.marks['others'], self.fields['others'] = mark, [self.others]
        return _scroll(box)

    def _creation(self, journal: str) -> QWidget:
        h, box = self.hints, QWidget()
        w, ht = (h.dims[0] if h.dims else (h.diameter, h.diameter))
        g = QGridLayout(box)
        g.setContentsMargins(6, 4, 6, 4)
        self.new_tab = QCheckBox(tr('Dans un nouvel onglet'))
        self.new_tab.setChecked(True)
        self.plate = QCheckBox(tr('Plaque aux dimensions relevées'))
        self.plate.setChecked(bool(w and ht) and not h.doubtful)      # dimensions douteuses : proposées seulement
        self.open_bat = QCheckBox(tr('Ouvrir ensuite la fenêtre du BAT'))
        self.open_bat.setChecked(True)
        self.journal = QCheckBox(tr('Inscrire au journal des demandes traitées'))
        self.journal.setChecked(True)
        self.journal.setToolTip(journal)
        see = QPushButton(tr('Journal…'))
        see.setAutoDefault(False)
        see.setToolTip(tr('Toutes les demandes traitées, de tous les postes (fichier partagé)'))
        see.clicked.connect(lambda _=False: self._show_journal())
        g.setHorizontalSpacing(4)
        see.setMaximumWidth(see.fontMetrics().horizontalAdvance(see.text()) + 20)
        g.addWidget(self.new_tab, 0, 0)
        g.addWidget(self.plate, 0, 1)
        g.addWidget(self.open_bat, 1, 0)
        g.addWidget(self.journal, 1, 1)
        g.addWidget(see, 1, 2)
        g.setColumnStretch(1, 1)
        g.setRowStretch(2, 1)
        return _scroll(box)

    @staticmethod
    def _mm(v: float) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(0.0, 5000.0)
        s.setDecimals(2)
        s.setSuffix(' mm')
        s.setValue(float(v or 0.0))
        return s

    def _first_client(self, client: str) -> None:
        """Le client et la désignation : d'où ils viennent (expéditeur, objet)."""
        req = self.req
        who = f'{req.sender_name} <{req.sender}>' if req.sender_name else req.sender
        known = client or self.suggestion
        self.spans['client'] = [MS.Span('de', 0, len(who), known)] if known and who else []
        self._states0['client'] = MS.FOUND if client else MS.DOUBTFUL if self.suggestion else MS.MISSING
        name = MR.clean_subject(req.subject)
        at = req.subject.find(name) if name else -1
        self.spans['designation'] = [MS.Span('objet', at, at + len(name), name)] if at >= 0 else []
        self._states0['designation'] = MS.FOUND if name else MS.MISSING

    # --- état des champs ------------------------------------------------------------------------------------------
    def value_of(self, key: str) -> str:
        """La valeur du champ, écrite ; '' : vide."""
        if key == 'client':
            return self.client.currentText().strip()
        if key == 'quantity':
            return str(self.quantity.value() or '')
        if key == 'dims':
            w, h = self.mm_w.value(), self.mm_h.value()
            return MR.dims_text([(w, h)]) if w or h else ''
        if key == 'thickness':
            return f'{self.thickness.value():g} mm'.replace('.', ',') if self.thickness.value() else ''
        if key == 'others':
            return '; '.join(self.others.toPlainText().split('\n')).strip()
        return getattr(self, key).text().strip()

    def state_of(self, key: str) -> str:
        """trouvé, douteux, manquant ou corrigé."""
        v = self.value_of(key)
        if v == self._initial.get(key, v):
            return self._states0[key]
        return EDITED if v else MS.MISSING

    def states(self) -> dict:
        return {k: self.state_of(k) for k, _l in LABELS}

    def refresh(self, key: str) -> None:
        """La ligne de la vue d'ensemble, la marque du champ et le compte, d'après la saisie."""
        if key not in self._initial:                     # encore en construction
            return
        self._follow(key)
        state, it, spans = self.state_of(key), self.rows[key], self.spans.get(key) or []
        sign, color, word = _state_look(state)
        kept = [s for s in spans if s.same]
        passage = self._excerpt(kept[0]) if kept else ''
        others = MS.others_of(spans)
        tip = [f'{tr(dict(LABELS)[key])} : {word}']
        if passage:
            tip.append(passage)
        if others:
            tip.append(tr('Autres valeurs citées : {0}').format(', '.join(others[:8])))
        if spans:
            tip.append(tr('Un clic : passage suivant dans le mail'))
        it.setText(1, f'{sign} {word}')
        it.setForeground(1, QColor(color))
        it.setText(2, self.value_of(key))
        it.setText(3, passage or (tr('cité aussi : {0}').format(', '.join(others[:3])) if others else ''))
        tint = QColor(HUES[key])
        tint.setAlpha(70)
        it.setBackground(0, tint if spans else QColor(0, 0, 0, 0))
        for c in range(4):
            it.setToolTip(c, plain_tip('\n'.join(tip)))
        mark = self.marks[key]
        mark.setText(sign)
        mark.setToolTip(plain_tip('\n'.join(tip)))
        mark.setStyleSheet(f'QToolButton {{ color: {color}; font-weight: bold; padding: 0; border: none; '
                           + (f'border-bottom: 3px solid {HUES[key]}; ' if spans else '') + '}')
        if len(self._initial) == len(LABELS):
            n = list(self.states().values())
            looks = [(_state_look(st), n.count(st)) for st in (MS.FOUND, MS.DOUBTFUL, MS.MISSING, EDITED)]
            block = self.area.blocks['resume']           # le compte se lit même bloc replié
            block.title.setText(tr('Vue d’ensemble') + ' — ' + '   '.join(f'{k[0]} {c}' for k, c in looks if c))
            block.bar.setToolTip(', '.join(f'{c} {k[2]}' for k, c in looks if c))
            self._count()
        if key == 'dims':
            self._compare()

    def _count(self) -> None:
        """« À vérifier » : les champs douteux, et ceux qui manquent quand leur bloc est masqué ou replié."""
        def unseen(key):
            b = self.area.blocks[BLOCK_OF.get(key, 'article')]
            return b.isHidden() or b.folded
        st = self.states()
        check = [tr(label) for k, label in LABELS if st[k] == MS.DOUBTFUL or st[k] == MS.MISSING and unseen(k)]
        self.counts.setText(tr('À vérifier : {0}').format(', '.join(check)) if check else '')
        self.counts.setToolTip(self.counts.text())

    def _line(self, key: str) -> str:
        """La ligne du résumé pour le champ `key`, d'après la saisie."""
        if key == 'dims':
            w, h = self.mm_w.value(), self.mm_h.value()
            if not (w and h):
                return ''
            return MR.summary_line('diameter', w) if w == h and not self.hints.dims and self.hints.diameter else \
                MR.summary_line('dims', [(w, h)])
        if key == 'products':
            return MR.summary_line(key, MR.split_refs(self.products.text()))
        w = getattr(self, key)
        return MR.summary_line(key, w.value() if key in ('quantity', 'thickness') else w.text().strip())

    def _follow(self, key: str) -> None:
        """Les commentaires : la ligne écrite par le relevé pour ce champ suit la correction. Une ligne retouchée par
        l'utilisateur ne se retrouve plus telle quelle : elle n'est jamais touchée."""
        old = self._auto.get(key)
        if old is None or self.value_of(key) == self._followed.get(key):
            return
        self._followed[key] = self.value_of(key)
        new = self._line(key)
        if new == old:
            return
        doc = self.comments.document()
        block = doc.firstBlock()
        while block.isValid() and block.text() != old:
            block = block.next()
        if old and not block.isValid():                  # effacée ou retouchée : laissée à l'utilisateur
            self._auto[key] = None
            return
        mine = self._comments_auto == self.comments.toPlainText()
        if old and new:
            c = QTextCursor(block)
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c.insertText(new)
        elif old:                                        # champ vidé : sa ligne aussi
            c = QTextCursor(block)
            c.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.KeepAnchor)
            if c.atEnd() and not block.next().isValid():
                c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c.removeSelectedText()
        else:                                            # rempli de nouveau : à la suite
            self.comments.appendPlainText(new)
        self._auto[key] = new
        if mine:
            self._comments_auto = self.comments.toPlainText()

    def _excerpt(self, s: MS.Span) -> str:
        src = {'objet': self.req.subject, 'de': self.sender_label.text()}.get(s.where, self.req.text)
        text = MS.excerpt(src, s.start, s.end)
        return {'objet': tr('objet : {0}'), 'de': tr('expéditeur : {0}')}.get(s.where, '{0}').format(text)

    # --- passages -------------------------------------------------------------------------------------------------
    def show_source(self, key: str, quiet: bool = False) -> bool:
        """Le passage d'où vient le champ `key` montré et surligné ; demandé de nouveau : le suivant (les autres
        valeurs citées à la fin). `quiet` : le champ vient d'être choisi, le passage de sa valeur, sans ouvrir un bloc
        masqué ni déplacer le clavier."""
        spans = self.spans.get(key) or []
        label = tr(dict(LABELS)[key])
        self.resume.setCurrentItem(self.rows[key])
        if not spans:
            self._current = None
            self._paint()
            self.hint.setText(tr('{0} : rien trouvé dans le mail. Choisir le passage à la souris, puis clic droit › '
                                 '« Mettre dans ».').format(label))
            if not quiet:
                self.focus_field(key)
            return False
        i = 0 if quiet or self._current is None or self._current[0] != key else (self._turn.get(key, 0) + 1) % len(
            spans)
        self._turn[key] = i
        s = spans[i]
        if not quiet:
            self.area.reveal('mail')
        self._current = (key, s)
        for q in (self.sender_label, self.subject_label):
            q.setSelection(0, 0)
        if s.where == 'texte':
            self._go(s.start, s.end)
        else:
            q = self.sender_label if s.where == 'de' else self.subject_label
            u = MS.Utf16(q.text())
            q.setSelection(u.qt(s.start), u.qt(s.end) - u.qt(s.start))
        self._paint()
        count = f' ({i + 1}/{len(spans)})' if len(spans) > 1 else ''
        self.hint.setText((tr('{0} : {1}') if s.same else tr('{0} : autre valeur citée, {1}')).format(
            label, s.value) + count)
        return True

    def _go(self, start: int, end: int) -> None:
        """Le passage du corps amené dans la vue (le curseur au début, sans sélection)."""
        c = self.body.textCursor()
        c.setPosition(self._u16.qt(end))
        self.body.setTextCursor(c)
        self.body.ensureCursorVisible()
        c.setPosition(self._u16.qt(start))
        self.body.setTextCursor(c)
        self.body.ensureCursorVisible()

    def _selection(self, start: int, end: int, color: str, alpha: int, under: bool = False):
        x = QTextEdit.ExtraSelection()
        c = QTextCursor(self.body.document())
        c.setPosition(self._u16.qt(start))
        c.setPosition(self._u16.qt(end), QTextCursor.MoveMode.KeepAnchor)
        x.cursor = c
        fmt = QTextCharFormat()
        if alpha:
            q = QColor(color)
            q.setAlpha(alpha)
            fmt.setBackground(q)
        if under:
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DashUnderline)
            fmt.setUnderlineColor(QColor(color))
        x.format = fmt
        return x

    def _paint(self) -> None:
        """Les surlignages du corps : passages des champs (teinte de chacun ; autre valeur citée : pointillé), passage
        montré, résultats de la recherche."""
        out = []
        for key, spans in self.spans.items():
            for s in spans:
                if s.where == 'texte':
                    out.append(self._selection(s.start, s.end, HUES[key], 70 if s.same else 0, not s.same))
        for i, (a, b) in enumerate(self._hits):
            color, alpha = ('#ff922b', 200) if i == self._hit else ('#ffd43b', 110)
            out.append(self._selection(a, b, color, alpha))
        if self._current is not None and self._current[1].where == 'texte':
            key, s = self._current
            out.append(self._selection(s.start, s.end, HUES[key], 130))
        self.body.setExtraSelections(out)

    def _body_clicked(self, pos: int) -> None:
        """Un passage surligné cliqué dans le mail : son champ désigné."""
        p = self._u16.py(pos)
        got = [(s.end - s.start, k, s) for k, spans in self.spans.items() for s in spans
               if s.where == 'texte' and s.start <= p <= s.end]
        if not got:
            return
        _n, key, s = min(got, key=lambda g: (g[0], g[1]))
        self._current = (key, s)
        self._turn[key] = self.spans[key].index(s)
        self.resume.setCurrentItem(self.rows[key])
        self._paint()
        self.hint.setText((tr('{0} : {1}') if s.same else tr('{0} : autre valeur citée, {1}')).format(
            tr(dict(LABELS)[key]), s.value))

    def focus_field(self, key: str) -> None:
        """Le champ montré (son bloc rouvert s'il le faut), prêt à être corrigé."""
        self.area.reveal(BLOCK_OF.get(key, 'article'))
        w = self.fields[key][0]
        w.setFocus(Qt.FocusReason.OtherFocusReason)
        if hasattr(w, 'selectAll'):
            w.selectAll()

    # --- un passage du mail mis dans un champ
    def body_menu(self) -> QMenu:
        """Le menu du corps du message : celui du texte, et « Mettre dans » pour le passage choisi."""
        menu = self.body.createStandardContextMenu()
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addSeparator()
        sub = menu.put = QMenu(tr('Mettre dans'), menu)  # (gardé : PySide le libère sinon)
        menu.addMenu(sub)
        sub.setEnabled(self.body.textCursor().hasSelection())
        for key, label in (*LABELS, ('comments', 'Commentaires')):
            sub.addAction(tr(label)).triggered.connect(lambda _=False, k=key: self.take_selection(k))
        return menu

    def take_selection(self, key: str) -> bool:
        """Le passage choisi dans le mail mis dans le champ `key` ; faux (dit sous le mail) s'il ne s'y lit pas."""
        c = self.body.textCursor()
        a, b = self._u16.py(c.selectionStart()), self._u16.py(c.selectionEnd())
        text = self.req.text[a:b].strip()
        if not text or not self._put(key, text):
            self.hint.setText(tr('Rien à mettre dans « {0} » dans ce passage').format(
                tr(dict((*LABELS, ('comments', 'Commentaires')))[key])))
            return False
        if key == 'comments':
            self.hint.setText(tr('Ajouté aux commentaires'))
            return True
        span = MS.Span('texte', a, b, self.value_of(key))
        more = key in ('products', 'others')             # ajouté à la suite : les passages d'avant restent
        self.spans[key] = ([s for s in self.spans.get(key) or [] if more and (s.start, s.end) != (a, b)]) + [span]
        self._current, self._turn[key] = (key, span), len(self.spans[key]) - 1
        self.refresh(key)
        self._paint()
        self.hint.setText(tr('{0} : {1}').format(tr(dict(LABELS)[key]), self.value_of(key)))
        return True

    def _put(self, key: str, text: str) -> bool:
        line = re.sub(r'\s+', ' ', text).strip()
        if key == 'client':
            self.client.setCurrentText(line[:120])
        elif key == 'products':
            refs = MR.split_refs(self.products.text() + ',' + line)
            self.products.setText(', '.join(refs)[:500])
        elif key in ('comments', 'others'):
            w = getattr(self, key)
            w.setPlainText((w.toPlainText().rstrip() + '\n' + text).strip())
        elif key == 'quantity':
            m = re.search(rf'{MR.GROUPED}|\d{{1,3}}(?:\.\d{{3}})+|\d{{1,6}}', text)      # « 1 200 », « 1.200 »
            n = int(re.sub(r'\D', '', m.group(0))) if m else next(
                (MR.WORDS[w] for w in re.findall(r'\w+', text.lower()) if w in MR.WORDS), 0)
            if not n:
                return False
            self.quantity.setValue(n)
        elif key in ('dims', 'thickness'):
            got, nums = MR._scan(text), [MR._mm(m.group(1), m.group(2)) for m in re.finditer(
                MR.NUM + r'\s*' + MR.UNIT + '?', text, re.I)]
            if key == 'thickness':
                v = got.thickness or next((x for x in nums if 0 < x <= 50), 0.0)
                if not v:
                    return False
                self.thickness.setValue(v)
            else:
                d = got.dims[0] if got.dims else (got.diameter, got.diameter) if got.diameter else tuple(nums[:2])
                if len(d) != 2 or min(d) <= 0:
                    return False
                self._set_dims(*d)
        else:
            getattr(self, key).setText(line[:200])
        return True

    def _set_dims(self, w: float, h: float) -> None:
        with QSignalBlocker(self.mm_w):                  # une seule mise à jour, les deux valeurs posées
            self.mm_w.setValue(w)
        self.mm_h.setValue(h)
        self.refresh('dims')

    # --- recherche ------------------------------------------------------------------------------------------------
    def focus_search(self) -> None:
        self.area.reveal('mail')
        text = self.body.textCursor().selectedText()
        if text and ' ' not in text and len(text) < 80:
            self.find.setText(text)
        self.find.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.find.selectAll()

    def search(self) -> int:
        """Les passages du mot cherché surlignés, le premier montré ; rend leur nombre."""
        q = self.find.text().strip()
        if q and self._folded is None:
            self._folded = MS.folded(self.req.text)
        self._hits = MS.find_all(self.req.text, q, self._folded) if q else []
        self._hit = -1
        if self._hits:
            self.search_step(1)
        else:
            self.found.setText(tr('introuvable') if q else '')
            self._paint()
        return len(self._hits)

    def search_step(self, d: int) -> None:
        if not self._hits:
            if not self.find.text().strip():
                self.focus_search()
            return
        self._hit = (self._hit + d) % len(self._hits) if self._hit >= 0 else 0
        self.found.setText(f'{self._hit + 1} / {len(self._hits)}')
        self._go(*self._hits[self._hit])
        self._paint()

    # --- pièces jointes -------------------------------------------------------------------------------------------
    def _attachment(self, it):
        name = it.data(COL_NAME, Qt.ItemDataRole.UserRole) if it is not None else None
        return next((a for a in self.req.attachments if a.name == name), None)

    def _show_item(self, it) -> None:
        a = self._attachment(it)
        if a is not None and self._shown_once:           # (pas avant que la fenêtre soit montrée)
            self.preview.show_piece(a.name, a.data, a.reason)

    def _first_piece(self) -> None:
        """À l'ouverture : le premier dessin joint, sinon une image, sinon un PDF ; jamais un logo de signature."""
        def rank(a):
            return (('dessin', 'image', 'pdf').index(a.kind) if a.kind in ('dessin', 'image', 'pdf') else 3)
        good = [a for a in self.req.attachments if a.ok and not a.inline]
        best = min([a for a in good if has_preview(a.name)] or good, key=rank, default=None)
        for i in range(self.pieces.topLevelItemCount()):
            it = self.pieces.topLevelItem(i)
            if best is not None and self._attachment(it) is best:
                if it is self.pieces.currentItem():
                    self._show_item(it)
                self.pieces.setCurrentItem(it)
                return
        self.preview.clear('' if self.req.attachments else tr('Aucune pièce jointe'))

    def _step_piece(self, d: int) -> None:
        good = [self.pieces.topLevelItem(i) for i in range(self.pieces.topLevelItemCount())
                if not self.pieces.topLevelItem(i).isDisabled()]
        if good:
            cur = self.pieces.currentItem()
            i = next((i for i, it in enumerate(good) if it is cur), -1 if d > 0 else 0)
            self.pieces.setCurrentItem(good[(i + d) % len(good)], COL_NAME)

    def _enlarge_preview(self) -> None:
        self.area.reveal('apercu')
        self.area.solo('apercu')

    def _compare(self) -> None:
        """Le dessin montré a-t-il les dimensions de l'article ? dit sous l'aperçu."""
        size = self.preview.shown.size if self.preview.shown is not None else ()
        w, h = self.mm_w.value(), self.mm_h.value()
        if not size or not (w and h):
            self.preview.set_note('')
            return
        same = any(abs(a - w) <= 0.5 and abs(b - h) <= 0.5 for a, b in (size, size[::-1]))
        self.preview.set_note(tr('comme l’article') if same else
                              tr('≠ {0} de l’article').format(MR.dims_text([(w, h)])))

    def _take_drawing(self, w: float, h: float) -> None:
        self._set_dims(round(w, 2), round(h, 2))

    def _pick_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr('Extraire les pièces jointes dans'), self.folder.text())
        if d:
            self.folder.setText(d)

    def _show_journal(self) -> None:
        from .mail_import import show_journal
        show_journal(self, self.parent().settings)

    # --- fenêtre --------------------------------------------------------------------------------------------------
    def is_full_screen(self) -> bool:
        return bool(self.windowState() & Qt.WindowState.WindowFullScreen)

    def set_full_screen(self, on: bool) -> bool:
        """Plein écran, ou retour à la fenêtre d'avant (agrandie si elle l'était) ; rend l'état obtenu."""
        st = self.windowState()
        if on and not self.is_full_screen():
            self._before_full = bool(st & Qt.WindowState.WindowMaximized)
            self.setWindowState(st | Qt.WindowState.WindowFullScreen)
        elif not on and self.is_full_screen():
            st &= ~Qt.WindowState.WindowFullScreen
            self.setWindowState(st | Qt.WindowState.WindowMaximized if self._before_full else st)
        self._sync_buttons()
        return self.is_full_screen()

    def toggle_full_screen(self) -> bool:
        return self.set_full_screen(not self.is_full_screen())

    def toggle_maximized(self) -> None:
        """« Agrandir » : la fenêtre à tout l'écran (hors du plein écran si elle y est), ou rendue à sa taille."""
        if self.is_full_screen():
            self._before_full = True
            self.set_full_screen(False)
        else:
            self.setWindowState(self.windowState() ^ Qt.WindowState.WindowMaximized)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        big = bool(self.windowState() & Qt.WindowState.WindowMaximized) and not self.is_full_screen()
        self.max_button.setText('❐' if big else '▢')
        self.max_button.setToolTip(tr('Rendre sa taille à la fenêtre') if big else tr('Agrandir la fenêtre'))
        self.full_button.setText('⤡' if self.is_full_screen() else '⛶')

    def changeEvent(self, ev) -> None:                   # noqa: N802 (API Qt)
        super().changeEvent(ev)
        if ev.type() == QEvent.Type.WindowStateChange and hasattr(self, 'full_button'):
            self._sync_buttons()

    def keyPressEvent(self, ev) -> None:                 # noqa: N802
        """Échap : un glisser abandonné, le mot cherché effacé, le bloc agrandi remis, le plein écran quitté ; ensuite
        seulement la fenêtre se ferme. Entrée dans la recherche ou une liste ne crée pas le brouillon."""
        k = ev.key()
        if k == Qt.Key.Key_Escape:
            if self.area.cancel_drag():
                return
            if self.find.hasFocus() and self.find.text():
                self.find.clear()
                return
            if self.area.solo_key:
                self.area.solo('')
                return
            if self.is_full_screen():
                self.set_full_screen(False)
                return
            if not self._may_leave():
                return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.find.hasFocus():
                self.search_step(-1 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
                return
            if isinstance(self.focusWidget(), QAbstractItemView):
                return
        super().keyPressEvent(ev)

    def eventFilter(self, obj, ev) -> bool:              # noqa: N802
        """Un champ choisi (clic, Tab) : le passage d'où il vient montré dans le mail."""
        if ev.type() == QEvent.Type.FocusIn and ev.reason() in (
                Qt.FocusReason.MouseFocusReason, Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            key = next((k for k, ws in self.fields.items() if any(w is obj for w in ws)), None)
            if key is not None and (self._current is None or self._current[0] != key):
                self.show_source(key, quiet=True)
        return super().eventFilter(obj, ev)

    def showEvent(self, ev) -> None:                     # noqa: N802
        super().showEvent(ev)
        if not self._shown_once:
            self._shown_once = True
            QTimer.singleShot(0, self, self._first_piece)

    # --- disposition retenue --------------------------------------------------------------------------------------
    def _screen_rect(self) -> QRect:
        p = self.parentWidget()
        scr = (p.screen() if p is not None else None) or self.screen()
        return first_rect(scr.availableGeometry())

    def layout_state(self) -> dict:
        return {'v': VERSION, 'geometrie': bytes(self.saveGeometry().toBase64()).decode('ascii'),
                'agrandie': self._before_full if self.is_full_screen() else self.isMaximized(),
                'plein': self.is_full_screen(), 'blocs': self.area.state(),
                'pieces': bytes(self.pieces.header().saveState().toBase64()).decode('ascii'),
                'resume': bytes(self.resume.header().saveState().toBase64()).decode('ascii')}

    def _save(self) -> None:
        if self.settings is not None and self._shown_once:     # jamais montrée : rien de neuf à retenir
            self.settings.setValue(KEY, json.dumps(self.layout_state()))

    def _load(self) -> bool:
        """La disposition retenue remise ; illisible, d'une autre version ou absente : celle d'office."""
        self.setGeometry(self._screen_rect())
        self._sync_buttons()
        try:
            st = json.loads(str(self.settings.value(KEY, '') or 'null')) if self.settings is not None else None
            if not isinstance(st, dict) or st.get('v') != VERSION or not self.area.restore(st.get('blocs')):
                return False
            if not self.restoreGeometry(QByteArray.fromBase64(str(st.get('geometrie') or '').encode('ascii'))):
                self.setGeometry(self._screen_rect())
            for tree, key in ((self.pieces, 'pieces'), (self.resume, 'resume')):
                tree.header().restoreState(QByteArray.fromBase64(str(st.get(key) or '').encode('ascii')))
        except (ValueError, TypeError, RecursionError):  # réglage abîmé
            return False
        state = self.windowState() & ~(Qt.WindowState.WindowFullScreen | Qt.WindowState.WindowMaximized
                                       | Qt.WindowState.WindowMinimized)
        self._before_full = st.get('agrandie') is True
        if self._before_full:
            state |= Qt.WindowState.WindowMaximized
        if st.get('plein') is True:
            state |= Qt.WindowState.WindowFullScreen
        self.setWindowState(state)
        self._sync_buttons()
        return True

    def reset_layout(self) -> None:
        """« Disposition d'office » : blocs, colonnes, séparateurs et taille de la fenêtre."""
        self.set_full_screen(False)
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMaximized)
        self.setGeometry(self._screen_rect())
        self.area.set_default(default_columns(self.height()))
        self._sync_buttons()

    def typed(self) -> bool:
        """L'utilisateur a-t-il saisi ou corrigé quelque chose ?"""
        return any(self.value_of(k) != v for k, v in self._initial.items()) \
            or self.comments.toPlainText() != self._comments_auto or self.folder.text() != self._folder0

    def _ask_leave(self) -> bool:
        return QMessageBox.question(self, self.windowTitle(), tr('Fermer sans créer le brouillon ? Les saisies faites '
                                                                 'dans cette fenêtre seront perdues.'),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def _may_leave(self) -> bool:
        """Échap ou la croix : demandé s'il y a des saisies (« Annuler » ferme sans rien demander)."""
        return not self.typed() or self._ask_leave()

    def closeEvent(self, ev) -> None:                    # noqa: N802
        if self.isVisible() and not self._may_leave():
            ev.ignore()
            return
        super().closeEvent(ev)

    def done(self, result: int) -> None:
        self._save()
        self.preview.stop()
        super().done(result)

    # --- ce qui sera créé -----------------------------------------------------------------------------------------
    def _checked(self, col: int) -> list:
        out = []
        for i in range(self.pieces.topLevelItemCount()):
            it = self.pieces.topLevelItem(i)
            if not it.isDisabled() and it.data(col, Qt.ItemDataRole.CheckStateRole) is not None \
                    and it.checkState(col) == Qt.CheckState.Checked:
                out.append(str(it.data(COL_NAME, Qt.ItemDataRole.UserRole)))
        return out

    def values(self) -> dict:
        """Ce qui sera créé (mêmes clés que `params` de `bat_from_mail`)."""
        extract = self._checked(COL_NAME)
        return {'client': self.client.currentText().strip(), 'reference': self.reference.text().strip(),
                'designation': self.designation.text().strip(), 'matiere': self.material.text().strip(),
                'quantite': self.quantity.value(), 'largeur': self.mm_w.value(), 'hauteur': self.mm_h.value(),
                'epaisseur': self.thickness.value(), 'delai': self.delay.text().strip(),
                'commentaires': self.comments.toPlainText(), 'dossier': self.folder.text().strip(),
                'extraire': extract, 'importer': [n for n in self._checked(COL_IMPORT) if n in extract],
                'nouvel_onglet': self.new_tab.isChecked(), 'plaque': self.plate.isChecked(),
                'ouvrir_bat': self.open_bat.isChecked(), 'references': MR.split_refs(self.products.text()),
                'autres': self.others.toPlainText().strip(), 'articles': self.articles.currentData() or 'un',
                'journal': self.journal.isChecked()}
