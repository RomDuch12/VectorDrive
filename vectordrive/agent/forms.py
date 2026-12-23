"""Les fenêtres de réglages, lues et remplies par l'assistant (demande du 23/12 : « assistant doit pouvoir utiliser un
outil qui ouvre une fenetre, comme transformer un filaire en contour fermé d'épaisseur donnée »).

Une seule voie pour toutes : les champs usuels (nombres, choix, cases, textes, onglets, listes) d'une fenêtre, nommés
comme à l'écran, rendus au modèle (`read`), vérifiés puis remplis (`check`, `fill`), et le bouton qui valide
(`ok_button`). `agent.windows.NoWindow` l'appelle pour les commandes de l'assistant.

Jamais lus, remplis ni validés :
- une question, une confirmation (Oui, Supprimer, Écraser, Remplacer…) : elle reste à l'utilisateur ;
- une fenêtre qui enregistre, exporte, imprime, ouvre un fichier, règle l'application (`REFUSED`, `_NOT_OK`) ;
- un champ de clé, de mot de passe, d'adresse ou de chemin : son nom seul est dit, « à l'utilisateur ».
Un chemin du poste, une adresse trouvés dans un texte sont remplacés par « … » (`scrub`)."""
from __future__ import annotations

import math
import re
import unicodedata

from PySide6.QtCore import QTimer, Qt

#: les fenêtres jamais remplies, même ouvertes par une commande permise : fichiers, programmes, réglages, polices
REFUSED = frozenset((
    'OptionsDialog', 'ExportDialog', 'PrintDialog', 'WriteWindow', 'BatDialog', 'QuotePageDialog', 'BatchDialog',
    'ThemeEditor', 'RibbonEditor', 'ShortcutsDialog', 'PanelsDialog', 'FileBrowser', 'NewsDialog', 'FontEditor',
    'AgentDialog', 'AppUpdateDialog', 'ButtonDialog', 'AddToMemory', 'BlackBoxDialog', 'PolicyDialog', 'KeepQuote',
    'InboxDialog', 'ReplyDialog', 'MailLogDialog', 'MailBatDialog', 'ImportChoiceDialog', 'ScriptDialog',
    'ToolLibraryDialog', 'CatalogsDialog', 'ToolImportDialog', 'ProductionDialog', 'FavoritesDialog', 'QFontDialog',
    'CommandSearch', 'CamSettingsWindow', 'WorkspaceDialog', 'TemplateEditor', 'StepGenDialog',
    'SketchEditor', 'PresetsDialog'))
#: un bouton qui ne valide pas des réglages : il écrit, ouvre, efface, ou répond à une question
_NOT_OK = re.compile(r'\b(enregistr|export|imprim|ecri|ouvr|parcour|ferm|envoy|install|supprim|ecras|effac|remplacer l|'
                     r'abandon|oui\b|non\b|sav|print|writ|open|brows|clos|send|delet|overwrit|eras|discard|yes\b|no\b)')
#: un champ que l'assistant ne lit ni ne remplit
_PRIVATE = re.compile(r'\b(api|mots? de passe|password|secret|token|jeton|identifiant|'
                      r'dossiers?|fichiers?|chemins?|repertoires?|paths?|folders?|files?|director(y|ies)|adresses?|'
                      r'address(es)?|urls?|sites?|serveurs?|servers?|e-?mails?|mails?|courriels?|telephones?|phones?|'
                      r'iban|cles?|keys?)\b')
_PATH = re.compile(r'(?:[A-Za-z]:[\\/]|\\\\[^\s\\]|(?<![\w.])~?/(?:home|Users|mnt|var|tmp|etc|opt)/)[^\n"«»<>|;]*')
_LINK = re.compile(r'\b(?:https?|ftp|file)://\S+|\bwww\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+')
_UNITS = re.compile(r'\s*\((?:mm|°|%|mm/min|tr/min)\)\s*$')
MAX_CHOICES = 40
MAX_TEXT = 2000
MAX_NAME = 90
#: une borne au-delà n'en est pas une : pas dite
_WIDE = 99999


