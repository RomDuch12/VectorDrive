"""Liste « Éléments » du plan de travail en 3D, dans un panneau de colonne depuis le 20/12 (demande du 07/12 : « Mode 3d
améliorer fonctions : bouton icones et affichage dynamique des affiché/masqué ») : une case par élément de la vue
(pièce, plaque, trajectoires, rapides, outil, grille, trièdre, cotes), par parcours, par corps de la pièce 3D et par
calque du dessin. Cochée ou décochée, la vue change tout de suite : seul l'objet touché paraît ou
disparaît, rien n'est recalculé (voir `View3D.visible_draws`).
Clic droit : tout montrer, tout masquer, seulement celui-ci.

Règle 2D ↔ 3D (celle du cœur) : la case d'un parcours est son œil (panneau FAO, calque Trajectoires) ; la case
« Trajectoires » est le calque Trajectoires du dessin (2D et 3D) ; celle d'un calque est sa visibilité dans le dessin
(un relief tiré du dessin est alors refait : c'est une carte de hauteurs, pas un objet par calque) ; les autres
éléments n'existent qu'en 3D. Les cases suivent ce qui change ailleurs (panneau Calques, panneau FAO, barre de la
vue)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from ..i18n import tr
from .icons import icon

#: rôle de donnée d'une ligne : (sorte, clé) — sorte : 'elem', 'path', 'body', 'layer' ; 'group' pour un titre
ROLE = Qt.ItemDataRole.UserRole


class Elements3D(QWidget):
    """Les cases à cocher de ce que montre la vue 3D (`Panel3D.elements`)."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.win = panel.win
        self._loading = False
        self._in_change = False                          # case cochée : la liste refaite après le signal
        self._refill = QTimer(self)
        self._refill.setSingleShot(True)
        self._refill.setInterval(0)
        self._refill.timeout.connect(self.fill)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 4, 2)
        lay.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(0)
        self.title = QLabel(tr('Éléments'))
        self.title.setToolTip(tr('Ce que montre la vue 3D : une case par élément, parcours, corps et calque — la vue '
                                 'suit tout de suite, sans recalcul ; clic droit : tout montrer, tout masquer, '
                                 'seulement celui-ci'))
        top.addWidget(self.title)
        top.addStretch(1)
        self.buttons = {}
        for key, name, tip, slot in (('montrer', 'show_all', tr('Tout montrer'), lambda: self.show_all(True)),
                                     ('masquer', 'hide', tr('Tout masquer'), lambda: self.show_all(False))):
            b = QToolButton()
            b.setIcon(icon(name))
            b.setProperty('vd_icon', name)
            b.setAutoRaise(True)
            b.setToolTip(tip + '\n' + tr('Éléments, parcours et corps de la vue 3D (les calques du dessin : clic '
                                         'droit sur leur groupe)'))
            b.clicked.connect(lambda _=False, f=slot: f())
            top.addWidget(b)
            self.buttons[key] = b
        lay.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(lambda pos: self.menu(pos))
        self.tree.itemChanged.connect(self._changed)
        lay.addWidget(self.tree, 1)
        self.setMinimumWidth(170)

    # --- contenu ------------------------------------------------------------------------
    def rows(self) -> list:
        """[(groupe, [(sorte, clé, libellé, montré)])] : ce que la liste montre, d'après la vue et le dessin."""
        p = self.panel
        view = p.view
        out = [(tr('Vue 3D'), [('elem', k, label, view.shown(k)) for k, label in p.element_labels().items()])]
        paths = [('path', i, name, on) for i, name, on in p.path_rows()]
        if paths:
            out.append((tr('Parcours'), paths))
        model = view.model
        if model is not None and model.body_count() > 1:
            out.append((tr('Corps'), [('body', b, model.body_name(b), b not in view.hidden_bodies)
                                      for b in range(model.body_count())]))
        c = getattr(self.win, 'canvas', None)
        doc = getattr(c, 'doc', None)
        if doc is not None and doc.layers:
            out.append((tr('Calques du dessin'), [('layer', L.id, L.name, bool(L.visible)) for L in doc.layers]))
        return out

    def sync(self) -> None:
        """La liste remise d'après la vue et le dessin ; pendant le signal d'une de ses cases : au tour suivant."""
        if self._in_change:
            self._refill.start()
        else:
            self.fill()

    def fill(self) -> None:
        self._loading = True
        try:
            folded = {self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())
                      if not self.tree.topLevelItem(i).isExpanded()}
            self.tree.clear()
            for title, rows in self.rows():
                g = QTreeWidgetItem([title])
                g.setData(0, ROLE, ('group', title))
                g.setFlags(g.flags() & ~Qt.ItemFlag.ItemIsUserCheckable & ~Qt.ItemFlag.ItemIsSelectable)
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
                self.tree.addTopLevelItem(g)
                for kind, key, label, on in rows:
                    it = QTreeWidgetItem([str(label)])
                    it.setFlags((it.flags() | Qt.ItemFlag.ItemIsUserCheckable) & ~Qt.ItemFlag.ItemIsAutoTristate)
                    it.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                    it.setData(0, ROLE, (kind, key))
                    g.addChild(it)
                g.setExpanded(title not in folded)
        finally:
            self._loading = False

    def item(self, kind: str, key):
        """La ligne (sorte, clé), ou None."""
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            for k in range(g.childCount()):
                if g.child(k).data(0, ROLE) == (kind, key):
                    return g.child(k)
        return None

    # --- changements --------------------------------------------------------------------
    def _changed(self, item, _col) -> None:
        if self._loading:
            return
        data = item.data(0, ROLE)
        if not data or data[0] == 'group':
            return
        self._in_change = True
        try:
            self.apply({data: item.checkState(0) == Qt.CheckState.Checked})
        finally:
            self._in_change = False

    def apply(self, states: dict) -> None:
        """{(sorte, clé): montré} appliqués d'un coup : éléments et corps dans la vue seule, parcours par leur œil,
        calques dans le dessin (la vue 3D refaite une fois s'il en dépend)."""
        p = self.panel
        paths, layers = {}, {}
        for (kind, key), on in states.items():
            if kind == 'elem':
                p.set_element(key, on)
            elif kind == 'body':
                p.view.set_body_hidden(key, not on)
            elif kind == 'path':
                paths[key] = on
            elif kind == 'layer':
                layers[key] = on
        if paths:
            p.set_paths_shown(paths)
        if layers:
            doc = self.win.canvas.doc
            for L in doc.layers:
                if L.id in layers:
                    L.visible = bool(layers[L.id])           # comme la case du panneau Calques
            follow = getattr(self.win, '_layers_visibility_changed', None)
            if callable(follow):
                follow()                                 # dessin, panneau Calques, vue 3D (layers_changed)
            else:
                p.layers_changed()
        self.sync()

    def keys_of(self, kind: str | None = None) -> list:
        """Les (sorte, clé) de la liste, d'une sorte ou de toutes (hors calques du dessin)."""
        out = []
        for _title, rows in self.rows():
            for k, key, _label, _on in rows:
                if (kind is None and k != 'layer') or k == kind:
                    out.append((k, key))
        return out

    def show_all(self, on: bool, kind: str | None = None) -> None:
        """Tout montrer ou tout masquer : une sorte de lignes, ou toute la vue 3D (éléments, parcours, corps) ; tous
        les calques masqués : le calque actif reste visible, comme dans le panneau Calques."""
        if kind == 'layer':
            if hasattr(self.win, 'set_all_layers_visible'):
                self.win.set_all_layers_visible(on)
            self.sync()
            return
        self.apply({k: bool(on) for k in self.keys_of(kind)})

    def only(self, kind: str, key) -> None:
        """Seulement celui-ci : la ligne montrée, les autres de sa sorte masquées (un calque devient le calque
        actif)."""
        if kind == 'layer':
            doc = self.win.canvas.doc
            doc.active = key
        self.apply({k: k == (kind, key) for k in self.keys_of(kind)})

    def menu(self, pos=None, item=None, exec_menu: bool = True):
        """Menu du clic droit sur une ligne (sa sorte) ou ailleurs (toute la vue) : tout montrer, tout masquer,
        seulement celui-ci. Rend le menu (`exec_menu` faux : construit sans l'ouvrir)."""
        if item is None and pos is not None:
            item = self.tree.itemAt(pos)
        data = item.data(0, ROLE) if item is not None else None
        kind = None
        if data and data[0] == 'group':                  # un titre : les lignes de son groupe
            kids = [item.child(k).data(0, ROLE) for k in range(item.childCount())]
            kind = kids[0][0] if kids else None
            data = None
        elif data:
            kind = data[0]
        m = QMenu(self)
        m.addAction(tr('Tout montrer'), lambda: self.show_all(True, kind))
        m.addAction(tr('Tout masquer'), lambda: self.show_all(False, kind))
        m.addSeparator()
        a = m.addAction(tr('Seulement celui-ci'), lambda: self.only(data[0], data[1]) if data else None)
        a.setEnabled(bool(data))
        if exec_menu and pos is not None:
            m.exec(self.tree.viewport().mapToGlobal(pos))
        return m

    def restyle(self) -> None:
        """Icônes à l'encre du thème."""
        for b in self.buttons.values():
            b.setIcon(icon(b.property('vd_icon')))
