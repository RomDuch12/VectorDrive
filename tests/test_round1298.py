"""Round rmodele (demande du 07/12) : « appliquer un modèle doit être une fenetre avec arborescence et défilement dans
une colonne, replis groupes possibles ordonnancement et manipulation complète modèles et leur affichage ».

Le sous-menu « Appliquer un modèle d'usinage » du bouton Réglage… devient le panneau de colonne « Modèles FAO »
(`ui.templates_panel`) : son onglet dans sa colonne, un arbre des modèles d'avant (sans groupe : à la racine ; les
dossiers : des groupes ; les process à part sous « Mes process » ; ceux des plugins à part, en lecture seule), replis
et ordre retenus, application identique, renommer, dupliquer, supprimer, déplacer, importer, exporter, affichage,
filtre, clic droit ; jamais un modèle n'en écrase un autre, une écriture qui échoue ne perd rien.

Aucun menu n'est ouvert ni aucune fenêtre modale ; la fenêtre n'est jamais montrée à l'écran."""
import json
import os
import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmodele.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QApplication, QMenu, QMessageBox  # noqa: E402

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import model, templates as TPL  # noqa: E402

app = QApplication.instance() or QApplication([])
KEYS = ('fao/modeles_panneau/ouverts', 'fao/modeles_panneau/operations', 'fao/modeles_panneau/outils',
        'fao/modeles_panneau/machine', 'panneaux_colonnes/place/modeles_fao')
P = QAbstractItemView.DropIndicatorPosition
YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


def sample_setup():
    s = model.CamSetup(post='gcode', machine='Fraiseuse essai')
    f2 = model.CamTool(name='Fraise 2', kind='fraise', diameter=2.0, number=1)
    v30 = model.CamTool(name='Conique 30° 0,2', kind='conique', diameter=3.0, tip=0.2, angle=30, number=2)
    s.tools = [f2, v30]
    s.operations = [model.Operation(name='Contour', kind='contour', depth=3, tool_id=f2.id, sources=[1]),
                    model.Operation(name='Finition', kind='vcarve', depth=1.5, tool_id=v30.id, ref_tool_id=f2.id,
                                    sources=[2])]
    return s


def old_file(name, folder=None, description='', ops=1):
    """Un modèle tel qu'une version d'avant l'écrivait (version 1, sans `dossier` quand il n'est rangé nulle part) :
    une opération (un modèle), deux (un process, « Mes process »)."""
    s = sample_setup()
    s.operations = s.operations[:ops]
    tpl = TPL.from_setup(s, name, description)
    tpl.pop('version', None)
    if folder:
        tpl['dossier'] = folder
    d = TPL.user_dir()
    d.mkdir(parents=True, exist_ok=True)
    f = TPL._file(name)                                                   # le nom de fichier d'avant
    f.write_text(json.dumps(tpl, ensure_ascii=False, indent=1), encoding='utf-8')
    return f


def pump(n=6):
    for _ in range(n):
        app.processEvents()


def p_role():
    from vectordrive.ui.templates_panel import ROLE_KEY
    return ROLE_KEY


class Base(unittest.TestCase):
    TOP = ['g:Atelier', 'g:Vide', 'm:Ancien', 'r:', 'p:']

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        cls.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        cls.w.resize(2200, 1100)
        cls.w.show()
        pump()

    @classmethod
    def tearDownClass(cls):
        cls.w.modified = False
        for t in cls.w.docs:
            t.modified = False
        cls.w.close()
        cls.w.deleteLater()
        pump()

    def setUp(self):
        self.wipe()
        self.addCleanup(self.wipe)
        self.files = [old_file('Ancien', description='Plaque laiton'), old_file('Atelier / Gravure', 'Atelier'),
                      old_file('Atelier/Laiton / Fine', 'Atelier/Laiton', 'Gravure fine du laiton'),
                      old_file('Atelier / Gamme', 'Atelier', 'process', ops=2)]
        TPL.add_folder('Vide')
        saved = dict(plugins.REGISTRY.templates)
        plugins.REGISTRY.templates['fao'] = {'Recette fournie': dict(TPL.from_setup(sample_setup(), 'Recette fournie'),
                                                                     description='du plugin')}

        def back():
            plugins.REGISTRY.templates.clear()
            plugins.REGISTRY.templates.update(saved)
        self.addCleanup(back)
        self.w.cam_panel.save(model.CamSetup())

    def wipe(self):
        d = getattr(self.w, 'dock_templates', None)
        if d is not None:
            d.hide()
        pump()
        for k in KEYS:
            self.w.settings.remove(k)
        if TPL.user_dir().is_dir():
            shutil.rmtree(TPL.user_dir())

    def panel(self):
        return self.w.cam_panel.templates_panel(exec_dialog=False)

    def shown_panel(self):
        p = self.w.cam_panel.templates_panel()                                # montré : les touches lui arrivent
        pump()
        return p

    def top(self, p):
        return [str(p.tree.topLevelItem(i).data(0, p_role())) for i in range(p.tree.topLevelItemCount())]

    def kids(self, p, key):
        it = p.find(key)
        return [str(it.child(i).data(0, p_role())) for i in range(it.childCount())]


