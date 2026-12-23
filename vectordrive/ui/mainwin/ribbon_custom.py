"""Fenêtre principale : onglets à soi, boutons du ruban, dispositions TypeEdit, favoris.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `RibbonCustomMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QMessageBox

from ..icons import icon
from ...i18n import tr


class RibbonCustomMixin:
    """Méthodes de la fenêtre principale : onglets à soi, boutons du ruban, dispositions TypeEdit, favoris."""

    # --- ruban personnalisé ---------------------------------------------------------------
    def _build_custom_tab(self, restyle: bool = True) -> None:
        """Onglets à soi (« Mon onglet » et les suivants : commandes choisies,
        libellés choisis, à leur place) et onglets masqués, d'après les
        réglages ; refait à chaque changement."""
        from ..ribbon_editor import AFTER, RelayAction, free_title, hidden, load_all
        r = self.ribbon
        for w in r.custom_pages:
            i = r.indexOf(w)
            if i >= 0:
                r.removeTab(i)
            w.deleteLater()
        for a in self._custom_relays:
            a.detach()
            a.deleteLater()
        r.custom_pages, r.custom_titles, r.custom_rank, self._custom_relays = [], [], [], []
        r.custom_title = None
        taken = {r.tabText(i) for i in range(r.count())}
        placed: dict = {}                                # onglets à soi déjà posés à cette place
        for rank, conf in enumerate(load_all(self.settings)):
            groups = [(gi, g) for gi, g in enumerate(conf['groupes'])
                      if any(c['key'] in self.A for c in g['commandes'])]
            if not groups:
                continue                                 # onglet vide : pas affiché (rempli par clic droit)
            title = free_title(conf['titre'], taken)     # jamais le titre d'un autre onglet
            taken.add(title)
            pos = conf['position']
            anchor = self._tab_index(pos[len(AFTER):]) if pos.startswith(AFTER) else -1
            if pos == 'debut':
                index = placed.get(pos, 0)
            elif anchor >= 0:
                index = anchor + 1 + placed.get(pos, 0)
            else:
                end = r.indexOf(r.last_left) if r.last_left is not None else -1   # « fin » : avant FAO
                index = end if end >= 0 else r.count()
            placed[pos] = placed.get(pos, 0) + 1
            page = r.insert_tab(index, title)
            for gi, g in groups:
                grp = page.group(g['titre'])
                for ci, c in enumerate(g['commandes']):
                    act = self.A.get(c['key'])
                    if act is None:
                        continue                         # commande d'un plugin absent : gardée dans les réglages
                    if c.get('texte'):
                        act = RelayAction(act, c['texte'], self)
                        self._custom_relays.append(act)
                    b = grp.add(act, big=bool(c.get('big')))
                    b.setProperty('ribbon_custom_at', f'{rank}:{gi}:{ci}')
            sc = next(r.widget(i) for i in range(r.count()) if r.page(i) is page)
            sc.setProperty('ribbon_custom', True)
            r.custom_pages.append(sc)
            r.custom_titles.append(title)
            r.custom_rank.append(rank)
            if r.custom_title is None:
                r.custom_title = title
        hid = set(hidden(self.settings))
        te = getattr(self, 'layout_active', False)
        for i in range(r.count()):
            w = r.widget(i)
            if w.property('te_context'):
                continue                                 # onglet contextuel TypeEdit : selon le mode choisi
            in_te = bool(w.property('te_layout'))
            if not in_te and r.tabText(i) == getattr(self, 'text_tab_title', None):
                continue                                 # onglet contextuel : selon la sélection
            if w.property('ribbon_custom'):
                r.setTabVisible(i, True)                 # onglets à soi : dans les deux dispositions
                continue
            if w.property('ribbon_both'):                # Aide : dans les deux dispositions
                r.setTabVisible(i, r.tabText(i) not in hid)
                continue
            r.setTabVisible(i, in_te if te else (not in_te and r.tabText(i) not in hid))
        self._fao_tabs()
        if not r.isTabVisible(r.currentIndex()):
            vis = [i for i in range(r.count()) if r.isTabVisible(i)]
            if vis:
                r.setCurrentIndex(vis[0])
        self.apply_button_layout()                       # tailles et places choisies au clic droit (round 1141)
        if restyle:
            self._apply_ribbon_options()
        else:
            r.finalize()

    def _tab_index(self, title: str) -> int:
        """Onglet titré `title` (de la disposition affichée de préférence ; ni
        contextuel, ni à soi) ; -1 s'il n'y en a pas."""
        r = self.ribbon
        te = bool(getattr(self, 'layout_active', False))
        found = -1
        for i in range(r.count()):
            w = r.widget(i)
            if r.tabText(i) != title or w.property('te_context') or w.property('ribbon_custom'):
                continue
            if bool(w.property('te_layout')) == te:
                return i
            if found < 0:
                found = i
        return found

    def _custom_rank_at(self, index: int) -> int:
        """Rang dans les réglages de l'onglet à soi `index` du ruban ; -1 si ce
        n'est pas un onglet à soi."""
        r = self.ribbon
        w = r.widget(index) if index >= 0 else None
        return r.custom_rank[r.custom_pages.index(w)] if w is not None and w in r.custom_pages else -1

    def _action_key(self, act) -> str | None:
        from ..ribbon_editor import RelayAction
        src = act.src if isinstance(act, RelayAction) else act
        return next((k for k, a in self.A.items() if a is src), None)

    def _origin_key(self, act) -> str | None:
        """La commande de VectorDrive d'où vient un bouton Mode de la disposition TypeEdit 13 (« Texte » : l'outil
        Texte ; « Duplication » : Dupliquer) — au clic droit, ses réglages d'outil, ses favoris, les onglets à soi
        (round 1155) ; None pour tout autre bouton."""
        k = act.property('vd_te_cmd') if act is not None else None
        return str(k) if k and str(k) in self.A else None

    def _favorite_key(self, act) -> str | None:
        """La clé de favori d'une commande : sa clé de `self.A` ; un bouton Mode de TypeEdit 13 : son identifiant
        (`te_mode:<commande>`, round 1164) — le favori ouvre alors son onglet, comme le bouton."""
        k = self._action_key(act) if act is not None else None
        if k is None and act is not None and str(act.property('vd_ribbon_id') or '').startswith('te_mode:'):
            k = str(act.property('vd_ribbon_id'))
        return k

    def _mode_tool(self, act):
        """La commande d'un bouton Mode d'outil de TypeEdit 13 (Texte, Point : il la prend en ouvrant son onglet) ;
        None pour tout autre bouton — un bouton Mode de famille compris : il ouvre seulement son onglet, sa commande
        peut être favorite à côté de lui (round 1164)."""
        if act is None or act.property('vd_family_cmd') or not act.property('vd_te_cmd'):
            return None
        return self.A.get(str(act.property('vd_te_cmd')))

    def _save_custom(self, tabs: list, message: str) -> None:
        from ..ribbon_editor import save_all
        save_all(self.settings, tabs)
        self._build_custom_tab()
        self.statusBar().showMessage(message, 5000)

    def add_to_custom_tab(self, key: str, rank: int, title: str | None = None) -> int:
        """Commande `key` au bout du dernier groupe de l'onglet à soi `rank`
        (-1 : nouvel onglet, nommé `title` ou demandé) ; rend le rang de
        l'onglet (-1 : rien fait)."""
        from ..ribbon_editor import free_title, load_all
        tabs = load_all(self.settings)
        if rank < 0 or rank >= len(tabs):
            if title is None:
                from PySide6.QtWidgets import QInputDialog
                title, ok = QInputDialog.getText(self, tr('Nouvel onglet'), tr('Nom de l\'onglet'),
                                                 text=tr('Mon onglet {0}').format(len(tabs) + 1))
                if not ok:
                    return -1
            taken = {self.ribbon.tabText(i) for i in range(self.ribbon.count())
                     if not self.ribbon.widget(i).property('ribbon_custom')} | {t['titre'] for t in tabs}
            tabs.append({'titre': free_title(title.strip() or tr('Mon onglet'), taken), 'position': 'fin',
                         'groupes': []})
            rank = len(tabs) - 1
        tab = tabs[rank]
        if any(c['key'] == key for g in tab['groupes'] for c in g['commandes']):
            self.statusBar().showMessage(tr('Déjà dans « {0} »').format(tab['titre']), 5000)
            return rank
        if not tab['groupes']:
            tab['groupes'].append({'titre': tr('Mes commandes'), 'commandes': []})
        cmds = tab['groupes'][-1]['commandes']
        cmds.append({'key': key, 'big': len(cmds) < 3})
        self._save_custom(tabs, tr('« {0} » ajouté à « {1} »').format(
            self.A[key].text().replace('&', '') if key in self.A else key, tab['titre']))
        return rank

    def remove_from_custom_tab(self, at: str) -> bool:
        """Bouton d'un onglet à soi retiré (`at` : « rang:groupe:commande »)."""
        from ..ribbon_editor import load_all
        try:
            rank, gi, ci = (int(v) for v in str(at).split(':'))
            tabs = load_all(self.settings)
            c = tabs[rank]['groupes'][gi]['commandes'].pop(ci)
        except (ValueError, IndexError):
            return False
        g = tabs[rank]['groupes'][gi]
        if not g['commandes']:
            del tabs[rank]['groupes'][gi]                # groupe vidé : retiré aussi
        act = self.A.get(c['key'])
        self._save_custom(tabs, tr('« {0} » retiré de « {1} »').format(
            c.get('texte') or (act.text().replace('&', '') if act else c['key']), tabs[rank]['titre']))
        return True

    def rename_custom_tab(self, rank: int, title: str | None = None) -> bool:
        from ..ribbon_editor import free_title, load_all
        tabs = load_all(self.settings)
        if not 0 <= rank < len(tabs):
            return False
        old = tabs[rank]['titre']
        if title is None:
            from PySide6.QtWidgets import QInputDialog
            title, ok = QInputDialog.getText(self, tr('Renommer l\'onglet'), tr('Nom de l\'onglet'), text=old)
            if not ok:
                return False
        taken = {self.ribbon.tabText(i) for i in range(self.ribbon.count())
                 if not self.ribbon.widget(i).property('ribbon_custom')} | \
            {t['titre'] for k, t in enumerate(tabs) if k != rank}
        tabs[rank]['titre'] = free_title(title.strip() or old, taken)
        self._save_custom(tabs, tr('Onglet « {0} » renommé « {1} »').format(old, tabs[rank]['titre']))
        return True

    def remove_custom_tab(self, rank: int, ask: bool = True) -> bool:
        from ..ribbon_editor import load_all
        tabs = load_all(self.settings)
        if not 0 <= rank < len(tabs):
            return False
        title = tabs[rank]['titre']
        if ask and QMessageBox.question(self, tr('Supprimer l\'onglet'),
                                        tr('Supprimer l\'onglet « {0} » et ses groupes ?').format(title)) \
                != QMessageBox.StandardButton.Yes:
            return False
        del tabs[rank]
        self._save_custom(tabs, tr('Onglet « {0} » supprimé').format(title))
        return True

    def new_custom_tab(self, exec_dialog: bool = True):
        """Personnaliser le ruban sur un nouvel onglet (nom demandé)."""
        from ..ribbon_editor import RibbonEditor
        dlg = RibbonEditor(self)
        if exec_dialog:
            if dlg.new_tab() >= 0 and dlg.exec():
                self._build_custom_tab()
        return dlg

    def _ribbon_tab_menu(self, index: int, pos, exec_menu: bool = True):
        """Clic droit sur un onglet du ruban : renommer ou supprimer un onglet
        à soi, nouvel onglet, personnaliser le ruban."""
        m = QMenu(self)
        rank = self._custom_rank_at(index)
        if rank >= 0:
            title = self.ribbon.tabText(index)
            m.addAction(icon('text'), tr('Renommer « {0} »…').format(title),
                        lambda: self.rename_custom_tab(rank))
            m.addAction(icon('delete'), tr('Supprimer « {0} »').format(title), lambda: self.remove_custom_tab(rank))
            m.addSeparator()
        m.addAction(icon('new'), tr('Nouvel onglet…'), lambda: self.new_custom_tab())
        m.addAction(self.A['ribbon_editor'])
        if exec_menu:
            m.exec(pos)
            m.deleteLater()
        return m

    # --- taille et place des boutons du ruban (round 1141, demande du 22/11 soir : « Sur tout icone bouton_outil
    # click droit permet d'ajuster la taille et le position bouton dans le ruban ») -------------------------------------
    #: réglage : {identifiant du groupe: [[commande, grand ?], …]} en JSON (l'ordre choisi des boutons du groupe)
    BUTTONS_KEY = 'ruban/boutons'

    def _button_id(self, button) -> str | None:
        """La commande d'un bouton du ruban (son identifiant dans les réglages) ; None s'il n'en a pas."""
        act = button.defaultAction() if button is not None else None
        if act is None:
            return None
        from ..ribbon_editor import RelayAction
        src = act.src if isinstance(act, RelayAction) else act
        keys = getattr(self, '_button_keys', None)       # {id(commande): clé} : une recherche, pas un balayage
        if keys is None or keys[0] != len(self.A):
            keys = (len(self.A), {id(a): kk for kk, a in self.A.items()}, set())   # (+ celles cherchées en vain)
            self._button_keys = keys
        k = keys[1].get(id(src))
        if k is not None and self.A.get(k) is not src:   # une commande remplacée : table refaite
            self._button_keys = None
            k = self._action_key(act)
        if k is None and act.property('vd_ribbon_id'):
            k = str(act.property('vd_ribbon_id'))        # boutons Mode et Retour de la disposition TypeEdit 13, et
            #                                              ceux de son onglet « VectorDrive » (round 1155)
        elif k is None and id(src) not in keys[2]:
            k = self._action_key(act)                    # une commande neuve à la place d'une autre (même nombre)
            if k is not None:
                self._button_keys = None
            else:
                keys[2].add(id(src))                     # pas une commande : plus cherchée (table refaite à chaque
        return k                                         # rangement du ruban)

    def _ribbon_button_groups(self) -> list:
        """Les groupes du ruban dont les boutons se rangent au clic droit (pas ceux des onglets à soi : leur rangement
        est dans leurs propres réglages), chacun nommé par sa disposition (VectorDrive, TypeEdit 13) et sa première
        commande d'origine — le même d'une langue et d'un lancement à l'autre."""
        from ..ribbon import RibbonGroup
        r = getattr(self, 'ribbon', None)
        out, seen = [], {}
        if r is None:
            return out
        for i in range(r.count()):
            w, page = r.widget(i), r.page(i)
            if page is None or w.property('ribbon_custom'):
                continue
            te_file = getattr(self, '_te_file_groups', [])   # groupes de TypeEdit 13 posés sur la page Fichier
            for g in page.groups():
                prefix = 'te' if w.property('te_layout') or any(g is x for x in te_file) else 'vd'
                first = next((k for k in (self._button_id(e) for e, _b in g._origin if RibbonGroup._is_command(e))
                              if k), None)
                if first is None:
                    g.group_id = None
                    continue
                gid = f'{prefix}:{first}'
                seen[gid] = seen.get(gid, 0) + 1
                g.group_id = gid if seen[gid] == 1 else f'{gid}#{seen[gid]}'
                out.append(g)
        return out

    def button_layout(self) -> dict:
        """Les tailles et places choisies (réglage `ruban/boutons`, relu et nettoyé)."""
        import json
        raw = self.settings.value(self.BUTTONS_KEY, '')
        try:
            d = json.loads(str(raw)) if raw else {}
        except ValueError:
            d = {}
        out = {}
        old = getattr(self, '_te_onglet_old', None) or {}    # boutons de l'onglet « VectorDrive » de TypeEdit 13
        for gid, items in (d.items() if isinstance(d, dict) else ()):  # retenus avant le round 1164 : relus
            if isinstance(items, list):                  # une liste vide : tous ses boutons partis ailleurs
                gid = str(gid)
                if gid.startswith('te:') and gid[3:] in old:
                    gid = 'te:' + old[gid[3:]]
                    if gid in d:                         # déjà retenu sous le nouveau : lui seul
                        continue
                out[gid] = [[old.get(str(it[0]), str(it[0])), bool(it[1])] for it in items
                            if isinstance(it, (list, tuple)) and len(it) == 2 and it[0]]
        return out

    def _origin_listing(self, g) -> list:
        """[[commande, grand ?]] des boutons du groupe `g` dans l'ordre et à la taille d'origine."""
        from ..ribbon import RibbonGroup
        out, seen = [], set()
        for w, big in g._origin:
            k = self._button_id(w) if RibbonGroup._is_command(w) else None
            if k and k not in seen:
                seen.add(k)
                out.append([k, bool(big)])
        return out

    def _save_button_layout(self, conf: dict) -> None:
        """Les réglages retenus ; un groupe revenu tel qu'à l'origine n'y est plus."""
        import json
        groups = {g.group_id: g for g in self._ribbon_button_groups()}
        te = bool(getattr(self, 'layout_active', False))
        for gid in list(conf):
            if gid in groups and conf[gid] == self._origin_listing(groups[gid]):
                del conf[gid]
            elif gid not in groups and (gid.startswith('vd:') or (te and gid.startswith('te:'))):
                del conf[gid]                            # groupe qui n'existe plus (ceux de TypeEdit 13 : hors
                #                                          de sa disposition, gardés pour elle)
        if conf:
            self.settings.setValue(self.BUTTONS_KEY, json.dumps(conf, ensure_ascii=False))
        else:
            self.settings.remove(self.BUTTONS_KEY)

    def apply_button_layout(self, finalize: bool = False) -> int:
        """Chaque bouton du ruban à sa taille et à sa place choisies (sinon d'origine) ; rend le nombre de groupes
        refaits. `finalize` : le ruban remis à sa hauteur et à sa largeur ensuite (après un clic droit)."""
        from ..ribbon import plan_layout, rearrange
        self._button_keys = None                         # commandes peut-être changées (plugins, disposition)
        groups = self._ribbon_button_groups()
        conf = self.button_layout()
        if not conf and all(g._entries == g._origin for g in groups):
            return 0                                     # rien de choisi, tout à l'origine : rien à refaire
        changed = rearrange(plan_layout(groups, conf, self._button_id)) if groups else []
        if changed and finalize:
            self.ribbon.finalize()
        return len(changed)

    def _group_of_button(self, button):
        """Le groupe du ruban (hors onglets à soi) qui range ce bouton ; None."""
        return next((g for g in self._ribbon_button_groups() if g.entry_of(button) >= 0), None)

    def _button_listing(self, g) -> list:
        """[[commande, grand ?, bouton]] des boutons du groupe `g`, dans l'ordre affiché."""
        from ..ribbon import RibbonGroup
        out = []
        for w, big in g._entries:
            k = self._button_id(w) if RibbonGroup._is_command(w) else None
            if k:
                out.append([k, bool(big), w])
        return out

    def _home_of_button(self, button):
        """Le groupe d'origine de ce bouton (celui qui l'a bâti) ; None."""
        return next((g for g in self._ribbon_button_groups() if any(e is button for e, _b in g._origin)), None)

    def button_layout_changed(self, button) -> bool:
        """Ce bouton-là (pas un autre exemplaire de sa commande) n'est-il plus à sa taille ou à sa place d'origine :
        dans un autre groupe, à une autre taille, ou dans un autre ordre parmi les boutons d'origine de son groupe ?"""
        home, cur = self._home_of_button(button), self._group_of_button(button)
        if home is None or cur is None:
            return False
        if cur is not home:
            return True
        i = home.entry_of(button)
        if home._entries[i][1] != next(b for e, b in home._origin if e is button):
            return True
        # dans l'ordre : ceux qui sont dans toutes les plus longues suites restées dans l'ordre d'origine n'ont pas
        # bougé (a b c → c a b : seul c a bougé ; a b → b a : les deux)
        rank = {id(e): n for n, (e, _b) in enumerate(home._origin)}
        ents = [e for e, _b in home._entries if id(e) in rank]
        r = [rank[id(e)] for e in ents]
        n = len(r)
        fwd = [1] * n
        for j in range(n):
            fwd[j] = 1 + max([fwd[q] for q in range(j) if r[q] < r[j]] or [0])
        bwd = [1] * n
        for j in range(n - 1, -1, -1):
            bwd[j] = 1 + max([bwd[q] for q in range(j + 1, n) if r[q] > r[j]] or [0])
        top = max(fwd) if fwd else 0
        on = [j for j in range(n) if fwd[j] + bwd[j] - 1 == top]          # sur une plus longue suite
        i = next(j for j, e in enumerate(ents) if e is button)
        return i not in on or sum(1 for j in on if fwd[j] == fwd[i]) > 1

    def ribbon_button_op(self, button, op: str, target=None) -> bool:
        """Clic droit sur un bouton du ruban : `op` = « big », « small » (taille), « left », « right », « first »,
        « last » (place dans son groupe), « group » (au bout du groupe `target`, de l'onglet), « reset » (taille et
        place d'origine). Retenu (réglage `ruban/boutons`, ou celui de l'onglet à soi) ; rend vrai si quelque chose a
        changé."""
        at = button.property('ribbon_custom_at')
        if at:
            return self._custom_button_op(str(at), op, target)
        k = self._button_id(button)
        g = self._group_of_button(button)
        if k is None or g is None:
            return False
        name = button.defaultAction().text().replace('&', '')
        where = ''
        conf = self.button_layout()
        if op == 'reset':
            home = self._home_of_button(button)
            if home is None or not self.button_layout_changed(button):
                return False
            # ce bouton seul (un autre exemplaire de sa commande reste où il est) : ôté du groupe où il est, remis
            # chez lui à sa place et à sa taille d'origine
            if g is not home:
                conf[g.group_id] = [it[:2] for it in self._button_listing(g) if it[2] is not button]
            items = [it for it in self._button_listing(home) if it[2] is not button]
            origin = self._origin_listing(home)
            j = next((n for n, it in enumerate(origin) if it[0] == k), -1)
            have = [it[0] for it in items]
            before = next((have.index(it[0]) for it in reversed(origin[:j]) if it[0] in have), -1) if j >= 0 else -1
            conf[home.group_id] = [it[:2] for it in items]
            if j >= 0:
                conf[home.group_id].insert(before + 1, list(origin[j]))
            self._save_button_layout(conf)
            self.apply_button_layout(finalize=True)
            self.statusBar().showMessage(tr('« {0} » : taille et place d’origine').format(name), 5000)
            return True
        items = self._button_listing(g)
        i = next((j for j, it in enumerate(items) if it[2] is button), -1)
        if i < 0:
            return False
        if op in ('big', 'small'):
            if g.entry_big(button) is None or items[i][1] == (op == 'big'):
                return False
            items[i][1] = op == 'big'
            msg = tr('« {0} » en grand bouton') if op == 'big' else tr('« {0} » en petit bouton')
        elif op in ('left', 'right'):
            shown = [j for j, it in enumerate(items) if j == i or not it[2].isHidden()]
            p = shown.index(i) + (-1 if op == 'left' else 1)
            if not 0 <= p < len(shown):
                return False
            items.insert(shown[p], items.pop(i))
            msg = tr('« {0} » déplacé vers la gauche') if op == 'left' else tr('« {0} » déplacé vers la droite')
        elif op in ('first', 'last'):
            j = 0 if op == 'first' else len(items) - 1
            if i == j:
                return False
            items.insert(j, items.pop(i))
            msg = tr('« {0} » en tête du groupe') if op == 'first' else tr('« {0} » en fin de groupe')
        elif op == 'group':
            dst = next((x for x in self._ribbon_button_groups() if x.group_id == target), None)
            from ..ribbon import _layout_of
            if dst is None or dst is g or dst.page is not g.page or _layout_of(dst) != _layout_of(g) \
                    or any(it[0] == k for it in self._button_listing(dst)):
                return False
            item = items.pop(i)
            conf[dst.group_id] = [it[:2] for it in self._button_listing(dst)] + [item[:2]]
            msg, where = tr('« {0} » placé dans « {1} »'), dst.title.text()
        else:
            return False
        conf[g.group_id] = [it[:2] for it in items]
        self._save_button_layout(conf)
        self.apply_button_layout(finalize=True)
        self.statusBar().showMessage(msg.format(name, where), 5000)
        return True

    def _custom_button_op(self, at: str, op: str, target=None) -> bool:
        """Taille et place d'un bouton d'un onglet à soi : dans les réglages de cet onglet (comme « Personnaliser le
        ruban »)."""
        from ..ribbon_editor import load_all
        try:
            rank, gi, ci = (int(v) for v in at.split(':'))
            tabs = load_all(self.settings)
            groups = tabs[rank]['groupes']
            cmds = groups[gi]['commandes']
            c = cmds[ci]
        except (ValueError, IndexError):
            return False
        act = self.A.get(c['key'])
        name = c.get('texte') or (act.text().replace('&', '') if act is not None else c['key'])
        where = ''
        shown = [j for j, x in enumerate(cmds) if x['key'] in self.A]   # les montrées (un plugin absent : gardée)
        if op in ('big', 'small'):
            if bool(c.get('big')) == (op == 'big'):
                return False
            c['big'] = op == 'big'
            msg = tr('« {0} » en grand bouton') if op == 'big' else tr('« {0} » en petit bouton')
        elif op in ('left', 'right', 'first', 'last'):
            p = shown.index(ci) if ci in shown else -1
            if p < 0:
                return False
            q = {'left': p - 1, 'right': p + 1, 'first': 0, 'last': len(shown) - 1}[op]
            if not 0 <= q < len(shown) or q == p:
                return False
            cmds.insert(shown[q], cmds.pop(ci))
            msg = {'left': tr('« {0} » déplacé vers la gauche'), 'right': tr('« {0} » déplacé vers la droite'),
                   'first': tr('« {0} » en tête du groupe'), 'last': tr('« {0} » en fin de groupe')}[op]
        elif op == 'group':
            try:
                dst = groups[int(target)]
            except (TypeError, ValueError, IndexError):
                return False
            if dst is groups[gi] or any(x['key'] == c['key'] for x in dst['commandes']):
                return False
            dst['commandes'].append(cmds.pop(ci))
            msg, where = tr('« {0} » placé dans « {1} »'), dst['titre']
            if not cmds:
                del groups[gi]                           # groupe vidé : retiré, comme « Retirer de »
        else:
            return False
        self._save_custom(tabs, msg.format(name, where))
        return True

    def reset_button_layout(self, ask: bool = True) -> bool:
        """Tous les boutons du ruban à leur taille et à leur place d'origine (les onglets à soi restent tels quels)."""
        if not self.button_layout():
            return False
        if ask and QMessageBox.question(self, tr('Ruban d’origine'),
                                        tr('Remettre tous les boutons du ruban à leur taille et à leur place '
                                           'd’origine ? (Les onglets à soi restent tels quels.)')) \
                != QMessageBox.StandardButton.Yes:
            return False
        self._save_button_layout({})
        self.apply_button_layout(finalize=True)
        self.statusBar().showMessage(tr('Ruban : tailles et places d’origine'), 5000)
        return True

    def _button_place_menu(self, m, button) -> bool:
        """Au menu du clic droit d'un bouton du ruban : sa taille et sa place (rien pour un bouton que le ruban ne
        range pas : barre des favoris, coins du ruban, rangée d'un formulaire). Rend vrai si le menu a reçu quelque
        chose."""
        at = button.property('ribbon_custom_at')
        if at:
            from ..ribbon_editor import load_all
            try:
                rank, gi, ci = (int(v) for v in str(at).split(':'))
                groups = load_all(self.settings)[rank]['groupes']
                cmds = groups[gi]['commandes']
                big = bool(cmds[ci].get('big'))
            except (ValueError, IndexError):
                return False
            shown = [j for j, x in enumerate(cmds) if x['key'] in self.A]
            left, right = bool(shown) and shown[0] != ci, bool(shown) and shown[-1] != ci
            others = [(str(j), x['titre']) for j, x in enumerate(groups)     # groupes affichés seulement
                      if j != gi and any(c['key'] in self.A for c in x['commandes'])
                      and not any(c['key'] == cmds[ci]['key'] for c in x['commandes'])]
            changed = False
        else:
            g = self._group_of_button(button)
            if g is None or self._button_id(button) is None:
                return False
            big = g.entry_big(button)
            items = self._button_listing(g)
            shown = [it[2] for it in items if it[2] is button or not it[2].isHidden()]
            left, right = shown[0] is not button, shown[-1] is not button
            k = self._button_id(button)
            from ..ribbon import _layout_of
            others = [(x.group_id, x.title.text()) for x in self._ribbon_button_groups()
                      if x.page is g.page and x is not g and _layout_of(x) == _layout_of(g)
                      and (not x.vacant or not x._entries)                                       # un groupe vidé
                      and not any(it[0] == k for it in self._button_listing(x))]                  # en reçoit encore
            changed = self.button_layout_changed(button)
        sm = m.addMenu(icon('same_both'), tr('Taille du bouton'))
        if big is None:
            sm.setEnabled(False)                         # un petit contrôle de machine : toujours petit
        else:
            from PySide6.QtGui import QActionGroup
            grp = QActionGroup(sm)
            for op, text, on in (('big', tr('Grand bouton'), big), ('small', tr('Petit bouton'), not big)):
                a = sm.addAction(text, lambda _=False, o=op: self.ribbon_button_op(button, o))
                a.setCheckable(True)
                a.setChecked(bool(on))
                grp.addAction(a)
        pm = m.addMenu(icon('distribute_h'), tr('Position du bouton'))
        for op, text, ok in (('left', tr('Vers la gauche'), left), ('right', tr('Vers la droite'), right),
                             ('first', tr('En tête du groupe'), left), ('last', tr('En fin de groupe'), right)):
            a = pm.addAction(text, lambda _=False, o=op: self.ribbon_button_op(button, o))
            a.setEnabled(ok)
        if others:
            pm.addSeparator()
            for gid, title in others:
                pm.addAction(tr('Dans le groupe « {0} »').format(title),
                             lambda _=False, t=gid: self.ribbon_button_op(button, 'group', t))
        if changed:
            m.addAction(icon('undo'), tr('Taille et place d’origine'),
                        lambda: self.ribbon_button_op(button, 'reset'))
        if self.button_layout() and not at:
            m.addAction(tr('Tout le ruban d’origine…'), lambda: self.reset_button_layout())
        m.addSeparator()
        return True

    def _ribbon_button_menu(self, button, pos, exec_menu: bool = True, settings=None):
        """Clic droit sur un bouton du ruban (ou des favoris, ou de la barre d'accès rapide de TypeEdit 13) : les
        réglages de l'outil (`settings`, s'il en a), sa taille et sa place dans le ruban (round 1141), la commande
        dans les favoris (barre du haut) ou retirée, ajoutée à un onglet à soi (ou à un nouveau), retirée de
        l'onglet à soi où elle est. Un bouton Mode de TypeEdit 13 : favoris et onglets à soi par sa commande de
        VectorDrive (round 1155) ; pas de mode simple (un bouton Mode est toujours montré)."""
        from ..ribbon_editor import load_all
        m = QMenu(self)
        if settings is not None:                         # un outil qui a ses réglages : eux d'abord (round 1141)
            a = m.addAction(icon('options'), tr('Réglages de « {0} »…').format(
                button.defaultAction().text().replace('&', '').replace('\n', ' ')), settings)
            m.setDefaultAction(a)
            m.addSeparator()
        if self._action_key(button.defaultAction()) == 'direction' and 'direction_numbers' in self.A:
            m.addAction(self.A['direction_numbers'])     # Sens (Ctrl+7) : ses numéros montrés ou cachés (round 1176)
            m.addSeparator()
        if self._action_key(button.defaultAction()) in ('snap', 'snap_window', 'snap_tracking', 'snap_mark'):
            self._snap_marks_menu(m)                     # repérage (F11) : marqueurs à la main ou automatiques
        if self._action_key(button.defaultAction()) == 'fill':     # Remplissage (Ctrl+9) : son mode
            for mode, label in self.FILL_MODES:
                a = m.addAction(tr(label))
                a.setCheckable(True)
                a.setChecked(self.canvas.fill_mode == mode)
                a.triggered.connect(lambda _=False, k=mode: self.set_fill_mode(k))
            m.addSeparator()
        if self._action_key(button.defaultAction()) == 'cam3d_faces2d' and 'cam3d_faces2d_each' in self.A:
            self._check_quietly('cam3d_faces2d_each', self._faces2d_by_face())     # (changé dans F10 depuis)
            m.addAction(self.A['cam3d_faces2d_each'])    # un calque par face ou par plan commun
            m.addSeparator()
        if not self._is_favorite_button(button) and self._in_ribbon(button):
            self._button_place_menu(m, button)           # sa taille et sa place dans le ruban (round 1141)
        key = self._action_key(button.defaultAction())
        origin = self._origin_key(button.defaultAction()) if key is None else None
        if key is not None and key not in ('ui_mode', 'view_toggle'):     # d'un mode à l'autre
            from .. import modes
            simple = modes.in_simple(key, self.settings, self._plugin_action_keys())
            m.addAction(tr('Réserver au mode expert') if simple else tr('Montrer aussi en mode simple'),
                        lambda _=False, k=key, to=not simple: self.move_button_mode(k, to))
            m.addSeparator()
        fav_key = self._favorite_key(button.defaultAction())     # bouton Mode : lui-même (round 1164)
        key = key or origin                              # bouton Mode : la commande d'où il vient (round 1155)
        if key is not None:
            if self._is_favorite_button(button):         # un bouton des favoris : libellés, agencement (15/11)
                from .. import fav_bar
                a = m.addAction(tr('Afficher les libellés'))
                a.setCheckable(True)
                a.setChecked(fav_bar.labels_on(self.settings))
                a.toggled.connect(self.favorite_labels)
                a = m.addAction(tr('Agencer les favoris à la souris'))
                a.setCheckable(True)
                a.setChecked(bool(getattr(self, '_fav_arranging', False)))
                a.toggled.connect(self.arrange_favorites)
            favs, act = self.favorite_keys(), button.defaultAction()
            from ..ribbon_editor import RelayAction
            act = act.src if isinstance(act, RelayAction) else act     # (bouton renommé d'un onglet à soi)
            held = fav_key if fav_key in favs else next((k for k in favs if self.favorite_action(k) is act), None)
            tool = self._mode_tool(act)                  # (un bouton Mode d'outil dont la commande est favorite,
            if held is None and tool is not None:        # retenue avant le round 1164 : on la retire)
                held = next((k for k in favs if self.favorite_action(k) is tool), None)
            m.addAction(tr('Retirer des favoris (barre du haut)') if held
                        else tr('Ajouter aux favoris (barre du haut)'),
                        lambda _=False, k=held or fav_key, on=not held:
                        self.add_favorite(k) if on else self.remove_favorite(k))
            m.addAction(icon('star'), tr('Gérer les favoris…'), lambda: self.favorites_dialog())
            m.addSeparator()
            for rank, t in enumerate(load_all(self.settings)):
                m.addAction(icon('new'), tr('Ajouter à « {0} »').format(t['titre']),
                            lambda _=False, k=rank: self.add_to_custom_tab(key, k))
            m.addAction(tr('Ajouter à un nouvel onglet…'), lambda: self.add_to_custom_tab(key, -1))
            at = button.property('ribbon_custom_at')
            if at:
                rank = int(str(at).split(':')[0])
                tabs = load_all(self.settings)
                if rank < len(tabs):
                    m.addAction(icon('delete'), tr('Retirer de « {0} »').format(tabs[rank]['titre']),
                                lambda: self.remove_from_custom_tab(at))
            m.addSeparator()
        m.addAction(self.A['ribbon_editor'])
        if exec_menu:
            m.exec(pos)
            m.deleteLater()
        return m

    # --- disposition du ruban de TypeEdit 13 -----------------------------------------------
    #: icônes des boutons « Mode » et « Opérations » (clé de contexte TypeEdit)
    TE_MODE_ICONS = {'1000': 'node', '1001': 'rect', 'idContextText': 'text', '1002': 'offset', '1003': 'align_left',
                     '1004': 'rotate', '1005': 'shadow', '1006': 'duplicate', '1007': 'envelope', '1008': 'tools',
                     '1009': 'measure', 'idContextRapido': 'text_box',
                     'ID_COMPO_TEXTLIBRE': 'text_horizontal', 'ID_COMPO_TEXTVERTICAL': 'text_vertical'}

    #: onglets contextuels de TypeEdit renommés (clé de contexte → titre) ; leurs boutons Mode portent le nom de la
    #: commande de VectorDrive (« Texte », « Texte vertical »), pas celui de l'onglet (« Rapido »)
    TE_CONTEXT_TITLES = {'idContextRapido': 'Mise en forme'}

    #: onglets contextuels de TypeEdit qui reçoivent les champs de mise en forme et les préréglages
    TE_TEXT_CONTEXTS = ('idContextRapido',)

    #: commandes de la barre d'accès rapide qui ouvrent un onglet contextuel
    TE_QUICK_CONTEXTS = {'ID_MANIPULER_ZONE_ALIGNER': '1003'}

    #: commandes de VectorDrive ajoutées au groupe d'un onglet contextuel de TypeEdit (clé → commandes), s'il ne les
    #: a pas : Cadre englobant dans Manipulation (demande du 19/11)
    TE_CONTEXT_EXTRA = {'1002': ('bbox_frame', 'bbox_frame_options'), '1010': ('bbox_frame', 'bbox_frame_options')}

    #: noms internes des onglets de VectorDrive (titre d'origine → nom ; les deux CAD : « cad2d », « cad3d ») :
    #: l'identifiant de leur bouton dans l'onglet « VectorDrive » de TypeEdit 13, d'une langue, d'un rangement et
    #: d'un lancement à l'autre (round 1164)
    VD_TAB_NAMES = (('Fichier', 'fichier'), ('Edition', 'edition'), ('Vue', 'vue'), ('Vue 3D', 'vue3d'),
                    ('FAO 2D', 'fao2d'),
                    ('FAO 3D', 'fao3d'), ('FAO laser', 'faolaser'), ('Options', 'options'),
                    ('Opérations', 'operations'), ('Design 3D', 'design3d'), ('Design STEP', 'designstep'),
                    ('Aide', 'aide'))

    def ribbon_layout_name(self) -> str:
        """« vectordrive » ou « typeedit13 » (option, ou selon le thème)."""
        from ..options import value
        from ..theme import current
        v = value(self.settings, 'vue/disposition')
        if v == 'theme':
            return 'typeedit13' if current().seed.get('typeedit13') else 'vectordrive'
        return v

    def apply_ribbon_layout(self, restyle: bool = True) -> bool:
        """Ruban de VectorDrive, ou celui de TypeEdit 13 (onglets, groupes et
        commandes dans l'ordre de TypeEdit, lus dans le TypeEdit 13 du poste ;
        les onglets de VectorDrive restent dans l'onglet « VectorDrive »)."""
        from ...i18n import language
        from .. import typeedit_layout as TL
        name = self.ribbon_layout_name()
        lay = TL.installed(13, language()) if name == 'typeedit13' else None
        if name == 'typeedit13' and lay is None:
            self.statusBar().showMessage(tr('TypeEdit 13 introuvable sur ce poste : ruban de VectorDrive'), 8000)
        if lay is self._te_layout and self.layout_active == (lay is not None):
            return self.layout_active
        self._clear_te_tabs()
        self.layout_active = lay is not None
        self._te_layout = lay
        if lay is not None:
            self._build_te_tabs(lay)
        self._build_custom_tab(restyle=restyle)
        self.refresh_favorites()                         # dans la barre d'accès rapide de TypeEdit 13, ou la leur
        if self.layout_active:
            self.ribbon.setCurrentIndex(self._te_main_index())
        return self.layout_active

    def _te_context_title(self, key, title: str) -> str:
        """Titre d'un onglet contextuel de TypeEdit (« Rapido » : « Mise en forme »)."""
        return tr(self.TE_CONTEXT_TITLES[str(key)]) if str(key) in self.TE_CONTEXT_TITLES else title

    def _clear_te_tabs(self) -> None:
        r = self.ribbon
        self.textbar_te = None                           # ses champs partent avec l'onglet
        for i in range(r.count() - 1, -1, -1):
            w = r.widget(i)
            if w.property('te_layout'):
                r.removeTab(i)
                w.deleteLater()
        r.last_left = getattr(self, '_vd_last_left', None)
        for a in self._te_actions:
            a.deleteLater()
        self._te_actions = []
        for g in getattr(self, '_te_file_groups', []):
            r.page(r.indexOf(self.file_page)).remove_group(g)
        self._te_file_groups = []
        bar = getattr(self, 'te_quickbar', None)
        if bar is not None:
            bar.setParent(None)
            bar.deleteLater()
            self.te_quickbar = None

    def _te_main_index(self) -> int:
        """Onglet TypeEdit (celui des boutons Mode), sinon le premier."""
        r = self.ribbon
        for i in range(r.count()):
            if r.widget(i).property('te_main'):
                return i
        return next((i for i in range(r.count()) if r.isTabVisible(i)), 0)

    def _vd_tab_menus(self, names: list | None = None) -> list:
        """[(titre, [(groupe, [actions])])] des onglets de VectorDrive ; `names` (une liste) reçoit, dans le même
        ordre, (nom interne de l'onglet — '' s'il n'en a pas —, première commande d'origine de ses groupes : celle
        d'avant tout rangement) (round 1164)."""
        from PySide6.QtWidgets import QToolButton
        from ..ribbon import RibbonGroup
        r = self.ribbon
        out = []
        for i in range(r.count()):
            w = r.widget(i)
            title = r.tabText(i)
            if w.property('te_layout') or w.property('ribbon_both') or w.property('ribbon_custom') \
                    or title == getattr(self, 'text_tab_title', None):
                continue                                 # Fichier, Aide : déjà affichés tels quels
            page = w.widget() if hasattr(w, 'widget') else w
            groups = []
            for g in page.findChildren(RibbonGroup):
                acts = [b.defaultAction() for b in g.buttons()]
                if acts:
                    groups.append((g.title.text(), acts))
            if groups:
                out.append((title, groups))
                if names is not None:
                    origin = next((k for g in page.findChildren(RibbonGroup) for e, _b in g._origin
                                   if RibbonGroup._is_command(e) for k in (self._action_key(e.defaultAction()),) if k),
                                  None)
                    names.append((str(page.property('vd_tab_name') or ''), origin))
        return out

    def _build_te_tabs(self, lay) -> None:
        from PySide6.QtWidgets import QMenu
        from ..shortcuts import TE_ACTIONS
        r = self.ribbon
        A = self.A
        tab_names: list = []
        vd_menus = self._vd_tab_menus(tab_names)
        back = QAction(icon('undo'), tr('Retour'), self)
        back.setToolTip(tr('Fermer cet onglet et revenir à l\'onglet TypeEdit'))
        back.triggered.connect(self.close_te_contexts)
        back.setProperty('vd_ribbon_id', 'te_retour')
        self._te_actions.append(back)
        modes: dict = {}

        def mode(cmd):
            key = lay.modes[cmd]
            if cmd not in modes:
                t = lay.contexts.get(key)
                title = self._te_context_title(key, t.title if t else cmd)
                base = A.get(TE_ACTIONS.get(cmd, ''))
                bkey = TE_ACTIONS.get(cmd, '')
                if not (bkey.startswith('tool_') or bkey == 'text_vertical' or str(key) in self.TE_TEXT_CONTEXTS):
                    # une famille (Manipulation, Alignement, Formes, Duplication, Surface…) : ses commandes sont
                    # dans l'onglet qui s'ouvre — plus de fenêtre au pointeur ni de commande lancée en même temps
                    # (demande du 20/11) ; un outil (Point, Texte, Mesures) reste pris, comme dans TypeEdit
                    base = None
                own = str(key) in self.TE_CONTEXT_TITLES and base is not None    # Texte, Texte vertical
                a = QAction(icon(self.TE_MODE_ICONS.get(cmd, self.TE_MODE_ICONS.get(str(key), 'tools'))),
                            base.text() if own else title, self)
                a.setToolTip(title + (' — ' + base.text() if base is not None else ''))
                if base is None and bkey in A:
                    a.setProperty('vd_family_cmd', bkey)     # la commande écartée : dans l'onglet, ou au clic s'il n'y en a pas
                a.triggered.connect(lambda _=False, k=key, b=base: self.show_te_context(k, b))
                a.setProperty('vd_ribbon_id', f'te_mode:{cmd}')
                if bkey in A:
                    a.setProperty('vd_te_cmd', bkey)         # au clic droit : ses réglages, ses favoris (round 1155)
                self._te_actions.append(a)
                modes[cmd] = a
            return modes[cmd]

        def fill(page, tab, skip=frozenset()) -> int:
            n = 0
            for p in tab.panels:
                items, seen = [], set(skip)
                for c, big in p.commands:
                    if c == tab.exit_command:
                        a, big = back, True
                    elif c in lay.modes and str(lay.modes[c]) in {str(k) for k in lay.contexts}:
                        a, big = mode(c), True
                    else:
                        a = A.get(TE_ACTIONS.get(c, ''))
                        if a is A['view_3d'] or a is A['view_2d'] or a is A['view_toggle']:
                            a = None                         # 2D / 3D : le va-et-vient de la rangée des onglets
                        pal = self.PALETTES.get(TE_ACTIONS.get(c, ''))
                        if a is not None and pal is not None:
                            # une palette de TypeEdit (Manipulation, Alignement…) : ses commandes dans le groupe
                            # même, jamais un bouton qui ouvre un menu à la souris (round 1094)
                            for k in pal[1]:
                                b = A.get(k)
                                if b is not None and id(b) not in seen:
                                    seen.add(id(b))
                                    items.append((b, False))
                            continue
                    if a is not None and id(a) not in seen:
                        seen.add(id(a))
                        items.append((a, big))
                    if c == 'ID_FILE_COST' and 'proof' in A and id(A['proof']) not in seen:
                        seen.add(id(A['proof']))             # BAT à côté du devis (le Coût de TypeEdit)
                        items.append((A['proof'], True))
                if not items:
                    continue
                renamed = tab.context is not None and p.title == tab.title     # « Rapido » : « Mise en forme »
                g = page.group(self._te_context_title(tab.context, p.title) if renamed else p.title)
                for a, big in items:
                    g.add(a, big=big)
                n += 1
            return n

        pos = 0
        te_fao = te_opt = None
        file_title = r.tabText(r.indexOf(self.file_page))
        for tab in lay.tabs:
            cmds = [c for p in tab.panels for c, _b in p.commands]
            if tab.title == file_title or 'ID_FILE_COST' in cmds:   # Fichier de TypeEdit : à la suite du bandeau complet
                fp = r.page(r.indexOf(self.file_page))
                from PySide6.QtWidgets import QToolButton
                before = fp.groups()
                have = {id(b.defaultAction()) for b in fp.findChildren(QToolButton) if b.defaultAction()}
                fill(fp, tab, skip=have - {id(A['proof'])})   # rien en double ; le BAT reste près du devis
                self._te_file_groups = [g for g in fp.groups() if g not in before]
                continue
            known = sum(1 for c in cmds if c in lay.modes or TE_ACTIONS.get(c, '') in A)
            art = 'ID_GALBE_NEWGALBE' in cmds              # onglet TypeArt : la 3D de VectorDrive
            main = any(c in lay.modes for c in cmds) and not art   # onglet TypeEdit (boutons Mode) : le 2.5D
            if len(cmds) > 4 and known < len(cmds) / 4 and not art:
                continue                                 # module sans équivalent : pas d'onglet
            title = tr('CAD') if main or art else tab.title  # 2.5D et 3D : CAD, selon le mode du plan de travail
            page = r.insert_tab(pos, title)
            if main or art:
                page.setProperty('vd_cad', '3d' if art else '2d')
            if art:                                      # commandes 3D de VectorDrive, d'abord
                g = page.group(tr('Vues 3D'))
                for k in ('view_engraver', 'view_iso', 'view_yz', 'view_zx', 'place_model3d'):
                    g.add(A[k], big=False)
                g = page.group(tr('Usinage 3D'))
                for k in ('cam_paths_3d', 'cam_sim_3d', 'cam_new_relief', 'cam_new_finition', 'cam_simulate'):
                    if k in A:
                        g.add(A[k], big=k in ('cam_paths_3d', 'cam_sim_3d'))
            if not fill(page, tab) and not art:
                w = r.widget(pos)
                r.removeTab(pos)
                w.deleteLater()
                continue
            w = r.widget(pos)
            w.setProperty('te_layout', True)
            if main:
                w.setProperty('te_main', True)
            if 'ID_EDIT_OPTIONS' in cmds:                # onglet « Modifier » de TypeEdit : devient Options
                te_opt = (w, page)
            if {'ID_CREATEPATH', 'ID_LISTPATH'} & set(cmds):
                te_fao = w
                page.setProperty('vd_fao', True)         # l'onglet FAO de la disposition TypeEdit aussi
            pos += 1
        # les onglets de VectorDrive, chacun en menu
        page = r.insert_tab(pos, 'VectorDrive')
        g = page.group(tr('Onglets de VectorDrive'))
        named: dict = {}
        old: dict = {}                                   # {identifiant d'avant le round 1164 : le stable}
        counts = ({}, {})
        for (title, groups), (tab, origin) in zip(vd_menus, tab_names):
            m = QMenu(self)
            for gt, acts in groups:
                m.addSection(gt)
                for a in acts:
                    m.addAction(a)
            a = QAction(icon('ribbon'), title, self)
            a.setMenu(m)
            # son identifiant (taille et place au clic droit, round 1155) : le nom interne de son onglet (round 1164 ;
            # avant : sa première commande, qui changeait si on rangeait l'onglet autrement) — le même d'une langue,
            # d'un rangement et d'un lancement à l'autre ; un onglet sans nom : sa première commande, comme avant
            first = next((k for k in (self._action_key(x) for _gt, acts in groups for x in acts) if k), title)
            ident = '@' + tab if tab else first
            named[ident] = named.get(ident, 0) + 1
            vid = f'te_onglet:{ident}' + (f'#{named[ident]}' if named[ident] > 1 else '')
            a.setProperty('vd_ribbon_id', vid)
            for n, was in zip(counts, (first, origin)):  # l'identifiant d'avant (première commande affichée, ou
                if tab and was:                          # d'origine) : relu sous le stable (`button_layout`)
                    n[was] = n.get(was, 0) + 1
                    k = f'te_onglet:{was}' + (f'#{n[was]}' if n[was] > 1 else '')
                    if k != vid:
                        old.setdefault(k, vid)
            self._te_actions.append(a)
            g.add(a)
        self._te_onglet_old = old
        vd_tab = r.widget(pos)
        vd_tab.setProperty('te_layout', True)
        if te_fao is not None:                           # FAO le dernier des onglets de gauche
            r.tabBar().moveTab(r.indexOf(vd_tab), r.indexOf(te_fao))
            r.last_left = te_fao
            self._te_machines(te_fao.widget())           # les machines et leurs commandes, comme dans les rubans FAO
        if te_opt is not None:                           # Modifier → Options, tout à droite
            from ..options import PAGES
            w, page = te_opt
            g = page.group(tr('Options'), at_start=True)
            for slug, _icon in PAGES.values():
                g.add(A[f'options_{slug}'], big=slug in ('general', 'apparence', 'fao'))
            r.setTabText(r.indexOf(w), tr('Options'))
            r.set_right(r.indexOf(w), rank=0)
        r.tabBar().moveTab(r.indexOf(self.file_page), 0)  # Fichier de VectorDrive, le premier
        self._build_te_quickbar(lay, mode)
        # onglets contextuels (cachés : ouverts par les boutons Mode / Opérations)
        for key, tab in lay.contexts.items():
            idx = r.count()
            page = r.insert_tab(idx, self._te_context_title(key, tab.title))
            w = r.widget(idx)
            w.setProperty('te_layout', True)
            w.setProperty('te_context', str(key))
            if not fill(page, tab):
                r.removeTab(idx)
                w.deleteLater()
                for m, a in modes.items():               # sans onglet : le bouton Mode lance sa commande, comme avant
                    k = a.property('vd_family_cmd')
                    if str(lay.modes[m]) == str(key) and k in A:
                        a.triggered.disconnect()
                        a.triggered.connect(lambda _=False, kk=key, b=A[k]: self.show_te_context(kk, b))
                continue
            extra = [A[k] for k in self.TE_CONTEXT_EXTRA.get(str(key), ()) if k in A]
            pal = [A[k] for m, ck in lay.modes.items() if str(ck) == str(key)
                   for k in self.PALETTES.get(TE_ACTIONS.get(m, ''), ('', ()))[1] if k in A]
            pal += [A[k] for m, ck in lay.modes.items() if str(ck) == str(key)    # la commande de la famille
                    for k in (TE_ACTIONS.get(m, ''),)                       # (Dupliquer, Enveloppe…) : plus lancée
                    if k in A and k not in self.PALETTES and m in modes    # au clic, elle est dans son onglet
                    and modes[m].property('vd_family_cmd') == k]
            if extra and page.groups():
                acts = {gr: [getattr(b, 'defaultAction', lambda: None)() for b, _big in gr._entries]
                        for gr in page.groups()}
                # le groupe du titre de l'onglet (Manipulation), sinon le premier qui n'est pas celui de Retour
                g = next((gr for gr in acts if gr.title.text() == tab.title and back not in acts[gr]),
                         next((gr for gr in acts if back not in acts[gr]), None))
                have = {id(a) for v in acts.values() for a in v if a is not None}
                for a in extra if g is not None else ():
                    if id(a) not in have:
                        g.add(a, big=False)
            if pal and page.groups():                    # la palette de la famille : ce qui manque à l'onglet
                have = {id(getattr(b, 'defaultAction', lambda: None)()) for gr in page.groups()
                        for b, _big in gr._entries}
                more = [a for a in dict.fromkeys(pal) if id(a) not in have]
                if more:
                    g = page.group(tr('VectorDrive'))
                    for a in more:
                        g.add(a, big=False)
            if str(key) in self.TE_TEXT_CONTEXTS and getattr(self, 'textbar_te', None) is None:
                from ..textbar import TextFormat
                self.textbar_te = TextFormat(self, page, compact=True)     # police, hauteur, …, préréglages
            r.setTabVisible(idx, False)
        r.finalize()

    def _build_te_quickbar(self, lay, mode) -> None:
        """Barre d'accès rapide de TypeEdit 13 (celle de l'utilisateur, lue
        dans CONFIG/QATSettings_TE.INI), au-dessus ou au-dessous du ruban."""
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QToolBar
        from ..shortcuts import TE_ACTIONS
        self.te_quickbar = None
        if not lay.quick:
            return
        bar = QToolBar(tr('Accès rapide'))
        bar.setObjectName('teQuickBar')
        bar.setIconSize(QSize(20, 20))
        bar.setMovable(False)
        seen = set()
        for c in lay.quick:
            a = None
            if c in lay.modes and str(lay.modes[c]) in {str(k) for k in lay.contexts}:
                a = mode(c)
            elif c in self.TE_QUICK_CONTEXTS and self.TE_QUICK_CONTEXTS[c] in {str(k) for k in lay.contexts}:
                src = next((m for m, k in lay.modes.items() if str(k) == self.TE_QUICK_CONTEXTS[c]), None)
                a = mode(src) if src else None
            else:
                a = self.A.get(TE_ACTIONS.get(c, ''))
            if a is None or id(a) in seen:
                continue
            seen.add(id(a))
            bar.addAction(a)
        if not bar.actions():
            bar.deleteLater()
            return
        holder = self.menuWidget()
        box = holder.layout() if holder is not None else None
        if box is None:
            bar.deleteLater()
            return
        top = max(0, box.indexOf(self.doc_bar) + 1) if getattr(self, 'doc_bar', None) is not None else 0
        box.insertWidget(top if lay.quick_on_top else box.count(), bar)       # au-dessus du ruban
        self.te_quickbar = bar

    def show_te_context(self, key, action=None) -> None:
        """Bouton Mode / Opérations de TypeEdit : son onglet contextuel paraît
        (les autres se ferment) ; la commande liée, s'il y en a une, part."""
        r = self.ribbon
        self._te_ctx_from = r.currentIndex()             # d'où l'on vient (Mode Point : l'onglet qui revient)
        target = -1
        for i in range(r.count()):
            k = r.widget(i).property('te_context')
            if k:
                r.setTabVisible(i, k == str(key))
                if k == str(key):
                    target = i
        if target >= 0:
            r.setCurrentIndex(target)
        if str(key) in self.TE_TEXT_CONTEXTS and getattr(self, 'textbar_te', None) is not None:
            self.textbar_te.refresh()                    # sans sélection : les valeurs des nouveaux textes
        if action is not None:
            action.trigger()

    def close_te_contexts(self) -> None:
        r = self.ribbon
        for i in range(r.count()):
            if r.widget(i).property('te_context'):
                r.setTabVisible(i, False)
        r.setCurrentIndex(self._te_main_index())
        if 'tool_select' in self.A:
            self.A['tool_select'].trigger()

    def ribbon_editor(self, exec_dialog: bool = True):
        from ..ribbon_editor import RibbonEditor
        dlg = RibbonEditor(self)
        if exec_dialog and dlg.exec():
            self._build_custom_tab()
        return dlg

    def move_button_mode(self, key: str, to_simple: bool) -> None:
        """Le bouton de la commande `key` montré aussi en mode simple, ou réservé au mode expert (clic droit)."""
        from .. import modes
        modes.move(self.settings, key, to_simple, self._plugin_action_keys())
        self.set_ui_mode(self.ui_mode(), announce=False)
        name = self.A[key].text().replace('&', '') if key in self.A else key
        self.statusBar().showMessage((tr('« {0} » : montré aussi en mode simple') if to_simple
                                      else tr('« {0} » : réservé au mode expert')).format(name), 6000)

    #: réglage : les commandes des favoris (barre du haut), dans l'ordre
    FAV_KEY = 'ruban/favoris'

    def _stored_favorites(self) -> list:
        """Les clés retenues, celles d'une commande absente aujourd'hui comprises (un plugin pas chargé)."""
        v = self.settings.value(self.FAV_KEY, [])
        if isinstance(v, str):                           # une seule : QSettings la rend seule
            v = [v] if v else []
        out = []
        for k in v or []:
            if str(k) and str(k) not in out:
                out.append(str(k))
        return out

    def favorite_keys(self) -> list:
        """Les commandes des favoris (clés de `self.A`, ou boutons Mode de TypeEdit 13 : `favorite_action`), dans
        l'ordre où elles ont été ajoutées."""
        return [k for k in self._stored_favorites() if self.favorite_action(k) is not None]

    def favorite_action(self, key: str):
        """La commande d'un favori : celle de `self.A` ; un bouton Mode de TypeEdit 13 (`te_mode:<commande>`,
        round 1164) : ce bouton même dans sa disposition (il ouvre son onglet, comme dans le ruban), ailleurs la
        commande de VectorDrive d'où il vient ; None si elle n'existe pas aujourd'hui."""
        key = str(key)
        if key in self.A:
            return self.A[key]
        if not key.startswith('te_mode:'):
            return None
        a = next((x for x in self._te_actions if x.property('vd_ribbon_id') == key), None)
        if a is not None:
            return a
        from ..shortcuts import TE_ACTIONS
        return self.A.get(TE_ACTIONS.get(key[len('te_mode:'):], ''))

    def _favorite_twin(self, key: str, act, keys: list | None = None) -> bool:
        """`act` (le favori `key` à ajouter aux favoris `keys`, d'office ceux retenus) serait-il un doublon (round
        1164) : la même commande déjà favorite sous une autre clé, ou, dans la barre d'accès rapide de TypeEdit 13,
        un bouton Mode d'outil et la commande qu'il prend (`_mode_tool` : Texte et l'outil Texte) ? Une commande que
        cette barre a déjà telle quelle n'en est pas un (rien ne s'ajoute à l'écran), ni un bouton Mode de famille à
        côté de sa commande (lui ouvre son onglet, elle se lance)."""
        keys = self._stored_favorites() if keys is None else keys
        others = [a for a in (self.favorite_action(k) for k in keys if k != key) if a is not None]
        if any(a is act for a in others):
            return True
        te = getattr(self, 'te_quickbar', None)
        if te is None:
            return False
        added = {id(a) for a in getattr(self, '_fav_added', ())}
        near = others + [a for a in te.actions() if id(a) not in added]       # (de TypeEdit, et les favoris)
        tool = self._mode_tool(act)
        return any((tool is not None and a is tool) or self._mode_tool(a) is act for a in near)

    def _save_favorites(self, keys: list) -> None:
        if keys:
            self.settings.setValue(self.FAV_KEY, list(keys))
        else:
            self.settings.remove(self.FAV_KEY)
        self.refresh_favorites()

    def add_favorite(self, key: str) -> bool:
        """La commande `key` au bout des favoris (barre du haut) ; False si elle y est déjà ou n'existe pas."""
        keys = self._stored_favorites()
        act = self.favorite_action(key)
        if act is None or key in keys:
            return False
        name = act.text().replace('&', '').replace('\n', ' ')
        if self._favorite_twin(key, act):                # déjà là par un autre chemin : pas deux fois (round 1164)
            self.statusBar().showMessage(tr('« {0} » : déjà dans la barre, pas ajouté une seconde fois').format(name),
                                         6000)
            return False
        self._save_favorites(keys + [key])
        self.statusBar().showMessage(tr('« {0} » : ajouté aux favoris (barre du haut)').format(name), 6000)
        return True

    def remove_favorite(self, key: str) -> bool:
        keys = self._stored_favorites()
        if key not in keys:
            return False
        self._save_favorites([k for k in keys if k != key])
        act = self.favorite_action(key)
        self.statusBar().showMessage(tr('« {0} » : retiré des favoris').format(
            act.text().replace('&', '').replace('\n', ' ') if act is not None else key), 6000)
        return True

    def move_favorite(self, key: str, before: str | None = None) -> bool:
        """Le favori `key` rangé juste avant le favori `before` (None : au bout) ; l'ordre est retenu. False s'il ne
        bouge pas."""
        keys = self._stored_favorites()
        if key not in keys or key == before:
            return False
        rest = [k for k in keys if k != key]
        at = rest.index(before) if before in rest else len(rest)
        new = rest[:at] + [key] + rest[at:]
        if new == keys:
            return False
        self._save_favorites(new)
        return True

    def favorite_labels(self, on: bool) -> None:
        """Les libellés à côté des icônes des favoris (toute la barre), ou les icônes seules ; retenu."""
        from .. import fav_bar
        fav_bar.set_labels(self, bool(on))

    def arrange_favorites(self, on: bool) -> None:
        """Le mode d'agencement des favoris : on les range en les glissant à la souris ; un appui ne lance plus leur
        commande tant qu'il dure."""
        from .. import fav_bar
        self._fav_arranging = bool(on)
        fav_bar.decorate(self)
        if getattr(self, '_fav_arranging', False):
            msg = tr('Agencement des favoris : glissez les boutons pour les ranger ; « Terminer l’agencement » au bout de la barre pour finir')
            self.statusBar().showMessage(msg, 8000)
        else:
            self.statusBar().clearMessage()

    def _release_favorites(self) -> None:
        """À la fermeture : la barre des favoris (ou celle d'accès rapide de TypeEdit 13) rend les commandes de la
        fenêtre. Détruite en même temps qu'elles, elle faisait planter Python une fois sur trois environ (fin des
        essais, fin de l'application). Les favoris retenus ne changent pas."""
        from shiboken6 import isValid
        old = getattr(self, '_fav_arranger', None)
        if old is not None:
            old.close()
            self._fav_arranger = None
        self._fav_arranging = False
        bar = getattr(self, 'fav_bar', None)
        if bar is not None and isValid(bar):
            bar.clear()
        host = getattr(self, '_fav_host', None)
        if host is not None and isValid(host):
            for a in getattr(self, '_fav_added', ()):
                if isValid(a):
                    host.removeAction(a)
        self._fav_added = []
        self._fav_host = None

    def favorites_dialog(self, exec_dialog: bool = True):
        """Les favoris (demande du 19/11 : « comment ajouter retirer changer l'ordre ») : une fenêtre pour les
        ajouter (toutes les commandes, avec recherche), les retirer, les ranger, et les libellés ; OK les retient."""
        from ..fav_dialog import FavoritesDialog
        dlg = FavoritesDialog(self)
        if exec_dialog:
            if dlg.exec():
                dlg.apply()
            dlg.deleteLater()
        return dlg

    def _fav_bar_menu(self, pos, exec_menu: bool = True):
        """Clic droit sur la barre des favoris (hors d'un bouton) : les gérer, leurs libellés, les agencer."""
        from .. import fav_bar
        m = QMenu(self)
        m.addAction(icon('star'), tr('Gérer les favoris…'), lambda: self.favorites_dialog())
        if self.favorite_keys():
            a = m.addAction(tr('Afficher les libellés'))
            a.setCheckable(True)
            a.setChecked(fav_bar.labels_on(self.settings))
            a.toggled.connect(self.favorite_labels)
            a = m.addAction(tr('Agencer les favoris à la souris'))
            a.setCheckable(True)
            a.setChecked(bool(getattr(self, '_fav_arranging', False)))
            a.toggled.connect(self.arrange_favorites)
        if exec_menu:
            m.exec(pos)
            m.deleteLater()
        return m

    def _is_favorite_button(self, button) -> bool:
        """Un bouton des favoris : de leur barre, ou ajouté par eux à la barre d'accès rapide de TypeEdit 13."""
        bar = button.parentWidget()
        if bar is None:
            return False
        if bar is getattr(self, 'fav_bar', None):
            return True
        return bar is getattr(self, 'te_quickbar', None) and (
            any(a is button.defaultAction() for a in getattr(self, '_fav_added', ()))
            or self._favorite_key(button.defaultAction()) in self.favorite_keys())  # déjà là de TypeEdit

    def refresh_favorites(self):
        """Les favoris : à la suite de la barre d'accès rapide de TypeEdit 13 si elle est là, sinon dans leur barre,
        tout en haut (au-dessus du ruban, la première rangée en plein écran) ; sans favoris, pas de barre. Rend la
        barre qui les porte (ou None). Libellés et agencement en cours reposés ensuite (`fav_bar.decorate`), et le
        champ de recherche au bout de cette barre, ou de la barre d'accès rapide de TypeEdit 13 ; sans barre, dans la
        rangée des onglets du ruban (`fav_search`)."""
        from .. import fav_bar, fav_search
        host = self._fill_favorites()
        fav_bar.decorate(self)
        fav_search.place(self)                           # le champ de recherche au bout de la barre (round 1175)
        if not getattr(self, '_fav_quit_hooked', False):  # sortie sans fermeture (mise à jour, mesure) : rendues aussi
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self._release_favorites)
                self._fav_quit_hooked = True
        return host

    def _fill_favorites(self):
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QToolBar
        from shiboken6 import isValid
        keys = self.favorite_keys()
        te = getattr(self, 'te_quickbar', None)
        old = getattr(self, '_fav_host', None)
        if old is not None and isValid(old):
            for a in getattr(self, '_fav_added', ()):
                if isValid(a):
                    old.removeAction(a)
                    if a.isSeparator():                  # le leur : défait
                        a.deleteLater()
        self._fav_added = []
        self._fav_host = None
        bar = getattr(self, 'fav_bar', None)
        if bar is not None and (te is not None or not keys or not isValid(bar)):
            if isValid(bar):
                bar.setParent(None)
                bar.deleteLater()
            self.fav_bar = bar = None
        if not keys:
            return None
        if te is not None:                               # à la suite de celle de TypeEdit 13 (rien en double)
            shown = te.actions()
            have = {id(a) for a in shown}
            twins = {id(t) for t in map(self._mode_tool, shown) if t is not None}
            new = []
            for k in keys:                               # ni deux fois la même commande, ni la commande d'un bouton
                a = self.favorite_action(k)              # Mode d'outil déjà là, ni l'inverse (round 1164 ; retenus
                origin = self._mode_tool(a)              # avant)
                if id(a) in have or id(a) in twins or (origin is not None and id(origin) in have):
                    continue
                have.add(id(a))
                if origin is not None:
                    twins.add(id(origin))
                new.append(a)
            if new:                                      # un séparateur seulement s'il y a quelque chose après
                self._fav_added.append(te.addSeparator())
            for a in new:
                te.addAction(a)
                self._fav_added.append(a)
            self._fav_host = te
            return te
        if bar is None:
            holder = self.menuWidget()
            box = holder.layout() if holder is not None else None
            if box is None:
                return None
            bar = QToolBar(tr('Favoris'))
            bar.setObjectName('favBar')
            bar.setIconSize(QSize(20, 20))
            bar.setMovable(False)
            bar.setToolTip(tr('Favoris : clic droit sur un bouton du ruban pour l\'y ajouter ou l\'en retirer ; clic '
                              'droit sur la barre : Gérer les favoris…'))
            box.insertWidget(0, bar)                     # tout en haut, au-dessus du ruban
            self.fav_bar = bar
        else:
            bar.clear()
        seen = set()
        for k in keys:
            a = self.favorite_action(k)
            if id(a) not in seen:                        # la même commande sous deux clés : une fois (round 1164)
                seen.add(id(a))
                bar.addAction(a)
        return bar
