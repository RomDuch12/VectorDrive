"""L'aperçu d'une pièce jointe à côté du mail (15/12 : « Outils pour faciliter la vue d'ensemble ») : image, page d'un
PDF ou d'un .ai, dessin (ses contours, ses dimensions), texte ; zoom à la molette, déplacement à la souris, adapter.

Sûreté — la pièce vient d'un message non fiable :

* rien n'est confié à un autre logiciel ; seules les pièces retenues par `io.mail_request` (extension permise, signature
  contrôlée) sont montrées ;
* le calcul (`ui.mail_render`) se fait dans un processus à part, aux temps et mémoire bornés (`core.guarded_process`),
  arrêté par « Annuler », le choix d'une autre pièce ou la fermeture de la fenêtre ; délai dépassé : dit, et refait sur
  demande ; une pièce lourde (`HEAVY`) attend qu'on demande son aperçu.
"""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QPalette, QPixmap
from PySide6.QtWidgets import (QFrame, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout,
                               QWidget)

from ..core import progress as P
from ..core.guarded_process import Guarded, Lost, NotStarted, Stopped, TooLong
from ..i18n import tr
from .mail_render import TEXTS, Preview, _ext, has_preview, received, text_of

HEAVY = 8 * 1024 * 1024                                  # au-delà, l'aperçu n'est fait que sur demande
LIMIT_S = 20.0                                           # temps d'un aperçu (s) : au-delà, il est abandonné…
LONG_S = 180.0                                           # … et celui d'un aperçu redemandé
KEPT = 6                                                 # aperçus gardés
WORK = 'vectordrive.ui.mail_render:work'


class _Relay(QObject):
    """Le résultat du fil de travail, rendu dans le fil de l'interface."""
    done = Signal(object, object, bool)                  # (demande, Preview ou None : annulé, à redemander)


#: (relais, ses fils) : un relais vit au moins autant que ses fils, même la fenêtre fermée avant eux
_RELAYS: list = []


def _work(relay, guard, job, data, task, limit) -> None:
    """Le fil de travail : l'aperçu demandé au processus, attendu."""
    again = False
    try:
        if _ext(job[0]) in TEXTS:
            got = Preview(text=text_of(data), info=tr('Texte'))
        else:
            got = received(*guard.call(job[0], data, job[1], limit, task.cancelled.is_set))
    except Stopped:
        got = None
    except TooLong:
        got, again = Preview(error=tr('Aperçu abandonné : trop long (plus de {0} s)').format(round(limit))), True
    except NotStarted:
        got, again = Preview(error=tr('Aperçu indisponible : son calcul à part n’a pas pu être lancé')), True
    except Lost:
        got = Preview(error=tr('Aperçu impossible : pièce abîmée, ou trop lourde pour un aperçu'))
    except Exception as ex:                              # noqa: BLE001 — dit, jamais une exception
        got = Preview(error=tr('Illisible : {0}').format(str(ex)[:200] or type(ex).__name__))
    try:
        relay.done.emit(job, None if task.cancelled.is_set() else got, again)
    except RuntimeError:                                 # l'application se ferme
        pass


# --- la vue -------------------------------------------------------------------------------------------------------
class ImageView(QGraphicsView):
    """Une image : molette = zoom sous le pointeur, glisser = déplacer, double clic = adapter."""

    zoomed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene().addItem(self.item)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundRole(QPalette.ColorRole.Dark)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMinimumSize(60, 40)
        self.fitted = True

    def set_image(self, img: QImage) -> None:
        self.item.setPixmap(QPixmap.fromImage(img))
        self.scene().setSceneRect(self.item.boundingRect())
        self.fit()

    def scale_now(self) -> float:
        return self.transform().m11()

    def fit(self) -> None:
        """Toute l'image dans la vue."""
        self.fitted = True
        if not self.item.pixmap().isNull():
            self.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio)
        self.zoomed.emit()

    def zoom(self, factor: float) -> None:
        new = self.scale_now() * factor
        if 0.02 <= new <= 40:
            self.fitted = False
            self.scale(factor, factor)
            self.zoomed.emit()

    def wheelEvent(self, ev) -> None:                    # noqa: N802 (API Qt)
        if ev.angleDelta().y() and not self.item.pixmap().isNull():
            self.zoom(1.2 ** (ev.angleDelta().y() / 120))
        ev.accept()

    def mouseDoubleClickEvent(self, ev) -> None:         # noqa: N802
        self.fit()

    def resizeEvent(self, ev) -> None:                   # noqa: N802
        super().resizeEvent(ev)
        if self.fitted:
            self.fit()


