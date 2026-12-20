"""Fenêtre principale : le BAT ouvert dans son onglet (demande du 19/12 : « pouvoir travailler dans un autre onglet
pendant que le BAT est ouvert »).

La fenêtre du BAT n'est plus modale : elle appartient à l'onglet de son dessin (`DocTab.bat`, un par onglet). Un autre
onglet affiché, elle est masquée, saisie intacte, et « BAT · » le dit devant le nom du sien ; elle revient avec lui.
Tant qu'elle est ouverte, son dessin ne change pas (`bat_tab_locked`) : la sélection qu'elle montre est faite des objets
mêmes du dessin, qu'un simple Défaire remplace tous ; ce qui passerait quand même refait l'aperçu (`_bat_doc_changed`).

Qui demande un BAT n'attend plus sa réponse : `open_bat(suite)` ; `suite(info)` est appelée une fois le BAT validé, dans
son onglet, sur son dessin et sa sélection, même si l'utilisateur est ailleurs (`_in_tab`) ; elle dit
`bat_validated()` quand le BAT est écrit."""
from __future__ import annotations

import contextlib
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QShortcut
from PySide6.QtWidgets import (QApplication, QDialog, QDockWidget, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QWidget)
from shiboken6 import isValid

from ...i18n import tr


def bat_of(win, tab=None):
    """La fenêtre du BAT ouverte sur l'onglet `tab` (None : l'onglet affiché), ou None. `win` : MainWindow, ou None."""
    docs, i = getattr(win, 'docs', None) or [], getattr(win, 'doc_index', -1)
    if tab is None:
        tab = docs[i] if 0 <= i < len(docs) else None
    return getattr(tab, 'bat', None)


class DrawingLocked(RuntimeError):
    """Une modification du dessin dont le BAT est ouvert, refusée avant d'avoir commencé. Déjà dite à l'utilisateur :
    pas une erreur à mettre au journal."""
    vd_said = True


class BatBanner(QWidget):
    """Dans la barre d'état, tant qu'on regarde un dessin dont le BAT est ouvert : pourquoi il ne change pas."""

    def __init__(self, show, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 0)
        self.label = QLabel(tr('BAT ouvert : ce dessin ne change pas'))
        self.label.setToolTip(tr('Le BAT montre toujours le dessin tel qu’il est ; terminez-le ou annulez-le pour '
                                 'reprendre le dessin. Les autres onglets restent libres'))
        lay.addWidget(self.label)
        self.show_bat = QPushButton(tr('Revenir au BAT'))
        self.show_bat.clicked.connect(lambda _=False: show())
        lay.addWidget(self.show_bat)
        self.setVisible(False)


