"""Round rchoix (demande du 29/11) : « Calcul de parcours : choix outil reprend la disposition/affichage de mes
outils » — la fenêtre « Choisir un outil » du formulaire d'opération montre l'arbre de la bibliothèque d'outils (mêmes
groupes « 📚 », mêmes dossiers dans le même ordre, dossiers vides compris, mêmes familles, tous les outils des plugins
même ceux déjà dans Mes outils) et en reprend les réglages : colonnes et largeurs, tri, dossiers ouverts ou fermés
(retenus d'une fenêtre à l'autre, sauf ce que le choix déplie de lui-même) ; ses réglages d'avant repris une fois."""
import json
import os
import re
import tempfile
import types
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rchoix.ini'))
os.environ.setdefault('VECTORDRIVE_TOOLS', os.path.join(tempfile.mkdtemp(), 'tools.json'))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from vectordrive.cam import model, toollib  # noqa: E402

app = QApplication.instance() or QApplication([])
ROLE = Qt.ItemDataRole.UserRole
LIB = 'Lib rchoix'
COUNT = re.compile(r'\s{2}\(\d+\)$')
BEFORE = 'avant : « Choisir un outil » avait sa propre disposition'


class Settings(dict):
    def value(self, k, d=None):
        return self.get(k, d)

    def setValue(self, k, v):                                         # noqa: N802
        self[k] = v

    def remove(self, k):
        self.pop(k, None)


class Parent(QWidget):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings


class Panel:
    """Le panneau FAO de la bibliothèque, réduit à ce qu'elle en lit : les outils du document."""

    def __init__(self, tools):
        self._setup = types.SimpleNamespace(tools=tools, post='')

    def setup(self):
        return self._setup


def later(w):
    """Libérer `w` à la fin de l'essai (déjà libérée à sa fermeture : rien)."""
    def free():
        try:
            w.deleteLater()
        except RuntimeError:
            pass
    return free


def tool(name, kind='fraise', d=3.0, angle=0.0, folder='', ref=''):
    t = model.CamTool(name=name, kind=kind, diameter=d, angle=angle, ref=ref)
    t.folder = folder
    return t


def rows(tree):
    """(profondeur, libellé) de chaque ligne, dans l'ordre de l'arbre : les dossiers sans leur nombre d'outils, les
    outils par leur nom."""
    out = []

    def walk(it, depth):
        text = it.text(0)
        out.append((depth, text.split(' — ')[0] if it.data(0, ROLE) else COUNT.sub('', text)))
        for i in range(it.childCount()):
            walk(it.child(i), depth + 1)
    for i in range(tree.topLevelItemCount()):
        walk(tree.topLevelItem(i), 0)
    return out


def find(tree, *labels):
    """La ligne au chemin `labels` (libellés sans le nombre d'outils)."""
    items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    it = None
    for lab in labels:
        it = next((x for x in items if COUNT.sub('', x.text(0)).split(' — ')[0] == lab), None)
        if it is None:
            raise AssertionError(f'pas de « {lab} »')
        items = [it.child(i) for i in range(it.childCount())]
    return it


