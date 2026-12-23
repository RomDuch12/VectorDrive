"""La fenêtre des options (F10) en grille (demande du 15/12 : « agrandir fenêtre et organiser graphiquement, avec
boutons icones et couleurs du thèmes pour tendre vers grille plutôt que liste »).

- `Nav` : les pages choisies par des boutons à icône et libellé, sur deux colonnes, à gauche ;
- `CardPage` : une page, ses réglages groupés en cartes (`Card`) rangées sur autant de colonnes que la largeur en
  tient ; elle répond comme un QFormLayout (`addRow`, `insertRow`, `setRowVisible`, `isRowVisible`) aux parties faites
  ailleurs (`ui/assistant_options.py`) ;
- `Switch` : une case à cocher dessinée en interrupteur, son texte à la ligne s'il est long ;
- `Segments` : un choix court en boutons côte à côte, aux méthodes d'une liste déroulante ;
- `CARDS` : les cartes de chaque page. Un réglage de `options.SPEC` qui n'y est pas va dans la carte de son voisin
  d'avant (`cards_of`) : aucun ne se perd.

Les couleurs sont celles du thème appliqué (`sheet`)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QButtonGroup, QCheckBox, QComboBox, QFormLayout,
                               QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLayout, QLineEdit,
                               QPlainTextEdit, QRadioButton, QSizePolicy, QTableWidget, QTextEdit, QToolButton,
                               QVBoxLayout, QWidget)
from shiboken6 import isValid

from ..i18n import tr
from .icons import icon

#: écart entre les cartes ; largeur visée d'une carte, la plus grande (une ligne trop longue se lit mal) ; colonnes au
#: plus
GAP = 12
TARGET = 440
WIDEST = 680
MOST_COLUMNS = 4

#: page (titre de `options.SPEC`) → ses cartes : (titre, icône, clés des réglages dans l'ordre)
CARDS: dict = {
    'Général': (
        ('Démarrage et fichiers ouverts', 'open', (
            'options/langue', 'options/session', 'options/garder_onglets', 'options/ouvrir_dernier',
            'fichiers/max_recents')),
        ('Annulation et récupération', 'undo', (
            'options/annulations', 'options/annulations_liste', 'options/autosave_min')),
        ('Cotes et calques', 'measure', ('options/decimales', 'vue3d/faces2d_par_face')),
    ),
    'Apparence': (
        ('Thème et couleurs', 'themes', ('vue/theme', 'vue/theme_clair', 'vue/theme_sombre', 'vue/accent')),
        ('Textes et densité', 'text', (
            'vue/police_ui_perso', 'vue/police_ui', 'vue/taille_police_ui', 'vue/densite', 'vue/arrondi',
            'vue/onglets_panneaux')),
        ('Ruban', 'ribbon', (
            'vue/ruban_icones', 'vue/ruban_libelles', 'vue/mots_abreges', 'vue/legendes', 'vue/ruban_reduit',
            'vue/ruban_mode_point', 'vue/disposition')),
        ('Couleurs du plan de travail', 'fill', (
            'vue/c_fond', 'vue/c_page', 'vue/c_plaque', 'vue/c_grille', 'vue/c_selection', 'vue/c_apercu',
            'vue/c_accrochage')),
    ),
    'Dessin': (
        ('Déplacer et dimensionner', 'contour_move', (
            'options/proportions', 'meme_taille/proportions', 'options/deplacement', 'options/ecart_pas',
            'options/delai_deplacement')),
        ('Accrochage et sélection', 'snap', (
            'options/accrochage', 'accrochage/retenir', 'accrochage/marqueurs', 'options/grille', 'options/tolerance',
            'options/surbrillance', 'dessin/rectangle_selection')),
        ('Textes, cotes et marqueurs', 'text', (
            'texte/police', 'texte/hauteur', 'polices/propositions', 'options/cote_texte', 'marqueur/taille')),
        ('Plaque des nouveaux dessins', 'plate', (
            'plaque/largeur', 'plaque/hauteur', 'plaque/epaisseur', 'plaque/rayon', 'plaque/origine')),
        ('Reproduire les propriétés', 'match_props', (
            'proprietes/outil', 'proprietes/plein', 'proprietes/calque', 'proprietes/texte')),
        ('Lignes d’axe', 'center_line', ('axe/debord', 'axe/tirets', 'axe/echelle')),
        ('Répartir et espacer', 'distribute_h', ('repartir/mode', 'espacer/ecart')),
        ('Points minimaux', 'node', ('dessin/points_minimaux', 'dessin/points_tolerance')),
    ),
    'Affichage': (
        ('Au démarrage', 'view_2d', (
            'vue/regles', 'vue/grille_visible', 'vue/sens', 'vue/fleches_sens', 'vue/remplissage',
            'vue/onglets_calques', 'vue/panneau_fao')),
        ('Images', 'trace', ('vue/images_dessous',)),
        ('Remplissage des contours', 'fill', ('vue/remplissage_mode',)),
        ('Zoom et poignées', 'zoom_in', ('vue/zoom_pas', 'vue/poignees')),
    ),
    'Fichiers': (
        ('Importer', 'import', (
            'import/raccord_dxf', 'raccord/tolerance', 'import/couleurs', 'import/traits', 'import/articles',
            'ouvrir/police_absente')),
        ('Enregistrer en VND et VDZ', 'save', (
            'fichiers/format_enregistrement', 'vnd/compagnon', 'vnd/copie_bak', 'vnd/textes_vivants',
            'vnd/premier_plan_montre')),
        ('Exporter en DXF, DWG et image', 'export', (
            'export/dxf_noir', 'export/dxf_courbes', 'export/dwg_version', 'image/dpi')),
        ('Fenêtre Ouvrir', 'open', (
            'ouvrir/navigateur', 'navigateur/vue', 'navigateur/tri', 'navigateur/taille', 'navigateur/caches')),
        ('Symboles et bibliothèque', 'library', (
            'symboles/format', 'symboles/textes_vivants', 'symboles/couleurs', 'symboles/poser_au_clic',
            'symboles/dossiers_extra')),
        ('Polices et orthographe', 'text', ('polices/dossiers', 'texte/langue_orthographe')),
        ('Logiciels de conversion', 'transform_again', (
            'import/oda', 'import/inkscape', 'import/solidcraft', 'import/convertisseur_cao')),
    ),
    'FAO': (
        ('Machine et bibliothèques', 'tools', (
            'fao/post', 'fao/bibliotheque', 'fao/machines', 'fao/outils_sans_numero', 'fao/outils_inconnus')),
        ('Hauteurs des nouvelles opérations', 'measure', (
            'fao/z_degagement', 'fao/z_surface', 'fao/z_approche')),
        ('Nouvelles opérations', 'cam', (
            'fao/depart', 'fao/rampe', 'fao/gravure3d_flancs', 'fao/gravure3d_fond', 'fao/outil_propose')),
        ('Contrôle des rapides', 'check', ('fao/rapides', 'fao/rapides_bloquer', 'fao/rapides_seuil')),
        ('Dessin lié et ensembles liés', 'chain', (
            'fao/formes_parcours', 'fao/liens_marge', 'fao/liens_partout')),
        ('Panneaux FAO', 'tab_panel', (
            'fao/opacite', 'fao/panneaux_onglet', 'fao/programme_texte_colonne', 'fao/reglages_libelles')),
        ('Simulation et temps estimé', 'clock', (
            'fao/simulation_pas', 'fao/vitesse_rapide', 'fao/acceleration', 'fao/changement_outil')),
        ('Programmes appelés', 'cam_post', ('fao/chemins_programmes',)),
    ),
    'BAT': (
        ('Page et échelle', 'pdf', (
            'bat/page', 'bat/orientation', 'bat/margin', 'bat/scale_mode', 'bat/scale', 'bat/enlarge_below',
            'bat/enlarge', 'bat/after_pdf')),
        ('Devis', 'quote', ('bat/garde_tarifs',)),
        ('Contenu et cotes', 'measure', (
            'bat/title_block', 'bat/cell_text', 'bat/cell_size', 'bat/cell_unit',
            'bat/dims', 'bat/legend', 'bat/show_bruts', 'bat/decimals', 'bat/keep_zeros')),
        ('Couleurs', 'fill', ('bat/mono', 'bat/fill_mode', 'bat/title_color', 'bat/theme_all')),
        ('En-tête et clients', 'frame', ('bat/author', 'bat/company', 'bat/logo', 'bat/clients')),
        ('Demandes par mail', 'news', ('bat/mail_suivi', 'bat/mail_dossier', 'bat/mail_journal')),
        ('Messageries', 'export', (
            'bat/mailcraft_cli', 'bat/mailcraft_port', 'bat/thunderbird', 'bat/outlook', 'bat/outlook_mode')),
    ),
    'Impression': (
        ('Feuille', 'print', (
            'impression/format', 'impression/orientation', 'impression/marge', 'impression/position')),
        ('Échelle', 'scale3d', ('impression/echelle', 'impression/reduire', 'impression/mosaique')),
        ('Ce qui s’imprime', 'select_all', (
            'impression/quoi', 'impression/plaque', 'impression/couleurs', 'impression/selection',
            'impression/apercu')),
    ),
    'Mises à jour': (
        ('Où chercher la nouvelle version', 'open', (
            'maj/dossier_source', 'maj/source', 'maj/auto', 'maj/dossier_vd', 'maj/raccourcis')),
    ),
    'Plugins': (('Ajouter un plugin', 'import', ('plugins/dossiers',)),),
    'Performances': (
        ('Calculs', 'cam_compute', ('perf/fils', 'perf/processus', 'perf/priorite_basse', 'perf/sonde_gels')),
        ('Vue 3D', 'view_3d', ('affichage/gpu', 'vue3d/anticrenelage', 'vue3d/souris')),
        ('Mémoires de la séance', 'layer_tabs', ('perf/cache_vignettes', 'perf/cache_simulations')),
    ),
    'Assistant': (
        ('Mode et fournisseur', 'assistant_ia', (
            'assistant/mode', 'assistant/fournisseur', 'assistant/valider', 'assistant/plafond_session',
            'assistant/devise', 'assistant/conversations_document')),
        ('Modèles et serveurs', 'options', (
            'assistant/modele_anthropic', 'assistant/modele_openai', 'assistant/modele_mistral',
            'assistant/adresse_mistral', 'assistant/modele_local', 'assistant/adresse_local',
            'assistant/contexte_local', 'assistant/demarrage_local')),
        ('Limites d’une demande', 'dial', (
            'assistant/tours_max', 'assistant/budget_demande', 'assistant/delai_demande', 'assistant/resultat_max',
            'assistant/historique_max', 'assistant/avertir_jetons', 'assistant/cadrer',
            'assistant/outils_selon_demande')),
        ('Ce qu’il a le droit de faire', 'check', (
            'assistant/outils_memoire', 'assistant/outils_scripts', 'assistant/outils_fao', 'assistant/outils_copies',
            'assistant/outils_step', 'assistant/outils_dossiers', 'assistant/outils_commandes')),
        ('Ses dossiers', 'open', ('assistant/dossier_copies', 'assistant/dossier_modeles')),
        ('Aspect de la discussion', 'color_brush', (
            'assistant/taille_texte', 'assistant/couleur_vous', 'assistant/couleur_assistant',
            'assistant/couleur_valeurs', 'assistant/couleur_outils', 'assistant/valeurs_couleur',
            'assistant/montrer_outils')),
    ),
}


def cards_of(page: str, keys) -> list:
    """Les cartes d'une page : [(titre, icône, [clés])], pour les réglages `keys` de `options.SPEC` (dans leur ordre).
    Un réglage absent de `CARDS` (ajouté depuis) suit le réglage d'avant dans sa carte ; une page sans cartes : une
    seule, sans titre. Une clé de `CARDS` qui n'est plus un réglage est ignorée."""
    keys = list(keys)
    known = set(keys)
    out, place = [], {}
    for title, icon_name, names in CARDS.get(page, ()):
        row = [k for k in names if k in known and k not in place]
        for k in row:
            place[k] = row
        out.append((title, icon_name, row))
    if not out:
        return [('', '', keys)] if keys else []
    before = None
    for k in keys:
        if k not in place:
            row = place[before] if before is not None else out[0][2]
            row.insert(row.index(before) + 1 if before in row else 0, k)
            place[k] = row
        before = k
    return [c for c in out if c[2]]