class Opening(Base):
    def test_opens_the_panel_in_a_column_tab(self):
        """« Appliquer un modèle d'usinage » (`CamPanel.templates_panel`) : le panneau, son onglet dans sa colonne."""
        p = self.w.cam_panel.templates_panel()
        pump()
        d = self.w.dock_templates
        self.assertEqual(d.objectName(), 'modeles_fao')
        self.assertTrue(d.isVisible())
        self.assertFalse(d.isFloating())
        self.assertIn(self.w.columns.side(d), ('gauche', 'droite'))
        self.assertTrue([m for m in self.w.tabifiedDockWidgets(d)], 'son onglet avec les autres de la colonne')
        self.assertEqual(self.w.settings.value('panneaux_colonnes/place/modeles_fao'), self.w.columns.side(d))
        self.assertIs(d.widget(), p)
        self.assertIsNotNone(p.find('m:Ancien'))
        self.assertIs(self.w.cam_panel.templates_panel(), p, 'un seul panneau, remontré')

    def test_one_fill_when_opened(self):
        from vectordrive.ui.templates_panel import TemplatesPanel
        self.panel()
        self.w.dock_templates.hide()
        pump()
        with mock.patch.object(TemplatesPanel, 'refresh', autospec=True) as fill:
            self.w.cam_panel.templates_panel()
            pump()
        self.assertEqual(fill.call_count, 1)

    def test_tree_from_old_templates(self):
        """Modèles d'avant : sans dossier à la racine, les dossiers en groupes (vides compris), les process sous
        « Mes process », ceux des plugins à part en lecture seule ; rien n'est réécrit à la lecture."""
        before = {f: f.read_bytes() for f in self.files}
        p = self.panel()
        self.assertEqual(self.top(p), self.TOP)
        self.assertEqual(self.kids(p, 'g:Atelier'), ['g:Atelier/Laiton', 'm:Atelier / Gravure'])
        self.assertEqual(self.kids(p, 'g:Atelier/Laiton'), ['m:Atelier/Laiton / Fine'])
        self.assertEqual(self.kids(p, 'r:'), ['q:Atelier'])
        self.assertEqual(self.kids(p, 'q:Atelier'), ['m:Atelier / Gamme'])
        self.assertEqual(self.kids(p, 'p:'), ['m:Recette fournie'])
        self.assertTrue(p.find('g:Atelier').text(0).startswith('Atelier  (2)'))
        self.assertEqual(p.find('m:Atelier / Gravure').text(0).split('  ')[0], 'Gravure')
        fourni = p.find('m:Recette fournie')
        self.assertFalse(fourni.flags() & Qt.ItemFlag.ItemIsDragEnabled)
        self.assertTrue(p.find('m:Ancien').flags() & Qt.ItemFlag.ItemIsDragEnabled)
        self.assertFalse(p.find('m:Ancien').flags() & Qt.ItemFlag.ItemIsDropEnabled)
        self.assertTrue(p.find('g:Atelier').flags() & Qt.ItemFlag.ItemIsDropEnabled)
        self.assertFalse(p.find('r:').flags() & Qt.ItemFlag.ItemIsDragEnabled)
        self.assertEqual({f: f.read_bytes() for f in self.files}, before)
        self.assertEqual(p.tree.verticalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerPixel)

    def test_follows_the_palette(self):
        """La palette refaite (un modèle enregistré ailleurs) : le panneau affiché la suit ; refaite par lui, elle ne
        le refait pas une seconde fois."""
        p = self.shown_panel()
        old_file('Externe')
        self.w.cam_palette.refresh()
        self.assertIsNotNone(p.find('m:Externe'))
        with mock.patch.object(p, 'refresh') as fill:
            p._changed()
        fill.assert_called_once_with()


