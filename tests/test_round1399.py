"""Round « rmarqueurs » (demande du 17/12 : « Queue assistant IA possibilité d'ajouter marqueurs dessin pour faciliter
la rédaction d'instruction : on marque un point, une zone ronde ou rectangle, un contour, une sélection, une surface.
On peut alors les nommer pour y faire le focus; »).
Les marqueurs de l'assistant : six natures posées depuis son panneau, nommés M1, M2… (renommés), dessinés par-dessus le
plan de travail sans entrer dans le dessin, gardés dans le .vdz, hors de Ctrl+Z, orphelins signalés ; cités par @nom
(complété à la frappe), leur géométrie exacte jointe à la demande ; deux outils de l'assistant (liste, focus). Aucun
appel réseau : un fournisseur simulé, des clés simulées."""
import json
import math
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmarqueurs.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

BEFORE = 'avant : pas de marqueurs de l’assistant (agent/markers.py absent)'
KEY = 'sk-essai-0123456789abcdefXYZ'                   # une clé simulée


def mk():
    try:
        from vectordrive.agent import markers as M
    except ImportError:
        raise AssertionError(BEFORE) from None
    return M


def plate_with_hole():
    """Une plaque 40 × 40 percée d'un trou de rayon 5 au centre (une seule forme, deux contours)."""
    return Shape(path=geom.Path([geom.rect(0, 0, 40, 40), geom.circle((20, 20), 5)]), tool=0)


def reply(text):
    return {'choices': [{'message': {'role': 'assistant', 'content': text}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 2}}


def call(name, k, args):
    return {'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': k, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]},
        'finish_reason': 'tool_calls'}], 'usage': {'prompt_tokens': 10, 'completion_tokens': 2}}


class Keys:
    def load(self, p):
        return KEY if p == 'mistral' else ''

    def stored(self, p):
        return p == 'mistral'

    def save(self, p, k):
        pass

    def forget(self, p):
        pass


