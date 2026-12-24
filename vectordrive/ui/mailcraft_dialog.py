"""Demande depuis MailCraft… et Répondre par mail… (demande du 12/12 : « Full compatibilité Mailcraft via plugin
import depuis mail, form prerempli que user peut completer/corriger, export mail avec devis/BaT en pj et texte
prérempli depuis form ») :

* `import_from_mailcraft` : une boîte MailCraft (ou .mbox) choisie par l'utilisateur, ses dossiers et ses messages
  listés, le message choisi lu en aperçu (texte seul), puis importé par le chemin de « BAT depuis un mail… »
  (`import_request` : formulaire prérempli, relu et corrigé avant toute création) ; la boîte et le n° du message, et
  son Message-ID, sont gardés avec la demande (`doc.extra['demande_mail']`) pour la réponse ;
* `reply_by_mail` : le mail de réponse — destinataire, objet et texte préremplis depuis le formulaire (demande,
  cartouche du BAT, devis), BAT et devis en pièces jointes — écrit en .eml, ou déposé en brouillon dans la boîte
  MailCraft choisie, ou ouvert comme nouveau message dans la fenêtre de MailCraft (`open_in_app`, 13/12). Jamais
  envoyé : l'utilisateur le relit et l'envoie lui-même.

Thunderbird et Outlook (14/12 : « compatibilité thunderbird outlook idem mailcraft ») : « Demande depuis
Thunderbird… » propose les dossiers de courrier des profils de Thunderbird (`io.mail_clients.thunderbird_boxes`, lus
comme toute .mbox) ; les cibles « Nouveau message dans Thunderbird / Outlook » de la réponse (`open_in_client`)
ouvrent le même mail par la ligne de commande de la messagerie (`io.mail_clients.compose`) : jamais envoyé.

Tout l'échange avec MailCraft passe par `io.mailcraft` (commandes permises seulement, aucune connexion), sauf
« Ouvrir dans MailCraft » : `io.mailcraft_compose` (`mcp --connect 127.0.0.1:<port>` vers MailCraft ouvert sur ce
poste ; liste blanche mail.new, compose.set, compose.attach ; jamais d'envoi).
"""
from __future__ import annotations

import pathlib
import shutil
import tempfile

from email.utils import parseaddr

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout)

from ..i18n import tr
from ..io import mail_clients as MCL
from ..io import mail_request as MR
from ..io import mailcraft as MC
from .mail_review import plain_tip

#: la dernière boîte choisie (retenue, pas une option)
BOX_KEY = 'mailcraft/boite'
#: le dernier dossier de Thunderbird choisi (14/12 : à part, « Demande depuis MailCraft… » garde sa boîte)
TB_BOX_KEY = 'thunderbird/dossier'
#: aperçu d'un message : caractères montrés au plus
PREVIEW_MAX = 20000
#: la clé de tri d'une ligne (date reçue)
SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 1


def mailcraft_for(win) -> MC.MailCraft:
    """MailCraft tel que réglé (F10 › BAT › programme mailcraft-cli ; vide : cherché aux endroits habituels)."""
    from .options import value
    return MC.MailCraft(MC.find_cli(str(value(win.settings, 'bat/mailcraft_cli') or '')))


def background(parent, title: str, fn, *args):
    """fn(*args) dans le fil de calcul (`ui.progress.run` : curseur d'attente, puis fenêtre avec Annuler) :
    l'interface ne fige pas pendant que MailCraft répond ou qu'une grosse .mbox est relevée. Annuler arrête
    mailcraft-cli (`io.mailcraft.run_cli`) et lève MailCraftError."""
    from .progress import Cancelled, run
    try:
        return run(parent, title, fn, *args)
    except Cancelled:                                    # le travail arrêté a pu être fait : à vérifier
        raise MC.MailCraftUnsure(tr('Annulé.')) from None


def _say(win, title: str, text: str, exec_dialog: bool) -> None:
    win.statusBar().showMessage(f'{title} : {text}', 15000)
    if exec_dialog:
        QMessageBox.warning(win, title, plain_tip(text))


# --- import -------------------------------------------------------------------------------------------------------
def preview_of(mc: MC.MailCraft, box: str, msg) -> tuple:
    """((de, reçu le, objet), texte, [pièces jointes]) du message `msg` : lu seul (une .mbox) ou montré par MailCraft ;
    sans interface (fil de calcul)."""
    got = preview_info(mc, box, msg)
    return got['head'], got['body'], got['pieces']


def _size(n) -> str:
    try:
        return tr('{0} ko').format(max(1, round(int(n) / 1024)))
    except (TypeError, ValueError):
        return ''


def preview_info(mc: MC.MailCraft, box: str, msg) -> dict:
    """L'aperçu du message `msg` : `head` (de, reçu le, objet), `body`, `pieces` (noms ; taille si MailCraft la
    dit), `categories`, `conversation` (ids des messages du fil, MailCraft seulement : une .mbox la relève à la
    demande, `mbox_conversation`) ; sans interface (fil de calcul)."""
    if MC.is_mbox(box):
        raw = MC.mbox_bytes(box, int(msg))
        req = MR.read_data('message.eml', raw)
        return {'head': (req.sender, req.date, req.subject), 'body': req.text,
                'pieces': [a.name for a in req.attachments], 'categories': MC.message_categories(raw),
                'conversation': []}
    got = mc.show(box, msg)
    body = str(got.get('body') or '')
    body = MR.html_text(body) if got.get('html') else body
    head = (str(got.get('from') or ''), MC.local_date(got.get('received') or got.get('date')),
            str(got.get('subject') or ''))
    pieces = [str(a.get('name') or '') + (f' ({_size(a["size"])})' if a.get('size') else '')
              for a in got.get('attachments') or [] if isinstance(a, dict)]
    conv = [c for c in got.get('conversation') or [] if isinstance(c, int)]
    return {'head': head, 'body': body, 'pieces': pieces, 'conversation': conv,
            'categories': [str(c) for c in got.get('categories') or [] if str(c).strip()]}


