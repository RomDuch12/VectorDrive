"""Round rcol4 (campagne du 09/12 : « invest debug improve ») — colonnes, panneaux, onglets, piles : invariants sous
suites aléatoires. Quatre défauts trouvés par le banc (`Bench`, plus bas), chacun réduit à sa plus courte suite :
1. « FAO : opérations » montré dans la colonne de la palette (l'œil d'une colonne, le tableau, « Seul à … »), la FAO
   fermée : il restait derrière l'onglet de la palette ;
2. un onglet groupe créé dans une colonne cachée (« Groupes › Nouveau groupe ») : la colonne remontrée avait deux
   groupes d'onglets l'un sur l'autre ;
3. F2, Dimensions dans un onglet groupe derrière l'onglet d'un voisin : le groupe restait derrière ;
4. « Au-dessus de / Au-dessous de » un panneau de son propre groupe (changer de place dans le groupe), le groupe
   derrière un autre onglet : il y restait.
Et une suite aléatoire courte à graine fixe : après chaque opération, aucun panneau perdu, un onglet par panneau
montré, aucun groupe vide, le panneau demandé devant, la disposition remise identique, les menus (construits, jamais
ouverts) cohérents, aucune exception.

Les menus ne sont jamais ouverts (`QMenu.exec`) : leurs actions, prises dans le menu construit, sont déclenchées."""
import os
import random
import shutil
import sys
import tempfile
import traceback
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QDockWidget, QMenu, QTabBar  # noqa: E402
from shiboken6 import isValid  # noqa: E402

from tests import test_round1204 as r1204  # noqa: E402  (son banc : la machine d'essai, `forget`, `pump`)
from vectordrive import plugins  # noqa: E402
from vectordrive.ui import columns as C  # noqa: E402

app = r1204.app
pump = r1204.pump
SIDES = C.SIDES
NONE = Qt.DockWidgetArea.NoDockWidgetArea
CORE = ('dims', 'layers', 'symbols', 'fao', 'fao_liste', 'programme', 'programme_texte', 'polices', 'accrochages',
        'historique', 'assistant', 'couleur', 'formes', 'modeles_fao')
#: les panneaux que les suites manient (le texte du programme suit la fenêtre Programme)
NAMES = ('dims', 'layers', 'symbols', 'fao', 'fao_liste', 'programme', 'polices', 'accrochages', 'historique',
         'couleur', 'formes', 'modeles_fao', 'assistant')
ERRORS: list = []                                        # exceptions des fonctions appelées par Qt (suite aléatoire)
BEFORE_FRONT = 'avant : « FAO : opérations » demandé restait derrière l’onglet de la palette'
BEFORE_TWO = 'avant : deux groupes d’onglets l’un sur l’autre dans la colonne remontrée'
BEFORE_F2 = 'avant : F2 laissait l’onglet groupe de Dimensions derrière l’onglet d’un voisin'
BEFORE_ORDER = 'avant : le groupe restait derrière un autre onglet quand un panneau y changeait de place'
#: la suite aléatoire gardée : graine et longueur (moins de 20 s ; l'arbre d'avant y échoue avant la fin)
SEED, COUNT = 4, 150


class Bench:
    """Une fenêtre principale et ses réglages ; `machine` : la machine d'essai (parties de la fenêtre Programme, un
    panneau ancré à elle)."""

    def __init__(self, machine=False, size=(1700, 950)):
        self.machine, self.size = machine, size
        self.w = self.c = None
        self.session = tempfile.mkdtemp(prefix='banc_session_')
        self._saved = None
        r1204.forget()
        from vectordrive.portable import settings
        st = settings()
        st.setValue(C.F2_KEY, 'onglet')
        st.setValue('fenetre/plein_ecran', False)
        st.setValue('fao/panneaux_onglet', True)
        st.sync()
        if machine:
            r = plugins.REGISTRY
            self._saved = (dict(r.posts), list(r.post_providers), list(r.actions), list(r.panels),
                           list(r.post_hooks), dict(r.post_exports))
            api = plugins.Api(r, plugins.PluginInfo('essai', 'essai'))
            api.add_post('essai_col', 'Machine d’essai', r1204.writer)
            api.add_panel('essai_params', 'ESSAI — Paramètres programme', r1204.part('paramètres', 300),
                          posts=('essai_col',), host='programme')
            api.add_panel('essai_ops', 'ESSAI — Opérations', r1204.part('opérations'), posts=('essai_col',),
                          host='programme')
            api.add_panel('essai_dock', 'ESSAI — Panneau machine', r1204.part('machine'), posts=('essai_col',),
                          area='droite')
        self.open(first=True)

    def open(self, first=False):
        from vectordrive.ui.main_window import MainWindow
        w = self.w = MainWindow()
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        w.start_session(self.session)                    # comme au lancement : la session de la fenêtre d'avant
        if first:
            w.resize(*self.size)
            w.show()
        else:
            w.show_at_start(True)
            w.resize(*self.size)
        pump(12)
        w.restore_session()
        pump(12)
        self.c = w.columns
        self.default_post = w.cam_panel.post_key()

    def close(self):
        w = self.w
        if w is None:
            return
        for p in list(self.c._panels.values()):
            try:
                p.close()
            except RuntimeError:
                pass
        w.modified = False
        for t in getattr(w, 'docs', []):
            t.modified = False
        w.settings.sync()
        w.close()
        w.deleteLater()
        pump()
        self.w = self.c = None

    def end(self):
        self.close()
        if self._saved is not None:
            r = plugins.REGISTRY
            r.posts, r.post_providers, r.actions, r.panels, r.post_hooks, r.post_exports = self._saved
        r1204.forget()
        shutil.rmtree(self.session, ignore_errors=True)

    def dock(self, name):
        d = self.w.findChild(QDockWidget, name)
        return d if d is not None and any(d is x for x in self.c.docks()) else None

    def names(self):
        """Les panneaux maniables du moment (ceux de la machine d'essai, les onglets groupes compris)."""
        out = [n for n in NAMES if self.dock(n) is not None]
        out += [d.objectName() for d in self.c.docks() if d.objectName().startswith(('plugin_', C.GROUP_PREFIX))]
        return out