# --- la logique seule ------------------------------------------------------------------------------------------
class Module(unittest.TestCase):

    def setUp(self):
        self.M = mk()
        self.doc = Document()
        self.plate = plate_with_hole()
        self.bar = Shape(path=geom.Path([geom.rect(60, 0, 40, 20)]), tool=0)
        self.doc.add(self.plate)
        self.doc.add(self.bar)

    def test_names_store_and_vdz(self):
        """M1, M2… proposés ; renommer (doublon, @, vide refusés) ; supprimer ; gardés dans le .vdz et relus."""
        M = self.M
        a = M.add(self.doc, 'point', {'x': 5, 'y': 5})
        b = M.add(self.doc, 'rectangle', {'x0': 0, 'y0': 0, 'x1': 10, 'y1': 8})
        self.assertEqual((a['nom'], b['nom']), ('M1', 'M2'))
        self.assertNotEqual(a['couleur'], b['couleur'])
        self.assertIsNotNone(M.change(self.doc, 'm1', nom='trou gauche'))
        for bad in ('M2', 'a@b', '  ', 'x[1]'):
            self.assertIsNone(M.change(self.doc, 'trou gauche', nom=bad), bad)
        self.assertEqual(M.next_name(M.load(self.doc)), 'M1')        # M1 libéré par le renommage
        c = M.add(self.doc, 'rond', {'cx': 70, 'cy': 10, 'r': 3})
        self.assertEqual(c['nom'], 'M1')
        self.assertTrue(M.remove(self.doc, 'M1'))
        self.assertFalse(M.remove(self.doc, 'M1'))
        with self.assertRaises(ValueError):
            M.add(self.doc, 'point', {'x': float('nan'), 'y': 0})
        from vectordrive.io import native
        path = os.path.join(tempfile.mkdtemp(), 'marqueurs.vdz')
        native.write(self.doc, path)
        back = native.read(path)
        self.assertEqual([m['nom'] for m in M.load(back)], ['trou gauche', 'M2'])
        self.assertEqual(sum(len(L.items) for L in back.layers), 2, 'aucun objet ajouté au dessin')
        back.extra[M.KEY] = {'v': 1, 'items': [{'nom': 'X', 'type': 'inconnu'}, 'abîmé', None]}
        self.assertEqual(M.load(back), [], 'un marqueur illisible est ignoré, sans erreur')

    def test_surface_with_hole(self):
        """Une surface : le contour qui entoure le clic au plus près, avec les trous de sa forme ; aire exacte."""
        M = self.M
        sh, oi, holes = M.surface_at(self.doc, 5, 5)
        self.assertIs(sh, self.plate)
        self.assertEqual((oi, holes), (0, [1]))
        m = M.add(self.doc, 'surface', {'x': 5, 'y': 5, 'objet': sh.id, 'contour': oi, 'trous': holes})
        d = M.describe(self.doc, m)
        self.assertEqual(d['type'], 'surface')
        self.assertAlmostEqual(d['area'], 1600 - math.pi * 25, delta=0.01)
        self.assertEqual(len(d['holes']), 1)
        self.assertTrue(d['outer']['closed'])
        sh2, oi2, holes2 = M.surface_at(self.doc, 20, 20)            # dans le trou : le trou lui-même
        self.assertEqual((oi2, holes2), (1, []))
        self.assertIsNone(M.surface_at(self.doc, 50, 50))

    def test_describe_each_kind(self):
        """Coordonnées en mm, objets concernés, contour (points, longueur, aire, sens), aire des zones."""
        M = self.M
        p = M.add(self.doc, 'point', {'x': 5, 'y': 5})
        r = M.add(self.doc, 'rond', {'cx': 20, 'cy': 20, 'r': 2})
        q = M.add(self.doc, 'rectangle', {'x0': 55, 'y0': -5, 'x1': 105, 'y1': 25})
        c = M.add(self.doc, 'contour', {'objet': self.bar.id, 'contour': 0})
        s = M.add(self.doc, 'selection', {'objets': [self.plate.id, self.bar.id]})
        dp = M.describe(self.doc, p)
        self.assertEqual((dp['x'], dp['y']), (5.0, 5.0))
        self.assertEqual([o['id'] for o in dp['objects_under']], [self.plate.id])
        self.assertEqual(M.describe(self.doc, M.add(self.doc, 'point', {'x': 20, 'y': 20}))['objects_under'], [],
                         'dans le trou : hors de la matière')
        dr = M.describe(self.doc, r)
        self.assertAlmostEqual(dr['area'], math.pi * 4, places=3)
        self.assertEqual(dr['diameter'], 4.0)
        dq = M.describe(self.doc, q)
        self.assertEqual((dq['width'], dq['height'], dq['area']), (50.0, 30.0, 1500.0))
        self.assertEqual([(o['id'], o['inside']) for o in dq['objects_touching']], [(self.bar.id, True)])
        dc = M.describe(self.doc, c)
        self.assertEqual(dc['contour']['area'], 800.0)
        self.assertEqual(dc['contour']['length'], 120.0)
        self.assertTrue(dc['contour']['closed'])
        self.assertIn(dc['contour']['direction'], ('clockwise', 'counter-clockwise'))
        self.assertEqual(dc['object']['id'], self.bar.id)
        ds = M.describe(self.doc, s)
        self.assertEqual(ds['bbox'], [0.0, 0.0, 100.0, 40.0])
        self.assertEqual(len(ds['objects']), 2)
        self.assertNotIn('orphan', ds)

    def test_cited_and_context(self):
        """@nom cité (casse indifférente, nom à espaces, une adresse de courriel n'en est pas une) ; le bloc joint."""
        M = self.M
        M.add(self.doc, 'point', {'x': 5, 'y': 5})
        M.add(self.doc, 'point', {'x': 6, 'y': 6})
        M.change(self.doc, 'M2', nom='trou gauche')
        M.add(self.doc, 'point', {'x': 7, 'y': 7})                    # M2 à nouveau
        ms = M.load(self.doc)
        got = M.cited('Perce en @trou gauche puis @m1, écris à a@M2.fr ; @M10 n’existe pas', ms)
        self.assertEqual([m['nom'] for m in got], ['trou gauche', 'M1'])
        self.assertEqual(M.context(self.doc, []), '')
        text = M.context(self.doc, got)
        self.assertTrue(text.startswith('<markers>') and text.endswith('</markers>'))
        lines = [json.loads(x) for x in text.splitlines() if x.startswith('{')]
        self.assertEqual([(d['name'], d['x'], d['y']) for d in lines], [('trou gauche', 6.0, 6.0), ('M1', 5.0, 5.0)])
        self.assertEqual(M.mention_prefix('voir @M', 7), (5, 'M'))
        self.assertIsNone(M.mention_prefix('a@M', 3))
        self.assertIsNone(M.mention_prefix('@M\nsuite', 9))
        self.assertEqual(M.completions('m', ms), ['M1', 'M2'])
        self.assertEqual(M.completions('TROU', ms), ['trou gauche'])

    def test_orphans(self):
        """Un objet supprimé : son marqueur est orphelin, dit et gardé ; jamais une erreur."""
        M = self.M
        c = M.add(self.doc, 'contour', {'objet': self.bar.id, 'contour': 0})
        s = M.add(self.doc, 'selection', {'objets': [self.plate.id, self.bar.id]})
        f = M.add(self.doc, 'surface', {'x': 5, 'y': 5, 'objet': self.plate.id, 'contour': 0, 'trous': [1]})
        layer = self.doc.layer_of(self.bar)
        layer.items.remove(self.bar)
        dc, ds = M.describe(self.doc, c), M.describe(self.doc, s)
        self.assertTrue(dc['orphan'])
        self.assertEqual(dc['missing'], [self.bar.id])
        self.assertNotIn('contour', dc)
        self.assertTrue(ds['orphan'])
        self.assertEqual([o['id'] for o in ds['objects']], [self.plate.id])
        self.assertIsNone(M.focus_box(self.doc, c))
        self.plate.path = geom.Path([geom.rect(0, 0, 40, 40)])        # le trou retiré de la forme
        df = M.describe(self.doc, f)
        self.assertTrue(df['orphan'])
        self.assertEqual(df['missing'], [f'{self.plate.id}#1'])
        self.assertEqual(len(M.load(self.doc)), 3, 'gardés')


