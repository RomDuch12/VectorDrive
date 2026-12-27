"""Les poches trop petites pour l'outil, dites et montrées (demande du 19/12 : « VD les sautait en silence. Il affichera
un avis avec leur nombre et possibilité de les visualiser »).

Le calcul les garde dans `Toolpath.skipped_pockets` (contour, îles, surface, motif) ; ici, rien n'est recalculé. Une
poche sautée n'est un problème que si aucune opération active et à jour ne la grave : `pocket_cover` le mesure.
Reprise : dit sans alarme ; en partie (pas assez de sa surface, pas assez bas) : alerte discrète. Sinon : un avis non
bloquant après le calcul, une mention sur la ligne de l'opération, une note au contrôle avant l'écriture, et
« Montrer » : la surbrillance sur le dessin (`Highlight`, hors du document) avec la fenêtre qui va de l'une à l'autre
(`PocketsWindow`).
Échap, un nouveau calcul ou des formes déplacées éteignent ; une opération mise à l'arrêt ou retirée : la liste suit.
"""
from __future__ import annotations

import weakref

from ..core.numpy_tard import np
from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QPoint, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableView,
                               QVBoxLayout)

from ..core.dims import number
from ..i18n import decimal_sep, tr
from .pocket_cover import Pocket, Status, cuts, status

#: clé de l'aperçu sur le canevas (`Canvas.set_overlay`)
OVERLAY_KEY = 'poches_sautees'
#: le texte d'avertissement du calcul (`cam.finish`) que les phrases d'ici remplacent : elles savent qui les reprend
WARNING_MARK = 'poche(s) pas gravée(s)'
#: couleurs : les poches, l'anneau de la poche courante (et leurs versions pour daltoniens)
COLORS, COLORS_CB = ('#e6007a', '#1098ff'), ('#d55e00', '#0072b2')
#: une poche plus petite que cela à l'écran (px) est entourée d'un anneau de ce rayon
TINY_PX, RING_PX = 14.0, 8.0
#: rayon de l'anneau de la poche courante, au moins (px)
CURRENT_PX = 20.0
#: cadrage d'une poche : tant de fois sa taille, et au moins tant de mm (ce qui l'entoure reste reconnaissable)
ZOOM_TIMES, ZOOM_MIN = 8.0, 3.0
#: une poche et un contour du dessin se touchent : écart toléré (mm)
TOUCH = 0.03
#: ce que dit une ligne : pour information, reprise en partie (alerte discrète), non gravée
INFO, PART, ALARM = 0, 1, 2
#: couleur de la mention sur la ligne de l'opération (celle des autres alertes de la liste)
ALERT = '#d9480f'
#: donnée d'une cellule du nom : (texte, couleur) d'avant la mention
PLAIN_ROLE = Qt.ItemDataRole.UserRole + 61


# --- le panneau FAO -------------------------------------------------------------------------------------------------
def stale_ops(panel, ops) -> frozenset:
    """Les opérations `ops` dont le parcours est à recalculer : elle ou son outil retouchés ; toutes, si c'est le dessin
    (la règle du panneau avant l'écriture)."""
    if not panel.outdated():
        return frozenset()
    was, now = panel._memo('_inputs_states'), panel._inputs_state()
    if isinstance(was, tuple) and len(was) == 3 and len(now) == 3 and was[:2] == now[:2]:
        mine = frozenset(k for k, v in was[2].items() if k in now[2] and now[2][k] != v)
        if mine:
            return mine
    return frozenset(ops)


