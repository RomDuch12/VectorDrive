"""Le programme machine dans sa fenêtre (demande du 14/11 : « Le bouton posttraiter devient "icone programme" machine
coloré et bien visible qui ouvre une nouvelle fenetre avec coloration syntaxique, maj temps réel ou manuelle,
transparence réglable, sélecteur postpro/machine, directement relié aux différents panneaux fao, peut se placer à la
place du canva »).

`ProgramPanel` est le contenu d'un panneau ancrable comme les autres (`ui.columns`) : détaché dans sa fenêtre, dans
une colonne, ou en plein écran translucide par-dessus le dessin — à sa place quand l'opacité est au plus haut. Il
montre le programme que le post-processeur du dessin écrirait pour les parcours montrés (les mêmes fichiers, le même
encodage que l'écriture), coloré ; il suit le panneau FAO et le dessin en direct, ou à la demande ; l'opération
choisie dans le panneau FAO y est retrouvée ; un parcours caché (son œil) reste dans le programme, seul son bouton
marche/arrêt l'en retire ; « Enregistrer… » écrit le programme (le post-traitement de toujours). À gauche du texte,
le plan du programme se replie en une bande étroite ou se déplie (demande du 25/11).
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QIcon, QPainter, QPen, QPixmap, QSyntaxHighlighter, QTextCharFormat,
                           QTextCursor, QTextFormat)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QTextEdit, QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr
from .code_view import CodeView, fold_regions

LIVE_KEY = 'fao/programme_direct'
#: le plan du programme (la liste des séquences et des parcours, à gauche du texte) déplié (vrai) ou replié en une
#: bande étroite (retenu)
OUTLINE_KEY = 'fao/programme_plan'
#: sa largeur dépliée (retenue) ; la bande du plan replié ; le moins de place pour le plan déplié, et pour le texte
OUTLINE_WIDTH_KEY = 'fao/programme_plan_largeur'
OUTLINE_BAND = 22
OUTLINE_MIN = 90
TEXT_MIN = 160
#: la largeur minimale des parties de plugin : au-delà, elles défilent en largeur (29/11, un écran de 1920 px) (px)
PARTS_MIN = 160
#: la vue du programme (menu « Vue ») : taille du texte (0 : d'origine), numéros de ligne, retour à la ligne, couleurs
VIEW_KEY = 'fao/programme_vue'
#: les parties apportées par les plugins (`host_panel`) : dépliées ou repliées, retenu par clé
SECTION_KEY = 'fao/programme_parties'
#: le texte du programme dans une colonne à part quand des parties de plugin sont montrées (option F10)
TEXT_COLUMN_KEY = 'fao/programme_texte_colonne'
#: tailles du texte permises (points)
TEXT_SIZES = (6, 32)
#: vérification des rapides (cam.rapid_check) d'office jusqu'à tant de lignes ; au-delà, au bouton « Rapides »
RAPID_AUTO_LINES = 5000
#: cas montrés au plus dans le plan
RAPID_LISTED = 300
#: marque de la branche des rapides dans le plan
RAPID_ROLE = 0x0101
#: vérification d'office quand le texte n'a plus changé depuis tant de millisecondes
RAPID_STABLE_MS = 1500
#: dates des programmes appelés (des lectures, du réseau peut-être) relues au plus une fois par tant de secondes
RAPID_DATES_S = 30.0


def _flag(v, default: bool) -> bool:
    if v is None or v == '':
        return default
    return v in (True, 'true', '1', 1)
#: au-delà de tant de comparaisons (lignes × parcours), les plages des parcours ne sont pas cherchées (un très long
#: programme reste vif : numéros de ligne et blocs du langage seulement)
MAX_SECTION_WORK = 4_000_000
#: attente après le dernier changement du panneau FAO avant de réécrire le programme (ms)
LIVE_MS = 400
#: en direct, un programme de plus de mouvements que cela n'est pas réécrit à chaque changement (« Mettre à jour »)
LIVE_MAX_MOVES = 200_000
#: au-delà (texte entier, ou une seule ligne), la coloration est coupée : le texte reste lisible et la fenêtre vive
MAX_COLORED = 400_000
MAX_LINE = 20_000
#: extensions des programmes HPGL : le point-virgule y termine chaque ordre, ce n'est pas un commentaire
HPGL_EXT = ('.plt', '.hpgl', '.hpg', '.hgl')

_VALUE = r'[-+]?(?:\d+\.?\d*|\.\d+)'
#: (rôle, expression) — l'ordre compte : les derniers l'emportent (commentaires et chaînes en dernier)
RULES = (
    ('number', r'(?<![\d.])' + _VALUE),                  # la valeur, même collée à sa lettre : X12.5, F1200, Y-3, PD10
    ('axis', r'(?<![A-Za-z])[XYZABCUVWIJKR](?=[-+.\d])'),
    ('feed', r'(?<![A-Za-z])[FS](?=[-+.\d])'),
    ('tool', r'(?<![A-Za-z])[TDH]\d+'),
    ('g', r'(?<![A-Za-z])G\d+(?:\.\d+)?'),
    ('m', r'(?<![A-Za-z])M\d+'),
    ('line', r'^\s*N\d+'),
    ('keyword', r'\b(?:module|endmodule|program|endprogram|export|import|using|end|if|else|endif|for|endfor|while|'
                r'endwhile|return|Tool|Spindle|Rpm|SpraySystem|Absolute|Relative)\b'),
    # les mots du SimPL (Datron), seulement dans un programme .simpl (14/12)
    ('simpl', r'\b(?:sequence|endsequence|Rapid|Line|Arc|Feed|Plunge|Drill|Thread|Call|Submacro|Dwell|Circle|'
              r'Helix|CW|CCW|On|Off|skipRestoring)\b'),
    ('string', r'"[^"\n]*"'),
    ('comment', r'\([^)\n]*\)|(?:^|(?<=\s))#(?!\d).*$|//.*$|^%.*$|@[^@\n]*@'),
    ('semicolon', r';.*$'),                              # commentaire après « ; » — sauf en HPGL
)
#: couleurs par rôle : (thème clair, thème sombre)
COLORS = {
    'number': ('#0b7285', '#66d9e8'), 'axis': ('#1864ab', '#74c0fc'), 'feed': ('#a61e4d', '#faa2c1'),
    'tool': ('#d9480f', '#ffa94d'), 'g': ('#5f3dc4', '#b197fc'), 'm': ('#c2255c', '#f783ac'),
    'line': ('#868e96', '#868e96'), 'keyword': ('#5f3dc4', '#b197fc'), 'string': ('#862e9c', '#e599f7'),
    'simpl': ('#1864ab', '#74c0fc'),
    'comment': ('#2b8a3e', '#8ce99a'), 'semicolon': ('#2b8a3e', '#8ce99a'),
}
BOLD = ('g', 'm', 'tool', 'keyword', 'simpl')
ITALIC = ('comment', 'semicolon')


def machine_icon(size: int = 40) -> QIcon:
    """L'icône « programme machine » : une fraiseuse à portique, colorée (bâti bleu, broche orange, table grise) et
    des lignes de programme — dessinée ici, sans fichier."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    u = size / 40.0
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor('#868e96'))                      # la table
    p.drawRoundedRect(QRectF(3 * u, 30 * u, 34 * u, 6 * u), 2 * u, 2 * u)
    p.setBrush(QColor('#1c7ed6'))                      # le portique : deux montants, une traverse
    p.drawRoundedRect(QRectF(5 * u, 8 * u, 5 * u, 23 * u), 1.5 * u, 1.5 * u)
    p.drawRoundedRect(QRectF(30 * u, 8 * u, 5 * u, 23 * u), 1.5 * u, 1.5 * u)
    p.drawRoundedRect(QRectF(5 * u, 5 * u, 30 * u, 7 * u), 2 * u, 2 * u)
    p.setBrush(QColor('#f76707'))                      # la broche et sa fraise
    p.drawRoundedRect(QRectF(16 * u, 9 * u, 8 * u, 12 * u), 1.5 * u, 1.5 * u)
    p.drawRect(QRectF(19 * u, 21 * u, 2 * u, 7 * u))
    p.setPen(QPen(QColor('#ffffff'), max(1.0, 1.2 * u)))   # trois lignes de programme sur la traverse
    for k, w in enumerate((10, 16, 7)):
        p.drawLine(int(8 * u), int((6.5 + 1.8 * k) * u), int((8 + w) * u), int((6.5 + 1.8 * k) * u))
    p.end()
    return QIcon(pm)


class Highlighter(QSyntaxHighlighter):
    """Coloration d'un programme machine quel qu'il soit (ISO, HPGL, SimPL…) : commentaires, mots G et M, outils,
    axes, avances, nombres, chaînes, quelques mots de langage. `hpgl` : le point-virgule n'y ouvre pas un commentaire."""

    def __init__(self, document, dark: bool = False):
        super().__init__(document)
        self.dark, self.hpgl = bool(dark), False
        self.simpl = False                               # les mots du SimPL colorés (programme .simpl)
        self.rules = []
        self._build()

    def _build(self) -> None:
        self.rules = []
        for role, pattern in RULES:
            if (role == 'semicolon' and self.hpgl) or (role == 'simpl' and not self.simpl):
                continue
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(COLORS[role][1 if self.dark else 0]))
            if role in BOLD:
                fmt.setFontWeight(QFont.Weight.Bold)
            if role in ITALIC:
                fmt.setFontItalic(True)
            self.rules.append((role, re.compile(pattern), fmt))

    def set_dark(self, dark: bool) -> None:
        self.dark = bool(dark)
        self._build()
        self.rehighlight()

    def set_kind(self, extension: str) -> None:
        """Le genre du programme, d'après l'extension de son fichier."""
        hpgl = str(extension or '').lower() in HPGL_EXT
        simpl = str(extension or '').lower() == '.simpl'
        if hpgl != self.hpgl or simpl != getattr(self, 'simpl', False):
            self.hpgl, self.simpl = hpgl, simpl
            self._build()

    def roles(self, text: str) -> list:
        """[(début, longueur, rôle)] de la ligne `text`, dans l'ordre d'application (les derniers l'emportent)."""
        return [(m.start(), m.end() - m.start(), 'comment' if role == 'semicolon' else role)
                for role, rx, _f in self.rules for m in rx.finditer(text)]

    def role_at(self, text: str, i: int) -> str:
        """Le rôle du caractère de rang `i` de la ligne `text` ('' : aucun)."""
        got = ''
        for a, n, role in self.roles(text):
            if a <= i < a + n:
                got = role
        return got

    def highlightBlock(self, text: str) -> None:        # noqa: N802 (API Qt)
        for _role, rx, fmt in self.rules:
            for m in rx.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), fmt)


