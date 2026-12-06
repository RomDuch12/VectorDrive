"""Round rcol4 (demande du 29/11) : « pb affichage panneau fao (datron) qui se met en pille avec d'autres déja présents
ou si on le mets seul on ne retrouve pas le comportement normal d'onglets si on ajoute des affichages d'autres panneaux
dans la meme colonne; ; si on masque un qui partage une pile, le panneau sort de la pile et celui qui partageait peut
reprendres son propre onglet; Liste affichage panneaux in colonnes : Conserver le meme ordre au changement d'affichage
et ajouter boutons fleches pour réordonner; »

1. La colonne Datron (la fenêtre Programme et ses parties de plugin, son texte à côté) a sa colonne à elle : jamais
   empilée avec les panneaux déjà là ; les autres panneaux de ce côté sont dans une colonne à côté, un seul groupe
   d'onglets (chacun son onglet), au bord de la fenêtre — toujours, sur un écran de 1920 px aussi : le texte et le
   dessin rétrécissent, Polices et Accrochages défilent.
2. Un panneau d'une pile masqué en sort : ceux qui la partageaient reprennent leur onglet ; remontré, il prend le sien.
3. Le tableau des panneaux (la fenêtre d'une colonne) garde son ordre quand on montre ou masque ; ses flèches ▲ ▼
   montent ou descendent un panneau dans sa colonne (seul lui bouge, dans le tableau et dans ses onglets), l'ordre
   est retenu : fenêtre rouverte, panneau changé de colonne, lancement suivant.

Les menus ne sont jamais ouverts (`QMenu.exec`) : leurs actions sont déclenchées. La disposition est lue telle que Qt
la fait : blocs de la colonne de haut en bas, leurs places, `tabifiedDockWidgets`, barres d'onglets."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol4.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QTabBar, QVBoxLayout, QWidget  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import post  # noqa: E402

app = QApplication.instance() or QApplication([])
PREFIX = 'panneaux_colonnes/'
SIDES = ('gauche', 'droite')
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')
BEFORE_PILE = 'avant : la fenêtre Programme Datron empilée avec les panneaux de sa colonne (même colonne de la fenêtre)'
BEFORE_ALONE = 'avant : seule dans sa colonne, les panneaux montrés ensuite s’empilaient au-dessus d’elle'
BEFORE_MENU = 'avant : « Au-dessus de / Au-dessous de » proposés pour la colonne Datron'
BEFORE_ROOM = 'avant : sur un écran de 1920 px, la fenêtre Programme empilée avec les onglets de sa colonne'
BEFORE_WIDE = 'avant : Polices et Accrochages (plus de 600 px au moins) empilés avec la fenêtre Programme'
BEFORE_MASK = 'avant : le repère masqué puis remontré, son partenaire restait seul hors des onglets (round 1162)'
BEFORE_CHOOSER = 'avant : le panneau masqué gardait son choix et revenait dans la pile à son retour'
BEFORE_CHAIN = 'avant : le milieu d’une chaîne masqué, le panneau du dessus restait seul hors des onglets'
BEFORE_ORDER = 'avant : un panneau envoyé dans l’autre colonne changeait de place dans le tableau'
BEFORE_ARROWS = 'avant : pas de flèches pour réordonner le tableau, ni d’ordre des onglets retenu'
BEFORE_TWINS = 'avant : deux panneaux de plugin du même nom, une seule ligne'


def part(text, height=0):
    def make(win):
        box = QWidget()
        lay = QVBoxLayout(box)
        label = QLabel(text)
        if height:
            label.setMinimumHeight(height)
        lay.addWidget(label)
        return box
    return make


def writer(toolpaths, setup, *, title='', machine=None, stem='p', box_mm=None, machine_dir=''):
    return post.PostResult('', [], '.txt')


def forget():
    from vectordrive.portable import settings
    st = settings()
    for k in list(st.allKeys()):
        if k.startswith(PREFIX) or k in OTHER_KEYS:
            st.remove(k)
    st.sync()


def pump(n=8):
    for _ in range(n):
        app.processEvents()


def room_settled(c, cap=2000):
    """La place du dessin refaite (`Columns._room_soon`) : attendu que sa minuterie soit au repos — tant qu'elle se
    relance — plutôt qu'un temps fixe ; `cap` ms au plus par tour (`QTest.qWaitFor` manque à PySide6)."""
    import time
    from PySide6.QtTest import QTest
    for _ in range(20):
        pump()
        timer = getattr(c, '_room_timer', None)
        if timer is None or not timer.isActive():
            break
        end = time.monotonic() + cap / 1000
        while timer.isActive() and time.monotonic() < end:
            QTest.qWait(5)
    pump()


