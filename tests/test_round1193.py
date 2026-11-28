"""Round rcoul (demande du 28/11) : « Panneau couleur, proposer 1000 couleurs liste + new color (pick on screen,
générateur de couleur avec plusieurs curseurs); »

Le nuancier de 1000 couleurs nommées (recherche par nom ou code, familles, grille ou liste nommée), « Nouvelle
couleur… » (le sélecteur avancé et sa pipette « Prendre à l'écran », sans vraie capture : une image à la place),
« Mes couleurs » retenues et retirables, la couleur en attente sans sélection (aucun outil fait avant le premier tracé),
le clic droit avec « Disposition › ». Aucune fenêtre n'est exécutée (`exec`), aucun menu ouvert."""
import importlib.util
import json
import os
import re
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rcoul.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QCoreApplication, QElapsedTimer, QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QListView, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

BEFORE_LIST = 'avant : pas de nuancier, seulement les couleurs (outils) du dessin'
BEFORE_EYE = 'avant : le sélecteur de couleur n’avait pas de pipette « Prendre à l’écran »'
BEFORE_PANEL = 'avant : ni nuancier, ni « Nouvelle couleur… », ni « Mes couleurs » dans le panneau Couleur'
MINE_KEY = 'couleur/mes_couleurs'
NAMED_KEY = 'couleur/nuancier_liste'


def forget():
    from vectordrive import portable
    s = portable.settings()
    for k in ('panneaux_colonnes', MINE_KEY, NAMED_KEY):
        s.remove(k)
    s.sync()


def flush():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def mouse(kind, button, pos):
    """Un événement souris (le point global = le point local)."""
    p = QPointF(pos)
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else button
    return QMouseEvent(kind, p, p, p, button, buttons, Qt.KeyboardModifier.NoModifier)


def key(k):
    return QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier)


def action(menu, text):
    for a in menu.actions():
        if a.text() == text:
            return a
    raise AssertionError(f'{text!r} absent de {[a.text() for a in menu.actions()]}')


def released(test):
    test.assertIsNone(QWidget.mouseGrabber())
    test.assertIsNone(QWidget.keyboardGrabber())


class Nuancier(unittest.TestCase):

    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('vectordrive.ui.nuancier'), BEFORE_LIST)
        from vectordrive.ui import nuancier as N
        self.N = N

    def test_a_thousand_named_colours_in_a_useful_order(self):
        N = self.N
        self.assertEqual(len(N.COLORS), 1000)
        self.assertEqual(len({c.hex for c in N.COLORS}), 1000)                # des codes tous différents
        names = [N.label(c) for c in N.COLORS]
        self.assertEqual(len(set(names)), 1000)                              # des noms tous différents
        self.assertTrue(all(re.fullmatch('#[0-9a-f]{6}', c.hex) for c in N.COLORS))
        self.assertEqual((names[0], N.COLORS[0].hex), ('Blanc', '#ffffff'))  # les gris d'abord, du blanc au noir
        self.assertEqual(N.find('#000000').family, N.GREY)
        self.assertEqual(N.label(N.find('#ff0000')), 'Rouge vif')
        self.assertEqual(N.families()[:3], [N.GREY, 'Rouge', 'Vermillon'])
        blues = N.search('', 'Bleu')                                         # une famille : du clair au foncé
        self.assertEqual(len(blues), 40)
        self.assertGreater(QColor(blues[0].hex).lightness(), QColor(blues[-1].hex).lightness())
        self.assertEqual(N.label(blues[0]), 'Bleu très pâle vif')

    def test_search_by_name_or_code(self):
        N = self.N
        got = N.search('bleu PALE')                                          # sans accents ni majuscules
        self.assertTrue(got)
        self.assertTrue(all('Bleu' in N.label(c) and 'pâle' in N.label(c) for c in got))
        near = N.search('#FE0101')                                           # code complet que personne ne porte :
        self.assertEqual(near[0].hex, '#ff0000')                             # les plus proches
        self.assertEqual(len(near), 40)
        for typed in ('#ff', '#abc', '#abcd'):                               # pendant la frappe : un bout de code,
            hits = N.search(typed)                                           # rien d'autre
            self.assertTrue(all(typed[1:] in c.hex[1:] for c in hits), typed)
        self.assertEqual(N.search('#ff0000'), [N.find('#ff0000')])           # un code porté : lui
        self.assertEqual(len(N.search('gris', N.GREY)), 38)                  # blanc et noir à part
        self.assertEqual(N.full_code('#AbC'), '#aabbcc')
        self.assertIsNone(N.full_code('#12345'))
        self.assertTrue(N.name_of('#123457').startswith('≈ '))               # hors du nuancier : la plus proche
        self.assertEqual(N.name_of('#FF0000'), 'Rouge vif')