class Folding(Base):
    def test_fold_remembered(self):
        from vectordrive.ui.templates_panel import TemplatesPanel
        p = self.panel()
        g = p.find('g:Atelier')
        self.assertFalse(g.isExpanded())                                      # replié d'office
        g.setExpanded(True)
        p.find('g:Atelier/Laiton').setExpanded(True)
        p.refresh()
        self.assertTrue(p.find('g:Atelier').isExpanded())
        self.assertTrue(p.find('g:Atelier/Laiton').isExpanded())
        p.find('g:Atelier/Laiton').setExpanded(False)
        other = TemplatesPanel(self.w)                                        # relu des réglages
        self.addCleanup(other.deleteLater)
        self.assertTrue(other.find('g:Atelier').isExpanded())
        self.assertFalse(other.find('g:Atelier/Laiton').isExpanded())
        self.assertFalse(other.find('q:Atelier').isExpanded(), 'le groupe de process du même nom : à part')
        p.find('g:Atelier').setExpanded(False)
        p.refresh()
        self.assertFalse(p.find('g:Atelier').isExpanded())

    def test_filter(self):
        p = self.panel()
        p.filter.setText('LAITON')                                            # sans casse ; nom, groupe, description
        shown = [str(it.data(0, p_role())) for it in p.items() if not it.isHidden()]
        self.assertIn('m:Ancien', shown)                                      # (sa description)
        self.assertIn('m:Atelier/Laiton / Fine', shown)                       # (son groupe)
        self.assertNotIn('m:Atelier / Gravure', shown)
        self.assertNotIn('m:Atelier / Gamme', shown)
        self.assertNotIn('m:Recette fournie', shown)
        self.assertNotIn('g:Vide', shown)
        self.assertTrue(p.find('g:Atelier').isExpanded(), 'ses groupes dépliés')
        p.filter.setText('fraise contour')                                    # outils et opérations aussi
        self.assertFalse(p.find('m:Recette fournie').isHidden())
        p.filter.clear()
        self.assertFalse(any(it.isHidden() for it in p.items()))
        self.assertFalse(p.find('g:Atelier').isExpanded(), 'les replis retenus reviennent (pas ceux du filtre)')
        self.assertEqual(p.opened(), set())