class Base(unittest.TestCase):
    plugin = False                                       # une machine d'essai à parties (la colonne Datron)
    size = (1400, 900)

    def setUp(self):
        forget()
        self.addCleanup(forget)
        from vectordrive.portable import settings
        from vectordrive.ui.columns import F2_KEY
        settings().setValue(F2_KEY, 'onglet')            # Dimensions et Calques en onglets (poste déjà servi)
        settings().setValue('fenetre/plein_ecran', False)
        if self.plugin:                                  # comme aux rounds 1162 et 1191
            r = plugins.REGISTRY
            saved = (dict(r.posts), list(r.post_providers), list(r.actions), list(r.panels), list(r.post_hooks),
                     dict(r.post_exports))

            def restore():
                r.posts, r.post_providers, r.actions, r.panels, r.post_hooks, r.post_exports = saved
            self.addCleanup(restore)
            api = plugins.Api(r, plugins.PluginInfo('essai', 'essai'))
            api.add_post('essai_col', 'Machine d’essai', writer)
            api.add_panel('essai_params', 'ESSAI — Paramètres programme', part('paramètres', 300),
                          posts=('essai_col',), host='programme')
            api.add_panel('essai_ops', 'ESSAI — Opérations', part('opérations'), posts=('essai_col',),
                          host='programme')
        self.w = None
        self.open()
        self.addCleanup(self._close)

    def open(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.w.resize(*self.size)
        self.w.show()
        pump(12)
        self.c = self.w.columns

    def _close(self):
        if self.w is None:
            return
        for p in list(self.c._panels.values()):          # (la fenêtre d'une colonne restée ouverte)
            try:
                p.close()
            except RuntimeError:
                pass
        self.w.modified = False
        for t in getattr(self.w, 'docs', []):
            t.modified = False
        self.w.settings.sync()
        self.w.close()
        self.w.deleteLater()
        pump()
        self.w = None

    def restart(self):
        self._close()
        self.open()

    def dock(self, name):
        return self.w.findChild(QDockWidget, name)

    def fao(self, on=True):
        self.w.A['cam_panel'].setChecked(on)
        pump()

    def key(self, name):
        return self.w.settings.value(PREFIX + name)

    def show_in(self, side, *names):
        for n in names:
            self.c.show_in(self.dock(n), side, True)
            pump()

    def choose(self, name, sub, target=None):
        """L'entrée du menu du panneau `name` déclenchée : « masquer »… ou `target` dans le sous-menu `sub`."""
        from vectordrive.ui.columns import full_title
        m = self.c.menu(self.dock(name), table=False)
        self.addCleanup(m.deleteLater)
        if target is None:
            act = next(a for a in m.actions() if a.objectName() == sub)
        else:
            menu = next(a.menu() for a in m.actions() if a.menu() is not None and a.menu().objectName() == sub)
            act = next(a for a in menu.actions() if a.text() == full_title(self.dock(target)))
            if sub in ('au_dessus_de', 'au_dessous_de'):     # (round rcol8 : le menu fait un onglet groupe ; la
                if act.isEnabled() and menu.menuAction().isEnabled():   # pile, gardée pour les réglages d'avant)
                    self.c.split_with(self.dock(name), self.dock(target), sub == 'au_dessous_de')
                pump()
                return
        act.trigger()
        pump()

    def x(self, d):
        return d.mapTo(self.w, QPoint(0, 0)).x()

    def bars(self, side):
        """Les noms des panneaux montrés de chaque barre d'onglets de la colonne `side`, dans l'ordre des onglets."""
        out = []
        for bar in self.w.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly):
            names = [self.c.dock_at(bar, i) for i in range(bar.count())]
            names = [d.objectName() for d in names if d is not None and not d.isHidden() and self.c.side(d) == side]
            if names:
                out.append(names)
        return out

    def column(self, stack, why, side='droite'):
        """La colonne `side` lue telle que Qt la fait : de haut en bas les panneaux de `stack`, chacun seul (hors des
        onglets), puis UN groupe d'onglets qui porte tous les autres panneaux montrés de la colonne, leurs onglets dans
        une seule barre ; chacun dans l'état que coche le menu."""
        pump()
        c = self.c
        blocks = [[m.objectName() for m in b] for b in c.blocks(side)]
        self.assertEqual(blocks[:len(stack)], [[n] for n in stack], f'{why} — {blocks}')
        shown = {d.objectName() for d in c.column(side) if not d.isHidden()} - set(stack)
        rest = blocks[len(stack):]
        self.assertEqual(len(rest), 1, f'{why} — un seul groupe d’onglets : {blocks}')
        self.assertEqual(set(rest[0]), shown, why)
        for n in shown:
            self.assertEqual(c.state(self.dock(n)), (side, None), f'{n} — {why}')
        if len(shown) > 1:
            self.assertEqual([set(b) for b in self.bars(side)], [shown], f'{why} — barres d’onglets')


