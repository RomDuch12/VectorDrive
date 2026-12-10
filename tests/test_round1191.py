"""Round rcol3 (demande du 28/11) : « le comportement des mises en colonne seul fonctionne, mais l'assemblage de
plusieurs casse le système d'onglet; »

Plusieurs panneaux rangés au-dessus / au-dessous d'autres dans une même colonne : chaque pile reste dans l'ordre choisi
(deux panneaux d'un même repère, une chaîne « A au-dessus de B, B au-dessus de C », deux paires), les panneaux « seuls »
restent ensemble dans UN groupe d'onglets en bas de la colonne (leurs onglets dans sa barre), au lancement suivant aussi
(paires refaites à la première fenêtre montrée, entre panneaux montrés ; un panneau caché attend dans les onglets et
revient près de son repère, ou son repère près de lui, quand il est remontré) ; le menu coche l'état réel, tous les
partenaires d'un repère compris.

Les menus ne sont jamais ouverts (`QMenu.exec`) : leurs actions sont déclenchées. La disposition est lue telle que Qt
la fait : blocs de la colonne de haut en bas, `tabifiedDockWidgets`, barre d'onglets."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcol3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QTabBar, QVBoxLayout, QWidget  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import post  # noqa: E402

app = QApplication.instance() or QApplication([])
PREFIX = 'panneaux_colonnes/'
OTHER_KEYS = ('vue/panneau_fao', 'fao/panneaux_onglet', 'fao/programme_vue', 'fao/programme_parties',
              'fao/programme_texte_colonne', 'fenetre/geometrie', 'fenetre/plein_ecran', 'fenetre/plein_ecran_barre')
BEFORE_ORDER = 'avant : un second panneau rangé par rapport au même repère retournait la pile (le premier passait de ' \
               'l’autre côté, ou une autre paire s’intercalait)'
BEFORE_CHAIN = 'avant : « A au-dessus de B » défaisait « B au-dessus de C » (C remis dans les onglets)'
BEFORE_START = 'avant : au lancement, un panneau caché d’une paire sortait son repère des onglets — Dimensions, ' \
               'resté seul, hors du groupe d’onglets'
BEFORE_BACK = 'avant : son repère remontré, le panneau rangé par rapport à lui restait seul hors des onglets, ' \
              'son choix oublié'
BEFORE_CHECK = 'avant : un seul des partenaires d’un repère coché au menu'
TABBED = 'sous un repère montré seul de son groupe d’onglets (ses voisins cachés), le panneau se range au-dessous, ' \
         'pas en onglet — au lancement suivant aussi'
BEFORE_F2 = 'avant : Dimensions seul au-dessus (rangement « dessus »), la FAO ouverte le mettait en onglet avec ' \
            'Opérations, au-dessus de Calques : un second groupe d’onglets'
BEFORE_WAIT = 'avant : un panneau qui attend son repère dans les onglets ne pouvait pas oublier son choix ' \
              '(« Seul à » coché et grisé)'
BEFORE_DATRON = 'avant : la colonne Datron à côté, « au-dessus » plaçait le panneau au-dessous de son repère'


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


class Base(unittest.TestCase):
    plugin = False                                       # une machine d'essai à parties (la colonne Datron)
    size = (1400, 900)
    f2 = 'onglet'                                        # Dimensions et Calques : en onglets (poste déjà servi)

    def setUp(self):
        forget()
        self.addCleanup(forget)
        from vectordrive.portable import settings
        from vectordrive.ui.columns import F2_KEY
        settings().setValue(F2_KEY, self.f2)
        settings().setValue('fenetre/plein_ecran', False)
        if self.plugin:                                  # comme au round 1162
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

    def open(self, state=None):
        """La fenêtre montrée hors écran ; `state` : la disposition d'une session (`saveState`), remise avant."""
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        if state is not None:
            self.w.restoreState(state)
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.w.resize(*self.size)
        self.w.show()
        pump(12)
        self.c = self.w.columns

    def _close(self):
        if self.w is None:
            return
        self.w.modified = False
        for t in getattr(self.w, 'docs', []):
            t.modified = False
        self.w.settings.sync()
        self.w.close()
        self.w.deleteLater()
        pump()
        self.w = None

    def restart(self, session=False):
        """Le lancement suivant (les réglages gardés) ; `session` : la disposition des panneaux remise aussi."""
        state = self.w.saveState() if session else None
        self._close()
        self.open(state)

    def dock(self, name):
        return self.w.findChild(QDockWidget, name)

    def fao(self, on=True):
        self.w.A['cam_panel'].setChecked(on)
        pump()

    def key(self, name):
        return self.w.settings.value(PREFIX + name)

    def show_right(self, *names):
        for n in names:
            self.c.show_in(self.dock(n), 'droite', True)
            pump()

    def choose(self, name, sub, target=None):
        """L'entrée du menu du panneau `name` déclenchée : « seul_droite »… ou `target` dans le sous-menu `sub`."""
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

    def checked(self, name, sub):
        """Les panneaux cochés dans le sous-menu `sub` du menu de `name`."""
        from vectordrive.ui.columns import full_title
        m = self.c.menu(self.dock(name), table=False)
        self.addCleanup(m.deleteLater)
        menu = next(a.menu() for a in m.actions() if a.menu() is not None and a.menu().objectName() == sub)
        titles = {full_title(d): d.objectName() for d in self.c.docks()}
        return {titles[a.text()] for a in menu.actions() if a.isChecked()}

    def column(self, stack, why, side='droite', group=True):
        """La colonne `side` lue telle que Qt la fait : de haut en bas les panneaux de `stack`, chacun seul (hors des
        onglets), puis UN groupe d'onglets qui porte tous les autres panneaux montrés de la colonne (`group` faux :
        aucun), leurs onglets dans une seule barre ; chacun dans l'état que coche le menu."""
        pump()
        c = self.c
        blocks = [[m.objectName() for m in b] for b in c.blocks(side)]
        self.assertEqual([b for b in blocks[:len(stack)]], [[n] for n in stack], f'{why} — {blocks}')
        shown = {d.objectName() for d in c.column(side) if not d.isHidden()} - set(stack)
        rest = blocks[len(stack):]
        if not group:
            self.assertEqual(rest, [], why)
            return
        self.assertEqual(len(rest), 1, f'{why} — un seul groupe d’onglets : {blocks}')
        self.assertEqual(set(rest[0]), shown, why)
        self.assertEqual({m.objectName() for m in c.main_group(side)}, shown, why)
        for n in shown:
            self.assertEqual(c.state(self.dock(n)), (side, None), f'{n} — {why}')
        for n in stack:
            self.assertIn(c.state(self.dock(n))[0], ('dessus', 'dessous'), f'{n} — {why}')
        if len(shown) > 1:                               # ses onglets : une seule barre, tous les montrés
            bars = []
            for bar in self.w.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly):
                tabs = {c.dock_at(bar, i) for i in range(bar.count())}
                names = {d.objectName() for d in tabs if d is not None and not d.isHidden() and c.side(d) == side}
                if names & shown:
                    bars.append(names)
            self.assertEqual(bars, [shown], f'{why} — barres d’onglets {bars}')

    def where(self, name):
        kind, other = self.c.state(self.dock(name))
        return kind, other.objectName() if other is not None else None


