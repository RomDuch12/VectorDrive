"""Fenêtre principale : onglets de documents : nouveau, fermer, rouvrir, épingler, renommer.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `TabsMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import os
import pathlib

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMenu, QMessageBox

from ...core.document import Document, Plate
from ..icons import icon
from ...i18n import tr


class TabsMixin:
    """Méthodes de la fenêtre principale : onglets de documents : nouveau, fermer, rouvrir, épingler, renommer."""

    # --- fichiers -----------------------------------------------------------
    def _confirm_discard(self) -> bool:
        """Avant de tout fermer (fermeture, mise à jour) : avec la session
        silencieuse, rien n'est perdu ; sans elle, chaque dessin modifié est
        proposé à l'enregistrement. Rend False si l'utilisateur renonce."""
        if getattr(self, '_update_settled', False):      # mise à jour de l'application : tout vient d'être passé à la
            return True                                  # nouvelle version (`app_update`), rien n'est redemandé
        if not self._bat_leave(self.docs):               # un BAT commencé dans un onglet (19/12)
            return False
        if self.session_dir is not None:
            return True
        was, self._closing_asks = getattr(self, '_closing_asks', False), True
        try:                                             # l'assistant ne change plus rien (`agent.windows.check`) : un
            return self._ask_every_tab()                 # onglet déjà passé en revue serait perdu (19/12)
        finally:
            self._closing_asks = was

    def _ask_every_tab(self) -> bool:
        """Chaque dessin modifié gardé ou proposé à l'enregistrement (`_confirm_discard`)."""
        self._store_current()
        silent = self._keeps_closed()
        self._kept_now = []
        for i in range(len(self.docs)):
            t = self.docs[i]
            if silent and self._needs_keeping(t) and self._keep_closed(t) is not None:
                self._kept_now.append(t.uid)
                continue                                 # gardé sans question, à rouvrir (demande du 24/11)
            if t.modified:
                self.switch_tab(i)
                if self._ask_save(t) == 'cancel':
                    self._forget_kept_now()              # la fenêtre reste : rien de gardé pour rien
                    return False
        return True

    def _forget_kept_now(self) -> None:
        """La fermeture (ou la mise à jour) n'a pas eu lieu : les onglets gardés pour elle, toujours ouverts, ne sont
        plus à rendre (une copie d'avant un enregistrement reviendrait sinon, « non enregistrée »)."""
        from .. import closed_store
        for uid in getattr(self, '_kept_now', None) or ():
            closed_store.forget(uid)
        self._kept_now = []

    #: réglage : les onglets gardés à la fermeture de la fenêtre (sans session), à rouvrir au prochain lancement
    REOPEN_KEY = 'fichiers/a_rouvrir'

    def _pending_reopen(self) -> list[str]:
        v = self.settings.value(self.REOPEN_KEY, [])
        if isinstance(v, str):
            v = [v]
        return [str(u) for u in (v or []) if u]

    def _remember_reopen(self) -> None:
        """La fenêtre se ferme sans session : les onglets gardés à l'instant (`_confirm_discard`) sont notés, pour
        revenir d'eux-mêmes au prochain lancement (`reopen_kept`) — pas ceux qu'on avait fermés un par un."""
        now = list(getattr(self, '_kept_now', None) or ())
        uids = [u for u in self._pending_reopen() if u not in now] + now
        if uids:
            self.settings.setValue(self.REOPEN_KEY, uids)

    def reopen_kept(self) -> int:
        """Au lancement (demande du 24/11 : « enregistrement silencieux qui réapparaît à la réouverture, avec
        l'étoile ») : les onglets gardés à la fermeture de la dernière fenêtre sans session reviennent d'eux-mêmes,
        toujours non enregistrés, avec leur nom, leur épingle et leurs parcours. Chacun reste en sûreté dans les
        onglets gardés, sous son identifiant, jusqu'à son enregistrement ou sa fermeture ; chaque identifiant quitte la
        liste juste avant sa tentative (un plantage ne la rejoue pas). Un dessin illisible est sauté, et laissé dans
        « Rouvrir un onglet fermé » ; un fichier déjà ouvert : relu dans son onglet s'il y est intact, sauté s'il y
        est modifié. Rend le nombre d'onglets rouverts."""
        from .. import closed_store
        from ..doctabs import same_file
        self.settings.sync()                             # la liste écrite par la fenêtre fermée à l'instant
        n = skipped = 0
        for uid in self._pending_reopen():
            left = [u for u in self._pending_reopen() if u != uid]
            if left:
                self.settings.setValue(self.REOPEN_KEY, left)
            else:
                self.settings.remove(self.REOPEN_KEY)
            self.settings.sync()
            try:
                k = next((x for x in closed_store.entries() if x.uid == uid), None)
            except OSError:
                k = None
            if k is None:                                # rouvert ou oublié entre-temps
                continue
            at = None
            if k.path:                                   # pas deux onglets d'un même fichier
                self._store_current()
                at = next((j for j, t in enumerate(self.docs) if same_file(t.path, k.path)), None)
                if at is not None and self.docs[at].modified:
                    skipped += 1                         # ouvert et modifié : la copie gardée attend dans le dossier
                    continue
            try:
                ok = bool(self.reopen_tab(k, at=at, keep=True))
            except Exception:                            # noqa: BLE001 — un onglet abîmé n'empêche pas les autres
                ok = False
            n += ok
            skipped += not ok
        if n or skipped:
            msg = tr('{0} onglet(s) non enregistré(s) rouvert(s), tel(s) qu’à la fermeture').format(n)
            if skipped:
                msg += tr(' — {0} laissé(s) dans « Rouvrir un onglet fermé »').format(skipped)
            self.statusBar().showMessage(msg, 8000)
        return n

    # --- onglets gardés à la fermeture (demande du 24/11, « à la manière de npp ») ------------------------------------
    def _keeps_closed(self) -> bool:
        """Option : un onglet modifié ou jamais enregistré se ferme sans question, gardé pour être rouvert."""
        from ..options import value
        return bool(value(self.settings, 'options/garder_onglets'))

    @staticmethod
    def _needs_keeping(tab) -> bool:
        """Un onglet qui perdrait quelque chose à sa fermeture : modifié, ou jamais enregistré et pas vide."""
        if tab.modified:
            return True
        return not tab.path and not getattr(tab.doc, 'source_path', None) and not tab.pristine()

    def _keep_closed(self, tab):
        """Le dessin de l'onglet écrit dans les onglets gardés (`closed_store`), sans question ; rend son entrée, ou
        None s'il n'a pas pu l'être (la question revient alors)."""
        import json
        from .. import closed_store, session
        paths = cam = None
        if tab.toolpaths:                                # ses parcours calculés reviennent avec lui
            try:
                paths = session.paths_bytes(tab.toolpaths)
                cp = getattr(self, 'cam_panel', None)
                cam = cp.memo_of(tab.doc) if cp is not None else None
                json.dumps(cam)
            except Exception:                            # noqa: BLE001 — à recalculer : le dessin d'abord
                cam = None if paths else cam
        stamp = None
        if tab.path:                                     # son fichier tel qu'il avait été lu
            stamp = self._tab_stamp(tab)
        import threading
        import types
        from ...io import native
        from ..progress import Cancelled, run
        # écrit dans le fil de calcul (15/12 : 1,5 s figées par 20 000 objets). Le fil n'écrit qu'une copie prise ici
        # (structure copiée, tracés partagés) : l'interface peut changer l'onglet pendant qu'il écrit.
        frozen = types.SimpleNamespace(uid=tab.uid, doc=native.snapshot(tab.doc), path=tab.path,
                                       title=getattr(tab, 'title', ''), pinned=bool(getattr(tab, 'pinned', False)))
        lock, state = threading.Lock(), {}

        def work():
            k = closed_store.keep(frozen, tab.name(), paths=paths, cam=cam, stamp=stamp)
            with lock:
                if not state.get('dropped'):
                    state['kept'] = k
                    return k
            closed_store.forget(frozen.uid)              # Annuler pendant l'écriture : rien à rouvrir
            return None
        try:
            return run(self, tr('Enregistrement de {0}').format(tab.name()), work)
        except Cancelled:                                # Annuler : pas gardé (la question revient, comme avant) ;
            with lock:                                   # l'écriture qui finit après s'efface d'elle-même
                state['dropped'] = True
                late = state.get('kept')
            if late is not None:                         # finie juste avant Annuler : effacée ici
                closed_store.forget(frozen.uid)
            return None
        except Exception as ex:                          # noqa: BLE001 — disque plein, droits… : on demande, comme avant
            self.statusBar().showMessage(tr('Onglet non gardé : {0}').format(ex), 10000)
            return None

    def _ask_save(self, tab, answer: str | None = None) -> str:
        """« Enregistrer les modifications de … ? » : 'save' (enregistré),
        'discard' ou 'cancel'. `answer` : réponse donnée d'avance (essais)."""
        if answer is None:
            box = QMessageBox(QMessageBox.Icon.Question, 'VectorDrive',
                              tr('Enregistrer les modifications de « {0} » ?').format(tab.name()), parent=self)
            save = box.addButton(QMessageBox.StandardButton.Save)
            box.addButton(QMessageBox.StandardButton.Discard)
            cancel = box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            answer = 'save' if box.clickedButton() is save else (
                'cancel' if box.clickedButton() in (cancel, None) else 'discard')
        if answer == 'save':
            self.save()
            if self.modified:                                # « Enregistrer sous » abandonné
                return 'cancel'
        return answer

    def doc_tab_menu(self, i: int, pos=None, exec_menu: bool = True):
        """Clic droit sur un onglet de document : nouveau, dupliquer, recharger,
        enregistrer, enregistrer sous, fermer (l'onglet devient le courant)."""
        from PySide6.QtGui import QCursor
        if 0 <= i < len(self.docs) and i != self.doc_index:
            self.switch_tab(i)
        m = QMenu(self)
        m.addAction(icon('new'), tr('Nouveau'), self.new_document)
        if 0 <= i < len(self.docs):
            m.addAction(icon('duplicate'), tr('Dupliquer'), self.duplicate_tab)
            pinned = self.docs[self.doc_index].pinned
            m.addAction(tr('Renommer…'), lambda _=False: self.rename_tab())
            m.addAction(tr('Détacher l’épingle') if pinned else tr('Épingler'), lambda _=False: self.pin_tab())
            r = m.addAction(icon('open'), tr('Recharger depuis le disque'), self.reload_tab)
            r.setEnabled(bool(self.path) and pathlib.Path(self.path).is_file())
            src = self.path or getattr(self.canvas.doc, 'source_path', None) or ''
            o = m.addAction(tr('Ouvrir le dossier contenant'), lambda s=src: self.reveal_file(s))
            o.setEnabled(bool(src) and pathlib.Path(src).exists())
            o.setToolTip(str(src))
            m.addSeparator()
            m.addAction(icon('save'), tr('Enregistrer'), self.save)
            m.addAction(icon('saveas'), tr('Enregistrer sous…'), self.save_as)
            m.addSeparator()
            f = m.addAction(tr('Fermer'), lambda: self.close_tab(self.doc_index))
            f.setEnabled(not pinned)                     # épinglé : retirer d'abord l'épingle
            if self.tab_locked():                        # tenu par l'assistant : ni rechargé ni fermé ; son BAT est
                r.setEnabled(False)                      # ouvert : pas rechargé (fermer le demande)
                f.setEnabled(f.isEnabled() and not self.agent_tab_locked())
        m.addSeparator()
        self._reopen_menu(m)
        if exec_menu:
            m.exec(pos if pos is not None else QCursor.pos())
            m.deleteLater()
        return m

    # --- onglets fermés ----------------------------------------------------------------------------
    CLOSED_MAX = 25

    #: dessins sans fichier gardés en mémoire pour la séance (les plus anciens sont oubliés)
    CLOSED_UNSAVED_MAX = 5

    def _closed_files(self) -> list[str]:
        v = self.settings.value('fichiers/onglets_fermes', [])
        if isinstance(v, str):
            v = [v]
        return [p for p in (v or []) if p]

    def closed_tabs(self) -> list:
        """Onglets à rouvrir, le dernier fermé d'abord (au plus CLOSED_MAX) : le chemin d'un fichier, ou
        l'onglet gardé en mémoire d'un dessin sans fichier. Un fichier ouvert entre-temps n'y est pas."""
        from .. import closed_store
        from ..doctabs import same_file
        self._store_current()
        files = [p for p in self._closed_files()
                 if not any(same_file(t.path, p) or same_file(getattr(t.doc, 'source_path', None), p)
                            for t in self.docs)]
        when = getattr(self, '_closed_when', {})
        uids = {t.uid for t in self.docs}
        try:                                             # gardés sur le disque (même d'une séance d'avant)
            uids |= {m[6:] for _n, _f, m in getattr(self, '_safe_drops', ())     # rouverts à l'instant
                     if m.startswith('ferme:')}
            kept = [k for k in closed_store.entries() if k.uid not in uids     # pas deux onglets d'un même fichier
                    and not (k.path and any(same_file(t.path, k.path) for t in self.docs))]
        except OSError:
            kept = []

        def stamp(e):
            if isinstance(e, str):
                return when.get(e, 0)
            return getattr(e, 'when', 0) or when.get(e.uid, 0)
        items = sorted(list(getattr(self, '_closed_unsaved', [])) + kept + files, key=lambda e: -stamp(e))
        return items[:self.CLOSED_MAX]

    def _give_back(self, doc) -> None:
        """La mémoire du dessin d'un onglet qui se ferme, rendue une fois la fenêtre passée à un autre."""
        from PySide6.QtCore import QTimer

        from ...core import memory
        self.canvas.drop_paths(doc)
        if memory.is_large(doc):
            QTimer.singleShot(0, self, memory.give_back)

    def _remember_closed(self, tab, kept=None) -> None:
        """Onglet qui se ferme : à rouvrir plus tard. Un onglet vide et intact n'est pas gardé. `kept` : son dessin
        déjà gardé sur le disque (`closed_store`), il reviendra de là."""
        from .. import closed_store
        path = tab.path or getattr(tab.doc, 'source_path', None)
        if kept is not None:                             # le fichier relu ne revient pas en plus du dessin gardé
            if path:
                self.settings.setValue('fichiers/onglets_fermes', [p for p in self._closed_files()
                                                                   if pathlib.Path(p) != pathlib.Path(path)])
            return
        closed_store.forget(tab.uid)                     # gardé plus tôt (fermeture abandonnée) : plus à rendre
        if tab.pristine():
            return
        import time as _time
        when = self.__dict__.setdefault('_closed_when', {})
        stamp = max(max(when.values(), default=0) + 1e-3, _time.time())   # l'heure : comparable aux onglets gardés
        path = tab.path or getattr(tab.doc, 'source_path', None)
        if path:
            path = str(pathlib.Path(path))
            when[path] = stamp
            lst = [p for p in self._closed_files() if pathlib.Path(p) != pathlib.Path(path)]
            self.settings.setValue('fichiers/onglets_fermes', ([path] + lst)[:self.CLOSED_MAX])
            return
        tab.undo, tab.redo = [], []                      # la mémoire d'annulation part avec l'onglet
        when[tab.uid] = stamp
        self._closed_unsaved = ([tab] + list(getattr(self, '_closed_unsaved', [])))[:self.CLOSED_UNSAVED_MAX]

    def reopen_tab(self, entry=None, *, at: int | None = None, keep: bool = False) -> bool:
        """Rouvre un onglet fermé (`entry` : un élément de `closed_tabs`, par défaut le dernier fermé).
        Un fichier disparu est retiré de la liste, et dit. Pour un onglet gardé sur le disque — `at` : dans cet
        onglet ; `keep` (réouverture d'elle-même au lancement) : l'onglet reprend l'identifiant de l'entrée, qui reste
        dans le dossier (masquée tant qu'il est ouvert, remplacée à sa fermeture, oubliée à son enregistrement), et
        une entrée illisible n'est pas effacée."""
        if entry is None:
            items = self.closed_tabs()
            if not items:
                self.statusBar().showMessage(tr('Aucun onglet fermé à rouvrir.'), 5000)
                return False
            entry = items[0]
        if isinstance(entry, str):
            from ...core import netguard
            if netguard.is_remote(entry):                # un partage (15/12) : `open_path` attend sa réponse (Annuler)
                if not self.open_path(entry):            # et dit s'il est muet ; l'entrée n'est retirée de la liste
                    return False                         # qu'une fois le fichier rouvert
                self.settings.setValue('fichiers/onglets_fermes', [p for p in self._closed_files() if p != entry])
                return True
            self.settings.setValue('fichiers/onglets_fermes', [p for p in self._closed_files() if p != entry])
            if not pathlib.Path(entry).is_file():
                self.statusBar().showMessage(tr('Fichier introuvable : {0}').format(entry), 6000)
                return False
            return bool(self.open_path(entry))
        from .. import closed_store
        if isinstance(entry, closed_store.Kept):         # gardé sur le disque : rouvert tel quel, non enregistré
            from ...io import companion, registry
            from ..progress import Cancelled, run
            from .files import paint_entries

            def work():                                  # relu, cadres et tracés d'affichage : fil de calcul (15/12)
                got = closed_store.load(entry)
                registry.warm(got[0])                    # (fichier renvoyé depuis : Ctrl+S ne le vise plus, 20/12)
                return got, paint_entries(got[0]), None if companion.replaced(entry.path) else entry.path
            try:
                (doc, tps), shown, path = run(self, tr('Ouverture de {0}').format(entry.name()), work)
            except Cancelled:
                return False
            except Exception as ex:                      # noqa: BLE001 — dessin abîmé : retiré de la liste, et dit ;
                if not closed_store.broken(entry):       # une autre erreur : la seule copie n'est pas effacée (20/12)
                    self.statusBar().showMessage(tr('Onglet non rouvert, toujours gardé : {0}').format(ex), 8000)
                    return False
                if not keep:
                    closed_store.drop(entry)
                self.statusBar().showMessage(tr('Onglet gardé illisible : {0}').format(ex), 8000)
                return False
            self._open_in_tab(doc, path, modified=True, at=at, uid=entry.uid if keep else None)
            self._paint_ready(shown)
            self._dress_tab(entry.custom, entry.pinned)  # son nom donné, son épingle
            if not keep:                                 # ouvert : plus à rendre, une fois gardé par la session
                self._once_safe(lambda: closed_store.drop(entry), 'ferme:' + entry.uid)
            if path:                                     # le fichier tel qu'il était lu avant : un autre enregistrement
                if entry.stamp:                          # depuis sera signalé à « Enregistrer »
                    self._stamp_file(path, tuple(entry.stamp))
                else:
                    key = os.path.normcase(os.path.abspath(path))
                    self.__dict__.setdefault('_file_stamps', {}).pop(key, None)
                    self.docs[self.doc_index].seen.pop(key, None)
            if tps:                                      # ses parcours, comme la session les rend
                try:
                    self.cam_panel.display(tps)
                    self.cam_panel.restore_memo(entry.cam)
                except Exception:                        # noqa: BLE001 — à recalculer
                    pass
            return True
        self._closed_unsaved = [t for t in getattr(self, '_closed_unsaved', []) if t is not entry]
        self._open_in_tab(entry.doc, None, modified=True)
        self._dress_tab(entry.title)
        return True

    def _reopen_menu(self, parent):
        """Sous-menu « Rouvrir un onglet fermé » : les derniers fermés, le plus récent en haut."""
        sub = parent.addMenu(tr('Rouvrir un onglet fermé'))
        items = self.closed_tabs()
        sub.setEnabled(bool(items))
        sub.setToolTipsVisible(True)
        for e in items:
            if isinstance(e, str):
                name, there = pathlib.Path(e).name, pathlib.Path(e).is_file()
                act = sub.addAction(name if there else tr('{0} (introuvable)').format(name),
                                    lambda _=False, x=e: self.reopen_tab(x))
                act.setToolTip(e)
            elif getattr(e, 'file', None):                # gardé sur le disque (`closed_store`)
                import time as _time
                at = _time.strftime('%d/%m %H:%M', _time.localtime(e.when)) if e.when else ''
                act = sub.addAction(tr('{0} (non enregistré, {1})').format(e.name(), at),
                                    lambda _=False, x=e: self.reopen_tab(x))
                act.setToolTip(str(e.path) if e.path else tr('Dessin jamais enregistré, gardé à sa fermeture'))
            else:
                act = sub.addAction(e.name(), lambda _=False, x=e: self.reopen_tab(x))
                act.setToolTip(tr('Dessin sans fichier, gardé pour cette séance'))
        return sub

    def reveal_file(self, path) -> bool:
        """Le dossier du fichier de l'onglet (dessin, programme, fichier importé) ouvert dans l'explorateur,
        le fichier sélectionné."""
        from ..reveal import reveal
        if not path or not reveal(path):
            self.statusBar().showMessage(tr('Fichier introuvable : {0}').format(path or '—'), 6000)
            return False
        return True

    def duplicate_tab(self) -> None:
        """Copie du dessin affiché dans un nouvel onglet (sans titre)."""
        import copy as _copy
        from ...core.document import struct_copy_layers
        src = self.canvas.doc
        doc = _copy.copy(src)
        doc.layers = struct_copy_layers(src.layers)
        doc.plate = _copy.deepcopy(src.plate)
        doc.extra = _copy.deepcopy(src.extra) if isinstance(src.extra, dict) else src.extra
        if isinstance(doc.extra, dict):
            for k in ('vnd_source', 'vnd_signature', 'ia_credits',
                      'ia_conversations', 'ia_marqueurs'):   # plus le VND lu ; ses dépenses d'IA restent
                doc.extra.pop(k, None)
            from ...io import model3d
            src3d = model3d.source_of(src)
            if src3d:                                        # elle garde sa pièce 3D (prises, surfaces posées)
                doc.extra[model3d.SOURCE_KEY] = src3d
        doc.source_path = None
        named = self.docs[self.doc_index].title if 0 <= self.doc_index < len(self.docs) else ''
        shown = dict(getattr(self.canvas, '_cache', None) or {})
        self._open_in_tab(doc, None)
        self._paint_ready(shown)                         # mêmes tracés : leur affichage n'est pas refait (15/12)
        if named:                                        # la copie d'un onglet nommé : son nom, « (copie) »
            self.docs[self.doc_index].title = tr('{0} (copie)').format(named)
        self.modified = True
        self._title()
        self.statusBar().showMessage(tr('Copie du dessin dans un nouvel onglet'), 4000)

    def reload_tab(self, confirm: bool = True) -> bool:
        """Relit le dessin de l'onglet depuis le disque (modifications perdues,
        après confirmation)."""
        path = self.path
        if not path or not pathlib.Path(path).is_file():
            return False
        if self.tab_locked():
            self._tab_refused()
            return False
        if self.modified and confirm and QMessageBox.question(
                self, tr('Recharger'), tr('Abandonner les modifications et relire {0} ?').format(
                    pathlib.Path(path).name)) != QMessageBox.StandardButton.Yes:
            return False
        tab, was = self.docs[self.doc_index], self.modified
        self.modified = tab.modified = False             # relu dans cet onglet (`open_path`)
        try:
            return self.open_path(path)
        finally:                                         # illisible, annulé, ouvert à côté : l'onglet est resté, avec
            if was and any(t is tab for t in self.docs):     # ses modifications ; sans son étoile, elles se perdaient
                tab.modified = True                      # sans rien dire à sa fermeture (24/12)
                if self.docs[self.doc_index] is tab:
                    self.modified = True
                self._title()

    def new_document(self) -> None:
        """Nouveau dessin, dans un nouvel onglet (ou dans l'onglet affiché
        s'il est vide et intact)."""
        from ..options import value
        doc = Document()
        w, h = value(self.settings, 'plaque/largeur'), value(self.settings, 'plaque/hauteur')
        doc.plate = Plate(w, h)
        doc.plate.thickness = value(self.settings, 'plaque/epaisseur')
        doc.plate.corner_radius = max(0.0, min(value(self.settings, 'plaque/rayon'), w / 2, h / 2))
        if value(self.settings, 'plaque/origine') == 'centre':        # le zéro du dessin au centre de la plaque
            doc.plate.x, doc.plate.y = -w / 2, -h / 2
        self._open_in_tab(doc, None)
        from ...core import memory
        memory.settle(0)                                 # libère un gros dessin gelé
        self._cam_document_changed()

    # --- onglets de documents ---------------------------------------------------------------
    def _store_current(self) -> None:
        """L'état de l'onglet affiché (fenêtre, plan de travail, parcours)
        passe dans son DocTab."""
        if not 0 <= self.doc_index < len(self.docs):
            return
        t = self.docs[self.doc_index]
        t.doc, t.path, t.modified = self.canvas.doc, self.path, self.modified
        t.undo, t.redo = self._undo, self._redo
        t.view = (self.canvas.scale, self.canvas.ox, self.canvas.oy)
        t.view_state = self._view_state()
        cp = getattr(self, 'cam_panel', None)
        t.toolpaths = list(cp.toolpaths) if cp is not None else []

    def _load_tab(self, i: int, *, keep_view: bool = True, quiet: bool = False) -> None:
        """L'onglet `i` devient l'onglet affiché. `quiet` : le passage de l'assistant dans son onglet, le temps d'un
        outil (`agent_visit`) — ni la discussion, ni l'alarme FAO, ni la vue 3D, ni l'affichage (calque seul, 2D / 3D)
        de l'onglet de l'utilisateur ne bougent."""
        t = self.docs[i]
        self.doc_index = i
        self.path, self.modified = t.path, t.modified
        self._undo, self._redo = t.undo, t.redo
        self._format_brush = None
        self._align_ref = None                           # la référence d'alignement de l'autre dessin
        self.canvas.set_document(t.doc)
        guard = getattr(self, 'fao_guard', None)
        if guard is not None and not quiet:              # un autre dessin : rien à comparer, plus rien ne clignote
            guard.forget()
            guard.drop_history()
            self.canvas.flash([])
        dock = getattr(self, 'dock_assistant', None)
        ai = dock.widget() if dock is not None else None
        if hasattr(ai, 'tab_changed') and not quiet:     # un assistant par onglet (demande du 18/11 soir)
            ai.tab_changed(t)
        if keep_view and t.view is not None:
            self.canvas.scale, self.canvas.ox, self.canvas.oy = t.view
            self.canvas.viewChanged.emit()
            self.canvas.update()
        st = t.view_state if keep_view and not quiet else None
        if not quiet:
            self.canvas.set_solo(st.get('solo') if st else None)
            # le pas des flèches saisi (Ctrl+flèche) : celui de cet onglet ; un onglet neuf, celui des options
            # (demande du 18/11 soir : « pas déplacement flèche propre à chaque onglet »)
            step = st.get('arrow_step') if st else None
            self.canvas.arrow_step = float(step) if isinstance(step, (int, float)) and step > 0 else None
        if st:
            self._apply_view_state(st)
        if self.panel3d is not None and not quiet and not (st and st.get('cam3d')):
            self.panel3d.apply_state(None)               # onglet neuf : les éléments de la vue 3D d'office
        self.layers_panel.refresh()
        self.cam_panel.toolpaths = list(t.toolpaths)     # ses parcours avant la liste : ceux des opérations de plugin
        self.cam_panel.refresh()                         # s'y placent (pas dans ceux de l'autre dessin)
        self.cam_panel.ops.clearSelection()              # un autre dessin : les lignes choisies de l'autre ne comptent plus
        if not quiet:
            self._history_changed(hide=True)             # … et la liste des modifications montrée était celle de l'autre
        self.cam_panel.display(self.cam_panel.toolpaths)
        if self.panel3d is not None and not quiet:
            self.panel3d.stale = True
            if self.view_mode() == '3d':
                self._refresh3d.start()
        self._layer_status()
        self._refresh_layer_tabs()
        self._on_selection()
        self._title()
        self.image_gap_tab()

    VIEW_FLAGS = {'show_direction': 'direction', 'show_fill': 'fill', 'tool_colors': 'tool_colors',
                  'engrave_preview': 'engrave_preview',
                  'show_grid': 'grid', 'show_starts': 'show_starts', 'show_nodes': 'show_nodes',
                  'show_order_numbers': 'direction_numbers', 'image_compare': 'image_compare'}

    VIEW_3D = ('yaw', 'pitch', 'zoom', 'ortho', 'display', 'clip')

    def _view_state(self) -> dict:
        """Vue de l'onglet affiché, hors échelle et origine (DocTab.view) :
        zooms précédents, calque seul, 2D / 3D, caméra 3D, affichages."""
        c = self.canvas
        st = {'views': list(c._views), 'solo': c.solo_layer, 'mode': self.view_mode(),
              'flags': {k: bool(getattr(c, k)) for k in self.VIEW_FLAGS}, 'arrow_step': c.arrow_step}
        v = getattr(self.panel3d, 'view', None) if self.panel3d is not None else None
        if v is not None:
            st['cam3d'] = {k: getattr(v, k) for k in self.VIEW_3D}
            st['cam3d']['pan'] = (v.pan.x(), v.pan.y(), v.pan.z())
            st['cam3d']['elements'] = self.panel3d.elements_state()      # éléments montrés ou masqués (07/12)
        return st

    def _apply_view_state(self, st: dict) -> None:
        """Remet la vue d'un onglet (voir _view_state) ; les réglages
        enregistrés ne changent pas (les autres onglets n'en sont pas touchés)."""
        c = self.canvas
        c._views = list(st.get('views', []))
        changed = False
        for k, on in st.get('flags', {}).items():
            if k in self.VIEW_FLAGS and bool(getattr(c, k)) != on:
                setattr(c, k, on)
                changed = True
            if k in self.VIEW_FLAGS:
                self._check_quietly(self.VIEW_FLAGS[k], on)
        if changed:
            c.invalidate()
        cam = st.get('cam3d')
        if cam and self.panel3d is not None:
            from PySide6.QtGui import QVector3D
            v = self.panel3d.view
            for k in self.VIEW_3D:
                if k in cam:
                    setattr(v, k, cam[k])
            v.pan = QVector3D(*cam.get('pan', (0, 0, 0)))
            self.panel3d.apply_state(cam.get('elements'))     # ses éléments (None : d'office), la barre comme la vue
            v.update()
        mode = st.get('mode', '2d')
        if mode != self.view_mode():
            self.set_view_mode(mode)

    def _sync_tabs(self) -> None:
        """Libellés des onglets à jour (titre, modifié, infobulle)."""
        bar = getattr(self, 'doc_bar', None)
        if bar is None or not self.docs:
            return
        if 0 <= self.doc_index < len(self.docs):
            t = self.docs[self.doc_index]
            t.doc, t.path, t.modified = self.canvas.doc, self.path, self.modified
        held = self.agent_tab()
        for t in self.docs:                              # 🔒 : l'onglet tenu par l'assistant
            t.agent_lock = t is held
        bar.sync(self.docs, self.doc_index)
        self._agent_lock_view()
        self._bats_follow()

    def _store_work(self) -> None:
        """Le travail de l'onglet de travail (dessin, chemin, modifié, annulation, parcours) dans son DocTab, sans la
        vue ni l'affichage : l'assistant passé dans son onglet n'y écrit pas ceux de l'utilisateur."""
        if not 0 <= self.doc_index < len(self.docs):
            return
        t = self.docs[self.doc_index]
        t.doc, t.path, t.modified = self.canvas.doc, self.path, self.modified
        t.undo, t.redo = self._undo, self._redo
        cp = getattr(self, 'cam_panel', None)
        t.toolpaths = list(cp.toolpaths) if cp is not None else []

    def _open_in_tab(self, doc, path: str | None, *, modified: bool = False, at: int | None = None,
                     uid: str | None = None) -> int:
        """`doc` dans l'onglet `at`, sinon dans un nouvel onglet — ou dans
        l'onglet affiché s'il est vide et intact ; rend l'indice de l'onglet."""
        from ..doctabs import DocTab
        self.finish_typing()
        self._store_current()
        tab = DocTab(doc, path, modified)
        if uid:                                          # rouvert des onglets gardés : sous le même identifiant
            tab.uid = uid
        if at is not None and 0 <= at < len(self.docs) and self.docs[at] is not self.agent_tab() \
                and self.docs[at].bat is None:           # (ni le dessin dont le BAT est ouvert)
            i = at
            tab.title, tab.pinned = self.docs[i].title, self.docs[i].pinned     # relu : son nom, son épingle restent
            self.docs[i] = tab
        elif 0 <= self.doc_index < len(self.docs) and self.docs[self.doc_index].pristine() \
                and self.docs[self.doc_index].bat is None \
                and self.docs[self.doc_index] is not self.agent_tab() \
                and self.docs[self.doc_index] is not getattr(self, '_import_home', None):      # (l'onglet tenu n'est
            # pas remplacé, ni celui où un import va se poser, 19/12)
            i = self.doc_index
            self.docs[i] = tab
        else:
            self.docs.append(tab)
            i = len(self.docs) - 1
        self._load_tab(i, keep_view=False)
        self._sync_tabs()
        self._stamp_file(path)                           # état du fichier tel qu'il vient d'être lu
        return i

    def tab_of(self, path: str) -> int:
        """Indice de l'onglet du fichier `path`, -1 s'il n'est pas ouvert."""
        from ..doctabs import same_file
        self._store_current()
        return next((i for i, t in enumerate(self.docs)
                     if same_file(t.path, path) or same_file(getattr(t.doc, 'source_path', None), path)), -1)

    def switch_tab(self, i: int) -> None:
        if not 0 <= i < len(self.docs):
            return
        if i != self.doc_index:
            self.finish_typing()                         # le texte qui s'écrit est fini dans son dessin
            self._store_current()
            self._load_tab(i)
        self._sync_tabs()

    def step_tab(self, d: int) -> None:
        """Onglet de dessin suivant (1) ou précédent (-1), en boucle."""
        if len(self.docs) > 1:
            self.switch_tab((self.doc_index + d) % len(self.docs))

    def _tab_moved(self, src: int, dst: int) -> None:
        """Onglet déplacé à la souris : la liste suit la barre."""
        if not (0 <= src < len(self.docs) and 0 <= dst < len(self.docs)):
            return
        self._store_current()
        cur = self.docs[self.doc_index]
        self.docs.insert(dst, self.docs.pop(src))
        self.doc_index = self.docs.index(cur)
        if self._rank_pinned():                          # un épinglé ne passe pas après un autre, ni l'inverse : remis
            self._tabs_resync = True                     # à son rang (les titres suivent la liste)
        self._sync_tabs()

    def _tabs_released(self) -> None:
        """Souris relâchée sur la barre des onglets : après un déplacement refusé (épingle), la barre — qui ne
        change pas d'onglet courant tant qu'on en traîne un — est remise d'accord avec la liste."""
        if self.__dict__.pop('_tabs_resync', False):
            self._sync_tabs()

    def _rank_pinned(self) -> bool:
        """Les onglets épinglés à gauche des autres, chacun gardant son rang parmi les siens ; rend vrai si l'ordre
        a changé (l'onglet affiché reste le même)."""
        order = sorted(self.docs, key=lambda t: not t.pinned)            # tri stable
        if all(a is b for a, b in zip(order, self.docs)):
            return False
        cur = self.docs[self.doc_index] if 0 <= self.doc_index < len(self.docs) else None
        self.docs[:] = order
        if cur is not None:
            self.doc_index = next(k for k, t in enumerate(self.docs) if t is cur)
        return True

    def _dress_tab(self, title: str = '', pinned: bool = False) -> None:
        """L'onglet affiché, qui vient d'être rouvert, reprend son nom donné et son épingle."""
        t = self.docs[self.doc_index]
        t.title, t.pinned = str(title or ''), bool(pinned)
        if t.pinned:
            self._rank_pinned()
        self._title()

    @staticmethod
    def _file_stem(title: str) -> str:
        """Un nom d'onglet → un nom de fichier permis (Windows refuse \\ / : * ? " < > | et les caractères de
        commande)."""
        return ''.join('_' if c in '\\/:*?"<>|' or ord(c) < 32 else c for c in title).strip(' .')

    def _rename_later(self, i: int) -> None:
        """Double clic (gauche) sur l'onglet `i` : son nom est demandé une fois le clic traité par la barre. L'onglet
        lui-même est retenu, pas son indice : fermé ou déplacé entre-temps, rien d'autre n'est renommé."""
        if not 0 <= i < len(self.docs):
            return
        tab = self.docs[i]

        def ask():
            k = next((n for n, t in enumerate(self.docs) if t is tab), -1)
            if k >= 0:
                self.rename_tab(k)
        QTimer.singleShot(0, ask)

    def rename_tab(self, i: int | None = None, name: str | None = None) -> bool:
        """Donne un nom à l'onglet `i` (l'affiché par défaut), même à un dessin jamais enregistré (demande du
        24/11) : montré dans l'onglet et le titre de la fenêtre à la place de « Sans titre » ou du nom du fichier ;
        aucun fichier n'est écrit ni renommé. « Enregistrer sous » le propose comme nom de fichier, puis l'onglet
        prend le nom du fichier. Un nom vide rend le nom d'origine. `name` : le nom, donné d'avance (essais) ; sinon
        il est demandé. Rend False si renoncé."""
        i = self.doc_index if i is None else i
        if not 0 <= i < len(self.docs):
            return False
        self._store_current()
        tab = self.docs[i]
        if name is None:
            from PySide6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(self, tr('Renommer l’onglet'),
                                            tr('Nom de l’onglet (vide : le nom d’origine) :'), text=tab.name())
            if not ok:
                return False
        name = ' '.join(str(name).split())[:120]         # sur une ligne, sans blancs autour
        tab.title = '' if name == tab.file_name() else name
        self._title()
        self.statusBar().showMessage((tr('Onglet nommé « {0} » (aucun fichier n’est renommé)') if tab.title
                                      else tr('L’onglet reprend son nom d’origine : « {0} »')).format(tab.name()), 5000)
        return True

    def pin_tab(self, i: int | None = None, on: bool | None = None) -> bool:
        """Épingle l'onglet `i` (l'affiché par défaut) ou retire son épingle (`on` : l'état voulu, sinon l'inverse) :
        📌 devant son nom, rangé à gauche des autres — il y reste, même déplacé à la souris —, et pas fermé par
        mégarde (la croix, le clic du milieu et Ctrl+F4 disent qu'il faut d'abord retirer l'épingle). Rend l'état
        obtenu."""
        i = self.doc_index if i is None else i
        if not 0 <= i < len(self.docs):
            return False
        tab = self.docs[i]
        tab.pinned = (not tab.pinned) if on is None else bool(on)
        self._rank_pinned()
        self._sync_tabs()
        self.statusBar().showMessage((tr('Onglet épinglé : « {0} »') if tab.pinned
                                      else tr('Épingle retirée : « {0} »')).format(tab.name()), 4000)
        return tab.pinned

    def close_tab(self, i: int | None = None, *, answer: str | None = None) -> bool:
        """Ferme l'onglet `i` (l'affiché par défaut) ; un dessin modifié est
        proposé à l'enregistrement (`answer` : réponse d'avance, essais). Le
        dernier onglet fermé laisse un dessin vide. Rend False si renoncé."""
        i = self.doc_index if i is None else i
        if not 0 <= i < len(self.docs):
            return False
        if self.docs[i] is self.agent_tab():             # tenu par l'assistant : rendu à la fin de sa demande
            self._agent_refused()
            return False
        if self.docs[i].pinned:                          # épinglé : pas fermé par mégarde
            self.statusBar().showMessage(tr('Onglet épinglé : retirez d’abord son épingle (clic droit sur l’onglet, '
                                            '« Détacher l’épingle ») pour le fermer.'), 6000)
            return False
        if not self._bat_leave([self.docs[i]], answer):  # son BAT est commencé : demandé, jamais perdu en silence
            return False
        self.finish_typing()
        self._store_current()
        kept = None
        if answer is None and self._needs_keeping(self.docs[i]) and self._keeps_closed():
            kept = self._keep_closed(self.docs[i])       # sans question : gardé, à rouvrir (demande du 24/11)
        if self.docs[i].modified and kept is None:
            self.switch_tab(i)
            if self._ask_save(self.docs[i], answer) == 'cancel':
                return False
            self._store_current()
        if kept is not None:
            self.statusBar().showMessage(tr('« {0} » gardé, non enregistré : Rouvrir un onglet fermé (Ctrl+Maj+T) '
                                            'le rend tel quel').format(kept.name()), 8000)
        was_current = i == self.doc_index
        self._bat_drop(self.docs[i])
        self._remember_closed(self.docs[i], kept)
        self._give_back(self.docs[i].doc)
        del self.docs[i]
        if not self.docs:
            self.doc_index = -1
            self.new_document()
            return True
        if was_current:
            self._load_tab(min(i, len(self.docs) - 1))
        elif i < self.doc_index:
            self.doc_index -= 1
        self._sync_tabs()
        return True