def status_of(panel, tps=None) -> Status:
    """`status` des parcours du panneau qui vont au programme (`tps` : seulement ceux-là, reconnus par leur identité).
    Gardé tant qu'ils sont les mêmes ; gratuit sans poche sautée."""
    paths = list(getattr(panel, 'toolpaths', None) or ())
    if tps is not None:
        own = {tp.uid for tp in tps}
        paths = [tp for tp in paths if tp.uid in own] or list(tps)
    if not any(getattr(tp, 'skipped_pockets', None) for tp in paths):
        return Status()
    setup = panel.setup()
    ops = {o.id: o for o in setup.operations}
    paths = [tp for tp in paths if panel.path_state(tp, ops) is True]
    memo = panel.__dict__.setdefault('_pockets_memo', {})
    kept = panel.__dict__.setdefault('_pockets_cuts', {})

    def points(tp):                                      # (la liste gardée : une autre n'aura pas son identité)
        if tp.uid not in kept or kept[tp.uid][0] is not tp.moves or kept[tp.uid][1] != len(tp.moves):
            kept[tp.uid] = (tp.moves, len(tp.moves), cuts(tp))
        return kept[tp.uid][2]

    def found(stale):
        for tp in paths:                                 # (coupé par une reprise d'usinage : même uid)
            points(tp)
        key = (tuple((tp.uid, id(tp.moves), len(tp.moves)) for tp in paths), stale)
        if key not in memo:
            live = {tp.uid for tp in getattr(panel, 'toolpaths', None) or ()}
            for uid in [u for u in kept if u not in live]:
                del kept[uid]
            if len(memo) > 5:
                memo.clear()
            memo[key] = status(paths, points, setup, stale, panel.doc)
        return memo[key]
    st = found(frozenset())
    if any(p.by or p.part for p in st.pockets):          # (l'empreinte du dessin : lue seulement s'il le faut)
        stale = stale_ops(panel, ops)
        if stale:
            return found(stale)
    return st


def _count(n: int, one: str, many: str, *rest) -> str:
    return (one if n == 1 else many).format(n, *rest)


def num(v: float, decimals: int = 2) -> str:
    """Un nombre comme ailleurs : virgule décimale, sans zéros de trop ; jamais « 0 » pour un presque rien."""
    least = 10.0 ** -decimals
    if 0 < v < least / 2:
        return '< ' + number(least, decimals, False, decimal_sep())
    return number(v, decimals, False, decimal_sep())


def lines_of(panel, st: Status, op_id: str) -> list:
    """[(ALARM, PART ou INFO, texte)] pour une opération : ses poches non gravées, reprises en partie, reprises."""
    s = panel.setup()
    rank = {o.id: k for k, o in enumerate(s.operations)}
    paths = {tp.uid: tp for tp in getattr(panel, 'toolpaths', None) or ()}
    missing, part, taken = st.of(op_id)
    first = (missing or part or taken or [None])[0]
    if first is None:
        return []
    tp = paths.get(first.uid)
    tool = s.tool(tp.tool_id) if tp is not None and tp.tool_id else None
    name = tool.name if tool is not None else '—'

    def names(uids) -> str:
        who = [paths[u] for u in dict.fromkeys(uids) if u in paths]
        return ', '.join(dict.fromkeys('« ' + (panel.op_label(s.operations[rank[t.op_id]]) if t.op_id in rank
                                               else t.name or '—') + ' »' for t in who))
    out = []
    if missing:
        text = _count(len(missing), tr('{0} poche trop petite pour cet outil ({1}) : non gravée'),
                      tr('{0} poches trop petites pour cet outil ({1}) : non gravées'), name)
        done = {t.op_id for t in paths.values()}         # une suite liée, jamais calculée ou à recalculer : nommée
        redo = [names(u for p in missing for u in p.maybe)]
        redo += ['« ' + panel.op_label(o) + ' »' for o in s.operations[rank.get(op_id, len(rank)) + 1:]
                 if o.enabled and o.link_previous and o.id not in done]
        redo = ', '.join(x for x in redo if x)
        out.append((ALARM, text + (' ; ' + tr('opération à calculer : {0}').format(redo) if redo else '')))
    if part:
        worst = min(part, key=lambda p: p.part[3] if p.part[3] is not None else p.part[1] / p.part[2])
        deep = part_text(worst)
        if len({part_text(p) for p in part}) > 1:
            deep = tr('au pire {0}').format(deep)
        out.append((PART, _count(
            len(part), tr('{0} poche trop petite pour cet outil ({1}) : reprise en partie ({2}) par {3}'),
            tr('{0} poches trop petites pour cet outil ({1}) : reprises en partie ({2}) par {3}'), name, deep,
            names(p.part[0] for p in part))))
    if taken:
        uids = [p.by[0] for p in taken]
        after = all(rank.get(paths[u].op_id, -1) > rank.get(op_id, len(rank)) for u in uids if u in paths)
        one, many = ((tr('{0} poche trop petite pour cet outil ({1}) : reprise par l’opération suivante ({2})'),
                      tr('{0} poches trop petites pour cet outil ({1}) : reprises par l’opération suivante ({2})'))
                     if after else
                     (tr('{0} poche trop petite pour cet outil ({1}) : gravée par une autre opération ({2})'),
                      tr('{0} poches trop petites pour cet outil ({1}) : gravées par une autre opération ({2})')))
        out.append((INFO, _count(len(taken), one, many, name, names(uids))))
    return out