class _Row(QTreeWidgetItem):
    """Une ligne de la liste : la colonne « Reçu le » triée par date, les autres par texte (sans casse ni
    accents), comme « Réorganiser par » de MailCraft."""

    def __lt__(self, other):
        tree = self.treeWidget()
        col = tree.sortColumn() if tree is not None else 0
        if col == 0:
            return str(self.data(0, SORT_ROLE) or '') < str(other.data(0, SORT_ROLE) or '')
        return MR.fold(self.text(col)) < MR.fold(other.text(col))


class InboxDialog(QDialog):
    """Une boîte MailCraft ou .mbox : dossier, recherche, messages (les plus récents d'abord), aperçu en texte."""

    def __init__(self, parent, mc: MC.MailCraft, box: str = '', *, title: str = '', choices=()):
        super().__init__(parent)
        self.setWindowTitle(title or tr('Demande depuis MailCraft'))
        self.mc = mc
        self._loading = False
        self._closed = False                             # fermée : plus aucun appel (une lecture en cours finit seule)
        self._conv = None                                # ids du fil du message montré (MailCraft)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.choices = None
        if choices:                                      # Thunderbird (14/12) : les dossiers de ses profils
            self.choices = QComboBox()
            self.choices.addItem(tr('Choisir un dossier de Thunderbird…'), '')
            for label, path in choices:
                self.choices.addItem(label, path)
                self.choices.setItemData(self.choices.count() - 1, path, Qt.ItemDataRole.ToolTipRole)
            self.choices.setCurrentIndex(max(0, self.choices.findData(box)))
            self.choices.activated.connect(lambda i: self.choose(i))
            f.addRow(tr('Thunderbird'), self.choices)
        row = QHBoxLayout()
        self.box = QLineEdit(box)
        self.box.setPlaceholderText(tr('Boîte .mailcraft ou .mbox'))
        row.addWidget(self.box, 1)
        pick = QPushButton(tr('Choisir…'))
        pick.clicked.connect(lambda _=False: self._pick_box())
        row.addWidget(pick)
        f.addRow(tr('Boîte'), row)
        row = QHBoxLayout()
        self.folder = QComboBox()
        self.folder.currentIndexChanged.connect(lambda _i: self.refresh())
        row.addWidget(self.folder, 1)
        self.query = QLineEdit()
        self.query.setPlaceholderText(tr('Chercher (objet, expéditeur, texte)'))
        self.query.returnPressed.connect(lambda: self.refresh())
        row.addWidget(self.query, 1)
        again = QPushButton(tr('Actualiser'))
        again.clicked.connect(lambda _=False: self.load())
        row.addWidget(again)
        f.addRow(tr('Dossier'), row)
        row = QHBoxLayout()                              # comme « Filtrer le courrier » et les catégories de MailCraft
        self.filter = QComboBox()
        for key, label in (('tous', tr('Tous')), ('non_lus', tr('Non lus')), ('suivis', tr('Avec indicateur')),
                           ('pieces', tr('Avec pièces jointes'))):
            self.filter.addItem(label, key)
        self.filter.currentIndexChanged.connect(lambda _i: self.refresh())
        row.addWidget(self.filter, 1)
        self.category = QComboBox()
        self.category.addItem(tr('Toutes les catégories'), '')
        self.category.currentIndexChanged.connect(lambda _i: self.refresh())
        row.addWidget(self.category, 1)
        f.addRow(tr('Filtrer'), row)
        lay.addLayout(f)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr('Reçu le'), tr('De'), tr('Objet'), tr('Pièces jointes'), tr('Catégories')])
        self.list.setRootIsDecorated(False)
        self.list.setSortingEnabled(True)                # un clic sur l'en-tête : trié par cette colonne
        self.list.sortByColumn(0, Qt.SortOrder.DescendingOrder)
        self.list.currentItemChanged.connect(lambda *_: self.show_current())
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        lay.addWidget(self.list, 2)
        row = QHBoxLayout()
        self.related = QPushButton(tr('Messages associés'))
        self.related.setToolTip(tr('Les messages de la même conversation (fil) que le message choisi ; Actualiser '
                                   'rend toute la liste'))
        self.related.clicked.connect(lambda _=False: self.show_conversation())
        row.addWidget(self.related)
        self.sender_btn = QPushButton(tr('Messages de l’expéditeur'))
        self.sender_btn.setToolTip(tr('Cherche les messages de l’expéditeur du message choisi (from:adresse)'))
        self.sender_btn.clicked.connect(lambda _=False: self.from_sender())
        row.addWidget(self.sender_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)                   # texte seul : jamais de HTML, d'image distante ni de lien
        lay.addWidget(self.preview, 1)
        self.state = QLabel('')
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        self.state.setWordWrap(True)
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.state)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText(tr('Importer la demande'))
        self.ok.setEnabled(False)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(820, 600)
        # les touches de MailCraft : Ctrl+E / F3 chercher, F5 / F9 relire la boîte, Ctrl+Y aller au dossier
        for keys, fn in ((('Ctrl+E', 'F3'), lambda: (self.query.setFocus(), self.query.selectAll())),
                         (('F5', 'F9'), lambda: self.load()), (('Ctrl+Y',), lambda: self.folder.setFocus())):
            for k in keys:
                QShortcut(QKeySequence(k), self).activated.connect(fn)
        for edit in (self.box, self.query):              # Ctrl+Y y vaut « Rétablir » : pris avant eux
            edit.installEventFilter(self)
        if box:
            self.load()

    def eventFilter(self, obj, ev) -> bool:
        if obj in (self.box, self.query) and ev.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) \
                and ev.key() == Qt.Key.Key_Y and ev.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.folder.setFocus()                       # Ctrl+Y : aller au dossier, comme dans MailCraft
            return True
        return super().eventFilter(obj, ev)

    def done(self, r) -> None:
        self._closed = True                              # fermée pendant une lecture : rien n'est relu ensuite
        super().done(r)

    def choose(self, i: int) -> None:
        """Un dossier de Thunderbird choisi dans la liste : ses messages (lus comme toute .mbox, rien n'y est
        écrit)."""
        path = self.choices.itemData(i) if self.choices is not None else ''
        if path:
            self.box.setText(str(path))
            self.load()

    def _pick_box(self) -> None:
        start = self.box.text() or str(pathlib.Path.home())
        path, _ = QFileDialog.getOpenFileName(self, tr('Boîte aux lettres'), start,
                                              tr('Boîte aux lettres MailCraft ou mbox (*.mailcraft *.mbox *.mbx)') +
                                              ';;' + tr('Tous les fichiers (*)'))   # Thunderbird : sans extension
        if path:
            self.box.setText(path)
            self.load()

    def _bg(self, fn, *args):
        return background(self, tr('Lecture de la boîte aux lettres'), fn, *args)

    def load(self) -> None:
        """Les dossiers de la boîte (une .mbox : un seul), puis ses messages."""
        if self._closed:
            return
        box = self.box.text().strip()
        self._loading = True
        self.folder.clear()
        self.category.blockSignals(True)                 # les catégories d'une autre boîte : oubliées
        self.category.clear()
        self.category.addItem(tr('Toutes les catégories'), '')
        self.category.blockSignals(False)
        try:
            if MC.is_mbox(box):
                self.folder.addItem(pathlib.Path(box).name, '')
            elif box:
                folders = self._bg(self.mc.folders, box)
                if self._closed:
                    return
                for fid, name, _kind, count, depth in folders:
                    self.folder.addItem('    ' * depth + f'{name} ({count})', fid)
                self.folder.setCurrentIndex(next((i for i, x in enumerate(folders) if x[2] == 'inbox'), 0))
        except (MC.MailCraftError, OSError, ValueError) as ex:
            self._loading = False
            self.list.clear()
            self.state.setText(str(ex))
            return
        self._loading = False
        self.refresh()

    def refresh(self) -> None:
        if self._loading or self._closed:
            return
        box = self.box.text().strip()
        self.list.clear()
        self.preview.clear()
        self.ok.setEnabled(False)
        if not box:
            return
        q = MC.search_query(self.query.text(), self.filter.currentData(), self.category.currentData())
        try:
            if MC.is_mbox(box):
                msgs = self._bg(MC.mbox_messages, box)   # relevée une fois (`io.mailcraft.mbox_index`)
                msgs = [m for m in msgs if MC.local_match(m, q)]
            else:
                msgs = self._bg(self.mc.messages, box, self.folder.currentData() or 'inbox', q)
        except (MC.MailCraftError, OSError, ValueError) as ex:
            self.state.setText(str(ex))
            return
        if self._closed:
            return
        self.list.setSortingEnabled(False)
        for m in msgs:
            it = _Row([m['date'], m['de'], m['objet'], ', '.join(m['pieces']), ', '.join(m.get('categories') or ())])
            it.setData(0, Qt.ItemDataRole.UserRole, m['id'])
            it.setData(0, SORT_ROLE, m.get('quand') or '')
            it.setToolTip(2, plain_tip(m['extrait'] or m['objet']))
            if not m.get('lu', True):                    # non lu : en gras, comme dans MailCraft
                font = it.font(0)
                font.setBold(True)
                for c in range(5):
                    it.setFont(c, font)
            self.list.addTopLevelItem(it)
        self.list.setSortingEnabled(True)
        have = {self.category.itemData(i) for i in range(self.category.count())}
        new = sorted({c for m in msgs for c in m.get('categories') or ()} - have, key=MR.fold)
        if new:                                          # les catégories vues, à choisir dans « Filtrer »
            self.category.blockSignals(True)
            for c in new:
                self.category.addItem(c, c)
            self.category.blockSignals(False)
        self.state.setText(tr('{0} message(s)').format(len(msgs)))
        if msgs:
            self.list.setCurrentItem(self.list.topLevelItem(0))

    def current_id(self):
        it = self.list.currentItem()
        return None if it is None else it.data(0, Qt.ItemDataRole.UserRole)

    def show_current(self) -> None:
        """L'aperçu du message choisi : en-têtes et texte (HTML lu comme du texte), jamais exécuté."""
        msg = self.current_id()
        self.ok.setEnabled(msg is not None)
        if msg is None:
            self.preview.clear()
            return
        box = self.box.text().strip()
        self._conv = None
        try:
            got = self._bg(preview_info, self.mc, box, msg)
        except (MC.MailCraftError, OSError, ValueError, KeyError, IndexError, RecursionError) as ex:
            if not self._closed:
                self.preview.setPlainText(str(ex))
            return
        if self._closed or self.current_id() != msg:    # fermée, ou un autre message choisi entre-temps
            return
        head, body, pieces = got['head'], got['body'], got['pieces']
        self._conv = got['conversation'] or None
        lines = [f'{tr("De")} : {head[0]}', f'{tr("Reçu le")} : {head[1]}', f'{tr("Objet")} : {head[2]}']
        if pieces:
            lines.append(tr('Pièces jointes : {0}').format(', '.join(pieces)))
        if got['categories']:
            lines.append(tr('Catégories : {0}').format(', '.join(got['categories'])))
        if len(got['conversation']) > 1:
            lines.append(tr('Conversation : {0} messages (Messages associés)').format(len(got['conversation'])))
        self.preview.setPlainText('\n'.join(lines) + '\n\n' + body[:PREVIEW_MAX])

    def show_conversation(self) -> None:
        """Messages associés : la liste réduite aux messages de la conversation du message choisi (fil : Message-ID,
        In-Reply-To, References), comme la vue en conversations de MailCraft ; Actualiser rend toute la liste."""
        msg = self.current_id()
        if msg is None or self._closed:
            return
        box = self.box.text().strip()
        try:
            ids = self._bg(MC.mbox_conversation, box, int(msg)) if MC.is_mbox(box) else list(self._conv or [msg])
        except (MC.MailCraftError, OSError, ValueError, IndexError) as ex:
            self.state.setText(str(ex))
            return
        if self._closed:
            return
        keep, shown = {str(i) for i in ids}, 0
        for i in range(self.list.topLevelItemCount()):
            it = self.list.topLevelItem(i)
            it.setHidden(str(it.data(0, Qt.ItemDataRole.UserRole)) not in keep)
            shown += not it.isHidden()
        self.state.setText(tr('Conversation : {0} message(s), {1} dans ce dossier').format(len(ids), shown))

    def from_sender(self) -> None:
        """Messages de l’expéditeur : la recherche `from:adresse`, celle de MailCraft, dans le dossier."""
        it = self.list.currentItem()
        addr = parseaddr(it.text(1))[1] if it is not None else ''
        if addr and not self._closed:
            self.query.setText(f'from:{addr}')
            self.refresh()

    def values(self) -> dict:
        return {'boite': self.box.text().strip(), 'message': self.current_id(),
                'dossier_boite': self.folder.currentData() or 'inbox'}