class Stacks(Base):
    def test_two_panels_below_one_reference(self):
        """« Assistant au-dessous de Bibliothèque », puis « Couleur au-dessous de Bibliothèque » : les deux sous elle
        (le dernier rangé contre elle), le reste dans le groupe d'onglets ; la Bibliothèque coche les deux."""
        self.fao(True)
        self.show_right('assistant', 'couleur')
        self.choose('assistant', 'au_dessous_de', 'symbols')
        self.choose('couleur', 'au_dessous_de', 'symbols')
        self.column(['symbols', 'couleur', 'assistant'], BEFORE_ORDER)
        self.assertEqual(self.where('assistant'), ('dessous', 'symbols'), BEFORE_ORDER)
        self.assertEqual(self.where('couleur'), ('dessous', 'symbols'))
        self.assertEqual(self.checked('symbols', 'au_dessus_de'), {'assistant', 'couleur'}, BEFORE_CHECK)
        self.assertEqual(self.checked('assistant', 'au_dessous_de'), {'symbols'})

    def test_one_above_one_below(self):
        self.fao(True)
        self.show_right('assistant', 'couleur')
        self.choose('assistant', 'au_dessous_de', 'symbols')
        self.choose('couleur', 'au_dessus_de', 'symbols')
        self.column(['couleur', 'symbols', 'assistant'], BEFORE_ORDER)
        self.assertEqual(self.checked('symbols', 'au_dessus_de'), {'assistant'})
        self.assertEqual(self.checked('symbols', 'au_dessous_de'), {'couleur'}, BEFORE_CHECK)

    def test_two_pairs_then_a_second_panel_on_the_first(self):
        """Deux paires dans la colonne (Assistant sous Bibliothèque, Historique au-dessus de Calques), puis Couleur
        sous Bibliothèque : la première pile reste d'un tenant, la seconde paire n'y est pas intercalée."""
        self.fao(True)
        self.show_right('assistant', 'historique', 'couleur')
        self.choose('assistant', 'au_dessous_de', 'symbols')
        self.choose('historique', 'au_dessus_de', 'layers')
        self.column(['symbols', 'assistant', 'historique', 'layers'], 'deux paires')
        self.choose('couleur', 'au_dessous_de', 'symbols')
        self.column(['symbols', 'couleur', 'assistant', 'historique', 'layers'], BEFORE_ORDER)
        for name in ('assistant', 'couleur', 'historique'):              # puis chacun « Seul à droite »
            self.choose(name, 'seul_droite')
        self.column([], 'tous seuls : un seul groupe')

    def test_a_chain(self):
        """« Historique au-dessus de Calques », puis « Polices au-dessus de Historique » : Polices, Historique,
        Calques, dans cet ordre, les deux choix gardés ; « Seul à droite » sur Historique : les trois dans le groupe."""
        self.fao(True)
        self.show_right('historique', 'polices')
        self.choose('historique', 'au_dessus_de', 'layers')
        self.choose('polices', 'au_dessus_de', 'historique')
        self.assertEqual(self.key('partage/historique'), 'layers|dessus', BEFORE_CHAIN)
        self.column(['polices', 'historique', 'layers'], BEFORE_CHAIN)
        self.assertEqual(self.where('historique'), ('dessus', 'layers'))
        self.assertEqual(self.checked('historique', 'au_dessous_de'), {'polices'}, BEFORE_CHAIN)
        self.choose('historique', 'seul_droite')
        self.column([], 'le milieu de la chaîne seul : les trois dans le groupe')
        self.assertIsNone(self.key('partage/polices'))

    def test_left_column_without_group(self):
        """La colonne de gauche sans groupe d'onglets : Historique sous la palette FAO, puis la Bibliothèque au-dessus
        de la palette : Bibliothèque, palette, Historique."""
        self.fao(True)
        self.show_right('historique')
        self.choose('symbols', 'seul_gauche')
        self.choose('historique', 'au_dessous_de', 'fao')
        self.choose('symbols', 'au_dessus_de', 'fao')
        self.column(['symbols', 'fao', 'historique'], BEFORE_ORDER, side='gauche', group=False)
        self.assertEqual(self.where('historique'), ('dessous', 'fao'), BEFORE_ORDER)

    def test_below_a_reference_shown_alone_in_its_tabs(self):
        """Colonne de droite : Dimensions masqué, la Bibliothèque mise à gauche, la FAO fermée — Calques seul montré
        de son groupe d'onglets (Opérations cachée dedans) ; « Bibliothèque au-dessous de Calques » : l'un sous
        l'autre, pas en onglets, le menu coche « Au-dessous » ; au lancement suivant aussi."""
        self.fao(True)
        self.fao(False)
        self.choose('dims', 'masquer')
        self.choose('symbols', 'seul_gauche')
        self.assertTrue(self.c._in_tabs(self.dock('layers')), 'Calques : l’onglet montré seul de son groupe')
        self.choose('symbols', 'au_dessous_de', 'layers')
        self.column(['layers', 'symbols'], TABBED, group=False)
        self.assertEqual(self.where('symbols'), ('dessous', 'layers'), TABBED)
        self.assertEqual(self.checked('symbols', 'au_dessous_de'), {'layers'}, TABBED)
        self.restart()                                   # (Dimensions remontré d'office : son groupe, en bas)
        self.column(['layers', 'symbols'], TABBED + ' (au lancement)')
        self.assertEqual(self.where('symbols'), ('dessous', 'layers'), TABBED)


