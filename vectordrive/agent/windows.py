"""Les fenêtres et l'assistant (demande du 19/12 : « Assistant IA : ne doit pas être bloqué par des fenetres ou popup
comme c'est le cas avec BaT ouvert dans d'autres onglets »).

Deux côtés :
- les fenêtres de l'UTILISATEUR (`check`) : celle d'un autre onglet (BAT, devis, options…) n'arrête plus l'assistant,
  qui passe dans le sien le temps d'un outil (`MainWindow.agent_visit`) ; sur son propre dessin, elle ne retient que les
  outils qui le changent (lire reste permis), et le refus dit quelle fenêtre. Un calcul suivi en cours, un glisser, un
  menu ouvert : l'outil attend, il s'exécuterait au milieu de la commande ;
- les fenêtres ouvertes par une commande de l'ASSISTANT (`no_window`) : aucune ne l'attend. Une fenêtre de réglages est
  lue, puis remplie avec les valeurs qu'il donne et validée (`agent.forms`, 23/12). Toute autre fenêtre modale, un menu
  est refermé aussitôt SANS réponse — Annuler, Échap, Non : jamais Oui, jamais OK à une question — et ce qu'elle
  demandait lui est dit (`NoWindow.asked`) : une confirmation qui protège des données reste à l'utilisateur. Une boîte
  modale qui n'a qu'un bouton est acquittée, son texte rendu avec le résultat (`NoWindow.notes`). Un avis NON modal (« à
  vérifier avant de lancer la machine », îles gardées, chutes à risque) n'est jamais fermé : il reste à l'utilisateur,
  montré l'outil fini, et son texte est dit aussi à l'assistant. Une question de l'APPLICATION (mise à jour, fichier
  ouvert d'un double clic) n'est jamais répondue non plus : elle attend la fin de l'outil, ou l'utilisateur y répond.

Rien de ce que l'utilisateur tape ou clique pendant un outil n'est perdu : gardé (`NoWindow.keep`), puis rendu dans
l'ordre une fois son dessin revenu (`_give`).
"""
from __future__ import annotations

import collections
import html
import math
import re
import sys
from time import monotonic

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QThread, QTimer

from .protocol import ToolError

#: les fenêtres qui ne touchent pas au dessin affiché : elles ne retiennent rien, même sur le dessin de l'assistant
NEUTRAL = frozenset(('OptionsDialog', 'NewsDialog', 'ThemeEditor', 'FileBrowser'))
#: des fenêtres non modales qui restent à l'écran pour s'en servir à la souris : l'assistant n'en laisse pas
TOOL_WINDOWS = frozenset(('SelectionModesDialog', 'SelectionFilterDialog', 'LibraryWindow', 'CharMapDialog'))
#: les outils qui changent autre chose que le dessin : une fenêtre ouverte dessus ne les retient pas
NOT_THE_DRAWING = frozenset(('memory_write', 'save_script', 'save_copy'))
#: les outils qui peuvent calculer longtemps : ils attendent une pause dans la frappe de l'utilisateur
COMPUTES = frozenset(('run_command', 'run_script', 'boolean', 'smooth_curve', 'punch', 'save_copy', 'shape_search',
                      'cam_set_machine', 'cam_add_operation', 'cam_edit_operation', 'cam_remove_operation',
                      'cam_move_operation', 'cam_compute', 'cam_program', 'cam_write_program', 'step_family',
                      'step_generate', 'step_from_drawing', 'step_build', 'step_check'))
#: sans touche ni clic depuis autant de secondes, l'utilisateur ne tape plus
TYPING_S = 3.0
MAX_SAID = 400
#: une commande remplit au plus tant de fenêtres à la suite, attend tant de secondes l'aperçu d'une fenêtre remplie
MAX_FORMS = 3
SETTLE_S = 5.0
MAX_LEFT = 2000                  # un avis laissé à l'utilisateur : son texte entier ou presque


class Busy(ToolError):
    """Pas maintenant : `wait` dit ce qu'on attend ('calcul', 'geste', 'fenetre', 'saisie') et donc combien de temps."""

    def __init__(self, text: str, wait: str):
        super().__init__(text)
        self.wait = wait


