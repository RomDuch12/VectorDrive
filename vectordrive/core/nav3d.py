"""Souris de la vue 3D (demande du 12/12 : « reprendre les commandes de vectorcraft (click g sel click droit rot
affichage origine) ») : logique pure, sans Qt ni OpenGL — la vue (`ui/view3d.py`) ne fait que l'appeler.

- clic gauche (appui et relâché sans glisser) : choisir (faces, contours, points ; la mesure 3D d'abord si elle est
  en cours) ;
- glisser du bouton droit : tourner ; Maj : par pas de 15° ; Échap pendant le geste : la vue d'avant le geste ;
- clic droit sans glisser : le menu de la vue (origine, vues, projection) ;
- glisser du bouton du milieu, ou Ctrl + glisser du bouton droit : déplacer ; molette : zoom (inchangé) ;
- glisser du bouton gauche : tourner aussi (rien de perdu de l'usage d'avant) ;
- l'origine (X0 Y0 Z0 du programme) montrée dans la vue : un rond, une croix et ses trois axes.
Le réglage « Vue 3D : boutons de la souris » (F10) rend l'usage d'avant (« classique » : glisser gauche tourne, droit
ou milieu déplace, le clic droit ne fait rien).

Repris de VectorCraft (storytold/vectorcraft, © 2026 ArtCraft Team and the VectorCraft contributors) — MIT OR
Apache-2.0, utilisé sous MIT (texte : `licences/vectorcraft-LICENSE-MIT.txt`) :
- `crates/ui-egui/src/dialogs/revolve_gizmo.rs` : `wrap` (l. 180-183, angle dans [-180, 180[, pas de 15° avec Maj)
  → `wrap`, `snapped` ; `snap_height` (l. 185-188, hauteur bornée) → la hauteur bornée à ±`PITCH_MAX` ;
  `Mode::Orbit` (l. 262-268 : glisser tourne de 0,5° par pixel sur les deux axes) → `ORBIT_DEG_PER_PX`, `orbit` ;
  Échap pendant le geste remet les réglages d'avant le geste, et le geste s'arrête (l. 237-241) → `View3D._grab` ;
  le repère du centre de rotation, un rond et une croix (l. 347-349) et le rayon du repère borné (l. 95) →
  `origin_marker` ;
- `crates/three-d/src/lib.rs` : `Revolve::view_axes` (l. 190-196 : les axes X, Y, Z tournés, vus à l'écran) → les
  axes de `origin_marker` ;
- `crates/ui-egui/src/canvas.rs` (l. 213-216) : tant qu'un outil a la main (le repère de l'effet 3D), les gestes
  sont à lui → la mesure 3D en cours reste prioritaire (`click_action`, `measuring`).
Modifications : réécrit en Python ; angles de la caméra de la vue (azimut, hauteur) au lieu des angles d'Euler de
l'effet ; le pas de 15° appliqué à l'angle cumulé du geste (pas de dérive) ; les axes projetés par la caméra de la
vue (perspective comprise), à une longueur à l'écran commune bornée ; repère hors de la vue : épinglé au bord.
"""
import math

#: en deçà (pixels, |dx| + |dy| entre l'appui et le relâché), un appui-relâché est un clic (comme avant)
CLICK_PX = 4
#: glisser pour tourner : degrés par pixel, sur les deux axes (VectorCraft, `Mode::Orbit`)
ORBIT_DEG_PER_PX = 0.5
#: Maj pendant la rotation : pas des angles (VectorCraft, `wrap`)
SNAP_DEG = 15.0
#: hauteur de vue bornée (au-delà, la caméra passerait par-dessus le pôle)
PITCH_MAX = 89.9
#: usages des boutons : « vectorcraft » (d'office) ou « classique » (l'usage d'avant)
SCHEMES = ('vectorcraft', 'classique')
DEFAULT_SCHEME = 'vectorcraft'
#: longueur à l'écran des axes de l'origine (pixels) : la plus longue des trois, bornée (VectorCraft : rayon borné)
AXIS_PX = (26.0, 70.0)
#: marge du bord quand l'origine est hors de la vue (son repère épinglé au bord, pixels)
EDGE_PX = 14.0


def scheme_of(value) -> str:
    """L'usage des boutons d'après le réglage (valeur inconnue ou vide : celui d'office)."""
    v = str(value or '').strip().lower()
    return v if v in SCHEMES else DEFAULT_SCHEME


def drag_action(scheme: str, button, ctrl: bool = False):
    """Ce que fait un glisser : 'tourner', 'deplacer' ou None. `button` : 'gauche', 'droit', 'milieu' ou None."""
    if button == 'milieu':
        return 'deplacer'
    if button == 'gauche':
        return 'tourner'
    if button == 'droit':
        if scheme_of(scheme) == 'classique':
            return 'deplacer'
        return 'deplacer' if ctrl else 'tourner'
    return None


def click_action(scheme: str, button, moved, measuring: bool = False):
    """Ce que fait un appui-relâché : 'mesure' (la mesure 3D en cours prend tout clic), 'choisir' (clic gauche),
    'menu' (clic droit, usage VectorCraft) ou None. `moved` : |dx| + |dy| depuis l'appui (None : pas d'appui vu)."""
    if moved is None or moved >= CLICK_PX:
        return None                                      # un glisser : la vue a tourné ou bougé
    if measuring:
        return 'mesure'
    if button == 'gauche':
        return 'choisir'
    if button == 'droit' and scheme_of(scheme) == 'vectorcraft':
        return 'menu'
    return None