def part_text(p: Pocket) -> str:
    """« 0,3 mm sur 1,5 » : la profondeur atteinte, celle que la poche permet ; ou « 40 % de la surface »."""
    if p.part[3] is not None:
        return tr('{0} % de la surface').format(round(100 * p.part[3]))
    return tr('{0} mm sur {1}').format(num(p.part[1]), num(p.part[2]))


def warnings(panel, tp) -> list:
    """[(alerte, texte)] : les avertissements d'un parcours ; celui du calcul sur ses poches sautées laisse la place à
    `lines_of`, qui sait si une autre opération les reprend (parcours hors du programme : celui du calcul)."""
    out = [(ALARM, str(w)) for w in tp.warnings]
    if getattr(tp, 'skipped_pockets', None):
        st = status_of(panel)
        if tp.uid in st.uids:
            out = [w for w in out if WARNING_MARK not in w[1]] + lines_of(panel, st, tp.op_id)
    return out


def mark_rows(panel, ops=()) -> None:
    """La mention sur la ligne de chaque opération : « ⚠ 12 · » devant son nom, en orange (poches non gravées) ou à la
    couleur du texte (reprises en partie seulement), et sa bulle. `ops` : les opérations, si le réglage vient d'être lu."""
    table = getattr(panel, 'ops', None)
    if table is None:
        return
    ops = ops or panel.setup().operations
    st = status_of(panel)
    lead = tr('Poches : {0}').split('{0}')[0]
    was, panel._loading = getattr(panel, '_loading', False), True    # (pas un clic sur le bouton marche/arrêt)
    try:
        for r in range(min(len(ops), table.rowCount())):
            cell = table.item(r, 0)
            if cell is None:
                continue
            lines = lines_of(panel, st, ops[r].id) if st.pockets else []
            missing, part = (len(v) for v in st.of(ops[r].id)[:2])
            plain = cell.data(PLAIN_ROLE)
            if plain is not None:                        # la mention d'avant retirée
                cell.setText(plain[0])
                cell.setData(Qt.ItemDataRole.ForegroundRole, plain[1])
                cell.setData(PLAIN_ROLE, None)
            if missing or part:
                cell.setData(PLAIN_ROLE, (cell.text(), cell.data(Qt.ItemDataRole.ForegroundRole)))
                cell.setText(f'⚠ {missing or part} · {cell.text()}')
                if missing:
                    cell.setForeground(QBrush(QColor(ALERT)))
            old = cell.toolTip()
            tip = [x for x in (old.split('\n') if old else []) if not x.startswith(lead)]
            tip += [lead + t + (' — ' + tr('clic droit : les montrer') if bad else '') for bad, t in lines]
            if '\n'.join(tip) != old:
                cell.setToolTip('\n'.join(tip))
    finally:
        panel._loading = was
    follow(panel, st)


def _away(panel) -> bool:
    """L'assistant travaille dans un autre onglet : le panneau montre le sien un instant, pas celui de l'utilisateur."""
    return bool(getattr(panel.win, '_agent_away', 0))


def refresh(panel) -> None:
    """Les parcours du panneau ont changé (nouveau calcul, autre onglet) : l'avis et la surbrillance d'avant éteints."""
    if _away(panel):
        return
    live = {tp.uid for tp in getattr(panel, 'toolpaths', None) or ()}
    for name in ('pockets_box', 'pockets_window'):
        w = getattr(panel, name, None)
        if w is not None and w.uids != live:
            w.close()


def follow(panel, st: Status) -> None:
    """Une opération mise en marche ou à l'arrêt, retirée, retouchée : la fenêtre ouverte garde les poches encore non
    gravées, ou se ferme ; l'avis aussi, s'il n'y en a plus."""
    box, w = getattr(panel, 'pockets_box', None), getattr(panel, 'pockets_window', None)
    if (box is None and w is None) or _away(panel):
        return
    if box is not None and not any(p.part is None for p in st.open):
        box.close()
    if w is not None and w.doc is panel.win.canvas.doc:
        now = _open(st, w.op_id)
        if not now:
            w.close()
            return
        if [w.key(p) for p in now] != w.keys:
            w.fill(now)
        w.later.start()                                  # (et leurs formes, si elles ont bougé)


def drawing_changed(panel) -> None:
    """Le dessin vient de changer (geste, Annuler) : la fenêtre ouverte regardera si ses formes ont bougé."""
    w = getattr(panel, 'pockets_window', None)
    if w is not None and not _away(panel):
        w.later.start()