def scrub(text) -> str:
    """`text` sans chemin du poste, adresse ni lien."""
    return _LINK.sub('…', _PATH.sub('…', str(text or '')))


def flat(text) -> str:
    """Pour comparer deux noms : sans casse, accents, apostrophe typographique, espaces doubles ni « : » final."""
    t = unicodedata.normalize('NFKD', str(text or '').replace('’', "'").replace('…', ''))
    return ' '.join(''.join(c for c in t if not unicodedata.combining(c)).casefold().split()).rstrip(' :')


def _name(text) -> str:
    from .windows import plain
    return scrub(plain(text, MAX_NAME)).rstrip(' :')


class Field:
    """Un champ : `kind` 'number', 'integer', 'boolean', 'choice', 'choices' (plusieurs), 'text' ou 'tab'."""

    def __init__(self, w, kind: str, name: str, buttons=None):
        self.w, self.kind, self.name, self.buttons = w, kind, name, buttons or []

    # --- l'état ---------------------------------------------------------------------------------------
    def shown(self, dlg) -> bool:
        """Montré, ou seulement dans un onglet qui n'est pas devant."""
        from PySide6.QtWidgets import QStackedWidget, QTabWidget
        for b in self.buttons or [self.w]:
            x = b
            while x is not None and x is not dlg:
                up = x.parentWidget()
                if x.isHidden() and not (isinstance(up, QStackedWidget) and isinstance(up.parentWidget(), QTabWidget)):
                    break
                x = up
            else:
                return True
        return False

    def enabled(self) -> bool:
        return any(b.isEnabled() for b in self.buttons) if self.buttons else self.w.isEnabled()

    def choices(self) -> list:
        """[(texte, choisissable)] dans l'ordre."""
        from .windows import plain
        w = self.w
        if self.buttons:
            return [(_name(b.text()), b.isEnabled()) for b in self.buttons]
        if self.kind == 'tab':
            return [(_name(w.tabText(i)), w.isTabEnabled(i)) for i in range(w.count())]
        if hasattr(w, 'itemText'):                       # une liste déroulante
            model = w.model()
            return [(scrub(plain(w.itemText(i))), bool(model.flags(model.index(i, w.modelColumn()))
                                                       & Qt.ItemFlag.ItemIsEnabled)) for i in range(w.count())]
        return [(scrub(plain(w.item(i).text())), bool(w.item(i).flags() & Qt.ItemFlag.ItemIsEnabled))
                for i in range(w.count())]

    def _checks(self) -> bool:
        """Une liste à cases."""
        return any(self.w.item(i).flags() & Qt.ItemFlag.ItemIsUserCheckable
                   and self.w.item(i).data(Qt.ItemDataRole.CheckStateRole) is not None for i in range(self.w.count()))

    def value(self):
        w, k = self.w, self.kind
        if self.buttons:
            return next((_name(b.text()) for b in self.buttons if b.isChecked()), '')
        if k == 'boolean':
            return bool(w.isChecked())
        if k in ('number', 'integer'):
            return round(w.value(), w.decimals()) if k == 'number' else int(w.value())
        if k == 'tab':
            return _name(w.tabText(w.currentIndex()))
        if k == 'choices':
            on = Qt.CheckState.Checked
            return [scrub(w.item(i).text()) for i in range(w.count())
                    if (w.item(i).checkState() == on if self._checks() else w.item(i).isSelected())]
        if k == 'choice':
            if hasattr(w, 'currentText'):
                return scrub(w.currentText())
            return scrub(w.currentItem().text()) if w.currentItem() is not None else ''
        return scrub(w.text() if hasattr(w, 'text') else w.toPlainText())[:MAX_TEXT]

    def describe(self) -> dict:
        w, k = self.w, self.kind
        out = {'name': self.name, 'type': k, 'value': self.value()}
        if k in ('number', 'integer'):
            unit = (getattr(w, 'suffix', str)() or '').strip()
            if unit:
                out['unit'] = unit
            lo, hi = w.minimum(), w.maximum()
            if abs(lo) < _WIDE:
                out['min'] = lo
            if abs(hi) < _WIDE:
                out['max'] = hi
            special = getattr(w, 'specialValueText', str)()
            if special:                                  # « auto » à la valeur la plus basse
                out['at_min'] = scrub(special)
        elif k in ('choice', 'choices', 'tab'):
            every = [t for t, on in self.choices() if on and t]
            out['choices'] = every[:MAX_CHOICES]
            if len(every) > MAX_CHOICES:
                out['more_choices'] = len(every) - MAX_CHOICES
            if k == 'choice' and getattr(w, 'isEditable', bool)():
                out['free'] = True
        if not self.enabled():
            out['inactive'] = True
        return out

    # --- la valeur demandée -----------------------------------------------------------------------------
    def _pick(self, v):
        """Le rang du choix `v` (son texte ; sans casse ni accents ; un seul commence ainsi) ; lève ValueError."""
        if not isinstance(v, str):
            raise ValueError('expects one of its choices, as text')
        every, want = self.choices(), flat(v)
        names = [flat(t) for t, _on in every]
        hit = [i for i, t in enumerate(names) if t == want]
        if not hit and want:
            hit = [i for i, t in enumerate(names) if t.startswith(want)]
        if not hit or len(hit) > 1 and names[hit[0]] != want:
            near = [t for (t, on), f in zip(every, names) if on and t and (not want or want in f)]
            near = near or [t for t, on in every if on and t]
            raise ValueError(f'"{scrub(v)[:80]}" is not one of its choices: ' + ' | '.join(near[:MAX_CHOICES]))
        if not every[hit[0]][1]:
            raise ValueError(f'the choice "{every[hit[0]][0]}" is not available now')
        return hit[0]

    def check(self, v):
        """Lève ValueError si `v` n'est pas une valeur de ce champ (type, bornes, choix) ; ne change rien."""
        k, w = self.kind, self.w
        if k == 'boolean':
            if not isinstance(v, bool):
                raise ValueError('expects true or false')
        elif k in ('number', 'integer'):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) \
                    or k == 'integer' and v != int(v):
                raise ValueError('expects ' + ('a number' if k == 'number' else 'a whole number'))
            if not w.minimum() - 1e-9 <= v <= w.maximum() + 1e-9:
                raise ValueError(f'{v:g} is out of range ({w.minimum():g} to {w.maximum():g})')
            if k == 'number' and v and not round(v, w.decimals()):
                raise ValueError(f'{v:g} is too small: the field keeps {w.decimals()} decimals')
        elif k == 'text' or k == 'choice' and getattr(w, 'isEditable', bool)():
            if not isinstance(v, str) or len(v) > MAX_TEXT:
                raise ValueError(f'expects a text of at most {MAX_TEXT} characters')
            if scrub(v) != v:
                raise ValueError('a path or an address is never typed in a window')
            if '\n' in v and hasattr(w, 'maxLength'):
                raise ValueError('expects a single line')
            if hasattr(w, 'maxLength') and len(v) > w.maxLength():
                raise ValueError(f'at most {w.maxLength()} characters')
        elif k == 'choices':
            if not isinstance(v, list):
                raise ValueError('expects a list of its choices')
            for x in v:
                self._pick(x)
        else:
            self._pick(v)

    def set(self, v) -> None:
        w, k = self.w, self.kind
        if self.buttons:
            b = self.buttons[self._pick(v)]
            if not b.isChecked():
                b.click()                                # comme à la souris : ses signaux
        elif k == 'boolean':
            if w.isChecked() != v:
                w.click() if hasattr(w, 'click') else w.setChecked(v)
        elif k == 'number':
            w.setValue(float(v))
        elif k == 'integer':
            w.setValue(int(v))
        elif k == 'tab':
            w.setCurrentIndex(self._pick(v))
        elif k == 'choices':
            ranks = {self._pick(x) for x in v}
            for i in range(w.count()):
                if self._checks():
                    w.item(i).setCheckState(Qt.CheckState.Checked if i in ranks else Qt.CheckState.Unchecked)
                else:
                    w.item(i).setSelected(i in ranks)
        elif k == 'choice':
            try:
                i = self._pick(v)
            except ValueError:
                if not getattr(w, 'isEditable', bool)():
                    raise
                w.setEditText(v)
                return
            if hasattr(w, 'setCurrentIndex'):
                w.setCurrentIndex(i)
                w.activated.emit(i)                      # certaines fenêtres n'écoutent que le choix à la main
            else:
                w.setCurrentRow(i)
        elif hasattr(w, 'setText'):
            w.setText(v)
            w.textEdited.emit(v)
            w.editingFinished.emit()
        else:
            w.setPlainText(v)

    def holds(self, v) -> bool:
        """Le champ garde-t-il ce qui a été demandé (à l'arrondi près) ?"""
        now = self.value()
        if self.kind == 'number':
            return abs(now - v) <= 0.5 * 10 ** -self.w.decimals() + 1e-9
        if self.kind == 'choices':
            return {flat(x) for x in now} == {flat(self.choices()[self._pick(x)][0]) for x in v}
        if self.kind in ('choice', 'tab'):
            try:
                return flat(now) == flat(self.choices()[self._pick(v)][0])
            except ValueError:
                return now == v
        if self.kind == 'text':
            return now == v and getattr(self.w, 'hasAcceptableInput', lambda: True)()
        return now == v


