"""Colonnes de panneaux de la fenêtre principale (demandes du 14/11).

- Chaque panneau ancrable a la même barre de titre : son nom, puis « plein écran translucide », « détacher »
  (ou ancrer) et « fermer ».
- Demande du 27/11 (« pour tout élément s'affichant dans les colonnes, possibilité click droit seul dans la colonne.
  Reviser complétement cette gestion d'affichage trop brouillonne ») : un seul modèle, le même partout. Chaque panneau
  est « Seul à gauche » ou « Seul à droite » — son onglet dans le groupe d'onglets de cette colonne —, ou « Au-dessus
  de › X » / « Au-dessous de › X » — la colonne de X partagée en hauteur avec lui, et seulement alors — ; sinon masqué
  (ou détaché). Un clic droit sur tout ce qu'une colonne montre (la barre du panneau, son onglet, le fond de son
  contenu ; « Disposition › » au bas des menus propres de ses listes) ouvre ce même menu court, l'état du panneau
  coché (`state`) ; le tableau des panneaux dit la même chose (« onglet », « au-dessus de X »…). Un panneau qui ne
  partage plus la hauteur avec personne (son partenaire remis en onglet, envoyé ailleurs, rangé par rapport à un autre)
  reprend son onglet (`_release`) ; un panneau rangé au-dessus ou au-dessous d'un autre, masqué : son repère prend
  son onglet le temps qu'il revienne (`_lonely_targets`, `_rejoin`) ; le repère masqué puis remontré prend son onglet
  (round 1162). « En onglet avec › » et « Sortir des onglets » ne sont plus au menu ; leurs réglages d'avant (`seul/`,
  `onglet/`) sont remis à ce modèle une fois par poste (`MODEL_KEY`).
- Demande du 28/11 (« l'assemblage de plusieurs casse le système d'onglet ») : la règle, partout — un panneau est dans
  le groupe d'onglets de sa colonne, ou dans une pile au-dessus de ce groupe, juste au-dessus ou au-dessous de son
  repère. Un repère peut en avoir plusieurs (le dernier rangé contre lui), une chaîne est gardée (A au-dessus de B,
  B au-dessus de C) ; `settle` remet chaque pile dans l'ordre (`_stacked`). Les paires sont refaites à la première
  fenêtre montrée, entre panneaux montrés (`_rejoin_all`) ; un panneau caché attend dans les onglets, et revient près
  de son repère à son retour ou à celui du repère (`_call_back`).
- Demande du 29/11 : la colonne Datron (la fenêtre Programme et ses parties de plugin) avait sa colonne à elle,
  contre son texte, jamais au-dessus ni au-dessous des panneaux déjà là (jusqu'au 06/12 ; depuis le 07/12 : son onglet
  dans sa colonne, comme les autres, son texte à côté quand elle y est seule) ; toujours : le texte,
  la colonne d'à côté, la fenêtre Programme rétrécissent pour laisser au dessin `DATRON_DRAWING_MIN`
  (`_drawing_room`), Polices et Accrochages défilent (`narrow`). Un panneau d'une pile masqué par l'utilisateur en
  sort, ceux qui la partageaient reprennent leur onglet ; remontré, il prend le sien (`_left_pile`, remplace la règle
  du round 1162). Le tableau des panneaux garde son ordre quand on montre ou masque, et ses flèches ▲ ▼ montent ou
  descendent un panneau dans sa colonne : l'ordre retenu (`ORDER_KEY`) est celui des onglets des colonnes.
  Suite (sur un écran de 1920 px) : Dimensions et Calques défilent aussi, le plan du programme se replie d'office
  quand la place manque, les colonnes de l'autre côté rétrécissent aussi, la fenêtre Programme reprend sa largeur
  naturelle quand la place revient (`_program_grown` ; réglée à la souris : plus d'office, `PROGRAM_SET_KEY`), la
  place du dessin est refaite au redimensionnement de la fenêtre (`_room_soon`) ; un onglet glissé à la souris est
  retenu (`_tab_dragged`) ; la FAO fermée par l'utilisateur (menu Affichage, croix ou « Masquer » de sa palette) sort
  ses panneaux de leur pile (`_fao_closed`).
- Demande du 01/12 (« Comportement panneau programme (Datron et autres) dans sa propre colonne » ; « Toujours seul
  dans sa colonne ») : la fenêtre Programme a sa colonne à elle pour toute machine, parties de plugin montrées ou non
  (`_datron`) — la règle de la colonne Datron du 29/11, partout : les autres panneaux de ce côté dans une colonne à
  côté, au bord. Jamais en onglet ni dans une pile : ni par « Au-dessus de / Au-dessous de » (grisés), ni « En onglet
  avec » (`tab_with` refuse), ni reposée à la souris dans des onglets ou sous un panneau, ni un panneau reposé sur elle
  (`_program_dropped`) ; fermée, Qt replie sa colonne ; rouverte, elle y revient (`place_program`). Détachée d'office
  par une version d'avant : ancrée dans sa colonne, du côté retenu, sinon à droite ; détachée par l'utilisateur
  (`PROGRAM_FLOAT_KEY` : « Détacher seul », sa barre glissée ou double-cliquée, `_program_floated`) : elle le reste,
  au lancement aussi. Les réglages d'avant qui la mettaient en onglet ou dans une pile sont retirés à chaque lancement
  (`_program_keys`), une disposition d'avant où elle était en onglet est refaite. Fermée, sa place va au dessin, pas à
  la colonne voisine (comme le texte, `_text_closed`) ; une colonne cachée puis remontrée la ramène avec son texte.
- Demande du 03/12 (« les options audessusdessous de doivent associer le panel en question avec l'autre et conserver
  les autres onglets de la colonne tels quel. Cela créé un onglet groupe qui n'affecte pas les autre ») : « Au-dessus
  de › X » / « Au-dessous de › X » font un onglet groupe — un panneau de plus (`groupe_N`, `is_group`) dont le contenu
  empile les panneaux, chacun avec sa barre — à la place de l'onglet de X, les autres onglets tels quels (`group_with`,
  `make_group`) ; X déjà dans un groupe : le panneau y entre, contre lui. Un panneau du groupe (`group_of`) masqué,
  envoyé dans une colonne, détaché ou mis en plein écran en sort (`leave_group`) ; réduit à un panneau, le groupe est
  défait (`ungroup`) ; le groupe masqué, ses panneaux le sont avec lui. « Groupes » dans la fenêtre d'une colonne (clic
  droit sur son bouton) : créer, ajouter, retirer, défaire (`fill_groups_menu`). Retenus (`GROUPS_KEY`), refaits au
  lancement (`_groups_restore`). Une pile retenue avant (`partage/`, `split_with`) reste une pile. Suite : la fenêtre
  Programme, jamais dans un groupe, remontrée dans une colonne partagée — en onglet, au-dessus ou au-dessous d'un
  panneau (l'onglet FAO du ruban…) — en sort au tour suivant, sa colonne à elle (`_program_check`, « Panel Datron
  programme machine : ne se rajoute pas à une colonne existante, doit obtenir sa colonne seul »). Relecture : un
  panneau du groupe caché d'ailleurs que par l'utilisateur (la FAO fermée, la machine changée, l'onglet CAD) y reste
  (`_vd_away`) — seuls sa croix, « Masquer », l'œil et sa commande déclenchée l'en sortent (`_member_command`) — ; le
  groupe suit ses panneaux (`group_follow` : caché quand aucun n'est montré, remontré avec le premier qui revient) et
  ne montre jamais un panneau qui doit rester caché (`_member_allowed`) ; un panneau montré hors de nos fonctions dans
  la colonne de la fenêtre Programme : elle est regardée au tour suivant.
- Demande du 05/12 (« Mettre panneau datron seul (il a besoin d'espace car 2 à 3 sous colonnes) » ; « sur ce poste
  datron s'est greffé à f2 » ; « panneau datron : pas de voisin : sa colonne à lui ») : la fenêtre Programme montrée
  et ancrée a la colonne de son côté pour elle seule, avec son texte. Remplace « les autres panneaux de ce côté dans
  une colonne à côté » du 29/11 et du 01/12 : dans la même zone de Qt, cette colonne partageait la largeur de la zone
  (Parcours ou Dimensions rétrécis à leur minimum à l'ouverture, élargis avec elle quand on tire le séparateur du
  dessin). Les autres panneaux montrés de ce côté passent dans l'autre colonne, à leur largeur d'avant (`_exile`,
  `_free_width`) — jusqu'au 06/12, à la suite des colonnes qui y sont, chaque colonne de panneaux telle quelle ;
  depuis, en onglets dans le groupe de cette colonne (voir plus bas) — ; un panneau montré plus tard de ce côté (F2,
  son bouton, son œil, le menu de Qt, reposé à la souris,
  une disposition remise) aussi, au tour suivant (`_program_check`, à chaque changement : `_changed`). Leur colonne
  retenue (`place/`) ne change pas : notés par la fenêtre (`_notes`, copiés dans `exil/` pour le lancement suivant,
  jamais effacés par une autre fenêtre), ils y reviennent, à leur largeur, quand elle n'y est plus (fermée,
  détachée, envoyée dans l'autre colonne, en haut ou en bas, cachée à la relance ; pas quand sa colonne est cachée
  par son bouton, ni pendant un plein écran translucide), les montrés aussitôt, un caché à son retour
  (`_back_home`). Jusqu'au 06/12, là-bas, ils ne prenaient jamais d'onglet dans le groupe de cette colonne. Glissé à
  la souris ailleurs,
  envoyé dans une colonne, mis dans un groupe : plus noté.
- Demande du 06/12 (« l'affichage panneau fao est toujours désorganisateur de l'affichage des panneaux latéraux […]
  Les affichages ne doivent pas s'ajouter latéralement aux panels en cours d'affichage, mais prendre un nouvel
  onglet_colonne ») : un panneau qui paraît ne fait jamais une colonne de plus à côté de celles qui sont montrées. Passé
  dans l'autre colonne pour la fenêtre Programme (la palette FAO ouverte de son côté, Couleur, F2…), il y prend son
  onglet dans le groupe d'onglets de cette colonne, devant, la colonne à sa largeur (`_exile`, `_host`) — remplace « à
  la suite des colonnes qui y sont » et « jamais d'onglet dans le groupe de cette colonne » du 05/12 ; ses onglets
  d'avant sont retenus (`_homes`) et refaits à son retour (`_home_blocks`) ; une colonne à part laissée là par la
  version d'avant (la disposition d'une session) : ses panneaux y prennent leur onglet au lancement (`_exiled_tabs`).
  Une pile choisie (« Au-dessus de / Au-dessous de ») passée là reste une pile, au-dessus du groupe (`settle`) ; une
  colonne où ne sont que des panneaux passés là : un panneau qui y paraît (F2…) prend son onglet avec eux (`_host`).
  Les panneaux FAO n'imposent plus leur largeur à la colonne où ils prennent leur onglet : leurs rangées de boutons
  passent à la ligne (`ui.cam_panel`, `ui.cam_palette`, `ui.flow.RowFlow`). Le programme ne va plus au centre, à la
  place du dessin (▣ du 15/11, retiré : `MainWindow.program_center`).
- Demande du 07/12 (« J'ai un parcours (colonne droite) je clique sur programme_button puis tous les onglets passent à
  gauche et programme à droite : ne pas réagencer les panels dans les colonnes, seulement mettre programme à la
  colonne opposée du panel où j'ai cliqué sur Programme ou bien dans sa dernière colonne utilisée ») : la fenêtre
  Programme qui paraît (le bouton « Programme », sa commande, le bouton SimPL d'un plugin, l'œil d'une colonne) ne
  déplace plus aucun panneau — ni de colonne, ni d'onglet, ni de pile. Elle va dans sa dernière colonne
  (`PROGRAM_LAST_KEY` : celle où elle était à sa fermeture, où on l'a mise ; retenue d'un lancement à l'autre) — sauf
  si c'est celle du panneau d'où on la demande, qu'elle ne cache pas : en face —, sinon dans la colonne d'en face de
  ce panneau (`program_column`), et y prend son onglet dans le groupe
  d'onglets (`move`), devant ; une colonne vide ou cachée : sa colonne à elle, la place prise au dessin. Déjà montrée :
  devant, sans déplacement. Remplace « sa colonne pour elle seule, les autres dans l'autre colonne » du 05/12 et du
  06/12 (`_exile` ne sert plus qu'au retour des panneaux passés en face par la version d'avant, `_back_home`) ; jamais
  dans une pile ni dans un onglet groupe, comme avant. En onglet avec d'autres panneaux, sa colonne garde sa largeur
  — ni la place du dessin refaite pour elle, ni sa largeur naturelle, ni sa largeur d'avant reprise à la réouverture
  (`program_tabbed`) — et son texte reste sous les parties (`ProgramPanel.split_wanted`) ; seule dans sa colonne, son
  texte a sa colonne à part à côté d'elle, comme avant. Le panneau Datron du plugin (des parties de la fenêtre
  Programme) suit la même règle.
- Un panneau envoyé dans une colonne y prend son onglet, dans le groupe d'onglets de la colonne — jamais avec un
  panneau rangé à part ; sa colonne est retenue. Un panneau masqué, montré par son bouton, sa commande ou le menu de Qt,
  y prend aussi son onglet : il n'est jamais empilé avec un autre, sauf « Au-dessus de » / « Au-dessous de » choisi
  (demande du 23/11). Le groupe d'onglets est toujours en bas de la colonne : les panneaux
  rangés hors des onglets s'empilent au-dessus de lui (demande du 19/11). Depuis le 25/11 : jamais en onglet sur la
  colonne Datron (la fenêtre Programme et ses parties de plugin) ; sans groupe d'onglets, son propre bloc (du côté de
  la colonne Datron : son onglet dans l'autre colonne, 05/12 et 06/12) ; une colonne rouverte, la FAO rouverte ou
  refermée, une machine choisie, la
  disposition d'un lancement (une fois par poste) font de même.
- Le texte du programme fermé dans sa colonne à part : la colonne rétrécit de sa largeur, le dessin gagne la place ;
  rouvert, elle s'élargit d'autant (demande du 25/11).
- Avant le 27/11 : « En onglet avec › » un autre panneau de sa colonne, « Sortir des onglets » ; `tab_with` et `untab`
  restent pour le rangement d'office (Dimensions (F2) et Calques dans le même groupe d'onglets) et les réglages d'avant.
- « Au-dessus de › », « Au-dessous de › » un autre panneau : la colonne partagée en hauteur, les deux montrés à la
  fois (demande du 15/11, 8 h 40) ; retenu pour les lancements suivants. C'est le seul partage de colonne voulu : depuis
  le 27/11 (« FAO et opérations je n'arrive pas à lui octroyer son onglet colonne de droite »), « En onglet avec › » un
  panneau seul que l'utilisateur n'a pas sorti des onglets (le repère d'un « Au-dessous de », Dimensions d'office
  au-dessus de Calques…) les met tous deux dans le groupe d'onglets de la colonne, pas en paire à part (un panneau
  sorti des onglets par « Sortir des onglets » garde sa paire, round 1013) ; « Colonne de droite » (de gauche) d'un
  panneau déjà dans cette colonne mais hors de son groupe d'onglets lui donne son onglet, et « Droite » (« Gauche »)
  de sa ligne du tableau aussi, au lieu de le masquer (exception à la règle du 15/11 : un second clic masque) ; un
  panneau reposé à la souris dans des onglets oublie qu'il était rangé à part, et la disposition d'avant la FAO ne
  revient plus par-dessus à sa fermeture ; les opérations FAO rouvertes n'emmènent plus Dimensions hors du groupe. Une
  fois par poste (`FAO_TABS_KEY`), la palette FAO et les opérations laissées en paire à part par une version d'avant
  (réglages, ou disposition de la session) sont rendues à leur groupe d'onglets (un panneau FAO caché : à sa
  réouverture) ; « Au-dessus de / Au-dessous de » est gardé. La disposition d'un premier lancement (la palette FAO à gauche, les opérations en onglet à droite) n'est
  qu'un défaut.
- Un clic droit sur un bouton de colonne ouvre la fenêtre de la colonne : tous les panneaux qu'elle peut accueillir,
  un œil chacun pour l'y montrer ou l'en retirer ; « ✕ » ou un clic droit dans la fenêtre la ferme.
- Deux boutons montrent ou cachent la colonne de gauche et celle de droite ; les panneaux cachés ainsi reviennent
  ensemble, les mêmes onglets devant.
- Un clic sur l'onglet CAD du ruban range les panneaux FAO ; un clic sur un onglet FAO les rétablit (réglage
  `fao/panneaux_onglet`). Seuls les clics comptent : un onglet qui change de lui-même (outil Texte, bascule 2D / 3D)
  ne range ni ne rétablit rien.

Les réglages sont sous `panneaux_colonnes/` (« colonnes/ » est celui des colonnes de texte).
"""
from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QDockWidget, QFrame, QGraphicsView, QGridLayout, QHBoxLayout, QLabel,
                               QMenu, QScrollArea, QSizeGrip, QSizePolicy, QSplitter, QTabBar, QToolButton, QVBoxLayout,
                               QWidget)

from ..i18n import tr
from .column_tabs import TabGlow

SIDES = ('gauche', 'droite')
#: les onglets des panneaux d'une colonne : 'court' (une icône et un libellé court ; d'office) ou 'entier' (le titre du
#: panneau, comme avant) — demande du 15/11, 22 h 30 : « Onglets colonnes pas assez de place »
TAB_MODES = ('court', 'entier')
#: icône d'onglet des panneaux du cœur, par nom de panneau
TAB_ICONS = {'dims': 'tab_dims', 'layers': 'tab_layers', 'symbols': 'tab_library', 'fao': 'tab_paths',
             'fao_liste': 'tab_ops', 'programme': 'tab_program', 'polices': 'tab_fonts',
             'assistant': 'tab_assistant', 'couleur': 'contour_color', 'programme_texte': 'tab_program_text',
             'formes': 'command_search', 'modeles_fao': 'tab_templates', 'accrochages': 'tab_snap',
             'historique': 'tab_history', 'guide': 'guide',
             'vue3d_elements': 'tab_elements3d', 'vue3d_usinages': 'tab_ops3d'}
#: mots de liaison jamais laissés au bout d'un libellé court tiré d'un titre
LINK_WORDS = frozenset(('et', 'de', 'du', 'des', 'la', 'le', 'les', 'à', 'au', 'aux', 'en', 'pour', 'sur', 'ou',
                        '—', '-', '&', 'and', 'of', 'the', 'or', 'for'))


def full_title(dock) -> str:
    """Le titre entier du panneau (celui de sa barre, des menus, de sa fenêtre) : le titre de sa fenêtre Qt peut
    être son libellé court, que Qt écrit sur son onglet."""
    return str(dock.property('vd_titre') or dock.windowTitle())


def own_title(dock) -> str:
    """Le nom d'onglet écrit par l'utilisateur ; '' : le nom d'office."""
    return str(dock.property('vd_nom') or '')


def short_title(dock) -> str:
    """Le libellé court du panneau, pour son onglet : celui des panneaux du cœur ; celui qu'un plugin a donné
    (propriété `vd_court`) ; sinon le début de son titre (ses premiers mots, 14 caractères au plus). Avant tout, celui
    que l'utilisateur a écrit (« Renommer l'onglet… », propriété `vd_nom`)."""
    if own_title(dock):
        return own_title(dock)
    known = {'dims': 'F2', 'layers': tr('Calques'), 'symbols': tr('Biblio'), 'fao': tr('Parcours'),
             'fao_liste': tr('Opérations'), 'programme': tr('Programme'), 'polices': tr('Police'),
             'assistant': tr('Assistant'), 'programme_texte': tr('Texte')}
    name = dock.objectName()
    if name in known:
        return known[name]
    given = str(dock.property('vd_court') or '').strip()
    if given:
        return given
    title = full_title(dock).strip()
    if len(title) <= 14:
        return title
    tail = title.split(' — ', 1)[1].strip() if ' — ' in title else title     # « Machine — Panneau » : le panneau
    words = []
    for word in tail.replace(':', ' ').split():
        if words and len(' '.join(words + [word])) > 14:
            break
        words.append(word)
    while len(words) > 1 and words[-1].lower() in LINK_WORDS:               # pas de « et », de « de » au bout
        words.pop()
    short = ' '.join(words)
    return short if len(short) <= 14 else short[:13].rstrip() + '…'


def tab_icon(dock, mark: str = ''):
    """L'icône de l'onglet du panneau ; sans icône à lui (plugin, onglet groupe) : une fenêtre et sa barre, marquée
    `mark` (`tab_marks`) pour qu'on le reconnaisse sans son titre."""
    from . import icons
    name = TAB_ICONS.get(dock.objectName())
    return icons.panel_icon(mark) if mark and name is None else icons.icon(name or 'tab_panel')


def tab_marks(docks) -> dict:
    """{id(panneau) : une ou deux lettres} pour ceux de `docks` sans icône à eux : les initiales des deux premiers mots
    de leur libellé court, ou sa première lettre, sans accent ; jamais deux fois la même marque (la lettre suivante du
    libellé, puis un chiffre). Les premiers de `docks` sont servis d'abord."""
    import re
    import unicodedata
    out, used = {}, set()
    for n, d in enumerate(d for d in docks if d.objectName() not in TAB_ICONS):
        plain = unicodedata.normalize('NFKD', short_title(d).replace('œ', 'oe').replace('Œ', 'OE'))
        words = re.findall('[A-Z0-9]+', ''.join(c for c in plain if not unicodedata.combining(c)).upper())
        rest = ''.join(words)
        first = rest[:1]
        wanted = ([words[0][0] + words[1][0]] if len(words) > 1 else []) + [first] \
            + [first + c for c in rest[1:] + '23456789'] + [str(k) for k in range(n + 1, n + 100)]
        mark = next((m for m in wanted if m and m not in used), '')
        used.add(mark)
        out[id(d)] = mark
    return out


AREAS = {'gauche': Qt.DockWidgetArea.LeftDockWidgetArea, 'droite': Qt.DockWidgetArea.RightDockWidgetArea}
#: panneaux montrés seulement à la demande (F3, le tableau des panneaux, leur commande) : une colonne rouverte sans
#: rien de retenu pour elle ne les fait pas paraître ; montrés puis cachés avec leur colonne, ils reviennent avec elle
ON_DEMAND = ('polices', 'accrochages', 'historique', 'assistant', 'couleur', 'formes', 'modeles_fao', 'vue3d_elements',
             'vue3d_usinages', 'guide')
KEY = 'panneaux_colonnes'
#: réglage : le rangement d'office de Dimensions (F2) et Calques, décidé une fois par poste - 'dessus' (poste neuf,
#: depuis 0.928.0 : Dimensions au-dessus de Calques, réponse du 17/11 à la question 36) ou 'onglet' (poste déjà servi :
#: les deux en onglets, comme avant)
F2_KEY = f'{KEY}/f2_rangement'
#: réglages de la fenêtre (sa place à la fermeture, `MainWindow.GEOMETRY_KEY` ; plein écran ou non, et la barre des
#: tâches, écrits même en plein écran) : l'un d'eux présent, le poste a déjà servi
USED_KEYS = ('fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')
#: réglage : les panneaux restés seuls hors des onglets sans y avoir été rangés ont été remis dans le groupe de leur
#: colonne (une fois par poste, round 1162)
REGROUPED_KEY = f'{KEY}/regroupes'
#: réglage : la palette FAO et les opérations rendues à leur groupe d'onglets (une fois par poste, demande du 27/11 :
#: une version d'avant les laissait en paire à part, la colonne partagée)
FAO_TABS_KEY = f'{KEY}/fao_onglets'
FAO_KEYS_KEY = f'{KEY}/fao_onglets_cles'        # leurs réglages `seul/`, `onglet/` déjà remis en ordre
FAO_NAMES = ('fao', 'fao_liste')
#: réglage : le modèle de disposition du 27/11 en place (« Seul à gauche / à droite », « Au-dessus de / Au-dessous
#: de »), les réglages `seul/` et `onglet/` d'avant remis à ce modèle (une fois par poste)
MODEL_KEY = f'{KEY}/modele'
#: jamais proposés comme repère d'un « Au-dessus de / Au-dessous de » : la fenêtre Programme et son texte
NOT_PARTNERS = ('programme', 'programme_texte')
#: réglage : l'ordre des panneaux du tableau, choisi par ses flèches ▲ ▼ (demande du 29/11) — celui des onglets de
#: chaque groupe d'onglets des colonnes ; les noms séparés par des virgules
ORDER_KEY = f'{KEY}/ordre'
#: réglage : la largeur de la fenêtre Programme ancrée réglée à la souris (un séparateur tiré, 29/11) — vrai : elle
#: n'est plus élargie d'office à sa largeur naturelle (`_program_grown`)
PROGRAM_SET_KEY = f'{KEY}/programme_reglee'
#: réglage : la fenêtre Programme détachée par l'utilisateur (« Détacher seul », le bouton de sa barre) — vrai : elle
#: le reste ; sinon elle s'ouvre ancrée, en onglet dans sa colonne (demande du 01/12 ; 07/12 : `place_program`)
PROGRAM_FLOAT_KEY = f'{KEY}/programme_detachee'
#: réglage : la dernière colonne de la fenêtre Programme ('gauche' | 'droite', demande du 07/12) — celle où elle était
#: à sa fermeture, où on l'a rangée : elle y reparaît, en onglet ; sans elle, en face du panneau d'où on la demande
PROGRAM_LAST_KEY = f'{KEY}/programme_derniere'
#: réglages : les onglets groupes (demande du 03/12) — `groupes/<nom du groupe>` = les noms de ses panneaux, de haut en
#: bas, séparés par des virgules ; le groupe est un panneau de plus, nommé `groupe_1`, `groupe_2`…
GROUPS_KEY = f'{KEY}/groupes'
GROUP_PREFIX = 'groupe_'
#: réglages : les noms d'onglets écrits par l'utilisateur (« Renommer l'onglet… », 22/12), par nom de panneau
NAMES_KEY = f'{KEY}/noms'
#: la largeur laissée au dessin, au moins, quand le texte du programme rouvert élargit sa colonne (px)
DRAWING_MIN = 320
#: la largeur gardée au dessin à côté de la colonne Datron, sa colonne d'onglets à côté d'elle (29/11) (px)
DATRON_DRAWING_MIN = 200
#: la largeur minimale d'un panneau large dans sa zone qui défile (`narrow`) (px)
NARROW_MIN = 180


def narrow(widget: QWidget) -> QScrollArea:
    """`widget` dans une zone qui défile (sans cadre), pour un panneau de colonne au contenu large (Reconnaître une
    police, Accrochages : plus de 600 px) : sa colonne peut rétrécir à `NARROW_MIN`, ce qui dépasse défile (29/11 :
    la colonne d'onglets toujours à côté de la colonne Datron). `inner(scroll)` rend `widget`."""
    area = QScrollArea()
    area.setObjectName('defile_' + (widget.objectName() or 'panneau'))
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidgetResizable(True)
    area.setWidget(widget)
    area.setMinimumWidth(NARROW_MIN)
    return area


def inner(widget):
    """Le contenu d'un panneau : celui de sa zone qui défile (`narrow`), sinon lui-même."""
    return widget.widget() if isinstance(widget, QScrollArea) and widget.objectName().startswith('defile_') else widget


class DockBar(QWidget):
    """Barre de titre d'un panneau : son nom, plein écran translucide, détacher / ancrer, fermer. Les clics qu'elle
    ne prend pas vont au panneau : il se déplace et s'ancre comme avec la barre d'origine."""

    def __init__(self, columns, dock):
        super().__init__(dock)
        from .flow import ElideLabel
        self.columns, self.dock = columns, dock
        self.setObjectName('dockBar')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)   # le fond des thèmes (`QWidget#dockBar`)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 1, 2, 1)
        lay.setSpacing(1)
        self.title = ElideLabel(full_title(dock))        # un long titre s'abrège : il n'élargit pas la colonne
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        # (un titre changé : `Columns._retitled` remet le titre entier ici)
        lay.addWidget(self.title, 1)
        self.buttons = {}
        for key, text, tip, slot in (
                ('plein', '⛶', tr('Plein écran translucide : opacité réglable, la molette zoome le dessin'),
                 lambda: columns.toggle_overlay(dock)),
                ('detacher', '⧉', tr('Détacher le panneau dans sa fenêtre, ou le remettre dans sa colonne'),
                 lambda: columns.toggle_floating(dock)),
                ('fermer', '✕', tr('Masquer le panneau'), lambda: columns.close(dock))):   # le mot du menu (27/11)
            b = self.buttons[key] = QToolButton()
            b.setText(text)
            b.setAutoRaise(True)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, s=slot: s())
            lay.addWidget(b)

    def contextMenuEvent(self, ev):                      # noqa: N802 (API Qt)
        self.columns.show_menu(self.dock, ev.globalPos())


