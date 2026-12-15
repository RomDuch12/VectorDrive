"""BAT depuis un mail… (exploration du 08/12 : « Explorer une automatisation des devis BaT depuis les mails reçus et
pjointes ») : un message enregistré en .eml ou en .msg d'Outlook (commande du ruban Fichier, ou glissé sur le plan
de travail, en fichier ou directement depuis Outlook ou Thunderbird — 09/12, `ui.mail_drop`) lu par
`io.mail_request` — rien n'est exécuté, aucune connexion —, puis une fenêtre de relecture : client reconnu dans le
carnet (modifiable), référence, désignation, matière, quantité, dimensions, épaisseur, délai, commentaires, et les
pièces jointes à extraire (et à importer). Rien n'est créé ni écrit avant « Créer le brouillon » (`apply_draft`) :
un nouvel onglet (d'office), les pièces choisies écrites dans le dossier choisi, les dessins choisis importés, la
plaque aux dimensions relevées, le cartouche du BAT et le devis (client, référence) gardés dans le dessin comme s'ils
avaient été tapés, ses Informations (titre, client, référence, commentaires) et la demande (`doc.extra['demande_mail']`)
pour un devis ou un plugin ; puis, si demandé, la fenêtre du BAT (Ctrl+Maj+P), qui les reprend.
"""
from __future__ import annotations

import pathlib

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ..i18n import tr
from ..io import mail_request as MR

#: colonnes de la liste des pièces jointes
COL_NAME, COL_KIND, COL_SIZE, COL_IMPORT = range(4)


def kind_label(kind: str) -> str:
    return {'dessin': tr('Dessin'), 'pdf': tr('PDF'), 'image': tr('Image'), 'document': tr('Document')}.get(kind, kind)


def _size(n: int) -> str:
    return f'{n / 1048576:.1f} Mo'.replace('.', ',') if n >= 1048576 else f'{max(1, round(n / 1024))} ko'


def folder_name(name: str) -> str:
    """Un nom de dossier sans danger (`MR.clean_name` sans extension)."""
    return MR.clean_name(str(name) + '.d')[:-2]


def _wait_for(win, title, fn, where, default):
    """fn(where) ; un partage (15/12) : attendu dans le fil de calcul avec Annuler (action demandée par
    l'utilisateur : pas d'attente courte prise pour « non ») ; Annuler ou partage illisible : `default`."""
    from ..core import netguard
    if not netguard.is_remote(where):
        return fn(where)
    from .progress import Cancelled, run
    try:
        return run(win, title, fn, where)
    except (Cancelled, OSError):
        return default


