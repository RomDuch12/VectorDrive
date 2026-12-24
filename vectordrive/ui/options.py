"""F10 : toutes les options, par onglets.

Chaque option est décrite une fois (`SPEC`) : clé des réglages, libellé,
nature, valeur par défaut. La fenêtre se construit d'après la liste ;
`MainWindow.apply_options` met les valeurs en œuvre. `value(settings, key)`
rend la valeur d'une option, avec sa valeur par défaut.
"""
from __future__ import annotations

import pathlib
from dataclasses import dataclass, field

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFontComboBox, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QSpinBox,
                               QTabWidget, QToolButton, QVBoxLayout, QWidget)

from ..app_update import DEFAULT_SOURCE
from ..agent import framing as FR
from ..i18n import tr
from . import workdirs as WD


@dataclass(frozen=True)
class Opt:
    key: str
    label: str
    kind: str                     # float, int, bool, choice, text, folder, folders, file, font, theme, color, workdir
    default: object = None
    lo: float = 0.0
    hi: float = 1e6
    suffix: str = ''
    decimals: int = 3
    choices: tuple = ()           # (valeur, libellé)
    tip: str = ''
    restart: bool = False         # prend effet au prochain démarrage
    extra: dict = field(default_factory=dict)


def F(key, label, default, lo=0.0, hi=1e6, suffix='', decimals=3, **kw):
    return Opt(key, label, 'float', default, lo, hi, suffix, decimals, **kw)


def I(key, label, default, lo=0, hi=100000, suffix='', **kw):
    return Opt(key, label, 'int', default, lo, hi, suffix, 0, **kw)


def B(key, label, default, **kw):
    return Opt(key, label, 'bool', default, **kw)


def C(key, label, default, choices, **kw):
    return Opt(key, label, 'choice', default, choices=tuple(choices), **kw)


#: l'onglet des dossiers de travail (demande du 25/11) : une ligne par usage de `workdirs.USAGES`
WORKDIRS = 'Dossiers de travail'


def _workdir_opt(u) -> Opt:
    """La ligne d'un usage : réglage « dossiers_travail/<usage> » (le dernier utilisé ou toujours ce dossier) ; le
    dossier fixé lui-même dans « dossiers_travail/<usage>_chemin » (`workdirs.path_key`)."""
    return Opt(WD.mode_key(u.key), u.label, 'workdir', WD.LAST, tip=u.tip, extra={'usage': u.key})


