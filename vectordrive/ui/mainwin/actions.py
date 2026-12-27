"""Fenêtre principale : construction des actions (toutes les commandes de la fenêtre).

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `ActionsMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QMenu

from ...i18n import tr

from ._shared import ReferenceGrid


class ActionsMixin:
    """Méthodes de la fenêtre principale : construction des actions (toutes les commandes de la fenêtre)."""

    def _build_actions(self) -> None:
        self.A: dict[str, QAction] = {}
        a = self._act
        # Fichier (raccourcis TypeEdit)
        a('new', tr('Nouveau'), self.new_document, 'Ctrl+N', 'new',
          tip=tr('Nouveau dessin, dans un nouvel onglet'))
        a('open', tr('Ouvrir'), self.open_dialog, ['Ctrl+O', 'Ctrl+Shift+O'], 'open')
        a('doc_close', tr('Fermer l\'onglet'), lambda: self.close_tab(), 'Ctrl+F4', 'delete',
          tip=tr('Fermer le dessin de l\'onglet affiché'))
        a('doc_next', tr('Onglet de dessin suivant'), lambda: self.step_tab(1), 'Ctrl+F6', None)
        a('doc_prev', tr('Onglet de dessin précédent'), lambda: self.step_tab(-1), 'Ctrl+Shift+F6', None)
        a('save', tr('Enregistrer'), self.save, 'Ctrl+S', 'save')
        a('saveas', tr('Enregistrer sous'), self.save_as, 'Ctrl+Shift+S', 'save')
        a('doc_info', tr('Informations'), lambda _=False: self.doc_info_dialog(), None, 'variables',
          tip=tr('Titre, auteur, client et commentaires du document (gardés dans le fichier), et ses chiffres : '
                 'calques, objets, temps passé'))
        a('compare', tr('Comparer'), lambda _=False: self.compare_dialog(), None, 'compare',
          tip=tr('Comparer le dessin à un autre (onglet ouvert ou fichier) : ajouté en vert, enlevé en rouge, '
                 'modifié en orange'))
        a('compare_next', tr('Différence suivante'), lambda _=False: self.compare_step(1), None, 'compare_next',
          tip=tr('Montrer la zone suivante qui porte des différences'))
        a('compare_prev', tr('Différence précédente'), lambda _=False: self.compare_step(-1), None, 'compare_prev',
          tip=tr('Montrer la zone précédente qui porte des différences'))
        a('compare_close', tr('Fermer la comparaison'), lambda _=False: self.compare_close(), None, 'compare_close',
          tip=tr('Effacer les couleurs de la comparaison'))
        a('shape_search', tr('Dessins semblables'), lambda _=False: self.shape_search_dialog(), None, 'command_search',
          tip=tr('Chercher, dans les dossiers indexés, les dessins qui ressemblent à la sélection (sinon au dessin '
                 'entier), à un fichier ou à des critères : ressemblance réglable, score, double clic pour ouvrir'))
        a('shape_index', tr('Dossiers indexés'), lambda _=False: self.shape_search_dialog('index'), None, 'open',
          tip=tr('Choisir les dossiers à indexer et mettre l’index à jour, à la main, en arrière-plan ; l’assistant '
                 'IA peut lire ces dossiers et cet index'))
        for k in ('compare_next', 'compare_prev', 'compare_close'):
            self.A[k].setEnabled(False)
        a('import', tr('Importer'), self.import_dialog, 'Ctrl+I', 'import')
        a('export', tr('Exporter'), self.export_dialog, 'Ctrl+E', 'export')
        a('proof', tr('BAT PDF'), self.export_proof, 'Ctrl+Shift+P', 'pdf', tip=tr('Épreuve PDF (bon à tirer)'))
        a('quote_page_layout', tr('Mise en page du devis…'), lambda _=False: self.quote_page_layout(), None, 'pdf',
          tip=tr('La page du devis de ce poste, hors d’un BAT : en-tête, colonnes, TVA, conditions, couleurs ; et la '
                 'boîte noire de la direction (« Direction… »)'))
        a('bat_mail', tr('BAT depuis un mail…'), lambda _=False: self.bat_from_mail(), None, 'import',
          tip=tr('Un message enregistré en .eml ou .msg (ou glissé sur le plan de travail, aussi depuis Outlook ou '
                 'Thunderbird) : client, quantité, dimensions, matière, délai et pièces jointes relevés, relus avant '
                 'de créer le brouillon du BAT et du devis ; rien n’est exécuté, aucune connexion'))
        a('mailcraft_import', tr('Demande depuis MailCraft…'), lambda _=False: self.mailcraft_import(), None, 'import',
          tip=tr('Une boîte MailCraft (ou .mbox) : ses messages listés et lus en aperçu, celui choisi importé comme '
                 '« BAT depuis un mail… » (formulaire prérempli, à compléter ou corriger) ; aucune connexion'))
        a('mail_reply', tr('Répondre par mail…'), lambda _=False: self.mail_reply(), None, 'export',
          tip=tr('Le mail de réponse au client : texte prérempli depuis le formulaire, BAT et devis en pièces jointes, '
                 'écrit en .eml ou déposé en brouillon dans MailCraft ; jamais envoyé'))
        a('mailcraft_open', tr('Ouvrir dans MailCraft…'), lambda _=False: self.mail_reply(target='fenetre'), None,
          'export', tip=tr('Le mail standard du devis et du BAT (texte prérempli depuis le formulaire, devis et BAT en '
                           'pièces jointes) ouvert comme nouveau message dans MailCraft, lancé avec « mailcraft '
                           '--control 7991 » : à relire et à envoyer soi-même depuis MailCraft'))
        a('thunderbird_import', tr('Demande depuis Thunderbird…'),
          lambda _=False: self.mailcraft_import(params={'source': 'thunderbird'}), None, 'import',
          tip=tr('Les dossiers de courrier de Thunderbird (profils du poste) : messages listés et lus en aperçu, celui '
                 'choisi importé comme « BAT depuis un mail… » ; rien n’est écrit dans Thunderbird, aucune connexion'))
        a('thunderbird_open', tr('Ouvrir dans Thunderbird…'), lambda _=False: self.mail_reply(target='thunderbird'),
          None, 'export', tip=tr('Le mail standard du devis et du BAT ouvert comme nouveau message dans Thunderbird '
                                 '(texte prérempli, devis et BAT joints) : à relire et à envoyer soi-même'))
        a('outlook_open', tr('Ouvrir dans Outlook…'), lambda _=False: self.mail_reply(target='outlook'), None,
          'export', tip=tr('Le mail standard du devis et du BAT ouvert comme nouveau message dans Outlook (texte '
                           'prérempli, devis et BAT joints) : à relire et à envoyer soi-même'))
        a('bat_mail_log', tr('Journal des demandes traitées…'), lambda _=False: self.mail_journal(), None, 'import',
          tip=tr('Toutes les demandes importées depuis un mail, de tous les postes (fichier partagé, réglé dans F10 › '
                 'BAT) : date, technicien, client, réf(s) ; filtre par mots'))
        a('bat_brut', tr('Brut de l\'ensemble…'), lambda _=False: self.set_brut(), None, 'bounding',
          tip=tr('Le morceau de matière de l\'objet ou du groupe sélectionné, dessiné et coté à part sur le BAT : ni '
                 'gravé, ni usiné, ni exporté. Plusieurs objets sélectionnés : ils sont groupés'))
        a('print', tr('Imprimer'), lambda _=False: self.print_choose(), 'Ctrl+P', 'print',
          tip=tr('La sélection, la plaque, des calques ou tout le dessin — sur une feuille de A6 à A1, ajusté à '
                 'l’échelle conseillée, à 1:1 ou au zoom choisi ; ou en PDF à la taille réelle ; ou la page BAT'))
        a('print_selection', tr('Imprimer la sélection…'), lambda _=False: self.print_selection(), None, 'print',
          tip=tr('Imprimer les objets sélectionnés seuls : à l\'échelle 1:1, ou ajustés à une feuille A4 avec des '
                 'marges de 15 mm'))
        # Edition
        a('undo', tr('Défaire'), self.user_undo, 'Ctrl+Z', 'undo')
        a('redo', tr('Refaire'), self.user_redo, 'Ctrl+A', 'redo')     # TypeEdit : Ctrl+A = refaire
        a('cut', tr('Couper'), self.cut, ['Ctrl+X', 'Shift+Del'], 'cut')
        a('copy', tr('Copier'), self.copy, ['Ctrl+C', 'Ctrl+Ins'], 'copy')
        a('paste', tr('Coller'), self.paste, ['Ctrl+V', 'Shift+Ins'], 'paste')
        a('copy_base', tr('Copier avec point de base'), lambda _=False: self.copy_base(), 'Ctrl+Shift+C', 'copy',
          tip=tr('Copier la sélection, puis cliquer son point de base (accrochage F3) : « Coller au point » la '
                 'posera par ce point'))
        a('cut_base', tr('Couper avec point de base'), lambda _=False: self.copy_base(cut=True), 'Ctrl+Shift+X',
          'cut', tip=tr('Couper la sélection, puis cliquer son point de base (accrochage F3) : « Coller au point » '
                        'la reposera par ce point'))
        a('paste_at', tr('Coller au point'), lambda _=False: self.paste_at(), 'Ctrl+Shift+V', 'paste',
          tip=tr('Coller en cliquant où poser le point de base de la copie'))
        a('delete', tr('Effacer'), self.delete, 'Del', 'delete')
        a('oops', tr('Rappeler l\'effacement'), lambda _=False: self.oops(), None, 'oops',
          tip=tr('Ce que le dernier Effacer a retiré revient, chaque objet à sa place, même après d\'autres '
                 'modifications (une seule annulation)'))
        a('select_all', tr('Tout'), self.select_all, 'Ctrl+L', 'select_all',
          tip=tr('Sélectionner tout'))                                  # TypeEdit : Ctrl+L
        a('invert', tr('Inverser'), self.canvas.invert_selection, None, 'invert', tip=tr('Inverser la sélection'))
        a('selection_modes', tr('Modes'), lambda on=False: self.selection_modes(bool(on)), None, 'selection_modes',
          checkable=True, tip=tr('Modes de sélection : ajout, désélection, garder ; classement de la sélection '
                                 '(ordre d\'usinage)'))
        a('drag_preview', tr('Aperçu'), lambda on=False: setattr(self.canvas, 'drag_preview', bool(on)), 'F4',
          'show_all', checkable=True, tip=tr('Aperçu pendant les déplacements, redimensionnements et rotations : '
                                            'les objets entiers (sinon leur seul rectangle, plus rapide)'))
        self.A['drag_preview'].setChecked(True)
        a('select_filter', tr('Filtre'), lambda on=False: self.selection_filter(bool(on)), 'F9', 'select_filter',
          checkable=True, tip=tr('Filtre de sélection : seules les natures d\'objets choisies se sélectionnent'))
        a('group', tr('Grouper'), self.group, None, 'group')
        for k, t, tip in (('front', tr('Premier plan'), tr('Placer la sélection au-dessus (et en dernier à l\'usinage)')),
                          ('back', tr('Arrière-plan'), tr('Placer la sélection au-dessous (et en premier à l\'usinage)')),
                          ('forward', tr('Avancer'), tr('Avancer d\'un rang')),
                          ('backward', tr('Reculer'), tr('Reculer d\'un rang'))):
            a(f'order_{k}', t, lambda _=False, kk=k: self.reorder(kk), {'front': 'Shift+PgDown', 'back': 'Shift+PgUp'}.get(k),
              f'order_{k}', tip=tip)
        a('mouse_settings', tr('Souris'), lambda _=False: self.mouse_settings(), 'F5', 'options',
          tip=tr('Utilisation de la souris (F5) : molette pour zoomer ou faire défiler, rôle du clic droit'))
        a('freeze', tr('Geler'), self.freeze_selection, None, 'freeze',
          tip=tr('Geler la sélection : elle reste visible mais ne se modifie plus. Un clic désigne un objet gelé, '
                 'ce bouton le dégèle'))
        a('unfreeze', tr('Tout dégeler'), self.unfreeze_all, None, 'unfreeze', tip=tr('Déverrouiller tous les objets'))
        a('hide', tr('Masquer'), self.hide_selection, None, 'hide', tip=tr('Masquer la sélection'))
        a('show_all', tr('Tout afficher'), self.show_all, None, 'show_all', tip=tr('Réafficher les objets masqués'))
        a('isolate', tr('Isoler'), lambda _=False: self.isolate(), None, 'hide',
          tip=tr('Ne montrer que la sélection (les autres objets masqués) ; « Fin d\'isolement » les réaffiche'))
        a('unisolate', tr('Fin d\'isolement'), lambda _=False: self.unisolate(), None, 'show_all',
          tip=tr('Réafficher les objets masqués par « Isoler »'))
        a('ungroup', tr('Dégrouper'), self.ungroup, None, 'ungroup')
        a('dims', tr('Dimensions'), lambda: self.f2(), 'F2', 'measure',
          tip=tr('Dimensions et positionnement ; avec un outil de forme (rectangle, polygone, étoile, spirale…) : '
                 'la forme par ses paramètres ; une forme sélectionnée : ses paramètres'))
        # Vue
        a('zoom_fit', tr('Tout voir'), lambda: self.zoom_view(0), ['Ctrl+0', 'Home'], 'zoom_fit')
        a('zoom_in', tr('Rapprocher'), lambda: self.zoom_view(1), 'Ctrl+PgUp',
          'zoom_in')
        a('zoom_out', tr('Éloigner'), lambda: self.zoom_view(-1), 'Ctrl+PgDown',
          'zoom_out')
        a('zoom_sel', tr('Sélection'), self.zoom_selection, None, 'zoom_fit', tip=tr('Zoom sur la sélection'))
        a('zoom_prev', tr('Zoom précédent'), self.zoom_previous, None, 'zoom_out',
          tip=tr('Revenir à la vue précédente (zoom, cadrage)'))
        a('zoom_plate', tr('Zoom plaque'), self.zoom_plate, None, 'plate', tip=tr('Cadrer la plaque'))
        a('clear_history', tr('Vider l\'historique'), self.clear_history, None, 'clear_guides',
          tip=tr('Oublier les annulations (libère la mémoire sur un gros dessin)'))
        for k, label, tip in (('left', tr('Plaque gauche'), tr('Chaque objet contre la marge gauche de la plaque')),
                              ('right', tr('Plaque droite'), tr('Chaque objet contre la marge droite de la plaque')),
                              ('top', tr('Plaque haut'), tr('Chaque objet contre la marge haute de la plaque')),
                              ('bottom', tr('Plaque bas'), tr('Chaque objet contre la marge basse de la plaque'))):
            a(f'align_plate_{k}', label, lambda _=False, kk=k: self.align_to_plate(kk), None, f'align_{k}', tip=tip)
        a('undo_list', tr('Défaire plusieurs…'), lambda: self._steps_menu(False), None, 'undo',
          tip=tr('Liste des modifications : défaire jusqu\'à celle choisie'))
        a('redo_list', tr('Refaire plusieurs…'), lambda: self._steps_menu(True), None, 'redo',
          tip=tr('Liste des modifications défaites : refaire jusqu\'à celle choisie'))
        for k, label in (('left', tr('Gauche')), ('center', tr('Centré')), ('right', tr('Droite')),
                         ('justify', tr('Justifié'))):
            a(f'text_align_{k}', label, lambda _=False, kk=k: self.set_text_align(kk), None, f'align_{k if k != "center" else "hcenter"}',
              tip=tr('Alignement des lignes des textes sélectionnés') if k != 'justify' else
              tr('Lignes justifiées : chacune étirée à la largeur de la plus longue (écart réparti entre les lettres)'))
        talign = QActionGroup(self)
        talign.setExclusive(True)
        for k in ('left', 'center', 'right', 'justify'):
            self.A[f'text_align_{k}'].setCheckable(True)
            talign.addAction(self.A[f'text_align_{k}'])
        a('text_vertical', tr('Texte vertical'), self.toggle_vertical_text, None, 'text_vertical',
          tip=tr('Lettres les unes sous les autres (ou retour à l\'horizontale)'))
        a('tangent_arc', tr('Arc tangent'), lambda _=False: self.tangent_arc_dialog(), None, 'arc',
          tip=tr('Arc de rayon donné tangent aux deux cercles sélectionnés (raccord extérieur ou englobant)'))
        a('tangents', tr('Tangentes'), self.tangents_dialog, None, 'line',
          tip=tr('Droites tangentes à deux cercles sélectionnés, ou leur enveloppe (courroie, oblong)'))
        for k, label, tip in (('left', tr('Gauche extérieur'), tr('Placer à gauche du premier objet sélectionné')),
                              ('right', tr('Droite extérieur'), tr('Placer à droite du premier objet sélectionné')),
                              ('top', tr('Haut extérieur'), tr('Placer au-dessus du premier objet sélectionné')),
                              ('bottom', tr('Bas extérieur'), tr('Placer au-dessous du premier objet sélectionné'))):
            a(f'align_{k}_out', label, lambda _=False, kk=k: self.align(f'{kk}_out'), None, f'align_{k}', tip=tip)
        for n in range(1, 5):
            a(f'recent_{n}', tr('Fichier récent {0}').format(n), lambda _=False, k=n: self.open_recent(k), None, 'open',
              tip=tr('Rouvrir le fichier ouvert il y a {0} fois').format(n) if n > 1 else
              tr('Rouvrir le dernier fichier ouvert'))
        a('file_previews', tr('Aperçus des fichiers'), lambda on=False: self.set_file_previews(bool(on)), None,
          'engrave_preview', checkable=True,
          tip=tr('Aperçu du fichier choisi dans Récents et dans Ouvrir — pour cette séance seulement (coupé '
                 'par défaut : plus rapide)'))
        a('shell_menu', tr('Menu de l\'explorateur'), lambda on=False: self.toggle_shell_menu(bool(on)), None,
          'export', checkable=True,
          tip=tr('« Convertir avec VectorDrive ▸ en DXF, SVG, PDF, EPS, Traitement par lots… » au clic droit '
                 'des dessins et des dossiers dans l\'explorateur Windows (votre compte seulement)'))
        import sys as _sys
        self._check_quietly('shell_menu', self.settings.value('explorateur/menu', 'false') in (True, 'true'))
        self.A['shell_menu'].setVisible(_sys.platform == 'win32')
        a('shell_thumbs', tr('Vignettes dans l\'explorateur'), lambda on=False: self.toggle_shell_thumbs(bool(on)),
          None, 'engrave_preview', checkable=True,
          tip=tr('Vignettes des dessins (VND, DXF, SMB, SVG, AI, EPS, VDZ, PDF) et des programmes machine '
                 '(G-code, SimPL…) dans l\'explorateur Windows, tracées par VectorDrive (votre compte seulement)'))
        self._check_quietly('shell_thumbs', self.settings.value('explorateur/vignettes', 'false') in (True, 'true'))
        self.A['shell_thumbs'].setVisible(_sys.platform == 'win32')
        a('cam_merge', tr('Fusionner les parcours'), lambda _=False: self._cam('merge_tool_ops'), None, 'cam',
          tip=tr('Les opérations du même outil que celle choisie viennent à sa suite : moins de changements d\'outil'))
        a('cam_machines', tr('Machines…'), lambda _=False: self._cam('choose_machines'), None, 'tools',
          tip=tr('Dossier des fiches machine TypeEdit (.MAH) : chaque fiche devient un post-processeur'))
        a('new_from_template', tr('Nouveau d\'après un modèle…'), lambda: self.new_from_template_dialog(), None, 'new',
          tip=tr('Nouveau dessin à partir d\'un modèle (plaque, cartouche, repères…)'))
        a('save_as_template', tr('Enregistrer comme modèle…'), lambda: self.save_as_template_dialog(), None, 'save',
          tip=tr('Garder ce dessin comme point de départ d\'autres dessins'))
        a('settings_export', tr('Exporter les paramètres…'), lambda: self.export_params_dialog(), None, 'export',
          tip=tr('Réglages (options, thème, raccourcis, ruban…), outils, modèles et thèmes dans un fichier, '
                 'pour un autre poste ou une sauvegarde'))
        a('settings_import', tr('Importer des paramètres…'), lambda: self.import_params_dialog(), None, 'import',
          tip=tr('Reprendre les paramètres exportés d\'un autre poste (ce qui est remplacé est d\'abord '
                 'sauvegardé)'))
        a('quit', tr('Quitter'), self.close, None, 'quit', tip=tr('Fermer VectorDrive'))
        a('batch', tr('Traitement par lots…'), lambda: self.batch_dialog(), None, 'export',
          tip=tr('Convertir d\'un coup des dessins ou des dossiers entiers (VND en DXF, PDF, SVG…), BAT au choix'))
        a('knife', tr('Couteau'), lambda _=False: self.knife_command(), None, 'clip',
          tip=tr('La forme sélectionnée en premier (trait ou forme) devient le pointeur : chaque clic coupe le long '
                 'de son tracé ce qu\'il traverse ; clic droit : quitter. Maj : couper d\'un coup les formes '
                 'sélectionnées par le trait sélectionné en dernier'))
        a('point_xy', tr('Point par coordonnées…'), lambda: self.point_by_coordinates(), None, 'marker',
          tip=tr('Donner le point suivant de l\'outil de dessin par ses coordonnées (absolues ou relatives)'))
        a('move_by', tr('Déplacer…'), self.move_by_dialog, None, 'select',
          tip=tr('Déplacer la sélection d\'une distance donnée, ou en poser une copie'))
        a('ribbon_editor', tr('Personnaliser le ruban'), lambda: self.ribbon_editor(), None, 'ribbon',
          tip=tr('Onglets à soi, nommés et placés où l\'on veut : vos commandes en groupes, au libellé choisi ; '
                 'onglets affichés. Clic droit sur une commande du ruban : l\'ajouter à un onglet à soi'))
        a('remove_aligned', tr('Points alignés'), self.remove_aligned_points, None, 'dedupe',
          tip=tr('Supprimer les points alignés : droites consécutives fusionnées (DXF, contours vectorisés)'))
        a('convert_curves', tr('Convertir des courbes'), lambda _=False: self.convert_curves(), None, 'ellipse',
          tip=tr('Remplacer chaque contour sélectionné par le cercle, l\'ellipse ou le rectangle le plus proche ; Maj : '
                 'l\'original reste'))
        a('to_circles', tr('En cercles'), self.convert_to_circles, None, 'ellipse',
          tip=tr('Contours fermés presque ronds (polygones d\'un DXF…) remplacés par des cercles exacts'))
        a('arrow', tr('Flèche'), lambda _=False: self.new_arrow(), None, 'direction',
          tip=tr('Flèche en quatre clics : la base de la queue, la pointe, la taille de la pointe, l\'épaisseur de la queue ; '
                 'F2 ou Ctrl+clic : ses dimensions en chiffres'))
        a('form_slot', tr('Oblong'), lambda _=False: self.create_form('slot'), None, 'ellipse',
          tip=tr('Oblong (boutonnière) : longueur hors tout, largeur, angle — éditable ensuite'))
        a('form_ring', tr('Anneau'), lambda _=False: self.create_form('ring'), None, 'ellipse',
          tip=tr('Anneau : rayons extérieur et intérieur — éditable ensuite'))
        a('form_gear', tr('Engrenage'), lambda _=False: self.create_form('gear'), None, 'star',
          tip=tr('Engrenage à denture en développante : module, nombre de dents, angle de pression, alésage — '
                 'éditable ensuite'))
        a('form_sector', tr('Secteur'), lambda _=False: self.create_form('sector'), None, 'ellipse',
          tip=tr('Secteur de couronne ou part de disque : rayons, angle de départ, ouverture — éditable ensuite'))
        a('graduation', tr('Règle graduée'), self.new_graduation, None, 'dial',
          tip=tr('Règle graduée numérotée, avec vernier au choix'))
        a('spell_check', tr('Orthographe…'), lambda _=False: self.spell_check(), None, 'spell_check',
          tip=tr('Relit les textes de la sélection, sinon tous ceux qui se voient et ne sont pas verrouillés, avec le '
                 'correcteur de Windows'))
        a('find_replace', tr('Rechercher / remplacer'), self.find_replace_dialog, None, 'find_replace',
          tip=tr('Rechercher et remplacer dans les textes (sélection, sinon ceux qui se voient et ne sont pas '
                 'verrouillés)'))
        for k, label, tip in (('upper', tr('MAJUSCULES'), tr('Textes en majuscules')),
                              ('lower', tr('minuscules'), tr('Textes en minuscules')),
                              ('words', tr('Majuscule Aux Mots'), tr('Première lettre de chaque mot en majuscule'))):
            a(f'case_{k}', label, lambda _=False, kk=k: self.change_text_case(kk), None, f'case_{k}', tip=tip)
        a('text_compress_line', tr('Compression ligne'), lambda _=False: self.textbar.set_max_length(None, 'line'),
          None, 'text_compress_line', checkable=True,
          tip=tr('Longueur maximale : chaque ligne trop longue est resserrée seule'))
        a('text_compress_para', tr('Compression paragraphe'),
          lambda _=False: self.textbar.set_max_length(None, 'paragraph'), None, 'text_compress_para', checkable=True,
          tip=tr('Longueur maximale : toutes les lignes resserrées du même facteur, celui de la plus longue'))
        a('text_compress_global', tr('Compression globale'), lambda _=False: self.compress_global(), None,
          'text_compress_global',
          tip=tr('Toutes les lignes resserrées du même facteur, pour tenir dans un pourcentage de la longueur de la plus '
                 'longue'))
        tcomp = QActionGroup(self)
        tcomp.setExclusive(True)
        for k in ('text_compress_line', 'text_compress_para'):
            tcomp.addAction(self.A[k])
        a('text_styles', tr('Préréglages de texte…'), lambda _=False: self.text_presets_dialog(), None, 'text_styles',
          tip=tr('Gestionnaire des préréglages de texte : créer, modifier chaque réglage, renommer, dupliquer, '
                 'supprimer, importer, exporter'))
        a('text_preset_save', tr('Enregistrer le préréglage…'), lambda _=False: self.save_text_preset(), None,
          'text_preset_save',
          tip=tr('La mise en forme du texte sélectionné (sans sélection : celle des nouveaux textes) enregistrée '
                 'sous un nom'))
        a('text_copy_format', tr('Reproduire la mise en forme'), lambda _=False: self.copy_text_format(), None,
          'text_copy_format', tip=tr('La mise en forme du premier texte sélectionné va aux autres (un seul : aux textes cliqués '
                         'ensuite)'))
        a('text_spring', tr('Ressort'), lambda _=False: self.insert_spring(), None, 'text_spring',
          tip=tr('Ressort (touche Tab pendant la frappe) : l\'espace libre de la ligne — jusqu\'à la largeur imposée, '
                 'sinon la plus longue ligne — est partagé entre ses ressorts, pour aligner, centrer, répartir'))
        a('text_back', tr('Retour'), lambda _=False: self.leave_text_mode(), None, 'undo',
          tip=tr('Fin du texte : l\'outil Sélection, et l\'onglet d\'avant'))
        a('text_merge', tr('Réunir les textes'), lambda _=False: self.merge_texts(), None, 'text_merge',
          tip=tr('Réunir les textes choisis en un seul texte de plusieurs lignes, de haut en bas (textes d\'une '
                 'ligne d\'un plan importé) : police, hauteur et interligne gardés'))
        a('typographic', tr('Ponctuation typographique'), lambda _=False: self.text_typographic(), None, 'text',
          tip=tr('Textes choisis (sinon tous ceux qui se voient) : guillemets « », apostrophe ’, points de suspension '
                 '…, espaces '
                 'insécables avant ; : ! ?'))
        a('case_small', tr('Petites majuscules'), lambda _=False: self.toggle_text_style('small_caps'), None,
          'case_small',
          tip=tr('Minuscules en capitales réduites (ou retour aux minuscules), le texte restant modifiable'))
        a('text_on_baseline', tr('Sur la ligne de base'), lambda _=False: self.set_text_baseline('on'), None,
          'text_on_baseline',
          tip=tr('Texte posé sur sa ligne de base (comme d\'habitude)'))
        a('text_under_baseline', tr('Sous la ligne de base'), lambda _=False: self.set_text_baseline('under'), None,
          'text_under_baseline', tip=tr('Texte sous sa ligne de base : le haut des capitales vient sur la ligne'))
        a('grid', tr('Grille'), self._toggle_grid, 'Ctrl+G', 'grid', checkable=True)
        a('direction', tr('Sens'), self._toggle_direction, 'Ctrl+7', 'direction', checkable=True,
          tip=tr('Sens des contours : fermés en vert (horaire) ou en bleu (anti-horaire), ouverts en noir (blanc '
                 'en thème sombre) ; rang de chaque objet (« Numéros des contours » le cache). Les flèches de '
                 'sens : F10 › Affichage'))
        a('direction_numbers', tr('Numéros des contours'), self._toggle_direction_numbers, None, 'direction_numbers',
          checkable=True, tip=tr('Avec Sens (Ctrl+7) : le rang de chaque objet écrit à son départ ; décoché : les '
                                 'couleurs de sens seules'))
        a('tool_colors', tr('Couleurs'), self._toggle_tool_colors, 'Ctrl+8', 'select_same_tool', checkable=True,
          tip=tr('Traits et remplissages à leur couleur : celle donnée à l\'objet (Édition › Couleur…), sinon celle '
                 'de son outil (table des outils) ; décoché : tous à l\'encre'))
        a('fill', tr('Remplissage'), self._toggle_fill, 'Ctrl+9', 'fill', checkable=True,
          tip=tr('Contours fermés remplis de la couleur de leur outil. Clic droit : densité (les teintes s’ajoutent) '
                 'ou pair-impair (un contour groupé dans un autre y fait un trou, teinte unie)'))
        for digit in ReferenceGrid.KEYS:                 # Ctrl + pavé numérique : le point de référence (F2)
            name = next(lb for p, lb in ReferenceGrid.POINTS if p == ReferenceGrid.point_of_key(digit))
            a(f'reference_{digit}', tr('Référence : {0}').format(tr(name)),
              lambda _=False, d=digit: self.dims.set_reference_key(d), f'Ctrl+Num+{digit}', None,
              tip=tr('Point de référence des dimensions (F2) : X et Y le donnent, largeur, hauteur, rotation et '
                     'échelle se font autour de lui'))
        a('engrave_preview', tr('Aperçu gravure'), self._toggle_engrave_preview, None, 'engrave_preview',
          checkable=True, tip=tr('Traits à la largeur réelle de leur outil (table des outils) : '
                                 'repère les détails trop fins pour la fraise ou le laser'))
        a('select_same_tool', tr('Même outil'), lambda: self.select_similar('tool'), None, 'select_same_tool',
          tip=tr('Sélectionner tous les objets du même outil que la sélection'))
        a('select_same_shape', tr('Même forme'), lambda: self.select_similar('shape'), None, 'select_same_shape',
          tip=tr('Sélectionner tous les objets de même nature et de même taille que la sélection'))
        a('match_props', tr('Reproduire les propriétés'), lambda _=False: self.match_properties(), None, 'match_props',
          tip=tr('Les propriétés du premier objet sélectionné vont aux autres (un seul : aux objets cliqués '
                 'ensuite) : outil, remplissage, calque, mise en forme des textes (choix dans F10 › Dessin)'))
        a('fill_toggle', tr('Remplir / vider'), lambda _=False: self.toggle_fill(), None, 'fill_toggle',
          tip=tr('Remplit les contours fermés de la sélection, ou les vide s\'ils le sont déjà (groupes compris). '
                 'Un import rempli se vide ainsi, et inversement'))
        a('contour_color', tr('Couleur…'), lambda _=False: self.set_selection_color(), None, 'themes',
          tip=tr('Donne une couleur aux objets sélectionnés : leur trait, et leur remplissage s\'ils sont remplis. '
                 'Elle ne dépend pas de l\'outil ; Ctrl+8 montre ou cache les couleurs'))
        a('contour_color_tool', tr('Couleur de l\'outil'), lambda _=False: self.set_selection_color(None, ask=False),
          None, 'select_same_tool',
          tip=tr('Retire la couleur donnée aux objets sélectionnés : ils reprennent celle de leur outil'))
        a('colour_blind', tr('Couleurs pour daltoniens'), self.set_colour_blind, None, 'themes', checkable=True,
          tip=tr('Parcours FAO et repères d\'intersection dans des couleurs qui se distinguent sans le rouge et le '
                 'vert (palette d\'Okabe et Ito)'))
        a('work_time', tr('Compteur'), self._toggle_work_time, None, 'clock', checkable=True,
          tip=tr('Temps passé sur le document (gardé dans le fichier) dans la barre d\'état — pour un devis ; '
                 'ne compte que pendant le travail (rien après 5 minutes sans action)'))
        a('show_starts', tr('Points de départ'), lambda on: self._toggle_points('starts', on), None, 'direction',
          checkable=True, tip=tr('Le point de départ de chaque contour affiché (carré plein)'))
        a('show_nodes', tr('Points de contrôle'), lambda on: self._toggle_points('nodes', on), None, 'node_smooth',
          checkable=True, tip=tr('Les points de tous les contours affichés : carré pour un angle, rond pour un '
                                 'point lisse'))
        a('full_screen', tr('Plein écran'), lambda _on=False: self.cycle_full_screen(), ['F12', 'Shift+F11'],
          'zoom_fit', checkable=True, tip=tr('VectorDrive sur tout l\'écran, sans barre de titre ; F12 une 2e fois : la '
                                             'barre des tâches de Windows reste visible et utilisable ; une 3e fois : '
                                             'la fenêtre ; retenu au lancement suivant'))
        a('full_screen_taskbar', tr('Garder la barre des tâches'), lambda on=False: self.set_keep_taskbar(bool(on)),
          None, 'zoom_fit', checkable=True,
          tip=tr('Plein écran : la barre des tâches de Windows reste visible et utilisable (VectorDrive sans cadre sur '
                 'le reste de l\'écran)'))
        self._check_quietly('full_screen_taskbar', self.keeps_taskbar())
        a('rulers', tr('Règles'), self._toggle_rulers, 'Ctrl+Shift+R', 'rulers', checkable=True,
          tip=tr('Règles graduées ; glisser depuis une règle pose un guide'))
        a('origin_visible', tr('Origine'), self._toggle_origin, None, 'origin', checkable=True,
          tip=tr('Repère de l\'origine du dessin (X, Y) ; glisser depuis le coin des règles pour la déplacer'))
        a('origin_set', tr('Placer l\'origine…'), lambda _=False: self.origin_dialog(), None, 'origin',
          tip=tr('Origine des coordonnées (règles, position F2, barre d\'état) : coin ou centre de la plaque, '
                 'centre de la sélection, valeurs saisies'))
        a('guides_dialog', tr('Repères…'), lambda _=False: self.guides_dialog(), None, 'clear_guides',
          tip=tr('La liste des repères du dessin, à modifier ; des repères répartis sur la plaque'))
        a('object_to_guides', tr('Objet en repères'), lambda _=False: self.object_to_guides(), None, 'clear_guides',
          tip=tr('Chaque côté droit des objets sélectionnés devient un repère ; pour une courbe, les côtés de sa boîte'))
        a('clear_guides', tr('Effacer les guides'), self.clear_guides, None, 'clear_guides',
          tip=tr('Supprimer tous les guides (un guide seul : le ramener sur une règle)'))
        a('theme_dark', tr('Mode sombre'), self.set_dark, None, 'theme_dark', checkable=True,
          tip=tr('Passer du thème clair préféré au thème sombre préféré (F10 > Apparence)'))
        a('themes', tr('Thème'), lambda: self._popup_theme_menu(), None, 'themes',
          tip=tr('30 thèmes (5 clairs, 25 sombres, dont TypeEdit), les vôtres et ceux des plugins'))
        self.theme_menu = QMenu(self)
        self.theme_menu.aboutToShow.connect(lambda: self._fill_theme_menu(self.theme_menu))
        self.A['themes'].setMenu(self.theme_menu)
        a('theme_editor', tr('Personnaliser'), lambda: self.theme_editor(), None, 'themes',
          tip=tr('Personnaliser l\'interface : thèmes sur aperçu, couleurs de l\'interface et du plan de '
                 'travail, import et export'))
        a('ribbon_collapse', tr('Réduire le ruban'), self._set_ribbon_collapsed, 'Ctrl+F1', 'ribbon', checkable=True,
          tip=tr('Ruban réduit aux onglets ; seul le petit bouton ˄ / ˅ au bout de la rangée des onglets (ou '
                 'Ctrl+F1) le plie et le déplie'))
        self.A['tool_colors'].setChecked(True)
        # vues de TypeEdit : Ctrl+1 à Ctrl+6 (Ctrl+7 sens, Ctrl+8 couleur des traits, Ctrl+9 remplissage)
        a('view_2d', tr('2D'), lambda: self.set_view_mode('2d'), 'Ctrl+1', 'view_2d',
          tip=tr('Plan de travail en 2D (plan XY) : dessiner et modifier'))
        a('view_3d', tr('3D'), lambda: self.set_view_mode('3d'), 'Ctrl+6', 'view_3d',
          tip=tr('Plan de travail en 3D dynamique : la pièce usinée (relief du dessin ou parcours FAO '
                 'simulés), à faire tourner à la souris'))
        a('view_toggle', tr('2D / 3D'), lambda _=False: self.toggle_view_mode(), None, 'view_3d',
          tip=tr('Va-et-vient entre le plan de travail en 2D et la pièce en 3D'))
        self.A['view_toggle'].setProperty('vd_switch', True)     # les deux écrits (ribbon.ViewSwitch)
        self.A['view_toggle'].setProperty('vd_mode', '2d')
        a('ui_mode', tr('Simple / Expert'), lambda _=False: self.toggle_ui_mode(), None, 'ribbon',
          tip=tr('Mode simple : l\'essentiel du ruban ; mode expert : toutes les commandes. Un clic droit sur un bouton '
                 'du ruban le passe d\'un mode à l\'autre'))
        self.A['ui_mode'].setProperty('vd_switch', True)         # même va-et-vient que le 2D / 3D, à côté de lui
        self.A['ui_mode'].setProperty('vd_sides', [['simple', tr('Simple')], ['expert', tr('Expert')]])
        self.A['ui_mode'].setProperty('vd_mode', 'expert')
        for key, side, glyph, label in (('col_left', 'gauche', '◧', tr('Colonne de gauche')),
                                        ('col_right', 'droite', '◨', tr('Colonne de droite'))):
            a(key, label, lambda on=False, s=side: self._column(s, on), None, None, checkable=True,
              tip=tr('Montrer ou cacher les panneaux de cette colonne ; un clic droit sur ce bouton liste tout ce '
                     'qu\'elle peut accueillir, un œil par panneau'))
            self.A[key].setIconText(glyph)
        a('anim_3d', tr('Animation'), lambda _=False: self.animate_parts(), None, 'dial',
          tip=tr('Les corps de la pièce 3D en mouvement ; liaisons, course, sens et collisions dans sa fenêtre'))
        a('view_yz', tr('Vue YZ'), lambda: self.set_3d_view('yz'), 'Ctrl+2', 'view_yz',
          tip=tr('Pièce en 3D vue de côté (plan YZ), sans perspective inclinée'))
        a('view_zx', tr('Vue ZX'), lambda: self.set_3d_view('zx'), 'Ctrl+3', 'view_zx',
          tip=tr('Pièce en 3D vue de face (plan ZX), sans perspective inclinée'))
        a('place_model3d', tr('Placer la pièce 3D'), lambda: self.place_model3d(), None, 'view_3d',
          tip=tr('Pièce STEP, STL ou 3D XML : face tournée vers l\'outil, rotation, position sur la plaque — '
                 'pour la vue de dessus, la vue 3D et l\'usinage 3D'))
        a('view_engraver', tr('Vue graveur'), lambda: self.set_3d_view('graveur'), 'Ctrl+4', 'view_3d',
          tip=tr('Pièce en 3D vue de devant et d\'en haut, comme depuis la machine'))
        a('view_iso', tr('Vue isométrique'), lambda: self.set_3d_view('iso'), 'Ctrl+5', 'view_3d',
          tip=tr('Pièce en 3D en vue isométrique'))
        mode = QActionGroup(self)
        mode.setExclusive(True)
        for k in ('view_2d', 'view_3d'):
            self.A[k].setCheckable(True)
            mode.addAction(self.A[k])
        self.A['view_2d'].setChecked(True)
        a('layer_tabs', tr('Calques en onglets'), self._toggle_layer_tabs, None, 'layer_tabs', checkable=True,
          tip=tr('Un onglet par calque au-dessus du plan de travail : choisir un calque le montre seul'))
        a('layer_next', tr('Onglet de calque suivant'), lambda: self._cycle_layer_tab(1), 'Ctrl+Tab')
        # FAO
        a('cam_panel', tr('Panneau FAO'), self._toggle_cam_panel, None, 'cam', checkable=True,
          tip=tr('Outils d\'usinage, opérations, parcours, post-traitement'))
        a('cam_compute', tr('Calculer les parcours'), lambda: self._cam('compute'), None, 'cam_compute',
          tip=tr('Calculer les parcours des opérations actives'))
        a('cam_post', tr('Post-traiter…'), lambda: self._cam('post_process'), None, 'cam_post',
          tip=tr('Écrire le programme machine (à simuler avant usinage)'))
        a('cam_panels', tr('Parcellisation…'), lambda: self._cam('post_panels'), None, 'grid',
          tip=tr('Travail plus grand que la plaque ou que la table : le découper en panneaux, un programme par panneau'))
        a('cam_typeedit', tr('Parcours TypeEdit…'), lambda: self._cam('import_typeedit'), None, 'cam_import',
          tip=tr('Afficher les parcours TypeEdit (.000, .001…) d\'un VND'))
        a('cam_clear', tr('Effacer les parcours'), lambda: self._cam('clear'), None, 'clear_guides')
        a('cam_program', tr('Programme machine'), lambda: self.show_program(), None, 'cam_post',
          tip=tr('Le programme machine dans sa fenêtre : coloré, en direct ou à la demande, à côté du dessin ou à sa '
                 'place'))
        a('layer_prev', tr('Onglet de calque précédent'), lambda: self._cycle_layer_tab(-1), 'Ctrl+Shift+Tab')
        a('reopen_tab', tr('Rouvrir le dernier onglet fermé'), lambda _=False: self.reopen_tab(), 'Ctrl+Shift+T', 'open')
        a('refresh', tr('Actualiser'), lambda: self.canvas.invalidate(), ['Ctrl+W', 'Ctrl+R'], 'zoom_fit')
        # CAD
        self.tool_group = QActionGroup(self)
        for key, text, ic in (('select', tr('Sélection'), 'select'), ('rect', tr('Rectangle'), 'rect'),
                              ('circle', tr('Cercle'), 'circle_center'),
                              ('ellipse', tr('Ellipse'), 'ellipse'), ('line', tr('Trait'), 'line'),
                              ('polyline', tr('Polyligne'), 'polyline'), ('polycurve', tr('Polycourbe'), 'polyline'),
                              ('bezier', tr('Bézier'), 'bezier'),
                              ('polygon', tr('Polygone'), 'polygon'), ('star', tr('Étoile'), 'star'),
                              ('polygon_edge', tr('Polygone par côté'), 'polygon_edge'),
                              ('ellipse_axis', tr('Ellipse par axe'), 'ellipse_axis'),
                              ('rect3', tr('Rectangle 3 points'), 'rect3'),
                              ('spiral', tr('Spirale'), 'spiral'), ('marker', tr('Marqueur'), 'marker'),
                              ('arc', tr('Arc 3 points'), 'arc'), ('circle3', tr('Cercle 3 points'), 'ellipse'),
                              ('arc_center', tr('Arc centre, départ, fin'), 'arc_center'),
                              ('circle2', tr('Cercle 2 points'), 'circle2'),
                              ('tan_circle', tr('Cercle tangent'), 'tan_circle'),
                              ('xline', tr('Ligne de construction'), 'xline'),
                              ('center_line', tr('Ligne d\'axe'), 'center_line'),
                              ('text', tr('Texte'), 'text'),
                              ('dim', tr('Cote'), 'measure'), ('measure', tr('Mesurer'), 'ruler'),
                              ('dim_arc', tr('Cote de longueur d\'arc'), 'dim_arc'),
                              ('dim_jogged', tr('Cote radiale à ressaut'), 'dim_jogged'),
                              ('measure_rect', tr('Distance rectangle (X, Y, XY)'), 'ruler'),
                              ('measure_radius', tr('Mesurer un rayon'), 'measure_radius'),
                              ('measure_angle', tr('Mesurer un angle'), 'measure_angle'),
                              ('node', tr('Mode Point'), 'node'), ('trim', tr('Tronquer'), 'trim'),
                              ('extend', tr('Prolonger'), 'extend'), ('zoom', tr('Zoom fenêtre'), 'zoom_in'),
                              ('axis_v', tr('Axe vertical'), 'axis_v'), ('axis_h', tr('Axe horizontal'), 'axis_h'),
                              ('contour_move', tr('Déplacer un contour'), 'contour_move'),
                              ('contour_erase', tr('Effacer un contour'), 'remove_contours'),
                              ('cut_portion', tr('Couper-supprimer'), 'cut'),
                              ('portion_segment', tr('Transformer en segment'), 'node_segment'),
                              ('portion_arc', tr('Transformer en arc'), 'arc'),
                              ('portion_curve', tr('Transformer en courbe'), 'node_curve'),
                              ('portion_angle', tr('Transformer en angle'), 'node_angle'),
                              ('lasso', tr('Lasso'), 'lasso'), ('sculpt', tr('SculptArt'), 'blend'),
                              ('align_points', tr('Aligner par points'), 'axis_h'),
                              ('stretch', tr('Étirer'), 'envelope'),
                              ('boundary', tr('Contour de zone'), 'fill'),
                              ('shape_builder', tr('Concepteur de formes'), 'combine'),
                              ('scale_ref', tr('Échelle par référence'), 'duplicate_scaled'),
                              ('fillet2', tr('Raccord entre deux traits'), 'fillet'),
                              ('chamfer2', tr('Chanfrein entre deux traits'), 'chamfer'),
                              ('corners', tr('Coins réglables'), 'fillet'),
                              ('liquify', tr('Liquéfier'), 'blend'),
                              ('letters', tr('Lettres à la souris'), 'text_letters'),
                              ('width', tr('Outil largeur'), 'stroke'),
                              ('rotate_ref', tr('Rotation par référence'), 'rotate'),
                              ('relief_probe', tr('Sonde de relief'), 'ruler'),
                              ('shaper', tr('Crayon (formes reconnues)'), 'bezier'),
                              ('eraser', tr('Gomme'), 'delete'),
                              ('punchout', tr('Emporte-pièce'), 'punch'),
                              ('smooth', tr('Lissage C∞'), 'approximate'),
                              ('blob', tr('Pinceau à aplat'), 'fill'),
                              ('color_brush', tr('Pinceau de couleur'), 'color_brush'),
                              ('spline', tr('Courbe par points'), 'bezier'),
                              ('sym_ox', tr('Courbe symétrique (axe OX)'), 'sym_ox'),
                              ('sym_oy', tr('Courbe symétrique (axe OY)'), 'sym_oy'),
                              ('sym_both', tr('Courbe cyclique'), 'sym_both'),
                              ('sym_origin', tr('Courbe symétrique (origine)'), 'sym_origin'),
                              ('dline', tr('Ligne double'), 'polyline'),
                              ('breakline', tr('Ligne de coupure'), 'polyline'),
                              ('tabs', tr('Pontets à la main'), 'cut_pattern'),
                              ('leads', tr('Entrée et sortie d\'un contour'), 'bend_path'),
                              ('knife_line', tr('Couper un contour'), 'clip'),
                              ('extend_arc', tr('Étendre en arc'), 'arc'),
                              ('dup_free', tr('Duplication libre'), 'duplicate'),
                              ('start_point', tr('Point de départ à la souris'), 'direction')):
            act = a(f'tool_{key}', text, lambda checked, k=key: checked and self.set_tool(k),
                    {'measure_rect': 'Shift+D', 'eraser': 'Shift+G'}.get(key), ic, checkable=True)
            self.tool_group.addAction(act)
        for key, tip in (('axis_v', tr('Redresser : faire tourner la sélection autour d\'un point (1er clic) pour '
                                       'qu\'un autre point (2e clic) soit à sa verticale ; F3 : accrochage aux points')),
                         ('axis_h', tr('Redresser : faire tourner la sélection autour d\'un point (1er clic) pour '
                                       'qu\'un autre point (2e clic) soit à son horizontale ; F3 : accrochage aux points'))):
            self.A[f'tool_{key}'].setToolTip(tip)
            self.A[f'tool_{key}'].setStatusTip(tip)
        tip = tr('Distance rectangle (TypeEdit) : clic au départ, clic à l\'arrivée — le rectangle des deux points, '
                 'ses côtés X et Y et la diagonale XY (accrochage F3 conseillé)')
        self.A['tool_measure_rect'].setToolTip(tip)
        self.A['tool_measure_rect'].setStatusTip(tip)
        tip = tr('Cote de longueur d\'arc : clic sur un arc (ses morceaux réunis), clic pour placer l\'arc de cote — '
                 'longueur développée, symbole d\'arc au-dessus du nombre ; Tab : autre type de cote')
        self.A['tool_dim_arc'].setToolTip(tip)
        self.A['tool_dim_arc'].setStatusTip(tip)
        tip = tr('Cote radiale à ressaut : clic sur un cercle ou un arc, clic pour placer le texte, clic pour le départ '
                 'de la ligne (centre hors de la feuille : grand rayon) — la ligne rejoint le rayon par un ressaut')
        self.A['tool_dim_jogged'].setToolTip(tip)
        self.A['tool_dim_jogged'].setStatusTip(tip)
        for key, tip in (('measure_radius', tr('Mesurer un rayon : clic sur un cercle, un arc ou une courbe — rayon et '
                                               'diamètre, angle et longueur d\'un arc, rayon de courbure d\'une '
                                               'courbe au point cliqué')),
                         ('measure_angle', tr('Mesurer un angle : clic sur deux traits droits, du côté de l\'angle '
                                              'voulu ; ailleurs, trois clics — le sommet puis un point de chaque '
                                              'côté (F3 : accrochage aux points)'))):
            self.A[f'tool_{key}'].setToolTip(tip)
            self.A[f'tool_{key}'].setStatusTip(tip)
        for key, tip in (('contour_erase', tr('Un clic sur un contour le retire, sans décombiner l\'objet ; Maj : l\'original '
                                              'reste')),
                         ('cut_portion', tr('Deux clics sur un contour : la portion entre eux est retirée. Fermé : de l\'un '
                                            'à l\'autre dans le sens horaire, Tab : l\'autre portion')),
                         ('portion_segment', tr('Deux clics sur un contour : la portion entre eux devient une droite ; '
                                                'Tab : l\'autre portion')),
                         ('portion_arc', tr('Deux clics sur un contour, puis régler l\'arc à la souris et cliquer ; Tab : '
                                            'l\'autre portion')),
                         ('portion_curve', tr('Deux clics sur un contour, puis régler la courbe à la souris et cliquer ; '
                                              'Tab : l\'autre portion')),
                         ('portion_angle', tr('Deux clics sur un contour, puis placer le sommet de l\'angle et cliquer ; '
                                              'Tab : l\'autre portion'))):
            self.A[f'tool_{key}'].setToolTip(tip)
            self.A[f'tool_{key}'].setStatusTip(tip)
        tip = tr('Sélection : un clic sur un objet, ou un rectangle tiré depuis le vide, dans n’importe quel sens. '
                 'Bouton tenu, E : objets touchés ou entièrement inclus ; Maj au départ : cadres englobants touchés ; '
                 'Ctrl : ajouter')
        self.A['tool_select'].setToolTip(tip)
        self.A['tool_select'].setStatusTip(tip)
        tip = tr('Sélection au lasso : clics = lasso polygonal, glisser = à main levée ; double-clic ou Entrée '
                 'pour prendre les objets touchés (opérateur et filtre de sélection compris)')
        self.A['tool_lasso'].setToolTip(tip)
        self.A['tool_lasso'].setStatusTip(tip)
        tip = tr('SculptArt : peindre sur un relief (ajouter, creuser, lisser, aplanir, bruit) ; réglages du '
                 'pinceau : 3D > SculptArt > Pinceau')
        self.A['tool_sculpt'].setToolTip(tip)
        self.A['tool_sculpt'].setStatusTip(tip)
        tip = tr('Aligner par points : 1er point source, sa destination, 2e point source, sa destination '
                 '(Maj au dernier clic : à l\'échelle ; Entrée après deux clics : déplacement seul)')
        self.A['tool_align_points'].setToolTip(tip)
        self.A['tool_align_points'].setStatusTip(tip)
        tip = tr('Étirer : deux coins d\'une fenêtre de capture, puis un point de base et sa destination ; '
                 'les nœuds dans la fenêtre bougent, les segments vers les autres s\'étirent '
                 '(formes de la sélection, sinon toutes)')
        self.A['tool_stretch'].setToolTip(tip)
        self.A['tool_stretch'].setStatusTip(tip)
        tip = tr('Une poignée dans chaque angle des formes choisies : la tirer arrondit. Clic : choisir un coin ; Alt+clic : arrondi, inversé, chanfrein ; double-clic : le rayon au clavier ; Suppr : coin vif')
        self.A['tool_corners'].setToolTip(tip)
        self.A['tool_corners'].setStatusTip(tip)
        tip = tr('Un pinceau qui déforme les formes choisies, sinon toutes celles qu’il rencontre. Crochets : la taille du pinceau')
        self.A['tool_liquify'].setToolTip(tip)
        self.A['tool_liquify'].setStatusTip(tip)
        tip = tr('Clic : choisir une lettre du texte, glisser : la décaler. Flèches : décaler ; Alt+flèches : crénage ; '
                 '+ et − : taille ; Page préc. et suiv. : rotation ; Suppr : remettre à la normale ; double-clic : la fenêtre Lettres')
        self.A['tool_letters'].setToolTip(tip)
        self.A['tool_letters'].setStatusTip(tip)
        tip = tr('Sur un trait : clic, un point de largeur ; glisser, sa largeur (Alt : un seul côté ; Ctrl : le déplacer le '
                 'long du trait) ; Suppr : le retirer ; Entrée ou double-clic : valider, le trait devient une bande pleine')
        self.A['tool_width'].setToolTip(tip)
        self.A['tool_width'].setStatusTip(tip)
        tip = tr('Contour de zone : cliquer dans une zone fermée par des traits (ouverts ou fermés, qui se '
                 'croisent) crée sa forme, îlots en trous (Maj : sans les îlots) ; clic droit sur le bouton : '
                 'écart toléré entre les traits')
        self.A['tool_boundary'].setToolTip(tip)
        self.A['tool_boundary'].setStatusTip(tip)
        tip = tr('Concepteur de formes : choisir des formes qui se recouvrent, puis glisser à travers leurs '
                 'pièces pour les réunir (clic : une pièce à part ; Alt : supprimer les pièces touchées)')
        self.A['tool_shape_builder'].setToolTip(tip)
        self.A['tool_shape_builder'].setStatusTip(tip)
        tip = tr('Échelle par référence : point de base, fin de la longueur de référence, puis la nouvelle '
                 'longueur (3e clic depuis le point de base, ou Entrée pour la saisir)')
        self.A['tool_scale_ref'].setToolTip(tip)
        self.A['tool_scale_ref'].setStatusTip(tip)
        tip = tr('Rotation par référence : centre, direction de référence (un bord de l\'objet), puis la '
                 'direction voulue (3e clic, ou Entrée pour saisir l\'angle)')
        self.A['tool_rotate_ref'].setToolTip(tip)
        self.A['tool_rotate_ref'].setStatusTip(tip)
        tip = tr('Sonde de relief : clic = cote Z du relief en ce point ; second clic = profil (cotes mini et '
                 'maxi, pente la plus forte)')
        self.A['tool_relief_probe'].setToolTip(tip)
        self.A['tool_relief_probe'].setStatusTip(tip)
        tip = tr('Crayon : dessiner à main levée — le tracé devient le trait, le rectangle, l\'ellipse ou le '
                 'triangle esquissé, sinon une courbe lissée (Maj au lâcher : courbe lissée seulement)')
        self.A['tool_shaper'].setToolTip(tip)
        self.A['tool_shaper'].setStatusTip(tip)
        tip = tr('Gomme : glisser efface ce qu\'elle couvre (formes de la sélection, sinon toutes) ; '
                 'Alt+glisser : un rectangle ; [ et ] : plus petite, plus grande ; clic droit sur le bouton : '
                 'diamètre, forme, précision, cible')
        self.A['tool_eraser'].setToolTip(tip)
        self.A['tool_eraser'].setStatusTip(tip)
        tip = tr('Emporte-pièce : un clic retire d\'un contour une longueur donnée (centrée sur le clic), ou ce que '
                 'couvre un rectangle ou un cercle ; Tab : la forme ; [ et ] : la taille (formes seulement : un '
                 'texte est à convertir en courbes d\'abord)')
        self.A['tool_punchout'].setToolTip(tip)
        self.A['tool_punchout'].setStatusTip(tip)
        tip = tr('Lissage C∞ : la forme sous la souris est montrée lissée ; un clic la remplace par sa courbe lisse, '
                 'sans coin et à courbure continue (toute la sélection si elle en fait partie) ; [ et ] : longueur de '
                 'lissage ; Tab : netteté ; clic droit sur le bouton : les réglages')
        self.A['tool_smooth'].setToolTip(tip)
        self.A['tool_smooth'].setStatusTip(tip)
        tip = tr('Point de départ à la souris (O) : un clic près d\'un contour — ouvert : son bout le plus proche '
                 'devient son départ (le sens est retourné s\'il le faut) ; fermé : son point le plus proche. '
                 'L\'usinage commence là ; clic droit : quitter')
        self.A['tool_start_point'].setToolTip(tip)
        self.A['tool_start_point'].setStatusTip(tip)
        tip = tr('Pinceau à aplat : glisser peint une surface pleine qui se fond avec les formes fermées de '
                 'l\'outil courant qu\'elle touche ; [ et ] : taille')
        self.A['tool_blob'].setToolTip(tip)
        self.A['tool_blob'].setStatusTip(tip)
        # le pinceau de couleur (demande du 26/11) : « Pinceau » sur son bouton du panneau Couleur
        tip = tr('Pinceau de couleur : chaque clic sur un contour lui donne la couleur courante du panneau Couleur '
                 '(Maj : tout son groupe) ; chaque clic s’annule à part ; clic droit ou Échap : quitter')
        self.A['tool_color_brush'].setToolTip(tip)
        self.A['tool_color_brush'].setStatusTip(tip)
        self.A['tool_color_brush'].setIconText(tr('Pinceau'))
        tip = tr('Courbe par points : chaque clic est un point de passage d\'une courbe lisse ; double-clic ou '
                 'Entrée pour finir, clic sur le premier point pour la fermer')
        self.A['tool_spline'].setToolTip(tip)
        self.A['tool_spline'].setStatusTip(tip)
        for k, tip in (('sym_ox', tr('Courbe d\'un seul tenant, symétrique par rapport à l\'axe horizontal du centre de la '
                                     'plaque ; fermée par défaut, F pour l\'ouvrir ; Ctrl ou Maj en déplaçant : un point '
                                     'en angle ou tangent')),
                       ('sym_oy', tr('Courbe d\'un seul tenant, symétrique par rapport à l\'axe vertical du centre de la '
                                     'plaque ; fermée par défaut, F pour l\'ouvrir ; Ctrl ou Maj en déplaçant : un point '
                                     'en angle ou tangent')),
                       ('sym_both', tr('Courbe d\'un seul tenant, centrée sur la plaque et symétrique par rapport aux deux '
                                       'axes ; fermée par défaut, F pour l\'ouvrir')),
                       ('sym_origin', tr('Courbe d\'un seul tenant, symétrique par rapport au centre de la plaque ; fermée '
                                         'par défaut, F pour l\'ouvrir'))):
            self.A[f'tool_{k}'].setToolTip(tip)
            self.A[f'tool_{k}'].setStatusTip(tip)
        tip = tr('Polycourbe : segments et arcs qui se suivent sans cassure. Tab : segments libres, arcs tangents, '
                 'segments tangents ; Retour arrière : retire le dernier ; Entrée pour finir, clic sur le premier point pour la fermer')
        self.A['tool_polycurve'].setToolTip(tip)
        self.A['tool_polycurve'].setStatusTip(tip)
        tip = tr('Ligne double : deux traits parallèles, clics comme pour une polyligne ; Ctrl+clic sur l\'outil : '
                 'type de coins, espacement de chaque côté de l\'axe, départ et fin de ligne')
        self.A['tool_dline'].setToolTip(tip)
        self.A['tool_dline'].setStatusTip(tip)
        tip = tr('Pontets à la main : un clic près du contour d\'une forme fermée pose un pontet (pris par le '
                 'détourage, largeur et hauteur de l\'opération) ; un clic sur un pontet l\'ôte')
        self.A['tool_tabs'].setToolTip(tip)
        self.A['tool_tabs'].setStatusTip(tip)
        tip = tr('Entrée et sortie d\'un contour : un clic près d\'un contour fermé y met le départ et demande son entrée et sa '
                 'sortie, à la place de celles de l\'opération (0 : sans) ; un clic sur un repère les change ou les retire')
        self.A['tool_leads'].setToolTip(tip)
        self.A['tool_leads'].setStatusTip(tip)
        tip = tr('Couper un contour : glisser un trait à travers des contours ouverts ou fermés (choisis, sinon tous ceux '
                 'qu\'il touche) ; ils sont coupés à chaque intersection, sans rien déplacer. Tab ou Maj : les contours '
                 'fermés sont refermés le long du trait ; Ctrl : à 45°')
        self.A['tool_knife_line'].setToolTip(tip)
        self.A['tool_knife_line'].setStatusTip(tip)
        tip = tr('Étendre en arc : un clic près du bout d\'un arc de cercle, puis un clic vers le point à atteindre, '
                 'le premier que le cercle rencontre ou un suivant')
        self.A['tool_extend_arc'].setToolTip(tip)
        self.A['tool_extend_arc'].setStatusTip(tip)
        tip = tr('Duplication libre : la sélection suit le pointeur ; chaque clic pose une copie (son centre au '
                 'point cliqué) ; Échap pour finir')
        self.A['tool_dup_free'].setToolTip(tip)
        self.A['tool_dup_free'].setStatusTip(tip)
        tip = tr('Cercle tangent : clic sur deux traits droits, cercles ou arcs, près des points de contact — '
                 'cercle du rayon demandé tangent aux deux ; rayon 0 : un 3e clic, cercle tangent aux trois')
        self.A['tool_tan_circle'].setToolTip(tip)
        self.A['tool_tan_circle'].setStatusTip(tip)
        for key, tip in (('arc', tr('Arc 3 points : départ, passage, arrivée ; Maj sur le troisième clic : départ, arrivée, '
                                    'puis la courbure ; F2 : les points en chiffres')),
                         ('arc_center', tr('Arc centre, départ, fin : un clic au centre, un au départ (il donne le '
                                           'rayon), un pour la fin ; sens trigonométrique, Ctrl : sens horaire ; '
                                           'F2 : en chiffres')),
                         ('circle2', tr('Cercle 2 points : deux clics, les bouts d\'un diamètre')),
                         ('polygon', tr('Polygone : glisser du centre vers un sommet (Ctrl : sommet en haut) ; Maj : deux '
                                        'points opposés ; Alt : vers le milieu d\'un côté (polygone circonscrit)')),
                         ('star', tr('Étoile : glisser du centre vers une pointe (Ctrl : pointe en haut) ; Maj : deux points '
                                     'opposés sur le cercle')),
                         ('rect', tr('Rectangle : glisser d\'un coin à l\'autre ; Ctrl : carré ; Maj : à partir du centre')),
                         ('circle', tr('Cercle : un clic au centre, glisser jusqu\'au rayon ; F2 : en chiffres ; '
                                       'clic droit : le diamètre proposé par F2')),
                         ('ellipse', tr('Ellipse : glisser d\'un coin à l\'autre de sa boîte ; Ctrl : cercle ; Maj : centrée '
                                        'sur le premier point')),
                         ('rect3', tr('Rectangle 3 points : deux clics pour un côté (il donne l\'inclinaison), '
                                      'un troisième pour l\'autre côté ; coins du rectangle par défaut')),
                         ('ellipse_axis', tr('Ellipse par axe : deux clics, les bouts d\'un axe (il donne '
                                             'l\'inclinaison), puis un clic à la distance voulue du centre pour '
                                             'l\'autre demi-axe')),
                         ('polygon_edge', tr('Polygone par côté : deux clics, les bouts d\'un côté ; le polygone '
                                             '(nombre de côtés du ruban) se pose à gauche du côté tracé, Ctrl : à '
                                             'droite'))):
            self.A[f'tool_{key}'].setToolTip(tip)
            self.A[f'tool_{key}'].setStatusTip(tip)
        tip = tr('Ligne de construction : un clic pour le point, un clic par ligne qui y passe (Maj : par 15°) — '
                 'guide oblique infini, accrochage dessus et aux croisements (F3) ; double-clic pour la régler, '
                 'ramenée sur une règle : supprimée')
        self.A['tool_xline'].setToolTip(tip)
        self.A['tool_xline'].setStatusTip(tip)
        tip = tr('Ligne d\'axe : clic sur deux traits droits — un trait sur leur axe, du milieu des débuts au milieu '
                 'des fins, qui déborde un peu ; continu ou en trait mixte (F10 › Dessin)')
        self.A['tool_center_line'].setToolTip(tip)
        self.A['tool_center_line'].setStatusTip(tip)
        tip = tr('Ligne de coupure : deux clics, le symbole de rupture (zigzag) au milieu du trait')
        self.A['tool_breakline'].setToolTip(tip)
        self.A['tool_breakline'].setStatusTip(tip)
        tip = tr('Raccord entre deux traits : cliquer le 1er trait puis le 2e, du côté à garder — prolongés ou '
                 'coupés et raccordés par un arc (rayon des congés ; Maj : coin vif)')
        self.A['tool_fillet2'].setToolTip(tip)
        self.A['tool_fillet2'].setStatusTip(tip)
        tip = tr('Chanfrein entre deux traits : cliquer le 1er trait puis le 2e, du côté à garder — prolongés ou '
                 'coupés et reliés par un chanfrein (taille des chanfreins ; Maj : coin vif)')
        self.A['tool_chamfer2'].setToolTip(tip)
        self.A['tool_chamfer2'].setStatusTip(tip)
        tip = tr('Glisser un contour d\'un objet sans le décombiner (Ctrl : à 45°)')
        self.A['tool_contour_move'].setToolTip(tip)
        self.A['tool_contour_move'].setStatusTip(tip)
        self.A['tool_select'].setShortcut(QKeySequence('Esc'))
        self.A['tool_select'].setChecked(True)
        # Mode Point en bascule (P, ou le bouton) : entrer, puis sortir vers la
        # sélection. Une action déjà cochée d'un groupe exclusif n'émet que
        # « triggered » : on y reconnaît le second appui.
        node = self.A['tool_node']
        node.toggled.connect(self._node_entered)
        node.triggered.connect(self._toggle_node_mode)
        a('mirror_h', tr('Miroir H'), lambda: self.mirror(True), None, 'mirror_h',
          tip=tr('Symétrie gauche-droite (axe vertical ; « miroir vertical » de TypeEdit, M) ; Maj : garder l\'original ; '
                 'Ctrl : l\'axe sur le côté droit'))
        a('mirror_v', tr('Miroir V'), lambda: self.mirror(False), None, 'mirror_v',
          tip=tr('Symétrie haut-bas (axe horizontal ; « miroir horizontal » de TypeEdit, Maj+M) ; Maj sur le bouton : garder '
                 'l\'original ; Ctrl : l\'axe à la base'))
        a('sym_draw', tr('Dessin symétrique'), self._toggle_symmetric, None, 'sym_draw', checkable=True,
          tip=tr('Chaque forme dessinée reçoit son reflet par rapport à l\'axe vertical du milieu de la plaque ; '
                 'un trait qui touche l\'axe est raccordé à son reflet'))
        a('sym_cyclic', tr('Symétrie cyclique'), self._toggle_cyclic, None, 'dial', checkable=True,
          tip=tr('Chaque forme dessinée est répétée en rosace autour du centre de la plaque (nombre de copies '
                 'réglable)'))
        a('sym_point', tr('Symétrie centrale'), lambda: self._set_cyclic(2), None, 'rotate',
          tip=tr('Chaque forme dessinée reçoit sa copie tournée d\'un demi-tour autour du centre de la plaque'))
        a('note', tr('Note'), lambda: self.add_note(), None, 'text',
          tip=tr('Note (post-it) sur le dessin : consigne pour l\'atelier, jamais usinée ni exportée'))
        a('notes_visible', tr('Notes'), self._toggle_notes, None, 'text', checkable=True,
          tip=tr('Afficher les notes du dessin'))
        a('bbox_frame', tr('Cadre englobant'), lambda _=False: self.bbox_frame_quick(), 'E', 'bbox_frame',
          tip=tr('Rectangle juste autour de la sélection (ou de tout le dessin), sans marge, tout de suite'))
        a('bbox_frame_options', tr('Cadre englobant…'), lambda _=False: self.bbox_frame(), None, 'bbox_frame',
          tip=tr('Rectangle (ou ellipse) autour de la sélection, avec marge et coins arrondis'))
        a('mirror_axis', tr('Miroir sur axe'), self.mirror_axis, None, 'mirror_axis',
          tip=tr('Symétrie des objets par rapport au trait droit, ou aux deux marqueurs, sélectionnés en dernier ; Ctrl ou Maj : '
                 'garder les originaux'))
        a('rot90', tr('Rotation 90°'), lambda: self.rotate(90), None, 'rotate')
        a('rot_free', tr('Rotation…'), self.rotate_dialog, 'Shift+R', 'rotate',
          tip=tr('Tourner la sélection d\'un angle quelconque'))
        a('rot-90', tr('Rotation −90°'), lambda: self.rotate(-90), None, 'rotate')
        a('rotate_mouse', tr('Rotation à la souris'), lambda _=False: self.rotate_mouse(), None, 'rotate',
          tip=tr('Tourner la sélection à la souris : tirer un coin, ou le bouton rond au-dessus de son cadre (Ctrl : par pas '
                 'de 15° ; Maj : garder l\'original) ; le centre de rotation se déplace à la souris'))
        a('transform_again', tr('Répéter la transformation'), lambda _=False: self.transform_again(), 'Ctrl+Alt+T',
          'transform_again', tip=tr('Refait sur la sélection le dernier déplacement, la dernière rotation ou mise à '
                                    'l\'échelle, à la souris ou au clavier'))
        a('transform_again_copy', tr('Répéter et copier'), lambda _=False: self.transform_again(copy=True),
          'Ctrl+Alt+Shift+T', 'transform_again_copy',
          tip=tr('Comme Répéter la transformation, sur une copie : déplacer un objet, puis répéter autant de fois que '
                 'de copies voulues'))
        a('transform_each', tr('Transformer chaque objet…'), lambda _=False: self.transform_each(), None,
          'transform_each', tip=tr('Déplace, met à l\'échelle ou tourne chaque objet sélectionné autour de lui-même'))
        for k, t in (('left', tr('Gauche')), ('hcenter', tr('Centre H')), ('right', tr('Droite')),
                     ('top', tr('Haut')), ('vcenter', tr('Centre V')), ('bottom', tr('Bas')),
                     ('center', tr('Centres'))):
            a(f'align_{k}', t, lambda _=False, kk=k: self.align(kk), None, f'align_{k}',
              tip=tr('Aligner : {0}. Plusieurs objets : sur le premier sélectionné, qui ne bouge pas puis n’est plus '
                     'sélectionné ; l’alignement suivant le reprend tant que la sélection ne change pas')
              .format(t.lower()))
        a('center_plate', tr('Centrer plaque'), self.center_on_plate, None, 'center_plate',
          tip=tr('Centrer la sélection sur la plaque'))
        a('center_origin', tr('Centrer sur l\'origine'), lambda _=False: self.center_on_origin(), 'Alt+W',
          'center_plate', tip=tr('Centrer la sélection sur l\'origine (TypeEdit : Alt+W)'))
        a('perimeter', tr('Périmètre'), self.show_perimeter, None, 'measure', tip=tr('Mesurer le périmètre'))
        a('close_contour', tr('Fermer'), self.close_contours, None, 'polygon', tip=tr('Fermer les contours ouverts'))
        a('open_contour', tr('Ouvrir'), self.open_contours, None, 'line', tip=tr('Ouvrir les contours fermés'))
        a('plate', tr('Plaque'), self.edit_plate, None, 'plate')
        a('table', tr('Tableau'), lambda _=False: self.new_table(), None, 'grid',
          tip=tr('Tableau de cellules et de textes (plaques signalétiques) : une ligne par rangée, cellules '
                 'séparées par « ; »'))
        a('plate_text', tr('Mise en page du texte'), lambda _=False: self.plate_text(), None, 'text',
          tip=tr('Lignes de texte réparties sur la plaque : nombre de lignes, volume du texte, marges automatiques '
                 '(chaque ligne garde la largeur de la plaque pour longueur maximale)'))
        for k, t, ic in (('union', tr('Union'), 'union'), ('intersect', tr('Intersection'), 'intersect'),
                         ('difference', tr('Différence'), 'difference'), ('xor', tr('Exclusion'), 'xor')):
            a(f'bool_{k}', t, lambda _=False, kk=k: self.boolean(kk), None, ic,
              tip=tr('Opération booléenne : {0} (référence : 1er objet sélectionné) ; Ctrl ou Maj : garder les originaux').format(
                  t.lower()))
        for k, t, tip in (('divide', tr('Diviser'), tr('Toutes les pièces délimitées par les contours qui se croisent '
                                                      "(chacune à l'outil de la forme visible au-dessus)")),
                          ('trim', tr('Détourer'), tr('Supprimer les parties cachées par les formes du dessus')),
                          ('merge', tr('Fusionner'), tr('Détourer, puis réunir les pièces voisines du même outil')),
                          ('crop', tr('Recadrer'), tr('La forme du dessus sert de cadre aux autres, puis disparaît')),
                          ('minus_back', tr("Soustraire l'arrière"), tr('La forme du dessus moins toutes les autres'))):
            a(f'pf_{k}', t, lambda _=False, kk=k: self.pathfinder(kk), None, 'difference', tip=tip)
        a('offset', tr('Décaler'), self.offset_dialog, None, 'offset', tip=tr('Décalage des contours'))
        a('envelope_curves', tr('Enveloppe par courbes'), lambda _=False: self.envelope_curves(), None, 'envelope',
          tip=tr('Déformer les objets entre quatre courbes qui se touchent, ou dans un contour fermé. '
                 'Sélectionnez les objets, puis les courbes en dernier ; re-modifiable au double-clic'))
        a('relief_warp', tr('Grille de déformation'), lambda _=False: self.relief_warp(), None, 'envelope',
          tip=tr('Le relief déformé entre quatre courbes qui se touchent, ou dans un contour fermé, '
                 'pour un décor en bandeau ou en arc. Sélectionnez le relief et les courbes'))
        a('envelope', tr('Enveloppe'), self.new_envelope, None, 'envelope',
          tip=tr('Déformer la sélection (textes compris) en arc, arche, bombé, pincé, vague ou trapèze, '
                 're-modifiable au double-clic'))
        a('bend_path', tr('Courber le long d’un tracé'), lambda _=False: self.bend_along_path(), None, 'bend_path',
          tip=tr('Le dessin suit une courbe et se déforme avec elle : étiré, à sa taille ou répété. '
                 'Sélectionnez les objets puis, en dernier, le tracé. Re-modifiable au double-clic'))
        a('shadow', tr('Ombrage'), self.new_shadow, None, 'shadow',
          tip=tr('Ombre pleine (extrusion) ou portée des contours fermés sélectionnés, re-modifiable au double-clic'))
        a('normalize', tr('Intersections'), lambda: self.intersections(), None, 'normalize',
          tip=tr('Détecter les points d\'intersection (sélection, sinon tout le dessin) et les supprimer : '
                 'petites boucles, normalisation, réunion, contour extérieur, coupe aux intersections'))
        a('explode', tr('Décomposer'), self.explode_items, None, 'explode',
          tip=tr('Chaque segment des objets sélectionnés devient un trait séparé'))
        a('remove_contours', tr('Supprimer des contours'), self.remove_contours_dialog, None, 'remove_contours',
          tip=tr('Retirer les trous, les contours extérieurs ou les contours plus petits qu\'une taille'))
        a('blend', tr('Raccordement'), self.blend_dialog, None, 'blend',
          tip=tr('Relier deux traits ouverts par un arc tangent (ou un coin vif si le rayon est nul), '
                 'en les prolongeant ou en les coupant'))
        a('blend_curve', tr('Raccord en courbe'), lambda _=False: self.blend_curve_dialog(), None, 'blend_curve',
          tip=tr('Relier les bouts les plus proches de deux traits ouverts (ou les deux bouts d\'un trait) par une '
                 'courbe dans leur prolongement, tangente ou lisse ; les traits restent entiers'))
        a('double_line', tr('Trait double'), self.double_line_dialog, None, 'double_line',
          tip=tr('Remplacer chaque trait par deux traits parallèles (courbes parallèles exactes)'))
        a('dash_convert', tr('Pointillés'), lambda _=False: self.dash_dialog(), None, 'dashes',
          tip=tr('Changer les traits en vrais tirets d\'un type de trait (découpe en pointillés, pliage, '
                 'perforation) : types standard, fichier .lin ou motif à soi'))
        a('purge', tr('Purger'), lambda _=False: self.purge(), None, 'delete',
          tip=tr('Retirer ce qui ne grave rien : formes et textes vides, groupes vides, calques vides'))
        a('smart_dims', tr('Coter'), lambda _=False: self.smart_dims(), 'Shift+C', 'measure',
          tip=tr('Maj+C : une cote choisie → ses réglages ; des objets choisis (un cadre…) → leurs cotes '
                 'automatiques (réglages et modèles) ; rien de choisi → cote entre deux points (Tab : autre '
                 'type de cote)'))
        a('quick_dims', tr('Cotation rapide'), lambda _=False: self.quick_dims(), None, 'measure',
          tip=tr('Coter d\'un coup les objets choisis : positions en X dessous et en Y à gauche (centres des '
                 'cercles, coins des autres), en chaîne ou depuis une ligne de base'))
        a('overkill', tr('Nettoyer les superpositions'), lambda _=False: self.overkill(), None, 'dedupe',
          tip=tr('Traits droits qui se recouvrent (bords dessinés deux fois, formes accolées) : fusionnés pour '
                 'n\'être gravés qu\'une fois, par outil'))
        a('remove_loops', tr('Gomme à boucles'), lambda _=False: self.remove_loops_dialog(), None, 'remove_loops',
          tip=tr('Supprimer les petites boucles où un contour se recoupe lui-même'))
        a('punch', tr('Poinçonner'), lambda _=False: self.punch_command(), None, 'punch',
          tip=tr('La forme fermée sélectionnée en premier devient le pointeur : chaque clic retire ce qu\'elle '
                 'couvre (des autres objets sélectionnés, sinon de tout le dessin) ; clic droit : quitter. Maj : '
                 'trouer d\'un coup les objets sélectionnés (Ctrl : le type de perforage)'))
        for k, (title, _keys) in self.PALETTES.items():
            a(k, tr(title), lambda _=False, kk=k: self.show_palette(kk), None, 'command_search',
              tip=tr('Palette « {0} » de TypeEdit : ses commandes dans VectorDrive').format(tr(title)))
        a('wrap_drawing_cyl', tr('Enroulement cylindrique'), lambda _=False: self.wrap_drawing('cylindre'), None,
          'wrap_cylinder', tip=tr('Le dessin tel qu\'on le verra de dessus sur une pièce cylindrique couchée'))
        a('wrap_drawing_cone', tr('Enroulement conique'), lambda _=False: self.wrap_drawing('cone'), None,
          'wrap_cone', tip=tr('Le dessin tel qu\'on le verra de dessus sur une pièce conique couchée'))
        a('fit_frame', tr('Ajuster dans le cadre'), lambda _=False: self.fit_into_frame(), None, 'bbox_frame',
          tip=tr('Mettre les objets sélectionnés à l\'échelle, centrés dans le cadre sélectionné en premier'))
        a('clip', tr('Rogner'), self.clip_items, None, 'clip',
          tip=tr('Couper ce qui dépasse du cadre fermé sélectionné en premier, ou sinon de la plaque ; Ctrl : le type de '
                 'rognage'))
        a('approximate', tr('Approximation'), self.approximate_dialog, None, 'approximate',
          tip=tr('Remplacer les suites de petits segments par des courbes lisses (DXF, vectorisation)'))
        a('smooth_curve', tr('Courbe lisse…'), lambda _=False: self.smooth_curve_dialog(), None, 'approximate',
          tip=tr('Remplacer les contours choisis par une courbe lisse qui les approche, sans coin et à courbure '
                 'continue : les détails au tracé plus court que la longueur de lissage s’effacent ; Maj : '
                 'l’original reste'))
        a('punchout_options', tr('Réglages de l\'emporte-pièce…'), lambda _=False: self.punchout_options(), None,
          'punch', tip=tr('Emporte-pièce : sa forme (segment, rectangle, cercle) et ses tailles'))
        a('segment', tr('Segmentation'), self.segment_dialog, None, 'segment',
          tip=tr('Remplacer les courbes par des segments de droite'))
        a('to_arcs', tr('Arcs et segments'), self.arcs_dialog, None, 'to_arcs',
          tip=tr('Remplacer les courbes de Bézier par des arcs de cercle tangents et des droites'))
        a('stroke', tr('Contour du trait'), self.stroke_dialog, None, 'stroke',
          tip=tr('Remplacer un trait (du filaire) par le contour fermé de son épaisseur'))
        a('nib_stroke', tr('Plume calligraphique'), lambda _=False: self.nib_stroke(), None, 'stroke',
          tip=tr('Les traits choisis, comme tracés par une plume plate : larges en travers de la plume, fins dans son sens'))
        a('var_stroke', tr('Largeur variable'), lambda _=False: self.var_stroke(), None, 'stroke',
          tip=tr('Remplacer un trait par une bande de largeur variable : de la largeur de départ à celle '
                 'd\'arrivée, effilée aux deux bouts ou ondulée (pleins et déliés, feuilles, pointes)'))
        a('fillet', tr('Congés'), lambda: self.corner_dialog('fillet'), None, 'fillet',
          tip=tr('Arrondir les coins (en Mode Point : les nœuds sélectionnés)'))
        a('chamfer', tr('Chanfreins'), lambda: self.corner_dialog('chamfer'), None, 'chamfer',
          tip=tr('Chanfreiner les coins (en Mode Point : les nœuds sélectionnés)'))
        a('node_delete', tr('Supprimer point'), self.node_delete, None, 'node_delete',
          tip=tr('Retire les points choisis, eux seuls : les points hors courbe voisins restent à leur place, liés aux '
                 'points en courbe les plus proches (F10 › Dessin)'))
        a('node_break', tr('Couper'), self.node_break, None, 'break', tip=tr('Couper le contour au point sélectionné'))
        for key, text, tip in (
                ('node_line', tr('En droite'), tr('Segments entre les points sélectionnés → droites')),
                ('node_curve', tr('En courbe'), tr('Segments entre les points sélectionnés → courbes modifiables')),
                ('node_smooth', tr('Lisser'), tr('Points sélectionnés lisses (poignées alignées)')),
                ('node_symmetric', tr('Symétrique'), tr('Points sélectionnés symétriques (poignées alignées, même longueur)')),
                ('node_align_h', tr('Aligner H'), tr('Points sélectionnés, en ou hors courbe, à la même '
                                                      'hauteur ; une poignée seule : à celle de son point ; hors du '
                                                      'Mode Point : répartit les objets choisis (Répartir H)')),
                ('node_align_v', tr('Aligner V'), tr('Points sélectionnés, en ou hors courbe, à la même '
                                                      'abscisse ; une poignée seule : à celle de son point ; hors du '
                                                      'Mode Point : répartit les objets choisis (Répartir V)'))):
            a(key, text, lambda _=False, kk=key: self.node_edit(kk), None, key, tip=tip)
        a('node_align_line', tr('Aligner sur 2 points'), lambda _=False: self.node_align_line(), 'Alt+J',
          'node_align_line', tip=tr('Les deux premiers points choisis donnent la direction et ne bougent pas ; les '
                                    'suivants (Maj+clic, Maj+rectangle), en ou hors courbe, viennent sur leur droite, '
                                    'à angle droit'))
        a('node_average', tr('Moyenne'), lambda _=False: self.node_edit('node_average'), None, 'node_align_h',
          tip=tr('Points sélectionnés réunis en un seul endroit : leur point moyen (puis Joindre pour souder deux '
                 'bouts ouverts)'))
        a('node_on_curve', tr('Point sur courbe'), lambda _=False: self.node_attr('on'), None, 'node_smooth',
          tip=tr('Points hors courbe sélectionnés → en courbe : le tracé passe par eux'))
        a('node_off_curve', tr('Hors courbe'), lambda _=False: self.node_attr('off'), None, 'node_curve',
          tip=tr('Points en courbe sélectionnés → hors courbe : ils tirent la courbe sans qu\'elle y passe'))
        a('node_refine', tr('Affiner'), self.refine_curves, None, 'node_refine',
          tip=tr('Un nouveau point au milieu de chaque segment (tracé inchangé)'))
        a('node_add', tr('Ajouter un point'), lambda _=False: self.node_add(), None, 'node_refine',
          tip=tr('Mode Point : cliquez sur le contour, un point rouge apparaît, puis ce bouton ou la touche +'))
        a('node_simplify', tr('Simplifier'), lambda _=False: self.simplify_curves(), None, 'approximate',
          tip=tr('Moins de points, à la précision choisie : celle-ci se règle avec Ctrl ou Maj'))
        a('node_segment', tr('En segment'), lambda: self.node_portion('segment'), None, 'node_segment',
          tip=tr('Mode Point, deux points d\'un contour : la portion entre eux devient une seule droite '
                 '(Maj : l\'autre portion d\'un contour fermé)'))
        a('node_arc', tr('Portion en arc'), lambda: self.node_portion('arc'), None, 'node_curve',
          tip=tr('Mode Point, deux points d\'un contour : la portion entre eux devient l\'arc de cercle qui passe '
                 'par son milieu (Maj : l\'autre portion d\'un contour fermé)'))
        a('node_angle', tr('En angle'), lambda: self.node_portion('angle'), None, 'node_angle',
          tip=tr('Mode Point, deux points d\'un contour : la portion entre eux devient un angle, à '
                 'l\'intersection des tangentes (Maj : l\'autre portion d\'un contour fermé)'))
        for key, text, tip in (
                ('v', tr('Projection verticale'), tr('Points sélectionnés projetés verticalement sur un repère '
                                                     '(guide ou contour) : cliquez ensuite sur le repère')),
                ('h', tr('Projection horizontale'), tr('Points sélectionnés projetés horizontalement sur un repère '
                                                       '(guide ou contour) : cliquez ensuite sur le repère')),
                ('perp', tr('Projection orthogonale'), tr('Points sélectionnés amenés au point le plus proche d\'un '
                                                          'repère (guide ou contour) : cliquez ensuite sur le repère'))):
            a(f'node_project_{key}', text, lambda _=False, kk=key: self.node_project(kk), None,
              f'node_project_{key}', tip=tip)
        a('join', tr('Joindre'), self.join_contours, None, 'join', tip=tr('Joindre deux contours ouverts'))
        a('to_curves', tr('En courbes'), self.text_to_curves, None, 'to_curves',
          tip=tr('Transformer les textes en courbes'))
        a('text_path', tr('Sur courbe'), self.text_on_path, None, 'text_path',
          tip=tr('Poser le texte sélectionné sur la courbe sélectionnée, qui disparaît (Maj la garde) ; une courbe seule : '
                 'un nouveau texte'))
        a('add_svg_font', tr('Ajouter une police SVG…'), lambda _=False: self.add_svg_font(), None, 'replace_font',
          tip=tr('Une police au format SVG (les polices monotrait libres, Hershey par exemple) rejoint la liste des polices'))
        a('font_editor', tr('Éditeur de polices'), lambda _=False: self.font_editor(), None, 'replace_font',
          tip=tr('Dessiner une police, monotrait ou non, caractère par caractère, ou en modifier une : la sélection devient le caractère'))
        a('replace_font', tr('Changer la police'), self.replace_font_dialog, None, 'replace_font',
          tip=tr('Changer la police des textes sélectionnés (sinon de ceux qui se voient et ne sont pas verrouillés)'))
        a('text_columns', tr('En colonnes'), self.text_columns, None, 'text_columns',
          tip=tr('Répartir les lignes du texte sélectionné en colonnes côte à côte'))
        a('text_table', tr('Rangées et colonnes'), lambda _=False: self.text_table(), None, 'text_columns',
          tip=tr('Texte en rangées et colonnes : largeur, alignement et marges par colonne, bordures ; le double-clic le rouvre'))
        a('variables', tr('Variables'), lambda _=False: self.variables_dialog(), None, 'variables',
          tip=tr('Tableau des variables (une ligne par état), séries, import de données, état affiché'))
        a('variables_produce', tr('Produire les états'), lambda _=False: self.produce_states(), None,
          'variables_produce', tip=tr('Un exemplaire de la sélection par ligne du tableau des variables, rangé sur '
                                      'la plaque ; les originaux sont masqués'))
        a('insert_variable', tr('Texte variable'), lambda _=False: self.insert_variable(), None, 'insert_variable',
          tip=tr('Ajoute |Nom| (variable, date ou heure) au texte sélectionné, ou un nouveau texte variable'))
        a('date_auto', tr('Date auto'), lambda _=False: self.add_date(), None, 'date_auto',
          tip=tr('Pose la date du jour, remise à jour au calcul des parcours et à l’écriture du programme ; clic droit '
                 'sur le bouton : format, police, taille'))
        a('text_arcs', tr('Sur arcs multiples'), lambda _=False: self.text_arcs_dialog(), None, 'text_arcs',
          tip=tr('Lignes de texte sur des arcs de même centre : rayon, angle, sens, déformation simple, radiale '
                 'ou inclinée'))
        for key, label, tip in (('fixed', tr('Chasse fixe'), tr('Espacement fixe : chaque caractère dans une case '
                                                              'de même largeur (numéros alignés)')),
                                ('prop', tr('Proportionnel'), tr('Espacement proportionnel, sans crénage')),
                                ('typo', tr('Typographique'), tr('Espacement typographique, avec crénage')),
                                ('tight_kern', tr('Serré avec crénage'),
                                 tr('Crénage automatique, sans les espaces de part et d’autre des lettres')),
                                ('tight', tr('Serré'), tr('Sans crénage, ni les espaces de part et d’autre des lettres'))):
            a(f'spacing_{key}', label, lambda _=False, k=key: self.set_spacing_mode(k), None, 'text', tip=tip)
        a('text_kern_cycle', tr('Crénage suivant'), lambda _=False: self.next_spacing_mode(), None, 'text',
          tip=tr('Passer au mode de crénage suivant, comme le bouton de TypeEdit : typographique, proportionnel, '
                 'serré avec crénage, serré, chasse fixe'))
        a('line_fixed', tr('Interligne fixe'), lambda _=False: self.set_line_mode('fixed'), None, 'line_fixed',
          tip=tr('En mm d’une ligne de base à l’autre, quelle que soit la hauteur du texte'))
        a('line_prop', tr('Interligne proportionnel'), lambda _=False: self.set_line_mode('prop'), None, 'line_prop',
          tip=tr('Un pourcentage de la hauteur du texte, ajouté à elle ; il suit la hauteur'))
        a('line_typo', tr('Interligne typographique'), lambda _=False: self.set_line_mode('typo'), None, 'line_typo',
          tip=tr('Un pourcentage de la hauteur complète de la police, jambages compris ; il suit la hauteur'))
        a('text_rtl', tr('De droite à gauche'), lambda _=False: self.toggle_text_rtl(), None, 'text_rtl',
          tip=tr('Texte de droite à gauche, ou retour : ordre d’affichage et formes liées de l’arabe, si la police les porte'))
        a('case_initial', tr('Casse initiale'), lambda _=False: self.restore_text_case(), None, 'case_initial',
          tip=tr('Remettre le texte dans la casse qu’il avait avant les changements de casse'))
        a('text_italic', tr('Italique'), lambda _=False: self.toggle_text_style('italic'), None, 'text',
          tip=tr('Texte penché (12°) ou droit'))
        a('text_underline', tr('Souligné'), lambda _=False: self.toggle_text_style('underline'), None, 'text',
          tip=tr('Texte souligné (une barre sous chaque ligne) ou non'))
        a('text_style_options', tr('Italique et souligné…'), lambda _=False: self.text_style_options(), None, 'text',
          tip=tr('Angle de l\'italique, position et épaisseur du souligné'))
        a('text_letters', tr('Lettres…'), lambda _=False: self.text_letters_dialog(), None, 'text_letters',
          tip=tr('Régler chaque lettre : crénage, décalage, hauteur, largeur, rotation, exposant et indice'))
        a('char_map', tr('Caractères'), lambda _=False: self.char_map_dialog(), None, 'char_map',
          tip=tr('Liste des caractères d\'une police : insérer un symbole (Ø, ±, °, ©…) dans le texte sélectionné'))
        a('font_recognize', tr('Reconnaître une police…'), lambda _=False: self.show_font_panel(), None,
          'font_recognize', tip=tr('Trouver les polices du poste les plus proches de lettres en courbes sélectionnées, ou '
                             'd\'une image : la dernière capture d\'écran, le presse-papiers, un fichier'))
        a('assistant_ia', tr('Assistant IA'), lambda _=False: self.show_assistant_panel(), None, 'assistant_ia',
          tip=tr('Discuter avec Claude, ChatGPT ou Mistral, qui dessinent et modifient le dessin ouvert (avec la clé '
                 'd’API du fournisseur)'))
        a('text_move_on_path', tr('Déplacer sur la courbe'), lambda _=False: self.move_text_on_path_tool(), None,
          'text_path', tip=tr('Déplacer un texte le long de sa courbe, à la souris ; F2 : depuis le départ de la courbe '
                              'ou depuis sa position actuelle'))
        for key, label in (('cercles', tr('Cercles en quinconce')), ('octogones', tr('Octogones')),
                           ('portions', tr('Parts de gâteau')), ('rectangles', tr('Rectangles')),
                           ('triangles', tr('Triangles')), ('rondelle', tr('Rondelle'))):
            a(f'cut_{key}', label, lambda _=False, k=key: self.cut_pattern_dialog(k), None, 'cut_pattern',
              tip=tr('Stratégie de découpe : géométrie de découpe d\'une plaque en pièces (traits communs entre '
                     'pièces voisines)'))
        a('perforate', tr('Perforer'), lambda _=False: self.perforate_dialog(), None, 'perforate',
          tip=tr('Trous ronds en quinconce ou en grille carrée dans les contours fermés choisis (les découpes '
                 'restent libres), à une marge des bords et des traits ouverts choisis, comme des axes de pli'))
        a('liquify_options', tr('Réglages du pinceau…'), lambda _=False: self.liquify_options(), None, 'blend',
          tip=tr('Liquéfier : ce que fait le pinceau, sa taille, sa force et le détail qu’il ajoute'))
        a('solid_edges', tr('Congés et chanfreins…'), lambda _=False: self.solid_edges(), None, 'fillet',
          tip=tr('Arrondir ou chanfreiner les seules arêtes qu’on clique sur le volume'))
        a('solid_draft', tr('Dépouille…'), lambda _=False: self.solid_draft(), None, 'draft_analysis',
          tip=tr('Pencher les faces qu’on clique sur le volume, pour qu’il sorte du moule'))
        a('solid_move_faces', tr('Déplacer des faces…'), lambda _=False: self.solid_move_faces(), None, 'offset',
          tip=tr('Changer un diamètre, une profondeur, ou déplacer un perçage, en cliquant ses faces sur le volume'))
        a('solid_delete_faces', tr('Supprimer des faces…'), lambda _=False: self.solid_delete_faces(), None, 'remove_loops',
          tip=tr('Boucher un perçage, effacer une poche ou un bossage, en cliquant ses faces sur le volume'))
        a('solid_history', tr('Historique…'), lambda _=False: self.solid_history(), None, 'clock',
          tip=tr('Les étapes du volume choisi : reprendre un réglage ou une esquisse, suspendre une étape. Le volume se recalcule, à sa place'))
        a('sketch_edit', tr('Esquisse contrainte…'), lambda _=False: self.sketch_edit(), None, 'measure',
          tip=tr('Dessiner avec des contraintes et des cotes : horizontal, tangent, égal, 40 mm… La figure se recalcule. Double-clic pour la reprendre'))
        a('shape_script', tr('Script'), lambda _=False: self.shape_script(), None, 'shape_script',
          tip=tr('Dessiner avec un script en VBScript : les mêmes fonctions que les scripts de forme de TypeEdit '
                 '(NewCurve, MoveTo, LineTo, ArcHTo, ArcTTo, ClosePath, DbApi, WndScriptApi)'))
        for n in range(1, 11):
            a(f'script_{n}', self.script_slot_text(n), lambda _=False, k=n: self.script_slot(k), None, 'shape_script',
              tip=tr('Lance le script placé sur ce bouton ; sans script, ouvre la fenêtre des scripts'))
        a('leds', tr('LED'), lambda _=False: self.leds_dialog(), None, 'leds',
          tip=tr('Positions des diodes d\'une enseigne : sur les contours sélectionnés (écart entre axes ou nombre '
                 'par contour, angles) ou en grille à l\'intérieur'))
        a('texture', tr('Texture'), lambda _=False: self.texture_dialog(), None, 'texture',
          tip=tr('Remplir les contours fermés sélectionnés d\'une courbe : Hilbert, Peano, Moore, Sierpinski, '
                 'Lebesgue (décor de gravure)'))
        a('revolution', tr('Courbe de révolution'), lambda _=False: self.revolution_dialog(), None, 'dial',
          tip=tr('Courbe ouverte répétée autour du centre et refermée en une seule courbe'))
        a('text_flow', tr('Dans une forme'), lambda _=False: self.text_in_shape(), None, 'text_box',
          tip=tr('Le texte coule dans une forme fermée, ligne après ligne, en évitant ses trous. Sélectionnez la forme, '
                 'et le texte à y mettre s’il existe déjà. D’autres formes sélectionnées, plus petites : il les contourne'))
        a('text_box', tr('Dans un cadre'), self.text_in_box, None, 'text_box',
          tip=tr('Texte ajusté dans un rectangle (rectangle sélectionné ou dimensions)'))
        a('combine', tr('Combiner'), self.combine_items, None, 'combine',
          tip=tr('Réunir les objets sélectionnés en une seule forme'))
        a('uncombine', tr('Décombiner'), self.uncombine_items, None, 'uncombine',
          tip=tr('Séparer chaque contour en une forme'))
        a('explode_step', tr('Éclater pas à pas'), self.explode_step, None, 'uncombine',
          tip=tr('Un niveau à chaque appui (TypeEdit : S) : groupes dégroupés, puis formes séparées en '
                 'contours extérieurs avec leurs trous, puis chaque contour seul'))
        a('nest', tr('Englobants'), self.combine_nested_items, None, 'nest',
          tip=tr('Combiner englobants et englobés : chaque contour extérieur reçoit ses trous '
                 '(sens normalisé pour l\'usinage)'))
        for k, t in (('h', tr('Répartir H')), ('v', tr('Répartir V')), ('hc', tr('Centres H')),
                     ('vc', tr('Centres V'))):
            a(f'distribute_{k}', t, lambda _=False, kk=k: self.distribute_items(kk), None, f'distribute_{k}',
              tip=tr('Espacements égaux (le premier et le dernier objet restent en place)') if len(k) == 2 else
              tr('Objets, ou points en Mode Point, à espaces égaux : le premier et le dernier restent en place ; clic '
                 'droit : un espace de x mm depuis le premier'))
        for k, t, tip in (('h', tr('Espacer H'), tr('Objets, ou points en Mode Point, placés de gauche à droite '
                                                 'avec un écart imposé')),
                          ('v', tr('Espacer V'), tr('Objets, ou points en Mode Point, placés de bas en haut '
                                                 'avec un écart imposé'))):
            a(f'space_{k}', t, lambda _=False, kk=k: self.space_items(kk), None, f'distribute_{k}', tip=tip)
        for k, t in (('w', tr('Même largeur')), ('h', tr('Même hauteur')), ('both', tr('Même taille'))):
            a(f'same_{k}', t, lambda _=False, kk=k: self.same_size_items(kk), None, f'same_{k}',
              tip=tr('Mettre les objets aux dimensions de l\'objet sélectionné en premier'))
        a('text_arc', tr('En arc'), lambda _=False: self.text_on_arc(), None, 'text_arc',
          tip=tr('Mettre en arc le texte sélectionné, ou un nouveau texte (sur le cercle sélectionné ou au centre de la vue) ; '
                 'Ctrl+clic : par les angles'))
        a('symbols', tr('Bibliothèque'), self._toggle_symbols, 'Ctrl+Shift+Y', 'library', checkable=True,
          tip=tr('Panneau de la bibliothèque : symboles, DXF et dessins de l\'atelier, rangés en dossiers'))
        a('library_big', tr('Bibliothèque (fenêtre)'), lambda: self.toggle_library_window(), None, 'library',
          tip=tr('Bibliothèque (TypeEdit : B) dans sa fenêtre, à tout l\'écran : dossiers, grandes vignettes, '
                 'aperçu ; de nouveau B pour la fermer'))
        # accrochage (TypeEdit : F3 ; Ctrl+D / Ctrl+F mode précédent / suivant)
        a('snap', tr('Accrochage'), self._toggle_snap, 'Shift+F3', 'snap', checkable=True,
          tip=tr('Accrochage aux nœuds, milieux, centres et à la grille (F3 : fenêtre des accrochages)'))
        a('snap_window', tr('Fenêtre des accrochages'), lambda: self.snap_window(), 'F3', 'snap',
          tip=tr('Accrochages (TypeEdit : F3) : activer, choisir les points accrochés, rayon d\'attraction'))
        for k, t in (('node', tr('Nœuds')), ('intersection', tr('Intersections')), ('middle', tr('Milieux')),
                     ('center', tr('Centres')), ('centroid', tr('Centres de gravité')),
                     ('perpendicular', tr('Perpendiculaire')), ('tangent', tr('Tangente')),
                     ('extension', tr('Prolongement')), ('parallel', tr('Parallèle')),
                     ('quadrant', tr('Quadrants')), ('guide', tr('Guides')),
                     ('nearest', tr('Sur le contour')), ('grid', tr('Grille'))):
            act = a(f'snap_{k}', t, lambda on, kk=k: self._snap_mode(kk, on), None,
                    f'snap_{k}' if k != 'quadrant' else 'snap_center',
                    checkable=True, tip=tr('Accrocher : {0}').format(t.lower()))
            act.setChecked(k in self.SNAP_DEFAULT)
        self.canvas.snap.modes = set(self.SNAP_DEFAULT)     # les cases et l'accrochage d'accord dès le départ
        a('snap_tracking', tr('Repérage'), self._snap_tracking, 'F11', 'snap_guide', checkable=True,
          tip=tr('Repérage d’accrochage (F11) : le curseur s’aligne sur les verticales et les horizontales des '
                 'marqueurs que vous posez (commande « Marqueur de repérage »), et à leurs croisements ; clic droit : '
                 'marqueurs à la main ou automatiques'))
        a('snap_mark', tr('Marqueur de repérage'), lambda: self.snap_mark(), 'W', 'snap_guide',
          tip=tr('Repérage (F11) : pose un marqueur sur le point accroché sous le curseur, ou le retire, aussi pendant '
                 'un tracé ou un déplacement, bouton de la souris enfoncé ; les marqueurs restent d’un outil à '
                 'l’autre, jusqu’à Échap avec la flèche')
          ).setAutoRepeat(False)                         # touche tenue : pas posé, retiré, posé…
        a('snap_marks_clear', tr('Effacer les marqueurs de repérage'), lambda: self.snap_marks_clear(), 'Shift+W',
          'snap_guide', tip=tr('Repérage (F11) : retire tous les marqueurs posés, aussi pendant un tracé ou un '
                               'déplacement ; Échap, avec la flèche, les retire aussi')).setAutoRepeat(False)
        a('snap_polar', tr('Repérage polaire'), self._snap_polar, 'Shift+F12', 'snap_guide', checkable=True,
          tip=tr('Repérage polaire (Maj+F12) : depuis le dernier point cliqué, le curseur s\'accroche aux angles '
                 'multiples du pas (15° par défaut ; clic droit sur le bouton : changer le pas)'))
        a('snap_intuitive', tr('Accrochage intuitif'), self.set_intuitive_snap, None, 'snap_node', checkable=True,
          tip=tr('Cotation : le curseur s\'accroche aux points, milieux, centres et intersections même sans '
                 'l\'accrochage (F3)'))
        a('point_m2p', tr('Milieu de deux points'), lambda _=False: self._point_mode('m2p'), None, 'snap_middle',
          tip=tr('Pendant un outil : le prochain point est le milieu de deux points cliqués (accrochés)'))
        a('point_from', tr('Depuis un point'), lambda _=False: self._point_mode('from'), None, 'contour_move',
          tip=tr('Pendant un outil : cliquer un point de base, puis saisir le décalage (X, Y) du point voulu'))
        a('snap_prev', tr('Mode précédent'), lambda: self._cycle_snap(-1), 'Ctrl+D')
        a('snap_next', tr('Mode suivant'), lambda: self._cycle_snap(1), 'Ctrl+F')
        a('link_copy', tr('Copie liée'), lambda _=False: self.link_copy(), 'Alt+D', 'duplicate',
          tip=tr('Une copie qui suit la forme de son original : modifier l’original modifie ses copies ; chacune garde sa place'))
        a('link_cut', tr('Délier la copie'), lambda _=False: self.link_cut(), 'Shift+Alt+D', 'ungroup',
          tip=tr('La copie liée redevient un objet indépendant'))
        a('link_master', tr('Sélectionner l’original'), lambda _=False: self.link_select_master(), None, 'select_all',
          tip=tr('Sélectionne l’original de la copie liée'))
        a('dup_linear', tr('Duplication linéaire'), lambda _=False: self.dup_linear(), None, 'grid',
          tip=tr('Le nombre de colonnes et de rangées, puis glisser : les copies suivent en pointillés ; Tab : la dernière '
                 'au pointeur ; F2 : en chiffres'))
        a('dup_circular', tr('Duplication circulaire'), lambda _=False: self.dup_circular(), None, 'dial',
          tip=tr('Le nombre d\'exemplaires, puis glisser jusqu\'au centre du cercle (accrochage F3 compris) ; F2 : en chiffres'))
        a('interpolate', tr('Interpoler entre deux objets'), lambda _=False: self.interpolate_dialog(), None, 'blend',
          tip=tr('Les formes de passage entre deux formes sélectionnées, dans l\'ordre de sélection, à leurs places'))
        a('duplicate', tr('Dupliquer'), self.duplicate_dialog, 'Ctrl+Shift+D', 'duplicate',
          tip=tr('Duplication linéaire, en grille ou circulaire'))
        a('area', tr('Surface'), self.show_area, None, 'area', tip=tr('Surface des contours fermés'))
        a('check', tr('Vérifier'), self.check_drawing, None, 'check',
          tip=tr('Vérifier le dessin avant gravure : hors plaque, contours presque fermés, doublons, poussières…'))
        a('options', tr('Options'), self.options_dialog, 'F10', 'options')
        from ..options import PAGES
        for title, (slug, icon_name) in PAGES.items():
            a(f'options_{slug}', tr(title), lambda _=False, t=title: self.options_dialog(page=t), None, icon_name,
              tip=tr('Options (F10), onglet « {0} »').format(tr(title)))
        a('tools_table', tr('Outils'), lambda: self.layers_panel.edit_tools(), None, 'tools',
          tip=tr('Table des outils (couleurs)'))
        a('about', tr('À propos'), self.about, None, 'about', tip=tr('Version, licences et composants tiers'))
        a('command_search', tr('Chercher une commande'), self.search_command, 'Ctrl+K', 'command_search',
          tip=tr('Trouver une commande en tapant quelques lettres de son nom, puis Entrée'))
        a('news', tr('Nouveautés'), lambda: self.show_news(), None, 'news',
          tip=tr('Ce qui a changé dans les dernières versions (journal de développement)'))
        a('guide', tr('Commandes'), lambda: self.show_guide(), 'F1', 'guide',
          tip=tr('Guide des commandes et raccourcis, dans un panneau de colonne ; de nouveau : le cacher'))
        a('braille', tr('Braille'), self.new_braille, None, 'braille',
          tip=tr('Texte en braille français (points à graver ou à percer)'))
        a('halftone', tr('Photo'), self.new_halftone, None, 'halftone',
          tip=tr('Photo tramée : points ou lignes selon la densité'))
        a('trace', tr('Vectoriser'), self.trace_image, None, 'trace',
          tip=tr('Contours d\'une image noir et blanc (logo, tampon) : image sélectionnée ou fichier'))
        a('dial', tr('Cadran'), self.new_dial, None, 'dial',
          tip=tr('Graduations et chiffres autour d\'un centre (cercle sélectionné ou centre de la vue)'))
        a('stamp', tr('Tampon'), self.new_stamp, None, 'stamp',
          tip=tr('Préparer un tampon encreur : cadre, bordure, épaulement, miroir, fond à graver (négatif)'))
        a('equation_curve', tr('Courbe par équation'), lambda _=False: self.equation_curve(), None, 'equation_curve',
          tip=tr('Une courbe tirée de formules : x(t) et y(t), y = f(x) ou polaire ; rose, cœur, spirale… tout prêts'))
        a('guilloche', tr('Guilloché'), lambda _=False: self.guilloche_dialog(), None, 'guilloche',
          tip=tr('Motif de traits entrelacés, comme sur un billet ou un cadran : rosette, bande, spirographe'))
        a('scribble', tr('Gribouillis'), lambda _=False: self.scribble(), None, 'hatch',
          tip=tr("Remplir les formes fermées choisies d'un zigzag continu (gravure en un trait, sans remonter)"))
        a('hatch', tr('Hachures'), self.new_hatch, None, 'hatch',
          tip=tr('Remplir les contours fermés sélectionnés de traits parallèles (aplats au laser ou à la fraise)'))
        a('holes', tr('Trous'), self.new_holes, None, 'holes',
          tip=tr('Trous de perçage (objet Trou de TypeEdit) : cercles sélectionnés changés en trous, '
                 'ou trou au centre de la vue'))
        a('duplicate_scaled', tr('Duplication homothétique'), lambda _=False: self.duplicate_scaled_dialog(), None,
          'duplicate_scaled', tip=tr('Copies le long d\'une courbe, de la taille d\'un objet à celle d\'un autre '
                                     '(sélection : objet de départ, objet de fin, puis la courbe)'))
        a('crop_marks', tr('Traits de coupe'), lambda _=False: self.crop_marks(), None, 'cut_pattern',
          tip=tr('Traits de coupe aux coins et cibles de repérage (hirondelles) autour de la sélection, sinon '
                 'de la plaque — pour recaler une découpe sur une impression'))
        a('dim_inspect', tr('Cote d\'inspection'), lambda _=False: self.dim_inspect(), None, 'dim_inspect',
          tip=tr('Cotes sélectionnées en cotes d\'inspection : cadre autour de la valeur, libellé et taux '
                 'd\'inspection (aucune : retire l\'inspection)'))
        a('dim_jog_line', tr('Ressaut de cote'), lambda _=False: self.dim_jog_line(), None, 'dim_jog_line',
          tip=tr('Ressaut (zigzag) sur la ligne des cotes linéaires sélectionnées : cote d\'une longueur qui n\'est pas '
                 'à l\'échelle du dessin ; position 0 : retiré'))
        a('dim_space', tr('Espacer les cotes'), lambda _=False: self.dim_space(), None, 'dim_space',
          tip=tr('Cotes linéaires parallèles sélectionnées à intervalle régulier à partir de la plus proche de '
                 'l\'objet (intervalle 0 : alignées sur elle)'))
        a('gdt_frame', tr('Cadre de tolérancement'), lambda _=False: self.gdt_frame(), None, 'gdt',
          tip=tr('Cadre de tolérance géométrique (planéité, localisation, battement…) avec sa valeur, la condition '
                 'de matière et les références ; double-clic pour le modifier'))
        a('marquetry', tr('Marqueterie'), lambda _=False: self.marquetry_dialog(), None, 'marquetry',
          tip=tr('Formes mâles et femelles pour la marqueterie ou l\'incrustation, chacune sur son plan'))
        a('nesting', tr('Imbriquer'), self.nesting_dialog, None, 'nesting',
          tip=tr('Ranger les objets sélectionnés sur la plaque au plus serré (plaques suivantes à droite si besoin)'))
        a('copy_nest', tr('Copie imbriquée'), lambda _=False: self.copy_nest(), None, 'nesting',
          tip=tr('Autant d’exemplaires qu’il faut de chaque objet, rangés sur autant de plaques ou de plans qu’il en faut : '
                 'nombre par objet, point de départ, direction'))
        a('nest_into', tr('Imbriquer dans un contour'), lambda _=False: self.nest_into_contour(), None, 'nesting',
          tip=tr('Les objets se rangent dans un contour fermé, selon leur vraie forme. Sélectionnez d’abord le contour, '
                 'puis les objets. Dans un groupe ou une combinaison : contour après contour'))
        a('copy_into_shape', tr('Copier dans une forme'), lambda _=False: self.copy_into_shape(), None, 'nesting',
          tip=tr('Des exemplaires des objets remplissent une forme choisie, selon leur vraie forme. '
                 'Sélectionnez les objets puis, en dernier, la forme à remplir'))
        a('plate_remnant', tr('Restant de plaque'), lambda _=False: self.plate_remnant(), None, 'nesting',
          tip=tr('La partie de la plaque que les objets laissent libre devient une forme, sur son plan : '
                 'prête pour une autre imbrication ou à garder dans la bibliothèque'))
        a('scrap_lines', tr('Découper la matière restante'), lambda _=False: self.scrap_lines(), None, 'grid',
          tip=tr('Une grille de lignes de découpe sur ce qui reste de la plaque, pour la faire tomber en petits morceaux : '
                 'autour de la sélection, sinon du plan actif'))
        a('nest_report', tr('Rapport d’imbrication'), lambda _=False: self.nest_report(), None, 'nesting',
          tip=tr('Un PDF : les réglages de la dernière imbrication, puis chaque plan rempli, avec ses surfaces et son dessin'))
        a('fill_plate', tr('Multicopie'), lambda _=False: self.fill_plate(), None, 'fill_plate',
          tip=tr('Remplir la plaque avec le plus grand nombre d\'exemplaires de la sélection'))
        a('save_symbol', tr('Créer un symbole'), self.save_as_symbol, None, 'save_symbol',
          tip=tr('Enregistrer la sélection comme symbole TypeEdit (.smb) dans la bibliothèque'))
        a('barcode', tr('Code-barres'), self.new_barcode, None, 'barcode',
          tip=tr('DataMatrix, QR Code, Code 128, Code 39, EAN-13'))
        a('galbe', tr('Galbe'), lambda _=False: self.galbe_dialog(), None, 'shadow',
          tip=tr('Relief bombé des formes fermées sélectionnées (le galbe de TypeArt) : carte de hauteurs à '
                 'usiner en Relief'))
        a('texture_create', tr('Création de texture'), lambda _=False: self.texture_create(), None, 'hatch',
          tip=tr('Un motif (chevrons, vagues, écailles… ou vos traits) répété par symétrie dans les contours fermés'))
        a('typeart_dome', tr('Dôme'), lambda _=False: self.typeart_dome(), None, 'shadow',
          tip=tr('Dôme sur les marqueurs sélectionnés : gaussien, sphérique ou cloche de verre'))
        a('typeart_extrude', tr('Relief extrudé'), lambda _=False: self.typeart_extrude(), None, 'shadow',
          tip=tr('L\'intérieur des formes fermées sélectionnées décalé en Z (marche à flancs droits)'))
        a('typeart_revolution', tr('Relief de révolution'), lambda _=False: self.typeart_revolution(), None,
          'shadow', tip=tr('Une courbe tournée autour d\'un axe : deux marqueurs, ou une droite, sélectionnés '
                           'avec elle'))
        a('typeart_plane', tr('Facette'), lambda _=False: self.typeart_plane(), None, 'shadow',
          tip=tr('Plan incliné par trois marqueurs (cotes données) dans les formes fermées sélectionnées'))
        a('typeart_sweep', tr('Balayage'), lambda _=False: self.typeart_sweep(), None, 'shadow',
          tip=tr('Balayer un profil le long d\'un chemin (sélectionnez le chemin, puis le profil) : cadre, '
                 'moulure, tube'))
        a('typeart_sweep_simple', tr('Balayage simple'), lambda _=False: self.typeart_sweep(kind='simple'), None,
          'shadow', tip=tr('Profil balayé le long d\'un chemin fermé : moulure de cadre'))
        a('typeart_sweep_tube', tr('Balayage tube'), lambda _=False: self.typeart_sweep(kind='tube'), None,
          'shadow', tip=tr('Profil centré balayé le long d\'un chemin ouvert ou fermé : jonc, corde'))
        a('typeart_sweep_two', tr('Balayage entre deux chemins'), lambda _=False: self.typeart_sweep(kind='deux_chemins'),
          None, 'shadow', tip=tr('Profil tendu entre deux chemins (premier chemin, second, profil ; un second '
                                 'profil : passage de l\'un à l\'autre)'))
        from ...core.galbe import MODES as _GM
        from PySide6.QtGui import QActionGroup as _QAG
        self._typeart_modes = _QAG(self)
        for mk, mlabel in _GM:
            a(f'typeart_mode_{mk}', tr(mlabel), lambda _=False, k=mk: self.set_typeart_mode(k), None, 'blend',
              checkable=True, tip=tr('Mode de combinaison des reliefs : {0}').format(tr(mlabel).lower()))
            self._typeart_modes.addAction(self.A[f'typeart_mode_{mk}'])
        a('relief_merge', tr('Combiner les reliefs'), lambda _=False: self.relief_merge(), None, 'blend',
          tip=tr('Coller les reliefs choisis dans le premier (le relief courant), selon le mode de combinaison'))
        a('typeart_mode_limit', tr('Limiter la modification'), lambda on=False: self.set_typeart_limit(bool(on)),
          None, 'clip', checkable=True,
          tip=tr('Les nouveaux reliefs ne se posent que sur le relief existant'))
        a('relief_z_align', tr('Recalage en Z'), lambda _=False: self.relief_op('relief_z_align'), None, 'blend',
          tip=tr('Amener le haut, le milieu ou le bas du relief à une cote (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_dynamic', tr('Ajustement dynamique'), lambda _=False: self.relief_op('relief_dynamic'), None, 'blend',
          tip=tr('Nouveau Z max. du relief et courbure de son profil (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_volume', tr('Ajuster au volume'), lambda _=False: self.relief_op('relief_volume'), None, 'blend',
          tip=tr('Étirer les hauteurs du relief entre un Z min. et un Z max. (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_invert', tr('Inverser le relief'), lambda _=False: self.relief_op('relief_invert'), None, 'blend',
          tip=tr('Miroir en Z : les bosses en creux, les creux en bosses (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_slice', tr('Trancher'), lambda _=False: self.relief_op('relief_slice'), None, 'blend',
          tip=tr('Garder le relief entre deux cotes (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_raise', tr('Rehausser les détails'), lambda _=False: self.relief_op('relief_raise'), None, 'blend',
          tip=tr('Accentuer les petits reliefs (masque flou) (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_basrelief', tr('Bas-relief'), lambda _=False: self.relief_op('relief_basrelief'), None, 'blend',
          tip=tr('Ramener le relief à une faible profondeur en gardant ses détails (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_wrap', tr('Enrouler sur un relief'), lambda _=False: self.relief_wrap(), None, 'shadow',
          tip=tr('Le second relief choisi, enroulé sur le premier en gardant ses dimensions le long de la surface : '
                 'parallèle, sphérique ou cylindrique, en une ou plusieurs copies'))
        a('relief_place', tr('Poser'), lambda _=False: self.relief_place(), None, 'shadow',
          tip=tr('Poser le relief choisi en second sur le premier : point le plus bas ou plan de base au niveau '
                 'du point le plus haut du dessous, ou plan de base qui suit la surface'))
        a('relief_level', tr('Aligner un plan à zéro'), lambda _=False: self.relief_level(), None, 'blend',
          tip=tr('Relief palpé de travers : le plan passant par le relief sous trois marqueurs choisis est ramené '
                 'à Z 0 (relief redressé)'))
        a('relief_slices', tr('Tranches'), lambda _=False: self.relief_slices(), None, 'contour_move',
          tip=tr('Les contours du relief choisi à des cotes successives (courbes de niveau) — pour retrouver le '
                 'contour d\'un objet palpé'))
        a('relief_keep', tr('Effacer une partie'), lambda _=False: self.relief_keep(), None, 'delete',
          tip=tr('Garder seulement le relief dans les formes fermées choisies (Ctrl : effacer celui de ces formes)'))
        a('relief_extract', tr('Extraire une partie'), lambda _=False: self.relief_extract(), None, 'copy',
          tip=tr('Le relief dans les formes fermées choisies devient un relief à part, recadré ; ôté de '
                 'l\'original (Ctrl : laissé dans l\'original)'))
        a('relief_prism', tr('Mode prismatique'), lambda _=False: self.relief_prism(), None, 'shadow',
          tip=tr('Des lettres ou des objets à Z constant, le profil sur leur bord. '
                 'Sélectionnez le texte ou l’objet, puis le profil (une courbe ouverte)'))
        a('relief_facets', tr('Facettes au bord'), lambda _=False: self.relief_op('relief_facets'), None, 'blend',
          tip=tr('Autour du relief, une pente descend de son bord jusqu’à zéro : le bord à pic s’adoucit'))
        a('view_light', tr('Éclairage'), lambda _=False: self.view_light(), None, 'view_3d',
          tip=tr('Régler la direction de la lumière dans la vue 3D'))
        a('group_reverse', tr('Inverser l’ordre'), lambda _=False: self.group_reverse(), None, 'order_backward',
          tip=tr('Les objets de chaque groupe et les contours de chaque objet combiné passent dans l’ordre inverse (l’ordre '
                 'd’usinage aussi)'))
        a('relief_border', tr('Bordure'), lambda _=False: self.relief_op('relief_border'), None, 'blend',
          tip=tr('Le relief choisi prolongé autour des formes fermées choisies, sur une largeur : dans la '
                 'continuité de son bord, ou à plat à un Z donné (sans sortir du relief)'))
        a('relief_fill', tr('Remplir les trous'), lambda _=False: self.relief_op('relief_fill'), None, 'blend',
          tip=tr('Combler les cuvettes fermées jusqu\'à leur bord (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_punch', tr('Matrice/Poinçon'), lambda _=False: self.relief_op('relief_punch'), None, 'blend',
          tip=tr('Poinçon et matrice (empreinte retournée, en creux) d\'un relief, avec un jeu (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_tool', tr('Adapter à un outil'), lambda _=False: self.relief_op('relief_tool'), None, 'blend',
          tip=tr('Ce que l\'outil choisi peut usiner : parois dépouillées, détails trop fins comblés (dans les formes fermées choisies avec lui, sinon partout)'))
        a('relief_copy_linear', tr('Multicopie linéaire'), lambda _=False: self.relief_copy('linear'), None,
          'fill_plate', tip=tr('Recopier le relief d\'une zone (forme fermée choisie avec lui) en lignes et colonnes, '
                               'dans le relief'))
        a('relief_copy_circular', tr('Multicopie circulaire'), lambda _=False: self.relief_copy('circular'), None,
          'fill_plate', tip=tr('Recopier le relief d\'une zone autour d\'un centre (marqueur, sinon le centre de la '
                               'zone)'))
        a('relief_copy_curve', tr('Perlage'), lambda _=False: self.relief_copy('curve'), None, 'fill_plate',
          tip=tr('Recopier le relief d\'une zone le long d\'une courbe choisie avec lui'))
        a('cad_divide', tr('Diviser (repères)'), lambda _=False: self.cad_points('divide'), None, 'ruler',
          tip=tr('Repères en parts égales le long de la courbe choisie'))
        a('cad_measure', tr('Mesurer (repères)'), lambda _=False: self.cad_points('measure'), None, 'ruler',
          tip=tr('Un repère tous les n mm le long de la courbe choisie'))
        a('cad_lengthen', tr('Allonger'), lambda _=False: self.cad_lengthen(), None, 'segment',
          tip=tr('Allonger ou raccourcir un contour ouvert : de Δ, jusqu\'à une longueur, ou en pourcentage'))
        a('cad_change', tr('Changer par un point'), lambda _=False: self.cad_change(), None, 'change_point',
          tip=tr('Cliquer un point : le bout le plus proche de chaque trait droit choisi y vient, chaque cercle '
                 'choisi passe par lui (même centre), un texte choisi seul y est posé'))
        a('cad_center_marks', tr('Repères de centre'), lambda _=False: self.cad_center_marks(), None, 'holes',
          tip=tr('Une croix au centre de chaque cercle ou arc choisi (avec traits débordants au choix)'))
        a('cad_massprop', tr('Propriétés de masse'), lambda _=False: self.cad_massprop(), None, 'area',
          tip=tr('Aire, périmètre, centre de gravité, moments d\'inertie des formes fermées choisies'))
        a('fx_zigzag', tr('Zigzag'), lambda _=False: self.distort('zigzag'), None, 'envelope',
          tip=tr('Faire onduler le tracé de part et d\'autre de lui-même : pointes ou vagues arrondies'))
        a('fx_roughen', tr('Rugosité'), lambda _=False: self.distort('roughen'), None, 'envelope',
          tip=tr('Écarter au hasard les points du tracé : bord irrégulier, effet tracé à la main'))
        a('fx_pucker', tr('Contracter / dilater'), lambda _=False: self.distort('pucker'), None, 'envelope',
          tip=tr('Dilater : côtés bombés ; contracter : pointes vers l\'extérieur'))
        a('fx_twist', tr('Torsion'), lambda _=False: self.distort('twist'), None, 'envelope',
          tip=tr('Tourner le dessin, d\'autant plus qu\'on est près de son centre'))
        a('fx_scallop', tr('Festons'), lambda _=False: self.distort('scallop'), None, 'fx_scallop',
          tip=tr('Bord en festons : arcs réguliers bombés vers l\'extérieur, qui se rejoignent aux coins '
                 '(cadre de plaque, nuage de révision)'))
        a('export_stl', tr('Exporter en STL…'), lambda _=False: self.export_stl(), None, 'export',
          tip=tr('Les reliefs choisis (sur un socle) et les formes fermées choisies (extrudées) en STL : '
                 'impression 3D, autre logiciel de FAO'))
        a('relief_primitive', tr('Primitive 3D'), lambda _=False: self.relief_primitive(), None, 'shadow',
          tip=tr('Sphère, ellipsoïde, cône, cylindre couché, tore ou pavé en relief — sur les marqueurs choisis, '
                 'au centre des objets choisis ou du relief choisi ; combinable avec le relief choisi'))
        for k, kind, label in (('sphere', 'sphere', tr('Sphère')), ('cylinder', 'cylindre', tr('Cylindre couché')),
                               ('cone', 'cone', tr('Cône')), ('torus', 'tore', tr('Tore')),
                               ('ellipsoid', 'ellipsoide', tr('Ellipsoïde')), ('box', 'pave', tr('Pavé'))):
            a(f'relief_{k}', label, lambda _=False, kk=kind: self.relief_primitive(kind=kk), None, 'shadow',
              tip=tr('{0} en relief — sur les marqueurs choisis, au centre des objets choisis ou du relief choisi'
                     ).format(label))
        for k, label, ico, tip in (
                ('box', tr('Pavé'), 'rect', tr('Volume : pavé (longueur, largeur, hauteur)')),
                ('wedge', tr('Coin'), 'polygon', tr('Volume : coin — pavé coupé en biais, pleine hauteur d\'un côté')),
                ('cylinder', tr('Cylindre'), 'ellipse', tr('Volume : cylindre d\'axe vertical')),
                ('cone', tr('Cône'), 'star', tr('Volume : cône ou tronc de cône (rayon du dessus)')),
                ('sphere', tr('Sphère'), 'ellipse', tr('Volume : sphère')),
                ('pyramid', tr('Pyramide'), 'polygon', tr('Volume : pyramide ou tronc, nombre de côtés au choix')),
                ('torus', tr('Tore'), 'ellipse', tr('Volume : tore (anneau)'))):
            a(f'solid_{k}', label, lambda _=False, kk=k: self.solid_primitive(kk), None, ico,
              tip=tip + tr(' — sur les marqueurs choisis, au centre des objets choisis, sinon au centre de la plaque'))
        a('solid_extrude', tr('Extrusion'), lambda _=False: self.solid_extrude(), None, 'shadow',
          tip=tr('Les formes fermées choisies tirées en volumes (hauteur, angle de dépouille, hauteur de départ) ; '
                 'les trous restent des trous. D\'un côté, symétrique, des deux côtés ou à travers les volumes '
                 'choisis ; nouveaux volumes, ou réunis aux volumes choisis, soustraits ou en commun avec eux'))
        a('solid_revolve', tr('Révolution'), lambda _=False: self.solid_revolve(), None, 'rotate',
          tip=tr('Les formes fermées choisies tournées autour d\'un axe (deux marqueurs, ou une droite choisie avec '
                 'elles ; sinon la verticale de leur point le plus à gauche)'))
        for k, label, ico, tip in (('union', tr('Union'), 'union', tr('Les volumes choisis réunis en un seul')),
                                   ('subtract', tr('Soustraction'), 'difference',
                                    tr('Le premier volume choisi, moins les suivants')),
                                   ('intersect', tr('Intersection'), 'intersect',
                                    tr('La partie commune aux volumes choisis'))):
            a(f'solid_{k}', label, lambda _=False, kk=k: self.solid_boolean(kk), None, ico, tip=tip)
        a('solid_to_relief', tr('Volume en relief'), lambda _=False: self.solid_to_relief(), None, 'shadow',
          tip=tr('Les volumes choisis vus de dessus en relief (carte de hauteurs) — à usiner avec les parcours 3D '
                 '(Relief, Finition)'))
        a('relief_to_solid', tr('Relief en volume'), lambda _=False: self.relief_to_solid(), None, 'shadow',
          tip=tr('Les reliefs choisis en volumes (avec un socle) — pour les booléens et l\'export STL'))
        a('solid_import', tr('Importer un volume'), lambda _=False: self.solid_import(), None, 'import',
          tip=tr('Un fichier STL (maillage fermé) ajouté au dessin comme volume'))
        for k, label, ico, tip in (
                ('move_z', tr('Déplacer en Z'), 'distribute_v', tr('Monter ou descendre les volumes choisis')),
                ('align3d', tr('Aligner'), 'align_center',
                 tr('Les volumes choisis alignés sur le premier choisi, qui ne bouge pas : côtés ou centres '
                    'alignés, contre lui, posés dessus ou dessous, axe par axe')),
                ('rotate3d', tr('Rotation 3D'), 'rotate',
                 tr('Les volumes choisis tournés autour d\'un axe X, Y ou Z passant par leur centre')),
                ('permute', tr('Permuter les plans'), 'rotate',
                 tr('X Y Z devient Z X Y à chaque clic, sur place : trois clics rendent la pièce d\'origine. '
                    'Avec Maj, l\'original reste et le résultat se pose à côté')),
                ('scale3d', tr('Échelle 3D'), 'scale3d',
                 tr('Les volumes choisis mis à l\'échelle, d\'un même facteur ou par axe (compensation de retrait…), '
                    'autour du centre de leur dessous, de leur centre ou de l\'origine')),
                ('mirror_z', tr('Symétrie en Z'), 'mirror_v',
                 tr('Les volumes choisis retournés par un plan horizontal (copie possible)')),
                ('slice', tr('Couper'), 'cut', tr('Les volumes choisis coupés par un plan horizontal (Z), '
                                                  'vertical (X, Y) ou vertical par un trait choisi avec eux ; '
                                                  'garder un côté ou les deux')),
                ('section', tr('Section'), 'hatch', tr('Contour 2D des volumes choisis à une hauteur donnée')),
                ('flatshot', tr('Vue à plat'), 'view_2d', tr('Contour 2D des volumes choisis vus de dessus, de face '
                                                              'ou de côté, posé à droite d\'eux')),
                ('interfere', tr('Interférence'), 'intersect',
                 tr('Les volumes choisis qui se chevauchent : volume commun de chaque paire (et en volumes)')),
                ('compare', tr('Comparer deux volumes'), 'compare',
                 tr('Deux versions d\'une pièce posées l\'une sur l\'autre : écart des surfaces (plus grand, '
                    'moyen, lieu) et régions de matière du premier seulement ou du second seulement')),
                ('clearance', tr('Jeu entre volumes'), 'measure',
                 tr('Les volumes choisis qui se chevauchent, se touchent ou sont plus proches qu\'un jeu donné '
                    '(distance et lieu), et le plus proche voisin de chacun')),
                ('separate', tr('Séparer'), 'uncombine', tr('Les corps disjoints d\'un volume en volumes à part')),
                ('cells', tr('Cellules'), 'cells',
                 tr('Les morceaux délimités par les volumes choisis (dans certains, hors des autres) et les vides '
                    'qu\'ils enferment (empreinte d\'un moule fermé), en volumes à part')),
                ('array_z', tr('Réseau en Z'), 'duplicate',
                 tr('Copies des volumes choisis empilées en hauteur (nombre, pas, rotation de l\'une à l\'autre : '
                    'escalier tournant…)'))):
            a(f'solid_{k}', label, lambda _=False, kk=k: getattr(self, f'solid_{kk}')(), None, ico, tip=tip)
        a('solid_sweep', tr('Balayage 3D'), lambda _=False: self.solid_sweep(), None, 'stroke',
          tip=tr('Profils fermés tirés le long d\'un chemin (choisir le chemin d\'abord, puis les profils) : '
                 'tube, moulure, rampe ; torsion et échelle d\'arrivée en option'))
        a('solid_loft', tr('Lissage 3D'), lambda _=False: self.solid_loft(), None, 'blend',
          tip=tr('Volume passant par les contours fermés choisis, posés l\'un au-dessus de l\'autre dans '
                 'l\'ordre du choix (bas d\'abord) ; réglé ou arrondi'))
        a('solid_polysolid', tr('Mur'), lambda _=False: self.solid_polysolid(), None, 'double_line',
          tip=tr('Mur de largeur et de hauteur données le long des traits choisis (à gauche, au milieu ou à '
                 'droite du trait)'))
        a('solid_coil', tr('Ressort'), lambda _=False: self.solid_coil(), None, 'coil',
          tip=tr('Ressort d\'axe vertical : section ronde ou carrée enroulée en hélice (diamètre, pas, tours), sur '
                 'les marqueurs ou les cercles choisis (leur diamètre), sinon au centre de la plaque'))
        a('solid_thread', tr('Filetage'), lambda _=False: self.solid_thread(), None, 'thread',
          tip=tr('Filetage ISO modélisé : tige filetée sur les marqueurs ou les cercles choisis, ou taraudage du '
                 'volume choisi à ces endroits (M8, M8x1… ; vide : d\'après le diamètre du cercle)'))
        a('solid_hole', tr('Perçage 3D'), lambda _=False: self.solid_hole(), None, 'hole3d',
          tip=tr('Perçages dans le volume choisi, depuis son dessus, sur les marqueurs ou les cercles choisis (leur '
                 'diamètre) : simple, lamé ou fraisé ; borgne (pointe de foret en option) ou débouchant'))
        a('solid_pipe', tr('Tube'), lambda _=False: self.solid_pipe(), None, 'pipe',
          tip=tr('Tube plein ou creux (diamètre, paroi) le long des traits choisis, posé sur le plan ou à une hauteur '
                 'donnée'))
        a('solid_bounding', tr('Volume englobant'), lambda _=False: self.solid_bounding(), None, 'bounding',
          tip=tr('Pavé ou cylindre autour des volumes choisis, grossi d\'une marge : brut de la pièce'))
        a('solid_rib', tr('Nervure'), lambda _=False: self.solid_rib(), None, 'rib',
          tip=tr('Mur d\'épaisseur donnée le long des traits choisis, réuni au volume choisi : du dessous jusqu\'à '
                 'son dessus (ou une hauteur), prolongé d\'une paroi à l\'autre'))
        a('solid_boss', tr('Bossage'), lambda _=False: self.solid_boss(), None, 'boss',
          tip=tr('Bossage plastique sur le volume choisi, posé sur le dessus de la matière aux marqueurs ou aux '
                 'cercles choisis : fût en dépouille, trou, nervures rayonnantes'))
        a('solid_lip', tr('Lèvre ou rainure'), lambda _=False: self.solid_lip(), None, 'lip',
          tip=tr('Lèvre en relief ou rainure creusée le long du bord des volumes coqués ouverts choisis, contre '
                 'l\'arête intérieure ou extérieure : la lèvre d\'une moitié entre dans la rainure de l\'autre'))
        a('solid_snap_fit', tr('Clip'), lambda _=False: self.solid_snap_fit(), None, 'snap_fit',
          tip=tr('Clips à crochet aux marqueurs choisis : bras vertical en porte-à-faux posé sur le dessus du '
                 'volume choisi et réuni à lui, ou volume à part'))
        a('solid_rest', tr('Appui'), lambda _=False: self.solid_rest(), None, 'rest_pad',
          tip=tr('Appuis aux marqueurs choisis : plots ronds ou rectangulaires, pleins ou creux, en dépouille, '
                 'posés sur le dessus du volume choisi et réunis à lui, ou volumes à part'))
        a('solid_sheet', tr('Tôle pliée'), lambda _=False: self.solid_sheet(), None, 'bent_sheet',
          tip=tr('Tôle pliée debout le long des chaînes de traits droits choisies, plis au rayon intérieur, et son '
                 'développé à plat (facteur K) avec les axes de pli'))
        a('solid_tray', tr('Bac en tôle'), lambda _=False: self.solid_tray(), None, 'sheet_tray',
          tip=tr('Bac en tôle dans les contours convexes choisis : fond plat, bord tombé relevé à 90° sur chaque '
                 'côté, coins ouverts, et son développé en croix (facteur K) avec les axes de pli'))
        a('solid_fold', tr('Plier la tôle'), lambda _=False: self.solid_fold(), None, 'sheet_fold',
          tip=tr('Le flan dessiné à plat (contours fermés choisis, trous compris) plié le long des traits choisis, '
                 'au rayon intérieur, du côté le plus petit de chaque trait ; la zone de pli suit le facteur K'))
        a('solid_frame', tr('Profilé'), lambda _=False: self.solid_frame(), None, 'frame',
          tip=tr('Profilés (plat, rond, tubes, cornière, U, I) couchés le long des traits choisis, coins en onglet, '
                 'ou en poteaux sur les marqueurs choisis'))
        a('solid_analysis', tr('Analyse de surface'), lambda _=False: self.solid_analysis(), None, 'draft_analysis',
          tip=tr('La pièce 3D en couleurs : dépouille de ses faces vers une direction de démoulage (vert, jaune, '
                 'rouge), ou faces atteintes le long d\'une direction, outil vertical ou démoulage (vert, rouge)'))
        a('solid_wrap_emboss', tr('Relief sur cylindre'), lambda _=False: self.solid_wrap_emboss(), None,
          'wrap_emboss',
          tip=tr('Les formes fermées et les textes choisis, dessinés au-dessus d\'un volume cylindrique couché (axe X '
                 'ou Y), enroulés sur lui : en relief ou gravés'))
        for k, label, ico, tip in (
                ('shell', tr('Coque'), 'offset', tr('Les volumes choisis évidés : parois d\'épaisseur donnée, prises '
                                                    'dedans, dehors ou des deux côtés ; fermés ou ouverts d\'un ou '
                                                    'de plusieurs côtés (dessus, dessous, X, Y)')),
                ('round', tr('Arrondir les arêtes'), 'fillet',
                 tr('Toutes les arêtes vives des volumes choisis arrondies au rayon donné (saillantes, et rentrantes '
                    'si voulu)')),
                ('offset', tr('Décaler le volume'), 'offset',
                 tr('Les volumes choisis grossis (arêtes arrondies) ou amincis d\'une distance donnée')),
                ('presspull', tr('Tirer / pousser'), 'distribute_v',
                 tr('Les formes fermées choisies avec un volume, posées sur son dessus : tirées vers le haut '
                    '(ajoutées) ou poussées dans la matière (creusées)')),
                ('smooth', tr('Lisser le maillage'), 'blend',
                 tr('Les volumes choisis lissés : facettes subdivisées, arêtes vives gardées au-delà d\'un angle'))):
            a(f'solid_{k}', label, lambda _=False, kk=k: getattr(self, f'solid_{kk}')(), None, ico, tip=tip)
        a('solid_massprop', tr('Propriétés de masse'), lambda _=False: self.solid_massprop(), None, 'measure',
          tip=tr('Volume, aire, centre de gravité, encombrement et masse des volumes choisis'))
        a('relief_revolution', tr('Dôme par profil'), lambda _=False: self.relief_revolution(), None, 'shadow',
          tip=tr('Le profil choisi (trait ouvert : X = distance à l\'axe, Y = hauteur) tourné autour d\'un axe '
                 'vertical, au marqueur choisi (sinon à son point le plus à gauche), sur un tour ou une partie'))
        a('relief_bilinear', tr('Surface bilinéaire'), lambda _=False: self.relief_bilinear(), None, 'shadow',
          tip=tr('Surface réglée par les hauteurs de ses quatre coins — sur l\'encombrement des formes fermées '
                 'choisies (dans leur intérieur), du relief choisi ou de la plaque'))
        a('cam_view_nc', tr('Visualiser un programme en 3D…'), lambda _=False: self.view_nc_program(), None,
          'view_3d', tip=tr('Programme machine (ISO, Heidenhain, et les langages des plugins : SimPL…) lu et '
                            'montré en 3D filaire, seul, pour le vérifier avant de le lancer'))
        a('cam_open_nc', tr('Lire un programme ISO…'), lambda _=False: self.open_nc_program(), None, 'open',
          tip=tr('Un programme ISO (G-code) d\'une autre machine ou d\'un autre logiciel affiché parmi les '
                 'parcours, pour le voir et le simuler avant de le lancer'))
        a('rest_preview', tr('Reste de matière'), lambda _=False: self.rest_preview(), None, 'cam',
          tip=tr('Aperçu : les zones des formes fermées choisies que l\'outil ne peut pas vider (angles, passages '
                 'étroits), posées en surfaces sur un calque à part'))
        a('relief_model3d', tr('Relief d\'un modèle 3D'), lambda _=False: self.relief_model3d(), None, 'shadow',
          tip=tr('Une pièce 3D (STL, STEP, 3D XML) vue d\'un côté devient un relief, combinable avec le relief choisi'))
        a('relief_photo', tr('Relief d\'une image'), lambda _=False: self.relief_texture('photo'), None, 'shadow',
          tip=tr('Une image (photo, logo) en relief : du noir au blanc, des cotes choisies (PhotoArt)'))
        a('relief_fractal', tr('Texturing algorithmique'), lambda _=False: self.relief_texture('fractal'), None,
          'texture', tip=tr('Texture fractale (standard, focale, rayures, concentrique) sur le relief ou dans les '
                            'formes fermées choisies'))
        a('relief_seamless', tr('Texture raccordable'), lambda _=False: self.relief_op('relief_seamless'), None,
          'texture', tip=tr('Rendre le relief raccordable : ses bords opposés se raccordent en pavage'))
        a('relief_tile', tr('Remplissage par texture'), lambda _=False: self.relief_tile(), None, 'texture',
          tip=tr('Répéter un petit relief (le motif) en pavage dans les formes fermées choisies, sur le relief '
                 'choisi ou en nouveau relief'))
        a('relief_weave', tr('Tissage'), lambda _=False: self.relief_texture('weave'), None, 'texture',
          tip=tr('Fils entrelacés (deux nappes croisées) sur le relief ou dans les formes fermées choisies'))
        a('sculpt_brush', tr('Pinceau…'), lambda _=False: self.sculpt_dialog(), None, 'blend',
          tip=tr('Pinceau de SculptArt : type (ajouter, creuser, lisser, aplanir, bruit), rayon, force'))
        a('galbe_smooth', tr('Lissage'), lambda _=False: self.galbe_smooth(), None, 'blend',
          tip=tr('Lisser un galbe : tout le galbe, ou la zone des formes sélectionnées avec lui'))
        a('code_plate', tr('Plaque codée'), lambda _=False: self.code_plate(), None, 'barcode',
          tip=tr('Sur deux cadres sélectionnés : le code dans le plus grand, son texte lisible dans l\'autre, '
                 'chacun ajusté à son cadre ; le texte suit toujours le code'))
        a('dedupe', tr('Superposés'), self.dedupe_dialog, 'à', 'dedupe',
          tip=tr('Supprimer les contours superposés (doublons), tout de suite avec les derniers réglages ; '
                 'Ctrl+clic : la fenêtre'))
        a('chain', tr('Raccorder'), self.chain_dialog, None, 'chain',
          tip=tr('Raccorder les contours ouverts dont les extrémités se touchent (import DXF…) '
                 'et fermer les boucles ; Ctrl+clic : les distances'))
        a('reverse', tr('Inverser le sens'), self.reverse_contours, None, 'direction',
          tip=tr('Inverser le sens de parcours des contours sélectionnés'))
        a('update', tr('Mises à jour'), lambda: self.check_updates(silent=False), None, 'update',
          tip=tr('Rechercher une nouvelle version'))
        a('app_update', tr('Mettre à jour l’application…'), lambda _=False: self.update_application(), None,
          'update', tip=tr('Chercher une version plus récente (manifeste de la source des mises à jour, archive '
                           'portable déposée dans le dossier réglé, F10 › Mises à jour), dire ce qui est trouvé, '
                           'puis l’installer'))
        a('favorites', tr('Favoris…'), lambda _=False: self.favorites_dialog(), None, 'star',
          tip=tr('Les favoris (barre de boutons du haut) : ajouter, retirer, ranger, libellés'))
        a('shortcuts', tr('Raccourcis clavier'), self.shortcuts_dialog, None, 'options',
          tip=tr('Jeu de raccourcis (TypeEdit ou VectorDrive), import d\'un TeTurboKey.ini, réglage par commande'))
        a('node_start', tr('Point de départ'), lambda _=False: self.node_start(), 'O', 'node',
          tip=tr('Le départ d\'un contour, et celui de son usinage (O, comme TypeEdit) : en Mode Point, le point '
                 'sélectionné (contour ouvert : une de ses extrémités) ; sinon, un clic près d\'un contour'))
        a('center_plate_h', tr('Centrer plaque H'), lambda: self.center_on_plate('h'), None, 'center_plate',
          tip=tr('Centrer horizontalement la sélection sur la plaque'))
        a('center_plate_v', tr('Centrer plaque V'), lambda: self.center_on_plate('v'), None, 'center_plate',
          tip=tr('Centrer verticalement la sélection sur la plaque'))
        a('remove_dup_points', tr('Points doubles'), self.remove_duplicate_points, None, 'dedupe',
          tip=tr('Supprimer les points confondus des contours sélectionnés (segments de longueur nulle)'))
        a('tool_library', tr('Bibliothèque d\'outils'), lambda: self._cam('tool_library'), None, 'tools',
          tip=tr('Outils : bibliothèque, cotes, catalogues en ligne, dessins DXF et STEP, import et export '
                 '(TypeEdit, NeoDrive, CSV, ISO 13399)'))
        a('cam_paths_2d', tr('Trajectoires 2D'), lambda: self.show_toolpaths('2d'), None, 'view_2d',
          tip=tr('Parcours calculés sur le dessin'))
        a('cam_paths_3d', tr('Trajectoires 3D'), lambda: self.show_toolpaths('3d'), None, 'view_3d',
          tip=tr('Parcours calculés en 3D, au-dessus de la matière (plongées, rapides, profondeurs)'))
        a('cam_sim_3d', tr('Simulation 3D'), lambda: self.show_toolpaths('sim3d'), None, 'view_3d',
          tip=tr('Enlèvement de matière des parcours calculés, en 3D'))
        a('special_tool', tr('Outil spécial'), lambda _=False: self.special_tool(), None, 'tools',
          tip=tr('Créer un outil de forme : sélectionner son profil (trait ouvert, de la pointe vers la queue), '
                 'puis deux marqueurs l\'un au-dessus de l\'autre sur l\'axe de l\'outil'))
        a('measure_volume', tr('Mesure de volume'), lambda _=False: self.measure_volume(), None, 'area',
          tip=tr('Volume des reliefs choisis, sinon volume de matière enlevé par les parcours cochés '
                 '(simulation)'))
        a('image_edit', tr('Éditer l\'image'), lambda _=False: self.image_edit(), None, 'trace',
          tip=tr('Ouvrir l\'image choisie dans l\'éditeur d\'images du poste ; à chaque enregistrement, '
                 'elle est reprise dans le dessin, à sa place'))
        a('image_panel', tr('Images du dessin'), lambda _=False: self.image_window(), None, 'trace',
          tip=tr('Une image (photo, scan) derrière le dessin : opacité, sous les contours, verrou, calage par deux '
                 'points, contours en filaire au-dessus pour comparer'))
        a('image_compare', tr('Comparer à l’image'), self._toggle_image_compare, None, 'trace', checkable=True,
          tip=tr('Les contours en filaire, d’une couleur qui tranche, au-dessus des images : pour contrôler un tracé '
                 'sur la photo ou le scan. La couleur : « Images du dessin »'))
        a('image_fit', tr('Caler l’image'), lambda _=False: self.image_fit(), None, 'trace',
          tip=tr('Deux repères cliqués sur l’image, et leur place sur le dessin : l’image est déplacée, tournée et mise '
                 'à l’échelle (Entrée après la première paire : déplacée ; Maj au dernier clic : même échelle)'))
        a('image_crop', tr('Rogner l’image'), lambda _=False: self.image_crop(), None, 'trace',
          tip=tr('Glissez un rectangle sur l’image : elle ne garde que ce qu’il couvre, à la même place (annulable)'))
        a('image_gap', tr('Écarts image / contours'), lambda on=False: self.toggle_image_gap(bool(on)), None, 'trace',
          checkable=True,
          tip=tr('En rouge, le sombre de l’image qu’aucun contour fermé ne couvre ; en bleu, les contours fermés sans rien '
                 'de sombre dessous. Suit le dessin ; le seuil : « Images du dessin » (automatique sinon)'))
        a('setup_sheet', tr('Fiche de réglage'), lambda _=False: self.setup_sheet(), None, 'print',
          tip=tr('Feuille d\'atelier à imprimer : plaque, outils, opérations dans l\'ordre, temps estimés, '
                 'avertissements et vue des trajectoires (HTML)'))
        a('cam_to_drawing', tr('Parcours en dessin'), lambda _=False: self.cam_to_drawing(), None, 'polyline',
          tip=tr('Les trajectoires cochées (centre de l\'outil) deviennent des traits du dessin, dans un calque '
                 '« Parcours », pour les retoucher ou les exporter'))
        a('cam_local_projection', tr('Projection locale'), lambda _=False: self.cam_local_projection(), None,
          'wrap_cylinder', tip=tr('Poser le parcours de l\'opération choisie sur une pièce 3D le long d\'une courbe '
                                  'guide : sélectionner la courbe (sur la vue de dessus de la pièce), puis cette '
                                  'commande'))
        a('overlay_paths', tr('Opérations en plein écran'), lambda _=False: self.toggle_overlay('paths'), None,
          'zoom_fit', tip=tr('La fenêtre des outils, opérations et parcours sur tout le plan de travail, opacité '
                             'réglable pour voir le dessin dessous ; la molette zoome toujours le dessin'))
        a('overlay_palette', tr('Créer un parcours en plein écran'), lambda _=False: self.toggle_overlay('palette'),
          None, 'zoom_fit', tip=tr('La fenêtre « Créer un parcours » sur tout le plan de travail, opacité réglable ; '
                                   'la molette zoome toujours le dessin'))
        a('cam_simulate', tr('Simuler l\'usinage'), lambda: self._cam('simulate'), None, 'cam_compute',
          tip=tr('Simulation d\'enlèvement de matière des parcours cochés'))
        a('cam_wrap_cylinder', tr('Enroulement cylindrique'), lambda _=False: self._cam_wrap('cylindre'), None,
          'wrap_cylinder', tip=tr('Enrouler le parcours de l\'opération choisie sur une pièce cylindrique couchée '
                                  '(machine 3 axes : Z suit la surface)'))
        a('cam_project', tr('Projection parallèle'), lambda _=False: self._cam_wrap('surface'), None,
          'wrap_cylinder', tip=tr('Projeter le parcours de l\'opération choisie sur la surface d\'une pièce STEP '
                                  '(machine 3 axes : Z suit la surface)'))
        a('cam_wrap_cone', tr('Enroulement conique'), lambda _=False: self._cam_wrap('cone'), None,
          'wrap_cone', tip=tr('Enrouler le parcours de l\'opération choisie sur une pièce conique couchée '
                              '(machine 3 axes : Z suit la surface)'))
        self._cam3d_actions(a)
        self._stepgen_actions(a)
        from ...plugins import REGISTRY
        for spec in REGISTRY.actions:
            a(spec.key, tr(spec.label), lambda _=False, sp=spec: sp.slot(self), spec.shortcut or None,
              spec.icon or None, tip=tr(spec.tip) if spec.tip else None)
        from ...cam import machines as MC
        for m in MC.all_machines():                      # ruban FAO : un bouton par machine (déclarées par les plugins)
            a(f'machine_{m.key}', tr(m.label), lambda _=False, k=m.key: self.set_machine(k), None, 'cam_post',
              tip=self._machine_tip(m))
            self.A[f'machine_{m.key}'].setCheckable(True)
        a('laser_coupon', tr('Coupon d\'essai laser…'), lambda: self._cam('laser_coupon'), None, 'grid',
          tip=tr('Une grille de cases gravées à des puissances et des vitesses différentes, pour choisir les réglages '
                 'd\'une matière'))
        from ..cam_panel import presets
        for key, (label, _kind, _kw, _tk) in presets().items():
            a(f'cam_new_{key}', tr(label), lambda _=False, k=key: self._cam_new(k), None, 'cam',
              tip=tr('Nouveau parcours : {0} (sur la sélection, sinon sur la couleur du calque actif)').format(
                  tr(label).lower()))