class Columns(QObject):
    """Les panneaux ancrables de la fenêtre `win`, rangés en colonne de gauche et colonne de droite."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self._busy = False
        self._docks: list = []                           # les panneaux pris en charge (leur objet Python gardé)
        self._bars: list = []                            # les barres d'onglets des panneaux (19/12)
        self._panels: dict = {}                          # fenêtres des colonnes ouvertes (clic droit des boutons)
        self._scan_due = False
        self._titling = False                            # le titre court posé par nous : pas un nouveau titre
        self._dress_due = False
        self._settling = False                           # la colonne refaite : pas de nouveau tour
        self._settle_due = False
        self._started = False                            # `settle_all` déjà passé une fois (28/11)
        self._sep_down = False                           # un séparateur de colonnes tiré à la souris (25/11)
        self._adopt_new()
        self._groups_restore()                           # les onglets groupes retenus (03/12), avant les places
        self._order_prune()                              # (l'ordre retenu : ni doublon, ni groupe oublié)
        self.restore()
        act = getattr(win, 'A', {}).get('cam_panel')     # la FAO fermée par le menu Affichage : par l'utilisateur
        if act is not None:                              # (29/11, `_fao_closed`)
            act.triggered.connect(lambda on: None if on else self._fao_closed())
        win.installEventFilter(self)                     # panneaux et barres d'onglets nés plus tard
        self._watch_tabs()
        self.sync()

    def _st(self):
        return self.win.settings

    # --- les panneaux ------------------------------------------------------------------------------------------
    def docks(self) -> list:
        return list(self._docks)

    def _adopt_new(self) -> None:
        for d in self.win.findChildren(QDockWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            self.adopt(d)

    def adopt(self, dock) -> None:
        """La barre de titre commune pour ce panneau ; ses changements tiennent les boutons de colonne à jour."""
        if any(d is dock for d in self._docks):
            return
        self._docks.append(dock)
        if not dock.property('vd_titre'):
            dock.setProperty('vd_titre', dock.windowTitle())     # son titre entier, avant le libellé court
        dock.setProperty('vd_nom', str(self._st().value(f'{NAMES_KEY}/{dock.objectName()}', '') or ''))
        dock.windowTitleChanged.connect(lambda t, d=dock: self._retitled(d, t))
        dock._vd_bar = DockBar(self, dock)
        self._dress(dock)
        dock.setTitleBarWidget(dock._vd_bar)
        # détaché, le panneau n'a plus le cadre de Windows (sa barre de titre est la nôtre) : une poignée dans son
        # coin bas droit le redimensionne
        dock._vd_grip = QSizeGrip(dock)
        dock._vd_grip.setVisible(False)
        dock._vd_was_hidden = dock.isHidden()            # masqué : montré plus tard, il prendra son onglet
        dock.installEventFilter(self)
        dock.visibilityChanged.connect(lambda _v: self._changed())
        dock.dockLocationChanged.connect(lambda _a, d=dock: self._located(d))
        dock.topLevelChanged.connect(lambda f, d=dock: (self._place_grip(d), self._docked(d, f), self._changed()))
        if dock is getattr(self.win, 'dock_program_text', None):   # détaché : le plan replié d'office rendu (29/11)
            dock.topLevelChanged.connect(self._text_floated)

    # --- titres et onglets (demande du 15/11, 22 h 30) -----------------------------------------------------------
    def tab_mode(self) -> str:
        """'court' : une icône et un libellé court sur les onglets (d'office) ; 'entier' : le titre du panneau."""
        v = str(self._st().value(f'{KEY}/onglets', 'court') or 'court')
        return v if v in TAB_MODES else 'court'

    def set_tab_mode(self, mode: str) -> None:
        self._st().setValue(f'{KEY}/onglets', mode if mode in TAB_MODES else 'court')
        for d in self.docks():
            self._dress(d)
        self.dress_tabs()

    def rename_tab(self, dock, name=None) -> bool:
        """« Renommer l'onglet… » : le nom écrit sur l'onglet du panneau, retenu ; vide : le nom d'office. Son titre
        (sa barre, les menus) ne change pas. `name` : sans la question (essais)."""
        if name is None:
            from PySide6.QtWidgets import QInputDialog, QLineEdit
            name, ok = QInputDialog.getText(self.win, tr('Renommer l’onglet'),
                                            tr('Nom de l’onglet « {0} » (vide : le nom d’office)').format(
                                                full_title(dock)), QLineEdit.EchoMode.Normal, short_title(dock))
            if not ok or name.strip() == short_title(dock):
                return False
        name = ' '.join(str(name).split())[:40]
        key = f'{NAMES_KEY}/{dock.objectName()}'
        if name:
            self._st().setValue(key, name)
        else:
            self._st().remove(key)
        dock.setProperty('vd_nom', name)
        self._renamed()
        return True

    def reset_tab_names(self) -> None:
        """« Noms d'office » : tous les onglets reprennent leur nom, les panneaux absents aussi (plugin retiré)."""
        self._st().remove(NAMES_KEY)
        for d in self.docks():
            d.setProperty('vd_nom', '')
        self._renamed()

    def _renamed(self) -> None:
        for d in self.docks():
            if self.is_group(d):
                self._group_titles(d)                    # « Calques+Biblio » : les noms de ses panneaux
            self._dress(d)
        self.dress_tabs()

    def _dress(self, dock) -> None:
        """Le titre de la fenêtre du panneau : son libellé court, ou son titre entier — c'est lui que Qt écrit sur
        l'onglet (et y remet, si on change le texte de l'onglet). La barre du panneau garde le titre entier."""
        want = short_title(dock) if self.tab_mode() == 'court' else own_title(dock) or full_title(dock)
        if dock.windowTitle() != want:
            self._titling = True
            try:
                dock.setWindowTitle(want)
            finally:
                self._titling = False
        if dock.toggleViewAction().text() != full_title(dock):   # (le menu d'office de Qt : le titre entier)
            dock.toggleViewAction().setText(full_title(dock))

    def _retitled(self, dock, title: str) -> None:
        """Un titre posé d'ailleurs (un plugin renomme son panneau) : c'est son nouveau titre entier, gardé tel quel
        sur l'onglet aussi."""
        if self._titling:
            return
        dock.setProperty('vd_titre', title)
        bar = getattr(dock, '_vd_bar', None)
        if bar is not None:
            bar.title.setText(title)
        self.dress_later()

    def tab_bars(self) -> list:
        """Les barres d'onglets des panneaux que Qt tient à jour. Depuis PySide6 6.11, une disposition remise
        (`restoreState`) laisse l'ancienne barre, encore montrée, à côté de la neuve, avec les mêmes panneaux : y
        déplacer un onglet plante, y lire l'ordre trompe. Vidée et cachée ici."""
        bars = self.win.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly)
        held = [{bar.tabData(i) for i in range(bar.count())} - {None, 0} for bar in bars]
        kept = []
        for bar, mine in zip(bars, held):
            if any(mine & other for other in held if other is not mine) and not self._bar_lives(bar):
                was = bar.blockSignals(True)
                try:
                    while bar.count():
                        bar.removeTab(bar.count() - 1)
                finally:
                    bar.blockSignals(was)
                bar.hide()
            else:
                kept.append(bar)
        return kept

    def _bar_lives(self, bar) -> bool:
        """Qt tient-il encore cette barre à jour ? Un titre faux mis à un onglet : au changement de titre annoncé à son
        panneau, Qt remet le vrai dans sa barre à lui seulement."""
        dock = self.dock_at(bar, 0)
        if dock is None:
            return True
        text = bar.tabText(0)
        bar.setTabText(0, '\u2063')
        QCoreApplication.sendEvent(dock, QEvent(QEvent.Type.WindowTitleChange))
        lives = bar.tabText(0) != '\u2063'
        bar.setTabText(0, text)
        return lives

    def dress_later(self) -> None:
        if not self._dress_due:
            self._dress_due = True
            QTimer.singleShot(0, self.dress_tabs)

    def dress_tabs(self, refresh: bool = False) -> None:
        """Les onglets des panneaux : une icône devant le libellé court (aucune devant un titre entier), le titre
        entier en bulle. Qt refait l'onglet d'un panneau remontré : son icône est reposée ici. `refresh` : toutes
        les icônes refaites (thème changé : une autre encre)."""
        self._dress_due = False
        short = self.tab_mode() == 'court'
        try:
            bars = self.tab_bars()
        except RuntimeError:                             # fenêtre détruite entre-temps
            return
        self.order_tabs(bars)                            # l'ordre du tableau (29/11), s'il a été choisi
        marks = tab_marks(sorted(self.docks(), key=self.is_group)) if short else {}   # (les groupes après)
        for bar in bars:
            for i in range(bar.count()):
                d = self.dock_at(bar, i)
                if d is None:
                    continue
                want = tab_icon(d, marks.get(id(d), '')) if short else None
                if short and (refresh or bar.tabIcon(i).cacheKey() != want.cacheKey()):   # (renommé : sa marque)
                    bar.setTabIcon(i, want)
                elif not short and not bar.tabIcon(i).isNull():
                    from PySide6.QtGui import QIcon
                    bar.setTabIcon(i, QIcon())
                if bar.tabToolTip(i) != full_title(d):
                    bar.setTabToolTip(i, full_title(d))
            glow = getattr(bar, '_vd_glow', None)
            if glow is not None:
                glow.fit()                               # marges serrées ou icônes seules si la colonne est étroite

    # --- l'ordre des panneaux : le tableau et ses flèches, les onglets (demande du 29/11) -----------------------------
    def order(self) -> list:
        """Les noms des panneaux dans l'ordre choisi par les flèches du tableau (`ORDER_KEY`) ; [] : aucun choisi."""
        return [n for n in str(self._st().value(ORDER_KEY, '') or '').split(',') if n]

    def natural(self, side: str = 'droite') -> list:
        """Les panneaux dans l'ordre où on les voit : la colonne `side` puis l'autre, chaque bloc de haut en bas, un
        groupe dans l'ordre de ses onglets ; puis les cachés de ces colonnes, puis les détachés, par titre."""
        pos = {}
        try:
            bars = self.tab_bars()
        except RuntimeError:                             # fenêtre détruite entre-temps
            return []
        for bar in bars:
            for i in range(bar.count()):
                d = self.dock_at(bar, i)
                if d is not None:
                    pos[id(d)] = i
        out = []
        for s in [side] + [x for x in SIDES if x != side]:
            for b in self.blocks(s):
                out.extend(sorted(b, key=lambda m: pos.get(id(m), 0)))
        seen = {id(d) for d in out}
        rest = [d for d in self.docks() if id(d) not in seen]
        rest.sort(key=lambda d: (self.side(d) != side, self.side(d) is None, full_title(d).lower()))
        return out + rest

    def ordered(self, side: str = 'droite') -> list:
        """Les panneaux du tableau : ceux de la colonne `side` d'abord, puis les autres ; chacun à son rang choisi
        par les flèches (`order`), sinon dans l'ordre où on les voit (`natural` : celui de ses onglets) — une première
        flèche ne déplace ainsi qu'un panneau ; un panneau né depuis : après ceux qui ont un rang."""
        rank = {n: i for i, n in enumerate(self.order())}
        seen = self.natural(side)
        at = {id(d): i for i, d in enumerate(seen)}
        return sorted(seen, key=lambda d: (self.side(d) != side, rank.get(d.objectName(), len(rank) + at[id(d)])))

    def set_order(self, names) -> None:
        """L'ordre du tableau retenu (un nom une fois) ; les onglets des colonnes le suivent tout de suite
        (`order_tabs`)."""
        kept = []
        for n in names:
            if n and n not in kept:
                kept.append(n)
        self._st().setValue(ORDER_KEY, ','.join(kept))
        self.order_tabs()

    def order_tabs(self, bars=None) -> bool:
        """Les onglets de chaque groupe d'onglets des colonnes dans l'ordre choisi (`order`) ; ceux qui n'y sont pas
        passent en fin, entre eux dans leur ordre d'avant. Un onglet glissé à la souris : l'ordre retenu suit
        (`_tab_dragged`), rien n'est défait ici. Par échanges de voisins (`QTabBar.moveTab`, que la disposition de Qt
        suit : vérifié, les onglets restent dans cet ordre quand un panneau est masqué puis remontré, et dans
        `saveState`) ; un onglet caché qui revient peut se retrouver ailleurs : remis en ordre au tour suivant
        (`dress_tabs`). Rien si aucun ordre n'est choisi. Rend vrai si un onglet a bougé."""
        rank = {n: i for i, n in enumerate(self.order())}
        if not rank:
            return False
        try:
            if bars is None:
                bars = self.tab_bars()
        except RuntimeError:                             # fenêtre détruite entre-temps
            return False
        moved = False
        self._ordering = True                            # nos échanges : pas un onglet glissé (`_tab_dragged`)
        try:
            for bar in bars:
                if any(d is not None and d.isHidden() for d in (self.dock_at(bar, i) for i in range(bar.count()))):
                    continue                             # un onglet que Qt n'a pas encore retiré (colonne cachée) : les
                #                                          échanger plantait (16/12) ; refait au tour suivant
                for _round in range(bar.count()):
                    swapped = False
                    for i in range(bar.count() - 1):
                        a, b = self.dock_at(bar, i), self.dock_at(bar, i + 1)
                        if a is not None and b is not None and \
                                rank.get(a.objectName(), len(rank)) > rank.get(b.objectName(), len(rank)):
                            bar.moveTab(i + 1, i)
                            swapped = moved = True
                    if not swapped:
                        break
        finally:
            self._ordering = False
        return moved

    def _tab_dragged(self, bar) -> None:
        """Un onglet d'un groupe glissé à la souris (29/11) : l'ordre retenu (`ORDER_KEY`) le suit — les panneaux de
        ce groupe reprennent, dans l'ordre de ses onglets, les rangs qu'ils avaient entre eux ; les autres gardent le
        leur. Nos propres échanges (`order_tabs`) et ceux de Qt sans la souris : rien."""
        if getattr(self, '_ordering', False) or not QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            return
        here = [d.objectName() for d in (self.dock_at(bar, i) for i in range(bar.count())) if d is not None]
        names = []
        for d in self.ordered():                         # le rang de chacun : choisi, sinon vu
            if d.objectName() and d.objectName() not in names:
                names.append(d.objectName())
        slots = [i for i, n in enumerate(names) if n in here]
        for i, n in zip(slots, [n for n in here if n in names]):
            names[i] = n
        self._st().setValue(ORDER_KEY, ','.join(names))

    def _place_grip(self, dock) -> None:
        """La poignée de redimensionnement : montrée quand le panneau est détaché, dans son coin bas droit."""
        grip = getattr(dock, '_vd_grip', None)
        if grip is None:
            return
        ov = self.overlay(dock, create=False)
        on = dock.isFloating() and not (ov is not None and ov.active)
        if on:
            s = grip.sizeHint()
            grip.setGeometry(dock.width() - s.width(), dock.height() - s.height(), s.width(), s.height())
            grip.raise_()
        grip.setVisible(on)

    def _located(self, dock) -> None:
        """Le panneau a changé de place (glissé à la souris aussi) : sa colonne est retenue. La fenêtre Programme
        ancrée, où que ce soit (en haut ou en bas de la fenêtre aussi) : plus « détachée » (relecture du round 1238)."""
        if dock is getattr(self.win, 'dock_program', None) and not dock.isFloating() \
                and self.win.dockWidgetArea(dock) != Qt.DockWidgetArea.NoDockWidgetArea:
            self._st().remove(PROGRAM_FLOAT_KEY)
            if self._started and not self._busy and not dock.isHidden() and self.side(dock):   # (pas par nos
                self._st().setValue(PROGRAM_LAST_KEY, self.side(dock))   # fonctions) sa dernière colonne (07/12)
                self._program_placed = True
        if not self._busy and dock is not getattr(self.win, 'dock_program_text', None) and not self._place_kept(dock):
            side = self.side(dock)
            if side:
                st = self._st()
                name = dock.objectName()
                if str(st.value(f'{KEY}/place/{name}', '') or '') not in ('', side):   # glissé dans l'autre colonne
                    st.remove(f'{KEY}/partage/{name}')
                    self._unsplit_from(name)
                st.setValue(f'{KEY}/place/{name}', side)
                self._unnote(name)                       # (plus noté pour revenir ailleurs, 05/12)
        self._changed()

    def _docked(self, dock, floating: bool) -> None:
        """Le panneau ancré de nouveau hors de nos fonctions — reposé à la souris, un double clic sur sa barre ; pas
        le retour du plein écran translucide — : regardé une fois les places faites (`_hand_docked`). La fenêtre
        Programme détachée hors de nos fonctions : regardée au tour suivant (`_program_floated`)."""
        if dock is getattr(self.win, 'dock_program', None):
            if floating and not (self._busy or self._settling):
                QTimer.singleShot(0, self, lambda d=dock: self._program_floated(d))
            elif not floating:                           # ancrée, même en haut ou en bas de la fenêtre (hors des
                self._st().remove(PROGRAM_FLOAT_KEY)     # colonnes) : plus « détachée » (relecture du round 1238)
        try:
            if floating or self._busy or self._settling or not self.win.isVisible():
                return
        except RuntimeError:                             # fenêtre détruite entre-temps
            return
        ov = self.overlay(dock, create=False)
        if ov is not None and ov.active:
            return
        QTimer.singleShot(0, self, lambda d=dock: self._hand_docked(d))

    def _program_floated(self, dock) -> None:
        """La fenêtre Programme détachée par l'utilisateur à la souris — sa barre glissée hors de la colonne, un double
        clic sur elle (Qt) — : retenue détachée comme par « Détacher seul » (relecture du round 1235 : rouverte, elle
        était ancrée d'office). Pas le plein écran translucide (actif au tour suivant), ni la disposition d'un lancement
        (avant `settle_all`) ; glissée puis reposée dans une colonne : oublié (`_program_dropped`)."""
        try:
            if not self._started or self._busy or self._settling or not dock.isFloating() or dock.isHidden() \
                    or not self.win.isVisible():
                return
        except RuntimeError:                             # panneau ou fenêtre détruits entre-temps
            return
        ov = self.overlay(dock, create=False)
        if ov is not None and ov.active:
            return
        self.win._docks_before_cam = None                # détachée à la main : fermer la FAO ne la réancre pas
        self._st().setValue(PROGRAM_FLOAT_KEY, True)

    def _partners_alone(self, name: str, keep=()) -> None:
        """Ceux rangés au-dessus ou au-dessous de `name` (sauf `keep`) ne le sont plus : `name` vient de prendre son
        onglet. Depuis le 27/11 (un seul modèle : son onglet, ou au-dessus / au-dessous d'un autre), ils reprennent
        aussi le leur (`_release`) ; avant, ils restaient à part, seuls (`seul/`). Un panneau encore masqué garde son
        choix (comme `_joined`, 28/11) : remontré, il revient près de `name`."""
        st = self._st()
        hidden = {d.objectName() for d in self.docks() if d.isHidden()}
        gone = [k for k, target in self._shares().items() if target == name and k not in keep and k not in hidden]
        for k in gone:
            st.remove(f'{KEY}/partage/{k}')
            st.remove(f'{KEY}/seul/{k}')
        self._release(gone)

    def _hand_docked(self, dock) -> None:
        """Le panneau reposé à la main (demande du 27/11) : la disposition d'avant la FAO n'est plus rendue à sa
        fermeture (elle le défaisait) ; reposé dans des onglets, il n'est plus rangé au-dessus ou au-dessous d'un autre
        (ceux rangés par rapport à lui : leur onglet, comme `_joined`), et dans le groupe d'onglets de sa colonne, plus
        « sorti des onglets » (Dimensions d'office au-dessus de Calques : retenu en onglet) : le lancement suivant ne le
        ressort pas. Reposé seul, rien n'est retenu (remontré plus tard, il prend son onglet)."""
        w = self.win
        try:
            if self._busy or dock.isFloating() or dock.isHidden() or not w.isVisible():
                return
        except RuntimeError:                             # panneau ou fenêtre détruits entre-temps
            return
        side = self.side(dock)
        if side is not None and self._program_dropped(dock, side):
            return                                       # (la fenêtre Programme reposée à la main, 07/12)
        if side is None or self._datron(dock) or dock is getattr(w, 'dock_program_text', None):
            return
        w._docks_before_cam = None                       # rangé à la main : fermer la FAO ne le défait pas
        mates = w.tabifiedDockWidgets(dock)
        if not mates or not self.host_ok(mates):
            return
        st, name = self._st(), dock.objectName()
        before = self.split_names()
        st.remove(f'{KEY}/partage/{name}')
        if dock in self.main_group(side):
            st.remove(f'{KEY}/seul/{name}')
            if str(st.value(f'{KEY}/onglet/{name}', '') or '') not in ('', *(m.objectName() for m in mates)):
                st.remove(f'{KEY}/onglet/{name}')
            self._partners_alone(name)                   # ses repérés : leur onglet aussi (27/11)
            self._joined(dock, mates)                    # (Dimensions retenu en onglet)
        else:                                            # avec un panneau rangé à part : ce couple, retenu
            self._partners_alone(name)
            st.setValue(f'{KEY}/onglet/{name}', mates[0].objectName())
            st.remove(f'{KEY}/seul/{name}')
        st.setValue(f'{KEY}/place/{name}', side)
        self._release(before - self.split_names() - {name})   # son repère, plus partagé : son onglet (27/11)

    def _program_dropped(self, dock, side: str) -> bool:
        """`dock` reposé à la souris dans la colonne `side` (demande du 01/12) : la fenêtre Programme elle-même —
        depuis le 07/12, reposée dans des onglets elle y reste (son onglet, comme les autres), la colonne rangée
        (`settle`) — ; le texte du programme reposé dans des onglets ou dans la colonne d'un
        autre — sa colonne à part refaite (`put_text_dock`) — ; un panneau reposé sur l'un d'eux (en onglet avec lui,
        ou dans sa colonne) — il prend son onglet dans le groupe de la colonne d'à côté, plus au-dessus ni au-dessous
        d'un autre. Reposé à la main : la disposition d'avant la FAO n'est plus rendue. Rend vrai si c'était l'un
        d'eux."""
        w = self.win
        dp, text = getattr(w, 'dock_program', None), getattr(w, 'dock_program_text', None)
        own = [m for m in (dp, text) if m is not None and not m.isHidden() and not m.isFloating()
               and self.side(m) == side]
        if not own:
            return False
        try:
            w.layout().activate()                        # les places d'après le dépôt (relecture du round 1235)
        except RuntimeError:
            return False

        def x(d):
            return d.mapTo(w, QPoint(0, 0)).x()
        if dock is dp:
            w._docks_before_cam = None                   # reposée à la main : la disposition d'avant la FAO oubliée
            self._st().remove(PROGRAM_FLOAT_KEY)         # ancrée à la main : plus « détachée »
            self.settle(side)
            return True
        if dock is text:                                 # le texte : jamais en onglet ni sous un autre (sa colonne)
            if dock not in own:
                return False
            prog = getattr(w, 'program_panel', None)
            piled = w.tabifiedDockWidgets(dock) or any(abs(x(b[0]) - x(dock)) <= 2 for b in self.blocks(side)
                                                       if dock not in b)
            if piled and prog is not None:
                w._docks_before_cam = None
                prog._laid = None
                prog.put_text_dock(side)
            return True
        mates = w.tabifiedDockWidgets(dock)
        if not any(m in mates or abs(x(dock) - x(m)) <= 2 for m in own):
            return False
        w._docks_before_cam = None
        self._st().remove(f'{KEY}/partage/{dock.objectName()}')   # reposé à la main : plus rangé par rapport à un autre
        self._take_tab(dock, side)
        if text in own and (text in w.tabifiedDockWidgets(dock) or abs(x(dock) - x(text)) <= 2):
            prog = getattr(w, 'program_panel', None)     # (resté sur le texte, faute de groupe : sa colonne refaite)
            if prog is not None:
                prog._laid = None
                prog.put_text_dock(side)
        return True

    def side(self, dock) -> str | None:
        """'gauche' ou 'droite' : la colonne où le panneau est ancré (celle de son onglet groupe, 03/12) ; None :
        détaché, ou ailleurs."""
        g = self.group_of(dock)
        if g is not None:
            return self.side(g)
        if dock.isFloating():
            return None
        area = self.win.dockWidgetArea(dock)
        return next((s for s, a in AREAS.items() if a == area), None)

    def column(self, side: str) -> list:
        """Les panneaux ancrés dans la colonne `side`, cachés compris (pas ceux d'un onglet groupe : le groupe)."""
        return [d for d in self.docks() if self.side(d) == side and self.group_of(d) is None]

    def in_front(self, dock) -> bool:
        """Le panneau montré est-il devant, dans son groupe d'onglets (pas recouvert par un voisin) ?"""
        return not dock.isHidden() and not dock.visibleRegion().isEmpty()

    def _quiet(self, fn) -> None:
        """`fn` sans que les commandes « Panneau FAO » et « Bibliothèque » réagissent : cacher une colonne ne ferme
        pas l'autre panneau FAO et ne change pas ce qui est retenu pour le prochain lancement. Leurs boutons disent
        ensuite ce qui est montré."""
        was, self._busy = self._busy, True
        try:
            fn()
        finally:
            self._busy = was
        if not self._busy:
            follow = getattr(self.win, 'dock_actions_follow', None)
            if follow is not None:
                follow()
            self.sync()
            # fermés (le texte, la fenêtre Programme) : les largeurs que nous venons de changer, suivies (relecture
            # des rounds 1242 et 1244) — une minuterie à la fois, jamais la fenêtre pas montrée (round 1185)
            if getattr(self, '_win_shown', False) and not getattr(self, '_follow_due', False) \
                    and any(getattr(c, '_vd_base', None) is not None for c in self._closable()):
                self._follow_due = True
                QTimer.singleShot(0, self, self._hidden_follow)

    def busy(self) -> bool:
        return self._busy

    def restored(self, fn):
        """`fn` remet la disposition de la dernière session (au lancement, `restoreState`) ; rend ce que rend `fn`.
        La FAO ouverte, sa palette cachée avec sa colonne ou rangée par l'onglet CAD à la dernière session : remise
        sans que « Panneau FAO » réagisse (`_quiet`) — la palette recachée par la disposition fermait la FAO au tour
        suivant (« Opérations » masqué, le réglage retenu faux, la palette ne revenait plus avec sa colonne ; 10/12).
        Sinon comme avant : la palette fermée dans la session ferme la FAO. Le réglage retenu contredit la session
        (la case des Options changée depuis, un plantage) : la session l'emporte — « FAO : opérations » montré par
        elle : la FAO ouverte ; masqué sans être retenu avec sa colonne : fermée ; le réglage et la commande suivent,
        jamais la FAO à moitié ouverte (relecture du 10/12)."""
        kept = set(getattr(self, '_cad_names', []))
        for side in SIDES:
            kept.update(self._memory(side)[0])
        w = self.win
        cam, paths = getattr(w, 'dock_cam', None), getattr(w, 'dock_paths', None)
        if cam is None or paths is None or cam.objectName() not in kept:
            return fn()
        out = []
        self._quiet(lambda: out.append(fn()))
        on = not paths.isHidden()                        # (masqué et retenu avec sa colonne : le réglage décide)
        if (on or paths.objectName() not in kept) and on != (w.settings.value('vue/panneau_fao', 'false')
                                                             in (True, 'true')):
            w.settings.setValue('vue/panneau_fao', on)
            w.dock_actions_follow()                      # « Panneau FAO » le dit, sans rien déclencher
        return out[0] if out else None

    # --- d'une colonne à l'autre ---------------------------------------------------------------------------------
    def move(self, dock, side: str, remember: bool = True, show: bool = True) -> None:
        """Le panneau ancré dans la colonne `side`, en onglet avec ceux qui y sont déjà (le groupe le plus fourni,
        montré de préférence), et mis devant. `show` faux (au lancement) : rangé sans être montré ni mis devant."""
        if side not in AREAS:
            return
        if self.group_of(dock) is not None:              # dans un onglet groupe (03/12) : rangé sans être montré,
            if not show:                                 # il y reste ; envoyé dans une colonne, il en sort
                return
            self.leave_group(dock, show=True, settle=False)
        prog = getattr(self.win, 'program_panel', None)
        if dock is getattr(self.win, 'dock_program_text', None) and prog is not None:
            self._quiet(lambda: dock.setFloating(False))  # la colonne du texte : collée à celle du programme,
            prog.put_text_dock(side)                     # jamais en onglet
            if show:
                self._quiet(lambda: (dock.setVisible(True), dock.raise_()))
            return
        ov = self.overlay(dock, create=False)
        if ov is not None and ov.active:
            ov.set_active(False)
        there = [d for d in self.column(side) if d is not dock]
        others = [d for d in there if not d.isHidden()] or there
        hidden = dock.isHidden()
        self.win._docks_before_cam = None                # la disposition d'avant la FAO n'est plus à rendre
        front = [d for d in others if self.in_front(d)] if not show else []
        was = self.side(dock)                            # en paire à part (onglets faits à la souris) : l'autre,
        pair = [] if was is None or dock in self.main_group(was) else self.win.tabifiedDockWidgets(dock)   # (27/11)
        group = self.main_group(side, without=dock)      # son onglet dans le groupe de la colonne (demande du 19/11)
        if not group and not [d for d in others if not d.isHidden()]:   # colonne cachée : son groupe
            group = [d for d in there if d.objectName() not in self.placed() and self.host_ok([d])][:1]
        if not group and not self._datron(dock) and not self._beside(side):   # seuls des panneaux passés là pour la
            host = self._host(side, 'droite' if side == 'gauche' else 'gauche', without=dock)   # fenêtre Programme
            group = [host] if host is not None else []   # (06/12) : son onglet avec eux
        # (la fenêtre Programme : son onglet dans le groupe de la colonne, comme les autres — demande du 07/12 ; du
        # 25/11 au 06/12, jamais en onglet ; une colonne vide ou cachée : sa colonne à elle, les panneaux cachés
        # laissés à part — ils reviennent à côté d'elle, dans leurs onglets, quand on remontre la colonne)
        if self._datron(dock) and not [d for d in there if not d.isHidden()]:
            group = []
        # sans groupe, à côté de la colonne Datron seule : sa propre colonne — le dessin et le texte rétrécissent
        # (29/11 : sous la fenêtre Programme, c'était la pile signalée)
        beside = not group and not self._datron(dock) and self._beside(side)

        def do():
            dock.setFloating(False)
            if beside:
                self.win.removeDockWidget(dock)
                self.win.addDockWidget(AREAS[side], dock, Qt.Orientation.Horizontal)
            elif self._datron(dock) and not group:       # la fenêtre Programme sans groupe là : sa colonne à elle,
                self.win.removeDockWidget(dock)          # jamais empilée avec les panneaux déjà là (29/11)
                self.win.addDockWidget(AREAS[side], dock, Qt.Orientation.Horizontal)
            else:
                self.win.addDockWidget(AREAS[side], dock)
            if group:
                self.win.tabifyDockWidget(group[0], dock)
            if show:
                dock.setVisible(True)
                dock.raise_()
            else:
                dock.setVisible(not hidden)
                for d in front:                          # les onglets qui étaient devant le restent
                    d.raise_()
        hold = self._program_mate_width(dock, group)
        joins = show and group and self._datron(dock) and dock not in self.win.tabifiedDockWidgets(group[0])
        self._quiet(do)
        if joins and hold is None:                       # la fenêtre Programme arrive dans des onglets : à sa largeur
            wish = min(dock.sizeHint().width(), self.win.width() // 2)   # (PySide6 6.12 la coupait en deux)
            hold = [(dock, wish)] if dock.width() < wish else None
        self._give_width(dock, hold)
        text = prog.text_dock() if prog is not None and dock is getattr(self.win, 'dock_program', None) else None
        if text is not None and prog.split_wanted():
            prog._laid = None                            # la fenêtre Programme à parties ancrée : son texte refait
            if not text.isHidden():                      # à côté d'elle, pas elle sous leur zone (25/11) ; caché,
                prog.put_text_dock(side)                 # à sa réouverture
        if remember:
            st = self._st()
            before = self.split_names()
            st.setValue(f'{KEY}/place/{dock.objectName()}', side)
            st.remove(f'{KEY}/onglet/{dock.objectName()}')   # envoyé dans une colonne : ni en onglet retenu, ni seul
            st.remove(f'{KEY}/seul/{dock.objectName()}')
            st.remove(f'{KEY}/partage/{dock.objectName()}')  # ni au-dessus ou au-dessous d'un autre
            self._unnote(dock.objectName())                  # ni noté pour revenir ailleurs (05/12)
            if dock is getattr(self.win, 'dock_program', None):
                st.remove(PROGRAM_FLOAT_KEY)             # ancrée : plus « détachée » (01/12)
                if show:                                 # sa dernière colonne (07/12), rangée pendant la session —
                    st.setValue(PROGRAM_LAST_KEY, side)  # jamais cachée (la disposition simple d'un plugin, poste
                    self._program_placed = True          # neuf : rangée sans être montrée)
            if dock.objectName() == 'dims' and group and str(st.value(F2_KEY, '') or '') == 'dessus':
                head = next((d for d in group if d.objectName() == 'layers'), group[0])
                st.setValue(f'{KEY}/onglet/dims', head.objectName())   # poste neuf : son onglet retenu (27/11)
            self._unsplit_from(dock.objectName())        # ni repère de ceux qui l'étaient par rapport à lui : eux, et
            free = before - self.split_names() - {dock.objectName()}   # le sien, reprennent leur onglet ; l'autre
            for m in pair:                               # de sa paire à part, resté seul, aussi
                if not m.isHidden() and not m.isFloating() and not self.win.tabifiedDockWidgets(m):
                    st.remove(f'{KEY}/seul/{m.objectName()}')
                    if str(st.value(f'{KEY}/onglet/{m.objectName()}', '') or '') == dock.objectName():
                        st.remove(f'{KEY}/onglet/{m.objectName()}')
                    free.add(m.objectName())
            self._release(free)
        if show:
            self.settle(side)

    def restore(self) -> None:
        """Au lancement : chaque panneau dans la colonne retenue pour lui, sans le montrer ni le mettre devant ; un
        panneau détaché d'office (le programme machine) aussi, une fois rangé dans une colonne."""
        self._program_keys()                             # (ses réglages d'onglet ou de pile d'avant : retirés, 01/12)
        for d in self.docks():
            want = str(self._st().value(f'{KEY}/place/{d.objectName()}', '') or '')
            if want in AREAS and self.side(d) != want and not (d is getattr(self.win, 'dock_program', None)
                                                              and self.program_detached()):   # (détachée : 01/12)
                self.move(d, want, remember=False, show=False)
        st = self._st()
        self._model_once()                               # (une fois par poste : le modèle du 27/11)
        self._fao_keys_once()                            # (une fois par poste : FAO et Opérations en onglets, 27/11)
        for d in self.docks():                           # seuls d'abord, puis en onglet : comme on les a laissés,
            name = d.objectName()                        # quel que soit l'ordre des panneaux
            if (str(st.value(f'{KEY}/seul/{name}', '')).lower() in ('1', 'true')
                    and not st.value(f'{KEY}/onglet/{name}', '') and self.win.tabifiedDockWidgets(d)):
                self.untab(d, remember=False, show=False)
        for d in self.docks():
            want = str(st.value(f'{KEY}/onglet/{d.objectName()}', '') or '')
            other = next((o for o in self.docks() if o.objectName() == want), None) if want else None
            if other is not None and self.side(other) is not None and self.side(other) == self.side(d) \
                    and not self._program_pair(d, other):   # (avec la fenêtre Programme à parties : plus, 25/11)
                if other not in self.win.tabifiedDockWidgets(d):
                    self.tab_with(d, other, remember=False, show=False)
        # « Au-dessus de / Au-dessous de » : refaits à la première fenêtre montrée (`settle_all` → `_rejoin_all`),
        # entre panneaux montrés — fenêtre jamais montrée, Qt cassait le groupe d'onglets en sortant le repère (28/11)
        self._f2_with_layers()
        self._cad_names = [n for n in str(self._st().value(f'{KEY}/rangees_cad', '') or '').split(',') if n]
        self._settle_due = True                          # les onglets en bas : à la première fois montrée

    def _program_keys(self) -> None:
        """Au lancement (demande du 01/12) : les réglages d'une version d'avant qui mettaient la fenêtre Programme ou
        son texte en onglet ou dans une pile — « En onglet avec », « Sortir des onglets », « Au-dessus de /
        Au-dessous de », eux par rapport à un autre ou un autre par rapport à eux — sont retirés : elle est rangée
        par `place_program` (07/12 : son onglet dans sa colonne). Sa colonne retenue (`place/`) est gardée."""
        st = self._st()
        for name in NOT_PARTNERS:
            for group in ('onglet', 'seul', 'partage'):
                st.remove(f'{KEY}/{group}/{name}')
        for k, target in self._shares().items():
            if target in NOT_PARTNERS:
                st.remove(f'{KEY}/partage/{k}')
        st.beginGroup(f'{KEY}/onglet')
        try:
            tabbed = [k for k in st.childKeys() if str(st.value(k, '') or '') in NOT_PARTNERS]
        finally:
            st.endGroup()
        for k in tabbed:
            st.remove(f'{KEY}/onglet/{k}')

    # --- le modèle du 27/11 : seul à gauche, seul à droite, au-dessus ou au-dessous d'un autre ------------------------
    def _model_once(self) -> None:
        """Une fois par poste (`MODEL_KEY`), avant le rangement du lancement : les réglages d'avant le modèle du 27/11
        sont remis à ce modèle — « Sortir des onglets » (`seul/`) et « En onglet avec » (`onglet/`) retirés : chaque
        panneau qu'ils rangeaient reprend son onglet dans sa colonne. Gardés : « Au-dessus de / Au-dessous de »
        (`partage/`), la colonne de chacun (`place/`), et `onglet/dims` (Dimensions mis dans les onglets sur un poste
        neuf : « Seul à … »). Des réglages retirés : la disposition (celle d'une session) suit à la première fenêtre
        montrée (`_model_layout_once`) ; `MODEL_KEY` vaut 1 jusque-là (réglages remis, disposition à ranger), 2 ensuite
        — comme `FAO_KEYS_KEY` puis `FAO_TABS_KEY`."""
        st = self._st()
        done = str(st.value(MODEL_KEY, '') or '')
        if done in ('1', '2'):
            self._model_due = done == '1'                # (la disposition pas encore rangée : à la fenêtre montrée)
            return
        old = False
        for group in ('seul', 'onglet'):
            st.beginGroup(f'{KEY}/{group}')
            names = list(st.childKeys())
            st.endGroup()
            for n in names:
                if group == 'onglet' and n == 'dims':
                    continue
                st.remove(f'{KEY}/{group}/{n}')
                old = True
        st.setValue(MODEL_KEY, 1 if old else 2)          # rien d'avant : rien à ranger
        self._model_due = old

    def _model_layout_once(self) -> None:
        """À la première fenêtre montrée après `_model_once` (des réglages d'avant retirés) : les panneaux montrés hors
        du groupe d'onglets de leur colonne — seuls ou en paire à part, comme la disposition de la session les remet —
        sans y être rangés (`placed` : au-dessus ou au-dessous d'un autre, Dimensions d'office au-dessus de Calques) y
        reprennent leur onglet. Une colonne rangée côte à côte à la souris est laissée."""
        if not getattr(self, '_model_due', False):
            return
        try:
            if not self.win.isVisible() or self.win.isMinimized():
                return                                   # la fenêtre réduite : à la première fois montrée en grand
        except RuntimeError:
            return
        self._model_due = False
        placed, text = self.placed(), getattr(self.win, 'dock_program_text', None)
        for side in SIDES:
            blocks = [b for b in self.blocks(side) if self.host_ok(b)]
            main = self.main_group(side)
            if len(blocks) < 2 or not main or self._side_by_side(blocks):
                continue
            for b in blocks:
                if set(map(id, b)) == set(map(id, main)):
                    continue
                for d in b:
                    if d.objectName() not in placed and d is not text and not d.isFloating():
                        self.move(d, side, remember=False, show=False)
        self._st().setValue(MODEL_KEY, 2)                # rangé : plus jamais

    def _shares_where(self) -> dict:
        """{panneau : (son repère, 'dessus' | 'dessous')} retenus (« Au-dessus de », « Au-dessous de »)."""
        st = self._st()
        st.beginGroup(f'{KEY}/partage')
        try:
            out = {}
            for k in st.childKeys():
                target, _sep, where = str(st.value(k, '') or '').partition('|')
                out[k] = (target, 'dessus' if where == 'dessus' else 'dessous')
            return out
        finally:
            st.endGroup()

    def _apart(self, dock) -> bool:
        """`dock` est-il montré, ancré, hors de tout groupe d'onglets (sauf la colonne Datron) ?"""
        try:
            if dock.isHidden() or dock.isFloating() or self.group_of(dock) is not None:
                return False                             # (un panneau groupé : dans son groupe, jamais « à part »)
        except RuntimeError:
            return False
        mates = self.win.tabifiedDockWidgets(dock)
        return not (mates and self.host_ok(mates))

    def _alone_block(self, dock) -> bool:
        """`dock` est-il montré, ancré, son propre bloc — pas même un onglet montré seul d'un groupe aux autres
        panneaux cachés (`tabifiedDockWidgets` ne les compte pas ; Qt y ferait un onglet d'un panneau partagé sous lui,
        28/11) ?"""
        return self._apart(dock) and not self._in_tabs(dock)

    def partner(self, dock) -> tuple:
        """('dessus' | 'dessous', autre) : `dock` partage la hauteur de sa colonne avec `autre`, au-dessus ou au-dessous
        de lui — son choix retenu, celui de l'autre vu de son côté (le repère d'un « Au-dessous de » est au-dessus), ou
        Dimensions d'office au-dessus de Calques (poste neuf) ; (None, None) : avec personne. La vraie disposition
        compte (une session remise, un panneau glissé à la souris) : les deux montrés, hors des onglets, et leur ordre
        celui de la colonne — un partenaire masqué ou mis en onglets n'est pas coché au menu. Le premier de
        `partners`."""
        found = self.partners(dock)
        return found[0] if found else (None, None)

    def partners(self, dock) -> list:
        """[('dessus' | 'dessous', autre)] : tous ceux avec qui `dock` partage la hauteur de sa colonne (`partner`) —
        son choix d'abord, puis ceux rangés par rapport à lui (un repère peut en avoir un au-dessus et un au-dessous,
        28/11) ; tous cochés au menu."""
        here = self.side(dock)
        if here is None or self.group_of(dock) is not None or not self._apart(dock):
            return []                                    # (un onglet groupe : `fill_layout`, 03/12)
        by = {d.objectName(): d for d in self.docks()}
        name, shares, out = dock.objectName(), self._shares_where(), []

        def real(other):                                 # au-dessus ou au-dessous de lui, à l'écran
            try:
                self.win.layout().activate()
                up = other.mapTo(self.win, QPoint(0, 0)).y() < dock.mapTo(self.win, QPoint(0, 0)).y()
            except RuntimeError:
                return None
            return 'dessous' if up else 'dessus'
        if name in shares:
            target, where = shares[name]
            other = by.get(target)
            if other is not None and other is not dock and self.side(other) == here and self._apart(other):
                out.append((real(other) or where, other))
        for k, (target, where) in sorted(shares.items()):
            other = by.get(k)
            if target == name and other is not None and other is not dock and self.side(other) == here \
                    and self._apart(other):
                out.append((real(other) or ('dessous' if where == 'dessus' else 'dessus'), other))
        st, layers = self._st(), by.get('layers')
        if not out and name == 'dims' and str(st.value(F2_KEY, '') or '') == 'dessus' \
                and not st.value(f'{KEY}/onglet/dims', '') and layers is not None and not layers.isHidden() \
                and self.side(layers) == here and layers not in self.win.tabifiedDockWidgets(dock):
            out.append(('dessus', layers))
        return out

    def state(self, dock) -> tuple:
        """La disposition du panneau dans le modèle du 27/11 : ('gauche' | 'droite', None) — son onglet dans le groupe
        de cette colonne (ou le seul bloc d'une colonne sans groupe, la colonne Datron) ; ('dessus' | 'dessous',
        autre) — au-dessus ou au-dessous de `autre` (`partner`) ; ('masque', None) ; ('detache', None) ; ('hors',
        None) : dans une colonne, mais rangé autrement (à la souris : seul hors des onglets, en paire à part)."""
        try:
            if dock.isHidden():
                return 'masque', None
            if dock.isFloating():
                return 'detache', None
        except RuntimeError:
            return 'masque', None
        g = self.group_of(dock)                          # dans un onglet groupe (03/12) : ('groupe', le groupe)
        if g is not None:
            return ('masque', None) if g.isHidden() else ('groupe', g)
        here = self.side(dock)
        if here is None:
            return 'hors', None
        where, other = self.partner(dock)
        if other is not None:
            return where, other
        if self._datron(dock) or dock is getattr(self.win, 'dock_program_text', None):
            return here, None
        home = self._notes().get(dock.objectName())
        if home in AREAS and home != here:               # passé dans l'autre colonne pour la fenêtre Programme : la
            return home, None                            # sienne, où il revient (05/12)
        if dock in self.main_group(here) or not self.main_group(here, without=dock):
            return here, None
        return 'hors', None

    def _lonely_targets(self) -> None:
        """Un panneau rangé au-dessus ou au-dessous d'un autre a été masqué : son repère, resté seul hors des onglets,
        y reprend son onglet (demande du 27/11 : jamais un panneau laissé seul sans l'avoir choisi). Le choix du
        panneau masqué est gardé (`partage/`) : remontré, il revient près de son repère (`_rejoin`). Le repère masqué
        lui-même (son partenaire resté) : rien — remontré, il prend son onglet (round 1162)."""
        try:
            if self._busy or self._settling or not self.win.isVisible() or self.win.isMinimized():
                return
        except RuntimeError:
            return
        by = {d.objectName(): d for d in self.docks()}
        shares = self._shares()
        done = set()
        for k, target in shares.items():
            d, t = by.get(k), by.get(target)
            if d is None or t is None or not d.isHidden() or target in done or not self._apart(t) \
                    or self._datron(t) or t is getattr(self.win, 'dock_program_text', None):
                continue
            mine = by.get(shares.get(target, ''))       # encore partagé avec un autre panneau montré : laissé
            if (mine is not None and not mine.isHidden()) or any(
                    o != k and by.get(o) is not None and not by[o].isHidden()
                    for o, x in shares.items() if x == target):
                continue
            side = self.side(t)
            group = self.main_group(side, without=t) if side else []
            if not group:
                continue
            front = [x for x in group if self.in_front(x)]
            self._quiet(lambda g=group[0], x=t, f=front: (self.win.tabifyDockWidget(g, x), x.setVisible(True),
                                                          [m.raise_() for m in f]))
            done.add(target)
            self.settle(side)

    def _left_pile(self, dock) -> None:
        """`dock`, d'une pile (« Au-dessus de / Au-dessous de », qu'il ait choisi ou qu'il soit le repère), vient d'être
        masqué par l'utilisateur (demande du 29/11 : « si on masque un qui partage une pile, le panneau sort de la pile
        et celui qui partageait peut reprendre son propre onglet ») : il n'est plus rangé par rapport à personne, ni
        personne par rapport à lui ; ceux qui ne partagent plus la hauteur avec aucun autre reprennent leur onglet
        (`_release`) — le repère resté seul, ou ceux rangés par rapport à lui. Remontré, il prend son onglet à lui ; la
        pile n'est pas refaite. Remplace la règle du round 1162 (le repère masqué puis remontré : son onglet, son
        partenaire resté à part) et l'attente du 27/11 (le panneau masqué gardait son choix pour revenir)."""
        try:
            if self._busy or self._settling or not dock.isHidden() or dock.isFloating() \
                    or not self.win.isVisible() or self.win.isMinimized():
                return
        except RuntimeError:                             # panneau ou fenêtre détruits entre-temps
            return
        st, name = self._st(), dock.objectName()
        before = self.split_names()
        if name not in before:
            return
        st.remove(f'{KEY}/partage/{name}')
        self._unsplit_from(name)
        st.remove(f'{KEY}/seul/{name}')
        self._release(before - self.split_names() - {name})

    def _rejoin(self, dock) -> bool:
        """`dock`, rangé au-dessus ou au-dessous d'un autre (`partage/`), vient d'être remontré : si son repère a pris
        son onglet pendant qu'il était masqué (`_lonely_targets`), ou lui-même est revenu dans des onglets, il retourne
        au-dessus ou au-dessous de lui (demande du 27/11) — seulement si les deux sont de la même colonne. Rend vrai
        s'il a été replacé."""
        try:
            if self._busy or self._settling or dock.isHidden() or dock.isFloating() or not self.win.isVisible():
                return False
        except RuntimeError:
            return False
        target, _sep, where = str(self._st().value(f'{KEY}/partage/{dock.objectName()}', '') or '').partition('|')
        other = next((d for d in self.docks() if d.objectName() == target), None) if target else None
        if other is None or other is dock or other.isHidden() or other.isFloating() or self.side(other) is None:
            return False
        if self.side(dock) != self.side(other):
            return False                                 # l'un a changé de colonne : la paire n'est pas refaite
        if self._alone_block(dock) and self._alone_block(other):
            return False                                 # déjà à sa place
        self.split_with(dock, other, where != 'dessus', remember=False)
        return True

    def _rejoin_all(self, first: bool = False) -> None:
        """À la première fenêtre montrée : chaque « Au-dessus de / Au-dessous de » retenu refait entre panneaux montrés
        (`_rejoin`) — dans l'ordre des noms, une chaîne et deux panneaux d'un même repère compris (28/11). Un panneau
        caché, ou son repère caché : il attend dans les onglets ; à son retour (ou à celui du repère, `_call_back`), la
        paire se refait. Fenêtre cachée ou réduite : rien (comme `_lonely_targets`). Au lancement (`first`), un panneau
        montré à part dont le repère est caché (la disposition d'une session remise, la FAO fermée) prend son onglet,
        son choix gardé : le repère montré, il revient près de lui — sauf si un panneau montré est rangé par rapport à
        lui (laissé comme il est)."""
        try:
            if not self.win.isVisible() or self.win.isMinimized():
                return
        except RuntimeError:
            return
        shares = self._shares()
        by = {d.objectName(): d for d in self.docks()}
        for name in sorted(shares):
            d = by.get(name)
            if d is not None and not d.isHidden():
                self._rejoin(d)
        if not first:
            return
        for name, target in sorted(shares.items()):
            d, other = by.get(name), by.get(target)
            side = self.side(d) if d is not None else None
            if side is None or other is None or not other.isHidden() or self._datron(d) or not self._alone_block(d) \
                    or self.side(other) != side:
                continue
            if any(t == name and by.get(k) is not None and not by[k].isHidden() for k, t in shares.items()):
                continue
            group = self.main_group(side, without=d)
            if group:                                    # (les onglets de devant le restent, comme `_lonely_targets`)
                front = [x for x in group if self.in_front(x)]
                self._quiet(lambda g=group[0], x=d, f=front: (self.win.tabifyDockWidget(g, x), x.setVisible(True),
                                                              [m.raise_() for m in f]))

    def _call_back(self, dock) -> bool:
        """`dock` vient d'être montré : ceux rangés au-dessus ou au-dessous de lui qui l'attendaient dans les onglets
        (montrés pendant qu'il était caché : au lancement, la FAO fermée…) reviennent près de lui (28/11) ; `dock` ne
        prend alors pas son onglet. Un partenaire resté à part (son repère masqué puis remontré, round 1162) n'est pas
        concerné. Rend vrai si l'un d'eux est revenu."""
        name, back = dock.objectName(), False
        for k, target in sorted(self._shares().items()):
            d = next((x for x in self.docks() if x.objectName() == k), None)
            try:
                if target != name or d is None or d is dock or d.isHidden() or d.isFloating() or self._alone_block(d):
                    continue
            except RuntimeError:
                continue
            back = self._rejoin(d) or back
        return back

    def _release(self, names) -> None:
        """Ceux de `names` qui ne partagent plus la hauteur avec personne — leur partenaire remis en onglet, envoyé
        dans l'autre colonne ou rangé par rapport à un autre — reprennent leur onglet dans le groupe de leur colonne
        (modèle du 27/11 : jamais un panneau laissé seul hors des onglets sans l'avoir choisi). Pas ceux encore rangés à
        part (`placed` : un autre partage, Dimensions d'office au-dessus de Calques, le texte du programme), ni un
        panneau caché (remontré, il prendra son onglet), détaché, déjà en onglets ou de la colonne Datron."""
        try:
            if not names or not self.win.isVisible():
                return
        except RuntimeError:
            return
        placed = self.placed()
        for n in sorted(names):
            d = next((x for x in self.docks() if x.objectName() == n), None)
            try:
                if d is None or n in placed or d.isHidden() or d.isFloating() or self._datron(d) \
                        or self.group_of(d) is not None:
                    continue
            except RuntimeError:                         # panneau détruit entre-temps
                continue
            side = self.side(d)
            mates = self.win.tabifiedDockWidgets(d)
            if side is None or (mates and self.host_ok(mates)):
                continue
            self._take_tab(d, side)

    def set_alone(self, dock, side: str) -> None:
        """« Seul à gauche » / « Seul à droite » (demande du 27/11) : le panneau montré (la FAO ouverte pour ses
        panneaux, comme par le tableau), son onglet dans le groupe d'onglets de cette colonne — plus au-dessus ni
        au-dessous d'un autre (`move`, retenu) ; déjà dans ses onglets mais encore en attente de son repère caché
        (`partage/` gardé, 28/11) : ce choix oublié."""
        if side not in AREAS:
            return
        if dock.isHidden() or dock.isFloating() or self.side(dock) != side:
            self.show_in(dock, side, True)
        if self.state(dock)[0] != side or self._waiting(dock):
            self.move(dock, side)

    def _waiting(self, dock) -> bool:
        """`dock` a un « Au-dessus de / Au-dessous de » retenu (`partage/`) mais attend dans les onglets (son repère
        caché, 28/11) ?"""
        return self._st().contains(f'{KEY}/partage/{dock.objectName()}') and self.state(dock)[0] in SIDES

    # --- FAO et Opérations rendus à leurs onglets, une fois par poste (demande du 27/11) ------------------------------
    def fao_migrated(self) -> bool:
        return str(self._st().value(FAO_TABS_KEY, '')).lower() in ('1', 'true')

    def _fao_keys_once(self) -> None:
        """Avant le rangement du lancement, tant que le poste n'a pas été remis en ordre (`FAO_TABS_KEY`) : ni la
        palette FAO ni les opérations ne restent « sorties des onglets », ni en onglet avec l'une l'autre ou avec un
        panneau sorti des onglets — la paire à part qu'une version d'avant laissait (« En onglet avec » un panneau
        seul). « Au-dessus de / Au-dessous de » (`partage/`), vrai choix, n'est jamais touché. Une seule fois
        (`FAO_KEYS_KEY`) : un choix fait ensuite, la disposition pas encore remise en ordre, est gardé."""
        st = self._st()
        if self.fao_migrated() or str(st.value(FAO_KEYS_KEY, '')).lower() in ('1', 'true'):
            return
        st.setValue(FAO_KEYS_KEY, True)
        alone = {d.objectName() for d in self.docks()
                 if str(st.value(f'{KEY}/seul/{d.objectName()}', '')).lower() in ('1', 'true')}
        for n in FAO_NAMES:
            want = str(st.value(f'{KEY}/onglet/{n}', '') or '')
            if want in FAO_NAMES or want in alone:
                st.remove(f'{KEY}/onglet/{n}')
        for n in FAO_NAMES:
            st.remove(f'{KEY}/seul/{n}')

    def _fao_docks_main(self) -> list:
        w = self.win
        return [d for d in (getattr(w, 'dock_cam', None), getattr(w, 'dock_paths', None)) if d is not None]

    def _fao_layout_once(self) -> None:
        """À la première fenêtre montrée (la disposition de la session remise), tant que le poste n'a pas été remis en
        ordre : la palette FAO et les opérations montrées, hors de leur groupe d'onglets sans « Au-dessus de /
        Au-dessous de », y prennent leur onglet (`move`, retenu). La FAO fermée : à sa première ouverture
        (`fao_opened`). Le réglage n'est écrit qu'une fois ce rangement fait."""
        if self.fao_migrated():
            return
        try:
            if not self.win.isVisible() or self.win.isMinimized():
                self._fao_due = True                     # la fenêtre réduite : à la première fois montrée en grand
                return
        except RuntimeError:
            return
        act = getattr(self.win, 'A', {}).get('cam_panel')
        docks = self._fao_docks_main()
        if not docks or act is None or not act.isChecked() or all(d.isHidden() for d in docks):
            self._fao_due = True                         # FAO fermée (ou rangée par l'onglet CAD) : plus tard
            return
        self._fao_due = not self._fao_tabs(docks)

    def fao_opened(self) -> None:
        """La FAO ouverte (`_toggle_cam_panel`, l'onglet FAO du ruban), un panneau FAO montré (sa colonne rouverte,
        les opérations rouvertes seules, la fenêtre réduite rendue) : le rangement de `_fao_layout_once` s'il
        attendait."""
        if not getattr(self, '_fao_due', False) or self.fao_migrated() or self._busy or self._settling:
            return
        try:
            if not self.win.isVisible() or self.win.isMinimized():
                return
        except RuntimeError:
            return
        docks = self._fao_docks_main()
        if docks and any(not d.isHidden() for d in docks):
            self._fao_due = not self._fao_tabs(docks, settle=True)

    def _fao_tabs(self, docks, settle: bool = False) -> bool:
        """Le rangement : chaque panneau FAO montré hors du groupe d'onglets de sa colonne y prend son onglet ; une
        paire FAO devenue le groupe de la colonne y reçoit les panneaux restés seuls (`regroup` : pas ceux rangés à
        part). Les panneaux rangés par l'utilisateur (`split_names`, `chosen`) sont laissés. Rend vrai, et écrit le
        réglage, si aucun panneau FAO ancré n'a été sauté parce que caché (sa colonne cachée, les opérations fermées
        seules) : sinon, à sa réouverture."""
        skip, sides, waiting = self.split_names() | self.chosen(), set(), False
        for d in docks:
            try:
                if d.isFloating() or d.objectName() in skip or self._datron(d) or self.group_of(d) is not None:
                    continue
                if d.isHidden():
                    waiting = True
                    continue
            except RuntimeError:
                continue
            side = self.side(d)
            if side is None or self._notes().get(d.objectName()) not in (None, side):
                continue                                 # (passé dans l'autre colonne : laissé, `place/` gardé)
            sides.add(side)
            if d not in self.main_group(side) and self.main_group(side, without=d):
                self.move(d, side, remember=True, show=False)
        for side in sides:                               # [Calques] seul + [FAO, Opérations] : tous ensemble
            blocks = self.blocks(side)
            if len(blocks) > 1 and not self._side_by_side([b for b in blocks if self.host_ok(b)]):
                self.regroup([b[0] for b in blocks if len(b) == 1])
        if not waiting:
            self._st().setValue(FAO_TABS_KEY, True)
        for side in sides if settle else ():
            self.settle(side)
        return not waiting

    # --- le groupe d'onglets toujours en bas de la colonne (demande du 19/11) ---------------------------------------
    def placed(self) -> set:
        """Les panneaux rangés à part, hors du groupe d'onglets de leur colonne : sortis des onglets, au-dessus ou
        au-dessous d'un autre (et ce repère), Dimensions au-dessus de Calques d'office (poste neuf)."""
        st = self._st()
        out = self.split_names()
        for d in self.docks():
            if str(st.value(f'{KEY}/seul/{d.objectName()}', '')).lower() in ('1', 'true'):
                out.add(d.objectName())
        if str(st.value(F2_KEY, '') or '') == 'dessus' and not st.value(f'{KEY}/onglet/dims', ''):
            out.add('dims')
        out.add('programme_texte')                      # le texte du programme : sa colonne à part
        return out

    def chosen(self) -> set:
        """Les panneaux que l'utilisateur a lui-même rangés à part — sortis des onglets, mis au-dessus ou au-dessous
        d'un autre (pas ce repère) — et le texte du programme : remontrés, ils restent où ils sont ; tout autre panneau
        remontré prend son onglet dans le groupe (demande du 25/11 : Dimensions d'office au-dessus de Calques, ou le
        repère d'un « Au-dessous de », aussi)."""
        st = self._st()
        out = set(self._shares())
        for d in self.docks():
            if str(st.value(f'{KEY}/seul/{d.objectName()}', '')).lower() in ('1', 'true'):
                out.add(d.objectName())
        out.add('programme_texte')
        return out

    def _datron(self, dock) -> bool:
        """Le panneau est-il de la colonne Datron : le texte du programme, ou la fenêtre Programme — avec des parties
        de plugin (`add_panel(host='programme')`) ou sans, pour toute machine ? Du 01/12 au 06/12, toujours sa colonne
        à lui ; depuis le 07/12, la fenêtre Programme prend son onglet comme les autres (`place_program`), seul le
        texte garde sa colonne à part."""
        w = self.win
        return dock is not None and (dock is getattr(w, 'dock_program_text', None)
                                     or dock is getattr(w, 'dock_program', None))

    def program_detached(self) -> bool:
        """La fenêtre Programme détachée par l'utilisateur (« Détacher seul », le bouton de sa barre) : elle le reste
        (01/12)."""
        return str(self._st().value(PROGRAM_FLOAT_KEY, '')).lower() in ('1', 'true')

    def place_program(self, show: bool = True, origin=None, side: str | None = None) -> bool:
        """La fenêtre Programme qui paraît (demande du 07/12 : « ne pas réagencer les panels dans les colonnes,
        seulement mettre programme à la colonne opposée du panel où j'ai cliqué sur Programme ou bien dans sa dernière
        colonne utilisée ») : cachée, ou détachée sans que l'utilisateur l'ait voulu (d'office avant le 01/12) — dans la
        colonne `side` si elle est donnée (l'œil d'une colonne), sinon dans `program_column(origin)`, en onglet dans le
        groupe d'onglets de cette colonne, devant (`move`) ; une colonne vide ou cachée : sa colonne à elle. Aucun autre
        panneau ne change de colonne, d'onglet ni de pile, les colonnes gardent leur largeur. Déjà montrée dans une
        colonne : rien (mise devant par `MainWindow.show_program`). Détachée par l'utilisateur (`program_detached`), en
        plein écran translucide : rien ; montrée détachée, seulement pour la disposition d'un lancement (`show` faux :
        cachée, rien ; ancrée dans sa colonne retenue). Rend vrai si elle a été rangée.
        Du 01/12 au 06/12 : sa colonne à elle seule, les autres panneaux de ce côté passés dans l'autre colonne."""
        w = self.win
        dp = getattr(w, 'dock_program', None)
        if dp is None or getattr(w, '_program_moving', False) or (dp.isHidden() and not show):
            return False
        ov = self.overlay(dp, create=False)
        if ov is not None and ov.active:
            return False
        if not dp.isFloating() and not dp.isHidden():
            return False                                 # déjà montrée dans une colonne : sans déplacement
        if dp.isFloating() and (self.program_detached() or (show and not dp.isHidden())):
            return False                                 # (montrée détachée : laissée, relecture du round 1235)
        if not show:                                     # montrée détachée d'office au lancement : sa colonne retenue
            want = str(self._st().value(f'{KEY}/place/{dp.objectName()}', '') or '')
            to = want if want in AREAS else 'droite'
        else:
            to = side if side in AREAS else self.program_column(origin)
        held = [(d, n) for s in SIDES for d, n in self._widths(s)]   # les colonnes montrées : leur largeur gardée
        self.move(dp, to, remember=show, show=show)      # (la disposition d'un lancement : rien de retenu)
        if show:
            self._program_placed = True                  # rangée pendant la session : sa fermeture retenue
        keep = []
        for d, n in held:
            if d.isHidden() or d.isFloating():
                continue
            if not dp.isHidden() and dp in w.tabifiedDockWidgets(d):   # la colonne où elle prend son onglet : sa
                keep.append((dp, max(n, dp.minimumSizeHint().width())))   # largeur (au moins la sienne minimale)
            elif self.in_front(d):
                keep.append((d, n))
        held = keep
        if held:
            self._quiet(lambda: w.resizeDocks([d for d, _n in held], [n for _d, n in held], Qt.Orientation.Horizontal))
        if show:
            self._held_widths = held                     # encore une fois, la mise en page passée : son texte mis à
            self._room_soon()                            # côté d'elle, Qt refait les colonnes (`_room_all`)
        return True

    def program_column(self, origin=None) -> str:
        """La colonne où paraît la fenêtre Programme (demande du 07/12) : sa dernière colonne (`PROGRAM_LAST_KEY`),
        sauf si c'est celle du panneau d'où on la demande — elle n'y cache pas le panneau où l'on a cliqué : en face ;
        sans dernière colonne, la colonne d'en face de ce panneau ; sinon sa colonne retenue (`place/`) ; sinon la
        droite. Le panneau d'où on la demande : celui de `origin` (un de ses widgets, le bouton « Programme » du panneau
        FAO) ; sans `origin`, celui qui a le clavier, sinon celui sous la souris (un bouton ne prend pas le clavier au
        clic : le bouton d'un plugin)."""
        from PySide6.QtGui import QCursor
        st, dp = self._st(), getattr(self.win, 'dock_program', None)
        if origin is not None:
            here = self._widget_side(origin, dp)
        else:
            here = self._widget_side(QApplication.focusWidget(), dp) \
                or self._widget_side(QApplication.widgetAt(QCursor.pos()), dp)
        there = ('droite' if here == 'gauche' else 'gauche') if here in AREAS else None
        last = str(st.value(PROGRAM_LAST_KEY, '') or '')
        if last in AREAS:
            return there if last == here else last
        if there is not None:
            return there
        want = str(st.value(f'{KEY}/place/programme', '') or '')
        return want if want in AREAS else 'droite'

    def _widget_side(self, widget, dp=None):
        """La colonne du panneau montré et ancré qui montre `widget` — un panneau d'un onglet groupe : celle du groupe
        (03/12) — ; None : hors d'un panneau de colonne, dans la fenêtre Programme `dp`, détaché ou caché."""
        try:
            docks = self.docks()
            d = widget
            while d is not None:
                if isinstance(d, QDockWidget):
                    if d is dp:
                        return None
                    group = self.group_of(d)
                    if group is not None:                # un panneau d'un onglet groupe : le groupe
                        d = group
                        continue
                    if any(d is k for k in docks):
                        return None if d.isFloating() or d.isHidden() else self.side(d)
                d = d.parentWidget()
        except RuntimeError:                             # panneau détruit entre-temps
            return None
        return None

    def host_ok(self, block) -> bool:
        """Un bloc peut-il accueillir l'onglet d'un autre panneau : pas le texte du programme (sa colonne à part).
        Depuis le 07/12, la fenêtre Programme prend son onglet comme les autres : son groupe en accueille d'autres (du
        25/11 au 06/12 : jamais en onglet par-dessus la fenêtre Programme et ses parties)."""
        text = getattr(self.win, 'dock_program_text', None)
        return not any(m is text for m in block)

    def _beside(self, side: str) -> bool:
        """La colonne Datron (la fenêtre Programme et ses parties) est-elle montrée dans la colonne `side`, seule — pas
        en onglet avec d'autres panneaux montrés (07/12 : leur colonne, sans place du dessin refaite pour elle) ?"""
        dp = getattr(self.win, 'dock_program', None)
        return dp is not None and not dp.isHidden() and self.side(dp) == side and self._datron(dp) \
            and not self.program_tabbed(fresh=False)

    def program_tabbed(self, fresh: bool = True) -> bool:
        """La fenêtre Programme montrée, ancrée, en onglet avec d'autres panneaux montrés (07/12) ? Sa colonne est
        alors la leur : elle garde sa largeur (ni la place du dessin refaite pour elle, ni sa largeur naturelle, ni sa
        largeur d'avant reprise à la réouverture) et son texte reste sous les parties. `fresh` : la mise en page passée
        d'abord (les onglets d'après les derniers changements)."""
        w = self.win
        dp = getattr(w, 'dock_program', None)
        try:
            if dp is None or dp.isHidden() or dp.isFloating():
                return False
            if fresh:
                w.layout().activate()
            return any(not m.isHidden() for m in w.tabifiedDockWidgets(dp))
        except RuntimeError:                             # fenêtre détruite entre-temps
            return False

    def _calm_soon(self) -> None:
        """Une largeur a changé : celles des colonnes relevées au tour suivant, au repos (`_calm_note`) — jamais la
        fenêtre pas montrée (pas de minuterie pendant la destruction des fenêtres, round 1185)."""
        if getattr(self, '_calm_due', False) or not getattr(self, '_win_shown', False):
            return
        self._calm_due = True
        QTimer.singleShot(0, self, self._calm_note)

    def _calm_note(self) -> None:
        """Les largeurs des colonnes au repos : [(panneau de devant, largeur)] (`_program_width_before`, 07/12)."""
        self._calm_due = False
        try:
            self._calm = [(d, n) for s in SIDES for d, n in self._widths(s)]
        except RuntimeError:                             # fenêtre détruite entre-temps
            self._calm = []

    def _program_width_before(self, dock) -> None:
        """Un panneau qui paraît, la fenêtre Programme montrée devant (07/12) : les largeurs des colonnes d'avant que Qt
        ne lui fasse une place (à côté d'elle, prise à elle et à son texte ; relevées au repos, `_calm_note`), rendues
        s'il prend ensuite son onglet avec elle (`_program_mate_width`, qui les consomme) — sinon oubliées deux tours
        plus tard (son `_join_group`, programmé à son Show après ceci, passe d'abord)."""
        w = self.win
        dp = getattr(w, 'dock_program', None)
        try:
            if dp is None or dock is dp or dock is getattr(w, 'dock_program_text', None) or dp.isHidden() \
                    or dp.isFloating() or not self.in_front(dp) or getattr(self, '_dp_before', None) is not None:
                return
            calm = list(getattr(self, '_calm', None) or ())
            if not any(d is dp for d, _n in calm):
                return
            note = self._dp_before = (dock, calm)        # (le panneau avec elles : rendues pour lui seul)
        except RuntimeError:                             # panneau ou fenêtre détruits entre-temps
            return

        def forget():
            if getattr(self, '_dp_before', None) is note:   # (pas celles relevées pour un autre depuis)
                self._dp_before = None
        QTimer.singleShot(0, self, lambda: QTimer.singleShot(0, self, forget))

    def _program_mate_width(self, dock, group):
        """`dock` va prendre son onglet dans `group`, où est la fenêtre Programme montrée (07/12) : les largeurs à
        rendre ensuite (`_give_width`) — [(panneau, largeur)], celles d'avant que le panneau paraisse (la sienne :
        celle de la fenêtre Programme), sinon la largeur de leur colonne à présent ; None : pas avec elle."""
        dp = getattr(self.win, 'dock_program', None)
        try:
            if dp is None or dock is dp or dp.isHidden() or dp.isFloating() or not any(m is dp for m in group or ()):
                return None
            now = next((m for m in group if not m.isHidden() and self.in_front(m)), dp).width()
        except RuntimeError:                             # panneau détruit entre-temps
            return None
        note = getattr(self, '_dp_before', None)
        if note is None or note[0] is not dock:          # (relevées pour un autre panneau : pas les siennes)
            return [(dock, now)]
        self._dp_before = None                           # (consommées : une fois)
        return [(dock if d is dp else d, n) for d, n in note[1] if d is not dock]

    def _give_width(self, dock, held) -> None:
        """`dock`, en onglet avec la fenêtre Programme, devant : les largeurs `held` rendues (Qt gardait à leur colonne
        la largeur des deux colonnes réunies, prise au dessin ou au texte)."""
        try:
            if not held or dock.isHidden() or dock.isFloating():
                return
            held = [(d, n) for d, n in held if not d.isHidden() and not d.isFloating()
                    and (d is dock or self.in_front(d))]
            self._quiet(lambda: self.win.resizeDocks([d for d, _n in held], [n for _d, n in held],
                                                     Qt.Orientation.Horizontal))
        except RuntimeError:                             # panneau détruit entre-temps
            return

    def _in_tabs(self, dock) -> bool:
        """`dock` est-il dans un groupe d'onglets, même seul montré (ses voisins cachés) ? `tabifiedDockWidgets` ne
        compte que les montrés ; la barre d'onglets de Qt le porte encore (vérifié au round 1162 : un panneau partagé
        sous lui y deviendrait alors un onglet)."""
        try:
            import shiboken6
            ptr = int(shiboken6.getCppPointer(dock)[0])
            bars = self.tab_bars()
            return any(int(bar.tabData(i) or 0) == ptr for bar in bars for i in range(bar.count()))
        except (ImportError, TypeError, ValueError, RuntimeError):
            return False

    def _program_pair(self, *docks) -> bool:
        """La fenêtre Programme ou son texte parmi `docks` : une clé `onglet/` d'avant qui les met en onglet n'est pas
        réappliquée au lancement (25/11, avec des parties de plugin ; depuis le 01/12, pour toute machine)."""
        w = self.win
        mine = (getattr(w, 'dock_program', None), getattr(w, 'dock_program_text', None))
        return any(d is not None and d in mine for d in docks)

    def _joined(self, dock, group) -> None:
        """`dock` remontré a pris son onglet : ce qui le rangeait à part ne le ressort pas au lancement suivant — un
        panneau rangé au-dessus ou au-dessous de lui reste à part, seul ; Dimensions d'office au-dessus de Calques
        est retenu en onglet. Un panneau rangé par rapport à lui encore masqué garde son choix (28/11) : remontré, il
        revient près de lui (`_rejoin`) au lieu de rester seul hors des onglets."""
        st, name = self._st(), dock.objectName()
        by = {d.objectName(): d for d in self.docks()}
        for k, target in self._shares().items():
            if target == name and not (by.get(k) is not None and by[k].isHidden()):
                st.remove(f'{KEY}/partage/{k}')
                st.setValue(f'{KEY}/seul/{k}', True)
        if name == 'dims' and str(st.value(F2_KEY, '') or '') == 'dessus' and not st.value(f'{KEY}/onglet/dims', ''):
            other = next((d for d in group if d.objectName() == 'layers'), group[0])
            st.setValue(f'{KEY}/onglet/dims', other.objectName())

    def blocks(self, side: str) -> list:
        """Les blocs montrés de la colonne `side`, de haut en bas : un panneau seul, ou un groupe d'onglets (celui de
        devant d'abord)."""
        col = [d for d in self.column(side) if not d.isHidden()]
        try:
            self.win.layout().activate()                 # les places d'après les derniers changements
        except RuntimeError:
            return []
        seen, out = set(), []
        for d in col:
            if id(d) in seen:
                continue
            group = [d] + [m for m in self.win.tabifiedDockWidgets(d) if m in col and m is not d]
            group.sort(key=lambda m: not self.in_front(m))
            seen.update(id(m) for m in group)
            out.append(group)
        # un onglet de derrière est mis hors de la fenêtre par Qt : la place du bloc est celle du plus bas
        out.sort(key=lambda b: max(m.mapTo(self.win, QPoint(0, 0)).y() for m in b))
        return out

    def main_group(self, side: str, without=None) -> list:
        """Le groupe d'onglets de la colonne : le plus fourni des blocs montrés, sauf un panneau seul rangé à part
        et la colonne Datron, seule ou en onglets (le plus bas à égalité) ; [] : aucun. `without` : un panneau qui n'y
        compte pas."""
        placed = self.placed()
        best = []
        for b in self.blocks(side):
            b = [m for m in b if m is not without]
            # des onglets (même avec un panneau rangé à part d'office, Dimensions avec la FAO), ou un panneau seul
            # que l'utilisateur n'a pas rangé à part
            if b and (len(b) > 1 or b[0].objectName() not in placed) and len(b) >= len(best) and self.host_ok(b) \
                    and not self._exiled(b, side):
                best = b
        return best

    def _exiled(self, block, side: str) -> bool:
        """Le bloc est-il fait de panneaux passés dans la colonne `side` pour la fenêtre Programme (`_notes`,
        05/12) ? Il n'est pas le groupe d'onglets de cette colonne : un panneau d'ici y prendrait son onglet et les y
        retiendrait."""
        notes = self._notes()
        return bool(block) and all(notes.get(m.objectName()) not in (None, side) for m in block)

    def settle(self, side: str) -> bool:
        """Le groupe d'onglets de la colonne mis en bas, sous les panneaux rangés à part, s'il n'y est pas : la
        colonne refaite dans cet ordre, les mêmes devant, les mêmes hauteurs. Rend vrai si elle a été refaite."""
        if side not in AREAS or self._settling:
            return False
        if not self.win.isVisible() or self.win.isMinimized():
            self._settle_due = True                      # les places ne se lisent pas : à la prochaine fois montrée
            return False
        blocks = self.blocks(side)                       # (la fenêtre Programme : un panneau comme les autres, 07/12)
        main = self.main_group(side)
        if not main:                                     # rien que des panneaux passés là pour la fenêtre Programme :
            host = self._host(side, 'droite' if side == 'gauche' else 'gauche')   # leur groupe, en bas aussi (06/12)
            main = next((b for b in blocks if host in b), []) if host is not None else []
        if len(blocks) < 2:
            return False

        def key(b):
            return frozenset(map(id, b))
        # au-dessus du groupe, chaque pile (« Au-dessus de / Au-dessous de », chaînes comprises) dans l'ordre choisi
        # (28/11 : avant, seul le groupe était remis en bas — une pile pouvait se trouver coupée ou à l'envers) ; une
        # colonne sans groupe d'onglets aussi (rien que des panneaux seuls, sans la colonne Datron)
        order = self._stacked([b for b in blocks if key(b) != key(main)]) + ([main] if main else [])
        if [key(b) for b in blocks] == [key(b) for b in order]:
            return False
        if self._side_by_side(blocks):                   # rangés côte à côte à la souris : laissés comme ils sont
            return False
        if not main and not all(len(b) == 1 and self.host_ok(b) for b in blocks):
            return False
        j = 0                                            # le haut de la colonne déjà dans l'ordre : gardé
        while key(blocks[j]) == key(order[j]):
            j += 1
        tail = order[j:-1] if main else order[j:]
        if j and len(order[j - 1]) == 1 and all(len(b) == 1 for b in tail) and not self._in_tabs(order[j - 1][0]):
            return self._lift(order[j - 1][0], [b[0] for b in tail])   # le groupe d'onglets pas touché
        # (l'ancre encore l'onglet montré seul d'un groupe aux autres cachés : Qt y ferait des onglets — refaite)
        heights = [max(1, b[0].height()) for b in order]   # celle de l'onglet de devant
        front = [b[0] for b in order]
        placed = self.placed()
        # les panneaux cachés de la colonne (la FAO fermée…) : leur onglet dans le groupe, pour quand ils reviennent
        asleep = [d for d in self.column(side) if d.isHidden() and d.objectName() not in placed
                  and not self._datron(d)                    # (ni la colonne Datron cachée : `place_program`, 07/12,
                  and self._notes().get(d.objectName()) in (None, side)] if main else []   # ni un passé là, 05/12)

        def do():
            for b in order:
                for d in b:
                    self.win.removeDockWidget(d)
            for b in order:
                self.win.addDockWidget(AREAS[side], b[0], Qt.Orientation.Vertical)
                for d in b[1:]:
                    self.win.tabifyDockWidget(b[0], d)
                for d in b:
                    d.setVisible(True)
            for d in asleep:
                self.win.tabifyDockWidget(main[0], d)
                d.setVisible(False)
            for d in front:
                d.raise_()
            self.win.resizeDocks(front, heights, Qt.Orientation.Vertical)
        self._settling = True
        try:
            self._quiet(do)
        finally:
            self._settling = False
        return True

    def _exile(self, rest: list, side: str) -> None:
        """Les blocs montrés `rest` de la colonne `side`, passés là pour la fenêtre Programme par une version d'avant
        (05/12 au 06/12, notés `exil/`), reviennent dans l'autre colonne, la leur (`_back_home`) : leurs onglets d'avant
        refaits (`_homes`, `_home_blocks`), ceux qui y étaient devant mis devant, plus notés. Les colonnes déjà là et
        celles qui restent gardent leur largeur ; une colonne vide : le premier bloc la fait, à sa largeur d'avant la
        fenêtre Programme (`_vd_free_w`). Un panneau d'une pile choisie (`placed`) garde sa pile, sous le groupe le
        temps que `settle` la remette au-dessus. Leur colonne retenue (`place/`) ne change pas. Depuis le 07/12 plus
        rien ne passe en face : seulement ce retour."""
        w = self.win
        to = 'droite' if side == 'gauche' else 'gauche'
        w.layout().activate()
        homes = getattr(self, '_homes', None) or {}
        placed = self.placed()
        moved = {id(m) for b in rest for m in b}
        fronts = [next((m for m in b if homes.get(m.objectName(), ((), False))[1]), b[0]) for b in rest]
        host = next(iter(self.main_group(to)), None)
        empty = not self.blocks(to)                      # la colonne vide : le premier bloc la fait, à sa largeur
        piles = [b for b in rest if len(b) == 1 and b[0].objectName() in placed]
        tabbed = [b for b in rest if not any(b is p for p in piles)]
        widths = {id(b[0]): next((m._vd_free_w for m in b if getattr(m, '_vd_free_w', None)), b[0].width())
                  for b in rest}                         # (lues avant de les déplacer)
        starter = []                                     # le bloc qui fait la colonne vide : [(tête, largeur)]
        held = self._widths(to) + self._held(side, moved)    # les colonnes déjà là, celles qui restent : leur largeur

        def do():
            nonlocal host
            for b in rest:
                for d in b:
                    w.removeDockWidget(d)

            def put(d):
                # au bas de la colonne — jamais `splitDockWidget` sur un panneau en onglets, qui l'y mettrait en onglet
                # aussi (doc de Qt) : une pile y reste une pile, remise au-dessus du groupe par `settle`
                w.addDockWidget(AREAS[to], d, Qt.Orientation.Vertical)
                if empty and not starter:
                    starter.append((d, widths.get(id(d), d.width())))
                d.setVisible(True)
            for b in tabbed:
                todo = b
                if host is None:                         # pas de groupe là-bas : ce bloc le fait
                    put(b[0])
                    host = b[0]
                    todo = b[1:]
                for d in todo:                           # son onglet dans le groupe (06/12)
                    w.tabifyDockWidget(host, d)
                    d.setVisible(True)
            for b in piles:                              # sa pile, sous le groupe (`settle` la remet au-dessus)
                put(b[0])
            for d in fronts:
                d.raise_()
            docks = [next((m for m in [d] + w.tabifiedDockWidgets(d) if self.in_front(m)), d) for d, _n in held]
            w.resizeDocks(docks + [d for d, _n in starter], [n for _d, n in held] + [n for _d, n in starter],
                          Qt.Orientation.Horizontal)
        self._exiling = True                             # (les largeurs de passage : pas retenues, `_free_width`)
        try:
            self._quiet(do)
        finally:
            self._exiling = False
        for b in rest:
            for d in b:
                self._unnote(d.objectName())             # (de retour dans sa colonne)

    def _host(self, to: str, side: str, without=None):
        """Le panneau de devant du groupe d'onglets de la colonne `to` où prend son onglet un panneau passé là de la
        colonne `side` pour la fenêtre Programme (06/12) : celui des panneaux de cette colonne (`main_group`), sinon le
        plus fourni des blocs de panneaux déjà passés là (le plus haut à égalité ; jamais une pile choisie, `placed`) ;
        None : aucun. `without` : un panneau qui n'y compte pas."""
        group = self.main_group(to, without=without)
        if group:
            return group[0]
        notes, placed = self._notes(), self.placed()
        mates = [[m for m in b if m is not without] for b in self.blocks(to)]
        mates = [b for b in mates if b and self.host_ok(b) and all(notes.get(m.objectName()) == side for m in b)
                 and not (len(b) == 1 and b[0].objectName() in placed)]
        return max(mates, key=len)[0] if mates else None

    def _held(self, side: str, moved: set) -> list:
        """[(panneau, largeur)] : les colonnes de panneaux de `side` qui restent quand les panneaux `moved` (leurs
        `id`) en partent — la fenêtre Programme et son texte mis à part ; un panneau de devant qui part : un des
        onglets qui restent avec lui (06/12)."""
        out = []
        for d, n in self._widths(side):
            if self._datron(d):
                continue
            if id(d) in moved:
                d = next((m for m in self.win.tabifiedDockWidgets(d) if id(m) not in moved and not m.isHidden()), None)
                if d is None:
                    continue
            out.append((d, n))
        return out

    def _home_blocks(self, docks) -> list:
        """Les panneaux `docks`, de retour dans leur colonne (06/12), dans leurs blocs d'avant leur passage (`_homes` :
        les onglets d'un même bloc ensemble, dans leur ordre) ; un panneau sans bloc retenu (une session d'avant) : le
        sien."""
        homes, out, seen = getattr(self, '_homes', None) or {}, [], set()
        for d in docks:
            if id(d) in seen:
                continue
            names = homes.get(d.objectName(), ((), False))[0] or (d.objectName(),)
            b = [m for n in names for m in docks if m.objectName() == n and id(m) not in seen]
            if d not in b:
                b.insert(0, d)
            seen.update(id(m) for m in b)
            out.append(b)
        return out

    def _exiled_tabs(self) -> None:
        """Au lancement (06/12) : les panneaux passés dans l'autre colonne pour la fenêtre Programme par une version
        d'avant — une colonne à eux, à côté de celles qui y sont, remise par la disposition de la session — y prennent
        leur onglet dans le groupe de cette colonne, comme `_exile` les y met désormais : ceux qui étaient devant le
        restent (montrés à la session, ils le sont toujours), la colonne garde sa largeur. Une pile choisie (`placed`)
        est laissée."""
        placed = self.placed()
        homes = getattr(self, '_homes', None)
        if homes is None:
            homes = self._homes = {}
        for side in SIDES:
            main = self.main_group(side)
            if not main:
                continue
            keys = {id(m) for m in main}
            moving = [b for b in self.blocks(side) if not keys & {id(m) for m in b} and self._exiled(b, side)
                      and self.host_ok(b) and not (len(b) == 1 and b[0].objectName() in placed)]
            if not moving:
                continue
            for b in moving:                             # (`blocks` : celui de devant d'abord)
                for m in b:
                    homes[m.objectName()] = (tuple(x.objectName() for x in b), m is b[0])
            held = [(d, n) for d, n in self._widths(side) if not any(d in b for b in moving)]
            front = [b[0] for b in moving]

            def do(main=main, moving=moving, held=held, front=front):
                for b in moving:
                    for d in b:
                        self.win.removeDockWidget(d)
                        self.win.tabifyDockWidget(main[0], d)
                        d.setVisible(True)
                for d in front:
                    d.raise_()
                self.win.resizeDocks([d for d, _n in held], [n for _d, n in held], Qt.Orientation.Horizontal)
            self._quiet(do)

    def _notes(self) -> dict:
        """Les panneaux passés dans l'autre colonne pour la fenêtre Programme (05/12) : nom → leur colonne. Tenus par
        cette fenêtre : une autre (un autre processus, les mêmes réglages) n'efface jamais les siens ; copiés dans
        les réglages (`exil/`) pour le prochain lancement (`_adopt`)."""
        notes = getattr(self, '_exil', None)
        if notes is None:
            notes = self._exil = {}
        return notes

    def _unnote(self, name: str) -> None:
        """Plus noté : retiré des réglages seulement si cette fenêtre le tenait (écrit, ou repris au lancement)."""
        (getattr(self, '_homes', None) or {}).pop(name, None)   # (ses onglets d'avant : plus à refaire, 06/12)
        if self._notes().pop(name, None) is not None:
            self._st().remove(f'{KEY}/exil/{name}')

    def _place_kept(self, dock) -> bool:
        """Sa colonne retenue (`place/`) gardée quand Qt l'ancre ailleurs sans que l'utilisateur l'y range : de retour
        du plein écran translucide (encore actif quand il est ancré de nouveau), ou, avant la fin du lancement, remis
        par la disposition de la session dans l'autre colonne où il était passé pour la fenêtre Programme (05/12)."""
        ov = self.overlay(dock, create=False)
        if ov is not None and ov.active:
            return True
        if self._started:
            return False
        want = str(self._st().value(f'{KEY}/exil/{dock.objectName()}', '') or '')
        return want in AREAS and self.side(dock) not in (None, want)

    def _adopt(self) -> None:
        """Au lancement (le premier `settle_all`, jamais après : une note restée d'avant reprise plus tard ramènerait
        un panneau rangé depuis par l'utilisateur) : les notes d'une session d'avant dont le panneau est encore dans
        l'autre colonne (la disposition rendue) sont reprises ; les autres laissées dans les réglages, sans y toucher
        (celles d'une autre fenêtre ouverte)."""
        st, notes = self._st(), self._notes()
        for d in self.docks():
            try:
                name = d.objectName()
                want = str(st.value(f'{KEY}/exil/{name}', '') or '')
                if want in AREAS and name not in notes and not d.isFloating() and self.side(d) not in (None, want):
                    notes[name] = want
            except RuntimeError:                         # panneau détruit entre-temps
                continue

    def _back_home(self, prog_side) -> None:
        """Les panneaux passés dans l'autre colonne pour la fenêtre Programme (`_notes`, 05/12) reviennent dans la
        leur quand elle n'y est plus montrée (`prog_side` : sa colonne ; None : fermée, détachée, ailleurs) : les
        montrés sortent des onglets de là-bas, leurs onglets d'avant refaits (`_home_blocks`, 06/12), à leur largeur
        (`_exile`) ; un caché, à son retour. Pas tant que leur colonne est cachée par son bouton, ni pendant le plein
        écran translucide d'un panneau (flottant le temps du plein écran : il garde sa note). Détachés, déjà revenus,
        mis dans un onglet groupe : plus notés."""
        if not getattr(self, '_win_shown', False):       # (jamais pendant la destruction des fenêtres, round 1185)
            return
        st, notes = self._st(), self._notes()
        home = {}
        for d in self.docks():
            try:
                want = notes.get(d.objectName())
                if not want:
                    continue
                ov = self.overlay(d, create=False)
                if ov is not None and ov.active:         # en plein écran translucide : laissé tel quel
                    continue
                if want not in AREAS or self.group_of(d) is not None or d.isFloating() \
                        or self.side(d) in (None, want):
                    self._unnote(d.objectName())
                elif want != prog_side and not d.isHidden() and not st.contains(f'{KEY}/cachees/{want}'):
                    home.setdefault(want, []).append(d)
            except RuntimeError:                         # panneau détruit entre-temps
                continue
        if not home:
            self._home_wait = False
            return
        if not getattr(self, '_home_wait', False):       # au tour d'après : la place de la fenêtre Programme fermée
            self._home_wait = True                       # déjà rendue au dessin (`_shrink`, qui sinon prendrait
            QTimer.singleShot(0, self, self._program_check_soon)   # aussi sur eux)
            return
        self._home_wait = False
        for want, docks in home.items():
            # en onglet avec les panneaux de là-bas (06/12) : il en sort, ses onglets d'avant refaits
            blocks = self._home_blocks(docks)
            self._settling = True
            try:
                self._exile(blocks, 'droite' if want == 'gauche' else 'gauche')
            finally:
                self._settling = False
            placed = self.placed()
            if any(len(b) == 1 and b[0].objectName() in placed for b in blocks):
                self.settle(want)                        # une pile revenue : au-dessus du groupe
            for c in self._closable():                   # revenus à côté de la fenêtre Programme fermée : ses
                after = getattr(c, '_vd_after', None)    # voisines, suivies (réglées à la souris : sa largeur
                if c.isHidden() and after is not None:   # retenue oubliée, `_hand_check`)
                    after.update({id(m): m.width() for b in blocks for m in b})

    def _free_width(self, dock) -> None:
        """La largeur d'un panneau ancré tant que la fenêtre Programme n'est pas montrée de son côté (05/12) : celle
        qu'il reprend quand elle l'envoie dans l'autre colonne, puis à son retour (`_exile`). Passé dans l'autre
        colonne : seulement réglé à la souris (la place du dessin ne la change pas). Mis de son côté hors de nos
        fonctions sans que Qt le dise (`addDockWidget` n'émet pas toujours `dockLocationChanged`) : regardé au tour
        suivant (`_program_check`)."""
        try:
            if self._datron(dock) or dock.isHidden() or dock.isFloating() or getattr(self, '_exiling', False):
                return                                   # (changée par nos fonctions ensuite : gardée)
            side = self.side(dock)
            if side is None:
                return
            if self._beside(side):
                if not (self._busy or self._settling):
                    self._program_check_soon()
                return
            notes = self._notes()
            if notes.get(dock.objectName()) and (not self._sep_down or any(
                    notes.get(m.objectName()) is None for m in self.win.tabifiedDockWidgets(dock))):
                return                                   # (en onglet avec ceux de là-bas, 06/12 : leur largeur)
            dock._vd_free_w = dock.width()
        except RuntimeError:                             # panneau ou fenêtre détruits entre-temps
            return

    def _drawing_room(self, side: str) -> None:
        """À côté de la colonne Datron, le dessin réduit sous `DATRON_DRAWING_MIN` : le texte du programme, la colonne
        d'onglets d'à côté, les colonnes de l'autre côté (29/11), puis la fenêtre Programme rétrécissent (jusqu'à leur
        largeur minimale) pour le lui rendre.
        Réglé plus large à la souris : rien (le dessin a déjà sa largeur). Le plan du programme est d'abord replié
        d'office en sa bande, rendu déplié quand la place revient (29/11, un écran de 1920 px : `outline_for_room`).
        Depuis le 07/12 (la fenêtre Programme n'est plus élargie d'office à côté : rien ne pousse plus le dessin sous
        son minimum, Qt l'y tient) : le dessin à son minimum compte comme une place qui manque (`tight`) — aussi quand
        c'est le texte élargi à la main qui l'y a mené — ; replié d'office, le texte rend au dessin la place du plan,
        pas plus (`_vd_fold_room` : sa largeur au repli, moins le plan déplié et plus sa bande ; jamais sous sa
        largeur minimale) — rendre davantage le ferait déplier au passage suivant."""
        w = self.win
        central = w.centralWidget()
        if central is None:
            return
        w.layout().activate()
        lack = DATRON_DRAWING_MIN - central.width()
        prog = getattr(w, 'program_panel', None)
        dp, text = getattr(w, 'dock_program', None), getattr(w, 'dock_program_text', None)
        # le plan seulement quand le texte est dans sa colonne de ce côté : ni fermé, ni détaché (29/11)
        docked = text is not None and not text.isHidden() and not text.isFloating() and self.side(text) == side \
            and text.widget() is getattr(prog, 'viewer', None)
        tight = central.width() <= max(DATRON_DRAWING_MIN, central.minimumSizeHint().width())   # (07/12)
        need = lack if lack > 0 or not tight else 1      # (le dessin tenu à son minimum : la place manque aussi)
        if docked and hasattr(prog, 'outline_for_room') and prog.outline_for_room(need):
            if prog.outline_folded() and getattr(prog, '_auto_folded', False):
                text._vd_fold_room = text.width()        # (sa largeur au repli : la place du plan rendue ensuite)
            w.layout().activate()
            lack = DATRON_DRAWING_MIN - central.width()
            self._room_soon()                            # encore une fois, le texte à sa nouvelle largeur minimale
        elif not docked and hasattr(prog, 'outline_released'):
            prog.outline_released()                      # (replié d'office pour cette place : rendu déplié)
        room = getattr(text, '_vd_fold_room', None) if text is not None else None
        if room is not None and not (docked and prog.outline_folded() and getattr(prog, '_auto_folded', False)):
            text._vd_fold_room = room = None             # (déplié, détaché, fermé : plus rien à rendre)
        if room is not None and tight:                   # replié d'office, le dessin à son minimum : la place du
            from .program_window import OUTLINE_BAND
            band = prog.outline_width() - OUTLINE_BAND
            least = text.minimumSizeHint().width()       # plan rendue au dessin, une fois (07/12 : rien d'autre ne
            if least < room:                             # la reprenait) ; la largeur minimale du texte pas encore
                text._vd_fold_room = None                # refaite après le repli : au passage suivant
                want = max(least, room - band)
                if text.width() > want:
                    w.resizeDocks([text], [want], Qt.Orientation.Horizontal)
                    w.layout().activate()
                    lack = DATRON_DRAWING_MIN - central.width()
        if lack <= 0:
            self._program_grown(side, central.width() - DRAWING_MIN)
            return
        others = [b for b in self.blocks(side) if not any(m is dp or m is text for m in b)]
        low = max((m.minimumSizeHint().width() for b in others for m in b), default=0)   # (la colonne d'à côté)
        far = {}                                         # les colonnes de l'autre côté (29/11, un écran de 1920 px :
        for b in self.blocks('gauche' if side == 'droite' else 'droite'):   # la colonne Datron à gauche avec la
            at = b[0].mapTo(w, QPoint(0, 0)).x()         # palette, « FAO : opérations » à droite) : leur tête, le
            head, least = far.get(at, (b[0], 0))         # minimum de leurs panneaux
            far[at] = (head, max([least] + [m.minimumSizeHint().width() for m in b]))
        steps = [(text, None), (others[0][0] if others else None, low)] + list(far.values()) + [(dp, None)]
        docks, widths = [], []
        for d, least in steps:
            if lack <= 0 or d is None or d.isHidden() or d.isFloating():
                continue
            give = min(lack, d.width() - (least if least is not None else d.minimumSizeHint().width()))
            if give > 0:
                docks.append(d)
                widths.append(d.width() - give)
                lack -= give
        if docks:
            w.resizeDocks(docks, widths, Qt.Orientation.Horizontal)

    def _program_grown(self, side: str, spare: int, asked: bool = False) -> None:
        """La fenêtre Programme plus étroite que sa largeur naturelle (`sizeHint` ; rétrécie faute de place, ou posée
        ainsi par Qt) alors que le dessin a `spare` px de plus que `DRAWING_MIN` : elle la reprend, autant que la place
        le permet (29/11 : sa largeur minimale — une rangée qui passe à la ligne, des parties qui défilent — n'est
        plus celle d'avant, 830 px : sa largeur naturelle reste un minimum tant que la place ne manque pas). Un
        séparateur tiré à la souris : rien pendant ce temps ; sa largeur réglée ainsi par l'utilisateur est retenue
        (`PROGRAM_SET_KEY`, `_program_set_by_hand`) : plus rien d'office, ni au rangement, ni au redimensionnement,
        ni au lancement suivant. En onglet avec d'autres panneaux (07/12) : rien d'office ; `asked` (« Largeur
        naturelle », une commande de l'utilisateur) : leur colonne à sa largeur naturelle quand même."""
        dp = getattr(self.win, 'dock_program', None)
        if spare <= 0 or dp is None or dp.isHidden() or dp.isFloating() or self.side(dp) != side or self._sep_down:
            return
        if self.program_tabbed() and not asked:          # en onglet avec d'autres (07/12) : leur colonne, sa largeur
            return
        if self._st().value(PROGRAM_SET_KEY, False) in (True, 'true'):
            return
        give = min(spare, dp.sizeHint().width() - dp.width())
        if give <= 0:
            return
        docks, widths = [dp], [dp.width() + give]
        for b in self.blocks(side):                      # les autres colonnes de ce côté gardent leur largeur : la
            if dp not in b and not b[0].isHidden():      # place est prise au dessin
                docks.append(b[0])
                widths.append(b[0].width())
        self.win.resizeDocks(docks, widths, Qt.Orientation.Horizontal)

    def _program_set_by_hand(self, dock, ev) -> None:
        """La fenêtre Programme ancrée a changé de largeur pendant qu'un séparateur est tiré à la souris (29/11), le
        bouton gauche enfoncé : réglée par l'utilisateur, retenu (`PROGRAM_SET_KEY`) — `_program_grown` ne l'élargit
        plus d'office ; ramenée à sa largeur naturelle ou plus : le réglage effacé (de nouveau d'office)."""
        if not self._sep_down or dock.isFloating() or dock.isHidden() or self._busy or self._settling:
            return
        if not QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            return                                       # (un appui resté noté, le bouton relâché ailleurs)
        if ev.oldSize().width() > 0 and ev.oldSize().width() != ev.size().width():
            if ev.size().width() >= dock.sizeHint().width():
                self._st().remove(PROGRAM_SET_KEY)
            else:
                self._st().setValue(PROGRAM_SET_KEY, True)

    def _text_floated(self, floating: bool) -> None:
        """Le texte du programme détaché (plan rendu, `_text_released`) ou reposé dans une colonne : la place du
        dessin refaite (`_room_soon`), sans attendre un redimensionnement de la fenêtre."""
        if floating:
            self._text_released()
        elif getattr(self, '_win_shown', False):         # (jamais la fenêtre pas montrée : round 1185)
            self._room_soon()

    def _text_released(self) -> None:
        """Le texte du programme détaché ou fermé (29/11) : le repli d'office du plan ne valait que pour la place du
        dessin à côté de la colonne Datron — rendu déplié (`ProgramPanel.outline_released`) ; replié par
        l'utilisateur, il le reste."""
        if getattr(self, '_busy', False) or getattr(self, '_settling', False):
            return                                       # la colonne Datron se refait (texte retiré puis remis)
        prog = getattr(self.win, 'program_panel', None)
        if prog is not None and hasattr(prog, 'outline_released') and getattr(self, '_win_shown', False):
            try:                                         # (jamais la fenêtre fermée : round 1185)
                prog.outline_released()
            except RuntimeError:                         # fenêtre détruite entre-temps
                pass

    def program_natural_width(self) -> None:
        """« Largeur naturelle » (menu de la fenêtre Programme, 29/11) : le réglage à la souris effacé, la fenêtre
        Programme ancrée rendue à sa largeur naturelle, le dessin gardant `DRAWING_MIN` (comme d'office) — en onglet
        avec d'autres panneaux aussi (07/12 : leur colonne ; demandée, pas d'office)."""
        self._st().remove(PROGRAM_SET_KEY)
        dp, central = getattr(self.win, 'dock_program', None), self.win.centralWidget()
        side = self.side(dp) if dp is not None else None
        if side is not None and central is not None:
            self._program_grown(side, central.width() - DRAWING_MIN, asked=True)
            self._room_soon()

    def _room_soon(self) -> None:
        """La fenêtre redimensionnée (29/11) : la place du dessin à côté de la colonne Datron refaite (`_room_all`),
        une fois, la mise en page passée."""
        timer = getattr(self, '_room_timer', None)
        if timer is None:
            timer = self._room_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(40)
            timer.timeout.connect(lambda: self._room_all())
        timer.start()

    def _room_all(self) -> None:
        """Chaque côté où la colonne Datron est montrée : le dessin garde au moins `DATRON_DRAWING_MIN`."""
        try:
            held, self._held_widths = getattr(self, '_held_widths', None), None   # (une fois, même sans suite)
            if self._busy or self._settling or self.win.isMinimized() or not getattr(self, '_win_shown', False):
                return
            held = [(d, n) for d, n in held or () if not d.isHidden() and not d.isFloating() and self.in_front(d)]
            if held:                                     # la fenêtre Programme parue (07/12) : les autres colonnes à
                self.win.resizeDocks([d for d, _n in held], [n for _d, n in held],   # leur largeur, Qt les ayant
                                     Qt.Orientation.Horizontal)                      # refaites (son texte à côté)
            for side in ('gauche', 'droite'):
                if self._beside(side):
                    self._drawing_room(side)
        except RuntimeError:                             # fenêtre ou panneau détruits entre-temps
            return

    def _stacked(self, rest: list) -> list:
        """Les blocs `rest` (hors du groupe d'onglets, de haut en bas) remis dans l'ordre des piles (28/11) : chaque
        panneau seul rangé au-dessus ou au-dessous d'un autre panneau seul de la colonne (`partage/`) est juste
        au-dessus ou au-dessous de lui — avec ceux rangés par rapport à lui (une chaîne) ; deux panneaux du même côté
        d'un même repère : le plus proche de lui est celui qui y est déjà (le dernier rangé, `split_with` le met contre
        lui). Les piles, et les blocs hors de toute pile, gardent leur ordre (celui de leur premier panneau)."""
        # (indexés par panneau, pas par nom : deux panneaux de plugin du même nom ne se confondent pas)
        single = {id(b[0]): b for b in rest if len(b) == 1}
        by_name = {b[0].objectName(): id(b[0]) for b in rest if len(b) == 1}
        shares = self._shares_where()
        parent = {}
        for n, b in single.items():
            target, where = shares.get(b[0].objectName(), (None, None))
            if target in by_name and by_name[target] != n:
                parent[n] = (by_name[target], where)
        kids: dict = {}
        for b in rest:                                   # (dans l'ordre de la colonne)
            n = id(b[0]) if len(b) == 1 else None
            if n in parent:
                kids.setdefault(parent[n][0], []).append((n, parent[n][1]))

        def root(n):
            seen = {n}
            while n in parent and parent[n][0] not in seen:   # (une boucle, jamais écrite : arrêtée)
                n = parent[n][0]
                seen.add(n)
            return n

        def expand(n, seen):
            seen.add(n)
            mine = [(k, w) for k, w in kids.get(n, []) if k not in seen]
            out = []
            for k, _w in [x for x in mine if x[1] == 'dessus']:
                out += expand(k, seen)
            out.append(single[n])
            for k, _w in [x for x in mine if x[1] == 'dessous']:
                out += expand(k, seen)
            return out
        out, seen = [], set()
        for b in rest:
            n = id(b[0]) if len(b) == 1 else None
            if n is None:
                out.append(b)
            elif n not in seen:
                r = root(n)
                out += expand(r if r not in seen else n, seen)
        return out

    def _lift(self, anchor, docks: list) -> bool:
        """Les panneaux seuls `docks`, sous le groupe d'onglets, remis juste sous `anchor` (seul, au-dessus du groupe) :
        le groupe n'est pas touché (ni caché, ni remontré), ses onglets restent comme ils sont."""
        heights = [max(1, d.height()) for d in docks]

        def do():
            prev = anchor
            for d in docks:
                self.win.removeDockWidget(d)
                self.win.splitDockWidget(prev, d, Qt.Orientation.Vertical)
                d.setVisible(True)
                prev = d
            self.win.resizeDocks(docks, heights, Qt.Orientation.Vertical)
        self._settling = True
        try:
            self._quiet(do)
        finally:
            self._settling = False
        return True

    def _side_by_side(self, blocks: list) -> bool:
        """Deux blocs de la colonne l'un à côté de l'autre (glissés ainsi à la souris) ?"""
        boxes = []
        for b in blocks:
            at = b[0].mapTo(self.win, QPoint(0, 0))
            boxes.append((at.x(), at.y(), at.y() + b[0].height()))
        for i, (xa, ya, za) in enumerate(boxes):
            for xb, yb, zb in boxes[i + 1:]:
                if abs(xa - xb) > 2 and min(za, zb) - max(ya, yb) > 4:
                    return True
        return False

    # --- en onglets dans une colonne (demande du 14/11, soir) ----------------------------------------------------
    def f2_mode(self) -> str:
        """Le rangement d'office de Dimensions et Calques (`F2_KEY`), décidé au premier lancement qui le demande."""
        st = self._st()
        mode = str(st.value(F2_KEY, '') or '')
        if mode not in ('dessus', 'onglet'):
            mode = 'onglet' if any(st.contains(k) for k in USED_KEYS) else 'dessus'
            st.setValue(F2_KEY, mode)
        return mode

    def _f2_with_layers(self) -> None:
        """D'office, sur un poste neuf, Dimensions (F2) au-dessus de Calques, les deux montrés (réponse du 17/11 à la
        question 36 : les panneaux rangés comme à leur création, Calques devant dans son groupe d'onglets) ; sur un poste déjà servi (`USED_KEYS`), dans le même groupe d'onglets
        de leur colonne, Dimensions devant, comme avant. Rien de cela s'ils ont été séparés (« Sortir des onglets »
        sur l'un ou l'autre), si Dimensions est en onglet avec un autre panneau ou s'ils sont dans deux colonnes."""
        st = self._st()
        first = str(st.value(F2_KEY, '') or '') not in ('dessus', 'onglet')
        mode = self.f2_mode()
        # (rangés par rapport à un autre, ou repère d'un autre : la paire est refaite ensuite, à la première fenêtre
        # montrée, si les deux sont montrés — `_rejoin_all`, 28/11 ; avant, Dimensions restait seul hors des onglets)
        if st.value(f'{KEY}/onglet/dims', '') or any(
                str(st.value(f'{KEY}/seul/{n}', '')).lower() in ('1', 'true') for n in ('dims', 'layers')):
            return
        dims = next((d for d in self.docks() if d.objectName() == 'dims'), None)
        layers = next((d for d in self.docks() if d.objectName() == 'layers'), None)
        if dims is None or layers is None:
            return
        if self.side(layers) is None or self.side(dims) != self.side(layers):
            return
        if mode == 'dessus':                             # les panneaux comme créés : Dimensions au-dessus du groupe
            if first and not layers.isHidden():          # de Calques (Bibliothèque, FAO...), Calques devant
                self._quiet(layers.raise_)
            return
        if layers in self.win.tabifiedDockWidgets(dims):
            return
        if self.tab_with(dims, layers, remember=False, show=False) and not dims.isHidden():
            self._quiet(dims.raise_)

    def tab_with(self, dock, other, remember: bool = True, show: bool = True) -> bool:
        """`dock` en onglet avec `other`, dans la colonne de `other` (Dimensions (F2) et Calques, par exemple) ; mis
        devant si `show` (sinon les onglets qui étaient devant le restent). Retenu (`remember`) : au lancement
        suivant, ils se retrouvent ensemble. Rend vrai s'ils partagent un onglet. Choisi (`remember`) avec un panneau
        seul de la colonne : les deux prennent leur onglet dans le groupe d'onglets de la colonne, plutôt qu'une paire
        à part (`_group_to_join`, demande du 27/11)."""
        side = self.side(other)
        if side is None or dock is other or self._datron(dock) or self._datron(other) \
                or self.group_of(dock) is not None or self.group_of(other) is not None:
            return False                                 # (la fenêtre Programme : son onglet par `move`, 07/12)
        group = self._group_to_join(dock, other, side) if remember else []
        if group:
            return self._bring_into_group(dock, other, group, side, show)
        front = [d for d in self.column(side) if self.in_front(d)] if not show else []
        hidden = dock.isHidden()

        def do():
            if self.side(dock) != side:
                dock.setFloating(False)
                self.win.addDockWidget(AREAS[side], dock)
            self.win.tabifyDockWidget(other, dock)
            if show:
                dock.setVisible(True)
                dock.raise_()
            else:
                dock.setVisible(not hidden)
                for d in front:
                    d.raise_()
        self._quiet(do)
        if remember:
            self.win._docks_before_cam = None            # fermer la FAO ne défait pas ce choix
            st = self._st()
            st.setValue(f'{KEY}/onglet/{dock.objectName()}', other.objectName())
            st.remove(f'{KEY}/partage/{dock.objectName()}')
            self._unsplit_from(dock.objectName())
            st.remove(f'{KEY}/seul/{dock.objectName()}')  # `other` sorti de son groupe le reste : au lancement,
                                                          # les « seuls » d'abord, puis ce couple
            st.setValue(f'{KEY}/place/{dock.objectName()}', side)
        if show:
            self.settle(side)
        self.sync()
        return other in self.win.tabifiedDockWidgets(dock)

    def _group_to_join(self, dock, other, side: str) -> list:
        """« En onglet avec › » `other` choisi pour `dock` alors que `other` est seul dans la colonne `side` sans que
        l'utilisateur l'y ait rangé (le repère d'un « Au-dessous de », Dimensions d'office au-dessus de Calques, un
        panneau resté seul) : le groupe d'onglets de la colonne que les deux doivent rejoindre — en faire une paire à
        part partagerait la colonne (demande du 27/11). [] : une paire comme avant — pas de groupe, ou `other` rangé à
        part par l'utilisateur (« Sortir des onglets », « Au-dessus de » : `chosen`, round 1013)."""
        try:
            if dock.isHidden() or other.isHidden() or other.isFloating() or self._datron(dock) \
                    or self.win.tabifiedDockWidgets(other) or not self.host_ok([other]):
                return []
        except RuntimeError:
            return []
        if other.objectName() in self.chosen():
            return []
        return [m for m in self.main_group(side, without=dock) if m is not other]

    def _bring_into_group(self, dock, other, group: list, side: str, show: bool = True) -> bool:
        """`dock` et `other` en onglets dans `group`, le groupe de la colonne `side` (`_group_to_join`) : ni l'un ni
        l'autre n'est plus rangé à part ; un troisième rangé au-dessus ou au-dessous de l'un d'eux reste à part, seul
        (`_partners_alone`, comme `_joined`) ; retenus en onglet avec le panneau de tête du groupe (Calques de
        préférence) pour les lancements suivants. `dock` mis devant si `show`. Rend vrai s'ils partagent un onglet."""
        head = next((m for m in group if m.objectName() == 'layers'), group[0])
        front = [d for d in self.column(side) if self.in_front(d)] if not show else []

        def do():
            for x in (other, dock):
                if x not in self.win.tabifiedDockWidgets(head):
                    if self.side(x) != side:
                        x.setFloating(False)
                        self.win.addDockWidget(AREAS[side], x)
                    self.win.tabifyDockWidget(head, x)
                x.setVisible(True)
            if show:
                dock.raise_()
            else:
                for d in front:
                    d.raise_()
        self._quiet(do)
        self.win._docks_before_cam = None                # fermer la FAO ne défait pas ce choix
        st, pair = self._st(), (dock.objectName(), other.objectName())
        for x in (dock, other):
            name = x.objectName()
            st.setValue(f'{KEY}/onglet/{name}', head.objectName())
            st.remove(f'{KEY}/partage/{name}')
            st.remove(f'{KEY}/seul/{name}')
            self._partners_alone(name, keep=pair)
            st.setValue(f'{KEY}/place/{name}', side)
        if show:
            self.settle(side)
        self.sync()
        return other in self.win.tabifiedDockWidgets(dock)

    def untab(self, dock, remember: bool = True, show: bool = True) -> bool:
        """`dock` sorti de son groupe d'onglets : seul, sous les autres panneaux de sa colonne. Retenu : ni lui, ni
        ceux qui avaient été mis en onglet avec lui, ne s'y retrouvent au lancement suivant. Rend vrai s'il est
        seul."""
        side = self.side(dock)
        group = list(self.win.tabifiedDockWidgets(dock)) if side is not None and self.group_of(dock) is None else []
        if not group:
            return False
        hidden = dock.isHidden()

        def do():
            self.win.removeDockWidget(dock)
            self.win.addDockWidget(AREAS[side], dock, Qt.Orientation.Vertical)
            dock.setVisible(True if show else not hidden)
            if show:
                dock.raise_()
        self._quiet(do)
        if remember:
            self.win._docks_before_cam = None            # fermer la FAO ne défait pas ce choix
            st = self._st()
            st.remove(f'{KEY}/onglet/{dock.objectName()}')
            st.remove(f'{KEY}/partage/{dock.objectName()}')
            self._unsplit_from(dock.objectName())
            for d in self.docks():                       # tous ceux mis en onglet avec lui, même cachés
                if str(st.value(f'{KEY}/onglet/{d.objectName()}', '') or '') == dock.objectName():
                    st.remove(f'{KEY}/onglet/{d.objectName()}')
            st.setValue(f'{KEY}/seul/{dock.objectName()}', True)
        if show:
            self.settle(side)                            # au-dessus du groupe d'onglets, qui reste en bas
        self.sync()
        return not self.win.tabifiedDockWidgets(dock)

    def split_with(self, dock, other, below: bool = True, remember: bool = True, show: bool = True) -> bool:
        """`dock` au-dessous (`below`) ou au-dessus de `other`, dans la colonne de `other` : la colonne partagée en
        hauteur, les deux montrés à la fois (demande du 15/11, 8 h 40). Sous un panneau en onglets (Calques avec la
        Bibliothèque…), `dock` va sous leur groupe ; au-dessus, `other` quitte ses onglets pour venir sous `dock`.
        Retenu (`remember`) pour les lancements suivants. Rend vrai s'ils sont dans la même colonne, hors des onglets
        l'un de l'autre. Depuis le 19/11, sous un panneau en onglets aussi, `other` quitte ses onglets : les deux
        au-dessus du groupe d'onglets, qui reste en bas de la colonne."""
        side = self.side(other)
        if side is None or dock is other or self._datron(dock) or self._datron(other) \
                or not self.groupable(dock) or not self.groupable(other) \
                or self.group_of(dock) is not None or self.group_of(other) is not None:
            return False                                 # (la colonne Datron : jamais dans une pile, 29/11)
        ov = self.overlay(dock, create=False)
        if ov is not None and ov.active:
            ov.set_active(False)                         # du plein écran translucide : de retour d'abord
        front = [d for d in self.column(side) if self.in_front(d)] if not show else []
        hidden = dock.isHidden()
        # `other` déjà hors des onglets (le repère d'un autre, rangé lui-même par rapport à un autre) : laissé à sa
        # place, `dock` juste sous lui ; `settle` met chaque pile dans l'ordre choisi (avant : `other` remis au bas de
        # la colonne, loin de ceux déjà rangés par rapport à lui — 28/11). Pas s'il est encore l'onglet montré seul
        # d'un groupe aux autres panneaux cachés : Qt y ferait de `dock` un onglet (`_alone_block`)
        stay = self._alone_block(other) and not self._datron(other)

        def do():
            first, second = (other, dock) if below else (dock, other)
            shown = not other.isHidden()
            self.win.removeDockWidget(dock)              # hors de ses onglets
            dock.setFloating(False)
            if stay:
                self.win.splitDockWidget(other, dock, Qt.Orientation.Vertical)
                if not below:                            # [X, other, dock, K] → [X, dock, other, K] : sans `settle`
                    self.win.removeDockWidget(other)     # (qui n'y touche pas à côté de la colonne Datron…)
                    self.win.splitDockWidget(dock, other, Qt.Orientation.Vertical)
                    other.setVisible(shown)
                dock.setVisible(True if show else not hidden)
                if show:
                    dock.raise_()
                return
            # les deux remis à neuf : Qt garde sinon un groupe d'onglets d'un seul panneau, où le partage donnerait un
            # onglet (une colonne qui n'a que ce groupe, par exemple)
            self.win.removeDockWidget(other)
            self.win.addDockWidget(AREAS[side], first, Qt.Orientation.Vertical)
            self.win.splitDockWidget(first, second, Qt.Orientation.Vertical)
            other.setVisible(shown)
            dock.setVisible(True if show else not hidden)
            if show:
                dock.raise_()
            else:
                for d in front:
                    d.raise_()
        self._quiet(do)
        if remember:
            self.win._docks_before_cam = None            # fermer la FAO ne défait pas ce choix
            st = self._st()
            before = self.split_names()
            name = dock.objectName()
            st.setValue(f'{KEY}/partage/{name}', f'{other.objectName()}|{"dessous" if below else "dessus"}')
            st.remove(f'{KEY}/onglet/{name}')
            st.remove(f'{KEY}/seul/{name}')
            # ceux rangés par rapport à lui ne le sont plus (leur onglet) ; `other` garde sa place, même au-dessus ou
            # au-dessous d'un troisième : une chaîne (28/11 ; avant, `other` oubliait la sienne). Pas de boucle : si
            # `other` était rangé par rapport à lui (ou à l'un d'eux), c'est défait ici
            self._unsplit_from(name)
            st.setValue(f'{KEY}/place/{name}', side)
            # son repère d'avant, ceux rangés par rapport à lui : plus partagés, leur onglet (27/11)
            self._release(before - self.split_names() - {name, other.objectName()})
        if show:
            self.settle(side)                            # le groupe d'onglets sous eux
        self.sync()
        return self.side(dock) == side and other not in self.win.tabifiedDockWidgets(dock)

    def _shares(self) -> dict:
        """{panneau : son repère} retenus (« Au-dessus de », « Au-dessous de »), repères absents compris."""
        st = self._st()
        st.beginGroup(f'{KEY}/partage')
        try:
            return {k: str(st.value(k, '') or '').partition('|')[0] for k in st.childKeys()}
        finally:
            st.endGroup()

    def _unsplit_from(self, name: str) -> None:
        """Ceux qui étaient rangés au-dessus ou au-dessous de `name` ne le sont plus : il a changé de place."""
        st = self._st()
        for k, target in self._shares().items():
            if target == name:
                st.remove(f'{KEY}/partage/{k}')

    def split_names(self) -> set:
        """Les panneaux partagés en hauteur (retenu) : ceux rangés par rapport à un autre, et leurs repères."""
        out = set()
        for k, target in self._shares().items():
            out.update((k, target))
        return out

    # --- les onglets groupes (demande du 03/12) -------------------------------------------------------------------
    def is_group(self, dock) -> bool:
        """`dock` est-il un onglet groupe (le panneau qui empile ceux d'un groupe) ?"""
        return dock is not None and getattr(dock, '_vd_members', None) is not None

    def group_of(self, dock):
        """L'onglet groupe où est `dock` ; None : dans aucun."""
        g = getattr(dock, '_vd_in_group', None) if dock is not None else None
        try:
            return g if g is not None and any(m is dock for m in g._vd_members) else None
        except (AttributeError, RuntimeError):           # groupe détruit entre-temps
            return None

    def groups(self) -> list:
        return [d for d in self.docks() if self.is_group(d)]

    def members(self, group) -> list:
        """Les panneaux du groupe, de haut en bas."""
        return list(getattr(group, '_vd_members', None) or [])

    def groupable(self, dock) -> bool:
        """`dock` peut-il entrer dans un groupe : ni un onglet groupe, ni la fenêtre Programme ou son texte ?"""
        return dock is not None and not self.is_group(dock) and not self._datron(dock) \
            and dock.objectName() not in NOT_PARTNERS

    def _saved_groups(self) -> dict:
        """{nom du groupe : [noms de ses panneaux, de haut en bas]} retenus."""
        st = self._st()
        st.beginGroup(GROUPS_KEY)
        try:
            return {k: [n for n in str(st.value(k, '') or '').split(',') if n] for k in st.childKeys()}
        finally:
            st.endGroup()

    def _group_save(self, g) -> None:
        self._st().setValue(f'{GROUPS_KEY}/{g.objectName()}', ','.join(m.objectName() for m in self.members(g)))

    def _group_list(self, g) -> None:
        """La liste des panneaux du groupe d'après son contenu (l'ordre du partage)."""
        body = g.widget()
        g._vd_members = [body.widget(i) for i in range(body.count()) if isinstance(body.widget(i), QDockWidget)]

    def _group_titles(self, g) -> None:
        """Le titre du groupe : ceux de ses panneaux (« Calques + Bibliothèque ») ; son libellé court de même."""
        ms = self.members(g)
        title = ' + '.join(full_title(m) for m in ms)
        g.setProperty('vd_titre', title)
        g.setProperty('vd_court', '+'.join(short_title(m) for m in ms))
        bar = getattr(g, '_vd_bar', None)
        if bar is not None:
            bar.title.setText(title)
        self._dress(g)
        self.dress_later()

    def _new_group(self, docks, name=None):
        """Un onglet groupe neuf (pas encore rangé) : un partage vertical pour contenu."""
        used = {d.objectName() for d in self.docks()} | set(self._saved_groups())
        if not name:
            i = 1
            while f'{GROUP_PREFIX}{i}' in used:
                i += 1
            name = f'{GROUP_PREFIX}{i}'
            self._st().remove(f'{NAMES_KEY}/{name}')     # (le nom écrit pour un groupe défait depuis)
        g = QDockWidget(self.win)
        g.setObjectName(name)
        body = QSplitter(Qt.Orientation.Vertical)
        body.setObjectName('groupe_corps')
        body.setChildrenCollapsible(False)
        g.setWidget(body)
        g._vd_members = []
        title = ' + '.join(full_title(m) for m in docks)
        g.setProperty('vd_titre', title)
        g.setProperty('vd_court', '+'.join(short_title(m) for m in docks))
        g.setWindowTitle(title)
        return g

    def _bar_of(self, dock):
        """(barre d'onglets, rang) de l'onglet de `dock` ; (None, -1) : aucun."""
        try:
            bars = self.tab_bars()
        except RuntimeError:
            return None, -1
        for bar in bars:
            for i in range(bar.count()):
                if self.dock_at(bar, i) is dock:
                    return bar, i
        return None, -1

    def _tab_slot(self, dock, leaving=()) -> tuple:
        """(rang de l'onglet de `dock` dans sa barre sans ceux de `leaving`, son nom) : la place qu'un onglet groupe
        prendra."""
        bar, i = self._bar_of(dock)
        if bar is None:
            return -1, dock.objectName()
        gone = sum(1 for k in range(i) if any(self.dock_at(bar, k) is d for d in leaving))
        return i - gone, dock.objectName()

    def _order_prune(self) -> None:
        """L'ordre retenu des onglets (`ORDER_KEY`) sans doublon, ni nom d'un groupe qui n'est plus retenu (relecture
        du round 1277 : un groupe y était ajouté à chaque lancement, un groupe défait y restait)."""
        order, live = self.order(), set(self._saved_groups())
        kept = []
        for n in order:
            if n not in kept and (not n.startswith(GROUP_PREFIX) or n in live):
                kept.append(n)
        if kept != order:
            self._st().setValue(ORDER_KEY, ','.join(kept))

    def _to_slot(self, g, slot, remember: bool = True) -> None:
        """L'onglet du groupe `g` mis au rang `slot` (`_tab_slot` de son repère) ; l'ordre choisi des onglets
        (`ORDER_KEY`) : le groupe au rang du repère, une seule fois, les autres panneaux au leur. Refait au lancement
        (`remember` faux) et déjà dans l'ordre : son rang retenu gardé."""
        index, name = slot
        full = self.order()
        order = [n for n in full if n != g.objectName()]
        if order and (remember or len(order) == len(full)):
            at = order.index(name) if name in order else len(order)
            self._st().setValue(ORDER_KEY, ','.join(order[:at] + [g.objectName()] + order[at:]))
        self.win.layout().activate()
        bar, now = self._bar_of(g)
        if bar is None or index < 0 or order:
            self.order_tabs()
            return
        index = min(index, bar.count() - 1)
        if now != index:
            self._ordering = True                        # pas un onglet glissé (`_tab_dragged`)
            try:
                bar.moveTab(now, index)
            finally:
                self._ordering = False

    def _into_group(self, g, dock, index=None) -> None:
        """`dock` mis dans le contenu du groupe `g` (à la place `index`, sinon en bas) : hors de la fenêtre, sans
        déplacement ni détachement à la souris (sa barre garde ses boutons, nos fonctions le sortent d'abord)."""
        w = self.win
        if dock.isFloating():
            dock.setFloating(False)
        if dock.parentWidget() is w:
            w.removeDockWidget(dock)
        if getattr(dock, '_vd_features', None) is None:
            dock._vd_features = dock.features()
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)   # (sa commande reste active)
        body = g.widget()
        body.insertWidget(body.count() if index is None else index, dock)
        dock._vd_in_group = g
        self._group_list(g)                              # (membre d'abord : ses évènements sont ceux d'un membre)
        allowed = self._member_allowed(dock)             # montré avec le groupe, sauf s'il doit rester caché (la FAO
        self._member_visible(dock, not g.isHidden() and allowed)   # fermée, une autre machine)
        dock._vd_away = not allowed
        if not getattr(dock, '_vd_command_hooked', False):   # sa commande déclenchée : l'utilisateur
            dock._vd_command_hooked = True
            dock.toggleViewAction().triggered.connect(lambda on, d=dock: self._member_command(d, on))

    def _out_of_group(self, g, dock, side, show: bool) -> None:
        """`dock` rendu à la fenêtre : en onglet à côté du groupe (son onglet dans la même barre), montré ou non."""
        w = self.win
        dock._vd_in_group = None
        dock._vd_away = False
        dock.setParent(w)
        w.addDockWidget(AREAS.get(side, AREAS['droite']), dock)
        feats = getattr(dock, '_vd_features', None)
        if feats is not None:
            dock.setFeatures(feats)
            dock._vd_features = None
        if side in AREAS and not g.isFloating():
            w.tabifyDockWidget(g, dock)
        dock.setVisible(show)
        self._group_list(g)

    def make_group(self, docks, at=None, side=None, name=None, remember: bool = True, show: bool = True):
        """Un onglet groupe des panneaux `docks` (de haut en bas) dans la colonne `side` (sinon celle de `at`) : il
        prend l'onglet de `at` (le repère) — dans son groupe d'onglets, sinon dans celui de la colonne —, les autres
        onglets restent tels quels. Un panneau déjà dans un autre groupe en sort d'abord ; ceux qui étaient rangés
        au-dessus ou au-dessous d'eux (`partage/`) reprennent leur onglet. Retenu (`remember`) ; montré et mis devant
        (`show`). Rend le groupe, ou None (moins de deux panneaux)."""
        out = []
        for d in docks:
            if self.groupable(d) and not any(d is o for o in out):
                out.append(d)
        if len(out) < 2:
            return None
        for d in out:
            if self.group_of(d) is not None:
                self.leave_group(d, show=False, settle=False)
            ov = self.overlay(d, create=False)
            if ov is not None and ov.active:
                ov.set_active(False)
        w, st = self.win, self._st()
        if at is None or not any(at is d for d in out):
            at = next((d for d in out if not d.isHidden() and not d.isFloating() and self.side(d) is not None), None)
        if side not in AREAS:
            want = str(st.value(f'{KEY}/place/{name}', '') or '') if name else ''
            side = self.side(at) if at is not None and self.side(at) else want if want in AREAS else 'droite'
        if at is not None and (at.isHidden() or at.isFloating() or self.side(at) != side):
            at = None
        mates = w.tabifiedDockWidgets(at) if at is not None else []
        host = at if mates and self.host_ok(mates) else None
        main = [m for m in self.main_group(side) if not any(m is d for d in out)]
        if host is None and not main and at is None and not any(not d.isHidden() for d in self.column(side)):
            # la colonne cachée (ou sans panneau montré) : son onglet avec ses panneaux cachés, comme un panneau envoyé
            # là (`move`) — à part, la colonne remontrée avait deux groupes d'onglets l'un sur l'autre (09/12)
            placed = self.placed()
            main = [d for d in self.column(side) if not any(d is o for o in out) and not self.is_group(d)
                    and d.objectName() not in placed and self.host_ok([d])][:1]
        # montré s'il a un panneau à montrer — pas un qui doit rester caché (relecture du round 1277)
        visible = any(self._member_allowed(d) and (show or not d.isHidden()) for d in out)
        before, names = self.split_names(), [d.objectName() for d in out]
        slot = self._tab_slot(host, out) if host is not None else None
        g = self._new_group(out, name)
        self.adopt(g)

        def do():
            if host is None and not main and at is None and self._beside(side):
                w.addDockWidget(AREAS[side], g, Qt.Orientation.Horizontal)   # jamais sous la fenêtre Programme
            else:
                w.addDockWidget(AREAS[side], g)
            if host is not None:                         # dans le groupe d'onglets du repère, juste après lui
                w.tabifyDockWidget(host, g)
            elif main:
                w.tabifyDockWidget(main[0], g)
            elif at is not None:                         # seul : sa place, une fois sorti
                w.tabifyDockWidget(at, g)
            g.setVisible(visible)
            for d in out:
                self._into_group(g, d)
            if show:
                g.raise_()
        self._quiet(do)
        self._group_titles(g)
        if slot is not None:                             # à la place de l'onglet du repère, les autres tels quels
            self._to_slot(g, slot, remember)
        if remember:
            w._docks_before_cam = None                   # fermer la FAO ne défait pas ce choix
            for n in names:
                for key in ('partage', 'onglet', 'seul'):
                    st.remove(f'{KEY}/{key}/{n}')
                self._unsplit_from(n)
            st.setValue(f'{KEY}/place/{g.objectName()}', side)
            self._group_save(g)
            self._release(before - self.split_names() - set(names))
        if show:
            self.settle(side)
        self.sync()
        return g

    def group_with(self, dock, other, below: bool = True) -> bool:
        """« Au-dessous de › » (`below`) ou « Au-dessus de › » `other` (demande du 03/12) : `dock` et `other` dans un
        onglet groupe, `dock` au-dessous ou au-dessus de lui — `other` déjà dans un groupe : `dock` y entre, contre lui
        (déjà dans ce groupe : il y change de place). Rend vrai s'ils sont dans le même groupe."""
        if dock is other or not self.groupable(dock) or not self.groupable(other):
            return False                                 # (la fenêtre Programme : jamais dans un groupe, 01/12)
        g = self.group_of(other)
        if g is None:
            g = self.make_group([other, dock] if below else [dock, other], at=other)
            return g is not None and self.group_of(dock) is g
        if self.group_of(dock) not in (None, g):
            self.leave_group(dock, show=False, settle=False)
        ov = self.overlay(dock, create=False)
        if ov is not None and ov.active:
            ov.set_active(False)
        rest = [m for m in self.members(g) if m is not dock]
        at = rest.index(other) + (1 if below else 0)
        before, name = self.split_names(), dock.objectName()
        if self.group_of(dock) is g:                     # dans ce groupe : à sa nouvelle place
            order = rest[:at] + [dock] + rest[at:]
            body = g.widget()
            self._quiet(lambda: ([body.insertWidget(i, m) for i, m in enumerate(order)], g.raise_()))
            self._group_list(g)                          # (devant, comme un panneau qui y entre, 09/12)
        else:
            self._quiet(lambda: (self._into_group(g, dock, at), g.raise_()))
            st = self._st()
            for key in ('partage', 'onglet', 'seul'):
                st.remove(f'{KEY}/{key}/{name}')
            self._unsplit_from(name)
            self._release(before - self.split_names() - {name})
        self.win._docks_before_cam = None
        self._group_titles(g)
        self._group_save(g)
        side = self.side(g)
        if side:
            self.settle(side)
        self.sync()
        return self.group_of(dock) is g

    def add_to_group(self, g, dock) -> bool:
        """`dock` ajouté en bas du groupe `g` (« Groupes › … › Ajouter »)."""
        ms = self.members(g)
        return bool(ms) and self.group_with(dock, ms[-1], below=True)

    def leave_group(self, dock, show: bool = True, settle: bool = True) -> bool:
        """`dock` sorti de son groupe : son onglet à côté du groupe, montré et devant (`show`), sinon masqué. Le groupe
        réduit à un panneau est défait. Rend vrai s'il en est sorti."""
        g = self.group_of(dock)
        if g is None:
            return False
        side = self.side(g)
        show = show and self._member_allowed(dock)       # (pas un panneau qui doit rester caché)
        self._quiet(lambda: self._out_of_group(g, dock, side, show))
        if show:
            self._quiet(dock.raise_)
        if side:
            self._st().setValue(f'{KEY}/place/{dock.objectName()}', side)
        self.win._docks_before_cam = None
        if len(self.members(g)) < 2:
            self.ungroup(g, settle=settle)
        else:
            self._group_titles(g)
            self._group_save(g)
            if settle and side:
                self.settle(side)
        self.sync()
        return True

    def ungroup(self, g, settle: bool = True) -> None:
        """Le groupe défait : ses panneaux reprennent chacun leur onglet à sa place (montrés s'il l'était, le premier
        devant s'il l'était) ; l'onglet groupe disparaît, oublié."""
        if not self.is_group(g):
            return
        ms, side = self.members(g), self.side(g)
        shown = not g.isHidden()
        front = shown and not g.isFloating() and self.in_front(g)

        on = {id(m): shown and self._member_on(m) for m in ms}   # (pas un panneau qui doit rester caché)

        def do():
            for m in reversed(ms):
                self._out_of_group(g, m, side, on[id(m)])
            self.win.removeDockWidget(g)
            if front and ms:
                ms[0].raise_()
        self._quiet(do)
        st = self._st()
        for m in ms:
            if side:
                st.setValue(f'{KEY}/place/{m.objectName()}', side)
        self._docks = [d for d in self._docks if d is not g]
        st.remove(f'{GROUPS_KEY}/{g.objectName()}')
        st.remove(f'{KEY}/place/{g.objectName()}')
        order = self.order()
        if g.objectName() in order:                      # l'ordre retenu l'oublie aussi (relecture du round 1277)
            st.setValue(ORDER_KEY, ','.join(n for n in order if n != g.objectName()))
        g._vd_members = []
        g.removeEventFilter(self)
        g.setParent(None)                                # plus un enfant de la fenêtre : jamais repris (`_adopt_new`)
        g.deleteLater()
        if settle and side:
            self.settle(side)
        self.sync()

    def _groups_restore(self) -> None:
        """Les groupes retenus refaits (au lancement ; un panneau de plugin né plus tard : son groupe complété),
        sans rien montrer ni mettre devant."""
        by = {d.objectName(): d for d in self.docks() if self.groupable(d)}
        for name, names in self._saved_groups().items():
            g = next((d for d in self.docks() if d.objectName() == name and self.is_group(d)), None)
            ms = [by[n] for n in names if n in by and self.group_of(by[n]) in (None, g)]
            if g is None:
                if len(ms) >= 2:
                    want = str(self._st().value(f'{KEY}/place/{name}', '') or '')
                    self.make_group(ms, side=want if want in AREAS else None, name=name, remember=False, show=False)
                continue
            for d in ms:
                if self.group_of(d) is None:
                    have = [m.objectName() for m in self.members(g)]
                    i = names.index(d.objectName())
                    at = len([n for n in names[:i] if n in have])
                    self._quiet(lambda d=d, at=at: self._into_group(g, d, at))
                    self._group_titles(g)

    def _member_event(self, dock, g, ev) -> bool:
        """Un évènement d'un panneau d'un groupe. Caché ou montré d'ailleurs que par son groupe — nos fonctions, la FAO
        fermée ou ouverte, la machine changée, l'onglet CAD — : il reste dans le groupe (relecture du round 1277 : il en
        sortait, le groupe défait et oublié), retenu comme tel (`_vd_away`), et le groupe suit (`group_follow` : caché
        quand plus aucun panneau n'y est montré, remontré avec le premier qui revient). L'utilisateur seul l'en sort :
        sa croix, « Masquer », l'œil (`close`), sa commande déclenchée (`_member_command`)."""
        t = ev.type()
        if t == QEvent.Type.ContextMenu and self._background_menu(dock, ev):
            return True
        if getattr(dock, '_vd_syncing', False):          # montré ou caché avec son groupe : rien
            return False
        if t == QEvent.Type.HideToParent and dock.isHidden():
            dock._vd_away = True
            self._group_follow_soon(g)
        elif t == QEvent.Type.ShowToParent and not dock.isHidden():
            dock._vd_away = False
            if g.isHidden():
                self._group_follow_soon(g)
        return False

    def _member_command(self, dock, on: bool) -> None:
        """La commande d'un panneau d'un groupe déclenchée (`toggleViewAction` : le menu Affichage, l'utilisateur ; Qt
        vient de le montrer ou de le cacher) : caché — il sort du groupe ; montré, le groupe caché — le groupe montré,
        devant."""
        try:
            if self.group_of(dock) is None:
                return
        except RuntimeError:                             # panneau détruit entre-temps
            return
        if on:
            self._member_shown(dock)
        else:
            self._member_hidden(dock)

    def _member_hidden(self, dock) -> None:
        try:
            g = self.group_of(dock)
            if g is not None and dock.isHidden():
                self.leave_group(dock, show=False)
        except RuntimeError:                             # panneau détruit entre-temps
            pass

    def _member_shown(self, dock) -> None:
        try:
            g = self.group_of(dock)
            if g is None:
                return
            dock._vd_away = False
            if not g.isHidden():
                return
        except RuntimeError:
            return
        side = self.side(g)
        if side:
            self.show_in(g, side, True)
        else:
            self._quiet(lambda: (g.setVisible(True), g.raise_()))

    def _group_follow_soon(self, g) -> None:
        """`group_follow` au tour suivant, une fois par groupe ; jamais la fenêtre pas montrée (round 1185 : pas de
        minuterie pendant la destruction des fenêtres) — `settle_all` le fait à la première fois montrée."""
        if not getattr(self, '_win_shown', False) or getattr(g, '_vd_follow_due', False):
            return
        g._vd_follow_due = True
        QTimer.singleShot(0, self, lambda gg=g: self.group_follow(gg))

    def group_follow(self, g, front: bool = False) -> None:
        """Le groupe `g` suit ses panneaux (relecture du round 1277) : plus aucun montré (tous rangés par l'onglet
        CAD, la FAO fermée…) — caché, plus d'onglet vide ; l'un d'eux revenu — montré avec lui (devant s'il l'était, ou
        si `front`), son onglet dans le groupe d'onglets de sa colonne, jamais avec la fenêtre Programme. Déjà montré :
        mis devant si `front`."""
        try:
            g._vd_follow_due = False
            ms = self.members(g)
            if not ms or not any(d is g for d in self._docks):
                return                                   # défait entre-temps
            on, hidden = any(not m.isHidden() for m in ms), g.isHidden()
        except RuntimeError:                             # détruit entre-temps
            return
        if not on and not hidden:
            g._vd_front = self.in_front(g)
            self._quiet(lambda: g.setVisible(False))
        elif on and hidden:
            up = front or getattr(g, '_vd_front', False)
            self._quiet(lambda: (g.setVisible(True), g.raise_() if up else None))
            side, mates = self.side(g), self.win.tabifiedDockWidgets(g)
            if side and not g.isFloating() and not (mates and self.host_ok(mates)):
                self._take_tab(g, side)                  # seul, ou en onglet avec la fenêtre Programme : son onglet
            self._program_check_soon()
        elif on and front:
            self._quiet(g.raise_)

    def _group_event(self, g, ev) -> None:
        """Le groupe masqué ou montré : ses panneaux le sont avec lui (leur commande dit vrai) — montré, pas un panneau
        qui doit rester caché (la FAO fermée, une autre machine, caché d'ailleurs : relecture du round 1277) ; aucun à
        montrer : de nouveau caché (`group_follow`)."""
        t = ev.type()
        if t not in (QEvent.Type.HideToParent, QEvent.Type.ShowToParent):
            return
        on = t == QEvent.Type.ShowToParent
        if on == g.isHidden():
            return
        for m in self.members(g):
            self._member_visible(m, on and (not m.isHidden() or self._member_on(m)))
        if on:
            self._group_follow_soon(g)

    def _member_allowed(self, dock) -> bool:
        """Un panneau d'un groupe peut-il être montré avec lui : pas un panneau FAO la FAO fermée, ni celui d'un plugin
        d'une autre machine (ou dans sa propre fenêtre) ?"""
        w = self.win
        if dock in (getattr(w, 'dock_cam', None), getattr(w, 'dock_paths', None)):
            act = getattr(w, 'A', {}).get('cam_panel')
            if act is not None and not act.isChecked() and not getattr(self, '_started', True):
                # au lancement, la commande pas encore cochée (elle suit à la première fois montrée) : ce qui est
                # retenu — le panneau FAO d'un onglet groupe refait revenait caché, la FAO ouverte (10/12)
                return w.settings.value('vue/panneau_fao', 'false') in (True, 'true')
            return act is None or act.isChecked()
        if dock.objectName().startswith('plugin_'):
            return self._plugin_ok(dock)
        return self.offered(dock)

    def _member_on(self, dock) -> bool:
        """Montré avec son groupe : ni caché d'ailleurs (`_vd_away`), ni à garder caché (`_member_allowed`)."""
        return not getattr(dock, '_vd_away', False) and self._member_allowed(dock)

    @staticmethod
    def _member_visible(m, on: bool) -> None:
        """Un panneau d'un groupe montré ou masqué avec lui ; sa commande (celle du menu de Qt) le dit : le groupe
        caché, Qt ne lui envoie ni `Show` ni `Hide`, qui la tiennent d'habitude à jour."""
        if m.isHidden() == on:
            m._vd_syncing = True
            try:
                m.setVisible(on)
            finally:
                m._vd_syncing = False
        act = m.toggleViewAction()
        if act.isChecked() != on:
            blocked = act.blockSignals(True)
            act.setChecked(on)
            act.blockSignals(blocked)

    def fill_groups_menu(self, m, side: str) -> None:
        """« Groupes » de la fenêtre de la colonne `side` (demande du 03/12) : Nouveau groupe › A › avec B ; pour
        chaque groupe (ceux de cette colonne d'abord) : Ajouter ›, Retirer ›, Défaire le groupe."""
        m.clear()
        for old in m.findChildren(QMenu, options=Qt.FindChildOption.FindDirectChildrenOnly):
            old.deleteLater()                            # les sous-menus d'avant (relecture du round 1277 : gardés)
        m.setToolTipsVisible(True)
        free = [d for d in self.ordered(side) if self.groupable(d) and self.group_of(d) is None]
        new = QMenu(tr('Nouveau groupe'), m)
        new.setObjectName('nouveau_groupe')
        new.setToolTipsVisible(True)
        m.addMenu(new)
        new.menuAction().setEnabled(len(free) > 1)
        for d in free:
            sub = QMenu(full_title(d), new)
            sub.setObjectName(d.objectName())
            new.addMenu(sub)
            for o in free:
                if o is not d:
                    a = sub.addAction(full_title(o))
                    a.setToolTip(tr('Un onglet groupe dans cette colonne : {0} au-dessus de {1}').format(
                        full_title(d), full_title(o)))
                    a.triggered.connect(lambda _=False, x=d, y=o: self.make_group([x, y], at=x, side=side))
        groups = sorted(self.groups(), key=lambda g: self.side(g) != side)
        if groups:
            m.addSeparator()
        for g in groups:
            sub = QMenu(full_title(g), m)
            sub.setObjectName(g.objectName())
            m.addMenu(sub)
            add = QMenu(tr('Ajouter'), sub)
            add.setObjectName('ajouter')
            sub.addMenu(add)
            add.menuAction().setEnabled(bool(free))
            for d in free:
                add.addAction(full_title(d)).triggered.connect(lambda _=False, x=d, gg=g: self.add_to_group(gg, x))
            out = QMenu(tr('Retirer'), sub)
            out.setObjectName('retirer')
            sub.addMenu(out)
            for d in self.members(g):
                out.addAction(full_title(d)).triggered.connect(lambda _=False, x=d: self.leave_group(x))
            a = sub.addAction(tr('Défaire le groupe'))
            a.setObjectName('defaire_groupe')
            a.triggered.connect(lambda _=False, gg=g: self.ungroup(gg))

    # --- la fenêtre Programme jamais dans une colonne partagée (demande du 03/12) ----------------------------------
    def _program_check_soon(self) -> None:
        if getattr(self, '_program_due', False) or not getattr(self, '_win_shown', False):
            return
        self._program_due = True
        QTimer.singleShot(0, self, self._program_check)

    def _program_check(self) -> None:
        """Du 03/12 au 06/12 : la fenêtre Programme laissée dans une colonne partagée en sortait, les autres panneaux
        de son côté passés dans l'autre colonne. Depuis le 07/12 (« ne pas réagencer les panels dans les colonnes »),
        elle prend son onglet comme les autres : seuls les panneaux passés en face par la version d'avant (`_notes`)
        reviennent dans leur colonne quand elle n'y est plus (`_back_home`) ; jamais dans une pile — reposée à la
        souris au-dessus ou au-dessous d'un panneau (ou un panneau reposé sur elle) : son onglet avec lui, rien d'autre
        ne bouge (`_program_pile`). Regardé à chaque changement hors de nos fonctions (`_changed`), la fenêtre
        montrée ; rien en plein écran translucide."""
        self._program_due = False
        w = self.win
        try:
            dp = getattr(w, 'dock_program', None)
            if not self._started or self._busy or self._settling or not w.isVisible() or w.isMinimized() \
                    or getattr(w, '_program_moving', False):
                return
            ov = self.overlay(dp, create=False) if dp is not None else None
            if ov is not None and ov.active:
                return
            side = None if dp is None or dp.isHidden() or dp.isFloating() else self.side(dp)
            self._back_home(side)
            under = self._program_pile(dp, side) if side is not None else None
            if under is None:
                self._shared_wait = False
                return
            if not getattr(self, '_shared_wait', False):  # au tour d'après : les regards déjà programmés d'abord
                self._shared_wait = True                  # (un panneau reposé à la souris, `_hand_docked`)
                QTimer.singleShot(0, self, self._program_check_soon)
                return
            self._shared_wait = False
        except RuntimeError:                             # fenêtre détruite entre-temps
            return
        self._quiet(lambda: (w.tabifyDockWidget(under, dp), dp.setVisible(True), dp.raise_()))
        self.settle(side)

    def _program_pile(self, dp, side: str):
        """Le panneau de devant d'un bloc montré au-dessus ou au-dessous de la fenêtre Programme seule dans son bloc
        (à sa place dans la colonne `side` : une pile, 07/12), sinon None. En onglet dans un groupe, la pile de la
        colonne est celle des autres panneaux : laissée. Son texte n'en est pas un."""
        w = self.win
        text = getattr(w, 'dock_program_text', None)
        if any(not m.isHidden() for m in w.tabifiedDockWidgets(dp)):
            return None
        at = dp.mapTo(w, QPoint(0, 0)).x()
        for b in self.blocks(side):
            if dp in b or text in b:
                continue
            for m in b:
                if not m.isHidden() and self.in_front(m) and abs(m.mapTo(w, QPoint(0, 0)).x() - at) <= 2:
                    return m
        return None

    # --- la fenêtre d'une colonne (clic droit sur son bouton) ------------------------------------------------------
    def show_panel(self, side: str, button=None):
        """La fenêtre de la colonne `side`, sous son bouton (ou au milieu de la fenêtre) ; rouverte si elle l'était."""
        if side not in AREAS:
            return None
        import time
        shut, self._panel_shut = getattr(self, '_panel_shut', None), None
        if button is not None and shut is not None and shut[0] == side and time.monotonic() - shut[1] < 0.4:
            return None                                  # fermée à l'instant par l'appui sur ce même bouton
        old = self._panels.pop(side, None)
        if old is not None:
            try:
                old.close()
                old.deleteLater()
            except RuntimeError:                         # déjà détruite
                pass
        p = self._panels[side] = ColumnPanel(self, side)
        p.adjustSize()
        if button is not None:
            at = button.mapToGlobal(QPoint(button.width() - p.width(), button.height()))
        else:
            at = self.win.mapToGlobal(self.win.rect().center() - p.rect().center())
        screen = self.win.screen().availableGeometry() if self.win.screen() is not None else None
        if screen is not None:
            at.setX(max(screen.left(), min(at.x(), screen.right() - p.width())))
            at.setY(max(screen.top(), min(at.y(), screen.bottom() - p.height())))
        p.move(at)
        p.clamp()                                        # dans l'écran où elle est (celui du bouton)
        p.show()
        p.raise_()
        return p

    def panel(self, side: str):
        """La fenêtre de la colonne `side` si elle est ouverte."""
        p = self._panels.get(side)
        try:
            return p if p is not None and p.isVisible() else None
        except RuntimeError:
            return None

    def _join_group(self, dock) -> bool:
        """Un panneau masqué vient d'être montré hors de nos fonctions (son bouton, sa commande, le menu de Qt) : son
        onglet dans le groupe d'onglets de sa colonne, comme par l'œil de la fenêtre de la colonne — jamais empilé avec
        un autre panneau (demande du 23/11). Laissé où il est : détaché, rangé à part par l'utilisateur
        (« Au-dessus de », « Au-dessous de », sorti des onglets : `chosen`), déjà en onglet, ou seul groupe de sa
        colonne ; déjà en onglet, il est mis devant. Depuis le 27/11, rangé au-dessus ou au-dessous d'un autre dont la
        place a changé pendant qu'il était masqué : il y revient (`_rejoin`). Rend vrai s'il a été mis en onglet."""
        try:
            if self._busy or self._settling or dock.isHidden() or dock.isFloating() or not self.win.isVisible():
                return False
        except RuntimeError:                             # panneau ou fenêtre détruits entre-temps
            return False
        dock._vd_join_due = False                        # (regardé : le regard programmé à son Show n'a plus lieu)
        side = self.side(dock)
        if side is None or dock is getattr(self.win, 'dock_program_text', None) or self.group_of(dock) is not None:
            return False
        if dock.objectName() in self.chosen():
            self._rejoin(dock)                           # rangé à part : de retour près de son repère (27/11)
            self._call_back(dock)                        # (le milieu d'une chaîne : ceux qui l'attendaient aussi)
            return False
        if self._call_back(dock):                        # ceux qui l'attendaient : près de lui (28/11)
            return False
        return self._take_tab(dock, side)

    def _take_tab(self, dock, side: str) -> bool:
        """`dock`, montré dans la colonne `side`, y prend son onglet dans le groupe d'onglets (demande du 25/11) : déjà
        dans des onglets, il est mis devant ; depuis le 07/12, le groupe peut être celui de la fenêtre Programme (sa
        colonne rendue à sa largeur d'avant, `_program_mate_width`) ; sans groupe d'onglets, il forme son propre bloc —
        seuls des panneaux passés là pour la fenêtre Programme par une version d'avant : son onglet avec eux (06/12).
        La fenêtre Programme et son texte ne sont pas déplacés ici (`place_program`). Qt ne compte que les panneaux
        montrés dans `tabifiedDockWidgets` (vérifié au round 1162). Rend vrai s'il a été mis en onglet."""
        w = self.win
        if self.group_of(dock) is not None:              # dans un onglet groupe : il y reste (03/12)
            return False
        if self._datron(dock):                           # la fenêtre Programme, son texte : laissés où ils sont (la
            return False                                 # fenêtre Programme paraît par `place_program`, 07/12)
        mates = w.tabifiedDockWidgets(dock)
        if mates and self.host_ok(mates):                # déjà dans des onglets : mis devant, puisque montré
            self._quiet(dock.raise_)
            return False
        home = self._notes().get(dock.objectName())
        if home is not None and home != side:            # passé là pour la fenêtre Programme (05/12) : son onglet
            to = self._host(side, home, without=dock)    # dans le groupe d'ici (06/12), sinon avec ceux passés là
            if to is None:
                return False
            self._quiet(lambda: (w.tabifyDockWidget(to, dock), dock.setVisible(True), dock.raise_()))
            return dock in w.tabifiedDockWidgets(to)
        group = self.main_group(side, without=dock)
        if not group and not self._beside(side):         # seuls des panneaux passés là pour la fenêtre Programme
            to = self._host(side, 'droite' if side == 'gauche' else 'gauche', without=dock)   # (06/12) : son onglet
            group = [to] if to is not None else []       # avec eux, jamais empilé ni à côté
        if group:
            hold = self._program_mate_width(dock, group)
            self._quiet(lambda: (w.tabifyDockWidget(group[0], dock), dock.setVisible(True), dock.raise_()))
            self._give_width(dock, hold)
            self._joined(dock, group)
            self.settle(side)                            # le groupe d'onglets toujours en bas
            return dock in w.tabifiedDockWidgets(group[0])
        if self._beside(side):                           # à côté de la colonne Datron : sa colonne à lui, que les
            self.settle(side)                            # suivants rejoignent en onglets — jamais empilé avec elle
            return False                                 # (29/11)
        if mates:                                        # en onglet avec la colonne Datron cachée : son propre bloc

            def own():
                w.removeDockWidget(dock)
                w.addDockWidget(AREAS[side], dock, Qt.Orientation.Vertical)
                dock.setVisible(True)
                dock.raise_()
            self._quiet(own)
        return False

    def regroup(self, docks, front=None, tabs=None) -> int:
        """Les panneaux `docks`, remontrés ensemble par nos fonctions (la colonne rouverte, la FAO rouverte par son
        onglet ou refermée, la disposition d'un lancement) : chacun resté seul hors des onglets sans y avoir été rangé
        (« Au-dessus de », « Au-dessous de », sorti des onglets, Dimensions d'office au-dessus de Calques : `placed`)
        prend son onglet dans le groupe de sa colonne, comme un panneau remontré seul (demande du 25/11). Rangé
        au-dessus ou au-dessous d'un autre : de retour à sa place (`_rejoin`, 27/11). `front`, `tabs` (la colonne
        rouverte : les panneaux devant et les groupes d'onglets retenus quand elle a été cachée) : un reste de groupe
        d'une fois d'avant rejoint aussi le groupe (`_merge_blocks`, 12/12). Rend le nombre de panneaux mis en
        onglet."""
        try:
            if not self.win.isVisible() or self.win.isMinimized():
                return 0
        except RuntimeError:
            return 0
        placed, n, shares = self.placed(), 0, self._shares()
        for d in docks:
            try:
                if self.group_of(d) is not None:         # dans un onglet groupe : il y reste (03/12)
                    continue
                if d.objectName() in shares and not d.isHidden():
                    self._rejoin(d)                      # « Au-dessus de / Au-dessous de » : à sa place (27/11)
                    self._call_back(d)
                    continue
                if not d.isHidden() and not d.isFloating() and self._call_back(d):
                    continue                             # ceux qui l'attendaient : près de lui (28/11)
                if d.isHidden() or d.isFloating() or d.objectName() in placed or self._datron(d):
                    continue
            except RuntimeError:                         # panneau détruit entre-temps
                continue
            side = self.side(d)
            mates = self.win.tabifiedDockWidgets(d)
            if side is None or (mates and self.host_ok(mates)):
                continue
            n += bool(self._take_tab(d, side))
        return n + (self._merge_blocks(docks, front, tabs or []) if front is not None else 0)

    def _tabs_memory(self, side: str) -> list:
        """Les groupes d'onglets retenus quand la colonne `side` a été cachée : [[noms]] (`_tabs_kept`, 12/12)."""
        raw = str(self._st().value(f'{KEY}/cachees_onglets/{side}', '') or '')
        return [[n for n in g.split(',') if n] for g in raw.split(';') if g]

    def _tabs_kept(self, side: str, still) -> str:
        """La colonne `side` va être cachée : ses blocs montrés, et les groupes retenus d'une fois d'avant où reste un
        panneau encore caché avec elle (`still`) — « a,b;c,d,e » (12/12)."""
        now = [[d.objectName() for d in b] for b in self.blocks(side)]
        old = [g for g in self._tabs_memory(side) if set(g) & set(still)]
        return ';'.join(','.join(g) for g in now + old if g)

    def _merge_blocks(self, docks, front, tabs) -> int:
        """La colonne rouverte, ses panneaux `docks` remontrés ensemble : Qt rend chacun à ses onglets d'avant. Un bloc
        d'au moins deux panneaux, tous revenus là, dont aucun n'était devant quand la colonne a été cachée (`front`) —
        déjà cachés à ce moment-là, retenus d'une fois d'avant — et dont le groupe retenu (`tabs`) a perdu un panneau,
        montré depuis dans un autre bloc de la colonne (Dimensions passé en onglet avec la fenêtre Programme), est un
        reste de groupe : il rejoint le groupe d'onglets de la colonne — celui de la fenêtre Programme en onglets avec
        d'autres (07/12), sinon le plus fourni des autres blocs ; son panneau de devant le reste. Laissés : un groupe
        retenu entier (une paire faite à la souris, au-dessus ou à côté du groupe ; relecture du 13/12), les blocs
        montrés quand la colonne a été cachée, un panneau rangé à part par l'utilisateur (`chosen`, `placed`), la
        colonne Datron. Avant (12/12), la colonne revenait en deux blocs. Rend le nombre de panneaux mis en onglet."""
        w, n = self.win, 0
        back = {id(d) for d in docks}
        keep = self.placed() | self.chosen()
        dp = getattr(w, 'dock_program', None)
        for side in SIDES:
            blocks = self.blocks(side)
            shown = {m.objectName() for b in blocks for m in b}

            def rest_of_group(b):                        # son groupe retenu a un panneau montré ailleurs à présent
                names = {m.objectName() for m in b}
                return any(names <= set(g) and (set(g) - names) & shown for g in tabs)
            stale = [b for b in blocks if len(b) > 1 and not any(m.objectName() in front for m in b)
                     and all(id(m) in back and m.objectName() not in keep and not self._datron(m)
                             and not self.is_group(m) for m in b)
                     and self.host_ok(b) and not self._exiled(b, side) and rest_of_group(b)]
            if len(blocks) < 2 or not stale:
                continue
            ids = {id(m) for b in stale for m in b}
            rest = [b for b in blocks if not ids & {id(m) for m in b} and self.host_ok(b)
                    and not self._exiled(b, side) and not all(self._datron(m) for m in b)
                    and (len(b) > 1 or b[0].objectName() not in keep)]
            target = next((b for b in rest if len(b) > 1 and any(m is dp for m in b)), None)
            for b in rest if target is None else ():     # le plus fourni, le plus bas à égalité (comme `main_group`)
                if target is None or len(b) >= len(target):
                    target = b
            if target is None:
                continue
            ahead = [m for m in target if self.in_front(m)]

            def do(head=target[0], loose=stale, ahead=ahead):
                for b in loose:
                    for d in b:
                        w.tabifyDockWidget(head, d)
                        d.setVisible(True)
                for d in ahead:
                    d.raise_()
            self._quiet(do)
            n += sum(len(b) for b in stale)
        return n

    def show_in(self, dock, side: str, on: bool) -> None:
        """L'œil de la fenêtre d'une colonne : `dock` montré dans la colonne `side` (la FAO ouverte pour ses
        panneaux), ou retiré (fermé)."""
        if not on:
            self.close(dock)
            return
        g = self.group_of(dock)                          # dans un onglet groupe montré de ce côté : le groupe montré
        w = self.win                                     # (03/12) ; de l'autre côté : il en sort (`move`)
        act = getattr(w, 'A', {}).get('cam_panel')
        if g is not None and self.side(g) == side:
            dock._vd_away = False                        # demandé : montré avec lui — la FAO ouverte pour un panneau
            if dock in (getattr(w, 'dock_cam', None), getattr(w, 'dock_paths', None)) and act is not None \
                    and not act.isChecked():             # FAO (relecture du round 1277)
                act.trigger()
                self._fao_mate_joined(dock)
            if not g.isHidden() and dock.isHidden() and self._member_allowed(dock):
                self._quiet(lambda: self._member_visible(dock, True))
            self.show_in(g, side, True)
            self._quiet(g.raise_)
            return
        if dock in (getattr(w, 'dock_cam', None), getattr(w, 'dock_paths', None)) and act is not None \
                and not act.isChecked():
            act.trigger()                                # la FAO ouverte : ses deux panneaux
            self._fao_mate_joined(dock)
        host = getattr(dock, '_as_window', None)
        if host is not None and host.in_window():        # panneau d'un plugin dans sa propre fenêtre : rendu au panneau
            host.to_dock()
        if dock is getattr(w, 'dock_program', None):
            w.show_program(side=side)                    # montré et à jour, comme par son bouton, dans cette colonne
        if dock.isFloating() or self.side(dock) != side:
            self.move(dock, side)
        else:
            was_hidden = dock.isHidden()
            self._quiet(lambda: (dock.setVisible(True), dock.raise_()))
            if was_hidden and dock.objectName() in self.chosen():
                self._rejoin(dock)                       # rangé à part : de retour près de son repère (27/11)
                self._call_back(dock)                    # (ceux qui l'attendaient : près de lui, 28/11)
            elif was_hidden and not self._call_back(dock):
                self._take_tab(dock, side)               # revenu : son onglet dans le groupe (demande du 25/11)
            self.settle(side)

    def _fao_mate_joined(self, dock) -> None:
        """La FAO vient d'être ouverte pour montrer `dock` (l'œil d'une colonne, « Seul à … », le tableau) : l'autre
        panneau FAO, montré avec elle, prend son onglet tout de suite — son regard programmé au tour suivant
        (`_join_group`) le remettait devant, par-dessus le panneau demandé quand ils partagent leurs onglets (09/12)."""
        w = self.win
        for d in (getattr(w, 'dock_cam', None), getattr(w, 'dock_paths', None)):
            if d is not None and d is not dock and getattr(d, '_vd_join_due', False):
                self._join_group(d)

    # --- montrer, cacher une colonne -----------------------------------------------------------------------------
    def shown(self, side: str) -> bool:
        return any(not d.isHidden() for d in self.column(side))

    def offered(self, dock) -> bool:
        """Le panneau est-il proposé (tableau des panneaux) ? Ceux de la vue 3D (`vd_3d`) : en 3D seulement (20/12)."""
        return not dock.property('vd_3d') or self.win.view_mode() == '3d'

    def kept_hidden(self, dock) -> bool:
        """Caché avec sa colonne par l'utilisateur (il reviendra avec elle) ?"""
        side = self.side(dock)
        return side is not None and dock.isHidden() and dock.objectName() in self._memory(side)[0]

    def _gated(self, dock) -> bool:
        """Panneau qui ne se montre pas d'office avec sa colonne : les panneaux FAO quand la FAO est fermée, le
        programme machine, ceux d'un plugin (réservés à une machine), ceux de la vue 3D en 2D."""
        w = self.win
        if not self.offered(dock):
            return True
        if dock in (getattr(w, 'dock_cam', None), getattr(w, 'dock_paths', None)):
            act = getattr(w, 'A', {}).get('cam_panel')
            return not (act is not None and act.isChecked())
        return dock.objectName().startswith('plugin_') or dock is getattr(w, 'dock_program', None) or \
            dock is getattr(w, 'dock_program_text', None)

    def _memory(self, side: str) -> tuple:
        """(panneaux retenus cachés avec la colonne, ceux qui étaient devant)."""
        raw = str(self._st().value(f'{KEY}/cachees/{side}', '') or '')
        names, _sep, front = raw.partition('|')
        return [n for n in names.split(',') if n], [n for n in front.split(',') if n]

    def set_shown(self, side: str, on: bool) -> bool:
        """La colonne `side` montrée ou cachée ; cachée, ses panneaux sont retenus (et ceux qui étaient devant) et
        reviennent ensemble. Rend l'état obtenu."""
        key = f'{KEY}/cachees/{side}'
        col = self.column(side)
        self.win._docks_before_cam = None
        if not on:
            there = [d for d in col if not d.isHidden()]
            if there:
                kept, kept_front = self._memory(side)    # déjà cachés avec elle et pas revenus : toujours retenus
                still = [d.objectName() for d in col if d.isHidden() and d.objectName() in kept]
                front = [d.objectName() for d in there if self.in_front(d)]
                names = [d.objectName() for d in there] + still
                self._st().setValue(key, ','.join(names) + '|' + ','.join(front or kept_front))
                self._st().setValue(f'{KEY}/cachees_onglets/{side}', self._tabs_kept(side, still))   # (12/12)
                self._quiet(lambda: [d.setVisible(False) for d in there])
        elif not self.shown(side):
            names, front = self._memory(side)
            text = getattr(self.win, 'dock_program_text', None)   # le texte du programme revient avec elle si
            prog = getattr(self.win, 'dock_program', None)       # la fenêtre Programme est restée montrée, ou
            prog_back = prog is not None and prog in col and prog.objectName() in names   # revient avec elle (sa
            back = [d for d in col if d.objectName() in names and (not self._gated(d) or d is prog or (   # colonne
                d is text and prog is not None and (not prog.isHidden() or prog_back)))] \
                or [d for d in col if not self._gated(d) and d.objectName() not in ON_DEMAND]

            def do():
                for d in back:
                    d.setVisible(True)
                for d in back:
                    if d.objectName() in front:
                        d.raise_()
            if back:
                self._quiet(do)
                self.regroup(back, front, self._tabs_memory(side))   # revenus seuls hors des onglets : leur
                self.settle(side)                        # onglet (25/11) ; un reste de groupe aussi (12/12)
            self._st().remove(key)                       # revenue : plus rien de retenu pour elle
            self._st().remove(f'{KEY}/cachees_onglets/{side}')
        self.sync()
        return self.shown(side)

    def toggle(self, side: str) -> bool:
        return self.set_shown(side, not self.shown(side))

    def _changed(self) -> None:
        """Un panneau montré, caché, déplacé, détaché : les boutons suivent (`sync`) ; hors de nos fonctions (Qt, son
        bouton, sa commande, reposé à la souris, une disposition remise), la fenêtre Programme regardée au tour
        suivant — seule de son côté, les autres revenus chez eux quand elle n'y est plus (05/12, `_program_check`).
        Nos fonctions rangent elles-mêmes (`settle`)."""
        self.sync()
        if not (self._busy or self._settling):
            self._program_check_soon()

    def sync(self) -> None:
        """Les deux boutons de colonne disent ce qui est montré."""
        if self._busy:
            return
        acts = getattr(self.win, 'A', {})
        for side, key in zip(SIDES, ('col_left', 'col_right')):
            a = acts.get(key)
            if a is not None and a.isChecked() != self.shown(side):
                blocked = a.blockSignals(True)
                a.setChecked(self.shown(side))
                a.blockSignals(blocked)
                a.changed.emit()                         # son bouton se repeint
        for side in SIDES:                               # les fenêtres de colonne ouvertes suivent
            p = self.panel(side)
            if p is not None:
                p.refresh_later()
        self.dress_later()                               # un onglet refait par Qt : son icône, sa bulle

    # --- les fonctions d'un panneau --------------------------------------------------------------------------------
    def overlay(self, dock, create: bool = True):
        """Le plein écran translucide du panneau (`ui.overlay.Overlay`) ; ceux de la FAO sont ceux de la fenêtre."""
        w = self.win
        for which, d in (('paths', getattr(w, 'dock_paths', None)), ('palette', getattr(w, 'dock_cam', None))):
            if d is dock:
                return w.overlays[which]
        ov = getattr(dock, '_vd_overlay', None)
        if ov is None and create:
            from .overlay import Overlay
            ov = dock._vd_overlay = Overlay(w, dock, dock.objectName() or 'panneau')
        return ov

    def toggle_overlay(self, dock) -> bool:
        if self.group_of(dock) is not None:              # d'un onglet groupe : il en sort d'abord (03/12)
            self.leave_group(dock, show=True)
        ov = self.overlay(dock)
        on = ov.set_active(not ov.active)
        self._place_grip(dock)
        self.sync()
        return on

    def toggle_floating(self, dock) -> bool:
        """Détaché dans sa fenêtre, ou de retour dans sa colonne (en onglet avec les panneaux qui y sont) ; rend
        vrai s'il est détaché."""
        w = self.win
        if self.group_of(dock) is not None:              # d'un onglet groupe : il en sort d'abord (03/12)
            self.leave_group(dock, show=True)
        ov = self.overlay(dock, create=False)
        if ov is not None and ov.active:
            ov.set_active(False)                         # du plein écran : de retour à sa place d'avant
            return dock.isFloating()
        host = getattr(dock, '_as_window', None)
        if host is not None:                             # panneau d'un plugin qui a sa propre fenêtre
            host.toggle()
            return bool(host.in_window())
        if dock is getattr(w, 'dock_paths', None) and not dock.isFloating():
            return w.toggle_paths_window(True)           # sa place et sa taille de fenêtre détachée
        if dock.isFloating():
            want = str(self._st().value(f'{KEY}/place/{dock.objectName()}', '') or '')
            if dock is getattr(w, 'dock_program_text', None) and hasattr(w, 'program_panel'):
                want = w.program_panel.text_side()       # ancrée : à côté de la fenêtre Programme
            self.move(dock, want if want in AREAS else 'droite')
            if dock is getattr(w, 'dock_paths', None):
                w.settings.setValue('fao/liste_detachee', False)
            return False
        if dock is getattr(w, 'dock_program', None):     # détachée par l'utilisateur : elle le reste (01/12)
            self._st().setValue(PROGRAM_FLOAT_KEY, True)
        dock.setFloating(True)
        return True

    def close(self, dock) -> None:
        """Le panneau fermé ; la palette des parcours fermée ferme la FAO (ses deux panneaux), comme toujours —
        masquée par l'utilisateur comme par le menu Affichage : ses panneaux sortent de leur pile (`_fao_closed`)."""
        ov = self.overlay(dock, create=False)
        if ov is not None and ov.active:
            ov.set_active(False)
        w = self.win
        if self.group_of(dock) is not None:              # d'un onglet groupe : il en sort, masqué (03/12)
            self.leave_group(dock, show=False)
            if dock is not getattr(w, 'dock_cam', None):
                return
        act = getattr(w, 'A', {}).get('cam_panel')
        fao = dock is getattr(w, 'dock_cam', None) and act is not None and act.isChecked()
        if fao:
            act.setChecked(False)
        dock.close()
        if fao:
            self._fao_closed()
        follow = getattr(w, 'dock_actions_follow', None)
        if follow is not None:
            follow()

    def _fao_closed(self) -> None:
        """La FAO fermée par l'utilisateur (le menu Affichage, la croix ou « Masquer » de sa palette ; 29/11 : les
        trois pareils) : comme tout panneau masqué par lui, la palette et les opérations sortent de leur pile, ceux
        qui la partageaient reprennent leur onglet (`_left_pile`). Fermée par nos fonctions (l'onglet CAD…) : leur
        pile gardée pour leur retour, comme avant."""
        w = self.win
        for d in (getattr(w, 'dock_cam', None), getattr(w, 'dock_paths', None)):
            if d is not None and d.objectName() in self.split_names():
                QTimer.singleShot(0, self, lambda d=d: self._left_pile(d))

    def fill_layout(self, m, dock) -> None:
        """Les entrées du modèle du 27/11 dans le menu `m` : « Seul à gauche », « Seul à droite », « Au-dessus de › »,
        « Au-dessous de › » (les panneaux montrés dans les colonnes, ceux de la sienne d'abord), « Masquer » ; l'état du
        panneau coché (`state`), son entrée grisée (il y est déjà)."""
        kind, _other = self.state(dock)
        marks = {(w, id(o)) for w, o in self.partners(dock)}   # un repère : tous ses partenaires cochés (28/11)
        mine = self.group_of(dock)                       # dans un onglet groupe : ses voisins du groupe cochés (03/12)
        if mine is not None:
            ms = self.members(mine)
            i = next(k for k, x in enumerate(ms) if x is dock)
            if i + 1 < len(ms):
                marks.add(('dessus', id(ms[i + 1])))
            if i > 0:
                marks.add(('dessous', id(ms[i - 1])))
        waiting = self._waiting(dock)                    # dans les onglets, son choix gardé : « Seul à … » l'oublie
        tips = (tr('Son onglet dans le groupe d’onglets de la colonne de gauche'),
                tr('Son onglet dans le groupe d’onglets de la colonne de droite'))
        if dock is getattr(self.win, 'dock_program', None):   # son onglet, jamais dans une pile (07/12)
            tips = (tr('Son onglet dans la colonne de gauche — jamais dans une pile'),
                    tr('Son onglet dans la colonne de droite — jamais dans une pile'))
        elif self._datron(dock):                         # son texte : sa colonne (01/12)
            tips = (tr('Sa colonne à lui, à gauche — jamais en onglet ni dans une pile'),
                    tr('Sa colonne à lui, à droite — jamais en onglet ni dans une pile'))
        for side, label, tip in zip(SIDES, (tr('Seul à gauche'), tr('Seul à droite')), tips):
            a = m.addAction(label)
            a.setObjectName(f'seul_{side}')
            a.setCheckable(True)
            a.setChecked(kind == side)
            a.setEnabled(kind != side or waiting)
            a.setToolTip(tip)
            a.triggered.connect(lambda _=False, s=side: self.set_alone(dock, s))
        here = self.side(dock)
        near = [d for d in self.docks() if d is not dock and self.side(d) is not None and not d.isHidden()
                and d.objectName() not in NOT_PARTNERS   # (la fenêtre Programme, son texte : la colonne Datron)
                and not self.is_group(d)]                # (un groupe : ses panneaux, 03/12)
        if self._datron(dock) or self.is_group(dock):    # elle-même : jamais dans une pile (29/11) ; un groupe
            near = []                                    # n'entre pas dans un autre (03/12)
        near.sort(key=lambda d: self.side(d) != here)    # ceux de sa colonne d'abord
        for title, name, below in ((tr('Au-dessus de'), 'au_dessus_de', False),
                                   (tr('Au-dessous de'), 'au_dessous_de', True)):
            sub = QMenu(title, m)                        # enfant du menu : vit autant que lui
            sub.setObjectName(name)
            m.addMenu(sub)
            sub.menuAction().setEnabled(bool(near))
            sub.menuAction().setToolTip(tr('Un onglet groupe : les deux panneaux empilés dans un même onglet, les '
                                           'autres onglets de la colonne tels quels'))
            for d in near:
                a = sub.addAction(full_title(d))
                a.setCheckable(True)
                a.setChecked((('dessous' if below else 'dessus'), id(d)) in marks)
                a.triggered.connect(lambda _=False, o=d, b=below: self.group_with(dock, o, b))
        group = mine if mine is not None else dock if self.is_group(dock) else None
        if mine is not None:
            a = m.addAction(tr('Sortir du groupe'))
            a.setObjectName('sortir_du_groupe')
            a.setToolTip(tr('Son onglet à lui, à côté du groupe'))
            a.triggered.connect(lambda _=False: self.leave_group(dock))
        if group is not None:
            a = m.addAction(tr('Défaire le groupe'))
            a.setObjectName('defaire_groupe')
            a.setToolTip(tr('Chaque panneau du groupe reprend son onglet'))
            a.triggered.connect(lambda _=False, g=group: self.ungroup(g))
        fao = dock is getattr(self.win, 'dock_cam', None)   # la palette masquée ferme la FAO : dit
        a = m.addAction(tr('Masquer (ferme la FAO)') if fao else tr('Masquer'))
        a.setObjectName('masquer')
        a.setCheckable(True)
        a.setChecked(kind == 'masque')
        a.setEnabled(kind != 'masque')
        a.triggered.connect(lambda _=False: self.close(dock))
        m.setToolTipsVisible(True)

    def menu(self, dock, parent=None, table: bool = True) -> QMenu:
        """Le menu du clic droit d'un panneau (sa barre de titre, son onglet, le fond de son contenu ; sa ligne du
        tableau des panneaux, alors sans le tableau : `table` faux). Demande du 27/11 : court, le même partout — Seul à
        gauche, Seul à droite, Au-dessus de ›, Au-dessous de ›, Masquer (`fill_layout`), puis plein écran translucide,
        détacher seul, titres entiers ; le tableau de tous les panneaux (Gauche / Masqué / Droite, demande du 15/11)
        dans « Tous les panneaux › », au bas du menu (avant : en tête)."""
        m = QMenu(parent or self.win)
        self.fill_layout(m, dock)
        m.addSeparator()
        ov = self.overlay(dock, create=False)
        a = m.addAction(tr('Plein écran translucide'))
        a.setCheckable(True)
        a.setChecked(bool(ov is not None and ov.active))
        a.triggered.connect(lambda _=False: self.toggle_overlay(dock))
        a = m.addAction(tr('Ancrer') if dock.isFloating() else tr('Détacher seul'))   # lui seul quitte la colonne
        a.triggered.connect(lambda _=False: self.toggle_floating(dock))
        a = m.addAction(tr('Renommer l’onglet…'))
        a.triggered.connect(lambda _=False: self.rename_tab(dock))
        a = m.addAction(tr('Noms d’office'))
        a.setToolTip(tr('Tous les onglets des panneaux reprennent leur nom d’office'))
        a.setEnabled(any(own_title(d) for d in self.docks()))
        a.triggered.connect(lambda _=False: self.reset_tab_names())
        a = m.addAction(tr('Titres entiers dans les onglets'))    # sinon : une icône et un libellé court
        a.setCheckable(True)
        a.setChecked(self.tab_mode() == 'entier')
        a.triggered.connect(lambda on=False: self.set_tab_mode('entier' if on else 'court'))
        if dock is getattr(self.win, 'dock_program', None):   # sa largeur réglée à la souris oubliée (29/11)
            a = m.addAction(tr('Largeur naturelle'))
            a.setObjectName('largeur_naturelle')
            a.setToolTip(tr('Rendre à la fenêtre Programme sa largeur naturelle, de nouveau suivie d’office'))
            a.setEnabled(not dock.isFloating())
            a.triggered.connect(lambda _=False: self.program_natural_width())
        if table:
            from PySide6.QtWidgets import QWidgetAction
            sub = QMenu(tr('Tous les panneaux'), m)
            sub.setObjectName('tous_les_panneaux')
            m.addMenu(sub)
            table = QWidgetAction(sub)                   # Gauche / Masqué / Droite pour chacun (demande du 15/11)
            table.setObjectName('panneaux')
            box = QWidget()
            inner = QVBoxLayout(box)
            inner.setContentsMargins(8, 4, 8, 4)
            inner.addWidget(PanelRows(self, self.side(dock) or 'droite', done=lambda: (sub.close(), m.close()),
                                      parent=box))
            table.setDefaultWidget(box)
            sub.addAction(table)
            from . import layout_keep                    # d'office, ou une mise en page gardée (16/12)
            layout_keep.add_menu(sub, self.win)
        return m

    def show_menu(self, dock, at, table: bool = True, parent=None):
        """Le menu du panneau ouvert au point `at` de l'écran ; rend l'action choisie (None : aucune)."""
        m = self.menu(dock, parent, table)
        chosen = m.exec(at)
        m.deleteLater()
        return chosen

    # --- les onglets des panneaux ----------------------------------------------------------------------------------
    def _watch_tabs(self) -> None:
        for bar in self.tab_bars():
            if not bar.property('vd_columns'):
                bar.setProperty('vd_columns', True)
                bar._vd_glow = TabGlow(bar, self)        # leur taille, leur dessin, leur survol (19/12)
                self._bars.append(bar)                   # (l'objet Python gardé : il porte `_vd_glow`)
                bar.installEventFilter(self)
                bar.tabMoved.connect(lambda _a, _b, bar=bar: self._tab_dragged(bar))   # glissé : retenu (29/11)

    def _scan(self) -> None:
        self._scan_due = False
        self._adopt_new()                                # un panneau créé après coup (plugin) : la même barre
        self._groups_restore()                           # (dans son onglet groupe retenu, 03/12)
        self._watch_tabs()
        self.sync()
        self.dress_tabs()

    def dock_at(self, bar, index: int):
        """Le panneau de l'onglet `index` d'une barre d'onglets de panneaux : celui que Qt y a mis (son adresse),
        sinon celui du même titre parmi les panneaux ancrés et montrés."""
        if index < 0:
            return None
        try:
            import shiboken6
            ptr = int(bar.tabData(index) or 0)
            for d in self.docks():
                if ptr and int(shiboken6.getCppPointer(d)[0]) == ptr:
                    return d
        except (ImportError, TypeError, ValueError):
            pass
        title = bar.tabText(index)
        named = [d for d in self.docks() if not d.isFloating() and d.windowTitle() == title]
        return next((d for d in named if not d.isHidden()), named[0] if named else None)

    def eventFilter(self, obj, ev) -> bool:              # noqa: N802 (API Qt)
        t = ev.type()
        if obj is self.win:
            if t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease) \
                    and ev.button() == Qt.MouseButton.LeftButton:
                self._sep_down = t == QEvent.Type.MouseButtonPress   # (un séparateur tiré : `_hand_check`)
            if t == QEvent.Type.ChildAdded and not self._scan_due:
                self._scan_due = True
                QTimer.singleShot(0, self._scan)
            if t == QEvent.Type.Show and self._settle_due:
                self._settle_due = False                 # la première fois montrée : les onglets en bas
                QTimer.singleShot(0, self.settle_all)
            if t == QEvent.Type.WindowStateChange and getattr(self, '_fao_due', False) and not self.win.isMinimized():
                QTimer.singleShot(0, self, self.fao_opened)   # la fenêtre réduite rendue : le rangement qui attendait
            if t == QEvent.Type.WindowStateChange and getattr(self, '_model_due', False) and not self.win.isMinimized():
                QTimer.singleShot(0, self, self._model_layout_once)   # (le modèle du 27/11, s'il attendait)
            if t in (QEvent.Type.Show, QEvent.Type.Hide):
                self._win_shown = t == QEvent.Type.Show  # (fermée, réduite : `_lonely_targets` jamais programmé)
            if t == QEvent.Type.Resize and getattr(self, '_win_shown', False):
                self._room_soon()                        # la place du dessin à côté de la colonne Datron (29/11)
            return False
        if isinstance(obj, QDockWidget):
            group = self.group_of(obj)                   # un panneau d'un onglet groupe (03/12) : à part
            if group is not None:
                return self._member_event(obj, group, ev)
            if self.is_group(obj):
                self._group_event(obj, ev)               # ses panneaux masqués ou montrés avec lui
            if t == QEvent.Type.ContextMenu and self._background_menu(obj, ev):
                return True                              # le fond de son contenu (aucun menu propre) : son menu (27/11)
            if t == QEvent.Type.Close and getattr(self, '_win_shown', False):   # fermé par `close()` : l'utilisateur
                obj._vd_closing = True                   # (29/11, `_left_pile`) ; refusé : oublié
                QTimer.singleShot(0, obj, lambda d=obj: setattr(d, '_vd_closing', False))
            if t in (QEvent.Type.Resize, QEvent.Type.Show):
                self._place_grip(obj)                    # la poignée reste dans le coin
            if t == QEvent.Type.Show and not obj.isWindow():
                self._program_width_before(obj)          # (les largeurs d'avant lui, 07/12)
            elif t == QEvent.Type.Resize and not obj.isWindow():
                self._calm_soon()                        # (relevées au repos)
            if t == QEvent.Type.Show and getattr(self, '_fao_due', False) and obj in self._fao_docks_main():
                QTimer.singleShot(0, self, self.fao_opened)   # le rangement d'une fois par poste qui attendait
            if obj is getattr(self.win, 'dock_program', None):   # fermée : sa colonne repliée, la place au dessin
                if t == QEvent.Type.HideToParent and obj.isHidden() and not obj.isWindow():   # (relecture du round
                    # 1235) ; par nos fonctions : retenue sans rien rétrécir ; détachée : pas une fermeture (relecture
                    # du round 1238), regardé au tour suivant — seulement une largeur retenue, la fenêtre montrée
                    # (jamais une minuterie pendant la destruction des fenêtres, round 1185 ; relecture du round 1240)
                    if self._started and getattr(self, '_win_shown', False) and self.side(obj) \
                            and getattr(self, '_program_placed', False):   # (rangée pendant la session : jamais
                        self._st().setValue(PROGRAM_LAST_KEY, self.side(obj))   # la place d'une session d'avant)
                    if self._text_closed(obj) and getattr(self, '_win_shown', False):
                        self._closed_check(obj)
                elif t == QEvent.Type.Show and not obj.isWindow():
                    self._text_opened(obj)               # rouverte : sa largeur, les voisines la leur
                    self._program_check_soon()           # (jamais dans une colonne partagée, 03/12)
            if obj is getattr(self.win, 'dock_program_text', None):
                if t == QEvent.Type.HideToParent and obj.isHidden() and not obj.isWindow():
                    if self._text_closed(obj) and getattr(self, '_win_shown', False):   # sa colonne rétrécit
                        self._closed_check(obj)          # d'autant (demande du 25/11)
                    self._text_released()                # le plan replié d'office : rendu déplié (29/11)
                elif t == QEvent.Type.Show:
                    self._text_opened(obj)               # elle s'élargit d'autant
            if t == QEvent.Type.Resize:                  # une voisine du texte ou de la fenêtre Programme fermés
                self._hand_check(obj)                    # réglée à la souris ? (le texte aussi, relecture du 1244)
                if obj is getattr(self.win, 'dock_program', None):
                    self._program_set_by_hand(obj, ev)   # sa largeur réglée à la souris : retenue (29/11)
                elif getattr(self, '_win_shown', False):
                    self._free_width(obj)                # sa largeur hors de la colonne Datron (05/12)
            if t == QEvent.Type.HideToParent and obj.isHidden() and not obj.isWindow():
                # fermé ancré, fenêtre montrée ou non (pas la fenêtre réduite ; pas détaché : Qt masque aussi un
                # panneau qu'on repose à la souris, ou qu'on ancre de nouveau, pendant qu'il est encore une fenêtre)
                obj._vd_was_hidden = True
                # rangé par rapport à un autre, masqué par l'utilisateur (pas par nos fonctions : l'onglet CAD, la
                # FAO) : son repère, resté seul, reprend son onglet (27/11)
                # Jamais la fenêtre fermée : à la fin de l'interpréteur, Python détruit les fenêtres fermées encore
                # vivantes, Qt masque leurs panneaux ; lire les réglages ou armer une minuterie sur `Columns` en
                # pleine destruction finissait en violation d'accès (round 1185). `_win_shown` : un simple drapeau.
                # Depuis le 29/11, fermé par l'utilisateur (« Masquer », l'œil, sa croix, le menu Affichage : un
                # `close()`), tout panneau d'une pile (celui qui a choisi comme son repère) en sort : ceux qui la
                # partageaient reprennent leur onglet (`_left_pile`) ; caché par nos fonctions (la FAO fermée…) : comme
                # avant, son choix gardé pour son retour
                user, obj._vd_closing = getattr(obj, '_vd_closing', False), False
                if getattr(self, '_win_shown', False) and not (self._busy or self._settling):
                    if user and obj.objectName() in self.split_names():
                        QTimer.singleShot(0, self, lambda d=obj: self._left_pile(d))
                    elif obj.objectName() in self._shares():
                        QTimer.singleShot(0, self, self._lonely_targets)
            elif t == QEvent.Type.Show and getattr(obj, '_vd_was_hidden', False):
                obj._vd_was_hidden = False
                # montré par nos fonctions : déjà à sa place ; regardé une fois : déjà regardé d'ici là (la FAO ouverte
                # donne toute la hauteur aux opérations, `dock_full_height`), plus rien — un second regard le prenait
                # pour un repère remontré et défaisait la paire que le premier venait de refaire (28/11)
                if not (self._busy or self._settling):
                    obj._vd_join_due = True
                    QTimer.singleShot(0, lambda d=obj: self._join_group(d) if getattr(d, '_vd_join_due', False)
                                      else None)
                    if obj is not getattr(self.win, 'dock_program', None) and not obj.isFloating() \
                            and self._beside(self.side(obj) or ''):
                        self._program_check_soon()       # remontré dans la colonne de la fenêtre Programme :
                        #                                  jamais elle dans une pile (`_program_pile`, 07/12), après
                        #                                  son `_join_group` (reposé à la souris : `_program_dropped`)
            elif t == QEvent.Type.ShowToParent and not obj.isVisible():
                obj._vd_was_hidden = False               # montré fenêtre cachée (disposition du lancement) : laissé
            return False
        if t == QEvent.Type.Paint and isinstance(obj, QTabBar) and not self._dress_due \
                and any(obj.tabIcon(i).isNull() for i in range(obj.count())) and self.tab_mode() == 'court':
            self.dress_later()                           # un onglet que Qt vient de refaire, sans son icône
        if t == QEvent.Type.ContextMenu and isinstance(obj, QTabBar):
            dock = self.dock_at(obj, obj.tabAt(ev.pos()))
            if dock is not None:
                self.show_menu(dock, ev.globalPos())
                return True
        glow = getattr(obj, '_vd_glow', None)
        return glow is not None and glow.event(ev)

    def _background_menu(self, dock, ev) -> bool:
        """Un clic droit sur le fond du contenu de `dock`, qu'aucun élément n'a pris (demande du 27/11) : son menu.
        Seulement un vrai `QContextMenuEvent`, et pas au-dessus d'une vue qui se glisse au bouton droit (une vue 2D ou
        3D) : rien n'y est ouvert à son relâchement. Rend vrai si le menu a été ouvert."""
        from PySide6.QtGui import QContextMenuEvent
        if not isinstance(ev, QContextMenuEvent):
            return False
        try:
            from PySide6.QtOpenGLWidgets import QOpenGLWidget
            views = (QGraphicsView, QOpenGLWidget)
        except ImportError:                              # (sans le module OpenGL de Qt)
            views = (QGraphicsView,)
        w = dock.childAt(dock.mapFromGlobal(ev.globalPos()))
        while w is not None and w is not dock:
            if isinstance(w, views):
                return False
            w = w.parentWidget()
        self.show_menu(dock, ev.globalPos())
        return True

    def settle_all(self) -> None:
        try:
            if not self._started:                        # passés dans l'autre colonne à la session d'avant : au
                self._adopt()                            # lancement seulement (05/12)
                self._exiled_tabs()                      # (une colonne à part laissée là : leur onglet, 06/12)
                self._newcomers()                        # (un panneau neuf, un plugin de plus : son onglet, 16/12)
            for g in self.groups():                      # les groupes suivent leurs panneaux, cachés avant que la
                self.group_follow(g)                     # fenêtre soit montrée (la machine, la FAO ; relecture du 1277)
            self._regroup_once()
            self.place_program(show=False)               # détachée d'office : ancrée dans sa colonne retenue
            self._fao_layout_once()                      # (une fois par poste, 27/11)
            self._model_layout_once()                    # (le modèle du 27/11, une fois par poste)
            self._lonely_targets()                       # un repère resté seul, son partenaire masqué : son onglet
            first = not self._started
            if self.win.isVisible() and not self.win.isMinimized():
                self._started = True                     # (fenêtre réduite : le lancement pas encore passé)
            self._rejoin_all(first)                      # « Au-dessus de / Au-dessous de » retenus (28/11)
            for side in SIDES:
                self.settle(side)
            self._program_check_soon()                   # elle cachée : les passés en face reviennent (05/12)
        except RuntimeError:                             # fenêtre détruite entre-temps
            pass

    def _newcomers(self) -> None:
        """Au lancement (16/12) : les panneaux montrés que la disposition remise ne connaissait pas (une nouvelle
        version, un plugin de plus ; `layout_keep.restored`) prennent leur onglet dans le groupe de leur colonne,
        derrière celui de devant — avant, un panneau de gauche s'empilait au-dessus du groupe et lui prenait sa
        hauteur."""
        if not self.win.isVisible() or self.win.isMinimized():
            return                                       # (la fenêtre réduite : à la première fois montrée en grand)
        new = set(getattr(self.win, '_panels_unknown', ()))
        self.win._panels_unknown = ()
        for d in self.docks():
            side = self.side(d)
            if d.objectName() not in new or side is None or d.isHidden() or d.isFloating() or self._datron(d) \
                    or self.is_group(d) or self.group_of(d) is not None:
                continue
            main = self.main_group(side, without=d)
            if main and d not in self.win.tabifiedDockWidgets(main[0]):
                self.move(d, side, remember=False, show=False)

    def _regroup_once(self) -> None:
        """Une fois par poste, à la première fenêtre montrée (round 1162) : les panneaux montrés restés seuls hors
        des onglets sans y avoir été rangés — une disposition d'avant, une session où ils s'empilaient — prennent leur
        onglet dans le groupe de leur colonne. Une colonne rangée côte à côte à la souris est laissée."""
        st = self._st()
        if str(st.value(REGROUPED_KEY, '')).lower() in ('1', 'true') or not self.win.isVisible() \
                or self.win.isMinimized():
            return
        for side in SIDES:
            blocks = self.blocks(side)
            if len(blocks) > 1 and not self._side_by_side([b for b in blocks if self.host_ok(b)]):
                self.regroup([b[0] for b in blocks if len(b) == 1])
        st.setValue(REGROUPED_KEY, True)

    # --- le texte du programme fermé : sa colonne rétrécit d'autant (demande du 25/11) -------------------------------
    def _widths(self, side: str, without=None) -> list:
        """[(panneau, largeur)] : un panneau montré devant par colonne de panneaux côte à côte, du côté `side`."""
        out, xs = [], []
        for d in self.column(side):
            if d is without or d.isHidden() or not self.in_front(d):
                continue
            x = d.mapTo(self.win, QPoint(0, 0)).x()
            if any(abs(x - o) <= 2 for o in xs):
                continue
            xs.append(x)
            out.append((d, d.width()))
        return out

    def _text_closed(self, dock) -> bool:
        """Le texte du programme fermé dans sa colonne (sa croix, l'œil, la fenêtre Programme fermée, plus de
        parties de plugin…), ou la fenêtre Programme dans la sienne (relecture du round 1235) : les colonnes voisines
        gardent leur largeur, le dessin gagne la sienne ; retenu pour la réouverture. Rien pendant une disposition
        refaite par nous (la colonne cachée, l'onglet CAD) ; détaché, rien ne bouge. Rend vrai si une largeur est
        retenue (relecture du round 1240).
        Masqué par nos fonctions : les largeurs que Qt laisse ensuite aux voisines, retenues au tour suivant comme
        base (`_hidden_base`) ; rétréci, celles laissées par `_shrink` (une règle pour les deux, `_kept`)."""
        w = self.win
        try:
            if not w.isVisible() or w.isMinimized():
                return False
        except RuntimeError:
            return False
        side = self.side(dock)
        if side is None:
            return False
        if dock is getattr(w, 'dock_program', None) and any(not m.isHidden() for m in w.tabifiedDockWidgets(dock)):
            dock._vd_room = dock._vd_after = dock._vd_base = None   # en onglet (07/12) : la colonne est aux autres
            return False                                 # panneaux, rien de rétréci ni de retenu
        self._sep_down = False                           # (un appui resté sans relâchement : plus compté ; seulement
                                                         # une largeur retenue, relecture du round 1240)
        keep = self._widths(side, without=dock)          # (lues avant que Qt ne leur donne sa place)
        shrink = not (self._busy or self._settling or getattr(w, '_program_moving', False))
        span = (dock.mapTo(w, QPoint(0, 0)).x(), dock.width())
        central = w.centralWidget()
        floor = min(DRAWING_MIN, central.width()) if central is not None else 0   # le dessin, au moins, rouvert
        dock._vd_room = (dock.width(), keep, shrink, floor)
        # les largeurs laissées par `_shrink` ; sans rétrécir, celles d'à présent (un réglage à la souris d'ici la
        # réouverture n'est pas écrasé)
        dock._vd_after = None if shrink else {id(d): wd for d, wd in keep}
        dock._vd_base = None
        if shrink:
            QTimer.singleShot(0, lambda: self._shrink(dock, span, keep))
        else:
            QTimer.singleShot(0, self, lambda: self._hidden_base(dock))
        return True

    def _closable(self) -> list:
        """Les panneaux dont la largeur est retenue à la fermeture : le texte du programme, la fenêtre Programme."""
        w = self.win
        return [d for d in (getattr(w, 'dock_program_text', None), getattr(w, 'dock_program', None)) if d is not None]

    @staticmethod
    def _set_base(dock, keep, widths=None) -> None:
        """La base du panneau fermé (relecture du round 1244) : la largeur de chaque voisine d'à présent ; masquée
        avec lui (le texte et la fenêtre Programme ensemble, la colonne cachée), sa largeur d'avant — Qt garde la
        géométrie d'un panneau caché ; `widths` : celles qu'on vient de donner. Suivie ensuite (`_hand_check`,
        `_hidden_follow`), une voisine revenue seule compris."""
        base = {id(d): (wd if d.isHidden() or d.isFloating() else d.width()) for d, wd in keep}
        base.update(widths or {})
        dock._vd_base, dock._vd_after = base, dict(base)

    def _hidden_base(self, dock) -> None:
        """Le texte ou la fenêtre Programme masqués par nos fonctions (l'onglet CAD, la colonne cachée) : Qt a
        donné leur place aux voisines ; leurs largeurs d'après, la base pour reconnaître à la réouverture celles qui
        ont changé entre-temps (relecture des rounds 1240 et 1244)."""
        try:
            room = getattr(dock, '_vd_room', None)
            if room is None or not dock.isHidden():
                return
            self.win.layout().activate()                 # les places d'après le masquage
            self._set_base(dock, room[1])
        except RuntimeError:                             # fenêtre détruite entre-temps
            pass

    def _hidden_follow(self) -> None:
        """Le texte ou la fenêtre Programme fermés, puis une de nos fonctions (un panneau ouvert…) : les largeurs
        des voisines d'à présent suivies, comme celles venues de Qt (`_hand_check` ne regarde rien pendant `_busy`)
        — changées, elles sont gardées à la réouverture (relecture des rounds 1242 et 1244)."""
        self._follow_due = False
        w = self.win
        try:
            if not w.isVisible() or w.isMinimized():
                return
            closed = [c for c in self._closable() if c.isHidden() and getattr(c, '_vd_base', None) is not None
                      and getattr(c, '_vd_after', None) is not None]
            if not closed:
                return
            w.layout().activate()                        # les places d'après nos changements
            for c in closed:
                for d in self.docks():
                    if id(d) in c._vd_after and not d.isHidden() and not d.isFloating():
                        c._vd_after[id(d)] = d.width()
        except RuntimeError:                             # fenêtre détruite entre-temps
            pass

    def _closed_check(self, dock) -> None:
        """Au tour suivant d'un `HideToParent` pris pour une fermeture : `setFloating(True)` masque le panneau avant
        de le faire fenêtre (vérifié au round 1240 : `isWindow()` encore faux) — détaché, ce n'était pas une
        fermeture : la largeur retenue est oubliée (au prochain ancrage, `_widen` l'aurait imposée)."""
        def check():
            try:
                if dock.isFloating():
                    dock._vd_room = dock._vd_after = dock._vd_base = None
            except RuntimeError:                         # panneau détruit entre-temps
                pass
        QTimer.singleShot(0, self, check)

    def _gap(self) -> int:
        """La largeur d'un séparateur entre deux colonnes de panneaux (px)."""
        from PySide6.QtWidgets import QStyle
        return self.win.style().pixelMetric(QStyle.PixelMetric.PM_DockWidgetSeparatorExtent, None, self.win)

    def _shrink(self, dock, span, keep) -> None:
        """Les colonnes du côté du texte fermé à leur largeur d'avant : celle lue à la fermeture, sinon (un onglet
        venu devant entre-temps) celle d'à présent moins la place du texte, pour la colonne qui l'a prise."""
        try:
            if not dock.isHidden():                      # rouvert entre-temps
                return
            w = self.win
            w.layout().activate()                        # les places d'après la fermeture
            known = {id(d): wd for d, wd in keep}
            x, width = span
            docks, widths = [], []
            for d, now in self._widths(self.side(dock) or '', without=dock):
                at = d.mapTo(w, QPoint(0, 0)).x()
                if id(d) in known:
                    want = known[id(d)]
                elif at <= x + width and at + now >= x:  # elle a pris la place du texte
                    want = now - width - self._gap()
                else:
                    want = now
                docks.append(d)
                widths.append(max(1, want))
            if docks:
                w.resizeDocks(docks, widths, Qt.Orientation.Horizontal)
                w.layout().activate()
            self._set_base(dock, keep, {id(d): d.width() for d in docks})   # la base : les largeurs laissées
        except RuntimeError:                             # fenêtre détruite entre-temps
            pass

    def _hand_check(self, dock) -> None:
        """Le texte du programme fermé, ou la fenêtre Programme (relecture du round 1238) : une voisine qui change de
        largeur pendant qu'un séparateur de colonnes est tiré à la souris (bouton appuyé sur la fenêtre elle-même) —
        la largeur retenue est oubliée, sa réouverture laisse Qt faire sa place ; venu de Qt (autre panneau, fenêtre),
        sa nouvelle largeur est suivie. Lu à la volée : à la réouverture, Qt a déjà repris de la place aux voisines."""
        if self._busy or self._settling or getattr(self.win, '_program_moving', False):
            return
        for closed in self._closable():
            after = getattr(closed, '_vd_after', None)
            if not after or id(dock) not in after:
                continue
            try:
                if not closed.isHidden() or dock.isHidden() or dock.isFloating():
                    continue
                if not getattr(self, '_sep_down', False):
                    after[id(dock)] = dock.width()       # venu de Qt : suivi
                elif abs(dock.width() - after[id(dock)]) > 4:
                    closed._vd_room = closed._vd_after = closed._vd_base = None   # à la souris : oubliée
            except RuntimeError:                         # fenêtre détruite entre-temps
                return

    def _text_opened(self, dock) -> None:
        """Le texte du programme ou la fenêtre Programme rouverts dans leur colonne : la largeur qu'ils avaient, prise
        au dessin (qui garde au moins `DRAWING_MIN`, ou la largeur qu'il avait, moindre) ; les voisines selon `_kept`
        — la même règle, rétréci ou non à la fermeture (relecture du round 1244). Une largeur réglée à la souris
        entre-temps : rien de retenu, Qt fait sa place."""
        room, dock._vd_room = getattr(dock, '_vd_room', None), None
        after, dock._vd_after = getattr(dock, '_vd_after', None), None
        base, dock._vd_base = getattr(dock, '_vd_base', None), None
        if room is None:
            return
        self._sep_down = False                           # (un appui resté sans relâchement : plus compté)
        if dock.isFloating():
            return
        width, keep, _shrunk, floor = room
        side = self.side(dock)
        if side is not None:
            keep = self._kept(side, dock, keep, base or {}, after or {})
        dock._vd_target = width                          # rouverts ensemble : l'autre lui rend cette largeur
        QTimer.singleShot(0, lambda: self._widen(dock, width, keep, floor))

    def _kept(self, side, dock, keep, base, after) -> list:
        """Les largeurs des voisines à la réouverture de `dock` (une règle, relecture du round 1244) : une voisine
        d'avant sa fermeture reprend sa largeur d'alors si rien ne l'a changée depuis — sa largeur suivie (`after`,
        lue à la volée : Qt leur reprend déjà de la place) égale à la base, à 4 px près ; sinon (Qt, une de nos
        fonctions, la fenêtre agrandie) elle garde la sienne ; un panneau venu depuis aussi. Le texte et la fenêtre
        Programme rouverts ensemble (l'onglet CAD puis FAO) : chacun rend à l'autre la largeur que celui-ci reprend
        (`_vd_target`, jusqu'à son `_widen`). Les voisines d'avant encore cachées restent, `_widen` (au tour
        suivant) les prend si elles sont revenues."""
        old = {id(d): wd for d, wd in keep}
        out = []
        for d, wd in self._widths(side, without=dock):
            now = after.get(id(d), wd)
            same = id(d) in old and abs(now - base.get(id(d), old[id(d)])) <= 4
            target = getattr(d, '_vd_target', None)
            out.append((d, target if target is not None else old[id(d)] if same else now))
        taken = {id(d) for d, _wd in out}
        return out + [(d, wd) for d, wd in keep if id(d) not in taken]

    def _widen(self, dock, width, keep, floor) -> None:
        w = self.win
        try:
            if dock.isHidden() or dock.isFloating() or not w.isVisible():
                return
            if dock is getattr(w, 'dock_program', None) and self.program_tabbed():
                return                                   # rouverte en onglet (07/12) : la colonne garde sa largeur
            side = self.side(dock)
            w.layout().activate()                        # les largeurs données par Qt à la réouverture
            live, xs = [], [dock.mapTo(w, QPoint(0, 0)).x()]
            for d, wd in keep:                           # une largeur par colonne de panneaux : celui de devant,
                if d is dock or d.isHidden() or d.isFloating() or self.side(d) != side or not self.in_front(d):
                    continue                             # jamais deux pour un même groupe d'onglets (relecture du
                x = d.mapTo(w, QPoint(0, 0)).x()         # round 1244)
                if any(abs(x - o) <= 2 for o in xs):
                    continue
                xs.append(x)
                target = getattr(d, '_vd_target', None)  # l'autre (texte, fenêtre Programme) rouvert avec lui :
                live.append((d, wd if target is None else target))   # la largeur qu'il reprend
            grow = width + sum(wd for _d, wd in live) - dock.width() - sum(d.width() for d, _w in live)
            central = w.centralWidget()
            free = (central.width() if central is not None else 0) - floor
            if grow > free:                              # le dessin garde son minimum
                width = max(dock.minimumSizeHint().width(), width - (grow - free))
            w.resizeDocks([dock] + [d for d, _w in live], [width] + [wd for _d, wd in live], Qt.Orientation.Horizontal)
        except RuntimeError:                             # fenêtre détruite entre-temps
            pass
        finally:
            dock._vd_target = None

    # --- l'onglet CAD range la FAO -----------------------------------------------------------------------------------
    def fao_docks(self) -> list:
        """Les panneaux de la FAO : la palette des parcours, les opérations, le programme machine, ceux des plugins."""
        w = self.win
        out = [d for d in (getattr(w, 'dock_cam', None), getattr(w, 'dock_paths', None),
                           getattr(w, 'dock_program', None), getattr(w, 'dock_program_text', None))
               if d is not None]
        return out + list((getattr(w, 'plugin_docks', None) or {}).values())

    def put_away(self) -> list:
        """Les panneaux FAO que l'onglet CAD a rangés, encore cachés (retenus d'un lancement à l'autre)."""
        names = getattr(self, '_cad_names', [])
        return [d for d in self.fao_docks() if d.objectName() in names and d.isHidden()]

    def _remember_cad(self, docks) -> None:
        self._cad_names = [d.objectName() for d in docks]
        if docks:
            self._st().setValue(f'{KEY}/rangees_cad', ','.join(self._cad_names))
        else:
            self._st().remove(f'{KEY}/rangees_cad')

    def _plugin_ok(self, dock) -> bool:
        """Un panneau de plugin peut-il revenir : pas dans sa propre fenêtre, et de la machine du dessin ?"""
        host = getattr(dock, '_as_window', None)
        if host is not None and host.in_window():
            return False
        allowed = getattr(self.win, 'plugin_dock_allowed', None)
        return True if allowed is None else bool(allowed(dock))

    def tab_clicked(self, kind: str) -> None:
        """Un onglet du ruban cliqué (`kind` : 'cad', 'fao' ou '') : CAD range les panneaux FAO montrés, un onglet FAO
        les rétablit — les mêmes, les mêmes onglets devant."""
        from .options import value
        w = self.win
        if kind not in ('cad', 'fao') or not value(w.settings, 'fao/panneaux_onglet'):
            return
        if kind == 'cad':
            there = [d for d in self.fao_docks() if not d.isHidden()]
            if not there:
                return
            for d in there:
                ov = self.overlay(d, create=False)
                if ov is not None and ov.active:
                    ov.set_active(False)
            self._cad_front = [d.objectName() for d in there if self.in_front(d)]
            self._remember_cad(self.put_away() + there)
            self._quiet(lambda: [d.setVisible(False) for d in there])
            w.statusBar().showMessage(tr('Onglet CAD : panneaux FAO rangés ; un onglet FAO les rétablit'), 5000)
            return
        back = [d for d in self.put_away() if not d.objectName().startswith('plugin_') or self._plugin_ok(d)]
        self._remember_cad([])
        if not back:
            return
        front = getattr(self, '_cad_front', [])

        def do():
            for d in back:
                d.setVisible(True)
            for d in back:
                if not d.isFloating() and d.objectName() in front:
                    d.raise_()
        self._quiet(do)
        if self.regroup(back):                           # revenus seuls hors des onglets : leur onglet (25/11)
            self._quiet(lambda: [d.raise_() for d in back if not d.isFloating() and d.objectName() in front])
        self.fao_opened()                                # (le rangement d'une fois par poste qui attendait, 27/11)