SPEC: list[tuple[str, list[Opt]]] = [
    ('Général', [
        C('options/langue', 'Langue', '', [('', 'Langue du système'), ('fr', 'Français'), ('en', 'English')],
          restart=True),
        I('options/annulations', 'Nombre d\'annulations', 200, 10, 2000),
        B('options/annulations_liste', 'Défaire et Refaire montrent la liste des modifications', True,
          tip='Quelques secondes, par-dessus le plan de travail : un clic sur une ligne revient à cette étape'),
        I('options/autosave_min', 'Sauvegarde de récupération toutes les', 3, 1, 60, ' min'),
        I('fichiers/max_recents', 'Fichiers récents retenus', 12, 1, 50),
        B('options/session', 'Fermer sans question et tout rouvrir au démarrage (onglets, dessins modifiés, fenêtre)',
          True, restart=True,
          tip='Les dessins modifiés reviennent tels quels, à enregistrer quand vous le décidez ; '
              'vos fichiers ne sont jamais écrits sans vous'),
        B('options/garder_onglets', 'Fermer un onglet modifié sans question : il est gardé, à rouvrir tel quel',
          True, tip='Le dessin, jamais enregistré ou modifié, est écrit dans le dossier de VectorDrive et revient par '
                    '« Rouvrir un onglet fermé » (Ctrl+Maj+T), même après un redémarrage, noté non enregistré ; vos '
                    'fichiers ne sont jamais écrits'),
        B('options/ouvrir_dernier', 'Rouvrir le dernier dessin au démarrage (sans la session)', False),
        I('options/decimales', 'Décimales des cotes affichées', 3, 0, 6),
        B('vue3d/faces2d_par_face', 'Faces → calques 2D : un calque par face (sinon un par plan commun)', False,
          tip='Décoché : des faces choisies dans le même plan font un seul calque. Aussi au clic droit du bouton '
              '« Faces → calques 2D » (ruban CAO 3D)'),
    ]),
    ('Apparence', [
        Opt('vue/theme', 'Thème', 'theme', 'crepuscule', extra={'systeme': True},     # themes.DEFAULT_KEY
            tip='Thème de l\'interface ; « Suivre le système » prend le thème clair ou sombre préféré'),
        Opt('vue/theme_clair', 'Thème clair préféré', 'theme', 'clair', extra={'only': 'clair'},
            tip='Mode sombre désactivé, ou système en clair'),
        Opt('vue/theme_sombre', 'Thème sombre préféré', 'theme', 'sombre', extra={'only': 'sombre'},
            tip='Mode sombre (Vue > Affichage), ou système en sombre'),
        Opt('vue/accent', 'Couleur d\'accent', 'color', '', tip='Boutons cochés, onglet actif, sélection des listes'),
        B('vue/police_ui_perso', 'Police de l\'interface personnalisée', False),
        Opt('vue/police_ui', 'Police de l\'interface', 'font', 'Segoe UI'),
        I('vue/taille_police_ui', 'Taille du texte de l\'interface (0 : celle du système)', 0, 0, 24, ' pt'),
        C('vue/densite', 'Densité', 'normale', [('compacte', 'Compacte'), ('normale', 'Normale'), ('aeree', 'Aérée')]),
        I('vue/arrondi', 'Arrondi des boutons', 3, 0, 12, ' px'),
        C('vue/onglets_panneaux', 'Taille des onglets des panneaux', '150',
          [('100', '100 %'), ('125', '125 %'), ('150', '150 %'), ('175', '175 %')],
          tip='Onglets des colonnes de panneaux (Calques, Opérations…) : hauteur, icône et texte. Dans une colonne '
              'trop étroite, leurs marges se resserrent, puis les onglets autres que l’onglet courant ne montrent que '
              'leur icône'),
        C('vue/ruban_icones', 'Icônes du ruban', 'normales',
          [('petites', 'Petites'), ('normales', 'Normales'), ('grandes', 'Grandes')]),
        B('vue/ruban_libelles', 'Libellés sous les icônes du ruban', True),
        B('vue/mots_abreges', 'Mots abrégés', False,
          tip='Opé, Surép., Z sûr, Prof., Post, Prog… dans les boutons du ruban, les formulaires et les titres des '
              'listes. Décoché : les mots en toutes lettres. Les menus, les messages et les fichiers écrits ne '
              'changent pas. Un formulaire déjà ouvert suit à sa prochaine ouverture'),
        C('vue/legendes', 'Légendes des groupes du ruban', 'theme',
          [('theme', 'Selon le thème'), ('bandeau', 'Bandeau coloré (TypeEdit)'), ('texte', 'Texte seul'),
           ('aucune', 'Aucune')]),
        B('vue/ruban_reduit', 'Ruban réduit aux onglets (Ctrl+F1, ou le bouton ˄ / ˅ au bout des onglets)', False),
        B('vue/ruban_mode_point', 'Mode Point : montrer son onglet du ruban', True,
          tip='En entrant dans le Mode Point (P), son onglet du ruban paraît ; en sortant, l’onglet d’avant revient'),
        C('vue/disposition', 'Disposition du ruban', 'theme',
          [('theme', 'Selon le thème (TypeEdit 13 : celle de TypeEdit 13)'), ('vectordrive', 'VectorDrive'),
           ('typeedit13', 'TypeEdit 13 (lue dans le TypeEdit 13 du poste)')]),
        Opt('vue/c_fond', 'Plan de travail : fond', 'color', ''),
        Opt('vue/c_page', 'Plan de travail : page', 'color', ''),
        Opt('vue/c_plaque', 'Plan de travail : plaque', 'color', ''),
        Opt('vue/c_grille', 'Plan de travail : grille', 'color', ''),
        Opt('vue/c_selection', 'Plan de travail : objets sélectionnés', 'color', ''),
        Opt('vue/c_apercu', 'Plan de travail : aperçu du tracé', 'color', ''),
        Opt('vue/c_accrochage', 'Plan de travail : accrochage', 'color', ''),
    ]),
    ('Dessin', [
        B('options/proportions', 'Respecter les proportions (case cochée par défaut)', True,
          tip='État de la case « Conserver les proportions » du panneau Dimensions'),
        B('meme_taille/proportions', 'Même taille : garder les proportions', False),
        C('dessin/rectangle_selection', 'Rectangle de sélection', 'touche',
          [('touche', 'Objets touchés'), ('inclus', 'Objets entièrement inclus')],
          tip='Ce que prend un rectangle tiré, en 2D ou en 3D, dans n’importe quel sens. La touche E le change pendant '
              'le geste, bouton tenu : le choix est gardé. Maj au départ : les objets dont le cadre englobant est '
              'touché'),
        B('dessin/garder_hors_courbe', 'Mode Point : supprimer un point en courbe garde ses points hors courbe voisins, '
          'rattachés au point le plus proche', True,
          tip='Coché : ils restent à leur place, liés aux points en courbe les plus proches, et tirent encore la '
              'courbe. Décoché : ils partent avec le point. Un point hors courbe supprimé part toujours seul'),
        C('repartir/mode', 'Répartir H, Répartir V', 'egal',
          [('egal', 'Entre le premier et le dernier'), ('espace', 'À un espace de x mm, depuis le premier')],
          tip='Objets (entre leurs bords), ou points en Mode Point. Aussi au clic droit sur Répartir H et Répartir V'),
        F('espacer/ecart', 'Espace de Répartir, Espacer H et Espacer V', 2.0, -10000, 10000, ' mm',
          tip='Pour Répartir : quand il se fait à un espace de x mm. Négatif : les objets se recouvrent d’autant'),
        F('options/deplacement', 'Déplacement au clavier (flèches)', 1.0, 0.001, 1000, ' mm'),
        F('options/ecart_pas', 'Écart ajouté au pas proposé par Ctrl+flèche', 0.0, -1000, 1000, ' mm'),
        I('options/delai_deplacement', 'Maintien avant déplacement à la souris', 250, 0, 3000, ' ms',
          tip='Temps pendant lequel le bouton reste appuyé sur une forme avant qu’un glisser la déplace (0,25 s par '
              'défaut) : un clic qui bouge un peu ne déplace rien par mégarde'),
        F('options/grille', 'Pas de la grille d\'accrochage', 5.0, 0.01, 1000, ' mm'),
        I('options/tolerance', 'Tolérance d\'accrochage', 8, 2, 50, ' px',
          tip='Le rayon d’attraction de la fenêtre des accrochages (F3) : le même réglage'),
        I('options/surbrillance', 'Épaisseur de la surbrillance de la sélection', 2, 1, 12, ' px',
          tip='Épaisseur du trait des objets sélectionnés (2 px par défaut)'),
        B('options/accrochage', 'Accrochage actif au démarrage', True,
          tip='La première fois ; ensuite, avec « Reprendre les accrochages de la dernière fois », l’accrochage '
              'revient comme on l’a laissé'),
        B('accrochage/retenir', 'Reprendre les accrochages de la dernière fois', True,
          tip='Au lancement, les accrochages reviennent comme à la fermeture : actifs ou non, points accrochés, '
              'repérage et repérage polaire. Décoché : ceux d’office à chaque lancement'),
        C('accrochage/marqueurs', 'Marqueurs du repérage (F11)', 'main',
          [('main', 'À la main'), ('auto', 'Automatiques, au survol')],
          tip='À la main : vous posez et retirez les marqueurs sur lesquels le curseur s’aligne (commande « Marqueur '
              'de repérage », touche W d’office) ; ils restent d’un outil à l’autre, jusqu’à Échap avec la flèche ; '
              'Maj+W les efface tous. Automatiques : les quatre derniers points '
              'accrochés survolés. Aussi dans le panneau des accrochages (F3) et au clic droit sur Repérage'),
        Opt('texte/police', 'Police par défaut', 'font', 'Arial'),
        F('texte/hauteur', 'Hauteur de texte par défaut', 5.0, 0.05, 2000, ' mm'),
        I('polices/propositions', 'Reconnaissance de police : nombre de propositions', 5, 1, 50,
          tip='Liste des polices › « Reconnaître la sélection » : les polices les plus proches des lettres en courbes '
              'sélectionnées'),
        F('options/cote_texte', 'Hauteur du texte des cotes', 3.5, 0.1, 100, ' mm', 2),
        F('marqueur/taille', 'Taille des marqueurs', 3.0, 0.1, 200, ' mm'),
        F('plaque/largeur', 'Plaque des nouveaux dessins : largeur', 500.0, 1, 10000, ' mm'),
        F('plaque/hauteur', 'Plaque des nouveaux dessins : hauteur', 400.0, 1, 10000, ' mm'),
        F('plaque/epaisseur', 'Plaque des nouveaux dessins : épaisseur', 50.0, 0, 1000, ' mm'),
        F('plaque/rayon', 'Plaque des nouveaux dessins : rayon des coins', 10.0, 0, 5000, ' mm'),
        C('plaque/origine', 'Plaque des nouveaux dessins : origine (0, 0)', 'centre',
          [('centre', 'Au centre de la plaque'), ('coin', 'Au coin bas-gauche')]),
        B('proprietes/outil', 'Reproduire les propriétés : outil', True),
        B('proprietes/plein', 'Reproduire les propriétés : remplissage', True),
        B('proprietes/calque', 'Reproduire les propriétés : calque', True,
          tip='Les objets qui reçoivent les propriétés passent dans le calque de l\'objet de départ'),
        B('proprietes/texte', 'Reproduire les propriétés : mise en forme des textes', True,
          tip='Police, hauteur, largeur, espacements, alignement et styles, d\'un texte à des textes'),
        F('axe/debord', 'Ligne d\'axe : débord au-delà des traits', 2.0, 0, 1000, ' mm'),
        B('axe/tirets', 'Ligne d\'axe en trait mixte (type CENTER)', False,
          tip='Tirets longs et courts, un tiret long à chaque bout'),
        F('axe/echelle', 'Ligne d\'axe : échelle du trait mixte', 0.25, 0.01, 100, ' ×', 2,
          tip='1 : motif CENTER des DAO (tiret long de 31,75 mm) ; 0,25 : tiret long de 7,9 mm'),
        B('dessin/points_minimaux', 'Points minimaux : décalages, booléens, Pathfinder, lissages, hachures, ombre et '
          'tampon avec le moins de nœuds possible', True,
          tip='Comme TypeEdit : des droites, des arcs de cercle exacts et des courbes de Bézier dont les points hors '
              'courbe portent la forme, au lieu de courbes chargées de nœuds rapprochés ; coins vifs gardés. '
              'Décoché : les tracés tels que les calculs les rendent, comme avant'),
        F('dessin/points_tolerance', 'Points minimaux : écart toléré', 0.01, 0.0005, 1.0, ' mm', 4,
          tip='Le plus grand écart permis entre le tracé calculé et le tracé aux points minimaux (la Courbe lisse '
              'garde son propre écart de tracé)'),
    ]),
    ('Affichage', [
        B('vue/regles', 'Règles', True),
        B('vue/grille_visible', 'Grille visible au démarrage', False),
        B('vue/sens', 'Sens de parcours visible au démarrage', False),
        B('vue/fleches_sens', 'Flèches de sens au départ des contours', False,
          tip='Une flèche au point de départ de chaque contour, dans le sens du parcours. À part de « Sens » '
              '(Ctrl+7), qui colore les contours selon leur sens, sans flèche'),
        B('vue/remplissage', 'Contours fermés remplis au démarrage', False),
        C('vue/remplissage_mode', 'Mode du remplissage (Ctrl+9)', 'densite',
          [('densite', 'Densité'), ('pair', 'Pair-impair')],
          tip='Densité : chaque contour fermé est rempli de sa couleur, translucide ; les teintes s’ajoutent là où ils '
              'se recouvrent. Pair-impair : dans un groupe, un contour inclus dans un autre y fait un trou, seule la '
              'surface entre les deux est colorée, d’une teinte unie. Aussi au clic droit sur Remplissage'),
        B('vue/images_dessous', 'Images toujours sous les contours', True,
          tip='Une image (photo, scan) ne cache jamais un contour, quel que soit son calque ; une image peut rester à '
              'son rang (« Images du dessin »). Les images exportées, le PDF, l’AI et le BAT font de même, sauf '
              'qu’une image posée sur une surface pleine y reste au-dessus d’elle'),
        B('vue/onglets_calques', 'Calques en onglets', False),
        B('vue/panneau_fao', 'Panneau FAO ouvert au démarrage', False),
        F('vue/zoom_pas', 'Pas du zoom (Rapprocher / Éloigner)', 1.4, 1.05, 4, '×', 2),
        I('vue/poignees', 'Taille des poignées de sélection', 7, 4, 20, ' px'),
    ]),
    ('Fichiers', [
        B('import/raccord_dxf', 'Raccorder les contours des DXF à l\'ouverture', True),
        F('raccord/tolerance', 'Tolérance de raccord', 0.01, 0.0001, 10, ' mm', 4),
        B('import/couleurs', 'Couleurs des fichiers lus gardées (DXF, SVG, PDF, EPS, AI : une couleur = un outil)', True,
          tip='Chaque couleur du fichier devient un outil du dessin, dans l\'ordre où elle apparaît (le blanc '
              'des DAO compte pour le noir) ; décoché : tout à l\'outil 1'),
        C('import/traits', 'Traits des PDF et AI', 'demander',
          [('demander', 'Demander quand le fichier offre le choix'),
           ('filaire', 'Filaire seul (le tracé)'),
           ('les_deux', 'Filaire + contours fermés des traits (calque à part)'),
           ('contours', 'Contours fermés des traits seuls')],
          tip='Un tracé peint d’un trait épais (Illustrator, PDF) : ses contours fermés suivent l’épaisseur, '
              'les bouts, les jointures et les tirets du fichier, comme « Vectoriser le contour » ; '
              'ajoutés dans un calque « … · contours des traits », ou à la place du tracé. « Demander » : une fenêtre '
              'propose les versions (et les pages) du fichier ouvert ou importé seul ; plusieurs fichiers ensemble, '
              'mails et traitements automatiques : filaire seul'),
        C('import/articles', 'Importer (Ctrl+I, glisser-déposer) : le fichier importé', 'un',
          [('un', 'Un article (un groupe par calque du fichier)'),
           ('objet', 'Un objet par contour (comme le fichier)')],
          tip='Un article est une gravure du BAT et du devis : d’office tout le fichier en fait un, comme l’import '
              'd’un mail ; ses calques sont gardés (plusieurs calques : un article par calque ; masqués, '
              'verrouillés : laissés tels quels). Dégrouper ou Grouper ensuite selon la demande'),
        B('export/dxf_noir', 'DXF écrits : le noir aussi en couleur vraie (TypeEdit le garde noir)', True,
          tip='Le noir porte dans un DXF le numéro 7, « blanc ou noir selon le fond » : TypeEdit le dessine en blanc, '
              'invisible sur sa page, sauf si la couleur vraie est écrite aussi. Décoché : le numéro 7 seul, pour un '
              'logiciel à fond noir (AutoCAD…) où un noir vrai ne se verrait pas.'),
        C('export/dxf_courbes', 'DXF écrits : courbes', 'splines',
          [('splines', 'En courbes exactes (SPLINE) : AutoCAD, TypeEdit'),
           ('arcs', 'En arcs raccordés à 0,005 mm : tous les logiciels, LibreCAD compris')],
          tip='Une courbe de Bézier part dans un DXF en SPLINE, exacte. LibreCAD ignore les nœuds des SPLINE et la '
              'déforme dès qu’elle a plusieurs morceaux ; en arcs de cercle raccordés, le tracé est lu à '
              'l’identique partout, à 0,005 mm de la courbe.'),
        Opt('polices/dossiers', 'Dossiers de polices supplémentaires', 'folders', '',
            tip='Dossiers séparés par ; (polices TypeEdit, Type3, réseau…)'),
        Opt('symboles/dossiers_extra', 'Dossiers de symboles supplémentaires', 'folders', '', restart=True),
        B('symboles/poser_au_clic', 'Bibliothèque : double-clic, puis un clic pour poser le dessin '
          '(sinon : au centre de la vue)', True),
        C('fichiers/format_enregistrement', 'Format d’enregistrement d’office', 'vnd',
          [('vnd', 'VND (TypeEdit), avec un .vdz compagnon si besoin'), ('vdz', 'VDZ (VectorDrive : garde tout)')],
          tip='Proposé par Ctrl+S pour un dessin jamais enregistré et par « Enregistrer sous » ; un fichier ouvert se '
              'réenregistre dans son format. Les autres formats (DXF, SVG, PDF…) restent au choix dans la boîte'),
        C('vnd/compagnon', 'Enregistrement dans un autre format que VDZ : fichier .vdz compagnon', 'besoin',
          [('besoin', 'si des données ne tiennent pas dans ce format'), ('toujours', 'toujours'),
           ('jamais', 'jamais')],
          tip='Enregistrer en VND, DXF, SVG, PDF… écrit le fichier demandé avec tout ce que son format garde ; le '
              'compagnon (piece.vdz pour un VND, piece.dxf.vdz pour un DXF) garde le reste et est relu à '
              'l\'ouverture. Exporter n\'en écrit jamais.'),
        B('ouvrir/navigateur', 'Ouvrir (Ctrl+O) : navigateur de VectorDrive (sinon la boîte du système)', True),
        C('ouvrir/police_absente', 'Dessin ouvert dont une police manque sur le poste', 'copie',
          [('copie', 'Ses textes en VD Géo dans une copie du calque (l’original caché, intact)'),
           ('remplacement', 'Police de remplacement, dans le calque')],
          tip='La police installée ensuite, VectorDrive ouvert, les textes du calque d’origine se redessinent dans '
              'leur police : montrez-le, retirez la copie'),
        B('navigateur/caches', 'Ouvrir et Bibliothèque : montrer les éléments masqués (cachés ou système)', False),
        C('navigateur/vue', 'Ouvrir : affichage', 'details', [('details', 'Détails (comme Windows)'),
                                                              ('vignettes', 'Vignettes')]),
        C('navigateur/tri', 'Ouvrir : tri', 'nom', [('nom', 'Nom'), ('date', 'Date (récents d\'abord)'),
                                                    ('taille', 'Taille (gros d\'abord)'), ('type', 'Type')]),
        I('navigateur/taille', 'Ouvrir : taille des vignettes', 160, 48, 512, ' px'),
        B('vnd/copie_bak', 'Copie .vnd.bak avant d\'écrire par-dessus un VND', True),
        B('vnd/textes_vivants', 'Enregistrement en VND : textes TypeEdit modifiables', True,
          tip='Textes en police installée dans Windows ou de TypeEdit, sans mise en forme que TypeEdit ne garde pas ; '
              "les autres en courbes (le compte rendu de l'enregistrement dit pourquoi)"),
        B('vnd/premier_plan_montre', 'Enregistrement en VND : le premier calque qui a quelque chose à montrer écrit '
          'en tête', False,
          tip='TypeEdit 13 n’affiche à l’ouverture que son premier plan : un premier plan vide ou masqué donne une page '
              'blanche. Décoché : les calques dans l’ordre du dessin'),
        B('symboles/textes_vivants', 'Symboles créés : textes TypeEdit modifiables', True,
          tip='Comme pour un VND : les textes en police installée dans Windows ou de TypeEdit ; les autres en courbes'),
        B('symboles/couleurs', 'Symboles créés : couleurs gardées (bloc VectorDrive en fin de fichier, que '
          'TypeEdit ne lit pas)', True),
        C('symboles/format', 'Symboles créés : format', 'smb',
          [('smb', 'SMB (TypeEdit)'), ('dxf', 'DXF'), ('smb+dxf', 'SMB et DXF'),
           ('vdz', 'VDZ (VectorDrive : tout est gardé)')],
          tip='Pour « Créer un symbole » et « Ajouter la sélection » de la Bibliothèque, qui lit ces formats'),
        F('image/dpi', 'Export d\'image : résolution', 300.0, 10, 4800, ' ppp', 0),
        Opt('import/convertisseur_cao', 'Convertisseur CATIA → STEP (ligne de commande)', 'text', '',
            tip='Pour ouvrir les .CATPart / .CATProduct / .cgr : par exemple "C:\\…\\convertisseur.exe" '
                '{entree} {sortie} ; VectorDrive lit ensuite le STEP écrit'),
        Opt('texte/langue_orthographe', 'Langue du correcteur d\'orthographe (vide : celle du poste ; ex. fr-FR)', 'text', ''),
        Opt('import/inkscape', 'Inkscape (pour ouvrir CorelDRAW, EMF, WMF, Visio)', 'text', '',
            tip='Chemin d\'inkscape.exe, s\'il n\'est pas à sa place habituelle. Vide : VectorDrive le cherche'),
        Opt('import/oda', 'ODA File Converter (pour ouvrir et enregistrer les DWG)', 'file', '',
            tip='Chemin d\'ODAFileConverter.exe (gratuit, Open Design Alliance), s\'il n\'est pas à sa place '
                'habituelle. Vide : VectorDrive le cherche dans Program Files\\ODA',
            extra={'open': True, 'filter': 'ODAFileConverter (ODAFileConverter*)'}),
        Opt('import/solidcraft', 'SolidCraft (pour ouvrir les conceptions .sc entières)', 'file', '',
            tip='Chemin de solidcraft-cli.exe, s\'il n\'est pas à sa place habituelle. Vide : VectorDrive le cherche '
                'dans Program Files\\SolidCraft. Sans lui, une conception .sc montre seulement son aperçu enregistré '
                'et les pièces STEP ou maillées qu\'elle importe',
            extra={'open': True, 'filter': 'solidcraft-cli (solidcraft-cli*)'}),
        C('export/dwg_version', 'DWG enregistrés : version', 'ACAD2018',
          [('ACAD2018', 'AutoCAD 2018 et après'), ('ACAD2013', 'AutoCAD 2013 à 2017'),
           ('ACAD2010', 'AutoCAD 2010 à 2012'), ('ACAD2007', 'AutoCAD 2007 à 2009'),
           ('ACAD2004', 'AutoCAD 2004 à 2006'), ('ACAD2000', 'AutoCAD 2000 à 2002'),
           ('ACAD14', 'AutoCAD R14'), ('ACAD12', 'AutoCAD R12')],
          tip='Pour un destinataire équipé d\'un AutoCAD ancien : la version que son logiciel ouvre'),
    ]),
    (WORKDIRS, [_workdir_opt(u) for u in WD.USAGES.values()]),
    ('FAO', [
        Opt('fao/post', 'Post-processeur (machine) du dessin et des nouveaux dessins', 'post', '',
            tip='Programme écrit par « Post-traiter » : le choix vaut pour le dessin ouvert et pour les nouveaux '
                'dessins (les post-processeurs viennent des plugins et des fiches machine)'),
        I('fao/opacite', 'Opacité des panneaux FAO détachés et des formulaires', 94, 40, 100, ' %',
          tip='100 % : opaques ; en dessous, le dessin se devine au travers'),
        Opt('fao/bibliotheque', 'Bibliothèque d\'outils (Mes outils) : fichier', 'file', '',
            tip='Fichier tools.json de Mes outils ; vide : outils/tools.json du dossier des données de VectorDrive'),
        Opt('fao/machines', 'Dossier des fiches machine TypeEdit (.MAH)', 'folder', ''),
        Opt('fao/outils_sans_numero', 'Listes d’outils sans le numéro (T…) pour ces machines', 'machines', '',
            tip='Seulement l’affichage des listes d’outils (outils du dessin, formulaire d’opération, opérations, '
                'gammes) : le numéro reste dans la fiche de l’outil, ses bulles et les programmes. Les machines '
                'viennent des plugins'),
        F('fao/z_degagement', 'Z de sécurité haut des nouvelles opérations : au-dessus du brut jamais usiné', 2.0, 0,
          200, ' mm', tip='Traversées en rapide d’une forme à l’autre et remontées en rapide avant de traverser ; '
                          'chaque opération garde le sien (formulaire › Entrées et liaisons). Une fiche machine '
                          'TypeEdit (.MAH) dont la hauteur entre contours (Zp) est plus haute relève les traversées '
                          'à Zp'),
        F('fao/z_surface', 'Z de sécurité bas des nouvelles opérations : au-dessus des zones déjà usinées (0 = sans)',
          0.2, 0, 50, ' mm',
          tip='Une traversée dont tout le trajet reste au-dessus de ce qu’un surfaçage ou une poche d’avant a vidé '
              'passe à cette hauteur ; au-dessus de ce qui n’est pas usiné, le Z de sécurité haut. Une hauteur entre '
              'contours (Zp) plus haute dans la fiche machine relève ces traversées à Zp, et le programme le dit'),
        F('fao/z_approche', 'Hauteur d\'approche des nouvelles opérations (descente verticale avant la plongée)',
          0.5, 0, 100, ' mm',
          tip='Jamais pour les traversées d’une forme à l’autre : elles passent au Z de sécurité haut, ou bas '
              'au-dessus de ce qui est déjà usiné. Programme DATRON (SimPL) : plus basse que l’approche de la fiche '
              'machine (Zg), la descente rapide s’arrête à Zg et la plongée continue en avance ; le programme le '
              'dit. Le programme ISO ne lit pas Zg : seule la hauteur entre contours (Zp), comptée au-dessus du '
              'dessus de la matière, y relève les traversées'),
        C('fao/depart', 'Départ des contours fermés des nouvelles opérations', 'proche',
          [('proche', 'Au plus près (moins de déplacements)'), ('dessin', 'Point de départ du dessin (comme TypeEdit)')],
          tip='Les points de départ choisis à la main (Mode Point) sont toujours respectés'),
        B('fao/rampe', 'Entrée en rampe des nouveaux détourages, poches et tracés (TypeEdit : plongée angulaire)', True,
          tip='Les passes connectées (TypeEdit : ConnectToolpath) vont avec la rampe dans VectorDrive ; TypeEdit, lui, '
              'demande de couper la plongée angulaire pour connecter les passes'),
        B('fao/gravure3d_flancs', 'Gravure 3D des nouvelles opérations : passes sur les flancs avant le fond', False,
          tip='Sans : comme TypeEdit, le fond et le bord à chaque passe'),
        C('fao/gravure3d_fond', 'Gravure 3D des nouvelles opérations : distance entre les passes du fond', 'pointe',
          [('pointe', '50 % de la pointe de l\'outil (comme TypeEdit)'),
           ('crete', 'Sans crête de plus de 0,02 mm (deux fois moins de passes)')]),
        B('fao/outil_propose', 'Mode expert : un nouveau parcours propose et vérifie l’outil conseillé', True,
          tip='Le plus gros outil adapté qui atteint tous les détails (outils du document et Mes outils de la '
              'machine) est choisi d’office ; la vérification s’écrit sous l’outil'),
        B('fao/rapides', 'Afficher les rapides', True),
        C('fao/rapides_bloquer', 'Vérification des rapides : bloquer la sortie du programme', 'non',
          [('non', 'Non : avertir seulement'), ('matiere', 'Si un rapide entre dans la matière ou la frôle'),
           ('tous', 'Pour tout rapide suspect (sous le Z de sécurité compris)')],
          tip='Avant l’écriture, chaque déplacement rapide des parcours et du programme relu est comparé à la '
              'matière (brut, zones déjà usinées, profil de l’outil) ; les cas sont toujours montrés'),
        F('fao/rapides_seuil', 'Vérification des rapides : hauteur minimale au-dessus de la matière (0 = le Z de '
          'sécurité de la zone traversée)', 0.0, 0, 50, ' mm',
          tip='0 : au-dessus du brut jamais usiné, le dégagement de l’opération ; au-dessus d’une zone déjà usinée, '
              'son dégagement sur l’usiné'),
        C('fao/formes_parcours', 'Forme à la base d’un parcours calculé, déplacée ou modifiée', 'demander',
          [('demander', 'Demander : dupliquer le dessin ou mettre à jour les parcours'),
           ('clignoter', 'Son contour clignote 2 s (Ctrl+Z pour revenir)'),
           ('bloquer', 'Bloquée : la modification est défaite aussitôt'),
           ('rien', 'Aucune alarme (comme le mode FAO de TypeEdit)')]),
        B('fao/panneaux_onglet', 'Onglet CAD : ranger les panneaux FAO ; un onglet FAO les rétablit', True),
        B('fao/programme_texte_colonne', 'Programme machine : le texte dans une colonne à part, à côté des parties',
          True, tip='Quand la fenêtre Programme montre des parties de la machine (Paramètres programme, '
                    'Opérations) : le texte du programme dans sa propre colonne, détachable. Décoché : sous '
                    'les parties'),
        F('fao/simulation_pas', 'Pas de la simulation (0 = automatique)', 0.0, 0, 2, ' mm'),
        F('fao/vitesse_rapide', 'Temps estimé : vitesse des rapides', 15000.0, 100, 200000, ' mm/min', 0),
        F('fao/acceleration', 'Temps estimé : accélération', 1000.0, 10, 100000, ' mm/s²', 0),
        F('fao/changement_outil', 'Temps estimé : changement d\'outil', 10.0, 0, 600, ' s', 1),
        B('fao/reglages_libelles', 'Réglages FAO : libellés sous les icônes', True,
          tip='Sans : les icônes seules, le nom du réglage dans sa bulle d’aide. La fenêtre Réglages FAO (bouton '
              '« Réglage… » du panneau FAO) a la même case'),
        F('fao/liens_marge', 'Ensembles liés : marge autour du passage des opérations', 5.0, 0, 1000, ' mm', 1,
          tip='Une opération liée est rattachée aux opérations qu’elle utilise là où elles passent : objets usinés, '
              'multicopie, deux diamètres du plus gros outil, surépaisseurs, entrées et sorties, plus cette marge'),
        B('fao/liens_partout', 'Ensembles liés : lier sans tenir compte de la place', False,
          tip='Coché : une opération liée est rattachée à toutes les opérations qu’elle utilise, où qu’elles '
              'usinent (deux pièces de la même plaque ne basculent plus à part)'),
        B('fao/outils_inconnus', 'Programme lu : proposer ses outils inconnus (les créer ou choisir des outils '
          'existants)', True,
          tip='À la lecture d’un programme (SimPL, ISO…), une fenêtre propose ses outils absents des bibliothèques'),
        Opt('fao/chemins_programmes', 'Programmes appelés : chemin machine = chemin du poste', 'text', '',
            tip='Appels externes d\'un programme (SimPL usermodule…) : le chemin vu de la machine remplacé par '
                'celui du poste pour suivre le programme appelé, par exemple « network:T:\\=\\\\serveur\\partage » ; '
                'plusieurs correspondances séparées par ; (sinon : chemin tel quel, puis dossier du programme)'),
    ]),
    ('BAT', [
        C('bat/after_pdf', 'Une fois un PDF écrit (BAT, devis)', 'ouvrir',
          [('ouvrir', 'Ouvrir le PDF'), ('dossier', 'Ouvrir le dossier contenant'), ('rien', 'Ne rien ouvrir')],
          tip='Le PDF s’ouvre dans le lecteur de PDF de Windows ; le dossier s’ouvre avec le PDF sélectionné'),
        C('bat/garde_tarifs', 'Tarifs changés dans un BAT : gardés pour les prochains devis', 'bouton',
          [('bouton', 'Seulement avec le bouton « Garder pour les prochains devis »'),
           ('validation', 'Tout seuls, à la validation du BAT')],
          tip='« Tout seuls » : une fois le BAT écrit ou imprimé, les tarifs et montants changés depuis sa fenêtre '
              'deviennent ceux de ce poste, et la barre d’état dit lesquels ; rien si le BAT est annulé. Le bouton '
              'sert encore à les garder avant, ou à en écarter'),
        C('bat/page', 'Format', 'A4', [('A4', 'A4'), ('A3', 'A3'), ('A5', 'A5'), ('Letter', 'Letter')]),
        C('bat/orientation', 'Orientation', 'portrait', [('portrait', 'Portrait'), ('paysage', 'Paysage'),
                                                         ('auto', 'Selon le dessin')]),
        C('bat/scale_mode', 'Échelle', 'vues', [('vues', '1:1 cotée + agrandissement ou réduction'),
                                                 ('reelle', 'Taille réelle (réduite si besoin)'),
                                                 ('normalisee', 'Échelle normalisée'), ('ajuster', 'Ajustée à la page'),
                                                 ('imposee', 'Imposée (ci-dessous)')]),
        F('bat/scale', 'Échelle imposée (2 = 2:1, 0,5 = 1:2)', 1.0, 0.01, 100, '', 3),
        B('bat/title_block', 'Cartouche', True),
        C('bat/cell_text', 'Cartouche : textes longs', 'ajuster',
          [('ajuster', 'Ajuster à la case'), ('lignes', 'Retour à la ligne'), ('taille', 'Taille de police')],
          tip='Un texte trop long ne sort jamais de sa case : il rapetisse, ou la case s’allonge, ou ce qui dépasse '
              'est coupé (et c’est dit)'),
        F('bat/cell_size', 'Cartouche : taille de police fixée', 3.2, 0.5, 40, '', 1),
        C('bat/cell_unit', 'Cartouche : unité de cette taille', 'mm',
          [('mm', 'mm (hauteur des capitales)'), ('pt', 'points')]),
        B('bat/dims', 'Cotes d\'encombrement', True),
        B('bat/legend', 'Légende des outils', True),
        F('bat/enlarge_below', 'Agrandissement proposé sous', 30.0, 0, 1000, ' mm', 1,
          tip='Une pièce plus petite que cette taille reçoit aussi une vue agrandie'),
        B('bat/enlarge', 'Toujours ajouter une vue agrandie', False),
        F('bat/margin', 'Marge', 10.0, 0, 60, ' mm', 1),
        Opt('bat/author', 'Établi par', 'text', ''),
        Opt('bat/company', 'En-tête : entreprise', 'text', ''),
        Opt('bat/logo', 'En-tête : logo (image ou dessin)', 'file', '',
            tip='Imprimé en haut à gauche de chaque BAT (10 mm de haut) ; un dessin (SVG, PDF, DXF…) reste en tracés exacts',
            extra={'open': True, 'filter': 'Images et dessins (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.heic '
                                            '*.heif *.avif *.svg *.pdf *.ai *.eps *.dxf *.vnd *.gvt *.smb)'}),
        Opt('bat/clients', 'Carnet de clients : dossier', 'folder', '',
            tip='Noms et logos des clients du BAT (les logos y sont copiés). Vide : dans les données de VectorDrive ; '
                'un dossier partagé sert à tous les postes'),
        B('bat/mail_suivi', 'Proposer un BAT pour chaque .eml téléchargé (webmail)', False,
          tip='Un message enregistré par « Télécharger (.eml) » du webmail arrive dans le dossier suivi : la barre '
              'd’état propose « BAT depuis ce mail ? », rien n’est créé sans votre accord'),
        Opt('bat/mail_dossier', 'Dossier suivi pour les .eml', 'folder', '',
            tip='Vide : le dossier Téléchargements de Windows'),
        Opt('bat/mailcraft_cli', 'MailCraft : programme mailcraft-cli', 'file', '',
            tip='Pour « Demande depuis MailCraft… », les brouillons de « Répondre par mail… » et « Ouvrir dans '
                'MailCraft… » (mcp --connect vers MailCraft ouvert sur ce poste, 127.0.0.1 : nouveau message et '
                'pièces jointes seulement). Vide : cherché là où MailCraft s’installe ; jamais d’envoi',
            extra={'open': True, 'filter': 'Programme (*.exe);;Tous les fichiers (*)'}),
        I('bat/mailcraft_port', 'MailCraft : port du canal de contrôle', 7991, 1024, 65535,
          tip='Pour « Ouvrir dans MailCraft… » : MailCraft lancé par « mailcraft --control 7991 » (le même port). La '
              'clé de contrôle vient de MAILCRAFT_CONTROL_KEY ou du fichier que MailCraft écrit : VectorDrive ne la '
              'lit ni ne la garde ; rien n’est envoyé'),
        Opt('bat/thunderbird', 'Thunderbird : programme', 'file', '',
            tip='Pour « Ouvrir dans Thunderbird… » (thunderbird -compose : nouveau message prérempli, pièces '
                'jointes) ; vide : cherché là où Windows le connaît et là où Thunderbird s’installe ; jamais d’envoi',
            extra={'open': True, 'filter': 'Programme (*.exe);;Tous les fichiers (*)'}),
        Opt('bat/outlook', 'Outlook : programme', 'file', '',
            tip='Pour « Ouvrir dans Outlook… » (Outlook classique, OUTLOOK.EXE) ; vide : cherché là où Windows le '
                'connaît et là où Office s’installe ; jamais d’envoi',
            extra={'open': True, 'filter': 'Programme (*.exe);;Tous les fichiers (*)'}),
        C('bat/outlook_mode', 'Outlook : ouvrir le message', 'eml',
          [('eml', 'Par un .eml à envoyer (/eml : accents, toutes les pièces, fil d’origine)'),
           ('ligne', 'Par la ligne de commande (/m et /a : une pièce au plus, sinon le .eml)')]),
        Opt('bat/mail_journal', 'Journal des demandes traitées : dossier', 'folder', '',
            tip='Une ligne par demande importée depuis un mail (date, technicien, client, réf(s)), dans le fichier '
                'demandes_mail.jsonl de ce dossier ; un dossier partagé sert à tous les postes. Vide : le dossier '
                'du carnet de clients'),
        B('bat/mono', 'Noir et blanc', False),
        C('bat/fill_mode', 'Coloriage', 'contour', [('contour', 'Couleur des contours (pleins et vides alternés)'),
                                                    ('noir', 'Logo en noir (contours fermés : pleins et vides alternés)'),
                                                    ('teinte', 'Teinte claire de la couleur de l\'outil')]),
        C('bat/title_color', 'Couleur du cartouche', '', [('', 'Noir'), ('logo', 'Prise sur le logo'), ('#1f4e9c', 'Bleu'),
                                                          ('#b22222', 'Rouge'), ('#2e7d32', 'Vert'),
                                                          ('#d46a00', 'Orange'), ('#6b6b6b', 'Gris')]),
        B('bat/theme_all', 'Thème : cette couleur aussi pour le cadre, l\'en-tête et les cotes', False),
        C('bat/decimals', 'Précision des cotes', '2', [('0', '0 décimale'), ('1', '1 décimale'), ('2', '2 décimales'),
                                                       ('3', '3 décimales'), ('4', '4 décimales')]),
        B('bat/keep_zeros', 'Garder les zéros de la fin (12,50)', False),
        B('bat/show_bruts', 'Bruts des ensembles, cotés à part', True),
    ]),
    ('Impression', [
        C('impression/quoi', 'Imprimer (Ctrl+P), la première fois', 'demander',
          [('demander', 'La sélection, sinon la plaque'), ('bat', 'La page BAT'), ('dessin', 'Tout le dessin')],
          tip='Ensuite, la fenêtre Imprimer reprend vos derniers choix'),
        C('impression/format', 'Format de la feuille', 'A4', [('A4', 'A4'), ('A3', 'A3'), ('A5', 'A5'),
                                                              ('Letter', 'Letter'), ('A6', 'A6'), ('A2', 'A2'),
                                                              ('A1', 'A1')]),
        C('impression/orientation', 'Orientation', 'portrait', [('portrait', 'Portrait'), ('paysage', 'Paysage'),
                                                                ('auto', 'Selon le dessin')]),
        C('impression/echelle', 'Échelle du dessin', '1', [('1', '1:1 (taille réelle)'), ('2', '2:1'), ('5', '5:1'),
                                                           ('0.5', '1:2'), ('0.2', '1:5'),
                                                           ('ajuster', 'Ajustée à la feuille')]),
        B('impression/reduire', 'Réduire le dessin s\'il dépasse la feuille', True),
        B('impression/mosaique', 'Plus grand que la feuille : à l\'échelle sur plusieurs feuilles (mosaïque)', False,
          tip='Au lieu de le réduire : feuilles repérées A1, B1… avec 6 mm de recouvrement pour les assembler'),
        C('impression/position', 'Position sur la feuille', 'centre',
          [('centre', 'Centré'), ('coin', 'En bas à gauche, à la marge')]),
        F('impression/marge', 'Marge', 10.0, 0, 60, ' mm', 1),
        B('impression/plaque', 'Imprimer la plaque (pointillés)', True),
        B('impression/couleurs', 'En couleurs (celles des outils, comme « Couleurs » à l’écran)', False,
          tip='Décoché : tout en noir. La fenêtre Imprimer (Ctrl+P) a la même case, qui retient votre dernier choix'),
        B('impression/selection', 'Seulement la sélection, s\'il y en a une', False),
        B('impression/apercu', 'Aperçu avant d\'imprimer', True,
          tip='La feuille telle qu\'elle sortira (format, orientation, échelle) ; le bouton de l\'aperçu imprime'),
    ]),
    ('Mises à jour', [
        Opt('maj/source', 'Source des mises à jour', 'folder', '', tip='Dossier partagé ou adresse https'),
        B('maj/auto', 'Rechercher les mises à jour au démarrage', False,
          tip='Décochée (d’office) : aucun accès au réseau sans votre demande. Cochée : une lecture discrète, '
              'quelques secondes après le démarrage (manifeste du site ou dossier réglé) ; rien n’est téléchargé sans '
              'votre accord'),
        Opt('maj/dossier_source', 'Où chercher la dernière version (dossier ou adresse https)', 'folder',
            DEFAULT_SOURCE,
            tip='Un dossier (local ou réseau) : « Mettre à jour l’application » et la recherche des mises à jour y '
                'prennent la dernière archive VectorDrive-1.34.0-portable.zip de cette édition (le dossier et ses '
                'sous-dossiers directs), même déposée seule, sans manifeste. Une adresse https (d’office, le site de '
                'VectorDrive) : son manifeste maj/latest.json dit la dernière version ; l’archive est téléchargée, '
                'sa taille et son empreinte SHA-256 vérifiées avant d’être installée'),
        Opt('maj/dossier_vd', 'Dossier VD (versions de VectorDrive)', 'folder', '',
            tip='Chaque version y a son sous-dossier, les archives copiées dans « zips » ; vide : « VectorDrive » '
                'dans vos Documents. Aucune ancienne version n’y est jamais supprimée'),
        B('maj/raccourcis', 'Mettre à jour les raccourcis (menu Démarrer, barre des tâches, bureau)', True,
          tip='Les raccourcis qui lancent l’ancienne version lancent la nouvelle ; aucun dans le menu Démarrer : '
              '« VectorDrive » y est créé'),
    ]),
    ('Plugins', [
        Opt('plugins/dossiers', 'Dossiers de plugins supplémentaires', 'folders', '', restart=True),
    ]),
    ('Performances', [
        I('perf/fils', 'Fils de calcul (0 = automatique : cœurs du poste moins un)', 0, 0, 128,
          tip='Retraits de régions (poches, gravure 2,5D…) calculés en même temps sur plusieurs cœurs ; '
              'moins de fils laisse plus de place aux autres logiciels'),
        I('perf/processus', 'Processus des longs travaux (0 = automatique, 8 au plus)', 0, 0, 64,
          tip='Traitement par lots, Décaler, vignettes lentes : chaque processus prend environ 150 Mo de mémoire'),
        B('perf/priorite_basse', 'Calculs longs en priorité basse (les autres logiciels restent fluides)', False,
          tip='Pendant un calcul avec barre de progression, VectorDrive cède la main aux autres programmes'),
        C('affichage/gpu', 'Carte graphique de la vue 3D', 'auto',
          [('auto', 'Choix de Windows'), ('economie', 'Économie d\'énergie (carte intégrée)'),
           ('performance', 'Hautes performances (carte dédiée)'),
           ('logiciel', 'Rendu logiciel (sans carte graphique)')], restart=True,
          tip='Postes à deux cartes (intégrée + dédiée) : la carte utilisée par la vue 3D, posée dans le réglage '
              'Graphismes de Windows pour VectorDrive'),
        I('perf/cache_vignettes', 'Mémoire des vignettes (bibliothèque, Ouvrir, récents)', 256, 16, 8192, ' Mo',
          tip='Vignettes gardées pour la séance ; au-delà, les moins récemment vues sont retracées au besoin'),
        I('perf/cache_simulations', 'Mémoire des simulations 3D', 512, 0, 16384, ' Mo',
          tip='Simulations gardées pour la séance (vue 3D rouverte : aussitôt) ; 0 : jamais gardées'),
        B('perf/sonde_gels', 'Noter les gels de la fenêtre (plus de 2 s sans réponse)', True,
          tip='Quand la fenêtre ne répond plus, la commande en cours et la fonction en cause sont notées dans le '
              'journal des gels (bouton « Journal des gels… »), pour les corriger ; coût négligeable'),
        C('vue3d/anticrenelage', 'Vue 3D : anticrénelage', '4',
          [('0', 'Aucun (le plus rapide)'), ('2', '2 ×'), ('4', '4 ×'), ('8', '8 × (le plus lisse)')], restart=True,
          tip='Lissage des traits et des arêtes de la vue 3D ; moins sollicite moins la carte graphique '
              '(aucun en rendu logiciel)'),
        C('vue3d/souris', 'Vue 3D : boutons de la souris', 'vectorcraft',
          [('vectorcraft', 'Clic gauche : choisir ; glisser droit : tourner ; clic droit : menu'),
           ('classique', 'Comme avant : glisser gauche tourne, droit déplace')],
          tip='Dans les deux cas : glisser gauche tourne, glisser du milieu déplace, la molette zoome. VectorCraft : '
              'Ctrl + glisser droit déplace, Maj tourne par pas de 15°, Échap rend la vue d’avant le geste'),
    ]),
    ('Assistant', [                                       # demande du 19/11 ; la suite : ui/assistant_options.py
        C('assistant/mode', 'Mode de l’assistant', 'debutant',
          [('debutant', 'Débutant : clé en main'), ('avance', 'Avancé : tous les réglages')],
          tip='Débutant : les premiers pas, le fournisseur et la clé seulement, des exemples de demandes ; '
              'Avancé : le modèle, l’adresse du serveur et tous les boutons du panneau'),
        C('assistant/valider', 'Garder ou Défaire à la fin de chaque demande', 'mode',
          [('mode', 'Selon le mode : Débutant oui, Avancé non'), ('oui', 'Toujours'), ('non', 'Jamais')],
          tip='Une demande finie qui a modifié le dessin : ses modifications gardées, ou défaites d’un coup ; '
              'les boutons IA ont leur propre contrôle final'),
        C('assistant/fournisseur', 'Fournisseur', 'mistral',
          [('mistral', 'Mistral'), ('local', 'Mistral en local (Ollama)'), ('anthropic', 'Claude (Anthropic)'),
           ('openai', 'ChatGPT (OpenAI)')],
          tip='Celui de la discussion ; aussi choisi dans le panneau de l’assistant'),
        Opt('assistant/modele_anthropic', 'Modèle Claude', 'text', '',
            tip='Vide : celui d’office ; un autre nom peut être écrit'),
        Opt('assistant/modele_openai', 'Modèle ChatGPT', 'text', '',
            tip='Vide : celui d’office ; un autre nom peut être écrit'),
        Opt('assistant/modele_mistral', 'Modèle Mistral', 'text', '',
            tip='Vide : celui d’office ; un autre nom peut être écrit'),
        Opt('assistant/adresse_mistral', 'Adresse du serveur Mistral', 'text', '',
            tip='Vide : celle de Mistral ; un serveur local du même format convient'),
        Opt('assistant/modele_local', 'Modèle Mistral en local', 'text', '',
            tip='Vide : celui d’office (Ministral 3 8B) ; le palier de votre carte graphique : plus bas, '
                '« Mistral en local (Ollama) »'),
        Opt('assistant/adresse_local', 'Adresse du serveur Ollama', 'text', '',
            tip='Vide : Ollama sur ce poste (http://localhost:11434) ; un poste de l’atelier : http://nom:11434'),
        I('assistant/contexte_local', 'Contexte du modèle local (jetons)', 16384, 8192, 131072,
          tip='Ce que le modèle lit à chaque tour : consignes, outils (~7 000 jetons) et la discussion. Plus grand : '
              'de plus longues discussions, plus de mémoire de la carte graphique'),
        B('assistant/demarrage_local', 'Démarrer Ollama tout seul quand l’assistant local en a besoin', True,
          tip='Sur ce poste seulement (http://localhost:11434) ; Ollama reste ensuite en marche, dans la zone de '
              'notification'),
        I('assistant/tours_max', 'Tours au plus pour une demande', 40, 1, 200,
          tip='Un tour : le modèle répond ou appelle ses outils'),
        I('assistant/budget_demande', 'Budget d’une demande (jetons)', 200000, 0, 10000000,
          tip='Atteint, la demande s’arrête proprement et dit ce qui a été fait (« continue » reprend) ; 0 : sans '
              'budget. Les jetons lus en cache comptent pour un dixième'),
        I('assistant/delai_demande', 'Délai d’une demande', 600, 30, 7200, ' s',
          tip='Dépassé, la demande s’arrête avant le tour suivant et dit ce qui a été fait'),
        I('assistant/resultat_max', 'Résultat d’un outil : au plus (caractères)', FR.DEFAULT_RESULT_CHARS, 1000,
          200000,
          tip='Un résultat plus long (liste des objets, documentation, programme) est raccourci, et le modèle le '
              'sait : il redemande une partie'),
        I('assistant/historique_max', 'Résumer la discussion au-delà de (jetons)', FR.DEFAULT_HISTORY, 0, 1000000,
          tip='Avant une demande, une discussion plus longue est remplacée par son résumé (chaque tour la renvoie '
              'entière) ; 0 : jamais'),
        I('assistant/avertir_jetons', 'Prévenir avant une demande de plus de (jetons)', 60000, 0, 10000000,
          tip='Le coût estimé du premier tour est dit : envoyer, résumer d’abord la discussion, ou annuler ; '
              '0 : jamais'),
        B('assistant/cadrer', 'Cadrer la demande : intention, objet, résumé du dessin, limites', True,
          tip='La demande part mise en forme, avec un résumé court du dessin et de la sélection : le modèle lit '
              'moins et tâtonne moins'),
        B('assistant/outils_selon_demande', 'Seulement les outils utiles à la demande', True,
          tip='FAO, STEP, dossiers, scripts, copies : envoyés seulement quand la demande en parle (moins de jetons à '
              'chaque tour) ; une demande sans intention reconnue les garde tous'),
        B('assistant/conversations_document', 'Enregistrer les conversations dans le document', True,
          tip='Chaque demande et sa réponse, datées, avec le modèle, les jetons et le coût, gardées dans le .vdz du '
              'dessin (jamais la clé d’API) : relues à l’ouverture, résumées dans le panneau'),
        Opt('assistant/devise', 'Crédits : devise des prix', 'text', '$',
            tip='Celle du tableau des prix des modèles (plus bas)'),
        F('assistant/plafond_session', 'Crédits : plafond des dépenses par session', 0.0, 0.0, 100000.0, '', 2,
          tip='0 : sans plafond. Atteint, plus de demande avant le prochain lancement de VectorDrive '
              '(une demande en cours va jusqu’au bout) ; un modèle sans prix n’y compte pas'),
        B('assistant/outils_memoire', 'Il lit et écrit sa mémoire', True),
        B('assistant/outils_scripts', 'Il lance les scripts de forme et en enregistre', True),
        B('assistant/outils_fao', 'Il prépare la FAO : machine, opérations, calcul, programme', True,
          tip='Jamais le programme écrit sur le disque : le post-traitement reste à vous'),
        B('assistant/outils_copies', 'Il enregistre des copies du dessin', True,
          tip='Dans le dossier des copies ; jamais par-dessus un fichier qui n’est pas l’une de ses copies'),
        B('assistant/outils_step', 'Il crée des pièces STEP : catalogue, contours du dessin', True,
          tip='Dans le dossier « step » de ses copies ; jamais par-dessus un fichier qui n’est pas l’un des siens'),
        B('assistant/outils_dossiers', 'Il lit les dossiers indexés et cherche des dessins semblables', True,
          tip='Seulement les dossiers choisis dans Fichier › Dossiers indexés, en lecture seule : rien n’y est écrit'),
        B('assistant/outils_commandes', 'Il lance les commandes du ruban', True,
          tip='Jamais celles qui enregistrent, exportent, impriment, ferment ou touchent aux réglages'),
        Opt('assistant/dossier_copies', 'Dossier des copies de l’assistant', 'folder', '',
            tip='Vide : « assistant/copies » dans le dossier des données de VectorDrive'),
        Opt('assistant/dossier_modeles', 'Dossier des modèles de scripts', 'folder', '',
            tip='Vide : « modeles » dans le dossier des scripts'),
        I('assistant/taille_texte', 'Discussion : taille du texte', 0, 0, 40, ' pt',
          tip='0 : celle de l’interface'),
        Opt('assistant/couleur_vous', 'Discussion : vos demandes', 'color', '', tip='Vide : bleu'),
        Opt('assistant/couleur_assistant', 'Discussion : ses réponses', 'color', '', tip='Vide : vert'),
        Opt('assistant/couleur_valeurs', 'Discussion : les valeurs de ses réponses', 'color', '', tip='Vide : orange'),
        Opt('assistant/couleur_outils', 'Discussion : ses outils', 'color', '', tip='Vide : gris'),
        B('assistant/valeurs_couleur', 'Discussion : valeurs des réponses en couleur', True),
        B('assistant/montrer_outils', 'Discussion : montrer les outils appelés', True),
    ]),
    ('Raccourcis', []),                                  # demande du 19/11 : la page vient de ui/shortcuts.py
]
BY_KEY = {o.key: o for _t, opts in SPEC for o in opts}
#: les réglages de l'assistant montrés en mode Avancé seulement (demande du 20/11, 21 h 48) ; la recherche les trouve
#: toujours
ASSISTANT_ADVANCED = frozenset({
    'assistant/modele_anthropic', 'assistant/modele_openai', 'assistant/modele_mistral', 'assistant/adresse_mistral',
    'assistant/modele_local', 'assistant/adresse_local', 'assistant/contexte_local', 'assistant/demarrage_local',
    'assistant/tours_max', 'assistant/devise', 'assistant/outils_memoire', 'assistant/outils_scripts',
    'assistant/budget_demande', 'assistant/delai_demande', 'assistant/resultat_max', 'assistant/historique_max',
    'assistant/avertir_jetons', 'assistant/cadrer', 'assistant/outils_selon_demande',
    'assistant/outils_fao', 'assistant/outils_copies', 'assistant/outils_step', 'assistant/outils_commandes', 'assistant/dossier_copies',
    'assistant/outils_dossiers',
    'assistant/dossier_modeles', 'assistant/taille_texte', 'assistant/couleur_vous', 'assistant/couleur_assistant',
    'assistant/couleur_valeurs', 'assistant/couleur_outils', 'assistant/valeurs_couleur', 'assistant/montrer_outils'})