def import_request(win, name: str, raw: bytes, *, origin: str = '', params: dict | None = None,
                   exec_dialog: bool = True):
    """Le message `raw` (octets .eml) importé par le chemin commun des mails : `ui.mail_import.import_mail` (round
    « reml », 12/12 : formulaire prérempli, un article, journal partagé des demandes, `origin` écrit au journal) ;
    sans lui, « BAT depuis un mail… » (`mail_bat_dialog.bat_from_mail`). Formulaire relu et corrigé, puis brouillon
    créé ; rend son compte rendu, ou None."""
    try:
        from .mail_import import import_mail
    except ImportError:                                  # avant le round « reml » : le chemin de « BAT depuis un mail »
        from .mail_bat_dialog import bat_from_mail
        return bat_from_mail(win, data=(name, raw), params=params, exec_dialog=exec_dialog)
    return import_mail(win, data=(name, raw), origin=origin, params=params, exec_dialog=exec_dialog)


def inbox_dialog(win, mc, box: str = '', source: str = '', appdata=None) -> InboxDialog:
    """La fenêtre de la boîte ; `source` 'thunderbird' (14/12) : les dossiers de courrier des profils de
    Thunderbird proposés (noms lus seulement), le dernier dossier de Thunderbird choisi, sinon le premier (Inbox),
    ouvert d'office."""
    if source != MCL.THUNDERBIRD:
        return InboxDialog(win, mc, box)
    choices = MCL.thunderbird_boxes(appdata)
    if MCL.box_kind(box) != MCL.THUNDERBIRD:
        box = choices[0][1] if choices else ''
    return InboxDialog(win, mc, box, title=tr('Demande depuis Thunderbird'), choices=choices)