def waiting(ex) -> str:
    """Ce qu'attend ce refus ('' : rien, l'outil ne passera pas mieux plus tard)."""
    kind = getattr(ex, 'wait', '')
    if kind:
        return kind
    text = str(ex)
    if 'did not answer in time' in text:                 # l'interface prise par un long travail sans avancement
        return 'calcul'
    return 'geste' if 'try again in a moment' in text else ''


def in_front() -> bool:
    """VectorDrive est l'application au premier plan (Windows ; ailleurs : on le suppose)."""
    from PySide6.QtGui import QGuiApplication
    if sys.platform != 'win32' or QGuiApplication.platformName() != 'windows':
        return True
    import ctypes
    import os
    from ctypes import wintypes
    pid, user32 = wintypes.DWORD(0), ctypes.WinDLL('user32')
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value == os.getpid()


def idle_s() -> float:
    """Secondes depuis la dernière touche ou le dernier mouvement de souris dans VectorDrive ; inconnu, ou
    l'utilisateur dans une autre application : l'infini (rien n'est attendu ; ce qu'il tape est gardé de toute
    façon)."""
    from PySide6.QtGui import QGuiApplication
    if sys.platform != 'win32' or QGuiApplication.platformName() != 'windows' or not in_front():
        return math.inf
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]
    info = Info(ctypes.sizeof(Info), 0)
    if not ctypes.WinDLL('user32').GetLastInputInfo(ctypes.byref(info)):
        return math.inf
    now = ctypes.WinDLL('kernel32').GetTickCount() & 0xFFFFFFFF
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000


def plain(text, most: int = MAX_SAID) -> str:
    """Le texte d'une fenêtre, sans mise en forme, sur une ligne, borné."""
    t = str(text or '').replace('&&', '\0').replace('&', '').replace('\0', '&') if '<' not in str(text or '') else \
        html.unescape(re.sub(r'<[^>]+>', ' ', str(text)))
    t = ' '.join(t.split())
    return t if len(t) <= most else t[:most - 1] + '…'


def open_windows() -> list:
    """Les fenêtres modales montrées, hors fenêtres de progression (un calcul se reconnaît à `progress.busy`)."""
    from PySide6.QtWidgets import QApplication, QProgressDialog
    return [w for w in QApplication.topLevelWidgets()
            if w.isVisible() and w.isModal() and not isinstance(w, QProgressDialog)]


def _neutral(w) -> bool:
    """`w`, ou une fenêtre dont elle est née (une couleur choisie dans F10), ne touche pas au dessin."""
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    if isinstance(w, QFileDialog):                       # choisir un fichier à ouvrir (enregistrer lit le dessin)
        return w.acceptMode() == QFileDialog.AcceptMode.AcceptOpen
    if isinstance(w, QMessageBox) and len(w.buttons()) == 1:       # un avis, À propos
        return True
    while w is not None:
        if type(w).__name__ in NEUTRAL:
            return True
        w = w.parentWidget()
    return False


def away(win, tab) -> bool:
    """L'outil passe dans un onglet qui n'est pas celui qu'on regarde."""
    docs, i = getattr(win, 'docs', None) or [], getattr(win, 'doc_index', -1)
    return tab is not None and 0 <= i < len(docs) and docs[i] is not tab