_COLORS: list = [None, {}]                               # le thème et ses couleurs, calculées une fois (`colors`)


def colors() -> dict:
    """Les couleurs du thème appliqué dont se sert la fenêtre, plus « card » : le fond d'une carte, un ton à côté de
    celui de la fenêtre."""
    from . import themes as T
    from .theme import current
    if _COLORS[0] == current().colors:
        return _COLORS[1]
    c = dict(current().colors)
    _COLORS[:] = [dict(c), c]
    window = str(c.get('window') or '#f0f0f0').split(';')[0]
    text = str(c.get('window_text') or '#202020').split(';')[0]
    dark = T.luminance(text) > T.luminance(window)
    c['card'] = T.mix(window, '#ffffff', 0.05 if dark else 0.62)
    c['line'] = T.mix(window, text, 0.22 if dark else 0.17)
    c['soft'] = T.mix(text, window, 0.35)
    c['window'], c['window_text'] = window, text
    c['danger'] = '#ff8a80' if dark else '#c62828'
    return c


def sheet() -> str:
    """Feuille de style de la fenêtre des options, aux couleurs du thème."""
    c = colors()
    seg = f'background: {c["card"]}; border: 1px solid {c["line"]}; border-radius: 6px; padding: 3px 7px;'
    return '\n'.join((
        'QTabWidget#optPages::pane { border: 0; background: transparent; }',
        'QScrollArea#optScroll, QWidget#optPage, QWidget#optArea, QWidget#optBody, QWidget#optNav '
        '{ background: transparent; border: 0; }',
        f'QFrame#optCard {{ background: {c["card"]}; border: 1px solid {c["line"]}; border-radius: 9px; }}',
        'QLabel#optCardTitle { font-weight: bold; background: transparent; border: 0; }',
        'QLabel#optPageTitle { font-size: 15pt; font-weight: bold; }',
        f'QLabel#optNote {{ color: {c["soft"]}; }}',
        f'QLabel#optWarn {{ color: {c["danger"]}; }}',
        'QFrame#optCard QGroupBox[carte="true"] { border: 0; margin: 0; padding: 0; }',
        'QToolButton#optTile { border: 1px solid transparent; border-radius: 9px; padding: 3px 1px; }',
        f'QToolButton#optTile:hover {{ background: {c["hover"]}; border-radius: 9px; }}',
        f'QToolButton#optTile:focus {{ border: 1px dotted {c["accent"]}; }}',
        f'QToolButton#optTile:checked {{ background: {c["checked"]}; border: 1px solid {c["checked_border"]}; '
        'border-radius: 9px; font-weight: bold; }',
        f'QToolButton#optSegment {{ {seg} }}',
        f'QToolButton#optSegment:hover {{ background: {c["hover"]}; }}',
        f'QToolButton#optSegment:checked {{ {seg} background: {c["checked"]}; '
        f'border: 1px solid {c["checked_border"]}; font-weight: bold; }}',
    ))


