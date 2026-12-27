"""Champs de valeur de toute l'application (QDoubleSpinBox, QSpinBox et
lignes de saisie numériques) :

* un double-clic sélectionne TOUTE la valeur (Qt ne prenait que le mot sous
  le curseur : la partie entière ou les décimales) ;
* le clic qui entre dans un champ sélectionne aussi toute sa valeur, prête à
  être remplacée (sauf une partie choisie en glissant) ;
* jamais de flèches : les champs n'ont plus leurs boutons ▲▼ ;
* les touches ↑ ↓ passent au champ de valeur précédent ou suivant de la
  fenêtre, sa valeur sélectionnée : un formulaire se remplit au clavier
  (réponse du 15/11 à la question 37) ; la molette ne change plus une valeur
  (elle fait défiler le formulaire) ; Page précédente et Page suivante la
  changent toujours ;
* la virgule, le point et le point du pavé numérique sont tous acceptés
  comme séparateur décimal, quelle que soit la langue du poste ;
* ce qui est tapé n'est jamais raccourci en silence : « 12,5 » dans un champ
  entier ne devient pas 125 (la suite n'est pas prise), « 1200 » dans un champ
  qui s'arrête à 1000 ne devient pas 120, une valeur trop petite ne laisse pas
  la valeur d'avant sans rien dire : la limite est dite sous le champ, et
  Entrée, Tab ou un clic sur OK montrent d'abord la valeur gardée, sans
  quitter le champ ;
* un nombre collé est lu quel que soit son séparateur, avec ou sans son unité
  (« 12.5 », « 1 250,5 », « 12,5 mm », « 50 % ») ; autre chose est refusé, et
  dit ;
* à l'ouverture d'une fenêtre de dialogue, son premier champ de saisie prend
  le focus, toute sa valeur sélectionnée (K en Mode Point : le rayon du
  congé, la valeur tapée le remplace ; demande du 27/11), sauf si la fenêtre
  a choisi elle-même son champ ;
* la touche = ouvre un calcul (core.calc : « 25,4*3 », « (120-10)/7 »,
  « 50*tan(30) », unités « 1in », « 3/4" », « 1'6" », « 2cm ») dont le
  résultat remplace la valeur ; les calculs précédents y sont proposés et
  « ans » vaut le dernier résultat, gardés d'une séance à l'autre ;
* un calcul tapé sans la touche = l'ouvre de lui-même au premier signe, avec
  ce qui est déjà tapé : « 1/2 » ne devient plus 12, ni « 2cm » 2 mm ;
* une ligne qui attend plusieurs nombres (`number_list` : « 0,6 0,5 0,4 »)
  dit celui qu'elle ne sait pas lire au lieu de l'oublier.

    from .fields import install
    install(app)          # une fois, au lancement
"""
from __future__ import annotations

import re
import sys
import weakref

from PySide6.QtCore import QEvent, QEventLoop, QLocale, QObject, Qt, QTimer
from PySide6.QtGui import QDoubleValidator, QIntValidator, QKeySequence, QValidator, QWindow
from PySide6.QtWidgets import (QAbstractScrollArea, QAbstractSpinBox, QApplication, QDateTimeEdit, QDialog,
                               QAbstractItemView, QDialogButtonBox, QDoubleSpinBox, QLineEdit, QMenu, QPushButton,
                               QScrollArea, QSpinBox, QStyledItemDelegate, QWidget)
from shiboken6 import isValid


def numeric_editor(w) -> QLineEdit | None:
    """La ligne de saisie si `w` est (ou est dans) un champ numérique."""
    if isinstance(w, QAbstractSpinBox):
        # le champ lui-même a le focus (QInputDialog, champs F2…) : Qt lui
        # donne les touches avant sa ligne de saisie, et y perdait le point
        return w.lineEdit()
    if not isinstance(w, QLineEdit):
        return None
    p = w.parentWidget()
    if isinstance(p, QAbstractSpinBox):
        return w
    v = w.validator()
    if isinstance(v, (QDoubleValidator, QIntValidator)) or w.property('vd_numeric'):
        return w
    return None


def decimal_point(w: QLineEdit) -> str:
    """Séparateur décimal attendu par le champ (celui de sa locale)."""
    p = w.parentWidget()
    loc = p.locale() if isinstance(p, QAbstractSpinBox) else w.locale()
    return loc.decimalPoint() or QLocale().decimalPoint()


_POLISH, _FOCUS_IN = QEvent.Type.Polish, QEvent.Type.FocusIn
_RELEASE, _DOUBLE, _KEY, _WHEEL = (QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick,
                                   QEvent.Type.KeyPress, QEvent.Type.Wheel)