def check(win=None, tab=None, changes: bool = True, computes: bool = False) -> None:
    """Lève `Busy` si un outil ne peut pas passer maintenant (fil de l'interface). `tab` : l'onglet de l'assistant
    (None : le dessin affiché) ; `changes` : l'outil change le dessin ; `computes` : il peut calculer longtemps."""
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication, QMessageBox
    from ..ui import progress
    if progress.busy() or getattr(win, '_replaying', False):       # le fil de calcul, un dessin provisoire
        raise Busy('VectorDrive is computing: try again in a moment', 'calcul')
    seen = open_windows()
    # une boucle d'événements par fenêtre qu'on attend ; une de plus : un menu ouvert, une commande en cours
    if QApplication.activePopupWidget() is not None or QThread.currentThread().loopLevel() > 1 + len(seen):
        raise Busy('VectorDrive is in the middle of a command: try again in a moment', 'geste')
    if QGuiApplication.mouseButtons() != Qt.MouseButton.NoButton or _Later.inputs:      # (sa frappe pas encore rendue)
        raise Busy('the user is dragging something in VectorDrive: try again in a moment', 'geste')
    title = (plain(seen[-1].windowTitle()) if seen else '') or 'VectorDrive'
    if changes and getattr(win, '_closing_asks', False):           # un onglet déjà passé en revue serait perdu
        raise Busy(f'VectorDrive is closing and asks the user, tab by tab, what to save (dialog « {title} » open): no '
                   f'drawing changes until the user has answered', 'fenetre')
    from ..ui.mainwin.bat import bat_of                  # le BAT, pas modal (19/12) : seul son dessin est retenu
    bat = bat_of(win, tab)
    if changes and bat is not None:
        raise Busy(f'the user has the dialog « {plain(bat.windowTitle())} » open on this drawing: changes to it wait '
                   f'until the user closes that window. Reading tools still work: go on with what does not change the '
                   f'drawing, then say what is left and which window to close', 'fenetre')
    shown = bat_of(win)
    if computes and shown is not None and shown.isActiveWindow() and idle_s() < TYPING_S:
        raise Busy(f'the user is typing in the dialog « {plain(shown.windowTitle())} »: a long calculation waits for a '
                   f'pause, try again in a moment', 'saisie')
    if changes and not away(win, tab):
        held = [w for w in seen if not _neutral(w)]
        if not held and seen and getattr(win, '_undo_held', False):
            held = seen[-1:]                             # un avis au milieu d'un pas groupé : notre pas s'y perdrait
        if held:
            title = plain(held[-1].windowTitle()) or 'VectorDrive'
            raise Busy(f'the user has the dialog « {title} » open on this drawing: changes to it wait until the user '
                       f'closes that window. Reading tools still work: go on with what does not change the drawing, '
                       f'then say what is left and which window to close', 'fenetre')
    if computes and any(not (isinstance(w, QMessageBox) and len(w.buttons()) == 1) for w in seen) \
            and idle_s() < TYPING_S:
        raise Busy(f'the user is typing in the dialog « {title} »: a long calculation waits for a pause, try again in '
                   f'a moment', 'saisie')


def _safe_button(box):
    """Le bouton d'une boîte de message qui ne décide rien : celui d'Échap, Annuler, un refus, Non ; l'unique bouton
    d'un avis. None : aucun (la boîte est fermée sans bouton)."""
    from PySide6.QtWidgets import QMessageBox
    every = box.buttons()
    if len(every) == 1:
        return every[0]
    first = [box.escapeButton(), box.button(QMessageBox.StandardButton.Cancel)]
    for role in (QMessageBox.ButtonRole.RejectRole, QMessageBox.ButtonRole.NoRole):
        first += [b for b in every if box.buttonRole(b) == role]
    no = (QMessageBox.ButtonRole.AcceptRole, QMessageBox.ButtonRole.YesRole, QMessageBox.ButtonRole.DestructiveRole,
          QMessageBox.ButtonRole.ApplyRole, QMessageBox.ButtonRole.ResetRole)
    return next((b for b in first if b is not None and box.buttonRole(b) not in no), None)


def _describe(w, most: int = MAX_SAID) -> dict:
    """Titre, texte et boutons d'une fenêtre, pour l'assistant ; `notice` : un avis (un seul bouton)."""
    from PySide6.QtWidgets import QAbstractButton, QDialogButtonBox, QLabel, QMenu, QMessageBox
    from .forms import scrub
    if isinstance(w, QMenu):
        return {'title': plain(w.title()) or 'menu', 'text': '', 'notice': False,
                'buttons': [plain(a.text()) for a in w.actions() if a.text()][:20]}
    if isinstance(w, QMessageBox):
        text = ' '.join(x for x in (plain(scrub(w.text()), most), plain(scrub(w.informativeText()), most)) if x)
        buttons = [plain(b.text()) for b in w.buttons()]
        return {'title': scrub(plain(w.windowTitle())), 'text': text, 'buttons': buttons, 'notice': len(buttons) == 1}
    texts = [plain(scrub(x.text()), most) for x in w.findChildren(QLabel) if x.text()]
    box = w.findChild(QDialogButtonBox)
    buttons = [plain(b.text()) for b in (box.buttons() if box is not None else ()) if isinstance(b, QAbstractButton)]
    return {'title': scrub(plain(w.windowTitle())), 'text': plain(' / '.join(t for t in texts if t), most),
            'buttons': buttons, 'notice': False}