# --- l'état lu -----------------------------------------------------------------------------------------------
def tabs_of(c, dock):
    """Le rang de l'onglet de `dock` dans sa barre, -1 sans onglet."""
    _bar, i = c._bar_of(dock)
    return i


def snapshot(h, skip=()):
    """La disposition, comparable d'un moment à l'autre : par colonne les blocs de haut en bas (les noms dans l'ordre
    des onglets, celui de devant), les groupes (leurs panneaux, les montrés), les détachés, les masqués."""
    c = h.c
    out = {'groupes': {}, 'detaches': [], 'masques': []}
    for side in SIDES:
        blocks = []
        for b in c.blocks(side):
            b = [d for d in b if d.objectName() not in skip]
            if not b:
                continue
            names = [d.objectName() for d in sorted(b, key=lambda d: tabs_of(c, d))]
            front = [d.objectName() for d in b if c.in_front(d)]
            blocks.append({'onglets': names, 'devant': sorted(front)})
        out[side] = blocks
    for g in c.groups():
        out['groupes'][g.objectName()] = {
            'panneaux': [m.objectName() for m in c.members(g)],
            'montres': [m.objectName() for m in c.members(g) if not m.isHidden()],
            'cote': c.side(g), 'masque': g.isHidden()}
    for d in c.docks():
        if d.objectName() in skip or c.group_of(d) is not None:
            continue
        if d.isHidden():
            out['masques'].append(d.objectName())
        elif d.isFloating():
            out['detaches'].append(d.objectName())
    out['masques'].sort()
    out['detaches'].sort()
    return out


def where(h):
    """{nom : (colonne, masqué, détaché, groupe)} de chaque panneau."""
    c = h.c
    return {d.objectName(): (c.side(d), d.isHidden(), d.isFloating(),
                             getattr(c.group_of(d), 'objectName', lambda: None)()) for d in c.docks()}


def shown_front(c, d) -> bool:
    """`d` est-il montré et devant (dans un onglet groupe : le groupe devant, lui montré) ?"""
    g = c.group_of(d)
    if g is not None:
        return not g.isHidden() and c.in_front(g) and not d.isHidden() and d.isVisible()
    return c.in_front(d)


