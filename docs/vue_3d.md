# Vue 3D et visualiseur de programmes

## Ouvrir

- **Ctrl+6** (ou Vue › 3D) : la pièce en 3D — le modèle 3D du fichier, les volumes du dessin, les parcours
  FAO (trajectoires ou simulation) ou le relief du dessin (liste « Relief »).
- **FAO › Visualiser un programme en 3D…** : un programme machine lu et montré seul, en filaire, cadré.
  Langages lus : ISO / G-code (arcs dans les plans XY, XZ et YZ), Heidenhain en dialogue texte clair
  (L, CC, C, CR, FMAX, cotes incrémentales), et ceux qu'ajoutent les plugins (par exemple SimPL).
  Le programme est découpé **par outil** (changements T…, TOOL CALL…) : un parcours par outil, nommé
  d'après lui, chacun dans sa couleur. L'outil de chaque parcours est reconnu (un outil de Mes outils dont
  la référence figure dans le programme, sinon les cotes lues : Ø, D, angle).

## Naviguer

| Geste ou touche | Effet |
|---|---|
| glisser (bouton gauche) | tourner (la pièce se voit aussi par-dessous) |
| glisser (bouton droit ou molette enfoncée) | déplacer |
| molette | zoomer vers le curseur |
| flèches | tourner de 15° (gauche, droite) ou 10° (haut, bas) |
| + / − (Page haut / bas) | zoomer |
| pavé numérique 1, 3, 7, 0 | face, côté, dessus, perspective |
| 5 ou O | orthogonale / perspective |
| F ou Origine | tout voir |
| double-clic | perspective |
| Échap | effacer les points mesurés |

## Rectangle de sélection

Clic gauche glissé depuis le vide : un rectangle. La touche **E**, bouton tenu, change ce qu'il prend : objets touchés
(vert) ou entièrement inclus. C'est le même mode qu'en 2D, gardé de l'un à l'autre (F10 › Dessin).

## Onglet de ruban « Vue 3D »

En 3D, la vue occupe toute la place du dessin 2D. Ses réglages sont dans l'onglet de ruban **Vue 3D**, montré
et choisi au passage en 3D ; au retour en 2D, l'onglet d'avant revient. Groupes :

- **Vues** : dessus, tout voir, face, côté, orthogonale (O et 5 cochent le bouton), graveur, isométrique ;
- **Affichage** : filaire, ombré, ombré et arêtes ; transparence (le bouton et son curseur) ; couleurs des
  parcours ; éléments montrés ou masqués : pièce, plaque, trajectoires, rapides, outil, grille, trièdre,
  origine, cotes ;
- **Listes** : Éléments et Usinages, deux panneaux de colonne, masqués d'office, jamais montrés en 2D ;
- **Relief et coupe** : source, relief ×, contours évidés, coupe, finesse ;
- **Lecture** : début, pas arrière, lecture / pause, pas avant, fin, vitesse, curseur, suivre l'outil ;
- **Outils** : recalculer, animation, image, mesurer.

Ruban plié, ou onglet masqué dans l'éditeur de ruban : une barre d'une rangée paraît au-dessus de la vue
(Vues, Affichage, Réglages en menus, et la lecture).

**Légende** : une ligne en haut à gauche de la vue (cotes, temps total). Un clic dessus la déplie (chaque
parcours, sa couleur, son temps, sa longueur) ou la replie ; retenu. Les messages de la vue vont dans la barre
d'état.

## Liste « Éléments »

Dans une colonne (bouton Éléments : montrée ou non, retenu), une case par élément : ceux de la vue 3D,
chaque parcours, chaque corps de la pièce 3D, chaque calque du dessin. Clic droit : **Tout montrer**,
**Tout masquer**, **Seulement celui-ci**.

- Montrer ou masquer un élément ne recalcule ni ne recharge rien : la vue change tout de suite.
- La case d'un parcours est son œil (panneau FAO, calque Trajectoires) ; **Trajectoires** est le calque
  Trajectoires du dessin (2D et 3D) ; la case d'un calque, sa visibilité dans le dessin (un relief tiré du
  dessin est alors recalculé). « Tout masquer » masque donc aussi le calque Trajectoires en 2D.
- Œil d'un parcours fermé : en simulation, ses traits sont masqués (la matière enlevée reste) ; en
  trajectoires, elles seules sont retracées. Après « Simuler » d'une seule opération, la simulation de tous
  les parcours est refaite.
- Les éléments masqués sont retenus par l'onglet du dessin ; un onglet neuf montre tout sauf les rapides.

## Lire et mesurer

- **Grille** au sol (pas affiché en haut à gauche), **Cotes** de la pièce (X × Y × Z) et légende.
- **Couleur par parcours** (légende avec le temps estimé et la longueur en avance de chacun, et le
  total), **par profondeur** (échelle surface → fond) ou **unie**.
- **Clic sur une trajectoire** : coordonnées du point le plus proche (profondeur vraie, même relief
  exagéré) ; second clic : distance et ΔX, ΔY, ΔZ.
- **Lecture** pas à pas (ruban Vue 3D) : curseur, vitesse, outil dessiné à sa taille, temps écoulé sur le temps
  total, « Suivre l'outil » pour garder la vue centrée sur lui.
- **Image…** : la vue enregistrée en PNG ou JPEG.
- Filaire : les trajectoires et les arêtes de la plaque ; bouton **Plaque** relâché : la plaque est masquée.
- **Finesse** (normale, fine, très fine) : la simulation et le relief sont calculés sur 1, 4 ou 16 millions
  de points et la surface affichée est plus détaillée — pour les gravures fines d'une grande pièce. Sur un
  programme de 900 000 mouvements (pièce de 520 × 200 mm) : 7,6 s, 9 s, 10,8 s.

## Programme lu : brut et durée de la machine

- Le **brut** déclaré par le programme (BLK FORM d'un programme Heidenhain, ou donné par le lecteur d'un
  plugin) remplace la plaque du dessin : la simulation part de ce bloc.
- La **durée calculée par la machine**, quand un plugin la lit (fichiers que la machine joint au
  programme), s'ajoute à la légende sous le temps estimé.

Les temps sont estimés d'après les avances : celles du réglage FAO pour les parcours calculés, celles
écrites dans le programme (F…) pour un programme lu.
