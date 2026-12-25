"""Round rnav (demande du 22/12 : « Outils navigation dans F1 ») : recherche, sommaire, retour et suite, taille du texte,
commande cliquée montrée dans le ruban ; « Se déplacer dans le dessin », gestes et touches vérifiés sur les vraies vues."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rnav.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402  (dossiers du poste redirigés, même lancé seul)
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
del tests
K, B, M = Qt.Key, Qt.MouseButton, Qt.KeyboardModifier


def pump(n=10):
    for _ in range(n):
        app.processEvents()


def wheel(w, at, mods=M.NoModifier, d=120):
    p = QPointF(at)
    app.sendEvent(w, QWheelEvent(p, p, QPoint(), QPoint(0, d), B.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False))


def drag(w, button, dx, mods=M.NoModifier, at=None, release=True):
    a = at or w.rect().center()
    p, q = QPointF(a), QPointF(a + QPoint(dx, 0))
    app.sendEvent(w, QMouseEvent(QEvent.Type.MouseButtonPress, p, p, button, button, mods))
    app.sendEvent(w, QMouseEvent(QEvent.Type.MouseMove, q, q, B.NoButton, button, mods))
    if release:
        app.sendEvent(w, QMouseEvent(QEvent.Type.MouseButtonRelease, q, q, button, B.NoButton, mods))


class Win(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.close)
        self.w.resize(1400, 850)
        self.w.show()
        self.w.activateWindow()
        pump()

    def close(self):
        w = self.w
        w.modified = False
        for t in w.docs:
            t.modified = False
        w.close()
        for k in ('guide/taille', 'guide/sommaire', 'souris/molette', 'souris/molette_inverse', 'souris/bouton_droit',
                  'vue3d/souris', 'ui/mode'):
            w.settings.remove(k)
        w.deleteLater()
        pump()

    def panel(self):
        self.w.A['guide'].trigger()
        pump()
        return self.w.dock_guide.widget()


class Search(Win):
    def test_find_without_accents_or_case(self):
        p = self.panel()
        self.assertIs(app.focusWidget(), p.edit)
        QTest.keyClicks(p.edit, 'DECALER')                                   # D, E, C… : aussi des raccourcis
        text = p.toPlainText()
        n = len(p.matches)
        self.assertGreater(n, 1)
        for a, b in p.matches:
            self.assertIn(text[a:b].lower(), ('décaler', 'decaler'))
        first = p.current
        self.assertEqual(p.count.text(), f'{first + 1}/{n}')
        QTest.keyClick(p.edit, K.Key_Return)
        self.assertEqual(p.current, (first + 1) % n)
        QTest.keyClick(p.edit, K.Key_Return, M.ShiftModifier)
        QTest.keyClick(p.edit, K.Key_Return, M.ShiftModifier)
        self.assertEqual(p.current, (first - 1) % n)
        a = p.matches[p.current][0]
        c = p.page.textCursor()
        c.setPosition(a)
        self.assertTrue(p.page.viewport().rect().contains(p.page.cursorRect(c).center()), 'le résultat se voit')
        QTest.keyClick(p.edit, K.Key_Escape)
        self.assertEqual((p.edit.text(), p.matches, p.count.text()), ('', [], ''))
        self.assertTrue(p.isVisible())
        QTest.keyClick(p.edit, K.Key_Escape)
        self.assertIs(app.focusWidget(), self.w.canvas)

    def test_nothing_found(self):
        p = self.panel()
        p.edit.setText('zzqx')
        self.assertEqual(p.count.text(), '0')
        self.assertFalse(p.next_btn.isEnabled())
        p.step(1)

    def test_positions_past_an_emoji(self):
        from vectordrive.ui.guide_panel import find_all, fold_map
        self.assertEqual(find_all(*fold_map('😀 L’Œil élu'), "l'oeil  ELU"), [(3, 12)])
        self.assertEqual(find_all(*fold_map('😀 é'), 'e'), [(3, 4)])


class Moves(Win):
    def test_contents_back_and_forward(self):
        p, w = self.panel(), self.w
        titles = [p.toc.topLevelItem(i).text(0) for i in range(p.toc.topLevelItemCount())]
        self.assertEqual(titles[0], 'Se déplacer dans le dessin')
        self.assertEqual(titles.pop(1), 'Tutoriel : usinage trochoïdal')
        self.assertEqual(titles[1:1 + w.ribbon.count()], [w.ribbon.tabText(i) for i in range(w.ribbon.count())])
        self.assertEqual(len(p.starts), len(p.heads))
        it = p.toc.topLevelItem(4)
        self.assertGreater(it.childCount(), 0)
        self.assertFalse(it.isExpanded())
        p.toc.itemClicked.emit(it, 0)
        there = p.top()
        c = p.page.textCursor()
        c.setPosition(there)
        self.assertEqual(c.block().text().strip(), it.text(0))
        self.assertTrue(p.back_btn.isEnabled())
        p.back_btn.click()
        self.assertEqual(p.top(), 0)
        p.fwd_btn.click()
        self.assertEqual(p.top(), there)
        p.top_btn.click()
        self.assertEqual(p.page.verticalScrollBar().value(), 0)
        p.toc_btn.click()
        self.assertFalse(p.toc.isVisible())
        self.assertIn(w.settings.value('guide/sommaire'), (False, 'false'))

    def test_text_size_kept(self):
        from vectordrive.ui.guide_panel import GuidePanel
        p = self.panel()
        p.toc.itemClicked.emit(p.toc.topLevelItem(5), 0)
        here = p.top()
        size = p.page.document().begin().next().begin().fragment().charFormat().fontPointSize()
        p.big_btn.click()
        wheel(p.page.viewport(), QPoint(20, 20), M.ControlModifier)
        self.assertEqual(p.page.document().begin().next().begin().fragment().charFormat().fontPointSize(), size + 2)
        self.assertEqual(p.top(), here, 'la page reste au même endroit')
        other = GuidePanel(self.w)
        self.assertEqual(other.size_step, 2)
        other.deleteLater()

    def test_narrow_column(self):
        from vectordrive.ui.guide_panel import GuidePanel
        p = GuidePanel(self.w)
        self.addCleanup(p.deleteLater)
        p.resize(250, 700)
        p.refresh()
        p.show()
        p.edit.setText('e')                                                  # le compte le plus long
        pump()
        for b in (p.next_btn, p.big_btn, p.edit, p.toc_btn):
            self.assertTrue(p.rect().contains(b.geometry()), b.geometry())
        self.assertGreater(p.edit.width(), 60)
        self.assertLessEqual(p.page.document().size().width(), p.page.viewport().width() + 1)


class Reveal(Win):
    def link(self, p, key, tab=None):
        w = self.w
        return next(f'cmd:{i}' for i, (a, page, _t) in enumerate(p.links) if a is w.A[key] and (
            tab is None or page is not None and w.ribbon.tabText(
                next(k for k in range(w.ribbon.count()) if w.ribbon.widget(k).widget() is page)) == tab))

    def test_a_click_shows_the_button_without_running(self):
        p, w = self.panel(), self.w
        hits = []
        w.A['zoom_plate'].triggered.connect(lambda *_: hits.append(1))
        view = (w.canvas.scale, w.canvas.ox)
        w.ribbon.setCurrentIndex(0)
        p.show_command(self.link(p, 'zoom_plate', 'Vue'))
        pump()
        self.assertEqual(w.ribbon.tabText(w.ribbon.currentIndex()), 'Vue')
        b = p.glow.parentWidget()
        self.assertIs(b.defaultAction(), w.A['zoom_plate'])
        self.assertTrue(p.glow.isVisible() and b.isVisible())
        sc = w.ribbon.currentWidget()
        self.assertTrue(sc.viewport().rect().contains(b.mapTo(sc.viewport(), b.rect().center())))
        self.assertIn('Vue', p.note.text())
        self.assertEqual((hits, view), ([], (w.canvas.scale, w.canvas.ox)))
        g = p.glow
        QTest.mouseClick(b, B.LeftButton)                                    # le cadre ne gêne pas le bouton
        self.assertEqual(hits, [1])
        self.assertFalse(g.timer.isActive())

    def test_every_command_has_an_answer(self):
        from vectordrive.ui.guide_panel import places
        p = self.panel()
        for i, (act, page, title) in enumerate(p.links):
            if i % 23 == 0:
                p.show_command(f'cmd:{i}')
                self.assertIn(act.text().replace('&', ''), p.note.text())
                found = places(self.w, act, page, title)
                self.assertEqual(p.glow is not None, bool(found and found[0][0]), p.note.text())

    def test_hidden_places_are_told(self):
        p, w = self.panel(), self.w
        p.show_command(self.link(p, 'v3d_top', 'Vue 3D'))
        self.assertIsNone(p.glow)
        self.assertIn('onglet montré en 3D', p.note.text())
        w.set_view_mode('3d')
        pump()
        p.show_command(self.link(p, 'v3d_top', 'Vue 3D'))
        self.assertIsNotNone(p.glow)

    def test_folded_ribbon_opens_a_moment(self):
        p, w = self.panel(), self.w
        w.ribbon.set_collapsed(True)
        low = w.ribbon.height()
        p.show_command(self.link(p, 'zoom_plate', 'Vue'))
        pump()
        self.assertGreater(w.ribbon.height(), low + 40)
        p.glow.stop()
        pump()
        self.assertLess(w.ribbon.height(), low + 5)
        self.assertTrue(w.ribbon.collapsed)


class Gestures(Win):
    """Ce que dit « Se déplacer dans le dessin », refait sur les vues."""

    def rows(self):
        from vectordrive.ui.guide import navigation
        return {t: rows for t, rows in navigation(self.w).groups}

    def test_flat_view(self):
        c = self.w.canvas
        at = QPoint(200, 150)
        before, s = c.to_doc(QPointF(at)), c.scale
        wheel(c, at)
        self.assertGreater(c.scale, s)
        for u, v in zip(before, c.to_doc(QPointF(at))):
            self.assertAlmostEqual(u, v, 6)
        self.w.A['tool_line'].trigger()                                      # aussi pendant un tracé
        for b in (B.RightButton, B.MiddleButton):
            ox = c.ox
            drag(c, b, 50)
            self.assertAlmostEqual(c.ox, ox + 50)
            self.assertEqual(c.tool, 'line')
        QTest.mouseClick(c, B.RightButton)
        self.assertEqual(c.tool, 'select')
        self.w.A['zoom_fit'].trigger()
        fit = (c.scale, c.ox)
        c.zoom_at(3.0, QPointF(at))
        QTest.mouseDClick(c, B.MiddleButton)
        QTest.mouseRelease(c, B.MiddleButton)                         # sinon tenu pour les essais suivants
        self.assertEqual((c.scale, c.ox), fit)
        c._view_t = 0.0
        self.w.A['zoom_in'].trigger()
        self.w.A['zoom_prev'].trigger()
        self.assertEqual((c.scale, c.ox), fit)
        self.w.A['tool_zoom'].trigger()
        drag(c, B.LeftButton, 3)
        self.assertGreater(c.scale, fit[0])

    def test_the_text_follows_the_settings(self):
        w = self.w
        flat = self.rows()['En 2D : la souris']
        self.assertEqual((flat[0].name, flat[0].tip), ('Molette', 'Zoom, sous le curseur'))
        w.mouse_settings({'wheel': 'defilement', 'invert': True, 'right': 'annuler'})
        flat = {r.name: r.tip for r in self.rows()['En 2D : la souris']}
        self.assertIn('défiler', flat['Molette'])
        self.assertIn('vers soi', flat['Ctrl + molette'])
        self.assertIn('Défaire', flat['Clic droit sans glisser'])
        n = len(self.rows()['En 3D : la souris'])
        w.settings.setValue('vue3d/souris', 'classique')
        self.assertNotEqual(len(self.rows()['En 3D : la souris']), n)

    def test_solid_view(self):
        w = self.w
        w.set_view_mode('3d')
        pump()
        v, c = w.panel3d.view, w.canvas
        v.setFocus()
        for b in (B.RightButton, B.LeftButton):
            yaw = v.yaw
            drag(v, b, 40)
            self.assertNotAlmostEqual(v.yaw, yaw)
        drag(v, B.RightButton, 47, M.ShiftModifier)
        self.assertAlmostEqual(v.yaw % 15, 0)
        yaw = v.yaw
        drag(v, B.RightButton, 40, release=False)
        QTest.keyClick(v, K.Key_Escape)
        self.assertAlmostEqual(v.yaw, yaw)
        for b, m in ((B.MiddleButton, M.NoModifier), (B.RightButton, M.ControlModifier)):
            pan, yaw = v.pan.toTuple(), v.yaw
            drag(v, b, 40, m)
            self.assertNotEqual(v.pan.toTuple(), pan)
            self.assertEqual(v.yaw, yaw)
        z = v.zoom
        wheel(v, v.rect().center())
        self.assertGreater(v.zoom, z)
        yaw = v.yaw
        QTest.keyClick(v, K.Key_Left)
        self.assertAlmostEqual((v.yaw - yaw) % 360, 15)
        QTest.keyClick(v, K.Key_Left, M.ShiftModifier)
        self.assertAlmostEqual((v.yaw - yaw) % 360, 105)
        pan = v.pan.toTuple()
        QTest.keyClick(v, K.Key_Left, M.ControlModifier)
        self.assertNotEqual(v.pan.toTuple(), pan)
        for up, down in ((K.Key_Plus, K.Key_Minus), (K.Key_PageUp, K.Key_PageDown)):
            z = v.zoom
            QTest.keyClick(v, up)
            self.assertGreater(v.zoom, z)
            QTest.keyClick(v, down)
            self.assertAlmostEqual(v.zoom, z)
        from vectordrive.ui.view3d import VIEWS
        for k, name in ((K.Key_7, 'dessus'), (K.Key_1, 'face'), (K.Key_3, 'cote')):
            QTest.keyClick(v, k, M.KeypadModifier)
            self.assertAlmostEqual(v.yaw % 360, VIEWS[name][0] % 360, 3, name)
        QTest.mouseDClick(v, B.LeftButton)
        QTest.mouseRelease(v, B.LeftButton)                         # sinon tenu pour les essais suivants
        self.assertAlmostEqual(v.yaw % 360, VIEWS['iso'][0] % 360, 3)
        self.assertEqual(c.tool, 'select')

    def test_solid_keys_no_longer_act_on_the_hidden_drawing(self):
        """O et 0 lançaient « Point de départ » et « Points doubles » sur le dessin 2D ; Origine, Ctrl+0, Ctrl+Pg
        zoomaient ce dessin, caché."""
        w = self.w
        w.set_view_mode('3d')
        pump()
        v, c = w.panel3d.view, w.canvas
        v.setFocus()
        ran = []
        for a in w.A.values():
            if any(s.toString() in ('0', 'O') for s in a.shortcuts()):
                a.triggered.connect(lambda *_x, n=a.text(): ran.append(n))
        flat = (c.scale, c.ox, c.oy)
        ortho = v.ortho
        QTest.keyClick(v, K.Key_O)
        self.assertNotEqual(v.ortho, ortho)
        QTest.keyClick(v, K.Key_7)
        yaw_pitch = (v.yaw, v.pitch)
        QTest.keyClick(v, K.Key_0, M.KeypadModifier)
        self.assertNotEqual((v.yaw, v.pitch), yaw_pitch)
        self.assertEqual(ran, [])
        v.fit()
        fit = v.zoom
        for k, m in ((K.Key_Home, M.NoModifier), (K.Key_0, M.ControlModifier)):
            v.zoom = 4 * fit
            QTest.keyClick(v, k, m)
            self.assertAlmostEqual(v.zoom, fit)
        QTest.keyClick(v, K.Key_PageUp, M.ControlModifier)
        self.assertGreater(v.zoom, fit)
        QTest.keyClick(v, K.Key_PageDown, M.ControlModifier)
        self.assertAlmostEqual(v.zoom, fit)
        self.assertEqual((c.scale, c.ox, c.oy), flat)
        w.set_view_mode('2d')
        pump()
        w.A['zoom_in'].trigger()
        self.assertGreater(c.scale, flat[0])


class Docs(Win):
    def test_markdown_for_docs(self):
        from vectordrive.ui.guide import commands_markdown
        t = commands_markdown(self.w)
        self.assertIn('## Se déplacer dans le dessin', t)
        self.assertIn('| Commande | Raccourci | Rôle |', t)
        self.assertNotIn('cmd:', t)
        for line in t.splitlines():
            self.assertFalse(line.startswith('| ') and line.count(' | ') < 1, line)


if __name__ == '__main__':
    unittest.main()