def wrap(angle: float, snap: bool = False) -> float:
    """L'angle dans [-180, 180[ ; `snap` : au pas de `SNAP_DEG` d'abord (VectorCraft, `wrap`)."""
    a = float(angle)
    if not math.isfinite(a):
        return 0.0
    if snap:
        a = round(a / SNAP_DEG) * SNAP_DEG
    return (a + 180.0) % 360.0 - 180.0


def orbit(yaw: float, pitch: float, dx: float, dy: float, rate: float = ORBIT_DEG_PER_PX) -> tuple:
    """Angles bruts (sans pas) après un glisser de (dx, dy) pixels : l'azimut suit la souris en largeur, la hauteur en
    hauteur (mêmes sens que la vue d'avant), la hauteur bornée à ±`PITCH_MAX`."""
    y = float(yaw) - float(dx) * rate
    p = float(pitch) + float(dy) * rate
    if not math.isfinite(y):
        y = 0.0
    if not math.isfinite(p):
        p = 0.0
    return y % 360.0, max(-PITCH_MAX, min(PITCH_MAX, p))


def snapped(yaw: float, pitch: float, snap: bool = False) -> tuple:
    """Angles montrés : les bruts, ou (Maj) au pas de `SNAP_DEG` ; azimut dans [0, 360[, hauteur bornée."""
    if not snap:
        return float(yaw) % 360.0, max(-PITCH_MAX, min(PITCH_MAX, float(pitch)))
    y = wrap(yaw, True) % 360.0
    p = round(float(pitch) / SNAP_DEG) * SNAP_DEG
    return y, max(-PITCH_MAX, min(PITCH_MAX, p))


def project(mvp, width: float, height: float, p):
    """Le point 3D `p` à l'écran : (x, y, w) — w : profondeur homogène, plus grand = plus loin — ou None (derrière
    l'œil). `mvp` : les 16 nombres de la matrice, colonne par colonne (`QMatrix4x4.data()`)."""
    m = [float(v) for v in mvp]
    if len(m) != 16:
        return None
    x, y, z = (float(v) for v in p)
    cx = m[0] * x + m[4] * y + m[8] * z + m[12]
    cy = m[1] * x + m[5] * y + m[9] * z + m[13]
    cw = m[3] * x + m[7] * y + m[11] * z + m[15]
    if not (cw > 1e-9 and math.isfinite(cx) and math.isfinite(cy)):
        return None
    return (cx / cw + 1.0) * 0.5 * width, (1.0 - cy / cw) * 0.5 * height, cw


def origin_marker(mvp, width: float, height: float, origin=(0.0, 0.0, 0.0), length: float = 10.0,
                  axis_px=AXIS_PX):
    """Le repère de l'origine à l'écran : {'center': (x, y), 'inside': vrai si dans la vue, 'pin': (x, y) — le
    centre, ou épinglé au bord s'il est hors de la vue —, 'axes': [(nom, x, y)] du plus loin au plus proche}, ou
    None (vue vide, origine derrière l'œil). Les axes X, Y, Z gardent leur raccourci l'un par rapport à l'autre
    (directions prises tout près de l'origine : un bout derrière l'œil n'y fait rien) ; le plus long fait la taille
    à l'écran de `length` mm, bornée entre `axis_px[0]` et `axis_px[1]` pixels. Un axe vu de bout (moins d'un pixel)
    n'est pas tracé."""
    if width <= 0 or height <= 0:
        return None
    c = project(mvp, width, height, origin)
    if c is None:
        return None
    ox, oy, oz = (float(v) for v in origin)
    L = abs(float(length)) if math.isfinite(float(length)) else 0.0
    L = L or 1.0

    def ends_of(s):
        out = []
        for name, e in (('X', (s, 0.0, 0.0)), ('Y', (0.0, s, 0.0)), ('Z', (0.0, 0.0, s))):
            q = project(mvp, width, height, (ox + e[0], oy + e[1], oz + e[2]))
            if q is not None:
                out.append((q[2], name, q[0] - c[0], q[1] - c[1]))
        return out
    full = ends_of(L)                                    # la longueur voulue : la taille à l'écran
    ends = ends_of(L * 1e-3)                             # tout près de l'origine : les directions (bout derrière l'œil)
    longest = max((math.hypot(dx, dy) for _w, _n, dx, dy in ends), default=0.0)
    natural = max((math.hypot(dx, dy) for _w, _n, dx, dy in full), default=0.0) if len(full) == 3 else axis_px[1]
    axes = []
    if longest > 1e-12:
        k = max(axis_px[0], min(axis_px[1], natural)) / longest
        for _w, name, dx, dy in sorted(ends, reverse=True):          # du plus loin au plus proche
            if math.hypot(dx, dy) * k >= 1.0:
                axes.append((name, c[0] + dx * k, c[1] + dy * k))
    inside = 0.0 <= c[0] <= width and 0.0 <= c[1] <= height
    pin = (c[0], c[1]) if inside else (min(max(c[0], EDGE_PX), width - EDGE_PX),
                                       min(max(c[1], EDGE_PX), height - EDGE_PX))
    return {'center': (c[0], c[1]), 'inside': inside, 'pin': pin, 'axes': axes}