_PRESS = QEvent.Type.MouseButtonPress
_SHOW = QEvent.Type.Show
#: les seuls événements regardés (le filtre voit passer tous ceux de l'application) ; pas la sortie d'un champ, que
#: Qt envoie aussi pendant la destruction d'une fenêtre (chaque entrée réarme ou désarme le clic) ; l'ouverture d'une
#: fenêtre de dialogue (son premier champ, sélectionné)
_WATCHED = frozenset((_POLISH, _FOCUS_IN, _PRESS, _RELEASE, _DOUBLE, _KEY, _WHEEL, _SHOW))
_NO_BUTTONS = QAbstractSpinBox.ButtonSymbols.NoButtons
#: les touches qui quittent un champ ou le valident ; celles d'un nombre ; les modificateurs d'une commande
_ARROWS = frozenset((Qt.Key.Key_Up, Qt.Key.Key_Down))
_LEAVE = _ARROWS | {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Backtab}
_NUMBER_KEYS = frozenset('0123456789+-\u2212,.')
#: les signes d'un calcul ; ceux qui continuent la valeur du champ quand elle est toute sélectionnée ; les lettres qui
#: n'en sont un qu'après un chiffre tapé (« 3x4 », « 2cm », « 1in », « 3" »)
_SIGNS = frozenset('+-\u2212*×/÷^(')
_ON_VALUE = frozenset('*×/÷^')
_AFTER_DIGIT = frozenset('xXcCdDiIfFpP"\'')
_COMMAND = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
_MODIFIERS = frozenset((Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_AltGr, Qt.Key.Key_Meta,
                        Qt.Key.Key_CapsLock, Qt.Key.Key_NumLock))


def _select_value(le: QLineEdit) -> None:
    """Toute la valeur : celle d'un champ numérique sans son suffixe (« mm », « ° »), comme Tab ; sinon tout le texte."""
    p = le.parentWidget()
    if isinstance(p, QAbstractSpinBox):
        p.selectAll()
    else:
        le.selectAll()


def _field_of(w):
    """Le champ de valeur dont `w` est la ligne de saisie (ou `w`)."""
    p = w.parentWidget() if isinstance(w, QLineEdit) else None
    return p if isinstance(p, QAbstractSpinBox) else w


def _scroll_area_of(w):
    """La zone qui défile où se trouve `w` (None : aucune dans sa fenêtre)."""
    p = w.parentWidget()
    while p is not None:
        if isinstance(p, QAbstractScrollArea):
            return p
        if p.isWindow():
            return None
        p = p.parentWidget()
    return None


def keeps_arrows(w) -> bool:
    """Un champ où ↑ ↓ et la molette gardent leur rôle de Qt : date ou heure (ses parties), champ marqué
    `vd_fleches`."""
    f = _field_of(w)
    return isinstance(f, QDateTimeEdit) or bool(f.property('vd_fleches'))


def is_value_field(w) -> bool:
    """`w` est un champ de valeur où l'on peut saisir : un champ numérique (pas sa ligne de saisie interne), ou une
    ligne de saisie numérique."""
    if isinstance(w, QAbstractSpinBox):
        return not w.isReadOnly()
    return isinstance(w, QLineEdit) and not isinstance(w.parentWidget(), QAbstractSpinBox) \
        and numeric_editor(w) is not None and not w.isReadOnly()


def next_field(w, forward: bool = True):
    """Le champ de valeur suivant (ou précédent) de la fenêtre de `w`, dans l'ordre de Tab : montré, actif ; après
    le dernier, le premier. None : pas d'autre champ."""
    start = _field_of(w)
    win = start.window()
    cur = start
    for _ in range(200000):                              # (la chaîne de la fenêtre principale : des milliers de maillons)
        cur = cur.nextInFocusChain() if forward else cur.previousInFocusChain()
        if cur is None or cur is start:
            return None
        if cur.window() is win and cur.isEnabled() and cur.isVisibleTo(win) \
                and cur.focusPolicy() & Qt.FocusPolicy.TabFocus and is_value_field(cur):
            return cur
    return None