def import_from_mailcraft(win, *, params: dict | None = None, exec_dialog: bool = True, mc=None):
    """Demande depuis MailCraft… : `params` peut donner `boite` (chemin), `message` (id MailCraft, ou rang dans une
    .mbox) et les valeurs du formulaire (comme `bat_from_mail`) ; sans `message`, la boîte est montrée
    (`InboxDialog`) ; `source` 'thunderbird' : Demande depuis Thunderbird… (14/12), les dossiers des profils de
    Thunderbird proposés. Rend le compte rendu de `bat_from_mail`, ou None (annulé, illisible)."""
    params = dict(params or {})
    source = str(params.pop('source', '') or '')
    box = str(params.pop('boite', '') or win.settings.value(
        TB_BOX_KEY if source == MCL.THUNDERBIRD else BOX_KEY, '') or '')
    msg = params.pop('message', None)
    params.pop('dossier_boite', None)
    if msg is None:
        if not exec_dialog:
            return None
        mc = mc or mailcraft_for(win)
        dlg = inbox_dialog(win, mc, box, source)
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            v = dlg.values()
        finally:
            dlg.deleteLater()
        box, msg = v['boite'], v['message']
        if msg is None:
            return None
    thunder = MCL.box_kind(box) == MCL.THUNDERBIRD
    title = tr('Demande depuis Thunderbird') if thunder else tr('Demande depuis MailCraft')
    try:
        if MC.is_mbox(box):
            raw = background(win, title, MC.mbox_bytes, box, int(msg))
        else:
            raw = background(win, title, (mc or mailcraft_for(win)).export_eml, box, msg)
    except (MC.MailCraftError, OSError, ValueError, KeyError, IndexError) as ex:
        _say(win, title, str(ex), exec_dialog)
        return None
    win.settings.setValue(TB_BOX_KEY if thunder else BOX_KEY, box)
    name = MR.clean_name(f'{pathlib.Path(box).stem} {msg}.eml')
    # au journal partagé des demandes : la même origine quelle que soit la langue de l'interface du poste
    origin = MCL.origin(box, msg)                        # « Thunderbird : dossier … » ou « MailCraft : boîte … »
    out = import_request(win, name, raw, origin=origin, params=params, exec_dialog=exec_dialog)
    if isinstance(out, dict):                            # pour la réponse : d'où vient la demande (même pas
        rec = win.canvas.doc.extra.get(MR.DOC_KEY)       # d'annulation que le brouillon)
        if isinstance(rec, dict):
            mid, refs = MC.message_refs(raw)
            rec.update({'boite': box, 'id_boite': msg, 'message_id': mid, 'references': refs})
            cats = MC.message_categories(raw)            # les catégories de MailCraft, reprises par la réponse
            if cats:
                rec['categories'] = cats
    return out


# --- réponse -------------------------------------------------------------------------------------------------------
def _words_in(part: list, whole: list) -> bool:
    """Les mots `part` se suivent, entiers, dans `whole` (« PL-2 » n'est pas dans « BAT PL-204 n1 »)."""
    n = len(part)
    return bool(part) and any(whole[i:i + n] == part for i in range(len(whole) - n + 1))


