"""Round rpassez (demande du 19/12 : « Passe en Z de la gravure mis en valeur plus haut dans le form avec icone HD
représentant la passe en Z »). Le champ est juste sous la profondeur, dans un bloc d'accent, avec une icône et ce que
l'outil fera, d'après les cotes du calcul. Formes fabriquées."""
import json
import os
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, Qt                                # noqa: E402
from PySide6.QtGui import QImage, QPainter                           # noqa: E402
from PySide6.QtTest import QTest                                     # noqa: E402
from PySide6.QtWidgets import QApplication                           # noqa: E402

from vectordrive.cam import model as M, strategies as S              # noqa: E402
from vectordrive.core import geom                                    # noqa: E402
from vectordrive.core.document import Document, Layer, Shape        # noqa: E402
from vectordrive.ui import cam_panel as CP                           # noqa: E402


def cone():
    return M.CamTool(id='c', name='Cône', kind='conique', tip=0.1, angle=40.0, diameter=6.0, step_down=0.2)


def engraving(**kw):
    return M.Operation(**{**dict(kind='vcarve', tool_id='c', name='Gravure', depth=0.5), **kw})


class Text(unittest.TestCase):
    """Ce que dit le bloc."""

    def say(self, depth, step):
        from PySide6.QtCore import QLocale
        from vectordrive.ui import zpass
        return zpass.describe(depth, step).replace(QLocale().decimalPoint(), ',')

    def test_en_clair(self):
        for depth, step, text in (
                (0.5, 0.25, '2 passes de 0,25 mm → 0,50 mm'),
                (0.5, 0.0, '1 seule passe de 0,50 mm'),
                (0.5, 0.8, '1 seule passe de 0,50 mm'),
                (0.5, -1.0, '1 seule passe de 0,50 mm'),
                (0.5, 0.2, '3 passes de 0,167 mm → 0,50 mm (0,20 mm au plus, en passes égales)'),
                (2.0, 0.3333, '6 passes de 0,333 mm → 2,00 mm'),
                (0.0, 0.0, 'Profondeur automatique : 1 seule passe'),
                (0.0, 0.25, 'Profondeur automatique : passes de 0,25 mm au plus, leur nombre est fixé au calcul')):
            with self.subTest((depth, step)):
                self.assertEqual(self.say(depth, step), text)

    def test_les_cotes_sont_celles_du_calcul(self):
        """Le calcul descend autrement : le bloc le dit, dernière passe plus petite comprise."""
        with mock.patch.object(S, 'levels', lambda depth, step: [-0.2, -0.4, -0.5]):
            self.assertEqual(self.say(0.5, 0.2), '3 passes de 0,20 mm, la dernière de 0,10 mm → 0,50 mm')

    def test_comme_le_parcours(self):
        """Les cotes où l'outil suit vraiment le bord d'un carré, avec et sans « bords seulement »."""
        from vectordrive.ui import zpass
        doc = Document()
        doc.layers = [Layer(name='A', items=[Shape(path=geom.Path([geom.rect(0, 0, 12, 12)]))])]
        setup = M.CamSetup()
        setup.tools = [cone()]
        for edges in (True, False):
            for step in (0.0, 0.25, 0.2, 0.3):
                with self.subTest(edges=edges, step=step):
                    op = engraving(vcarve_step=step, vcarve_edges_only=edges, vcarve_walls=False)
                    tp = S.compute(doc, setup, op, (0.0, 0.0))
                    zs, at = set(), None
                    for m in tp.moves:
                        if at is not None and m.kind != 'rapid' and abs(m.z - at.z) < 1e-9 and m.z < 0 \
                                and abs(m.x - at.x) + abs(m.y - at.y) > 5:
                            zs.add(round(m.z, 6))
                        at = m
                    want, z = [], 0.0
                    for h in zpass.cuts(0.5, step):
                        z -= h
                        want.append(round(z, 6))
                    self.assertEqual(sorted(zs, reverse=True), want)