class DatronColumn(Base):
    plugin = True
    size = (2700, 1000)                                  # la fenêtre Programme et ses parties : larges (la place)

    def datron(self, side):
        w = self.w
        w.cam_panel.set_post('essai_col')
        pump()
        self.c.move(w.dock_program, side)
        w.show_program(refresh=False)
        pump()
        self.assertTrue(self.c._datron(w.dock_program))
        self.assertFalse(w.dock_program_text.isHidden())
        self.assertEqual(self.c.side(w.dock_program_text), side)
        return w.dock_program, w.dock_program_text

    def own_column(self, side, why):
        """La fenêtre Programme et son texte : la colonne `side` pour eux seuls, chacun sa colonne (demande du 05/12 :
        « panneau datron : pas de voisin : sa colonne à lui ») ; les autres panneaux montrés de ce côté sont passés
        dans l'autre colonne, ensemble — une seule colonne, un seul groupe d'onglets —, notés pour revenir (avant le
        05/12 : une colonne à côté d'elle, au bord, de ce côté). Depuis le 06/12 (rfaocol) : en onglets avec les
        panneaux de l'autre colonne s'il y en a, jamais une colonne de plus à côté d'eux."""
        pump()
        w, c = self.w, self.c
        dp, text = w.dock_program, w.dock_program_text
        other = 'droite' if side == 'gauche' else 'gauche'
        layout = [(s, [m.objectName() for m in b], self.x(b[0]), b[0].width()) for s in SIDES for b in c.blocks(s)]
        self.assertEqual([b for b in c.blocks(side) if dp not in b and text not in b], [], f'{why} — {layout}')
        self.assertGreater(abs(self.x(text) - self.x(dp)), 2, f'{why} — {layout}')
        xs = [self.x(text), self.x(dp)]                                         # [dessin][texte][fenêtre Programme],
        self.assertEqual(xs, sorted(xs, reverse=side == 'gauche'), f'{why} — {layout}')   # à gauche le miroir
        self.assertTrue(c.in_front(dp) and c.in_front(text), why)
        moved = [b for b in c.blocks(other) if any(self.key(f'exil/{m.objectName()}') == side for m in b)]
        self.assertTrue(moved, f'{why} — {layout}')
        self.assertEqual(len({self.x(b[0]) for b in moved}), 1, f'{why} — une seule colonne : {layout}')
        self.assertEqual(len(moved), 1, f'{why} — un seul groupe d’onglets : {layout}')
        self.assertNotIn(dp, w.tabifiedDockWidgets(moved[0][0]), why)

    def test_shown_in_a_column_already_used(self):
        """La colonne Datron envoyée à droite, où Dimensions, Calques et Bibliothèque sont en onglets : sa colonne à
        elle, le groupe d'onglets à côté ; l'Assistant et Couleur montrés ensuite : leur onglet dans ce groupe."""
        self.datron('droite')
        self.own_column('droite', BEFORE_PILE)
        self.show_in('droite', 'assistant', 'couleur')
        self.own_column('droite', BEFORE_PILE)
        self.assertTrue(self.c.in_front(self.dock('couleur')))

    def test_alone_in_a_column_then_other_panels(self):
        """La colonne Datron seule à gauche (la FAO fermée), puis Historique et Couleur montrés à gauche : un
        seul groupe d'onglets, dans sa colonne à côté d'elle — pas au-dessus de la fenêtre Programme."""
        self.datron('gauche')
        self.show_in('gauche', 'historique')
        self.own_column('gauche', BEFORE_ALONE)
        self.show_in('gauche', 'couleur')
        self.own_column('gauche', BEFORE_ALONE)
        self.assertEqual(self.c.state(self.dock('couleur')), ('gauche', None))

    def test_beside_the_cam_palette(self):
        """La palette FAO à gauche, puis la colonne Datron à gauche : chacune sa colonne ; Historique montré : son
        onglet avec la palette."""
        self.fao(True)
        self.datron('gauche')
        self.own_column('gauche', BEFORE_PILE)
        self.show_in('gauche', 'historique')
        self.own_column('gauche', BEFORE_PILE)
        self.assertIn(self.dock('fao'), self.w.tabifiedDockWidgets(self.dock('historique')))

    def test_never_in_a_pile(self):
        """« Au-dessus de / Au-dessous de » grisés pour la colonne Datron ; demandés quand même, rien n'est fait."""
        from PySide6.QtWidgets import QMenu
        dp, _text = self.datron('droite')
        m = self.c.menu(dp, table=False)
        self.addCleanup(m.deleteLater)
        for name in ('au_dessus_de', 'au_dessous_de'):
            self.assertFalse(m.findChild(QMenu, name).menuAction().isEnabled(), BEFORE_MENU)
        self.assertFalse(self.c.split_with(dp, self.dock('layers'), True), BEFORE_MENU)
        self.assertIsNone(self.key('partage/programme'))
        self.own_column('droite', BEFORE_MENU)

    def test_wide_panels_beside_it_too(self):
        """Polices et Accrochages (larges : leur contenu défile, leur colonne rétrécit) montrés à gauche à côté de la
        colonne Datron : leur colonne à côté, jamais sous la fenêtre Programme."""
        self.datron('gauche')
        self.show_in('gauche', 'polices', 'accrochages')
        self.own_column('gauche', BEFORE_WIDE)
        for n in ('polices', 'accrochages'):
            self.assertLess(self.dock(n).minimumSizeHint().width(), 300, f'{n} — {BEFORE_WIDE}')