# --- dans la fenêtre --------------------------------------------------------------------------------------------
class Panel(unittest.TestCase):

    def setUp(self):
        mk()
        self.base = pathlib.Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {'VECTORDRIVE_ASSISTANT_DIR': str(self.base / 'assistant'),
                                           'VECTORDRIVE_MEMORY': str(self.base / 'memoire.md')})
        env.start()
        self.addCleanup(env.stop)
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        self.addCleanup(self.forget)
        self.addCleanup(self.clean)
        self.plate = plate_with_hole()
        self.w.canvas.doc.add(self.plate)
        self.w.canvas.invalidate()
        self.w.resize(1366, 768)
        self.w.show()
        app.processEvents()
        self.w.canvas.fit((-10, -10, 60, 50))
        self.p = self.w.show_assistant_panel()
        self.p.keys = Keys()
        self.p.provider.setCurrentIndex(self.p.provider.findData('mistral'))
        self.p.mode.setCurrentIndex(self.p.mode.findData('avance'))
        self.p.model.setEditText('mistral-large-latest')
        self.box = self.p.markers
        self.bodies, self.queue = [], []

    def clean(self):
        self.p.wait(10)
        self.p.shutdown()
        self.w.modified = False
        for t in self.w.docs:
            t.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def forget(self):
        try:
            st = self.w.settings
            for k in ('assistant/mode', 'assistant/fournisseur', 'assistant/modele_mistral',
                      'assistant/avertir_jetons'):
                st.remove(k)
        except RuntimeError:
            pass

    def send(self, body):
        self.bodies.append(json.loads(json.dumps(body)))
        return self.queue.pop(0) if self.queue else reply('Fini.')

    def ask(self, text, replies):
        self.queue = list(replies)
        self.p.client_for = lambda _p: self.send
        self.assertTrue(self.p.send(text))
        self.assertTrue(self.p.wait(20))
        app.processEvents()

    def at(self, x, y):
        return self.w.canvas.to_screen(x, y)

    def tool(self):
        from vectordrive.ui.ai_markers import MarkerTool
        t = self.w.canvas.tool_obj
        self.assertIsInstance(t, MarkerTool)
        return t

    def put_all(self):
        """Les six natures posées à la souris (outil du canevas) ou d'un clic (sélection)."""
        c = self.w.canvas
        self.assertTrue(self.box.start('point'))
        self.tool().press(self.at(5, 5), (5.0, 5.0), None)
        self.assertEqual(c.tool, 'select', 'l’outil rend la main')
        self.box.start('rond')                                        # centre, puis un second clic au rayon
        t = self.tool()
        t.press(self.at(20, 20), (20.0, 20.0), None)
        t.release(self.at(20, 20), (20.0, 20.0), None)
        t.move(self.at(23, 24), (23.0, 24.0), None)
        t.press(self.at(23, 24), (23.0, 24.0), None)
        self.box.start('rectangle')                                   # glisser
        t = self.tool()
        t.press(self.at(1, 1), (1.0, 1.0), None)
        t.move(self.at(11, 9), (11.0, 9.0), None)
        t.release(self.at(11, 9), (11.0, 9.0), None)
        self.box.start('contour')                                     # un clic sur le trou
        self.tool().press(self.at(25, 20), (25.0, 20.0), None)
        self.box.start('surface')                                     # un clic dans la matière
        self.tool().press(self.at(3, 30), (3.0, 30.0), None)
        c.select([self.plate])
        self.assertTrue(self.box.start('selection'))
        from vectordrive.agent import markers as M
        return M.load(c.doc)

    def test_put_each_kind(self):
        """Six marqueurs nommés M1…M6, listés, le dessin marqué modifié ; aucun objet ajouté au dessin."""
        self.w.modified = False
        ms = self.put_all()
        self.assertEqual([(m['nom'], m['type']) for m in ms],
                         [('M1', 'point'), ('M2', 'rond'), ('M3', 'rectangle'), ('M4', 'contour'),
                          ('M5', 'surface'), ('M6', 'selection')])
        self.assertAlmostEqual(ms[1]['r'], 5.0, places=6)
        self.assertEqual((ms[2]['x0'], ms[2]['y0'], ms[2]['x1'], ms[2]['y1']), (1.0, 1.0, 11.0, 9.0))
        self.assertEqual((ms[3]['objet'], ms[3]['contour']), (self.plate.id, 1))
        self.assertEqual((ms[4]['contour'], ms[4]['trous']), (0, [1]))
        self.assertEqual(ms[5]['objets'], [self.plate.id])
        self.assertEqual(self.box.tree.topLevelItemCount(), 6)
        self.assertEqual(self.box.tabs.tabText(1), 'Marqueurs (6)')
        self.assertIs(self.box.tabs.currentWidget(), self.box, 'la liste montrée après une pose')
        self.assertIs(self.box.tabs.widget(0), self.p.stack, 'la discussion dans l’onglet d’à côté')
        self.assertEqual([a.text() for a in self.box.btn_new.menu().actions()],
                         ['Point', 'Zone ronde', 'Zone rectangle', 'Contour', 'Sélection', 'Surface'])
        self.assertTrue(self.w.modified)
        self.assertEqual(sum(len(L.items) for L in self.w.canvas.doc.layers), 1)
        self.w.canvas.select([])
        self.assertFalse(self.box.start('selection'), 'sans sélection : rien')

    def test_overlay_hidden_and_not_in_history(self):
        """Dessinés par-dessus le plan de travail (pas dans le dessin) ; masqués : plus dessinés ; Ctrl+Z ne les touche
        pas ; pas dans un export de la sélection ni dans un modèle."""
        c = self.w.canvas
        self.w.push_undo('essai')
        c.doc.add(Shape(path=geom.Path([geom.rect(45, 0, 5, 5)]), tool=0))
        self.box.start('rectangle')
        t = self.tool()
        t.press(self.at(0, 0), (0.0, 0.0), None)
        t.move(self.at(40, 40), (40.0, 40.0), None)
        t.release(self.at(40, 40), (40.0, 40.0), None)
        self.box.set_color('M1', '#00ff00')
        app.processEvents()

        def green():
            img = c.grab().toImage()
            n = 0
            for y in range(0, img.height(), 3):
                for x in range(0, img.width(), 3):
                    q = QColor(img.pixel(x, y))
                    n += q.green() > 200 and q.red() < 90 and q.blue() < 90
            return n
        self.assertGreater(green(), 20)
        self.assertTrue(self.box.set_visible('M1', False))
        app.processEvents()
        self.assertEqual(green(), 0)
        self.assertEqual(self.box.tree.topLevelItem(0).checkState(0), Qt.CheckState.Unchecked)
        self.w.undo()
        from vectordrive.agent import markers as M
        self.assertEqual([m['nom'] for m in M.load(c.doc)], ['M1'], 'hors de l’historique du dessin')
        self.assertEqual(sum(len(L.items) for L in c.doc.layers), 1)
        from vectordrive.ui.export_dialog import selection_document
        self.assertNotIn(M.KEY, selection_document(c.doc, [self.plate]).extra)
        from vectordrive.io import doc_templates
        self.assertIn("'ia_marqueurs'", pathlib.Path(doc_templates.__file__).read_text(encoding='utf-8'))

    def test_list_rename_menu_focus_orphan(self):
        """Double clic : renommer ; menu du clic droit (construit sans l'ouvrir) ; focus = vue cadrée et sélection ;
        un objet supprimé : « orphelin » dans la liste."""
        c = self.w.canvas
        self.box.start('contour')
        self.tool().press(self.at(25, 20), (25.0, 20.0), None)
        it = self.box.tree.topLevelItem(0)
        self.box.tree.editItem(it, 0)
        it.setText(0, 'trou central')
        app.processEvents()
        from vectordrive.agent import markers as M
        self.assertEqual([m['nom'] for m in M.load(c.doc)], ['trou central'])
        self.assertFalse(self.box.rename('trou central', 'a@b'))
        m = self.box.menu(None, exec_menu=False)
        texts = [a.text() for a in m.actions() if a.text()]
        for want in ('Focus', 'Renommer', 'Couleur…', 'Masquer', 'Supprimer'):
            self.assertIn(want, texts)
        m.deleteLater()
        c.select([])
        c.fit((-500, -500, 500, 500))
        got = self.box.focus('trou central')
        self.assertEqual(c.selection, [self.plate])
        self.assertFalse(got['orphan'])
        x0, y0 = c.to_doc(QPointF(c.rect().topLeft()))
        x1, y1 = c.to_doc(QPointF(c.rect().bottomRight()))
        self.assertLess(abs(x1 - x0), 60, 'vue cadrée sur le trou')
        c.select([self.plate])
        self.w.delete()                                   # la vraie commande Supprimer (pas documentChanged)
        app.processEvents()
        self.assertEqual(sum(len(L.items) for L in c.doc.layers), 0)
        self.assertIn('orphelin', self.box.tree.topLevelItem(0).text(1))
        self.assertTrue(self.box.focus('trou central')['orphan'])
        self.w.undo()                                     # Ctrl+Z : l'objet rendu, le marqueur redevient valide
        app.processEvents()
        self.assertEqual(sum(len(L.items) for L in c.doc.layers), 1)
        self.assertNotIn('orphelin', self.box.tree.topLevelItem(0).text(1))
        self.assertFalse(self.box.focus('trou central')['orphan'])
        self.assertTrue(self.box.remove('trou central'))
        self.assertEqual(self.box.tree.topLevelItemCount(), 0)

    def test_completion_while_typing(self):
        """Après @, les noms proposés dans une liste ; les vraies touches dans la liste ouverte : Entrée ou Tab mettent
        la ligne courante (la 1re sans ligne choisie), Échap ferme sans rien changer ; ensuite Entrée revient à la
        demande."""
        self.box.add('point', {'x': 1.0, 'y': 1.0})
        self.box.add('point', {'x': 2.0, 'y': 2.0}, name='bord haut')
        self.box.add('point', {'x': 3.0, 'y': 3.0}, name='bord bas')
        inp = self.p.input
        pop = self.box.completer.completer.popup()

        def typed(text):
            inp.clear()
            inp.setFocus()
            app.processEvents()
            QTest.keyClicks(inp, text)
            app.processEvents()
            self.assertTrue(pop.isVisible(), 'la liste ouverte')
            return self.box.completer.model.stringList()

        rows = typed('Perce en @b')
        self.assertEqual(sorted(rows), ['bord bas', 'bord haut'])
        QTest.keyClick(pop, Qt.Key.Key_Return)                     # aucune ligne choisie : la 1re
        app.processEvents()
        self.assertEqual(inp.toPlainText(), 'Perce en @' + rows[0] + ' ')
        self.assertFalse(pop.isVisible())
        app.processEvents()
        QTest.keyClick(inp, Qt.Key.Key_Return)
        self.assertEqual(inp.toPlainText(), 'Perce en @' + rows[0] + ' \n', 'ensuite Entrée revient à la demande')
        rows = typed('Perce en @b')
        QTest.keyClick(pop, Qt.Key.Key_Down)
        QTest.keyClick(pop, Qt.Key.Key_Down)
        want = pop.currentIndex().data()
        self.assertIn(want, rows)
        QTest.keyClick(pop, Qt.Key.Key_Tab)                        # la ligne courante, pas de tabulation
        app.processEvents()
        self.assertEqual(inp.toPlainText(), 'Perce en @' + want + ' ')
        typed('Vois @bo')
        QTest.keyClick(pop, Qt.Key.Key_Escape)                     # fermée, rien de changé
        app.processEvents()
        self.assertFalse(pop.isVisible())
        self.assertEqual(inp.toPlainText(), 'Vois @bo')
        inp.clear()

    def test_request_gets_marker_geometry_and_tools(self):
        """Une demande qui cite @M1 : sa définition exacte jointe (pas sans citation) ; l'assistant liste les marqueurs
        et fait le focus sur l'un d'eux par ses outils."""
        c = self.w.canvas
        self.box.start('surface')
        self.tool().press(self.at(3, 30), (3.0, 30.0), None)
        self.assertEqual(self.box.tabs.currentIndex(), 1)
        self.ask('Grave un quadrillage dans @M1 stp', [reply('Vu.')])
        self.assertEqual(self.box.tabs.currentIndex(), 0, 'la discussion montrée à l’envoi')
        sent = self.bodies[0]['messages'][-1]['content']
        self.assertIn('<markers>', sent)
        d = json.loads(next(x for x in sent.splitlines() if x.startswith('{"name":"M1"')))
        self.assertEqual((d['type'], d['contour_index'], d['object']['id']), ('surface', 0, self.plate.id))
        self.assertAlmostEqual(d['area'], 1600 - math.pi * 25, delta=0.01)
        self.assertEqual(len(d['holes']), 1)
        self.assertIn('Marqueurs joints : M1', self.p.view.toPlainText())
        names = [t['function']['name'] for t in self.bodies[0].get('tools', [])]
        self.assertIn('markers_list', names)
        self.assertIn('marker_focus', names)
        self.bodies.clear()
        c.select([])
        self.ask('Montre-moi le marqueur', [call('markers_list', 'k1', {}), call('marker_focus', 'k2', {'name': 'm1'}),
                                            call('marker_focus', 'k3', {'name': 'M9'}), reply('Voilà.')])
        self.assertNotIn('<markers>', json.dumps(self.bodies[0]['messages'][-1], ensure_ascii=False))
        outs = [m.get('content') for m in self.bodies[-1]['messages'] if m.get('role') == 'tool']
        self.assertIn('"name": "M1"', outs[0])
        self.assertIn('"selected": 1', outs[1])
        self.assertIn('no marker named M9', outs[2])
        self.assertEqual(c.selection, [self.plate])

    def test_markers_counted_in_big_request(self):
        """« Prévenir avant une grosse demande » compte le bloc des marqueurs cités (pas envoyé si annulé)."""
        self.box.start('surface')
        self.tool().press(self.at(3, 30), (3.0, 30.0), None)
        self.w.settings.setValue('assistant/avertir_jetons', 1)
        asked = []
        self.p.big_hook = lambda n, cost: asked.append(n) or 'cancel'
        self.p.client_for = lambda _p: self.send
        self.assertFalse(self.p.send('Grave dans M1 stp'))
        self.assertFalse(self.p.send('Grave dans @M1 stp'))
        self.assertEqual(self.bodies, [])
        self.assertGreater(asked[1] - asked[0], 50, 'le bloc des marqueurs compté')
        self.assertNotIn('Marqueurs joints', self.p.view.toPlainText())
        self.p.big_hook = None


if __name__ == '__main__':
    unittest.main()