#: les trois places d'un panneau (demande du 15/11, 19 h 35) : clé, libellé, bulle
PLACES = (('gauche', 'Gauche', 'Montré dans la colonne de gauche (un second clic : masqué)'),
          ('masque', 'Masqué', 'Retiré des colonnes'),
          ('droite', 'Droite', 'Montré dans la colonne de droite (un second clic : masqué)'))


class PanelRows(QWidget):
    """Tous les panneaux que les colonnes accueillent, une ligne chacun : Gauche, Masqué, Droite — le même tableau
    dans la fenêtre d'une colonne et en tête du clic droit d'un panneau (demande du 15/11, 19 h 35). `side` : la
    colonne d'où il est ouvert (ses panneaux d'abord) ; `done()` : appelé après un choix. Demande du 29/11 : l'ordre
    des lignes ne change pas quand on montre, masque ou déplace un panneau (`order`, la liste des panneaux, gardée par
    la fenêtre de la colonne d'un rafraîchissement à l'autre) ; les flèches ▲ ▼ d'une ligne la font monter ou
    descendre dans sa colonne, et l'ordre est retenu pour les onglets des colonnes (`Columns.set_order`)."""

    def __init__(self, columns, side: str = 'droite', done=None, parent=None, order=None):
        super().__init__(parent)
        self.columns, self.side, self.done = columns, side if side in SIDES else 'droite', done
        self.order = order if order is not None else []   # (la liste de l'appelant, changée sur place)
        grid = self.grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(1)
        #: panneau → {place: bouton} ; `eyes` : le bouton de la colonne d'où le tableau est ouvert ; `arrows` :
        #: nom du panneau → (▲, ▼) ; `cells`, `_pairs` : id du panneau → [(élément, colonne de la grille)], (▲, ▼)
        self.choices, self.eyes, self.arrows, self.cells, self._pairs = {}, {}, {}, {}, {}
        allowed = getattr(columns.win, 'plugin_dock_allowed', None)
        for i, d in enumerate(self.rows()):
            where, hidden = columns.side(d), d.isHidden()
            state = 'masque' if hidden else (where or 'ailleurs')
            barred = hidden and d.objectName().startswith('plugin_') and allowed is not None and not allowed(d)
            name = QLabel(full_title(d))
            # clic droit sur la ligne : le menu du panneau (Au-dessus de, Au-dessous de, Détacher seul…)
            name.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            name.customContextMenuRequested.connect(
                lambda pos, dk=d, lab=name: self.row_menu(dk, lab.mapToGlobal(pos)))
            name.setToolTip(tr('Clic droit : seul à gauche ou à droite, au-dessus ou au-dessous d’un autre panneau…'))
            grid.addWidget(name, i, 0)
            cells = self.cells[id(d)] = [(name, 0)]      # (par panneau : deux panneaux de plugin du même nom)
            row = {}
            for col, (key, text, tip) in enumerate(PLACES, 1):
                b = QToolButton()
                b.setText(tr(text))
                b.setCheckable(True)
                b.setChecked(state == key)
                b.setAutoRaise(True)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setToolTip(tr(tip))
                if key == state and key in SIDES and columns.state(d)[0] != key:   # rangé autrement (27/11)
                    b.setToolTip(tr('Hors de son groupe d’onglets : un clic lui y donne son onglet'))
                if barred and key != 'masque':
                    b.setEnabled(False)                  # réservé à une autre machine
                    b.setToolTip(tr('Panneau réservé à une autre machine que celle du dessin'))
                b.clicked.connect(lambda _=False, dk=d, place=key: self.choose(dk, place))
                row[key] = b
                grid.addWidget(b, i, col)
                cells.append((b, col))
            pair = []                                    # ▲ ▼ : l'ordre des lignes, et des onglets (29/11)
            for col, (text, tip, step) in enumerate((
                    ('▲', tr('Monter le panneau dans la liste (l’ordre de ses onglets dans les colonnes)'), -1),
                    ('▼', tr('Descendre le panneau dans la liste (l’ordre de ses onglets dans les colonnes)'), 1)),
                    len(PLACES) + 1):
                b = QToolButton()
                b.setText(text)
                b.setAutoRaise(True)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setToolTip(tip)
                b.clicked.connect(lambda _=False, dk=d, s=step: self.move_row(dk, s))
                grid.addWidget(b, i, col)
                cells.append((b, col))
                pair.append(b)
            self.arrows.setdefault(d.objectName(), tuple(pair))
            self._pairs[id(d)] = tuple(pair)
            text = self.where(d)                         # sa disposition, dans les mots du menu (27/11)
            if text:
                note = QLabel(text)
                note.setObjectName('disposition')
                note.setEnabled(False)
                grid.addWidget(note, i, len(PLACES) + 3)
                cells.append((note, len(PLACES) + 3))
            self.choices[d.objectName()] = row
            self.eyes[d.objectName()] = row[self.side]
        self._ends()

    def _neighbour(self, i: int, step: int):
        """La ligne voisine de la ligne `i` dans sa colonne (`step` -1 : au-dessus, +1 : au-dessous) — l'ordre vaut
        dans une colonne, la frontière entre les colonnes ne se franchit pas ; les lignes des autres colonnes sont
        sautées : un panneau passé dans l'autre colonne le tableau ouvert garde sa ligne (29/11), sa colonne d'avant
        et la nouvelle restent réordonnables autour de lui. None : la première ou la dernière de sa colonne."""
        c = self.columns
        side = c.side(self.order[i])
        j = i + step
        while 0 <= j < len(self.order):
            if c.side(self.order[j]) == side:
                return j
            j += step
        return None

    def _ends(self) -> None:
        """▲ grisé sur la première ligne de sa colonne, ▼ sur la dernière."""
        for i, d in enumerate(self.order):
            up, down = self._pairs.get(id(d), (None, None))
            if up is not None:
                up.setEnabled(self._neighbour(i, -1) is not None)
                down.setEnabled(self._neighbour(i, 1) is not None)

    def move_row(self, dock, step: int) -> bool:
        """La ligne du panneau `dock` montée (`step` -1) ou descendue (+1) d'un rang dans sa colonne : la liste refaite
        sur place (les mêmes éléments), l'ordre retenu — seuls ce panneau et son voisin de colonne échangent leur
        rang, les lignes d'une autre colonne entre eux ne bougent pas — et les onglets des colonnes dans cet ordre
        (`Columns.set_order`). Rend vrai si elle a bougé."""
        i = next((k for k, d in enumerate(self.order) if d is dock), None)
        j = self._neighbour(i, step) if i is not None else None
        if j is None:
            return False
        self.order[i], self.order[j] = self.order[j], self.order[i]
        for row, d in enumerate(self.order):             # chaque élément à sa nouvelle ligne
            for widget, col in self.cells.get(id(d), ()):
                self.grid.removeWidget(widget)
                self.grid.addWidget(widget, row, col)
        self._ends()
        self.columns.set_order([d.objectName() for d in self.order])
        return True

    def row_menu(self, dock, at) -> None:
        """Le menu du panneau de la ligne, sans le tableau."""
        chosen = self.columns.show_menu(dock, at, table=False, parent=self)
        if chosen is not None and self.done is not None:   # Échap : rien de fait, le menu d'autour reste ouvert
            self.done()

    def where(self, dock) -> str:
        """Ce que la ligne dit de la disposition du panneau, dans les mots de son menu (demande du 27/11) : « seul »
        (seul à gauche ou à droite), « au-dessus de X », « au-dessous de X », « hors des onglets » (rangé autrement, à
        la souris) ; « détaché » ; rien s'il est masqué (« au centre » : retiré le 06/12, avec le ▣)."""
        kind, other = self.columns.state(dock)
        if kind == 'detache':
            return tr('détaché')
        if kind == 'groupe' and other is not None:
            return tr('dans {0}').format(full_title(other))
        if kind in SIDES:
            return tr('onglet groupe') if self.columns.is_group(dock) else tr('seul')
        if kind == 'dessus' and other is not None:
            return tr('au-dessus de {0}').format(full_title(other))
        if kind == 'dessous' and other is not None:
            return tr('au-dessous de {0}').format(full_title(other))
        return tr('hors des onglets') if kind == 'hors' else ''

    def rows(self) -> list:
        """Les panneaux listés : dans l'ordre de `order` s'il est déjà fait (la fenêtre de la colonne rafraîchie : rien
        ne bouge, 29/11) ; sinon ceux de la colonne d'où le tableau est ouvert d'abord, puis les autres, chacun à son
        rang choisi par les flèches, sinon dans l'ordre où on les voit (`Columns.ordered`). Un panneau né depuis : à la
        fin. Une ligne par panneau (deux panneaux de plugin du même nom : deux lignes)."""
        docks = [d for d in self.columns.ordered(self.side) if self.columns.offered(d)]
        live = {id(d) for d in docks}
        kept = [d for d in self.order if id(d) in live]
        had = {id(d) for d in kept}
        self.order[:] = kept + [d for d in docks if id(d) not in had]
        return list(self.order)

    def choose(self, dock, place: str) -> None:
        """Le panneau `dock` mis à sa place : une colonne (la FAO ouverte pour ses panneaux), ou masqué — aussi par
        un second clic sur la colonne où il est déjà (15/11). Sauf, depuis le 27/11, un panneau montré dans la colonne
        mais pas « seul » dans cette colonne (au-dessus ou au-dessous d'un autre, hors des onglets : `Columns.state`,
        le modèle du menu, 27/11) : le clic lui y donne son onglet (`Columns.set_alone`) ; la palette FAO ainsi cliquée
        ne ferme plus la FAO."""
        c = self.columns
        if place not in SIDES and dock.isHidden():
            pass                                         # déjà masqué : rien (fermer un panneau FAO caché fermerait la FAO)
        else:
            c.win._docks_before_cam = None               # la disposition retenue avant la FAO ne vaut plus
            if place in SIDES and c.side(dock) == place and not dock.isHidden() \
                    and c.state(dock)[0] != place:
                c.set_alone(dock, place)                 # rangé autrement : son onglet, pas masqué (27/11)
            elif place not in SIDES or (c.side(dock) == place and not dock.isHidden() and not dock.isFloating()):
                c.close(dock)
            else:
                c.show_in(dock, place, True)
        if self.done is not None:
            self.done()