# --- les champs d'une fenêtre ---------------------------------------------------------------------------
def _labels(layout, above: str, out: dict, host) -> None:
    """{champ : son libellé} en suivant les mises en page de `host` : la ligne d'un formulaire, le texte juste avant.
    Jamais `itemAt` : l'objet rendu survit à la fenêtre détruite, et un autre prend plus tard sa place en mémoire."""
    from PySide6.QtWidgets import QCheckBox, QFormLayout, QGridLayout, QLabel, QLayout, QWidget

    def inside(x, name):
        if isinstance(x, QLayout):
            _labels(x, name, out, host)
            return
        out.setdefault(x, name)
        if x.layout() is not None and not hasattr(x, 'setTitle'):
            _labels(x.layout(), name, out, x)

    kids = host.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
    mine = [(layout.indexOf(x), x) for x in kids + [c for c in layout.children() if isinstance(c, QLayout)]]
    mine = sorted(((i, x) for i, x in mine if i >= 0), key=lambda e: e[0])
    if isinstance(layout, QFormLayout):
        labels = [layout.labelForField(x) for _i, x in mine]
        for (_i, x), lab in zip(mine, labels):
            if isinstance(x, QLabel) or any(x is y for y in labels):
                continue
            inside(x, (lab.text() if isinstance(lab, (QLabel, QCheckBox)) else '') or above)
        return
    rows = [[x for _i, x in mine]]
    if isinstance(layout, QGridLayout):
        cells: dict = {}
        for i, x in mine:
            r, c, _rs, _cs = layout.getItemPosition(i)
            cells.setdefault(r, []).append((c, i, x))
        rows = [[x for _c, _i, x in sorted(cells[r], key=lambda e: e[:2])] for r in sorted(cells)]
    for row in rows:
        last = ''
        for x in row:
            if isinstance(x, QLabel):
                t = _name(x.text())
                if any(c.isalpha() for c in t) and not re.fullmatch(r'(mm|mm/min|tr/min)', t):
                    last = t if len(t) > 3 or not above else f'{_name(above)} {t}'
                continue
            inside(x, last or above)


