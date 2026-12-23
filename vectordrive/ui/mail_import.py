"""Import d'une demande reçue par mail (12/12 : « import eml présente le corps du mail, importe le dessin, prérempli
client et réf(s) produit et autres infos (vide si non trouvé), un import ai a donné une gravure par contour fermé,
prendre par défaut l'import comme un article et technicien dégroupe/regroupe selon son jugement de la demande […]
fichier partagé de journalisation et indexage de toutes les demandes traitees ») :

* `import_mail` : LE point d'entrée de l'import d'un message (fichier .eml / .msg, ou octets en mémoire : un message
  glissé, une boîte MailCraft…) ; même chemin que « BAT depuis un mail… » (`mail_bat_dialog.bat_from_mail`) :
  formulaire prérempli et corrigeable, puis brouillon ; `origin` est écrit au journal ;
* `group_articles` : l'import pris comme UN article — avant, chaque objet de premier niveau d'un dessin joint
  devenait une gravure du BAT et du devis (`proof.engravings`) : un .ai de quatre contours fermés en donnait quatre.
  Le technicien dégroupe (Dégrouper) ou regroupe (Grouper) ensuite selon la demande ; au choix aussi : un article par
  pièce jointe, ou un objet par contour comme avant ;
* `log_request` : la demande inscrite au journal partagé (`io.mail_log`) ; `show_journal` : le journal consultable,
  filtré par mots.
"""
from __future__ import annotations

import pathlib

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QLineEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from ..core.document import Group
from ..i18n import tr
from ..io import mail_log as MLG
from . import words

#: façons de prendre l'import : (clé, libellé) ; la première d'office
ARTICLES = (('un', 'Tout l’import = un article (groupe)'), ('fichier', 'Un article par pièce jointe'),
            ('objet', 'Un objet par contour (comme le fichier)'))


def import_mail(win, path=None, *, data=None, origin: str = '', params: dict | None = None,
                exec_dialog: bool = True):
    """Le message `path` (.eml, .msg) ou `data` = (nom, octets) importé : formulaire prérempli (client, réf(s)
    produit, autres infos, corps du message), puis le brouillon et sa ligne au journal. `origin` : d'où il vient (écrit
    au journal ; vide : « Fichier »). `params` : valeurs qui remplacent celles du formulaire ; `exec_dialog` faux :
    sans fenêtre. Rend le compte rendu de `mail_bat_dialog.apply_draft`, ou None (annulé, illisible)."""
    from .mail_bat_dialog import bat_from_mail
    return bat_from_mail(win, path, params=params, exec_dialog=exec_dialog, data=data, origin=origin)


def group_articles(doc, per_file, mode: str = 'un', name: str = '') -> list:
    """Les objets importés `per_file` ([(nom de la pièce, [objets])]) pris en articles : `mode` 'un' (d'office) : un
    groupe de tout l'import ; 'fichier' : un groupe par pièce ; 'objet' : rien ne change. Un groupe prend la place du
    premier de ses objets (son calque) ; un calque importé laissé vide s'en va. Un seul objet n'est pas regroupé.
    Rend les objets de premier niveau qui en sortent (groupes ou objets seuls)."""
    if mode == 'objet':
        return [it for _n, items in per_file for it in items]
    if mode == 'fichier':
        sets = [(pathlib.PurePath(str(n)).stem, list(items)) for n, items in per_file]
    else:
        first = pathlib.PurePath(str(per_file[0][0])).stem if per_file else ''
        sets = [(name or first, [it for _n, items in per_file for it in items])]
    tops = []
    for label, items in sets:
        if len(items) < 2:
            tops += items
            continue
        ids = {id(it) for it in items}
        home = at = None
        for L in doc.layers:
            at = next((i for i, it in enumerate(L.items) if id(it) in ids), None)
            if at is not None:
                home = L
                break
        if home is None:                                 # objets déjà hors du dessin : laissés
            tops += items
            continue
        touched = {id(L) for L in doc.layers if any(id(it) in ids for it in L.items)}
        for L in doc.layers:
            if id(L) in touched:
                L.items = [it for it in L.items if id(it) not in ids]
        g = Group(children=list(items), name=str(label or '')[:80])
        home.items.insert(min(at, len(home.items)), g)
        doc.layers = [L for L in doc.layers if L is home or id(L) not in touched or L.items]
        tops.append(g)
    return tops


RETRY_MS = 60_000                                        # une ligne en attente : réessayée chaque minute


#: extensions d'une boîte aux lettres (MailCraft, mbox)
BOXES = ('.mailcraft', '.mbox', '.mbx')


