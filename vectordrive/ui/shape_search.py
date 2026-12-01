"""Dessins semblables et dossiers indexés (demande du 27/11 : « New fonction reconnaissance dessin/forme
user_full_parametrable : Indexage manuel de certains dossiers pour accélérer par la suite. Assistant IA peut accèder à
cet index. »).

Un panneau de colonne (demande du 28/11 : « recherche de forme devient un élément affichable en colonne » ; avant :
une fenêtre non modale), trois onglets :
- Recherche : d'après la sélection (sinon le dessin entier), un fichier, ou des critères (dimensions, contours, texte
  contenu, nom) → les dessins de l'index classés par ressemblance, avec leur score et leur croquis ; double clic :
  ouvert ;
- Ressemblance : invariances (taille, rotation, miroir, emplacement), poids de chaque critère, exigence, seuil,
  nombre de résultats ;
- Index : les dossiers choisis (ajout, retrait), les formats, les réglages de l'indexation, « Mettre à jour
  l'index » à la main, dans un fil de calcul (avancement, Annuler) : on continue de travailler pendant ce temps,
  panneau masqué compris.

Dans une colonne étroite (sous `FOLD_PX`), la mise en page se replie : libellés au-dessus de leur champ, aperçu sous
les résultats, colonnes Dimensions, Contours et Dossier retirées des résultats (dites sous l'aperçu) ; aucune taille
mini n'élargit la colonne.

Demande du 01/12 (« Possibilité de chercher que parmi une sélection de dossiers. Fenetre choix des dossiers à
indexer : on doit pouvoir faire une sélection multiple; ») : « Chercher dans » (onglet Recherche, dès deux dossiers
indexés) coche les dossiers où chercher, tous d'office (`formes/recherche_exclus` retient les décochés) ; la fenêtre
d'ajout choisit plusieurs dossiers d'un coup (Ctrl, Maj), « Retirer » retire tous les dossiers sélectionnés. La mise à
jour lit les fichiers dans un processus de priorité basse (`core.shape_index.ProcessReader`).

Tous les réglages sont retenus (`formes/…`) ; la liste des dossiers est aussi celle où l'assistant IA peut lire
(`agent.folder_tools`)."""
from __future__ import annotations

import json
import os
import pathlib

from PySide6.QtCore import QItemSelectionModel, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QBoxLayout, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListView,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QProgressBar, QPushButton,
                               QSizePolicy, QSpinBox, QTabWidget, QTreeView, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from ..core import shape_index as SI
from ..i18n import tr

KEY_FOLDERS = 'formes/dossiers'
KEY_EXTS = 'formes/formats'
KEY_PARAMS = 'formes/indexation'
KEY_MATCH = 'formes/ressemblance'
KEY_SOURCE = 'formes/source'
KEY_CRITERIA = 'formes/criteres'
#: les dossiers indexés où la recherche ne cherche pas (décochés dans « Chercher dans » ; les autres, cochés d'office)
KEY_SCOPE = 'formes/recherche_exclus'
#: « Chercher dans » : tant de dossiers visibles au plus (au-delà, la liste défile)
SCOPE_ROWS = 4
#: taille des croquis de la liste, de l'aperçu (px)
ICON_PX = 48
PREVIEW_PX = 160
#: l'aperçu dans une colonne étroite : au plus le tiers de sa largeur, au moins (px)
PREVIEW_MIN = 64
#: sous cette largeur (px), la mise en page se replie (colonne étroite)
FOLD_PX = 440
#: la largeur mini d'un champ numérique : il se rétrécit avec la colonne (px)
SPIN_MIN = 56
#: les colonnes des résultats retirées dans une colonne étroite (dites sous l'aperçu) : Dimensions, Contours, Dossier
WIDE_COLUMNS = (2, 3, 4)
#: la plus grande taille d'un widget, pour Qt (QWIDGETSIZE_MAX)
NO_MAX = 16777215
#: les critères : clé → (libellé, bulle)
CRITERIA_LABELS = {
    'contour': ('Silhouette', 'Le plus grand contour fermé (sinon le plus long ouvert), comparé point à point'),
    'moments': ('Répartition des traits', 'Moments d’inertie de tous les contours : la disposition d’ensemble'),
    'aspect': ('Allongement', 'Rapport des axes d’inertie (largeur / hauteur si l’orientation compte)'),
    'count': ('Nombre de contours', ''),
    'holes': ('Nombre de trous', 'Contours fermés compris dans un nombre impair d’autres'),
    'fill': ('Remplissage', 'Aire pleine rapportée à celle de l’enveloppe convexe'),
    'size': ('Taille', 'Comptée seulement si la taille compte'),
    'position': ('Emplacement', 'Compté seulement si l’emplacement compte'),
}


# --- les réglages retenus -------------------------------------------------------------------------------------
def _json(settings, key, default):
    try:
        v = json.loads(str(settings.value(key, '') or ''))
    except ValueError:
        return default
    return v if isinstance(v, type(default)) else default


def folders(settings) -> list:
    """Les dossiers choisis pour l'index (et lisibles par l'assistant IA)."""
    return [f for f in _json(settings, KEY_FOLDERS, []) if isinstance(f, str) and f.strip()]


def set_folders(settings, paths) -> None:
    out = []
    for p in paths:
        p = os.path.abspath(str(p))
        if all(os.path.normcase(p) != os.path.normcase(o) for o in out):
            out.append(p)
    settings.setValue(KEY_FOLDERS, json.dumps(out, ensure_ascii=False))


def _nk(path) -> str:
    """La clé d'un dossier (comparer deux chemins)."""
    return os.path.normcase(os.path.abspath(str(path)))


def excluded(settings) -> list:
    """Les dossiers indexés décochés dans « Chercher dans »."""
    return [f for f in _json(settings, KEY_SCOPE, []) if isinstance(f, str) and f.strip()]


def search_folders(settings) -> list:
    """Les dossiers indexés où chercher : tous, sauf ceux décochés dans « Chercher dans » (un seul dossier : lui,
    toujours — la liste n'est pas montrée)."""
    every = folders(settings)
    skip = {_nk(f) for f in excluded(settings)} if len(every) > 1 else set()
    return [f for f in every if _nk(f) not in skip]


def exts(settings) -> tuple:
    raw = settings.value(KEY_EXTS, None)
    if raw is None or not str(raw).strip():
        return SI.DEFAULT_EXTS
    return SI.norm_exts(str(raw).replace(',', ' ').split()) or SI.DEFAULT_EXTS