# --- les invariants -------------------------------------------------------------------------------------------
def invariants(h) -> list:
    """Les écarts de la disposition du moment (liste de textes ; vide : tout tient)."""
    c, w = h.c, h.w
    bad = []
    docks = c.docks()
    by = {}
    for d in docks:
        if not isValid(d):
            bad.append('I1 panneau détruit resté dans la liste')
            continue
        if d.objectName() in by:
            bad.append(f'I1 deux panneaux du nom {d.objectName()}')
        by[d.objectName()] = d
    for n in CORE:
        if n not in by:
            bad.append(f'I1 panneau perdu : {n}')
    for d in w.findChildren(QDockWidget):
        if not any(d is x for x in docks):
            bad.append(f'I1 panneau hors de la liste des colonnes : {d.objectName()} '
                       f'(caché {d.isHidden()}, parent {type(d.parentWidget()).__name__})')
    count = {}
    for g in c.groups():
        ms = c.members(g)
        if len(ms) < 2:
            bad.append(f'I3 groupe {g.objectName()} réduit à {len(ms)} panneau(x)')
        body = g.widget()
        inside = [body.widget(i) for i in range(body.count()) if isinstance(body.widget(i), QDockWidget)]
        if [id(m) for m in inside] != [id(m) for m in ms]:
            bad.append(f'I1 groupe {g.objectName()} : contenu {[m.objectName() for m in inside]} ≠ liste '
                       f'{[m.objectName() for m in ms]}')
        for m in ms:
            count[id(m)] = count.get(id(m), 0) + 1
            if c.is_group(m):
                bad.append(f'I1 un groupe dans le groupe {g.objectName()}')
            if c.group_of(m) is not g:
                bad.append(f'I1 {m.objectName()} listé dans {g.objectName()} sans y être')
        if not g.isHidden() and not g.isFloating() and not any(not m.isHidden() for m in ms):
            bad.append(f'I3 onglet groupe {g.objectName()} montré, vide (tous ses panneaux cachés)')
        if g.isFloating() and not g.isHidden():
            bad.append(f'I3 onglet groupe {g.objectName()} détaché')
    for d in docks:
        if not isValid(d):
            continue
        name = d.objectName()
        if count.get(id(d), 0) > 1:
            bad.append(f'I1 {name} dans {count[id(d)]} groupes')
        g = c.group_of(d)
        if getattr(d, '_vd_in_group', None) is not None and g is None:
            bad.append(f'I1 {name} : groupe noté mais plus dedans')
        if g is not None:
            if d.parentWidget() is not g.widget():
                bad.append(f'I1 {name} du groupe {g.objectName()} hors de son contenu')
            if w.dockWidgetArea(d) != NONE:
                bad.append(f'I1 {name} du groupe {g.objectName()} aussi dans la fenêtre')
            continue
        if d.parentWidget() is not w:
            bad.append(f'I1 {name} hors de la fenêtre (parent {type(d.parentWidget()).__name__})')
            continue
        if d.isHidden():
            continue
        if d.isFloating():
            ov = c.overlay(d, create=False)
            if c.is_group(d):
                continue
            if not (ov is not None and ov.active) and c.state(d)[0] != 'detache':
                bad.append(f'I1 {name} détaché mais état {c.state(d)[0]}')
            continue
        if w.dockWidgetArea(d) == NONE:
            bad.append(f'I3 {name} montré, sans place dans la fenêtre (ni colonne, ni détaché)')
        elif c.side(d) is None:
            bad.append(f'I1 {name} montré hors des colonnes (en haut ou en bas)')
    # I2 : un onglet par panneau montré d'un groupe d'onglets, et inversement
    seen = {}
    for bar in w.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly):
        if bar.isHidden() or not bar.geometry().intersects(w.rect()):   # (une barre de réserve de Qt : hors champ)
            continue
        for i in range(bar.count()):
            d = c.dock_at(bar, i)
            if d is None:
                bad.append(f'I2 onglet orphelin « {bar.tabText(i)} »')
                continue
            if d.isHidden():
                bad.append(f'I2 onglet d’un panneau masqué : {d.objectName()}')
            seen[id(d)] = seen.get(id(d), 0) + 1
    for d in docks:
        if not isValid(d) or d.isHidden() or d.isFloating() or d.parentWidget() is not w:
            continue
        mates = [m for m in w.tabifiedDockWidgets(d) if not m.isHidden()]
        n = seen.get(id(d), 0)
        if mates and n != 1:
            bad.append(f'I2 {d.objectName()} : {n} onglet(s) avec {[m.objectName() for m in mates]}')
        if not mates and n:
            bad.append(f'I2 {d.objectName()} seul dans son bloc mais {n} onglet(s)')
        kind = c.state(d)[0]
        if kind == 'hors':
            bad.append(f'I2 {d.objectName()} montré hors des onglets de sa colonne (état « hors »)')
    # un seul groupe d'onglets par colonne (les piles choisies, la fenêtre Programme et son texte à part)
    placed = c.placed() | c.chosen() | c.split_names()
    for side in SIDES:
        blocks = c.blocks(side)
        loose = [b for b in blocks
                 if not any(m.objectName() in C.NOT_PARTNERS or m.objectName() in placed for m in b)]
        if len(loose) > 1:
            bad.append(f'I2 colonne {side} : {len(loose)} blocs hors de toute pile '
                       f'{[[m.objectName() for m in b] for b in loose]}')
    # I3 : rien de montré sans parent, hors de la fenêtre
    for t in app.topLevelWidgets():
        if t is w or not t.isVisible():
            continue
        if t.parentWidget() is not None and t.parentWidget().window() is not w:
            continue                                     # (d’une fenêtre d’avant, pas encore détruite)
        if isinstance(t, QDockWidget):
            if not any(t is x for x in docks):
                bad.append(f'I3 panneau montré hors de la liste : {t.objectName()}')
            continue
        kind = type(t).__name__
        if kind in ('ColumnPanel', 'Overlay', 'QMenu', 'HistoryHud', 'QToolTip', 'QTipLabel'):
            continue
        if isinstance(t, (QTabBar,)) or (kind == 'QWidget' and t.parent() is None and not t.windowTitle()):
            bad.append(f'I3 widget sans parent montré : {kind} {t.objectName()}')
    # les boutons de colonne disent ce qui est montré
    for side, key in zip(SIDES, ('col_left', 'col_right')):
        if w.A[key].isChecked() != c.shown(side):
            bad.append(f'I6 bouton de la colonne {side} coché {w.A[key].isChecked()} ≠ montrée {c.shown(side)}')
    return bad


def sub(m, name):
    return next((a.menu() for a in m.actions() if a.menu() is not None and a.menu().objectName() == name), None)


def act(m, name):
    return next((a for a in m.actions() if a.objectName() == name), None)


