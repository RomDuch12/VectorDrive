"""Le panneau « Guide des commandes » (F1) et ses outils (demande du 22/12 : « Outils navigation dans F1 ») :

- recherche sans accents ni casse : nombre, suivant (Entrée), précédent (Maj + Entrée) ; Échap efface la recherche, puis
  rend la main au dessin ;
- sommaire repliable (onglet du ruban, puis groupe) ; retour et suite entre les endroits lus ; retour en haut ;
- texte plus grand ou plus petit (aussi Ctrl + molette), retenu ;
- une commande cliquée est montrée dans le ruban — onglet ouvert, bouton entouré — sans être lancée.

Le texte vient de `ui/guide.py` ; il est relu à chaque apparition du panneau."""
from __future__ import annotations

import bisect
import html
import unicodedata

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QSplitter, QTextBrowser, QTextEdit,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from shiboken6 import isValid

from .. import __version__
from ..i18n import tr
from . import guide as G
from .trochoidal_guide import Pages
from .ribbon import RibbonGroup

#: réglages : écart de la taille du texte (points), sommaire montré
SIZE, TOC = 'guide/taille', 'guide/sommaire'
SIZES = (-3, 12)
#: résultats surlignés de part et d'autre de celui qu'on lit (une lettre seule en a des milliers)
AROUND = 200
#: temps du cadre autour d'un bouton montré : battements de 350 ms
BEAT_MS, BEATS = 350, 16
_FLAT = {'œ': 'oe', 'æ': 'ae', '’': "'", '\u2011': '-'}


def fold_map(text: str) -> tuple[str, list]:
    """(texte sans accents ni casse, position d'origine de chacun de ses caractères, plus la fin). Les positions sont
    celles de Qt : un caractère hors du plan de base en compte deux."""
    out, at, pos = [], [], 0
    for c in text:
        flat = _FLAT.get(c.lower()) or unicodedata.normalize('NFKD', c).lower()
        for f in flat:
            if not unicodedata.combining(f):
                out.append(' ' if f.isspace() and f != '\n' else f)
                at.append(pos)
        pos += 2 if ord(c) > 0xFFFF else 1
    return ''.join(out), at + [pos]


def find_all(folded: str, at: list, query: str) -> list:
    """Les endroits (début, fin) du texte plié qui portent `query`, sans se recouvrir."""
    q = ' '.join(fold_map(query)[0].split())
    out, i = [], folded.find(q) if q else -1
    while i >= 0:
        out.append((at[i], at[i + len(q)]))
        i = folded.find(q, i + len(q))
    return out


class Glow(QWidget):
    """Un cadre qui bat autour d'un bouton du ruban, quelques secondes ; la souris passe au travers."""

    def __init__(self, button, ribbon):
        super().__init__(button)
        self.ribbon, self.beat = ribbon, 0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        button.clicked.connect(self.stop)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.step)
        self.timer.start(BEAT_MS)
        self.setGeometry(button.rect())
        self.show()
        self.raise_()

    def step(self) -> None:
        self.beat += 1
        if self.beat >= BEATS and not (self.ribbon.collapsed and self.ribbon.underMouse()):
            self.stop()                                  # ruban plié, la souris dessus : il attend qu'elle le quitte
            return
        self.setGeometry(self.parentWidget().rect())     # le bouton a pu changer de taille
        self.update()

    def stop(self) -> None:
        self.timer.stop()
        self.hide()
        self.ribbon.peek(False)
        self.deleteLater()

    def paintEvent(self, _ev) -> None:                   # noqa: N802 (API Qt)
        from .theme import current
        c = QColor(current().colors['icon_accent'])
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(c, 3))
        c.setAlpha(70 if self.beat % 2 == 0 and self.beat < 8 else 0)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 4, 4)
        p.end()


def _source(act):
    """La commande de la fenêtre derrière celle d'un onglet à soi (`RelayAction`)."""
    return getattr(act, 'src', act)