class Ordering(Base):
    def test_up_down_remembered(self):
        from vectordrive.ui.templates_panel import TemplatesPanel
        p = self.panel()
        self.assertEqual(p.move(-1, 'm:Ancien'), 'm:Ancien')
        self.assertEqual(self.top(p), ['g:Atelier', 'm:Ancien', 'g:Vide', 'r:', 'p:'])
        p.move(-1, 'm:Ancien')
        self.assertEqual(self.top(p), ['m:Ancien', 'g:Atelier', 'g:Vide', 'r:', 'p:'])
        other = TemplatesPanel(self.w)
        self.addCleanup(other.deleteLater)
        self.assertEqual(self.top(other), ['m:Ancien', 'g:Atelier', 'g:Vide', 'r:', 'p:'], 'ordre retenu')
        self.assertEqual(TPL.order()[:1], ['m:Ancien'])
        p.move(1, 'g:Vide')                                                   # déjà au bout : rien
        self.assertEqual(self.top(p), ['m:Ancien', 'g:Atelier', 'g:Vide', 'r:', 'p:'])

    def test_between_groups(self):
        p = self.panel()
        p.find('g:Atelier').setExpanded(True)
        key = p.move(1, 'm:Ancien')                                           # au bout de la racine : reste
        self.assertEqual(self.top(p), self.TOP)
        self.assertEqual(key, 'm:Ancien')
        key = p.move(-1, 'm:Ancien')                                          # Vide, replié : par-dessus
        key = p.move(-1, key)                                                 # Atelier déplié : en entrant par le bas
        self.assertEqual(key, 'm:Atelier / Ancien')
        self.assertEqual(self.kids(p, 'g:Atelier')[-1], 'm:Atelier / Ancien')
        self.assertEqual(TPL.user_templates()['Atelier / Ancien']['dossier'], 'Atelier')
        key = p.move_keys([key], 'Atelier', 'm:Atelier / Gravure')[0]         # devant Gravure
        self.assertEqual(self.kids(p, 'g:Atelier'), ['g:Atelier/Laiton', 'm:Atelier / Ancien', 'm:Atelier / Gravure'])
        p.move(-1, key)
        key = p.move(-1, key)                                                 # en tête du groupe : en sort, devant lui
        self.assertEqual(key, 'm:Ancien')
        self.assertEqual(self.top(p)[:2], ['m:Ancien', 'g:Atelier'])
        p.find('g:Vide').setExpanded(False)
        self.assertEqual(p.move_keys(['g:Atelier/Laiton'], 'Vide'), ['g:Vide/Laiton'])   # un groupe dans un autre
        self.assertIn('Vide/Laiton / Fine', TPL.user_templates())
        self.assertEqual(p.move_keys(['g:Vide'], 'Vide/Laiton'), [], 'jamais dans lui-même')
        TPL.add_folder('Vide/Atelier')
        self.assertEqual(p.move_keys(['g:Atelier'], 'Vide'), [], 'jamais fusionné avec un groupe du même nom')
        self.assertIn('Atelier / Gravure', TPL.user_templates())

    def test_drop_targets(self):
        p = self.panel()
        p.find('g:Atelier').setExpanded(True)
        self.assertEqual(p.drop_target(p.find('g:Atelier'), P.OnItem), ('g', 'Atelier', None))
        self.assertEqual(p.drop_target(p.find('m:Atelier / Gravure'), P.AboveItem),
                         ('g', 'Atelier', 'm:Atelier / Gravure'))
        self.assertEqual(p.drop_target(p.find('g:Atelier/Laiton'), P.BelowItem),
                         ('g', 'Atelier', 'm:Atelier / Gravure'))
        self.assertEqual(p.drop_target(p.find('m:Ancien'), P.BelowItem), ('g', '', None))
        self.assertEqual(p.drop_target(None, P.OnViewport), ('g', '', None))
        self.assertEqual(p.drop_target(p.find('r:'), P.OnItem), ('q', '', None))
        self.assertEqual(p.drop_target(p.find('q:Atelier'), P.OnItem), ('q', 'Atelier', None))
        self.assertIsNone(p.drop_target(p.find('m:Recette fournie'), P.AboveItem), 'chez les plugins : refusé')
        p.select('m:Recette fournie')
        self.assertEqual(p.movable_keys(), [], 'un modèle des plugins ne se déplace pas')
        p.select('g:Atelier')
        p.find('m:Atelier / Gravure').setSelected(True)
        p.find('m:Atelier / Gamme').setSelected(True)
        self.assertEqual(p.movable_keys(), ['g:Atelier', 'm:Atelier / Gamme'], 'le contenu suit son groupe, pas les '
                                                                               'process du même dossier')

    def test_process_stay_on_their_side(self):
        p = self.panel()
        self.assertEqual(p.move_keys(['g:Atelier'], 'Vide'), ['g:Vide/Atelier'])
        self.assertIn('Vide/Atelier / Gravure', TPL.user_templates())
        self.assertIn('Atelier / Gamme', TPL.user_templates(), 'le process ne suit pas le groupe de modèles')
        self.assertEqual(p.move_keys(['m:Ancien'], 'Atelier', None, zone='q'), [], 'un modèle chez les process')
        self.assertEqual(p.move_keys(['m:Atelier / Gamme'], 'Vide', None, zone='g'), [], 'et l’inverse')
        self.assertEqual(p.move_keys(['m:Atelier / Gamme'], '', None, zone='q'), ['m:Gamme'])
        self.assertIn('m:Gamme', self.kids(p, 'r:'))

    def test_dropped_on_the_background(self):
        """Un modèle glissé dans le fond de l'arbre : hors de son groupe, à la fin ; Qt ne touche pas l'arbre."""
        from PySide6.QtCore import QMimeData, QPointF
        from PySide6.QtGui import QDropEvent
        p = self.shown_panel()
        p.select('m:Atelier / Gravure')
        vp = p.tree.viewport()
        ev = QDropEvent(QPointF(5, vp.height() - 2), Qt.DropAction.MoveAction, QMimeData(),
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        p.tree.dropEvent(ev)
        self.assertEqual(ev.dropAction(), Qt.DropAction.IgnoreAction)
        pump()
        self.assertIn('Gravure', TPL.user_templates())
        self.assertEqual(TPL.user_templates()['Gravure']['dossier'], '')
        self.assertEqual(self.top(p), ['g:Atelier', 'g:Vide', 'm:Ancien', 'm:Gravure', 'r:', 'p:'])

    def test_sort_by_name(self):
        p = self.panel()
        p.move(-1, 'm:Ancien')
        p.move(-1, 'm:Ancien')
        p.sort_by_name('m:Ancien')
        self.assertEqual(self.top(p), self.TOP)


class Applying(Base):
    def test_same_operations_as_the_old_menu(self):
        """Le modèle appliqué par le panneau : les mêmes opérations et outils que par l'ancien sous-menu."""
        cp = self.w.cam_panel
        cp.apply_template('Atelier / Gamme', exec_dialog=False)
        old = cp.setup()
        cp.save(model.CamSetup())
        p = self.panel()
        report = p.apply('m:Atelier / Gamme', exec_dialog=False)
        new = cp.setup()
        self.assertTrue(report)

        def sig(s):
            tools = {t.id: (t.kind, t.diameter, t.number) for t in s.tools}
            ops = [(o.kind, o.name, o.depth, o.sources, tools[o.tool_id]) for o in s.operations]
            return ops, sorted(tools.values())
        self.assertEqual(sig(new), sig(old))
        self.assertEqual(len(new.operations), 2)

    def test_double_click_enter_and_button(self):
        p = self.shown_panel()
        with mock.patch.object(self.w.cam_panel, 'apply_template', return_value=['ok']) as apply:
            p.activate(p.find('m:Ancien'))
            p.select('m:Atelier / Gravure')
            p.tree.setFocus()
            QTest.keyClick(p.tree, Qt.Key.Key_Return)
            p.select('m:Recette fournie')
            p.buttons['apply'].click()
            p.activate(p.find('g:Vide'))                                      # un groupe : pas appliqué
        self.assertEqual([c.args[0] for c in apply.call_args_list], ['Ancien', 'Atelier / Gravure', 'Recette fournie'])


class Managing(Base):
    def test_rename(self):
        p = self.shown_panel()
        p.move(-1, 'm:Ancien')
        self.assertEqual(p.rename('m:Ancien', 'Plaque'), 'm:Plaque')
        self.assertIn('Plaque', TPL.user_templates())
        self.assertNotIn('Ancien', TPL.user_templates())
        self.assertEqual(self.top(p), ['g:Atelier', 'm:Plaque', 'g:Vide', 'r:', 'p:'], 'sa place gardée')
        p.find('g:Atelier').setExpanded(True)
        self.assertEqual(p.rename('g:Atelier', 'Atelier 2'), 'g:Atelier 2')
        self.assertIn('Atelier 2 / Gravure', TPL.user_templates())
        self.assertIn('Atelier 2/Laiton / Fine', TPL.user_templates())
        self.assertIn('Atelier / Gamme', TPL.user_templates(), 'le process du même dossier : pas renommé')
        self.assertTrue(p.find('g:Atelier 2').isExpanded(), 'son repli le suit')
        self.assertEqual(self.top(p)[0], 'g:Atelier 2')
        self.assertEqual(p.rename('q:Atelier', 'Gammes'), 'q:Gammes')
        self.assertIn('Gammes / Gamme', TPL.user_templates())
        self.assertIsNone(p.rename('m:Recette fournie', 'X'), 'lecture seule')
        with mock.patch.object(p, 'rename') as ren:
            p.select('m:Plaque')
            p.tree.setFocus()
            QTest.keyClick(p.tree, Qt.Key.Key_F2)
        ren.assert_called_once_with()

    def test_duplicate(self):
        p = self.panel()
        p.move(-1, 'm:Ancien')
        self.assertEqual(p.duplicate(['m:Ancien']), ['Ancien (copie)'])
        self.assertEqual(self.top(p)[:3], ['g:Atelier', 'm:Ancien', 'm:Ancien (copie)'], 'juste après')
        self.assertEqual(p.duplicate(['m:Ancien']), ['Ancien (copie) (2)'])
        self.assertEqual(p.duplicate(['m:Atelier / Gravure']), ['Atelier / Gravure (copie)'])
        self.assertEqual(p.duplicate(['m:Recette fournie']), ['Recette fournie (copie)'])
        copy = TPL.user_templates()['Recette fournie (copie)']
        self.assertEqual(copy['description'], 'du plugin')
        self.assertEqual(len(copy['operations']), 2)
        self.assertEqual(p.origin('m:Recette fournie (copie)'), 'utilisateur')

    def test_delete_with_confirmation(self):
        p = self.shown_panel()
        with mock.patch.object(QMessageBox, 'question', return_value=NO) as ask:
            self.assertEqual(p.delete(['m:Ancien']), 0)
        ask.assert_called_once()
        self.assertEqual(ask.call_args.args[4], NO, 'Non d’office')
        self.assertIn('Ancien', TPL.user_templates())
        with mock.patch.object(QMessageBox, 'question', return_value=YES) as ask:
            self.assertEqual(p.delete(['m:Ancien', 'g:Atelier', 'm:Atelier / Gravure']), 3)
        self.assertIn('3 modèle(s), 0 process et 1 groupe(s)', ask.call_args.args[2])
        self.assertEqual(set(TPL.user_templates()), {'Atelier / Gamme'}, 'le process du même dossier : gardé')
        self.assertEqual(self.top(p), ['g:Vide', 'r:', 'p:'])
        with mock.patch.object(QMessageBox, 'question', return_value=YES) as ask:
            self.assertEqual(p.delete(['q:Atelier']), 1)
        self.assertIn('0 modèle(s), 1 process et 1 groupe(s)', ask.call_args.args[2])
        self.assertEqual(p.delete(['m:Recette fournie'], confirm=False), 0, 'lecture seule')
        with mock.patch.object(p, 'delete') as dele:
            p.select('g:Vide')
            p.tree.setFocus()
            QTest.keyClick(p.tree, Qt.Key.Key_Delete)
        dele.assert_called_once_with()

    def test_new_template_and_group(self):
        cp = self.w.cam_panel
        cp.save(sample_setup())
        cp.ops.clearSelection()                                               # aucune choisie : toutes
        p = self.panel()
        p.select('g:Atelier')
        self.assertEqual(p.new_template('Toutes'), 'Toutes', 'deux opérations : un process, à la racine des process')
        self.assertEqual(len(TPL.user_templates()['Toutes']['operations']), 2)
        self.assertIn('m:Toutes', self.kids(p, 'r:'))
        p.select('q:Atelier')
        self.assertEqual(p.new_template('Autre'), 'Atelier / Autre')
        self.assertIn('m:Atelier / Autre', self.kids(p, 'q:Atelier'))
        cp.ops.clearSelection()
        cp.ops.selectRow(1)
        p.select('m:Ancien')
        self.assertEqual(p.new_template('Une'), 'Une')
        one = TPL.user_templates()['Une']
        self.assertEqual([o['name'] for o in one['operations']], ['Finition'], 'les opérations choisies')
        self.assertEqual(self.top(p).index('m:Une'), self.top(p).index('m:Ancien') + 1)
        p.select('g:Atelier')
        self.assertEqual(p.new_group('Neuf'), 'Atelier/Neuf')
        self.assertIn('Atelier/Neuf', TPL.user_folders())
        self.assertTrue(p.find('g:Atelier/Neuf') is not None and p.find('g:Atelier').isExpanded())
        self.assertEqual(p.move_to_group(['m:Une'], 'Atelier/Neuf'), ['m:Atelier/Neuf / Une'])

    def test_import_export(self):
        p = self.panel()
        out = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out, True)
        one = p.export(['m:Ancien'], str(out / 'un.json'))
        self.assertEqual(json.loads(one.read_text(encoding='utf-8'))['name'], 'Ancien')
        many = p.export(['g:Atelier', 'm:Recette fournie'], str(out / 'tous.json'))
        data = json.loads(many.read_text(encoding='utf-8'))
        self.assertEqual(data['format'], 'vectordrive-modeles-fao')
        self.assertEqual(sorted(t['name'] for t in data['modeles']),
                         ['Atelier / Gravure', 'Atelier/Laiton / Fine', 'Recette fournie'])
        p.delete(['g:Atelier'], confirm=False)
        (out / 'abime.json').write_text('{', encoding='utf-8')
        got = p.import_files([str(many), str(one), str(out / 'abime.json')])
        self.assertEqual(sorted(got), ['Ancien (2)', 'Atelier / Gravure', 'Atelier/Laiton / Fine', 'Recette fournie'])
        self.assertIn('abime.json', p.note.text())
        self.assertIsNotNone(p.find('m:Atelier / Gravure'))
        te = {'name': 'Gravure TE', 'tools': [], 'operations': [{'kind': 'contour', 'name': 'x'}]}
        with mock.patch('vectordrive.cam.ttpl.read', side_effect=lambda _p: dict(te)):
            got = p.import_files([str(out / 'a.ttpl')]) + p.import_files([str(out / 'a.ttpl')])
        self.assertEqual(got, ['TypeEdit : Gravure TE', 'TypeEdit : Gravure TE (2)'], 'nom pris : un numéro')