def _section(w, dlg) -> str:
    """Le titre du cadre, ou de l'onglet, où est `w`."""
    from PySide6.QtWidgets import QGroupBox, QTabWidget
    x = w.parentWidget()
    while x is not None and x is not dlg:
        if isinstance(x, QGroupBox) and x.title():
            return _name(x.title())
        tabs = x.parentWidget().parentWidget() if x.parentWidget() is not None else None
        if isinstance(tabs, QTabWidget) and tabs.indexOf(x) >= 0:
            return _name(tabs.tabText(tabs.indexOf(x)))
        x = x.parentWidget()
    return ''


def tab_of(w, dlg):
    """(onglets, rang) où est `w` ; None hors d'un onglet."""
    from PySide6.QtWidgets import QTabWidget
    x = w
    while x is not None and x is not dlg:
        up = x.parentWidget()
        tabs = up.parentWidget() if up is not None else None
        if isinstance(tabs, QTabWidget) and tabs.indexOf(x) >= 0:
            return tabs, tabs.indexOf(x)
        x = up
    return None


def fields(dlg) -> tuple:
    """([Field…], [noms des champs laissés à l'utilisateur]) de la fenêtre `dlg`."""
    from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QCheckBox,
                                   QComboBox, QDialogButtonBox, QDoubleSpinBox, QGroupBox, QInputDialog, QLabel,
                                   QLineEdit, QListWidget, QPlainTextEdit, QRadioButton, QScrollBar, QSlider, QSpinBox,
                                   QTabWidget, QTextEdit, QWidget)
    names: dict = {}
    if dlg.layout() is not None:
        _labels(dlg.layout(), '', names, dlg)
    for w in dlg.findChildren(QWidget):
        if w.layout() is not None and (w not in names or hasattr(w, 'setTitle')):
            _labels(w.layout(), '', names, w)
    for lab in dlg.findChildren(QLabel):
        if lab.buddy() is not None:
            names[lab.buddy()] = lab.text()
    out, private, groups, taken = [], [], {}, []
    whole = (QAbstractSpinBox, QComboBox, QAbstractItemView, QDialogButtonBox, QPlainTextEdit, QTextEdit)
    for w in dlg.findChildren(QWidget):
        up = w.parentWidget()
        while up is not None and up is not dlg and not isinstance(up, whole):
            up = up.parentWidget()
        if up is not dlg or w.window() is not dlg:       # le champ de saisie d'un nombre, la liste d'un choix
            continue
        kind = None
        if isinstance(w, QTabWidget):
            if w.count() > 1:
                out.append(Field(w, 'tab', 'tab'))
            continue
        if isinstance(w, QRadioButton) or isinstance(w, QAbstractButton) and w.isCheckable() and (
                w.autoExclusive() or w.group() is not None and w.group().exclusive()):
            key = w.group() if w.group() is not None else w.parentWidget()
            if key in groups:
                groups[key].buttons.append(w)
                continue
            groups[key] = f = Field(w, 'choice', _name(names.get(w, '')) or _section(w, dlg) or 'choice', [w])
            out.append(f)
            continue
        if isinstance(w, QCheckBox) or isinstance(w, QGroupBox) and w.isCheckable() \
                or isinstance(w, QAbstractButton) and w.isCheckable():
            kind = 'boolean'
            name = (w.title() if isinstance(w, QGroupBox) else w.text()) or names.get(w) or w.toolTip()
        elif isinstance(w, QDoubleSpinBox):
            kind = 'number'
        elif isinstance(w, QSpinBox) or isinstance(w, QSlider) and not isinstance(w, QScrollBar):
            kind = 'integer'
        elif isinstance(w, QComboBox):
            kind = 'choice'
        elif isinstance(w, QListWidget):
            kind = 'choice' if w.selectionMode() == QAbstractItemView.SelectionMode.SingleSelection else 'choices'
        elif isinstance(w, (QLineEdit, QPlainTextEdit, QTextEdit)):
            kind = 'text' if not w.isReadOnly() else None
        elif isinstance(w, QAbstractItemView) and not isinstance(w.parentWidget(), QAbstractSlider):
            private.append((_name(names.get(w, '')) or 'table') + ' (table)')
        if kind is None:
            continue
        if kind != 'boolean':
            name = names.get(w) or getattr(w, 'placeholderText', str)() or _section(w, dlg) or w.accessibleName() \
                or w.toolTip()
        name = _name(name) or 'field'
        f = Field(w, kind, name)
        if kind == 'choice' and isinstance(w, QListWidget) and f._checks():
            f.kind = 'choices'
        if _is_private(f, w):
            private.append(name)
            continue
        out.append(f)
    if isinstance(dlg, QInputDialog):                    # elle garde cachés les champs des autres saisies
        out = [f for f in out if f.shown(dlg)]
    out.sort(key=lambda f: (tab_of(f.w, dlg) or (None, -1))[1])      # (les pages d'un onglet : dans leur ordre)
    for f in out:                                        # deux du même nom : leur cadre, puis un numéro
        if sum(flat(g.name) == flat(f.name) for g in out) > 1 and f.kind != 'tab':
            taken.append((f, _section(f.w, dlg)))
    for f, where in taken:
        if where and flat(where) != flat(f.name):
            f.name = f'{where} › {f.name}'
    seen: dict = {}
    for f in sorted(out, key=lambda f: not f.shown(dlg)):          # les montrés d'abord : ils gardent leur nom
        n = seen[flat(f.name)] = seen.get(flat(f.name), 0) + 1
        if n > 1:
            f.name += f' ({n})'
    return out, private