#: onglets de la fenêtre, repris en boutons dans l'onglet Options du ruban : titre → (clé, icône)
PAGES = {'Général': ('general', 'options'), 'Apparence': ('apparence', 'themes'), 'Dessin': ('dessin', 'bezier'),
         'Affichage': ('affichage', 'view_2d'), 'Fichiers': ('fichiers', 'open'), WORKDIRS: ('dossiers', 'save'),
         'FAO': ('fao', 'cam'),
         'BAT': ('bat', 'pdf'), 'Impression': ('impression', 'print'), 'Mises à jour': ('maj', 'update'), 'Plugins': ('plugins', 'ribbon'),
         'Performances': ('performances', 'view_3d'), 'Assistant': ('assistant', 'assistant_ia'),
         'Raccourcis': ('raccourcis', 'keyboard')}
assert list(PAGES) == [t for t, _o in SPEC], 'un bouton par onglet des options'
#: réglages d'apparence : un changement réapplique le thème
APPEARANCE = [o.key for o in dict(SPEC)['Apparence']]


def add_workdir(u) -> Opt:
    """La ligne d'un usage ajoutée à l'onglet « Dossiers de travail » (`workdirs.register`, plugins) : dans les
    fenêtres des options ouvertes ensuite. Une clé déjà là est remplacée."""
    o = _workdir_opt(u)
    rows = dict(SPEC)[WORKDIRS]
    rows[:] = [x for x in rows if x.key != o.key] + [o]
    BY_KEY[o.key] = o
    return o