class Safety(Base):
    def test_never_overwrites_through_the_file_name(self):
        """« Plaque laiton » et « Plaque_laiton » ont le même fichier : jamais l'un n'écrase l'autre."""
        keep = old_file('Plaque_laiton', description='à garder')
        old_file('laiton')
        self.assertIsNone(TPL.rename_template('Ancien', 'Plaque laiton'))
        self.assertIsNone(TPL.set_folder('laiton', 'Plaque'))
        self.assertEqual(json.loads(keep.read_text(encoding='utf-8'))['description'], 'à garder')
        self.assertIn('Ancien', TPL.user_templates())
        self.assertIn('laiton', TPL.user_templates())
        self.assertEqual(TPL.rename_template('Ancien', 'ancien 2'), 'ancien 2')     # son propre fichier : permis
        p = self.panel()
        self.assertIsNone(p.rename('m:ancien 2', 'Plaque laiton'))
        self.w.cam_panel.save(sample_setup())
        self.assertEqual(p.new_template('Plaque laiton'), 'Plaque laiton (2)')
        old_file('Gravure_copie')
        self.assertEqual(p.duplicate(['m:Atelier / Gravure']), ['Atelier / Gravure (copie)'])
        TPL.save_user(dict(TPL.user_templates()['laiton'], name='Plaque_laiton_copie'))
        p.refresh()
        self.assertEqual(p.duplicate(['m:Plaque_laiton']), ['Plaque_laiton (copie) (2)'], 'son fichier est pris')
        self.assertEqual(json.loads(keep.read_text(encoding='utf-8'))['description'], 'à garder')
        self.assertEqual(len(TPL.user_templates()), 11)

    def test_failed_write_loses_nothing(self):
        src = TPL._file('Ancien')
        with mock.patch.object(TPL, 'save_user', side_effect=OSError('disque plein')):
            with self.assertRaises(OSError):
                TPL.rename_template('Ancien', 'Autre')
            with self.assertRaises(OSError):
                TPL.set_folder('Ancien', 'Ailleurs')
        self.assertTrue(src.is_file())
        self.assertEqual(set(TPL.user_templates()), {'Ancien', 'Atelier / Gravure', 'Atelier/Laiton / Fine',
                                                     'Atelier / Gamme'})
        with mock.patch.object(TPL, '_order_file', return_value=src / '.ordre'):     # (un fichier pour dossier)
            self.assertFalse(TPL.set_order(['m:Ancien']))
            self.assertEqual(TPL.rename_template('Ancien', 'Autre'), 'Autre', 'l’ordre n’empêche rien')
        p = self.panel()
        self.w.cam_panel.save(sample_setup())
        with mock.patch.object(TPL, 'save_user', side_effect=OSError('disque plein')), \
                mock.patch.object(QMessageBox, 'warning') as warn:
            self.assertEqual(p.duplicate(['m:Autre']), [])
            self.assertIsNone(p.rename('m:Autre', 'Encore'))
            self.assertIsNone(p.new_template('Neuf'))
            self.assertEqual(p.move_keys(['m:Autre'], 'Atelier'), [])
            self.assertEqual(p.import_files([str(src.parent / 'Autre.json')]), [])
        self.assertEqual(warn.call_count, 5)
        self.assertIn('disque plein', p.note.text())
        self.assertIn('Autre', TPL.user_templates())
        with mock.patch.object(QMessageBox, 'warning') as warn:
            self.assertIsNone(p.export(['m:Autre'], str(src.parent / 'absent' / 'x.json')))
        warn.assert_called_once()
        with mock.patch.object(TPL, 'delete_user', side_effect=OSError('verrouillé')), \
                mock.patch.object(QMessageBox, 'warning') as warn:
            self.assertEqual(p.delete(['m:Autre'], confirm=False), 0)
        warn.assert_called_once()
        self.assertIn('verrouillé', p.note.text(), 'la note de l’échec reste')

    def test_temporary_file_removed_on_failure(self):
        tmp = TPL._file('Ancien').with_name(TPL._file('Ancien').name + '.tmp')
        with mock.patch.object(pathlib.Path, 'replace', side_effect=OSError('refusé')):
            with self.assertRaises(OSError):
                TPL.save_user(dict(TPL.user_templates()['Ancien']))
            self.assertFalse(TPL.set_order(['m:Ancien']))
        self.assertFalse(tmp.exists())
        self.assertFalse(list(TPL.user_dir().glob('*.tmp')))
        self.assertIn('Ancien', TPL.user_templates())

    def test_group_moves_whole_or_not_at_all(self):
        """Un groupe renommé ou déplacé dont un modèle tomberait sur un nom (ou un fichier) pris : rien ne bouge, la
        note le dit ; les noms de groupe sans casse."""
        old_file('Bis_Gravure')                              # le fichier qu'aurait « Bis / Gravure »
        p = self.panel()
        self.assertIsNone(p.rename('g:Atelier', 'Bis'))
        self.assertIn('Gravure', p.note.text())
        self.assertIn('Atelier/Laiton / Fine', TPL.user_templates(), 'pas une partie seulement')
        self.assertIn('Atelier / Gravure', TPL.user_templates())
        TPL.add_folder('Dest')
        old_file('Dest_Atelier_Gravure')                     # celui de « Dest/Atelier / Gravure »
        p.refresh()
        self.assertEqual(p.move_keys(['g:Atelier'], 'Dest'), [])
        self.assertIn('Atelier/Laiton / Fine', TPL.user_templates())
        self.assertIn('laissé en place', p.note.text())
        self.assertIsNone(p.rename('g:Atelier', 'vide'), 'le groupe « Vide » existe (casse ignorée)')
        self.assertEqual(p.new_group('VIDE', parent=''), 'Vide')
        self.assertEqual(p.rename('g:Atelier', 'ATELIER'), 'g:ATELIER', 'sa propre casse : permis')
        self.assertIn('ATELIER / Gravure', TPL.user_templates())
        self.assertIn('Atelier / Gamme', TPL.user_templates(), 'le process ne suit pas')

    def test_side_refusal_said_apart(self):
        p = self.panel()
        self.assertEqual(p.move_keys(['m:Ancien'], 'Atelier', None, zone='q'), [])
        self.assertIn('à part', p.note.text())
        self.assertNotIn('Déjà un modèle', p.note.text())