def _drawn(paint, size: int = 32) -> QIcon:
    """Une icône dessinée ici (sur 32 × 32, mise à l'échelle), couleurs fixes lisibles en clair et en sombre."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 32.0, size / 32.0)
    paint(p)
    p.end()
    return QIcon(pm)


def refresh_icon(size: int = 32) -> QIcon:
    """« Actualiser » : deux flèches en cercle, bleues."""
    def paint(p) -> None:
        pen = QPen(QColor('#1c7ed6'), 3.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(6, 6, 20, 20), 30 * 16, 150 * 16)        # l'arc du haut
        p.drawArc(QRectF(6, 6, 20, 20), 210 * 16, 150 * 16)       # l'arc du bas
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#1c7ed6'))
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPolygonF
        p.drawPolygon(QPolygonF([QPointF(26.5, 4.5), QPointF(27.5, 13.5), QPointF(19.0, 10.5)]))
        p.drawPolygon(QPolygonF([QPointF(5.5, 27.5), QPointF(4.5, 18.5), QPointF(13.0, 21.5)]))
    return _drawn(paint, size)


def window_icon(size: int = 32) -> QIcon:
    """« Détacher » : une fenêtre (barre bleue) devant une autre, et sa flèche de sortie."""
    def paint(p) -> None:
        p.setPen(QPen(QColor('#868e96'), 2.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(3, 11, 18, 17), 2, 2)          # la place d'origine
        p.setPen(QPen(QColor('#1c7ed6'), 2.0))
        p.setBrush(QColor('#ffffff'))
        p.drawRoundedRect(QRectF(11, 4, 18, 15), 2, 2)          # la fenêtre à part
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#1c7ed6'))
        p.drawRect(QRectF(11, 4, 18, 4.5))                       # sa barre de titre
        pen = QPen(QColor('#f76707'), 2.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(7, 24, 15, 16)                                # la flèche : de la colonne vers la fenêtre
        p.drawLine(15, 16, 10, 16)
        p.drawLine(15, 16, 15, 21)
    return _drawn(paint, size)


def edit_icon(size: int = 32) -> QIcon:
    """« Retoucher » : un crayon orange sur une ligne de texte."""
    def paint(p) -> None:
        p.setPen(QPen(QColor('#868e96'), 2.0))
        p.drawLine(4, 28, 28, 28)                                # la ligne
        p.translate(17, 15)
        p.rotate(45)
        p.setPen(QPen(QColor('#a34e00'), 1.2))
        p.setBrush(QColor('#f76707'))
        p.drawRect(QRectF(-3.5, -13, 7, 19))                     # le corps
        p.setBrush(QColor('#ffd8a8'))
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPolygonF
        p.drawPolygon(QPolygonF([QPointF(-3.5, 6), QPointF(3.5, 6), QPointF(0, 12)]))   # la pointe
    return _drawn(paint, size)


#: « Enregistrer… » gros, vert et visible (demande du 14/12) ; repris par le plugin du Datron pour sa fenêtre SimPL
SAVE_STYLE = ('QPushButton { background: #2b8a3e; color: #ffffff; font-weight: bold; '
              'padding: 5px 6px; border: 1px solid #1e6b2f; border-radius: 4px; } '
              'QPushButton:hover { background: #37a24b; } QPushButton:pressed { background: #1e6b2f; } '
              'QPushButton:disabled { background: #8fbf99; color: #eef6f0; }')


def style_save(button) -> None:
    """Le bouton « Enregistrer » gros, vert, avec l'icône d'enregistrement : il se voit dans la rangée."""
    button.setStyleSheet(SAVE_STYLE)
    try:
        from . import icons
        button.setIcon(icons.icon('save'))
    except Exception:                                    # noqa: BLE001 — icônes indisponibles : le style suffit
        pass
    button.setIconSize(QSize(20, 20))
    button.setMinimumHeight(32)


class ProgramText(CodeView):
    """Le texte du programme : Ctrl+C, Ctrl+A, Ctrl+X, Ctrl+V (Maj+Inser, Ctrl+Maj+V), Ctrl+Z, Ctrl+Y, Suppr et
    Retour arrière vont au texte quand il a le focus, attaché ou détaché — jamais à la commande du dessin du même
    raccourci (14/12 : « le copier coller doit pouvoir fonctionner ») ; en lecture seule, ceux qui modifient sont
    sans effet. Le menu du clic droit de Qt (Copier, Coller, Tout sélectionner) reste."""
    KEYS = ('Copy', 'SelectAll')
    EDIT_KEYS = ('Cut', 'Paste', 'Undo', 'Redo', 'Delete')

    @staticmethod
    def _is(ev, names) -> bool:
        from PySide6.QtGui import QKeySequence
        return any(ev.matches(getattr(QKeySequence.StandardKey, n)) for n in names)

    def owns(self, ev) -> bool:
        """La touche `ev` est-elle pour le texte plutôt que pour une commande de la fenêtre ?"""
        M = Qt.KeyboardModifier
        mod = ev.modifiers() & (M.ControlModifier | M.AltModifier | M.ShiftModifier)
        if ev.key() == Qt.Key.Key_Backspace and mod == M.NoModifier:
            return True
        if ev.key() == Qt.Key.Key_V and mod == (M.ControlModifier | M.ShiftModifier):
            return True                                  # (« Coller au point » du dessin)
        return self._is(ev, self.KEYS + self.EDIT_KEYS)

    def event(self, ev):                                 # noqa: A003 (API Qt)
        if ev.type() == QEvent.Type.ShortcutOverride and self.owns(ev):
            ev.accept()                                  # pour le texte, pas pour la commande du même raccourci
            return True
        return super().event(ev)

    def keyPressEvent(self, ev) -> None:                 # noqa: N802 (API Qt)
        if self.isReadOnly() and self.owns(ev) and not self._is(ev, self.KEYS):
            ev.accept()                                  # lecture seule : sans effet, et rien ne remonte au dessin
            return
        super().keyPressEvent(ev)


def _text_width(fm, text: str) -> int:
    """La largeur d'un libellé de bouton telle que `QToolButton.sizeHint` la mesure (pas `horizontalAdvance` : avec
    des avances fractionnaires, les deux peuvent différer d'un pixel)."""
    return fm.size(Qt.TextFlag.TextShowMnemonic, text).width()


class ElidedButton(QToolButton):
    """Un bouton à libellé du pied compact (« Rapides ») : le libellé entier s'il a la place — la largeur souhaitée
    reste la sienne —, élidé (« Rap… ») quand le pied est serré, au moins sa première lettre suivie de « … ». Sa
    largeur minimale est celle de ce libellé le plus court : le bouton n'élargit pas la colonne (un écran de 1920 px,
    le dessin garde `DATRON_DRAWING_MIN`). Son nom accessible : le libellé entier."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.full = text
        self.setText(text)
        self.setAccessibleName(text)                     # le libellé entier, même élidé (lecteurs d'écran)

    def shortest(self) -> str:
        """Le libellé le plus court montré : sa première lettre suivie de « … »."""
        return self.full[:1] + '…'

    def sizeHint(self) -> QSize:                         # noqa: N802 (API Qt) — celle du libellé entier
        s = super().sizeHint()                           # (mesuré comme Qt : l'écart s'annule exactement, la largeur
        fm = self.fontMetrics()                          # souhaitée ne bouge pas selon le texte montré)
        s.setWidth(s.width() + _text_width(fm, self.full) - _text_width(fm, self.text()))
        return s

    def minimumSizeHint(self) -> QSize:                  # noqa: N802 (API Qt) — celle du libellé le plus court
        return QSize(self.fontMetrics().horizontalAdvance(self.shortest()) + 8, super().minimumSizeHint().height())

    def chrome(self) -> int:
        """La marge du style autour du libellé : la largeur d'un bouton au contenu vide (`QStyle.sizeFromContents`) ;
        8 px à défaut."""
        from PySide6.QtWidgets import QStyle, QStyleOptionToolButton
        try:
            opt = QStyleOptionToolButton()
            self.initStyleOption(opt)
            w = self.style().sizeFromContents(QStyle.ContentsType.CT_ToolButton, opt, QSize(0, 0), self).width()
        except Exception:                                # noqa: BLE001 — style sans réponse : la marge du pied
            return 8
        return w if w > 0 else 8

    def resizeEvent(self, e) -> None:                    # noqa: N802 (API Qt)
        super().resizeEvent(e)
        self._elide()

    def changeEvent(self, e) -> None:                    # noqa: N802 (API Qt) — police ou style changés : élidé de
        super().changeEvent(e)                           # nouveau (la largeur du libellé a changé)
        if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._elide()

    def _elide(self) -> None:
        if getattr(self, 'full', None) is None:          # (pendant la construction)
            return
        fm = self.fontMetrics()
        room = self.width() - self.chrome()
        text = self.full
        if _text_width(fm, text) > room:
            text = fm.elidedText(self.full, Qt.TextElideMode.ElideRight, max(room, 0))
            if len(text) < len(self.shortest()):
                text = self.shortest()
        if text != self.text():
            self.setText(text)


def _fold(s: str) -> str:
    """Sans casse ni accents : un nom d'opération retrouvé dans un programme écrit en ASCII."""
    import unicodedata
    if not s or s.isascii():                             # (texte ASCII : rien à décomposer, 15/12)
        return (s or '').lower()
    return ''.join(c for c in unicodedata.normalize('NFKD', s or '') if not unicodedata.combining(c)).lower()


