"""Guide des commandes, tiré du ruban réel (onglets, groupes, commandes,
raccourcis, infobulles) : toujours à jour et dans la langue de
l'interface. Affiché par Aide → Commandes (F1) dans un panneau de colonne
(demande du 22/12, `ui/guide_panel.py`) ; `outils/guide.py` l'écrit dans
docs/."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel

from .. import __version__
from ..i18n import tr
from .ribbon import RibbonGroup


#: le nom du panneau (ses réglages de place)
DOCK_NAME = 'guide'


class Row:
    """Une ligne du guide : une commande (`action` : ce que son nom, cliqué, montre dans le ruban) ou un geste."""

    def __init__(self, name: str, keys: str = '', tip: str = '', action=None):
        self.name, self.keys, self.tip, self.action = name, keys, tip, action


class Part:
    """Un titre du guide et ses groupes [(titre, lignes)] ; `page` : son onglet du ruban (None : pas un onglet) ;
    `heads` : les titres des colonnes écrites dans docs/."""

    def __init__(self, title: str, groups: list, page=None, heads=(), lesson: bool = False):
        self.title, self.groups, self.page, self.heads = title, groups, page, heads
        self.lesson = lesson                             # un tutoriel : lignes (nom, texte, dessin, lien)


def _keys(act) -> str:
    return ', '.join(s.toString() for s in act.shortcuts())


def _command(act, tip: str = '') -> Row:
    tip = tip or act.statusTip() or ''
    return Row(act.text(), _keys(act), '' if tip == act.text() else tip, act)


def navigation(win) -> Part:
    """« Se déplacer dans le dessin » : les gestes et les touches des deux vues tels qu'ils sont réglés (Souris, F5 ;
    « Vue 3D : boutons de la souris », F10), puis leurs commandes."""
    from ..core.nav3d import scheme_of
    from .options import value
    c = win.canvas
    if c.wheel_mode == 'defilement':
        flat = [Row(tr('Molette'), tip=tr('Faire défiler la vue ; avec Maj, de côté')),
                Row(tr('Ctrl + molette'), tip=tr('Zoom, sous le curseur'))]
    else:
        flat = [Row(tr('Molette'), tip=tr('Zoom, sous le curseur'))]
    if c.wheel_invert:
        flat[-1].tip += ' ; ' + tr('vers soi : rapprocher')
    flat += [Row(tr('Glisser du bouton droit, ou molette enfoncée'),
                 tip=tr('Déplacer la vue, aussi pendant un tracé')),
             Row(tr('Double clic de la molette'), tip=tr('Tout voir')),
             Row(tr('Clic droit sans glisser'), tip=tr('Avec un outil : le quitter'))]
    if c.right_click != 'aucun':
        flat[-1].tip += ' ; ' + tr('avec la flèche : {0}').format(tr(dict(win.MOUSE_RIGHT)[c.right_click]))
    tips = {'zoom_fit': tr('Tout le dessin et la plaque dans la vue ; en 3D, toute la pièce'),
            'zoom_in': tr('Zoom au centre de la vue'), 'zoom_out': tr('Zoom arrière au centre de la vue'),
            'tool_zoom': tr('Glisser un rectangle : il remplit la vue ; un clic rapproche ; Échap pour finir'),
            'zoom_prev': tr('Revenir à la vue d’avant le dernier zoom')}

    def commands(*names) -> list:
        return [_command(win.A[k], tips.get(k, '')) for k in names if k in win.A]
    classic = scheme_of(value(win.settings, 'vue3d/souris')) == 'classique'
    solid = [Row(tr('Molette'), tip=tr('Zoom, sous le curseur'))]
    if classic:
        solid += [Row(tr('Glisser du bouton gauche'), tip=tr('Tourner')),
                  Row(tr('Glisser du bouton droit, ou molette enfoncée'), tip=tr('Déplacer la vue'))]
    else:
        solid += [Row(tr('Glisser du bouton droit ou gauche'),
                      tip=tr('Tourner ; avec Maj, par pas de 15° ; Échap pendant le geste : la vue d’avant. '
                             'Le sélecteur en marche, glisser à gauche depuis le vide trace un rectangle')),
                  Row(tr('Molette enfoncée, ou Ctrl + glisser du bouton droit'), tip=tr('Déplacer la vue')),
                  Row(tr('Clic droit sans glisser'), tip=tr('Menu de la vue'))]
    solid.append(Row(tr('Double clic'), tip=tr('Vue isométrique')))
    touches = [Row(tr('Flèches'), tip=tr('Tourner de 15° ; avec Maj, de 90°')),
               Row(tr('Ctrl + flèches'), tip=tr('Déplacer la vue')),
               Row(tr('+ et -, page haut et page bas'), tip=tr('Zoom')),
               Row(tr('F, F6 ou Origine (Home)'), tip=tr('Tout voir')),
               Row(tr('7, 1, 3, 0 du pavé numérique'), tip=tr('Vue de dessus, de face, de côté, isométrique')),
               Row(tr('5 ou O'), tip=tr('Avec ou sans perspective'))]
    return Part(tr('Se déplacer dans le dessin'), [
        (tr('En 2D : la souris'), flat),
        (tr('En 2D : les commandes'), commands('zoom_fit', 'zoom_in', 'zoom_out', 'tool_zoom', 'zoom_sel', 'zoom_plate',
                                               'zoom_prev', 'mouse_settings')),
        (tr('Passer de 2D à 3D'), commands('view_2d', 'view_3d')),
        (tr('En 3D : la souris'), solid),
        (tr('En 3D : le clavier'), touches),
        (tr('En 3D : les commandes'), commands('v3d_top', 'v3d_front', 'v3d_side', 'view_iso', 'view_engraver',
                                               'v3d_fit', 'v3d_ortho'))],
        heads=(tr('Geste ou commande'), tr('Raccourci'), tr('Effet')))


def parts(win) -> list:
    """Le guide : « Se déplacer dans le dessin », un titre par onglet du ruban, les raccourcis sans bouton."""
    heads = (tr('Commande'), tr('Raccourci'), tr('Rôle'))
    from . import trochoidal_guide as TG
    out = [navigation(win), Part(TG.title(), TG.chapters(), lesson=True)]
    r = win.ribbon
    shown = set()
    for i in range(r.count()):
        page = r.widget(i).widget()
        groups = []
        for g in page.findChildren(RibbonGroup):
            title = next((lab.text() for lab in g.findChildren(QLabel)
                          if lab.objectName() == 'ribbonGroupTitle'), '')
            acts = [b.defaultAction() for b in g.buttons() if b.defaultAction() is not None]
            shown.update(id(a) for a in acts)
            if acts:
                groups.append((title, [_command(a) for a in acts]))
        out.append(Part(r.tabText(i), groups, page, heads))
    extra = [Row(a.text(), _keys(a), action=a) for a in win.A.values() if a.shortcuts() and id(a) not in shown]
    if extra:
        out.append(Part(tr('Raccourcis sans bouton'), [('', extra)], heads=heads[:2]))
    return out


def commands_markdown(win, guide: list | None = None) -> str:
    """Le guide en Markdown (docs/) ; `guide` : ses `parts` déjà lues."""
    out = [f'# {tr("Guide des commandes")} — VectorDrive {__version__}', '',
           tr('Généré depuis le ruban (outils/guide.py) : chaque ligne est une commande réelle.'), '']
    for part in parts(win) if guide is None else guide:
        out += [f'## {part.title}', '']
        if part.lesson:
            for title, rows in part.groups:
                out += [f'### {title}', ''] + [f'- **{r[0]}** : {r[1]}' for r in rows] + ['']
            continue
        for title, rows in part.groups:
            out += ([f'### {title}', ''] if title or part.page is not None else []) \
                + [f'| {" | ".join(part.heads)} |', '|' + '---|' * len(part.heads)] \
                + [f'| {" | ".join((r.name, r.keys, r.tip)[:len(part.heads)])} |' for r in rows] + ['']
    return '\n'.join(out) + '\n'


def make_dock(win) -> QDockWidget:
    """Le panneau de colonne « Guide des commandes » (à droite d'office), masqué tant qu'on ne le demande pas ; son
    contenu est fait quand il paraît. Rangé dans `win.dock_guide`."""
    d = QDockWidget(tr('Guide des commandes'), win)
    d.setObjectName(DOCK_NAME)
    d.setProperty('vd_court', tr('Guide'))               # le libellé de son onglet
    win.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
    d.setVisible(False)
    d.visibilityChanged.connect(lambda on: panel_of(win).refresh() if on else None)   # remis par la session aussi
    win.dock_guide = d
    return d


def panel_of(win):
    """Le contenu du panneau (`GuidePanel`), fait une seule fois."""
    from .guide_panel import GuidePanel
    p = win.dock_guide.widget()
    if not isinstance(p, GuidePanel):
        p = GuidePanel(win)
        win.dock_guide.setWidget(p)
        p.show()
    return p


def toggle_panel(win) -> bool:
    """F1 : le guide montré, devant dans sa colonne ; caché s'il y est déjà. Rend vrai s'il est montré :
    le champ de recherche a alors la main ; Échap, ou F1 de nouveau, la rend au dessin."""
    d, cols = win.dock_guide, win.columns
    # (devant : se lit à l'écran ; fenêtre pas encore montrée, un panneau non masqué compte pour devant)
    if not d.isHidden() and (d.isFloating() or not win.isVisible() or cols.in_front(d)):
        inside = d.widget() is not None and d.widget().isAncestorOf(QApplication.focusWidget())
        cols.close(d)
        if inside:
            panel_of(win).to_drawing()
        return False
    panel_of(win).refresh()
    if d.isFloating():
        d.show()
    else:
        cols.show_in(d, cols.side(d) or 'droite', True)
    d.raise_()
    panel_of(win).edit.setFocus()
    return True