def _open(st: Status, op_id) -> list:
    return st.open if op_id is None else st.of(op_id)[0] + st.of(op_id)[1]


def announce(panel) -> list:
    """Après un calcul, une fois par calcul : l'avis non bloquant des poches qu'aucune opération active ne grave, avec
    « Montrer » ; toutes reprises : un mot dans la barre d'état. Rend les lignes dites."""
    seen = panel.__dict__.setdefault('_pockets_seen', set())
    new = [tp for tp in panel.toolpaths if getattr(tp, 'skipped_pockets', None) and tp.uid not in seen]
    if not new:
        return []
    agent = getattr(panel.win, '_agent_visit', 0)        # l'assistant calcule : ni fenêtre ni message (les lignes
    if not agent:                                        # restent), et l'utilisateur n'a encore rien vu
        seen.update(tp.uid for tp in new)
    st = status_of(panel)
    said = []                                            # (ligne de l'opération, alarme, texte)
    for op in panel.setup().operations:
        said += [(op, bad, text) for bad, text in lines_of(panel, st, op.id)]
    lines = ['« {0} » : {1}'.format(panel.op_label(op), text) for op, bad, text in said if bad]
    if not any(bad == ALARM for _op, bad, _t in said):   # reprises, au moins en partie : la barre d'état suffit
        if said and not agent:
            bad, text = max(((b, t) for _op, b, t in said), key=lambda x: x[0])
            panel.win.statusBar().showMessage(('⚠ ' if bad else '') + text, 10000)
        return []
    if agent:
        return lines
    box = QMessageBox(QMessageBox.Icon.Warning, tr('Poches non gravées'), '\n'.join(lines) + '\n\n'
                      + tr('Aucune autre opération active et à jour ne les grave assez : il faut un outil plus fin.'),
                      QMessageBox.StandardButton.Ok, panel.win)
    b = box.addButton(tr('Montrer'), QMessageBox.ButtonRole.ActionRole)
    b.setToolTip(tr('Les poches en surbrillance sur le dessin, et de l’une à l’autre'))
    b.clicked.connect(lambda _=False: show(panel))
    box.setEscapeButton(QMessageBox.StandardButton.Ok)
    _keep(panel, 'pockets_box', box)
    box.show()
    return lines


def _keep(panel, name: str, w) -> None:
    """Une seule fenêtre de ce nom, non modale, oubliée et détruite une fois fermée."""
    old = getattr(panel, name, None)
    if old is not None:
        old.close()
    w.setModal(False)
    w.uids = {tp.uid for tp in panel.toolpaths}

    def gone(_r=0):
        if getattr(panel, name, None) is w:
            setattr(panel, name, None)
        w.deleteLater()
    w.finished.connect(gone)
    setattr(panel, name, w)


def show(panel, op_id: str | None = None):
    """« Montrer » : la surbrillance et sa fenêtre, pour toutes les poches non gravées ou celles d'une opération ; None
    s'il n'y en a pas."""
    st = status_of(panel)
    pockets = _open(st, op_id)
    if not pockets:
        panel.win.statusBar().showMessage(tr('Aucune poche non gravée'), 5000)
        return None
    w = PocketsWindow(panel, pockets, op_id)
    _keep(panel, 'pockets_window', w)
    w.place()
    w.show()
    return w


def menu_action(panel, menu, op) -> None:
    """La ligne « Montrer les poches non gravées » du menu d'une opération, si elle en a."""
    n = sum(len(v) for v in status_of(panel).of(op.id)[:2]) if op is not None else 0
    if n:
        a = menu.addAction(tr('Montrer les poches non gravées ({0})').format(n), lambda: show(panel, op.id))
        a.setToolTip(tr('Les poches en surbrillance sur le dessin, et de l’une à l’autre'))


def preflight_notes(panel, rep, tps) -> None:
    """Le contrôle avant l'écriture : les poches qu'aucun parcours du programme ne grave, à surveiller ; reprises, pour
    information. L'avertissement du calcul sur ces poches laisse la place."""
    from ..cam import preflight as PF
    st = status_of(panel, tps)
    if not st.pockets:
        return
    mine = []
    for op in panel.setup().operations:
        mine += [(PF.ATTENTION if bad else PF.INFO, f'« {panel.op_label(op)} » : {text}')
                 for bad, text in lines_of(panel, st, op.id)]
    order = {PF.BLOQUANT: 0, PF.ATTENTION: 1}
    rep.notes = sorted([n for n in rep.notes if WARNING_MARK not in n[1]] + mine, key=lambda n: order.get(n[0], 2))