def move_field(w, forward: bool = True) -> bool:
    """↑ ↓ : le focus au champ de valeur précédent ou suivant, sa valeur sélectionnée (la valeur en cours de saisie
    est prise, comme avec Tab). False : pas d'autre champ."""
    nxt = next_field(w, forward)
    if nxt is None:
        return False
    nxt.setFocus(Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
    nxt.selectAll()
    area = _scroll_area_of(nxt)
    if isinstance(area, QScrollArea):                    # le formulaire défile jusqu'au champ atteint (Qt ne le fait
        area.ensureWidgetVisible(nxt)                    # que pour Tab)
    return True


def focus_first(widgets) -> None:
    """À l'ouverture d'un formulaire (F2, réglages d'une commande) : le focus au premier champ modifiable de
    `widgets`, sa valeur entièrement sélectionnée — F2, la valeur, Entrée, sans rien effacer ni sélectionner à la
    souris (demande du 24/11) ; une liste ou une case prend le focus, sans sélection."""
    for w in widgets:
        if not w.isEnabled() or w.isHidden() or w.focusPolicy() == Qt.FocusPolicy.NoFocus:
            continue
        value = isinstance(w, (QAbstractSpinBox, QLineEdit))
        if value and w.isReadOnly():
            continue
        w.setFocus(Qt.FocusReason.OtherFocusReason)
        if value:
            w.selectAll()                                # (un champ numérique : sans son suffixe, comme Tab)
        return


def first_field(win):
    """Le premier élément de `win` (et de ses enfants) qui prend le focus au clavier, dans l'ordre de Tab : montré,
    actif ; un champ numérique plutôt que sa ligne de saisie ; une zone qui défile (`QScrollArea` et ses sous-classes,
    un formulaire) ne compte pas, on passe à son contenu — c'est là le seul écart avec l'élément que Qt donne à une
    fenêtre qui n'a choisi aucun champ. None : aucun."""
    top = win.window()
    cur = win
    for _ in range(100000):
        cur = cur.nextInFocusChain()
        if cur is None or cur is win:
            return None
        f = _field_of(cur)
        if f is win or f.window() is not top or not win.isAncestorOf(f) or not f.isEnabled() \
                or not f.isVisibleTo(win) or not f.focusPolicy() & Qt.FocusPolicy.TabFocus \
                or isinstance(f, QScrollArea):
            continue
        return f
    return None


def select_first_field(win) -> bool:
    """À l'ouverture d'une petite fenêtre de saisie (K en Mode Point : le rayon du congé ; demande du 27/11) : son
    premier élément, quand c'est un champ de saisie (numérique, ou ligne de texte), prend le focus, toute sa valeur
    sélectionnée — la frappe la remplace, Entrée valide, comme F2 (`focus_first`). Rien quand la fenêtre a déjà
    choisi son champ (`setFocus` avant de s'ouvrir) ou commence par autre chose (liste, case, bouton, onglets) : Qt
    lui donne alors le même élément qu'avant (une zone qui défile mise à part, voir `first_field`). True : un champ
    sélectionné."""
    fw = win.focusWidget()
    if fw is not None and fw is not win:
        return False
    f = first_field(win)
    if f is None or not (is_value_field(f) or (isinstance(f, QLineEdit) and not f.isReadOnly())):
        return False
    focus_first([f])
    return True


def _own_dialog(obj) -> bool:
    """Une fenêtre de dialogue de l'application (ou d'un plugin), ouverte comme fenêtre et pour être activée : pas
    une boîte toute faite de Qt ni une de ses sous-classes (QInputDialog, QMessageBox, QFileDialog… gardent leur
    propre focus), ni une fenêtre posée dans un panneau."""
    if not isinstance(obj, QDialog) or not obj.isWindow() \
            or obj.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating):
        return False
    return not any(c is not QDialog and issubclass(c, QDialog) and c.__module__.startswith('PySide6')
                   for c in type(obj).__mro__)


# ------------------------------------------------------------------ ce qui est tapé et ce que le champ garde

def _box(le):
    """Le champ numérique (entier ou décimal) dont `le` est la ligne de saisie ; None : une date, une simple ligne."""
    p = le.parentWidget()
    return p if isinstance(p, (QSpinBox, QDoubleSpinBox)) else None


def _decimals(box) -> int:
    return box.decimals() if isinstance(box, QDoubleSpinBox) else 0


def bare(box, text: str) -> str:
    """`text` sans le préfixe ni le suffixe du champ (« 50 % » : « 50 »)."""
    t = str(text).strip()
    pre, suf = box.prefix().strip(), box.suffix().strip()
    if pre and t.startswith(pre):
        t = t[len(pre):]
    if suf and t.lower().endswith(suf.lower()):
        t = t[:-len(suf)]
    return t.strip()


def number_text(box, v: float) -> str:
    """`v` écrit comme on le tape dans ce champ : ses décimales au plus, sans zéros inutiles."""
    n = _decimals(box)
    t = f'{v:.{n}f}'
    return (t.rstrip('0').rstrip('.') if n else t).replace('.', box.locale().decimalPoint())


def _with_unit(box, v: float) -> str:
    return box.prefix() + number_text(box, v) + box.suffix()


def limit_text(box, v: float) -> str:
    """Pourquoi le champ ne prend pas `v` : « Maximum : 1000 mm », « Nombre entier »… ; '' : il le prend."""
    from ..i18n import tr
    if v > box.maximum():
        return tr('Maximum : {0}').format(_with_unit(box, box.maximum()))
    if v < box.minimum():
        return tr('Minimum : {0}').format(_with_unit(box, box.minimum()))
    n = _decimals(box)
    if abs(v - round(v, n)) > 1e-9 * max(1.0, abs(v)):
        return tr('{0} décimale(s) au plus').format(n) if n else tr('Nombre entier')
    return ''


def tell(le, text: str) -> None:
    """Une phrase sous le champ."""
    from PySide6.QtWidgets import QToolTip
    QToolTip.showText(le.mapToGlobal(le.rect().bottomLeft()), text, le)


def _state(le, text: str):
    """Ce que le champ pense de `text` (`QValidator.State`)."""
    v = le.validator()
    return QValidator.State.Acceptable if v is None else v.validate(text, len(text))[0]


#: propriété de la ligne : la frappe que le champ n'a pas prise en entier, [nombre tapé, texte montré, curseur]
_LOST = 'vd_non_pris'


def _lost(le) -> str | None:
    """Le nombre tapé, quand le champ n'en a pas pris la fin et que rien n'a changé depuis ; sinon None."""
    got = le.property(_LOST)
    return got[0] if got and list(got[1:]) == [le.text(), le.cursorPosition()] else None