def is_mailbox(path) -> bool:
    """Une boîte aux lettres (glissée sur le plan de travail) : .mailcraft, .mbox, .mbx ; ou un fichier d'un format
    que VectorDrive ne lit pas qui commence par « From » (boîte de Thunderbird : « Inbox », « Clients.2024 ») ou qui a
    l'index de Thunderbird à côté (nom + « .msf » : une boîte vide). Seuls 5 octets sont lus."""
    p = pathlib.Path(str(path))
    if p.suffix.lower() in BOXES:
        return True
    from ..io import registry
    if not p.is_file() or registry.by_extension(p) is not None:
        return False
    from ..io.mailcraft import is_mbox
    return is_mbox(str(p)) or p.with_name(p.name + '.msf').is_file()


def log_request(win, req, values: dict, out: dict) -> str:
    """La demande inscrite au journal partagé (`io.mail_log`) : ce que le technicien a validé, jamais le texte du
    message. Rend le chemin du journal, ou '' : journal occupé ou hors d'atteinte, la ligne est mise en attente sur
    le poste (`out['journal_attente']`, dit dans le compte rendu de l'import) et réécrite plus tard (`retry_later`),
    sans bloquer l'interface."""
    from ..io import mail_request as MR
    path = MLG.path_for(win.settings)
    user, host = MLG.who()
    entry = {'v': MLG.VERSION, 'id': MR.identity(req), 'traite': MLG.now(), 'technicien': user, 'poste': host,
             'origine': str(values.get('origine') or tr('Fichier')), 'fichier': req.name, 'objet': req.subject,
             'de': req.sender_name, 'adresse': req.sender, 'recu': req.date,
             'client': str(values.get('client') or ''), 'reference': str(values.get('reference') or ''),
             'references': [str(r) for r in values.get('references') or []],
             'designation': str(values.get('designation') or ''), 'quantite': int(values.get('quantite') or 0),
             'matiere': str(values.get('matiere') or ''), 'delai': str(values.get('delai') or ''),
             'pieces': sorted(out.get('ecrits') or {}), 'articles': str(values.get('articles') or 'un'),
             'objets': len(out.get('importes') or []), 'dessin': str(getattr(win, 'path', '') or '')}
    from ..core import netguard
    up = netguard.share_answers(path)                    # journal sur un partage muet : en attente aussitôt (15/12)
    if up and MLG.pending():                             # d'anciennes en attente : celles de ce journal avant elle,
        MLG.retry(current=path)                          # dans l'ordre ; celles d'un autre journal mises de côté
    if up and not MLG.pending(journal=path) and MLG.append(path, entry):
        return path
    if not MLG.queue(path, entry):                       # file tenue (autre fenêtre) : gardée en mémoire, remise
        win._mail_log_mem = list(getattr(win, '_mail_log_mem', []) or []) + [(path, entry)]   # en file plus tard
    out['journal_attente'] = True
    retry_later(win)
    return ''


def retry_later(win) -> None:
    """Les lignes en attente réessayées dans `RETRY_MS` (une seule minuterie par fenêtre), puis encore tant qu'il en
    reste ; la barre d'état dit celles qui sont enfin inscrites."""
    if getattr(win, '_mail_log_retry', False):
        return
    win._mail_log_retry = True

    def again():
        win._mail_log_retry = False
        win._mail_log_mem = [(p, e) for p, e in getattr(win, '_mail_log_mem', []) or [] if not MLG.queue(p, e)]
        from ..core import netguard
        cur = MLG.path_for(win.settings)                 # partage muet : pas d'attente chaque minute (15/12)
        n = MLG.retry(current=cur) if netguard.share_answers(cur) else 0
        if n:
            win.statusBar().showMessage(tr('{0} demande(s) en attente inscrite(s) au journal des demandes').format(n),
                                        8000)
        if MLG.pending() or win._mail_log_mem:
            retry_later(win)
    QTimer.singleShot(RETRY_MS, win, again)


#: colonnes du journal montré : (clé, titre)
COLUMNS = (('traite', 'Traitée le'), ('technicien', 'Technicien'), ('client', 'Client'), ('objet', 'Objet'),
           ('references', 'Références produit'), ('reference', 'Référence'), ('quantite', 'Quantité'), ('origine', 'Origine'),
           ('fichier', 'Message'))