def drawing_items(doc, setup, pockets) -> list:
    """Les objets du dessin qui bordent ces poches, îles comprises : parmi ceux que leur opération grave, ceux dont un
    contour touche un des leurs ; dans un groupe, le groupe entier ; une copie (multicopie) : ceux de l'original."""
    import shapely

    from ..cam import strategies as S
    ops = {o.id: o for o in setup.operations}
    rings = [(p.op_id, shapely.LineString(r - p.shift)) for p in pockets for r in p.rings()]
    found: set = set()
    for op_id in dict.fromkeys(p.op_id for p in pockets):
        if op_id not in ops:
            continue
        lines, ids = [], []
        for it in S.source_items(doc, ops[op_id]):
            g = S.item_geometry(it)
            for pts, closed in S.polylines([g], 0.01) if g is not None else ():
                if len(pts) > 1:
                    lines.append(shapely.LineString(list(pts) + [pts[0]] if closed else pts))
                    ids.append(it.id)
        if lines:
            mine = [r for k, r in rings if k == op_id]
            hit = shapely.STRtree(lines).query(mine, predicate='dwithin', distance=TOUCH)[1]
            found |= {ids[k] for k in hit.tolist()}

    def holds(it) -> bool:
        return it.id in found or any(holds(c) for c in getattr(it, 'children', None) or ())
    return [it for layer in doc.layers for it in layer.items if holds(it)] if found else []