def _typed(box, le, ch: str) -> bool:
    """Une touche de nombre (chiffre, signe, séparateur). True : le champ ne la prend pas ; rien n'y change, ni pour
    elle ni pour la suite du nombre, et la limite est dite sous le champ. False : à Qt."""
    from ..core.calc import plain_number
    from ..i18n import tr
    text, was = le.text(), _lost(le)
    if was is None:
        a = le.selectionStart() if le.hasSelectedText() else le.cursorPosition()
        b = a + len(le.selectedText())
        whole = text[:a] + ch + text[b:]
        cut = ch in ',.' and not _decimals(box)                 # entier : les décimales ne s'ajoutent pas aux unités
        if not cut and _state(le, whole) != QValidator.State.Invalid:
            return False
        was = bare(box, whole)
        if box.maximum() < 0 and was in ('-0', '\u22120'):       # « -0,5 », champ tout négatif : Qt passe le 0, « -,5 »
            return False
    else:
        was += ch
    v = plain_number(was)
    if v is None and was[:1] in '-\u2212':                      # « - » seul, dans un champ sans nombre négatif
        why = limit_text(box, -1.0) if box.minimum() >= 0 else ''
    elif was[-1:] in ',.' and not _decimals(box):
        why = tr('Nombre entier')
    else:
        why = '' if v is None else limit_text(box, v)
    if not why and _lost(le) is None:
        return False                                            # (un zéro de trop, une lettre… : Qt, comme avant)
    le.setProperty(_LOST, [was, text, le.cursorPosition()])
    if why:
        tell(le, why)
    return True


def _begins_calc(box, le, ch: str) -> tuple[str, int] | None:
    """Le calcul que la touche `ch` commence dans ce champ, et la place du curseur dans ce calcul ; None : ce n'en est
    pas un, ou le champ sait lire ce signe (« -5 », « +20% » en F2). Avant, le signe se perdait et la suite du nombre
    s'ajoutait : « 1/2 » donnait 12, « 25,4*2 » 25,42, « 3x4 » 34."""
    from ..core.calc import plain_number
    letter = ch in _AFTER_DIGIT
    if not letter and ch not in _SIGNS:
        return None
    was = _lost(le)
    if was is not None:                                         # la suite d'un nombre que le champ n'a pas pris
        return (was + ch, len(was) + 1) if was[-1:].isdigit() else None
    text = le.text()
    a = le.selectionStart() if le.hasSelectedText() else le.cursorPosition()
    b = a + len(le.selectedText())
    if letter and not (le.isModified() and text[max(0, a - 1):a].isdigit()
                       and (ch in 'xX' or box.suffix().strip().lower() in ('', 'mm'))):
        return None
    if _state(le, text[:a] + ch + text[b:]) != QValidator.State.Invalid:
        return None
    head, tail = bare(box, text[:a]), bare(box, text[b:])
    if not head:
        if ch in _ON_VALUE and not tail:                        # « *2 » sur toute la valeur : son double
            head = bare(box, text)
            if plain_number(head) is None:
                return None
        elif ch != '(':
            return None                                         # un signe seul en tête : « -5 » (`_typed`)
    return head + ch + tail, len(head) + 1


def _leaving(box, le) -> bool:
    """Entrée, Tab, ↑ ↓ : True quand le champ ne garderait pas ce qui a été tapé (à plus de 1 % près), valeur trop
    grande, trop petite, décimales d'un champ entier. La valeur qu'il garde y est alors montrée, sélectionnée, et dite ;
    la touche ne fait rien d'autre, et la suivante la valide. Avant, « 1200 » donnait 120 dans un champ qui s'arrête à
    1000, et « 0,05 » laissait la valeur d'avant dans un champ qui commence à 0,1, sans un mot."""
    from ..core.calc import plain_number
    from ..i18n import tr
    typed, shown = _lost(le), bare(box, le.text())
    fits = _state(le, le.text()) == QValidator.State.Acceptable
    if typed is None and (fits or not shown):
        return False                                            # rien de tapé, ou une valeur que le champ prend
    le.setProperty(_LOST, None)
    typed = typed or shown
    v, kept = plain_number(typed), plain_number(shown) if fits else None
    if v is not None and kept is not None and abs(v - kept) <= 0.01 * abs(v):
        return False
    if box.keyboardTracking():
        box.interpretText()                                     # la valeur gardée, telle que Qt l'écrit
    else:
        box.setValue(box.value())                               # rien n'était encore appliqué : la valeur d'avant
    box.selectAll()
    why = limit_text(box, v) if v is not None else limit_text(box, -1.0) if typed[0] in '-\u2212' else ''
    tell(le, (why + '\n' if why else '') + tr('« {0} » n’est pas pris. Valeur gardée : {1} (Entrée la valide)')
         .format(typed, box.text()))
    return True


#: propriété d'une ligne de saisie qui attend plusieurs nombres (`number_list`)
_LIST = 'vd_liste_nombres'


class NumberList(str):
    """Le type d'un réglage qui est une liste de nombres (`MainWindow._ask`, `ParamsDialog`)."""