def _dock_of(widget) -> tuple:
    """(panneau de colonne, `Columns`) qui montre `widget` ; (None, None) : hors d'un panneau de colonne."""
    dock = widget
    while dock is not None and not isinstance(dock, QDockWidget):
        dock = dock.parentWidget()
    cols = getattr(dock.parentWidget(), 'columns', None) if dock is not None else None
    if cols is None or not any(d is dock for d in cols.docks()):
        return None, None
    return dock, cols


def panel_menu(widget) -> QMenu | None:
    """Le menu du panneau de colonne qui montre `widget` (le même que sa barre de titre), pour un clic droit là où
    sa liste n'a pas de menu propre — une zone vide (demande du 27/11). None : hors d'un panneau de colonne."""
    dock, cols = _dock_of(widget)
    return cols.menu(dock) if dock is not None else None


def add_layout_menu(menu, widget) -> QMenu | None:
    """« Disposition › » au bas du menu contextuel propre d'un élément montré dans une colonne (`widget` : sa liste,
    son arbre…), sans remplacer ce menu : les mêmes entrées que le clic droit du panneau — Seul à gauche, Seul à
    droite, Au-dessus de ›, Au-dessous de ›, Masquer (demande du 27/11). Rien hors d'un panneau de colonne (une fenêtre
    de dialogue, par exemple). Rend le sous-menu, ou None."""
    dock, cols = _dock_of(widget)
    if dock is None:
        return None
    menu.addSeparator()
    sub = QMenu(tr('Disposition'), menu)
    sub.setObjectName('disposition')
    cols.fill_layout(sub, dock)
    menu.addMenu(sub)
    return sub


