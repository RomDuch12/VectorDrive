"""Barre de progression et bouton Annuler pour tout calcul.

    from .progress import run, Cancelled
    try:
        res = run(self, tr('Calcul des parcours'), strategies.compute_all, doc, setup)
    except Cancelled:
        return

Le calcul tourne dans un fil de travail (l'interface reste vivante) ; la
fenêtre de progression n'apparaît qu'au-delà de `SHOW_MS` (rien ne
clignote pour un calcul court). Annuler : le calcul s'arrête au prochain
point de contrôle (`core.progress.step` / `check`) et `run` lève
`Cancelled` aussitôt ; un calcul sans point de contrôle finit en arrière-
plan, son résultat est jeté. Le calcul ne doit pas toucher à l'interface
ni au dessin affiché : il rend un résultat, appliqué ensuite par l'appelant.
"""
from __future__ import annotations

import contextlib
import contextvars
import threading
import time

from PySide6.QtCore import QAbstractEventDispatcher, QEvent, QEventLoop, QObject, Qt, QTimer
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QApplication, QProgressDialog

from ..core import progress as P
from ..core.progress import Cancelled  # noqa: F401  (réexporté pour les appelants)
from ..i18n import tr

SHOW_MS = 350
#: réglage F10 › Performances : pendant un calcul, le processus passe en priorité basse (Windows)
LOW_PRIORITY = False
_LOW_DEPTH = 0                  # calculs imbriqués : la priorité revient à la fin du dernier
#: calculs suivis (`run`) en cours, imbriqués compris : un minuteur qui en lancerait un autre attend (`busy`)
RUNNING = 0


#: pendant un calcul suivi, le GIL passe du fil de calcul au fil de l'interface au bout de 0,5 ms au plus (5 ms
#: d'office, que Windows arrondit à son pas de 15,6 ms) : l'interface le reprend à chaque appel de Qt et à chaque
#: évènement, elle n'attend plus le calcul à chaque fois (15/12 : une lecture de STEP dans un fil de travail gelait
#: l'interface 0,5 à 1,5 s par à-coups ; 0,1 à 0,2 s ainsi, durée du calcul inchangée)
SWITCH_S = 0.0005
_SWITCH: list = []                  # l'intervalle d'avant, le temps des calculs suivis (imbriqués compris)


def _fast_switch(on: bool) -> None:
    """Intervalle de bascule du GIL court (`SWITCH_S`) pendant les calculs suivis, rendu après le dernier. Seul point
    d'entrée de ce réglage : `_fast_switch(True)` / `_fast_switch(False)` vont par paires (pile `_SWITCH`), un autre
    calcul en fond qui veut l'interface vive l'appelle de même plutôt que `sys.setswitchinterval`."""
    import sys
    if on:
        _SWITCH.append(sys.getswitchinterval())
        sys.setswitchinterval(min(_SWITCH[0], SWITCH_S))
    elif _SWITCH:
        old = _SWITCH.pop()
        if not _SWITCH:
            sys.setswitchinterval(old)


def leaving() -> None:
    """La boucle de l'application est finie : bascule courte jusqu'à la fin du processus, jamais rendue. Qt y détruit
    ses milliers d'objets en reprenant le GIL à chacun ; un calcul abandonné (Annuler) encore en cours le lui cédait
    au bout de 15 ms chaque fois, et VectorDrive restait en mémoire, sans fenêtre, jusqu'à des minutes (27/12)."""
    _fast_switch(True)


@contextlib.contextmanager
def responsive():
    """Dans un fil de fond qui n'est pas un calcul suivi (récupération automatique, session) : `with responsive():`
    autour du travail — l'interface reprend le GIL aussi vite que pendant `run` (même `_fast_switch`, 15/12)."""
    _fast_switch(True)
    try:
        yield
    finally:
        _fast_switch(False)


def busy() -> bool:
    """Un calcul suivi (`run`) est-il en cours ? Sa boucle d'attente laisse passer les minuteurs : qui lancerait un
    autre calcul (vérification d'office…) attend sa fin plutôt que de l'imbriquer."""
    return RUNNING > 0


