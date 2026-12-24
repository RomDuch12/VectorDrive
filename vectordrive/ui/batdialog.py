"""BAT : cartouche et mise en page réglables, avec aperçu de la page.

Les réglages sont rangés en modules (`module_board.ModuleBoard`, demande du 15/12 : « BaT : Formulaire par modules
graphiques, organisation user+mémoire ») que l'utilisateur déplace, élargit, replie ou masque ; l'aperçu reste là."""
from __future__ import annotations

import copy
import dataclasses

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QPushButton,
                               QSizePolicy, QSpinBox, QSplitter, QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr
from ..io import proof, proof_cells, proof_iso
from .module_board import GAP, ModuleBoard

PREVIEW_W, PREVIEW_H = 520, 400


def render_page(doc, info: proof.ProofInfo, w: int = PREVIEW_W, h: int = PREVIEW_H, items=None) -> QPixmap:
    """Aperçu de la page BAT (mêmes primitives que le PDF et l'impression)."""
    prims, PW, PH = proof.build(doc, info, items)
    return paint_page(prims, PW, PH, w, h)


#: au-delà de ce nombre d'objets, la page de l'aperçu est calculée dans un fil (fenêtre sans gel)
ASYNC_ITEMS = 2000


def held_quote(fn=None, *, windows: bool = False):
    """Méthode de la fenêtre du BAT (ou de son `dlg`) faite avec le devis gardé par ce BAT (19/12, `io.quote_hold`) ;
    `windows` : les fenêtres qu'elle ouvre aussi."""
    import functools
    if fn is None:
        return functools.partial(held_quote, windows=windows)

    @functools.wraps(fn)
    def held(self, *args, **kw):
        dlg = getattr(self, 'dlg', self)
        if not windows or dlg.quote is None:
            with dlg.quote_held():
                return fn(self, *args, **kw)
        from .quote_keep import FirstGesture             # ce qu'elle écrit en s'ouvrant n'est pas de lui
        first = FirstGesture(dlg.quote.opened_up)
        try:
            with dlg.quote_held(True), dlg.quote.opening():
                return fn(self, *args, **kw)
        finally:
            first.stop()
    return held


def page_job(doc, info, items):
    """(primitives, largeur, hauteur, libellé d'échelle, textes coupés) de la page — dans le fil de l'aperçu."""
    prims, PW, PH = proof.build(doc, info, items)
    g = proof._geometry(doc, info, items)
    return (prims, PW, PH, ' + '.join(proof.scale_label(v['k']) for v in g['views']),
            proof_cells.warning(doc, info, items))


def paint_page(prims, PW: float, PH: float, w: int = PREVIEW_W, h: int = PREVIEW_H) -> QPixmap:
    """La page peinte (fil de l'interface : QPixmap)."""
    from .printing import paint_prims
    pm = QPixmap(w, h)
    pm.fill(QColor('#8a919c'))
    k = min((w - 16) / PW, (h - 16) / PH)
    ox, oy = (w - PW * k) / 2, (h - PH * k) / 2
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.fillRect(int(ox) + 3, int(oy) + 3, int(PW * k), int(PH * k), QColor(0, 0, 0, 70))
    p.fillRect(int(ox), int(oy), int(PW * k), int(PH * k), QColor('white'))
    paint_prims(p, prims, QTransform(k, 0, 0, -k, ox, oy + PH * k), min_pen=0.6 / k)       # mm, y vers le haut
    p.end()
    return pm


def copy_logos(paths, folder) -> tuple:
    """Chaque logo de `paths` gardé une fois dans `folder` (`symbols.keep_copy`) : rend ({logo d'origine, chemin
    normalisé : nom de sa copie}, erreurs de copie, copies faites). Sans Qt : se fait aussi dans un fil de calcul
    (logos d'un partage, round 1164)."""
    import os
    import pathlib
    from .symbols import keep_copy
    copies, errors, made = {}, [], []
    for p in paths:
        try:
            kept = keep_copy(p, folder, made)
        except OSError as ex:
            errors.append(f'{pathlib.Path(p).name} ({ex})')
            continue
        if kept is not None and os.path.normcase(str(kept)) != os.path.normcase(p):
            copies[os.path.normcase(p)] = kept.name
    return copies, errors, made


def store_logo_copies(settings, copies: dict) -> None:
    """Les copies retenues (`bat/logos_copies`) complétées par `copies`, gardées pour les derniers logos employés
    (`bat/logos`) seulement."""
    import json
    import os
    v = settings.value(BatDialog.LOGOS_KEY, [])
    if isinstance(v, str):
        v = [v] if v else []
    keys = {os.path.normcase(str(p)) for p in (v or [])}
    try:
        old = json.loads(str(settings.value(BatDialog.COPIES_KEY, '') or '{}'))
    except ValueError:
        old = {}
    old = {str(k): str(x) for k, x in old.items()} if isinstance(old, dict) else {}
    old.update(copies)
    settings.setValue(BatDialog.COPIES_KEY, json.dumps({k: x for k, x in old.items() if k in keys},
                                                       ensure_ascii=False))


class PagePreview(QLabel):
    """L'aperçu de la page : il prend la place qu'on lui donne ; `resized` est rappelé une fois qu'elle ne change plus
    (une grande page ne se repeint pas à chaque pas du séparateur)."""

    def __init__(self, resized):
        super().__init__()
        self._resized = resized
        self._late = QTimer(self)
        self._late.setSingleShot(True)
        self._late.setInterval(80)
        self._late.timeout.connect(resized)
        self.setMinimumSize(280, 220)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        #: « Choisir sur l'aperçu » (22/12) : appelé avec le point cliqué (pixels) ; None : un clic ne fait rien
        self.pick = None

    def mousePressEvent(self, ev) -> None:                # noqa: N802 (API Qt)
        if self.pick is not None and ev.button() == Qt.MouseButton.LeftButton:
            self.pick(ev.position().x(), ev.position().y())
            return
        super().mousePressEvent(ev)

    def resizeEvent(self, ev) -> None:                    # noqa: N802 (API Qt)
        super().resizeEvent(ev)
        self._late.start()

    def showEvent(self, ev) -> None:                      # noqa: N802
        super().showEvent(ev)
        self._resized()


