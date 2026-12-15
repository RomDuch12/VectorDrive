"""Commande « Faces → calques 2D » (ruban CAO 3D, groupe « Création ») : les
faces choisies dans la vue 3D deviennent des calques du dessin, en un clic,
sans fenêtre (`core.face2d`) ; une seule annulation les retire tous. La vue
3D reste montrée ; la barre d'état dit les calques créés et leur repère, et
prévient d'une face tronquée à la lecture ou d'un bord incohérent."""
from __future__ import annotations

from ..i18n import tr

#: calques nommés au plus dans le message (les autres : « … »)
SHOWN = 3


def _say(win, panel, msg: str) -> None:
    if panel is not None and getattr(panel, 'info', None) is not None:
        panel.info.setText(msg)
    win.statusBar().showMessage(msg, 10000)


def message(flats: list, layers: list, left: list, info: dict | None = None) -> str:
    """Ce que dit la barre d'état : d'abord ce qui est faux (face tronquée,
    bord incohérent), puis les calques, leur repère, les faces laissées."""
    from ..core import face2d as F
    info = info or {}
    warn = []
    if info.get('cut'):
        warn.append(tr('attention : {0} face(s) tronquée(s) à la lecture du STEP (plus de {1} triangles), '
                       'contour incomplet').format(len(info['cut']), F.face_cap()))
    if info.get('gap'):
        warn.append(tr('attention : bord incohérent (contours ouverts) sur {0} calque(s)').format(info['gap']))
    if len(layers) == 1:
        fl = flats[0]
        msg = tr('Calque 2D « {0} » : {1} forme(s), {2} arc(s) — repère {3}').format(
            layers[0].name, len(fl['paths']), fl['arcs'], F.frame_text(fl))
    else:
        parts = [f'« {L.name} » ({F.frame_text(fl)})' for L, fl in zip(layers[:SHOWN], flats[:SHOWN])]
        msg = tr('{0} calques 2D : {1}').format(len(layers), ' ; '.join(parts) + (' ; …' if len(layers) > SHOWN
                                                                                 else ''))
    bent = [fl for fl in flats if not fl['plane']]
    if bent:
        msg += ' — ' + tr('surface courbe vue à plat (écart {0} mm)').format(
            f'{max(fl["flat"] for fl in bent):.3f}'.rstrip('0').rstrip('.').replace('.', ','))
    if left:
        msg += ' — ' + tr('{0} cylindre(s) entier(s) laissé(s) ({1} face(s) tournée(s) de tous côtés)').format(
            info.get('whole', len(left)), len(left))
    return ' — '.join(warn + [msg])


def faces_to_layers(win, by_plane: bool = True) -> list:
    """Faces choisies de la vue 3D → calques 2D (un par plan commun ; un par
    face si `by_plane` est faux), le dessus le plus haut actif ; rend les
    calques créés."""
    from ..core import face2d as F
    got = win._view3d_faces()                          # pas de pièce, rien de choisi : dit dans la barre d'état
    if got is None:
        return []
    view, model = got
    panel = getattr(win, 'panel3d', None)
    info: dict = {}
    from .progress import Cancelled, run                 # mille faces : 1 à 2 s de calcul, hors du fil de l'interface
    try:
        flats, left = run(win, tr('Faces → calques 2D'), F.extract, model, sorted(view.sel_faces), by_plane=by_plane,
                          info=info)
    except Cancelled:
        _say(win, panel, tr('Calcul annulé'))
        return []
    flats = [fl for fl in flats if fl['paths']]
    if not flats:
        _say(win, panel, tr('Aucun contour à mettre à plat : faces tournées de tous côtés (cylindre entier…)'))
        return []
    win.push_undo(tr('Faces en calques 2D'))
    layers = F.add_layers(win.canvas.doc, flats)
    win._on_doc_changed()
    _say(win, panel, message(flats, layers, left, info))
    return layers
