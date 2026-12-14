"""Touches de la vue 3D reprises de SolidCraft (demande du 12/12 soir : « solidcraft … compatibity/similarity ») :
logique pure, sans Qt — la vue (`ui/view3d.py`) ne fait que l'appeler.

- **F6** : tout voir (comme Origine, F et la touche Début) ;
- **flèches** : tourner la vue de 15° (droite, gauche, haut, bas) — la vue tournait de 10° en hauteur, comme en
  largeur maintenant ;
- **Maj + flèches** : tourner d'un quart de tour (90°) ;
- **Ctrl + flèches** : déplacer la vue d'un dixième de sa hauteur ; le modèle suit la flèche, comme sous un glisser.

Les raccourcis Ctrl+1 à Ctrl+7 des vues de SolidCraft ne sont pas repris : VectorDrive les donne déjà aux vues et
affichages de TypeEdit (Ctrl+1 2D, Ctrl+6 3D, Ctrl+7 sens…). Ctrl+8 (regarder la face choisie) non plus : il montre
les couleurs des outils.

Repris de SolidCraft (tangency-labs/solidcraft, © 2026 SolidCraft contributors) — MIT OR Apache-2.0, utilisé sous MIT
(texte : `licences/solidcraft-LICENSE-MIT.txt`) : `crates/ui-egui/src/navigation.rs`, `view_key` (l. 429-473 : 15°,
quart de tour avec Maj, Ctrl + flèches qui déplacent d'un dixième de la hauteur de la vue, Alt laissé aux autres) et
`docs/book/src/guide/shortcuts.md` (F6 : « fit the view to the model »). Modifications : réécrit en Python ; pas
d'animation ni de rotation continue quand la touche reste enfoncée (la répétition du clavier tourne pas à pas).
"""

#: pas des flèches (degrés), avec Maj : un quart de tour (SolidCraft, `view_key`)
STEP_DEG = 15.0
QUARTER_DEG = 90.0
#: Ctrl + flèches : part de la hauteur de la vue
PAN_SHARE = 0.1
#: flèche → (sens horizontal, sens vertical) à l'écran
ARROWS = {'left': (-1.0, 0.0), 'right': (1.0, 0.0), 'up': (0.0, -1.0), 'down': (0.0, 1.0)}


def key_action(key: str, shift: bool = False, ctrl: bool = False, alt: bool = False, height: float = 0.0):
    """Ce que fait une touche dans la vue 3D, ou None (la vue garde son traitement d'avant).

    `key` : 'F6', 'left', 'right', 'up', 'down' (sinon None) ; `height` : hauteur de la vue en pixels.
    Rend ('fit',), ('rotate', dlacet, dhauteur) en degrés ou ('pan', dx, dy) en pixels (comme un glisser)."""
    if alt:
        return None
    if key == 'F6' and not (shift or ctrl):
        return ('fit',)
    if key not in ARROWS:
        return None
    dx, dy = ARROWS[key]
    if ctrl and not shift:
        step = max(1.0, float(height)) * PAN_SHARE
        return ('pan', dx * step, dy * step)
    if ctrl:
        return None
    deg = QUARTER_DEG if shift else STEP_DEG
    # flèche gauche : la vue tourne vers la gauche (lacet +, comme avant) ; haut : vue de plus haut
    return ('rotate', -dx * deg, -dy * deg)