class BatDialog(QDialog):
    """Cartouche (client, référence…) et mise en page (format, orientation,
    échelle, marge, éléments affichés) ; aperçu mis à jour en direct."""

    TEXT = (('client', 'Client'), ('reference', 'Référence'), ('designation', 'Désignation'),
            ('date', 'Date'), ('bat_number', 'BAT n°'), ('author', 'Établi par'),
            ('company', 'Entreprise (en-tête)'))
    LOGOS_KEY = 'bat/logos'                              # les logos déjà employés
    COPIES_KEY = 'bat/logos_copies'                      # {logo d'origine : nom de sa copie de « Logos BAT »}, en JSON
    LOGOS_MAX = 12
    PRESETS_KEY = 'bat/presets'                          # préréglages de l'utilisateur : {nom: réglages}, en JSON
    MODULES_KEY = 'bat/modules'                          # l'organisation des modules, la taille de la fenêtre

    def __init__(self, parent, doc, info: proof.ProofInfo, items=None):
        super().__init__(parent)
        from .fit import no_hscroll
        no_hscroll(self)                                 # pas de défilement horizontal à l'ouverture
        self.setWindowTitle(tr('BAT (bon à tirer)'))
        self.doc = doc
        self.items = list(items or [])
        self.info = dataclasses.replace(info)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        lay.addLayout(bar)
        # les réglages, en modules, dans un volet qui défile quand l'écran est plus petit qu'eux ; l'aperçu à côté et
        # les boutons dessous restent toujours visibles
        self.board = ModuleBoard(getattr(parent, 'settings', None), self.MODULES_KEY)
        form = self.board.form
        f_client = form('client', tr('Client'), 'group')
        f1 = form('cartouche', tr('Cartouche'), 'text_box')
        f_page = form('page', tr('Mise en page'), 'plate')
        f_views = form('vues', tr('Échelle et vues'), 'zoom_fit')
        f_dims = form('cotes', tr('Cotes'), 'tab_dims')
        f_head = form('entete', tr('En-tête et logos'), 'bbox_frame')
        f_colors = form('couleurs', tr('Couleurs'), 'color_brush')
        f_quote = form('devis', tr('Devis et prix'), 'quote')
        back_body = QWidget()
        self.board.add('dos', tr('Dos de la gravure'), 'holes', back_body)
        iso_body = QWidget()
        self.board.add('iso', tr('Vue isométrique'), 'view_iso', iso_body)
        f3 = form('filigrane', tr('Filigrane'), 'texture')
        f_pdf = form('pdf', tr('PDF'), 'pdf')
        self.edits = {}
        for key, label in self.TEXT:
            e = QLineEdit(str(getattr(info, key)))
            e.textChanged.connect(self._later)
            {'client': f_client, 'company': f_head}.get(key, f1).addRow(tr(label) if key != 'company' else
                                                                        tr('Entreprise'), e)
            self.edits[key] = e
        # round 1160 : un dessin sans BAT ouvre un cartouche vide ; le client se choisit dans le carnet
        self.edits['client'].setPlaceholderText(tr('Choisir dans le carnet de clients'))
        self._cell_rows(f1, info)
        n = len(self.items)
        self.content = self._combo([('auto', tr('La sélection ({0} objet(s))').format(n) if n
                                     else tr('Tout le dessin (rien n\'est sélectionné)')),
                                    ('tout', tr('Tout le dessin, sur sa plaque'))],
                                   'tout' if info.content == 'tout' else 'auto')
        self.content.setEnabled(bool(n))
        f_page.addRow(tr('Contenu'), self.content)
        self.fit = QCheckBox(tr('Sélection ajustée à la page'))
        self.fit.setChecked(bool(info.fit_selection))
        self.fit.setToolTip(tr('La sélection remplit la feuille (l\'échelle est écrite sur le BAT)'))
        self.fit.toggled.connect(self._later)
        f_page.addRow(self.fit)
        self.page = self._combo([(k, k) for k in proof.PAGES], info.page)
        f_page.addRow(tr('Format'), self.page)
        self.orient = self._combo([('auto', tr('Selon le dessin')), ('portrait', tr('Portrait')),
                                   ('paysage', tr('Paysage'))], info.orientation)
        f_page.addRow(tr('Orientation'), self.orient)
        self.mode = self._combo([('vues', tr('1:1 cotée + agrandissement ou réduction')),
                                 ('reelle', tr('Taille réelle (réduite si besoin)')),
                                 ('normalisee', tr('Échelle normalisée (agrandit les petits dessins)')),
                                 ('ajuster', tr('Ajustée à la page')),
                                 ('imposee', tr('Imposée'))], info.scale_mode)
        self.mode.setToolTip(tr('Échelle du dessin sur la page'))
        f_views.addRow(self.mode)
        self.scale = QDoubleSpinBox()
        self.scale.setRange(0.001, 1000)
        self.scale.setDecimals(3)
        self.scale.setValue(float(info.scale))
        self.scale.setToolTip(tr('Facteur page / réel : 2 = 2:1, 1 = 1:1, 0,5 = 1:2'))
        self.scale.valueChanged.connect(self._later)
        f_views.addRow(tr('Échelle imposée'), self.scale)
        self.enlarge_below = QDoubleSpinBox()
        self.enlarge_below.setRange(0, 1000)
        self.enlarge_below.setDecimals(1)
        self.enlarge_below.setSuffix(' mm')
        self.enlarge_below.setValue(float(info.enlarge_below))
        self.enlarge_below.setToolTip(tr('Une pièce plus petite reçoit aussi une vue agrandie'))
        self.enlarge_below.valueChanged.connect(self._later)
        f_views.addRow(tr('Agrandissement sous'), self.enlarge_below)
        self.enlarge = QCheckBox(tr('Toujours ajouter une vue agrandie'))
        self.enlarge.setChecked(bool(info.enlarge))
        self.enlarge.toggled.connect(self._later)
        f_views.addRow(self.enlarge)
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0, 60)
        self.margin.setSuffix(' mm')
        self.margin.setValue(float(info.margin))
        self.margin.valueChanged.connect(self._later)
        f_page.addRow(tr('Marge'), self.margin)
        self.checks = {}
        for key, label in (('title_block', 'Cartouche'), ('dims', 'Cotes d\'encombrement'),
                           ('legend', 'Légende des outils'), ('mono', 'Noir et blanc'),
                           ('fill', 'Coloriage (contours fermés remplis)'),
                           ('dims_each', 'Une cote par gravure'), ('show_bruts', 'Bruts des ensembles, cotés à part'),
                           ('prices', 'Prix du devis par gravure'), ('price_page', 'Prix sur une page à part'),
                           ('quote_page', 'Joindre le devis en page 2')):
            c = QCheckBox(tr(label))
            c.setChecked(bool(getattr(info, key)))
            c.toggled.connect(self._later)
            {'title_block': f_head, 'dims': f_dims, 'dims_each': f_dims, 'show_bruts': f_views, 'prices': f_quote,
             'price_page': f_quote, 'quote_page': f_quote}.get(key, f_colors).addRow(c)
            self.checks[key] = c
        self.checks['dims'].setToolTip(tr('Plusieurs gravures cotées une à une (« Une cote par gravure ») : '
                                          'pas de cote de l\'ensemble'))
        self.checks['dims_each'].setToolTip(tr('Chaque gravure cotée à côté d\'elle, jusqu\'à {0} gravures ; au-delà, le '
                                               'dessin est coté comme un tout').format(proof.MAX_ENGRAVINGS))
        self.checks['price_page'].setToolTip(tr('Quand un plugin de devis en donne une : la page technique sans '
                                                'les prix, puis une page des prix'))
        from ..plugins import REGISTRY                   # sans plugin qui donne une page des prix : sans effet, grisé
        self.checks['price_page'].setEnabled(bool(REGISTRY.bat_pages) and self.checks['prices'].isChecked())
        self.checks['prices'].toggled.connect(
            lambda on: self.checks['price_page'].setEnabled(bool(REGISTRY.bat_pages) and on))
        # 28/11 : la page du devis (sa mise en page : « Mise en page du devis… ») en page 2 ; sans devis, c'est dit
        self.checks['quote_page'].setToolTip(tr('La page du devis (mise en page réglable, gardée) après la page '
                                                'technique, à la place de la page des prix'))
        self.quote_open_btn = QPushButton(tr('Devis…'))   # 23/12 : le devis lui-même, si un plugin a sa fenêtre
        self.quote_open_btn.setToolTip(tr('Ouvre le devis de ces gravures par-dessus le BAT ; une fois fermé, le BAT '
                                          'est refait avec ses prix'))
        self.quote_open_btn.clicked.connect(lambda _=False: self.open_quote())
        f_quote.addRow(self.quote_open_btn)
        f_quote.setRowVisible(self.quote_open_btn, bool(REGISTRY.quote_windows))
        self.quote_btn = QPushButton(tr('Mise en page du devis…'))
        self.quote_btn.setToolTip(tr('En-tête, colonnes, totaux, TVA, conditions, police, couleurs, marges… de la '
                                     'page du devis ; modèles enregistrés'))
        self.quote_btn.clicked.connect(lambda _=False: self.quote_layout())
        f_quote.addRow(self.quote_btn)
        self.quote_note = QLabel()
        self.quote_note.setWordWrap(True)
        f_quote.addRow(self.quote_note)
        #: montré quand un réglage du devis a été changé depuis ce BAT ouvert dans son onglet (19/12)
        self.keep_btn = QPushButton()
        self.keep_btn.clicked.connect(lambda _=False: self.keep_quote())
        self.keep_btn.setVisible(False)
        f_quote.addRow(self.keep_btn)
        #: le devis calculé pour « Mise en page du devis… » (une seule fois : le plugin mesure les gravures)
        self.quote_data, self._quote_done = None, False
        self._quote_raw: dict = {}                       # le devis du module seul, avant le cartouche et le carnet
        from .page2_choice import Page2Choice             # 16/12 : « Page 2 : aucune / devis détaillé / … »
        self.page2 = Page2Choice(self, f_quote)          # (sans plugin qui donne une page : la case, comme avant)
        self.checks['quote_page'].toggled.connect(lambda _on: self.check_quote())
        self.fill_mode = self._combo([('contour', tr('Couleur des contours (pleins et vides alternés)')),
                                      ('noir', tr('Logo en noir (contours fermés : pleins et vides alternés)')),
                                      ('teinte', tr('Teinte claire de la couleur de l\'outil'))],
                                     getattr(info, 'fill_mode', 'contour'))
        self.fill_mode.setToolTip(tr('Un contour fermé dans un autre est vide, le suivant plein… Les traits ouverts '
                                     'ne sont pas remplis'))
        f_colors.addRow(tr('Coloriage'), self.fill_mode)
        self.decimals = QSpinBox()
        self.decimals.setRange(0, 4)
        try:
            self.decimals.setValue(int(info.decimals))
        except (TypeError, ValueError):
            self.decimals.setValue(2)
        self.decimals.setSuffix(tr(' décimale(s)'))
        self.decimals.valueChanged.connect(self._later)
        f_dims.addRow(tr('Précision des cotes'), self.decimals)
        self.keep_zeros = QCheckBox(tr('Garder les zéros de la fin (12,50)'))
        self.keep_zeros.setChecked(bool(info.keep_zeros))
        self.keep_zeros.toggled.connect(self._later)
        f_dims.addRow(self.keep_zeros)
        cur = getattr(info, 'title_color', '') or ''
        choices = [('', tr('Noir')), ('logo', tr('Prise sur le logo')), ('#1f4e9c', tr('Bleu')), ('#b22222', tr('Rouge')),
                   ('#2e7d32', tr('Vert')), ('#d46a00', tr('Orange')), ('#6b6b6b', tr('Gris'))]
        if cur and cur not in [v for v, _t in choices]:
            choices.append((cur, cur))
        self.title_color = self._combo(choices + [('?', tr('Autre couleur…'))], cur)
        self.title_color.activated.connect(self._pick_title_color)
        f_head.addRow(tr('Couleur du cartouche'), self.title_color)
        self.theme_all = QCheckBox(tr('Aussi pour le cadre, l’en-tête et les cotes'))
        self.theme_all.setChecked(bool(info.theme_all))
        self.theme_all.toggled.connect(self._later)
        f_head.addRow(self.theme_all)
        self.logo = self._logo_combo(info.logo)
        f_head.addRow(tr('Logo (à gauche)'), self.logo)
        self.logo2 = self._logo_combo(info.logo2)
        f_head.addRow(tr('Second logo (à droite)'), self.logo2)
        back = QVBoxLayout(back_body)                    # le dos de la gravure (demande du 27/11)
        back.setContentsMargins(10, 6, 10, 6)
        back.addWidget(self._back_group(info))
        iso = QVBoxLayout(iso_body)                      # la pièce en volume (demande du 20/12)
        iso.setContentsMargins(10, 6, 10, 6)
        iso.addWidget(self._iso_group(info))
        from .fit import VScroll
        self.options_scroll = VScroll(self.board)        # (barre toujours là : son arrivée changerait les colonnes)
        self.options_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.options_scroll.setFocusPolicy(Qt.FocusPolicy.ClickFocus)        # (Tab va de champ en champ)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.options_scroll)
        lay.addWidget(self.split, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.buttons = bb
        #: « Imprimer… » : ce BAT envoyé à l'imprimante (aperçu d'abord) au lieu du PDF
        self.print_requested = False
        self.print_btn = bb.addButton(tr('Imprimer…'), QDialogButtonBox.ButtonRole.ActionRole)
        self.print_btn.setToolTip(tr('Imprimer ce BAT (F10 › Impression : aperçu, imprimante retenue)'))
        self.print_btn.clicked.connect(self.request_print)
        lay.addWidget(bb)
        bar.addWidget(self.board.button())
        bar.addSpacing(12)
        bar.addWidget(QLabel(tr('Préréglage')))
        self.preset = QComboBox()
        self.preset.setToolTip(tr('Mise en page, couleurs, entreprise et logo, filigrane… gardés sous un nom et repris '
                                  'd\'un clic'))
        self.preset.activated.connect(self._preset_chosen)
        self.preset_save = QPushButton(tr('Enregistrer…'))
        self.preset_save.clicked.connect(lambda: self.save_preset())
        self.preset_del = QPushButton(tr('Supprimer'))
        self.preset_del.clicked.connect(self.remove_preset)
        bar.addWidget(self.preset, 1)
        bar.addWidget(self.preset_save)
        bar.addWidget(self.preset_del)
        bar.addStretch(2)
        # le carnet : sa recherche, ses favoris (demande du 15/12), puis la liste — un clic choisit le client
        from .client_book import ClientList, ClientSearch, star_icon
        self._clients, self._book_why = [], ''           # ses clients ; ce qui empêche de le lire
        self.client_book = ClientList()
        self.client_book.setToolTip(tr('Choisir un client écrit son nom dans le cartouche et pose son logo à droite de '
                                       'l\'en-tête'))
        self.client_book.chosen.connect(self._client_chosen)
        self.client_book.starred.connect(self.star_client)
        self.client_book.currentRowChanged.connect(
            lambda _k: self.client_del.setEnabled(bool(self.client_book.currentData())))
        self.client_search = ClientSearch(self.client_book)
        self.client_search.asked.connect(lambda: self._show_clients())
        self.client_stars = QToolButton()
        self.client_stars.setCheckable(True)
        self.client_stars.setIcon(star_icon(True))
        self.client_stars.setToolTip(tr('Favoris seulement ; ils sont gardés dans le carnet, donc communs aux postes '
                                        'qui le partagent'))
        self.client_stars.toggled.connect(lambda _on: self._show_clients())
        row = QHBoxLayout()
        row.addWidget(self.client_search, 1)
        row.addWidget(self.client_stars)
        f_client.addRow(row)
        f_client.addRow(self.client_book)
        self.edits['client'].textChanged.connect(self._client_typed)
        self.client_note = QLabel()                      # le carnet ne répond pas, ou n'est pas lisible
        self.client_note.setWordWrap(True)
        self.client_note.hide()
        f_client.addRow(self.client_note)
        self.client_rescue = QPushButton()               # carnet abîmé : sa copie de secours
        self.client_rescue.clicked.connect(lambda _=False: self.restore_book())
        self.client_rescue.hide()
        f_client.addRow(self.client_rescue)
        row = QHBoxLayout()
        self.client_save = QPushButton(tr('Garder ce client'))
        self.client_save.setToolTip(tr('Le client du cartouche, le second logo, le dos de la gravure et la référence '
                                       '(pour la recherche) sont gardés dans le carnet ; le logo y est copié, quel que '
                                       'soit son format'))
        self.client_save.clicked.connect(self.save_client)
        self.client_del = QPushButton(tr('Retirer'))
        self.client_del.clicked.connect(lambda _=False: self.ask_remove_client())
        row.addWidget(self.client_save, 1)
        row.addWidget(self.client_del)
        f_client.addRow(row)
        self._mem_presets: dict = {}
        self._fill_presets()
        self._fill_clients(str(info.client or ''))         # le client du dessin, s'il est au carnet
        right = QWidget()
        side = QVBoxLayout(right)
        side.setContentsMargins(4, 0, 0, 0)
        self._page = None                                # la page calculée, repeinte si l'aperçu change de taille
        self.preview = PagePreview(self._preview_resized)
        side.addWidget(self.preview, 1)
        self.alerts = QLabel()                           # ce que dit un module masqué ou replié (`_alerts`)
        self.alerts.setWordWrap(True)
        self.alerts.setStyleSheet('color: #b22222')
        self.alerts.hide()
        self.board.changed.connect(self._alerts)
        side.addWidget(self.alerts)
        self.scale_info = QLabel()
        self.scale_info.setWordWrap(True)
        side.addWidget(self.scale_info)
        self.split.addWidget(right)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.watermark = QCheckBox(tr('Filigrane en fond du dessin'))
        self.watermark.setChecked(bool(getattr(info, 'watermark', False)))
        self.watermark.setToolTip(tr('Un texte ou un logo, clair, sous le dessin — répété en biais ou un seul au '
                                     'milieu : à l’aperçu, à l’impression et dans le PDF'))
        self.watermark.toggled.connect(self._later)
        f3.addRow(self.watermark)
        self.watermark_text = QLineEdit(str(getattr(info, 'watermark_text', '') or ''))
        self.watermark_text.setPlaceholderText(tr('Le nom de l\'entreprise'))
        self.watermark_text.textChanged.connect(self._later)
        f3.addRow(tr('Texte'), self.watermark_text)
        wcur = str(getattr(info, 'watermark_color', '') or '')
        wchoices = [('', tr('Celle du cartouche')), ('#1f4e9c', tr('Bleu')), ('#b22222', tr('Rouge')),
                    ('#2e7d32', tr('Vert')), ('#d46a00', tr('Orange')), ('#6b6b6b', tr('Gris'))]
        if wcur and wcur not in [v for v, _t in wchoices]:
            wchoices.append((wcur, wcur))
        self.watermark_color = self._combo(wchoices + [('?', tr('Autre couleur…'))], wcur)
        self.watermark_color.activated.connect(self._pick_watermark_color)
        f3.addRow(tr('Couleur'), self.watermark_color)
        self.watermark_kind = self._combo([('texte', tr('Le texte')), ('logo', tr('Un logo'))],
                                          getattr(info, 'watermark_kind', 'texte') or 'texte')
        f3.addRow(tr('Motif'), self.watermark_kind)
        self.watermark_logo = self._logo_combo(str(getattr(info, 'watermark_logo', '') or ''))
        self.watermark_logo.setItemText(0, tr('Celui de l’en-tête'))
        self.watermark_logo.setToolTip(tr('Image ou dessin, tout entier dans la couleur du filigrane (le blanc d’une '
                                          'image disparaît)'))
        f3.addRow(tr('Logo'), self.watermark_logo)

        def spin(value, lo, hi, suffix, dec, tip):
            s = QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSuffix(suffix)
            s.setToolTip(tip)
            try:
                s.setValue(float(value))
            except (TypeError, ValueError):
                pass
            s.valueChanged.connect(self._later)
            return s
        self.watermark_size = spin(getattr(info, 'watermark_size', 9.0), *proof.WATERMARK_SIZE, ' mm', 1,
                                   tr('Hauteur du texte ; un logo : le double'))
        f3.addRow(tr('Taille'), self.watermark_size)
        self.watermark_angle = spin(getattr(info, 'watermark_angle', 30.0), *proof.WATERMARK_ANGLE, ' °', 1,
                                    tr('0 : à l’horizontale ; négatif : penché vers le bas'))
        f3.addRow(tr('Angle'), self.watermark_angle)
        self.watermark_gap = spin(getattr(info, 'watermark_gap', 10.0), *proof.WATERMARK_GAP, ' mm', 1,
                                  tr('Entre deux motifs d’une rangée ; entre deux rangées : 0,4 fois autant'))
        f3.addRow(tr('Écart'), self.watermark_gap)
        self.watermark_strength = QSpinBox()
        self.watermark_strength.setRange(*proof.WATERMARK_STRENGTH)
        self.watermark_strength.setSuffix(' %')
        self.watermark_strength.setToolTip(tr('100 % : la couleur même ; peu : très clair'))
        try:
            self.watermark_strength.setValue(int(getattr(info, 'watermark_strength', 20)))
        except (TypeError, ValueError):
            self.watermark_strength.setValue(20)
        self.watermark_strength.valueChanged.connect(self._later)
        f3.addRow(tr('Intensité'), self.watermark_strength)
        self.watermark_layout = self._combo([('trame', tr('Répété en quinconce')), ('centre', tr('Un seul, au milieu'))],
                                            getattr(info, 'watermark_layout', 'trame') or 'trame')
        f3.addRow(tr('Disposition'), self.watermark_layout)
        self.as_image = QCheckBox(tr('PDF : dessin en image (tracé non récupérable)'))
        self.as_image.setChecked(bool(getattr(info, 'as_image', False)))
        self.as_image.setToolTip(tr('Les vues, les cotes et le filigrane sont écrits en image : le client voit le '
                                    'dessin mais ne peut pas en récupérer le tracé. Le cartouche reste net.'))
        self.as_image.toggled.connect(self._later)
        # cocher le filigrane coche l'image : c'est elle qui retire le tracé du PDF (on peut la décocher ensuite)
        self.watermark.toggled.connect(lambda on: self.as_image.setChecked(True) if on else None)
        f_pdf.addRow(self.as_image)
        self.image_dpi = QSpinBox()
        self.image_dpi.setRange(*proof.IMAGE_DPI)
        self.image_dpi.setSingleStep(50)
        self.image_dpi.setSuffix(' dpi')
        try:
            self.image_dpi.setValue(int(getattr(info, 'image_dpi', 300)))
        except (TypeError, ValueError):
            self.image_dpi.setValue(300)
        f_pdf.addRow(tr('Résolution de l\'image'), self.image_dpi)
        # ce qui s'ouvre une fois le PDF écrit (15/12) : le réglage de F10 › BAT, changé ici comme là-bas
        mode = getattr(info, 'after_pdf', '') or ('dossier' if getattr(info, 'open_folder', False) else 'ouvrir')
        self.after_pdf = self._combo([('ouvrir', tr('Ouvrir le PDF')), ('dossier', tr('Ouvrir le dossier contenant')),
                                      ('rien', tr('Ne rien ouvrir'))], mode)
        self.after_pdf.setToolTip(tr('Aussi dans F10 › BAT ; vaut pour les BAT et la page du devis'))
        f_pdf.addRow(tr('Une fois écrit'), self.after_pdf)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)
        self.check_quote()
        self.refresh()
        self.board.restore()                             # l'organisation gardée, ou celle d'office
        self.fit_to_screen()
        self.edits['client'].setFocus()

    @held_quote
    def check_quote(self):
        """« Joindre le devis en page 2 » coché : un devis est-il réglé ? Le dit sous la case, sans calculer le devis
        (sondes des plugins, `quote_page.quote_ready`) ; sans devis, le BAT se fait quand même, sans cette page. Rend
        vrai, faux, ou None (un plugin sans sonde : su à l'écriture)."""
        from ..io import quote_page as QP
        on = self.checks['quote_page'].isChecked()
        ready = QP.quote_ready() if on else False
        if not on:
            self.quote_note.setText('')
        elif ready is False:
            self.quote_note.setText(tr('Aucun devis disponible : le BAT sera écrit sans la page du devis (faire '
                                       'd’abord le devis du dessin).'))
        elif ready:
            self.quote_note.setText(tr('Un devis est réglé : il sera la page 2 du PDF.'))
        else:
            self.quote_note.setText(tr('Le devis sera la page 2 du PDF s’il est réglé (vu à l’écriture du BAT).'))
        bad = ready is False or self.page2.note()        # 16/12 : la page d'un plugin dit ce qui lui manque
        self.quote_note.setStyleSheet('color: #c92a2a;' if on and bad else '')
        self.quote_note.setVisible(on)
        self._say_keep()
        self._alerts()
        return ready

    @held_quote(windows=True)
    def quote_layout(self, exec_dialog: bool = True):
        """La fenêtre de mise en page du devis, sur le devis du dessin (calculé une seule fois, avec avancement ;
        sans devis : un exemple). Numéro, date, référence et client qu'on y règle sont gardés dans le dessin et repris
        en page 2 du BAT. Rend la fenêtre."""
        from ..io import quote_page as QP
        from .progress import Cancelled, run
        from .quote_page_dialog import open_quote_page
        got = self.page2.open_layout(exec_dialog)        # 16/12 : celle de la page qui sera imprimée
        if got is not None:
            return got
        info = self.result_info()                        # le cartouche tel qu'il est à l'écran
        if self._quote_done and self._quote_raw:
            self.quote_data = QP.completed(self._quote_raw, self.doc, info)      # corrigé depuis : suivi
        if not self._quote_done:
            errors: list = []
            self._quote_raw = {}
            try:
                self.quote_data = run(self, tr('Devis'), QP.quote_for, self.doc, info, self.items, errors,
                                      self._quote_raw)
                self._quote_done = True
            except Cancelled:
                self.quote_data = None
            if errors:                                   # devis d'un plugin illisible : dit, la fenêtre s'ouvre
                self.quote_note.setText('\n'.join(errors))
                self.quote_note.setVisible(True)
                self.quote_note.setStyleSheet('color: #c92a2a;')
                self._alerts()
        win = self.parent()
        dlg = open_quote_page(self, self.quote_data, getattr(win, 'settings', None), exec_dialog=exec_dialog,
                              doc=self.doc, info=info)
        if exec_dialog:
            self.quote_kept(dlg)
        return dlg

    @held_quote(windows=True)
    def open_quote(self, exec_dialog: bool = True):
        """Le devis des gravures de ce BAT, par-dessus lui (23/12) : la fenêtre du plugin (`Api.add_quote(window=…)`).
        Refermée, l'aperçu et la page du devis sont refaits. Le dessin reste protégé : seul ce qu'il garde du devis
        change. Rend la fenêtre (None : ouverture abandonnée)."""
        from ..plugins import REGISTRY
        if not REGISTRY.quote_windows:
            return None
        before = copy.deepcopy(self.doc.extra)
        eng = [it for it in proof.engravings(self.doc, self.result_info(), self.items) if it.bbox()]
        dlg = REGISTRY.quote_windows[0](self.parent(), self, eng, exec_dialog)
        if exec_dialog:
            self.quote_changed(self.doc.extra != before)
        return dlg

    def quote_changed(self, doc_changed: bool = False) -> None:
        """Le devis vient d'être réglé : la page du devis, les prix et l'aperçu sont refaits ; `doc_changed` : le dessin
        garde autre chose du devis, il est à enregistrer."""
        self._quote_done = False
        if doc_changed:
            self._doc_modified()
        self.page2.reload()                              # la page 2 a pu y être choisie
        self.check_quote()
        self._later()

    def quote_kept(self, dlg) -> None:
        """La fenêtre du devis fermée : le devis gardé suit ce qui y a été tapé ; le dessin modifié si elle y a
        changé numéro, date, référence ou client."""
        from ..io import quote_page as QP
        if self.quote_data is not None:
            self.quote_data.update({k: v for k, v in QP.doc_fields(self.doc).items() if v.strip()})
        if getattr(dlg, 'doc_changed', False):
            self._doc_modified()
        self.check_quote()

    def _doc_modified(self) -> None:
        """Le dessin est à enregistrer."""
        win = self.parent()
        if win is not None and hasattr(win, 'modified'):
            if self._owned:                              # 19/12 : l'onglet de ce BAT, affiché ou non
                win.bat_modified(self)
            else:
                win.modified = True
            if hasattr(win, '_title'):
                win._title()

    def fit_to_screen(self) -> tuple:
        """Taille de la fenêtre à l'ouverture : celle de la dernière fois si l'écran la contient ; sinon le moins de
        colonnes qui montrent tous les modules, à côté de l'aperçu — sur un écran trop petit, les modules défilent, les
        boutons et l'aperçu restent visibles. Rend (l, h)."""
        from PySide6.QtWidgets import QApplication
        from .fit import SCREEN_MARGIN
        parent = self.parentWidget()
        screen = (parent.screen() if parent is not None else None) or QApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else None
        wide = area.width() - 2 * SCREEN_MARGIN if area is not None else 1280
        room = area.height() - 48 if area is not None else 900                # titre et cadre
        col, least = self.board.column_width(), self.minimumSizeHint()
        bar = self.options_scroll.verticalScrollBar().sizeHint().width()
        m = self.layout().contentsMargins()
        edges = m.left() + m.right() + self.split.handleWidth()
        best = max(self.preview.minimumWidth(), min(680, int(wide * 0.36)))  # la largeur voulue de l'aperçu…
        page, small = best, min(best, 400)               # … cédée aux modules jusqu'à celle-ci
        chrome = self.layout().sizeHint().height() - self.split.sizeHint().height()      # barre, boutons, marges
        left, high = col + bar, room
        for n in range(1, len(self.board.cards) + 1):
            w = n * col + (n - 1) * GAP
            if n > 1 and w + bar + small + edges > wide:
                break
            page = max(small, min(best, wide - w - bar - edges))
            left, high = w + bar, self.board.places(w)[1] + chrome
            if high <= room:
                break
        size, panes = [left + page + edges, high], [left, page]
        self._place = f'{wide}x{room}'                   # une taille gardée par taille d'écran
        kept = {k: self.board.window_state.get(f'{k} {self._place}', []) for k in ('taille', 'volets', 'plein')}
        if len(kept['taille']) == 2:
            size = list(kept['taille'])
        if len(kept['volets']) == 2 and min(kept['volets']) > 0:
            panes = list(kept['volets'])
        size = (max(least.width(), min(size[0], wide)), max(min(420, room), min(size[1], room)))
        self.resize(*size)
        self.split.setSizes(panes)
        if kept['plein'] == [1]:
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
        return size

    def done(self, result: int) -> None:
        """La taille de la fenêtre et la place de l'aperçu gardées avec l'organisation des modules."""
        if self.isVisible():
            g = self.normalGeometry() if self.isMaximized() else self.geometry()
            for k, v in (('taille', [g.width(), g.height()]), ('volets', list(self.split.sizes())),
                         ('plein', [int(self.isMaximized())])):
                self.board.window_state[f'{k} {self._place}'] = v
            self.board.keep()
        self._ended = True
        super().done(result)

    # --- ouverte dans l'onglet de son dessin (19/12, `mainwin.bat`) ---------------------------------------------------
    #: pas détruite d'office une fois finie (`ui.fit.release`) : sa suite peut attendre la fin d'un calcul
    vd_keep = True
    #: ce qui serait perdu avec la fenêtre, en plus de sa saisie ; `dropped()` : elle part avec son onglet
    keeps, dropped = '', None
    _owned = _ended = False                              # ouverte par `open_bat` ; validée ou annulée
    _aside, _place_kept = False, None                    # masquée avec son onglet ; sa place à l'écran
    #: le devis de ce BAT, relevé à son ouverture (`io.quote_hold`) ; None : fenêtre attendue, celui du poste
    quote = None
    quote_said = ''                                      # ce que sa validation a gardé tout seul (`bat_validated`)
    quote_refused = False                                # écrit, mais sans la page du devis, refusée (`bat_refused`)

    def quote_held(self, windows: bool = False):
        """Le temps d'un bloc, les réglages du devis sont ceux de ce BAT."""
        import contextlib
        if self.quote is None:
            return contextlib.nullcontext()
        return self.quote.active(self.parent() if windows else None)

    def _say_keep(self) -> None:
        """« Garder pour les prochains devis (n)… », tant que des réglages changés ici ne sont pas sur le poste."""
        from .. import portable
        from .quote_keep import kept_alone, lines
        n = len(lines(self.quote.changes())) if self.quote is not None else 0
        self.keep_btn.setToolTip(
            tr('Les tarifs changés depuis ce BAT seront gardés sur ce poste à sa validation (F10 › BAT) : les montre, '
               'pour les garder tout de suite ou en écarter') if n and kept_alone(portable.base_settings()) else
            tr('Les tarifs changés depuis ce BAT ne valent que pour lui : les montre, et les garde '
               'sur ce poste si vous le voulez'))
        self.keep_btn.setText(tr('Garder pour les prochains devis ({0})…').format(n))
        self.keep_btn.setVisible(n > 0)

    def keep_quote(self, ask=None) -> bool:
        """Montre les réglages du devis changés depuis ce BAT et écrit sur le poste ceux que l'utilisateur confirme, eux
        seuls. `ask(changements, pourquoi)` → ceux à garder (essais) ; None : refermée. Aucun de coché ne veut dire
        quelque chose que s'ils sont gardés à la validation : ils ne le seront pas. Rend vrai si c'est fait."""
        from .. import portable
        from .quote_keep import ask as window, kept_alone
        alone = kept_alone(portable.base_settings())
        why, done = '', False
        while not done:                                  # refusé (le poste vient de changer…) : la liste revient
            rows = self.quote.changes() if self.quote is not None else []
            got = (ask(rows, why) if ask is not None else window(self, rows, why)) if rows else None
            if got is None or not (got or alone):
                break
            why = self.quote.keep(got) if got else ''
            done = not why
            if done:                                     # décochés : pas gardés non plus à la validation
                self.quote.decline([c for c in rows if c not in got])
        self.check_quote()
        return done

    def own_tab(self, fill_menu, keeps: str = '', dropped=None) -> None:
        """La fenêtre n'arrête plus le reste : elle va et vient avec son onglet. `fill_menu(menu)` : ce que propose
        « Autres onglets », pour y aller même quand elle couvre la barre des onglets."""
        from PySide6.QtWidgets import QMenu
        from ..io.quote_hold import QuoteHold
        self.setModal(False)
        self._owned, self.keeps, self.dropped = True, keeps, dropped
        self.quote, self._ids = QuoteHold(), [getattr(it, 'id', None) for it in self.items]
        self.tabs_btn = QPushButton(tr('Autres onglets'))
        self.tabs_btn.setAutoDefault(False)
        self.tabs_btn.setToolTip(tr('Travailler dans un autre onglet : ce BAT attend dans le sien, saisie intacte'))
        menu = QMenu(self.tabs_btn)
        menu.aboutToShow.connect(lambda: fill_menu(menu))
        self.tabs_btn.setMenu(menu)
        self.buttons.addButton(self.tabs_btn, QDialogButtonBox.ButtonRole.ResetRole)
        self._seen = dataclasses.asdict(self.result_info())

    def unsaved(self) -> bool:
        """Quelque chose a été saisi depuis l'ouverture (ou attend cette fenêtre : `keeps`)."""
        return self._owned and (bool(self.keeps) or dataclasses.asdict(self.result_info()) != self._seen)

    def step_aside(self) -> None:
        """Un autre onglet est affiché : masquée telle quelle."""
        if not self.isVisible():
            return
        self._aside, self._place_kept = True, None if self.isMaximized() else self.pos()
        self.hide()

    def step_in(self) -> bool:
        """Son onglet est affiché : montrée, à la même place. Rend vrai si elle ne l'était pas."""
        if self.isVisible() or self._ended:
            return False
        if self._place_kept is not None:
            self.move(self._place_kept)
        self.show()
        self.come_back()
        return True

    def come_back(self) -> None:
        """Après avoir été masquée : le devis, les préréglages et l'aperçu sont refaits."""
        if not self._aside:
            return
        self._aside = False
        self._quote_done = False
        self._fill_presets(str(self.preset.currentData() or ''))
        self.check_quote()
        self._later()                                    # l'aperçu et le PDF : toujours le même prix

    def drawing_changed(self, here) -> None:
        """Le dessin a changé malgré la fenêtre : sa sélection retrouvée dans `here` (les objets de maintenant),
        l'aperçu refait. Un de ses objets n'y est plus : dit, et rien ne s'écrit — jamais le dessin entier à la place,
        ni la sélection amputée."""
        by_id = {getattr(it, 'id', None): it for it in here}
        lost = [i for i in self._ids if i not in by_id]
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not lost)
        self.print_btn.setEnabled(not lost)
        if self.lost_note is None:
            self.lost_note = QLabel(tr('Des objets de ce BAT ne sont plus dans le dessin : il ne peut pas être écrit. '
                                       'Annulez-le, puis refaites-le sur le dessin d’aujourd’hui.'))
            self.lost_note.setWordWrap(True)
            self.lost_note.setStyleSheet('color: #c92a2a; font-weight: bold;')
            self.layout().insertWidget(self.layout().count() - 1, self.lost_note)
        self.lost_note.setVisible(bool(lost))
        if not lost:
            self.items, self._quote_done = [by_id[i] for i in self._ids], False
            self._later()

    lost_note = None                                     # le message ci-dessus, la première fois

    def accept(self) -> None:
        if self.lost_note is None or self.lost_note.isHidden():
            super().accept()

    def let_go(self) -> None:
        """Fini : plus d'aperçu à calculer."""
        self._timer.stop()
        if getattr(self, '_ppool', None) is not None:
            self._ptimer.stop()
            self._ppool.shutdown(wait=False, cancel_futures=True)

    def closeEvent(self, ev) -> None:                     # noqa: N802 (API Qt)
        if self._owned and not self._ended and not ev.spontaneous():     # VectorDrive se ferme, fenêtre par fenêtre :
            ev.accept()                                  # masquée sans répondre ; s'il reste ouvert, elle revient
            return
        super().closeEvent(ev)

    def _alerts(self) -> None:
        """Ce que signalent les modules masqués ou repliés, sous l'aperçu : un taraudage hors du brut, un devis absent,
        un carnet qui ne répond pas ne passent jamais inaperçus."""
        if not hasattr(self, 'alerts'):                  # (la fenêtre se construit)
            return
        out = [f'{self.board.cards[k].title} : {note.text()}' for k, note in (
            ('cartouche', self.cell_note), ('dos', self.back_note), ('iso', self.iso_note),
            ('devis', self.quote_note), ('client', self.client_note))
            if k in self.board.hidden | self.board.folded and note.text() and not note.isHidden()
            and (k != 'devis' or note.styleSheet())]     # (en rouge : « un devis est réglé » n'alerte pas)
        self.alerts.setText('\n'.join(out))
        self.alerts.setVisible(bool(out))

    def _preview_size(self) -> tuple:
        """La taille de la page peinte : la place de l'aperçu ; avant que la fenêtre soit montrée, celle d'office."""
        return (self.preview.width(), self.preview.height()) if self.preview.isVisible() else (PREVIEW_W, PREVIEW_H)

    def _show_page(self, page) -> None:
        """La page `page` (primitives, largeur, hauteur) peinte dans l'aperçu."""
        self._page = page
        self.preview.setPixmap(paint_page(*page, *self._preview_size()))

    def _preview_resized(self) -> None:
        if self._page is not None and self.preview.isVisible():
            self.preview.setPixmap(paint_page(*self._page, *self._preview_size()))      # (pas recalculée)

    def _pick_title_color(self, index: int) -> None:
        """« Autre couleur… » : couleur choisie, ajoutée à la liste."""
        if self.title_color.itemData(index) != '?':
            return
        from PySide6.QtWidgets import QColorDialog
        prev = self.info.title_color or '#1f4e9c'
        c = QColorDialog.getColor(QColor(prev), self, tr('Couleur du cartouche'))
        value = c.name() if c.isValid() else (self.info.title_color or '')
        k = self.title_color.findData(value)
        if k < 0:
            k = self.title_color.count() - 1
            self.title_color.insertItem(k, value, value)
        self.title_color.setCurrentIndex(k)

    def _pick_watermark_color(self, index: int) -> None:
        """« Autre couleur… » du filigrane : couleur choisie, ajoutée à la liste."""
        if self.watermark_color.itemData(index) != '?':
            return
        from PySide6.QtWidgets import QColorDialog
        prev = getattr(self.info, 'watermark_color', '') or '#1f4e9c'
        c = QColorDialog.getColor(QColor(prev), self, tr('Couleur du filigrane'))
        value = c.name() if c.isValid() else (getattr(self.info, 'watermark_color', '') or '')
        k = self.watermark_color.findData(value)
        if k < 0:
            k = self.watermark_color.count() - 1
            self.watermark_color.insertItem(k, value, value)
        self.watermark_color.setCurrentIndex(k)

    # --- préréglages de l'utilisateur -------------------------------------------------------------------
    def _presets(self) -> dict:
        import json
        s = getattr(self.parent(), 'settings', None)
        if s is None:
            return dict(self._mem_presets)
        try:
            d = json.loads(str(s.value(self.PRESETS_KEY, '') or '{}'))
            return d if isinstance(d, dict) else {}
        except (ValueError, TypeError):
            return {}

    def _store_presets(self, presets: dict) -> None:
        import json
        s = getattr(self.parent(), 'settings', None)
        if s is None:
            self._mem_presets = dict(presets)
        else:
            s.setValue(self.PRESETS_KEY, json.dumps(presets, ensure_ascii=False))

    def _fill_presets(self, select: str = '') -> None:
        self.preset.blockSignals(True)
        self.preset.clear()
        self.preset.addItem(tr('— choisir —'), '')
        for name in sorted(self._presets(), key=str.lower):
            self.preset.addItem(name, name)
        self.preset.setCurrentIndex(max(0, self.preset.findData(select)) if select else 0)
        self.preset.blockSignals(False)
        self.preset_del.setEnabled(bool(self.preset.currentData()))

    def _preset_chosen(self, index: int) -> None:
        name = self.preset.itemData(index)
        self.preset_del.setEnabled(bool(name))
        if name:
            self.load_layout(self._presets().get(name) or {})

    def save_preset(self, name: str | None = None) -> str:
        """Les réglages du moment gardés sous `name` (demandé s'il n'est pas donné). Rend le nom, '' si abandonné."""
        if name is None:
            name, ok = QInputDialog.getText(self, tr('Préréglage du BAT'), tr('Nom du préréglage :'),
                                            text=str(self.preset.currentData() or ''))
            if not ok:
                return ''
        name = str(name).strip()
        if not name:
            return ''
        presets = self._presets()
        presets[name] = proof.preset_of(self.result_info())
        self._store_presets(presets)
        self._fill_presets(name)
        return name

    def remove_preset(self) -> None:
        name = self.preset.currentData()
        if not name:
            return
        presets = self._presets()
        presets.pop(name, None)
        self._store_presets(presets)
        self._fill_presets()

    def load_layout(self, values: dict) -> None:
        """Les réglages `values` (ceux d'un préréglage) posés dans la fenêtre ; ce qu'ils ne nomment pas reste."""
        import pathlib

        def pick(box, v, label=None):
            k = box.findData(v)
            if k < 0 and v not in (None, ''):            # couleur ou logo hors de la liste : ajouté avant « Autre… »
                k = max(0, box.count() - 1)
                box.insertItem(k, label or str(v), v)
            box.setCurrentIndex(max(0, k))
        for key, box in (('page', self.page), ('orientation', self.orient), ('scale_mode', self.mode),
                         ('fill_mode', self.fill_mode), ('title_color', self.title_color),
                         ('watermark_color', self.watermark_color), ('watermark_kind', self.watermark_kind),
                         ('watermark_layout', self.watermark_layout), ('cell_text', self.cell_text),
                         ('cell_unit', self.cell_unit)):
            if key in values:
                pick(box, values[key] or '')
        for key, box in (('logo', self.logo), ('watermark_logo', self.watermark_logo)):
            if key in values:
                v = self.stored_logo(str(values[key] or ''))             # (l'original disparu : sa copie gardée)
                pick(box, v, pathlib.Path(v).name)
        for key, spin in (('scale', self.scale), ('enlarge_below', self.enlarge_below), ('margin', self.margin),
                          ('decimals', self.decimals), ('image_dpi', self.image_dpi),
                          ('cell_size', self.cell_size),
                          ('watermark_size', self.watermark_size), ('watermark_angle', self.watermark_angle),
                          ('watermark_gap', self.watermark_gap), ('watermark_strength', self.watermark_strength)):
            if key in values:
                try:
                    spin.setValue(type(spin.value())(values[key]))
                except (TypeError, ValueError):
                    pass
        boxes = dict(self.checks, enlarge=self.enlarge, keep_zeros=self.keep_zeros, theme_all=self.theme_all,
                     watermark=self.watermark, as_image=self.as_image)
        for key, c in boxes.items():
            if key in values:
                c.setChecked(values[key] in (True, 'true', 1))
        if 'company' in values:
            self.edits['company'].setText(str(values['company'] or ''))
        if 'watermark_text' in values:
            self.watermark_text.setText(str(values['watermark_text'] or ''))
        self._later()

    # --- carnet de clients --------------------------------------------------------------------------------
    def _clients_dir(self):
        from ..io import clients as CL
        return CL.folder(getattr(self.parent(), 'settings', None))

    def _fill_clients(self, select: str = '') -> None:
        from ..io import clients as CL
        from ..core import netguard
        self._clients, self._book_why = CL.look(self._clients_dir())       # muet ou illisible : dit, sans gel (15/12)
        spare = 0
        if self._book_why:
            self._client_said(tr('Carnet de clients : {0}').format(self._book_why))
            spare = netguard.probe(CL.rescue, self._clients_dir(), 0)
        self.client_rescue.setText(tr('Reprendre la copie de secours ({0} client(s))…').format(spare))
        self.client_rescue.setVisible(bool(spare))
        if select and CL.fold(select) not in {CL.fold(c['nom']) for c in CL.search(
                self._clients, self.client_search.text(), self.client_stars.isChecked())}:
            self.client_search.forget()                  # le client à montrer, hors de la recherche
            self.client_stars.blockSignals(True)
            self.client_stars.setChecked(False)
            self.client_stars.blockSignals(False)
        self._show_clients(select)

    def _show_clients(self, select: str = '') -> None:
        """Les clients du carnet qui répondent à la recherche, les favoris en tête ; choisi : `select`, sinon celui du
        cartouche."""
        from ..io import clients as CL
        asked, stars = self.client_search.text(), self.client_stars.isChecked()
        found = CL.search(self._clients, asked, stars)
        if self._book_why:
            first = tr('— carnet : {0} —').format(self._book_why)
        elif not self._clients:
            first = tr('— carnet vide : « Garder ce client » —')
        elif not found:
            first = tr('— aucun favori : cliquer l’étoile d’un client —') if stars and not asked.strip() else \
                tr('— aucun client trouvé —')
        else:
            first = tr('— choisir un client —')
        self.client_book.blockSignals(True)
        self.client_book.fill(found, first)
        self.client_book.blockSignals(False)
        self._client_typed(select or self.edits['client'].text())

    def _client_typed(self, name: str) -> None:
        """Le client de ce nom choisi dans la liste, s'il y est montré : « Retirer » vise toujours celui qu'on voit."""
        self.client_book.blockSignals(True)
        self.client_book.setCurrentIndex(max(0, self.client_book.row_of(name)))
        self.client_book.blockSignals(False)
        self.client_del.setEnabled(bool(self.client_book.currentData()))

    def _client_said(self, text: str) -> None:
        self.client_note.setText(text)
        self.client_note.setVisible(bool(text))
        self._alerts()

    def _book_write(self, fn, *args, then=None) -> bool | None:
        """Le carnet écrit par `fn(dossier, *args)`, dans sa file. Rend vrai : écrit ; faux : refusé (dit, rien n'est
        écrit) ; None : en cours — la fenêtre le dit, puis `then(ce que rend fn)`."""
        from ..io import clients as CL
        from .client_book import follow
        if self._book_why:                               # muet ou illisible à l'instant : relu, sinon rien d'écrit
            self._fill_clients()
            if self._book_why:
                return False
        return follow(CL.enqueue(fn, self._clients_dir(), *args), self, self._client_said, then)

    def restore_book(self, ask=None) -> None:
        """Un carnet abîmé remplacé par sa copie de secours, après confirmation (`ask(question)` → vrai : essais)."""
        from PySide6.QtWidgets import QMessageBox
        from ..io import clients as CL
        from .client_book import follow
        q = tr('Le carnet de clients est illisible. Remettre à sa place la copie de secours du dernier carnet bon ? Le '
               'fichier abîmé est gardé à côté ; ce qui a été changé depuis cette copie est à refaire.')
        if ask(q) if ask is not None else QMessageBox.question(
                self, tr('Carnet de clients'), q) == QMessageBox.StandardButton.Yes:
            follow(CL.enqueue(CL.restore, self._clients_dir()), self, self._client_said,
                   lambda _n: self._fill_clients())

    def star_client(self, name: str, on: bool) -> bool:
        """Le client `name` favori ou non, gardé dans le carnet (donc pour tous les postes d'un carnet partagé). Rend
        vrai une fois écrit."""
        from ..io import clients as CL

        def then(found):
            if not found:
                self._client_said(tr('Carnet de clients : {0}').format(tr('ce client n’y est plus')))
            for c in self._clients if found else ():
                if CL._key(c) == CL._key(name):
                    c.pop('favori', None)
                    if on:
                        c['favori'] = True
            self._show_clients()
        return bool(self._book_write(CL.set_favorite, name, on, then=then))

    def _client_chosen(self, index: int) -> None:
        """Le client choisi : son nom dans le cartouche, son logo à droite de l'en-tête."""
        from ..io import clients as CL
        name = self.client_book.itemData(index)
        self.client_del.setEnabled(bool(name))
        from ..core import netguard                      # carnet sur un partage : sans gel (15/12)
        c = netguard.probe(lambda w: CL.find(w, name), self._clients_dir(), None) if name else None
        if c is None:
            return
        self.edits['client'].setText(str(c['nom']))
        self.set_logo(self.logo2, netguard.probe(lambda w: CL.logo_path(w, c), self._clients_dir(), ''))
        if isinstance(c.get('dos'), dict):               # son dos de gravure gardé (les dimensions du fichier priment)
            self.load_back(self._with_own_brut(c['dos']))
            self._back_from_client = True
        elif self._back_from_client:                     # sans dos : celui du client choisi juste avant ne reste
            self.load_back(self._with_own_brut(dict(proof.BACK_NONE, w=0.0, h=0.0, ep=0.0, rayon=0.0)))     # pas ; un
            #                                              dos saisi ou venu du dessin, lui, reste
            self._back_from_client = False
        self._later()

    def save_client(self) -> str:
        """Le client du cartouche et le second logo gardés dans le carnet (le logo y est copié). Rend son nom."""
        from ..io import clients as CL
        name = self.edits['client'].text().strip()
        if not name:
            self.scale_info.setText(tr('Carnet de clients : écrire d\'abord le nom du client dans le cartouche'))
            return ''
        logo = self.logo2.currentData()
        back = self.back_values()
        more: dict = {'dos': back}                       # représenté : ce dos-là est gardé pour le client
        if not back['on']:                               # décoché : seule la case change, le dos gardé reste
            more['dos'] = lambda kept: dict(kept, on=False) if isinstance(kept, dict) else None
        ref = self.edits['reference'].text().strip()     # la recherche du carnet retrouve le client par ses références
        if ref:
            more['references'] = [ref]
        src = '' if logo in (None, '?') else str(logo)

        def keep(where):
            c = CL.add(where, name, src, **more)
            return str(c['nom']), CL.logo_path(where, c)

        def then(got):
            self._fill_clients(got[0])
            if got[1] and (self.logo2.currentData() or '') == (logo or ''):
                self.set_logo(self.logo2, got[1])        # le BAT emploie désormais la copie du carnet
        return '' if self._book_write(keep, then=then) is False else name

    # --- textes du cartouche, vue isométrique (demande du 20/12) ----------------------------------------------------
    def _cell_rows(self, f, info) -> None:
        """Comment un texte trop long tient dans sa case du cartouche ; ce qui est coupé se dit dessous."""
        self.cell_text = self._combo([('ajuster', tr('Ajuster à la case')), ('lignes', tr('Retour à la ligne')),
                                      ('taille', tr('Taille de police'))], info.cell_text)
        self.cell_text.setToolTip(tr('Un texte trop long ne sort jamais de sa case. Ajuster : il rapetisse (sur deux '
                                     'lignes s’il devenait trop petit). Retour à la ligne : il garde sa taille et la '
                                     'case s’allonge. Taille de police : fixe, ce qui dépasse est coupé, et c’est dit'))
        self.cell_size = QDoubleSpinBox()
        self.cell_size.setRange(0.5, 40.0)
        self.cell_size.setDecimals(1)
        self.cell_size.setSingleStep(0.1)
        self.cell_size.setToolTip(tr('Hauteur des capitales en mm ({0} à {1}), ou corps de la police en points').format(
            *(f'{v:g}' for v in proof_cells.FIXED)))
        try:
            self.cell_size.setValue(float(info.cell_size))
        except (TypeError, ValueError):
            self.cell_size.setValue(proof_cells.SIZE)
        self.cell_size.valueChanged.connect(self._later)
        self.cell_unit = QComboBox()
        for u in ('mm', 'pt'):
            self.cell_unit.addItem(u, u)
        self.cell_unit.setCurrentIndex(max(0, self.cell_unit.findData(info.cell_unit)))
        self.cell_unit.currentIndexChanged.connect(lambda _k: self._cell_unit_changed())
        row = QHBoxLayout()
        row.addWidget(self.cell_text, 1)
        row.addWidget(self.cell_size)
        row.addWidget(self.cell_unit)
        f.addRow(tr('Textes longs'), row)
        self.cell_note = QLabel()
        self.cell_note.setWordWrap(True)
        self.cell_note.setStyleSheet('color: #b22222')
        self.cell_note.hide()
        f.addRow(self.cell_note)

    def _cell_unit_changed(self) -> None:
        """mm ↔ pt : la même taille dans l'autre unité."""
        pt = proof_cells.points_to_mm(1.0, proof.FONT)
        v = self.cell_size.value()
        self.cell_size.setValue(v / pt if self.cell_unit.currentData() == 'pt' else v * pt)
        self._later()

    def _say_cut(self, note: str) -> None:
        self.cell_note.setText(note)
        self.cell_note.setVisible(bool(note))
        self._alerts()

    def _iso_group(self, info) -> QWidget:
        """« Montrer la pièce en volume » (décochée d'office) : épaisseur totale, profondeur de gravure, relief ou
        creux, le brut (22/12 : ses coins, ou un contour du dessin), une vue par gravure ; gardés avec le BAT, dans le
        dessin."""
        box = QWidget()                                  # une case, et ses réglages dessous quand elle est cochée
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        g = self.iso_box = QCheckBox(tr('Montrer la pièce en volume'))
        lay.addWidget(g)
        g.setToolTip(tr('La pièce en perspective isométrique, sa gravure en relief ou en creux ; sans échelle : les '
                        'deux cotes données ici sont écrites dessous'))
        fields = QWidget()                               # repliés tant que la case est décochée : la fenêtre tient
        f = QFormLayout(fields)                          # sur l'écran sans défiler
        f.setContentsMargins(18, 0, 0, 0)
        lay.addWidget(fields)
        v = proof_iso.read(info)
        self.iso_ep, self.iso_prof = QDoubleSpinBox(), QDoubleSpinBox()
        for s, val in ((self.iso_ep, v.get('ep') or proof.part_thickness(self.doc)),
                       (self.iso_prof, v.get('prof', 0.0))):
            s.setRange(0.0, 10000.0)
            s.setDecimals(2)
            s.setSuffix(' mm')
            s.setValue(float(val))
            s.valueChanged.connect(self._later)
        f.addRow(tr('Épaisseur totale'), self.iso_ep)
        f.addRow(tr('Profondeur de gravure'), self.iso_prof)
        self.iso_sens = self._combo([('relief', tr('En relief, évidée autour')), ('creux', tr('En creux'))],
                                    v.get('sens', 'relief'))
        f.addRow(tr('Gravure'), self.iso_sens)
        self.iso_mirror = QCheckBox(tr('Miroir (frappe)'))       # outil de frappe : à l'envers de l'empreinte (22/12)
        self.iso_mirror.setChecked(proof_iso.mirror_first(v))
        self.iso_mirror.setToolTip(tr('La gravure d’un outil de frappe est à l’envers de l’empreinte : cette vue seule est '
                                      'retournée, le logo 1:1 et le dos ne changent pas. Un dessin déjà en miroir n’est '
                                      'reconnu que par ses textes ; s’ils sont vectorisés, décocher'))
        self.iso_mirror.toggled.connect(self._later)
        f.addRow(self.iso_mirror)
        #: les bruts choisis dans le dessin (`proof_iso.outlines`) ; [] : celui de l'ensemble, du dos, ou la plaque
        self.iso_refs = [list(r) for r in v.get('contours') or []]
        self.iso_brut = QPushButton()
        self.iso_brut.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.iso_brut.setToolTip(tr('Le contour de la pièce : d’office le brut de l’ensemble, celui du dos ou la plaque ; '
                                    'ou un contour fermé du dessin, qui n’est alors pas gravé'))
        menu = QMenu(self.iso_brut)
        menu.aboutToShow.connect(lambda: self.fill_brut_menu(menu))
        self.iso_brut.setMenu(menu)
        self.iso_pick = QToolButton()
        self.iso_pick.setText(tr('Choisir sur l’aperçu'))
        self.iso_pick.setCheckable(True)
        self.iso_pick.setToolTip(tr('Cliquer un contour du dessin sur la page : il devient le brut de la pièce ; un second '
                                    'clic l’enlève'))
        self.iso_pick.toggled.connect(self._pick_mode)
        row = QHBoxLayout()
        row.addWidget(self.iso_brut, 1)
        row.addWidget(self.iso_pick)
        f.addRow(tr('Brut'), row)
        self.iso_r = QDoubleSpinBox()
        self.iso_r.setRange(0.0, 10000.0)
        self.iso_r.setDecimals(2)
        self.iso_r.setSuffix(' mm')
        self.iso_r.setToolTip(tr('0 : ceux du dos ou de la plaque'))
        self.iso_r.setValue(float(v.get('rayon', 0.0)))
        self.iso_r.valueChanged.connect(self._later)
        f.addRow(tr('Rayon des coins'), self.iso_r)
        self.iso_each = QCheckBox(tr('Une vue par gravure (groupe)'))
        self.iso_each.setChecked(not v.get('seule'))
        self.iso_each.setToolTip(tr('Décoché : toute la page dans une seule pièce'))
        self.iso_each.toggled.connect(self._later)
        f.addRow(self.iso_each)
        self._say_brut()
        self.iso_note = QLabel()
        self.iso_note.setWordWrap(True)
        self.iso_note.setStyleSheet('color: #b22222')
        self.iso_note.hide()
        f.addRow(self.iso_note)
        g.setChecked(bool(v.get('on')))
        fields.setVisible(g.isChecked())
        g.toggled.connect(lambda on: (fields.setVisible(on), on or self.iso_pick.setChecked(False)))
        g.toggled.connect(self._later)
        return box

    def _say_brut(self) -> None:
        """Le bouton du brut dit ce qui est choisi ; ses coins ne se règlent que s'il n'est pas un contour."""
        fmt, refs = proof.number_format(proof.ProofInfo()), self.iso_refs
        said = tr('D’office')
        if len(refs) > 1:
            said = tr('{0} contours du dessin').format(len(refs))
        elif refs:
            said = tr('Contour de {0} × {1} mm').format(fmt(refs[0][4] - refs[0][2]), fmt(refs[0][5] - refs[0][3]))
        self.iso_brut.setText(said)
        self.iso_r.setEnabled(not refs)

    def fill_brut_menu(self, menu) -> None:
        """« D'office », puis les plus grands contours fermés du dessin qui en entourent un autre, à cocher."""
        from ..cam.fixture import shown
        menu.clear()
        act = menu.addAction(tr('D’office'))
        act.setCheckable(True)
        act.setChecked(not self.iso_refs)
        act.triggered.connect(lambda _=False: self.set_bruts([]))
        menu.addSeparator()
        fmt = proof.number_format(proof.ProofInfo())
        for ref in proof_iso.around(shown(self.doc, self.items)[0], self.BRUTS_MAX):
            act = menu.addAction(tr('Contour de {0} × {1} mm').format(fmt(ref[4] - ref[2]), fmt(ref[5] - ref[3])))
            act.setCheckable(True)
            act.setChecked(any(proof_iso.same_box(ref[2:], r[2:]) for r in self.iso_refs))
            act.triggered.connect(lambda _=False, r=ref: self.toggle_brut(r))

    BRUTS_MAX = 20                                       # contours proposés au menu (les autres : sur l'aperçu)

    def set_bruts(self, refs: list) -> None:
        self.iso_refs = [list(r) for r in refs]
        self._say_brut()
        self._later()

    def toggle_brut(self, ref: list) -> None:
        """Le contour `ref` choisi comme brut, ou rendu à la gravure s'il l'était."""
        left = [r for r in self.iso_refs if not proof_iso.same_box(ref[2:], r[2:])]
        self.set_bruts(left if len(left) < len(self.iso_refs) else left + [ref])

    def _pick_mode(self, on: bool) -> None:
        self.preview.pick = self._picked if on else None
        self.preview.setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor)

    def _picked(self, x: float, y: float) -> None:
        """L'aperçu cliqué en (`x`, `y`) : le contour montré là devient un brut (`toggle_brut`)."""
        if self._page is None:
            return
        _prims, PW, PH = self._page
        w, h = self._preview_size()
        k = min((w - 16) / PW, (h - 16) / PH)            # (comme `paint_page`)
        X, Y = (x - (w - PW * k) / 2) / k, ((h + PH * k) / 2 - y) / k
        ref = proof.outline_at(self.doc, self.result_info(), self.items, X, Y, near=4.0 / k)
        if ref is not None:
            self.toggle_brut(ref)

    # --- dos de la gravure (demande du 27/11) ---------------------------------------------------------------------
    def _back_group(self, info) -> QGroupBox:
        """« Représenter le dos de la gravure » (case du groupe) : le brut — celui de l'ensemble s'il n'y en a qu'un,
        jamais la plaque du dessin (22/12) ; ses dimensions sont gardées dans le fichier —, ses taraudages
        et leurs positions ; décoché, le BAT reste celui d'avant. Les signaux sont branchés
        une fois les valeurs posées (le minuteur de l'aperçu n'existe pas encore)."""
        g = self.back_box = QGroupBox(tr('Représenter le dos de la gravure'))
        g.setCheckable(True)
        g.setChecked(False)
        g.setToolTip(tr('Une vue « Dos » à côté de la face : le brut couleur laiton vu de dos (la gauche passe à '
                        'droite), ses taraudages et leurs cotes en noir — seulement ce qui est renseigné ici'))
        f = QFormLayout(g)

        def spin(lo=0.0):
            s = QDoubleSpinBox()
            s.setRange(lo, 10000.0)
            s.setDecimals(2)
            s.setSuffix(' mm')
            s.setMinimumWidth(84)                        # (deux par ligne : le module tient dans une colonne)
            return s

        def pair(a, b, sep):
            row = QHBoxLayout()
            for k, w in enumerate((a, b)):
                if sep[k]:
                    row.addWidget(QLabel(sep[k]))
                row.addWidget(w, 1)
            return row
        self.back_w, self.back_h, self.back_ep, self.back_r = spin(), spin(), spin(), spin()
        for s in (self.back_w, self.back_h):
            s.setToolTip(tr('Les dimensions de la pièce, gardées dans ce fichier ; la plaque du dessin n’y change rien'))
        f.addRow(tr('Brut (largeur × hauteur)'), pair(self.back_w, self.back_h, ('', '×')))
        self.back_r.setToolTip(tr('0 : coins droits'))
        f.addRow(tr('Rayon des coins'), self.back_r)
        self.back_ep.setToolTip(tr('0 : pas écrite'))
        f.addRow(tr('Épaisseur'), self.back_ep)
        self.back_holes = QComboBox()
        for v, t in (('', tr('Aucun')), ('1', tr('Un au milieu')), ('2h', tr('Deux sur l’axe horizontal')),
                     ('2v', tr('Deux sur l’axe vertical')), ('4', tr('Quatre aux coins'))):
            self.back_holes.addItem(t, v)
        f.addRow(tr('Taraudages'), self.back_holes)
        self.back_thread = QComboBox()
        self.back_thread.setEditable(True)
        self.back_thread.addItems(['', 'M2', 'M2,5', 'M3', 'M4', 'M5', 'M6', 'M8'])
        self.back_thread.setToolTip(tr('M3, M4… (pas fin : M8x1) ; vide : chaque trou marqué d’une croix'))
        f.addRow(tr('Filetage'), self.back_thread)
        self.back_pos = QComboBox()
        self.back_pos.addItem(tr('Entraxes'), 'entraxe')
        self.back_pos.addItem(tr('Distances aux bords'), 'bords')
        f.addRow(tr('Positions'), self.back_pos)
        self.back_x, self.back_y = spin(), spin()
        self.back_x.setToolTip(tr('Entre les deux trous d’une rangée, ou d’un bord (gauche, droit) aux trous'))
        self.back_y.setToolTip(tr('Entre les deux trous d’une colonne, ou d’un bord (haut, bas) aux trous'))
        f.addRow(tr('Cotes des trous'), pair(self.back_x, self.back_y, ('X', 'Y')))
        self.back_dx, self.back_dy = spin(-10000.0), spin(-10000.0)
        for s in (self.back_dx, self.back_dy):
            s.setToolTip(tr('Le centre des trous décalé du milieu du brut, vu de face : vu de dos, il passe de '
                            'l’autre côté'))
        f.addRow(tr('Décalage (vu de face)'), pair(self.back_dx, self.back_dy, ('X', 'Y')))
        self.back_note = QLabel()                        # ce qui manque ou ne tient pas (`proof.back_warnings`)
        self.back_note.setWordWrap(True)
        self.back_note.setStyleSheet('color: #b22222')
        self.back_note.hide()
        f.addRow(self.back_note)
        values = dict(proof.back_defaults(self.doc))
        values.update(info.back if isinstance(getattr(info, 'back', None), dict) else {})
        #: le dos affiché vient-il du client choisi juste avant ? (levé à toute saisie ; jamais pour celui du dessin)
        self._back_from_client = False
        self._back_loading = False
        self.load_back(values, later=False)
        #: les dimensions du brut données par le fichier, le dessin ou la main : un client du carnet ne les change pas
        self._brut_own = {k for k, s in self._brut_spins() if s.value() > 0}
        for k, s in self._brut_spins():
            s.valueChanged.connect(lambda v, k=k: self._brut_edited(k, v))
        for s in (self.back_x, self.back_y, self.back_dx, self.back_dy):
            s.valueChanged.connect(self._back_edited)
        for c in (self.back_holes, self.back_pos):
            c.currentIndexChanged.connect(self._back_edited)
        self.back_thread.currentTextChanged.connect(self._back_edited)
        g.toggled.connect(self._back_edited)
        return g

    def _back_edited(self, *_a) -> None:
        """Un champ du dos a changé : à la main (hors `load_back`), le dos n'est plus celui du client choisi."""
        if not self._back_loading:
            self._back_from_client = False
        self._later()

    def _brut_spins(self) -> tuple:
        return ('w', self.back_w), ('h', self.back_h), ('ep', self.back_ep), ('rayon', self.back_r)

    def _brut_edited(self, key: str, value: float) -> None:
        """Une dimension du brut tapée est celle de ce fichier ; remise à zéro : plus à personne."""
        if not self._back_loading:
            (self._brut_own.add if value > 0 else self._brut_own.discard)(key)
        self._back_edited()

    def _with_own_brut(self, values: dict) -> dict:
        """`values` (le dos d'un client du carnet) sans les dimensions que ce fichier a déjà : elles priment, le carnet
        donne les taraudages, leurs positions, et ce qui manque."""
        own = self._brut_own | ({'w', 'h'} if self._brut_own & {'w', 'h'} else set())
        return {k: v for k, v in values.items() if k not in own}

    def load_back(self, values: dict, later: bool = True) -> None:
        """Les réglages du dos `values` (ceux d'un client du carnet, du dessin, ou d'office) posés dans le groupe ;
        ce qu'ils ne nomment pas reste."""
        v = values if isinstance(values, dict) else {}
        self._back_loading = True                        # (pas une saisie : `_back_edited`)
        try:
            for key, s in (('w', self.back_w), ('h', self.back_h), ('ep', self.back_ep), ('rayon', self.back_r),
                           ('x', self.back_x), ('y', self.back_y), ('dx', self.back_dx), ('dy', self.back_dy)):
                if key in v:
                    try:
                        s.setValue(float(v[key] or 0))
                    except (TypeError, ValueError):
                        pass
            for key, box in (('trous', self.back_holes), ('pos', self.back_pos)):
                if key in v:
                    box.setCurrentIndex(max(0, box.findData(str(v[key] or ''))))
            if 'filetage' in v:
                self.back_thread.setCurrentText(str(v['filetage'] or ''))
            if 'on' in v:
                self.back_box.setChecked(v['on'] in (True, 'true', 1))
        finally:
            self._back_loading = False
        if later:
            self._later()

    def back_values(self) -> dict:
        """Les réglages du dos de la fenêtre (`ProofInfo.back`, la clé `dos` du carnet de clients)."""
        return {'on': self.back_box.isChecked(), 'w': self.back_w.value(), 'h': self.back_h.value(),
                'ep': self.back_ep.value(), 'trous': self.back_holes.currentData() or '',
                'filetage': self.back_thread.currentText().strip(), 'pos': self.back_pos.currentData() or 'entraxe',
                'x': self.back_x.value(), 'y': self.back_y.value(), 'dx': self.back_dx.value(),
                'dy': self.back_dy.value(), 'rayon': self.back_r.value()}

    def ask_remove_client(self, ask=None) -> None:
        """« Retirer » : le client choisi dans la liste, nommé, après confirmation (`ask(question)` → vrai : essais)."""
        from PySide6.QtWidgets import QMessageBox
        name = self.client_book.currentData()
        if not name:
            return
        q = tr('Retirer « {0} » du carnet de clients, avec son logo et ses données ?').format(name)
        if ask(q) if ask is not None else QMessageBox.question(
                self, tr('Carnet de clients'), q) == QMessageBox.StandardButton.Yes:
            self.remove_client()

    def remove_client(self) -> None:
        """Le client choisi dans la liste, retiré du carnet (sans question)."""
        from ..io import clients as CL
        name = self.client_book.currentData()
        if name:
            self._book_write(CL.remove, name, then=lambda _ok: self._fill_clients())

    def _recent_logos(self) -> list:
        s = getattr(self.parent(), 'settings', None)
        v = s.value(self.LOGOS_KEY, []) if s is not None else []
        if isinstance(v, str):
            v = [v] if v else []
        return [str(x) for x in (v or [])]

    def _logo_copies(self) -> dict:
        """{logo d'origine (chemin normalisé) : nom de sa copie dans « Logos BAT »}, pour les derniers employés."""
        import json
        s = getattr(self.parent(), 'settings', None)
        try:
            d = json.loads(str(s.value(self.COPIES_KEY, '') or '{}')) if s is not None else {}
        except ValueError:
            d = {}
        return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}

    def stored_logo(self, path: str) -> str:
        """Le fichier à employer pour le logo `path` : lui-même tant qu'il est là, sur un disque du poste ; disparu
        (déplacé, renommé), ou sur un partage (pas lu : hors d'atteinte, il figerait la fenêtre) : sa copie de
        « Logos BAT », si elle existe."""
        import os
        from .symbols import is_remote, logo_library
        if not path or path == '?' or (not is_remote(path) and os.path.isfile(path)):
            return path
        name = self._logo_copies().get(os.path.normcase(path))
        kept = logo_library() / name if name else None
        return str(kept) if kept is not None and kept.is_file() else path

    def logo_choices(self, current: str = '') -> list:
        """Les logos proposés : celui en cours, les derniers employés (un original disparu remplacé par sa copie),
        puis les autres logos gardés dans « Logos BAT » — jamais l'original et sa copie à la fois."""
        import os
        from .symbols import logo_exts, logo_library
        paths = self._recent_logos()
        if current and current not in paths:
            paths.insert(0, current)
        copies = self._logo_copies()
        out, seen, same = [], set(), set()
        for p in paths:
            same.add(str(copies.get(os.path.normcase(p), '')).lower())      # sa copie : pas proposée en plus
            p = self.stored_logo(p)
            if os.path.normcase(p) not in seen:
                seen.add(os.path.normcase(p))
                out.append(p)
        exts = logo_exts()
        try:
            kept = sorted((f for f in logo_library().iterdir() if f.suffix.lower() in exts and f.is_file()),
                          key=lambda f: f.name.lower())
        except OSError:                                  # pas encore de logo gardé
            kept = []
        return out + [str(f) for f in kept if os.path.normcase(str(f)) not in seen and f.name.lower() not in same]

    def _logo_combo(self, current: str) -> QComboBox:
        import pathlib
        current = self.stored_logo(current)
        c = self._combo([('', tr('Aucun'))] + [(p, pathlib.Path(p).name) for p in self.logo_choices(current)]
                        + [('?', tr('Choisir un fichier…'))], current or '')
        for k in range(1, c.count() - 1):                # (deux logos de même nom : la bulle dit lequel)
            c.setItemData(k, c.itemData(k), Qt.ItemDataRole.ToolTipRole)
        c.activated.connect(lambda index, box=c: self._pick_logo(box, index))
        return c

    def _pick_logo(self, box: QComboBox, index: int) -> None:
        """« Choisir un fichier… » : image ou dessin, ajouté à la liste."""
        if box.itemData(index) != '?':
            return
        path, _ = QFileDialog.getOpenFileName(self, tr('Logo'), '',
                                              tr('Images et dessins') + f' ({proof.logo_filter()})')
        from ..io import heif
        why = heif.problem(path) if path else ''
        if why:                                          # HEIC sans décodeur : dit quoi installer, logo non pris
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, tr('Logo'), why)
            path = ''
        self.set_logo(box, path)

    def set_logo(self, box: QComboBox, path: str) -> None:
        import pathlib
        k = box.findData(path) if path else 0
        if k < 0:
            k = box.count() - 1
            box.insertItem(k, pathlib.Path(path).name, path)
        box.setCurrentIndex(max(0, k))

    def remember_logos(self) -> list:
        """Les logos employés reviennent dans les listes des prochains BAT, et chacun est copié une fois dans
        « Logos BAT » de la bibliothèque interne : il reste disponible même si l'original bouge. Rend les erreurs de
        copie (jamais levées : le BAT se fait) ; `logos_copied` : le nombre de copies faites cette fois ;
        `logos_pending` : les logos d'un partage, pas copiés ici (lecture lente, ou hors d'atteinte : la fenêtre
        gèlerait) mais par un fil de calcul (`MainWindow._keep_logos_later`, round 1164)."""
        from .symbols import is_remote, logo_library
        self.logos_copied, self.logos_pending = 0, []
        s = getattr(self.parent(), 'settings', None)
        if s is None:
            return []
        used = [v for v in (self.info.logo, self.info.logo2, getattr(self.info, 'watermark_logo', '')) if v]
        used = list(dict.fromkeys(used))                 # (le même logo en en-tête et en filigrane : une fois)
        recent = (used + [p for p in self._recent_logos() if p not in used])[:self.LOGOS_MAX]
        s.setValue(self.LOGOS_KEY, recent)
        self.logos_pending = [p for p in used if is_remote(p)]
        copies, errors, made = copy_logos([p for p in used if p not in self.logos_pending], logo_library())
        store_logo_copies(s, copies)                     # (seuls les derniers employés ont besoin de leur copie)
        self.logos_copied = len(made)
        return errors

    def request_print(self) -> None:
        self.print_requested = True
        self.accept()

    def _combo(self, items, current) -> QComboBox:
        c = QComboBox()                                  # un texte long n'élargit pas sa colonne : la liste dépliée
        c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)          # le montre
        c.setMinimumContentsLength(14)
        for value, text in items:
            c.addItem(text, value)
        c.setCurrentIndex(max(0, c.findData(current)))
        c.currentIndexChanged.connect(self._later)
        return c

    def _later(self, *_a) -> None:
        self._timer.start(120)

    def result_info(self) -> proof.ProofInfo:
        i = self.info
        for key, e in self.edits.items():
            setattr(i, key, e.text())
        i.page, i.orientation, i.scale_mode = self.page.currentData(), self.orient.currentData(), self.mode.currentData()
        i.content, i.fit_selection = self.content.currentData(), self.fit.isChecked()
        i.enlarge_below, i.enlarge = self.enlarge_below.value(), self.enlarge.isChecked()
        i.scale, i.margin = self.scale.value(), self.margin.value()
        for key, c in self.checks.items():
            setattr(i, key, c.isChecked())
        i.fill_mode = self.fill_mode.currentData() or 'contour'
        i.decimals, i.keep_zeros, i.theme_all = self.decimals.value(), self.keep_zeros.isChecked(), self.theme_all.isChecked()
        for box, key in ((self.logo, 'logo'), (self.logo2, 'logo2'), (self.watermark_logo, 'watermark_logo')):
            v = box.currentData()
            if v != '?':
                setattr(i, key, v or '')
        col = self.title_color.currentData()
        i.title_color = col if col != '?' else (i.title_color or '')
        i.watermark, i.watermark_text = self.watermark.isChecked(), self.watermark_text.text().strip()
        wcol = self.watermark_color.currentData()
        i.watermark_color = wcol if wcol != '?' else (getattr(i, 'watermark_color', '') or '')
        i.watermark_kind = self.watermark_kind.currentData() or 'texte'
        i.watermark_layout = self.watermark_layout.currentData() or 'trame'
        i.watermark_size, i.watermark_angle = self.watermark_size.value(), self.watermark_angle.value()
        i.watermark_gap, i.watermark_strength = self.watermark_gap.value(), int(self.watermark_strength.value())
        i.as_image, i.image_dpi = self.as_image.isChecked(), int(self.image_dpi.value())
        i.after_pdf = self.after_pdf.currentData() or 'ouvrir'
        i.open_folder = i.after_pdf == 'dossier'
        i.back = self.back_values()
        i.cell_text = self.cell_text.currentData() or 'ajuster'
        i.cell_size, i.cell_unit = self.cell_size.value(), self.cell_unit.currentData() or 'mm'
        i.iso = {'on': self.iso_box.isChecked(), 'ep': self.iso_ep.value(), 'prof': self.iso_prof.value(),
                 'sens': self.iso_sens.currentData() or 'relief', 'rayon': self.iso_r.value(),
                 'contours': [list(r) for r in self.iso_refs], 'seule': not self.iso_each.isChecked(),
                 'miroir': self.iso_mirror.isChecked()} \
            if self.iso_box.isChecked() or self.iso_prof.value() > 0 or self.iso_refs else {}
        return i

    @held_quote
    def refresh(self) -> None:
        info = self.result_info()
        sel = proof.uses_selection(info, self.items)
        self.fit.setEnabled(sel)
        self.fill_mode.setEnabled(info.fill)
        self.title_color.setEnabled((info.title_block or info.theme_all) and not info.mono)
        self.theme_all.setEnabled(not info.mono)
        self.keep_zeros.setEnabled(info.decimals > 0)
        self.watermark_text.setEnabled(info.watermark)  # avec un logo : le motif si le logo manque
        self.watermark_color.setEnabled(info.watermark and not info.mono)
        self.watermark_logo.setEnabled(info.watermark and info.watermark_kind == 'logo')
        for w in (self.watermark_kind, self.watermark_size, self.watermark_angle, self.watermark_strength,
                  self.watermark_layout):
            w.setEnabled(info.watermark)
        self.watermark_gap.setEnabled(info.watermark and info.watermark_layout == 'trame')
        self.image_dpi.setEnabled(info.as_image)
        holes, pos = info.back.get('trous', ''), info.back.get('pos', 'entraxe')      # dos : les champs qui servent
        on = self.back_box.isChecked()                   # (groupe décoché : tout reste grisé)
        for w in (self.back_w, self.back_h, self.back_ep, self.back_r, self.back_holes):
            w.setEnabled(on)
        self.back_thread.setEnabled(on and bool(holes))
        self.back_pos.setEnabled(on and holes in ('2h', '2v', '4'))
        self.back_x.setEnabled(on and holes in ('2h', '4'))
        self.back_y.setEnabled(on and holes in ('2v', '4'))
        for w in (self.back_dx, self.back_dy):
            w.setEnabled(on and (holes == '1' or (bool(holes) and pos == 'entraxe')))
        notes = proof.back_warnings(info, self.doc)      # jamais un trou qui disparaît sans le dire
        self.back_note.setText('\n'.join(notes))
        self.back_note.setVisible(bool(notes))
        notes = self._iso_notes(info)
        self.iso_note.setText('\n'.join(notes))
        self.iso_note.setVisible(bool(notes))
        self.cell_text.setEnabled(info.title_block)
        for w in (self.cell_size, self.cell_unit):
            w.setEnabled(info.title_block and info.cell_text == 'taille')
        self._alerts()
        self.mode.setEnabled(not (sel and info.fit_selection))
        self.scale.setEnabled(info.scale_mode == 'imposee' and self.mode.isEnabled())
        vues = info.scale_mode == 'vues' and self.mode.isEnabled()
        self.enlarge_below.setEnabled(vues)
        self.enlarge.setEnabled(vues)
        if sum(1 for _ in self.doc.iter_leaves()) > ASYNC_ITEMS:
            self._refresh_later(info)                 # gros dessin : page calculée dans un fil
            return
        try:
            self._show_page(proof.build(self.doc, info, self.items))
            self._say_cut(proof_cells.warning(self.doc, info, self.items))
            self.scale_info.setText(tr('Échelle du dessin sur la page : {0}').format(self.current_scale(info)))
        except Exception as ex:                       # aperçu seulement : jamais bloquant
            self.scale_info.setText(str(ex))

    def _iso_notes(self, info) -> list:
        """Ce que la vue isométrique a à dire ; un gros dessin : ses seuls réglages, sans le parcourir."""
        if sum(1 for _ in self.doc.iter_leaves()) > ASYNC_ITEMS:
            return proof_iso.warnings(info)
        try:
            return proof_iso.notes(self.doc, info, self.items)
        except Exception as ex:                       # aperçu seulement : jamais bloquant
            return [str(ex)]

    def _refresh_later(self, info) -> None:
        import contextvars
        import copy
        from concurrent.futures import ThreadPoolExecutor
        from PySide6.QtCore import QTimer
        if getattr(self, '_ppool', None) is None:
            self._ppool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='apercu_bat')
            self._ptimer = QTimer(self)
            self._ptimer.setInterval(50)
            self._ptimer.timeout.connect(self._page_ready)
        self._pgen = getattr(self, '_pgen', 0) + 1
        self.scale_info.setText(tr('Aperçu en cours…'))
        self._pjob = (self._pgen, self._ppool.submit(contextvars.copy_context().run, page_job, self.doc,
                                                     copy.copy(info), self.items))   # (devis gardé)
        self._ptimer.start()

    def _page_ready(self) -> None:
        job = getattr(self, '_pjob', None)
        if job is None or not job[1].done():
            return
        self._ptimer.stop()
        self._pjob = None
        gen, fut = job
        if gen != self._pgen:
            return
        try:
            prims, PW, PH, scale, short = fut.result()
            self._show_page((prims, PW, PH))
            self._say_cut(short)
            self.scale_info.setText(tr('Échelle du dessin sur la page : {0}').format(scale))
        except Exception as ex:                       # aperçu seulement : jamais bloquant
            self.scale_info.setText(str(ex))

    def current_scale(self, info) -> str:
        g = proof._geometry(self.doc, info, self.items)
        return ' + '.join(proof.scale_label(v['k']) for v in g['views'])