class SameAsMyTools(unittest.TestCase):

    def setUp(self):
        from vectordrive import plugins
        self.s = Settings()
        self.parent = Parent(self.s)
        self.addCleanup(self.parent.deleteLater)
        self.path = toollib.default_path()                                       # Mes outils (dossier d'essai)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.addCleanup(lambda: self.path.unlink(missing_ok=True))
        # rangés à la main : Gravure avant Atelier, le plus gros d'abord (pas l'ordre alphabétique ni celui des Ø)
        self.g6 = tool('Grav 6', d=6.0, folder='Gravure')
        self.g1 = tool('Grav 1', 'conique', 1.0, 30.0, folder='Gravure')
        self.a8 = tool('Ate 8', d=8.0, folder='Atelier/Fraises')
        self.a2 = tool('Ate 2', d=2.0, folder='Atelier/Fraises')
        self.p3 = tool('Plug 3 repris', d=3.0, ref='P-3', folder='Reprises')    # un outil du plugin, déjà copié
        self.mine = [self.g6, self.g1, self.a8, self.a2, self.p3]
        toollib.save(self.mine, self.path, ['Vide'])                             # et un dossier encore vide
        self.plug = [tool('Plug 6', d=6.0, ref='P-6'), tool('Plug V90', 'conique', 3.0, 90.0, ref='P-V90'),
                     tool('Plug 3', d=3.0, ref='P-3')]
        self.doc = [tool('Doc 4', d=4.0), tool('Doc V60', 'conique', 2.0, 60.0)]
        plugins.reset()
        api = plugins.Api(plugins.REGISTRY, plugins.PluginInfo('essairchoix', name='Essai'))
        api.add_tool_library(LIB, lambda: [model.CamTool.from_dict(t.to_dict()) for t in self.plug])
        self.addCleanup(plugins.reset)

    def library(self, panel=None):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(self.parent, panel, self.path)
        self.addCleanup(later(dlg))
        dlg.show()
        app.processEvents()
        return dlg

    def picker(self, doc=(), current=None):
        from vectordrive.ui.tool_picker import ToolPickerDialog
        lib = {t.id: t for t in toollib.with_plugins(toollib.load(self.path))}     # celle du formulaire
        dlg = ToolPickerDialog(None, list(doc), lib, current=current, settings=self.s)
        self.addCleanup(later(dlg))
        dlg.show()
        app.processEvents()
        return dlg

    def test_same_tree_as_the_library(self):
        lib = self.library(Panel(self.doc))
        want = rows(lib.tree)
        lib.reject()
        pick = self.picker(self.doc, current=self.doc[1].id)
        self.assertEqual(rows(pick.tree), want, BEFORE)
        self.assertEqual([lab for d, lab in want if d == 0], ['📚 ' + LIB, '📚 Outils du document', '📚 Mes outils'])
        mine = find(pick.tree, '📚 Mes outils')
        self.assertEqual([mine.child(i).text(0) for i in range(mine.childCount())],
                         ['📁 Gravure', '📁 Atelier', '📁 Reprises', '📁 Vide'])
        self.assertFalse(find(pick.tree, '📚 Mes outils', '📁 Vide').isHidden())   # dossier vide montré
        plug = find(pick.tree, '📚 ' + LIB)
        self.assertEqual(plug.text(0), f'📚 {LIB}  (3)')                          # Plug 3 aussi, déjà dans Mes outils
        grav = find(pick.tree, '📚 Mes outils', '📁 Gravure')
        self.assertEqual([grav.child(i).data(0, ROLE) for i in range(grav.childCount())],
                         ['lib:' + self.g6.id, 'lib:' + self.g1.id])                  # dans leur ordre rangé
        cur = pick.tree.currentItem()                                             # l'outil de l'opération
        self.assertEqual(cur.data(0, ROLE), self.doc[1].id)
        self.assertEqual(cur.parent().text(0), '📁 Con 60')                       # le document par famille

    def test_columns_and_widths_of_the_library(self):
        from vectordrive.ui import tool_columns as TC
        lib = self.library()
        c = TC.KEYS.index('feed')
        lib.tree.header().setSectionHidden(c, False)                              # l'avance montrée, élargie :
        lib.tree.header().resizeSection(c, 137)                                   # retenue par la bibliothèque
        lib.reject()
        pick = self.picker()
        h = pick.tree.header()
        self.assertFalse(h.isSectionHidden(c), BEFORE)
        self.assertEqual(h.sectionSize(c), 137)
        h.moveSection(h.visualIndex(c), 1)                                        # rangée dans le choix : la
        pick.reject()                                                             # bibliothèque la montre là aussi
        again = self.library()
        self.assertEqual(again.tree.header().visualIndex(c), 1)

    def test_sort_of_the_library(self):
        lib = self.library()
        lib.tree.header().setSortIndicator(1, Qt.SortOrder.DescendingOrder)        # Ø décroissant
        lib.reject()
        pick = self.picker()
        self.assertEqual(pick.tree.sortColumn(), 1, BEFORE)
        self.assertEqual(pick.tree.header().sortIndicatorOrder(), Qt.SortOrder.DescendingOrder)
        fr = find(pick.tree, '📚 Mes outils', '📁 Atelier', '📁 Fraises')
        self.assertEqual([fr.child(i).text(1) for i in range(fr.childCount())], ['8', '2'])

    def test_folders_open_as_in_the_library_and_back(self):
        lib = self.library()
        find(lib.tree, '📚 Mes outils', '📁 Gravure').setExpanded(False)          # Gravure plié dans la bibliothèque
        app.processEvents()
        lib.reject()
        pick = self.picker(current='lib:' + self.a2.id)
        self.assertFalse(find(pick.tree, '📚 Mes outils', '📁 Gravure').isExpanded(), BEFORE)
        self.assertEqual(pick.tree.currentItem().data(0, ROLE), 'lib:' + self.a2.id)   # l'outil de l'opération
        self.assertTrue(find(pick.tree, '📚 Mes outils', '📁 Atelier', '📁 Fraises').isExpanded())
        find(pick.tree, '📚 Mes outils', '📁 Atelier').setExpanded(False)        # plié dans le choix
        row = find(pick.tree, '📚 Mes outils', '📁 Gravure')
        row.setExpanded(True)
        pick.tree.setCurrentItem(row.child(1))
        app.processEvents()
        pick.reject()
        again = self.library()                                                    # la bibliothèque : pareil
        self.assertFalse(find(again.tree, '📚 Mes outils', '📁 Atelier').isExpanded())
        self.assertEqual(again.tree.currentItem().data(0, ROLE), self.g1.id)      # l'outil choisi dans le choix

    def test_enter_chooses_escape_cancels(self):
        from PySide6.QtTest import QTest
        pick = self.picker(current='lib:' + self.g6.id)
        self.assertIsNotNone(find(pick.tree, '📚 Mes outils'), BEFORE)
        pick.tree.setFocus()
        QTest.keyClick(pick.tree, Qt.Key.Key_Down)                                # Grav 6 → Grav 1
        QTest.keyClick(pick.tree, Qt.Key.Key_Return)
        self.assertEqual(pick.choice, 'lib:' + self.g1.id)
        other = self.picker(current='lib:' + self.g6.id)
        QTest.keyClick(other.tree, Qt.Key.Key_Escape)
        self.assertIsNone(other.choice)
        self.assertFalse(other.isVisible())

    def test_plugin_tool_already_mine_chooses_mine(self):
        pick = self.picker()
        cyl3 = find(pick.tree, '📚 ' + LIB, '📁 Cylindriques', '📁 Cyl 3')               # la ligne du plugin
        self.assertEqual([cyl3.child(i).text(0).split(' — ')[0] for i in range(cyl3.childCount())], ['Plug 3'])
        pick._pick(cyl3.child(0))
        self.assertEqual(pick.choice, 'lib:' + self.p3.id)                       # celui de Mes outils (une fois)
        self.assertEqual(self.s.get('fao/dossier_outil'), LIB + '\tCylindriques/Cyl 3')

    def test_forced_unfolding_not_kept(self):
        lib = self.library()
        self.assertFalse(find(lib.tree, '📚 ' + LIB).isExpanded())               # la bibliothèque : Mes outils ouvert
        lib.reject()
        pick = self.picker(current='lib:' + self.plug[0].id)                     # l'outil du plugin, montré
        self.assertTrue(find(pick.tree, '📚 ' + LIB).isExpanded(), BEFORE)
        pick.reject()
        again = self.library()
        self.assertFalse(find(again.tree, '📚 ' + LIB).isExpanded(), 'le dépliage d’office du choix est retenu')

    def test_old_settings_taken_once(self):
        from PySide6.QtWidgets import QTreeWidget
        from vectordrive.ui import tool_columns as TC
        old = QTreeWidget()
        self.addCleanup(old.deleteLater)
        TC.install(old)
        c = TC.KEYS.index('feed')
        old.header().setSectionHidden(c, False)                                  # avant : l'avance montrée au choix
        self.s['outils/choix_colonnes/entete'] = old.header().saveState()
        self.s['outils/choix_colonnes/cles'] = ' '.join(TC.KEYS)
        self.s['outils/choix_tri'] = '1,1'
        self.s['outils/choix_affichage'] = json.dumps({'ouverts': [['x']]})
        view = json.dumps({'ouverts': [['📚 Mes outils']], 'fermes': []})
        self.s['outils/bibliotheque_affichage'] = view                          # déjà là : gardé
        pick = self.picker()
        self.assertEqual(self.s.get('outils/bibliotheque_tri'), '1,1', BEFORE)
        self.assertEqual(pick.tree.sortColumn(), 1)
        self.assertFalse(pick.tree.header().isSectionHidden(c))
        self.assertEqual(self.s['outils/bibliotheque_affichage'], view)
        pick.reject()
        self.s.pop('outils/bibliotheque_tri')                                    # une seule fois
        again = self.picker()
        self.assertIsNone(self.s.get('outils/bibliotheque_tri'))
        self.assertEqual(again.tree.sortColumn(), -1)


if __name__ == '__main__':
    unittest.main()