def menu_check(h, d) -> list:
    """Le menu du clic droit de `d` (construit, jamais ouvert) : cohérent avec son état."""
    c = h.c
    bad = []
    name = d.objectName()
    m = c.menu(d, table=False)
    try:
        kind, other = c.state(d)
        acts = {s: act(m, f'seul_{s}') for s in SIDES}
        mask = act(m, 'masquer')
        if mask is None or None in acts.values():
            return [f'I6 menu de {name} : entrée manquante']
        for s in SIDES:
            if acts[s].isChecked() != (kind == s):
                bad.append(f'I6 menu de {name} : « seul {s} » coché {acts[s].isChecked()}, état {kind}')
        if mask.isChecked() != (kind == 'masque') or mask.isEnabled() == (kind == 'masque'):
            bad.append(f'I6 menu de {name} : « Masquer » coché {mask.isChecked()} actif {mask.isEnabled()}, '
                       f'état {kind}')
        if sum(a.isChecked() for a in (*acts.values(), mask)) > 1:
            bad.append(f'I6 menu de {name} : deux états cochés')
        titles = {C.full_title(x): x for x in c.docks()}
        for key in ('au_dessus_de', 'au_dessous_de'):
            s = sub(m, key)
            if s is None:
                bad.append(f'I6 menu de {name} : pas de « {key} »')
                continue
            if s.menuAction().isEnabled() != bool(s.actions()):
                bad.append(f'I6 menu de {name} : « {key} » actif {s.menuAction().isEnabled()} pour '
                           f'{len(s.actions())} entrée(s)')
            if (c._datron(d) or c.is_group(d)) and s.actions():
                bad.append(f'I6 menu de {name} : « {key} » proposé')
            for a in s.actions():
                o = titles.get(a.text())
                if o is None:
                    bad.append(f'I6 menu de {name} : « {key} › {a.text()} » inconnu')
                elif o is d or o.isHidden() or c.is_group(o) or o.objectName() in C.NOT_PARTNERS:
                    bad.append(f'I6 menu de {name} : « {key} › {o.objectName()} » (lui-même, masqué, groupe…)')
                elif c.group_of(o) is not None and (c.group_of(o).isHidden()):
                    bad.append(f'I6 menu de {name} : « {key} › {o.objectName()} » d’un groupe masqué')
        g = c.group_of(d)
        leave, undo = act(m, 'sortir_du_groupe'), act(m, 'defaire_groupe')
        if (leave is not None) != (g is not None):
            bad.append(f'I6 menu de {name} : « Sortir du groupe » {leave is not None}, dans un groupe {g is not None}')
        if (undo is not None) != (g is not None or c.is_group(d)):
            bad.append(f'I6 menu de {name} : « Défaire le groupe » {undo is not None}')
        if g is not None and kind == 'groupe':
            ms = c.members(g)
            i = next(k for k, x in enumerate(ms) if x is d)
            for key, o in (('au_dessus_de', ms[i + 1] if i + 1 < len(ms) else None),
                           ('au_dessous_de', ms[i - 1] if i else None)):
                s = sub(m, key)
                marked = [titles.get(a.text()) for a in (s.actions() if s is not None else ()) if a.isChecked()]
                want = [o] if o is not None and not o.isHidden() else []
                if [id(x) for x in marked] != [id(x) for x in want]:
                    bad.append(f'I6 menu de {name} : « {key} » coche {[x.objectName() for x in marked if x]} '
                               f'au lieu de {[x.objectName() for x in want]}')
        texts = [a.text() for a in m.actions()]
        from vectordrive.i18n import tr
        if (tr('Ancrer') in texts) != d.isFloating():
            bad.append(f'I6 menu de {name} : « Ancrer » {tr("Ancrer") in texts}, détaché {d.isFloating()}')
    finally:
        m.deleteLater()
    return bad


def rows_check(h, side) -> list:
    """Le tableau des panneaux : une ligne par panneau, une place cochée, celle de son état."""
    c = h.c
    bad = []
    rows = C.PanelRows(c, side)
    try:
        listed = rows.rows()
        if {id(d) for d in listed} != {id(d) for d in c.docks() if c.offered(d)}:     # (vue 3D : en 3D seulement)
            bad.append('I6 tableau des panneaux : lignes ≠ panneaux')
        for d in listed:
            row = rows.choices.get(d.objectName())
            if row is None:
                bad.append(f'I6 tableau : pas de ligne pour {d.objectName()}')
                continue
            on = [k for k, b in row.items() if b.isChecked()]
            want = ['masque'] if d.isHidden() else [c.side(d)] if c.side(d) else []
            if on != want:
                bad.append(f'I6 tableau : {d.objectName()} coché {on}, attendu {want}')
    finally:
        rows.deleteLater()
    return bad


# --- les opérations ---------------------------------------------------------------------------------------------
def choices(h, rng, profile) -> tuple:
    """Une opération tirée au sort, applicable ou non (une opération inapplicable est sautée au rejeu)."""
    names = h.names()
    n = rng.choice(names)
    o = rng.choice(names)
    s = rng.choice(SIDES)
    kinds = [('show', n, s)] * 10 + [('hide', n)] * 6 + [('menu', n, f'seul_{s}')] * 5 + \
        [('menu', n, 'masquer')] * 2 + [('menu', n, 'sortir_du_groupe')] * 3 + [('menu', n, 'defaire_groupe')] * 2 + \
        [('sub', n, rng.choice(('au_dessus_de', 'au_dessous_de')), o)] * 9 + \
        [('rows', s, n, rng.choice(('gauche', 'masque', 'droite')))] * 6 + \
        [('arrow', s, n, rng.choice((-1, 1)))] * 5 + [('float', n)] * 4 + [('col', s)] * 4 + \
        [('colcycle', s)] * 2 + [('fao',)] * 3 + [('ribbon', rng.choice(('cad', 'fao')))] * 3 + \
        [('program', rng.choice(('', 'fao_liste', 'fao', 'dims')))] * 4 + [('f2',)] * 2 + [('qt', n)] * 3 + \
        [('saverestore',)] * 2 + [('newgroup', s, n, o)] * 2 + [('addgroup', n, o)] * 2 + \
        [('doc', rng.choice(('new', 'next', 'close')))] * 2 + [('tabmode',)] + [('overlay', n)] + \
        [('resize', rng.choice((1280, 1500, 1920, 2400)), rng.choice((800, 1000)))]
    if profile in ('machine', 'tout'):
        kinds += [('machine', rng.choice(('essai', 'origine')))] * 4 + [('part', rng.choice(('essai_params',
                                                                                              'essai_ops')))] * 2
    if profile in ('pile', 'tout'):
        kinds += [('pile', n, o, rng.choice((True, False)))] * 8
    if profile in ('fenetre', 'tout'):
        kinds += [('rebuild',)] * 3
    else:
        kinds += [('rebuild',)]
    return rng.choice(kinds)