def proposed_files(win, fields: dict, limit: int = 6) -> list:
    """[(chemin, sûr)] : les PDF du dossier des BAT (et de celui du dessin) qui semblent aller avec ce dessin, les plus
    récents d'abord. Sûr (coché d'office) : la référence s'y lit en mots entiers. Dans le doute — la référence dans
    un autre mot (« PL-2 » dans « PL-204 » : peut-être le BAT d'un autre client), ou le nom du dessin seul — proposé
    sans être coché."""
    stem = pathlib.Path(win.path).stem if getattr(win, 'path', None) else ''
    ref, name = MR.words(fields.get('reference')), MR.words(stem)
    fref = MR.fold(fields.get('reference'))
    if not ref and not name:
        return []
    folders = [pathlib.Path(win._last_dir('bat'))]
    if getattr(win, 'path', None):
        folders.append(pathlib.Path(win.path).parent)
    found = {}
    for d in folders:
        try:
            for p in d.glob('*.pdf'):
                w = MR.words(p.stem)
                sure = _words_in(ref, w)
                if sure or _words_in(name, w) or (len(fref) >= 2 and fref in MR.fold(p.stem)):
                    found[str(p.resolve())] = (p.stat().st_mtime, sure)
        except OSError:
            continue
    return [(p, found[p][1]) for p in sorted(found, key=lambda p: -found[p][0])[:limit]]


def make_bat(win) -> str:
    """« Écrire le BAT… » : la fenêtre du BAT (réglages, aperçu), puis le PDF écrit dans le dossier des BAT sous un
    nom libre ; rend son chemin ('' : annulé)."""
    info = win._proof_info()
    return bat_file(win, info) if info is not None else ''


def bat_file(win, info) -> str:
    """Le PDF du BAT validé `info`, dans le dossier des BAT, sous un nom libre ; son chemin ('' : pas écrit)."""
    from ..io import proof, quote_page
    ref = quote_page.file_word(info.reference) or pathlib.Path(win.path or "dessin").stem
    default = f'BAT {ref} n{quote_page.file_word(info.bat_number)}.pdf'
    return win.write_proof(str(proof.free_name(pathlib.Path(win._last_dir('bat')) / default)), info,
                           show=False) or ''     # joint au mail : la fenêtre du mail reste devant


class ReplyDialog(QDialog):
    """Le mail de réponse relu avant d'être écrit : rien n'est envoyé."""

    def __init__(self, parent, fields: dict, files: list, *, eml_path: str = '', box: str = '', signature: str = '',
                 make_bat=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Répondre par mail'))
        self.fields, self.signature, self.make_bat = fields, signature, make_bat
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.to = QLineEdit(fields.get('a') or '')
        self.to.setPlaceholderText(tr('adresse du client'))
        f.addRow(tr('À'), self.to)
        self.subject = QLineEdit(MC.reply_subject(fields))
        f.addRow(tr('Objet'), self.subject)
        self.categories = QLineEdit(', '.join(fields.get('categories') or ()))
        self.categories.setPlaceholderText(tr('Devis, BAT…'))
        self.categories.setToolTip(tr('Catégories du mail (en-tête Keywords), reprises de la demande : MailCraft les '
                                      'montre et les cherche (category:)'))
        f.addRow(tr('Catégories'), self.categories)
        lay.addLayout(f)
        self.pieces = QTreeWidget()
        self.pieces.setHeaderLabels([tr('Pièce jointe'), tr('Dossier')])
        self.pieces.setRootIsDecorated(False)
        self.pieces.setFixedHeight(120)
        # `files` : chemins, ou (chemin, sûr) de `proposed_files` ; seuls les sûrs sont cochés : le BAT et le devis
        # les plus récents, ou le seul fichier sûr
        items = [(str(f), True) if isinstance(f, (str, pathlib.Path)) else (str(f[0]), bool(f[1])) for f in files]
        sure = [p for p, ok in items if ok]
        bat = next((p for p in sure if 'bat' in MR.words(pathlib.Path(p).stem)), None)
        quote = next((p for p in sure if 'devis' in MR.words(pathlib.Path(p).stem)), None)
        for p, ok in items:
            self.add_file(p, ok and (p in (bat, quote) or len(sure) == 1))
        lay.addWidget(QLabel(tr('Pièces jointes (BAT, devis…)')))
        lay.addWidget(self.pieces)
        row = QHBoxLayout()
        add = QPushButton(tr('Ajouter…'))
        add.clicked.connect(lambda _=False: self._add())
        row.addWidget(add)
        if make_bat is not None:
            write = QPushButton(tr('Écrire le BAT…'))
            write.clicked.connect(lambda _=False: self._write_bat())
            row.addWidget(write)
        again = QPushButton(tr('Texte prérempli'))
        again.setToolTip(tr('Refaire le texte depuis le formulaire et les pièces cochées'))
        again.clicked.connect(lambda _=False: self.fill_text())
        row.addWidget(again)
        row.addStretch(1)
        lay.addLayout(row)
        self.text = QPlainTextEdit()
        lay.addWidget(self.text, 1)
        self.fill_text()
        f = QFormLayout()
        self.target = QComboBox()
        self.target.addItem(tr('Fichier .eml (à ouvrir et envoyer depuis la messagerie)'), 'eml')
        self.target.addItem(tr('Brouillon dans une boîte MailCraft'), 'mailcraft')
        self.target.addItem(tr('Nouveau message dans MailCraft ouvert (à relire et envoyer)'), 'fenetre')
        for kind, label in MCL.CLIENTS:                  # Thunderbird, Outlook (14/12) : comme MailCraft
            self.target.addItem(tr('Nouveau message dans {0} (à relire et envoyer)').format(label), kind)
        f.addRow(tr('Créer'), self.target)
        self.file = self._path_row(f, tr('Fichier'), eml_path, save=True)
        self.box = self._path_row(f, tr('Boîte MailCraft'), box, save=False)
        lay.addLayout(f)
        note = QLabel(tr('Rien n’est envoyé : le mail est à relire et à envoyer depuis la messagerie.'))
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr('Créer le mail'))
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.target.currentIndexChanged.connect(lambda _=0: self.ok.setText(ok_text(self.target.currentData())))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(720, 640)

    def _path_row(self, form, label: str, value: str, save: bool) -> QLineEdit:
        row = QHBoxLayout()
        edit = QLineEdit(value)
        row.addWidget(edit, 1)
        pick = QPushButton(tr('Choisir…'))
        pick.clicked.connect(lambda _=False: self._pick(edit, save))
        row.addWidget(pick)
        form.addRow(label, row)
        return edit

    def _pick(self, edit: QLineEdit, save: bool) -> None:
        if save:
            path, _ = QFileDialog.getSaveFileName(self, tr('Mail'), edit.text(), tr('Message (*.eml)'))
        else:
            path, _ = QFileDialog.getOpenFileName(self, tr('Boîte aux lettres'), edit.text(),
                                                  tr('Boîte aux lettres MailCraft (*.mailcraft)'))
        if path:
            edit.setText(path)

    def add_file(self, path: str, checked: bool = True) -> None:
        p = pathlib.Path(path)
        it = QTreeWidgetItem([p.name, str(p.parent)])
        it.setData(0, Qt.ItemDataRole.UserRole, str(p))
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.pieces.addTopLevelItem(it)

    def _add(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr('Pièces jointes'), str(pathlib.Path.home()),
                                                tr('Tous les fichiers (*)'))
        for p in paths:
            self.add_file(p)
        if paths:
            self.fill_text()

    BAT = 2                                              # fermée pour faire le BAT : elle revient ensuite (19/12)
    bat_after = False                                    # `reply_by_mail` s'en charge

    def _write_bat(self) -> None:
        if self.bat_after:
            self.done(self.BAT)
            return
        self.add_bat(self.make_bat() if self.make_bat else '')

    def add_bat(self, got: str) -> None:
        """Le BAT écrit (son chemin, '' : pas écrit) joint au mail."""
        if got:
            self.add_file(got)
            self.fill_text()

    def checked(self) -> list:
        out = []
        for i in range(self.pieces.topLevelItemCount()):
            it = self.pieces.topLevelItem(i)
            if it.checkState(0) == Qt.CheckState.Checked:
                out.append(str(it.data(0, Qt.ItemDataRole.UserRole)))
        return out

    def fill_text(self) -> None:
        self.text.setPlainText(MC.reply_text(self.fields, self.checked(), self.signature))

    def values(self) -> dict:
        return {'a': self.to.text().strip(), 'objet': self.subject.text().strip(), 'texte': self.text.toPlainText(),
                'pieces': self.checked(), 'cible': self.target.currentData(), 'fichier': self.file.text().strip(),
                'boite': self.box.text().strip(), 'categories': MC.keywords(self.categories.text())}


