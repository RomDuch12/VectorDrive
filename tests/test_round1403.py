"""Round « ronglets » (demande du 19/12 : « Grossir de 50% les onglets panels avec mise en avant visuelle et survol
dynamique animé ») : taille des onglets des colonnes de panneaux (F10), onglet courant mis en avant, survol animé qui ne
déplace rien et s'arrête, colonne étroite, onglet glissé, disposition gardée."""
import hashlib
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'ronglets.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QHoverEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QTabBar, QToolButton  # noqa: E402

from vectordrive.ui import themes as T  # noqa: E402

app = QApplication.instance() or QApplication([])
KEY = 'vue/onglets_panneaux'
BEFORE = 'avant : onglets des panneaux de 26 px, sans réglage, sans survol animé'


def tabs_module():
    try:
        from vectordrive.ui import column_tabs
        return column_tabs
    except ImportError:
        raise AssertionError(BEFORE) from None


def spin(n=8):
    for _ in range(n):
        app.processEvents()


def forget():
    from vectordrive.portable import settings
    st = settings()
    for k in list(st.allKeys()):
        if k.startswith('panneaux_colonnes/') or k in (KEY, 'vue/panneau_fao', 'vue/theme', 'vue/densite'):
            st.remove(k)
    st.sync()


class Counter(QObject):
    """Compte les événements d'un type reçus par un widget."""

    def __init__(self, *kinds):
        super().__init__()
        self.kinds, self.n = kinds, 0

    def eventFilter(self, _obj, ev):                     # noqa: N802 (API Qt)
        self.n += ev.type() in self.kinds
        return False


class Choice(unittest.TestCase):

    def test_option_in_f10(self):
        CT = tabs_module()
        from vectordrive.ui import option_cards, options
        o = options.option_of(KEY)
        self.assertEqual((o.kind, o.default, [int(v) for v, _t in o.choices]), ('choice', '150', list(CT.SIZES)))
        self.assertIn(KEY, options.APPEARANCE)           # un changement réapplique le thème, donc la feuille
        self.assertTrue(any(KEY in keys for _t, _i, keys in option_cards.CARDS['Apparence']))
        self.assertEqual(CT.percent(_Settings({KEY: '175'})), 175)
        for bad in ('', 'grand', '90', None):            # réglage abîmé : la taille d'office
            self.assertEqual(CT.percent(_Settings({KEY: bad})), 150, bad)

    def test_measures_grow_together(self):
        CT = tabs_module()
        one, big = CT.metrics(100), CT.metrics(150)
        self.assertEqual((one['icon'], big['icon']), (16, 24))
        for d in CT.PADDING:
            for pct in CT.SIZES:
                m = CT.metrics(pct, d)
                self.assertEqual(m['top'] + m['bottom'] + m['accent'], round(CT.PADDING[d][0] * pct / 100), (d, pct))

    def test_current_tab_stands_out_in_every_theme(self):
        CT = tabs_module()
        for key, t in T.BUILTIN.items():
            c = CT.colors(t)
            for text, on in (('text', 'rest'), ('text_hover', 'hover'), ('text_front', 'front')):
                self.assertGreaterEqual(T.contrast(c[text], c[on]), 4.5, (key, text))
            self.assertNotEqual(c['rest'], c['front'], key)
            self.assertGreaterEqual(T.contrast(c['accent'], c['front']), 1.5, key)   # le trait se voit

    def test_windows_setting_is_read(self):
        CT = tabs_module()
        self.assertIsInstance(CT.animations_on(), bool)
        with mock.patch.object(CT.sys, 'platform', 'darwin'):
            self.assertTrue(CT.animations_on())


class _Settings(dict):
    def value(self, key, default=None):
        return self.get(key, default)