def number_list(le: QLineEdit) -> QLineEdit:
    """`le` attend plusieurs nombres (« 0,6 0,5 0,4 ») : Entrée et OK s'arrêtent sur celui qui ne se lit pas."""
    le.setProperty(_LIST, True)
    return le


def unread(le) -> bool:
    """Un morceau de cette ligne de nombres (`number_list`) n'en est pas un : dit sous elle, où revient le focus."""
    from ..core.calc import numbers
    from ..i18n import tr
    if not isinstance(le, QLineEdit) or not le.property(_LIST) or not le.isEnabled():
        return False
    bad = numbers(le.text())[1]
    if not bad:
        return False
    le.setFocus(Qt.FocusReason.OtherFocusReason)
    at = le.text().find(bad[0])
    if at >= 0:
        le.setSelection(at, len(bad[0]))
    tell(le, tr('« {0} » n’est pas un nombre : une espace entre deux valeurs, une virgule pour les décimales '
                '(« 0,6 0,5 »)').format(bad[0]))
    return True


def _confirms(w) -> bool:
    """Un bouton qui valide sa fenêtre : OK, Appliquer, Oui, ou le bouton d'office."""
    if not isinstance(w, QPushButton) or not w.isEnabled():
        return False
    p, R = w.parentWidget(), QDialogButtonBox.ButtonRole
    if isinstance(p, QDialogButtonBox):
        return p.buttonRole(w) in (R.AcceptRole, R.YesRole, R.ApplyRole)
    return w.isDefault()


def _clicks_ok(ev) -> bool:
    """Un clic va sur OK alors que le champ en cours de saisie n'a pas pris ce qui y est tapé (« 1200 », 1000 au plus :
    120) : True, le clic ne valide pas ; la valeur gardée est montrée, et dite, comme avec Entrée. Le clic suivant la
    valide."""
    f = QApplication.focusWidget()
    le = numeric_editor(f) if f is not None else None
    box = _box(le) if le is not None and not le.isReadOnly() else None
    if box is None or ev.button() != Qt.MouseButton.LeftButton:
        return False
    w = QApplication.widgetAt(ev.globalPosition().toPoint())
    return w is not None and w.window() is box.window() and _confirms(w) and _leaving(box, le)


def read_pasted(box, text: str, group: str = '') -> float | None:
    """Le nombre d'un texte collé dans `box` : sans son préfixe ni son suffixe, quel que soit son séparateur ; avec son
    unité si le champ est en mm (« 2 cm » : 20) ou n'en a pas (« 12 mm » : 12). None : autre chose."""
    from ..core.calc import plain_length, plain_number
    t = bare(box, text)
    if not _decimals(box) and re.fullmatch(r'[+-]?[1-9]\d{0,2}[.,]\d{3}', t) and t[-4] != group:
        return None                                             # champ entier : « 1.000 », mille ou un ?
    v = plain_number(t, group)
    unit = box.suffix().strip().lower()
    if v is None and unit == 'mm':
        v = plain_length(t, group)
    elif v is None and not unit and t.lower().endswith('mm'):
        v = plain_number(t[:-2], group)
    return v


def paste(le) -> bool:
    """Coller dans un champ numérique : le nombre du presse-papiers, écrit comme le champ l'attend, à la place de la
    valeur (ou de la partie sélectionnée). True : fait, ou refusé et dit sous le champ ; False : à Qt (une simple ligne,
    un texte que le champ sait lire seul : « 120 % » en F2)."""
    from ..i18n import tr
    box = _box(le)
    text = QApplication.clipboard().text().strip()
    if box is None or not text or le.isReadOnly():
        return False
    le.setProperty(_LOST, None)
    shown = le.text()
    a = le.selectionStart() if le.hasSelectedText() else le.cursorPosition()
    b = a + len(le.selectedText())
    whole = not bare(box, shown[:a] + shown[b:])                # toute la valeur est remplacée
    group = box.locale().groupSeparator()
    v = read_pasted(box, text, group if group in (',', '.') else '')
    short = text if len(text) <= 24 else text[:23] + '…'
    if v is None:
        if whole and _state(le, text) == QValidator.State.Acceptable:
            return False
        tell(le, tr('« {0} » n’est pas un nombre : rien n’est collé').format(short))
        return True
    why = limit_text(box, v) if whole else ''                   # (un arrondi à plus de 1 % : refusé aussi)
    if why and (not box.minimum() <= v <= box.maximum() or abs(v - round(v, _decimals(box))) > 0.01 * abs(v)):
        tell(le, tr('« {0} » n’est pas collé.').format(short) + '\n' + why)
        return True
    new, piece = number_text(box, v), bare(box, text)
    if not whole and re.fullmatch(r'\d*[.,]?\d*', piece):       # un morceau : tel quel (« 05 » après « 12, » : 12,05)
        new = re.sub('[.,]', box.locale().decimalPoint(), piece)
    if not whole and _state(le, shown[:a] + new + shown[b:]) == QValidator.State.Invalid:
        tell(le, tr('« {0} » ne va pas à cet endroit : rien n’est collé').format(short))
        return True
    if whole:
        box.selectAll()
    le.insert(new)
    return True


