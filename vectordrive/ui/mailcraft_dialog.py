"""Demande depuis MailCraft… et Répondre par mail… (demande du 12/12 : « Full compatibilité Mailcraft via plugin
import depuis mail, form prerempli que user peut completer/corriger, export mail avec devis/BaT en pj et texte
prérempli depuis form ») :

* `import_from_mailcraft` : une boîte MailCraft (ou .mbox) choisie par l'utilisateur, ses dossiers et ses messages
  listés, le message choisi lu en aperçu (texte seul), puis importé par le chemin de « BAT depuis un mail… »
  (`import_request` : formulaire prérempli, relu et corrigé avant toute création) ; la boîte et le n° du message, et
  son Message-ID, sont gardés avec la demande (`doc.extra['demande_mail']`) pour la réponse ;
* `reply_by_mail` : le mail de réponse — destinataire, objet et texte préremplis depuis le formulaire (demande,
  cartouche du BAT, devis), BAT et devis en pièces jointes — écrit en .eml, ou déposé en brouillon dans la boîte
  MailCraft choisie. Jamais envoyé : l'utilisateur le relit et l'envoie lui-même.

Tout l'échange avec MailCraft passe par `io.mailcraft` (commandes permises seulement, aucune connexion).
"""
from __future__ import annotations

import pathlib
import shutil
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout)

from ..i18n import tr
from ..io import mail_request as MR
from ..io import mailcraft as MC

#: la dernière boîte choisie (retenue, pas une option)
BOX_KEY = 'mailcraft/boite'
#: aperçu d'un message : caractères montrés au plus
PREVIEW_MAX = 20000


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
    except Cancelled:
        raise MC.MailCraftError(tr('Annulé.')) from None


def _say(win, title: str, text: str, exec_dialog: bool) -> None:
    win.statusBar().showMessage(f'{title} : {text}', 15000)
    if exec_dialog:
        QMessageBox.warning(win, title, text)


# --- import -------------------------------------------------------------------------------------------------------
def preview_of(mc: MC.MailCraft, box: str, msg) -> tuple:
    """((de, reçu le, objet), texte, [pièces jointes]) du message `msg` : lu seul (une .mbox) ou montré par MailCraft ;
    sans interface (fil de calcul)."""
    if MC.is_mbox(box):
        req = MR.read_data('message.eml', MC.mbox_bytes(box, int(msg)))
        return (req.sender, req.date, req.subject), req.text, [a.name for a in req.attachments]
    got = mc.show(box, msg)
    body = str(got.get('body') or '')
    body = MR.html_text(body) if got.get('html') else body
    head = (str(got.get('from') or ''), MC.local_date(got.get('received') or got.get('date')),
            str(got.get('subject') or ''))
    return head, body, [str(a.get('name') or '') for a in got.get('attachments') or [] if isinstance(a, dict)]


class InboxDialog(QDialog):
    """Une boîte MailCraft ou .mbox : dossier, recherche, messages (les plus récents d'abord), aperçu en texte."""

    def __init__(self, parent, mc: MC.MailCraft, box: str = ''):
        super().__init__(parent)
        self.setWindowTitle(tr('Demande depuis MailCraft'))
        self.mc = mc
        self._loading = False
        lay = QVBoxLayout(self)
        f = QFormLayout()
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
        lay.addLayout(f)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr('Reçu le'), tr('De'), tr('Objet'), tr('Pièces jointes')])
        self.list.setRootIsDecorated(False)
        self.list.currentItemChanged.connect(lambda *_: self.show_current())
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        lay.addWidget(self.list, 2)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)                   # texte seul : jamais de HTML, d'image distante ni de lien
        lay.addWidget(self.preview, 1)
        self.state = QLabel('')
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
        if box:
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
        box = self.box.text().strip()
        self._loading = True
        self.folder.clear()
        try:
            if MC.is_mbox(box):
                self.folder.addItem(pathlib.Path(box).name, '')
            elif box:
                folders = self._bg(self.mc.folders, box)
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
        if self._loading:
            return
        box = self.box.text().strip()
        self.list.clear()
        self.preview.clear()
        self.ok.setEnabled(False)
        if not box:
            return
        try:
            if MC.is_mbox(box):
                msgs = self._bg(MC.mbox_messages, box)   # relevée une fois (`io.mailcraft.mbox_index`)
                q = MR.fold(self.query.text())
                if q:
                    msgs = [m for m in msgs if q in MR.fold(m['objet'] + ' ' + m['de'])]
            else:
                msgs = self._bg(self.mc.messages, box, self.folder.currentData() or 'inbox', self.query.text())
        except (MC.MailCraftError, OSError, ValueError) as ex:
            self.state.setText(str(ex))
            return
        for m in msgs:
            it = QTreeWidgetItem([m['date'], m['de'], m['objet'], ', '.join(m['pieces'])])
            it.setData(0, Qt.ItemDataRole.UserRole, m['id'])
            it.setToolTip(2, m['extrait'] or m['objet'])
            self.list.addTopLevelItem(it)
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
        try:
            head, body, pieces = self._bg(preview_of, self.mc, box, msg)
        except (MC.MailCraftError, OSError, ValueError, KeyError, IndexError, RecursionError) as ex:
            self.preview.setPlainText(str(ex))
            return
        lines = [f'{tr("De")} : {head[0]}', f'{tr("Reçu le")} : {head[1]}', f'{tr("Objet")} : {head[2]}']
        if pieces:
            lines.append(tr('Pièces jointes : {0}').format(', '.join(pieces)))
        self.preview.setPlainText('\n'.join(lines) + '\n\n' + body[:PREVIEW_MAX])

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