class MailBatDialog(QDialog):
    """La demande relue avant toute création : rien n'est écrit tant qu'elle n'est pas validée."""

    def __init__(self, parent, req: MR.MailRequest, hints: MR.Hints, clients: list, client: str, folder: str,
                 suggestion: str = '', seen=(), journal: str = ''):
        super().__init__(parent)
        self.setWindowTitle(tr('BAT depuis un mail'))
        self.req = req
        lay = QVBoxLayout(self)
        g = QGroupBox(tr('Message'))
        f = QFormLayout(g)
        who = f'{req.sender_name} <{req.sender}>' if req.sender_name else req.sender
        for label, value in ((tr('De'), who), (tr('Reçu le'), req.date or '?'), (tr('Objet'), req.subject)):
            q = QLabel(value)
            q.setTextFormat(Qt.TextFormat.PlainText)     # un texte du message : jamais lu comme du HTML
            q.setWordWrap(True)
            f.addRow(label, q)
        self.body = QPlainTextEdit(req.text)             # le corps du message (12/12) : du texte, jamais du HTML
        self.body.setReadOnly(True)
        self.body.setMaximumHeight(120)                  # la fenêtre tient en Full HD
        self.body.setPlaceholderText(tr('(message sans texte)'))
        f.addRow(tr('Texte'), self.body)
        self.seen = None
        if seen:                                         # déjà au journal des demandes traitées
            last = seen[-1]
            self.seen = QLabel(tr('Déjà traitée le {0} par {1} (inscrite {2} fois au journal)').format(
                last.get('traite') or '?', last.get('technicien') or '?', len(seen)))
            self.seen.setTextFormat(Qt.TextFormat.PlainText)
            self.seen.setStyleSheet('color: #c0392b; font-weight: bold')
            self.seen.setWordWrap(True)
            f.addRow('', self.seen)
        lay.addWidget(g)
        g = QGroupBox(tr('Brouillon (à relire : indices relevés par des règles simples)'))
        f = QFormLayout(g)
        self.client = QComboBox()
        self.client.setEditable(True)
        self.client.addItem('')
        for c in clients:
            self.client.addItem(str(c.get('nom') or ''))
        self.client.setCurrentText(client)
        self.client.setToolTip(tr('Reconnu par l’adresse ou le domaine de l’expéditeur dans le carnet de clients du '
                                  'BAT ; vide : aucun client sûr, à choisir'))
        f.addRow(tr('Client'), self.client)
        self.suggestion = suggestion if suggestion and not client else ''
        if self.suggestion:                              # une piste (nom dans le domaine ou le nom affiché) : jamais
            row = QHBoxLayout()                          # choisie d'office
            hint = QLabel(tr('Suggestion : {0} (à confirmer)').format(self.suggestion))
            hint.setTextFormat(Qt.TextFormat.PlainText)
            row.addWidget(hint, 1)
            self.take = QPushButton(tr('Prendre'))
            self.take.clicked.connect(lambda _=False: self.client.setCurrentText(self.suggestion))
            row.addWidget(self.take)
            f.addRow('', row)
        self.reference = QLineEdit(hints.reference)
        self.designation = QLineEdit(MR.clean_subject(req.subject))
        self.material = QLineEdit(hints.material)
        f.addRow(tr('Référence'), self.reference)
        self.products = QLineEdit(', '.join(getattr(hints, 'products', None) or []))
        self.products.setToolTip(tr('Réf(s) produit relevées dans le message, séparées par des virgules ; vide : '
                                    'aucune trouvée'))
        f.addRow(tr('Réf(s) produit'), self.products)
        f.addRow(tr('Désignation'), self.designation)
        f.addRow(tr('Matière'), self.material)
        self.quantity = QSpinBox()
        self.quantity.setRange(0, 1_000_000)
        self.quantity.setValue(int(hints.quantity or 0))
        self.quantity.setSpecialValueText(tr('non relevée'))
        f.addRow(tr('Quantité'), self.quantity)
        w, h = (hints.dims[0] if hints.dims else (hints.diameter, hints.diameter))
        self.width, self.height = self._mm(w), self._mm(h)
        row = QHBoxLayout()
        row.addWidget(self.width)
        row.addWidget(QLabel('×'))
        row.addWidget(self.height)
        f.addRow(tr('Dimensions'), row)
        if len(hints.dims) > 1:
            f.addRow('', QLabel(tr('Autres dimensions citées : {0}').format(MR.dims_text(hints.dims[1:]))))
        self.thickness = self._mm(hints.thickness)
        f.addRow(tr('Épaisseur'), self.thickness)
        self.delay = QLineEdit(hints.delay)
        f.addRow(tr('Délai demandé'), self.delay)
        self.comments = QPlainTextEdit(MR.summary(req, hints))
        self.comments.setFixedHeight(90)
        f.addRow(tr('Commentaires'), self.comments)
        self.others = QPlainTextEdit(getattr(hints, 'others', '') or '')
        self.others.setFixedHeight(56)
        self.others.setPlaceholderText(tr('Téléphone, couleur, finition, fixation, police… (vide : rien trouvé)'))
        f.addRow(tr('Autres infos'), self.others)
        lay.addWidget(g)
        g = QGroupBox(tr('Pièces jointes (jamais ouvertes ni exécutées)'))
        v = QVBoxLayout(g)
        self.pieces = QTreeWidget()
        self.pieces.setHeaderLabels([tr('Pièce jointe'), tr('Type'), tr('Taille'), tr('Importer')])
        self.pieces.setRootIsDecorated(False)
        for a in req.attachments:
            it = QTreeWidgetItem([a.name, kind_label(a.kind) if a.ok else a.reason,
                                  _size(a.size) if a.size else ''])
            it.setData(COL_NAME, Qt.ItemDataRole.UserRole, a.name)
            it.setToolTip(COL_NAME, a.original)
            if a.ok:
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(COL_NAME, Qt.CheckState.Unchecked if a.inline else Qt.CheckState.Checked)
                if a.importable:
                    first = pathlib.PurePath(a.name).suffix.lower() in MR.IMPORT_FIRST and not a.inline
                    it.setCheckState(COL_IMPORT, Qt.CheckState.Checked if first else Qt.CheckState.Unchecked)
            else:
                it.setDisabled(True)
                it.setToolTip(COL_KIND, a.reason)
            self.pieces.addTopLevelItem(it)
        if not req.attachments:
            v.addWidget(QLabel(tr('Aucune pièce jointe')))
        else:
            v.addWidget(self.pieces)
        if req.skipped:
            v.addWidget(QLabel(tr('{0} pièce(s) de plus non relevée(s) (au plus {1})').format(req.skipped,
                                                                                         MR.MAX_PARTS)))
        row = QHBoxLayout()
        row.addWidget(QLabel(tr('Extraire dans')))
        self.folder = QLineEdit(folder)
        row.addWidget(self.folder, 1)
        pick = QPushButton(tr('Choisir…'))
        pick.clicked.connect(lambda _=False: self._pick_folder())
        row.addWidget(pick)
        v.addLayout(row)
        lay.addWidget(g)
        self.new_tab = QCheckBox(tr('Dans un nouvel onglet'))
        self.new_tab.setChecked(True)
        self.plate = QCheckBox(tr('Plaque aux dimensions relevées'))
        self.plate.setChecked(bool(w and h) and not hints.doubtful)   # dimensions douteuses : proposées seulement
        self.open_bat = QCheckBox(tr('Ouvrir ensuite la fenêtre du BAT'))
        self.open_bat.setChecked(True)
        for b in (self.new_tab, self.plate, self.open_bat):
            lay.addWidget(b)
        from .mail_import import ARTICLES                # l'import = un article d'office (12/12)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr('Dessins importés')))
        self.articles = QComboBox()
        for key, label in ARTICLES:
            self.articles.addItem(tr(label), key)
        self.articles.setToolTip(tr('Chaque article est une gravure du BAT et du devis. D’office, tout l’import en '
                                    'fait un : Dégrouper ou Grouper ensuite selon la demande'))
        row.addWidget(self.articles, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.journal = QCheckBox(tr('Inscrire au journal des demandes traitées'))
        self.journal.setChecked(True)
        self.journal.setToolTip(journal)
        row.addWidget(self.journal, 1)
        see = QPushButton(tr('Journal…'))
        see.setToolTip(tr('Toutes les demandes traitées, de tous les postes (fichier partagé)'))
        see.clicked.connect(lambda _=False: self._show_journal())
        row.addWidget(see)
        lay.addLayout(row)
        note = QLabel(tr('Rien n’est créé ni écrit avant « Créer le brouillon ».'))
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr('Créer le brouillon'))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    @staticmethod
    def _mm(v: float) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(0.0, 5000.0)
        s.setDecimals(2)
        s.setSuffix(' mm')
        s.setValue(float(v or 0.0))
        return s

    def _pick_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr('Extraire les pièces jointes dans'), self.folder.text())
        if d:
            self.folder.setText(d)

    def _show_journal(self) -> None:
        from .mail_import import show_journal
        show_journal(self, self.parent().settings)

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
                'quantite': self.quantity.value(), 'largeur': self.width.value(), 'hauteur': self.height.value(),
                'epaisseur': self.thickness.value(), 'delai': self.delay.text().strip(),
                'commentaires': self.comments.toPlainText(), 'dossier': self.folder.text().strip(),
                'extraire': extract, 'importer': [n for n in self._checked(COL_IMPORT) if n in extract],
                'nouvel_onglet': self.new_tab.isChecked(), 'plaque': self.plate.isChecked(),
                'ouvrir_bat': self.open_bat.isChecked(), 'references': MR.split_refs(self.products.text()),
                'autres': self.others.toPlainText().strip(), 'articles': self.articles.currentData() or 'un',
                'journal': self.journal.isChecked()}