def picture(w, name: str, size: int, gray: bool = False) -> None:
    """Pose l'icône `name` sur un bouton ou une étiquette, en gris au besoin, et la retient : `repaint` la refait aux
    couleurs d'un autre thème."""
    w.setProperty('optIcone', [name, size, gray])
    pic = icon(name)
    if gray:
        pic = QIcon(pic.pixmap(2 * size, 2 * size, QIcon.Mode.Disabled))
    if isinstance(w, QLabel):
        w.setPixmap(pic.pixmap(size, size))
    else:
        w.setIcon(pic)
        w.setIconSize(QSize(size, size))


def repaint(root: QWidget) -> None:
    """Le thème a changé, fenêtre ouverte : ses icônes refaites (la feuille de style : `sheet`)."""
    for w in root.findChildren(QWidget):
        kept = w.property('optIcone')
        if kept:
            picture(w, str(kept[0]), int(kept[1]), bool(kept[2]))
        elif isinstance(w, Switch):
            w.update()


def field_state(w):
    """Ce que vaut un champ de saisie, pour savoir s'il a été changé ; None : `w` n'en est pas un (ou ne s'écrit pas)."""
    if isinstance(w, (QCheckBox, QRadioButton)) or w.objectName() == 'optSegment':
        return w.isChecked()
    if isinstance(w, QComboBox):
        return w.currentText()
    if isinstance(w, QAbstractSpinBox):
        return w.text()
    if isinstance(w, QLineEdit):
        return None if w.isReadOnly() or isinstance(w.parentWidget(), (QAbstractSpinBox, QComboBox)) else w.text()
    if isinstance(w, (QPlainTextEdit, QTextEdit)):
        return None if w.isReadOnly() else w.toPlainText()
    if isinstance(w, QTableWidget):
        if w.editTriggers() == QAbstractItemView.EditTrigger.NoEditTriggers:
            return None
        cells = [w.item(r, c) for r in range(w.rowCount()) for c in range(w.columnCount())]
        return w.rowCount(), tuple(i.text() if i is not None else '' for i in cells)
    if w.metaObject().className() == 'ColorButton':
        return w.value()
    return None