def _is_private(f: Field, w) -> bool:
    """Un champ de clé, de mot de passe, de chemin ou d'adresse, d'après son nom ou ce qu'il contient."""
    if f.kind not in ('text', 'choice', 'choices'):
        return False
    if getattr(w, 'echoMode', None) is not None and w.echoMode() != w.EchoMode.Normal:
        return True
    about = ' '.join((f.name, getattr(w, 'placeholderText', str)(), w.accessibleName(),
                      re.sub(r'[_-]', ' ', w.objectName())))
    if _PRIVATE.search(flat(about)) and (f.kind == 'text' or getattr(w, 'isEditable', bool)()):
        return True
    raw = w.text() if hasattr(w, 'text') else w.toPlainText() if hasattr(w, 'toPlainText') else \
        w.currentText() if hasattr(w, 'currentText') else ''
    texts = [raw] + ([w.itemText(i) for i in range(w.count())] if hasattr(w, 'itemText') else
                     [w.item(i).text() for i in range(w.count())] if hasattr(w, 'item') else [])
    return any(scrub(t) != t for t in texts)


def ok_button(dlg):
    """Le bouton qui valide la fenêtre (OK, Appliquer, Créer…) ; None : aucun, ou il fait autre chose que valider des
    réglages (enregistrer, ouvrir, supprimer, répondre Oui)."""
    from PySide6.QtWidgets import QDialogButtonBox, QPushButton
    from .windows import plain
    role = QDialogButtonBox.ButtonRole
    found = []
    for box in dlg.findChildren(QDialogButtonBox):
        if box.window() is dlg:
            found += [b for b in box.buttons() if box.buttonRole(b) in (role.AcceptRole, role.YesRole)]
            found += [b for b in box.buttons() if box.buttonRole(b) == role.ApplyRole]
    if not found:
        every = [b for b in dlg.findChildren(QPushButton) if b.window() is dlg and not b.isHidden()]
        found = [b for b in every if b.isDefault()] or [
            b for b in every if re.match(r'(ok|valider|appliquer|creer|ajouter|inserer|poser)\b', flat(b.text()))]
    b = next((b for b in found if isinstance(b, QPushButton) and b.isDefault()), found[0] if found else None)
    return None if b is None or _NOT_OK.search(flat(plain(b.text()))) else b