def _paste_menu(menu) -> None:
    """« Coller » du menu du clic droit d'un champ numérique : comme Ctrl+V."""
    le = menu.parent()
    act = next((x for x in menu.actions() if x.objectName() == 'edit-paste'), None)
    if act is None or not isinstance(le, QLineEdit) or _box(le) is None:
        return
    act.triggered.disconnect()
    act.triggered.connect(lambda _=False: paste(le) or le.paste())


class NumberCells(QStyledItemDelegate):
    """Les cellules de nombres d'un tableau, lues comme un nombre collé (« 0,25 mm », « 1 250,5 », « 1,5° ») ; autre
    chose est refusé, et dit : la cellule garde sa valeur (avant, elle valait 0, ou sa rangée était laissée de côté sans
    un mot). `empty` : une cellule peut être vidée."""

    def __init__(self, table, empty: bool = False):
        super().__init__(table)
        self.empty = empty

    def setModelData(self, editor, model, index) -> None:        # noqa: N802 (API Qt)
        from ..core.calc import plain_length
        from ..i18n import tr
        text = editor.text().strip()
        v = plain_length(text.rstrip('° '))
        if v is not None:
            model.setData(index, f'{v:.10g}')
        elif not text and self.empty:
            model.setData(index, '')
        else:
            from PySide6.QtWidgets import QToolTip
            t = self.parent()
            QToolTip.showText(t.viewport().mapToGlobal(t.visualRect(index).bottomLeft()),
                              tr('« {0} » n’est pas un nombre : la valeur d’avant est gardée').format(text), t)