def ok_text(target) -> str:
    """Le libellé du bouton de la réponse selon la cible choisie."""
    if target == 'fenetre':
        return tr('Ouvrir dans MailCraft')
    if target in MCL.NAMES:
        return tr('Ouvrir dans {0}').format(MCL.NAMES[target])
    return tr('Créer le mail')


def _client_address(win, client: str) -> str:
    """La première adresse de la fiche du client dans le carnet du BAT ('' : aucune)."""
    if not client:
        return ''
    try:
        from ..io import clients as CL
        book = CL.load_quick(CL.folder(win.settings))    # un partage muet : sans gel (15/12)
    except Exception:                                    # noqa: BLE001 — carnet hors d'atteinte : sans adresse
        return ''
    entry = next((c for c in book if isinstance(c, dict) and MR.fold(c.get('nom')) == MR.fold(client)), None)
    found = sorted(MR.client_addresses(entry)) if entry else []
    return found[0] if found else ''


def reply_by_mail(win, *, params: dict | None = None, exec_dialog: bool = True, mc=None, target: str = ''):
    """Répondre par mail… : le mail relu (`ReplyDialog`), puis écrit (`write_reply`). `params` remplace les valeurs
    de la fenêtre (essais). Rend le compte rendu de `write_reply`, ou None."""
    from .options import value
    fields = MC.reply_fields(win.canvas.doc.extra)
    if not fields['a']:
        fields['a'] = _client_address(win, fields['client'])
    files = proposed_files(win, fields)
    sig = '\n'.join(str(value(win.settings, k) or '') for k in ('bat/author', 'bat/company')
                    if str(value(win.settings, k) or '').strip())
    folder = pathlib.Path(files[0][0]).parent if files else pathlib.Path(win._last_dir('bat'))
    name = MR.clean_name((MC.reply_subject(fields).replace('Re: ', '') or tr('Réponse'))[:80] + '.eml')
    dlg = ReplyDialog(win, fields, files, eml_path=str(folder / name), box=str(win.settings.value(BOX_KEY, '') or ''),
                      signature=sig, make_bat=lambda: make_bat(win))
    if target and dlg.target.findData(target) >= 0:      # « Ouvrir dans MailCraft… » (13/12) : cible choisie
        dlg.target.setCurrentIndex(dlg.target.findData(target))
    return _reply_asked(win, dlg, fields, params, exec_dialog, mc)


def _reply_asked(win, dlg, fields: dict, params, exec_dialog: bool, mc):
    """La réponse relue dans `dlg`, puis écrite. « Écrire le BAT… » la met de côté telle quelle et ouvre le BAT dans
    son onglet, sans arrêter les autres (19/12) ; validé (joint au mail) ou annulé, la réponse revient."""
    dlg.bat_after = exec_dialog
    code = dlg.exec() if exec_dialog else QDialog.DialogCode.Accepted
    if code == ReplyDialog.BAT:
        def back(info=None):
            if info is not None:
                path = bat_file(win, info)
                if path:
                    win.bat_validated()                  # avant que la réponse revienne : un autre BAT s'y demande
                dlg.add_bat(path)
            _reply_asked(win, dlg, fields, params, exec_dialog, mc)
        win.open_bat(back, cancelled=back, dropped=dlg.deleteLater, keeps=tr('et le mail de réponse commencé'))
        return None
    try:
        if code != QDialog.DialogCode.Accepted:
            return None
        v = dlg.values()
    finally:
        dlg.deleteLater()
    v.update(params or {})
    return write_reply(win, v, fields.get('message_id', ''), fields.get('references', ''), mc=mc,
                       exec_dialog=exec_dialog)


def _draft_after_stop(win, mc, box: str, data: bytes):
    """Après un dépôt arrêté en cours (Annuler, délai) : le n° du brouillon s'il a été enregistré quand même (même
    Message-ID), 0 s'il ne l'a pas été, None si on ne peut pas le savoir."""
    try:
        return background(win, tr('Répondre par mail'), mc.find_draft, box, MC.message_id(data))
    except (MC.MailCraftError, OSError):
        return None