class Switch(QCheckBox):
    """Case à cocher dessinée en interrupteur à la couleur d'accent du thème ; son texte passe à la ligne au lieu
    d'élargir la page. C'est une QCheckBox : mêmes méthodes, même clavier."""

    TRACK = QSize(34, 18)
    SPACE = 9

    def __init__(self, text: str = '', big: bool = False):
        super().__init__(text)
        self.track = QSize(52, 27) if big else self.TRACK
        self.alert = False                               # texte en rouge : un plugin en erreur
        p = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        p.setHeightForWidth(True)
        self.setSizePolicy(p)
        self.setMouseTracking(True)                      # la main seulement là où un clic agit

    def _text_rect(self, width: int) -> QRect:
        x = self.track.width() + self.SPACE
        return QFontMetrics(self.font()).boundingRect(QRect(0, 0, max(40, width - x - 2), 10000),
                                                     int(Qt.TextFlag.TextWordWrap), self.text())

    def hasHeightForWidth(self) -> bool:                 # noqa: N802 (API Qt)
        return True

    def heightForWidth(self, width: int) -> int:         # noqa: N802 (API Qt)
        return max(self.track.height(), self._text_rect(width).height() if self.text() else 0) + 6

    def sizeHint(self) -> QSize:                         # noqa: N802 (API Qt)
        w = self.track.width() + 4
        if self.text():
            w += self.SPACE + min(330, QFontMetrics(self.font()).horizontalAdvance(self.text()) + 4)
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:                  # noqa: N802 (API Qt)
        w = min(self.sizeHint().width(), self.track.width() + self.SPACE + 120)
        return QSize(w, self.track.height() + 6)

    def hitButton(self, pos) -> bool:                    # noqa: N802 (API Qt)
        """L'interrupteur et son texte ; le vide au bout de la ligne ne répond pas."""
        end = self.track.width() + 4
        if self.text():
            end = self.track.width() + self.SPACE + self._text_rect(self.width()).width() + 4
        return self.rect().contains(pos) and pos.x() <= end

    def mouseMoveEvent(self, ev) -> None:                # noqa: N802 (API Qt)
        super().mouseMoveEvent(ev)
        hand = self.hitButton(ev.position().toPoint())
        self.setCursor(Qt.CursorShape.PointingHandCursor if hand else Qt.CursorShape.ArrowCursor)

    def paintEvent(self, _ev) -> None:                   # noqa: N802 (API Qt)
        c = colors()
        on, live = self.isChecked(), self.isEnabled()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not live:
            p.setOpacity(0.45)
        w, h = self.track.width(), self.track.height()
        line = QFontMetrics(self.font()).height()
        top = 3 if self.heightForWidth(self.width()) > max(h, line) + 8 else (self.height() - h) / 2
        r = QRectF(1, top, w - 2, h - 1)
        edge = QColor(c['accent'] if on else c['soft'])
        if self.underMouse() and live:
            edge = edge.lighter(118)
        p.setPen(QPen(edge, 1.4))
        p.setBrush(edge if on else QColor(c['card']))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        k = r.height() - 6
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.get('highlighted_text') or '#ffffff') if on else edge)
        x = r.right() - 3 - k / 2 if on else r.left() + 3 + k / 2
        p.drawEllipse(QPointF(x, r.center().y()), k / 2, k / 2)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(c['accent']), 1, Qt.PenStyle.DotLine))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        if self.text():
            x = w + self.SPACE
            p.setPen(QColor(c['danger' if self.alert else 'window_text']))
            p.setFont(self.font())
            p.drawText(QRect(x, 0, self.width() - x, self.height()),
                       int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignVCenter), self.text())
        p.end()