def why_not(dlg) -> str:
    """'' si l'assistant peut remplir et valider `dlg` ; sinon pourquoi : 'refused' (fichiers, réglages de
    l'application), 'question' (une confirmation, un avis, rien à remplir)."""
    from PySide6.QtWidgets import QColorDialog, QDialog, QFileDialog, QFontDialog, QMessageBox, QWizard
    if not isinstance(dlg, QDialog) or isinstance(dlg, QMessageBox):
        return 'question'
    if isinstance(dlg, (QFileDialog, QFontDialog, QColorDialog, QWizard)) \
            or any(c.__name__ in REFUSED for c in type(dlg).__mro__):
        return 'refused'
    if ok_button(dlg) is None or not fields(dlg)[0]:
        return 'question'
    return ''


def read(dlg) -> dict:
    """La fenêtre pour le modèle : ses champs montrés, ceux qui paraissent selon les choix, ceux de l'utilisateur."""
    every, private = fields(dlg)
    out = {'fields': []}
    for f in every:
        if f.shown(dlg):
            d = f.describe()
            at = tab_of(f.w, dlg)
            if at is not None and f.kind != 'tab':
                d['tab'] = _name(at[0].tabText(at[1]))
            out['fields'].append(d)
    hidden = [f.name for f in every if not f.shown(dlg)]
    if hidden:
        out['appear_with_other_choices'] = hidden[:MAX_CHOICES]
    if private:
        out['left_to_the_user'] = private[:20]
    out['ok_button'] = _name(ok_button(dlg).text())
    return out