class ProgramPanel(QWidget):
    """Le programme machine des parcours montrés : coloré, en direct ou à la demande."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.files: list = []                           # [(nom de fichier, texte)]
        self.warnings: list = []
        self.note = ''
        self._loading = False
        self._folded: dict = {}                         # fichier → ses lignes sans casse ni accents (`follow_op`)
        self.retouched: dict = {}                       # rang du fichier → son texte retouché à la main (14/12)
        self._retouch_key = ''                          # … le post pour lequel il a été écrit
        self._retouch_sig = None                        # … l'état qui l'a produit (`cam_panel.program_signature`)
        self._retouch_atts: list = []                   # … les fichiers joints de chaque fichier (noms)
        self._retouch_count = 0                         # … le nombre de fichiers du programme
        self._retouch_doc = None                        # le dessin dont la retouche est chargée
        self._stash: dict = {}                          # id(dessin) → (dessin, sa retouche) : gardée par dessin
        self._shown_key, self._shown_sig, self._shown_atts = '', None, []   # le programme montré : son état
        self._setting_text = False                      # le texte posé par le programme (pas une retouche)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        from .flow import RowFlow
        row = RowFlow()                                  # à la ligne quand la colonne est étroite (29/11 : la colonne
        self.machine = QComboBox()                       # Datron sur un écran de 1920 px ; 826 px d'une traite avant),
        #                                                  d'une ligne à sa largeur naturelle, la machine étirée
        self.machine.setToolTip(tr('Machine (post-processeur) du dessin : le programme est réécrit pour elle'))
        self.machine.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.machine.setMinimumContentsLength(10)
        self.machine.currentIndexChanged.connect(self._machine_chosen)
        row.addWidget(self.machine, 1)
        self.live = QCheckBox(tr('En direct'))
        self.live.setToolTip(tr('Coché : le programme suit le panneau FAO et le dessin (opérations, parcours montrés, '
                                'machine). Décoché : il attend « Mettre à jour »'))
        self.live.setChecked(win.settings.value(LIVE_KEY, 'true') in (True, 'true'))
        self.live.toggled.connect(self._live_toggled)
        row.addWidget(self.live)
        self.buttons = {}
        for key, text, tip, slot in (
                ('update', tr('Mettre à jour'), tr('Refaire les parcours si le dessin a changé, et réécrire le programme'),
                 lambda: self.actualise()),
                ('all', tr('Tout en marche'), tr('Des opérations actives ont tous leurs parcours à l’arrêt, donc '
                                                 'hors du programme : les remettre en marche'), self.show_all),
                ('copy', tr('Copier'), tr('Copier le programme montré'), self.copy),
                ('png', tr('PNG…'), tr('Écrire l’image du programme en PNG : la légende des opérations et de '
                                       'leurs outils, le brut, les parcours à la couleur de leur '
                                       'outil'), lambda: self.export_png()),
                ('save', tr('Enregistrer…'), tr('Écrire le programme machine dans un fichier'), self.save)):
            b = self.buttons[key] = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(b)
        self.buttons['all'].hide()
        self.buttons['update'].setIcon(refresh_icon())  # Actualiser : son icône (14/12)
        style_save(self.buttons['save'])                 # Enregistrer : gros, vert, visible (14/12)
        lay.addLayout(row)
        from PySide6.QtWidgets import QSplitter as _Split
        #: les parties des plugins (`host_panel`) : clé → (cadre, en-tête, contenu, titre) — NeoDrive, opérations…
        self.hosted: dict = {}
        self.sections_box = QWidget()
        self._sections_lay = QVBoxLayout(self.sections_box)
        self._sections_lay.setContentsMargins(0, 0, 0, 0)
        self._sections_lay.setSpacing(2)
        # les parties l'une sous l'autre, leur hauteur réglée à la souris (demande du 20/11) ; dépliée, chacune a
        # toute sa hauteur : c'est la colonne qui défile si elles n'y tiennent pas, pas une partie
        self.sections_split = _Split(Qt.Orientation.Vertical)
        self.sections_split.setChildrenCollapsible(False)
        self._sections_lay.addWidget(self.sections_split, 1)
        from .fit import VScroll
        self.sections_scroll = VScroll(self.sections_box, min_height=48, min_width=PARTS_MIN)   # (plus large : défile)
        self.sections_box.hide()
        self.sections_scroll.hide()
        self.viewer = QWidget()                          # le texte du programme : sa colonne à part quand des
        vlay = QVBoxLayout(self.viewer)                  # parties de plugin sont montrées
        vlay.setContentsMargins(0, 0, 0, 0)
        self.vsplit = _Split(Qt.Orientation.Vertical)
        self.vsplit.setChildrenCollapsible(False)
        self.vsplit.addWidget(self.sections_scroll)
        self.vsplit.addWidget(self.viewer)
        self.vsplit.setStretchFactor(0, 0)
        self.vsplit.setStretchFactor(1, 1)
        lay.addWidget(self.vsplit, 1)
        self.viewer.installEventFilter(self)             # le texte montré dans sa colonne : à jour comme le panneau
        self.file = QComboBox()
        self.file.setToolTip(tr('Le programme tient en plusieurs fichiers : celui qui est montré'))
        self.file.currentIndexChanged.connect(self._show_file)
        self.file.hide()
        head = QHBoxLayout()                             # le fichier montré, puis Retoucher et Détacher (14/12)
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.file, 1)
        head.addStretch(0)
        from PySide6.QtWidgets import QToolButton        # (importé plus bas dans cette fonction aussi)
        for key, sign, icon in (('edit', '✎', edit_icon), ('window', '⧉', window_icon)):
            b = self.buttons[key] = QToolButton()
            b.setText(sign)
            b.setIcon(icon())
            b.setAutoRaise(True)
            head.addWidget(b)
        b = self.buttons['edit']                         # ✎ : le programme retouché à la main
        b.setCheckable(True)
        b.setToolTip(tr('Retoucher le programme à la main (le programme entier, tel qu’il sera écrit) : retouché, il '
                        'n’est plus réécrit d’après les parcours, « Enregistrer » l’écrit tel quel, « Actualiser » le '
                        'réécrit'))
        b.clicked.connect(lambda on=False: self.set_editing(bool(on)))
        self.buttons['window'].clicked.connect(lambda _=False: self.detach())   # ⧉ : sa fenêtre à part, ou retour
        vlay.addLayout(head)
        self.text = ProgramText()                        # numéros de ligne, blocs repliables, plages surlignées
        self.text.setReadOnly(True)                      # « Retoucher » le rend modifiable (14/12)
        self.text.textChanged.connect(lambda: self._text_edited())
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        f = QFont('Consolas')
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.text.setFont(f)
        self._base_size = 9.0                            # la taille « d'origine » (menu Vue), lue dans `apply_view`
        self.colored = True                              # les couleurs du langage (menu Vue)
        self._plain = False                              # programme trop long : sans couleurs de toute façon
        self.highlighter = Highlighter(self.text.document(), self._dark())
        from PySide6.QtWidgets import QHeaderView, QSplitter, QTreeWidget
        self.given: list = []                           # les plages données par le post (`program_preview`)
        self.outline = QTreeWidget()                     # le plan : séquences et parcours du programme montré
        self.outline.setHeaderLabels([tr('Séquences et parcours'), tr('N° de lignes')])
        self.outline.setRootIsDecorated(True)
        self.outline.setIndentation(12)
        self.outline.header().setStretchLastSection(False)
        self.outline.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.outline.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.outline.itemClicked.connect(lambda it, _c=0: self.goto_section(it))
        from PySide6.QtWidgets import QSizePolicy, QToolButton as _Tool
        self.plan_col = QWidget()                        # le plan en colonne repliable (demande du 25/11) : son
        pl = QVBoxLayout(self.plan_col)                  # en-tête « ▾ Plan du programme » ; replié, une bande « ▸ »
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        h = self.plan_head = _Tool()
        h.setAutoRaise(True)
        h.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        h.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        h.setStyleSheet('QToolButton { text-align: left; font-weight: bold; padding: 1px 2px; }')
        h.clicked.connect(lambda _=False: self.fold_outline(not self.outline_folded()))
        pl.addWidget(h)
        pl.addWidget(self.outline, 1)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.plan_col)
        self.split.addWidget(self.text)
        self.split.setChildrenCollapsible(False)         # tiré à fond : la bande reste, et le texte
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([190, 600])
        self.split.splitterMoved.connect(lambda *_a: self._outline_moved())
        self.stale_bar = QLabel('')                      # « retouche périmée » : bien visible (14/12)
        self.stale_bar.setWordWrap(True)
        self.stale_bar.setStyleSheet('QLabel { background: #fff3bf; color: #7a3e00; border: 1px solid #f08c00; '
                                     'border-radius: 3px; padding: 4px; font-weight: bold; }')
        self.stale_bar.hide()
        vlay.addWidget(self.stale_bar)
        vlay.addWidget(self.split, 1)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        from PySide6.QtWidgets import QToolButton
        foot = QHBoxLayout()                             # la ligne d'état, puis replier / déplier (petits : la
        foot.addWidget(self.status, 1)                   # fenêtre n'en est pas élargie)
        fold_tip = tr('Replier chaque parcours sous sa première ligne (▸ dans la marge le déplie)')
        unfold_tip = tr('Déplier tous les blocs du programme')
        outline_tip = tr('Le plan du programme : la liste de ses séquences et de ses parcours, à gauche du texte')
        from PySide6.QtWidgets import QMenu
        b = self.buttons['view'] = QToolButton()         # Vue : taille, numéros, retour à la ligne, couleurs (retenu)
        b.setText(tr('Vue'))
        b.setAutoRaise(True)
        b.setToolTip(tr('Régler la vue du programme : taille du texte, numéros de ligne, retour à la ligne, couleurs, '
                        'plan, blocs repliés'))
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.view_menu = QMenu(b)
        self.view_menu.aboutToShow.connect(self._fill_view_menu)
        b.setMenu(self.view_menu)
        foot.addWidget(b)
        b = self.buttons['rapids'] = ElidedButton(tr('Rapides'))   # vérifier les rapides (demande du 02/12) : élidé
        b.setAutoRaise(True)
        b.setToolTip(tr('Vérifier les déplacements rapides du programme : dans la matière, contre elle, sous le Z de '
                        'sécurité (brut jamais usiné, zone déjà usinée) ; les cas en tête du plan, un clic mène à la '
                        'ligne'))
        b.clicked.connect(lambda _=False: self.check_rapids(force=True, show=True))
        foot.addWidget(b)
        b = self.buttons['update_here'] = QToolButton()  # ⟳ : le texte dans sa colonne se met à jour lui aussi
        b.setText('⟳')
        b.setIcon(refresh_icon())                        # un vrai bouton-icône « Actualiser » (14/12)
        b.setAutoRaise(True)
        b.setToolTip(tr('Actualiser : refaire les parcours si le dessin a changé, et réécrire le programme '
                        '(une retouche à la main est oubliée)'))
        b.clicked.connect(lambda _=False: self.actualise())
        b.hide()
        foot.addWidget(b)
        b = self.buttons['outline'] = QToolButton()      # ☰ : le plan déplié ou replié en bande (retenu)
        b.setText('☰')
        b.setCheckable(True)
        b.setChecked(not self.outline.isHidden())
        b.setAutoRaise(True)
        b.setToolTip(outline_tip)
        b.clicked.connect(lambda on=False: self.set_outline_shown(on))
        foot.addWidget(b)
        for key, sign, tip, on in (('fold', '⊟', fold_tip, True), ('unfold', '⊞', unfold_tip, False)):
            b = self.buttons[key] = QToolButton()
            b.setText(sign)
            b.setAutoRaise(True)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, v=on: self.fold_paths(v))
            foot.addWidget(b)
        vlay.addLayout(foot)
        self._window_tip()                               # (le texte et son panneau connus)
        self.status.setMinimumWidth(40)                  # le pied compact (29/11) : la ligne d'état passe à la ligne,
        for i in range(foot.count()):                    # les boutons serrés sur leur signe (426 px avant)
            b = foot.itemAt(i).widget()
            if isinstance(b, QToolButton):
                arrow = 10 if b.menu() is not None else 0
                least = b.shortest() if isinstance(b, ElidedButton) else b.text()    # « Rapides » : « R… »
                b.setMinimumWidth(b.fontMetrics().horizontalAdvance(least) + 8 + arrow)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(LIVE_MS)
        self.timer.timeout.connect(self._live_refresh)
        self.fold_outline(not _flag(win.settings.value(OUTLINE_KEY, 'true'), True), remember=False)
        self.apply_view()

    # --- le texte dans une colonne à part (demande du 20/11 : la colonne Datron, le SimPL à côté) -----------------
    def text_dock(self):
        """Le panneau « Programme : texte » de la fenêtre (None : pas de fenêtre principale)."""
        return getattr(self.win, 'dock_program_text', None)

    def split_wanted(self) -> bool:
        """Le texte dans sa colonne à part : des parties de plugin sont montrées et l'option F10 le veut (d'office) ;
        pas quand la fenêtre Programme est en onglet avec d'autres panneaux (07/12) — le texte sous les parties, jamais
        une colonne de plus à côté d'eux."""
        if self.text_dock() is None or not self.sections_shown():
            return False
        cols = getattr(self.win, 'columns', None)
        if cols is not None and hasattr(cols, 'program_tabbed') and cols.program_tabbed() \
                and not self.text_dock().isFloating():   # (détachée par l'utilisateur : elle le reste)
            return False
        try:
            from .options import value
            return bool(value(self.win.settings, TEXT_COLUMN_KEY))
        except Exception:                                # noqa: BLE001 — réglages illisibles : d'office
            return True

    def place_viewer(self) -> str:
        """Le texte du programme à sa place : 'colonne' (sa colonne à part, à côté de celle des parties), 'panneau'
        (sous les parties, comme avant). Rend la place (« centre », à la place du dessin : retiré le 06/12)."""
        d = self.text_dock()
        if d is not None and self.split_wanted():
            if d.widget() is not self.viewer:
                hold = d.widget()
                d.setWidget(self.viewer)
                if hold is not None and hold is not self.viewer:
                    hold.deleteLater()
                self.viewer.show()
                self.put_text_dock()
                self.text_follow()
            where = 'colonne'
        else:
            if self.viewer.parentWidget() is not self.vsplit:
                if d is not None and d.widget() is self.viewer:
                    d.setWidget(QWidget())
                self.vsplit.addWidget(self.viewer)
                self.vsplit.setStretchFactor(1, 1)
                self.viewer.show()
            if d is not None and not d.isHidden():
                d.hide()
            where = 'panneau'
        self.buttons['update_here'].setVisible(self.viewer.parentWidget() is not self.vsplit)
        self._sections_changed()
        return where

    def text_side(self) -> str:
        """La colonne de la fenêtre Programme, où va le texte ('droite' si elle est détachée)."""
        cols, dp = getattr(self.win, 'columns', None), getattr(self.win, 'dock_program', None)
        side = cols.side(dp) if cols is not None and dp is not None else None
        return side or 'droite'

    def follow_program_side(self) -> None:
        """La fenêtre Programme a changé de colonne (ou s'est détachée) : la colonne du texte la suit."""
        if self.text_side() != getattr(self, '_text_side', None):
            self.put_text_dock()

    def put_text_dock(self, side: str | None = None) -> None:
        """La colonne du texte collée à celle de la fenêtre Programme, du côté du dessin : à droite de la colonne de
        gauche, à gauche de celle de droite (demande du 20/11). Détachée, elle le reste."""
        w, d = self.win, self.text_dock()
        cols = getattr(w, 'columns', None)
        if d is None or cols is None or d.isFloating() or d.widget() is not self.viewer:
            return
        side = side if side in ('gauche', 'droite') else self.text_side()
        self._text_side = self.text_side()
        if getattr(self, '_laid', None) == side and cols.side(d) == side and not w.tabifiedDockWidgets(d):
            return                                       # déjà à sa place (pas refait à chaque machine choisie)
        from .columns import AREAS
        w._docks_before_cam = None                       # la disposition d'avant la FAO n'est plus à rendre
        if side == 'gauche' or not w.isVisible() or w.isMinimized():
            # à gauche, Qt ajoute la colonne à droite : du côté du dessin (fenêtre pas montrée : les places ne se
            # lisent pas, la colonne est seulement ajoutée ; remise à côté la prochaine fois)
            cols._quiet(lambda: w.addDockWidget(AREAS[side], d, Qt.Orientation.Horizontal))
            self._laid = side if side == 'gauche' else None
            if getattr(cols, '_win_shown', False) and hasattr(cols, '_room_soon'):
                cols._room_soon()                        # la place du dessin refaite (relecture du round 1209)
            return
        # à droite, Qt l'ajouterait au bord de la fenêtre : la colonne remise après elle, ses onglets et ses hauteurs
        blocks = [[m for m in b if m is not d] for b in cols.blocks('droite')]
        blocks = [b for b in blocks if b]
        # la fenêtre Programme Datron seule dans son bloc : contre son texte ; les autres panneaux dans une colonne à
        # côté, jamais au-dessus ni au-dessous d'elle (demande du 29/11 : elle « se met en pile avec d'autres »)
        own = [b for b in blocks if len(b) == 1 and cols._datron(b[0])]
        blocks = [b for b in blocks if b not in own]
        placed = cols.placed()
        asleep = [x for x in cols.column('droite') if x is not d and x.isHidden()]
        heights = [max(1, b[0].height()) for b in blocks]
        widths = [(b[0], b[0].width()) for b in own + blocks[:1] if b[0].width() > 0]   # leurs largeurs gardées

        def do():
            for b in blocks + own:
                for m in b:
                    w.removeDockWidget(m)
            for x in asleep:
                w.removeDockWidget(x)
            w.addDockWidget(AREAS['droite'], d)
            for x in [b[0] for b in own] + [x for x in asleep if cols._datron(x)]:
                w.addDockWidget(AREAS['droite'], x, Qt.Orientation.Horizontal)   # (cachée, rangée par l'onglet CAD :
                x.setVisible(x not in asleep)                                     # sa place à elle aussi, 25/11)
            prev = None
            for b in blocks:                             # les têtes de bloc d'abord, les onglets ensuite : partagé
                if prev is None:                         # sous un panneau en onglets, un panneau en deviendrait un
                    w.addDockWidget(AREAS['droite'], b[0], Qt.Orientation.Horizontal)   # onglet (Qt)
                else:
                    w.splitDockWidget(prev, b[0], Qt.Orientation.Vertical)
                b[0].setVisible(True)
                prev = b[0]
            hosts = [b for b in blocks if cols.host_ok(b)]   # jamais en onglet sur son texte (07/12)
            main = max(hosts, key=len)[0] if hosts else None
            edge, later = None, []
            for x in asleep:                             # les cachés : leur onglet dans le groupe, ou sous la colonne
                if cols._datron(x):                      # (la fenêtre Programme Datron cachée : déjà rangée)
                    continue
                elif main is None and own:               # rien que la colonne Datron : leur colonne à part, au bord
                    if edge is None:
                        w.addDockWidget(AREAS['droite'], x, Qt.Orientation.Horizontal)
                        edge = x
                    else:
                        w.tabifyDockWidget(edge, x)
                elif main is None:                       # aucun montré : une seule colonne, en onglets
                    w.addDockWidget(AREAS['droite'], x, Qt.Orientation.Horizontal)
                    main = prev = x
                elif x.objectName() in placed:
                    w.splitDockWidget(prev, x, Qt.Orientation.Vertical)
                else:
                    later.append(x)                      # en onglet, une fois les blocs faits
                    continue
                x.setVisible(False)
            for b in blocks:
                for m in b[1:]:
                    w.tabifyDockWidget(b[0], m)
                for m in b:
                    m.setVisible(True)
            for x in later:
                w.tabifyDockWidget(main, x)
                x.setVisible(False)
            for b in blocks:
                b[0].raise_()
            if blocks:
                w.resizeDocks([b[0] for b in blocks], heights, Qt.Orientation.Vertical)
            if own and widths:
                w.resizeDocks([x for x, _ in widths], [n for _, n in widths], Qt.Orientation.Horizontal)
        cols._quiet(do)
        if own:
            cols._drawing_room('droite')                 # le dessin garde au moins sa largeur minimale (29/11)
        self._laid = side

    def text_follow(self) -> None:
        """La colonne du texte montrée ou cachée avec la fenêtre Programme (fermée, elle se ferme aussi)."""
        d, dp = self.text_dock(), getattr(self.win, 'dock_program', None)
        if d is None or dp is None or d.widget() is not self.viewer:
            return
        if dp.isHidden() != d.isHidden():
            d.setVisible(not dp.isHidden())
            if not d.isHidden():
                d.raise_()
                if getattr(self, '_laid', None) is None and not d.isFloating() and self.split_wanted():
                    self.put_text_dock()                 # sa fenêtre ancrée pendant qu'il était caché (25/11)

    # --- les parties apportées par les plugins (atelier SimPL, 17/11) -------------------------------------------
    def host_panel(self, key: str, title: str, widget, shown: bool = True) -> None:
        """`widget` devient une partie repliable de l'onglet Programme, au-dessus du texte : un en-tête (son titre,
        ▾ / ▸) qui la replie ou la déplie (retenu) ; `shown` faux : cachée tant que sa machine n'est pas choisie."""
        from PySide6.QtWidgets import QSizePolicy, QToolButton
        frame = QWidget()
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        head = QToolButton()
        head.setCheckable(True)
        head.setAutoRaise(True)
        head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        head.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        head.setStyleSheet('QToolButton { text-align: left; font-weight: bold; }')
        head.setToolTip(tr('Replier ou déplier cette partie (retenu)'))
        fl.addWidget(head)
        fl.addWidget(widget, 1)
        self.hosted[key] = (frame, head, widget, str(title))
        self.sections_split.addWidget(frame)
        self.sections_split.setStretchFactor(self.sections_split.indexOf(frame), 1)
        head.setChecked(_flag(self.win.settings.value(f'{SECTION_KEY}/{key}', 'true'), True))
        head.toggled.connect(lambda on, k=key: self.fold_section(k, not on))
        frame.setVisible(bool(shown))
        self.fold_section(key, not head.isChecked(), remember=False)

    def fold_section(self, key: str, folded: bool, remember: bool = True) -> None:
        """La partie `key` repliée sous son en-tête, ou dépliée ; retenu."""
        if key not in self.hosted:
            return
        frame, head, widget, title = self.hosted[key]
        widget.setVisible(not folded)
        if head.isChecked() == bool(folded):
            blocked = head.blockSignals(True)
            head.setChecked(not folded)
            head.blockSignals(blocked)
        head.setText(('▸ ' if folded else '▾ ') + title)
        i = self.sections_split.indexOf(frame)
        if i >= 0:
            self.sections_split.setStretchFactor(i, 0 if folded else 1)
        frame.setMaximumHeight(head.sizeHint().height() if folded else 16777215)   # repliée : son en-tête
        self.share_sections()
        if remember:
            self.win.settings.setValue(f'{SECTION_KEY}/{key}', not folded)
        self._sections_changed()

    def show_section(self, key: str, on: bool) -> bool:
        """La partie `key` montrée (sa machine choisie) ou cachée. Rend vrai si elle a changé."""
        if key not in self.hosted:
            return False
        frame = self.hosted[key][0]
        if frame.isHidden() != bool(on):
            return False
        frame.setVisible(bool(on))
        self.place_viewer()                              # des parties : le texte dans sa colonne à part
        return True

    def sections_shown(self) -> list:
        """Les clés des parties de plugin montrées (pour la machine du dessin)."""
        return [k for k, e in self.hosted.items() if not e[0].isHidden()]

    def share_sections(self) -> None:
        """Les parties montrées se partagent la hauteur : repliées, leur en-tête ; dépliées, le reste à parts
        égales (le séparateur la règle ensuite à la souris)."""
        sp = self.sections_split
        sizes, free, opened = [], max(0, sp.height()), []
        for i in range(sp.count()):
            f = sp.widget(i)
            if f.isHidden():
                sizes.append(0)
            elif f.maximumHeight() < 16777215:
                sizes.append(f.maximumHeight())
                free -= f.maximumHeight()
            else:
                sizes.append(None)
                opened.append(i)
        each = max(1, free // max(1, len(opened)))
        sp.setSizes([each if h is None else h for h in sizes])

    def _sections_changed(self) -> None:
        shown = self.sections_shown()
        self.sections_box.setVisible(bool(shown))
        self.sections_scroll.setVisible(bool(shown))
        opened = any(not self.hosted[k][2].isHidden() for k in shown)
        if opened or self.viewer.parentWidget() is not self.vsplit:
            self.sections_scroll.setMaximumHeight(16777215)  # (le texte ailleurs : les parties ont toute la place)
            return
        self._sections_lay.activate()
        self.sections_scroll.setMaximumHeight(max(24, self.sections_box.sizeHint().height()))

    # --- la vue (menu « Vue ») -----------------------------------------------------------------------------------
    def view(self) -> dict:
        """La vue retenue : {'taille' (points, 0 : d'origine), 'numeros', 'retour', 'couleurs'}."""
        st = self.win.settings
        try:
            size = int(float(st.value(f'{VIEW_KEY}/taille', 0) or 0))
        except (TypeError, ValueError):
            size = 0
        return {'taille': size if size == 0 else max(TEXT_SIZES[0], min(TEXT_SIZES[1], size)),
                'numeros': _flag(st.value(f'{VIEW_KEY}/numeros', 'true'), True),
                'retour': _flag(st.value(f'{VIEW_KEY}/retour', 'false'), False),
                'couleurs': _flag(st.value(f'{VIEW_KEY}/couleurs', 'true'), True)}

    def set_view(self, key: str, value) -> None:
        """Un réglage de la vue changé, retenu et appliqué."""
        self.win.settings.setValue(f'{VIEW_KEY}/{key}', value)
        self.apply_view()

    def apply_view(self) -> None:
        v = self.view()
        f = QFont('Consolas')                            # sans taille : celle de l'application (réglage des polices)
        f.setStyleHint(QFont.StyleHint.Monospace)
        if v['taille']:
            f.setPointSizeF(float(v['taille']))
        else:
            self.text.setFont(f)
            got = self.text.font().pointSizeF()
            self._base_size = got if got > 0 else 9.0
        self.text.setFont(f)
        self.text.set_numbers(v['numeros'])
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if v['retour']
                                  else QPlainTextEdit.LineWrapMode.NoWrap)
        self.colored = v['couleurs']
        want = self.text.document() if self.colored and not self._plain else None
        if self.highlighter.document() is not want:
            self.highlighter.setDocument(want)

    def zoom(self, step: int) -> int:
        """Le texte un point plus grand (`step` 1), plus petit (-1), ou à sa taille d'origine (0). Rend la taille."""
        size = self.view()['taille'] or int(round(self._base_size))
        size = 0 if step == 0 else max(TEXT_SIZES[0], min(TEXT_SIZES[1], size + int(step)))
        self.set_view('taille', size)
        return size or int(round(self._base_size))

    def _fill_view_menu(self) -> None:
        m = self.view_menu
        m.clear()
        v = self.view()
        for text, step in ((tr('Agrandir le texte'), 1), (tr('Réduire le texte'), -1), (tr('Taille d’origine'), 0)):
            a = m.addAction(text)
            a.triggered.connect(lambda _=False, s=step: self.zoom(s))
        m.addSeparator()
        for key, text in (('numeros', tr('Numéros de ligne')), ('retour', tr('Retour à la ligne')),
                          ('couleurs', tr('Couleurs du langage'))):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(v[key])
            a.toggled.connect(lambda on, k=key: self.set_view(k, bool(on)))
        a = m.addAction(tr('Plan du programme'))       # coché : déplié ; décoché : replié en bande
        a.setCheckable(True)
        a.setChecked(not self.outline_folded())
        a.toggled.connect(lambda on: self.set_outline_shown(bool(on)))
        m.addSeparator()
        m.addAction(tr('Replier chaque parcours')).triggered.connect(lambda _=False: self.fold_paths(True))
        m.addAction(tr('Tout déplier')).triggered.connect(lambda _=False: self.fold_paths(False))

    def _dark(self) -> bool:
        return self.palette().base().color().lightness() < 128

    # --- la machine ----------------------------------------------------------------------------------------------
    def sync_machines(self, key: str | None = None) -> None:
        """La liste des machines : celle du panneau FAO (post-processeurs des plugins, fiches machine) ; `key` : le
        post-processeur dont le programme est montré."""
        src = self.win.cam_panel.post
        self._loading = True
        self.machine.clear()
        for i in range(src.count()):
            self.machine.addItem(src.itemText(i), src.itemData(i))
        at = self.machine.findData(key) if key else -1
        self.machine.setCurrentIndex(at if at >= 0 else src.currentIndex())
        self._loading = False

    def _machine_chosen(self, i: int) -> None:
        if self._loading or i < 0:
            return
        if self.retouched and str(self.machine.itemData(i) or '') != self._retouch_key \
                and not self._drop_retouch_for_machine():
            self._loading = True                         # la retouche gardée : sa machine reste choisie
            back = self.machine.findData(self._retouch_key)
            if back >= 0:
                self.machine.setCurrentIndex(back)
            self._loading = False
            return
        src = self.win.cam_panel.post
        j = src.findData(self.machine.itemData(i))       # par sa clé : les deux listes peuvent différer
        if j >= 0 and src.currentIndex() != j:
            src.setCurrentIndex(j)                       # le panneau FAO l'enregistre dans le dessin et prévient
        self.refresh()

    # --- en direct, à la demande -----------------------------------------------------------------------------------
    def _live_toggled(self, on: bool) -> None:
        self.win.settings.setValue(LIVE_KEY, bool(on))
        if on:
            self.refresh()

    def notify(self) -> None:
        """Le panneau FAO ou le dessin a changé : en direct, le programme est réécrit sous peu (les changements à la
        suite n'en font qu'un) ; caché, il attend d'être montré. Retouché à la main : l'avis « retouche périmée »
        suit (14/12)."""
        if self.retouched:
            self._update_stale()
        if self.live.isChecked() and self._seen():
            self.timer.start()

    def _seen(self) -> bool:
        """Le programme est-il à l'écran : le panneau, ou son texte dans sa colonne à part ?"""
        return self.isVisible() or self.viewer.isVisible()

    def eventFilter(self, obj, ev):                      # noqa: N802 (API Qt)
        from PySide6.QtCore import QEvent
        if obj is getattr(self, 'viewer', None) and ev.type() == QEvent.Type.Show:
            self._shown_later()                          # le texte montré (sa colonne rouverte) : mis à jour
        return super().eventFilter(obj, ev)

    def showEvent(self, ev):                             # noqa: N802 (API Qt)
        super().showEvent(ev)
        self._shown_later()

    def _shown_later(self) -> None:
        """Mis à jour au prochain passage de la boucle : une seule fois quand le panneau et son texte sont montrés
        ensemble (15/12)."""
        if getattr(self, '_shown_due', False):
            return
        self._shown_due = True
        QTimer.singleShot(0, self._shown)

    def _shown(self) -> None:
        self._shown_due = False
        if self._seen() and (self.live.isChecked() or not self.files):
            self._live_refresh()

    def _live_refresh(self) -> None:
        """La mise à jour en direct : pas pendant un calcul, pas pour un très long programme (« Mettre à jour »)."""
        cp = self.win.cam_panel
        if self.editing() or self.retouched:            # en retouche : le texte n'est pas réécrit sous les doigts
            self.timer.stop()
            return
        if getattr(cp, '_computing', False) or getattr(self, '_rapid_busy', False):
            self.timer.start()                           # après le calcul (parcours, vérification des rapides)
            return
        moves = sum(len(tp.moves) for tp in cp.toolpaths if getattr(tp, 'on', True))
        if moves > LIVE_MAX_MOVES:
            self.timer.stop()
            self.status.setText(tr('Long programme ({0} mouvements) : « Mettre à jour » le réécrit').format(moves))
            return
        self.refresh()

    def refresh(self, recompute: bool = False, full: bool = False) -> str:
        """Le programme réécrit d'après les parcours montrés (`recompute` : refaits d'abord si le dessin a changé ;
        `full`, et toujours en retouche : le programme entier, tel qu'il sera écrit — gravures calculées) ; rend le
        texte montré. Retouché à la main (14/12) : rien n'est réécrit (« Actualiser » oublie la retouche), l'avis
        « retouche périmée » suit ; un autre dessin : sa retouche à lui (gardée par dessin), ou son programme."""
        dark = self._dark()
        if dark != self.highlighter.dark:
            self.highlighter.set_dark(dark)
        switched = self._sync_doc()
        if self.retouched and not switched:
            self._retouch_note()
            self._update_stale()
            return self.text.toPlainText()
        cp = self.win.cam_panel
        full = full or self.editing() or bool(self.retouched)
        data = cp.program_preview(recompute=recompute, **({'full': True} if full else {}))
        self._shown_key = str(data.get('key') or '')     # l'état du programme montré : celui d'une retouche
        sig = getattr(cp, 'program_signature', None)
        self._shown_sig = sig() if callable(sig) else None
        self._shown_atts = [list(a) for a in data.get('attachments') or []]
        self.sync_machines(data.get('key') or None)
        self.files, self.warnings, self.note = list(data['files']), list(data['warnings']), data.get('note', '')
        self.given = [d for d in data.get('sections') or () if isinstance(d, dict)]
        self.stopped = len(cp.stopped_active_ops())      # opérations actives tout à l'arrêt : hors du programme
        self.highlighter.set_kind(data.get('extension', ''))
        self._folded = {}
        self._lines_index = {}                           # (son texte entier : `_lines_text`)
        self._sections_of = {}                           # les plages des parcours : à rechercher
        keep = self.file.currentIndex()
        self._loading = True
        self.file.clear()
        for name, _text in self.files:
            self.file.addItem(name)
        self.file.setVisible(len(self.files) > 1)
        self.file.setCurrentIndex(keep if 0 <= keep < len(self.files) else (0 if self.files else -1))
        self._loading = False
        self._rapid_auto()                               # pas de calcul ici (minuteur en direct) : plus tard
        self._show_file(self.file.currentIndex())
        self.follow_op(scroll=False)
        self.timer.stop()                                # ce qu'il a lui-même déclenché ne le relance pas
        self._update_stale()
        return self.text.toPlainText()

    def _show_file(self, i: int) -> None:
        if self._loading:
            return
        text = self.files[i][1] if 0 <= i < len(self.files) else ''
        text = self.retouched.get(i, text)               # retouché à la main : son texte retouché (14/12)
        self.text.setExtraSelections([])
        if text != self.text.toPlainText():
            bar = self.text.verticalScrollBar()
            at = bar.value()
            plain = len(text) > MAX_COLORED or any(len(line) > MAX_LINE for line in text.split('\n'))
            self._plain = plain
            want = None if plain or not getattr(self, 'colored', True) else self.text.document()
            if self.highlighter.document() is not want:
                self.highlighter.setDocument(want)
            self._setting_text = True
            try:
                self.text.set_program(text, self.fold_ranges(i))
            finally:
                self._setting_text = False
            bar.setValue(min(at, bar.maximum()))
        self._fill_outline(i)
        parts = []
        if 0 <= i < len(self.files):
            parts.append(tr('{0} — {1} ligne(s)').format(self.files[i][0], len(text.splitlines())))
        stopped = getattr(self, 'stopped', 0)
        if stopped:
            parts.append('⚠ ' + tr('{0} opération(s) active(s) à l’arrêt : hors du programme').format(stopped))
        if self.warnings:
            parts.append(tr('{0} avertissement(s)').format(len(self.warnings)))
        from ..cam.rapid_check import RAPID_KINDS
        found = getattr(self, 'rapid_issues', None) or []
        rapids = [r for r in found if r.kind in RAPID_KINDS]
        if rapids:
            parts.append('⚠ ' + tr('{0} rapide(s) à vérifier (plan du programme)').format(len(rapids)))
        if len(found) > len(rapids):                     # avis : relecture, programme appelé, décalage
            parts.append('⚠ ' + tr('{0} avis de la vérification des rapides (plan du programme)')
                         .format(len(found) - len(rapids)))
        if not found and self.files and not getattr(self, 'rapids_done', True):
            parts.append(tr('rapides non vérifiés : « Rapides »'))
        if self.note:
            parts.append(self.note)
        if self.retouched:
            parts.append('✎ ' + tr('retouché à la main'))
        self.status.setText(' ; '.join(parts))
        self.status.setToolTip('\n'.join('• ' + str(w) for w in self.warnings[:30]))
        self.buttons['all'].setVisible(bool(stopped))
        self.buttons['copy'].setEnabled(bool(text))
        for key in ('fold', 'unfold'):
            self.buttons[key].setEnabled(bool(self.text.regions))

    def show_all(self) -> None:
        """« Tout en marche » : les parcours à l'arrêt des opérations de nouveau en marche — le programme entier."""
        self.win.cam_panel.all_paths_on()
        self.refresh()

    # --- le lien avec le panneau FAO ---------------------------------------------------------------------------------
    def _lines(self, i: int) -> list:
        """Les lignes du fichier `i`, sans casse ni accents (gardées tant que le programme ne change pas)."""
        if i not in self._folded:
            self._folded[i] = _fold(self.files[i][1]).split('\n') if 0 <= i < len(self.files) else []
        return self._folded[i]

    def find_lines(self, name: str) -> list:
        """[(fichier, ligne)] des lignes du programme qui nomment `name` (sans casse ni accents), dans l'ordre."""
        want = _fold(name).strip()
        if not want:
            return []
        if '\n' in want:                                 # (un nom sur deux lignes : ligne à ligne, comme avant)
            return [(i, k) for i in range(len(self.files)) for k, line in enumerate(self._lines(i)) if want in line]
        import bisect
        out = []
        for i in range(len(self.files)):                 # dans le texte entier (15/12 : 0,8 s par nom ligne à ligne
            text, starts = self._lines_text(i)           # sur un programme de 193 000 lignes)
            at = text.find(want)
            while at >= 0:
                k = bisect.bisect_right(starts, at) - 1
                out.append((i, k))
                at = text.find(want, starts[k + 1]) if k + 1 < len(starts) else -1
        return out

    def _lines_text(self, i: int) -> tuple:
        """(les lignes de `_lines(i)` jointes, le rang du premier caractère de chacune), gardé avec elles."""
        lines = self._lines(i)
        kept = self.__dict__.setdefault('_lines_index', {}).get(i)
        if kept is None or kept[0] is not lines:
            starts, at = [], 0
            for line in lines:
                starts.append(at)
                at += len(line) + 1
            kept = self._lines_index[i] = (lines, '\n'.join(lines), starts)
        return kept[1], kept[2]

    # --- le plan du programme (demande du 15/11, 20 h 55) ---------------------------------------------------------------
    def given_of(self, i: int) -> list:
        """Les plages données par le post pour le fichier `i`, valides, de haut en bas (les plus larges d'abord)."""
        if not self.given or not 0 <= i < len(self.files):
            return []
        text = self.files[i][1]
        cache = self.__dict__.setdefault('_given_of', {})        # par fichier : (son texte, ses plages)
        kept = cache.get(i)
        if kept is None or kept[0] is not text or kept[1] is not self.given:
            n = text.count('\n') + 1
            out = [d for d in self.given if d.get('file') == i and 0 <= d['first'] <= d['last'] < n]
            kept = cache[i] = (text, self.given, sorted(out, key=lambda d: (d['first'], -d['last'])))
        return kept[2]

    def fold_ranges(self, i: int) -> list:
        """Les plages repliables du fichier `i`, en plus des blocs du langage : celles du post, sinon celles des
        parcours retrouvés par leur nom."""
        given = self.given_of(i)
        if given:
            return [(d['first'], d['last']) for d in given]
        return [(a, b) for a, b, _tp in self.sections(i)]

    def outline_rows(self, i: int | None = None) -> list:
        """[(première ligne, dernière ligne, libellé, genre, opération)] du plan du fichier `i` (celui qui est
        montré) : les plages du post ; sans elles, les parcours retrouvés par leur nom."""
        i = self.file.currentIndex() if i is None else i
        given = self.given_of(i)
        if given:
            return [(d['first'], d['last'], d['label'] or d['name'] or d['kind'], d['kind'], d['op_id'])
                    for d in given]
        return [(a, b, tp.name, 'parcours', tp.op_id) for a, b, tp in self.sections(i)]

    def _fill_outline(self, i: int) -> None:
        from PySide6.QtWidgets import QTreeWidgetItem
        tree = self.outline
        rows = self.outline_rows(i)
        if rows == getattr(self, '_outline_shown', None) and tree.topLevelItemCount():
            self._fill_rapids(i)                         # les rapides : liens vers le fichier montré
            return                                       # le même plan : sa ligne choisie, ses branches gardées
        self._outline_shown = rows
        tree.clear()
        stack = []                                       # [(dernière ligne, ligne du plan)] : les plages ouvertes
        for first, last, label, kind, op_id in rows:
            while stack and first > stack[-1][0]:
                stack.pop()
            it = QTreeWidgetItem([label, f'{first + 1}–{last + 1}'])
            it.setData(0, Qt.ItemDataRole.UserRole, (first, last, op_id))
            it.setToolTip(0, f'{label} — {kind}')
            (stack[-1][1].addChild if stack else tree.addTopLevelItem)(it)
            stack.append((last, it))
        tree.expandAll()
        self._fill_rapids(i)

    def check_rapids(self, force: bool = False, show: bool = False) -> list:
        """Les rapides du programme montré vérifiés (cam.rapid_check) : d'office jusqu'à RAPID_AUTO_LINES lignes,
        sinon au bouton « Rapides » (`force`, qui refait aussi le calcul) ; les cas en tête du plan. Même texte, même
        réglage FAO, même brut, mêmes programmes appelés : le résultat d'avant ; vérification annulée : retenue
        jusqu'au prochain changement du texte (`force` la refait). Programme réécrit pendant le calcul : résultat
        périmé, pas montré (`_rapid_auto` reprend avec le nouveau texte). `show` : la ligne d'état refaite."""
        if getattr(self, '_rapid_busy', False):          # pendant le calcul (son avancement) : pas un second
            return getattr(self, 'rapid_issues', None) or []
        timer = getattr(self, 'rapid_timer', None)
        if timer is not None:
            timer.stop()
        self.rapid_issues = []
        b = self.buttons.get('rapids')
        if b is not None:
            b.setEnabled(bool(self.files))
        lines = sum(t.count('\n') + 1 for _n, t in self.files)
        self.rapids_done = bool(self.files) and (force or lines <= RAPID_AUTO_LINES)
        if self.rapids_done:
            key = self._rapid_key(fresh=force)
            cache = getattr(self, '_rapid_cache', None)
            kept = None if force else self._rapid_kept()
            if not force and key is not None and cache is not None and cache[0] == key:
                self.rapid_issues = list(cache[1])
            elif kept is not None:
                self.rapid_issues = kept                 # annulée : retenue jusqu'au prochain changement du texte
            else:
                from ..cam import rapid_check as RC
                files = list(self.files)
                self._rapid_busy = True
                try:
                    found = self.win.cam_panel.rapid_issues((), files)
                except Exception as ex:                  # noqa: BLE001 — relecture en défaut : dite dans le plan
                    found = [RC.Issue('relecture', detail=tr('Vérification des rapides impossible : {0}').format(ex))]
                finally:
                    self._rapid_busy = False
                if key is not None and not any(i.kind in ('relecture',) + RC.UNCHECKED_KINDS for i in found):
                    self._rapid_cache = (key, list(found))   # annulé, en défaut : pas gardé
                cancelled = any(i.kind == 'annule' for i in found)
                self._rapid_cancel = (self._text_key(files), list(found)) if cancelled else None
                if self.files != files:                  # réécrit pendant le calcul : résultat périmé, pas montré
                    self._rapid_auto()
                    return self.rapid_issues
                self.rapid_issues = found
        self._fill_rapids()
        if show:
            self._show_file(self.file.currentIndex())
        return self.rapid_issues

    def _rapid_kept(self) -> list | None:
        """La vérification annulée de ce texte même (retenue jusqu'à son prochain changement), sinon None."""
        kept = getattr(self, '_rapid_cancel', None)
        if kept is None or not self.files or kept[0] != self._text_key(self.files):
            return None
        return list(kept[1])

    def _rapid_auto(self) -> None:
        """Au rafraîchissement (minuteur en direct compris), jamais de calcul : le résultat gardé s'il vaut encore (ou
        la vérification annulée de ce même texte) ; sinon, programme court, un calcul quand le texte n'a plus changé
        depuis RAPID_STABLE_MS (hors de `refresh`, sans boucle imbriquée) ; long, au bouton « Rapides »."""
        from PySide6.QtCore import QTimer
        if getattr(self, '_rapid_busy', False):          # rafraîchi pendant un calcul (son avancement) : il finit
            return
        if getattr(self, 'rapid_timer', None) is None:
            self.rapid_timer = QTimer(self)
            self.rapid_timer.setSingleShot(True)
            self.rapid_timer.setInterval(RAPID_STABLE_MS)
            self.rapid_timer.timeout.connect(lambda: self._rapid_due())
        self.rapid_timer.stop()
        b = self.buttons.get('rapids')
        if b is not None:
            b.setEnabled(bool(self.files))
        key = self._rapid_key() if self.files else None
        cache = getattr(self, '_rapid_cache', None)
        kept = self._rapid_kept()
        if key is not None and cache is not None and cache[0] == key:
            self.rapid_issues, self.rapids_done = list(cache[1]), True
        elif kept is not None:
            self.rapid_issues, self.rapids_done = kept, True        # annulée : pas relancée d'office
        else:
            self.rapid_issues, self.rapids_done = [], False
            lines = sum(t.count('\n') + 1 for _n, t in self.files)
            if self.files and lines <= RAPID_AUTO_LINES:
                self.rapid_timer.start()
        self._fill_rapids()

    def _rapid_due(self) -> None:
        """Le texte n'a plus changé : la vérification d'office, le programme à l'écran (le panneau, ou son texte dans
        sa colonne : `_seen`). Un autre calcul suivi en cours (parcours, vérification d'avant l'écriture : sa boucle
        d'attente laisse passer ce minuteur) : pas de calcul imbriqué, le minuteur est réarmé."""
        from . import progress
        if getattr(self, '_loading', False) or getattr(self, '_rapid_busy', False) or not self._seen():
            return
        if progress.busy() or getattr(self.win.cam_panel, '_computing', False):
            self.rapid_timer.start()                     # après ce calcul
            return
        self.check_rapids(show=True)

    @staticmethod
    def _text_key(files) -> str:
        """Empreinte des seuls fichiers [(nom, texte)] du programme."""
        import hashlib
        h = hashlib.sha1()
        for n, t in files:
            h.update(str(n).encode('utf-8', 'replace') + b'\0' + str(t).encode('utf-8', 'replace') + b'\0')
        return h.hexdigest()

    def _rapid_key(self, fresh: bool = False) -> str | None:
        """Empreinte de ce dont dépend la vérification : les fichiers, le réglage FAO, le brut, les Z de F10, les
        programmes appelés et leurs dates (`_called` : relues au plus une fois par RAPID_DATES_S secondes, `fresh` :
        maintenant)."""
        import hashlib
        import json
        h = hashlib.sha1()
        text = self._text_key(self.files)
        h.update(text.encode('ascii'))
        try:
            cp = self.win.cam_panel
            h.update(json.dumps(cp.setup().to_dict(), sort_keys=True, default=str).encode('utf-8'))
            h.update(repr(cp.rapid_box()).encode('utf-8'))
            if (getattr(cp.setup(), 'stock2d', None) or {}).get('kind') == 'contour':        # sa forme, dessinée
                from ..core import stock2d
                h.update(repr(stock2d.box_for(cp.doc, cp.setup())).encode('utf-8'))
            for k in ('fao/rapides_seuil', 'fao/z_degagement', 'fao/z_surface', 'fao/z_approche',
                      'fao/chemins_programmes'):
                h.update(repr(self.win.settings.value(k)).encode('utf-8'))
            h.update(repr(self._called(text, fresh)).encode('utf-8', 'replace'))
        except Exception:                                # noqa: BLE001 — réglage illisible : rien de gardé
            return None
        return h.hexdigest()

    def _called(self, text: str, fresh: bool = False) -> list:
        """Les programmes appelés et leurs dates (`rapid_check.called_programs` : des lectures, du réseau peut-être),
        gardés RAPID_DATES_S secondes pour un même texte (`text` : son empreinte ; `fresh` : relus maintenant) ; rien
        au-delà de RAPID_AUTO_LINES lignes (vérifié au bouton seulement, sans relire à chaque rafraîchissement)."""
        import time
        from ..cam import ncpaths
        from ..cam import rapid_check as RC
        if sum(t.count('\n') + 1 for _n, t in self.files) > RAPID_AUTO_LINES:
            return []
        kept = getattr(self, '_called_kept', None)
        now = time.monotonic()
        if not fresh and kept is not None and kept[0] == text and now - kept[1] < RAPID_DATES_S:
            return kept[2]
        found = RC.called_programs(self.files, ncpaths.mappings())
        self._called_kept = (text, now, found)
        return found

    def _fill_rapids(self, i: int | None = None) -> None:
        """La branche « Rapides à vérifier » en tête du plan : un cas par ligne (un clic : sa ligne, dans le fichier
        montré, `i`, sinon celui de la liste) ; retirée s'il n'y en a pas."""
        from PySide6.QtWidgets import QTreeWidgetItem
        from ..cam import rapid_check as RC
        tree = self.outline
        for k in range(tree.topLevelItemCount() - 1, -1, -1):
            if tree.topLevelItem(k).data(0, RAPID_ROLE) == 'rapides':
                tree.takeTopLevelItem(k)
        issues = getattr(self, 'rapid_issues', None) or []
        if not issues:
            return
        fi = self.file.currentIndex() if i is None else i
        shown = self.files[fi][0] if 0 <= fi < len(self.files) else None
        head = QTreeWidgetItem(['⚠ ' + tr('Rapides à vérifier ({0})').format(len(issues)), ''])
        head.setData(0, RAPID_ROLE, 'rapides')
        head.setToolTip(0, RC.summary(issues))
        for iss in issues[:RAPID_LISTED]:
            it = QTreeWidgetItem([iss.text(), str(iss.line) if iss.line else ''])
            it.setToolTip(0, iss.text())
            if iss.line and iss.name == shown:
                it.setData(0, Qt.ItemDataRole.UserRole, (iss.line - 1, iss.line - 1, ''))
            head.addChild(it)
        tree.insertTopLevelItem(0, head)
        head.setExpanded(len(issues) <= 20)

    def set_outline_shown(self, on: bool) -> None:
        """☰ et le menu Vue : le plan du programme déplié (`on`) ou replié en bande ; retenu."""
        self.fold_outline(not on)

    def outline_folded(self) -> bool:
        """Le plan du programme est-il replié en sa bande étroite ?"""
        return self.outline.isHidden()

    def fold_outline(self, folded: bool, remember: bool = True) -> None:
        """Le plan du programme replié en une bande étroite « ▸ » à gauche du texte (un clic sur elle le déplie), ou
        déplié à sa largeur retenue — de quoi lire ses lignes, en laissant sa place au texte, même dans la colonne
        étroite du texte. ☰ et le menu Vue suivent ; retenu (`fao/programme_plan` : vrai = déplié), sa largeur aussi."""
        from PySide6.QtWidgets import QSizePolicy
        folded = bool(folded)
        col, head = self.plan_col, self.plan_head
        if folded and remember and not self.outline.isHidden():
            self._outline_moved()                        # la largeur dépliée, retenue (pas au démarrage)
        self.outline.setVisible(not folded)
        if folded:
            col.setFixedWidth(OUTLINE_BAND)
            total = sum(self.split.sizes())
            if total > OUTLINE_BAND:                     # la place rendue au texte (le séparateur ne la donne pas)
                self.split.setSizes([OUTLINE_BAND, total - OUTLINE_BAND])
            head.setText('▸')
            head.setToolTip(tr('Déplier le plan du programme (retenu)'))
            head.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)   # toute la bande
        else:
            col.setMinimumWidth(0)
            col.setMaximumWidth(16777215)
            head.setText('▾ ' + tr('Plan du programme'))
            head.setToolTip(tr('Replier le plan du programme en une bande étroite (retenu)'))
            head.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self._outline_width_back()
        b = self.buttons.get('outline')
        if b is not None and b.isChecked() == folded:
            b.setChecked(not folded)
        if remember:
            self.win.settings.setValue(OUTLINE_KEY, not folded)
            self._auto_folded = False                    # choisi : plus rien d'office (`outline_for_room`)
            self._kept_open = not folded                 # déplié par l'utilisateur : plus replié d'office (29/11)

    def outline_for_room(self, lack: int) -> bool:
        """La place du dessin à côté de la colonne Datron (29/11, un écran de 1920 px) : `lack` px lui manquent — le
        plan déplié est replié d'office en sa bande (pas retenu : le choix reste) ; il a `-lack` px de trop, de quoi
        rendre le plan replié d'office — il est rendu déplié. Rend vrai si le plan a changé. Déplié par l'utilisateur
        (`fold_outline` retenu) : jamais replié d'office ensuite, même la place serrée, jusqu'à ce qu'il le replie."""
        if lack > 0 and not self.outline_folded() and not getattr(self, '_kept_open', False):
            self.fold_outline(True, remember=False)
            self._auto_folded = True
            return True
        if lack < -(self.outline_width() + 40) and self.outline_folded() and getattr(self, '_auto_folded', False):
            self._auto_folded = False
            self.fold_outline(False, remember=False)
            return True
        return False

    def outline_released(self) -> bool:
        """Le texte n'est plus dans sa colonne à côté de la colonne Datron — détaché, fermé (29/11) : le
        plan replié d'office pour la place du dessin (`outline_for_room`) est rendu déplié ; replié par l'utilisateur,
        il le reste. Rend vrai si le plan a changé."""
        if self.outline_folded() and getattr(self, '_auto_folded', False):
            self._auto_folded = False
            self.fold_outline(False, remember=False)
            return True
        return False

    def outline_width(self) -> int:
        """La largeur retenue du plan déplié (au moins de quoi lire ses lignes)."""
        try:
            w = int(float(self.win.settings.value(OUTLINE_WIDTH_KEY, 190) or 190))
        except (TypeError, ValueError):
            w = 190
        return max(OUTLINE_MIN, w)

    def _outline_width_back(self) -> None:
        """Le plan déplié à sa largeur retenue, le texte gardant au moins TEXT_MIN (la colonne étroite du texte :
        moitié moitié, le plan jamais plus étroit que sa bande)."""
        total = sum(self.split.sizes())
        w = self.outline_width()
        if total <= 0:                                   # pas encore mis en page : d'après la fenêtre
            self.split.setSizes([w, max(TEXT_MIN, 600)])
            return
        w = min(w, total - TEXT_MIN) if total - TEXT_MIN >= OUTLINE_MIN else max(OUTLINE_BAND + 1, total // 2)
        self.split.setSizes([w, max(1, total - w)])

    def _outline_moved(self) -> None:
        """Le séparateur tiré (ou le plan replié) : la largeur du plan déplié, retenue."""
        if self.outline.isHidden():
            return
        w = self.split.sizes()[0] if self.split.count() else 0
        if w > OUTLINE_BAND + 4:
            self.win.settings.setValue(OUTLINE_WIDTH_KEY, int(w))

    def goto_section(self, item) -> None:
        """Un clic dans le plan : la plage montrée (dépliée, surlignée, amenée à l'écran) ; son opération, s'il y en
        a une, choisie dans le panneau FAO."""
        data = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if not data:
            return
        first, last, op_id = data
        cp = self.win.cam_panel
        ops = cp.setup().operations
        row = next((r for r, o in enumerate(ops) if op_id and o.id == op_id), -1)
        fi = self.file.currentIndex()
        if row >= 0 and row not in {x.row() for x in cp.ops.selectedIndexes()}:
            cp.ops.selectRow(row)                        # (le panneau FAO prévient : `follow_op` surligne l'opération)
        if self.file.currentIndex() != fi:               # … et a pu montrer un autre fichier, où elle commence :
            self.file.setCurrentIndex(fi)                # on reste dans celui dont on a cliqué le plan
        view = self.text
        view.reveal(first)
        if view.is_folded(first):
            view.toggle_fold(first)
        view.set_bands([(first, last)])
        block = view.document().findBlockByNumber(first)
        view.setTextCursor(QTextCursor(block))
        view.centerCursor()

    def sections(self, i: int | None = None) -> list:
        """[(première ligne, dernière ligne, parcours)] des parcours montrés dans le fichier `i` (celui qui est
        montré), lignes numérotées de 0. Le post les a données (`PostResult.sections`) : les siennes, exactes.
        Sinon : chacun de la ligne qui le nomme (la n-ième de ce nom, comme `locate`) à celle
        d'avant le parcours suivant ; le dernier jusqu'à la fin du bloc du langage qui le contient, sinon du fichier
        (sans les lignes vides de la fin)."""
        i = self.file.currentIndex() if i is None else i
        if not 0 <= i < len(self.files):
            return []
        given = self.given_of(i)
        if given:
            from types import SimpleNamespace
            return [(d['first'], d['last'], SimpleNamespace(op_id=d['op_id'], name=d['name'] or d['label']))
                    for d in given if d['op_id']]
        cache = self.__dict__.setdefault('_sections_of', {})     # par fichier : (son texte, ses plages) — refaites
        kept = cache.get(i)                                      # quand le texte change (`refresh` les oublie)
        if kept is not None and kept[0] is self.files[i][1]:
            return kept[1]
        out = self._find_sections(i)
        cache[i] = (self.files[i][1], out)
        return out

    def _find_sections(self, i: int) -> list:
        """Les plages des parcours du fichier `i`, cherchées par leur nom (voir `sections`, qui les garde)."""
        cp = self.win.cam_panel
        written = getattr(cp, 'written_only', None) or getattr(cp, '_writable', None)   # ceux que le programme écrit :
        #                                                  pas une opération désactivée
        paths = [tp for tp in cp.toolpaths if getattr(tp, 'on', True)]
        shown = [tp for tp in (written(paths) if written is not None else paths) if tp.name]
        raw = self.files[i][1].split('\n')
        if not shown or len(raw) * len(shown) > MAX_SECTION_WORK:
            return []
        if len(self._lines(i)) != len(raw):              # le texte du fichier a changé sans `refresh` : relu
            self._folded.pop(i, None)
        rank, starts, found = {}, [], {}
        for tp in shown:
            key = _fold(tp.name).strip()
            k = rank.get(key, 0)
            rank[key] = k + 1
            if key not in found:
                found[key] = self.find_lines(tp.name)
            if k < len(found[key]) and found[key][k][0] == i and found[key][k][1] < len(raw):
                starts.append((found[key][k][1], tp))
        starts.sort(key=lambda st: st[0])
        blocks = fold_regions(self.files[i][1])
        out = []
        for j, (line, tp) in enumerate(starts):
            if j + 1 < len(starts):
                last = starts[j + 1][0] - 1
            else:
                inside = [b for a, b in blocks if a < line <= b]
                last = min(inside) if inside else len(raw) - 1
            while last > line and not raw[last].strip():
                last -= 1
            if last >= line and not (out and out[-1][0] == line):
                out.append((line, last, tp))
        return out

    def fold_paths(self, on: bool = True) -> None:
        """« Replier » : chaque parcours sous sa première ligne (sans parcours reconnu : les blocs les plus
        profonds du langage) ; « Déplier » : tout le programme montré."""
        view = self.text
        if not on:
            view.fold_all(False)
            return
        heads = {a for a, b, _tp in self.sections() if b > a}
        if heads:
            view.folded = {a for a in heads if view.end_of(a) >= 0}
            view._apply_folds()
        elif view.regions:
            view.fold_all(True, depth=max(view.depth_of(a) for a, _b in view.regions))

    def locate(self, op):
        """(fichier, ligne) où commence l'opération `op` dans le programme : la ligne qui porte le nom de son premier
        parcours en marche — la n-ième de ce nom si d'autres parcours en marche avant lui le portent aussi ; None si
        elle n'est pas dans le programme ou introuvable."""
        for fi in range(len(self.files)):               # le post a donné ses plages : la première de l'opération
            for d in self.given_of(fi):
                if d['op_id'] and d['op_id'] == op.id:
                    return fi, d['first']
        cp = self.win.cam_panel
        shown = [tp for tp in cp.toolpaths if getattr(tp, 'on', True) and tp.name]
        mine = next((tp for tp in shown if tp.op_id == op.id), None)
        if mine is None:
            return None
        rank = sum(1 for tp in shown[:shown.index(mine)] if _fold(tp.name) == _fold(mine.name))
        found = self.find_lines(mine.name)
        if not found:
            return None
        return found[rank] if rank < len(found) else found[0]

    def follow_op(self, scroll: bool = True) -> int:
        """L'opération choisie dans le panneau FAO retrouvée dans le programme : sa première ligne surlignée et,
        quand c'est le choix qui change (`scroll`), amenée à l'écran (dans son fichier). Rend cette ligne ; -1 sans
        elle. Fenêtre cachée : rien."""
        if not self._seen() and scroll:
            return -1
        cp = self.win.cam_panel
        self.text.setExtraSelections([])
        self.text.set_bands([])
        rows = sorted({i.row() for i in cp.ops.selectedIndexes()})
        ops = cp.setup().operations
        chosen = [ops[r] for r in rows if r < len(ops)]
        if not chosen or not self.files:
            return -1
        ids = {o.id for o in chosen}

        def bands() -> None:                             # toute la plage des opérations choisies, dans le fichier
            self.text.set_bands([(a, b) for a, b, tp in self.sections() if tp.op_id in ids])   # montré : discrète
        at = next((found for found in (self.locate(o) for o in chosen) if found is not None), None)
        if at is None:                                   # (la première choisie est cachée : la suivante)
            bands()
            return -1
        fi, line = at
        if fi != self.file.currentIndex():
            if not scroll:
                bands()                                  # dans un autre fichier : montré quand on choisit l'opération
                return -1
            self.file.setCurrentIndex(fi)
        bands()
        if scroll:                                       # choisie à l'instant : son bloc déplié ; un rafraîchissement
            self.text.reveal(line)                       # laisse les replis comme ils sont
            if self.text.is_folded(line):
                self.text.toggle_fold(line)
        block = self.text.document().findBlockByNumber(line)
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor(255, 212, 59, 90))
        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel.cursor = QTextCursor(block)
        self.text.setExtraSelections([sel])
        if scroll:
            self.text.setTextCursor(QTextCursor(block))
            self.text.centerCursor()
        return line

    # --- copier, enregistrer ---------------------------------------------------------------------------------------------
    def copy(self) -> None:
        QApplication.clipboard().setText(self.text.toPlainText())
        self.status.setText(tr('Programme copié'))

    def export_png(self, path: str | None = None) -> str:
        """L'image du programme en PNG, comme NeoDrive l'exporte (demande du 28/11) : `path`, sinon demandé ;
        rend le chemin écrit ('' : rien)."""
        from ..cam import program_png
        out = program_png.export(self.win, path)
        if out:
            self.status.setText(tr('Image du programme écrite : {0}').format(out))
        return out

    def save(self) -> None:
        """Le programme écrit dans un fichier : le post-traitement du panneau FAO (contrôles, journal, dossier, fichiers
        joints) ; une retouche à la main y est prise (`retouch_state`, `cam_panel._retouch_plan`, 14/12)."""
        self.win.cam_panel.post_process()
        self.refresh()

    # --- retoucher, actualiser, détacher (demande du 14/12) -----------------------------------------------------------
    def editing(self) -> bool:
        """Le texte est-il modifiable (« Retoucher ») ?"""
        return not self.text.isReadOnly()

    def set_editing(self, on: bool) -> bool:
        """« Retoucher » : le texte modifiable — le programme entier d'abord réécrit tel qu'il sera écrit (gravures
        calculées), tous ses blocs dépliés —, ou de nouveau en lecture seule (la retouche reste, jusqu'à
        « Actualiser »). Un programme que le post refuse d'écrire (fautes) : pas de retouche, la raison dite. Rend
        l'état obtenu."""
        on = bool(on)
        if on and not self.editing() and not self.retouched:
            self.text.setReadOnly(False)                 # (avant : `refresh` le sait, le programme entier)
            self.refresh(full=True)
            if not any(str(t).strip() for _n, t in self.files):
                self.text.setReadOnly(True)              # rien d'écrit : rien à retoucher (jamais un texte vide)
                why = '; '.join(str(w) for w in self.warnings[-3:]) or self.note
                self.refresh()
                self.buttons['edit'].setChecked(False)
                self.status.setText('⚠ ' + tr('Pas de retouche : le post n’écrit pas ce programme ({0}). Corriger les '
                                              'opérations, puis « Actualiser »').format(why))
                return False
        self.text.setReadOnly(not on)
        if on:
            self.text.fold_all(False)                    # rien de caché sous un bloc replié pendant la retouche
            self.text.setFocus()
        b = self.buttons['edit']
        b.blockSignals(True)
        b.setChecked(on)
        b.blockSignals(False)
        if on or self.retouched:
            self._retouch_note()
        elif self.files:
            self._show_file(self.file.currentIndex())    # la ligne d'état ordinaire rendue
        return on

    def _text_edited(self) -> None:
        """Une frappe dans le texte en retouche : le texte du fichier montré retenu (le même que celui du post :
        plus retouché). La première retouche retient l'état du programme montré : son post, son empreinte, ses
        fichiers joints."""
        if self._setting_text or self.text.isReadOnly() or self._loading:
            return
        i = self.file.currentIndex()
        if not 0 <= i < len(self.files):
            return
        text = self.text.toPlainText()
        if text == self.files[i][1]:
            self.retouched.pop(i, None)
        else:
            if not self.retouched:
                self._retouch_key, self._retouch_sig = self._shown_key, self._shown_sig
                self._retouch_atts, self._retouch_count = list(self._shown_atts), len(self.files)
                self._retouch_doc = getattr(self.win.canvas, 'doc', None)
            self.retouched[i] = text
        if not self.retouched:
            self.stale_bar.hide()
        self._retouch_note()

    def _retouch_note(self) -> None:
        """La ligne d'état dit la retouche (ce qui est retouché, ce que font « Enregistrer » et « Actualiser »)."""
        if self.retouched:
            names = ', '.join(self.files[i][0] for i in sorted(self.retouched) if 0 <= i < len(self.files))
            self.status.setText('✎ ' + tr('Programme retouché à la main ({0}) : il n’est plus réécrit d’après les '
                                          'parcours ; « Enregistrer » l’écrit tel quel, « Actualiser » le réécrit '
                                          '(la retouche est perdue)').format(names))
        elif self.editing():
            self.status.setText('✎ ' + tr('Retouche : le programme entier, tel qu’il sera écrit, se modifie ici '
                                          '(Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+Z)'))

    _PACK = ('retouched', '_retouch_key', '_retouch_sig', '_retouch_atts', '_retouch_count')

    def _sync_doc(self) -> bool:
        """Le dessin affiché a changé (autre onglet) : la retouche de l'autre est gardée pour lui, celle de celui-ci
        (s'il en a une) reprise. Rend vrai si le dessin a changé."""
        doc = getattr(getattr(self.win, 'canvas', None), 'doc', None)
        if self._retouch_doc is doc:
            return False
        old = self._retouch_doc
        if old is not None and self.retouched:
            self._stash[id(old)] = (old, {k: getattr(self, k) for k in self._PACK})
        got = self._stash.pop(id(doc), None)
        state = got[1] if got is not None and got[0] is doc else None
        self.forget_retouch(refresh=False)
        if state:
            for k, v in state.items():
                setattr(self, k, v)
        self._retouch_doc = doc
        return True

    def forget_retouch(self, refresh: bool = False) -> None:
        """La retouche à la main oubliée (le programme de nouveau écrit d'après les parcours) ; `refresh` : réécrit."""
        self.retouched = {}
        self._retouch_key, self._retouch_sig, self._retouch_atts, self._retouch_count = '', None, [], 0
        self.stale_bar.hide()
        if refresh:
            self.refresh()

    def retouch_state(self) -> dict | None:
        """La retouche du dessin affiché, pour le post-traitement : {'files' : {rang : texte}, 'key' : son post,
        'now' : le post du dessin, 'stale' : l'état du programme a changé depuis, 'count' : nombre de fichiers,
        'atts' : noms des fichiers joints par rang} ; None sans retouche."""
        self._sync_doc()
        if not self.retouched:
            return None
        sig = getattr(self.win.cam_panel, 'program_signature', None)
        now = sig() if callable(sig) else None
        return {'files': dict(self.retouched), 'key': self._retouch_key, 'now': now[0] if now else '',
                'stale': now != self._retouch_sig, 'count': self._retouch_count, 'atts': list(self._retouch_atts)}

    def _update_stale(self) -> None:
        """L'avis « retouche périmée » au-dessus du texte : machine changée, ou parcours, opérations, réglages
        changés depuis la retouche."""
        st = self.retouch_state() if self.retouched else None
        if not st or not st['stale']:
            self.stale_bar.hide()
            return
        if st['now'] != st['key']:
            text = tr('Retouche périmée : faite pour la machine « {0} », le dessin est maintenant pour « {1} ». Elle '
                      'ne sera jamais écrite pour cette machine ; « Actualiser » réécrit le programme').format(
                          st['key'], st['now'])
        else:
            text = tr('Retouche périmée : les parcours, les opérations ou les réglages ont changé depuis la '
                      'retouche. « Enregistrer » demandera quoi écrire ; « Actualiser » réécrit le programme '
                      '(la retouche est perdue)')
        self.stale_bar.setText('⚠ ' + text)
        self.stale_bar.show()

    def _drop_retouch_for_machine(self) -> bool:
        """Une autre machine choisie pendant une retouche : l'abandonner (demandé) ? Rend vrai si elle l'est."""
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(self, tr('Programme machine'), tr(
                'La retouche à la main est le programme de la machine « {0} » : elle ne s’écrit jamais pour une autre '
                'machine. Changer de machine et abandonner la retouche ?').format(self._retouch_key)
        ) != QMessageBox.StandardButton.Yes:
            return False
        self.forget_retouch()
        return True

    def actualise(self, confirm: bool = True):
        """« Actualiser » : les parcours refaits si le dessin a changé, le programme réécrit ; retouché à la main,
        la retouche oubliée — demandé d'abord (`confirm` faux : sans question). Rend le texte montré ; None :
        abandonné (la retouche reste)."""
        self._sync_doc()
        if self.retouched:
            if confirm:
                from PySide6.QtWidgets import QMessageBox
                if QMessageBox.question(self, tr('Programme machine'), tr(
                        'Oublier la retouche à la main et réécrire le programme d’après les parcours ?')
                ) != QMessageBox.StandardButton.Yes:
                    return None
            self.forget_retouch()
        return self.refresh(recompute=True)

    def _text_holder(self):
        """Le panneau qui porte le texte : sa colonne à part, sinon la fenêtre Programme (None : aucun)."""
        d = self.text_dock()
        if d is not None and d.widget() is self.viewer:
            return d
        return getattr(self.win, 'dock_program', None)

    def detach(self):
        """« Détacher » : le texte du programme dans sa fenêtre à part (le panneau qui le porte détaché, à une taille
        de lecture), ou de retour dans sa colonne. Rend vrai s'il est détaché ; None : rien pour le porter."""
        dock = self._text_holder()
        if dock is None:
            return None
        cols = getattr(self.win, 'columns', None)
        if cols is not None and hasattr(cols, 'toggle_floating'):
            on = bool(cols.toggle_floating(dock))
        else:
            on = not dock.isFloating()
            dock.setFloating(on)
        if on and dock.isFloating():
            dock.show()
            if dock.width() < 600 or dock.height() < 400:
                dock.resize(max(dock.width(), 900), max(dock.height(), 680))
            dock.raise_()
            dock.activateWindow()
        self._window_tip()
        return bool(dock.isFloating())

    def _window_tip(self) -> None:
        dock = self._text_holder()
        out = dock is not None and dock.isFloating()
        self.buttons['window'].setToolTip(
            tr('Remettre le programme dans sa colonne') if out else
            tr('Détacher le programme dans sa fenêtre à part (redimensionnable, sur un autre écran…)'))

    def sizeHint(self) -> QSize:                         # noqa: N802 (API Qt)
        lay = self.layout()                              # au moins la rangée du haut d'une ligne (29/11, `RowFlow`)
        return QSize(max(620, lay.sizeHint().width() if lay is not None else 0), 720)