def places(win, act, page=None, title: str = '') -> list:
    """Les boutons de `act` dans le ruban : [(montré ?, onglet, groupe, bouton)] — les montrés d'abord, et parmi eux
    celui de l'onglet `page` et du groupe `title`."""
    r, out = win.ribbon, []
    for i in range(r.count()):
        p = r.widget(i).widget()
        for g in p.findChildren(RibbonGroup):
            for b in g.buttons():
                if _source(b.defaultAction()) is _source(act):
                    shown = r.isTabVisible(i) and not g.isHidden() and not b.isHidden()
                    out.append((not shown, p is not page, g.title.text() != title, len(out), i, g, b))
    out.sort(key=lambda t: t[:4])
    return [(not t[0], t[4], t[5], t[6]) for t in out]


def reveal(win, act, page=None, title: str = '') -> tuple:
    """La commande montrée dans le ruban, sans la lancer : (cadre posé ou None, phrase qui dit où elle est ou pourquoi
    elle n'y paraît pas)."""
    name, r = act.text().replace('&', ''), win.ribbon
    found = places(win, act, page, title)
    if not found:
        keys = G._keys(act)
        return None, (tr('« {0} » n’a pas de bouton dans le ruban. Raccourci : {1}').format(name, keys) if keys
                      else tr('« {0} » n’a pas de bouton dans le ruban').format(name))
    shown, i, g, b = found[0]
    tab = r.tabText(i)
    where = tr('« {0} » : onglet {1}, groupe {2}').format(name, tab, g.title.text())
    if not shown:
        if not b.defaultAction().isVisible():
            why = tr('bouton caché en ce moment')
        elif r.mode_filter is not None and not r.mode_filter(b.defaultAction()):
            why = tr('montré en mode Expert')
        elif not r.isTabVisible(i) and '3D' in tab and win.view_mode() != '3d':
            why = tr('onglet montré en 3D')
        elif not r.isTabVisible(i) and '2D' in tab and win.view_mode() == '3d':
            why = tr('onglet montré en 2D')
        else:
            why = tr('onglet caché en ce moment')
        return None, f'{where} ({why})'
    r.setCurrentIndex(i)
    r.peek(True)
    r.fit_current()                                      # l'onglet à sa largeur avant d'y faire défiler le bouton
    r.widget(i).ensureWidgetVisible(b, 30, 0)
    return Glow(b, r), where