class DatronNarrow(DatronColumn):
    """La disposition fréquente : une fenêtre de 1919 px (écran de 1920 px), la colonne Datron à droite."""
    size = (1919, 1000)

    def test_no_pile_on_a_1920_screen(self):
        """À droite, où Dimensions, Calques et Bibliothèque sont en onglets, puis Couleur, Polices, Accrochages : leur
        colonne à côté d'elle, au bord ; le dessin garde toujours sa largeur minimale (suite du 29/11 : avant, seulement
        si le texte pouvait rétrécir)."""
        from vectordrive.ui.columns import DATRON_DRAWING_MIN
        dp, text = self.datron('droite')
        self.own_column('droite', BEFORE_ROOM)
        self.show_in('droite', 'couleur', 'polices', 'accrochages')
        self.own_column('droite', BEFORE_ROOM)
        room_settled(self.c)                             # (la place du dessin refaite une fois la mise en page passée)
        self.assertLessEqual(self.w.minimumSizeHint().width(), self.w.width(), BEFORE_ROOM)
        self.assertGreaterEqual(self.w.centralWidget().width(), DATRON_DRAWING_MIN - 8, BEFORE_ROOM)


class MaskedPile(Base):
    def test_masking_the_reference_frees_its_partner(self):
        """« Assistant au-dessous de Bibliothèque », puis la Bibliothèque masquée : l'Assistant sort de la pile, son
        onglet dans le groupe ; la Bibliothèque remontrée : son onglet à elle (la pile n'est pas refaite)."""
        self.show_in('droite', 'assistant')
        self.choose('assistant', 'au_dessous_de', 'symbols')
        self.column(['symbols', 'assistant'], 'la pile')
        self.choose('symbols', 'masquer')
        self.column([], BEFORE_MASK)
        self.assertIsNone(self.key('partage/assistant'), BEFORE_MASK)
        self.assertFalse(self.key('seul/assistant'), BEFORE_MASK)
        self.dock('symbols').toggleViewAction().trigger()
        pump()
        self.column([], BEFORE_MASK + ' (la Bibliothèque remontrée)')
        self.restart()                                   # au lancement suivant : le même
        self.column([], BEFORE_MASK + ' (au lancement suivant)')

    def test_masking_the_chooser_frees_its_reference(self):
        """« Assistant au-dessous de Bibliothèque », puis l'Assistant masqué : la Bibliothèque reprend son onglet, le
        choix de l'Assistant est oublié ; remontré, il prend son onglet à lui."""
        self.show_in('droite', 'assistant')
        self.choose('assistant', 'au_dessous_de', 'symbols')
        self.choose('assistant', 'masquer')
        self.column([], 'la Bibliothèque : son onglet')
        self.assertIsNone(self.key('partage/assistant'), BEFORE_CHOOSER)
        self.dock('assistant').toggleViewAction().trigger()
        pump()
        self.column([], BEFORE_CHOOSER)
        self.assertTrue(self.c.in_front(self.dock('assistant')))

    def test_masking_the_middle_of_a_chain(self):
        """« Historique au-dessus de Calques », « Polices au-dessus de Historique » ; Historique masqué : Polices et
        Calques reprennent leur onglet, plus rien de retenu."""
        self.show_in('droite', 'historique', 'polices')
        self.choose('historique', 'au_dessus_de', 'layers')
        self.choose('polices', 'au_dessus_de', 'historique')
        self.column(['polices', 'historique', 'layers'], 'la chaîne')
        self.choose('historique', 'masquer')
        self.column([], BEFORE_CHAIN)
        for n in ('historique', 'polices'):
            self.assertIsNone(self.key(f'partage/{n}'), BEFORE_CHAIN)

    def test_one_of_two_partners_masked(self):
        """Assistant et Couleur au-dessous de la Bibliothèque ; l'Assistant masqué : la pile Bibliothèque, Couleur
        reste ; l'Assistant remontré : son onglet à lui."""
        self.show_in('droite', 'assistant', 'couleur')
        self.choose('assistant', 'au_dessous_de', 'symbols')
        self.choose('couleur', 'au_dessous_de', 'symbols')
        self.choose('assistant', 'masquer')
        self.column(['symbols', 'couleur'], 'la pile gardée')
        self.assertEqual(self.key('partage/couleur'), 'symbols|dessous')
        self.dock('assistant').toggleViewAction().trigger()
        pump()
        self.column(['symbols', 'couleur'], BEFORE_CHOOSER)
        self.assertIn(self.dock('assistant'), self.c.main_group('droite'), BEFORE_CHOOSER)