def write_reply(win, v: dict, in_reply_to: str = '', references: str = '', *, mc=None, exec_dialog: bool = True):
    """Le mail `v` (`ReplyDialog.values`) écrit en .eml (jamais par-dessus un fichier) ou déposé en brouillon dans la
    boîte MailCraft (un fichier .mailcraft qui existe : jamais une boîte neuve créée par une faute de frappe) ; rend
    {'cible', 'chemin' ou 'boite' et 'id', 'octets', 'pieces'}, ou None (erreur dite)."""
    title = tr('Répondre par mail')
    try:
        data = MC.build_eml(v.get('a', ''), v.get('objet', ''), v.get('texte', ''), v.get('pieces') or (),
                            in_reply_to=in_reply_to, references=references, categories=v.get('categories') or ())
    except (OSError, ValueError) as ex:
        _say(win, title, str(ex), exec_dialog)
        return None
    out = {'cible': v.get('cible') or 'eml', 'octets': len(data), 'pieces': list(v.get('pieces') or ())}
    if out['cible'] == 'fenetre':                        # la fenêtre de MailCraft ouverte (13/12) : le même texte
        return open_in_app(win, v, in_reply_to, references, exec_dialog=exec_dialog)
    if out['cible'] in MCL.NAMES:                        # Thunderbird, Outlook (14/12) : le même mail
        return open_in_client(win, v, out['cible'], in_reply_to, references, exec_dialog=exec_dialog)
    if out['cible'] == 'mailcraft':
        box = str(v.get('boite') or '')
        if not box or pathlib.PurePath(box).suffix.lower() != '.mailcraft':
            _say(win, title, tr('choisir une boîte MailCraft (.mailcraft) pour y déposer le brouillon'), exec_dialog)
            return None
        if not pathlib.Path(box).is_file():
            _say(win, title, tr('MailCraft : boîte introuvable : {0}').format(box), exec_dialog)
            return None
        mc = mc or mailcraft_for(win)
        tmp = pathlib.Path(tempfile.mkdtemp(prefix='vd_mail_'))
        try:
            eml = tmp / MR.clean_name((v.get('objet') or 'mail')[:80] + '.eml')
            eml.write_bytes(data)
            out.update(boite=box, id=background(win, title, mc.add_draft, box, eml))
        except MC.MailCraftUnsure as ex:                 # arrêté en cours : enregistré juste avant ? vérifié, pour
            found = _draft_after_stop(win, mc, box, data)   # qu'un nouvel essai ne le dépose pas deux fois
            if not found:
                _say(win, title, f'{ex} — ' + (tr('aucun brouillon déposé') if found == 0 else tr(
                    'le brouillon a peut-être été déposé : regarder les brouillons de « {0} » avant de recommencer'
                ).format(pathlib.Path(box).name)), exec_dialog)
                return None
            out.update(boite=box, id=found, deja=True)
            win.settings.setValue(BOX_KEY, box)
            win.statusBar().showMessage(tr('Arrêté trop tard : le brouillon était déjà déposé dans les brouillons de '
                                           '« {0} » : à relire et envoyer depuis MailCraft').format(
                                               pathlib.Path(box).name), 15000)
            return out
        except (MC.MailCraftError, OSError) as ex:
            _say(win, title, str(ex), exec_dialog)
            return None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        win.settings.setValue(BOX_KEY, box)
        win.statusBar().showMessage(tr('Brouillon déposé dans les brouillons de « {0} » : à relire et envoyer depuis '
                                       'MailCraft').format(pathlib.Path(box).name), 15000)
        return out
    p = pathlib.Path(str(v.get('fichier') or '') or MR.clean_name((v.get('objet') or 'mail')[:80] + '.eml'))
    if not p.is_absolute():
        p = pathlib.Path(win._last_dir('bat')) / p
    if p.suffix.lower() != '.eml':
        p = p.with_name(p.name + '.eml')
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(100):                             # écriture exclusive : jamais un fichier écrasé, même
            q = MR.free_path(p.parent, p.name)           # apparu entre le choix du nom et l'écriture
            try:
                with open(q, 'xb') as fh:
                    fh.write(data)
                p = q
                break
            except FileExistsError:
                continue
        else:
            raise FileExistsError(17, tr('nom de fichier déjà pris'))
    except OSError as ex:
        _say(win, title, f'{p} : {ex.strerror or ex}', exec_dialog)
        return None
    out['chemin'] = str(p)
    win.statusBar().showMessage(tr('Mail écrit : {0} (à ouvrir et envoyer depuis la messagerie)').format(p), 15000)
    return out


def open_in_app(win, v: dict, in_reply_to: str = '', references: str = '', *, exec_dialog: bool = True):
    """« Ouvrir dans MailCraft » (13/12 : « dans VD envoyer le mail standard devis BaT ») : le mail `v`
    (`ReplyDialog.values` : destinataire, objet, texte prérempli, pièces cochées) ouvert comme nouveau message dans la
    fenêtre de MailCraft déjà ouverte avec son canal de contrôle (`io.mailcraft_compose`, dans le fil de calcul :
    Annuler, délai) ; l'utilisateur le relit et l'envoie lui-même. MailCraft pas ouvert ainsi : comment le lancer, et
    le .eml ou le brouillon proposés à la place (`_fallback`). Rend {'cible': 'fenetre', 'compose', 'pieces',
    'port'}, ce que rend le repli, ou None."""
    from ..io import mailcraft_compose as MCC
    from .options import value
    title = tr('Ouvrir dans MailCraft')
    raw = value(win.settings, 'bat/mailcraft_port') or MCC.DEFAULT_PORT
    files = [str(p) for p in v.get('pieces') or ()]
    try:
        port = MCC.check_port(raw)
        got = background(win, title, MCC.open_message, mailcraft_for(win).cli, port, v.get('a', ''),
                         v.get('objet', ''), v.get('texte', ''), files)
    except MC.MailCraftUnsure as ex:                     # arrêté après la demande : jamais ouvert deux fois
        _say(win, title, f'{ex} — ' + tr('le message a peut-être été ouvert dans MailCraft : y regarder avant de '
                                         'recommencer'), exec_dialog)
        return None
    except MCC.Partial as ex:
        _say(win, title, str(ex), exec_dialog)
        return None
    except (MC.MailCraftError, OSError, MCC.TooBig) as ex:     # rien d'ouvert : le .eml ou le brouillon
        return _fallback(win, v, str(ex), raw, in_reply_to, references, exec_dialog)
    except ValueError as ex:
        _say(win, title, str(ex), exec_dialog)
        return None
    win.statusBar().showMessage(tr('Message ouvert dans MailCraft ({0} pièce(s) jointe(s)) : à relire et envoyer '
                                   'depuis MailCraft').format(len(got['pieces'])), 15000)
    return {'cible': 'fenetre', 'compose': got['compose'], 'pieces': files, 'port': port}