class Reached(unittest.TestCase):
    """La profondeur annoncée est celle du parcours d'une vraie forme (relecture du 19/12)."""

    def path(self, tool, **kw):
        doc = Document()
        doc.layers = [Layer(name='A', items=[Shape(path=geom.Path([geom.rect(0, 0, 14, 9)]))])]
        setup = M.CamSetup()
        setup.tools = [tool]
        tp = S.compute(doc, setup, engraving(**kw))
        return -min(m.z for m in tp.moves if m.kind != 'rapid')

    def test_comme_le_parcours(self):
        from vectordrive.ui import zpass
        short = M.CamTool(id='c', name='Cône 90', kind='conique', tip=0.1, angle=90.0, diameter=2.0)
        seen = {}
        for name, tool, kw in (
                ('contour', short, dict(vcarve_mode='contour', depth=3.0)),
                ('axe', short, dict(vcarve_mode='axe', depth=3.0)),
                ('axe_ar', short, dict(vcarve_mode='axe_ar', depth=3.0)),
                ('passes', short, dict(depth=3.0)),                              # le calcul n'y borne rien
                ('ancienne', short, dict(depth=3.0, gravure_rule=0)),
                ('bords', short, dict(depth=3.0, vcarve_edges_only=True)),
                ('gamme', short, dict(depth=3.0, gamme_rule=885)),
                ('limite', cone(), dict(depth=1.5, vcarve_max_steps=2)),
                ('limite fine', cone(), dict(depth=1.5, vcarve_max_steps=3, resolution=0.01)),
                ('limite large', cone(), dict(depth=1.5, vcarve_max_steps=50)),
                ('limite bords', cone(), dict(depth=1.5, vcarve_max_steps=2, vcarve_edges_only=True)),
                ('limite contour', cone(), dict(depth=1.5, vcarve_max_steps=1, vcarve_mode='contour')),
                ('limite et outil', short, dict(depth=3.0, vcarve_max_steps=3, gravure_rule=0))):
            with self.subTest(name):
                op = engraving(**kw)
                deep, why = zpass.plan(op.depth, tool, op.vcarve_max_steps, {n: getattr(op, n) for n in zpass.DECIDING})
                self.assertAlmostEqual(deep, self.path(tool, **kw), places=4)
                seen[name] = why
        self.assertEqual({k: v for k, v in seen.items() if v},
                         {'contour': 'outil', 'axe': 'outil', 'axe_ar': 'outil', 'ancienne': 'outil',
                          'limite': 'passes', 'limite fine': 'passes', 'limite et outil': 'passes'})

    def test_jamais_long_pendant_la_frappe(self):
        """Une profondeur absurde en cours de saisie : pas de calcul d'essai, la profondeur demandée."""
        from vectordrive.ui import zpass
        with mock.patch.object(S, 'compute', side_effect=AssertionError('calcul lancé')):
            self.assertEqual(zpass.plan(50000.0, cone(), 0, {'vcarve_mode': 'contour'}), (50000.0, ''))
            self.assertEqual(zpass.plan(90.0, cone(), 500, {'vcarve_mode': 'passes', 'resolution': 0.01}),
                             (90.0, ''))
            self.assertEqual(zpass.plan(2.0, None), (2.0, ''))
            self.assertEqual(zpass.plan(2.0, M.CamTool(kind='fraise', diameter=2.0)), (2.0, ''))

    def test_rapide_jusqu_a_la_borne(self):
        """Le plus long des calculs d'essai permis, les deux ensemble (avec et sans limite) : sous 100 ms au repos.
        Moins de 100 retraits (80 ; 107 et plus sans l'une de ses bornes), et moins de 4 fois un calcul fixe mesuré
        tour à tour (1 à 1,8)."""
        import math
        import time
        import shapely
        from vectordrive.ui import zpass

        def fixed():
            for k in range(400):
                pts = shapely.get_coordinates(shapely.segmentize(shapely.box(0, 0, 30, 20).buffer(-0.02 * k), 0.5))
                sum(math.hypot(x, y) for x, y in pts.tolist())
        for top, mode in ((1.0, 'passes'), (0.99 * zpass.WIDEST, 'passes'), (0.99 * zpass.WIDEST, 'contour')):
            op = engraving(vcarve_mode=mode, resolution=top / zpass.OFFSETS)
            options = {n: getattr(op, n) for n in zpass.DECIDING}
            depth, took, ref = (top - 0.05) / math.tan(math.radians(20)), [], []
            for _ in range(5):
                zpass._reach.cache_clear()
                with mock.patch.object(shapely, 'buffer', side_effect=shapely.buffer) as cut:
                    at = time.perf_counter()
                    zpass.plan(depth, cone(), zpass.OFFSETS - 3, options)
                    took.append(time.perf_counter() - at)
                at = time.perf_counter()
                fixed()
                ref.append(time.perf_counter() - at)
            self.assertEqual(zpass._reach.cache_info().currsize, 2)                    # les deux ont été faits
            self.assertTrue(0 < cut.call_count < 100, (top, mode, cut.call_count))
            self.assertLess(min(took), 4 * min(ref), (top, mode))

    def test_un_seul_calcul_pour_les_memes_reglages(self):
        from vectordrive.ui import zpass
        real, calls = S.compute, []
        with mock.patch.object(S, 'compute', lambda *a, **k: calls.append(1) or real(*a, **k)):
            for _ in range(3):
                zpass.plan(0.777, cone(), 0, {'vcarve_mode': 'axe'})
        self.assertEqual(len(calls), 1)