class Order(Base):
    def names(self, p):
        return [d.objectName() for d in p.rows()]

    def built(self, p):
        """Les lignes du tableau telles qu'il les montre : le panneau de chaque ligne de sa grille, de haut en bas
        (suite du 29/11 : pas la liste gardée par la fenêtre)."""
        body = p.body
        owner = {id(cells[0][0]): key for key, cells in body.cells.items()}
        docks = {id(d): d.objectName() for d in self.c.docks()}
        out = []
        for row in range(body.grid.rowCount()):
            item = body.grid.itemAtPosition(row, 0)
            if item is not None and item.widget() is not None and id(item.widget()) in owner:
                out.append(docks.get(owner[id(item.widget())]))
        return out

    def test_order_kept_when_showing_or_hiding(self):
        """La fenêtre de la colonne de droite : la Bibliothèque envoyée à gauche, l'Assistant montré, Calques
        masqué — ses lignes, refaites, restent dans le même ordre."""
        p = self.c.show_panel('droite')
        pump()
        first = self.built(p)
        self.assertEqual(first, self.names(p))
        self.assertEqual(self.c.side(p.rows()[0]), 'droite')           # ceux de cette colonne d'abord (comme avant)
        for name, place in (('symbols', 'gauche'), ('assistant', 'droite'), ('layers', 'masque')):
            old = p.body
            p.choices[name][place].click()
            pump()
            p = self.c.panel('droite')
            self.assertIsNotNone(p)
            self.assertIsNot(p.body, old, f'les lignes refaites ({name})')
            self.assertEqual(self.built(p), first, f'{BEFORE_ORDER} ({name})')
        self.assertEqual(self.c.side(self.dock('symbols')), 'gauche')

    def tabs(self):
        """Les onglets du groupe de la colonne de droite (celui de Calques), dans leur ordre."""
        pump()
        return next(b for b in self.bars('droite') if 'layers' in b)

    def right(self, names):
        return [n for n in names if self.c.side(self.dock(n)) == 'droite']

    def test_first_arrow_moves_one_panel_only(self):
        """Le tableau suit l'ordre des onglets ; ▲ sur le 2e onglet : lui et le 1er échangent leur place, dans le
        tableau et dans les onglets, rien d'autre ne bouge (pas un tri par titre) ; en tête de sa colonne, ▲ grisé ;
        à la frontière entre les colonnes, ▼ et ▲ grisés."""
        before = self.tabs()
        self.assertGreaterEqual(len(before), 3)
        p = self.c.show_panel('droite')
        pump()
        names = self.names(p)
        self.assertEqual(names[:len(before)], before, 'le tableau dans l’ordre des onglets')
        target = before[1]
        self.assertIn(target, p.body.arrows, BEFORE_ARROWS)
        up, _down = p.body.arrows[target]
        up.click()
        pump()
        swapped = [before[1], before[0]] + before[2:]
        self.assertEqual(self.names(p), swapped + names[len(before):], BEFORE_ARROWS)
        self.assertEqual(self.tabs(), swapped, BEFORE_ARROWS)
        self.assertFalse(up.isEnabled())                                 # en tête de sa colonne : ▲ grisé
        rows = self.names(p)
        last = max(i for i, n in enumerate(rows) if self.c.side(self.dock(n)) == 'droite')
        self.assertFalse(p.body.arrows[rows[last]][1].isEnabled(), 'la frontière : ▼ grisé')
        self.assertEqual(self.c.side(self.dock(rows[last + 1])), 'gauche')
        self.assertFalse(p.body.arrows[rows[last + 1]][0].isEnabled(), 'la frontière : ▲ grisé')
        self.assertEqual(str(self.key('ordre')).split(',')[:2], swapped[:2])

    def test_order_kept_when_reopened_moved_and_restarted(self):
        """▼ sur le 1er onglet : l'ordre retenu ; la fenêtre rouverte, le même ; le panneau envoyé à gauche puis
        rendu à droite, il reprend son rang (tableau et onglets) ; au lancement suivant, le même."""
        before = self.tabs()
        p = self.c.show_panel('droite')
        pump()
        target = before[0]
        p.body.arrows[target][1].click()
        pump()
        moved = self.right(self.names(p))
        self.assertEqual(moved[:2], [before[1], target])
        self.assertEqual(self.tabs()[:2], [before[1], target], BEFORE_ARROWS)
        p = self.c.show_panel('droite')                  # rouverte : une fenêtre neuve
        pump()
        self.assertEqual(self.right(self.names(p)), moved, BEFORE_ARROWS + ' (fenêtre rouverte)')
        p.choices[target]['gauche'].click()
        pump()
        self.assertEqual(self.c.side(self.dock(target)), 'gauche')
        self.c.show_in(self.dock(target), 'droite', True)
        pump()
        p = self.c.show_panel('droite')
        pump()
        self.assertEqual(self.right(self.names(p)), moved, BEFORE_ARROWS + ' (changé de colonne)')
        self.assertEqual(self.tabs()[:2], [before[1], target], BEFORE_ARROWS + ' (changé de colonne)')
        self.restart()
        self.assertEqual(self.tabs()[:2], [before[1], target], BEFORE_ARROWS + ' (au lancement)')
        p = self.c.show_panel('droite')
        pump()
        self.assertEqual(self.right(self.names(p))[:2], moved[:2], BEFORE_ARROWS + ' (au lancement)')

    def test_two_plugin_panels_of_one_name_two_rows(self):
        """Deux panneaux de plugin du même nom : deux lignes dans le tableau (une seule avant)."""
        from PySide6.QtWidgets import QDockWidget as Dock
        twins = []
        for _ in range(2):
            d = Dock('Jumeau', self.w)
            d.setObjectName('plugin_jumeau')
            d.setWidget(QLabel('jumeau'))
            self.w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
            d.setVisible(False)
            self.c.adopt(d)                              # (comme un panneau de plugin)
            twins.append(d)
        pump()
        p = self.c.show_panel('droite')
        pump()
        rows = p.rows()
        self.assertEqual(len([d for d in rows if d.objectName() == 'plugin_jumeau']), 2, BEFORE_TWINS)
        self.assertEqual(len(rows), len({id(d) for d in rows}))


if __name__ == '__main__':
    unittest.main()