def apply_op(h, op) -> list:
    """L'opération faite ; rend les écarts de ce qu'elle promet (vide : tenu, ou opération sans objet)."""
    c, w = h.c, h.w
    kind = op[0]
    bad = []
    d = h.dock(op[1]) if len(op) > 1 and isinstance(op[1], str) and kind not in ('rows', 'arrow', 'col', 'colcycle',
                                                                                 'ribbon', 'program', 'doc',
                                                                                 'machine', 'part',
                                                                                 'newgroup') else None
    if kind == 'show':
        if d is None:
            return []
        side = op[2]
        barred = d.objectName().startswith('plugin_') and not w.plugin_dock_allowed(d)
        c.show_in(d, side, True)
        pump()
        if not isValid(d) or barred:
            return []
        if d.isHidden() or c.side(d) != side or not shown_front(c, d):
            bad.append(f'I4 {op} : masqué {d.isHidden()}, colonne {c.side(d)}, devant {shown_front(c, d)}')
    elif kind == 'hide':
        if d is None:
            return []
        c.close(d)
        pump()
        if isValid(d) and c.state(d)[0] != 'masque':
            bad.append(f'I4 {op} : état {c.state(d)[0]}')
    elif kind == 'menu':
        if d is None:
            return []
        m = c.menu(d, table=False)
        a = act(m, op[2])
        ok = a is not None and a.isEnabled()
        g = c.group_of(d)
        ms = c.members(g if g is not None else d) if (g is not None or c.is_group(d)) else []
        barred = d.objectName().startswith('plugin_') and not w.plugin_dock_allowed(d)
        if ok:
            a.trigger()
        m.deleteLater()
        pump()
        if not ok or barred:
            return []
        if op[2].startswith('seul_') and isValid(d):
            side = op[2][5:]
            if c.state(d) != (side, None) or not shown_front(c, d):
                bad.append(f'I4 {op} : état {c.state(d)[0]}, devant {shown_front(c, d)}')
        elif op[2] == 'masquer' and isValid(d):
            if c.state(d)[0] != 'masque':
                bad.append(f'I4 {op} : état {c.state(d)[0]}')
        elif op[2] == 'sortir_du_groupe':
            if c.group_of(d) is not None:
                bad.append(f'I4 {op} : encore dans son groupe')
            elif c._member_allowed(d) and (c.state(d)[0] not in SIDES or not shown_front(c, d)):
                bad.append(f'I4 {op} : état {c.state(d)[0]}, devant {shown_front(c, d)}')
        elif op[2] == 'defaire_groupe':
            if any(c.group_of(x) is not None for x in ms):
                bad.append(f'I4 {op} : un panneau encore dans le groupe')
    elif kind == 'sub':
        o = h.dock(op[3])
        if d is None or o is None or d is o:
            return []
        m = c.menu(d, table=False)
        s = sub(m, op[2])
        a = next((x for x in (s.actions() if s is not None and s.menuAction().isEnabled() else ())
                  if x.text() == C.full_title(o)), None)
        if a is not None:
            a.trigger()
        m.deleteLater()
        pump()
        if a is None:
            return []
        g = c.group_of(d)
        if g is None or c.group_of(o) is not g:
            bad.append(f'I4 {op} : pas dans le même groupe')
        else:
            ms = c.members(g)
            i, j = ms.index(d), ms.index(o)
            if (i - j) != (1 if op[2] == 'au_dessous_de' else -1):
                bad.append(f'I4 {op} : rangs {i} et {j} dans {[x.objectName() for x in ms]}')
            if c._member_allowed(d) and c._member_allowed(o) and not (shown_front(c, d) and shown_front(c, o)):
                bad.append(f'I4 {op} : montrés devant {shown_front(c, d)} / {shown_front(c, o)}')
    elif kind == 'pile':
        o = h.dock(op[2])
        if d is None or o is None or d is o or d.isHidden() or o.isHidden() or c.side(d) is None \
                or c.side(o) is None or not c.groupable(d) or not c.groupable(o) \
                or c.group_of(d) is not None or c.group_of(o) is not None or c.is_group(d) or c.is_group(o):
            return []
        c.split_with(d, o, op[3])
        pump()
    elif kind == 'rows':
        d = h.dock(op[2])
        if d is None:
            return []
        rows = C.PanelRows(c, op[1])
        row = rows.choices.get(d.objectName(), {}).get(op[3])
        ok = row is not None and row.isEnabled()
        before = (c.side(d), d.isHidden(), d.isFloating(), c.state(d)[0])
        if ok:
            row.click()
        rows.deleteLater()
        pump()
        if not ok or not isValid(d):
            return []
        place = op[3]
        if place == 'masque':
            if not d.isHidden():
                bad.append(f'I4 {op} : pas masqué')
        elif before[0] == place and not before[1] and not before[2] and before[3] == place:
            if c.state(d)[0] != 'masque':
                bad.append(f'I4 {op} : second clic, pas masqué (état {c.state(d)[0]})')
        elif d.isHidden() or c.side(d) != place or not shown_front(c, d):
            bad.append(f'I4 {op} : masqué {d.isHidden()}, colonne {c.side(d)}, devant {shown_front(c, d)} '
                       f'(avant {before})')
    elif kind == 'arrow':
        d = h.dock(op[2])
        if d is None:
            return []
        rows = C.PanelRows(c, op[1])
        moved = rows.move_row(d, op[3])
        rows.deleteLater()
        pump()
        if moved:
            rank = {n: i for i, n in enumerate(c.order())}
            for bar in w.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly):
                if bar.isHidden() or not bar.geometry().intersects(w.rect()):   # (barre de réserve de Qt)
                    continue
                got = [c.dock_at(bar, i) for i in range(bar.count())]
                got = [x.objectName() for x in got if x is not None]
                known = [n for n in got if n in rank]
                if known != sorted(known, key=rank.get):
                    bad.append(f'I4 {op} : onglets {got} hors de l’ordre retenu {c.order()}')
    elif kind == 'float':
        if d is None or d.isHidden() or c.is_group(d):
            return []
        was = d.isFloating()
        host = getattr(d, '_as_window', None)
        c.toggle_floating(d)
        pump()
        if host is not None or not isValid(d):
            return []
        if was and (d.isFloating() or d.isHidden() or c.state(d)[0] not in SIDES):
            bad.append(f'I4 {op} : ancré → détaché {d.isFloating()}, état {c.state(d)[0]}')
        if not was and not d.isFloating():
            bad.append(f'I4 {op} : pas détaché')
    elif kind == 'overlay':
        if d is None or d.isHidden() or c.is_group(d):
            return []
        c.toggle_overlay(d)
        pump()
        c.toggle_overlay(d)
        pump()
    elif kind == 'col':
        key = 'col_left' if op[1] == 'gauche' else 'col_right'
        on = not w.A[key].isChecked()
        w.A[key].trigger()
        pump()
        if not on and c.shown(op[1]):
            bad.append(f'I4 {op} : colonne encore montrée')
    elif kind == 'colcycle':
        key = 'col_left' if op[1] == 'gauche' else 'col_right'
        if not c.shown(op[1]) or c._memory(op[1]) != ([], []):   # (cachés avec elle avant : ils reviennent)
            return []
        before = snapshot(h)
        w.A[key].trigger()
        pump()
        w.A[key].trigger()
        pump()
        after = snapshot(h)
        if before != after:
            bad.append(f'I5 {op} : colonne cachée puis remontrée — {diff(before, after)}')
    elif kind == 'fao':
        w.A['cam_panel'].trigger()
        pump()
    elif kind == 'ribbon':
        c.tab_clicked(op[1])
        pump()
    elif kind == 'program':
        origin = h.dock(op[1]) if op[1] else None
        dp = w.dock_program
        was_hidden = dp.isHidden()
        before = {k: v for k, v in where(h).items() if k not in C.NOT_PARTNERS}
        w.show_program(origin=origin.widget() if origin is not None else None)
        pump()
        r1204.room_settled(c)
        if dp.isHidden() or (not dp.isFloating() and not c.in_front(dp)):
            bad.append(f'I4 {op} : fenêtre Programme masquée {dp.isHidden()}, devant {c.in_front(dp)}')
        after = {k: v for k, v in where(h).items() if k not in C.NOT_PARTNERS}
        if was_hidden and before != after:
            moved = {k: (before.get(k), after.get(k)) for k in set(before) | set(after)
                     if before.get(k) != after.get(k)}
            bad.append(f'I4 {op} : la fenêtre Programme a déplacé {moved}')
    elif kind == 'f2':
        w.canvas.select([]) if hasattr(w.canvas, 'select') else None
        w.f2()
        pump()
        dims = h.dock('dims')
        if app.activeModalWidget() is None and dims is not None and not shown_front(c, dims) and not dims.isFloating():
            bad.append(f'I4 {op} : Dimensions masqué {dims.isHidden()}, pas devant')
    elif kind == 'qt':
        if d is None:
            return []
        barred = d.objectName().startswith('plugin_') and not w.plugin_dock_allowed(d)
        was = d.isHidden()
        d.toggleViewAction().trigger()
        pump()
        if isValid(d) and not barred and was and d.isHidden() and not c._gated(d):
            bad.append(f'I4 {op} : sa commande ne le montre pas')
    elif kind == 'saverestore':
        before = snapshot(h)
        state = w.saveState()
        c._quiet(lambda: w.restoreState(state))
        pump()
        after = snapshot(h)
        if before != after:
            bad.append(f'I5 {op} : disposition enregistrée puis remise — {diff(before, after)}')
    elif kind == 'rebuild':
        r1204.room_settled(c)
        pump()
        before = snapshot(h)
        size = (w.width(), w.height())
        h.close()
        h.open()
        h.w.resize(*size)
        pump(12)
        r1204.room_settled(h.c)
        after = snapshot(h)
        if before != after:
            bad.append(f'I5 {op} : fenêtre refaite avec les mêmes réglages — {diff(before, after)}')
    elif kind == 'newgroup':
        d, o = h.dock(op[2]), h.dock(op[3])
        if d is None or o is None or d is o:
            return []
        m = QMenu(w)
        c.fill_groups_menu(m, op[1])
        new = sub(m, 'nouveau_groupe')
        s = sub(new, d.objectName()) if new is not None and new.menuAction().isEnabled() else None
        a = next((x for x in (s.actions() if s is not None else ()) if x.text() == C.full_title(o)), None)
        if a is not None:
            a.trigger()
        m.deleteLater()
        pump()
        if a is None:
            return []
        g = c.group_of(d)
        if g is None or c.group_of(o) is not g or c.side(g) != op[1]:
            bad.append(f'I4 {op} : groupe pas fait dans la colonne {op[1]}')
    elif kind == 'addgroup':
        o = h.dock(op[2])
        if d is None or o is None or not c.is_group(o) or not c.groupable(d) or c.group_of(d) is not None:
            return []
        c.add_to_group(o, d)
        pump()
        if c.group_of(d) is not o:
            bad.append(f'I4 {op} : pas entré dans le groupe')
    elif kind == 'doc':
        if op[1] == 'new':
            if len(w.docs) < 4:
                w.new_document()
        elif op[1] == 'next':
            w.step_tab(1)
        elif len(w.docs) > 1:
            w.docs[w.doc_index].modified = False
            w.close_tab(answer='discard')
        pump()
    elif kind == 'tabmode':
        c.set_tab_mode('entier' if c.tab_mode() == 'court' else 'court')
        pump()
    elif kind == 'resize':
        w.resize(op[1], op[2])
        pump()
        r1204.room_settled(c)
    elif kind == 'machine':
        w.cam_panel.set_post('essai_col' if op[1] == 'essai' else h.default_post)
        pump()
    elif kind == 'part':
        if w.cam_panel.post_key() != 'essai_col':
            return []
        w.show_program_part(op[1])
        pump()
    return bad