#: natures d'un réglage de plugin (`plugins.Api.add_options_page`) : sa valeur d'office quand il n'en donne pas
PLUGIN_KINDS = {'bool': False, 'int': 0, 'float': 0.0, 'choice': '', 'text': '', 'folder': '', 'folders': '',
                'file': '', 'color': '', 'font': ''}


def plugin_opt(raw) -> Opt:
    """Une option déclarée par un plugin : un dict aux noms des champs d'`Opt` (« key », « label », « kind »…) ou un
    `Opt` (B, C, F, I…). Incomplète, d'une nature inconnue, ou à la clé d'une option du cœur : ValueError."""
    d = dict(raw) if isinstance(raw, dict) else dict(raw.__dict__) if isinstance(raw, Opt) else None
    if d is None:
        raise ValueError(f'option attendue en dict ou en Opt, pas {type(raw).__name__}')
    key, kind = str(d.get('key') or ''), d.get('kind')
    if not key or not d.get('label'):
        raise ValueError(f'option sans key ou sans label : {d}')
    if '/' not in key:
        raise ValueError(f'{key} : clé attendue « plugin/reglage »')
    if key in BY_KEY:
        raise ValueError(f'{key} : c’est un réglage de VectorDrive (set_defaults change sa valeur d’office)')
    if kind not in PLUGIN_KINDS:
        raise ValueError(f'{key} : nature inconnue {kind!r} ({", ".join(PLUGIN_KINDS)})')
    unknown = sorted(set(d) - set(Opt.__dataclass_fields__))
    if unknown:
        raise ValueError(f'{key} : champ inconnu {", ".join(unknown)}')
    if kind == 'choice':
        d['choices'] = tuple((v, str(lab)) for v, lab in d.get('choices') or ())
        values = [v for v, _lab in d['choices']]
        if not values:
            raise ValueError(f'{key} : choix sans valeurs (choices)')
        if not all(v is None or isinstance(v, (str, int, float)) for v in values):
            raise ValueError(f'{key} : valeur de choix attendue en texte, nombre, vrai ou faux')
        if len({_choice_text(v) for v in values}) < len(values):
            raise ValueError(f'{key} : deux choix à la même valeur une fois écrits dans les réglages')
        if d.get('default') not in values:
            d['default'] = values[0]
    elif d.get('default') is None:
        d['default'] = PLUGIN_KINDS[kind]
    elif kind in ('int', 'float'):                       # illisible : ValueError, dite dans la carte
        d['default'] = int(float(d['default'])) if kind == 'int' else float(d['default'])
    elif kind != 'bool':
        d['default'] = str(d['default'])
    return Opt(**d)


def _choice_text(v) -> str:
    """Une valeur de choix telle que le fichier des réglages la rend : en texte."""
    if v is None or isinstance(v, bool):
        return {None: '', True: 'true', False: 'false'}[v]
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


def choice_index(o: Opt, v) -> int:
    """Le rang de la valeur `v` dans les choix de `o`, du même type (1 n'est pas vrai) ; -1 : aucun."""
    return next((i for i, (x, _lab) in enumerate(o.choices) if type(x) is type(v) and x == v), -1)


def plugin_choice(o: Opt, v):
    """La valeur d'un choix de plugin, du type déclaré, d'après `v` relu dans les réglages ; inconnue : celle
    d'office."""
    i = choice_index(o, v)
    if i < 0:
        i = next((k for k, (x, _lab) in enumerate(o.choices) if _choice_text(x) == _choice_text(v)), -1)
    if i < 0:
        i = choice_index(o, default_of(o))
    return o.choices[i][0] if i >= 0 else o.default


def option_of(key: str) -> Opt:
    """L'option de clé `key` : du cœur, sinon déclarée par un plugin chargé. Inconnue : KeyError."""
    if key in BY_KEY:
        return BY_KEY[key]
    from ..plugins import REGISTRY
    for spec in REGISTRY.options_pages:
        for raw in spec.options:
            if (raw.get('key') if isinstance(raw, dict) else getattr(raw, 'key', None)) == key:
                return plugin_opt(raw)
    raise KeyError(key)


def window_state(raw) -> dict:
    """L'état gardé de la fenêtre des options : {'etat': 'max', 'normale' ou 'plein', 'taille': (l, h) ou None} ; {} :
    rien de gardé, illisible, ou d'une autre version."""
    import json
    try:
        d = json.loads(str(raw or ''))
        if d['version'] != 1 or d['etat'] not in ('max', 'normale', 'plein'):
            return {}
        size = d.get('taille')
        size = (int(size[0]), int(size[1])) if size else None
        if size is not None and (size[0] < 400 or size[1] < 300):
            size = None
        return {'etat': d['etat'], 'taille': size}
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
        return {}


class _Widgets(dict):
    """Réglage → son champ. Lire celui d'une page pas encore bâtie la bâtit ; les parcourir les bâtit toutes."""

    def __init__(self, dlg):
        super().__init__()
        self._dlg = dlg

    def __iter__(self):
        self._dlg.build_all(plugins=False)
        return dict.__iter__(self)

    def __len__(self):
        return len(self._dlg._page_keys)

    def keys(self):
        self._dlg.build_all(plugins=False)
        return dict.keys(self)

    def values(self):
        self._dlg.build_all(plugins=False)
        return dict.values(self)

    def items(self):
        self._dlg.build_all(plugins=False)
        return dict.items(self)

    def __missing__(self, key):
        i = self._dlg._page_keys.get(key)
        if i is None or not self._dlg.build_page(i):
            raise KeyError(key)
        return dict.__getitem__(self, key)

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key):
        return dict.__contains__(self, key) or self._dlg._page_keys.get(key) in self._dlg._todo


def _fold(text: str) -> str:
    """Texte sans accents ni casse, pour chercher un réglage."""
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFD', str(text).lower()) if unicodedata.category(c) != 'Mn')


