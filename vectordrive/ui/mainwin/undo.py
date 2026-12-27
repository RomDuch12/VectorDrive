"""Fenêtre principale : annuler et refaire, historique des volumes.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `UndoMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import copy
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QMenu

from ...cam.model import copy_raw
from ...core.document import Layer, prepare_steps
from ...i18n import tr


#: dernier élément d'un pas : {opération : ses objets d'avant}, et rien d'autre de la FAO — annuler une commande du
#: dessin n'efface pas le travail fait après dans les opérations (`ShapesMixin._ops_follow`, 19/12)
OPS_ITEMS = 'fao_objets'

#: dernier élément d'un pas qui porte le réglage FAO : les parcours calculés d'alors (`CamPanel.paths_kept`), qui
#: reviennent avec leur opération sans recalcul ; None : lâchés (trop vieux), à recalculer
PATHS = 'fao_parcours'
#: mouvements de parcours gardés pour cela, au plus, dans une pile ; les pas les plus anciens les lâchent d'abord
PATHS_MOVES = 500_000

#: dernier élément d'un pas : les parcours que la commande a retournés (`CamPanel.turn_back`), et rien d'autre
TURNED = 'fao_sens'


#: marque du pas posé, laissée dans la fonction qui l'a posé : elle disparaît avec elle, quand la commande est finie
MARK = '__pas_de_defaire__'


class UndoMixin:
    """Méthodes de la fenêtre principale : annuler et refaire, historique des volumes."""

    # --- annuler / refaire --------------------------------------------------
    def _snapshot(self):
        from ...core.document import struct_copy_layers
        d = self.canvas.doc
        # structure copiée, tracés partagés (ils ne sont jamais modifiés en place)
        return (struct_copy_layers(d.layers), copy.deepcopy(d.plate), copy.deepcopy(d.tools), d.active,
                copy.deepcopy(d.extra.get('guides', [])), copy.deepcopy(d.extra.get('notes', [])))

    def push_undo(self, label: str | None = None, *, with_cam: bool = False, keys: tuple = ()) -> None:
        """Pas d'annulation ; `with_cam` : le réglage FAO revient aussi (une
        commande qui ajoute au dessin et au réglage, comme le coupon d'essai) ;
        `keys` : d'autres réglages du document (`doc.extra`) aussi (variables…)."""
        if self._replaying or getattr(self, '_undo_held', False):   # recalcul dans un dessin provisoire ; `one_undo`
            return
        self.bat_guard()                                 # son BAT est ouvert : rien ne change (19/12)
        from ...core import linked as LK
        LK.prime(self.canvas.doc, self._links_state())    # l'état des originaux avant la modification
        snap = self._snapshot() + (label or self._undo_label(),)
        keys = tuple(keys) + (('fao',) if with_cam else ())
        snap += ({k: copy_raw(self.canvas.doc.extra.get(k)) for k in keys},)      # (`_ops_follow` y ajoute)
        if 'fao' in keys:
            snap[7][PATHS] = self._paths_kept()
        self._undo.append(snap)
        self._fold_steps(self._undo)
        self._undo_pushes = getattr(self, '_undo_pushes', 0) + 1          # pile pleine : la longueur ne bouge plus
        self._step_mark = (self._undo_pushes, id(snap))  # le pas de la commande en cours (`say_unseen`)
        self.step_opened(sys._getframe(1))
        held = getattr(self, '_agent_ref', None)
        if held is not None and not getattr(self, '_agent_visit', 0) and (
                not self.docs or not (0 <= self.doc_index < len(self.docs))
                or self.docs[self.doc_index] is not held()):
            # l'utilisateur, dans un autre onglet pendant la demande de l'assistant : pas un pas de la demande
            # (dans l'onglet tenu, affiché, verrouillé : les pas sont les siens)
            self._undo_pushes_elsewhere = getattr(self, '_undo_pushes_elsewhere', 0) + 1
        if len(self._undo) > getattr(self, 'undo_limit', 200):
            self._undo.pop(0)
        self._redo.clear()
        self._history_changed()
        guard = getattr(self, 'fao_guard', None)
        if guard is not None:                            # les formes des parcours avant la modification
            guard.before_change()

    def push_turned(self, label: str, pairs: list) -> None:
        """Le pas de Défaire d'une inversion de sens (`CamPanel._turn_paths`)."""
        n = getattr(self, '_undo_pushes', 0)
        self.push_undo(label)
        if self._undo and (getattr(self, '_undo_pushes', 0) > n or getattr(self, '_undo_held', False)):
            self._undo[-1][7].setdefault(TURNED, []).extend(pairs)          # (`one_undo` : dans son pas)

    def _fold_steps(self, stack: list) -> None:
        """Les pas gardés ne tiennent pas chacun une copie des tracés simplement déplacés (`document.fold_steps`)."""
        from ...core.document import fold_steps
        self._settle_now()
        fold_steps(stack, self.canvas.doc.layers)
        self._cap_paths(stack)

    _settling = None            # après Ctrl+Z : (pile à replier, dessin, pile à préparer), puis (None, None, travail)

    def _settle_later(self, stack: list, ahead: list) -> None:
        """Ctrl+Z et Ctrl+Y rendent la main avant de ranger (23/12, très gros dessin : jusqu'à 1,5 s d'attente) :
        `stack` est repliée une fois le dessin affiché, puis les deux prochains pas de `ahead` sont refaits d'avance,
        par petits bouts, pour revenir aussitôt eux aussi."""
        self._settling = (stack, self.canvas.doc, ahead)
        QTimer.singleShot(0, self, self._settle)

    def _settle_now(self) -> None:
        """Le repli qui attendait encore (touches tenues enfoncées, script) : fait avant un autre pas."""
        job, self._settling = self._settling, None
        if job is not None and job[0] is not None:
            from ...core.document import fold_steps
            fold_steps(job[0], job[1].layers)

    def _settle(self) -> None:
        job = self._settling
        if job is None:
            return
        if job[0] is not None:
            self._settle_now()
            self._settling = (None, None, prepare_steps(job[2][-2:]))
        elif next(job[2], self) is self:                 # plus rien à refaire
            self._settling = None
            return
        QTimer.singleShot(0, self, self._settle)

    def _cap_paths(self, stack: list) -> None:
        """Les parcours gardés dans `stack` : `PATHS_MOVES` mouvements au plus ; tout de suite, jamais remis à plus
        tard (un autre dessin peut être montré entre-temps)."""
        left = PATHS_MOVES                               # les parcours gardés : les plus récents seulement
        seen = {id(tp) for tp in getattr(getattr(self, 'cam_panel', None), 'toolpaths', None) or ()}
        for snap in reversed(stack):
            kept = snap[7].get(PATHS) if len(snap) > 7 else None
            turned = snap[7].get(TURNED) if len(snap) > 7 else None
            for tp in [*(kept['parcours'] if kept else ()), *(t for p in turned or () for t in p[:2] if t is not None)]:
                if id(tp) not in seen:
                    seen.add(id(tp))
                    left -= sum(len(m) for m in (tp.moves, tp.unfaced or (), tp.uncut[0] if tp.uncut else ()))
            if kept and left < 0:
                snap[7][PATHS] = None
            if turned and left < 0:
                snap[7][TURNED] = [(None, None, *p[2:]) for p in turned]

    def _paths_kept(self) -> dict | None:
        fn = getattr(getattr(self, 'cam_panel', None), 'paths_kept', None)
        return fn() if fn is not None else None

    def step_opened(self, frame) -> None:
        """Le dernier pas est celui de la commande `frame` (cette fonction et celles du même fichier qui l'ont appelée),
        tant qu'elle n'a pas rendu la main : ce qu'elle change ensuite dans le réglage FAO en fait partie
        (`fao_covered`). La marque vit dans les variables de la fonction (Python 3.13 et plus : `f_locals` s'écrit)."""
        mark, name = (self._undo_pushes, id(self._undo[-1])), frame.f_code.co_filename
        while frame is not None and frame.f_code.co_filename == name:
            frame.f_locals[MARK] = mark
            frame = frame.f_back

    def fao_covered(self) -> bool:
        """Le réglage FAO va changer : le pas de la commande en cours le rend-il déjà ? Un pas posé pour le dessin seul
        retient alors aussi le réglage d'avant. Faux : ce changement est un pas à lui (`CamPanel.save`)."""
        if self._replaying:
            return True
        if not getattr(self, '_undo_held', False):
            if not self._undo:
                return False
            mark, f = (getattr(self, '_undo_pushes', 0), id(self._undo[-1])), sys._getframe(1)
            while f is not None and f.f_locals.get(MARK) != mark:
                f = f.f_back
            if f is None:
                return False
        top = self._undo[-1] if self._undo else ()
        if len(top) > 7 and 'fao' not in top[7]:
            fao = copy_raw(self.canvas.doc.extra.get('fao'))
            items = top[7].pop(OPS_ITEMS, {})            # (objets déjà suivis par la commande : ceux d'avant)
            for op in (fao or {}).get('operations') or ():
                if op.get('id') in items:
                    op['items'] = list(items[op['id']])
            top[7].update({'fao': fao, PATHS: self._paths_kept()})
        return True

    def one_undo(self, label: str | None = None, **kw):
        """Un seul pas d'annulation pour plusieurs modifications qui en poseraient chacune un (formulaire commun des
        textes) : `with self.one_undo(…) as step:` — `step['used'] = False` à la fin retire le pas (rien n'a changé) et
        rend ce que sa pose avait retiré (les pas à rétablir, le plus ancien d'une pile pleine). `kw` : ceux de
        `push_undo` (`with_cam`, `keys`) — les `push_undo` du dedans ne posent rien."""
        import contextlib

        @contextlib.contextmanager
        def held():
            state = self.step_state()
            self.push_undo(label, **kw)
            mark = self._undo[-1] if getattr(self, '_undo_pushes', 0) > state[0] else None   # posé ici (pas imbriqué)
            step = {'used': True}
            was, self._undo_held = getattr(self, '_undo_held', False), True
            try:
                yield step
            finally:
                self._undo_held = was
                if mark is not None and not step['used'] and self._undo and self._undo[-1] is mark:
                    self._take_back(state)
        return held()

    def step_state(self) -> tuple:
        """Les piles avant une commande : (pas posés, posés ailleurs, pas à rétablir, le plus ancien, le dessin)."""
        return (getattr(self, '_undo_pushes', 0), getattr(self, '_undo_pushes_elsewhere', 0), list(self._redo),
                self._undo[0] if self._undo else None, self.canvas.doc)

    def _take_back(self, state: tuple) -> None:
        """Le dernier pas retiré ; les piles redeviennent celles de `state` (`step_state`, juste avant lui)."""
        self._undo.pop()
        self._undo_pushes, self._undo_pushes_elsewhere = state[:2]
        self._redo[:] = state[2]
        if state[3] is not None and (not self._undo or self._undo[0] is not state[3]):
            self._undo.insert(0, state[3])               # pile pleine : le plus ancien était sorti

    def drop_idle_step(self, state: tuple) -> bool:
        """La commande qui vient de finir n'a posé qu'un pas depuis `state` et le dessin est resté le même (« 100 % »,
        déjà centré, même réglage…) : le pas est retiré, Refaire garde les siens. Pour une commande faite d'un coup
        seulement : une autre changerait encore le dessin, sans pas pour y revenir. Rend vrai s'il est retiré."""
        if self.canvas.doc is not state[4] or not self._undo or getattr(self, '_undo_pushes', 0) != state[0] + 1 \
                or getattr(self, '_undo_held', False) or not self._unchanged_since(self._undo[-1]):
            return False
        self._take_back(state)
        self._history_changed()
        return True

    def _unchanged_since(self, snap: tuple) -> bool:
        from ...core.document import unfold_step
        d = self.canvas.doc
        try:
            unfold_step(snap)
            kept = {k: v for k, v in snap[7].items() if k != PATHS}
            return (not kept.pop(TURNED, None) and not kept.pop(OPS_ITEMS, None)
                    and snap[1:4] == (d.plate, d.tools, d.active)
                    and snap[4] == d.extra.get('guides', []) and snap[5] == d.extra.get('notes', [])
                    and all(d.extra.get(k) == v for k, v in kept.items()) and snap[0] == d.layers)
        except Exception:                                # valeur qui ne se compare pas (tableau d'un plugin…) : gardé
            return False

    def _undo_label(self) -> str:
        """Nom d'un pas d'annulation : la commande lancée à l'instant, sinon
        l'outil de dessin actif, sinon une modification au plan de travail."""
        import time
        name, t = getattr(self, '_last_cmd', ('', 0.0))
        if name and time.monotonic() - t < 2.0:
            return name
        tool = getattr(self.canvas, 'tool', 'select')
        act = self.A.get(f'tool_{tool}') if hasattr(self, 'A') else None
        if tool != 'select' and act is not None:
            return act.text().replace('&', '')
        return tr('Modification au plan de travail')

    @staticmethod
    def _label_of(snap) -> str:
        return snap[6] if len(snap) > 6 and snap[6] else tr('Modification')

    def undo_labels(self) -> list[str]:
        """Pas d'annulation, le plus récent d'abord."""
        return [self._label_of(s) for s in reversed(self._undo)]

    def redo_labels(self) -> list[str]:
        return [self._label_of(s) for s in reversed(self._redo)]

    def history_timeline(self) -> tuple:
        """Les modifications du dessin dans l'ordre, les défaites comprises, et le nombre de celles qui sont faites :
        l'état montré est celui d'après la modification de ce rang (0 : l'état de départ)."""
        return ([self._label_of(s) for s in self._undo] + [self._label_of(s) for s in reversed(self._redo)],
                len(self._undo))

    def history_signature(self) -> tuple:
        """Change dès que les piles d'annulation changent (autre modification, autre dessin)."""
        return (len(self._undo), len(self._redo), getattr(self, '_undo_pushes', 0), id(self.canvas.doc))

    def history_go(self, done: int) -> int:
        """Revient à l'état où `done` modifications sont faites (défait ou refait ce qu'il faut) ; rend le nombre
        de modifications faites à l'arrivée. La saisie de texte en cours est d'abord terminée : elle est un pas."""
        self.finish_typing()
        done = max(0, min(int(done), len(self._undo) + len(self._redo)))
        n = len(self._undo)
        if done < n:
            self.undo_steps(n - done)
        elif done > n:
            self.redo_steps(done - n)
        return len(self._undo)

    def show_history(self, force: bool = False):
        """La liste des modifications par-dessus le plan de travail (`ui.history_hud`), pour quelques secondes ;
        rend la liste, ou None quand l'option « Défaire et Refaire montrent la liste » est décochée (`force` : la
        montrer quand même)."""
        from ..options import value as option
        if not force and not option(self.settings, 'options/annulations_liste'):
            return None
        hud = getattr(self, '_history_hud', None)
        if hud is None:
            from ..history_hud import HistoryHud
            hud = self._history_hud = HistoryHud(self)
        hud.show_now()
        return hud

    def _history_changed(self, hide: bool = False) -> None:
        """Les piles d'annulation ont changé : la liste des modifications, si elle est à l'écran, suit (`hide` :
        elle s'efface — un autre dessin)."""
        hud = getattr(self, '_history_hud', None)
        if hud is not None:
            if hide:
                hud.hide()
            else:
                hud.stacks_changed()
        panel = getattr(self, 'history_panel', None)
        if panel is not None:                            # le panneau Défaire / Refaire, s'il est montré
            panel.stacks_changed()

    def user_undo(self) -> None:
        """« Défaire » lancé par l'utilisateur : le pas est défait, et la liste des modifications se montre."""
        self.undo()
        self.show_history()

    def user_redo(self) -> None:
        """« Refaire » lancé par l'utilisateur : le pas est refait, et la liste des modifications se montre."""
        self.redo()
        self.show_history()

    def undo_steps(self, n: int) -> None:
        for _ in range(max(0, n)):
            self.undo()

    def redo_steps(self, n: int) -> None:
        for _ in range(max(0, n)):
            self.redo()

    def _steps_menu(self, redo: bool = False) -> None:
        from PySide6.QtGui import QCursor
        labels = self.redo_labels() if redo else self.undo_labels()
        m = QMenu(self)
        if not labels:
            m.addAction(tr('Rien à refaire') if redo else tr('Rien à défaire')).setEnabled(False)
        for i, lab in enumerate(labels[:30]):
            act = m.addAction(f'{i + 1}. {lab}')
            act.triggered.connect(lambda _=False, n=i + 1: (self.redo_steps(n) if redo else self.undo_steps(n)))
        m.exec(QCursor.pos())
        m.deleteLater()

    def _restore(self, snap) -> None:
        try:
            self._put_back(snap)
        finally:
            self._read_once(False)

    def _read_once(self, on: bool) -> None:
        fn = getattr(getattr(self, 'cam_panel', None), 'read_once', None)
        if fn is not None:
            fn(on)

    def _put_back(self, snap) -> None:
        from ...core.document import unfold_step
        self._forget_lost()
        unfold_step(snap)
        d = self.canvas.doc
        d.layers, d.plate, d.tools, d.active = snap[:4]
        if len(snap) > 4:
            d.extra['guides'] = copy.deepcopy(snap[4])
        if len(snap) > 5 and isinstance(snap[5], list):
            if snap[5]:
                d.extra['notes'] = copy.deepcopy(snap[5])
            else:
                d.extra.pop('notes', None)
        if len(snap) > 7:                                # pas qui porte aussi des réglages du document
            cam = getattr(self, 'cam_panel', None) if 'fao' in snap[7] or OPS_ITEMS in snap[7] else None
            before = [o.id for o in cam.setup().operations] if cam is not None else None
            was = {op.get('id'): op for op in self._raw_ops()}
            tools = list((d.extra.get('fao') or {}).get('tools') or ())
            for k, v in snap[7].items():
                if k in (PATHS, TURNED):
                    continue
                if k == OPS_ITEMS:
                    for op in self._raw_ops():
                        if op.get('id') in v:
                            op['items'] = list(v[op['id']])
                elif v is None:
                    d.extra.pop(k, None)
                else:
                    d.extra[k] = copy_raw(v)
        self._read_once(True)                            # réglage remis : plus rien ne le change sur place d'ici la fin
        if len(snap) > 7:
            if cam is not None:
                cam.refresh()
                if 'fao' in snap[7] and hasattr(cam, 'paths_back'):
                    cam.paths_back(snap[7].get(PATHS), was, tools)       # les parcours de ces opérations, sans calcul
                cam.follow_order(before)                 # parcours dans l'ordre des opérations remises
                cam.stock_changed()                      # brut remis : les déplacements gris le suivent (2D, 3D)
            if snap[7].get(TURNED):
                self.cam_panel.turn_back(snap[7][TURNED])
            if 'origine' in snap[7]:                     # règles, position, panneau Dimensions : comptées d'elle
                self.canvas.originChanged.emit()
        self.canvas.selection = []
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        guard = getattr(self, 'fao_guard', None)
        if guard is not None:                            # défaire, refaire : pas une modification à signaler
            guard.forget()
            self.canvas.flash([])                        # ni un contour qui clignoterait à l'ancienne place

    def _counter_snapshot(self, s) -> tuple:
        out = self._snapshot() + (self._label_of(s),)
        if len(s) > 7:
            out += ({k: {op['id']: list(op.get('items') or []) for op in self._raw_ops() if op.get('id') in s[7][k]}
                     if k == OPS_ITEMS else self._paths_kept() if k == PATHS
                     else [(now, back, o, r, not v) for back, now, o, r, v in reversed(s[7][k])] if k == TURNED
                     else copy_raw(self.canvas.doc.extra.get(k)) for k in s[7]},)
        return out

    def _raw_ops(self) -> list:
        fao = self.canvas.doc.extra.get('fao')
        return [d for d in (fao.get('operations') or []) if isinstance(d, dict)] if isinstance(fao, dict) else []

    def _undo_step_back(self) -> None:
        """La commande en cours s'arrête (calcul d'une grosse sélection annulé, `transform_selection` rend faux) : le
        dessin revient tel qu'au dernier pas d'annulation, qu'elle avait posé, et ce pas est retiré (ni Refaire, ni pas
        vide). Les pas à refaire, vidés en posant ce pas, ne reviennent pas."""
        if not self._undo:
            return
        s = self._undo.pop()
        self._undo_pushes = max(0, getattr(self, '_undo_pushes', 1) - 1)
        self._links_cache = {}
        self._restore(s)
        self._history_changed()

    def undo(self) -> None:
        self.finish_typing()                             # la saisie en cours est un pas d'annulation
        if self._undo:
            guard = getattr(self, 'fao_guard', None)
            if guard is not None:                        # formes à la base d'un parcours : comparées après (20/11)
                guard.history_before()
            self._settle_now()
            s = self._undo.pop()
            self._redo.append(self._counter_snapshot(s))
            self._links_cache = {}                        # le dessin revient en arrière, copies comprises
            self._restore(s)
            self._cap_paths(self._redo)
            self._settle_later(self._redo, self._undo)
            back = getattr(self, '_import_view', None)    # un import qui avait porté la vue : rendue (17/12),
            if back is not None and back[0] is s:         # sauf si l'utilisateur l'a changée depuis
                import math
                self._import_view = None
                c = self.canvas
                if all(math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6) for a, b in zip((c.scale, c.ox, c.oy), back[2])):
                    c.scale, c.ox, c.oy = back[1]
                    c.update()
            self._selection_back(s)                       # un alignement : la référence de nouveau sélectionnée (19/12)
            self._history_changed()
            if guard is not None:
                guard.history_after()

    def redo(self) -> None:
        self.finish_typing()
        if self._redo:
            guard = getattr(self, 'fao_guard', None)
            if guard is not None:
                guard.history_before()
            self._settle_now()
            s = self._redo.pop()
            self._undo.append(self._counter_snapshot(s))
            self._links_cache = {}
            self._restore(s)
            self._cap_paths(self._undo)
            self._settle_later(self._undo, self._redo)
            self._history_changed()
            if guard is not None:
                guard.history_after()

    #: onglet Design 3D : (groupe, gros boutons, petits boutons), dans l'ordre de SolidCraft
    #: (Solide › Créer, Modifier ; Tôlerie ; Plasturgie ; Inspecter ; Insérer)
    # historique des volumes (core.history3d)
    _hist_busy = False          # une commande notée est en cours : celles qu'elle appelle n'ont pas d'étape à elles

    _replaying = False          # un recalcul est en cours

    _hist_prefill = None        # réglages à présenter dans la fenêtre de la commande reprise

    _hist_centers = None        # où poser une primitive recalculée

    _last_ask = None            # les derniers réglages donnés à `_ask`

    history_error = ''          # pourquoi le dernier recalcul n'a pas abouti

    def _has_history(self, item) -> bool:
        from ...core import history3d as HI
        return HI.has_history(item)

    def _hist_run(self, name, fn, args, kwargs):
        """Fait une commande de volumes et note sur ce qu'elle rend de quoi la refaire."""
        import inspect
        import json
        from ...core import history3d as HI
        if self._hist_busy or self._replaying:
            return fn(self, *args, **kwargs)
        gathered, kw, centers = None, {}, None
        self._hist_busy = True
        try:
            try:                                           # un historique qu'on ne sait pas noter n'empêche pas la commande
                gathered = HI.gather(list(self.canvas.selection))
                bound = inspect.signature(fn).bind(self, *args, **kwargs).arguments
                kw = {k: v for k, v in bound.items() if k not in ('self', 'params')}
                if name == 'solid_permute' and kw.get('keep') is None:
                    from PySide6.QtWidgets import QApplication
                    kw['keep'] = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
                if name == 'solid_primitive':
                    centers = self._solid_centers()
            except (TypeError, ValueError, KeyError, AttributeError):
                gathered = None
            self._last_ask = None
            out = fn(self, *args, **kwargs)
            note = self._last_ask
        finally:
            self._hist_busy = False
        if gathered is not None and isinstance(out, list) and out:
            try:
                json.dumps([kw, note['values'] if note else None])
                HI.attach(out, name, kw, note, gathered, centers)
            except (TypeError, ValueError, KeyError, AttributeError):    # le volume est fait, il sera figé
                pass
        return out

    def history_title(self, step: dict) -> str:
        """Le nom d'une étape : celui de sa fenêtre de réglages, ou de son bouton."""
        if step.get('title'):
            return step['title']
        cmd, kw = step['cmd'], step.get('kw') or {}
        key = f"solid_{kw['op']}" if cmd == 'solid_boolean' and 'op' in kw else cmd
        action = self.A.get(key)
        return action.text().replace('&', '').rstrip('…') if action is not None else cmd

    def _hist_input(self, entry: dict, done: list):
        """L'objet d'une entrée, remis dans l'état où la commande l'a pris."""
        import numpy as np
        from ...core import solids as SO
        from ...io import native
        if entry['kind'] == 'item':
            return native._item_in(copy.deepcopy(entry['item']))
        s = done[entry['step']].transformed(np.asarray(entry['t'], dtype=np.float64).reshape(4, 4))
        s.name, s.color = entry.get('name', ''), tuple(entry.get('color', SO.ALU))
        it = SO.make_shape(s, entry.get('tool', 0))
        it.id = entry.get('id', it.id)
        it.extra.update(copy.deepcopy(entry.get('extra') or {}))
        return it

    def _hist_step(self, step: dict, done: list, asking: bool = False):
        """Le volume d'une étape, à la place de son calcul. `step` est mis à jour
        (réglages donnés dans la fenêtre si `asking`)."""
        import inspect
        from ...core import history3d as HI
        from ...core import solids as SO
        items = [self._hist_input(e, done) for e in step['inputs']]
        if step.get('off'):
            first = next((SO.of_item(it) for it in items if SO.is_solid(it)), None)
            if first is None:
                raise HI.HistoryError(tr('Cette étape crée le volume : on ne peut pas la suspendre.'))
            return first
        doc, canvas = self.canvas.doc, self.canvas
        fn = getattr(self, step['cmd'])
        kw = dict(step.get('kw') or {})
        if 'params' in inspect.signature(fn).parameters:
            kw['params'] = None if asking else step.get('params')
        saved = doc.layers, doc.active, list(canvas.selection)
        doc.layers, doc.active = [Layer(items=list(items))], 0
        canvas.selection = list(items)
        self._hist_centers = step.get('centers')
        self._hist_prefill = (step.get('params') or {}) if asking else None
        self._last_ask = None
        self.statusBar().clearMessage()
        try:
            out = fn(**kw)
        finally:
            doc.layers, doc.active, canvas.selection = saved[0], saved[1], saved[2]
            self._hist_centers = self._hist_prefill = None
        solids = [it for it in out if SO.is_solid(it)] if isinstance(out, list) else []
        rank = int(step.get('index', 0))
        if rank >= len(solids):
            why = self.statusBar().currentMessage()
            raise HI.HistoryError(tr('L’étape « {0} » n’aboutit plus. {1}').format(self.history_title(step), why).strip())
        if self._last_ask is not None:
            step['params'] = self._last_ask['values']
            step['shown'] = self._last_ask['shown']
        return SO.of_item(solids[rank])

    def _hist_eval(self, steps: list, ask: int | None = None):
        """Refait les étapes dans l'ordre et rend le volume de la dernière. Ce qui ne sert plus est lâché en route."""
        from ...core import history3d as HI
        ask = None if ask is None else ask % len(steps)
        free = HI.last_uses(steps)
        done = []
        for i, step in enumerate(steps):
            done.append(self._hist_step(step, done, asking=i == ask))
            for rank in free[i]:
                done[rank] = None
        return done[-1]

    def _hist_apply(self, item, hist: dict, label: str, ask: int | None = None):
        """Recalcule `hist` ; le nouveau volume prend la place de `item`, avec le
        déplacement fait depuis. Rend la nouvelle forme, ou None (`history_error` dit pourquoi ;
        rien n'a changé, le dessin est celui d'avant)."""
        import numpy as np
        from ...core import history3d as HI
        from ...core import solids as SO
        self.history_error = ''
        canvas = self.canvas
        blocked = canvas.blockSignals(True)
        canvas.setUpdatesEnabled(False)
        self._replaying = True
        try:
            s = self._hist_eval(hist['steps'], ask)
        except HI.HistoryCancelled:
            return None
        except (HI.HistoryError, SO.SolidError, ValueError, KeyError, TypeError, IndexError) as ex:
            self.history_error = str(ex)
            self.statusBar().showMessage(self.history_error, 8000)
            return None
        finally:
            self._replaying = False
            canvas.setUpdatesEnabled(True)
            canvas.blockSignals(blocked)
            canvas.invalidate()
            if self.panel3d is not None:                   # un rafraîchissement a pu voir le dessin provisoire
                self.panel3d.stale = True
                if self.view_mode() == '3d':
                    self._refresh3d.start()
        place = HI.placement(item)
        new = SO.with_solid(item, s)
        new.path = SO.silhouette(s.transformed(np.asarray(place, dtype=np.float64).reshape(4, 4)))
        new.extra[SO.KEY] = dict(new.extra[SO.KEY], m=place)
        new.extra[HI.KEY] = dict(hist, result=HI.mesh_hash(new))
        return new if self._replace_item(item, new, label) else None

    def _hist_copy(self, item) -> dict | None:
        """Une copie de l'historique à modifier : celui du dessin reste juste si le recalcul échoue."""
        from ...core import history3d as HI
        hist = HI.history_of(item)
        if hist is None:
            self.history_error = tr('Ce volume a été changé hors de son historique : il n’y a plus rien à reprendre.')
            return None
        return copy.deepcopy(hist)

    def history_set_params(self, item, ref: int, params: dict):
        """Change des réglages de l'étape `ref` (-1 : la dernière) et recalcule."""
        hist = self._hist_copy(item)
        if hist is None:
            return None
        step = hist['steps'][ref]
        step['params'] = dict(step.get('params') or {}, **params)
        return self._hist_apply(item, hist, tr('Historique du volume'))

    def history_edit_params(self, item, ref: int):
        """La fenêtre de réglages de l'étape, remplie de ses valeurs ; le volume se recalcule si on valide."""
        hist = self._hist_copy(item)
        if hist is None:
            return None
        return self._hist_apply(item, hist, tr('Historique du volume'), ask=ref)

    def history_set_off(self, item, ref: int, off: bool):
        """Suspend ou reprend l'étape `ref`."""
        from ...core import history3d as HI
        hist = self._hist_copy(item)
        if hist is None:
            return None
        step = hist['steps'][ref]
        if off and not HI.can_suspend(step):
            self.history_error = tr('Cette étape crée le volume : on ne peut pas la suspendre.')
            return None
        step['off'] = bool(off)
        return self._hist_apply(item, hist, tr('Historique du volume'))

    def history_set_sketch(self, item, ref: tuple, sketch):
        """L'esquisse donnée à l'entrée `ref` (étape, entrée) ; le volume se recalcule."""
        from ...core import history3d as HI
        from ...io import native
        hist = self._hist_copy(item)
        if hist is None:
            return None
        if sketch.to_path().bbox() is None:                  # (vide : le volume reste tel qu'il était)
            self._nothing_placed()
            return None
        entry = HI.at(hist, ref)
        old = native._item_in(copy.deepcopy(entry['item']))
        entry['item'] = native._item_out(self._sketch_shape(old, sketch))
        return self._hist_apply(item, hist, tr('Historique du volume'))

    def history_edit_sketch(self, item, ref: tuple):
        """Reprendre l'esquisse d'une entrée dans sa fenêtre ; le volume se recalcule si on valide."""
        from ...core import history3d as HI
        from ...core import sketch as SK
        from ..sketch_editor import SketchEditor
        hist = HI.history_of(item)
        data = HI.sketch_of(HI.at(hist, ref)) if hist is not None else None
        if data is None:
            return None
        dlg = SketchEditor(self, SK.Sketch.from_dict(data))
        self.sketch_box = dlg
        if not dlg.exec():
            return None
        return self.history_set_sketch(item, ref, dlg.sketch)

    def solid_history(self, item=None):
        """La fenêtre de l'historique du volume choisi."""
        from ...core import history3d as HI
        from ..history3d_dialog import HistoryDialog
        if item is None:
            pairs = self._selected_solids()
            if len(pairs) != 1:
                self.statusBar().showMessage(tr('Sélectionnez un volume.'), 5000)
                return None
            item = pairs[0][0]
        if not HI.has_history(item):
            self.statusBar().showMessage(tr('Ce volume n’a pas d’historique : importé, ou changé hors de ses commandes.'), 7000)
            return None
        dlg = HistoryDialog(self, item)
        self.history_box = dlg
        dlg.exec()
        return dlg.item