class Followups(Base):
    def test_group_button_on_the_process_side(self):
        p = self.panel()
        p.select('q:Atelier')
        self.assertFalse(p.buttons['group'].isEnabled())
        self.assertIsNone(p.new_group('Neuf'))
        self.assertNotIn('Neuf', TPL.user_folders())
        p.select('g:Atelier')
        self.assertTrue(p.buttons['group'].isEnabled())

    def test_old_commands_refresh_palette_and_panel(self):
        p = self.shown_panel()
        cp = self.w.cam_panel
        cp.save(sample_setup())
        cp.ops.clearSelection()
        cp.ops.selectRow(0)
        cp.save_op_template('Op seule')
        self.assertIsNotNone(p.find('m:Op seule'))
        te = {'name': 'Gravure TE', 'tools': [], 'operations': [{'kind': 'contour', 'name': 'x'}]}
        with mock.patch('vectordrive.cam.ttpl.read', side_effect=lambda _p: dict(te)):
            cp.import_ttpl('a.ttpl')
        self.assertIsNotNone(p.find('m:TypeEdit : Gravure TE'))
        with mock.patch('PySide6.QtWidgets.QInputDialog.getItem', return_value=('Op seule', True)):
            cp.delete_template()
        self.assertIsNone(p.find('m:Op seule'))

    def test_drag_and_filter_read_once(self):
        from PySide6.QtWidgets import QTreeWidget
        p = self.panel()
        with mock.patch.object(TPL, 'all_templates', wraps=TPL.all_templates) as every:
            for t in ('l', 'la', 'lai', 'lait'):
                p.filter.setText(t)
        self.assertEqual(every.call_count, 1)
        p.filter.clear()
        seen = []
        p.select('m:Ancien')
        with mock.patch.object(QTreeWidget, 'startDrag', lambda tree, _a: seen.append(list(tree.drag_keys))), \
                mock.patch.object(p, 'movable_keys', wraps=p.movable_keys) as mk:
            p.tree.startDrag(Qt.DropAction.MoveAction)
        self.assertEqual(seen, [['m:Ancien']])
        self.assertEqual(mk.call_count, 1)
        self.assertIsNone(p.tree.drag_keys)

    def test_process_folder_keeps_its_place(self):
        TPL.set_order(['q:Atelier', 'g:Atelier'])
        self.assertEqual(self.w.cam_palette.rename_process_folder('Atelier', 'Atelier2'), 1)
        self.assertEqual(TPL.order()[:2], ['q:Atelier2', 'g:Atelier'])