def diff(a, b) -> str:
    out = []
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            out.append(f'{k} : {a.get(k)} → {b.get(k)}')
    return ' ; '.join(out)


# --- les essais -----------------------------------------------------------------------------------------------
class Base(r1204.Base):
    size = (1700, 950)

    def one_tab_group(self, side, why):
        """La colonne `side` : un seul bloc, chaque panneau montré dans son groupe d'onglets."""
        pump()
        blocks = [[m.objectName() for m in b] for b in self.c.blocks(side)]
        self.assertEqual(len(blocks), 1, f'{why} — {blocks}')
        for name in blocks[0]:
            self.assertEqual(self.c.state(self.dock(name))[0], side, f'{name} — {why}')


class FaoListAsked(Base):
    """1. « FAO : opérations » demandé dans la colonne de la palette, la FAO fermée : devant."""

    def test_eye_of_the_left_column(self):
        d = self.dock('fao_liste')
        self.assertFalse(self.w.A['cam_panel'].isChecked())
        self.c.show_in(d, 'gauche', True)
        pump()
        self.assertEqual(self.c.side(d), 'gauche')
        self.assertIn(self.dock('fao'), self.w.tabifiedDockWidgets(d))   # (la palette, dans les mêmes onglets)
        self.assertTrue(self.c.in_front(d), BEFORE_FRONT)

    def test_table_of_panels(self):
        d = self.dock('fao_liste')
        rows = C.PanelRows(self.c, 'droite')
        self.addCleanup(rows.deleteLater)
        rows.choices['fao_liste']['gauche'].click()
        pump()
        self.assertTrue(self.c.in_front(d), BEFORE_FRONT)

    def test_alone_on_the_left_from_its_menu(self):
        d = self.dock('fao_liste')
        self.choose('fao_liste', 'seul_gauche')
        pump()
        self.assertEqual(self.c.state(d), ('gauche', None))
        self.assertTrue(self.c.in_front(d), BEFORE_FRONT)

    def test_member_of_a_group_beside_the_palette(self):
        """Dans un onglet groupe de la colonne de la palette : le groupe devant, pas la palette."""
        d, layers = self.dock('fao_liste'), self.dock('layers')
        self.fao(True)
        self.show_in('gauche', 'layers')
        g = self.c.make_group([layers, d], at=layers)
        self.assertIsNotNone(g)
        self.fao(False)
        pump()
        self.c.show_in(d, 'gauche', True)
        pump()
        self.assertIs(self.c.group_of(d), g)
        self.assertFalse(d.isHidden())
        self.assertTrue(self.c.in_front(g), BEFORE_FRONT)