def _set_low_priority(on: bool) -> None:
    """Priorité du processus : basse pendant les calculs longs (Windows), normale ensuite."""
    global _LOW_DEPTH
    import sys
    if sys.platform != 'win32':
        return
    _LOW_DEPTH += 1 if on else -1
    if (on and _LOW_DEPTH != 1) or (not on and _LOW_DEPTH != 0):
        return
    try:
        k = _kernel32()
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000 if on else 0x20)     # BELOW_NORMAL / NORMAL
    except (AttributeError, OSError):
        pass


def _kernel32():
    """kernel32 avec les types des fonctions de priorité (poignée 64 bits)."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.SetPriorityClass.restype = wintypes.BOOL
    k.GetPriorityClass.argtypes = [wintypes.HANDLE]
    k.GetPriorityClass.restype = wintypes.DWORD
    return k
#: essais : la fenêtre n'est jamais montrée, l'annulation se simule
AUTO_CANCEL_AFTER_MS: float | None = None
#: fenêtres de progression ouvertes (calculs imbriqués : chacune reste cliquable)
_DIALOGS: list = []


_INPUT = {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick,
          QEvent.Type.MouseMove, QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.Wheel,
          QEvent.Type.ShortcutOverride, QEvent.Type.Shortcut, QEvent.Type.Drop, QEvent.Type.DragEnter}


#: la fenêtre qui montre elle-même l'avancement (`ui.write_window`, 22/12), la dernière ouverte à la fin : pas de
#: fenêtre de progression ; `begin(title, task)`, `progress(task, ms)`, `end(task)`, et `lets(obj, ev)` — vrai : cet
#: événement passe pendant le calcul (son bouton Annuler)
HOSTS: list = []

#: pendant un outil de l'assistant (`agent.windows.NoWindow.keep`, 19/12) : `KEEP[-1](obj, ev)` rend vrai s'il garde
#: l'événement pour le rendre après (l'utilisateur tape dans sa fenêtre pendant un calcul qui n'est pas le sien), faux
#: s'il doit passer, None s'il n'a pas d'avis
KEEP: list = []


class _InputGuard(QObject):
    """Pendant un calcul, le dessin ne doit pas changer : clics, touches et
    molette sont ignorés, sauf dans la fenêtre de progression (Annuler)."""

    def eventFilter(self, obj, ev) -> bool:
        if ev.type() not in _INPUT:
            return False
        if HOSTS and HOSTS[-1].lets(obj, ev):
            return False
        kept = KEEP[-1](obj, ev) if KEEP else None
        return not self.inside(obj) if kept is None else kept

    def inside(self, obj) -> bool:
        """obj appartient à la fenêtre de progression (widget ou fenêtre
        native : les clics passent d'abord par la QWindow du dialogue)."""
        if isinstance(obj, QWindow):
            return any(obj is d.windowHandle() for d in _DIALOGS)
        w = obj
        while w is not None:
            if any(w is d for d in _DIALOGS):
                return True
            w = w.parent()
        return False


class _Turn:
    """Pendant un calcul suivi, chacun son tour : tant que la boucle d'événements a quelque chose à faire (mise en page,
    listes, avancement à montrer), le calcul attend à son prochain `check` ; elle s'endort, il repart. Sinon chacun des
    milliers d'événements d'une fenêtre qui se refait attendait le verrou de Python, 0,5 à 5 ms à chaque fois : 3 à 6 s
    sans réponse à la fin d'un gros calcul (30/12)."""

    def __init__(self):
        self.held = None                             # la peinture (`P.painting`) en cours, None : le calcul a la main
        self.loop = None

    def busy(self) -> None:
        if self.held is None:
            self.held = P.painting()
            self.held.__enter__()

    def idle(self) -> None:
        held, self.held = self.held, None
        if held is not None:
            held.__exit__(None, None, None)

    def follow(self) -> None:
        self.loop = QAbstractEventDispatcher.instance()
        if self.loop is None:
            self.idle()
            return
        self.loop.awake.connect(self.busy)
        self.loop.aboutToBlock.connect(self.idle)

    def end(self) -> None:
        loop, self.loop = self.loop, None
        if loop is not None:
            loop.awake.disconnect(self.busy)
            loop.aboutToBlock.disconnect(self.idle)
        self.idle()


def run(parent, title: str, fn, *args, **kwargs):
    """Exécute fn(*args, **kwargs) avec avancement et Annuler ; rend son
    résultat, lève `Cancelled` si l'utilisateur annule, ou l'exception du
    calcul."""
    global RUNNING
    task = P.Task(title)
    box: dict = {}
    ctx = contextvars.copy_context()

    def work():
        token = P.attach(task)
        try:
            box['result'] = fn(*args, **kwargs)
        except BaseException as ex:                  # transmis au fil de l'interface
            box['error'] = ex
        finally:
            P.detach(token)
            box['done'] = True

    th = threading.Thread(target=lambda: ctx.run(work), name=f'vd-calcul-{title}', daemon=True)
    app = QApplication.instance()
    cursor = app is not None
    guard = _InputGuard()
    if cursor:
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        app.installEventFilter(guard)
    low = LOW_PRIORITY
    if low:
        _set_low_priority(True)
    _fast_switch(True)                               # avant le départ du calcul : dès son premier instant
    turn = _Turn()
    try:
        th.start()
    except BaseException:                            # le fil ne part pas : l'intervalle est rendu
        turn.end()
        _fast_switch(False)
        raise
    dlg = None
    host = HOSTS[-1] if HOSTS else None
    if host is not None:
        host.begin(title, task)
    loop = QEventLoop()
    t0 = time.monotonic()
    timer = QTimer()
    timer.setInterval(40)

    def tick():
        nonlocal dlg
        if box.get('done') or task.cancelled.is_set():
            loop.quit()
            return
        ms = (time.monotonic() - t0) * 1000
        if AUTO_CANCEL_AFTER_MS is not None and ms >= AUTO_CANCEL_AFTER_MS:
            task.cancel()
            loop.quit()
            return
        if host is not None:                         # l'avancement dans sa fenêtre
            host.progress(task, ms)
            return
        if dlg is None and ms >= SHOW_MS and AUTO_CANCEL_AFTER_MS is None:
            dlg = QProgressDialog(title, tr('Annuler'), 0, 1000, parent)
            dlg.setWindowTitle(tr('Calcul en cours'))
            dlg.setWindowModality(Qt.WindowModality.WindowModal)
            dlg.setMinimumDuration(0)
            dlg.setAutoClose(False)
            dlg.setAutoReset(False)
            dlg.canceled.connect(task.cancel)
            _DIALOGS.append(dlg)
            dlg.show()
        if dlg is not None:
            if task.fraction < 0:
                dlg.setRange(0, 0)
            else:
                dlg.setRange(0, 1000)
                dlg.setValue(int(task.fraction * 1000))
            secs = int(ms / 1000)
            dlg.setLabelText(title + (f'\n{task.text}' if task.text else '') + (f'\n{secs} s' if secs >= 2 else ''))

    timer.timeout.connect(tick)
    timer.start()
    RUNNING += 1
    try:
        turn.follow()
        if not box.get('done'):
            loop.exec()
    finally:
        RUNNING -= 1
        turn.end()
        _fast_switch(False)
        timer.stop()
        if host is not None:
            host.end(task)
        if dlg is not None:
            _DIALOGS.remove(dlg)
            dlg.close()
            dlg.deleteLater()
        if cursor:
            app.removeEventFilter(guard)
            QApplication.restoreOverrideCursor()
        if low:
            _set_low_priority(False)
    if task.cancelled.is_set() and not box.get('done'):
        raise Cancelled()
    if 'error' in box:
        raise box['error']
    return box.get('result')