class Display(Base):
    def test_context_menu(self):
        p = self.shown_panel()
        p.select('m:Ancien')
        m = p.menu(p.tree.visualItemRect(p.find('m:Ancien')).center(), exec_menu=False)
        self.addCleanup(m.deleteLater)
        texts = {a.text(): a for a in m.actions()}
        for t in ('Appliquer au dessin…', 'Nouveau modèle depuis les opérations…', 'Nouveau groupe…', 'Renommer…',
                  'Dupliquer', 'Supprimer…', 'Monter', 'Descendre', 'Déplacer dans un groupe…', 'Trier par nom',
                  'Importer des modèles…', 'Exporter…', 'Affichage', 'Actualiser', 'Disposition'):
            self.assertIn(t, texts)
        self.assertTrue(texts['Renommer…'].isEnabled())
        p.select('m:Recette fournie')
        m2 = p.menu(p.tree.visualItemRect(p.find('m:Recette fournie')).center(), exec_menu=False)
        self.addCleanup(m2.deleteLater)
        texts = {a.text(): a for a in m2.actions()}
        self.assertFalse(texts['Renommer…'].isEnabled())
        self.assertFalse(texts['Supprimer…'].isEnabled())
        self.assertTrue(texts['Dupliquer'].isEnabled())
        self.assertTrue(texts['Appliquer au dessin…'].isEnabled())
        more = p.fill_menu(p.more_menu, more=True)
        self.assertIn('Exporter…', [a.text() for a in more.actions()])
        self.assertNotIn('Renommer…', [a.text() for a in more.actions()])

    def test_what_is_shown(self):
        p = self.panel()
        gamme = 'm:Atelier / Gamme'
        self.assertEqual(p.find(gamme).childCount(), 0)
        self.assertIn('T1 Fraise 2 (+1)', p.find(gamme).text(0))             # outils, d'office
        p.set_shown('operations', True)
        kids = [p.find(gamme).child(i).text(0) for i in range(p.find(gamme).childCount())]
        self.assertEqual(kids, ['Contour — T1 Fraise 2 — 3 mm', 'Finition — T2 Conique 30° 0,2 — 1.5 mm'])
        p.set_shown('machine', True)
        self.assertIn('[Fraiseuse essai]', p.find(gamme).text(0))
        p.set_shown('outils', False)
        self.assertNotIn('Fraise 2', p.find(gamme).text(0))
        view = p.fill_menu(p.more_menu, more=True).findChild(QMenu, 'affichage')
        checks = {a.data(): a.isChecked() for a in view.actions() if a.isCheckable()}
        self.assertEqual(checks, {'operations': True, 'outils': False, 'machine': True})
        with mock.patch.object(self.w.cam_panel, 'apply_template') as apply:
            p.activate(p.find(gamme).child(1))                                # une opération : son modèle
        apply.assert_called_once_with('Atelier / Gamme')


if __name__ == '__main__':
    unittest.main()