def pointed(dlg) -> str:
    """Le champ que la fenêtre montre après un refus (il a le clavier et une bulle : « Choisir l'outil ») ; ''."""
    from .windows import plain
    w = dlg.focusWidget()
    f = next((f for f in fields(dlg)[0] if f.w is w), None)
    return f'{f.name}: {scrub(plain(w.toolTip()))}' if f is not None and w.toolTip() else ''


def _find(every: list, name) -> Field:
    want = flat(name)
    for same in (lambda f: flat(f.name) == want, lambda f: flat(_UNITS.sub('', f.name)) == flat(_UNITS.sub('', name)),
                 lambda f: want and flat(f.name).startswith(want)):
        hit = [f for f in every if same(f)]
        if len(hit) == 1:
            return hit[0]
    raise ValueError(f'no field "{scrub(name)[:80]}"' if not hit else f'"{scrub(name)[:80]}": several fields')


def fill(dlg, values: dict) -> tuple:
    """Remplit `dlg` ; rend ([refus…], {champ : valeur gardée}). Un refus : la fenêtre est à refermer sans valider.
    Tout est vérifié avant le premier changement ; les choix et les cases d'abord (ils peuvent montrer, activer ou
    remettre d'autres champs), puis tout est relu."""
    every, _private = fields(dlg)
    todo, bad = [], []
    for name, v in values.items():
        try:
            f = _find(every, name)
            f.check(v)
            if any(g is f for g, _v in todo):
                raise ValueError('given twice')
            todo.append((f, v))
        except ValueError as ex:
            bad.append(f'{scrub(name)[:80]}: {ex}')
    if bad:
        return bad, {}
    if not any(f.kind == 'tab' for f, _v in todo):       # des champs d'un seul autre onglet : c'est lui qu'on veut
        at = {tab_of(f.w, dlg) for f, _v in todo} - {None}
        if len(at) == 1:
            tabs, i = at.pop()
            tab = next((f for f in every if f.w is tabs), None)
            if tab is not None and tabs.currentIndex() != i:
                todo.insert(0, (tab, _name(tabs.tabText(i))))
    order = {'tab': 0, 'choice': 1, 'boolean': 2}
    todo.sort(key=lambda x: order.get(x[0].kind, 3))
    for f, v in todo:
        try:
            if not f.enabled() or not f.shown(dlg):
                raise ValueError('has no effect with the other choices of the window (inactive)')
            f.set(v)
        except ValueError as ex:
            bad.append(f'{f.name}: {ex}')
    for f, v in todo:
        if not bad and not f.holds(v):
            bad.append(f'{f.name}: the window does not keep {v!r} (it shows {f.value()!r})')
    return bad, {f.name: f.value() for f, _v in todo}


def pending(dlg) -> bool:
    """Un aperçu, un calcul différé de la fenêtre attend encore (un minuteur court)."""
    return any(t.isActive() and t.isSingleShot() and t.interval() <= 1500 for t in dlg.findChildren(QTimer))