class BatMixin:
    """Méthodes de la fenêtre principale : le BAT de chaque onglet, sa suite, son dessin protégé, sa fermeture."""

    #: commandes permises sur un dessin dont le BAT est ouvert, en plus de `AGENT_FREE` : rien qui change le dessin
    BAT_FREE = frozenset(('save', 'saveas', 'proof', 'copy'))

    #: fenêtres non modales laissées telles quelles devant un dessin protégé : elles ne touchent à aucun dessin
    BAT_WINDOWS_FREE = frozenset(('DocWindow', 'SnapWindow', 'ConvertWindow', 'BatchDialog', 'AgentDialog'))
    _bat_off = ()                                        # ce que `_bat_windows` a grisé

    #: la fermeture de VectorDrive a déjà demandé que faire des BAT ouverts
    _bats_settled = False

    #: la fenêtre du BAT validé dont la suite est en cours (`bat_validated`)
    _bat_following = None

    # --- ouvrir, terminer -------------------------------------------------------------------------------------------
    def _bat_waits(self) -> bool:
        """Un outil de l'assistant est en cours : la fenêtre du BAT est alors attendue, comme avant, et donc refermée
        sans réponse et dite à l'assistant (`agent.windows`), jamais laissée sur son dessin."""
        server = sys.modules.get('vectordrive.agent.server')
        return bool(getattr(self, '_agent_visit', 0) or getattr(getattr(server, 'UiBridge', None), 'live', 0))

    def open_bat(self, then, *, cancelled=None, dropped=None, keeps: str = '', wait: bool = False):
        """Ouvre le BAT du dessin affiché, dans son onglet, sans rien attendre. `then(info)` : la suite, une fois le
        BAT validé ; `cancelled()` : annulé ; `dropped()` : parti avec son onglet. Les deux premiers sont appelés dans
        l'onglet du BAT (`_in_tab`). `keeps` : ce qui serait perdu avec lui en plus de sa saisie (le mail commencé).
        Déjà ouvert : il revient devant, et la demande est annulée. `wait` : fenêtre attendue, comme avant.
        Rend la fenêtre (None : attendue)."""
        tab = self.docs[self.doc_index] if 0 <= self.doc_index < len(self.docs) else None
        if bat_of(self, tab) is not None:
            self.show_bat()
            self.statusBar().showMessage(tr('Le BAT de ce dessin est déjà ouvert : terminez-le ou annulez-le d’abord.'),
                                         6000)
            if cancelled is not None:
                cancelled()
            return tab.bat
        if wait or tab is None or self._bat_waits():
            info = self._proof_info()
            if info is not None:
                then(info)
            elif cancelled is not None:
                cancelled()
            return None
        self.finish_typing()                             # le texte qui s'écrit est dans le dessin que le BAT montre
        self._commit_field()                             # … la cote ou le nom tapé aussi
        dlg = self._bat_window()
        dlg.own_tab(self._bat_tabs_menu, keeps, dropped)
        for key in ('doc_next', 'doc_prev', 'new', 'open'):     # ces raccourcis marchent aussi depuis le BAT
            act = self.A.get(key)
            for seq in act.shortcuts() if isinstance(act, QAction) else ():
                QShortcut(seq, dlg).activated.connect(act.trigger)
        dlg.finished.connect(lambda _r=0: self._bat_closed(tab, dlg, then, cancelled))
        tab.bat = dlg
        self._sync_tabs()                                # montrée, l'onglet marqué, son dessin protégé
        self.show_bat()                                  # devant, même si un logiciel encastré était affiché
        return dlg

    def _commit_field(self) -> None:
        """Le champ où l'on tape est validé, comme en cliquant ailleurs : un bouton du ruban ne prend pas le focus,
        et la fenêtre du BAT le prendrait trop tard, son dessin déjà protégé."""
        f = QApplication.focusWidget()
        if f is not None and f is not self.canvas:
            f.clearFocus()
            self.canvas.setFocus()

    def _bat_closed(self, tab, dlg, then, cancelled) -> None:
        """Le BAT est validé ou annulé : sa suite, dans son onglet."""
        from .. import progress
        if tab.bat is not dlg:
            return
        if getattr(self, '_agent_visit', 0) or progress.busy():     # au milieu d'un outil ou d'un calcul : juste après
            QTimer.singleShot(50, self, lambda: self._bat_closed(tab, dlg, then, cancelled))
            return
        tab.bat = None
        self._sync_tabs()                                # le dessin rendu
        try:
            if not any(t is tab for t in self.docs):
                return
            with self._in_tab(tab, dlg.items), dlg.quote_held(windows=True):     # son devis, jamais celui du poste
                if dlg.result() == QDialog.DialogCode.Accepted:
                    dlg.come_back()
                    before, self._bat_following = self._bat_following, dlg
                    try:
                        then(self._bat_taken(dlg))
                    finally:
                        self._bat_following = before
                elif cancelled is not None:
                    cancelled()
        finally:
            self._bat_forgets(dlg)
            dlg.let_go()
            dlg.deleteLater()
            self._sync_tabs()

    def bat_validated(self) -> None:
        """À appeler par la suite d'un BAT une fois qu'il est vraiment écrit ou imprimé : si F10 › BAT le veut, les
        tarifs changés depuis sa fenêtre sont gardés pour les prochains devis, par le chemin du bouton (20/12). Rien
        hors de la suite d'un BAT, ni pour un enregistrement abandonné. Dit à la fin (`_bat_forgets`)."""
        from ..quote_keep import kept_alone, kept_note, reminder
        dlg = self._bat_following
        if dlg is None or dlg.quote is None or dlg.quote_refused or not kept_alone(self.settings):
            return
        kept, why = dlg.quote.keep_all()
        dlg.quote_said = ' · '.join(t for t in (kept_note(kept) or why, reminder(dlg.quote.changes())) if t)

    def bat_refused(self) -> None:
        """Le BAT dont c'est la suite s'écrit sans sa page du devis, refusée (boîte noire, prix à relire…) : ses tarifs
        ne sont pas gardés tout seuls."""
        if self._bat_following is not None:
            self._bat_following.quote_refused = True

    def _bat_forgets(self, dlg) -> None:
        """Un BAT se ferme avec des tarifs changés que le poste n'a pas : une ligne dans la barre d'état le rappelle, ou
        dit ce que sa validation a gardé. Avant « BAT écrit : chemin », qui la ferait couper ; après tout autre
        message : une alerte ou une erreur reste la première lue (20/12)."""
        from ..quote_keep import reminder
        text = dlg.quote_said or (reminder(dlg.quote.changes()) if dlg.quote is not None else '')
        if text:
            bar = self.statusBar()
            now = bar.currentMessage()
            plain = now.startswith(tr('BAT écrit : {0}').split('{0}')[0])
            bar.showMessage(' · '.join(t for t in ((text, now) if plain else (now, text)) if t), 15000)

    @contextlib.contextmanager
    def _in_tab(self, tab, items=None):
        """Le temps de la suite d'un BAT, `tab` est l'onglet de travail, `items` sélectionnés. Affiché : rien à faire ;
        sinon un passage discret (`agent_visit`), et l'utilisateur retrouve l'onglet où il était, tel quel."""
        def pick():
            if items is not None and [id(x) for x in items] != [id(x) for x in self.canvas.selection]:
                self.canvas.select(list(items))
        if 0 <= self.doc_index < len(self.docs) and self.docs[self.doc_index] is tab:
            pick()
            yield
            return
        had, kept = '_agent_sel' in self.__dict__, self.__dict__.get('_agent_sel')    # la sélection de l'assistant
        try:
            with self.agent_visit(tab):
                pick()
                yield
        finally:
            if had:
                self._agent_sel = kept
            else:
                self.__dict__.pop('_agent_sel', None)

    # --- montrer, masquer -------------------------------------------------------------------------------------------
    def _bats_follow(self) -> None:
        """Le BAT de l'onglet affiché montré, ceux des autres masqués (tous, devant un logiciel encastré)."""
        if getattr(self, '_agent_visit', 0):             # l'assistant de passage : rien ne bouge à l'écran
            return
        here = self.docs[self.doc_index] if 0 <= self.doc_index < len(self.docs) else None
        spaces = getattr(self, 'workspaces', None)
        if spaces is not None and spaces.currentIndex() > 0:
            here = None
        for t in self.docs:
            if t is not here and t.bat is not None:
                t.bat.step_aside()
        bat = bat_of(self, here) if here is not None else None
        if bat is not None and bat.step_in():            # revenu : la sélection qu'il montre, à l'écran aussi
            if [id(x) for x in bat.items] != [id(x) for x in self.canvas.selection]:
                self.canvas.select(list(bat.items))

    def show_bat(self, tab=None) -> None:
        """Revient au BAT ouvert sur `tab` (None : l'onglet affiché) : son onglet, puis sa fenêtre devant."""
        if tab is not None:
            i = next((k for k, t in enumerate(self.docs) if t is tab), -1)
            if i < 0:
                return
            self.switch_tab(i)
        spaces = getattr(self, 'workspaces', None)
        if spaces is not None:
            spaces.setCurrentIndex(0)
        self._bats_follow()
        bat = bat_of(self)
        if bat is not None:
            bat.raise_()
            bat.activateWindow()

    def _bat_tabs_menu(self, m) -> None:
        """Le menu « Autres onglets » de la fenêtre du BAT : les dessins ouverts, un nouveau, en ouvrir un."""
        m.clear()
        for i, t in enumerate(self.docs):
            if i != self.doc_index:
                m.addAction(t.label().replace('&', '&&'), lambda _=False, tab=t: self._bat_go(tab))
        m.addSeparator()
        for key in ('new', 'open'):
            act = self.A[key]
            m.addAction(act.icon(), act.text(), act.trigger)

    def _bat_go(self, tab) -> None:
        i = next((k for k, t in enumerate(self.docs) if t is tab), -1)
        if i >= 0:
            self.switch_tab(i)
            self.activateWindow()

    # --- le dessin protégé --------------------------------------------------------------------------------------------
    def bat_tab_locked(self) -> bool:
        """On regarde un dessin dont le BAT est ouvert : il n'est pas à modifier."""
        return not getattr(self, '_agent_visit', 0) and bat_of(self) is not None

    def bat_guard(self) -> None:
        """Avant tout changement du dessin (`push_undo`), d'où qu'il vienne : refusé (`DrawingLocked`) si son BAT est
        ouvert. Les commandes le sont déjà, ceci vaut pour les fenêtres et les panneaux."""
        if self.bat_tab_locked():
            self._tab_refused()
            QTimer.singleShot(0, self, self.dims.refresh)     # la cote tapée n'est pas celle du dessin
            raise DrawingLocked(tr('Le BAT de ce dessin est ouvert'))

    def _bat_windows(self, locked: bool) -> None:
        """Les fenêtres restées ouvertes à côté du dessin (vérification, réglages FAO, images, caractères,
        bibliothèque…) grisées devant un dessin protégé : leur contenu, pas elles (elles se ferment) ; puis rendues."""
        if not locked:
            for w in self._bat_off:
                if isValid(w):
                    w.setEnabled(True)
            self._bat_off = ()
            return
        ai = getattr(getattr(self, 'dock_assistant', None), 'widget', lambda: None)()
        found = []
        for w in QApplication.topLevelWidgets():
            p = w
            while p is not None and p is not self:
                p = p.parentWidget()
            if p is None or w is self or w.isModal() or hasattr(w, 'own_tab') or isinstance(w, QDockWidget) \
                    or w.windowType() not in (Qt.WindowType.Window, Qt.WindowType.Dialog, Qt.WindowType.Tool) \
                    or type(w).__name__ in self.BAT_WINDOWS_FREE or (ai is not None and w.isAncestorOf(ai)):
                continue
            found += [c for c in w.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                      if not c.isWindow() and c.isEnabledTo(w)]
        for c in found:
            c.setEnabled(False)
        self._bat_off = (*self._bat_off, *found)

    def bat_modified(self, dlg) -> None:
        """La fenêtre `dlg` a changé son dessin (numéro, date du devis) : son onglet à enregistrer, affiché ou non."""
        for i, t in enumerate(self.docs):
            if t.bat is dlg:
                t.modified = True
                if i == self.doc_index:
                    self.modified = True
        self._sync_tabs()

    def tab_locked(self) -> bool:
        """Le dessin affiché n'est pas à modifier : tenu par l'assistant, ou son BAT est ouvert."""
        return self.agent_tab_locked() or self.bat_tab_locked()

    def _tab_refused(self) -> None:
        """Dit pourquoi le dessin affiché ne change pas."""
        if self.agent_tab_locked():
            self._agent_refused()
            return
        self.statusBar().showMessage(tr('Le BAT de ce dessin est ouvert : terminez-le ou annulez-le pour modifier le '
                                        'dessin ; les autres onglets restent libres.'), 6000)

    def _lock_refuses(self, act) -> bool:
        """La commande `act` n'est pas pour le dessin affiché, en ce moment."""
        if self.agent_tab_locked():
            return not self._lock_free(act)
        return self.bat_tab_locked() and not (self._lock_free(act) or str(act.property('vd_key') or '')
                                              in self.BAT_FREE)

    def _bat_doc_changed(self) -> None:
        """Filet : le dessin d'un BAT ouvert a changé malgré tout (une fenêtre d'un plugin…). L'aperçu est refait sur le
        dessin de maintenant, sa sélection retrouvée par l'identifiant des objets (Défaire les remplace) ; un objet
        disparu : le BAT ne s'écrit plus."""
        bat = bat_of(self)
        if bat is not None:
            bat.drawing_changed(list(self.canvas.doc.iter_items()))

    # --- fermer un onglet, fermer VectorDrive -------------------------------------------------------------------------
    def _bat_leave(self, tabs, answer: str | None = None) -> bool:
        """Avant de fermer `tabs` : un BAT où quelque chose a été saisi n'est jamais perdu en silence. Faux : on reste,
        ce BAT devant. `answer` : la réponse donnée d'avance à `close_tab` (essais)."""
        if self._bats_settled or getattr(self, '_update_settled', False):
            return True
        busy = [t for t in tabs if t.bat is not None and t.bat.unsaved()]
        if not busy:
            return True
        if answer is not None:
            return answer != 'cancel'
        what = '\n'.join(f'• {t.name()}' + (f' ({t.bat.keeps})' if t.bat.keeps else '') for t in busy)
        if self._ask_bat(tr('Un BAT commencé est ouvert, il n’est pas encore écrit :') + '\n\n' + what):
            return True
        self.show_bat(busy[0])
        return False

    def _ask_bat(self, text: str) -> bool:
        """Vrai : fermer quand même, sans ce BAT."""
        box = QMessageBox(QMessageBox.Icon.Question, tr('BAT (bon à tirer)'), text, parent=self)
        back = box.addButton(tr('Revenir au BAT'), QMessageBox.ButtonRole.RejectRole)
        go = box.addButton(tr('Fermer sans le BAT'), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(back)
        box.setEscapeButton(back)
        box.setWindowModality(Qt.WindowModality.ApplicationModal)
        box.exec()
        return box.clickedButton() is go

    def quote_page_layout(self, exec_dialog: bool = True):
        """La mise en page du devis et la boîte noire de la direction, hors d'un BAT : réglages du poste, sur un
        exemple. (Depuis un BAT ouvert, un tarif n'y vaut que pour lui, et la direction est refusée.)"""
        from ..quote_page_dialog import open_quote_page
        return open_quote_page(self, None, self.settings, exec_dialog=exec_dialog)

    def _bat_drop(self, tab) -> None:
        """L'onglet se ferme : son BAT part avec lui, sans suite."""
        dlg, tab.bat = tab.bat, None
        if dlg is None:
            return
        dlg.blockSignals(True)
        dlg.hide()
        if not getattr(self, '_closing', False):
            self._bat_forgets(dlg)
        dlg.let_go()
        if dlg.dropped is not None:
            dlg.dropped()
        dlg.deleteLater()