class NumericInputFilter(QObject):
    """Filtre d'événements de l'application (voir le module). Il voit passer tous les événements de tous les éléments —
    des dizaines de milliers à la construction d'une fenêtre — et chaque filtre posé sur l'application coûte un détour
    de Qt vers Python : les autres filtres permanents lui sont confiés (`share`), avec les genres d'événements qu'ils
    regardent."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.others: dict = {}                                      # genre → [filtre confié (référence faible)]

    def share(self, who: QObject, types) -> None:
        """`who.eventFilter` appelé pour les événements des genres `types`, avant ceux confiés plus tôt et avant ce
        filtre-ci : l'ordre de Qt (le dernier posé, le premier servi). Un filtre détruit s'oublie de lui-même."""
        ref = weakref.ref(who)
        for t in types:
            self.others[t] = [ref] + [r for r in self.others.get(t, ()) if r() is not None and r() is not who]

    def _others(self, refs: list, obj, ev) -> bool:
        for ref in tuple(refs):
            who = ref()
            if who is None or not isValid(who):
                continue
            try:
                if who.eventFilter(obj, ev):
                    return True
            except Exception:                                       # comme Qt : dite (journal), et le suivant est servi
                sys.excepthook(*sys.exc_info())
        return False

    def eventFilter(self, obj, ev) -> bool:                      # noqa: N802 (API Qt)
        t = ev.type()
        refs = self.others.get(t)
        if refs is not None and self._others(refs, obj, ev):
            return True
        if t not in _WATCHED:
            return False
        if t == _SHOW:                                              # une fenêtre de dialogue qui s'ouvre : son
            if not ev.spontaneous() and _own_dialog(obj):           # premier champ, toute sa valeur sélectionnée
                try:                                                # (demande du 27/11 ; pas au retour d'une
                    select_first_field(obj)                         # fenêtre réduite)
                except RuntimeError:                                # (un élément déjà détruit côté Qt : rien)
                    pass
            elif isinstance(obj, QMenu) and obj.objectName() == 'qt_edit_menu':
                _paste_menu(obj)
            return False
        if t == _POLISH:                                            # jamais de flèches (demande du 15/11)
            if isinstance(obj, QAbstractSpinBox) and obj.buttonSymbols() != _NO_BUTTONS:
                obj.setButtonSymbols(_NO_BUTTONS)
            if isinstance(obj, QAbstractSpinBox) and obj.focusPolicy() == Qt.FocusPolicy.WheelFocus \
                    and not keeps_arrows(obj):
                obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)      # la molette ne donne plus le focus au champ
            return False
        if t == _FOCUS_IN:
            le = numeric_editor(obj)
            if le is not None:                                      # entré au clic : toute la valeur au relâché
                le.setProperty('vd_click_select', ev.reason() == Qt.FocusReason.MouseFocusReason)
            return False
        if t == _WHEEL:                                             # la molette donne aussi le focus « souris » :
            le = numeric_editor(obj)                                # pas un clic, rien à sélectionner ensuite
            if le is not None:
                le.setProperty('vd_click_select', False)
            if isinstance(_field_of(obj), QAbstractSpinBox) and not keeps_arrows(obj):
                # la molette ne change plus une valeur : donnée à la zone qui défile (le formulaire) ; sans zone, ou
                # avec Ctrl, au parent du champ (plein écran translucide : son filtre zoome le dessin)
                field = _field_of(obj)
                area = _scroll_area_of(field)
                ctrl = bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
                target = area.viewport() if area is not None and not ctrl else field.parentWidget()
                if target is not None:
                    QApplication.sendEvent(target, ev)
                ev.accept()                                         # (Qt ne la propose plus aux parents)
                return True
            return False
        if t == _PRESS:                                             # vu par la fenêtre : avant que le bouton prenne le
            return isinstance(obj, QWindow) and _clicks_ok(ev)      # focus, et que le champ se vide de sa frappe
        if t == _RELEASE:
            le = numeric_editor(obj)
            if le is not None:
                le.setProperty(_LOST, None)                         # à la souris : une autre saisie commence
            if le is not None and le.property('vd_click_select'):
                le.setProperty('vd_click_select', False)            # le clic suivant place le curseur
                if not le.hasSelectedText():                        # une partie choisie en glissant : gardée
                    _select_value(le)
            return False
        if t == _DOUBLE:
            le = numeric_editor(obj)
            if le is not None:
                QTimer.singleShot(0, le.selectAll)              # après la sélection du mot par Qt
            return False
        if t == _KEY:
            le = numeric_editor(obj)
            if le is not None:
                le.setProperty('vd_click_select', False)            # au clavier : le clic suivant place le curseur
            if le is None or le.isReadOnly():
                return False
            box = _box(le)
            if box is not None and ev.key() in _LEAVE and not (ev.key() in _ARROWS and keeps_arrows(obj)) \
                    and not ev.modifiers() & _COMMAND and _leaving(box, le):
                return True                                         # la valeur gardée d'abord montrée
            if box is not None and ev.matches(QKeySequence.StandardKey.Paste):
                return paste(le)
            if box is not None and ev.key() not in _MODIFIERS \
                    and (not ev.text() or not ev.text().isprintable() or ev.modifiers() & _COMMAND):
                le.setProperty(_LOST, None)                         # corrigé, tout sélectionné : une autre saisie
            if ev.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not keeps_arrows(obj) \
                    and not ev.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
                move_field(obj, ev.key() == Qt.Key.Key_Down)        # ↑ ↓ : d'un champ à l'autre, jamais la valeur
                return True
            if ev.key() == Qt.Key.Key_Equal or ev.text() == '=':
                calculate(le)
                return True
            if box is not None and len(ev.text()) == 1 and not ev.modifiers() & _COMMAND:
                begun = _begins_calc(box, le, ev.text())
                if begun is not None:
                    calculate(le, begun=begun)                      # « 1/ » : la suite se tape dans le calcul
                    return True
            if box is not None and len(ev.text()) == 1 and ev.text() in _NUMBER_KEYS \
                    and not ev.modifiers() & _COMMAND and _typed(box, le, ev.text()):
                return True                                     # hors des limites du champ : dit, rien ne change
            if ev.key() in (Qt.Key.Key_Comma, Qt.Key.Key_Period) or ev.text() in (',', '.'):
                p = le.parentWidget()
                if isinstance(p, QAbstractSpinBox) and not isinstance(p, QDoubleSpinBox):
                    return True                                 # une date : pas de décimales
                sep = decimal_point(le)
                if sep not in le.text() or le.hasSelectedText() and sep in le.selectedText():
                    le.insert(sep)
                return True                                     # un seul séparateur, celui du champ
        return False


#: calculs précédents gardés (calculatrice des champs)
HISTORY_MAX = 15


def history(st) -> tuple[list[str], float | None]:
    """Calculs précédents (le plus récent d'abord) et dernier résultat, lus
    dans les réglages `st`."""
    h = st.value('calcul/historique', [])
    h = [h] if isinstance(h, str) else [x for x in (h or []) if isinstance(x, str)]
    try:
        ans = float(st.value('calcul/ans'))
    except (TypeError, ValueError):
        ans = None
    return h, ans


def _calc_parent(le: QLineEdit) -> QWidget:
    """La fenêtre dont dépend celle du calcul. Une cellule de tableau : son champ lui-même, sinon le tableau le ferme en
    perdant le focus et le résultat n'arrive nulle part (le chiffre déjà tapé restait)."""
    f = _field_of(le)
    p = f.parentWidget()
    return f if p is not None and isinstance(p.parentWidget(), QAbstractItemView) else le.window()


def ask_calc(parent, items: list, at: int | None = None) -> tuple[str, bool]:
    """Le calcul tapé dans une petite fenêtre, et si elle est validée : `items[0]` proposé (le curseur en `at` ; None :
    tout sélectionné, la frappe le remplace), puis les calculs précédents. La liste ne complète rien d'elle-même :
    « 1/2 » validé restait « 1/25 » quand un calcul précédent commençait ainsi."""
    from PySide6.QtWidgets import QComboBox, QInputDialog
    from ..i18n import tr
    dlg = QInputDialog(parent)
    dlg.setWindowTitle(tr('Calcul'))
    dlg.setLabelText(tr('Calcul (+ − * / ^, parenthèses, sqrt, sin, cos, tan en degrés, pi) ; '
                        'unités en mm : 2cm, 1in, 3/4", 1\'6", 10pt ; angles : 30°15\', '
                        'N45°E ; ans : dernier résultat ; la liste garde les calculs précédents'))
    dlg.setComboBoxItems(items)
    dlg.setComboBoxEditable(True)
    dlg.setTextValue(items[0])
    combo = dlg.findChild(QComboBox)
    if combo is not None and combo.lineEdit() is not None:
        combo.setCompleter(None)
        if at is not None:
            dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
            dlg.show()                                              # le focus arrive, qui sélectionne tout ; les
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)       # touches attendent
            combo.lineEdit().setCursorPosition(at)
    ok = bool(dlg.exec())
    text = dlg.textValue()
    dlg.deleteLater()
    return text, ok