class ColumnPanel(QFrame):
    """La fenêtre d'une colonne (clic droit sur son bouton, demande du 15/11, 8 h 40) : tous les panneaux que les
    colonnes accueillent, ceux de cette colonne d'abord ; Gauche, Masqué, Droite pour chacun. La même des deux côtés :
    sans titre (demande du 16/11, 23 h 25) ; un clic ailleurs, Échap ou un clic droit dans la fenêtre la ferme."""

    def __init__(self, columns, side: str):
        super().__init__(columns.win, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.columns, self.side = columns, side
        self.setObjectName('columnPanel')
        self.setFrameShape(QFrame.Shape.StyledPanel)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 6, 8)
        lay.setSpacing(4)
        self.body = None
        self._due = False
        self._watching = False                           # le filtre « clic ailleurs » posé sur l'application
        self.order = []                                  # l'ordre des lignes, gardé tant qu'elle est ouverte (29/11)
        # les onglets groupes (demande du 03/12) : créer, ajouter, retirer, défaire
        b = self.groups_button = QToolButton()
        b.setObjectName('groupes')
        b.setText(tr('Groupes'))
        b.setToolTip(tr('Onglets groupes : plusieurs panneaux empilés dans un même onglet de la colonne'))
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = self.groups_menu = QMenu(b)
        menu.setObjectName('groupes')
        menu.aboutToShow.connect(lambda: columns.fill_groups_menu(menu, side))
        menu.triggered.connect(lambda _a: self.refresh_later())
        columns.fill_groups_menu(menu, side)
        b.setMenu(menu)
        lay.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        self.refresh()

    def rows(self) -> list:
        """Les panneaux listés : ceux de cette colonne d'abord, puis les autres (à leur rang choisi, sinon dans l'ordre
        où on les voit) — dans le même ordre tant qu'elle est ouverte, quoi qu'on montre ou masque (demande du
        29/11)."""
        live = {id(d) for d in self.columns.docks()}
        return [d for d in self.order if id(d) in live]

    def shown_here(self, dock) -> bool:
        return self.columns.side(dock) == self.side and not dock.isHidden()

    def refresh_later(self) -> None:
        if not self._due:
            self._due = True
            QTimer.singleShot(0, self.refresh)

    def refresh(self) -> None:
        """Les lignes refaites : un œil, le nom, où le panneau est s'il n'est pas dans cette colonne."""
        self._due = False
        try:
            lay = self.layout()
        except RuntimeError:                             # fenêtre détruite entre-temps
            return
        if self.body is not None:
            self.body.hide()
            self.body.deleteLater()
        # le tableau commun aux deux colonnes : Gauche, Masqué, Droite pour chaque panneau (pas tout de suite refait
        # après un choix : le bouton cliqué est encore là)
        self.body = PanelRows(self.columns, self.side, done=self.refresh_later, parent=self, order=self.order)
        self.eyes, self.choices = self.body.eyes, self.body.choices
        lay.insertWidget(0, self.body)                   # (le bouton « Groupes » dessous, 03/12)
        self.body.show()
        lay.activate()                                   # la taille de la fenêtre d'après ses lignes neuves
        right = self.geometry().right() if self.isVisible() else None
        self.resize(self.sizeHint())
        if right is not None:
            self.clamp(right)                            # élargie vers la gauche, sous son bouton

    def clamp(self, right=None) -> None:
        """Le bord droit gardé (`right`), la fenêtre dans l'écran où elle est."""
        from PySide6.QtGui import QGuiApplication
        g = self.geometry()
        if right is not None:
            g.moveRight(right)
        scr = QGuiApplication.screenAt(g.center()) or self.screen()
        if scr is not None:
            a = scr.availableGeometry()
            g.moveLeft(max(a.left(), min(g.left(), a.right() - g.width())))
            g.moveTop(max(a.top(), min(g.top(), a.bottom() - g.height())))
        self.move(g.topLeft())

    def _eye(self, dock, on: bool) -> None:
        self.columns.show_in(dock, self.side, on)
        self.refresh_later()                             # pas tout de suite : l'œil cliqué est encore là

    def contextMenuEvent(self, ev):                      # noqa: N802 (API Qt)
        self.close()
        ev.accept()

    # --- un clic ailleurs la ferme, comme un menu (sans prendre la souris ni le clavier : le clic va où il est fait) --
    def showEvent(self, ev):                             # noqa: N802 (API Qt)
        super().showEvent(ev)
        app = QApplication.instance()
        if app is not None and not self._watching:
            app.installEventFilter(self)
            self._watching = True

    def hideEvent(self, ev):                             # noqa: N802 (API Qt)
        self._unwatch()
        super().hideEvent(ev)

    def _unwatch(self) -> None:
        app = QApplication.instance()
        if self._watching and app is not None:
            app.removeEventFilter(self)
        self._watching = False

    def eventFilter(self, obj, ev):                      # noqa: N802 (API Qt)
        t = ev.type()
        if t in (QEvent.Type.MouseButtonPress, QEvent.Type.NonClientAreaMouseButtonPress) and self.isVisible():
            try:
                at = ev.globalPosition().toPoint()
            except (AttributeError, RuntimeError):
                return False
            if not self.frameGeometry().contains(at) and QApplication.activePopupWidget() is None:
                # ailleurs : dans VectorDrive, hors de la fenêtre (pas dans le menu d'une de ses lignes)
                import time
                # un second clic droit sur son bouton la ferme sans la rouvrir (le menu vient au relâchement)
                self.columns._panel_shut = (self.side, time.monotonic())
                self.close()
        elif t in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and self.isVisible() \
                and getattr(ev, 'key', lambda: None)() == Qt.Key.Key_Escape:
            # Échap : pour elle, où qu'aille le clavier (elle ne le prend pas : Windows ne l'active pas) — pas un
            # raccourci de la fenêtre ; fermée à l'appui, qui ne va pas plus loin
            ev.accept()
            if t == QEvent.Type.KeyPress:
                self.close()
            return True
        elif t == QEvent.Type.ApplicationDeactivate and self.isVisible():
            self.close()                                 # un clic dans une autre application
        return False

    def keyPressEvent(self, ev):                         # noqa: N802 (API Qt)
        if ev.key() == Qt.Key.Key_Escape:
            self.close()
            ev.accept()
            return
        super().keyPressEvent(ev)