def _say(win, text: str, exec_dialog: bool) -> None:
    win.statusBar().showMessage(tr('BAT depuis un mail : {0}').format(text), 12000)
    if exec_dialog:
        QMessageBox.warning(win, tr('BAT depuis un mail'), text)


def bat_from_drop(win, got, *, params: dict | None = None, exec_dialog: bool = True):
    """Un message glissé depuis la messagerie sans fichier (`mail_drop.Dropped`, 09/12) : lu en mémoire puis relu
    comme un fichier (`bat_from_mail`) ; une simple adresse de la messagerie, ou un contenu non remis (message
    d'Outlook classique) : la marche à suivre est dite. Rend comme `bat_from_mail`."""
    if not got.name:
        _say(win, tr('ce message arrive de la messagerie en adresse ({0}), sans fichier : l’enregistrer d’abord en '
                     '.eml (Thunderbird : Fichier › Enregistrer sous › Fichier ; Roundcube : Télécharger (.eml)), '
                     'puis l’ouvrir ou le glisser ici').format(got.url[:80]), exec_dialog)
        return None
    if not got.data:
        _say(win, tr('la messagerie n’a pas remis le contenu de « {0} » (Outlook classique le remet sous une forme '
                     'que VectorDrive ne lit pas en direct) : glisser d’abord le message sur le bureau ou dans un '
                     'dossier, puis ce fichier ici').format(got.name), exec_dialog)
        return None
    if got.count > 1:
        win.statusBar().showMessage(tr('BAT depuis un mail : {0} messages glissés, seul le premier est lu').format(
            got.count), 12000)
    return bat_from_mail(win, data=(got.name, got.data), params=params, exec_dialog=exec_dialog,
                         origin=tr('Glissé depuis la messagerie'))