def calculate(le: QLineEdit, expr: str | None = None, begun: tuple[str, int] | None = None) -> float | None:
    """Calcul pour le champ de `le` : l'expression (demandée si absente :
    la valeur actuelle proposée, ou `begun`, le calcul commencé dans le champ
    et la place du curseur ; puis les calculs précédents) ; le résultat
    devient la valeur du champ et le dernier résultat (« ans ») ; un calcul
    (pas un simple nombre) rejoint les calculs précédents."""
    from .. import portable
    from ..core.calc import evaluate, plain_number
    from ..i18n import tr
    p = le.parentWidget()
    box = p if isinstance(p, QAbstractSpinBox) else None
    st = portable.settings()
    hist, ans = history(st)
    if expr is None:
        cur = (bare(box, box.text()) if _box(le) is not None else le.text()).strip()
        special = box.specialValueText().strip() if box is not None else ''
        if special and box.text().strip() == special:
            cur = special                               # le texte spécial entier, sans rien y chercher
        cur, at = begun or (cur, None)
        expr, ok = ask_calc(_calc_parent(le), [cur] + [h for h in hist if h != cur], at)
        if not ok or not isValid(le):
            return None
        if special and box.value() == box.minimum() and expr.strip() == cur == special:
            return None                                 # le texte spécial validé tel quel (valeur de l'outil d'un
        #                                                 champ « 0 = l'outil », « libre »…) : rien de figé ni calculé
    try:
        v = plain_number(bare(box, expr)) if _box(le) is not None else None      # « 50 % », « 12 € », « 1 250,5 »
        if v is None:
            v = evaluate(expr, ans)
    except ValueError as ex:
        tell(le, str(ex))
        return None
    e = expr.strip()
    if plain_number(e if _box(le) is None else bare(box, e)) is None:     # un calcul, pas un simple nombre
        st.setValue('calcul/historique', ([e] + [h for h in hist if h != e])[:HISTORY_MAX])
    st.setValue('calcul/ans', v)
    if _box(le) is not None:
        le.setProperty(_LOST, None)
        kept = min(max(v, box.minimum()), box.maximum())
        box.setValue(kept if isinstance(box, QDoubleSpinBox) else int(round(kept)))
        if abs(v - box.value()) > 0.01 * abs(v):        # hors des limites du champ, ou arrondi à l'entier : dit
            tell(le, tr('Résultat du calcul : {0}').format(f'{v:.6g}'.replace('.', decimal_point(le)))
                 + '\n' + tr('Valeur gardée : {0}').format(box.text()) + ' (' + limit_text(box, v) + ')')
    elif box is not None and hasattr(box, 'setValue'):
        box.setValue(int(round(v)))
    else:
        le.setText(f'{v:.6g}'.replace('.', decimal_point(le)))
    return v


_FILTER: NumericInputFilter | None = None
_PENDING = False                                         # `_FILTER` créé, pas encore posé (`install_later`)


def install(app: QApplication | None = None) -> NumericInputFilter:
    """Pose le filtre sur l'application (une seule fois)."""
    global _FILTER, _PENDING
    app = app or QApplication.instance()
    if _FILTER is None:
        _FILTER = NumericInputFilter(app)
        app.installEventFilter(_FILTER)
    elif _PENDING:
        _PENDING = False
        app.installEventFilter(_FILTER)
        polish = QEvent(_POLISH)
        for w in app.allWidgets():                       # les champs déjà mis en forme sans lui
            if isinstance(w, QAbstractSpinBox) and w.testAttribute(Qt.WidgetAttribute.WA_WState_Polished):
                arrows = w.buttonSymbols()
                _FILTER.eventFilter(w, polish)
                if w.buttonSymbols() != arrows:          # sa largeur, retenue avec les flèches, se recalcule
                    QApplication.sendEvent(w, QEvent(QEvent.Type.StyleChange))
    return _FILTER


def install_later() -> NumericInputFilter:
    """Le filtre, posé par le prochain `install` : la fenêtre principale se construit sans lui (40 000 événements dont
    aucun n'est pour lui, sauf la mise en forme des champs, reprise à la pose : un dixième du lancement). Au plus tard,
    il est posé au premier tour de la boucle des événements."""
    global _FILTER, _PENDING
    if _FILTER is None:
        _FILTER = NumericInputFilter(QApplication.instance())
        _PENDING = True
        QTimer.singleShot(0, _FILTER, install)
    return _FILTER


def share(app: QApplication, who: QObject, types) -> None:
    """Pose le filtre `who` sur l'application, pour les seuls genres d'événements `types` : confié à celui des champs
    s'il y est (un seul détour vers Python par événement), sinon posé à part."""
    if _FILTER is None:
        app.installEventFilter(who)
    else:
        _FILTER.share(who, types)