def import_from_mailcraft(win, *, params: dict | None = None, exec_dialog: bool = True, mc=None):
    """Demande depuis MailCraft… : `params` peut donner `boite` (chemin), `message` (id MailCraft, ou rang dans une
    .mbox) et les valeurs du formulaire (comme `bat_from_mail`) ; sans `message`, la boîte est montrée
    (`InboxDialog`). Rend le compte rendu de `bat_from_mail`, ou None (annulé, illisible)."""
    params = dict(params or {})
    box = str(params.pop('boite', '') or win.settings.value(BOX_KEY, '') or '')
    msg = params.pop('message', None)
    params.pop('dossier_boite', None)
    if msg is None:
        if not exec_dialog:
            return None
        mc = mc or mailcraft_for(win)
        dlg = InboxDialog(win, mc, box)
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            v = dlg.values()
        finally:
            dlg.deleteLater()
        box, msg = v['boite'], v['message']
        if msg is None:
            return None
    title = tr('Demande depuis MailCraft')
    try:
        if MC.is_mbox(box):
            raw = background(win, title, MC.mbox_bytes, box, int(msg))
        else:
            raw = background(win, title, (mc or mailcraft_for(win)).export_eml, box, msg)
    except (MC.MailCraftError, OSError, ValueError, KeyError, IndexError) as ex:
        _say(win, title, str(ex), exec_dialog)
        return None
    win.settings.setValue(BOX_KEY, box)
    name = MR.clean_name(f'{pathlib.Path(box).stem} {msg}.eml')
    # au journal partagé des demandes : la même origine quelle que soit la langue de l'interface du poste
    origin = f'MailCraft : boîte « {pathlib.Path(box).name} », message {msg}'
    out = import_request(win, name, raw, origin=origin, params=params, exec_dialog=exec_dialog)
    if isinstance(out, dict):                            # pour la réponse : d'où vient la demande (même pas
        rec = win.canvas.doc.extra.get(MR.DOC_KEY)       # d'annulation que le brouillon)
        if isinstance(rec, dict):
            mid, refs = MC.message_refs(raw)
            rec.update({'boite': box, 'id_boite': msg, 'message_id': mid, 'references': refs})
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
    from ..io import proof
    info = win._proof_info()
    if info is None:
        return ''
    default = f'BAT {info.reference or pathlib.Path(win.path or "dessin").stem} n{info.bat_number}.pdf'
    return win.write_proof(str(proof.free_name(pathlib.Path(win._last_dir('bat')) / default)), info) or ''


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
        f.addRow(tr('Créer'), self.target)
        self.file = self._path_row(f, tr('Fichier'), eml_path, save=True)
        self.box = self._path_row(f, tr('Boîte MailCraft'), box, save=False)
        lay.addLayout(f)
        note = QLabel(tr('Rien n’est envoyé : le mail est à relire et à envoyer depuis la messagerie.'))
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr('Créer le mail'))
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

    def _write_bat(self) -> None:
        got = self.make_bat() if self.make_bat else ''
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
                'boite': self.box.text().strip()}


def _client_address(win, client: str) -> str:
    """La première adresse de la fiche du client dans le carnet du BAT ('' : aucune)."""
    if not client:
        return ''
    try:
        from ..io import clients as CL
        book = CL.load(CL.folder(win.settings))
    except Exception:                                    # noqa: BLE001 — carnet hors d'atteinte : sans adresse
        return ''
    entry = next((c for c in book if isinstance(c, dict) and MR.fold(c.get('nom')) == MR.fold(client)), None)
    found = sorted(MR.client_addresses(entry)) if entry else []
    return found[0] if found else ''


def reply_by_mail(win, *, params: dict | None = None, exec_dialog: bool = True, mc=None):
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
    try:
        if exec_dialog and dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        v = dlg.values()
    finally:
        dlg.deleteLater()
    v.update(params or {})
    return write_reply(win, v, fields.get('message_id', ''), fields.get('references', ''), mc=mc,
                       exec_dialog=exec_dialog)


def write_reply(win, v: dict, in_reply_to: str = '', references: str = '', *, mc=None, exec_dialog: bool = True):
    """Le mail `v` (`ReplyDialog.values`) écrit en .eml (jamais par-dessus un fichier) ou déposé en brouillon dans la
    boîte MailCraft (un fichier .mailcraft qui existe : jamais une boîte neuve créée par une faute de frappe) ; rend
    {'cible', 'chemin' ou 'boite' et 'id', 'octets', 'pieces'}, ou None (erreur dite)."""
    title = tr('Répondre par mail')
    try:
        data = MC.build_eml(v.get('a', ''), v.get('objet', ''), v.get('texte', ''), v.get('pieces') or (),
                            in_reply_to=in_reply_to, references=references)
    except (OSError, ValueError) as ex:
        _say(win, title, str(ex), exec_dialog)
        return None
    out = {'cible': v.get('cible') or 'eml', 'octets': len(data), 'pieces': list(v.get('pieces') or ())}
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