def params(settings) -> SI.Params:
    return SI.from_dict(SI.Params, _json(settings, KEY_PARAMS, {}))


def match(settings) -> SI.Match:
    return SI.from_dict(SI.Match, _json(settings, KEY_MATCH, {}))


def index():
    """L'index des formes, partagé (dans le dossier des données)."""
    return SI.shared()


def sketch_pixmap(sketch, px: int, color='#202020') -> QPixmap:
    """Le croquis d'une fiche d'index (coordonnées 0 à 255, Y vers le haut) dessiné sur fond blanc."""
    pm = QPixmap(px, px)
    pm.fill(QColor('white'))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor(color), max(1.0, px / 80)))
    m = max(2, px // 16)
    k = (px - 2 * m) / 255.0
    for flat in sketch or ():
        pts = [QPointF(m + flat[i] * k, px - m - flat[i + 1] * k) for i in range(0, len(flat) - 1, 2)]
        if len(pts) >= 2:
            p.drawPolyline(pts)
    p.end()
    return pm


def _spin(lo, hi, val, dec=2, suffix='', tip=''):
    b = QDoubleSpinBox()
    b.setRange(lo, hi)
    b.setDecimals(dec)
    b.setValue(val)
    b.setMinimumWidth(SPIN_MIN)                          # (la largeur de « 1000000,0 mm » élargirait la colonne)
    if suffix:
        b.setSuffix(suffix)
    if tip:
        b.setToolTip(tip)
    return b


def _ispin(lo, hi, val, tip=''):
    b = QSpinBox()
    b.setRange(lo, hi)
    b.setValue(int(val))
    b.setMinimumWidth(SPIN_MIN)
    if tip:
        b.setToolTip(tip)
    return b


def _form() -> QFormLayout:
    """Un formulaire dont les libellés passent au-dessus de leur champ quand la place manque (colonne étroite)."""
    form = QFormLayout()
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    return form


def _section(title: str) -> tuple:
    """(cadre, sa mise en page) : un titre en gras, qui passe à la ligne quand la place manque, au-dessus du contenu —
    le titre d'un cadre Qt (QGroupBox) ne passe jamais à la ligne : sa largeur élargirait la colonne."""
    box = QWidget()
    col = QVBoxLayout(box)
    col.setContentsMargins(0, 4, 0, 0)
    head = QLabel(title)
    head.setWordWrap(True)
    head.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    head.setStyleSheet('font-weight: bold;')
    col.addWidget(head)
    return box, col


class _CheckText(QLabel):
    """Le libellé d'une case, à la ligne quand la place manque ; un clic coche ou décoche la case."""

    def __init__(self, box, text: str):
        super().__init__(text)
        self.box = box
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def mouseReleaseEvent(self, ev) -> None:              # noqa: N802 (API Qt)
        if ev.button() == Qt.MouseButton.LeftButton and self.box.isEnabled() \
                and self.rect().contains(ev.position().toPoint()):
            self.box.toggle()
        super().mouseReleaseEvent(ev)


def _check(text: str, tip: str = '') -> QCheckBox:
    """Une case dont le libellé passe à la ligne quand la place manque (celui d'une case Qt ne passe jamais à la
    ligne : sa largeur élargirait la colonne) ; sa rangée (la case, son libellé) : `_vd_row`."""
    box = QCheckBox()
    box.setAccessibleName(text)
    label = _CheckText(box, text)
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
    row.addWidget(label, 1)
    for w in (box, label):
        w.setToolTip(tip)
    box._vd_row, box._vd_label = row, label
    return box


class ShapeSearchPanel(QWidget):
    """Le contenu du panneau ; `win` : la fenêtre principale (réglages, dessin, sélection, ouverture d'un fichier) ;
    `docked` : le panneau de colonne qui le porte (masqué : tous les réglages retenus)."""

    PAGES = ('recherche', 'ressemblance', 'index')

    def __init__(self, win, docked=None):
        super().__init__(win)
        self.win = win
        self.settings = win.settings
        self.docked = docked
        self.narrow = None                               # la mise en page repliée (colonne étroite) ou non
        self._folds = []                                 # les rangées mises en colonne quand la place manque
        self._dirty_keys = set()                         # les réglages changés ici, pas encore écrits (leurs clés)
        self._loading = False                            # les champs remplis d'après les réglages : pas un changement
        self._closed = False                             # la fenêtre fermée : plus rien d'écrit
        self.setWindowTitle(tr('Dessins semblables'))
        col = QVBoxLayout(self)
        col.setContentsMargins(2, 2, 2, 2)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)             # les onglets ne réclament pas la largeur de leurs titres
        col.addWidget(self.tabs)
        self.tabs.addTab(self._search_page(), tr('Recherche'))
        self.tabs.addTab(self._match_page(), tr('Ressemblance'))
        self.tabs.addTab(self._index_page(), tr('Index'))
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(lambda: self._poll())
        if docked is not None:                           # masqué : retenu ; montré : relu
            docked.visibilityChanged.connect(self._dock_shown)
        self._fold(True)                                 # replié d'abord : jamais plus large que sa colonne
        self._watch()
        self._load()
        QTimer.singleShot(0, self, self._show_summary)   # l'index lu après coup (remis par la session : au lancement)
        self._poll()
        if self.job() is not None and self.job().running:
            self.timer.start()

    # --- onglet Recherche ---------------------------------------------------------------------------------
    def _search_page(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        row = self._fold_row()                           # étroite : le libellé au-dessus de la liste
        row.addWidget(QLabel(tr('Chercher d’après')))
        self.source = QComboBox()
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.setMinimumContentsLength(12)         # pas la largeur de son plus long choix
        self.source.addItem(tr('La sélection (sinon le dessin entier)'), 'selection')
        self.source.addItem(tr('Un fichier'), 'fichier')
        self.source.addItem(tr('Des critères'), 'criteres')
        self.source.currentIndexChanged.connect(lambda _i=0: self._source_changed())
        row.addWidget(self.source, 1)
        col.addLayout(row)
        self.scope_box, sc = _section(tr('Chercher dans'))   # (montré dès deux dossiers indexés)
        self.scope = QListWidget()
        self.scope.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.scope.setTextElideMode(Qt.TextElideMode.ElideMiddle)            # un long chemin : jamais plus large
        self.scope.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scope.setToolTip(tr('La recherche ne regarde que les dossiers cochés (tous, d’office)'))
        self.scope.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.scope.customContextMenuRequested.connect(lambda pos: self.scope_menu(pos))
        sc.addWidget(self.scope)
        self.scope_box.setVisible(False)
        col.addWidget(self.scope_box)
        self.file_row = QWidget()
        fr = QHBoxLayout(self.file_row)
        fr.setContentsMargins(0, 0, 0, 0)
        self.file = QLineEdit()
        self.file.setPlaceholderText(tr('Le dessin dont chercher les semblables'))
        browse = QPushButton(tr('Parcourir…'))
        browse.clicked.connect(lambda _=False: self.browse_file())
        self._enter_clicks(browse)
        fr.addWidget(self.file, 1)
        fr.addWidget(browse)
        col.addWidget(self.file_row)
        self.crit, cc = _section(tr('Critères (0 : sans borne)'))
        g = QGridLayout()
        cc.addLayout(g)
        self.c_wmin, self.c_wmax = _spin(0, 1e6, 0, 1, ' mm'), _spin(0, 1e6, 0, 1, ' mm')
        self.c_hmin, self.c_hmax = _spin(0, 1e6, 0, 1, ' mm'), _spin(0, 1e6, 0, 1, ' mm')
        self.c_nmin, self.c_nmax = _ispin(0, 1000000, 0), _ispin(0, 1000000, 0)
        for c, text in ((1, tr('Au moins')), (2, tr('Au plus'))):
            head = QLabel(text)
            head.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # la colonne : ses champs
            g.addWidget(head, 0, c)
        for r, (label, a, b) in enumerate(((tr('Largeur'), self.c_wmin, self.c_wmax),
                                           (tr('Hauteur'), self.c_hmin, self.c_hmax),
                                           (tr('Contours'), self.c_nmin, self.c_nmax)), 1):
            g.addWidget(QLabel(label), r, 0)
            g.addWidget(a, r, 1)
            g.addWidget(b, r, 2)
        self.c_text = QLineEdit()
        self.c_text.setPlaceholderText(tr('Mots d’un texte du dessin (sans casse ni accents)'))
        self.c_name = QLineEdit()
        self.c_name.setPlaceholderText(tr('Une partie du nom du fichier'))
        g.addWidget(QLabel(tr('Texte contenu')), 4, 0)
        g.addWidget(self.c_text, 4, 1, 1, 2)
        g.addWidget(QLabel(tr('Nom du fichier')), 5, 0)
        g.addWidget(self.c_name, 5, 1, 1, 2)
        col.addWidget(self.crit)
        row = QHBoxLayout()
        self.go = QPushButton(tr('Chercher'))
        self.go.clicked.connect(lambda _=False: self.search())      # (Entrée dans un champ : `keyPressEvent`)
        self._enter_clicks(self.go)
        row.addWidget(self.go)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # un long message
        row.addWidget(self.status, 1)
        col.addLayout(row)
        self.body = body = QBoxLayout(QBoxLayout.Direction.LeftToRight)   # étroite : l'aperçu sous les résultats
        self.results = QTreeWidget()
        self.results.setRootIsDecorated(False)
        self.results.setHeaderLabels([tr('Score'), tr('Fichier'), tr('Dimensions'), tr('Contours'), tr('Dossier')])
        self.results.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results.setIconSize(QPixmap(ICON_PX, ICON_PX).size())
        self.results.setToolTip(tr('Double clic : ouvrir le dessin'))
        self.results.itemDoubleClicked.connect(lambda it, _c=0: self.open_result(it))
        self.results.currentItemChanged.connect(lambda cur, _p=None: self._preview(cur))
        head = self.results.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)     # le nom prend la largeur laissée
        self.results.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.results.customContextMenuRequested.connect(lambda pos: self.results_menu(pos))
        body.addWidget(self.results, 1)
        self.side = side = QBoxLayout(QBoxLayout.Direction.TopToBottom)  # étroite : l'aperçu à côté de son texte
        self.preview = QLabel()
        self.preview.setFixedSize(PREVIEW_PX, PREVIEW_PX)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet('background: white; border: 1px solid #b0b0b0;')
        side.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setMaximumWidth(PREVIEW_PX)
        self.details.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # un long chemin
        self.details.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        info.addWidget(self.details, 1)
        open_b = QPushButton(tr('Ouvrir'))
        open_b.clicked.connect(lambda _=False: self.open_result(self.results.currentItem()))
        self._enter_clicks(open_b)
        info.addWidget(open_b)
        side.addLayout(info, 1)
        body.addLayout(side)
        col.addLayout(body, 1)
        return page

    # --- onglet Ressemblance -----------------------------------------------------------------------------
    def _match_page(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        inv, v = _section(tr('Ne comptent pas'))
        self.inv = {'scale': _check(tr('La taille : agrandie ou réduite, reconnue')),
                    'rotation': _check(tr('L’orientation : tournée, reconnue')),
                    'mirror': _check(tr('Le sens : retournée en miroir, reconnue')),
                    'position': _check(tr('L’emplacement sur la plaque'))}
        for b in self.inv.values():
            v.addLayout(b._vd_row)
        col.addWidget(inv)
        wg, wv = _section(tr('Poids des critères (0 : ignoré)'))
        form = _form()
        wv.addLayout(form)
        self.weights = {}
        for c in SI.CRITERIA:
            label, tip = CRITERIA_LABELS[c]
            b = _spin(0, 100, getattr(SI.Match(), 'w_' + c), 1, tip=tr(tip) if tip else '')
            self.weights[c] = b
            form.addRow(tr(label), b)
        col.addWidget(wg)
        form = _form()
        self.severity = _spin(0.25, 10, SI.Match().severity, 2,
                              tip=tr('Chaque ressemblance élevée à cette puissance : 1, indulgent ; plus haut, '
                                     'seules les formes très proches gardent un score élevé'))
        self.threshold = _spin(0, 100, SI.Match().threshold, 1, ' %', tr('Les dessins sous ce score ne sont pas '
                                                                            'montrés'))
        self.limit = _ispin(1, 10000, SI.Match().limit)
        form.addRow(tr('Exigence'), self.severity)
        form.addRow(tr('Seuil de ressemblance'), self.threshold)
        form.addRow(tr('Résultats au plus'), self.limit)
        col.addLayout(form)
        reset = QPushButton(tr('Valeurs d’office'))
        reset.clicked.connect(lambda _=False: self._show_match(SI.Match()))
        col.addWidget(reset)
        col.addStretch(1)
        return page

    # --- onglet Index ------------------------------------------------------------------------------------
    def _index_page(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        box, v = _section(tr('Dossiers indexés (sous-dossiers compris)'))
        self.folder_list = QListWidget()
        self.folder_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)   # retirer plusieurs
        self.folder_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.folder_list.customContextMenuRequested.connect(lambda pos: self.folders_menu(pos))
        self.folder_list.setToolTip(tr('L’assistant IA peut aussi lire ces dossiers (lecture seule), si l’option '
                                       '« Il lit les dossiers indexés » est cochée (F10 › Assistant)'))
        v.addWidget(self.folder_list)
        row = self._fold_row()                           # étroite : les boutons l'un sous l'autre
        add = QPushButton(tr('Ajouter des dossiers…'))
        add.setToolTip(tr('Ctrl ou Maj + clic dans la fenêtre : plusieurs dossiers d’un coup'))
        add.clicked.connect(lambda _=False: self.add_folder())
        rem = QPushButton(tr('Retirer'))
        rem.setToolTip(tr('Retire les dossiers sélectionnés (Ctrl ou Maj + clic : plusieurs)'))
        rem.clicked.connect(lambda _=False: self.remove_folder())
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        v.addLayout(row)
        col.addWidget(box)
        form = _form()
        self.formats = QLineEdit()
        self.formats.setToolTip(tr('Extensions séparées par des espaces. Jamais les images ni les formats lus par un '
                                   'autre logiciel (DWG, CorelDRAW…)'))
        form.addRow(tr('Formats'), self.formats)
        P = SI.Params()
        self.p_min = _spin(0, 1000, P.min_size, 2, ' mm', tr('Un contour plus petit (diagonale) est ignoré'))
        self.p_rel = _spin(0, 50, P.min_rel, 2, ' %', tr('De même, en part de la taille du dessin'))
        self.p_texts = _check(tr('Compter les contours des textes'),
                              tr('Leurs mots sont toujours retenus pour la recherche par texte'))
        self.p_hidden = _check(tr('Compter les objets et calques masqués'))
        self.p_points = _ispin(16, 512, P.points, tr('Points de la silhouette comparée : plus, plus fin et plus '
                                                     'lent'))
        self.p_prec = _spin(0.01, 5, P.precision, 2, ' %', tr('Écart toléré à l’aplatissement des courbes, en part '
                                                               'de la taille du dessin'))
        self.p_max = _ispin(10, 5000, P.max_contours, tr('Pour les trous et le remplissage : les plus grands '
                                                         'contours seulement'))
        form.addRow(tr('Taille mini des contours'), self.p_min)
        form.addRow(tr('Taille mini relative'), self.p_rel)
        form.addRow(self.p_texts._vd_row)
        form.addRow(self.p_hidden._vd_row)
        form.addRow(tr('Finesse de la silhouette'), self.p_points)
        form.addRow(tr('Précision des courbes'), self.p_prec)
        form.addRow(tr('Contours au plus (trous)'), self.p_max)
        col.addLayout(form)
        row = self._fold_row()
        self.update_b = QPushButton(tr('Mettre à jour l’index'))
        self.update_b.setToolTip(tr('Seuls les fichiers neufs ou changés (taille, date) sont lus ; tous, si les '
                                    'réglages de l’indexation ont changé'))
        self.update_b.clicked.connect(lambda _=False: self.start_update())
        self.cancel_b = QPushButton(tr('Annuler'))
        self.cancel_b.setEnabled(False)
        self.cancel_b.clicked.connect(lambda _=False: self.cancel_update())
        row.addWidget(self.update_b)
        row.addWidget(self.cancel_b)
        col.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        col.addWidget(self.bar)
        self.index_status = QLabel()
        self.index_status.setWordWrap(True)
        self.index_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # chemins longs
        col.addWidget(self.index_status)
        col.addStretch(1)
        return page

    # --- réglages ----------------------------------------------------------------------------------------
    @property
    def _dirty(self) -> bool:
        """Des réglages changés ici, pas encore écrits."""
        return bool(self._dirty_keys)

    def _load(self) -> None:
        self.settings.sync()                             # (ceux qu'une autre fenêtre du programme vient d'écrire)
        self._loading = True
        try:
            self._fill()
        finally:
            self._loading = False
        self._dirty_keys.clear()

    def _watch(self) -> None:
        """Chaque champ retenu, changé à la main, note la clé de son réglage : seules ces clés sont écrites (des
        réglages périmés n'écrasent pas ceux qu'une autre fenêtre a changés)."""
        def hook(signal, key):
            signal.connect(lambda *_a, k=key: self._touched(k))
        for b in self.inv.values():
            hook(b.toggled, KEY_MATCH)
        for b in list(self.weights.values()) + [self.severity, self.threshold, self.limit]:
            hook(b.valueChanged, KEY_MATCH)
        for b in (self.p_min, self.p_rel, self.p_points, self.p_prec, self.p_max):
            hook(b.valueChanged, KEY_PARAMS)
        for b in (self.p_texts, self.p_hidden):
            hook(b.toggled, KEY_PARAMS)
        hook(self.formats.textChanged, KEY_EXTS)
        for b in (self.c_wmin, self.c_wmax, self.c_hmin, self.c_hmax, self.c_nmin, self.c_nmax):
            hook(b.valueChanged, KEY_CRITERIA)
        for e in (self.c_text, self.c_name):
            hook(e.textChanged, KEY_CRITERIA)
        hook(self.source.currentIndexChanged, KEY_SOURCE)
        hook(self.scope.itemChanged, KEY_SCOPE)          # (rien pendant `_show_scope` : ses signaux bloqués)

    def _touched(self, key: str) -> None:
        if not self._loading:
            self._dirty_keys.add(key)

    def _show_folders(self, paths, skip=None) -> None:
        """Les dossiers indexés, et « Chercher dans » (`skip` : les décochés ; d'office, ceux décochés à l'écran)."""
        self.folder_list.clear()
        self.folder_list.addItems(paths)
        self._show_scope(paths, self.excluded_folders() if skip is None else skip)

    def _show_scope(self, paths, skip) -> None:
        """« Chercher dans » : chaque dossier indexé, coché sauf ceux de `skip` ; montré dès deux dossiers (un seul :
        coché, quoi que dise le réglage — il n'y aurait rien pour le recocher)."""
        skip = {_nk(f) for f in skip} if len(paths) > 1 else set()
        self.scope.blockSignals(True)                    # (pas un changement de l'utilisateur)
        try:
            self.scope.clear()
            for p in paths:
                it = QListWidgetItem(p)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Unchecked if _nk(p) in skip else Qt.CheckState.Checked)
                it.setToolTip(p)
                self.scope.addItem(it)
        finally:
            self.scope.blockSignals(False)
        n = max(1, min(SCOPE_ROWS, len(paths)))
        row = self.scope.sizeHintForRow(0) if paths else self.fontMetrics().height()
        self.scope.setMaximumHeight(n * max(row, 1) + 2 * self.scope.frameWidth() + 4)
        self.scope_box.setVisible(len(paths) > 1)

    def _fill(self) -> None:
        s = self.settings
        k = self.source.findData(str(s.value(KEY_SOURCE, 'selection') or 'selection'))
        self.source.setCurrentIndex(max(0, k))
        self._show_match(match(s))
        P = params(s)
        self.p_min.setValue(P.min_size)
        self.p_rel.setValue(P.min_rel)
        self.p_texts.setChecked(P.texts)
        self.p_hidden.setChecked(P.hidden)
        self.p_points.setValue(P.points)
        self.p_prec.setValue(P.precision)
        self.p_max.setValue(P.max_contours)
        self.formats.setText(' '.join(exts(s)))
        self._show_folders(folders(s), excluded(s))
        c = _json(s, KEY_CRITERIA, {})
        for key, w in (('wmin', self.c_wmin), ('wmax', self.c_wmax), ('hmin', self.c_hmin), ('hmax', self.c_hmax)):
            w.setValue(float(c.get(key, 0) or 0) if isinstance(c.get(key, 0), (int, float)) else 0.0)
        for key, w in (('nmin', self.c_nmin), ('nmax', self.c_nmax)):
            w.setValue(int(c.get(key, 0)) if isinstance(c.get(key, 0), int) else 0)
        self.c_text.setText(str(c.get('texte', '') or ''))
        self.c_name.setText(str(c.get('nom', '') or ''))
        self._source_changed()

    def _show_match(self, m: SI.Match) -> None:
        for f, b in self.inv.items():
            b.setChecked(bool(getattr(m, f)))
        for c, b in self.weights.items():
            b.setValue(float(getattr(m, 'w_' + c)))
        self.severity.setValue(m.severity)
        self.threshold.setValue(m.threshold)
        self.limit.setValue(m.limit)

    def current_match(self) -> SI.Match:
        d = {f: b.isChecked() for f, b in self.inv.items()}
        d.update({'w_' + c: b.value() for c, b in self.weights.items()})
        d.update(severity=self.severity.value(), threshold=self.threshold.value(), limit=self.limit.value())
        return SI.from_dict(SI.Match, d)

    def current_params(self) -> SI.Params:
        return SI.from_dict(SI.Params, {'min_size': self.p_min.value(), 'min_rel': self.p_rel.value(),
                                        'texts': self.p_texts.isChecked(), 'hidden': self.p_hidden.isChecked(),
                                        'points': self.p_points.value(), 'precision': self.p_prec.value(),
                                        'max_contours': self.p_max.value()})

    def current_exts(self) -> tuple:
        return SI.norm_exts(self.formats.text().replace(',', ' ').split()) or SI.DEFAULT_EXTS

    def current_folders(self) -> list:
        return [self.folder_list.item(i).text() for i in range(self.folder_list.count())]

    def excluded_folders(self) -> list:
        """Les dossiers décochés dans « Chercher dans »."""
        return [it.text() for it in (self.scope.item(i) for i in range(self.scope.count()))
                if it.checkState() != Qt.CheckState.Checked]

    def search_roots(self) -> list:
        """Les dossiers indexés où chercher : ceux cochés dans « Chercher dans » (tous, d'office ; un seul : lui)."""
        every = self.current_folders()
        skip = {_nk(f) for f in self.excluded_folders()} if len(every) > 1 else set()
        return [f for f in every if _nk(f) not in skip]

    def _forget_excluded(self, paths) -> None:
        """Les dossiers `paths` (ajoutés ou retirés) ôtés de `formes/recherche_exclus` : un dossier retiré puis
        rajouté revient coché, au rechargement aussi."""
        gone = {_nk(p) for p in paths}
        now = excluded(self.settings)
        keep = [f for f in now if _nk(f) not in gone]
        if len(keep) != len(now):
            self.settings.setValue(KEY_SCOPE, json.dumps(keep, ensure_ascii=False))

    def check_scope(self, items=None) -> None:
        """« Chercher dans » : les dossiers `items` cochés, les autres décochés (None : tous cochés)."""
        rows = None if items is None else {self.scope.row(it) for it in items}
        for i in range(self.scope.count()):
            self.scope.item(i).setCheckState(Qt.CheckState.Checked if rows is None or i in rows
                                             else Qt.CheckState.Unchecked)

    def save(self) -> bool:
        """Les réglages changés ici retenus — ceux-là seulement (`_dirty_keys`) ; les dossiers sont écrits à chaque
        ajout ou retrait. Rend vrai si quelque chose a été écrit."""
        if not self._dirty_keys:
            return False
        import dataclasses
        value = {KEY_SOURCE: lambda: self.source.currentData(),
                 KEY_MATCH: lambda: json.dumps(dataclasses.asdict(self.current_match())),
                 KEY_PARAMS: lambda: json.dumps(dataclasses.asdict(self.current_params())),
                 KEY_EXTS: lambda: ' '.join(self.current_exts()),
                 KEY_CRITERIA: lambda: self._criteria_json(),
                 KEY_SCOPE: lambda: json.dumps(self.excluded_folders(), ensure_ascii=False)}
        for key in sorted(self._dirty_keys):
            self.settings.setValue(key, value[key]())
        self._dirty_keys.clear()
        return True

    def _criteria_json(self) -> str:
        return json.dumps({'wmin': self.c_wmin.value(), 'wmax': self.c_wmax.value(),
                           'hmin': self.c_hmin.value(), 'hmax': self.c_hmax.value(),
                           'nmin': self.c_nmin.value(), 'nmax': self.c_nmax.value(),
                           'texte': self.c_text.text(), 'nom': self.c_name.text()}, ensure_ascii=False)

    def show_page(self, page: str) -> None:
        if page in self.PAGES:
            self.tabs.setCurrentIndex(self.PAGES.index(page))

    def reload(self) -> None:
        """Les réglages relus (le panneau remontré : une autre fenêtre a pu les changer), sauf s'il en a de changés
        à écrire ; les résultats gardés."""
        if not self._dirty:
            self._load()
        self._show_summary()
        self._poll()
        if self.job() is not None and self.job().running:
            self.timer.start()

    def _dock_shown(self, on: bool) -> None:
        """Masqué (✕, Masquer, un autre onglet devant) : ses changements écrits ; montré : les réglages relus (l'index
        lu après coup). Plus rien une fois la fenêtre fermée."""
        if self._closed:
            return
        try:
            if not on:
                self.save()
            elif not self._dirty:
                self._load()
                QTimer.singleShot(0, self, self._show_summary)
        except Exception:                                # noqa: BLE001 — (la fenêtre en cours de destruction)
            pass

    @staticmethod
    def _enter_clicks(button) -> None:
        """Entrée sur ce bouton (le focus dessus) le clique, au lieu de relancer la recherche."""
        button.setAutoDefault(True)

    def keyPressEvent(self, ev) -> None:                  # noqa: N802 (API Qt)
        """Entrée dans un champ de l'onglet Recherche (un nombre des critères compris) : chercher — le bouton par
        défaut d'une fenêtre de dialogue ne joue pas dans un panneau."""
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.tabs.currentIndex() == 0 \
                and not self.results.hasFocus():
            ev.accept()
            self.search()
            return
        super().keyPressEvent(ev)

    # --- la mise en page, à la largeur de la colonne ---------------------------------------------------------
    def _fold_row(self) -> QBoxLayout:
        row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._folds.append(row)
        return row

    def _fold(self, narrow: bool | None = None) -> None:
        """La mise en page à la largeur du panneau. Étroite (sous `FOLD_PX`, et d'office avant d'être montré : il
        n'élargit jamais sa colonne) : libellés au-dessus de leur liste, l'aperçu sous les résultats (à côté de son
        texte, au plus le tiers de la largeur), les colonnes Dimensions, Contours et Dossier retirées des résultats
        (dites sous l'aperçu). Large : comme l'était la fenêtre."""
        if narrow is None:
            narrow = self.width() < FOLD_PX
        D = QBoxLayout.Direction
        if narrow != self.narrow:
            self.narrow = narrow
            for row in self._folds:
                row.setDirection(D.TopToBottom if narrow else D.LeftToRight)
            self.body.setDirection(D.TopToBottom if narrow else D.LeftToRight)
            self.side.setDirection(D.LeftToRight if narrow else D.TopToBottom)
            for c in WIDE_COLUMNS:
                self.results.setColumnHidden(c, narrow)
            self.details.setMaximumWidth(NO_MAX if narrow else PREVIEW_PX)
        px = max(PREVIEW_MIN, min(PREVIEW_PX, (self.width() - 24) // 3)) if narrow else PREVIEW_PX
        if px != self.preview.minimumWidth():
            self.preview.setFixedSize(px, px)
            self._preview(self.results.currentItem())     # le croquis redessiné à sa taille

    def resizeEvent(self, ev) -> None:                    # noqa: N802 (API Qt)
        super().resizeEvent(ev)
        self._fold()

    def results_menu(self, pos, exec_menu: bool = True):
        """Clic droit sur un résultat : l'ouvrir, et « Disposition › » ; ailleurs, le menu du panneau (demande du
        28/11). Rend le menu (None : hors d'une colonne, sans résultat)."""
        from .columns import add_layout_menu, panel_menu
        it = self.results.itemAt(pos)
        if it is None:
            m = panel_menu(self.results)
        else:
            m = QMenu(self)
            m.addAction(tr('Ouvrir'), lambda: self.open_result(it))
            add_layout_menu(m, self.results)
        if m is not None and exec_menu:
            m.exec(self.results.viewport().mapToGlobal(pos))
            m.deleteLater()
        return m

    def folders_menu(self, pos, exec_menu: bool = True):
        """Clic droit sur un dossier indexé : en ajouter un, le retirer, et « Disposition › » ; ailleurs, le menu du
        panneau. Rend le menu (None : hors d'une colonne, sans dossier)."""
        from .columns import add_layout_menu, panel_menu
        it = self.folder_list.itemAt(pos)
        if it is None:
            m = panel_menu(self.folder_list)
        else:
            if not it.isSelected():                      # (sinon : la sélection gardée, retirée d'un coup)
                self.folder_list.setCurrentItem(it, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            m = QMenu(self)
            m.addAction(tr('Ajouter des dossiers…'), lambda: self.add_folder())
            m.addAction(tr('Retirer'), lambda: self.remove_folder())
            add_layout_menu(m, self.folder_list)
        if m is not None and exec_menu:
            m.exec(self.folder_list.viewport().mapToGlobal(pos))
            m.deleteLater()
        return m

    def scope_menu(self, pos, exec_menu: bool = True):
        """Clic droit sur « Chercher dans » : chercher dans tous, seulement dans les dossiers sélectionnés, et
        « Disposition › » ; ailleurs, le menu du panneau. Rend le menu (None : hors d'une colonne, sans dossier)."""
        from .columns import add_layout_menu, panel_menu
        it = self.scope.itemAt(pos)
        if it is None:
            m = panel_menu(self.scope)
        else:
            if not it.isSelected():
                self.scope.setCurrentItem(it, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            m = QMenu(self)
            m.addAction(tr('Chercher dans tous'), lambda: self.check_scope(None))
            m.addAction(tr('Seulement dans la sélection'), lambda: self.check_scope(self.scope.selectedItems()))
            add_layout_menu(m, self.scope)
        if m is not None and exec_menu:
            m.exec(self.scope.viewport().mapToGlobal(pos))
            m.deleteLater()
        return m

    def _source_changed(self) -> None:
        src = self.source.currentData()
        self.file_row.setVisible(src == 'fichier')
        self.crit.setVisible(src == 'criteres')

    # --- les dossiers ------------------------------------------------------------------------------------
    def add_folder(self, path: str | None = None) -> bool:
        """Un dossier ajouté (sans `path` : un ou plusieurs, choisis dans la fenêtre) ; rend vrai si l'un l'est."""
        return bool(self.add_folders(None if path is None else [path]))

    def folders_dialog(self) -> QFileDialog:
        """La fenêtre de choix des dossiers à indexer : celle de Qt (celle du système n'en choisit qu'un), sa liste
        et son arbre en sélection multiple (Ctrl, Maj)."""
        dlg = QFileDialog(self, tr('Dossiers à indexer (Ctrl ou Maj + clic : plusieurs)'), self.win._last_dir('ouvrir'))
        dlg.setFileMode(QFileDialog.FileMode.Directory)
        dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dlg.setOption(QFileDialog.Option.ShowDirsOnly, True)
        dlg.setLabelText(QFileDialog.DialogLabel.Accept, tr('Ajouter'))
        for view in (dlg.findChild(QListView, 'listView'), dlg.findChild(QTreeView, 'treeView')):
            if view is not None:
                view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        return dlg

    def add_folders(self, paths=None, exec_dialog: bool = True):
        """Des dossiers ajoutés d'un coup (ceux déjà là : ignorés) ; sans `paths`, choisis dans `folders_dialog`
        (`exec_dialog=False` : la fenêtre faite et rendue, pas ouverte — essais). Rend le nombre de dossiers ajoutés."""
        if paths is None:
            dlg = self.folders_dialog()
            if not exec_dialog:
                return dlg
            try:
                paths = [p for p in dlg.selectedFiles() if os.path.isdir(p)] if dlg.exec() else []
            finally:
                dlg.deleteLater()
        self.settings.sync()
        now = folders(self.settings)                     # (ceux d'une autre fenêtre compris)
        keys, added = {_nk(f) for f in now}, []
        for p in paths:
            if str(p).strip() and _nk(p) not in keys:
                keys.add(_nk(p))
                added.append(os.path.abspath(str(p)))
        drop = list(added) + (now if len(now) <= 1 else [])    # rajoutés : cochés ; le seul d'avant : coché à l'écran
        if added:
            set_folders(self.settings, now + added)
            self._forget_excluded(drop)
        self._show_folders(folders(self.settings), self._scope_skip(drop))
        if added:
            self._show_summary()
        return len(added)

    def remove_folder(self) -> bool:
        """Les dossiers sélectionnés retirés, plusieurs d'un coup (Ctrl, Maj) ; rend faux si aucun ne l'est."""
        picked = [it.text() for it in self.folder_list.selectedItems()]
        gone = {_nk(p) for p in picked}
        if not gone:
            return False
        self.settings.sync()                             # (ceux d'une autre fenêtre compris)
        rest = [f for f in folders(self.settings) if _nk(f) not in gone]
        set_folders(self.settings, rest)
        drop = picked + (rest if len(rest) <= 1 else [])  # retirés ; le seul restant (montré coché) : plus exclu
        self._forget_excluded(drop)
        self._show_folders(folders(self.settings), self._scope_skip(drop))
        self._show_summary()
        return True

    def _scope_skip(self, drop=()) -> list:
        """Les décochés à montrer après un ajout ou un retrait : ceux de l'écran s'ils ont changé ici (pas encore
        écrits), sinon ceux du réglage relu (une autre fenêtre a pu les changer) ; jamais les dossiers `drop`."""
        base = self.excluded_folders() if KEY_SCOPE in self._dirty_keys else excluded(self.settings)
        gone = {_nk(p) for p in drop}
        return [f for f in base if _nk(f) not in gone]

    # --- la mise à jour, en arrière-plan ---------------------------------------------------------------------
    def job(self):
        return getattr(self.win, '_shape_job', None)

    def start_update(self, reader=None) -> bool:
        """La mise à jour de l'index lancée dans un fil de calcul ; rend faux s'il n'y a pas de dossier ou si une
        mise à jour est déjà en cours."""
        j = self.job()
        if (j is not None and j.running) or index().updating.locked():
            self.index_status.setText(tr('Une mise à jour de l’index est déjà en cours (une autre fenêtre) : '
                                         'réessayez quand elle sera finie.') if j is None or not j.running
                                      else tr('Une mise à jour de l’index est déjà en cours.'))
            return False
        roots = self.current_folders()
        if not roots:
            self.index_status.setText(tr('Ajoutez d’abord un dossier à indexer.'))
            return False
        self.save()
        from .symbols import is_hidden
        self.win._shape_job = SI.IndexJob(index(), roots, self.current_exts(), self.current_params(), reader=reader,
                                          hidden=is_hidden).start()
        self.update_b.setEnabled(False)
        self.cancel_b.setEnabled(True)
        self.bar.setRange(0, 0)                          # le parcours des dossiers : sans fin connue
        self.index_status.setText(tr('Parcours des dossiers…'))
        self.timer.start()
        return True

    def cancel_update(self) -> None:
        j = self.job()
        if j is not None and j.running:
            j.cancel()
            reader = getattr(j, 'describer', None)       # en processus : arrêté aussitôt ; dans le fil (repli) : non
            self.index_status.setText(tr('Annulation… (l’index gardé)')
                                      if reader is not None and not getattr(reader, 'fallback', False)
                                      else tr('Annulation… (le fichier en cours est fini, l’index gardé)'))

    def _poll(self) -> None:
        j = self.job()
        running = j is not None and j.running
        self.update_b.setEnabled(not running)
        self.cancel_b.setEnabled(running and not j.task.cancelled.is_set())
        if running:
            if j.task.text:
                self.bar.setRange(0, 1000)
                self.bar.setValue(int(1000 * max(0.0, min(1.0, j.task.fraction))))
                self.index_status.setText(tr('Lecture {0}').format(j.task.text))
            return
        self.timer.stop()
        self.bar.setRange(0, 1000)
        if j is not None and not getattr(j, '_shown', False):
            j._shown = True
            self.bar.setValue(1000 if j.result and not j.result.get('annule') else 0)
            self._show_summary(j)
        elif j is None:
            self.bar.setValue(0)

    def _show_summary(self, j=None) -> None:
        idx = index()
        roots = self.current_folders()
        s = idx.summary(roots)
        text = tr('{0} fichiers dans l’index, {1} dessins reconnus, {2} illisibles.').format(
            s['files'], s['drawings'], s['unreadable'])
        stale = idx.stale(self.current_params(), roots)
        if idx.error:                                    # l'index n'a pas pu être enregistré
            text += '\n' + tr('Index non enregistré : {0}').format(idx.error)
        if stale:
            text += ' ' + tr('{0} à relire (réglages changés).').format(stale)
        if j is not None and isinstance(j.error, SI.Busy):     # celle d'une autre fenêtre du programme
            text = tr('Une mise à jour de l’index est déjà en cours (une autre fenêtre) : réessayez quand elle sera '
                      'finie.') + '\n' + text
        elif j is not None and j.error is not None:
            text = tr('Mise à jour interrompue : {0}').format(j.error) + '\n' + text
        elif j is not None and j.result:
            r = j.result
            head = tr('Annulée : ce qui est lu est gardé.') if r.get('annule') else tr('Index à jour.')
            text = (head + ' ' + tr('{0} lus, {1} inchangés, {2} oubliés.').format(r['lus'], r['gardes'], r['oublies'])
                    + '\n' + text)
            if r.get('injoignables'):
                text += '\n' + tr('Injoignables (leur index est gardé) : {0}').format(', '.join(r['injoignables']))
        self.index_status.setText(text)
        self.update_b.setText(tr('Mettre à jour l’index') if s['files'] else tr('Indexer maintenant'))

    # --- la recherche -------------------------------------------------------------------------------------
    def browse_file(self) -> None:
        from ..io import registry
        path, _f = QFileDialog.getOpenFileName(self, tr('Dessin de référence'), self.win._last_dir('ouvrir'),
                                               registry.filter_string())
        if path:
            self.file.setText(path)

    def query(self) -> tuple:
        """(signature cherchée, chemin à écarter, message) selon la source choisie."""
        P = self.current_params()
        src = self.source.currentData()
        if src == 'fichier':
            path = self.file.text().strip()
            if not path or not os.path.isfile(path):
                return None, None, tr('Choisissez un fichier.')
            rec = index().files.get(SI.key_of(path))
            st = os.stat(path)
            if rec and rec.get('sig') and rec.get('p') == P.digest() and rec.get('size') == st.st_size \
                    and rec.get('mtime') == st.st_mtime:
                return rec['sig'], path, ''
            from .progress import Cancelled, run
            try:
                got = run(self, tr('Lecture de {0}').format(pathlib.Path(path).name),
                          lambda: SI.describe(SI.read_drawing(path), P))
            except Cancelled:
                return None, None, tr('Annulé.')
            except Exception as ex:                      # noqa: BLE001 — fichier illisible : dit
                return None, None, tr('Lecture impossible : {0}').format(ex)
            return got['sig'], path, ''
        sel = list(self.win.canvas.selection)
        items = sel or SI.doc_items(self.win.canvas.doc, P.hidden)
        sig = SI.signature(items, P)
        return sig, (None if sel else getattr(self.win, 'path', None)), ''

    def search(self) -> list:
        """La recherche lancée ; rend les lignes montrées [(score ou None, fiche)]."""
        self.save()
        self.results.clear()
        self.preview.clear()
        self.details.clear()
        idx = index()
        roots = self.current_folders()                   # les fiches des dossiers retirés : jamais montrées
        P = self.current_params()
        if not roots or not idx.summary(roots)['files']:
            self.status.setText(tr('L’index est vide : choisissez des dossiers puis « Indexer maintenant » '
                                   '(onglet Index).'))
            return []
        roots = self.search_roots()                      # « Chercher dans » : les dossiers cochés seulement
        if not roots:
            self.status.setText(tr('Aucun dossier coché dans « Chercher dans » : cochez-en au moins un.'))
            return []
        rows = []
        if self.source.currentData() == 'criteres':
            def rng(a, b):
                lo, hi = a.value(), b.value()
                return (lo or None, hi or None) if (lo or hi) else None
            recs = idx.find(width=rng(self.c_wmin, self.c_wmax), height=rng(self.c_hmin, self.c_hmax),
                            contours=rng(self.c_nmin, self.c_nmax), text=self.c_text.text(),
                            name=self.c_name.text(), folders=roots, limit=self.limit.value())
            rows = [(None, r) for r in recs]
        else:
            if not idx.records(P, roots) and idx.stale(P, roots):
                self.status.setText(tr('L’index est à mettre à jour : les réglages de l’indexation ont changé '
                                       '(onglet Index, « Mettre à jour l’index »).'))
                return []
            sig, skip, why = self.query()
            if sig is None:
                self.status.setText(why or tr('Rien à comparer : aucun contour assez grand.'))
                return []
            found = idx.search(sig, self.current_match(), P, folders=roots, exclude=[skip] if skip else ())
            rows = [(s, r) for s, r, _sims in found]
        for s, r in rows:
            self._add_row(s, r)
        if self.results.topLevelItemCount():
            self.results.setCurrentItem(self.results.topLevelItem(0))
        n = len(idx.records(P, roots))
        self.status.setText(tr('{0} résultat(s) parmi {1} dessins indexés.').format(len(rows), n))
        return rows

    def _add_row(self, s, rec) -> None:
        p = pathlib.Path(rec['path'])
        from ..i18n import decimal_sep
        sep = decimal_sep()
        dims = ' × '.join(f'{float(rec.get(k, 0) or 0):.1f}'.replace('.', sep) for k in ('w', 'h'))
        it = QTreeWidgetItem(['' if s is None else f'{s:.0f} %', p.name, dims, str(rec.get('contours', 0)),
                              str(p.parent)])
        it.setData(0, Qt.ItemDataRole.UserRole, rec['path'])
        it.setData(1, Qt.ItemDataRole.UserRole, rec)
        it.setIcon(1, QIcon(sketch_pixmap(rec.get('sketch'), ICON_PX)))
        it.setToolTip(1, rec['path'])
        self.results.addTopLevelItem(it)

    def _preview(self, it) -> None:
        if it is None:
            self.preview.clear()
            self.details.clear()
            return
        rec = it.data(1, Qt.ItemDataRole.UserRole) or {}
        self.preview.setPixmap(sketch_pixmap(rec.get('sketch'), self.preview.minimumWidth()))
        p = pathlib.Path(rec.get('path', ''))
        lines = [p.name, tr('{0} mm, {1} contours').format(it.text(2), rec.get('contours', 0)),
                 tr('Dossier : {0}').format(p.parent)]   # (leurs colonnes retirées dans une colonne étroite)
        if rec.get('layers'):
            lines.append(tr('Calques : {0}').format(', '.join(L['name'] for L in rec['layers'][:8])))
        if rec.get('texts'):
            lines.append(tr('Textes : {0}').format(' · '.join(t[:30] for t in rec['texts'][:6])))
        self.details.setText('\n'.join(lines))

    def open_result(self, it) -> bool:
        if it is None:
            return False
        path = it.data(0, Qt.ItemDataRole.UserRole)
        if not path or not os.path.isfile(path):
            QMessageBox.warning(self, tr('Dessins semblables'), tr('Fichier introuvable : {0}').format(path))
            return False
        return bool(self.win.open_path(path))