class _Edit(QLineEdit):
    """Le champ de recherche : Entrée, Maj + Entrée et Échap sont à lui avant d'être des raccourcis de la fenêtre."""

    KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape)

    def __init__(self, panel):
        super().__init__()
        self.panel = panel

    def event(self, ev) -> bool:
        if ev.type() == QEvent.Type.ShortcutOverride and ev.key() in self.KEYS:
            ev.accept()
            return True
        return super().event(ev)

    def keyPressEvent(self, ev) -> None:                 # noqa: N802 (API Qt)
        if ev.key() == Qt.Key.Key_Escape:
            if self.text():
                self.clear()
            else:
                self.panel.to_drawing()
        elif ev.key() in self.KEYS:
            self.panel.step(-1 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
        else:
            super().keyPressEvent(ev)


class _Page(Pages):
    """Le texte : Ctrl + molette change sa taille (retenue), Alt + flèches vont d'un endroit lu à l'autre."""

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setOpenLinks(False)
        self.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def wheelEvent(self, ev) -> None:                    # noqa: N802 (API Qt)
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            d = ev.angleDelta().y()
            if d:
                self.panel.resize_text(1 if d > 0 else -1)
            ev.accept()
            return
        super().wheelEvent(ev)

    def backward(self) -> None:
        self.panel.walk(-1)

    def forward(self) -> None:
        self.panel.walk(1)


class GuidePanel(QWidget):
    """Le guide, relu à chaque apparition du panneau (ruban changé, raccourci changé) ; pareil : la page lue reste."""

    def __init__(self, win):
        super().__init__()
        self.win, self.text = win, ''
        self.parts: list = []
        self.links: list = []                            # (commande, page du ruban, groupe) des noms cliquables
        self.matches: list = []
        self.current = -1
        self.trail, self.step_at = [], 0                 # endroits lus, et rang de celui où l'on est
        self.glow = None
        self._look = None                                # couleurs et taille du texte affiché
        self._fold = ('', [0])
        self.setMinimumWidth(120)
        self.edit = _Edit(self)
        self.edit.setPlaceholderText(tr('Chercher…'))
        self.edit.setClearButtonEnabled(True)
        self.edit.setMinimumWidth(50)
        self.edit.textChanged.connect(lambda _t: self.search())
        self.count = QLabel('')
        self.prev_btn = self._button('▲', tr('Résultat précédent (Maj + Entrée)'), lambda: self.step(-1))
        self.next_btn = self._button('▼', tr('Résultat suivant (Entrée)'), lambda: self.step(1))
        self.toc_btn = self._button('☰', tr('Sommaire : le montrer ou le cacher'), None)
        self.toc_btn.setCheckable(True)
        self.back_btn = self._button('◀', tr('Revenir à l’endroit lu avant'), lambda: self.walk(-1))
        self.fwd_btn = self._button('▶', tr('Aller à l’endroit lu après'), lambda: self.walk(1))
        self.top_btn = self._button('↑', tr('Retour en haut'), lambda: self.go(0))
        self.small_btn = self._button('A−', tr('Texte plus petit (Ctrl + molette)'), lambda: self.resize_text(-1))
        self.big_btn = self._button('A+', tr('Texte plus grand (Ctrl + molette)'), lambda: self.resize_text(1))
        find, tools = QHBoxLayout(), QHBoxLayout()
        for w in (self.edit, self.count, self.prev_btn, self.next_btn):
            find.addWidget(w, 1 if w is self.edit else 0)
        for w in (self.toc_btn, self.back_btn, self.fwd_btn, self.top_btn, None, self.small_btn, self.big_btn):
            tools.addStretch(1) if w is None else tools.addWidget(w)
        self.toc = QTreeWidget()
        self.toc.setHeaderHidden(True)
        self.toc.setIndentation(14)
        self.toc.setMinimumHeight(60)
        self.toc.itemClicked.connect(lambda it, _c: self._toc_go(it))
        self.toc.itemActivated.connect(lambda it, _c: self._toc_go(it))
        self.page = _Page(self)
        self.page.setMinimumHeight(80)
        self.page.anchorClicked.connect(lambda url: self.show_command(url.toString()))
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.addWidget(self.toc)
        self.split.addWidget(self.page)
        self.split.setChildrenCollapsible(False)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([170, 500])
        self.note = QLabel('')
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.note.hide()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        for row in (find, tools):
            row.setSpacing(1)
            lay.addLayout(row)
        lay.addWidget(self.split, 1)
        lay.addWidget(self.note)
        st = win.settings
        try:
            self.size_step = max(SIZES[0], min(SIZES[1], int(st.value(SIZE, 0) or 0)))
        except (TypeError, ValueError):
            self.size_step = 0
        on = st.value(TOC, True) not in (False, 'false')
        self.toc_btn.setChecked(on)
        self.toc.setVisible(on)
        self.toc_btn.toggled.connect(self._toc_shown)
        self._states()

    @staticmethod
    def _button(text: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)         # la recherche garde la main
        b.setMinimumWidth(24)
        if slot is not None:
            b.clicked.connect(lambda _=False: slot())
        return b

    # --- le texte ---------------------------------------------------------------------------------------------------
    def toPlainText(self) -> str:                        # noqa: N802 (comme QTextBrowser)
        return self.page.toPlainText()

    def refresh(self) -> bool:
        """Le guide relu ; vrai s'il a changé (la page est alors refaite, reprise du haut)."""
        parts = G.parts(self.win)
        text = G.commands_markdown(self.win, parts)
        same = text == self.text
        self.parts, self.text = parts, text              # pareil, mais ses boutons ont pu être refaits
        if same:
            self.restyle()
            return False
        self.trail, self.step_at = [], 0
        self.render_page()
        self._fill_toc()
        self.go(0, note=False)
        self.search(move=False)
        return True

    def _colors(self) -> tuple:
        from .theme import current
        from .themes import mix
        c = current().colors
        return (c['text'], c['link'], mix(c['text'], c['base'], 0.3), c['accent'])

    def restyle(self) -> None:
        """Le thème ou la taille ont changé : la page refaite, au même endroit."""
        if self.text and self._look != (self._colors(), self.size_step):
            top = self.top()
            self.render_page()
            self.scroll_to(top)
            self._paint_matches()

    def changeEvent(self, ev) -> None:                   # noqa: N802 (API Qt)
        super().changeEvent(ev)
        if ev.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange) and hasattr(self, 'toc_btn') \
                and self.isVisible():
            QTimer.singleShot(0, self, self.restyle)     # hors écran : à sa prochaine apparition (`refresh`)

    def render_page(self) -> None:
        self._look = (self._colors(), self.size_step)
        text, link, soft, _accent = self._look[0]
        base = self.font().pointSizeF()
        pt = max(6.0, (base if base > 0 else 9.0) + self.size_step)
        e = lambda s: html.escape(s.replace('&', ''))    # noqa: E731
        self.links = []
        self.starts: list = []                           # (rang de la partie, du groupe ou -1) de chaque titre
        out = [f'<html><body style="font-size:{pt:g}pt; color:{text}">',
               f'<p style="font-size:{pt + 3:g}pt"><b>{e(tr("Guide des commandes"))}</b></p>',
               f'<p style="color:{soft}">{e(tr("Un clic sur une commande la montre dans le ruban, sans la lancer."))} '
               f'VectorDrive {__version__}</p>']
        from . import trochoidal_guide as TG
        for i, part in enumerate(self.parts):
            self.starts.append((i, -1))
            out.append(f'<p style="font-size:{pt + 3:g}pt; margin-top:14px"><b><a name="s"></a>{e(part.title)}</b></p>')
            for j, (title, rows) in enumerate(part.groups):
                if title:
                    self.starts.append((i, j))
                    out.append(f'<p style="font-size:{pt + 1:g}pt; margin-top:8px; color:{soft}"><b><a name="s"></a>'
                               f'{e(title)}</b></p>')
                if part.lesson:                          # un tutoriel : ses textes et ses dessins
                    out += [TG.row_html(*r, (text, link, soft)) for r in rows]
                    continue
                for r in rows:
                    name = e(r.name)
                    if r.action is not None:
                        name = (f'<a href="cmd:{len(self.links)}" style="color:{link}; text-decoration:none">{name}'
                                '</a>')
                        self.links.append((r.action, part.page, title))
                    else:
                        name = f'<b>{name}</b>'
                    out.append(f'<p style="margin-top:3px; margin-bottom:3px">{name}'
                               + (f' &nbsp;<b>{e(r.keys)}</b>' if r.keys else '')
                               + (f'<br><span style="color:{soft}">{e(r.tip)}</span>' if r.tip else '') + '</p>')
        self.page.setHtml(''.join(out) + '</body></html>')
        self._fold = fold_map(self.page.toPlainText())
        # la position de chaque titre : les ancres « s », dans l'ordre
        self.heads, b = [], self.page.document().begin()
        while b.isValid():
            it = b.begin()
            while not it.atEnd():
                if 's' in it.fragment().charFormat().anchorNames():
                    self.heads.append(b.position())
                    break
                it += 1
            b = b.next()

    # --- se déplacer ------------------------------------------------------------------------------------------------
    def top(self) -> int:
        """La position du texte en haut de la page montrée."""
        return self.page.cursorForPosition(QPoint(2, 2)).position()

    def scroll_to(self, pos: int, share: float = 0.0) -> None:
        """`pos` en haut de la page (`share` : à cette part de sa hauteur)."""
        c = QTextCursor(self.page.document())
        c.setPosition(max(0, min(pos, self.page.document().characterCount() - 1)))
        bar = self.page.verticalScrollBar()
        self.page.document().documentLayout().documentSize()            # mise en page faite jusqu'au bout
        bar.setValue(0 if pos <= 0 else
                     bar.value() + self.page.cursorRect(c).top() - int(share * self.page.viewport().height()))

    def go(self, pos: int, note: bool = True, share: float = 0.0) -> None:
        """Aller à `pos` ; `note` : l'endroit quitté et celui-ci sont retenus pour ◀ et ▶."""
        if note:
            here = self.top()
            self.trail = self.trail[:self.step_at] + ([here] if here != pos else [])
            self.step_at = len(self.trail)
            self.trail.append(pos)
        self.scroll_to(pos, share)
        self._states()

    def walk(self, way: int) -> None:
        """◀ (-1) ou ▶ (1) : l'endroit lu avant, ou après."""
        k = self.step_at + way
        if 0 <= k < len(self.trail):
            self.trail[self.step_at] = self.top()        # là où la lecture en était, pas là où l'on était arrivé
            self.step_at = k
            self.scroll_to(self.trail[k])
        self._states()

    def _states(self) -> None:
        self.back_btn.setEnabled(self.step_at > 0)
        self.fwd_btn.setEnabled(self.step_at + 1 < len(self.trail))
        for b in (self.prev_btn, self.next_btn):
            b.setEnabled(bool(self.matches))
        self.small_btn.setEnabled(self.size_step > SIZES[0])
        self.big_btn.setEnabled(self.size_step < SIZES[1])

    def resize_text(self, way: int) -> None:
        n = max(SIZES[0], min(SIZES[1], self.size_step + way))
        if n != self.size_step:
            self.size_step = n
            self.win.settings.setValue(SIZE, n)
            self.restyle()
        self._states()

    def to_drawing(self) -> None:
        """Le clavier rendu au dessin (2D ou 3D)."""
        w = self.win
        (w.panel3d.view if w.view_mode() == '3d' else w.canvas).setFocus()

    # --- le sommaire ------------------------------------------------------------------------------------------------
    def _fill_toc(self) -> None:
        self.toc.clear()
        tab = None
        for (i, j), pos in zip(self.starts, self.heads):
            part = self.parts[i]
            it = QTreeWidgetItem([(part.title if j < 0 else part.groups[j][0]).replace('&', '')])
            it.setData(0, Qt.ItemDataRole.UserRole, pos)
            if j < 0:
                self.toc.addTopLevelItem(it)
                tab = it
            else:
                tab.addChild(it)

    def _toc_go(self, it) -> None:
        pos = it.data(0, Qt.ItemDataRole.UserRole)
        if not self.trail or self.trail[self.step_at] != pos or self.top() != pos:    # double clic : une seule fois
            self.go(pos)

    def _toc_shown(self, on: bool) -> None:
        self.toc.setVisible(on)
        self.win.settings.setValue(TOC, bool(on))

    # --- la recherche -----------------------------------------------------------------------------------------------
    def search(self, move: bool = True) -> None:
        """Le texte cherché a changé : ses résultats, et le premier à partir d'ici (`move` faux : la page reste)."""
        here = self.matches[self.current][0] if self.current >= 0 else self.top()
        began = not self.matches
        self.matches = find_all(*self._fold, self.edit.text())
        self.current = -1
        if self.matches and move:
            starts = [a for a, _b in self.matches]
            self._show_match(bisect.bisect_left(starts, here) % len(starts), note=began)
            return
        self._paint_matches()

    def step(self, way: int) -> None:
        """Le résultat suivant (1) ou précédent (-1), en boucle."""
        if self.matches:
            k = self.current + way if self.current >= 0 else (0 if way > 0 else -1)
            self._show_match(k % len(self.matches), note=False)

    def _show_match(self, k: int, note: bool) -> None:
        self.current = k
        self.go(self.matches[k][0], note=note, share=0.3)
        self._paint_matches()

    def _paint_matches(self) -> None:
        n, k = len(self.matches), self.current
        self.count.setText('' if not self.edit.text().strip() else f'{k + 1}/{n}' if k >= 0 else str(n))
        self.count.setToolTip(tr('Résultats de la recherche'))
        found, seen = QTextCharFormat(), QTextCharFormat()
        found.setBackground(QColor('#ffe58a'))
        seen.setBackground(QColor('#ff9632'))
        for f in (found, seen):
            f.setForeground(QColor('#000000'))
        out = []
        for m in range(max(0, k - AROUND), min(n, max(k, 0) + AROUND)):
            s = QTextEdit.ExtraSelection()
            s.cursor = QTextCursor(self.page.document())
            s.cursor.setPosition(self.matches[m][0])
            s.cursor.setPosition(self.matches[m][1], QTextCursor.MoveMode.KeepAnchor)
            s.format = seen if m == k else found
            out.append(s)
        self.page.setExtraSelections(out)
        self._states()

    # --- une commande cliquée ---------------------------------------------------------------------------------------
    def show_command(self, link: str) -> None:
        """`cmd:12` : la commande de ce rang montrée dans le ruban, et sa place dite au bas du panneau."""
        if link.startswith('tuto:'):                     # le tutoriel : son exemple
            from . import trochoidal_guide as TG
            TG.open_example(self.win)
            return
        if self.glow is not None and isValid(self.glow):
            self.glow.stop()
        act, page, title = self.links[int(link.partition(':')[2])]
        self.glow, text = reveal(self.win, act, page, title)
        self.note.setText(text)
        self.note.show()