class Datron(Base):
    plugin = True
    size = (2200, 1000)                                  # la fenêtre Programme et ses parties : larges

    def test_above_with_the_datron_column_beside(self):
        """La colonne Datron montrée à droite ; « Historique au-dessous de Calques », puis « Polices au-dessus de
        Calques » : Polices, Calques, Historique, l'un sous l'autre, chacun dans l'état que coche le menu."""
        w = self.w
        w.cam_panel.set_post('essai_col')
        pump()
        self.c.move(w.dock_program, 'droite')
        w.show_program(refresh=False)
        pump()
        self.assertTrue(w.dock_program_text.isHidden())  # (07/12 : en onglet avec Calques… : le texte sous ses parties)
        self.show_right('historique', 'polices')
        self.choose('historique', 'au_dessous_de', 'layers')
        self.choose('polices', 'au_dessus_de', 'layers')
        pump()
        singles = [b[0].objectName() for b in self.c.blocks('droite') if len(b) == 1]   # (07/12 : Calques et sa
        #                                                                         pile restent à droite)
        self.assertIn('polices', singles, BEFORE_DATRON)
        at = singles.index('polices')
        self.assertEqual(singles[at:at + 3], ['polices', 'layers', 'historique'], f'{BEFORE_DATRON} — {singles}')
        self.assertEqual(self.where('polices'), ('dessus', 'layers'), BEFORE_DATRON)
        self.assertEqual(self.where('historique'), ('dessous', 'layers'))
        self.assertEqual(self.checked('layers', 'au_dessous_de'), {'polices'}, BEFORE_DATRON)