class Window(unittest.TestCase):

    def setUp(self):
        self.CT = tabs_module()
        forget()
        self.addCleanup(forget)
        from vectordrive.ui.main_window import MainWindow
        self.w = w = MainWindow()
        self.addCleanup(self.close_window)
        w.settings.setValue('fenetre/plein_ecran', False)
        w.resize(1366, 768)
        w.show()
        spin()
        w.A['cam_panel'].setChecked(True)
        spin()
        on = mock.patch.object(self.CT, 'animations_on', lambda: True)
        on.start()
        self.addCleanup(on.stop)

    def close_window(self):
        self.w.modified = False
        for t in getattr(self.w, 'docs', []):
            t.modified = False
        self.w.close()
        spin()

    def bar(self):
        bars = [b for b in self.w.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly)
                if b.isVisible() and b.count() > 1]
        self.assertTrue(bars)
        return bars[0]

    def rects(self):
        b = self.bar()
        return [b.tabRect(i).getRect() for i in range(b.count())]

    def size(self, n):
        self.w.settings.setValue(KEY, str(n))
        self.w.set_theme('clair')                        # ce que fait F10 › OK (`options.APPEARANCE`)
        spin()

    def width(self, px):
        d = next(d for d in self.w.columns.docks() if d.isVisible() and self.w.columns.side(d) == 'droite')
        self.w.resizeDocks([d], [px], Qt.Orientation.Horizontal)
        spin()

    def over(self, i):
        b = self.bar()
        p = QPointF(b.tabRect(i).center() if i >= 0 else QPoint(-5, -5))
        kind = QEvent.Type.HoverMove if i >= 0 else QEvent.Type.HoverLeave
        QApplication.sendEvent(b, QHoverEvent(kind, p, QPointF(b.mapToGlobal(p)), p))

    def other(self):
        b = self.bar()
        return next(i for i in range(b.count()) if i != b.currentIndex())

    def scrolled(self):
        return any(x.isVisible() for x in self.bar().findChildren(QToolButton))

    # --- la taille ------------------------------------------------------------
    def test_half_as_big_again(self):
        self.size(150)
        big = self.bar().height(), self.bar().iconSize().width(), self.bar().font().pointSizeF()
        others = [b for b in self.w.findChildren(QTabBar) if b.parent() is not self.w]
        rest = [(b.height(), b.font().pointSizeF()) for b in others]
        self.size(100)
        one = self.bar().height(), self.bar().iconSize().width(), self.bar().font().pointSizeF()
        self.assertAlmostEqual(big[0] / one[0], 1.5, delta=0.08)
        self.assertEqual((one[1], big[1]), (16, 24))
        self.assertAlmostEqual(big[2] / one[2], 1.5, delta=0.02)
        self.assertEqual(rest, [(b.height(), b.font().pointSizeF()) for b in others])   # ni le ruban, ni les dessins
        self.size(175)
        self.assertGreater(self.bar().height(), big[0])

    def test_default_is_150(self):
        self.assertEqual(self.bar().iconSize().width(), 24)

    def test_layout_kept_is_the_same_at_any_size(self):
        w, cols = self.w, self.w.columns
        self.width(420)

        def seen():
            return [(d.objectName(), cols.side(d), d.isHidden(), d.width()) for d in cols.docks()
                    if d.isHidden() or not d.visibleRegion().isEmpty()], \
                [cols.dock_at(self.bar(), i).objectName() for i in range(self.bar().count())]
        self.size(100)
        state, before = w.saveState(), seen()
        self.size(150)
        self.assertEqual(seen(), before)
        self.size(100)
        self.assertTrue(w.restoreState(state))           # une disposition gardée avec les petits onglets, relue à
        spin()                                           # 100 % puis à 150 % : la même
        want = seen()
        self.size(150)
        self.assertTrue(w.restoreState(state))
        spin()
        self.assertEqual(seen(), want)
        self.assertEqual(want[1], before[1])             # les onglets, dans leur ordre

    # --- la place ------------------------------------------------------------
    def test_narrow_column_keeps_every_tab_in_sight(self):
        b = self.bar()
        self.width(700)
        self.assertEqual(b.property(self.CT.LEVEL), '0')
        roomy = [b.tabRect(i).width() for i in range(b.count())]
        self.width(330)
        self.assertEqual(b.property(self.CT.LEVEL), '2')
        self.assertFalse(self.scrolled())
        self.assertLessEqual(b.tabRect(b.count() - 1).right(), b.width())
        for i in range(b.count()):
            if i != b.currentIndex():
                self.assertLess(b.tabRect(i).width(), 45)            # l'icône seule
                self.assertTrue(b.tabToolTip(i))                     # son titre en bulle
        self.width(700)
        self.assertEqual([b.tabRect(i).width() for i in range(b.count())], roomy)

    def test_squeeze_does_not_depend_on_the_current_tab(self):
        b, glow = self.bar(), self.bar()._vd_glow
        seen = set()
        for i in range(b.count()):
            b.setCurrentIndex(i)
            spin()
            seen.add((glow.widths(0), glow.widths(1)))
        self.assertEqual(len(seen), 1)

    def add_panel(self, name, title, short=''):
        d = QDockWidget(title, self.w)
        d.setObjectName(name)
        d.setProperty('vd_court', short)
        d.setWidget(QLabel(title))
        self.w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
        spin()
        self.w.columns.move(d, 'droite')
        spin()
        return d

    def looks(self):
        """{titre : image de l'icône de son onglet, telle qu'elle est dessinée} de la barre."""
        b, out = self.bar(), []
        side = b.iconSize()
        for i in range(b.count()):
            im = b.tabIcon(i).pixmap(side).toImage()
            out.append((b.tabText(i), hashlib.sha1(bytes(im.constBits())).hexdigest()))
        return out

    def assert_all_different(self):
        seen = {}
        for title, image in self.looks():
            self.assertNotIn(image, seen, (title, seen.get(image)))
            seen[image] = title

    def test_two_bare_icons_never_look_the_same(self):
        cols = self.w.columns
        docks = {d.objectName(): d for d in cols.docks()}
        for n in ('accrochages', 'historique'):
            cols.move(docks[n], 'droite')
            spin()
        for k, title in enumerate(('Essai un', 'Essai deux', 'Établi', 'Étau', 'Ébauche', 'E', '—')):   # des plugins
            self.add_panel(f'plugin_essai_{k}', title)
        self.add_panel('plugin_essai_7', 'Machine — Essai un')       # le même libellé court qu'un autre
        g = cols.make_group([docks['layers'], docks['dims']], side='droite')
        spin()
        self.width(330)
        self.assertEqual(self.bar().property(self.CT.LEVEL), '2')
        self.assertGreaterEqual(self.bar().count(), 11)
        self.assertIsNotNone(g)
        self.assert_all_different()
        self.w.set_theme('sombre')                       # refaites à l'encre du thème
        spin()
        self.assert_all_different()

    def test_renamed_panel_gets_its_new_mark(self):
        d = self.add_panel('plugin_essai', 'Broche')
        b, cols = self.bar(), self.w.columns

        def image():
            return dict(self.looks())[d.windowTitle()]
        before = image()
        d.setWindowTitle('Palpeur')
        spin()
        self.assertEqual(d.windowTitle(), 'Palpeur')
        self.assertNotEqual(image(), before)
        self.assertGreater(b.count(), 1)
        self.assertIsNotNone(cols)

    def test_second_press_does_not_open_the_tab_that_slid_under_the_mouse(self):
        self.width(330)
        b, glow = self.bar(), self.bar()._vd_glow
        self.assertEqual(b.property(self.CT.LEVEL), '2')
        none, slid, wrong = Qt.KeyboardModifier.NoModifier, 0, []
        for start in range(b.count()):
            for i in range(b.count()):
                for part in (0.15, 0.5, 0.85):
                    if i == start:
                        continue
                    b.setCurrentIndex(start)
                    spin(2)
                    glow._press = None                   # (un autre geste)
                    r = b.tabRect(i)
                    at = QPoint(int(r.left() + part * r.width()), r.center().y())
                    QTest.mouseClick(b, Qt.MouseButton.LeftButton, none, at)
                    spin(2)
                    self.assertEqual(b.currentIndex(), i)            # en avant tout de suite
                    slid += b.tabAt(at) != i
                    QTest.mouseClick(b, Qt.MouseButton.LeftButton, none, at)
                    spin(2)
                    if b.currentIndex() != i:
                        wrong.append((start, i, part))
        self.assertGreater(slid, 0)                      # des onglets se dérobent bien
        self.assertEqual(wrong, [])

    def test_a_later_or_farther_press_is_a_new_click(self):
        self.width(330)
        b, glow = self.bar(), self.bar()._vd_glow
        left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        b.setCurrentIndex(b.count() - 1)
        spin()
        glow._press = None
        QTest.mouseClick(b, left, none, b.tabRect(0).center())
        QTest.mouseClick(b, left, none, b.tabRect(1).center())       # plus loin : pris, même aussitôt
        self.assertEqual(b.currentIndex(), 1)
        at = b.tabRect(2).center()
        when, _at, _i = glow._press
        glow._press = (when, at, 0)                      # un autre onglet était là, il y a un instant : ignoré
        QTest.mouseClick(b, left, none, at)
        self.assertEqual(b.currentIndex(), 1)
        QTest.mouseDClick(b, left, none, at)             # (Windows dit « double clic » du second appui)
        self.assertEqual(b.currentIndex(), 1)
        glow._press = (when - 10, at, 0)                 # … il y a longtemps : pris
        QTest.mouseClick(b, left, none, at)
        self.assertEqual(b.currentIndex(), 2)

    def test_full_titles_never_become_bare_icons(self):
        self.w.columns.set_tab_mode('entier')
        self.width(330)
        spin()
        self.assertEqual(self.bar().property(self.CT.LEVEL), '1')

    def test_many_tabs_on_a_small_screen(self):
        cols = self.w.columns
        for n in ('fao', 'fao_liste', 'dims', 'layers', 'symbols', 'polices', 'assistant', 'couleur'):
            d = next((x for x in cols.docks() if x.objectName() == n), None)
            if d is not None:
                cols.move(d, 'droite')
                spin(3)
        spin()
        self.assertGreaterEqual(self.bar().count(), 7)
        self.assertFalse(self.scrolled())
        self.assertEqual((self.w.width(), self.w.height()), (1366, 768))   # la fenêtre n'a pas grandi

    # --- le dessin ------------------------------------------------------------
    def test_accent_line_under_the_current_tab(self):
        self.size(150)
        b = self.bar()
        from vectordrive.ui.theme import current
        want = QColor(self.CT.colors(current())['accent'])
        im = b.grab().toImage()
        for i in range(b.count()):
            r = b.tabRect(i)
            got = im.pixelColor(r.center().x(), r.bottom() - 1)
            near = max(abs(got.red() - want.red()), abs(got.green() - want.green()), abs(got.blue() - want.blue())) < 12
            self.assertEqual(near, i == b.currentIndex(), i)

    # --- le survol ------------------------------------------------------------
    def test_hover_fades_in_moves_nothing_and_stops(self):
        b, i = self.bar(), self.other()
        glow, places = b._vd_glow, self.rects()
        self.assertTrue(120 <= self.CT.DURATION <= 180)
        layout = Counter(QEvent.Type.LayoutRequest, QEvent.Type.Resize, QEvent.Type.StyleChange)
        b.installEventFilter(layout)
        self.over(i)
        self.assertTrue(glow.running())
        steps = []
        for _ in range(200):
            app.processEvents()
            steps.append(glow.levels.get(i, 0.0))
            if not glow.running():
                break
            QTest.qWait(5)
        self.assertFalse(glow.running())                 # finie d'elle-même
        self.assertEqual(steps, sorted(steps))
        self.assertTrue(any(0 < s < 1 for s in steps), steps)
        self.assertEqual(glow.levels, {i: 1.0})
        self.assertEqual((self.rects(), layout.n), (places, 0))
        spin()                                           # (le dernier dessin, demandé par la dernière étape)
        paints = Counter(QEvent.Type.Paint)
        b.installEventFilter(paints)
        QTest.qWait(250)
        self.assertEqual(paints.n, 0)                    # au repos : rien n'est redessiné
        self.over(-1)
        QTest.qWait(self.CT.DURATION + 200)
        self.assertEqual((glow.levels, glow.running()), ({}, False))

    def test_no_animation_when_windows_says_so(self):
        i, glow = self.other(), self.bar()._vd_glow
        with mock.patch.object(self.CT, 'animations_on', lambda: False):
            self.over(i)
            self.assertEqual((glow.levels, glow.running()), ({i: 1.0}, False))
            self.over(-1)
            self.assertEqual((glow.levels, glow.running()), ({}, False))

    def test_hidden_column_stops_the_animation(self):
        glow = self.bar()._vd_glow
        self.over(self.other())
        self.assertTrue(glow.running())
        glow._anim.setDuration(60000)                    # (elle ne finira pas d'elle-même : arrêtée)
        self.w.columns.set_shown('droite', False)
        QTest.qWait(80)
        self.assertEqual((glow.running(), glow.levels), (False, {}))
        glow._anim.setDuration(self.CT.DURATION)
        self.w.columns.set_shown('droite', True)
        spin()
        self.assertEqual(self.bar().iconSize().width(), 24)

    # --- glisser un onglet ------------------------------------------------------------
    def test_dragged_tab_is_drawn_by_qt_and_its_order_kept(self):
        self.width(700)
        b, cols = self.bar(), self.w.columns
        glow = b._vd_glow
        first, second = (cols.dock_at(b, i).objectName() for i in (0, 1))
        a, step = b.tabRect(0).center(), b.tabRect(1).width()
        drawn = []
        with mock.patch.object(QApplication, 'mouseButtons', staticmethod(lambda: Qt.MouseButton.LeftButton)):
            QTest.mousePress(b, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
            for x in range(0, step + 1, 10):
                QTest.mouseMove(b, a + QPoint(x, 0))
                spin(2)
                drawn.append(glow.dragging())
            QTest.mouseRelease(b, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a + QPoint(step, 0))
        self.assertTrue(any(drawn))
        QTest.qWait(600)
        self.assertFalse(glow.dragging())
        self.assertEqual([cols.dock_at(b, i).objectName() for i in (0, 1)], [second, first])
        kept = cols.order()
        self.assertLess(kept.index(second), kept.index(first))

    def test_column_narrowed_during_a_drag_is_fitted_after_it(self):
        self.width(700)
        b = self.bar()
        a = b.tabRect(0).center()
        left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        QTest.mousePress(b, left, none, a)
        for x in range(0, 40, 8):
            QTest.mouseMove(b, a + QPoint(x, 0))
            spin(2)
        self.assertTrue(b._vd_glow.dragging())
        self.width(330)
        self.assertEqual(b.property(self.CT.LEVEL), '0')             # rien ne change sous l'onglet glissé
        QTest.mouseRelease(b, left, none, a + QPoint(32, 0))
        QTest.qWait(700)
        self.assertFalse(b._vd_glow.dragging())
        self.assertEqual(b.property(self.CT.LEVEL), '2')


if __name__ == '__main__':
    unittest.main()