class Segments(QWidget):
    """Un choix de 2 à 5 valeurs en boutons côte à côte (icône et libellé). Mêmes méthodes qu'une QComboBox pour ce
    qu'en fait la fenêtre des options : `addItem`, `findData`, `currentData`, `setCurrentIndex`…"""

    currentIndexChanged = Signal(int)                    # noqa: N815 (nom de QComboBox)

    def __init__(self):
        super().__init__()
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        self._lay.addStretch(1)
        self._group = QButtonGroup(self)
        self._group.idToggled.connect(self._toggled)
        self._data: list = []

    def addItem(self, *args) -> None:                    # noqa: N802 — addItem(texte, valeur) ou (icône, texte, valeur)
        if len(args) == 3:
            pic, text, data = args
        else:
            (text, data), pic = args, None
        b = QToolButton()
        b.setObjectName('optSegment')
        b.setCheckable(True)
        b.setText(text.replace('&', '&&'))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        if pic is not None:
            b.setIcon(pic)
            b.setIconSize(QSize(22, 22))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        n = len(self._data)
        self._data.append(data)
        self._group.addButton(b, n)
        self._lay.insertWidget(n, b)
        if n == 0:
            b.setChecked(True)

    def _toggled(self, i: int, on: bool) -> None:
        if on:
            self.currentIndexChanged.emit(i)

    def count(self) -> int:
        return len(self._data)

    def itemData(self, i: int):                          # noqa: N802
        return self._data[i] if 0 <= i < len(self._data) else None

    def itemText(self, i: int) -> str:                   # noqa: N802
        b = self._group.button(i)
        return b.text().replace('&&', '&') if b is not None else ''

    def findData(self, data) -> int:                     # noqa: N802
        return self._data.index(data) if data in self._data else -1

    def currentIndex(self) -> int:                       # noqa: N802
        return self._group.checkedId()

    def currentData(self):                               # noqa: N802
        return self.itemData(self.currentIndex())

    def currentText(self) -> str:                        # noqa: N802
        return self.itemText(self.currentIndex())

    def setCurrentIndex(self, i: int) -> None:           # noqa: N802
        b = self._group.button(i)
        if b is not None:
            b.setChecked(True)


def short_choice(texts, with_icons: bool = False) -> bool:
    """Ces libellés tiennent-ils en boutons côte à côte dans une carte (2 à 5 valeurs) ?"""
    n = len(texts)
    return 2 <= n <= 5 and sum(len(t) for t in texts) * 6.4 + n * (46 if with_icons else 22) <= 400


def two_lines(text: str, fm: QFontMetrics, width: int) -> str:
    """Un libellé de bouton sur deux lignes s'il dépasse `width`, coupé à l'espace la plus au milieu ; un mot encore
    trop long finit par « … »."""
    if fm.horizontalAdvance(text) > width and ' ' in text:
        cuts = [i for i, ch in enumerate(text) if ch == ' ']
        i = min(cuts, key=lambda k: max(fm.horizontalAdvance(text[:k]), fm.horizontalAdvance(text[k + 1:])))
        lines = [text[:i], text[i + 1:]]
    else:
        lines = [text]
    return '\n'.join(fm.elidedText(t, Qt.TextElideMode.ElideRight, width) for t in lines)