class MailLogDialog(QDialog):
    """Le journal des demandes traitées : les plus récentes en haut, filtrées par mots (tout champ)."""

    @staticmethod
    def _remote_entries(parent, path) -> list:
        """Le journal d'un partage (15/12) : lu dans le fil de calcul, avec Annuler (vide alors)."""
        from .progress import Cancelled, run
        try:
            return run(parent, tr('Journal des demandes'), MLG.read, path)
        except (Cancelled, OSError):
            return []

    def __init__(self, parent, path: str):
        super().__init__(parent)
        self.setWindowTitle(tr('Journal des demandes traitées'))
        self.path = path
        from ..core import netguard
        self.entries = MLG.read(path) if not netguard.is_remote(path) else self._remote_entries(parent, path)
        lay = QVBoxLayout(self)
        self.where = QLabel()
        self.where.setTextFormat(Qt.TextFormat.PlainText)
        self.where.setWordWrap(True)
        lay.addWidget(self.where)
        self._count()
        self.dropped = None
        self.replay_button = None
        ok, bad = MLG.dropped_counts()
        if ok or bad:                                    # lignes jamais arrivées au journal : dit, avec leur fichier
            self.dropped = QLabel()
            self.dropped.setTextFormat(Qt.TextFormat.PlainText)
            self.dropped.setWordWrap(True)
            self.dropped.setStyleSheet('color: #c0392b')
            lay.addWidget(self.dropped)
            self.replay_button = QPushButton(tr('Inscrire ces demandes au journal'))   # 14/12 : avant, jamais
            self.replay_button.setToolTip(tr('Écrites à la suite du journal montré ici (celui de F10 › BAT), dans '
                                             'leur ordre ; une demande déjà inscrite ne l’est pas deux fois'))
            self.replay_button.clicked.connect(lambda _=False: self.replay())
            lay.addWidget(self.replay_button)
            self._aside(ok, bad)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr('Filtrer : client, référence, objet, technicien…'))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(lambda _t='': self.refill())
        lay.addWidget(self.filter)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([words.label(tr(t)) for _k, t in COLUMNS])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(False)
        lay.addWidget(self.table, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(900, 420)
        self.refill()

    def _count(self) -> None:
        self.where.setText(tr('Fichier partagé : {0} — {1} demande(s)').format(self.path, len(self.entries)))

    def _aside(self, ok: int, bad: int, busy: bool = False) -> None:
        """L'avis des lignes mises de côté et le bouton : `ok` demandes à réinscrire (bouton), `bad` lignes
        illisibles gardées dans le fichier (à reprendre à la main : pas de bouton pour elles), `busy` : le journal a
        refusé."""
        text = [tr('{0} demande(s) de ce poste jamais inscrite(s) (journal changé dans F10 ou disparu, ou plus de {1} '
                   'jours d’attente) : gardées dans {2}').format(ok + bad, MLG.KEEP_DAYS, MLG.dropped_path())]
        if busy and ok:
            text.append(tr('Journal occupé ou hors d’atteinte : réessayer plus tard'))
        if bad:
            text.append(tr('{0} ligne(s) illisible(s) (coupée(s) par une panne ?) : gardée(s) telles quelles dans ce '
                           'fichier, à reprendre à la main').format(bad))
        self.dropped.setText('\n'.join(text))
        self.dropped.setVisible(bool(ok or bad))
        self.replay_button.setVisible(bool(ok))

    def replay(self) -> tuple:
        """Les demandes mises de côté réinscrites au journal montré (`mail_log.replay_dropped`), la table et l'avis
        refaits ; rend (inscrites, en attente, illisibles)."""
        done, left, bad = MLG.replay_dropped(self.path)
        self.entries = MLG.read(self.path)
        self._count()
        if self.dropped is not None:
            self._aside(left, bad, busy=True)
        self.refill()
        return done, left, bad

    def refill(self) -> list:
        """La table refaite d'après le filtre ; rend les demandes montrées (les plus récentes d'abord)."""
        shown = list(reversed(MLG.search(self.entries, self.filter.text())))
        self.table.setRowCount(len(shown))
        for r, e in enumerate(shown):
            for c, (k, _t) in enumerate(COLUMNS):
                v = e.get(k, '')
                text = ', '.join(str(x) for x in v) if isinstance(v, list) else ('' if v in (None, 0) else str(v))
                self.table.setItem(r, c, QTableWidgetItem(text))
        self.table.resizeColumnsToContents()
        return shown


def show_journal(parent, settings, *, exec_dialog: bool = True) -> MailLogDialog:
    """Le journal des demandes traitées (fenêtre) ; `exec_dialog` faux : construite sans être montrée (essais)."""
    dlg = MailLogDialog(parent, MLG.path_for(settings))
    if exec_dialog:
        dlg.exec()
    return dlg