class GroupInHiddenColumn(Base):
    """2. Un onglet groupe créé dans une colonne cachée : un seul groupe d'onglets quand elle revient."""

    def make(self):
        self.show_in('gauche', 'layers', 'historique')   # deux panneaux en onglets dans la colonne de gauche
        self.w.A['col_left'].trigger()                   # la colonne de gauche cachée (retenus avec elle)
        pump()
        self.assertFalse(self.c.shown('gauche'))
        m = QMenu(self.w)                                # « Groupes › Nouveau groupe › Dimensions › Accrochages »
        self.addCleanup(m.deleteLater)
        self.c.fill_groups_menu(m, 'gauche')
        new = sub(m, 'nouveau_groupe')
        a = next(x for x in sub(new, 'dims').actions() if x.text() == C.full_title(self.dock('accrochages')))
        a.trigger()
        pump()
        g = self.c.group_of(self.dock('dims'))
        self.assertIsNotNone(g)
        self.assertEqual(self.c.side(g), 'gauche')
        self.show_in('gauche', 'couleur')                # un panneau montré là ensuite : en onglet avec le groupe
        return g

    def test_column_hidden_then_shown(self):
        g = self.make()
        self.w.A['col_left'].trigger()                   # cachée de nouveau (le groupe et Calques retenus)
        pump()
        self.w.A['col_left'].trigger()
        pump()
        self.assertFalse(g.isHidden())
        self.assertFalse(self.dock('layers').isHidden())
        self.assertFalse(self.dock('historique').isHidden())
        self.one_tab_group('gauche', BEFORE_TWO)
        self.assertIn(self.dock('layers'), self.w.tabifiedDockWidgets(g), BEFORE_TWO)

    def test_hidden_panel_shown_again_by_its_eye(self):
        """Un panneau caché avec la colonne, remontré par son œil : son onglet avec le groupe (tenait déjà)."""
        g = self.make()
        self.show_in('gauche', 'layers')
        self.one_tab_group('gauche', BEFORE_TWO)
        self.assertIn(self.dock('layers'), self.w.tabifiedDockWidgets(g))
        self.assertTrue(self.c.in_front(self.dock('layers')))

    def test_shown_column_keeps_the_old_rule(self):
        """La colonne montrée : le groupe prend l'onglet de son repère, comme avant."""
        self.show_in('gauche', 'layers', 'couleur')
        g = self.c.make_group([self.dock('dims'), self.dock('accrochages')], at=self.dock('dims'), side='gauche')
        pump()
        self.assertIsNotNone(g)
        self.one_tab_group('gauche', 'la colonne montrée')
        self.assertTrue(self.c.in_front(g))