def said(d: dict) -> str:
    """Une fenêtre en une phrase."""
    out = f'« {d["title"] or "VectorDrive"} »'
    if d['text']:
        out += ': ' + d['text']
    if d['buttons']:
        out += ' [' + ' | '.join(d['buttons']) + ']'
    return out + (' (left open for the user)' if d.get('left') else '')


_T = QEvent.Type
_KEYS = frozenset((_T.KeyPress, _T.KeyRelease, _T.ShortcutOverride, _T.Shortcut))
_MOUSE = frozenset((_T.MouseButtonPress, _T.MouseButtonRelease, _T.MouseButtonDblClick, _T.MouseMove, _T.Wheel))


class _Later(QObject):
    """Ce qui se fait au retour à la boucle d'événements, dans l'ordre : l'outil fini, l'onglet de l'utilisateur
    revenu. Un événement posté par action, pas un minuteur : rien ne passe devant, une fenêtre ouverte par l'une (un
    bouton cliqué) reçoit les suivantes."""
    _one = None
    inputs = 0                   # touches et clics pas encore rendus : aucun outil ne passe devant

    def __init__(self):
        super().__init__()
        self.todo = collections.deque()

    @classmethod
    def do(cls, fn) -> None:
        from shiboken6 import isValid
        if cls._one is None or not isValid(cls._one):
            cls._one = cls()
        cls._one.todo.append(fn)
        QCoreApplication.postEvent(cls._one, QEvent(_T.User))

    def customEvent(self, _ev) -> None:                  # noqa: N802 — API Qt
        if self.todo:
            self.todo.popleft()()


def _window_of(obj):
    """La fenêtre (widget) à laquelle va un événement reçu par `obj` : un widget, une QWindow, une commande."""
    from PySide6.QtGui import QWindow
    from PySide6.QtWidgets import QApplication, QWidget
    while isinstance(obj, QWindow):
        w = next((w for w in QApplication.topLevelWidgets() if w.windowHandle() is obj), None)
        if w is not None:
            return w
        obj = obj.parent()
    while obj is not None and not isinstance(obj, QWidget):
        obj = obj.parent()
    return obj.window() if obj is not None else None


def _types(w) -> bool:
    """`w` reçoit du texte (un champ)."""
    from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit
    return isinstance(w, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox)) \
        or isinstance(w, QComboBox) and w.isEditable()


def _give(w, obj, ev) -> None:
    """Rend à `w` un événement gardé, comme s'il arrivait maintenant ; fermée ou sous une autre fenêtre entre-temps, les
    touches vont à celle qui a le clavier, comme d'habitude."""
    from shiboken6 import isValid
    from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
    from PySide6.QtWidgets import QApplication
    _Later.inputs -= 1
    t, top = ev.type(), QApplication.activeModalWidget()
    there = isValid(w) and w.isVisible() and (top is None or top is w)
    if t == _T.Close:
        if there:
            (w.reject if hasattr(w, 'own_tab') else w.close)()     # (le BAT de l'onglet : sa croix l'annule)
        return
    if t in _MOUSE or t == _T.Shortcut:
        if there and isValid(obj):
            QCoreApplication.sendEvent(obj, ev)
        return
    if there:
        to = obj if obj is not None and isValid(obj) else w.windowHandle()
    else:
        to = top.windowHandle() if top is not None else QGuiApplication.focusWindow()
    if to is None:
        return
    if t == _T.KeyPress and _give.eaten == ev.key():     # sa commande est partie avec `ShortcutOverride`
        _give.eaten = None
        return
    if t == _T.ShortcutOverride:                         # le champ la prend-il ? sinon la commande de ce raccourci
        _give.eaten = None
        to = (w.focusWidget() if there else QApplication.focusWidget()) or w
        ev.ignore()
        if isValid(to) and not (QCoreApplication.sendEvent(to, ev) and ev.isAccepted()) and there and isValid(w):
            seq = QKeySequence(ev.keyCombination())
            act = next((a for a in w.findChildren(QAction) if a.isEnabled() and seq in a.shortcuts()), None)
            if act is not None:
                _give.eaten = ev.key()
                act.trigger()
        return
    QCoreApplication.sendEvent(to, ev)