def default_of(o: Opt):
    """Valeur par défaut d'une option : celle de sa définition, ou celle qu'un plugin fournit
    (`api.set_defaults('options', {clé: valeur})`)."""
    from ..plugins import default
    return default('options', o.key, o.default)


def value(settings, key: str):
    """Valeur d'une option (type de sa définition)."""
    o = option_of(key)
    v = settings.value(key, default_of(o))
    if o.kind == 'choice' and key not in BY_KEY:
        return plugin_choice(o, v)
    if o.kind == 'bool':
        return v in (True, 'true', 1, '1')
    if o.kind == 'float':
        try:
            return float(v)
        except (TypeError, ValueError):
            return float(o.default)
    if o.kind == 'int':
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return int(o.default)
    return '' if v is None else str(v)


class MachineChecks(QWidget):
    """Réglage « machines » (F10) : une case par machine déclarée par les plugins (`cam.machines`) ; sa valeur, les
    clés cochées séparées par des virgules. La clé d'une machine absente (plugin retiré) est gardée telle quelle."""

    def __init__(self, value: str = ''):
        super().__init__()
        from PySide6.QtWidgets import QGridLayout
        from ..cam import machines as MC
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.boxes: dict = {}
        for i, m in enumerate(MC.all_machines()):
            b = QCheckBox(tr(m.label))
            b.setObjectName('machine_' + m.key)
            if m.tip:
                b.setToolTip(tr(m.tip))
            self.boxes[m.key] = b
            lay.addWidget(b, i // 4, i % 4)
        if not self.boxes:
            lay.addWidget(QLabel(tr('Aucune machine déclarée (les machines viennent des plugins)')), 0, 0)
        self.setValue(value)

    @staticmethod
    def _keys(value) -> list:
        if isinstance(value, (list, tuple)):
            value = ','.join(str(x) for x in value)
        return [k.strip() for k in str(value or '').replace(';', ',').split(',') if k.strip()]

    def setValue(self, value) -> None:                   # noqa: N802 (comme les champs Qt)
        keys = self._keys(value)
        low = {k.lower() for k in keys}
        self.kept = [k for k in keys if k.lower() not in {b.lower() for b in self.boxes}]
        for k, b in self.boxes.items():
            b.setChecked(k.lower() in low)

    def value(self) -> str:
        return ','.join(self.kept + [k for k, b in self.boxes.items() if b.isChecked()])


class OptionsDialog(QDialog):
    """F10 : options générales, une page par famille et une par plugin (enregistrées dans le profil)."""

    def measure_machine(self):
        """Mesure rapide du poste (fils, processus) et conseil de réglage."""
        from . import resources
        from .progress import Cancelled, run
        try:
            r = run(self, tr('Mesure du poste'), resources.benchmark)
        except Cancelled:
            return None
        self.measure.setText(resources.benchmark_text(r))
        return r

    def clear_memories(self) -> None:
        from . import resources
        resources.clear_all()
        if 'usage' in self.__dict__:
            self.usage.setText(resources.usage_text())

    @staticmethod
    def _gpu_text(wait: bool = True, failed: bool = False) -> str:
        """Cartes du poste et celle qui rend la vue 3D pendant la séance ; `wait` faux : les cartes pas encore lues
        (PowerShell, en fond depuis le lancement : jusqu'à 8 s sur un poste chargé) ne sont pas attendues ; `failed` :
        leur lecture en fond a échoué (dites inconnues, pas relancée ici)."""
        import os
        from .. import gpu
        from ..core import workers
        cards = gpu.adapters() if (wait and not failed) or gpu._ADAPTERS is not None else None
        lines = [tr('Ce poste : {0} cœurs logiques — {1} fil(s) de calcul en service').format(
            os.cpu_count() or 1, workers.count())]
        if cards is None and failed:
            lines.append(tr('Cartes graphiques du poste : inconnues'))
        elif cards is None:
            lines.append(tr('Cartes graphiques du poste : lecture en cours…'))
        elif cards:
            lines.append(tr('Cartes graphiques du poste : {0}').format(', '.join(cards)))
        lines.append(tr('Vue 3D rendue par : {0}').format(gpu.RENDERER) if gpu.RENDERER else
                     tr('Vue 3D pas encore ouverte pendant cette séance'))
        return '\n'.join(lines)

    def _gpu_follow(self, label) -> None:
        """`label` (texte de `_gpu_text`) complété dès que les cartes graphiques sont lues, en fond : F10 ne les
        attend pas (15/12 : ouvert pendant la lecture du lancement, il relançait PowerShell et l'attendait)."""
        import threading
        from PySide6.QtCore import QTimer
        from .. import gpu
        if gpu._ADAPTERS is not None:
            return

        def reading():
            return any(t.name == 'cartes' and t.is_alive() for t in threading.enumerate())

        def read():
            try:
                gpu.adapters()
            except Exception:                            # noqa: BLE001 — dite « inconnues » par `check`
                pass
        if not reading():
            threading.Thread(target=read, name='cartes', daemon=True).start()
        timer = self._gpu_timer = QTimer(self)
        timer.setInterval(250)

        def check():
            done = gpu._ADAPTERS is not None
            if not done and reading():
                return
            done = gpu._ADAPTERS is not None             # relu : le fil a pu finir (et la noter) entre-temps
            timer.stop()                                # lue, ou le fil fini sans elle (une erreur imprévue, celui
            try:                                         # du lanceur compris) : plus « lecture en cours… » sans fin
                label.setText(self._gpu_text(wait=False, failed=not done))
            except Exception:                            # noqa: BLE001 — fenêtre détruite côté Qt, autre erreur :
                pass                                     # le texte reste, le minuteur est arrêté
        timer.timeout.connect(check)
        timer.start()

    #: réglage de la fenêtre elle-même : son état et sa taille (JSON, `window_state`)
    KEY_WINDOW = 'options/fenetre_f10'
    #: ce qu'une page apporte à la fenêtre, pour qui le lit avant qu'elle soit bâtie (début du nom → page)
    PARTS = {'plugin_': 'Plugins', 'app_update_button': 'Mises à jour', 'config_': 'Mises à jour',
             'adopt_button': 'Mises à jour', 'usage': 'Performances', 'measure': 'Performances',
             'freeze_button': 'Performances', 'simple_mode_button': 'Général', 'agent_button': 'Général',
             'shortcuts_editor': 'Raccourcis', 'assistant_': 'Assistant', 'local_': 'Assistant',
             'key_rows': 'Assistant'}

    def __init__(self, settings, parent=None, page: str | None = None):
        super().__init__(parent)
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QKeySequence, QShortcut
        from . import option_cards as OC
        from .. import plugins as PL
        from .fit import no_hscroll
        no_hscroll(self)                                 # pas de défilement horizontal à l'ouverture
        self.setWindowTitle(tr('Options'))
        self.setSizeGripEnabled(True)
        self.settings = settings
        self._open_size()
        self.setStyleSheet(OC.sheet())
        self.widgets = _Widgets(self)                    # réglage → son champ ; le lire bâtit sa page
        self.plugin_fields: dict = {}                    # réglage d'un plugin → (option, champ)
        self._plugin_start: dict = {}                    # réglage d'un plugin → ce que son champ montrait au départ
        self._seen: list = []                            # (champ, sa valeur au départ), pages bâties (`has_changes`)
        self._shortcuts_changed = None                   # dit si l'éditeur des raccourcis a été touché
        self._theme_due = False
        self._plugin_parts: list = []                    # (plugin, carte déclarée, son widget ou None)
        self._rows: list = []                            # (onglet, formulaire, champ, texte cherché)
        self.on_accept: list = []                        # à OK : ce que les parties faites à part gardent
        self.building = None                             # l'onglet de la page en train d'être bâtie
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr('Chercher un réglage (ex. : fils, vignettes, VND, outil)…'))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(30)
        self.search.textChanged.connect(self.filter_options)
        self.full_button = QToolButton()
        self.full_button.setObjectName('optFullScreen')
        self.full_button.setCheckable(True)
        self.full_button.setText(tr('Plein écran (F11)'))
        self.full_button.setToolTip(tr('Les options sur tout l’écran, sans barre de titre ; F11 ou le même bouton pour '
                                       'en sortir. La taille de la fenêtre est gardée'))
        self.full_button.setMinimumHeight(30)
        self.full_button.setChecked(self.isFullScreen())
        self.full_button.clicked.connect(lambda _=False: self.toggle_full_screen())
        QShortcut(QKeySequence('F11'), self, activated=lambda: self.toggle_full_screen())
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.full_button)
        lay.addLayout(top)
        # --- les pages : un onglet chacune (la barre d'onglets est remplacée par les boutons de gauche), bâtie quand
        #     on la montre, quand on lit un de ses réglages, ou pendant les temps morts
        self.tabs = QTabWidget()
        self.tabs.setObjectName('optPages')
        self.tabs.tabBar().hide()
        self.tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # sinon Tab s'y arrête : il rend le focus à sa barre, cachée
        self.nav = OC.Nav()
        self._todo: dict = {}                            # onglet → ce qui bâtit sa page
        self._page_keys: dict = {}                       # réglage → son onglet
        for title, opts in SPEC:
            i = self._add_tab(tr(title), PAGES[title][1])
            self._todo[i] = lambda t=title, o=tuple(opts): self._core_page(t, o)
            self._page_keys.update({o.key: i for o in opts})
        self._core_tabs = self.tabs.count()
        self.plugin_tabs: dict = {}                      # module du plugin → son onglet
        if PL.REGISTRY.plugins:
            self.nav.heading(tr('Plugins installés'))
        for p in PL.REGISTRY.plugins:
            i = self.plugin_tabs[p.module] = self._add_tab(p.name or p.module, self._plugin_icon(p), self._plugin_line(p))
            self._todo[i] = lambda p=p: self._plugin_page(p)
            if p.disabled:                               # décoché : son bouton en gris (en erreur : pastille rouge)
                OC.picture(self.nav.tiles[i], self._plugin_icon(p), 26, gray=True)
        self.nav.finish()
        self.nav.chosen.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self._tab_shown)
        side = QScrollArea()
        side.setObjectName('optScroll')
        side.setWidgetResizable(True)
        side.setFrameShape(QScrollArea.Shape.NoFrame)
        side.setWidget(self.nav)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.setFixedWidth(self.nav.sizeHint().width() + side.verticalScrollBar().sizeHint().width() + 2)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(side)
        row.addWidget(self.tabs, 1)
        lay.addLayout(row, 1)
        self.show_page(page)                             # `page` : titre de SPEC, ou « plugin:<module> »
        self._tab_shown(self.tabs.currentIndex())
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
                              | QDialogButtonBox.StandardButton.RestoreDefaults)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(self.restore_defaults)
        from .okcancel import prominent
        prominent(bb, times=3)                           # demande du 22/12 : en couleur et trois fois plus grands
        self.ok_box = bb
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel(tr('* au prochain démarrage')))
        bottom.addWidget(bb, 1)
        lay.addLayout(bottom)
        self._idle = QTimer(self)                        # les autres pages, une à une, fenêtre montrée
        self._idle.setInterval(60)
        self._idle.timeout.connect(self._build_next)

    def __getattr__(self, name: str):
        """Ce qu'une page pose sur la fenêtre (`plugin_status`, `key_rows`…), lu avant qu'elle soit bâtie : elle
        l'est alors."""
        if not name.startswith('_') and self.__dict__.get('_todo'):
            for start, title in self.PARTS.items():
                i = next(k for k, (t, _o) in enumerate(SPEC) if t == title)
                if name.startswith(start) and i in self._todo:
                    self.build_page(i)
                    if name in self.__dict__:
                        return self.__dict__[name]
        raise AttributeError(f'{type(self).__name__!r} object has no attribute {name!r}')

    # --- la fenêtre : sa taille, le plein écran ------------------------------------------------------------------
    def _open_size(self) -> None:
        """Grande d'office (demande du 15/12) : maximisée, comme depuis le 25/11 ; restaurée, neuf dixièmes de l'écran.
        Ensuite, comme on l'a laissée : maximisée, plein écran, ou à sa taille. Un réglage illisible ou d'une autre
        version : la taille d'office."""
        avail = self.screen().availableGeometry() if self.screen() is not None else None
        big = (avail.width(), avail.height()) if avail is not None else (1366, 728)
        kept = window_state(self.settings.value(self.KEY_WINDOW, ''))
        w, h = kept.get('taille') or (min(1640, big[0] * 92 // 100), min(1040, big[1] * 90 // 100))
        self.resize(min(w, big[0] - 20), min(h, big[1] - 40))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        state = {'normale': Qt.WindowState.WindowNoState, 'plein': Qt.WindowState.WindowFullScreen}.get(
            kept.get('etat'), Qt.WindowState.WindowMaximized)
        self._before_full = Qt.WindowState.WindowMaximized
        self.setWindowState(state)

    def toggle_full_screen(self) -> bool:
        """Plein écran, ou retour à l'état d'avant (maximisée ou à sa taille) ; rend vrai en plein écran."""
        on = not self.windowState() & Qt.WindowState.WindowFullScreen
        if on:
            self._before_full = self.windowState()
            self.setWindowState(Qt.WindowState.WindowFullScreen)
        else:
            self.setWindowState(self._before_full)
        self.full_button.setChecked(on)
        return on

    def keyPressEvent(self, ev) -> None:                 # noqa: N802 (API Qt)
        """Échap en plein écran : en sortir d'abord ; la fenêtre reste ouverte."""
        if ev.key() == Qt.Key.Key_Escape and self.windowState() & Qt.WindowState.WindowFullScreen:
            self.toggle_full_screen()
            ev.accept()
            return
        super().keyPressEvent(ev)

    def has_changes(self) -> bool:
        """Un champ des pages déjà bâties (les autres n'ont pas pu changer) n'a plus sa valeur d'ouverture ?"""
        from shiboken6 import isValid
        from .option_cards import field_state
        return any(isValid(w) and field_state(w) != v for w, v in self._seen)             or bool(self._shortcuts_changed is not None and self._shortcuts_changed())

    def _note_state(self, root) -> None:
        """Retient ce que valent les champs de `root` (une page qui vient d'être bâtie)."""
        from .option_cards import field_state
        ed = self.__dict__.get('shortcuts_editor')       # l'éditeur des raccourcis dit lui-même s'il a changé
        if ed is not None and root.isAncestorOf(ed):
            return
        for w in root.findChildren(QWidget):
            v = field_state(w)
            if v is not None and w.objectName() != 'pluginSwitch':   # (il suit celui de la page Plugins)
                self._seen.append((w, v))

    def ask_discard(self) -> bool:
        """« Fermer sans garder les changements ? » ; vrai : oui."""
        from PySide6.QtWidgets import QMessageBox
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        return QMessageBox.question(self, tr('Options'), tr('Des réglages ont été changés. Fermer sans les garder ?'),
                                    yes | no, no) == yes

    def reject(self) -> None:
        """Annuler, Échap ou la croix : confirmé s'il y a des changements, sinon fermé tout de suite."""
        if self.isVisible() and self.has_changes() and not self.ask_discard():
            return
        super().reject()

    def _close_unasked(self) -> None:
        """Fermée sans écrire ses champs ni rien demander : les réglages viennent d'être repris d'ailleurs."""
        self._seen.clear()
        self._shortcuts_changed = None
        self.reject()

    def done(self, result: int) -> None:
        """Fermée, par OK, Annuler ou la croix : sa taille est gardée pour la prochaine fois."""
        self._idle.stop()
        if self.isVisible():
            import json
            state = self.windowState()
            kept = ('plein' if state & Qt.WindowState.WindowFullScreen else
                    'max' if state & Qt.WindowState.WindowMaximized else 'normale')
            size = self.size() if kept == 'normale' else self.normalGeometry().size()
            if size.width() < 200 or size.height() < 150:     # jamais restaurée : pas de taille normale connue
                size = None
            self.settings.setValue(self.KEY_WINDOW, json.dumps(
                {'version': 1, 'etat': kept, 'taille': [size.width(), size.height()] if size else None}))
        super().done(result)

    def showEvent(self, ev) -> None:                     # noqa: N802 (API Qt)
        super().showEvent(ev)
        if self._todo:
            self._idle.start()

    # --- les pages -----------------------------------------------------------------------------------------------
    def _add_tab(self, title: str, icon_name: str, tip: str = '') -> int:
        sc = QScrollArea()
        sc.setObjectName('optScroll')
        sc.setWidgetResizable(True)
        sc.setFrameShape(QScrollArea.Shape.NoFrame)
        self.nav.add(title, icon_name, tip)
        return self.tabs.addTab(sc, title)

    def _tab_shown(self, i: int) -> None:
        self.build_page(i)
        self.nav.show_current(i)

    def build_page(self, i: int) -> bool:
        """Bâtit la page de l'onglet `i` si elle ne l'est pas encore ; rend vrai si elle vient de l'être."""
        job = self._todo.pop(i, None)
        if job is None:
            return False
        before, self.building = self.building, i
        try:
            page = job()
        finally:
            self.building = before
        self.tabs.widget(i).setWidget(page)
        self._filter_rows(i)
        self._note_state(page)
        return True

    def build_all(self, plugins: bool = True) -> None:
        """Toutes les pages (recherche, OK, Réinitialiser) ; `plugins` faux : celles du cœur seulement."""
        for i in sorted(self._todo):
            if plugins or i < self._core_tabs:
                self.build_page(i)

    def _build_next(self) -> None:
        """Un temps mort : une page du cœur de plus (celles des plugins attendent qu'on les demande)."""
        left = [i for i in sorted(self._todo) if i < self._core_tabs]
        if left:
            self.build_page(left[0])
        if len(left) < 2:
            self._idle.stop()

    def _add_option(self, card, o: Opt, *, bare: bool = False) -> QWidget:
        """Le champ de l'option `o` dans la carte `card` (posé par `card.finish()`) ; `bare` : sans libellé (le titre
        de la carte)."""
        from .option_cards import wanted_width
        w = self._widget(o)
        label = tr(o.label) + (' *' if o.restart else '')
        if o.kind == 'bool':
            w.setText(label)
            card.add_field(None, w)
        elif bare:
            card.add_field(None, w)
        else:
            lab = QLabel(label)
            lab.setBuddy(w)
            if o.tip:
                lab.setToolTip(tr(o.tip))
            card.add_field(lab, w, wanted_width(w, o.kind))
        if o.tip:
            w.setToolTip(tr(o.tip))
        card.rows.append(w)
        card.keys.append(o.key)
        self._rows.append((self.building, card.form, w, _fold(' '.join(
            (label, tr(o.tip) if o.tip else '', o.label, o.tip or '', o.key)))))
        return w

    def _core_page(self, title: str, opts) -> QWidget:
        """Une page du cœur : ses cartes (`option_cards.CARDS`), puis ce qu'elle a d'autre que des réglages."""
        from . import option_cards as OC
        from PySide6.QtWidgets import QPushButton
        page = OC.CardPage(tr(title), PAGES[title][1])
        parent = self.parent()
        by = {o.key: o for o in opts}
        if title == WORKDIRS:                            # une carte par usage : son nom est son titre
            for o in opts:
                card = page.card(tr(o.label), 'open')
                if o.tip:
                    card.title.setToolTip(tr(o.tip))
                self.widgets[o.key] = self._add_option(card, o, bare=True)
                card.finish()
            page.note(tr('Le dossier où s’ouvre chaque fenêtre de fichiers : le dernier utilisé (toujours '
                         'retenu, même quand un dossier est fixé) ou toujours le même dossier. Un dossier fixé '
                         'hors d’atteinte (lecteur réseau débranché) : le dernier utilisé, après une attente '
                         'de 0,8 s au plus la première fois.'))
            return page
        for name, icon_name, keys in OC.cards_of(title, by):
            card = page.card(tr(name) if name else '', icon_name)
            for k in keys:
                self.widgets[k] = self._add_option(card, by[k])
            card.finish()

        def card_of(key):
            return next((c for c in page.cards if key in c.keys), None) or page.card()
        if title == 'Plugins':
            self._plugins_page(page)
        if title == 'Mises à jour' and hasattr(parent, 'update_application'):
            self._app_update_row(page.card(tr('Cette version'), 'update', at=0).form, parent)
        if title == 'Mises à jour' and hasattr(parent, 'adopt_previous_version'):
            self._config_group(page, parent)
        if title == 'Performances':
            from . import resources
            self.usage = QLabel(resources.usage_text())
            self.usage.setWordWrap(True)
            b = QPushButton(tr('Vider les mémoires'))
            b.setToolTip(tr('Vignettes, simulations 3D, parcours et caractères gardés pour la séance : '
                            'oubliés, recalculés au besoin'))
            b.clicked.connect(self.clear_memories)
            form = card_of('perf/cache_vignettes').form
            form.addRow(self.usage)
            form.addRow(b)
            form = page.card(tr('Ce poste'), 'dial').form
            gpu_label = QLabel(self._gpu_text(wait=False))     # cartes pas encore lues : pas attendues
            gpu_label.setWordWrap(True)
            form.addRow(gpu_label)
            self._gpu_follow(gpu_label)
            m = QPushButton(tr('Mesurer le poste'))
            m.setToolTip(tr('Quelques secondes de calcul pour voir ce que les fils et les processus apportent '
                            'sur ce poste'))
            m.clicked.connect(self.measure_machine)
            form.addRow(m)
            self.measure = OC.Status()
            form.addRow(self.measure)
            if hasattr(parent, 'freeze_journal_dialog'):     # la sonde des gels (15/12)
                g = self.freeze_button = QPushButton(tr('Journal des gels…'))
                g.setToolTip(tr('Les moments où la fenêtre n’a pas répondu : commande en cours, fonction en '
                                'cause, durée ; à copier dans un rapport'))
                g.clicked.connect(lambda _=False: parent.freeze_journal_dialog())
                form.addRow(g)
        if title == 'Général':
            card = page.card(tr('Accueil, mode simple et assistant'), 'ribbon')
            if hasattr(parent, 'simple_mode_dialog'):
                b = self.simple_mode_button = QPushButton(tr('Commandes du mode simple…'))
                b.setToolTip(tr('Choisir, onglet par onglet, les commandes du ruban que le mode simple montre'))
                b.clicked.connect(lambda _=False: parent.simple_mode_dialog())
                card.form.addRow(b)
            from . import welcome                        # « Relancer l’accueil » des plugins (07/12)
            welcome.options_buttons(self, card.form, parent)
            if hasattr(parent, 'agent_dialog'):
                b = self.agent_button = QPushButton(tr('Assistant (serveur MCP)…'))
                b.setToolTip(tr('Brancher un assistant (Claude Code…) sur le dessin ouvert : il le lit et peut y dessiner'))
                b.clicked.connect(lambda _=False: parent.agent_dialog())
                card.form.addRow(b)
            card.setVisible(card.form.rowCount() > 0)    # (la fenêtre seule, sans application : rien à y mettre)
        if title == 'Apparence' and hasattr(parent, 'theme_editor'):
            b = QPushButton(tr('Éditeur de thèmes…'))
            b.clicked.connect(self._theme_editor)
            card_of('vue/theme').form.addRow(b)
        if title == 'Assistant':
            from . import assistant_options
            assistant_options.build(self, page, parent)
            # Débutant : les réglages courants de l'assistant seulement
            self.widgets['assistant/mode'].currentIndexChanged.connect(
                lambda _i: self.filter_options(self.search.text()))
        if title == 'Raccourcis' and hasattr(parent, 'shortcuts_dialog'):
            self._shortcuts_page(page.card(full=True).form, parent)
        return page

    #: les réglages de l'onglet Mises à jour dont se sert le bouton « Mettre à jour l’application… »
    APP_UPDATE_KEYS = ('maj/source', 'maj/dossier_source', 'maj/dossier_vd', 'maj/raccourcis')

    def _app_update_row(self, form, parent) -> None:
        """Onglet Mises à jour (demandes du 24/11 et du 26/11 : « Ajouter bouton mettre à jour dans options F10 ») :
        le bouton « Mettre à jour l’application… », en tête de l'onglet ; le champ vide du dossier VD montre celui
        d'office."""
        from PySide6.QtWidgets import QPushButton
        from .. import app_update
        self.widgets['maj/dossier_vd'].edit.setPlaceholderText(str(app_update.default_versions_dir()))
        from ..plugins import default                    # vide : la source d'office (le site, ou celle d'un plugin)
        self.widgets['maj/dossier_source'].edit.setPlaceholderText(
            str(default('options', app_update.SOURCE_KEY, app_update.DEFAULT_SOURCE)))
        b = self.app_update_button = QPushButton(tr('Mettre à jour l’application…'))
        b.setObjectName('appUpdateButton')
        b.setToolTip(tr('Chercher une version plus récente — manifeste de la source des mises à jour, archive '
                        'portable déposée dans le dossier réglé ci-dessous ou publiée sur le site réglé —, dire ce '
                        'qui est trouvé, puis l’installer après une confirmation qui dit tout'))
        b.clicked.connect(lambda _=False: self.run_app_update(parent))
        form.insertRow(0, b)

    def run_app_update(self, parent):
        """Le bouton : les réglages de l'onglet Mises à jour, tels qu'ils sont dans la fenêtre, sont retenus d'abord
        (la vérification s'en sert, la nouvelle version les reprend), puis la commande est lancée."""
        for key in self.APP_UPDATE_KEYS:
            self.settings.setValue(key, self.read(key))
        return parent.update_application()

    def _config_group(self, page, parent) -> None:
        """Onglet Mises à jour, sous « Mettre à jour l’application… » (demandes du 27/11 : « import depuis ancienne
        version », « ajouter boutons exports/imports configuration/réglages ») : le groupe « Configuration » —
        exporter et importer (les commandes `settings_export` / `settings_import`, fichier .vdparam), reprendre
        d’une ancienne version portable (`MainWindow.adopt_previous_version` ; grisé hors version portable)."""
        from PySide6.QtWidgets import QGroupBox, QPushButton
        from .. import portable
        box = self.config_group = QGroupBox(tr('Configuration'))
        box.setObjectName('configGroup')
        box.setProperty('icone', 'export')
        row = QVBoxLayout(box)
        ex = self.config_export_button = QPushButton(tr('Exporter la configuration…'))
        ex.setObjectName('configExportButton')
        ex.setToolTip(tr('Un fichier .vdparam : réglages, Mes outils, modèles, thèmes, bibliothèque interne, polices '
                         'ajoutées, scripts, assistant, autres données — jamais une clé ni un jeton'))
        ex.clicked.connect(lambda _=False: parent.export_params_dialog())
        im = self.config_import_button = QPushButton(tr('Importer une configuration…'))
        im.setObjectName('configImportButton')
        im.setToolTip(tr('Choisir ce qu’on reprend d’un fichier .vdparam ; ce qui est remplacé est d’abord '
                         'sauvegardé, un fichier de bibliothèque ou une police déjà là n’est jamais écrasé'))
        im.clicked.connect(lambda _=False: self.run_config_import(parent))
        ad = self.adopt_button = QPushButton(tr('Reprendre d’une ancienne version…'))
        ad.setObjectName('adoptButton')
        if portable.is_portable():
            ad.setToolTip(tr('Choisir le dossier d’une ancienne version portable : ses réglages, dossiers favoris, '
                             'données, bibliothèque et onglets (avec leurs parcours) repris ici ; rien n’est changé '
                             'dans son dossier'))
        else:
            ad.setEnabled(False)
            ad.setToolTip(tr('Seulement pour une version portable (VectorDrive.ini à côté de VectorDrive.exe) : '
                             'depuis les sources ou une version installée, les réglages sont ceux du poste'))
        ad.clicked.connect(lambda _=False: self.run_adopt(parent))
        for b in (ex, im, ad):
            row.addWidget(b)
        page.addRow(box)

    def run_config_import(self, parent):
        """« Importer une configuration… » ; des réglages repris : la fenêtre des options se ferme sans écrire ses
        champs (lus avant l'import, ils remettraient les anciennes valeurs)."""
        counts = parent.import_params_dialog()
        if counts and counts.get('reglages'):
            self._close_unasked()
        return counts

    def run_adopt(self, parent):
        """« Reprendre d’une ancienne version… » ; reprise faite : la fenêtre des options se ferme sans écrire ses
        champs (lus avant la reprise, ils remettraient les anciennes valeurs)."""
        res = parent.adopt_previous_version()
        if isinstance(res, dict) and res.get('etat') == 'repris':
            self._close_unasked()
        return res

    def _shortcuts_page(self, form, parent) -> None:
        """L'onglet Raccourcis (demande du 19/11) : la fenêtre des raccourcis, toute (`shortcuts.dialog_class`,
        `embedded`) ; OK de la fenêtre des options : retenus et appliqués."""
        import json
        from PySide6.QtCore import Qt
        from . import shortcuts as SC
        ed = parent.shortcuts_dialog(exec_dialog=False, embedded=True)
        ed.setWindowFlags(Qt.WindowType.Widget)
        ed.setMinimumHeight(560)
        form.addRow(ed)
        self.shortcuts_editor = ed

        start = json.dumps([ed.scheme, ed.te_entries, ed.custom], sort_keys=True, default=list)

        def keep(ed=ed):
            if json.dumps([ed.scheme, ed.te_entries, ed.custom], sort_keys=True, default=list) == start:
                return                                   # onglet pas touché : rien n'est réécrit
            SC.save(parent.settings, ed.scheme, ed.te_entries, ed.custom)
            parent._apply_shortcuts()
        self.on_accept.append(keep)
        self._shortcuts_changed = lambda: json.dumps(
            [ed.scheme, ed.te_entries, ed.custom], sort_keys=True, default=list) != start

    def filter_options(self, text: str = '') -> int:
        """Seuls les réglages dont le libellé, l'info-bulle ou la clé contient
        le texte (sans accents ni casse) ; onglets sans réglage trouvé grisés,
        le premier qui en a au premier plan. Rend le nombre trouvé."""
        q = _fold(text.strip())
        if q:
            self.build_all()                             # la recherche voit toutes les pages, celles des plugins aussi
        per_tab = self._filter_rows(q=q)
        found = sum(per_tab.values())
        ed = self.__dict__.get('shortcuts_editor')       # l'onglet Raccourcis : jamais grisé par la recherche
        for i in range(self.tabs.count()):
            if ed is not None and self.tabs.widget(i).isAncestorOf(ed):
                per_tab[i] = per_tab.get(i, 0) or (self.tabs.currentIndex() == i or not q)
        for i in range(self.tabs.count()):
            on = not q or per_tab.get(i, 0) > 0
            self.tabs.setTabEnabled(i, on)
            self.nav.tiles[i].setEnabled(on)
        if q and found and not per_tab.get(self.tabs.currentIndex(), 0):
            self.tabs.setCurrentIndex(next(i for i in range(self.tabs.count()) if per_tab.get(i, 0)))
        self.nav.show_current(self.tabs.currentIndex())
        return found

    def _filter_rows(self, only: int | None = None, q: str | None = None) -> dict:
        """Montre et cache les lignes selon le texte cherché `q` (d'office celui du champ) et le mode de l'assistant ;
        `only` : celles de cet onglet. Rend {onglet : réglages montrés}."""
        if q is None:
            q = _fold(self.search.text().strip())
        from shiboken6 import isValid
        per_tab: dict = {}
        shown: list = []                                 # les formulaires qui gardent une ligne
        hidden = self._assistant_hidden()                # la note suit le mode, recherche ou non
        if q:
            hidden = set()                               # une recherche : tout ; sans : le mode Débutant les cache
        for tab, form, w, hay in self._rows:
            if only is not None and tab != only or not isValid(w) or not isValid(form):
                continue                                 # (autre onglet ; widget détruit par son plugin)
            on = (not q or q in hay) and id(w) not in hidden
            if form.isRowVisible(w) != on:
                form.setRowVisible(w, on)
            per_tab[tab] = per_tab.get(tab, 0) + on
            if on:
                shown.append(form)
        for i in per_tab:
            page = self.tabs.widget(i).widget()
            if hasattr(page, 'refresh'):
                page.refresh(shown)
        return per_tab

    def _assistant_hidden(self) -> set:
        """Les widgets des réglages de l'assistant cachés : ceux du mode Avancé, quand le mode choisi (dans cette
        fenêtre) est Débutant."""
        mode = dict.get(self.widgets, 'assistant/mode')  # (page pas encore bâtie : rien à cacher)
        beginner = mode is not None and mode.currentData() == 'debutant'
        note = self.__dict__.get('assistant_note')
        if note is not None:
            note.setVisible(beginner)
        if not beginner:
            return set()
        return {id(self.widgets[k]) for k in ASSISTANT_ADVANCED if dict.__contains__(self.widgets, k)}

    def show_page(self, title: str | None) -> bool:
        """Onglet `title` au premier plan : titre de SPEC, en français, ou « plugin:<module> » pour celui d'un
        plugin."""
        titles = [t for t, _o in SPEC]
        if str(title or '').startswith('plugin:') and title[7:] in self.plugin_tabs:
            self.tabs.setCurrentIndex(self.plugin_tabs[title[7:]])
            return True
        if title not in titles:
            return False
        self.tabs.setCurrentIndex(titles.index(title))
        return True

    def _theme_editor(self) -> None:
        self.parent().theme_editor()
        for key, o in BY_KEY.items():                   # thèmes ajoutés ou supprimés
            if o.kind == 'theme':
                w = self.widgets[key]
                cur = w.currentData()
                w.clear()
                self._fill_themes(w, o, cur)
        self._follow_theme()                             # (le thème appliqué a pu être modifié)

    def _fill_themes(self, w, o: Opt, v) -> None:
        from . import themes as T
        from .theme_editor import swatch_icon
        if o.extra.get('systeme'):
            w.addItem(tr('Suivre le système (clair ou sombre)'), 'systeme')
        only = o.extra.get('only')
        for t in T.all_themes().values():
            if only == 'clair' and t.dark or only == 'sombre' and not t.dark:
                continue
            w.addItem(swatch_icon(t), tr(t.name) + ('' if only else f' ({tr("sombre") if t.dark else tr("clair")})'),
                      t.key)
        i = w.findData(v)
        if i < 0:
            i = w.findData(o.default)
        w.setCurrentIndex(max(0, i))

    def add_plugin(self, path=None) -> list[str]:
        """« Ajouter un plugin… » : l'archive choisie (ou `path`) rangée dans le dossier des plugins ; le compte rendu
        sous les boutons. Rend les paquets ajoutés (vide : rien d'ajouté)."""
        from .. import plugins as PL
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr('Ajouter un plugin'), '', tr('Plugin VectorDrive (*.zip)'))
            if not path:
                return []
        off = PL.disabled_names(self.settings)
        try:
            names = PL.install(path)
        except PL.ArchiveError as ex:
            why = {'illisible': tr('archive illisible'),
                   'vide': tr('aucun plugin dans cette archive (il faut à sa racine un dossier dont le __init__.py '
                              'définit register)'),
                   'reserve': tr('nom réservé à VectorDrive'),
                   'chemin': tr('chemin qui sortirait du dossier des plugins'),
                   'version': tr('il ne va pas avec cette version de VectorDrive'),
                   'paquet': tr('paquet qui n’est pas un plugin : sa place est dans le dossier _lib de '
                                'l’archive')}.get(ex.kind, ex.kind)
            self.plugin_status.setText(tr('Plugin non ajouté : {0} ({1}).').format(why, ex.detail))
            return []
        except OSError as ex:                           # un fichier du plugin en service, un dossier protégé…
            self.plugin_status.setText(tr('Plugin non ajouté : {0} ({1}).').format(tr('écriture impossible'), ex))
            return []
        except Exception as ex:                         # jamais d'exception jusqu'à la fenêtre
            self.plugin_status.setText(tr('Plugin non ajouté : {0} ({1}).').format(tr('erreur inattendue'), ex))
            return []
        text = tr('Plugin ajouté : {0}. Il sera chargé au prochain démarrage de VectorDrive.').format(', '.join(names))
        back = sorted(off & set(names))              # décoché dans F10 : réactivé par l'ajout (`plugins.install`)
        PL.enable(back, self.settings)
        for n in names:
            if n in getattr(self, 'plugin_boxes', {}):
                self.plugin_boxes[n].setChecked(True)   # sinon OK le décocherait de nouveau
                self._seen[:] = [(w, w.isChecked() if w is self.plugin_boxes[n] else v) for w, v in self._seen]
        if back:
            text += ' ' + tr('Il était désactivé : il est réactivé.')
        # seul le dossier plugins/ de la version portable passe avant celui de l'utilisateur (plugins.search_dirs)
        from ..portable import app_dir

        def loaded_from(folder):
            folder = folder.resolve()
            return [p for p in PL.REGISTRY.plugins if p.module in names and p.path
                    and folder in (pathlib.Path(p.path).resolve(), pathlib.Path(p.path).resolve().parent)]

        first = app_dir()
        ahead = loaded_from(first / 'plugins') if first is not None else []
        if ahead:
            text += ' ' + tr('Un plugin du même nom est déjà chargé depuis un autre dossier ({0}) : il reste '
                             'prioritaire.').format(ahead[0].path)
        if loaded_from(PL.user_dir()):                  # ses fichiers viennent d'être remplacés sous lui
            text += ' ' + tr('Redémarrez VectorDrive dès que possible : la version en cours lit des fichiers qui '
                             'viennent d’être remplacés.')
        kept = PL.archives_with(PL.user_dir(), names)
        if kept:
            text += ' ' + tr('L’archive {0} du dossier des plugins apporte aussi {1} avec un autre plugin : elle est '
                             'gardée, retirez-la si besoin.').format(kept[0].name, ', '.join(names))
        self.plugin_status.setText(text)
        return names

    def open_plugins_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from .. import plugins as PL
        d = PL.user_dir()
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError as ex:                           # support en lecture seule…
            self.plugin_status.setText(tr('Dossier des plugins impossible à créer : {0}').format(ex))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def _plugins_text(self) -> str:
        from ..plugins import REGISTRY
        if not REGISTRY.plugins:
            return tr('Aucun plugin chargé.')
        return '\n'.join(self._plugin_line(p) for p in REGISTRY.plugins)

    @staticmethod
    def _plugin_line(p) -> str:
        """« nom version », puis son état : désactivé, l'erreur (refus de `requiert` ou de `depend` compris), ou les
        plugins dont il dépend."""
        line = f'{p.name} {p.version}'.rstrip()
        if getattr(p, 'disabled', False):
            return line + ' — ' + tr('désactivé')
        if p.error:
            return line + f' — {tr("erreur")} : {p.error}'
        if getattr(p, 'depends', ()):
            return line + ' — ' + tr('dépend de {0}').format(', '.join(p.depends))
        return line

    # --- les plugins (demande du 15/12 : « Chaque plugin chargé a son onglet de réglage avec bouton on/off ») ---------
    @staticmethod
    def _plugin_icon(p) -> str:
        """L'icône du bouton d'un plugin : celle de sa première carte de réglages, sinon une pièce de puzzle."""
        from .. import plugins as PL
        from . import icons
        from .option_icons import PLUGIN, PLUGIN_ERROR   # (range aussi les icônes « opt_… » dans la table)
        if p.error and not p.disabled:
            return PLUGIN_ERROR
        for spec in PL.REGISTRY.options_pages:
            if spec.module == p.module and spec.icon in icons.ICONS:
                return spec.icon
        return PLUGIN

    def _plugins_page(self, page) -> None:
        """F10 › Plugins (demandes du 05/12 et du 15/12) : une carte par plugin vu au démarrage, son interrupteur (le
        réglage `plugins/desactives`, écrit à OK) et l'accès à ses réglages ; puis « Ajouter un plugin… »."""
        from PySide6.QtWidgets import QPushButton
        from .. import plugins as PL
        from .option_cards import Status, Switch, button_column
        self.plugin_boxes: dict = {}                     # module → interrupteur
        self.plugin_effects: dict = {}                   # module → les lignes qui disent ce que fait l'interrupteur
        bad = [p.name or p.module for p in PL.REGISTRY.plugins if p.error and not p.disabled]
        if bad:
            page.note(tr('Pas chargé au démarrage (erreur ou refus) : {0}. La raison est écrite en rouge dans sa carte '
                         'et dans son onglet.').format(', '.join(bad)), warn=True)
        off = PL.disabled_names(self.settings)           # le réglage (un OK plus tôt dans la séance), pas le démarrage
        for k, p in enumerate(PL.REGISTRY.plugins):
            card = page.card(at=k)
            b = Switch(self._plugin_line(p) + ' *')
            b.setObjectName('pluginActive')
            b.alert = bool(p.error) and not p.disabled
            b.setChecked(p.module not in off)
            b.setToolTip(tr('Décochée : le plugin n’est plus chargé au prochain démarrage (ses commandes, panneaux et '
                            'machines disparaissent) ; recochée : il revient'))
            self.plugin_boxes[p.module] = b
            card.form.addRow(b)
            card.rows.append(b)
            self._rows.append((self.building, card.form, b, _fold(' '.join((b.text(), p.module, p.description)))))
            self._effect_labels(p, card.form)
            go = QPushButton(tr('Réglages du plugin…'))
            go.clicked.connect(lambda _=False, m=p.module: self.show_page('plugin:' + m))
            card.form.addRow(go)
            b.toggled.connect(lambda _on: self._plugin_effects_changed())
        if not PL.REGISTRY.plugins:
            page.card(at=0).form.addRow(QLabel(self._plugins_text()))
        else:
            self.on_accept.append(self._keep_plugins_off)
        add = QPushButton(tr('Ajouter un plugin…'))
        add.setObjectName('addPluginButton')
        add.setToolTip(tr('Choisir l’archive .zip d’un plugin : elle est décompressée dans le dossier des '
                          'plugins de VectorDrive ; le plugin est chargé au prochain démarrage'))
        add.clicked.connect(lambda: self.add_plugin())
        folder = QPushButton(tr('Ouvrir le dossier des plugins'))
        folder.setObjectName('pluginFolderButton')
        folder.clicked.connect(self.open_plugins_folder)
        form = next(c for c in page.cards if 'plugins/dossiers' in c.keys).form
        form.addRow(button_column(add, folder))
        self.plugin_status = Status()
        self.plugin_status.setObjectName('pluginStatus')
        form.addRow(self.plugin_status)
        self._plugin_effects_changed()

    def _effect_labels(self, p, form) -> None:
        """Les deux lignes sous un interrupteur : quand il prend effet, et les plugins qui dépendent de celui-ci."""
        when, warn = QLabel(), QLabel()
        when.setObjectName('optNote')
        warn.setObjectName('optWarn')
        for lab in (when, warn):
            lab.setWordWrap(True)
            form.addRow(lab)
        self.plugin_effects.setdefault(p.module, []).append((form, when, warn))

    def _plugin_effects_changed(self) -> None:
        from .. import plugins as PL
        on = {m: b.isChecked() for m, b in self.plugin_boxes.items()}
        names = {p.module: p.name or p.module for p in PL.REGISTRY.plugins}
        for p in PL.REGISTRY.plugins:
            if p.module not in on:
                continue
            if on[p.module] == (not p.disabled):
                when = tr('L’activer ou le désactiver prend effet au prochain démarrage de VectorDrive.')
            elif on[p.module]:
                when = tr('Après OK, il sera chargé au prochain démarrage de VectorDrive.')
            else:
                when = tr('Après OK, il ne sera plus chargé au prochain démarrage de VectorDrive ; jusque-là, il reste '
                          'en service.')
            warn = ''
            if not on[p.module]:
                users = [names[q.module] for q in PL.REGISTRY.plugins if p.module in q.depends and on.get(q.module)]
                if users:
                    warn = tr('Attention : {0} en dépend et ne sera pas chargé non plus.').format(', '.join(users))
            else:
                asleep = [names[m] for m in p.depends if on.get(m) is False]
                if asleep:
                    warn = tr('Attention : il dépend de {0}, désactivé : activez-le aussi.').format(', '.join(asleep))
            for form, a, b in self.plugin_effects.get(p.module, ()):
                a.setText(when)
                b.setText(warn)
                form.setRowVisible(b, bool(warn))

    def _plugin_page(self, p) -> QWidget:
        """L'onglet d'un plugin : sa fiche et son interrupteur, puis les cartes qu'il déclare
        (`Api.add_options_page`). Une erreur dans l'une d'elles est dite à sa place : le reste de F10 marche."""
        from .. import plugins as PL
        from .option_cards import CardPage, Switch
        boxes = self.plugin_boxes                        # (la page Plugins, bâtie au besoin : le même interrupteur)
        page = CardPage(p.name or p.module, self._plugin_icon(p))
        card = page.card(tr('Le plugin'), 'opt_interrupteur')
        sw = Switch('', big=True)
        sw.setObjectName('pluginSwitch')
        box = boxes[p.module]

        def said(on):
            sw.setText(tr('Activé *') if on else tr('Désactivé *'))
            sw.updateGeometry()
        sw.setChecked(box.isChecked())
        said(box.isChecked())
        sw.toggled.connect(said)
        sw.toggled.connect(box.setChecked)
        box.toggled.connect(sw.setChecked)
        sw.setToolTip(box.toolTip())
        card.form.addRow(sw)
        card.rows.append(sw)
        self._rows.append((self.building, card.form, sw, _fold(' '.join((p.name, p.module, p.description)))))
        self._effect_labels(p, card.form)
        state = (tr('Désactivé : pas chargé pendant cette séance') if p.disabled else
                 tr('En erreur, pas chargé : {0}').format(p.error) if p.error else tr('Chargé'))
        users = [q.name or q.module for q in PL.REGISTRY.plugins if p.module in q.depends]
        names = {q.module: q.name or q.module for q in PL.REGISTRY.plugins}
        for label, text in ((tr('État'), state), (tr('Version'), p.version), (tr('Licence'), p.licence),
                            (tr('Description'), p.description if p.ok else ''),
                            (tr('Dépend de'), ', '.join(names.get(m, m) for m in p.depends)),
                            (tr('Utilisé par'), ', '.join(users)), (tr('Module'), p.module),
                            (tr('Dossier'), p.path)):
            if text:
                lab = QLabel(text)
                lab.setWordWrap(True)
                lab.setTextFormat(Qt.TextFormat.PlainText)
                lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                if text is state and p.error and not p.disabled:
                    lab.setObjectName('optWarn')
                card.form.addRow(label, lab)
        specs = [s for s in PL.REGISTRY.options_pages if s.module == p.module]
        for spec in specs:
            self._plugin_card(page, p, spec)
        if not specs:
            page.note(tr('Désactivé, ce plugin ne montre pas ses réglages : ils reviennent quand il est chargé.')
                      if p.disabled else tr('Ce plugin n’a pas été chargé : ses réglages ne sont pas montrés.')
                      if p.error else tr('Ce plugin ne déclare pas de réglages ici.'), warn=bool(p.error))
        self._plugin_effects_changed()
        return page

    def _plugin_card(self, page, p, spec) -> None:
        """Une carte de réglages déclarée par un plugin : ses options, puis son widget s'il en fournit un."""
        from .. import plugins as PL
        from .icons import ICONS

        def wrong(what):
            lab = QLabel(tr('Réglage du plugin en erreur : {0}').format(what))
            lab.setObjectName('optWarn')
            lab.setWordWrap(True)
            card.form.addRow(lab)
        card = page.card(tr(spec.title), spec.icon if spec.icon in ICONS else 'options')
        if spec.tip:
            card.title.setToolTip(tr(spec.tip))
        if spec.version > PL.OPTIONS_VERSION:
            wrong(tr('il demande la version {0} des réglages de plugin, VectorDrive a la version {1}').format(
                spec.version, PL.OPTIONS_VERSION))
            return
        bad = []
        for raw in spec.options:
            try:
                o = plugin_opt(raw)
                if o.key in self.plugin_fields:
                    raise ValueError(f'{o.key} : réglage déclaré deux fois')
                self.plugin_fields[o.key] = (o, self._add_option(card, o))
                self._plugin_start[o.key] = self._read(*self.plugin_fields[o.key])
            except Exception as ex:                      # noqa: BLE001 — un plugin n'empêche jamais F10 de s'ouvrir
                bad.append(f'{type(ex).__name__} : {ex}')
        card.finish()
        for what in bad:
            wrong(what)
        w = None
        if spec.build is not None:
            try:
                w = spec.build(self.parent(), self.settings)
                if not isinstance(w, QWidget):
                    raise TypeError('build(window, settings) doit rendre un QWidget')
                card.form.addRow(w)
                card.rows.append(w)
                self._rows.append((self.building, card.form, w, _fold(' '.join(
                    (tr(spec.title), spec.title, tr(spec.tip), spec.tip, p.name)))))
            except Exception as ex:                      # noqa: BLE001
                w = None
                wrong(f'{type(ex).__name__} : {ex}')
        self._plugin_parts.append((p, spec, w))

    def _keep_plugin_options(self) -> None:
        """À OK : les réglages de plugins changés dans la fenêtre (les autres ne sont pas réécrits), puis leurs fonctions
        (`apply()` de leur widget, `changed(fenêtre, {clé: valeur})` pour ce qui a changé). Une erreur est dite dans la
        barre d'état, jamais un OK refusé."""
        import traceback
        from shiboken6 import isValid
        new = {}
        for key, (o, w) in self.plugin_fields.items():
            if not isValid(w):                           # détruit par le plugin
                continue
            now = self._read(o, w)
            if now != self._plugin_start[key] or type(now) is not type(self._plugin_start[key]):
                new[key] = self._plugin_start[key] = now
                self.settings.setValue(key, '' if now is None else now)
        for p, spec, w in self._plugin_parts:
            mine = {}
            for raw in spec.options:
                k = raw.get('key') if isinstance(raw, dict) else getattr(raw, 'key', None)
                if k in new:
                    mine[k] = new[k]
            try:
                if callable(getattr(w, 'apply', None)):
                    w.apply()
                if mine and spec.changed is not None:
                    spec.changed(self.parent(), mine)
            except Exception as ex:                      # noqa: BLE001 — le plugin, pas F10
                traceback.print_exc()
                bar = getattr(self.parent(), 'statusBar', None)
                if callable(bar):
                    bar().showMessage(tr('Plugin {0} : réglages pas tous appliqués ({1})').format(p.name, ex), 10000)

    def _keep_plugins_off(self) -> None:
        """À OK : les plugins décochés dans `plugins/desactives` (ceux qui ne sont plus là y restent) ; aucun : réglage
        retiré."""
        from .. import plugins as PL
        off = PL.disabled_names(self.settings)
        for module, b in self.plugin_boxes.items():
            (off.discard if b.isChecked() else off.add)(module)
        if off:
            self.settings.setValue(PL.OFF_KEY, ';'.join(sorted(off)))
        else:
            self.settings.remove(PL.OFF_KEY)

    #: réglages de police des dessins : la liste des polices de VectorDrive (intégrées, plugins, SVG, système), pas
    #: seulement celles du système (Qt) — une police TypeEdit peut être celle des textes neufs
    DRAWING_FONTS = ('texte/police',)

    def _widget(self, o: Opt) -> QWidget:
        v = value(self.settings, o.key)
        if o.key == 'assistant/mode' and not self.settings.contains(o.key):
            from ..agent import keys as _keys            # jamais choisi : celui du panneau (Avancé si une clé est
            from .assistant_panel import mode_of         # retenue), écrit tel quel par OK
            v = mode_of(self.settings, _keys)
        if o.kind == 'bool':
            from .option_cards import Switch
            w = Switch()
            w.setChecked(bool(v))
        elif o.kind in ('float', 'int'):
            w = QDoubleSpinBox() if o.kind == 'float' else QSpinBox()
            w.setRange(o.lo, o.hi) if o.kind == 'float' else w.setRange(int(o.lo), int(o.hi))
            if o.kind == 'float':
                w.setDecimals(o.decimals)
            w.setSuffix(o.suffix)
            w.setValue(v)
            w.setMaximumWidth(190)                       # un nombre n'a pas besoin de toute la carte
        elif o.kind == 'choice':
            from .icons import icon
            from .option_cards import Segments, short_choice
            from .option_icons import CHOICE_ICONS
            pics = CHOICE_ICONS.get(o.key, {})
            w = Segments() if short_choice([tr(lab) for _val, lab in o.choices], bool(pics)) else QComboBox()
            for val, lab in o.choices:
                w.addItem(icon(pics[val]), tr(lab), val) if val in pics else w.addItem(tr(lab), val)
            w.setCurrentIndex(max(0, w.findData(v) if o.key in BY_KEY else choice_index(o, v)))
        elif o.kind == 'post':
            w = QComboBox()
            self._fill_posts(w, v)
        elif o.kind == 'machines':                       # une case par machine (listes d'outils sans « T127 »)
            w = MachineChecks(v)
        elif o.kind == 'font' and o.key in self.DRAWING_FONTS:
            from .dialogs import FontBox                 # celle des textes : les polices de VectorDrive (TypeEdit…)
            w = FontBox()
            w.setCurrentFont(v or 'Arial')
        elif o.kind == 'font':
            w = QFontComboBox()
            w.setCurrentFont(QFont(v or 'Arial'))
            if not v and o.key not in BY_KEY:            # un plugin sans police d'office : la montrée n'est pas choisie
                w.setProperty('vd_sans_police', w.currentFont().family())
        elif o.kind == 'theme':
            w = QComboBox()
            w.setMaxVisibleItems(20)
            self._fill_themes(w, o, v)
        elif o.kind == 'color':
            from .theme_editor import ColorButton
            w = ColorButton(v)
            w.setMaximumWidth(220)
        elif o.kind == 'workdir':
            w = self._workdir_row(o, v)
        elif o.kind in ('folder', 'folders', 'file'):
            w = QWidget()
            row = QHBoxLayout(w)
            row.setContentsMargins(0, 0, 0, 0)
            edit = QLineEdit(v)
            b = QToolButton()
            b.setText('…')
            if o.kind == 'file':
                b.clicked.connect(lambda _=False, e=edit, opt=o: self._browse_file(e, opt))
            else:
                b.clicked.connect(lambda _=False, e=edit, many=o.kind == 'folders': self._browse(e, many))
            row.addWidget(edit, 1)
            row.addWidget(b)
            w.edit = edit
        else:
            w = QLineEdit(v)
        if isinstance(w, QComboBox):
            from .option_cards import short_combo
            short_combo(w)
        return w

    def changeEvent(self, ev) -> None:                   # noqa: N802 (API Qt)
        """Restaurée après le plein écran : élargie de nouveau, à sa taille normale, si un réglage y défile
        (`fit.widen`, comme à sa première apparition)."""
        super().changeEvent(ev)
        from PySide6.QtCore import QEvent, QTimer
        if ev.type() == QEvent.Type.WindowStateChange:
            was, self._was_max = self.__dict__.get('_was_max', False), self.isMaximized()
            if 'full_button' in self.__dict__:
                self.full_button.setChecked(self.isFullScreen())
            if was and not self._was_max:
                from . import fit
                QTimer.singleShot(0, lambda d=self: fit._safe_widen(d))
        elif ev.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange) and '_seen' in self.__dict__ \
                and not self._theme_due:                 # la palette change avant `theme.current()` : au tour suivant
            self._theme_due = True
            QTimer.singleShot(0, self._follow_theme)

    def _follow_theme(self) -> None:
        """Le thème de l'application a changé pendant que la fenêtre est ouverte : ses couleurs et ses icônes suivent."""
        from shiboken6 import isValid
        from . import option_cards as OC
        if not isValid(self):                            # fermée entre-temps
            return
        self._theme_due = False
        css = OC.sheet()
        if css != self.styleSheet():
            self.setStyleSheet(css)
            OC.repaint(self)

    def _workdir_row(self, o: Opt, mode) -> QWidget:
        """Un dossier de travail : « Le dernier utilisé » ou « Toujours ce dossier », dessous le dossier (« … »
        pour le choisir), « ↺ » pour revenir à l'origine (le dernier utilisé, sans dossier fixé) ; dessous, en rouge,
        ce qui ne va pas à OK. Le champ vide montre le dernier dossier utilisé (lu dans les réglages, sans disque)."""
        usage = o.extra['usage']
        w = QWidget()
        box = QVBoxLayout(w)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(5)
        row = QHBoxLayout()
        box.addLayout(row)
        w.warn = QLabel()
        w.warn.setWordWrap(True)
        w.warn.setStyleSheet('color: #d32f2f;')
        w.warn.hide()
        box.addWidget(w.warn)
        w.mode = QComboBox()
        w.mode.addItem(tr('Le dernier utilisé'), WD.LAST)
        w.mode.addItem(tr('Toujours ce dossier'), WD.FIXED)
        w.mode.setCurrentIndex(max(0, w.mode.findData(mode)))
        w.edit = QLineEdit(str(self.settings.value(WD.path_key(usage), '') or ''))
        last = WD.last_used(self.settings, usage)
        w.edit.setPlaceholderText(tr('Dernier utilisé : {0}').format(last) if last
                                  else tr('Aucun dossier utilisé pour l’instant'))
        w.edit.textEdited.connect(lambda text, r=w: self._workdir_typed(r, text))
        w.browse = QToolButton()
        w.browse.setText('…')
        w.browse.setToolTip(tr('Choisir le dossier'))
        w.browse.clicked.connect(lambda _=False, r=w, u=usage: self._browse_workdir(r, u))
        w.reset = QToolButton()
        w.reset.setText('↺')
        w.reset.setToolTip(tr('Revenir à l’origine : le dernier utilisé, sans dossier fixé'))
        w.reset.clicked.connect(lambda _=False, r=w: self._reset_workdir(r))
        row.addWidget(w.mode, 1)
        row.addWidget(w.reset)
        second = QHBoxLayout()
        second.addWidget(w.edit, 1)
        second.addWidget(w.browse)
        box.insertLayout(1, second)
        w.start = (w.mode.currentData(), w.edit.text())  # à OK, seules les lignes modifiées sont contrôlées
        return w

    @staticmethod
    def _workdir_typed(w, text: str) -> None:
        """Un dossier écrit : c'est lui, toujours ; le champ vidé : la ligne repasse en « Le dernier utilisé »."""
        w.mode.setCurrentIndex(w.mode.findData(WD.FIXED if text.strip() else WD.LAST))
        w.warn.hide()

    def _workdirs_ok(self) -> bool:
        """À OK, les lignes modifiées seulement : en « Toujours ce dossier », le dossier doit être un chemin complet
        (guillemets retirés, ~ et %VARIABLE% développés), sinon OK est refusé ; un dossier fixé absent (lecteur
        débranché…) est signalé et un second OK le garde. Chaque souci est écrit en rouge sous sa ligne, la recherche
        vidée et l'onglet montré. Rend vrai si OK peut fermer."""
        bad, absent = False, set()
        for key, w in self.widgets.items():
            o = BY_KEY.get(key)
            if o is None or o.kind != 'workdir' or (w.mode.currentData(), w.edit.text()) == w.start:
                continue
            w.warn.hide()
            path, ok = WD.clean_path(w.edit.text())
            if not path:                                 # rien d'écrit : le dernier utilisé
                w.mode.setCurrentIndex(w.mode.findData(WD.LAST))
                continue
            if w.mode.currentData() != WD.FIXED:         # dossier gardé pour plus tard : pas contrôlé
                continue
            if not ok:
                w.warn.setText(tr('Chemin incomplet : il faut le chemin complet du dossier, lecteur ou serveur '
                                  'compris'))
                bad = True
            elif not WD.reachable(path):
                w.warn.setText(tr('Dossier absent pour l’instant : le dernier utilisé servira tant qu’il manque '
                                  '(OK de nouveau pour garder ce choix)'))
                absent.add((key, WD._norm(path)))
            else:
                continue
            w.warn.show()
        warned = self.__dict__.get('_workdirs_warned', frozenset())
        if not bad and absent <= warned:
            return True
        self._workdirs_warned = warned | absent
        self.search.clear()                              # une recherche en cours cacherait la ligne signalée
        self.show_page(WORKDIRS)
        return False

    def _browse_workdir(self, w, usage: str) -> str:
        """« … » : le dossier choisi devient le dossier fixé de la ligne ; rend ce dossier ('' : rien choisi)."""
        start = w.edit.text().strip() or WD.last_used(self.settings, usage)
        d = QFileDialog.getExistingDirectory(self, tr('Choisir un dossier'), start)
        if d:
            w.edit.setText(d)
            w.mode.setCurrentIndex(w.mode.findData(WD.FIXED))
        return d or ''

    @staticmethod
    def _reset_workdir(w) -> None:
        w.mode.setCurrentIndex(w.mode.findData(WD.LAST))
        w.edit.clear()
        w.warn.hide()

    def _fill_posts(self, w, v) -> None:
        """Post-processeurs connus (plugins, fiches machine) ; choisi : celui
        du dessin ouvert, sinon le dernier choisi."""
        from ..cam import post
        cp = getattr(self.parent(), 'cam_panel', None)
        d = str(self.settings.value('fao/machines', '') or '') or post.default_machines_dir()
        try:
            found = post.posts(d)
        except Exception:                                # dossier illisible : posts des plugins seuls
            found = post.posts('')
        from ..cam import machines as MC
        for k, label, m in MC.choices(found):            # chaque machine une fois, sous son nom ; puis les autres
            if m is None and k.startswith('mah:'):
                label = f'{label} — {pathlib.Path(k[4:]).parent.name}'
            w.addItem(tr(label), k)
        if not w.count():
            w.addItem(tr('(aucun : un plugin en apporte)'), '')
        cur = cp.setup().post if cp is not None and hasattr(cp, 'setup') else v
        if cur and w.findData(cur) < 0:                  # double emploi d'une machine : c'est elle qui est choisie
            known = MC.of_post(cur)
            cur = (MC.resolve(known, found) if known is not None else '') or cur
        if cur and w.findData(cur) < 0 and str(cur).startswith('mah:'):
            w.addItem(tr('Fiche {0}').format(pathlib.Path(cur[4:]).name), cur)
        w.setCurrentIndex(max(0, w.findData(cur if w.findData(cur) >= 0 else v)))

    def _browse(self, edit, many: bool) -> None:
        cur = edit.text().split(';')[-1].strip() if many else edit.text()
        d = QFileDialog.getExistingDirectory(self, tr('Choisir un dossier'), cur)
        if d:
            edit.setText((edit.text().rstrip(';') + ';' + d).lstrip(';') if many and edit.text().strip() else d)

    def _browse_file(self, edit, o: Opt | None = None) -> None:
        """Fichier existant ou à créer (bibliothèque d'outils…) ; `o.extra` : 'filter' (filtre de la boîte)
        et 'open' (fichier existant à choisir : logo…)."""
        extra = (o.extra if o is not None else None) or {}
        if extra.get('open'):
            path, _ = QFileDialog.getOpenFileName(self, tr('Choisir un fichier'), edit.text(),
                                                  tr(extra.get('filter', 'Tous les fichiers (*)')))
        else:
            path, _ = QFileDialog.getSaveFileName(self, tr('Choisir un fichier'), edit.text() or 'tools.json',
                                                  extra.get('filter', 'JSON (*.json)'),
                                                  options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            edit.setText(path)

    def read(self, key: str):
        if key in self.plugin_fields:
            return self._read(*self.plugin_fields[key])
        return self._read(BY_KEY[key], self.widgets[key])

    def _read(self, o: Opt, w):
        """La valeur du champ `w` de l'option `o`."""
        if o.kind == 'bool':
            return w.isChecked()
        if o.kind in ('float', 'int'):
            return w.value()
        if o.kind in ('choice', 'theme', 'post'):
            return w.currentData()
        if o.kind == 'color':
            return w.value()
        if o.kind == 'font' and o.key in self.DRAWING_FONTS:
            return w.currentText().strip() or o.default
        if o.kind == 'font':
            family = w.currentFont().family()
            return '' if family == w.property('vd_sans_police') else family
        if o.kind == 'workdir':
            return w.mode.currentData()
        if o.kind == 'machines':
            return w.value()
        if o.kind in ('folder', 'folders', 'file'):
            return w.edit.text().strip()
        return w.text().strip()

    def restore_defaults(self) -> None:
        self.build_all()
        rows = []
        for o in BY_KEY.values():
            if o.kind == 'workdir' and o.key not in self.widgets:   # ligne ajoutée (plugin) après l'ouverture
                continue
            rows.append((o, self.widgets[o.key]))
        from shiboken6 import isValid
        rows += [(o, w) for o, w in self.plugin_fields.values() if isValid(w)]
        for _p, _spec, w in self._plugin_parts:          # les widgets des plugins, s'ils savent le faire
            try:
                if callable(getattr(w, 'restore_defaults', None)):
                    w.restore_defaults()
            except Exception:                            # noqa: BLE001 — le plugin, pas F10
                import traceback
                traceback.print_exc()
        for o, w in rows:
            o = Opt(**{**o.__dict__, 'default': default_of(o)})
            if o.kind == 'bool':
                w.setChecked(bool(o.default))
            elif o.kind in ('float', 'int'):
                w.setValue(o.default)
            elif o.kind == 'choice' and o.key not in BY_KEY:
                w.setCurrentIndex(max(0, choice_index(o, o.default)))
            elif o.kind in ('choice', 'theme'):
                w.setCurrentIndex(max(0, w.findData(o.default)))
            elif o.kind == 'post':                       # le post-processeur n'a pas de « défaut » : gardé
                pass
            elif o.kind == 'machines':
                w.setValue(o.default)
            elif o.kind == 'color':
                w.setValue(o.default)
            elif o.kind == 'font':
                w.setCurrentFont(QFont(o.default or w.property('vd_sans_police') or ''))
            elif o.kind == 'workdir':
                self._reset_workdir(w)
            elif o.kind in ('folder', 'folders', 'file'):
                w.edit.setText(o.default)
            else:
                w.setText(o.default)

    def accept(self) -> None:
        self.build_all(plugins=False)                    # (pas encore montrées : leurs réglages s'écrivent aussi)
        if not self._workdirs_ok():                      # dossier de travail incomplet, ou absent (1er OK)
            return
        for key in self.widgets:
            self.settings.setValue(key, self.read(key))
            o = BY_KEY.get(key)
            if o is not None and o.kind == 'workdir':     # le dossier fixé de la ligne (vide : réglage retiré)
                folder, _ok = WD.clean_path(self.widgets[key].edit.text())
                pk = WD.path_key(o.extra['usage'])
                self.settings.setValue(pk, folder) if folder else self.settings.remove(pk)
        self._keep_plugin_options()
        for keep in self.on_accept:
            keep()
        super().accept()