# --- sur le dessin --------------------------------------------------------------------------------------------------
class Highlight:
    """Les poches en surbrillance, peintes par-dessus le dessin et hors du document : remplissage vif et halo, un anneau
    autour de celles qui seraient trop petites pour se voir, un double anneau autour de la courante. Seulement sur leur
    dessin (le canevas est partagé par les onglets)."""

    def __init__(self, doc, pockets):
        self.doc = weakref.ref(doc)
        self.current = -1
        self.polygons = [[_polygon(r, k > 0) for k, r in enumerate(p.rings())] for p in pockets]
        self.part = np.array([p.part is not None for p in pockets])     # reprises en partie : plus pâles
        self.paths = (QPainterPath(), QPainterPath())
        for path in self.paths:                          # (les îles tournent à l'envers : vides)
            path.setFillRule(Qt.FillRule.WindingFill)
        for rings, pale in zip(self.polygons, self.part.tolist()):
            for q in rings:
                self.paths[pale].addPolygon(q)
                self.paths[pale].closeSubpath()
        boxes = np.array([p.box() for p in pockets])
        self.mid = (boxes[:, :2] + boxes[:, 2:]) / 2
        self.size = (boxes[:, 2:] - boxes[:, :2]).max(axis=1)

    def _screen(self, canvas) -> np.ndarray:
        """Les milieux des poches en pixels."""
        t, (x, y) = canvas.view(), self.mid.T
        return np.stack([t.m11() * x + t.m21() * y + t.dx(), t.m12() * x + t.m22() * y + t.dy()], axis=1)

    def rings(self, canvas, pale: bool = False) -> np.ndarray:
        """Les centres (px) des anneaux : poches minuscules à l'écran, dans la vue ; un seul par place (3 000 poches
        serrées en vue d'ensemble : quelques centaines)."""
        at = self._screen(canvas)[(self.size * canvas.scale < TINY_PX) & (self.part == pale)]
        at = at[((at > -RING_PX) & (at < (canvas.width() + RING_PX, canvas.height() + RING_PX))).all(axis=1)]
        return at[np.unique((at // (1.5 * RING_PX)).astype(int), axis=0, return_index=True)[1]]

    def halos(self, canvas) -> list:
        """Les rangs des poches assez grandes à l'écran pour un halo le long de leur contour, dans la vue."""
        at, px = self._screen(canvas), self.size * canvas.scale
        seen = ((at > -px[:, None]) & (at < (canvas.width(), canvas.height()) + px[:, None])).all(axis=1)
        return np.flatnonzero(seen & (px >= TINY_PX)).tolist()

    def paint(self, p, canvas) -> None:
        if canvas.doc is not self.doc():
            return
        from .cam_panel import COLOUR_BLIND
        fill, ring = (QColor(c) for c in (COLORS_CB if COLOUR_BLIND['on'] else COLORS))
        halo = QColor(fill)
        halo.setAlpha(90)
        p.setRenderHint(p.RenderHint.Antialiasing)
        p.save()
        p.setTransform(canvas.view(), True)
        p.setPen(_pen(halo, 9.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in self.halos(canvas):
            for q in self.polygons[i]:
                p.drawPolygon(q)
        p.setPen(_pen(fill, 1.5))
        for path, inside in zip(self.paths, (fill, halo)):
            p.setBrush(QBrush(inside))
            p.drawPath(path)
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        clear = QColor(fill)
        clear.setAlpha(0)
        for pale, glow in ((True, clear), (False, halo)):
            stamp = _ring(glow, fill, p.device().devicePixelRatioF())
            for x, y in (self.rings(canvas, pale) - stamp.deviceIndependentSize().width() / 2).tolist():
                p.drawPixmap(QPointF(x, y), stamp)       # (un anneau peint une fois : 3 000 sans traîner)
        if 0 <= self.current < len(self.mid):
            c = canvas.to_screen(*self.mid[self.current].tolist())
            r = max(CURRENT_PX, float(self.size[self.current]) * canvas.scale * 0.75 + 8)
            for pen in (_pen(QColor(255, 255, 255, 220), 6.0), _pen(ring, 3.0)):
                p.setPen(pen)
                p.drawEllipse(c, r, r)


def _polygon(ring, inside: bool) -> QPolygonF:
    """Un contour pour Qt, tourné dans un sens, une île dans l'autre."""
    x, y = (ring - ring[0]).T
    turn = float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum())
    return QPolygonF([QPointF(a, b) for a, b in (ring if (turn < 0) == inside else ring[::-1]).tolist()])


def _pen(color, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCosmetic(True)
    return pen


def _ring(halo, fill, ratio: float) -> QPixmap:
    """L'anneau d'une poche minuscule, peint une fois (`ratio` : pixels d'écran par point)."""
    side = 2 * RING_PX + 8
    pix = QPixmap(int(side * ratio), int(side * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(p.RenderHint.Antialiasing)
    for pen in (_pen(halo, 5.0), _pen(fill, 1.6)):
        p.setPen(pen)
        p.drawEllipse(QPointF(side / 2, side / 2), RING_PX, RING_PX)
    p.end()
    return pix


class _Model(QAbstractTableModel):
    """Le tableau des poches (rien de construit par ligne : 3 000 s'ouvrent d'un coup)."""

    def __init__(self, parent, pockets, names):
        super().__init__(parent)
        self.pockets, self.names = pockets, names
        self.heads = (tr('Taille (mm)'), tr('Surface (mm²)'), tr('Raison'), tr('Opération'))

    def rowCount(self, parent=QModelIndex()) -> int:             # noqa: N802, B008 — API Qt
        return 0 if parent.isValid() else len(self.pockets)

    def columnCount(self, parent=QModelIndex()) -> int:          # noqa: N802, B008 — API Qt
        return 0 if parent.isValid() else len(self.heads)

    def headerData(self, n, way, role=Qt.ItemDataRole.DisplayRole):   # noqa: N802 — API Qt
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        return self.heads[n] if way == Qt.Orientation.Horizontal else str(n + 1)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        p = self.pockets[index.row()]
        return (size_text(p), num(p.area, 3), reason_text(p),
                self.names.get(p.op_id, '—'))[index.column()]


def size_text(p: Pocket) -> str:
    x0, y0, x1, y1 = p.box()
    return f'{num(x1 - x0)} × {num(y1 - y0)}'


def reason_text(p: Pocket) -> str:
    text = tr('derrière un passage trop étroit') if p.reason == 'goulet' else \
        tr('trop étroit pour l’outil') if p.reason == 'passage' else tr('trop petite pour la pointe')
    if p.part is not None:
        text = tr('reprise en partie ({0})').format(part_text(p))
    elif p.left is not None and 0 < float(p.left) < 0.995:
        text += ' ' + tr('(reste {0} %)').format(round(100 * float(p.left)))
    return text


class PocketsWindow(QDialog):
    """Les poches non gravées, de la plus grande à la plus petite, puis celles reprises en partie : un
    clic sur une ligne, Précédente ou Suivante cadre le dessin dessus. Non modale ; fermée (Échap ici ou dans le
    dessin), la surbrillance s'éteint."""

    def __init__(self, panel, pockets, op_id=None):
        super().__init__(panel.win)
        self.panel, self.canvas, self.op_id = panel, panel.win.canvas, op_id
        self.doc = self.canvas.doc
        self.setWindowTitle(tr('Poches non gravées'))
        self.setObjectName('poches_non_gravees')
        lay = QVBoxLayout(self)
        self.head = QLabel()
        f = self.head.font()
        f.setBold(True)
        self.head.setFont(f)
        lay.addWidget(self.head)
        note = QLabel(tr('Trop petites pour l’outil de leur opération ; aucune autre opération active et à jour ne les '
                         'grave assez. Échap : éteindre la surbrillance.'))
        note.setWordWrap(True)
        lay.addWidget(note)
        self.table = QTableView()
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 6)
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.b_prev, self.b_next = QPushButton(tr('Précédente')), QPushButton(tr('Suivante'))
        self.b_all = QPushButton(tr('Toutes'))
        self.b_all.setToolTip(tr('Cadrer le dessin sur toutes les poches non gravées'))
        self.b_prev.clicked.connect(lambda _=False: self.step(-1))
        self.b_next.clicked.connect(lambda _=False: self.step(1))
        self.b_all.clicked.connect(lambda _=False: self.show_all())
        for b in (self.b_prev, self.b_next, self.b_all):
            b.setAutoDefault(False)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.b_select = QPushButton(tr('Sélectionner les contours concernés'))
        self.b_select.setToolTip(tr('Les objets du dessin qui bordent ces poches, pour leur faire une opération avec '
                                    'un outil plus fin ; un groupe est pris en entier'))
        self.b_select.setAutoDefault(False)
        self.b_select.clicked.connect(lambda _=False: self.select_items())
        b_close = QPushButton(tr('Fermer'))
        b_close.setAutoDefault(False)
        b_close.clicked.connect(lambda _=False: self.close())
        row = QHBoxLayout()
        row.addWidget(self.b_select)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)
        self.resize(min(84 * self.fontMetrics().horizontalAdvance('0'), 620), 330)
        self.model = self.light = None
        self.fill(pockets)
        self.shapes = self._shapes()
        self.later = QTimer(self)                        # (un geste change le dessin sans arrêt : regardé après)
        self.later.setSingleShot(True)
        self.later.setInterval(150)
        self.later.timeout.connect(self.check)
        self.canvas.installEventFilter(self)
        self.finished.connect(lambda _r=0: self._off())

    @staticmethod
    def key(p: Pocket) -> tuple:
        return p.uid, p.box(), p.part

    def fill(self, pockets) -> None:
        """La liste et la surbrillance de ces poches ; la courante reste choisie, sans bouger la vue."""
        r = self.table.currentIndex().row()
        now = self.key(self.pockets[r])[:2] if r >= 0 else None
        self.keys = [self.key(p) for p in pockets]
        self.pockets = sorted(pockets, key=lambda p: (p.part is not None, -p.area))
        part = sum(p.part is not None for p in self.pockets)
        head = [_count(len(self.pockets) - part, tr('{0} poche non gravée'), tr('{0} poches non gravées'))]
        head += [_count(part, tr('{0} reprise en partie'), tr('{0} reprises en partie'))] if part else []
        self.head.setText(', '.join(head if len(self.pockets) > part else head[1:]))
        old, self.model = self.model, _Model(self, self.pockets, {
            o.id: self.panel.op_label(o) for o in self.panel.setup().operations})
        self.table.setModel(self.model)
        if old is not None:
            old.deleteLater()
        em = self.fontMetrics().horizontalAdvance('0')
        for c, n in enumerate((13, 14, 31 if part else 28)):
            self.table.setColumnWidth(c, n * em)
        self.light = Highlight(self.doc, self.pockets)
        again = next((k for k, p in enumerate(self.pockets) if self.key(p)[:2] == now), -1)
        if again >= 0:
            self.table.selectRow(again)
            self.light.current = again
        self.table.selectionModel().currentRowChanged.connect(lambda at, _old: self._go(at.row()))
        self.canvas.set_overlay(OVERLAY_KEY, self.light)

    def _shapes(self):
        """L'empreinte des formes que gravent les opérations de ces poches."""
        from ..cam import strategies as S
        mine = {p.op_id for p in self.pockets}
        return S._digest([[S.item_geometry(it) for it in S.source_items(self.doc, op)]
                          for op in self.panel.setup().operations if op.id in mine])

    def check(self) -> None:
        """Le dessin a changé : ses formes déplacées ou retouchées, les poches ne sont plus là — fermée."""
        if self.canvas.doc is self.doc and self.isVisible() and self._shapes() != self.shapes:
            self.close()

    def place(self) -> None:
        """En haut à droite du dessin, sans en couvrir la moitié gauche (elle déborde sur les volets s'il le faut, sans
        sortir de l'écran) : la poche cadrée se voit."""
        c = self.canvas
        self.resize(min(self.width(), max(c.width() // 2, self.minimumSizeHint().width())), self.height())
        at = c.mapToGlobal(QPoint(0, 0))
        x = max(at.x() + c.width() - self.width() - 12, at.x() + c.width() // 2)
        screen = c.screen().availableGeometry() if c.screen() is not None else None
        if screen is not None and self.width() < screen.width():
            x = min(x, max(screen.right() - self.width(), at.x() + c.width() // 3))
        self.move(x, at.y() + 12)

    def closeEvent(self, ev) -> None:                             # noqa: N802 — API Qt
        self.reject()                                    # la croix : comme Échap (`finished`)
        ev.accept()

    def _off(self) -> None:
        self.canvas.removeEventFilter(self)
        if self.canvas.overlays.get(OVERLAY_KEY) is self.light:
            self.canvas.set_overlay(OVERLAY_KEY, None)

    def eventFilter(self, obj, ev) -> bool:                       # noqa: N802 — API Qt
        """Échap dans le dessin, sans outil ni geste en cours : éteint (la sélection reste)."""
        if ev.type() == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Escape and obj is self.canvas \
                and self.canvas.doc is self.doc and self.canvas.tool == 'select' \
                and getattr(self.canvas, '_drag', None) is None:
            self.close()
            return True
        return False

    def step(self, by: int) -> None:
        """La poche suivante ou précédente, en boucle."""
        n, r = len(self.pockets), self.table.currentIndex().row()
        self.table.selectRow((r + by) % n if r >= 0 else (0 if by > 0 else n - 1))

    def _go(self, r: int) -> None:
        if not 0 <= r < len(self.pockets) or self.canvas.doc is not self.doc:
            return
        self.light.current = r
        x0, y0, x1, y1 = self.pockets[r].box()
        half = max(ZOOM_TIMES * max(x1 - x0, y1 - y0), ZOOM_MIN) / 2
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        self._frame(x - half, y - half, x + half, y + half)

    def _frame(self, x0, y0, x1, y1) -> None:
        """Cadre le dessin sur cette boîte, dans la part de la vue que la fenêtre ne couvre pas (à sa gauche ou à sa
        droite, au moins un tiers de la vue)."""
        c = self.canvas
        width, height = max(c.width(), 100), max(c.height(), 100)
        me, view = self.frameGeometry(), QRect(c.mapToGlobal(QPoint(0, 0)), c.size())
        free, left = width, 0
        if self.isVisible() and me.intersects(view):
            if me.center().x() >= view.center().x():
                free = me.left() - view.left()
            else:
                left = min(me.right() + 1 - view.left(), width * 2 // 3)
                free = width - left
        free = max(free, width // 3)
        scale = min(free / max(x1 - x0, 1e-3), height / max(y1 - y0, 1e-3)) * 0.9
        x = (x0 + x1) / 2 + (width / 2 - left - free / 2) / scale     # le milieu de la vue entière
        y, w, h = (y0 + y1) / 2, 0.45 * width / scale, 0.45 * height / scale
        c.fit((x - w, y - h, x + w, y + h))

    def show_all(self) -> None:
        """Toutes les poches dans la vue."""
        if self.canvas.doc is not self.doc:
            return
        self.light.current = -1
        self.table.clearSelection()
        self.table.setCurrentIndex(QModelIndex())
        boxes = np.array([p.box() for p in self.pockets])
        (x0, y0), (x1, y1) = boxes[:, :2].min(axis=0), boxes[:, 2:].max(axis=0)
        m = max(0.05 * max(x1 - x0, y1 - y0), ZOOM_MIN / 2)
        self._frame(float(x0 - m), float(y0 - m), float(x1 + m), float(y1 + m))

    def select_items(self) -> list:
        """Les objets du dessin qui bordent les poches, sélectionnés."""
        if self.canvas.doc is not self.doc:
            return []
        items = drawing_items(self.doc, self.panel.setup(), self.pockets)
        self.canvas.select(items)
        self.panel.win.statusBar().showMessage(
            tr('{0} objet(s) sélectionné(s) : créez une opération avec un outil plus fin').format(len(items)) if items
            else tr('Aucun objet du dessin ne borde ces poches'), 8000)
        return items
