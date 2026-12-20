"""Le choix « Page 2 » du BAT (demande du 16/12 : « cochable pour être la page 2 du BAT ») : aucune, le devis détaillé, ou
la page d'un plugin (`Api.add_quote_page` avec un nom). Sans plugin qui en donne une, la case « Joindre le devis en
page 2 » reste seule, comme avant.

La case garde son rôle (`ProofInfo.quote_page`, modèles de mise en page du BAT compris) : elle est cachée, et la liste et
elle se suivent. Le choix est retenu aussitôt sur le poste : la fenêtre du plugin, qui peut le changer elle aussi,
et celle du BAT disent toujours la même chose."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox

from ..i18n import tr
from ..io import proof, quote_page as QP
from .batdialog import held_quote

#: le réglage de « Joindre le devis en page 2 » (celui que `MainWindow._proof_info` relit)
JOINED = 'bat/quote_page'


def joined(settings) -> bool:
    return settings is not None and settings.value(JOINED) in (True, 'true')


class Page2Choice:
    """La liste « Page 2 » de la fenêtre du BAT `dlg`, dans son formulaire `form` (`combo` : None sans plugin)."""

    def __init__(self, dlg, form):
        self.dlg, self.pages, self.combo, self._busy = dlg, QP.page_choices(), None, False
        self.check = dlg.checks['quote_page']
        if not self.pages:
            return
        self.combo = QComboBox()
        self.combo.addItem(tr('Aucune'), None)
        self.combo.addItem(tr('Devis détaillé'), -1)
        for i, p in enumerate(self.pages):
            self.combo.addItem(tr(p['name']), i)
        self.combo.setToolTip(tr('La page écrite après la page technique du BAT ; gardé sur ce poste'))
        self.combo.activated.connect(lambda _i: self.picked())
        form.insertRow(form.getWidgetPosition(self.check)[0], tr('Page 2'), self.combo)
        form.setRowVisible(self.check, False)
        self.check.toggled.connect(lambda _on: self.sync())
        dlg.content.currentIndexChanged.connect(lambda _i: dlg.check_quote())        # d'autres gravures
        self.sync()

    @property
    def settings(self):
        s, hold = getattr(self.dlg.parent(), 'settings', None), self.dlg.quote
        return hold.view(s) if hold is not None and s is not None else s     # 19/12 : le choix de ce BAT

    def _chosen(self) -> int:
        """Le rang de la page de plugin choisie ; -1 : le devis détaillé."""
        for i, p in enumerate(self.pages):
            try:
                if p['chosen']():
                    return i
            except Exception:                            # noqa: BLE001 — plugin en défaut : pas choisie
                pass
        return -1

    @held_quote
    def current(self):
        """La page de plugin qui sera imprimée, ou None (aucune, ou le devis détaillé)."""
        i = self._chosen() if self.combo is not None and self.check.isChecked() else -1
        return self.pages[i] if i >= 0 else None

    @held_quote
    def sync(self) -> None:
        """La liste et le bouton de mise en page suivent la case et le plugin."""
        if self.combo is None or self._busy:
            return
        want = self._chosen() if self.check.isChecked() else None
        self.combo.setCurrentIndex(next(i for i in range(self.combo.count()) if self.combo.itemData(i) == want))
        page = self.current()
        self.dlg.quote_btn.setText(tr('Mise en page : {0}…').format(tr(page['name'])) if page else
                                   tr('Mise en page du devis…'))

    @held_quote
    def picked(self) -> None:
        """Un choix dans la liste : dit aux plugins, retenu, la case et le message dessous à jour."""
        want, self._busy = self.combo.currentData(), True
        try:
            for i, p in enumerate(self.pages):
                try:
                    p['choose'](i == want)
                except Exception:                        # noqa: BLE001 — plugin en défaut : les autres choix tiennent
                    pass
            self.check.setChecked(want is not None)
            if self.settings is not None:
                self.settings.setValue(JOINED, want is not None)
        finally:
            self._busy = False
        self.sync()
        self.dlg.check_quote()

    @held_quote
    def reload(self) -> None:
        """Après la fenêtre du plugin, qui a pu changer le choix."""
        if self.combo is not None and self.settings is not None and self.settings.contains(JOINED):
            self.check.setChecked(joined(self.settings))
        self.sync()

    def _engravings(self) -> list:
        info = self.dlg.result_info()
        return [it for it in proof.engravings(self.dlg.doc, info, self.dlg.items) if it.bbox()]

    @held_quote
    def note(self) -> bool:
        """Ce que la page choisie dit avant l'écriture, sous la liste (`quote_note`). Rend vrai si elle ne pourra pas
        être écrite."""
        page = self.current()
        if page is None:
            return False
        refus, rows = '', []
        if page['note'] is not None and hasattr(self.dlg, 'as_image'):      # (la fenêtre se construit : au prochain)
            try:
                got = page['note'](self.dlg.parent(), self.dlg.doc, self._engravings()) or {}
                refus, rows = str(got.get('refus') or ''), [str(s) for s in got.get('rappels') or []]
            except Exception as ex:                      # noqa: BLE001 — dit, le BAT se fait quand même
                refus = str(ex)
        first = (tr('Le BAT sera écrit sans cette page : {0}').format(refus) if refus else
                 tr('« {0} » sera la page 2 du PDF si elle peut encore être établie à l’écriture ; sinon, le BAT part '
                    'sans elle et la raison est dite.').format(tr(page['name'])))
        self.dlg.quote_note.setText('\n'.join([first] + ['• ' + s for s in rows]))
        return bool(refus)

    def open_layout(self, exec_dialog: bool = True):
        """La fenêtre de la page de plugin qui sera imprimée ; None : c'est celle du devis qu'il faut ouvrir."""
        page = self.current()
        if page is None or page['layout'] is None:
            return None
        got = page['layout'](self.dlg.parent(), self.dlg, self._engravings(), exec_dialog)
        self.reload()
        self.dlg._quote_done = False                     # les réglages du devis ont pu changer : à recalculer
        self.dlg.check_quote()
        return got or True