class PreviewPane(QWidget):
    """L'aperçu et ses boutons. `sized` : les dimensions du dessin montré (mm), () sans dessin ; `take` : « Prendre ces
    dimensions » ; `step` : pièce précédente (-1) ou suivante (+1) demandée."""

    sized = Signal(object)
    take = Signal(float, float)
    step = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._relay = _Relay()                           # sans parent : le fil peut finir après la fenêtre
        self._relay.done.connect(self._ready)
        self._job = None                                 # (nom, page) montrée ou attendue
        self._task = None
        self._data = b''
        self._threads: list = []
        self._guard = Guarded(WORK)
        _RELAYS[:] = [(r, ts) for r, ts in _RELAYS if any(t.is_alive() for t in ts)] + [(self._relay, self._threads)]
        self._kept: dict = {}
        self.shown: Preview | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.prev = self._button('◀', tr('Pièce jointe précédente'), lambda: self.step.emit(-1))
        self.next = self._button('▶', tr('Pièce jointe suivante'), lambda: self.step.emit(1))
        self.name = QLabel()
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.prev)
        row.addWidget(self.next)
        row.addWidget(self.name, 1)
        self.page_prev = self._button('‹', tr('Page précédente'), lambda: self._page(-1))
        self.page = QLabel()
        self.page_next = self._button('›', tr('Page suivante'), lambda: self._page(1))
        self.less = self._button('−', tr('Zoom arrière (molette)'), lambda: self.view.zoom(1 / 1.25))
        self.percent = QLabel()
        self.percent.setMinimumWidth(40)
        self.percent.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.more = self._button('+', tr('Zoom avant (molette)'), lambda: self.view.zoom(1.25))
        self.fit = QToolButton()
        self.fit.setText(tr('Adapter'))
        self.fit.setToolTip(tr('Toute la pièce dans la vue (double clic sur l’image)'))
        self.fit.setAutoRaise(True)
        self.fit.clicked.connect(lambda _=False: self.view.fit())
        for w in (self.page_prev, self.page, self.page_next, self.less, self.percent, self.more, self.fit):
            row.addWidget(w)
        lay.addLayout(row)
        self.stack = QStackedWidget()
        self.view = ImageView()
        self.view.zoomed.connect(lambda: self.percent.setText(f'{round(self.view.scale_now() * 100)} %'))
        self.text = QPlainTextEdit()                     # du texte brut, jamais du HTML
        self.text.setReadOnly(True)
        box = QWidget()
        col = QVBoxLayout(box)
        col.addStretch(1)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        col.addWidget(self.message)
        self.force = QPushButton(tr('Montrer l’aperçu'))
        self.force.setAutoDefault(False)
        self.force.clicked.connect(lambda _=False: self._start(LONG_S))
        col.addWidget(self.force, 0, Qt.AlignmentFlag.AlignCenter)
        self.halt = QPushButton(tr('Annuler'))
        self.halt.setAutoDefault(False)
        self.halt.clicked.connect(lambda _=False: self.cancel())
        col.addWidget(self.halt, 0, Qt.AlignmentFlag.AlignCenter)
        col.addStretch(1)
        for w in (self.view, self.text, box):
            self.stack.addWidget(w)
        lay.addWidget(self.stack, 1)
        row = QHBoxLayout()
        self.info = QLabel()
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        self.info.setWordWrap(True)
        row.addWidget(self.info, 1)
        self.use = QPushButton(tr('Prendre ces dimensions'))
        self.use.setToolTip(tr('Largeur et hauteur du dessin mises dans les dimensions de l’article'))
        self.use.setAutoDefault(False)
        self.use.clicked.connect(lambda _=False: self.shown and self.shown.size and self.take.emit(*self.shown.size))
        row.addWidget(self.use)
        lay.addLayout(row)
        self.clear()

    @staticmethod
    def _button(text, tip, slot) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.clicked.connect(lambda _=False: slot())
        return b

    # --- pièce montrée
    def clear(self, text: str = '') -> None:
        """Rien à montrer ; `text` : pourquoi."""
        self._cancel()
        self._job, self._data = None, b''
        self.name.setText('')
        self._say(text or tr('Choisir une pièce jointe pour la voir ici'))

    def show_piece(self, name: str, data: bytes, reason: str = '') -> None:
        """La pièce `name` montrée (calculée à part) ; `reason` : refusée par le lecteur du message, dit."""
        self._cancel()
        self._job, self._data = (name, 0), data
        self.name.setText(name)
        self.name.setToolTip(name)
        if reason or not data or not has_preview(name):
            self._say(reason or tr('Pas d’aperçu pour ce type de fichier'))
        elif len(data) > HEAVY and self._job not in self._kept:
            self._say(tr('Pièce lourde ({0} Mo)').format(round(len(data) / 1048576)), ask=True)
        else:
            self._start()

    def _page(self, d: int) -> None:
        if self.shown is not None and self._job is not None and 0 <= self.shown.page + d < self.shown.pages:
            self._cancel()
            self._job = (self._job[0], self.shown.page + d)
            self._start()

    def _start(self, limit: float = 0.0) -> None:
        if self._job is None:
            return
        if self._job in self._kept:
            self._show(self._kept[self._job])
            return
        self._say(tr('Aperçu en cours…'), busy=True)
        self._task = P.Task('aperçu')
        self._threads[:] = [t for t in self._threads if t.is_alive()]      # (la liste de `_RELAYS`)
        t = threading.Thread(target=_work, args=(self._relay, self._guard, self._job, self._data, self._task,
                                                 limit or LIMIT_S), daemon=True, name='vd-apercu-mail')
        self._threads.append(t)
        t.start()

    def _cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()                          # vu par le fil de travail, qui arrête le processus
            self._task = None

    def cancel(self) -> None:
        """« Annuler » : le calcul arrêté ; l'aperçu se redemande."""
        self._cancel()
        self._say(tr('Aperçu annulé'), ask=True)

    def stop(self) -> None:
        """La fenêtre se ferme : le processus est arrêté, son dossier effacé."""
        self._cancel()
        self._job = None
        self._guard.closed = True                        # plus rien ne s'y lance
        if not self._threads:
            return
        t = threading.Thread(target=self._guard.close, daemon=True, name='vd-apercu-fin')
        self._threads.append(t)
        t.start()

    def wait(self, ms: int = 5000) -> bool:
        """Attend l'aperçu demandé (essais, captures) ; vrai s'il est arrivé."""
        from PySide6.QtWidgets import QApplication
        end = time.monotonic() + ms / 1000
        while self._task is not None and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.005)
        return self._task is None

    def _ready(self, job, got, again: bool = False) -> None:
        if job != self._job or got is None:              # une autre pièce a été choisie entre-temps
            return
        self._task = None
        if again:
            self._say(got.error, ask=True)
            return
        self._kept[job] = got
        while len(self._kept) > KEPT:
            self._kept.pop(next(iter(self._kept)))
        self._show(got)

    # --- affichage
    def _say(self, text: str, ask: bool = False, busy: bool = False) -> None:
        self.shown = None
        self.message.setText(text)
        self.force.setVisible(ask)
        self.halt.setVisible(busy)
        self.stack.setCurrentIndex(2)
        self._tools(None)

    def _show(self, got: Preview) -> None:
        if got.error or (got.image is None and not got.text):
            self._say(got.error or tr('Fichier vide'))
            return
        self.shown = got
        if got.image is not None:
            self.stack.setCurrentIndex(0)
            self.view.set_image(got.image)
        else:
            self.text.setPlainText(got.text)
            self.stack.setCurrentIndex(1)
        self._tools(got)

    def _tools(self, got) -> None:
        pages = got.pages if got is not None else 0
        for w in (self.page_prev, self.page, self.page_next):
            w.setVisible(pages > 1)
        if pages > 1:
            self.page.setText(f'{got.page + 1} / {pages}')
            self.page_prev.setEnabled(got.page > 0)
            self.page_next.setEnabled(got.page < pages - 1)
        for w in (self.less, self.percent, self.more, self.fit):
            w.setVisible(got is not None and got.image is not None)
        self.info.setText(got.info if got is not None else '')
        self.use.setVisible(got is not None and bool(got.size))
        self.sized.emit(got.size if got is not None else ())

    def set_note(self, text: str) -> None:
        """Une remarque à la suite de la ligne d'informations (dessin et dimensions demandées)."""
        base = self.shown.info if self.shown is not None else ''
        self.info.setText(base + (' — ' + text if base and text else ''))
