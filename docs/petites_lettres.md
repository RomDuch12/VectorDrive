# Graver de très petites lettres : quatre outils

Un logo ou un texte en relief dans un cadre, dont l'intérieur des P, R, A ou o fait environ un demi-millimètre. Réglages
pour du laiton, profondeur 1,5 mm. Les quatre opérations visent **les mêmes formes**, dans cet ordre.

| | Outil | Opération | Réglages qui comptent |
|---|---|---|---|
| 1 | Fraise Ø 2 | Détourage, côté extérieur | Profondeur 1,5, en 1 passe ; Surépaisseur 0,2. Sans le cadre. |
| 2 | Cône 30°, pointe 0,6 (3006) | Gravure 2,5D | Profondeur 1,5, en 1 passe ; Surépaisseur 0,1 ; « Passe de finition » cochée |
| 3 | Cône 30°, pointe 0,2 (3002) | Gravure 2,5D | Profondeur 1,5 ; « Lier au parcours précédent » |
| 4 | Cône 30°, pointe 0,1 (3001) | Gravure 2,5D | Profondeur 0,5 ; « Passe en Z de la gravure » 0,25 ; « Lier au parcours précédent » |

Les trois gravures : « Finition : bords et tirés d'angle seulement », et « Relief : pas d'usinage entre le passage de la
dernière fraise et le cadre extérieur ».

**La Ø 2 protège le cône de 0,6** : sans elle, il entre à 1,5 mm en pleine matière. Si le contrôle avant usinage dit que ses
formes ne sont plus dans le dessin, les sélectionner de nouveau puis ⟳ sur sa ligne, avant tout programme.

## Avances

Dans « Vitesses », le cadre actif (Ébauche ou Finition) donne l'avance de toute l'opération. Une seule exception : avec une
surépaisseur **et** une passe de finition, l'ébauche prend toujours l'avance d'ébauche, la dernière passe celle de finition.

| Outil | Broche (tr/min) | Ébauche (mm/min) | Plongée (mm/min) |
|---|---|---|---|
| Ø 2 | 40 000 | 3800 | 1000 |
| 3006 | 40 000 | 1600, puis 2000 en finition | 200 |
| 3002 | 40 000 | 500 | 100 |
| 3001 | 36 000 | 250 | 90 |

Pour la 3002 et la 3001, deux façons de faire :

- **Comme TypeEdit** : cadre **Ébauche** actif, 500 et 250, plongées 100 et 90. Le plus sûr pour les pointes fines.
- **Plus vite** : cadre **Finition** actif, 800 pour les deux. À essayer d'abord sur une chute.

Temps estimés sur un logo à nombreuses lettres (Ø 2 + 3006 + 3002 + 3001, en minutes) :

| Réglage | Temps | Total |
|---|---|---|
| TypeEdit, ses parcours | 4 + 18 + 28 + 132 | 182 |
| VectorDrive, avances de TypeEdit | 4 + 16 + 46 + 79 | 145 |
| 3002 et 3001 à 800, plongées 100 et 90 | 4 + 16 + 43 + 65 | 128 |
| 3002 et 3001 à 800, plongées 350 ; 3006 plongée 1200 | 4 + 14 + 26 + 39 | 83 |

Le gain vient surtout des plongées : ces deux pointes descendent plusieurs milliers de fois.

## Avant de lancer

- Le formulaire écrit l'avance de chaque passe, à côté de « Passe en Z de la gravure ».
- « Passe en Z » n'a pas d'effet sur une gravure : c'est « Passe en Z de la gravure » qui compte.
- Le calcul dit combien de poches restent trop petites pour l'outil, et où. Après la 3001, il ne reste normalement que celles
  où une pointe de 0,1 n'entre pas.
- Dans un rond, la pointe descend droit, par paliers : 0,25 mm au plus, ou la « Passe en Z de la gravure » ; 0,1 mm au plus
  pour une pointe de 0,1.