class F2Grouped(Base):
    """3. F2, Dimensions dans un onglet groupe : le groupe devant."""

    def group(self):
        dims, layers = self.dock('dims'), self.dock('layers')
        g = self.c.make_group([dims, layers], at=layers)
        self.assertIsNotNone(g)
        pump()
        return g

    def test_group_behind_a_neighbour(self):
        g = self.group()
        self.show_in('droite', 'symbols')
        self.assertFalse(self.c.in_front(g))
        self.w.focus_dimensions()
        pump()
        self.assertTrue(self.c.in_front(g), BEFORE_F2)
        self.assertTrue(self.dock('dims').isVisible(), BEFORE_F2)
        self.assertIs(self.c.group_of(self.dock('dims')), g)

    def test_group_in_front_stays(self):
        g = self.group()
        self.w.focus_dimensions()
        pump()
        self.assertTrue(self.c.in_front(g))
        self.assertEqual([m.objectName() for m in self.c.members(g)], ['dims', 'layers'])

    def test_group_hidden_with_its_column(self):
        g = self.group()
        self.show_in('droite', 'symbols')
        self.w.A['col_right'].trigger()
        pump()
        self.assertTrue(g.isHidden())
        self.w.focus_dimensions()
        pump()
        self.assertFalse(g.isHidden())
        self.assertTrue(self.c.in_front(g), BEFORE_F2)


class MovedInItsGroup(Base):
    """4. Un panneau changé de place dans son groupe : le groupe devant."""

    def test_below_a_member_of_its_own_group(self):
        dims, symbols = self.dock('dims'), self.dock('symbols')
        g = self.c.make_group([dims, symbols], at=dims)
        self.assertIsNotNone(g)
        self.show_in('droite', 'layers')
        self.assertFalse(self.c.in_front(g))
        m = self.c.menu(dims, table=False)
        self.addCleanup(m.deleteLater)
        a = next(x for x in sub(m, 'au_dessous_de').actions() if x.text() == C.full_title(symbols))
        a.trigger()
        pump()
        self.assertEqual([x.objectName() for x in self.c.members(g)], ['symbols', 'dims'])
        self.assertTrue(self.c.in_front(g), BEFORE_ORDER)


class RandomSuite(unittest.TestCase):
    """Une suite aléatoire courte à graine fixe : les invariants après chaque opération."""

    def setUp(self):
        del ERRORS[:]
        hook = sys.excepthook
        self.addCleanup(lambda: setattr(sys, 'excepthook', hook))
        sys.excepthook = lambda kind, value, tb: ERRORS.append(''.join(traceback.format_exception(kind, value, tb)))
        self.h = Bench()
        self.addCleanup(self.h.end)

    def test_invariants_after_each_operation(self):
        h, rng, done = self.h, random.Random(SEED), []
        self.assertEqual(invariants(h), [])
        for i in range(COUNT):
            op = choices(h, rng, 'coeur')
            done.append(op)
            bad = apply_op(h, op)
            pump()
            bad += invariants(h)
            for name in {x for x in op[1:] if isinstance(x, str)} & set(h.names()):
                bad += menu_check(h, h.dock(name))
            if i % 10 == 0:
                for d in h.c.docks():
                    bad += menu_check(h, d)
                bad += rows_check(h, SIDES[i // 10 % 2])
            bad += ['I7 exception (appel de Qt) : ' + e for e in ERRORS]
            self.assertEqual(bad, [], f'opération {i + 1} {op} — les dernières : {done[-12:]}')


if __name__ == '__main__':
    unittest.main()