def bat_from_mail(win, path=None, *, params: dict | None = None, exec_dialog: bool = True, data=None,
                  origin: str = ''):
    """Le message `path` (sinon `params['chemin']`, sinon choisi dans une fenêtre) relu dans `MailBatDialog`, puis le
    brouillon créé (`apply_draft`). `params` : valeurs qui remplacent celles de la fenêtre (essais) ; `exec_dialog`
    faux : la fenêtre n'est pas montrée ; `data` (nom, octets) : un message reçu en mémoire (`bat_from_drop`). Rend
    le compte rendu d'`apply_draft`, ou None (annulé, illisible)."""
    params = dict(params or {})
    path = path or params.pop('chemin', None)
    if not path and data is None:
        if not exec_dialog:
            return None
        path, _ = QFileDialog.getOpenFileName(win, tr('BAT depuis un mail'), win._last_dir('mail'),
                                              tr('Message enregistré (*.eml *.msg)') + ';;' +
                                              tr('Boîte aux lettres MailCraft ou mbox (*.mailcraft *.mbox *.mbx)'))
        if not path:
            return None
        win._remember_dir('mail', path)
    if path and pathlib.PurePath(str(path)).suffix.lower() in ('.mailcraft', '.mbox', '.mbx'):
        from .mailcraft_dialog import import_from_mailcraft  # une boîte : ses messages listés (12/12)
        return import_from_mailcraft(win, params=dict(params, boite=str(path)), exec_dialog=exec_dialog)
    from ..core import netguard
    from .progress import Cancelled, run
    try:
        if data is None and netguard.is_remote(path):    # un partage (15/12) : lu dans le fil de calcul, Annuler
            req = run(win, tr('Lecture de {0}').format(pathlib.PurePath(str(path)).name), MR.read_eml, path)
        else:
            req = MR.read_data(data[0], bytes(data[1])) if data is not None else MR.read_eml(path)
    except Cancelled:
        return None
    except (OSError, ValueError, RecursionError) as ex:  # .msg (MsgNotRead), trop gros, trop imbriqué, illisible
        _say(win, netguard.why(path, ex) if netguard.is_net_error(ex) else str(ex), exec_dialog)
        return None
    except Exception as ex:                              # noqa: BLE001 — message abîmé : dit, jamais une exception
        _say(win, tr('message illisible ({0})').format(type(ex).__name__), exec_dialog)
        return None
    hints = MR.hints(req.subject + '\n' + req.text, MR.atelier(win.settings))   # jamais l'atelier (12/12)
    try:
        from ..io import clients as CL
        clients = _wait_for(win, tr('Carnet de clients'), CL.load, CL.folder(win.settings), [])   # partage : Annuler
    except Exception:                                    # noqa: BLE001 — carnet hors d'atteinte : sans client
        clients = []
    name, sure = MR.client_guess(req.sender, req.sender_name, clients)
    from ..io import mail_log as MLG                     # déjà traitée ? (journal partagé, 12/12)
    journal = MLG.path_for(win.settings)
    seen = MLG.find(_wait_for(win, tr('Journal des demandes'), MLG.read, journal, []), MR.identity(req))
    p = pathlib.Path(path) if path else pathlib.Path(win._last_dir('mail')) / req.name    # en mémoire : dernier dossier
    dlg = MailBatDialog(win, req, hints, clients, name if sure else '',
                        str(p.parent / folder_name(p.stem + ' - ' + tr('pièces jointes'))),
                        suggestion='' if sure else name, seen=seen, journal=journal)
    try:
        if exec_dialog and dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        values = dlg.values()
    finally:
        dlg.deleteLater()
    values.update(params)
    values.setdefault('origine', origin or (tr('Fichier') if path else tr('En mémoire')))
    return apply_draft(win, req, values, clients)