class Start(Base):
    def test_hidden_partners_at_the_next_start(self):
        """Deux paires dont le panneau qui a choisi est caché au lancement suivant (Assistant, Historique : montrés à
        la demande) : un seul groupe d'onglets, Dimensions compris ; l'Assistant remontré revient sous la
        Bibliothèque."""
        self.fao(True)
        self.show_right('assistant', 'historique')
        self.choose('assistant', 'au_dessous_de', 'symbols')
        self.choose('historique', 'au_dessus_de', 'layers')
        self.restart()
        self.assertTrue(self.dock('assistant').isHidden())
        self.column([], BEFORE_START)
        self.assertEqual(self.key('partage/assistant'), 'symbols|dessous')
        self.dock('assistant').toggleViewAction().trigger()
        pump()
        self.column(['symbols', 'assistant'], 'remontré : sous la Bibliothèque')

    def test_two_partners_of_one_reference_at_the_next_start(self):
        self.fao(True)
        self.choose('symbols', 'au_dessous_de', 'dims')
        self.choose('fao_liste', 'au_dessus_de', 'dims')
        self.column(['fao_liste', 'dims', 'symbols'], 'rangés')
        self.restart()
        self.column(['fao_liste', 'dims', 'symbols'], BEFORE_ORDER + ' (au lancement)')

    def test_two_partners_with_the_session_put_back(self):
        """Les mêmes, la disposition de la session remise avant de montrer la fenêtre (`restoreState`)."""
        self.fao(True)
        self.choose('symbols', 'au_dessous_de', 'dims')
        self.choose('fao_liste', 'au_dessus_de', 'dims')
        self.column(['fao_liste', 'dims', 'symbols'], 'rangés')
        self.restart(session=True)
        self.column(['fao_liste', 'dims', 'symbols'], BEFORE_ORDER + ' (session remise)')

    def test_reference_shown_after_the_start(self):
        """« Calques au-dessous de Opérations », la FAO fermée au lancement suivant : Calques attend dans le groupe
        d'onglets ; la FAO ouverte, il revient sous Opérations."""
        self.fao(True)
        self.choose('layers', 'au_dessous_de', 'fao_liste')
        self.column(['fao_liste', 'layers'], 'rangé')
        self.fao(False)
        self.restart()
        self.assertTrue(self.dock('fao_liste').isHidden())
        self.column([], BEFORE_START)
        self.fao(True)
        self.column(['fao_liste', 'layers'], BEFORE_BACK)
        self.assertEqual(self.key('partage/layers'), 'fao_liste|dessous')

    def test_reference_shown_after_the_start_with_the_session_put_back(self):
        """Le même, la disposition de la session (FAO fermée, Calques à part) remise avant de montrer la fenêtre :
        Calques prend son onglet, son choix gardé ; la FAO ouverte, il revient sous Opérations."""
        self.fao(True)
        self.choose('layers', 'au_dessous_de', 'fao_liste')
        self.fao(False)
        self.restart(session=True)
        self.assertTrue(self.dock('fao_liste').isHidden())
        self.column([], BEFORE_START + ' (session remise)')
        self.fao(True)
        self.column(['fao_liste', 'layers'], BEFORE_BACK + ' (session remise)')
        self.assertEqual(self.key('partage/layers'), 'fao_liste|dessous', BEFORE_BACK)

    def test_waiting_panel_forgets_its_choice(self):
        """Calques attend Opérations dans les onglets (la FAO fermée au lancement) : « Seul à droite » est actif ; il
        oublie le choix, et la FAO ouverte, Calques reste dans le groupe d'onglets."""
        self.fao(True)
        self.choose('layers', 'au_dessous_de', 'fao_liste')
        self.fao(False)
        self.restart()
        self.column([], BEFORE_START)
        m = self.c.menu(self.dock('layers'), table=False)
        self.addCleanup(m.deleteLater)
        act = next(a for a in m.actions() if a.objectName() == 'seul_droite')
        self.assertTrue(act.isEnabled(), BEFORE_WAIT)
        act.trigger()
        pump()
        self.assertIsNone(self.key('partage/layers'), BEFORE_WAIT)
        self.fao(True)
        self.column([], BEFORE_WAIT)