def tile_text(text: str, fm: QFontMetrics, width: int) -> str:
    """Le libellé d'un bouton de page : `two_lines`, ou trois lignes pour un nom (de plugin) qui y serait rogné, coupé
    à une espace, après un tiret, avant une majuscule, sinon n'importe où ; « … » au bout s'il reste encore à dire."""
    short = two_lines(text, fm, width)
    if '…' not in short or '…' in text:
        return short
    lines, rest = [], text.strip()
    while rest and len(lines) < 2:
        n = len(rest)
        while n > 1 and fm.horizontalAdvance(rest[:n].rstrip()) > width:
            n -= 1
        if n < len(rest) and rest[n] != ' ':
            n = max([k for k in range(1, n + 1) if rest[k - 1] in ' -_/' or rest[k - 1].islower() and rest[k].isupper()]
                    or [n])
        lines.append(rest[:n].rstrip())
        rest = rest[n:].lstrip()
    return '\n'.join(lines + ([fm.elidedText(rest, Qt.TextElideMode.ElideRight, width)] if rest else []))


class Nav(QWidget):
    """Les pages de la fenêtre, en boutons (icône au-dessus du libellé) sur deux colonnes ; `heading` ouvre un groupe
    (les plugins). `chosen(i)` : l'onglet i demandé."""

    chosen = Signal(int)
    TILE = QSize(104, 62)

    def __init__(self):
        super().__init__()
        self.setObjectName('optNav')
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 4, 0)
        self._grid.setSpacing(3)
        self._row, self._col = 0, 0
        self.tiles: list = []
        self._group = QButtonGroup(self)
        self._group.idClicked.connect(self.chosen.emit)

    def heading(self, text: str) -> None:
        if self._col:
            self._row, self._col = self._row + 1, 0
        lab = QLabel(text)
        lab.setObjectName('optNote')
        self._grid.addWidget(lab, self._row, 0, 1, 2)
        self._row += 1

    def add(self, text: str, icon_name: str, tip: str = '') -> QToolButton:
        b = QToolButton()
        b.setObjectName('optTile')
        b.setCheckable(True)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        picture(b, icon_name, 26)
        fm = QFontMetrics(b.font())
        said = tile_text(text, fm, self.TILE.width() - 10)
        b.setText(said.replace('&', '&&'))
        b.setToolTip(tip or text)
        b.setAccessibleName(text)
        b.setFixedSize(self.TILE.width(), self.TILE.height() + (fm.lineSpacing() if said.count('\n') > 1 else 0))
        self._group.addButton(b, len(self.tiles))
        self._grid.addWidget(b, self._row, self._col)
        self._row, self._col = (self._row, 1) if self._col == 0 else (self._row + 1, 0)
        self.tiles.append(b)
        return b

    def finish(self) -> None:
        self._grid.setRowStretch(self._row + 1, 1)

    def show_current(self, i: int) -> None:
        if 0 <= i < len(self.tiles):
            self.tiles[i].setChecked(True)


class Form(QFormLayout):
    """Le formulaire d'une carte. Le libellé posé au-dessus de son champ (`above`) se montre et se cache avec lui."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.above: dict = {}                            # champ → son libellé, sur la ligne d'avant

    def setRowVisible(self, w, on: bool) -> None:        # noqa: N802 (API Qt)
        super().setRowVisible(w, on)
        lab = self.above.get(w) if isinstance(w, QWidget) else None
        if lab is not None:
            super().setRowVisible(lab, on)


class Status(QLabel):
    """Un compte rendu : sa ligne n'existe que s'il y a quelque chose à dire."""

    def __init__(self):
        super().__init__()
        self.setWordWrap(True)
        self.hide()

    def setText(self, text: str) -> None:                # noqa: N802 (API Qt)
        super().setText(text)
        self.setVisible(bool(text))


class Card(QFrame):
    """Une carte : son titre à icône, puis ses réglages (`form`, un QFormLayout). Un libellé trop long pour tenir à
    gauche de son champ passe au-dessus."""

    def __init__(self, title: str = '', icon_name: str = '', full: bool = False):
        super().__init__()
        self.setObjectName('optCard')
        self.full = full                                 # sur toute la largeur, sous les colonnes
        self.keys: list = []                             # les réglages de la carte
        self.rows: list = []                             # les champs que la recherche montre ou cache
        lay = QVBoxLayout(self)
        lay.setContentsMargins(13, 9, 13, 12)
        lay.setSpacing(7)
        if title:
            head = QHBoxLayout()
            head.setSpacing(8)
            if icon_name:
                pic = QLabel()
                picture(pic, icon_name, 22)
                pic.setStyleSheet('border: 0; background: transparent;')
                head.addWidget(pic)
            lab = QLabel(title)
            lab.setObjectName('optCardTitle')
            head.addWidget(lab, 1)
            lay.addLayout(head)
            self.title = lab
        self.body = QWidget()
        self.body.setObjectName('optBody')
        self._fields: list = []                          # (libellé, champ, largeur voulue), avant `finish`
        self.form = Form(self.body)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setVerticalSpacing(7)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.body, 1)

    def add_field(self, label: QLabel | None, w: QWidget, wanted: int = 0) -> None:
        """Un réglage, posé par `finish` ; `wanted` : la largeur qu'il faut au champ pour se lire en entier."""
        self._fields.append((label, w, wanted))

    def finish(self) -> None:
        """Pose les réglages : un libellé à gauche de son champ si les deux tiennent dans une carte étroite à côté des
        autres, sinon au-dessus."""
        room = TARGET - 34
        fm = QFontMetrics(self.font())
        widths = {id(w): fm.horizontalAdvance(lab.text()) + 4 for lab, w, _n in self._fields if lab is not None}
        side = [(lab, w, n) for lab, w, n in self._fields if lab is not None]
        while side:
            widest = max(side, key=lambda f: widths[id(f[1])])
            first = widths[id(widest[1])]
            over = [f for f in side if first + f[2] > room]
            if not over:
                break
            if len(over) == 1:                           # un seul champ trop large : lui seul
                side.remove(over[0])
            elif first > room // 2:                      # le libellé le plus long prend la place des champs
                side.remove(widest)
            else:
                side.remove(max(over, key=lambda f: f[2]))
        beside = {id(f[1]) for f in side}
        for lab, w, _n in self._fields:
            if lab is None:
                self.form.addRow(w)
            elif id(w) in beside:
                self.form.addRow(lab, w)
            else:
                lab.setWordWrap(True)
                self.form.addRow(lab)
                self.form.addRow(w)
                self.form.above[w] = lab
        self._fields = []

    def height_for(self, width: int) -> int:
        lay = self.layout()
        return lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.totalSizeHint().height()


