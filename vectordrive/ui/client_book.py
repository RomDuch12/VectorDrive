"""La liste du carnet de clients et sa barre de recherche (demande du 15/12 : « Carnet client : barre recherche +
favoris ») : les favoris en tête, marqués d'une étoile qui se clique ; la recherche tolérante est celle du carnet
(`io.clients.search`)."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractItemView, QLineEdit, QListWidget, QListWidgetItem

from ..i18n import tr

#: le nom du client d'une ligne ('' : la ligne « choisir »), et s'il est favori
ROLE_NAME, ROLE_STAR = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1
#: côté de l'étoile (px), et lignes montrées d'office
STAR, ROWS = 16, 5
#: délai (ms) entre la dernière touche et la recherche
TYPING = 150
#: les écritures du carnet suivies par une fenêtre, pas encore finies
_PENDING: list = []


def follow(job, owner, said, then=None) -> bool | None:
    """L'écriture `job` du carnet (`io.clients.enqueue`) attendue un instant (`clients.WAIT`), puis suivie sans figer
    `owner`, la fenêtre qui l'a demandée : `said(texte)` dit qu'elle est en cours, puis ce qui l'a empêchée ('' : elle
    est faite) ; `then(valeur)` une fois faite. Rend vrai : faite ; faux : refusée ; None : en cours. Fenêtre fermée
    entre-temps : un refus se dit dans la barre d'état de la fenêtre principale."""
    from concurrent.futures import wait
    from shiboken6 import isValid
    from ..io.clients import WAIT
    _PENDING[:] = [j for j in _PENDING if not j.done()]
    wait([job], 0 if _PENDING else WAIT)                 # (une autre déjà en cours : pas d'attente de plus)
    host, over = owner.parent(), []

    def end() -> bool:
        ex = job.exception()
        text = tr('Carnet de clients : {0}').format(ex) if ex is not None else ''
        if isValid(owner) and not over:
            said(text)
            if ex is None and then is not None:
                then(job.result())
        elif text and host is not None and isValid(host) and hasattr(host, 'statusBar'):
            host.statusBar().showMessage(text, 20000)
        return ex is None
    if job.done():
        return end()
    _PENDING.append(job)
    said(tr('Carnet de clients : enregistrement en cours, il est occupé ou le partage est lent…'))
    owner.finished.connect(lambda _r: over.append(True))
    timer = QTimer(host if host is not None else owner)
    timer.setInterval(100)

    def look() -> None:
        if job.done():
            timer.stop()
            timer.deleteLater()
            end()
    timer.timeout.connect(look)
    timer.start()
    return None