def two_colours():
    """Une fausse capture d'écran : rouge à gauche, bleu à droite (200 × 100 points)."""
    pm = QPixmap(200, 100)
    pm.fill(QColor('#ff0000'))
    p = QPainter(pm)
    p.fillRect(100, 0, 100, 100, QColor('#0000ff'))
    p.end()
    return pm


class Eyedropper(unittest.TestCase):

    def setUp(self):
        from vectordrive.ui import color_picker as CP
        self.CP = CP
        self.p = CP.ColorPicker('#336699', None, 'essai')
        self.p.show()
        app.processEvents()
        self.addCleanup(self.close)
        self.shots = []

    def close(self):
        if getattr(self.p, 'picking', False):
            self.p.stop_eyedropper(False)
        self.p.hide()
        self.p.deleteLater()
        flush()

    def capture(self, screen):
        self.shots.append(screen)
        return two_colours()

    def overlays_gone(self):
        flush()
        self.assertEqual(self.p.overlays, [])
        self.assertEqual(self.p.findChildren(self.CP.EyeOverlay), [])        # fenêtres fermées et détruites
        self.assertFalse(self.p.picking)
        self.assertEqual(self.p.windowOpacity(), 1.0)                       # la fenêtre revenue
        released(self)

    def test_frozen_screen_follow_take_and_cancel(self):
        p = self.p
        self.assertTrue(hasattr(p, 'eye_btn'), BEFORE_EYE)
        self.assertEqual(p.eye_btn.text(), 'Prendre à l’écran')
        rejected = []
        p.rejected.connect(lambda: rejected.append(1))
        p.start_eyedropper(capture=self.capture, delay=0)
        self.assertTrue(p.picking)
        self.assertEqual(len(self.shots), len(app.screens()))                # chaque écran capturé une fois
        self.assertEqual(len(p.overlays), len(app.screens()))
        self.assertEqual(p.windowOpacity(), 0.0)                             # la fenêtre hors de la capture
        ov = p.overlays[0]
        self.assertTrue(ov.isVisible())
        self.assertTrue(ov.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.assertTrue(ov.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        self.assertEqual(ov.geometry(), app.screens()[0].geometry())         # l'écran entier
        w = ov.area.width()
        QApplication.sendEvent(ov, mouse(QEvent.Type.MouseMove, Qt.MouseButton.NoButton, QPoint(w // 4, 10)))
        self.assertEqual(p.name(), '#ff0000')                               # la couleur pointée suit
        QApplication.sendEvent(ov, mouse(QEvent.Type.MouseMove, Qt.MouseButton.NoButton, QPoint(3 * w // 4, 10)))
        self.assertEqual(p.name(), '#0000ff')
        self.assertFalse(ov.grab().isNull())                                 # la loupe se dessine
        QApplication.sendEvent(ov, key(Qt.Key.Key_Escape))                   # Échap : annulée
        self.assertEqual(p.name(), '#336699')
        self.overlays_gone()
        self.assertFalse(rejected)                                           # le sélecteur reste ouvert
        self.assertTrue(p.isVisible())
        p.start_eyedropper(capture=self.capture, delay=0)                    # un clic prend la couleur
        ov = p.overlays[0]
        QApplication.sendEvent(ov, mouse(QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton,
                                         QPoint(3 * w // 4, 20)))
        self.assertEqual(p.name(), '#0000ff')
        self.assertEqual(tuple(p.spins[('rvb', k)].value() for k in 'rgb'), (0, 0, 255))   # les curseurs suivent
        self.overlays_gone()
        p.start_eyedropper(capture=self.capture, delay=0)                    # clic droit : annulée
        ov = p.overlays[0]
        QApplication.sendEvent(ov, mouse(QEvent.Type.MouseMove, Qt.MouseButton.NoButton, QPoint(5, 5)))
        QApplication.sendEvent(ov, mouse(QEvent.Type.MouseButtonPress, Qt.MouseButton.RightButton, QPoint(5, 5)))
        self.assertEqual(p.name(), '#0000ff')
        self.overlays_gone()

    def test_other_application_failed_capture_and_the_button(self):
        CP, p = self.CP, self.p
        self.assertTrue(hasattr(p, 'start_eyedropper'), BEFORE_EYE)
        p.start_eyedropper(capture=self.capture, delay=0)                    # une autre application activée
        QApplication.sendEvent(p.overlays[0], mouse(QEvent.Type.MouseMove, Qt.MouseButton.NoButton, QPoint(5, 5)))
        app.applicationStateChanged.emit(Qt.ApplicationState.ApplicationInactive)
        self.assertEqual(p.name(), '#336699')
        self.overlays_gone()
        p.start_eyedropper(capture=self.capture, delay=0)                    # Alt+F4 sur la fenêtre de la pipette :
        QApplication.sendEvent(p.overlays[0], mouse(QEvent.Type.MouseMove, Qt.MouseButton.NoButton, QPoint(5, 5)))
        p.overlays[0].close()                                                # annulée, le sélecteur revient
        self.assertEqual(p.name(), '#336699')
        self.overlays_gone()
        self.assertTrue(p.eye_note.isHidden())
        for bad in (lambda screen: None, lambda screen: 1 / 0):              # capture impossible : annulée, dit
            p.start_eyedropper(capture=bad, delay=0)
            self.overlays_gone()
            self.assertEqual(p.name(), '#336699')
            self.assertFalse(p.eye_note.isHidden())
            self.assertIn('impossible', p.eye_note.text())
        old = CP.ColorPicker.screen_capture                                  # le bouton : après un court délai
        CP.ColorPicker.screen_capture = staticmethod(self.capture)
        self.addCleanup(setattr, CP.ColorPicker, 'screen_capture', old)
        p.eye_btn.click()
        self.assertTrue(p.picking)
        self.assertEqual(p.overlays, [])
        t = QElapsedTimer()
        t.start()
        while not p.overlays and t.elapsed() < 3000:
            app.processEvents()
        self.assertTrue(p.overlays)
        p.hide()                                                             # le sélecteur fermé : la pipette posée
        self.overlays_gone()


class Panel(unittest.TestCase):

    def setUp(self):
        forget()
        self.addCleanup(forget)
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.resize(1300, 900)
        self.w.show()
        app.processEvents()
        self.addCleanup(self.close)
        doc = self.w.canvas.doc
        self.a = Shape(path=geom.Path([geom.rect(0, 0, 10, 10)]), tool=0)
        self.b = Shape(path=geom.Path([geom.rect(20, 0, 10, 10)]), tool=0)
        for it in (self.a, self.b):
            doc.add(it)
        self.p = self.w.color_panel
        self.assertTrue(hasattr(self.p, 'grid'), BEFORE_PANEL)
        self.w.dock_color.show()
        for _ in range(4):
            app.processEvents()

    def close(self):
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def item(self, view, code):
        return next(view.item(k) for k in range(view.count()) if view.item(k).data(Qt.ItemDataRole.UserRole) == code)

    def menu(self, m):
        self.assertIsNotNone(m)
        self.addCleanup(m.deleteLater)
        return m

    def select(self, *items):
        self.w.canvas.selection = list(items)
        self.w._on_selection()

    def test_the_grid_searched_filtered_and_named(self):
        p = self.p
        self.assertEqual(p.grid.count(), 1000)                              # fait quand le panneau paraît
        self.assertEqual(len(p.shown_codes()), 1000)
        self.assertEqual(p.list.count(), len(self.w.canvas.doc.tools))      # les couleurs du dessin, comme avant
        tip = self.item(p.grid, '#ff0000').toolTip()
        self.assertIn('Rouge vif', tip)                                     # la bulle : nom et code
        self.assertIn('#ff0000', tip)
        self.assertIn('1000', p.grid_note.text())
        p.search.setText('vert pale')                                       # la frappe : filtrée un peu après
        self.assertTrue(p._search_timer.isActive())
        self.assertEqual(len(p.shown_codes()), 1000)
        t = QElapsedTimer()
        t.start()
        while p._search_timer.isActive() and t.elapsed() < 3000:
            app.processEvents()
        shown = p.shown_codes()
        self.assertTrue(shown)
        self.assertLess(len(shown), 1000)
        self.assertEqual(p.grid.count(), 1000)                              # rien de refait : caché
        self.assertTrue(all('Vert' in self.item(p.grid, c).toolTip() for c in shown))
        p.search.setText('#00FE00')                                         # code complet que personne ne porte
        p.filter_grid()
        self.assertEqual(p.grid.currentItem().data(Qt.ItemDataRole.UserRole), '#00ff00')   # la plus proche choisie
        self.assertIn('proches', p.grid_note.text())
        p.search.setText('#abc')                                            # en pleine frappe : un bout de code
        p.filter_grid()
        self.assertTrue(all('abc' in c for c in p.shown_codes()))
        p.search.clear()
        p.family.setCurrentIndex(p.family.findData('Rouge'))                # une famille
        self.assertEqual(len(p.shown_codes()), 40)
        p.family.setCurrentIndex(0)
        self.assertEqual(len(p.shown_codes()), 1000)
        p.named.click()                                                     # la liste nommée (la demande : « liste »)
        self.assertEqual(p.grid.viewMode(), QListView.ViewMode.ListMode)
        self.assertEqual(self.item(p.grid, '#ff0000').text(), 'Rouge vif')
        self.assertIn(str(self.w.settings.value(NAMED_KEY)), ('1', 'true'))
        p.set_named(False)
        self.assertEqual(p.grid.viewMode(), QListView.ViewMode.IconMode)
        self.assertEqual(self.item(p.grid, '#ff0000').text(), '')
        self.assertFalse(p.named.isChecked())

    def test_with_a_selection_one_undo_step_and_tools_reused(self):
        w, p = self.w, self.p
        doc = w.canvas.doc
        self.select(self.a)
        n_tools = len(doc.tools)
        red = next(t.index for t in doc.tools if t.color.lower() == '#ff0000')
        p.grid.itemClicked.emit(self.item(p.grid, '#ff0000'))              # une couleur déjà au dessin : son outil
        self.assertEqual((self.a.tool, self.b.tool, len(doc.tools)), (red, 0, n_tools))
        steps = len(w._undo)
        p.grid.itemClicked.emit(self.item(p.grid, '#e61919'))              # une autre : un outil neuf
        self.assertEqual(len(doc.tools), n_tools + 1)
        new = next(t for t in doc.tools if t.color == '#e61919')
        self.assertEqual(new.name, 'Rouge')
        self.assertNotIn(new.index, range(n_tools))                         # le premier numéro libre
        self.assertLess(new.index, 10)                                      # (les 10 outils de TypeEdit)
        self.assertEqual((self.a.tool, w.canvas.current_tool_index), (new.index, new.index))
        self.assertEqual(len(w._undo), steps + 1)                           # un seul pas pour l'outil et la sélection
        p.use_color('#7f00ff')                                              # essayer une autre : le même outil,
        self.assertEqual(len(doc.tools), n_tools + 1)                       # recoloré et renommé
        self.assertEqual((new.color, self.a.tool), ('#7f00ff', new.index))
        self.assertEqual(new.name, p._tool_name('#7f00ff'))
        self.assertEqual(len(w._undo), steps + 2)
        p.sync(force=True)
        self.assertEqual(p.list.count(), n_tools + 1)                       # parmi les couleurs du dessin
        w.undo()
        self.assertEqual(next(t for t in w.canvas.doc.tools if t.index == new.index).color, '#e61919')
        w.undo()                                                            # l'outil retiré : la couleur courante
        doc = w.canvas.doc                                                  # reste, en attente
        self.assertEqual(len(doc.tools), n_tools)
        self.assertEqual(doc.layers[0].items[0].tool, red)
        self.assertEqual(w.canvas.current_tool_index, new.index)
        self.assertIsNotNone(p.pending_here())
        self.assertEqual(p.use_color('pas un code'), -1)

    def test_without_selection_nothing_made_until_drawn(self):
        w, p = self.w, self.p
        doc = w.canvas.doc
        self.select()
        w.modified = False
        n_tools, steps = len(doc.tools), len(w._undo)
        for code in ('#7f00ff', '#e61919', '#00ff7f'):                      # essayer des couleurs : rien de fait
            self.assertEqual(p.use_color(code), 0)
        self.assertEqual((len(doc.tools), len(w._undo), w.modified), (n_tools, steps, False))
        cur = w.canvas.current_tool_index
        self.assertNotIn(cur, [t.index for t in doc.tools])
        self.assertEqual(p.brush_color(), '#00ff7f')                        # la couleur courante, en attente
        p.sync(force=True)
        self.assertIn('attente', p.note.text())
        s = w.canvas.commit_shape(geom.Path([geom.rect(50, 0, 5, 5)]))      # le premier tracé : son outil, dans
        self.assertEqual(s.tool, cur)                                       # le pas du tracé
        self.assertEqual(len(w._undo), steps + 1)
        self.assertEqual(len(doc.tools), n_tools + 1)
        self.assertEqual(doc.tool_color(cur), '#00ff7f')
        self.assertIsNone(p.pending)
        w.undo()                                                            # le tracé défait : la forme et l'outil
        doc = w.canvas.doc                                                  # ensemble ; la couleur reste en attente
        self.assertEqual(len(doc.tools), n_tools)
        self.assertEqual(len(list(doc.iter_leaves())), 2)
        self.assertEqual(p.brush_color(), '#00ff7f')
        b = w.canvas.doc.layers[0].items[1]                                 # (remis par le pas défait)
        self.select(b)                                                      # une sélection, puis un clic : l'outil
        p.use_color('#00ff7f')                                              # au numéro réservé
        self.assertEqual((b.tool, w.canvas.doc.tool_color(b.tool)), (cur, '#00ff7f'))
        self.assertIsNone(p.pending)

    def test_numbers_aimed_by_a_cam_operation_are_never_taken(self):
        from vectordrive.cam import model
        from vectordrive.core.document import Tool
        w, p = self.w, self.p
        doc = w.canvas.doc
        free = p._free_index()
        setup = model.setup_of(doc)                                         # une opération vise ce numéro
        setup.operations.append(model.Operation(name='essai', sources=[free]))
        model.store(doc, setup)
        self.select()
        p.use_color('#7f00ff')                                              # la couleur en attente : un autre numéro
        self.assertNotEqual(w.canvas.current_tool_index, free)
        self.select(self.a)
        p.use_color('#e61919')
        self.assertNotEqual(self.a.tool, free)
        made = self.a.tool                                                  # un outil du nuancier visé ensuite par
        setup = model.setup_of(doc)                                         # une opération : jamais recoloré
        setup.operations.append(model.Operation(name='essai 2', sources=[made]))
        model.store(doc, setup)
        p.use_color('#00ff7f')
        self.assertEqual(doc.tool_color(made), '#e61919')
        self.assertNotEqual(self.a.tool, made)
        self.select()                                                       # un outil arrivé (collage) au numéro
        p.use_color('#123456')                                              # en attente : dit en barre d'état
        k = w.canvas.current_tool_index
        doc.tools.append(Tool(k, '#654321', 'collé'))
        w._on_doc_changed()
        self.assertIsNone(p.pending)
        self.assertIn('abandonnée', w.statusBar().currentMessage())

    def test_beyond_ten_tools_the_status_bar_says_so(self):
        w, p = self.w, self.p
        doc = w.canvas.doc
        extra = [Shape(path=geom.Path([geom.rect(60 + 10 * k, 0, 5, 5)]), tool=0) for k in range(3)]
        for s in extra:
            doc.add(s)
        for s, code in zip(extra, ('#e61919', '#7f00ff', '#00ff7f')):        # un outil neuf par sélection
            self.select(s)
            p.use_color(code)
        last = max(t.index for t in doc.tools)
        self.assertGreaterEqual(last, 10)
        self.assertIn('TypeEdit', w.statusBar().currentMessage())

    def test_new_colour_remembered_and_removable(self):
        from vectordrive.ui import color_picker as CP
        from vectordrive.ui.color_panel import ColorPanel
        w, p = self.w, self.p
        asked = []
        answer = {'c': QColor('#123456')}

        def fake(initial, parent=None, title=''):
            asked.append((QColor(initial).name(), title))
            return answer['c']
        old = CP.get_color
        CP.get_color = fake
        self.addCleanup(setattr, CP, 'get_color', old)
        self.select(self.a)
        self.assertEqual(p.new_button.text(), 'Nouvelle couleur…')
        p.new_button.click()
        self.assertEqual(asked[-1][1], 'Nouvelle couleur')
        self.assertEqual(asked[-1][0], w.canvas.doc.tool_color(0))          # parti de la couleur courante
        self.assertEqual(p.mine_colors(), ['#123456'])
        self.assertEqual(p.mine.count(), 1)
        self.assertFalse(p.mine.isHidden())
        self.assertIn('≈', p.mine.item(0).toolTip())                        # le nom de la plus proche
        self.assertEqual(w.canvas.doc.tool_color(self.a.tool), '#123456')  # la sélection la prend
        self.assertEqual(json.loads(w.settings.value(MINE_KEY)), ['#123456'])
        again = ColorPanel(w)                                               # retenue : une autre fois aussi
        self.addCleanup(again.deleteLater)
        self.assertEqual(again.mine.count(), 1)
        self.assertEqual(p.new_color(params='#AbC'), '#aabbcc')            # sans fenêtre
        self.assertEqual(p.mine_colors(), ['#aabbcc', '#123456'])          # la plus récente d'abord
        answer['c'] = None                                                  # Annuler : rien
        self.assertIsNone(p.new_color())
        self.assertEqual(len(p.mine_colors()), 2)
        rect = p.mine.visualItemRect(self.item(p.mine, '#aabbcc'))
        m = self.menu(p._swatch_menu(p.mine, rect.center(), exec_menu=False))
        self.assertIsNotNone(m.findChild(type(m), 'disposition'))           # « Disposition › » au bas
        action(m, 'Retirer de « Mes couleurs »').trigger()
        self.assertEqual(p.mine_colors(), ['#123456'])
        self.assertEqual(p.mine.count(), 1)
        answer['c'] = QColor('#00ff00')
        m = self.menu(p._swatch_menu(p.mine, p.mine.visualItemRect(p.mine.item(0)).center(), exec_menu=False))
        action(m, 'Nouvelle couleur à partir de celle-ci…').trigger()
        self.assertEqual(asked[-1][0], '#123456')                           # parti de la pastille
        self.assertEqual(p.mine_colors(), ['#00ff00', '#123456'])
        self.assertEqual(p.clear_mine(confirm=lambda: False), 0)            # vider : demandé d'abord
        self.assertEqual(len(p.mine_colors()), 2)
        self.assertEqual(p.clear_mine(confirm=lambda: True), 2)
        self.assertTrue(p.mine.isHidden())
        self.assertIn('Nouvelle couleur', p.mine_label.text())

    def test_enter_and_right_click_menus(self):
        w, p = self.w, self.p
        self.select(self.a)
        p.search.setText('#abc')                                            # Entrée sur un code complet : ce code
        p.search.returnPressed.emit()
        self.assertEqual(w.canvas.doc.tool_color(self.a.tool), '#aabbcc')
        p.search.setText('AB12CD')                                          # 6 chiffres qu'aucun nom ne contient
        p.search.returnPressed.emit()
        self.assertEqual(w.canvas.doc.tool_color(self.a.tool), '#ab12cd')
        p.search.setText('framboise sombre')                                # sinon la première trouvée
        p.search.returnPressed.emit()
        self.assertEqual(w.canvas.doc.tool_color(self.a.tool), p.shown_codes()[0])
        p.search.clear()
        p.filter_grid()
        rect = p.grid.visualItemRect(self.item(p.grid, '#ff0000'))
        m = self.menu(p._swatch_menu(p.grid, rect.center(), exec_menu=False))
        action(m, 'Utiliser cette couleur')
        self.assertIsNotNone(m.findChild(type(m), 'disposition'))
        action(m, 'Ajouter à « Mes couleurs »').trigger()
        self.assertEqual(p.mine_colors(), ['#ff0000'])
        self.menu(p._swatch_menu(p.grid, QPoint(2, 30000), exec_menu=False))   # zone vide : le menu du panneau
        m = self.menu(p._swatch_menu(p.mine, QPoint(2, 30000), exec_menu=False))
        action(m, 'Vider « Mes couleurs »…')
        row = p.list.visualItemRect(p.list.item(3)).center()                # une couleur du dessin aussi
        action(self.menu(p._menu(row, exec_menu=False)), 'Ajouter à « Mes couleurs »').trigger()
        self.assertEqual(p.mine_colors()[0], w.canvas.doc.tool_color(3))


if __name__ == '__main__':
    unittest.main()