class Form(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def form(self, op, size=(1326, 640), tools=None):
        d = CP.FieldsDialog(None, None, op, doc=Document(), tools=tools or [cone()], preset=op.kind)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.hide)
        d.show()
        d.resize(*size)
        for _ in range(5):
            self.app.processEvents()
        return d

    def seen(self, w):
        """Le champ entier est-il dans la partie visible de sa colonne ?"""
        d = w.window()
        view = next(s for s in d.board.scrolls if s.isAncestorOf(w)).viewport()
        return all(view.rect().contains(w.mapTo(view, p)) for p in (QPoint(0, 0), w.rect().bottomRight()))

    def test_sous_la_profondeur_sans_defiler(self):
        d = self.form(engraving(vcarve_step=0.25))
        deep, step = d.widgets['depth'], d.widgets['vcarve_step']
        self.assertTrue(self.seen(step))                              # fenêtre d'un écran de 1366 x 768
        gap = step.mapTo(d, QPoint(0, 0)).y() - deep.mapTo(d, QPoint(0, deep.height())).y()
        self.assertTrue(0 < gap < 70, gap)                            # rien entre les deux que le libellé
        self.assertTrue(d.rows['vcarve_step'][0].font().bold())
        self.assertFalse(d.rows['depth'][0].font().bold())
        self.assertTrue(self.seen(d.pass_box))

    def test_tabulation(self):
        d = self.form(engraving())
        deep, step = d.widgets['depth'], d.widgets['vcarve_step']
        deep.setFocus()
        QTest.keyClick(deep, Qt.Key.Key_Tab)
        self.assertIs(d.focusWidget(), step)
        QTest.keyClick(step, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        self.assertIs(d.focusWidget(), deep)

    def test_a_jour_pendant_la_frappe(self):
        d = self.form(engraving())
        step, note, icon = d.widgets['vcarve_step'], d.pass_box.note, d.pass_box.icon
        self.assertTrue(note.text().startswith('1 '), note.text())
        self.assertEqual(icon.passes, 1)
        high = d.pass_box.height()
        step.selectAll()
        seen = []
        for c in '0' + step.locale().decimalPoint() + '2':
            QTest.keyClicks(step, c)
            self.app.processEvents()
            seen.append((icon.passes, d.pass_box.height()))
        self.assertEqual(seen, [(1, high), (1, high), (3, high)])     # sans Entrée, et rien ne bouge
        QTest.keyClicks(step, '5')
        self.assertEqual(icon.passes, 2)
        self.assertTrue(note.text().startswith('2 '), note.text())
        d.widgets['depth'].setValue(1.0)                              # la profondeur aussi
        self.assertEqual(icon.passes, 4)

    def note(self, d):
        return d.pass_box.note.text().replace(d.widgets['depth'].locale().decimalPoint(), ',')

    def choose(self, d, name, value):
        d.widgets[name].setCurrentIndex(d.widgets[name].findData(value))

    def test_limite_par_l_outil(self):
        """Cône de 90°, Ø 2, 3 mm par 0,5 en contour : l'outil s'arrête à 0,95 en 2 passes, le bloc en disait 6."""
        short = M.CamTool(id='s', name='Cône 90', kind='conique', tip=0.1, angle=90.0, diameter=2.0)
        d = self.form(engraving(tool_id='s', depth=3.0, vcarve_step=0.5), tools=[short, cone()])
        self.assertEqual(self.note(d), '6 passes de 0,50 mm → 3,00 mm')         # ce mode-là ne borne pas
        for mode in ('contour', 'axe'):
            self.choose(d, 'vcarve_mode', mode)
            self.assertEqual(self.note(d), '2 passes de 0,475 mm → 0,95 mm — limité par l’outil (3,00 mm demandés)')
            self.assertEqual(d.pass_box.icon.passes, 2)
        self.choose(d, 'tool_id', 'c')                                          # un outil plus long : jusqu'au fond
        self.assertEqual(self.note(d), '6 passes de 0,50 mm → 3,00 mm')

    def test_fiche_d_outil_incomplete(self):
        """Pointe, angle ou diamètre vide, nul ou illisible : le formulaire s'ouvre, la profondeur demandée."""
        from vectordrive.ui import zpass
        options = {n: getattr(engraving(), n) for n in zpass.DECIDING}
        for name, value in (('tip', None), ('tip', ''), ('tip', 0.0), ('tip', -1.0), ('angle', None), ('angle', 0.0),
                            ('angle', ''), ('diameter', None), ('diameter', 0.0)):
            with self.subTest(name=name, value=value):
                tool = cone()
                setattr(tool, name, value)
                for limit in (0, 2):
                    deep, why = zpass.plan(0.5, tool, limit, options)
                    self.assertTrue(0 < deep <= 0.5, deep)
                    if value is None or value == '' or name == 'angle':
                        self.assertEqual((deep, why), (0.5, ''))
                with mock.patch.object(CP.FieldsDialog, 'current_tool', lambda d, tool=tool: tool):
                    d = CP.FieldsDialog(None, None, engraving(vcarve_step=0.25, depth=0.5), doc=Document(),
                                        tools=[cone()], preset='vcarve')
                self.addCleanup(d.deleteLater)
                self.assertIn('passe', d.pass_box.note.text())

    def test_nombre_de_passes_limite(self):
        d = self.form(engraving(depth=1.5, vcarve_step=0.4))
        self.assertTrue(self.note(d).startswith('4 passes de 0,375 mm → 1,50 mm'))
        d.widgets['vcarve_max_steps'].setValue(2)
        self.assertEqual(self.note(d),
                         '2 passes de 0,275 mm → 0,549 mm — nombre de passes limité à 2 (1,50 mm demandés)')
        d.widgets['vcarve_edges_only'].setChecked(True)                         # la finition ne suit pas la limite
        self.assertTrue(self.note(d).startswith('4 passes de 0,375 mm → 1,50 mm'))
        d.widgets['vcarve_edges_only'].setChecked(False)
        d.widgets['relief_band'].setChecked(True)                               # la case de relief l'emporte, si elle
        self.assertEqual('limité' in self.note(d), d.widgets['vcarve_max_steps'].isEnabled())                 # agit

    def test_operation_liee(self):
        d = self.form(engraving(depth=0.6, vcarve_step=0.2, link_previous=True))
        self.assertEqual(self.note(d), '3 passes au plus de 0,20 mm → 0,60 mm')
        d.widgets['link_previous'].setChecked(False)
        self.assertEqual(self.note(d), '3 passes de 0,20 mm → 0,60 mm')
        d.widgets['link_previous'].setChecked(True)
        d.widgets['vcarve_step'].setValue(0.0)
        self.assertEqual(self.note(d), '1 seule passe de 0,60 mm')

    def test_rien_ne_change_dans_l_operation(self):
        op = engraving(vcarve_step=0.25, step_down=0.2)
        before = op.to_dict() if hasattr(op, 'to_dict') else dict(vars(op))
        d = self.form(op)
        d.apply()
        self.assertEqual(op.to_dict() if hasattr(op, 'to_dict') else dict(vars(op)), before)

    def test_les_autres_parcours(self):
        """Une poche : pas de bloc ; une stratégie de plugin : le champ, sans rien annoncer."""
        d = self.form(M.Operation(kind='poche', tool_id='c', depth=0.5, step_down=0.25))
        self.assertTrue(d.pass_box.isHidden())
        self.assertFalse(d.widgets['step_down'].isHidden())
        d = self.form(M.Operation(kind='strategie_absente', tool_id='c', depth=0.5))
        self.assertTrue(d.widgets['vcarve_step'].isVisibleTo(d))
        self.assertFalse(d.pass_box.marked)
        self.assertFalse(d.pass_box.icon.isVisibleTo(d) or d.pass_box.note.isVisibleTo(d))

    def test_la_disposition_choisie(self):
        """Les cases rangées à la guise de l'utilisateur : le bloc suit la sienne, rien n'est réécrit."""
        from vectordrive import portable
        st, key = portable.settings(), CP.CASES_KEYS[True]
        for k in (key, key + '_pliees', CP.SWAPPED_KEY):
            self.addCleanup(lambda k=k, v=st.value(k): st.remove(k) if v is None else st.setValue(k, v))
        mine = json.dumps([['Vitesses', 'Outil', 'Opération'], ['Entrées et liaisons', 'Profondeurs']])
        st.setValue(CP.SWAPPED_KEY, True)
        st.setValue(key, mine)
        d = self.form(engraving())
        self.assertTrue(d.board.columns[1].isAncestorOf(d.pass_box))
        self.assertTrue(d.board.tiles['Profondeurs'].isAncestorOf(d.pass_box))
        d.accept()
        self.assertEqual(st.value(key), mine)

    def test_le_schema_dit_le_meme_nombre(self):
        """2 mm par 0,3333 : 6 passes au calcul et dans le bloc ; le schéma en disait 7."""
        d = self.form(engraving(depth=2.0, vcarve_step=0.333))
        d.widgets['vcarve_step'].setDecimals(4)
        d.widgets['vcarve_step'].setValue(0.3333)
        seen = []

        class Say(str):
            def format(self, *a):                                      # noqa: A003
                seen.append((str(self), a))
                return str.format(self, *a)
        with mock.patch.object(CP, 'tr', lambda s: Say(s)):
            d.illustration.grab()
        self.assertIn(('Profondeur {0} mm — {1} passe(s)', ('2', 6)), seen)
        self.assertEqual(d.pass_box.icon.passes, 6)
        self.choose(d, 'vcarve_mode', 'contour')                      # bornée par l'outil : le schéma aussi
        d.widgets['depth'].setValue(20.0)
        seen.clear()
        with mock.patch.object(CP, 'tr', lambda s: Say(s)):
            d.illustration.grab()
        self.assertIn(('Profondeur {0} mm — {1} passe(s)', ('8.105', 25)), seen)


class Icon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def draw(self, n, side=48):
        from vectordrive.ui import zpass
        im = QImage(side, side, QImage.Format.Format_ARGB32)
        im.fill(Qt.GlobalColor.transparent)
        p = QPainter(im)
        p.scale(side / 48, side / 48)
        zpass.paint_icon(p, n, {'ink': '#000000', 'accent': '#ff0000', 'stock': '#00ff00'})
        p.end()
        return im

    def test_autant_de_paliers_que_de_passes(self):
        for n in (1, 2, 3, 4, 5, 9):
            im = self.draw(n, 384)
            # les paliers : les hauteurs où le trait d'accent est large
            rows = [sum(im.pixelColor(x, y).red() > 200 for x in range(0, 384, 2)) > 12 for y in range(384)]
            steps = sum(b and not a for a, b in zip(rows, rows[1:]))
            self.assertEqual(steps, min(n, 5), n)

    def test_nette_a_toute_echelle(self):
        """À 125, 150 et 200 % : dessinée aux pixels de l'écran, pas une image de 48 px agrandie."""
        from vectordrive.ui import zpass
        icon = zpass.PassIcon()
        icon.set_passes(2)
        self.assertTrue(40 <= icon.width() <= 48)
        for k in (1.25, 1.5, 2.0):
            side = int(48 * k)
            im = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
            im.setDevicePixelRatio(k)
            im.fill(Qt.GlobalColor.transparent)
            icon.render(im, QPoint(0, 0), renderFlags=icon.RenderFlag(0))
            im.setDevicePixelRatio(1)
            # un bord vertical de l'outil : au plus un pixel de transition, à la taille de l'écran
            row = [im.pixelColor(x, int(6 * k)).alpha() for x in range(side)]
            self.assertEqual(max(row), 255, k)
            self.assertLessEqual(sum(0 < a < 255 for a in row), 2, (k, row))

    def test_lisible_dans_tous_les_themes(self):
        from vectordrive.ui import theme, themes, zpass
        for t in themes.BUILTIN.values():
            with self.subTest(t.key), mock.patch.object(theme, 'current', lambda t=t: t):
                c = zpass.colors()
                self.assertGreaterEqual(themes.contrast(c['ink'], c['back']), 4.5)      # le texte
                self.assertGreaterEqual(themes.contrast(c['ink'], c['stock']), 3.0)     # l'outil sur la matière
                self.assertGreaterEqual(themes.contrast(c['accent'], c['back']), 1.5)   # le cadre, les paliers


if __name__ == '__main__':
    unittest.main()