_give.eaten = None


class NoWindow(QObject):
    """Le temps d'un outil de l'assistant (`with no_window(win) as seen:`) : toute fenêtre modale, tout menu qu'il ouvre
    est refermé sans réponse dès sa boucle d'attente partie, sans paraître à l'écran. Les fenêtres déjà ouvertes ne sont
    pas touchées ; leurs minuteurs attendent la fin de l'outil (pendant un calcul de l'assistant dans son onglet, un
    aperçu différé lirait le mauvais dessin), comme ceux de l'application pendant un calcul, et ce que l'utilisateur y
    tape ou clique est gardé pour elles."""

    def __init__(self, win=None):
        super().__init__()
        self.win = win
        self.asked: list = []                            # les questions, closes sans réponse
        self.notes: list = []                            # les avis : acquittés, ou laissés à l'utilisateur
        self._known: list = []                           # les fenêtres montrées à l'entrée, modales ou non
        self._opened: list = []                          # celles de l'outil, à refermer : [(fenêtre, activée ou non)]
        self._left: list = []                            # ses avis non modaux, à montrer après
        self._theirs: list = []                          # celles de l'application, pendant un calcul de l'outil
        self._levels: list = []                          # la boucle d'événements où tourne l'outil
        self._kept: list = []                            # touches et clics : [(fenêtre, objet, événement)]
        self._stopped: list = []                         # minuteurs courts de l'application, à relancer
        self._moved = self._clicked = False              # une fenêtre a pu prendre le clavier ; « Annuler » cliqué
        self._native = None
        #: les valeurs données par l'assistant (23/12), une réponse par fenêtre de réglages, dans l'ordre ; None : il
        #: n'en donne pas. Les fenêtres validées ; pourquoi une valeur a été refusée (la fenêtre refermée, Annuler)
        self.answers: list | None = None
        self.done: list = []
        self.refused: list = []

    def __enter__(self):
        from PySide6.QtWidgets import QApplication
        from ..ui import progress
        app = QApplication.instance()
        if app is None or QThread.currentThread() is not app.thread():
            return self
        self._known = [w for w in app.topLevelWidgets() if w.isVisible()]
        self._active, self._focus = app.activeWindow(), app.focusWidget()
        self._levels = [QThread.currentThread().loopLevel()]
        # les boîtes de fichiers de Windows paraîtraient à l'écran avant qu'on puisse les refermer : celles de Qt
        self._native = app.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
        app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
        app.installEventFilter(self)
        progress.KEEP.append(self.keep)
        return self

    def __exit__(self, *_exc):
        from PySide6.QtWidgets import QApplication
        from ..ui import progress
        app = QApplication.instance()
        if app is not None and self._native is not None:
            try:
                for turn in range(4):                    # montrées sans être attendues (un menu, `open()`) : refermées
                    for w, _a in list(self._opened):     # ici, le filtre encore là (leur fermeture peut demander)
                        self._shut(w, turn)
            finally:
                app.removeEventFilter(self)
                progress.KEEP.remove(self.keep)
                app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, self._native)
                self._native = None
            self._back()
        self.deleteLater()
        return False

    def _back(self) -> None:
        """Le clavier rendu à la fenêtre qui l'avait ; puis, au retour à la boucle (l'onglet de l'utilisateur revenu),
        les avis laissés, les minuteurs, les touches et les clics gardés."""
        from shiboken6 import isValid
        from PySide6.QtWidgets import QApplication
        for w, without in self._opened:
            if isValid(w):
                w.setWindowOpacity(1.0)                  # gardée et rouverte par l'utilisateur : visible, au clavier
                w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, without)
                if w.windowHandle() is not None:
                    w.windowHandle().setModality(w.windowModality())
        a, f = self._active, self._focus
        if self._moved and a is not None and isValid(a) and a.isVisible() and in_front():
            if QApplication.activeWindow() is not a:
                a.activateWindow()
            if f is not None and isValid(f) and QApplication.focusWidget() is not f:
                f.setFocus()
        for w, without in self._left:
            _Later.do(lambda w=w, without=without: _show_left(w, without))
        for t in self._stopped:
            if isValid(t):
                t.start()
        for item in self._kept:
            _Later.inputs += 1
            _Later.do(lambda item=item: _give(*item))

    def _was_there(self, w) -> bool:
        return w is self.win or any(w is k for k in self._known)

    def _waited(self) -> list:
        """Les fenêtres modales de l'utilisateur encore là, parmi celles de l'entrée : l'outil a pu en faire détruire une
        (l'avis d'un calcul d'avant, remplacé), et son objet Python ne répond plus."""
        from shiboken6 import isValid
        return [w for w in self._known if isValid(w) and w.isVisible() and w.isModal()]

    def _under(self, obj, windows) -> bool:
        while obj is not None:
            if any(obj is w for w in windows):
                return True
            obj = obj.parent()
        return False

    def eventFilter(self, obj, ev):                      # noqa: N802 — API Qt
        t = ev.type()
        if t == _T.Timer:
            return isinstance(obj, QTimer) and self._rings_later(obj)
        if t in _KEYS or t in _MOUSE or t == _T.Close and ev.spontaneous():
            return bool(self.keep(obj, ev))
        if t != _T.Show or ev.spontaneous():
            return False
        from PySide6.QtWidgets import QDialog, QMenu, QProgressDialog
        if isinstance(obj, QProgressDialog):             # la barre d'un calcul : ni le clavier, ni les fenêtres de
            self._moved = True                           # l'utilisateur fermées à sa frappe (`_unblock`)
            obj.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self._unblock(obj, bool(self._waited()))
        elif isinstance(obj, QMenu) or isinstance(obj, QDialog) and obj.isWindow():
            if not any(obj is w for w in self._known):   # (une fenêtre de l'utilisateur remontrée : la sienne)
                self._seen(obj)
        return False

    @staticmethod
    def _unblock(w, bar: bool = False) -> None:
        """Une fenêtre modale de l'outil se montre : pour Windows, elle ne l'est pas (une fenêtre sous une modale ne
        reçoit plus rien, sa frappe serait perdue avant `keep`). `bar` : la barre d'un calcul devant la fenêtre modale
        de l'utilisateur ; détachée plutôt, son « Annuler » reste cliquable."""
        h = w.windowHandle()
        if h is None:
            return
        if bar:
            h.setTransientParent(None)
        else:
            h.setModality(Qt.WindowModality.NonModal)

    def _rings_later(self, timer) -> bool:
        """Le minuteur d'une fenêtre modale de l'utilisateur ; pendant un calcul de l'outil, tous ceux de l'application
        (mise à jour, courrier, fichier ouvert d'un double clic…) : avalé, il sonne de nouveau à son pas, l'outil
        fini."""
        from PySide6.QtWidgets import QProgressDialog
        from ..ui import progress
        if not self._under(timer, self._waited()) and (
                not progress.busy() or timer.parent() is None and not timer.isSingleShot()
                or isinstance(timer.parent(), QProgressDialog)     # (la barre du calcul, la sonde des gels)
                or self._under(timer, self._theirs)):
            return False
        if timer.interval() < 20:                        # à pas nul, il occuperait toute la boucle
            timer.stop()
            self._stopped.append(timer)
        return True

    def _seen(self, w) -> None:
        """Une fenêtre se montre : de l'outil s'il tourne dans la même boucle d'événements que lui, ou née de l'une des
        siennes ; sinon de l'application (un calcul de l'outil laisse passer ses événements)."""
        from PySide6.QtWidgets import QMenu
        mine = [x for x, _a in self._opened]
        if QThread.currentThread().loopLevel() != self._levels[-1] and not self._under(w.parent(), mine):
            self._theirs.append(w)
            return
        without = w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        w.setWindowOpacity(0.0)                          # refermée (ou montrée après) avant d'avoir été vue
        w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)      # le clavier reste à l'utilisateur
        self._moved = True
        if not isinstance(w, QMenu) and not w.isModal() and type(w).__name__ not in TOOL_WINDOWS:      # un avis : jamais fermé
            self._left.append((w, without))
            self.notes.append({**_describe(w, MAX_LEFT), 'left': True})
            return
        d = _describe(w)
        (self.notes if d['notice'] else self.asked).append(d)
        self._opened.append((w, without))
        self._unblock(w)
        self._shut_soon(w, 0, d)

    # --- une fenêtre de réglages (23/12) : lue, ou remplie avec les valeurs de l'assistant puis validée -------------
    def _form(self, w, d) -> bool:
        """Lit la fenêtre `w` (dans `d['form']`) ; la remplit et la valide si l'assistant a donné ses valeurs. Rend
        faux : elle est à refermer sans réponse."""
        from shiboken6 import isValid
        from . import forms
        if d is None or not isValid(w) or not w.isVisible():
            return False
        given = None
        self._levels.append(QThread.currentThread().loopLevel())       # ce que le remplissage ouvre est à l'outil
        try:
            d['why'] = forms.why_not(w)
            if d['why']:
                return False
            d['form'] = forms.read(w)
            if not self.answers or self.refused or len(self.done) >= MAX_FORMS:
                return False
            given = self.answers.pop(0)
            bad, kept = forms.fill(w, given)
            if bad:
                self.refused = bad
                return False
        except Exception as ex:                          # noqa: BLE001 — une fenêtre hors du commun : refermée, dite
            if given is not None:
                self.refused = [f'the window could not be filled ({type(ex).__name__})']
            return False
        finally:
            self._levels.pop()
        self._accept_soon(w, d, kept, monotonic() + SETTLE_S)
        return True

    def _accept_soon(self, w, d, kept: dict, until: float) -> None:
        """OK, une fois l'aperçu différé de la fenêtre passé ; refermée sans réponse si elle ne se valide pas."""
        def accept():
            from shiboken6 import isValid
            from . import forms
            if self._native is None or not isValid(w) or not w.isVisible():
                return
            if forms.pending(w) and monotonic() < until:
                QTimer.singleShot(20, lambda: _Later.do(accept))
                return
            button, notes, asked = forms.ok_button(w), len(self.notes), len(self.asked)
            if button is None or not button.isEnabled():
                self.refused = ['the window cannot be validated with these values: '
                                + (_describe(w)['text'] or 'its button is inactive')]
                self._shut_soon(w, 1)
                return
            self._levels.append(QThread.currentThread().loopLevel())
            try:
                button.click()
            finally:
                self._levels.pop()
            if isValid(w) and w.isVisible():             # elle refuse ces valeurs, ou demande autre chose
                told = ' ; '.join(map(said, self.notes[notes:] + self.asked[asked:])) or forms.pointed(w)
                self.refused = ['the window did not accept these values' + (': ' + told if told else '')]
                self._shut_soon(w, 1)
                return
            self.asked[:] = [x for x in self.asked if x is not d]
            self.done.append({'window': d['title'], 'values': kept})
        _Later.do(accept)

    def _shut_soon(self, w, turn: int, d: dict | None = None) -> None:
        def shut():
            if self._native is None:                     # l'outil est fini : la fenêtre est à qui l'a rouverte
                return
            if turn == 0 and self._form(w, d):           # des réglages, et l'assistant a donné ses valeurs
                return
            if self._shut(w, turn) and turn < 3:
                self._shut_soon(w, turn + 1)
        _Later.do(shut)

    def _shut(self, w, turn: int) -> bool:
        """Referme `w` sans répondre ; une fenêtre qui retient sa fermeture (« Abandonner ? ») est fermée d'office. Rend
        vrai si elle est encore là."""
        from shiboken6 import isValid
        from PySide6.QtWidgets import QDialog, QMenu, QMessageBox
        if not isValid(w) or not w.isVisible():
            return False
        self._levels.append(QThread.currentThread().loopLevel())       # ce que sa fermeture ouvre est à l'outil aussi
        try:
            button = _safe_button(w) if isinstance(w, QMessageBox) and turn == 0 else None
            if isinstance(w, QMenu):
                w.close()
            elif button is not None and button.isEnabled():
                button.click()
            elif turn < 2:
                w.reject()
            else:
                QDialog.done(w, 0)
        finally:
            self._levels.pop()
        return isValid(w) and w.isVisible()

    def keep(self, obj, ev):
        """Une touche, un clic, la croix d'une fenêtre pendant l'outil. Vrai : gardé, il sera rendu après (ou sans
        effet) ; faux : il passe ; None : sans avis (`ui.progress` l'ignore pendant un calcul, comme toujours).

        Gardé : tout ce qui va à une fenêtre de l'utilisateur ; et à la fenêtre principale, s'il regarde un autre
        onglet que celui de l'assistant, ou tape dans un champ. Le dessin de l'assistant affiché : rien (une touche
        Suppr rendue après porterait sur une autre sélection)."""
        from shiboken6 import isValid
        from PySide6.QtWidgets import QProgressDialog
        t, key = ev.type(), ev.type() in _KEYS
        w = _window_of(obj)
        if w is None:
            return None
        if t == _T.Close and (not self._was_there(w) or w is self.win
                              or QThread.currentThread().loopLevel() == self._levels[-1]):     # fermée par l'outil
            return None                                  # (`close()` et la croix : le même événement)
        bar, moved = isinstance(w, QProgressDialog), False
        theirs = [x for x in self._theirs if isValid(x) and x.isVisible()]
        if any(w is x for x, _a in self._opened + self._left) or bar:
            if bar and (not key or self._clicked):       # « Annuler » : le sien
                self._clicked = self._clicked or t == _T.MouseButtonPress
                return None
            # le clavier lui a été pris : la frappe est pour sa fenêtre (aucune d'active : celle qui l'attend)
            a = self._active if self._active is not None else (self._waited() or [self.win])[-1]
            if not key or a is None or not isValid(a):
                return True
            w, obj, moved = a, None, True
        elif not self._was_there(w):
            return False if theirs else None             # la question de l'application : l'utilisateur y répond
        if theirs and any(x.isModal() for x in theirs):  # sous elle : rien à garder
            return None
        if w is self.win and not getattr(w, '_agent_away', 0) and not self._in_text(w, ev, key):
            return None
        if t == _T.ShortcutOverride:
            if w.isModal() and not moved:                # ses raccourcis à elle : l'événement suivant sera gardé
                return False
            self._kept.append((w, None, ev.clone()))     # rendu d'abord : le champ la prend, ou la commande part
            ev.accept()                                  # pas une commande du dessin : la touche suit, gardée
            return True
        if t == _T.Shortcut and moved:
            return True
        if t == _T.MouseMove:
            if ev.buttons() == Qt.MouseButton.NoButton:
                return True
            if self._kept and self._kept[-1][2].type() == t:
                self._kept.pop()                         # d'un glisser, le dernier point
        self._kept.append((w, obj, ev.clone()))
        if t == _T.Close:
            ev.ignore()
        return True

    def _in_text(self, w, ev, key: bool) -> bool:
        """Sur la fenêtre principale : la touche va à un champ (ou au texte en cours de frappe du dessin), le clic
        tombe dedans."""
        if key:
            typing = getattr(w, 'typing_tool', None)
            return _types(w.focusWidget()) or w.focusWidget() is getattr(w, 'canvas', None) \
                and typing is not None and typing() is not None
        at = w.childAt(w.mapFromGlobal(ev.globalPosition().toPoint()))
        return at is not None and (_types(at) or _types(at.parentWidget()))


def _show_left(w, without: bool) -> None:
    """Un avis non modal de l'outil, montré à l'utilisateur ; une fenêtre modale ouverte reste devant lui."""
    from shiboken6 import isValid
    from PySide6.QtWidgets import QApplication
    if not isValid(w) or not w.isVisible():
        return
    w.setWindowOpacity(1.0)
    w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, without)
    w.raise_()
    top = QApplication.activeModalWidget()
    if top is not None:
        top.raise_()


def no_window(win=None) -> NoWindow:
    """`with no_window(win) as seen:` autour d'un outil de l'assistant (voir `NoWindow`)."""
    return NoWindow(win)