def apply_draft(win, req: MR.MailRequest, values: dict, clients=()) -> dict:
    """Le brouillon créé d'après `values` (`MailBatDialog.values`). Dans l'onglet affiché (`nouvel_onglet` faux), les
    champs déjà remplis du BAT, du devis et des informations sont complétés, jamais vidés (n° de BAT, dos de la
    gravure gardés), en un pas d'annulation. Un dossier relatif part du dossier du message. Rend {'ecrits': {nom :
    chemin}, 'importes': [objets], 'erreurs': [textes], 'valeurs': values}."""
    from ..io import proof, quote_page, registry
    from .progress import Cancelled, run
    out = {'ecrits': {}, 'importes': [], 'erreurs': [], 'valeurs': values}
    if values.get('nouvel_onglet', True):
        win.new_document()
    doc = win.canvas.doc
    names = list(values.get('extraire') or [])
    folder = str(values.get('dossier') or '').strip()
    if folder and not pathlib.Path(folder).is_absolute():
        base = pathlib.Path(req.path).resolve().parent if req.path else pathlib.Path(win._last_dir('mail'))
        folder = str(base / folder)                      # jamais le dossier courant du processus
    if names and not folder:
        out['erreurs'].append(tr('aucun dossier choisi : pièces jointes non extraites'))
    elif names:
        try:
            out['ecrits'], errors = MR.extract(req, folder, names)
            out['erreurs'] += errors
        except OSError as ex:
            out['erreurs'].append(f'{folder} : {ex.strerror or ex}')
    per_file = []                                        # [(pièce, objets importés)] : les articles (12/12)
    for name in values.get('importer') or []:
        path = out['ecrits'].get(name)
        if not path or pathlib.Path(path).suffix.lower() not in MR.IMPORTABLE:
            continue
        try:                                             # dans le fil de calcul, avec Annuler (comme un glissé)
            other = run(win, tr('Import de {0}').format(name), registry.open_document, path)
            win._after_read(other, path)
        except Cancelled:
            out['erreurs'].append(f'{name} : ' + tr('import annulé'))
            break
        except Exception as ex:                          # noqa: BLE001 — une pièce illisible : dite, les autres passent
            out['erreurs'].append(f'{name} : {ex}')
            continue
        win._import_undo_step()
        got = win._adopt_layers(other)
        out['importes'] += got
        per_file.append((name, got))
    from .mail_import import group_articles              # d'office tout l'import = un article (avant : un .ai donnait
    mode = str(values.get('articles') or 'un')           # une gravure par contour fermé) ; dans le pas de l'import
    out['articles'] = group_articles(doc, per_file, mode, str(values.get('designation') or '').strip())
    out['article'] = next((t for t in out['articles'] if not any(t is i for i in out['importes'])), None) \
        if mode == 'un' else None
    win.push_undo(tr('BAT depuis un mail'), keys=(proof.DOC_KEY, quote_page.DOC_KEY, MR.DOC_KEY, 'info'))
    w, h = float(values.get('largeur') or 0.0), float(values.get('hauteur') or 0.0)
    plate = getattr(doc, 'plate', None)
    if values.get('plaque') and w > 0 and h > 0 and plate is not None:
        centred = abs(plate.x + plate.width / 2) < 1e-6 and abs(plate.y + plate.height / 2) < 1e-6 \
            and (plate.x or plate.y)
        plate.width, plate.height = w, h
        plate.corner_radius = max(0.0, min(plate.corner_radius, w / 2, h / 2))
        if centred:                                      # le zéro du dessin au centre de la plaque : il y reste
            plate.x, plate.y = -w / 2, -h / 2
        if float(values.get('epaisseur') or 0.0) > 0:
            plate.thickness = float(values['epaisseur'])
        if values.get('matiere'):
            plate.material = str(values['matiere'])
    client, ref = str(values.get('client') or '').strip(), str(values.get('reference') or '').strip()
    refs = [str(r).strip() for r in values.get('references') or [] if str(r).strip()]
    if not ref and refs:                                 # sans référence : les réf(s) produit (12/12)
        ref = ', '.join(refs)[:120]
    logo = ''
    entry = next((c for c in clients if MR.fold(c.get('nom')) == MR.fold(client)), None) if client else None
    if entry is not None:
        from ..io import clients as CL
        logo = _wait_for(win, tr('Carnet de clients'), lambda w: CL.logo_path(w, entry), CL.folder(win.settings), '')
        client = str(entry['nom'])
    old = doc.extra.get(proof.DOC_KEY)
    old = dict(old) if isinstance(old, dict) else {}     # le BAT déjà édité : complété, jamais remplacé
    new = {k: v for k, v in (('client', client), ('reference', ref),
                             ('designation', str(values.get('designation') or '').strip()),
                             ('material', str(values.get('matiere') or '').strip())) if v}
    if client and MR.fold(client) != MR.fold(old.get('client')):
        new['logo2'] = logo                              # un autre client : son logo, pas celui du précédent
    elif logo:
        new['logo2'] = logo
    merged = dict(old, **new)
    if any(str(merged.get(k) or '') for k in proof.DOC_FIELDS if k != 'bat_number'):
        doc.extra[proof.DOC_KEY] = merged
    kept = quote_page.doc_fields(doc)
    quote_page.keep_doc_fields(doc, dict(kept, client=client or kept['client'], reference=ref or kept['reference']))
    hints = MR.Hints(quantity=int(values.get('quantite') or 0), dims=[(w, h)] if w > 0 and h > 0 else [],
                     thickness=float(values.get('epaisseur') or 0.0), material=str(values.get('matiere') or ''),
                     delay=str(values.get('delai') or ''), reference=ref, products=refs,
                     others=str(values.get('autres') or '').strip())
    doc.extra[MR.DOC_KEY] = MR.record(req, hints, sorted(out['ecrits']))
    info = dict(doc.extra.get('info') or {})             # informations : complétées ; commentaires ajoutés à la suite
    info.update({k: v for k, v in (('title', str(values.get('designation') or '')), ('client', client),
                                   ('reference', ref)) if v.strip()})
    note = '\n'.join(x for x in (str(values.get('commentaires') or '').strip(),
                                 str(values.get('autres') or '').strip()) if x)
    if note and note not in str(info.get('comments') or ''):
        info['comments'] = (str(info.get('comments') or '').rstrip() + '\n\n' + note).strip()
    if info:
        doc.extra['info'] = info                         # (dans le pas d'annulation posé plus haut)
    win.modified = True
    win._title()
    win.canvas.invalidate()
    if out['importes']:
        win.canvas.select(out.get('articles') or out['importes'])
    win._on_doc_changed()
    out['journal'], out['journal_attente'] = '', False
    if values.get('journal', True):                      # le journal partagé des demandes traitées (12/12)
        from .mail_import import log_request
        out['journal'] = log_request(win, req, values, out)
    msg = tr('Brouillon créé depuis le mail : {0} pièce(s) extraite(s), {1} objet(s) importé(s)').format(
        len(out['ecrits']), len(out['importes']))
    if out.get('article') is not None:
        msg += ' — ' + tr('dessins importés en un article (Dégrouper pour les séparer)')
    if out['journal_attente']:                           # dans le même compte rendu, pas à sa place
        msg += ' — ' + tr('journal des demandes occupé ou hors d’atteinte : inscription mise en attente, refaite '
                          'plus tard')
    if out['erreurs']:
        msg += ' — ' + ' ; '.join(out['erreurs'])
    win.statusBar().showMessage(msg, 15000)
    if values.get('ouvrir_bat'):                         # la fenêtre du BAT, qui reprend client, référence…
        QTimer.singleShot(0, win, win.export_proof)
    return out