class F2Above(Base):
    f2 = 'dessus'                                        # poste neuf : Dimensions seul au-dessus du groupe

    def test_reference_shown_after_the_start(self):
        """Dimensions rangé d'office au-dessus ; « Calques au-dessous de Opérations », la FAO fermée au lancement
        suivant, puis ouverte : Opérations et Calques l'un sous l'autre, Dimensions pas en onglet avec Opérations, un
        seul groupe d'onglets dans la colonne."""
        self.fao(True)
        self.choose('layers', 'au_dessous_de', 'fao_liste')
        self.fao(False)
        self.restart()
        self.fao(True)
        pump()
        blocks = [[m.objectName() for m in b] for b in self.c.blocks('droite')]
        self.assertNotIn(self.dock('dims'), self.w.tabifiedDockWidgets(self.dock('fao_liste')), f'{BEFORE_F2} {blocks}')
        self.assertLessEqual(len([b for b in blocks if len(b) > 1]), 1, f'{BEFORE_F2} — {blocks}')
        self.assertIn(['fao_liste'], blocks, f'{BEFORE_F2} — {blocks}')
        at = blocks.index(['fao_liste'])
        self.assertEqual(blocks[at + 1:at + 2], [['layers']], f'{BEFORE_F2} — {blocks}')
        self.assertEqual(self.where('layers'), ('dessous', 'fao_liste'), BEFORE_F2)
        self.assertNotEqual(self.c.state(self.dock('fao_liste'))[0], 'hors', BEFORE_F2)


class Hidden(Base):
    def test_masked_chooser_forgets_its_choice_and_takes_its_tab(self):
        """« Assistant au-dessous de Bibliothèque » ; la Bibliothèque masquée, puis l'Assistant ; la Bibliothèque
        remontrée : son onglet (round 1162) ; depuis le 29/11, la pile défaite dès la Bibliothèque masquée : le choix
        de l'Assistant oublié, remontré, il prend son onglet."""
        self.fao(True)
        self.show_right('assistant')
        self.choose('assistant', 'au_dessous_de', 'symbols')
        self.choose('symbols', 'masquer')
        self.choose('assistant', 'masquer')
        self.column([], 'les deux masqués')
        self.dock('symbols').toggleViewAction().trigger()
        pump()
        self.column([], 'la Bibliothèque remontrée : son onglet (round 1162)')
        self.assertIsNone(self.key('partage/assistant'), '29/11 : sorti de la pile')
        self.assertFalse(self.key('seul/assistant'), BEFORE_BACK)
        self.dock('assistant').toggleViewAction().trigger()
        pump()
        self.column([], '29/11 : son onglet')


if __name__ == '__main__':
    unittest.main()