def _fallback(win, v: dict, why: str, port, in_reply_to: str, references: str, exec_dialog: bool):
    """MailCraft pas ouvert avec son canal (rien n'a été ouvert) : la raison et comment le lancer ; le .eml, ou le
    brouillon dans la boîte choisie, proposés à la place (`v['repli']` : 'eml' ou 'mailcraft' sans fenêtre)."""
    from ..io import mailcraft_compose as MCC
    title = tr('Ouvrir dans MailCraft')
    hint = MCC.launch_hint(port)
    box = str(v.get('boite') or '')
    draft = pathlib.PurePath(box).suffix.lower() == '.mailcraft' and pathlib.Path(box).is_file()
    win.statusBar().showMessage(f'{title} : {why} — {hint}', 30000)
    choice = str(v.get('repli') or '')
    if exec_dialog:
        mb = QMessageBox(QMessageBox.Icon.Warning, title, f'{why}\n\n{hint}\n\n' + tr('Écrire le mail autrement ?'),
                         QMessageBox.StandardButton.NoButton, win)
        to_eml = mb.addButton(tr('Fichier .eml'), QMessageBox.ButtonRole.AcceptRole)
        to_box = mb.addButton(tr('Brouillon dans la boîte MailCraft'), QMessageBox.ButtonRole.AcceptRole) \
            if draft else None
        mb.addButton(QMessageBox.StandardButton.Cancel)
        mb.exec()
        hit = mb.clickedButton()
        choice = 'eml' if hit is to_eml else 'mailcraft' if to_box is not None and hit is to_box else ''
        mb.deleteLater()
    if choice not in ('eml', 'mailcraft') or (choice == 'mailcraft' and not draft):
        return None
    return write_reply(win, dict(v, cible=choice), in_reply_to, references, exec_dialog=exec_dialog)


# --- Thunderbird, Outlook (14/12) ----------------------------------------------------------------------------------
def client_path(win, kind: str) -> str:
    """Le programme de la messagerie `kind` : réglé dans F10 › BAT, sinon détecté (registre lu, dossiers
    d'installation) ; '' : introuvable."""
    from .options import value
    return MCL.find(kind, str(value(win.settings, MCL.SETTING[kind]) or ''))


def open_in_client(win, v: dict, kind: str, in_reply_to: str = '', references: str = '', *,
                   exec_dialog: bool = True):
    """« Ouvrir dans Thunderbird / Outlook » (14/12 : « compatibilité thunderbird outlook idem mailcraft ») : le
    mail `v` (destinataire, objet, texte prérempli, pièces cochées) ouvert comme nouveau message dans la messagerie
    par sa ligne de commande (`io.mail_clients.compose`) ; l'utilisateur le relit et l'envoie lui-même. Messagerie
    introuvable ou qui ne se lance pas : le .eml proposé à la place (`_client_fallback`). Rend le compte rendu de
    `compose` ({'cible', 'programme', 'argv', 'voie', 'dossier', 'pieces'}), ce que rend le repli, ou None."""
    from .options import value
    name = MCL.NAMES[kind]
    files = [str(p) for p in v.get('pieces') or ()]
    try:
        got = MCL.compose(kind, client_path(win, kind), v.get('a', ''), v.get('objet', ''), v.get('texte', ''),
                          files, mode=str(value(win.settings, MCL.OUTLOOK_MODE) or 'eml'), in_reply_to=in_reply_to,
                          references=references, categories=v.get('categories') or ())
    except MCL.ClientError as ex:
        return _client_fallback(win, v, kind, str(ex), in_reply_to, references, exec_dialog)
    except (OSError, ValueError) as ex:
        _say(win, tr('Ouvrir dans {0}').format(name), str(ex), exec_dialog)
        return None
    win.statusBar().showMessage(tr('Message ouvert dans {0} ({1} pièce(s) jointe(s)) : à relire et envoyer depuis '
                                   '{0}').format(name, len(files)), 15000)
    return got


def _client_fallback(win, v: dict, kind: str, why: str, in_reply_to: str, references: str, exec_dialog: bool):
    """La messagerie introuvable ou qui ne se lance pas (rien n'a été ouvert) : la raison, et le .eml proposé à
    la place (`v['repli']` 'eml' sans fenêtre)."""
    title = tr('Ouvrir dans {0}').format(MCL.NAMES[kind])
    win.statusBar().showMessage(f'{title} : {why}', 30000)
    choice = str(v.get('repli') or '')
    if exec_dialog:
        mb = QMessageBox(QMessageBox.Icon.Warning, title, f'{why}\n\n' + tr('Écrire le mail autrement ?'),
                         QMessageBox.StandardButton.NoButton, win)
        to_eml = mb.addButton(tr('Fichier .eml'), QMessageBox.ButtonRole.AcceptRole)
        mb.addButton(QMessageBox.StandardButton.Cancel)
        mb.exec()
        choice = 'eml' if mb.clickedButton() is to_eml else ''
        mb.deleteLater()
    if choice != 'eml':
        return None
    return write_reply(win, dict(v, cible='eml'), in_reply_to, references, exec_dialog=exec_dialog)