def star_icon(on: bool) -> QIcon:
    """L'étoile d'un client : pleine et dorée s'il est favori, vide sinon (couleurs du thème)."""
    from .theme import current
    t = current()
    pm = QPixmap(STAR * 2, STAR * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    gold = QColor('#f2c037' if t.dark else '#d99a00')
    p.setPen(QPen(gold if on else QColor(str(t.colors.get('disabled') or '#8a919c').split(';')[0]), 2))
    p.setBrush(QBrush(gold) if on else Qt.BrushStyle.NoBrush)
    r = STAR - 2
    p.drawPolygon(QPolygonF([QPointF(STAR + (r if i % 2 == 0 else r * 0.42) * math.sin(math.pi * i / 5),
                                     STAR + 1 - (r if i % 2 == 0 else r * 0.42) * math.cos(math.pi * i / 5))
                             for i in range(10)]))
    p.end()
    pic = QIcon(pm)
    pic.addPixmap(pm, QIcon.Mode.Selected)               # (la ligne choisie ne la teinte pas)
    return pic


class ClientList(QListWidget):
    """Les clients du carnet, un par ligne. La ligne 0 (« choisir un client ») ne désigne personne. `findData`,
    `itemData`, `currentData`, `setCurrentIndex` et `addClient` : ceux de la liste déroulante qu'elle remplace."""

    #: un client choisi (clic, Entrée) : sa ligne ; son étoile cliquée : son nom, et s'il devient favori
    chosen = Signal(int)
    starred = Signal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setIconSize(QSize(STAR, STAR))
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setMinimumHeight(64)
        self._star_press = False

    def sizeHint(self) -> QSize:                          # noqa: N802 (API Qt)
        row = max(self.fontMetrics().height(), STAR) + 4
        return QSize(160, ROWS * row + 2 * self.frameWidth() + 2)

    def fill(self, clients: list, first: str, select: str = '') -> None:
        """Les clients `clients` (déjà triés), après la ligne `first` ; `select` : celui qui reste choisi."""
        self.clear()
        self.addClient(first, '', None)
        on, off = star_icon(True), star_icon(False)
        for c in clients:
            star = bool(c.get('favori'))
            self.addClient(str(c['nom']), str(c['nom']), star, on if star else off)
        self.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        self.item(0).setHidden(bool(clients))            # elle ne sert qu'à dire pourquoi il n'y a personne
        self.setCurrentIndex(max(0, self.findData(select)) if select else 0)

    def addClient(self, text: str, name: str, star: bool | None, pic: QIcon | None = None) -> None:      # noqa: N802
        it = QListWidgetItem(text)
        it.setData(ROLE_NAME, name)
        it.setData(ROLE_STAR, star)
        if pic is not None:
            it.setIcon(pic)
            it.setToolTip(tr('{0} — l’étoile : favori ou non').format(name))
        self.addItem(it)

    def findData(self, name) -> int:                      # noqa: N802 (comme une liste déroulante)
        return next((k for k in range(self.count()) if self.item(k).data(ROLE_NAME) == name), -1)

    def row_of(self, name) -> int:
        """La ligne du client `name`, sans tenir compte de la casse ; -1 : pas montré."""
        key = str(name or '').strip().lower()
        return next((k for k in range(1, self.count()) if key and str(self.itemData(k)).strip().lower() == key), -1)

    def itemData(self, k: int):                           # noqa: N802
        it = self.item(k)
        return it.data(ROLE_NAME) if it is not None else None

    def currentData(self):                                # noqa: N802
        return self.itemData(self.currentRow())

    def setCurrentIndex(self, k) -> None:                 # noqa: N802
        if not isinstance(k, int):
            super().setCurrentIndex(k)
            return
        self.setCurrentRow(k)
        if k > 0:
            self.scrollToItem(self.item(k))

    def is_star(self, k: int) -> bool:
        it = self.item(k)
        return bool(it is not None and it.data(ROLE_STAR))

    def _on_star(self, pos) -> QListWidgetItem | None:
        """Le client dont l'étoile est sous la souris."""
        it = self.itemAt(pos)
        if it is None or not it.data(ROLE_NAME):
            return None
        return it if pos.x() <= self.visualItemRect(it).left() + STAR + 5 else None

    def mousePressEvent(self, ev) -> None:                # noqa: N802 (API Qt)
        it = self._on_star(ev.position().toPoint()) if ev.button() == Qt.MouseButton.LeftButton else None
        self._star_press = it is not None
        if it is None:
            super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:              # noqa: N802
        pos = ev.position().toPoint()
        if self._star_press:                             # l'étoile : favori ou non, le client n'est pas choisi
            self._star_press = False
            it = self._on_star(pos)
            if it is not None:
                self.starred.emit(it.data(ROLE_NAME), not it.data(ROLE_STAR))
            return
        super().mouseReleaseEvent(ev)
        it = self.itemAt(pos)
        if ev.button() == Qt.MouseButton.LeftButton and it is not None and it.data(ROLE_NAME):
            self.chosen.emit(self.row(it))

    def mouseDoubleClickEvent(self, ev) -> None:          # noqa: N802
        ev.accept()                                      # (déjà choisi au premier clic)

    def keyPressEvent(self, ev) -> None:                  # noqa: N802
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):      # choisit, sans valider la fenêtre
            if self.currentData():
                self.chosen.emit(self.currentRow())
            ev.accept()
            return
        super().keyPressEvent(ev)


class ClientSearch(QLineEdit):
    """La barre de recherche du carnet (`asked` : la recherche a changé, un instant après la dernière touche) : Entrée
    choisit le premier client trouvé, flèche bas passe à la liste, Échap
    efface la recherche (vide : ferme la fenêtre, comme ailleurs)."""

    asked = Signal()

    def __init__(self, book: ClientList, parent=None):
        super().__init__(parent)
        self.book = book
        self._late = QTimer(self)
        self._late.setSingleShot(True)
        self._late.setInterval(TYPING)
        self._late.timeout.connect(self.asked)
        self.textChanged.connect(lambda _t: self._late.start())
        self.setClearButtonEnabled(True)
        self.setPlaceholderText(tr('Chercher un client (nom, référence…)'))
        self.setToolTip(tr('Accents et majuscules sans importance ; plusieurs mots, ou leur début, dans n’importe quel '
                           'ordre : nom, référence gardée, coordonnées. Entrée choisit le premier trouvé'))

    def flush(self) -> None:
        """La recherche tapée, faite tout de suite."""
        if self._late.isActive():
            self._late.stop()
            self.asked.emit()

    def forget(self) -> None:
        """Vidée sans rien demander."""
        self.clear()
        self._late.stop()

    def keyPressEvent(self, ev) -> None:                  # noqa: N802 (API Qt)
        k = ev.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down):
            self.flush()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.text().strip() and self.book.count() > 1:
                self.book.setCurrentIndex(1)
                self.book.chosen.emit(1)
            ev.accept()                                  # (jamais le bouton d'office de la fenêtre)
        elif k == Qt.Key.Key_Escape and self.text():
            self.clear()
            self.flush()
            ev.accept()
        elif k == Qt.Key.Key_Down and self.book.count() > 1:
            self.book.setFocus()
            self.book.setCurrentIndex(max(1, self.book.currentRow()))
            ev.accept()
        else:
            super().keyPressEvent(ev)