def split_columns(heights, n: int) -> list:
    """Les cartes (leurs hauteurs, dans l'ordre) partagées en `n` colonnes au plus, sans changer l'ordre, la plus
    haute colonne la moins haute possible : [(première, après la dernière)]."""
    heights = [h + GAP for h in heights]
    if not heights:
        return []

    def cut(limit):
        out, start, total = [], 0, 0
        for i, h in enumerate(heights):
            if i > start and total + h > limit:
                out.append((start, i))
                start, total = i, 0
            total += h
        out.append((start, len(heights)))
        return out
    lo, hi = max(heights), sum(heights)
    while lo < hi:
        mid = (lo + hi) // 2
        if len(cut(mid)) <= n:
            hi = mid
        else:
            lo = mid + 1
    return cut(lo)


class CardArea(QWidget):
    """Les cartes d'une page, rangées en colonnes : autant que la largeur en tient, refait quand elle change ou quand
    une carte change de hauteur, paraît ou disparaît."""

    def __init__(self):
        super().__init__()
        self.setObjectName('optArea')
        self.cards: list = []
        self.columns = 0                                 # colonnes du dernier rangement
        self._busy = False

    def add(self, card: Card, at: int | None = None) -> Card:
        self.cards.insert(len(self.cards) if at is None else at, card)
        card.setParent(self)
        card.show()                                      # (ajoutée sous une page déjà montrée)
        return card

    def arrange(self) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            shown = [(c, c.minimumSizeHint().width()) for c in self.cards if not c.isHidden()]
            width = max(self.width(), 200)
            small = [(c, m) for c, m in shown if not c.full and m <= TARGET + 60]
            wide = [(c, m) for c, m in shown if c.full or m > TARGET + 60]     # sous les autres, plus larges
            bottom, self.columns = self._place(small, width, 0, WIDEST)
            bottom, n = self._place(wide, width, bottom, width)
            self.columns = max(self.columns, n)
            self.setMinimumSize(max([m for _c, m in shown] or [0]), max(0, bottom - GAP))
        finally:
            self._busy = False

    @staticmethod
    def _place(cards, width: int, top: int, most: int) -> tuple:
        """Range `cards` ((carte, largeur minimale)) en colonnes à partir de la hauteur `top`, une carte large de
        `most` au plus ; rend (bas, colonnes)."""
        if not cards:
            return top, 0
        need = max(m for _c, m in cards)
        n = max(1, min(len(cards), MOST_COLUMNS, (width + GAP) // (max(TARGET, need) + GAP)))
        w = min((width - (n - 1) * GAP) // n, max(most, need))
        heights = [c.height_for(w) for c, _m in cards]
        bottom = top
        parts = split_columns(heights, n)
        for k, (a, b) in enumerate(parts):
            y = top
            for i in range(a, b):
                cards[i][0].setGeometry(k * (w + GAP), y, w, heights[i])
                y += heights[i] + GAP
            bottom = max(bottom, y)
        return bottom, len(parts)

    def resizeEvent(self, ev) -> None:                   # noqa: N802 (API Qt)
        super().resizeEvent(ev)
        self.arrange()

    def showEvent(self, ev) -> None:                     # noqa: N802 (API Qt)
        super().showEvent(ev)
        self.arrange()

    def event(self, ev) -> bool:
        if ev.type() == QEvent.Type.LayoutRequest:       # une carte a changé de taille (texte, ligne cachée…)
            self.arrange()
        return super().event(ev)


class CardPage(QWidget):
    """Une page des options : son titre, puis ses cartes. Les parties faites ailleurs y ajoutent leurs lignes comme à
    un formulaire ; un QGroupBox y devient une carte à son titre, le reste va dans la dernière carte ouverte."""

    def __init__(self, title: str, icon_name: str = ''):
        super().__init__()
        self.setObjectName('optPage')
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 2, 8, 8)
        lay.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        if icon_name:
            pic = QLabel()
            picture(pic, icon_name, 30)
            head.addWidget(pic)
        lab = QLabel(title)
        lab.setObjectName('optPageTitle')
        lab.setWordWrap(True)                            # un long nom de plugin n'élargit pas la page
        head.addWidget(lab, 1)
        self.head = head
        lay.addLayout(head)
        self.notes = QVBoxLayout()                       # ce qui se dit au-dessus des cartes
        lay.addLayout(self.notes)
        self.area = CardArea()
        lay.addWidget(self.area)
        lay.addStretch(1)
        self._boxes: dict = {}                           # champ ajouté par addRow → sa carte

    @property
    def cards(self) -> list:
        return self.area.cards

    def note(self, text: str, warn: bool = False) -> QLabel:
        """Une phrase au-dessus des cartes ; `warn` : en rouge."""
        lab = QLabel(text)
        lab.setTextFormat(Qt.TextFormat.PlainText)
        lab.setObjectName('optWarn' if warn else 'optNote')
        lab.setWordWrap(True)
        self.notes.addWidget(lab)
        return lab

    def card(self, title: str = '', icon_name: str = '', *, at: int | None = None, full: bool = False) -> Card:
        """Une carte de plus (à la place `at`)."""
        return self.area.add(Card(title, icon_name, full), at)

    # --- comme un QFormLayout -------------------------------------------------------------------------------------
    def addRow(self, *args) -> None:                     # noqa: N802
        w = args[-1]
        if len(args) == 1 and isinstance(w, QGroupBox):
            card = self.card(w.title(), w.property('icone') or '')
            w.setTitle('')
            w.setProperty('carte', True)
            if w.layout() is not None:
                w.layout().setContentsMargins(0, 0, 0, 0)
            for combo in w.findChildren(QComboBox):
                short_combo(combo)
            card.form.addRow(w)
        else:
            card = getattr(self, '_tail', None)
            if card is None:
                card = self._tail = self.card(tr('Autres commandes'), 'command_search')
            card.form.addRow(*args)
        if isinstance(w, QWidget):
            self._boxes[w] = card
            card.rows.append(w)

    def insertRow(self, i: int, *args) -> None:          # noqa: N802 — dans la première carte, sous `i` réglages
        if not self.cards:
            self.card()
        form = self.cards[0].form
        labels = set(form.above.values())                # (un libellé au-dessus de son champ : une ligne, pas un réglage)
        row = 0
        while row < form.rowCount() and i > 0:
            item = form.itemAt(row, QFormLayout.ItemRole.SpanningRole)
            i -= item is None or item.widget() not in labels
            row += 1
        form.insertRow(row, *args)

    def setRowVisible(self, w, on: bool) -> None:        # noqa: N802
        card = self._boxes.get(w)
        if card is not None:
            card.form.setRowVisible(w, on)

    def isRowVisible(self, w) -> bool:                   # noqa: N802
        card = self._boxes.get(w)
        return card is not None and card.form.isRowVisible(w)

    def refresh(self, forms=()) -> None:
        """Après une recherche : une carte dont tous les réglages sont cachés l'est aussi (une carte de boutons
        reste). `forms` : les formulaires où une ligne est montrée (celle qu'un plugin y a ajoutée comprise)."""
        for c in self.cards:
            if c.rows:
                c.setVisible(any(f is c.form for f in forms)
                             or any(isValid(w) and c.form.isRowVisible(w) for w in c.rows))
        self.area.arrange()


def short_combo(w: QComboBox) -> None:
    """Une longue valeur n'élargit pas la carte : elle est écourtée (entière dans la liste dépliée)."""
    w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumContentsLength(18)
    n = max([QFontMetrics(w.font()).horizontalAdvance(w.itemText(i)) for i in range(w.count())] or [0]) + 46
    if n > TARGET - 60:
        w.view().setMinimumWidth(n)


def wanted_width(w: QWidget, kind: str) -> int:
    """La largeur qu'il faut au champ `w` d'un réglage de nature `kind` pour que sa valeur se lise en entier."""
    if isinstance(w, QComboBox) and kind != 'font':
        fm = QFontMetrics(w.font())
        n = max([fm.horizontalAdvance(w.itemText(i)) for i in range(w.count())] or [0]) + 46
        return min(max(n, 120), TARGET - 34)
    if isinstance(w, Segments):
        return w.sizeHint().width()
    return {'int': 120, 'float': 120, 'color': 170, 'machines': TARGET}.get(kind, 210)


def button_column(*buttons) -> QLayout:
    """Des boutons de même largeur, l'un sous l'autre : leurs libellés ne sont pas coupés dans une carte étroite."""
    lay = QVBoxLayout()
    lay.setSpacing(6)
    for b in buttons:
        lay.addWidget(b)
    return lay
